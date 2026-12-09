"""`lake export-bi`: gold as CSV files that Power BI Desktop in Spanish opens without settings.

Every file is UTF-8 with BOM, separated by semicolons, with a decimal comma and no thousands
separator; dates are ISO (2026-04-30) and timestamps "2026-06-08 12:00:00", which Power Query
reads in any culture. Empty cells are missing values.

Lineage is not lost on the way out: `<modelo>_linaje.csv` has one row per source row (entidad,
_batch_id, _source_file, _source_sheet, _source_row) of each gold row that keeps a lineage list,
with that row's key: `id` for hallazgos, `clave_stock` and `clave_posicion` (built from the
model's grain). The key names differ so Power BI does not relate the wrong tables on its own.
quality_scores is per batch and already names its batch and file.
"""

import csv
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import cast

from lake import arrow
from lake.audit import FINDINGS_FILE
from lake.contracts import CONTRACTS_DIR, load_contract
from lake.paths import LakePaths
from lake.quality.scores import SCORES_FILE

EXPORT_DIR = Path("exports/powerbi")
ENCODING = "utf-8-sig"  # UTF-8 with BOM: Power BI detects it and keeps the accents
DELIMITER = ";"
LINEAGE_COLUMNS = ("entidad", "_batch_id", "_source_file", "_source_sheet", "_source_row")

Record = dict[str, object]


class ExportError(RuntimeError):
    """Gold is missing: `lake build` and `lake audit` have not run."""


@dataclass(frozen=True)
class Model:
    name: str
    file: str  # gold parquet file
    key_name: str | None = None  # rows with a lineage list are keyed by this column
    key: Callable[[Record], str] | None = None  # how to build it (None: it is already there)


def _join(*parts: object) -> str:
    return "|".join("" if p is None else str(p) for p in parts)


MODELS = (
    Model("quality_scores", SCORES_FILE),
    Model("hallazgos", FINDINGS_FILE, "id"),
    Model(
        "stock_conciliacion",
        "stock_conciliacion.parquet",
        "clave_stock",
        lambda r: _join(r["cooperativa_id"], r["planta"], r["grano"], r["periodo"]),
    ),
    Model(
        "posicion_asociado",
        "posicion_asociado.parquet",
        "clave_posicion",
        lambda r: _join(r["cooperativa_id"], r["asociado_id"], r["grano"], r["campania"]),
    ),
)


def cell(value: object) -> str:
    """A value as Power BI in Spanish reads it: 1234,5 · 2026-04-30 · empty for missing."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float | Decimal):
        exact = value if isinstance(value, Decimal) else Decimal(repr(value))
        text = format(exact.normalize(), "f")
        return text.replace(".", ",")
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _write(path: Path, columns: Sequence[str], rows: Iterable[Record]) -> int:
    count = 0
    with path.open("w", encoding=ENCODING, newline="") as handle:
        writer = csv.writer(handle, delimiter=DELIMITER, lineterminator="\r\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([cell(row.get(c)) for c in columns])
            count += 1
    return count


@dataclass
class ExportedFile:
    path: Path
    filas: int


def _cooperatives(coops: Iterable[str], contracts_dir: Path) -> list[Record]:
    rows: list[Record] = []
    for coop in sorted(set(coops)):
        contract = load_contract(coop, contracts_dir)
        rows.append(
            {
                "cooperativa_id": coop,
                "nombre": contract.nombre if contract else coop,
                "version_contrato": contract.version if contract else None,
                "contrato_aprobado_el": contract.aprobado_el if contract else None,
            }
        )
    return rows


def export_powerbi(
    paths: LakePaths, out_dir: Path = EXPORT_DIR, contracts_dir: Path = CONTRACTS_DIR
) -> list[ExportedFile]:
    """Write the gold models, their lineage and the cooperatives table to `out_dir`."""
    missing = [m.file for m in MODELS if not (paths.gold / m.file).exists()]
    if missing:
        raise ExportError(
            f"falta gold ({', '.join(missing)}): corré `lake build` y `lake audit` primero"
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[ExportedFile] = []
    coops: set[str] = set()
    for model in MODELS:
        table = arrow.read_parquet(paths.gold / model.file)
        names = [n for n in arrow.column_names(table) if n != "linaje"]
        records = arrow.to_records(table)
        coops.update(str(r["cooperativa_id"]) for r in records)
        key_name = model.key_name
        if key_name is None:
            records.sort(key=lambda r: (str(r["cooperativa_id"]), str(r["_batch_id"])))
            target = out_dir / f"{model.name}.csv"
            written.append(ExportedFile(target, _write(target, names, records)))
            continue
        build_key = model.key
        for r in records:
            if build_key is not None:
                r[key_name] = build_key(r)
            r["filas_origen"] = len(cast(list[object], r["linaje"]))
        key_column: str = key_name  # bound for the sort key below
        records.sort(key=lambda r: str(r[key_column]))
        columns = [key_name, *(n for n in names if n != key_name), "filas_origen"]
        target = out_dir / f"{model.name}.csv"
        written.append(ExportedFile(target, _write(target, columns, records)))
        lineage = [
            {key_name: r[key_name], **cast(Record, source)}
            for r in records
            for source in cast(list[object], r["linaje"])
        ]
        target = out_dir / f"{model.name}_linaje.csv"
        written.append(ExportedFile(target, _write(target, (key_name, *LINEAGE_COLUMNS), lineage)))
    target = out_dir / "cooperativas.csv"
    rows = _cooperatives(coops, contracts_dir)
    columns = ["cooperativa_id", "nombre", "version_contrato", "contrato_aprobado_el"]
    written.insert(0, ExportedFile(target, _write(target, columns, rows)))
    return written
