"""`lake` command line. Messages are in Spanish (user-facing); code in English."""

import json
import math
from collections import Counter
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from lake.audit import (
    AUDIT_CODES,
    SEVERITIES,
    AuditError,
    AuditReportError,
    run_audit,
    write_audit_report,
)
from lake.bi import EXPORT_DIR, ExportError, export_powerbi
from lake.config import ConfigError, load_quality
from lake.contracts import CONTRACTS_DIR, CanonicalEntity
from lake.generator import LandingNotEmptyError, generate
from lake.ingest import IngestError, ingest_folder
from lake.ingest import status as lake_status
from lake.llm import CsvCallLogger, LLMError, QuotaExceededError, build_provider
from lake.mapping import (
    SAMPLE_ROWS,
    ApprovalError,
    DryRunReport,
    MappingError,
    ProposalPaths,
    ProposalRejectedError,
    approve,
    dry_run,
    load_proposal,
    suggest,
)
from lake.mapping.proposal import PROPOSED_DIR, ColumnReview
from lake.mapping.review import MAPPINGS_LOG
from lake.paths import LakePaths
from lake.pipeline import build as run_build
from lake.quality.reasons import REASONS
from lake.quality.report import ReportError, month_label, write_quality_report
from lake.quality.schema import CanonicalSchema, References, default_references, load_schemas
from lake.quality.scores import CoopScore, read_scores, summarize

app = typer.Typer(
    help="Lago de datos de auditoría de la Federación Demo de Cooperativas (datos ficticios).",
    no_args_is_help=True,
)

DATA_DIR = Path("data")
REPORTS_DIR = Path("reports")
LLM_CALLS_FILE = "llm_calls.csv"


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
def audit(
    data_dir: Annotated[Path, typer.Option(help="Carpeta de datos.")] = DATA_DIR,
) -> None:
    """Corre las pruebas de auditoría sobre silver y escribe gold/hallazgos.parquet."""
    try:
        run = run_audit(LakePaths(data_dir))
    except (AuditError, ConfigError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    models = ", ".join(f"{m} ({_thousands(n)} filas)" for m, n in run.gold.items())
    typer.echo(f"gold: {models}")
    typer.echo(f"hallazgos: {len(run.findings)} en {run.path.as_posix()}")
    console = Console()
    coops = sorted({f.cooperativa_id for f in run.findings})
    by_severity = Table(title="Hallazgos por cooperativa y severidad")
    for header in ("Cooperativa", *(s.capitalize() for s in SEVERITIES), "Total"):
        by_severity.add_column(header, justify="left" if header == "Cooperativa" else "right")
    for coop in coops:
        mine = [f for f in run.findings if f.cooperativa_id == coop]
        by_severity.add_row(
            coop, *(str(sum(1 for f in mine if f.severidad == s)) for s in SEVERITIES),
            str(len(mine)),
        )  # fmt: skip
    by_severity.add_row(
        "Total", *(str(sum(1 for f in run.findings if f.severidad == s)) for s in SEVERITIES),
        str(len(run.findings)),
    )  # fmt: skip
    console.print(by_severity)
    by_test = Table(title="Hallazgos por prueba")
    by_test.add_column("Prueba")
    for coop in coops:
        by_test.add_column(coop, justify="right")
    for code in AUDIT_CODES:
        found = [f for f in run.findings if f.codigo_prueba == code]
        name = found[0].prueba if found else ""
        by_test.add_row(
            f"{code} {name}".strip(),
            *(str(sum(1 for f in found if f.cooperativa_id == c)) for c in coops),
        )
    console.print(by_test)
    states = Counter(f.estado for f in run.findings)
    typer.echo("Estados: " + ", ".join(f"{s}: {n}" for s, n in sorted(states.items())))


@app.command("export-bi")
def export_bi(
    data_dir: Annotated[Path, typer.Option(help="Carpeta de datos.")] = DATA_DIR,
    salida: Annotated[Path, typer.Option(help="Carpeta de los CSV.")] = EXPORT_DIR,
) -> None:
    """Escribe gold como CSV para Power BI en español (UTF-8 con BOM, ';' y coma decimal)."""
    try:
        files = export_powerbi(LakePaths(data_dir), salida)
    except ExportError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    for exported in files:
        typer.echo(f"{exported.path.as_posix()}: {_thousands(exported.filas)} filas")
    typer.echo("Pasos para conectarlos en Power BI: docs/powerbi/README.md")


@app.command("audit-report")
def audit_report(
    cooperativa: Annotated[
        str, typer.Argument(help="Código de la cooperativa, por ejemplo COOP-A.")
    ],
    periodo: Annotated[
        str | None,
        typer.Option(help="Último período AAAA-MM del informe. Por omisión, el último informado."),
    ] = None,
    data_dir: Annotated[Path, typer.Option(help="Carpeta de datos.")] = DATA_DIR,
    salida: Annotated[Path, typer.Option(help="Carpeta de los informes.")] = REPORTS_DIR,
) -> None:
    """Escribe el informe de auditoría de la cooperativa (Markdown, sin IA)."""
    try:
        result = write_audit_report(LakePaths(data_dir), cooperativa, salida, periodo, date.today())
    except (AuditError, AuditReportError, ConfigError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    by_severity = Counter(f.severidad for f in result.hallazgos)
    summary = ", ".join(f"{by_severity[s]} {s}" for s in SEVERITIES if by_severity[s])
    typer.echo(
        f"Informe de auditoría de {cooperativa} ({month_label(result.periodo)}): "
        f"{len(result.hallazgos)} hallazgos" + (f" ({summary})" if summary else "")
    )
    typer.echo(f"  {result.markdown.as_posix()}")


Coop = Annotated[str, typer.Argument(help="Código de la cooperativa, por ejemplo COOP-D.")]
DataDir = Annotated[Path, typer.Option(help="Carpeta de datos.")]
ProposedDir = Annotated[Path, typer.Option(help="Carpeta de las propuestas de la IA.")]


def _mapping_context() -> tuple[dict[CanonicalEntity, CanonicalSchema], References]:
    try:
        return load_schemas(), default_references()
    except ConfigError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc


def _cell(value: object, width: int = 40) -> str:
    if value is None:
        return "-"
    nested = isinstance(value, dict | list)
    text = json.dumps(value, ensure_ascii=False, default=str) if nested else str(value)
    return text if len(text) <= width else text[: width - 1] + "…"


@app.command("map-suggest")
def map_suggest(
    cooperativa: Coop, data_dir: DataDir = DATA_DIR, propuestas: ProposedDir = PROPOSED_DIR
) -> None:
    """Propone un contrato de ingesta con IA, a partir de encabezados y 20 filas por tabla."""
    schemas, refs = _mapping_context()
    try:
        provider = build_provider(CsvCallLogger(data_dir / LLM_CALLS_FILE))
        result = suggest(
            cooperativa,
            LakePaths(data_dir),
            provider,
            schemas,
            refs,
            ProposalPaths(propuestas),
            date.today(),
        )
    except QuotaExceededError as exc:
        typer.echo(f"Se agotó la cuota del modelo, probá más tarde: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    except (LLMError, ProposalRejectedError, MappingError, ConfigError) as exc:
        typer.echo(f"No se generó la propuesta: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    proposal = result.proposal
    meta = proposal.propuesta
    typer.echo(f"Propuesta de {cooperativa} ({meta.generado_por}): {result.path.as_posix()}")
    typer.echo(
        f"Se mandaron {len(result.tables)} tablas, cada una con sus encabezados y hasta "
        f"{SAMPLE_ROWS} filas ({_thousands(result.caracteres_enviados)} caracteres)."
    )
    reviews: dict[str, dict[str, ColumnReview]] = {str(e): n for e, n in proposal.revision.items()}
    table = Table(title="Tablas y entidades propuestas")
    for header in ("Tabla", "Entidad", "Alta", "Media", "Baja", "Sin origen"):
        table.add_column(header, justify="left" if header in ("Tabla", "Entidad") else "right")
    for tabla, entity in meta.tablas.items():
        notes = reviews.get(entity, {})
        counts = Counter(n.confianza for n in notes.values() if n.origen is None)
        no_source = [name for name, n in notes.items() if n.origen is not None]
        table.add_row(
            tabla, entity, str(counts["alta"]), str(counts["media"]), str(counts["baja"]),
            ", ".join(no_source) or "-",
        )  # fmt: skip
    Console().print(table)
    for warning in meta.advertencias:
        typer.echo(f"  advertencia: {warning}")
    typer.echo(
        f"Nada se aplicó. Revisá la propuesta y probala con `lake map-dry-run {cooperativa}`."
    )


def _print_dry_run(report: DryRunReport) -> None:
    console = Console()
    numeric = ("Lotes", "Pasarían", "A cuarentena")
    summary = Table(title="Por entidad")
    for header in ("Entidad", *numeric, "Obligatorias sin origen"):
        summary.add_column(header, justify="right" if header in numeric else "left")
    for entity, r in report.entidades.items():
        summary.add_row(
            entity, str(r.lotes), _thousands(r.filas_validas), str(r.cuarentena.total()),
            ", ".join(r.obligatorias_sin_origen) or "-",
        )  # fmt: skip
    console.print(summary)
    reasons = Table(title="Filas que irían a cuarentena, por motivo")
    for header in ("Entidad", "Motivo", "Filas"):
        reasons.add_column(header, justify="right" if header == "Filas" else "left")
    for entity, r in report.entidades.items():
        for code, count in r.cuarentena.most_common():
            text = REASONS[code].texto if code in REASONS else code  # pyright: ignore[reportArgumentType]
            reasons.add_row(entity, f"{code}: {text}", str(count))
    console.print(reasons if reasons.row_count else "Ninguna fila iría a cuarentena.")
    for problem in report.errores:
        typer.echo(f"  el contrato no coincide con un archivo: {problem}")
    for name in report.sin_clasificar:
        typer.echo(f"  ningún archivo del contrato reconoce: {name}")
    for example in report.ejemplos:
        where = example.archivo + (f" / {example.hoja}" if example.hoja else "")
        side = Table(title=f"Ejemplo: {example.entidad}, {where}, fila {example.fila}")
        for header in ("Columna original", "Valor original", "Columna común", "Valor transformado"):
            side.add_column(header)
        for line in example.columnas:
            side.add_row(
                line.origen or "-",
                _cell(line.valor_original) if line.origen else "",
                line.comun or "(no se usa)",
                _cell(line.valor_transformado) if line.comun else "",
            )
        console.print(side)


@app.command("map-dry-run")
def map_dry_run(
    cooperativa: Coop, data_dir: DataDir = DATA_DIR, propuestas: ProposedDir = PROPOSED_DIR
) -> None:
    """Prueba el contrato propuesto sobre bronze sin escribir silver."""
    schemas, refs = _mapping_context()
    try:
        proposal = load_proposal(cooperativa, ProposalPaths(propuestas))
        report = dry_run(LakePaths(data_dir), proposal.contract(), schemas, refs)
    except (ConfigError, MappingError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"Dry-run de la propuesta de {cooperativa}: no se escribe nada en silver.")
    typer.echo(
        f"Pasarían {_thousands(report.filas_validas)} filas; "
        f"{report.filas_cuarentena} irían a cuarentena."
    )
    _print_dry_run(report)
    if report.obligatorias_sin_origen or report.errores:
        typer.echo(
            "Todavía no se puede aprobar: "
            + ("hay columnas obligatorias sin origen. " if report.obligatorias_sin_origen else "")
            + ("El contrato no coincide con algún archivo." if report.errores else "")
        )
        raise typer.Exit(code=1)
    typer.echo(f'Se puede aprobar con `lake map-approve {cooperativa} --by "Nombre"`.')


@app.command("map-approve")
def map_approve(
    cooperativa: Coop,
    by: Annotated[str, typer.Option("--by", help="Nombre de quien aprueba.")],
    data_dir: DataDir = DATA_DIR,
    propuestas: ProposedDir = PROPOSED_DIR,
    contratos: Annotated[
        Path, typer.Option(help="Carpeta de los contratos aprobados.")
    ] = CONTRACTS_DIR,
    registro: Annotated[Path, typer.Option(help="Registro de aprobaciones.")] = MAPPINGS_LOG,
) -> None:
    """Aprueba un contrato propuesto; falla si quedan columnas obligatorias sin origen."""
    schemas, refs = _mapping_context()
    try:
        result = approve(
            cooperativa, by, LakePaths(data_dir), schemas, refs, ProposalPaths(propuestas),
            date.today(), contratos, registro,
        )  # fmt: skip
    except (ApprovalError, ConfigError, MappingError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    contract = result.contract
    typer.echo(
        f"Contrato de {cooperativa} aprobado por {contract.aprobado_por} "
        f"(versión {contract.version}): {result.path.as_posix()}"
    )
    changes = result.cambios
    typer.echo(
        "Cambios a mano respecto de la propuesta de la IA: "
        + ("no se pudo comparar" if changes is None else str(len(changes)))
        + f" (registrados en {registro.as_posix()})"
    )
    typer.echo("Para aplicarlo, corré `lake build`.")
