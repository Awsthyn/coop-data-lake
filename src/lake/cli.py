"""`lake` command line. Messages are in Spanish (user-facing); code in English."""

from collections import Counter
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from lake.config import ConfigError
from lake.generator import LandingNotEmptyError, generate
from lake.ingest import IngestError, ingest_folder
from lake.ingest import status as lake_status
from lake.paths import LakePaths

app = typer.Typer(
    help="Lago de datos de auditoría de la Federación Demo de Cooperativas (datos ficticios).",
    no_args_is_help=True,
)

DATA_DIR = Path("data")


def _not_yet(phase: str) -> None:
    typer.echo(f"Todavía no implementado (fase {phase}).", err=True)
    raise typer.Exit(code=1)


@app.command("generate")
def generate_cmd(
    seed: Annotated[
        int, typer.Option(help="Semilla: la misma semilla genera los mismos archivos.")
    ] = 42,
    data_dir: Annotated[Path, typer.Option(help="Carpeta de datos.")] = DATA_DIR,
    force: Annotated[bool, typer.Option(help="Borrar data/landing si ya tiene archivos.")] = False,
) -> None:
    """Genera los archivos ficticios de las cooperativas y la clave de respuestas."""
    try:
        result = generate(seed, data_dir, force=force)
    except LandingNotEmptyError as exc:
        typer.echo(f"{exc}. Usá --force para reemplazarlos.", err=True)
        raise typer.Exit(code=1) from exc
    except ConfigError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    by_type = Counter(a.tipo for a in result.answers)
    if result.unchanged:
        typer.echo(
            f"Sin cambios: {data_dir.as_posix()} ya tiene los {len(result.files)} archivos "
            f"de la semilla {seed}"
        )
    else:
        typer.echo(f"Archivos escritos: {len(result.files)} (semilla {seed})")
    typer.echo(
        f"Errores plantados: {by_type['auditoria']} de auditoría y {by_type['calidad']} de calidad"
    )
    typer.echo(f"Clave de respuestas: {(data_dir / 'answer_key.csv').as_posix()}")


@app.command()
def ingest(
    cooperativa: Annotated[
        str, typer.Argument(help="Código de la cooperativa, por ejemplo COOP-A.")
    ],
    carpeta: Annotated[Path, typer.Argument(help="Carpeta con los archivos del lote.")],
    data_dir: Annotated[Path, typer.Option(help="Carpeta de datos.")] = DATA_DIR,
) -> None:
    """Registra los archivos de una carpeta como lotes y los copia crudos a bronze."""
    try:
        report = ingest_folder(cooperativa, carpeta, LakePaths(data_dir))
    except (IngestError, ConfigError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(
        f"{report.cooperativa} {carpeta.as_posix()}: {len(report.nuevos)} lotes nuevos, "
        f"{len(report.duplicados)} duplicados omitidos, {len(report.ya_ingestados)} ya ingestados, "
        f"{len(report.reemplazos)} reemplazos, {len(report.errores)} con errores"
    )
    for archivo, original in report.duplicados:
        typer.echo(f"  duplicado, omitido: {archivo} (igual a {original})")
    for anterior, nuevo in report.reemplazos:
        typer.echo(f"  reemplazo: {nuevo} reemplaza a {anterior}")
    for archivo, motivo in report.errores:
        typer.echo(f"  con errores: {archivo}: {motivo}")


@app.command()
def status(
    data_dir: Annotated[Path, typer.Option(help="Carpeta de datos.")] = DATA_DIR,
) -> None:
    """Muestra lotes, duplicados, reemplazos y filas en bronze por cooperativa."""
    coops = lake_status(LakePaths(data_dir))
    if not coops:
        typer.echo("Todavía no hay lotes ingestados.")
        return
    console = Console()
    summary = Table(title="Lotes por cooperativa")
    for header in (
        "Cooperativa",
        "Archivos",
        "Lotes",
        "Duplicados omitidos",
        "Reemplazados",
        "Con errores",
        "Último período",
    ):
        summary.add_column(header, justify="left" if header == "Cooperativa" else "right")
    for c in coops:
        summary.add_row(
            c.cooperativa,
            str(c.archivos),
            str(c.lotes),
            str(c.duplicados_omitidos),
            str(c.reemplazados),
            str(c.con_errores),
            c.ultimo_periodo or "-",
        )
    console.print(summary)
    entities = sorted({e for c in coops for e in c.filas})
    rows = Table(title="Filas en bronze por entidad (lotes vigentes, filas crudas)")
    rows.add_column("Entidad")
    for c in coops:
        rows.add_column(c.cooperativa, justify="right")
    for entity in entities:
        rows.add_row(
            entity,
            *(
                f"{c.filas[entity]:,}".replace(",", ".") if entity in c.filas else "-"
                for c in coops
            ),
        )
    console.print(rows)


@app.command()
def build() -> None:
    """Regenera bronze, silver y gold desde landing."""
    _not_yet("D2-D5")


@app.command()
def check() -> None:
    """Reporta la calidad del dato por cooperativa."""
    _not_yet("D3")


@app.command()
def audit() -> None:
    """Corre las pruebas de auditoría y escribe los hallazgos."""
    _not_yet("D5")


@app.command("map-suggest")
def map_suggest() -> None:
    """Propone un contrato de ingesta para una cooperativa nueva (IA)."""
    _not_yet("D4")


@app.command("map-approve")
def map_approve() -> None:
    """Aprueba un contrato de ingesta propuesto."""
    _not_yet("D4")
