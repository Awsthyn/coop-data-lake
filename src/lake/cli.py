"""`lake` command line. Messages are in Spanish (user-facing); code in English."""

from collections import Counter
from pathlib import Path
from typing import Annotated

import typer

from lake.config import ConfigError
from lake.generator import LandingNotEmptyError, generate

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
def ingest() -> None:
    """Registra un lote de landing en bronze."""
    _not_yet("D2")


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
