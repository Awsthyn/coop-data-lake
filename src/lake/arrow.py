"""Thin typed wrappers over pyarrow.

pyarrow-stubs leave several return types partially unknown, which pyright strict rejects at
every call site. The relaxation is confined to this file; everything else uses these helpers.
"""
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false

from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import pyarrow as pa
import pyarrow.parquet as pq

Table = pa.Table


def text_table(columns: Mapping[str, Sequence[str | None]], source_rows: Sequence[int]) -> pa.Table:
    """A table of text columns plus `_source_row`."""
    arrays: dict[str, Any] = {
        name: pa.array(list(values), type=pa.string()) for name, values in columns.items()
    }
    arrays["_source_row"] = pa.array(list(source_rows), type=pa.int64())
    return pa.table(arrays)


def _text_type(arrow_type: pa.DataType) -> pa.DataType:
    """Same nesting, with null-typed leaves (always missing) turned into text."""
    if pa.types.is_null(arrow_type):
        return pa.string()
    if pa.types.is_struct(arrow_type):
        fields = [arrow_type.field(i) for i in range(arrow_type.num_fields)]
        return pa.struct([pa.field(f.name, _text_type(f.type)) for f in fields])
    if pa.types.is_list(arrow_type):
        return pa.list_(_text_type(arrow_type.value_type))
    return arrow_type


def records_table(records: Sequence[dict[str, object]], source_rows: Sequence[int]) -> pa.Table:
    """A table from records whose leaves are already text; nested dicts become structs."""
    if not records:
        return pa.table({"_source_row": pa.array([], type=pa.int64())})
    table = pa.Table.from_pylist(list(records))
    schema = pa.schema([pa.field(f.name, _text_type(f.type)) for f in table.schema])
    table = table.cast(schema)
    return table.append_column("_source_row", pa.array(list(source_rows), type=pa.int64()))


def with_lineage(table: pa.Table, batch_id: str, source: str, ingested: datetime) -> pa.Table:
    """Data columns, then _batch_id, _source_file, _source_row and _ingested_at."""
    rows = table.num_rows
    source_row = table.column("_source_row")
    table = table.drop_columns(["_source_row"])
    table = table.append_column("_batch_id", pa.array([batch_id] * rows, type=pa.string()))
    table = table.append_column("_source_file", pa.array([source] * rows, type=pa.string()))
    table = table.append_column("_source_row", source_row)
    stamps = pa.array([ingested] * rows, type=pa.timestamp("us", tz="UTC"))
    return table.append_column("_ingested_at", stamps)


ArrowKind = Literal["string", "int64", "float64", "decimal", "date", "timestamp"]
_KINDS: dict[str, pa.DataType] = {
    "string": pa.string(),
    "int64": pa.int64(),
    "float64": pa.float64(),
    "decimal": pa.decimal128(18, 4),
    "date": pa.date32(),
    "timestamp": pa.timestamp("us"),
}


def typed_table(
    rows: Sequence[Mapping[str, object]], schema: Sequence[tuple[str, ArrowKind]]
) -> pa.Table:
    """A table with exactly these columns and types (missing keys become nulls)."""
    fields = [pa.field(name, _KINDS[kind]) for name, kind in schema]
    columns = {
        name: pa.array([row.get(name) for row in rows], type=_KINDS[kind]) for name, kind in schema
    }
    return pa.table(columns, schema=pa.schema(fields))


def write_parquet(table: pa.Table, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, path)


def read_parquet(path: Path) -> pa.Table:
    return pq.read_table(path)


def num_rows(table: pa.Table) -> int:
    return int(table.num_rows)


def column_names(table: pa.Table) -> list[str]:
    return [str(name) for name in table.column_names]


def to_records(table: pa.Table) -> list[dict[str, object]]:
    return list(table.to_pylist())
