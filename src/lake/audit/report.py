"""Audit report of one cooperative for the Audit team: reports/auditoria_<COOP>_<periodo>.md.

Deterministic (no LLM): the same findings and date give the same file. It covers every
period of the cooperative up to <periodo> (default: the last one it sent) and, for each
finding: observation, evidence (file and source row), impact, risk and what is asked of the
cooperative. It reads gold/hallazgos.parquet, so `lake audit` runs first.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import cast

import duckdb

from lake.audit.catalog import TEXTS
from lake.audit.engine import AUDIT_CODES, SEVERITIES, Finding, SourceRef, read_findings
from lake.config import Settings, default_settings
from lake.contracts import CANONICAL_ENTITIES, CONTRACTS_DIR, load_contract
from lake.paths import LakePaths
from lake.quality.report import ENTITY_LABELS, month_label

MAX_LISTED_ROWS = 8  # more rows than this in one file are summarized as a range
ENTITY_NAMES = {
    "asociados": ("fila del padrón", "filas del padrón"),
    "recepciones": ("recepción", "recepciones"),
    "liquidaciones": ("liquidación", "liquidaciones"),
    "despachos": ("despacho", "despachos"),
    "ventas_insumos": ("renglón de factura de insumos", "renglones de facturas de insumos"),
    "stock_declarado": ("fila de stock", "filas de stock"),
}


class AuditReportError(RuntimeError):
    """There is nothing to report (no audit yet, or no data for that cooperative or period)."""


@dataclass
class AuditReport:
    markdown: Path
    periodo: str
    periodos: list[str]
    hallazgos: list[Finding]


def _number(value: int | Decimal) -> str:
    return f"{round(value):,}".replace(",", ".")


def _periods_label(periods: list[str]) -> str:
    labels = [month_label(p) for p in periods]
    if len(labels) == 1:
        return labels[0]
    return ", ".join(labels[:-1]) + " y " + labels[-1]


def _silver_rows(paths: LakePaths, coop: str) -> dict[str, dict[str, int]]:
    """Rows per entity and declared period of one cooperative in silver."""
    counts: dict[str, dict[str, int]] = {}
    con = duckdb.connect()
    try:
        for entity in CANONICAL_ENTITIES:
            parquet = paths.silver / f"{entity}.parquet"
            if not parquet.exists():
                continue
            source = parquet.resolve().as_posix().replace("'", "''")
            rows = con.execute(
                f"SELECT periodo_declarado, count(*) FROM read_parquet('{source}') "
                "WHERE cooperativa_id = ? GROUP BY 1",
                [coop],
            ).fetchall()
            for period, count in cast(list[tuple[str | None, int]], rows):
                counts.setdefault(entity, {})[period or ""] = count
    finally:
        con.close()
    return counts


def _rows_text(rows: list[int]) -> str:
    rows = sorted(set(rows))
    if len(rows) > MAX_LISTED_ROWS:
        return f"{_number(len(rows))} filas, de la {rows[0]} a la {rows[-1]}"
    listed = [str(r) for r in rows]
    if len(listed) == 1:
        return f"fila {listed[0]}"
    return "filas " + ", ".join(listed[:-1]) + " y " + listed[-1]


def _evidence(refs: tuple[SourceRef, ...]) -> list[str]:
    """One line per entity and file, in the order the finding lists them."""
    groups: dict[tuple[str, str, str | None], list[int]] = {}
    for ref in refs:
        groups.setdefault((ref.entidad, ref.archivo, ref.hoja), []).append(ref.fila)
    lines: list[str] = []
    for (entity, archivo, hoja), rows in groups.items():
        one, many = ENTITY_NAMES.get(entity, (entity, entity))
        what = one if len(set(rows)) == 1 else many
        where = f"«{archivo}»" + (f", hoja «{hoja}»" if hoja else "")
        lines.append(f"- {what.capitalize()}: {where}, {_rows_text(rows)}.")
    return lines


def _impact(finding: Finding) -> str:
    parts: list[str] = []
    if finding.kg_involucrados is not None:
        parts.append(f"{_number(finding.kg_involucrados)} kg")
    if finding.monto_ars is not None:
        parts.append(f"$ {_number(finding.monto_ars)}")
    measured = " y ".join(parts) if parts else "sin impacto económico directo medible"
    meaning = TEXTS[finding.codigo_prueba].impacto
    return f"{measured} ({meaning})." if parts else f"{measured.capitalize()}."


def _severity_rank(finding: Finding) -> tuple[int, str, str]:
    rank = SEVERITIES.index(finding.severidad) if finding.severidad in SEVERITIES else 99
    return (rank, finding.codigo_prueba, finding.id)


def write_audit_report(
    paths: LakePaths,
    coop: str,
    reports_dir: Path,
    periodo: str | None = None,
    today: date | None = None,
    settings: Settings | None = None,
    contracts_dir: Path = CONTRACTS_DIR,
) -> AuditReport:
    """Write the Markdown audit report of one cooperative up to one period."""
    settings = settings or default_settings()
    silver = _silver_rows(paths, coop)
    periods_sent = sorted({p for by_period in silver.values() for p in by_period if p})
    if not periods_sent:
        raise AuditReportError(
            f"no hay datos de {coop} en silver: ¿ya se corrieron `lake build` y `lake audit`? "
            "(una cooperativa sin contrato aprobado no tiene informe)"
        )
    periodo = periodo or periods_sent[-1]
    periods = [p for p in periods_sent if p <= periodo]
    if periodo not in periods_sent:
        raise AuditReportError(f"{coop} no mandó datos de {month_label(periodo)}")
    findings = sorted(
        (
            f
            for f in read_findings(paths)
            if f.cooperativa_id == coop and (f.periodo is None or f.periodo <= periodo)
        ),
        key=_severity_rank,
    )
    contract = load_contract(coop, contracts_dir)
    name = contract.nombre if contract else coop
    today = today or date.today()
    tests = settings.audit.pruebas.model_dump(by_alias=True)

    lines = [
        f"# Informe de auditoría: {name}",
        "",
        "> **Escenario ficticio.** La federación, la cooperativa, sus asociados y sus "
        "operaciones son datos generados para una demostración: no describen a ninguna "
        "organización real.",
        "",
        f"**Cooperativa:** {name} ({coop}) · **Período:** {_periods_label(periods)} · "
        f"**Fecha del informe:** {today:%d/%m/%Y}",
        "",
        "## 1. Alcance",
        "",
        f"- **Datos:** los archivos que {coop} mandó para {_periods_label(periods)}, en su última "
        "versión (un reenvío corregido reemplaza al anterior y un reenvío idéntico no se cuenta "
        "dos veces).",
        "- **Filas auditadas:** solo las que pasaron la validación de calidad. Las que quedaron en "
        "cuarentena no generan hallazgos: se le devuelven a la cooperativa en el informe de "
        "calidad.",
        f"- **Pruebas:** {AUDIT_CODES[0]} a {AUDIT_CODES[-1]} del catálogo "
        "(docs/PRUEBAS-DE-AUDITORIA.md), con las tolerancias y severidades de config/audit.yaml "
        "(supuestos del escenario, no validados por un equipo de auditoría).",
        "- **Naturaleza de los hallazgos:** cada hallazgo es un indicio, no una conclusión. Antes "
        "de concluir hay que revisar la evidencia con la cooperativa y descartar los falsos "
        "positivos que lista el catálogo para cada prueba.",
        "",
        "## 2. Cooperativa",
        "",
        f"{name} ({coop}). Filas auditadas por entidad:",
        "",
        "| Entidad | " + " | ".join(month_label(p) for p in periods) + " |",
        "|---|" + "---:|" * len(periods),
    ]
    for entity in CANONICAL_ENTITIES:
        by_period = silver.get(entity, {})
        cells = [_number(by_period[p]) if p in by_period else "-" for p in periods]
        lines.append(f"| {ENTITY_LABELS[entity]} | " + " | ".join(cells) + " |")

    lines += [
        "",
        "## 3. Resumen de hallazgos",
        "",
        "| Severidad | Hallazgos | Kilos involucrados | Monto involucrado |",
        "|---|---:|---:|---:|",
    ]
    for severity in SEVERITIES:
        group = [f for f in findings if f.severidad == severity]
        kg = sum(f.kg_involucrados or 0 for f in group)
        amount = sum((f.monto_ars or Decimal(0) for f in group), Decimal(0))
        lines.append(
            f"| {severity.capitalize()} | {len(group)} | "
            f"{_number(kg) + ' kg' if kg else '-'} | {'$ ' + _number(amount) if amount else '-'} |"
        )
    lines += [
        f"| **Total** | **{len(findings)}** | | |",
        "",
        "Por prueba:",
        "",
        "| Prueba | Severidad | Hallazgos |",
        "|---|---|---:|",
    ]
    for code in AUDIT_CODES:
        test = cast(dict[str, object], tests[code])
        count = sum(1 for f in findings if f.codigo_prueba == code)
        lines.append(f"| {code} · {test['nombre']} | {test['severidad']} | {count} |")

    lines += ["", "## 4. Hallazgos", ""]
    if not findings:
        lines.append("No se registraron hallazgos en el alcance de este informe.")
    for number, finding in enumerate(findings, start=1):
        text = TEXTS[finding.codigo_prueba]
        when = f", {month_label(finding.periodo)}" if finding.periodo else ""
        lines += [
            f"### 4.{number}. {finding.codigo_prueba} · {finding.prueba}",
            "",
            f"`{finding.id}` · severidad **{finding.severidad}** · estado **{finding.estado}**"
            f"{when}",
            "",
            f"**Observación.** {finding.descripcion}.",
            "",
            "**Evidencia.**",
            "",
            *_evidence(finding.linaje),
            "",
            f"**Impacto.** {_impact(finding)}",
            "",
            f"**Riesgo.** {text.riesgo}",
            "",
            f"**Pedido a la cooperativa.** {text.pedido}",
            "",
        ]

    lines += [
        "## 5. Limitaciones",
        "",
        "- Los precios de referencia de AUD-04 son **ilustrativos** (promedio semanal de la "
        "pizarra de Rosario): un precio pagado en el interior suele estar por debajo por flete "
        "y gastos.",
        "- El dígito verificador del CUIT (AUD-06) se calcula con el algoritmo de módulo 11; "
        "verificarlo contra la fuente oficial de ARCA antes de citarlo.",
        "- Las mermas por humedad (AUD-03) siguen las tablas de las normas de calidad cargadas "
        "en config/reference/mermas_humedad.yaml, con su fuente y página.",
        "- La evidencia completa de cada hallazgo (todas las filas de origen) está en "
        "gold/hallazgos.parquet, buscando por su identificador.",
        "",
    ]
    reports_dir.mkdir(parents=True, exist_ok=True)
    target = reports_dir / f"auditoria_{coop}_{periodo}.md"
    target.write_text("\n".join(lines), encoding="utf-8")
    return AuditReport(target, periodo, periods, findings)
