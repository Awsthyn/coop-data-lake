"""What the mapping assistant reads from bronze: one source table per kind of file and sheet.

A source table groups the batches of files that differ only in the period (ASOC_202604.csv and
ASOC_202605.csv; "Planilla Abril 2026.xlsx" and "Planilla Mayo 2026 - CORREGIDA.xlsx", sheet
Recepciones). The assistant sees each table's column names and the first `SAMPLE_ROWS` rows of
its most recent batch, nothing else (ADR-004). The file pattern of each table is derived here,
deterministically, so the AI never writes regular expressions for file names.
"""

import json
import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import cast

from lake.ingest import MONTHS, catalog
from lake.paths import LakePaths
from lake.transform import SOURCE_LINEAGE, Batch, current_batches, read_records

SAMPLE_ROWS = 20
CORRECTED = re.compile(r" - CORREGIDA(?=\.[^.]+$)", re.IGNORECASE)
DASHED_PERIOD = re.compile(r"20\d{2}-(0[1-9]|1[0-2])(?!\d)")
COMPACT_PERIOD = re.compile(r"(?<!\d)20\d{2}(0[1-9]|1[0-2])(?!\d)")
MONTH_YEAR = re.compile(
    r"(?P<mes>" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r") (?P<anio>20\d{2})",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class FileFamily:
    """Files that differ only in the period: a readable name and the contract's `patron`."""

    nombre: str
    patron: str
    formato_periodo: str | None = None


def file_family(file_name: str) -> FileFamily:
    """Generalize a file name over its period (and the " - CORREGIDA" of a re-sent file)."""
    match = CORRECTED.search(file_name)
    base = file_name if match is None else file_name[: match.start()] + file_name[match.end() :]
    stem, dot, extension = base.rpartition(".")
    if not dot:
        stem, extension = base, ""
    tail = r"( - CORREGIDA)?" + (re.escape("." + extension) if extension else "")
    for regex, group, label, fmt in (
        (DASHED_PERIOD, r"(?P<periodo>\d{4}-\d{2})", "AAAA-MM", "%Y-%m"),
        (COMPACT_PERIOD, r"(?P<periodo>\d{6})", "AAAAMM", "%Y%m"),
        (MONTH_YEAR, r"(?P<mes>[A-Za-zñÑáéíóú]+) (?P<anio>\d{4})", "<mes> <año>", None),
    ):
        found = regex.search(stem)
        if found is not None:
            before, after = stem[: found.start()], stem[found.end() :]
            return FileFamily(
                nombre=f"{before}{label}{after}{dot}{extension}",
                patron=f"^{re.escape(before)}{group}{re.escape(after)}{tail}$",
                formato_periodo=fmt,
            )
    return FileFamily(nombre=base, patron=f"^{re.escape(stem)}{tail}$")


@dataclass(frozen=True)
class SourceTable:
    """One kind of source table and the sample of it that the AI is allowed to see."""

    tabla: str  # id the AI answers with: file family, plus " / <sheet>" for Excel
    formato: str  # csv | xlsx | json
    familia: FileFamily
    hoja: str | None  # Excel sheet or JSON array key
    archivos: tuple[str, ...]  # file names in bronze for this table
    batch: Batch  # the most recent batch: the sample comes from it
    filas_lote: int  # rows of that batch (the AI never sees more than SAMPLE_ROWS of them)
    columnas: list[str]  # CSV: header; Excel: column letters; JSON: fields of the sample
    muestra: list[dict[str, object]]  # the first SAMPLE_ROWS rows, with their row number

    @property
    def es_json(self) -> bool:
        return self.formato == "json"


def _sample_row(record: dict[str, object]) -> dict[str, object]:
    values = {k: v for k, v in record.items() if k not in SOURCE_LINEAGE}
    return {"fila": record["_source_row"], **values}


def _columns(records: list[dict[str, object]]) -> list[str]:
    names: dict[str, None] = {}
    for record in records:
        for key in record:
            if key not in SOURCE_LINEAGE:
                names[key] = None
    return list(names)


def source_tables(paths: LakePaths, cooperativa: str) -> list[SourceTable]:
    """The current bronze batches of a cooperative, grouped into source tables."""
    con = catalog.connect(paths)
    try:
        batches = [b for b in current_batches(con) if b.cooperativa == cooperativa]
    finally:
        con.close()
    groups: dict[tuple[str, str | None], list[Batch]] = {}
    for batch in batches:
        family = file_family(PurePosixPath(batch.archivo).name)
        groups.setdefault((family.nombre, batch.hoja), []).append(batch)
    tables: list[SourceTable] = []
    for (family_name, hoja), members in sorted(
        groups.items(), key=lambda g: (g[0][0], g[0][1] or "")
    ):
        latest = max(members, key=lambda b: (b.recibido_el, b.batch_id))
        records = read_records(paths, latest)
        records.sort(key=lambda r: int(cast("int", r["_source_row"])))
        sample = records[:SAMPLE_ROWS]
        tabla = family_name if latest.formato != "xlsx" else f"{family_name} / {hoja}"
        tables.append(
            SourceTable(
                tabla=tabla,
                formato=latest.formato,
                familia=file_family(PurePosixPath(latest.archivo).name),
                hoja=hoja,
                archivos=tuple(sorted({PurePosixPath(b.archivo).name for b in members})),
                batch=latest,
                filas_lote=len(records),
                columnas=_columns(sample),
                muestra=[_sample_row(r) for r in sample],
            )
        )
    return tables


def sample_json(table: SourceTable) -> str:
    """The sample as compact JSON lines, one row per line (what goes into the prompt)."""
    return "\n".join(
        json.dumps(row, ensure_ascii=False, default=str, separators=(",", ":"))
        for row in table.muestra
    )
