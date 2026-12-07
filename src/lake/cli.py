"""`lake` command line. Messages are in Spanish (user-facing); code in English."""

import math
from collections import Counter
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from lake.config import ConfigError, load_quality
from lake.generator import LandingNotEmptyError, generate
from lake.ingest import IngestError, ingest_folder
from lake.ingest import status as lake_status
from lake.paths import LakePaths
from lake.pipeline import build as run_build
from lake.quality.report import ReportError, month_label, write_quality_report
from lake.quality.scores import CoopScore, read_scores, summarize

app = typer.Typer(
    help="Lago de datos de auditoría de la Federación Demo de Cooperativas (datos ficticios).",
    no_args_is_help=True,
)

DATA_DIR = Path("data")
REPORTS_DIR = Path("reports")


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
    recibido_el: Annotated[
        datetime | None,
        typer.Option(
            formats=["%Y-%m-%d"],
            help="Fecha en que la cooperativa mandó los archivos (AAAA-MM-DD). Por omisión, hoy.",
        ),
    ] = None,
) -> None:
    """Registra los archivos de una carpeta como lotes y los copia crudos a bronze."""
    received = None if recibido_el is None else datetime.combine(recibido_el.date(), time(12), UTC)
    try:
        report = ingest_folder(cooperativa, carpeta, LakePaths(data_dir), received=received)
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


def _ratio(value: float | None) -> str:
    """Percentage with one decimal, rounded down: 99.99 % shows as 99,9 %, never as 100 %."""
    if value is None:
        return "-"
    return f"{math.floor(1000 * value + 1e-9) / 10:.1f} %".replace(".", ",")


def _thousands(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def _scores_table(coops: list[CoopScore], umbral: float) -> Table:
    table = Table(title="Calidad por cooperativa")
    headers = (
        "Cooperativa", "Lotes", "Con errores", "Filas", "Cuarentena", "Completitud", "Validez",
        "Unicidad", "Consistencia", "Oportunidad", "Puntaje", "Estado",
    )  # fmt: skip
    for header in headers:
        table.add_column(header, justify="left" if header in ("Cooperativa", "Estado") else "right")
    for c in coops:
        dims = c.dimensiones
        table.add_row(
            c.cooperativa,
            str(c.lotes),
            str(c.lotes_con_errores),
            _thousands(c.filas),
            str(c.filas_cuarentena),
            _ratio(dims["completitud"]),
            _ratio(dims["validez"]),
            _ratio(dims["unicidad"]),
            _ratio(dims["consistencia"]),
            _ratio(dims["oportunidad"]),
            _ratio(c.puntaje),
            "OK" if c.aprobada else f"BAJO EL UMBRAL ({_ratio(umbral)})",
        )
    return table


@app.command()
def build(
    data_dir: Annotated[Path, typer.Option(help="Carpeta de datos.")] = DATA_DIR,
) -> None:
    """Corre bronze -> silver -> calidad con los lotes ya ingestados."""
    try:
        outcome = run_build(LakePaths(data_dir))
    except ConfigError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    report = outcome.report
    valid = sum(len(r.valid) for r in report.results)
    quarantined = sum(len(r.quarantine) for r in report.results)
    typer.echo(
        f"silver: {_thousands(valid)} filas válidas · cuarentena: {quarantined} filas · "
        f"{len(report.results)} lotes procesados"
    )
    for r in report.results:
        if r.error:
            typer.echo(f"  con errores: {r.batch.batch_id} {r.batch.archivo}: {r.error}")
    for coop, count in report.sin_contrato.items():
        typer.echo(f"  {coop}: sin contrato aprobado, {count} lotes quedan solo en bronze")
    for coop, entities in report.sin_mapeo.items():
        typer.echo(f"  {coop}: sin mapeo al formato común para {', '.join(entities)}")
    for coop, message in report.errores_contrato.items():
        typer.echo(f"  {coop}: contrato inválido, no se procesó:\n{message}")
    typer.echo("gold: quality_scores actualizado (vistas silver_*, cuarentena_* y quality_scores)")
    Console().print(_scores_table(outcome.coops, outcome.quality.umbral_puntaje))


@app.command()
def check(
    data_dir: Annotated[Path, typer.Option(help="Carpeta de datos.")] = DATA_DIR,
) -> None:
    """Muestra la calidad del dato por cooperativa; sale con código 1 si alguna baja del umbral."""
    try:
        quality = load_quality()
    except ConfigError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    rows = read_scores(LakePaths(data_dir))
    if not rows:
        typer.echo("Todavía no hay puntajes de calidad: corré `lake build`.", err=True)
        raise typer.Exit(code=1)
    coops = summarize(rows, quality)
    console = Console()
    console.print(_scores_table(coops, quality.umbral_puntaje))
    detail = Table(title="Por lote")
    for header in ("Cooperativa", "Entidad", "Período", "Lote", "Filas", "Cuarentena", "Puntaje"):
        detail.add_column(header, justify="right" if header in ("Filas", "Cuarentena") else "left")
    for r in rows:
        score = r["puntaje"]
        detail.add_row(
            str(r["cooperativa_id"]),
            str(r["entidad"]),
            str(r["periodo_declarado"] or "-"),
            str(r["_batch_id"]),
            _thousands(int(str(r["filas_evaluadas"]))),
            str(r["filas_cuarentena"]),
            "no se pudo leer" if r["estado"] != "procesado" else _ratio(float(str(score))),
        )
    console.print(detail)
    umbral = _ratio(quality.umbral_puntaje)
    failing = [c.cooperativa for c in coops if not c.aprobada]
    if failing:
        typer.echo(f"Bajo el umbral de {umbral}: {', '.join(failing)}", err=True)
        raise typer.Exit(code=1)
    typer.echo(f"Todas las cooperativas evaluadas superan el umbral de {umbral}.")


@app.command("quality-report")
def quality_report(
    cooperativa: Annotated[
        str, typer.Argument(help="Código de la cooperativa, por ejemplo COOP-B.")
    ],
    periodo: Annotated[
        str | None, typer.Option(help="Período AAAA-MM. Por omisión, el último informado.")
    ] = None,
    data_dir: Annotated[Path, typer.Option(help="Carpeta de datos.")] = DATA_DIR,
    salida: Annotated[Path, typer.Option(help="Carpeta de los informes.")] = REPORTS_DIR,
) -> None:
    """Escribe el informe de calidad para la cooperativa (Markdown y Excel)."""
    try:
        result = write_quality_report(
            LakePaths(data_dir), cooperativa, load_quality(), salida, periodo, date.today()
        )
    except (ReportError, ConfigError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(
        f"Informe de {cooperativa} ({month_label(result.periodo)}): "
        f"{result.filas_a_corregir} filas o archivos para corregir"
    )
    typer.echo(f"  {result.markdown.as_posix()}")
    typer.echo(f"  {result.excel.as_posix()}")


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
