"""Helpers shared by the per-cooperative writers."""

import re
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from lake.generator.model import AnswerRow, Asociado, Coop, Row
from lake.generator.simulate import period_bounds

# Fixed timestamp for files inside .xlsx archives, so the same seed gives the same bytes.
ZIP_EPOCH = (2026, 1, 1, 0, 0, 0)
MODIFIED_RE = re.compile(rb"(<dcterms:modified[^>]*>)[^<]*(</dcterms:modified>)")


@dataclass
class WriteResult:
    files: list[Path] = field(default_factory=lambda: [])
    answers: list[AnswerRow] = field(default_factory=lambda: [])


def thousands(value: int | Decimal, decimals: int = 0) -> str:
    """Argentine number format: 1.234.567,89."""
    text = f"{value:,.{decimals}f}"
    return text.replace(",", "_").replace(".", ",").replace("_", ".")


def relative(path: Path, landing: Path) -> str:
    return path.relative_to(landing).as_posix()


@dataclass(frozen=True)
class Context:
    """Where a cooperative's period is being written."""

    coop: Coop
    periodo: str
    landing: Path


def collect[T](
    result: WriteResult,
    rows: Sequence[Row[T]],
    ctx: Context,
    path: Path,
    entidad: str,
    first_row: int,
    hoja: str = "",
    only_ids: set[str] | None = None,
) -> None:
    """Add an answer-key row for every planted row, given the source row of the first record.

    `only_ids` restricts member rows to the ones that appear for the first time in this file.
    """
    for offset, row in enumerate(rows):
        if row.planted is None:
            continue
        rec: object = row.rec
        if only_ids is not None and isinstance(rec, Asociado) and rec.asociado_id not in only_ids:
            continue
        result.answers.append(
            AnswerRow(
                cooperativa=ctx.coop.code,
                periodo=ctx.periodo,
                archivo=relative(path, ctx.landing),
                hoja=hoja,
                fila_origen=first_row + offset,
                entidad=entidad,
                tipo=row.planted.tipo,
                codigo=row.planted.codigo,
                detalle=row.planted.detalle,
            )
        )
    if path not in result.files:
        result.files.append(path)


def members_snapshot(coop: Coop, periodo: str) -> list[Row[Asociado]]:
    """Members registered by the end of the period, in registration order."""
    _, end = period_bounds(periodo)
    return [row for row in coop.asociados if row.rec.fecha_alta <= end]


def new_member_ids(coop: Coop, periodo: str, index: int) -> set[str]:
    """Ids that appear in this period's member list and not in the previous one."""
    current = {row.rec.asociado_id for row in members_snapshot(coop, periodo)}
    if index == 0:
        return current
    previous = {
        row.rec.asociado_id for row in members_snapshot(coop, coop.periods[index - 1].periodo)
    }
    return current - previous


def month_name(periodo: str) -> str:
    months = (
        "enero", "febrero", "marzo", "abril", "mayo", "junio",
        "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
    )  # fmt: skip
    return months[int(periodo[5:]) - 1]


def write_text(
    path: Path, text: str, encoding: str, newline: str = "\n", bom: bool = False
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = text.replace("\n", newline).encode(encoding)
    if bom:
        data = b"\xef\xbb\xbf" + data
    path.write_bytes(data)


def normalize_zip(path: Path) -> None:
    """Rewrite a zip archive with fixed timestamps and member order (deterministic bytes)."""
    with zipfile.ZipFile(path) as source:
        members = [(info.filename, source.read(info.filename)) for info in source.infolist()]
    # openpyxl stamps the save time as "modified"; pin it to the fixed epoch.
    members = [
        (name, MODIFIED_RE.sub(rb"\g<1>2026-01-01T00:00:00Z\g<2>", data))
        if name == "docProps/core.xml"
        else (name, data)
        for name, data in members
    ]
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as target:
        for name, data in members:
            info = zipfile.ZipInfo(name, date_time=ZIP_EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            target.writestr(info, data)


def iso(day: date) -> str:
    return day.isoformat()
