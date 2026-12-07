"""Quality report for one cooperative and period, written FOR THE COOPERATIVE.

Plain language, no technical terms: what went well, what to fix with the exact place in their
own file ("en la hoja Recepciones, fila 656"), and how to send it next time. Produces
reports/calidad_<COOP>_<periodo>.md and an .xlsx with the rows to fix.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import cast

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from lake import arrow
from lake.config import QualityConfig
from lake.contracts import CANONICAL_ENTITIES, CONTRACTS_DIR, load_contract
from lake.paths import LakePaths
from lake.quality.reasons import REASONS, ReasonCode
from lake.quality.scores import read_scores

MONTHS = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)  # fmt: skip
ENTITY_LABELS = {
    "asociados": "Padrón de asociados",
    "recepciones": "Recepciones de granos",
    "liquidaciones": "Liquidaciones",
    "despachos": "Despachos",
    "ventas_insumos": "Ventas de insumos",
    "stock_declarado": "Stock al cierre",
}
ISO_DATETIME = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(T00:00:00)?$")


class ReportError(RuntimeError):
    """There is nothing to report (no build yet, or no data for that cooperative or period)."""


@dataclass
class QualityReport:
    markdown: Path
    excel: Path
    periodo: str
    filas_a_corregir: int


def month_label(periodo: str) -> str:
    return f"{MONTHS[int(periodo[5:7]) - 1]} {periodo[:4]}"


def _number(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def _percent(part: int, whole: int) -> str:
    if whole == 0:
        return "-"
    value = 100 * part / whole
    text = f"{value:.1f}".replace(".", ",")
    return text.removesuffix(",0") + " %"


def _shown(value: object) -> str:
    """A received value as the person typed it: Excel dates back to dd/mm/aaaa."""
    if value is None:
        return ""
    text = str(value)
    match = ISO_DATETIME.match(text)
    if match and match.group(4):
        return f"{match.group(3)}/{match.group(2)}/{match.group(1)}"
    return text


def _file_name(archivo: str) -> str:
    return archivo.rsplit("/", 1)[-1]


def _place(row: dict[str, object]) -> str:
    archivo = str(row["_source_file"])
    number = row["_source_row"]
    if archivo.lower().endswith((".xlsx", ".xlsm")):
        return f"En la hoja {row['_source_sheet']}, fila {number}"
    if archivo.lower().endswith(".json"):
        return f"En el archivo {_file_name(archivo)}, registro {number}"
    return f"En el archivo {_file_name(archivo)}, línea {number}"


def _what(row: dict[str, object]) -> tuple[str, str]:
    """(what happens, what to do) in plain language."""
    code = cast("ReasonCode", row["motivo_codigo"])
    reason = REASONS[code]
    detail = str(row["detalle"] or "")
    if code == "fecha_fuera_de_periodo" and re.match(r"^\d{4}-\d{2}$", detail):
        detail = month_label(detail)
    origin = row["columna_origen"]
    fields = {
        "columna": f"«{origin}»" if origin else "la fila",
        "valor": _shown(row["valor_recibido"]),
        "detalle": detail,
    }
    return reason.que_pasa.format(**fields), reason.que_hacer.format(**fields)


def _quarantine(paths: LakePaths, coop: str, periodo: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for entity in CANONICAL_ENTITIES:
        path = paths.quarantine / f"{entity}.parquet"
        if not path.exists():
            continue
        for row in arrow.to_records(arrow.read_parquet(path)):
            if row["cooperativa_id"] == coop and row["periodo_declarado"] == periodo:
                rows.append({**row, "entidad": entity})
    order = {e: i for i, e in enumerate(CANONICAL_ENTITIES)}
    rows.sort(
        key=lambda r: (
            order[str(r["entidad"])],
            str(r["_source_file"]),
            int(str(r["_source_row"])),
        )
    )
    return rows


def _tips(formats: set[str], codes: set[str], quality: QualityConfig) -> list[str]:
    tips: list[str] = []
    if "xlsx" in formats:
        tips.append(
            "Mantener los nombres de las hojas y los títulos de las columnas como están ahora: "
            "así cada dato se encuentra solo. Las filas de títulos y de totales pueden quedar."
        )
        tips.append(
            "Si corrigen una planilla ya enviada, mándenla completa y con «CORREGIDA» en el "
            "nombre (por ejemplo, «Planilla Mayo 2026 - CORREGIDA.xlsx»): reemplaza a la anterior."
        )
    if formats & {"csv", "json"}:
        tips.append(
            "Mantener los nombres de los archivos y de las columnas que genera el sistema. "
            "Si corrigen un archivo ya enviado, mándenlo completo con el mismo nombre."
        )
    if "fecha_invalida" in codes:
        tips.append("Revisar que las fechas existan (abril y junio tienen 30 días).")
    if "fila_duplicada" in codes:
        tips.append("Antes de mandar, revisar que no haya filas copiadas dos veces.")
    if "cuit_formato_invalido" in codes:
        tips.append("Copiar los CUIT completos, con sus 11 números (los guiones son opcionales).")
    if "grano_desconocido" in codes:
        tips.append(
            "Si reciben un grano que no está en la lista de la federación, avísennos antes de "
            "mandar la planilla, así lo agregamos."
        )
    tips.append(
        f"Mandar los datos del mes dentro de los {quality.oportunidad.plazo_dias} días "
        "posteriores al cierre."
    )
    return tips


def write_quality_report(
    paths: LakePaths,
    coop: str,
    quality: QualityConfig,
    reports_dir: Path,
    periodo: str | None = None,
    today: date | None = None,
    contracts_dir: Path = CONTRACTS_DIR,
) -> QualityReport:
    """Write the Markdown and Excel quality report of one cooperative for one period."""
    scores = [r for r in read_scores(paths) if r["cooperativa_id"] == coop]
    if not scores:
        raise ReportError(
            f"no hay datos de calidad de {coop}: ¿ya se corrió `lake build`? "
            "(una cooperativa sin contrato aprobado no tiene informe)"
        )
    periods = sorted({str(r["periodo_declarado"]) for r in scores if r["periodo_declarado"]})
    periodo = periodo or periods[-1]
    batches = [r for r in scores if r["periodo_declarado"] == periodo]
    if not batches:
        raise ReportError(f"{coop} no mandó datos de {month_label(periodo)}")
    contract = load_contract(coop, contracts_dir)
    name = contract.nombre if contract else coop
    problems = _quarantine(paths, coop, periodo)
    today = today or date.today()

    files = sorted({_file_name(str(r["archivo"])) for r in batches})
    formats = {f.rsplit(".", 1)[-1].lower() for f in files}
    formats = {"xlsx" if f in ("xlsx", "xlsm") else f for f in formats}
    read_ok = [r for r in batches if r["estado"] == "procesado"]
    unreadable = [r for r in batches if r["estado"] != "procesado"]
    total = sum(int(str(r["filas_evaluadas"])) for r in read_ok)
    usable = sum(int(str(r["filas_validas"])) for r in read_ok)
    ignored = sum(int(str(r["filas_ignoradas"])) for r in read_ok)
    received = max(cast("datetime", r["recibido_el"]) for r in batches).date()
    days = max(int(str(r["dias_desde_cierre"])) for r in batches)
    deadline = quality.oportunidad.plazo_dias
    to_fix = len(problems) + len(unreadable)
    base = f"calidad_{coop}_{periodo}"
    excel_name = f"{base}.xlsx"

    lines = [
        f"# Informe de calidad de datos: {name}",
        "",
        f"**Período:** {month_label(periodo)} · **Fecha del informe:** {today:%d/%m/%Y}",
        "",
        "> Datos ficticios de demostración: la federación y las cooperativas de este informe "
        "no existen.",
        "",
        "## En pocas palabras",
        "",
        f"Recibimos {len(files)} archivo{'s' if len(files) != 1 else ''} con datos de "
        f"{month_label(periodo)}: {', '.join(f'«{f}»' for f in files)}. "
        f"De las {_number(total)} filas con datos, se pudieron usar {_number(usable)} "
        f"({_percent(usable, total)}).",
        "",
    ]
    parts: list[str] = []
    if problems:
        parts.append(f"{len(problems)} fila{'s' if len(problems) != 1 else ''} para corregir")
    if unreadable:
        noun = "hojas" if "xlsx" in formats else "archivos"
        parts.append(f"{len(unreadable)} {noun if len(unreadable) != 1 else noun[:-1]} que no "
                     "pudimos leer")  # fmt: skip
    if parts:
        where = f" y en la planilla adjunta «{excel_name}»" if problems else ""
        lines.append(f"**Hay {' y '.join(parts)}**, con el detalle abajo{where}.")
    else:
        lines.append("Todas las filas se pudieron usar. ¡Gracias!")
    if days > deadline:
        lines += [
            "",
            f"Los datos llegaron {days - deadline} "
            f"día{'s' if days - deadline != 1 else ''} después del plazo.",
        ]
    lines += ["", "## Qué estuvo bien", ""]
    for r in read_ok:
        label = str(r["hoja"]) if r["hoja"] and "xlsx" in formats else None
        label = label or ENTITY_LABELS.get(str(r["entidad"]), str(r["entidad"]))
        evaluated = int(str(r["filas_evaluadas"]))
        valid = int(str(r["filas_validas"]))
        if evaluated == valid:
            lines.append(f"- **{label}:** las {_number(evaluated)} filas se pudieron usar.")
        else:
            lines.append(
                f"- **{label}:** se pudieron usar {_number(valid)} de {_number(evaluated)} filas."
            )
    if ignored:
        lines.append(
            "- Las filas de títulos y de totales no molestan: no se usan y no hace falta borrarlas."
        )
    if days <= deadline:
        lines.append(
            f"- Los datos llegaron el {received:%d/%m/%Y}, {days} días después del cierre del "
            f"mes, dentro del plazo de {deadline} días."
        )
    lines += ["", "## Qué hay que corregir", ""]
    if not to_fix and days <= deadline:
        lines.append("Nada. 👍")
    for r in unreadable:
        place = (
            f"la hoja {r['hoja']}" if r["hoja"] else f"el archivo {_file_name(str(r['archivo']))}"
        )
        lines.append(
            f"- No pudimos leer {place}: {r['error']}. Revisen que los títulos de las columnas "
            "sean los de siempre."
        )
    for row in problems:
        what, todo = _what(row)
        lines.append(f"- {_place(row)}: {what}. {todo}")
    if days > deadline:
        lines.append(
            f"- Los datos llegaron el {received:%d/%m/%Y}, {days} días después del cierre del "
            f"mes. El plazo es de {deadline} días."
        )
    lines += ["", "## Cómo mandarlo la próxima vez", ""]
    codes = {str(r["motivo_codigo"]) for r in problems}
    lines += [f"- {tip}" for tip in _tips(formats, codes, quality)]
    lines.append("")

    reports_dir.mkdir(parents=True, exist_ok=True)
    markdown = reports_dir / f"{base}.md"
    markdown.write_text("\n".join(lines), encoding="utf-8")
    excel = reports_dir / excel_name
    _write_excel(excel, problems)
    return QualityReport(markdown, excel, periodo, to_fix)


def _write_excel(path: Path, problems: list[dict[str, object]]) -> None:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Filas a corregir"
    headers = ["Archivo", "Hoja", "Fila", "Columna", "Valor recibido", "Qué pasa", "Qué hacer"]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in problems:
        what, todo = _what(row)
        ws.append(
            [
                _file_name(str(row["_source_file"])),
                str(row["_source_sheet"] or ""),
                int(str(row["_source_row"])),
                str(row["columna_origen"] or ""),
                _shown(row["valor_recibido"]),
                what[:1].upper() + what[1:],
                todo,
            ]
        )
    widths = [34, 16, 8, 18, 18, 60, 60]
    for column, width in zip("ABCDEFG", widths, strict=True):
        ws.column_dimensions[column].width = width
    for line in ws.iter_rows(min_row=2):
        for cell in line:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    wb.save(path)
