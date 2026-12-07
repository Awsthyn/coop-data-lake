"""Read a landing file into raw tables, without renaming or cleaning anything (ADR-007).

- CSV: the file's own header; every value as the text it was; `_source_row` is the physical line.
- Excel: every non-empty row of every sheet, titles and totals included, with columns named by
  their Excel letter; `_source_row` is the Excel row number. Finding the header is silver's job.
- JSON: each record of the array as-is (nested objects become structs, leaves become text);
  `_source_row` is the 1-based position in the array.
"""

import csv
import io
import json
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path
from typing import cast

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from lake import arrow

SOURCE_ROW = "_source_row"
CSV_DELIMITERS = (";", ",", "\t", "|")
SNIFF_LINES = 50


class UnreadableFileError(ValueError):
    """The file cannot be read as its extension says."""


@dataclass
class RawTable:
    """Rows of one entity (or one sheet / array) before lineage columns are added."""

    table: arrow.Table  # data columns as text (or structs of text) + _source_row
    hoja: str | None = None  # Excel sheet or JSON array key
    meta: dict[str, str] = field(default_factory=lambda: {})


# --- CSV -----------------------------------------------------------------------------------


def detect_encoding(data: bytes) -> str:
    """UTF-8 (with or without BOM) if it decodes; otherwise Latin-1, which never fails."""
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return "latin-1"
    return "utf-8-sig" if data.startswith(b"\xef\xbb\xbf") else "utf-8"


def detect_delimiter(text: str) -> str:
    """The candidate that splits the first lines into the same number (> 1) of fields."""
    sample = [line for line in text.splitlines()[:SNIFF_LINES] if line.strip()]
    best = ""
    best_fields = 1
    for candidate in CSV_DELIMITERS:
        widths = {len(row) for row in csv.reader(sample, delimiter=candidate)}
        if len(widths) == 1 and (fields := widths.pop()) > best_fields:
            best, best_fields = candidate, fields
    if not best:
        raise UnreadableFileError("no se pudo detectar el separador del CSV")
    return best


def _unique_names(header: list[str]) -> list[str]:
    names: list[str] = []
    for index, raw in enumerate(header, start=1):
        name = raw if raw else f"columna_{index}"
        candidate, suffix = name, 2
        while candidate in names:
            candidate, suffix = f"{name}_{suffix}", suffix + 1
        names.append(candidate)
    return names


def read_csv(path: Path) -> RawTable:
    data = path.read_bytes()
    encoding = detect_encoding(data)
    text = data.decode(encoding)
    delimiter = detect_delimiter(text)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    header: list[str] | None = None
    rows: list[list[str]] = []
    lines: list[int] = []
    previous_end = 0
    for record in reader:
        start = previous_end + 1
        previous_end = reader.line_num
        if not record or all(value == "" for value in record):
            continue
        if header is None:
            header = record
            continue
        rows.append(record)
        lines.append(start)
    if header is None:
        raise UnreadableFileError("el CSV está vacío")
    names = _unique_names(header)
    width = len(names)
    columns: dict[str, list[str | None]] = {name: [] for name in names}
    extra = 0
    for record in rows:
        extra = max(extra, len(record) - width)
    for i in range(extra):
        columns[f"columna_extra_{i + 1}"] = []
    keys = list(columns)
    for record in rows:
        for position, key in enumerate(keys):
            columns[key].append(record[position] if position < len(record) else None)
    meta = {"codificacion": encoding, "separador": delimiter}
    return RawTable(arrow.text_table(columns, lines), meta=meta)


# --- Excel ---------------------------------------------------------------------------------


def cell_text(value: object) -> str | None:
    """A cell value as text, keeping what kind of value it was readable (dates as ISO)."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    return str(value)


def read_excel(path: Path) -> list[RawTable]:
    try:
        workbook = load_workbook(path, data_only=True)
    except Exception as exc:  # openpyxl raises several types for a damaged file
        raise UnreadableFileError(f"no se pudo abrir la planilla: {exc}") from exc
    tables: list[RawTable] = []
    for sheet in workbook.worksheets:
        width = sheet.max_column
        letters = [get_column_letter(i) for i in range(1, width + 1)]
        columns: dict[str, list[str | None]] = {letter: [] for letter in letters}
        rows: list[int] = []
        for number, values in enumerate(
            sheet.iter_rows(min_row=1, max_row=sheet.max_row, max_col=width, values_only=True),
            start=1,
        ):
            texts = [cell_text(v) for v in values]
            if all(t is None or t.strip() == "" for t in texts):
                continue
            for letter, text in zip(letters, texts, strict=True):
                columns[letter].append(text)
            rows.append(number)
        tables.append(RawTable(arrow.text_table(columns, rows), hoja=sheet.title))
    return tables


# --- JSON ----------------------------------------------------------------------------------


def _as_dict(value: object) -> dict[str, object] | None:
    return cast("dict[str, object]", value) if isinstance(value, dict) else None


def _as_list(value: object) -> list[object] | None:
    return cast("list[object]", value) if isinstance(value, list) else None


def as_text(value: object) -> object:
    """Leaves to text, keeping the nesting: {'a': 1.5, 'b': [2]} -> {'a': '1.5', 'b': ['2']}."""
    if value is None or isinstance(value, str):
        return value
    if (mapping := _as_dict(value)) is not None:
        return {str(k): as_text(v) for k, v in mapping.items()}
    if (items := _as_list(value)) is not None:
        return [as_text(v) for v in items]
    return json.dumps(value)


def find_path(payload: object, dotted: str) -> object:
    """Value at a dotted path inside nested objects, or None."""
    current = payload
    for key in dotted.split("."):
        mapping = _as_dict(current)
        if mapping is None or key not in mapping:
            return None
        current = mapping[key]
    return current


def read_json(path: Path, array_key: str | None) -> tuple[RawTable, object]:
    """The records of the file and the parsed payload (for envelope fields like the period)."""
    try:
        payload: object = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UnreadableFileError(f"JSON inválido: {exc}") from exc
    key: str | None = None
    envelope = _as_dict(payload)
    if envelope is not None:
        key = array_key or _only_array_key(envelope)
        records = _as_list(envelope.get(key))
    else:
        records = _as_list(payload)
    if records is None:
        raise UnreadableFileError(f"no hay un arreglo de registros en '{key}'")
    rows: list[dict[str, object]] = []
    for position, record in enumerate(records, start=1):
        mapping = _as_dict(record)
        if mapping is None:
            raise UnreadableFileError(f"el registro {position} no es un objeto")
        rows.append({str(k): as_text(v) for k, v in mapping.items()})
    table = arrow.records_table(rows, range(1, len(rows) + 1))
    return RawTable(table, hoja=key), payload


def _only_array_key(payload: dict[str, object]) -> str:
    keys = [k for k, v in payload.items() if isinstance(v, list)]
    if len(keys) != 1:
        raise UnreadableFileError("no se sabe qué arreglo del JSON tiene los registros")
    return keys[0]
