"""bronze -> silver: apply each cooperative's contract to its current batches.

For every batch that is not replaced and whose entity the contract maps:

1. Find the data rows (below the header in a sheet; one row per list item when `expandir`).
2. Skip rows the contract ignores (totals, footers) and blank rows.
3. Read each common column from its source, apply the contract's transformations, type it with
   the common format and check its rules. The first failure sends the row to quarantine.
4. Rows identical to an earlier one in the same batch go to quarantine as duplicates.

Valid rows go to silver/<entidad>.parquet and the rest to silver/quarantine/<entidad>.parquet,
both with the lineage of the bronze row (_batch_id, _source_file, _source_sheet, _source_row).
A contract that does not match the file (a missing column, a header that is not there) marks
that batch `con_errores` with a message; other batches and cooperatives go on.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import cast

import duckdb

from lake import arrow
from lake.config import ConfigError
from lake.contracts import (
    CANONICAL_ENTITIES,
    CONTRACTS_DIR,
    UNCLASSIFIED,
    CanonicalEntity,
    ColumnMapping,
    Contract,
    EntityMapping,
    load_contract,
)
from lake.ingest import catalog
from lake.paths import LakePaths
from lake.quality.reasons import REASONS, ReasonCode
from lake.quality.schema import (
    CanonicalSchema,
    Column,
    InvalidValueError,
    References,
    Value,
    check_rules,
    parse_typed,
)
from lake.transform.ops import apply_all

SOURCE_LINEAGE = ("_batch_id", "_source_file", "_source_row", "_ingested_at")
LINEAGE: tuple[tuple[str, arrow.ArrowKind], ...] = (
    ("_batch_id", "string"),
    ("_source_file", "string"),
    ("_source_sheet", "string"),
    ("_source_row", "int64"),
)
ITEM_KEY = "_item"
KIND_BY_TYPE: dict[str, arrow.ArrowKind] = {
    "texto": "string",
    "cuit": "string",
    "ctg": "string",
    "grano": "string",
    "campania": "string",
    "entero": "int64",
    "decimal": "decimal",
    "fecha": "date",
}
QUARANTINE_SCHEMA: tuple[tuple[str, arrow.ArrowKind], ...] = (
    ("cooperativa_id", "string"),
    ("motivo_codigo", "string"),
    ("motivo", "string"),
    ("columna", "string"),
    ("columna_origen", "string"),
    ("valor_recibido", "string"),
    ("detalle", "string"),
    ("periodo_declarado", "string"),
    ("fila_origen", "string"),
    *LINEAGE,
)


class MappingMismatchError(ValueError):
    """The contract does not match the file: the batch is marked `con_errores`."""


@dataclass(frozen=True)
class Batch:
    batch_id: str
    cooperativa: str
    entidad: str
    archivo: str
    hoja: str | None
    formato: str
    periodo: str | None
    parquet: str
    recibido_el: datetime


@dataclass
class BatchResult:
    batch: Batch
    error: str | None = None
    filas_bronze: int = 0
    filas_previas: int = 0  # title rows and the header itself
    filas_ignoradas: int = 0  # totals, footers, blank rows
    filas_evaluadas: int = 0
    celdas_obligatorias: int = 0
    celdas_completas: int = 0
    duplicadas: int = 0
    valid: list[dict[str, object]] = field(default_factory=lambda: [])
    quarantine: list[dict[str, object]] = field(default_factory=lambda: [])


@dataclass
class BuildReport:
    results: list[BatchResult] = field(default_factory=lambda: [])
    sin_contrato: dict[str, int] = field(default_factory=lambda: {})  # coop -> batches
    sin_mapeo: dict[str, list[str]] = field(default_factory=lambda: {})  # coop -> entities
    errores_contrato: dict[str, str] = field(default_factory=lambda: {})  # coop -> message


@dataclass
class SourceRow:
    """One data row of a batch, keyed by source column (or JSON field), before mapping."""

    number: int
    values: dict[str, object]


@dataclass
class SourceRows:
    rows: list[SourceRow]
    names: list[str]  # source columns as the file names them
    previas: int = 0  # title rows and the header itself


# --- reading the bronze rows of a batch ----------------------------------------------------


def _text(value: object) -> str | None:
    """A bronze value as text; empty or blank becomes None."""
    if value is None:
        return None
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return None if text.strip() == "" else text


def _lookup(values: dict[str, object], path: str) -> tuple[bool, object]:
    """(found, value) for a dotted path inside nested dicts."""
    found, current = True, cast("object", values)
    for key in path.split("."):
        found, current = _child(current, key)
        if not found:
            return False, None
    return found, current


def _child(node: object, key: str) -> tuple[bool, object]:
    if not isinstance(node, dict):
        return False, None
    mapping = cast("dict[str, object]", node)
    return (key in mapping), mapping.get(key)


def _sheet_rows(
    records: list[dict[str, object]], mapping: EntityMapping, batch: Batch
) -> SourceRows:
    """Data rows below the header, keyed by header text, and the header names."""
    header_row = mapping.encabezado_fila
    if header_row is None:
        raise MappingMismatchError(
            "el contrato no indica en qué fila está el encabezado (encabezado_fila)"
        )
    header = next((r for r in records if r["_source_row"] == header_row), None)
    if header is None:
        raise MappingMismatchError(
            f"no hay encabezado en la fila {header_row} de la hoja {batch.hoja}"
        )
    names = {
        letter: text.strip()
        for letter, value in header.items()
        if letter not in SOURCE_LINEAGE and (text := _text(value)) is not None
    }
    rows: list[SourceRow] = []
    previas = 0
    for record in records:
        number = int(cast("int", record["_source_row"]))
        if number <= header_row:
            previas += 1
            continue
        rows.append(SourceRow(number, {name: record.get(letter) for letter, name in names.items()}))
    return SourceRows(rows, list(names.values()), previas)


def _flat_rows(records: list[dict[str, object]]) -> SourceRows:
    rows = [
        SourceRow(
            int(cast("int", r["_source_row"])),
            {k: v for k, v in r.items() if k not in SOURCE_LINEAGE},
        )
        for r in records
    ]
    names = [k for k in (records[0] if records else {}) if k not in SOURCE_LINEAGE]
    return SourceRows(rows, names)


def _expand(rows: list[SourceRow], key: str) -> list[SourceRow]:
    """One row per element of the list at `key` (the record repeated, `_item` = position)."""
    expanded: list[SourceRow] = []
    for row in rows:
        items = row.values.get(key)
        elements = cast("list[object]", items) if isinstance(items, list) else []
        if not elements:
            expanded.append(SourceRow(row.number, {**row.values, key: None, ITEM_KEY: None}))
        for position, element in enumerate(elements, start=1):
            values = {**row.values, key: element, ITEM_KEY: str(position)}
            expanded.append(SourceRow(row.number, values))
    return expanded


def read_source_rows(
    batch: Batch, records: list[dict[str, object]], mapping: EntityMapping
) -> SourceRows:
    """The data rows of a batch as the mapping sees them (header applied, lists expanded)."""
    is_sheet = batch.formato == "xlsx"
    found = _sheet_rows(records, mapping, batch) if is_sheet else _flat_rows(records)
    if mapping.expandir:
        found.rows = _expand(found.rows, mapping.expandir)
    return found


def raw_value(column: ColumnMapping, values: dict[str, object]) -> str | None:
    """The source text a common column starts from, before its transformations."""
    return _raw(column, values)


def _check_sources(
    mapping: EntityMapping, rows: list[SourceRow], names: list[str], is_json: bool
) -> None:
    """Every source column the contract names exists in the file."""
    wanted: list[str] = []
    for column in mapping.columnas.values():
        wanted.extend(column.sources)
    wanted.extend(rule.columna for rule in mapping.ignorar_filas)
    if is_json:
        if not rows:
            return
        missing = [
            p for p in dict.fromkeys(wanted) if not any(_lookup(r.values, p)[0] for r in rows)
        ]
    else:
        missing = [n for n in dict.fromkeys(wanted) if n not in names]
    if missing:
        listed = ", ".join(f"'{m}'" for m in missing)
        present = ", ".join(f"'{n}'" for n in names) or "ninguna"
        what = "el campo" if is_json else "la columna"
        plural = "n" if len(missing) > 1 else ""
        raise MappingMismatchError(
            f"falta{plural} {what}{'s' if plural else ''} esperada{'s' if plural else ''} "
            f"{listed} (el archivo tiene: {present})"
        )


def _raw(column: ColumnMapping, values: dict[str, object]) -> str | None:
    if column.concat is not None:
        parts = [_text(values.get(p)) for p in column.concat.partes]
        if all(p is None for p in parts):
            return None
        return column.concat.separador.join(p or "" for p in parts)
    if column.json_path is not None:
        return _text(_lookup(values, column.json_path)[1])
    return _text(values.get(column.desde or ""))


# --- one batch -----------------------------------------------------------------------------


def _period_bounds(periodo: str | None) -> tuple[date, date] | None:
    if periodo is None:
        return None
    start = date.fromisoformat(f"{periodo}-01")
    following = date(start.year + start.month // 12, start.month % 12 + 1, 1)
    return start, date.fromordinal(following.toordinal() - 1)


def _quarantine_row(
    batch: Batch,
    row: SourceRow,
    code: ReasonCode,
    detail: str,
    column: str | None,
    origin: str | None,
    received: str | None,
) -> dict[str, object]:
    return {
        "cooperativa_id": batch.cooperativa,
        "motivo_codigo": code,
        "motivo": REASONS[code].texto,
        "columna": column,
        "columna_origen": origin,
        "valor_recibido": received,
        "detalle": detail,
        "periodo_declarado": batch.periodo,
        "fila_origen": json.dumps(row.values, ensure_ascii=False, default=str),
        **_lineage(batch, row),
    }


def _lineage(batch: Batch, row: SourceRow) -> dict[str, object]:
    return {
        "_batch_id": batch.batch_id,
        "_source_file": batch.archivo,
        "_source_sheet": batch.hoja,
        "_source_row": row.number,
    }


def transform_batch(
    batch: Batch,
    records: list[dict[str, object]],
    mapping: EntityMapping,
    schema: CanonicalSchema,
    refs: References,
) -> BatchResult:
    """Apply one entity mapping to the bronze rows of one batch."""
    result = BatchResult(batch, filas_bronze=len(records))
    is_json = batch.formato == "json"
    found = read_source_rows(batch, records, mapping)
    result.filas_previas = found.previas
    rows = found.rows
    _check_sources(mapping, rows, found.names, is_json)

    columns: list[tuple[Column, ColumnMapping]] = [
        (column, mapping.columnas[column.nombre])
        for column in schema.columnas
        if column.nombre in mapping.columnas
    ]
    period = _period_bounds(batch.periodo)
    previous: dict[str, str | None] = {}
    seen: dict[tuple[object, ...], int] = {}
    for row in rows:
        if any(
            (_text(row.values.get(rule.columna)) or "").strip().startswith(rule.empieza_con)
            for rule in mapping.ignorar_filas
        ):
            result.filas_ignoradas += 1
            continue
        raws = {column.nombre: _raw(source, row.values) for column, source in columns}
        if all(value is None for value in raws.values()):
            result.filas_ignoradas += 1
            continue
        for column, source in columns:
            if source.fills_down:
                if raws[column.nombre] is None:
                    raws[column.nombre] = previous.get(column.nombre)
                previous[column.nombre] = raws[column.nombre]
        result.filas_evaluadas += 1
        result.celdas_obligatorias += len(schema.required)
        result.celdas_completas += sum(1 for name in schema.required if raws.get(name) is not None)

        typed: dict[str, Value | None] = {}
        failure: dict[str, object] | None = None
        for column, source in columns:
            raw = raws[column.nombre]
            origin = " + ".join(source.sources)
            try:
                text = apply_all(source.transformaciones, raw)
                if text is None:
                    if column.obligatoria:
                        raise InvalidValueError("campo_obligatorio_vacio", origin)
                    typed[column.nombre] = None
                    continue
                value = parse_typed(column, text, refs)
                check_rules(column, value, period)
            except InvalidValueError as exc:
                failure = _quarantine_row(
                    batch, row, exc.code, exc.detail, column.nombre, origin, raw
                )
                break
            typed[column.nombre] = value
        if failure is not None:
            result.quarantine.append(failure)
            continue
        key = tuple(typed.get(c.nombre) for c in schema.columnas)
        if key in seen:
            result.duplicadas += 1
            result.quarantine.append(
                _quarantine_row(batch, row, "fila_duplicada", str(seen[key]), None, None, None)
            )
            continue
        seen[key] = row.number
        result.valid.append(
            {
                "cooperativa_id": batch.cooperativa,
                **typed,
                "periodo_declarado": batch.periodo,
                **_lineage(batch, row),
            }
        )
    return result


# --- whole build ---------------------------------------------------------------------------


def check_contract(contract: Contract, schemas: dict[CanonicalEntity, CanonicalSchema]) -> None:
    """Every mapped column exists in the common format and every required one is mapped."""
    problems: list[str] = []
    for entity, mapping in contract.entidades.items():
        schema = schemas[entity]
        known = {c.nombre for c in schema.columnas}
        unknown = sorted(set(mapping.columnas) - known)
        missing = [name for name in schema.required if name not in mapping.columnas]
        if unknown:
            problems.append(f"{entity}: columnas que no existen en el formato común: {unknown}")
        if missing:
            problems.append(f"{entity}: faltan columnas obligatorias: {missing}")
    if problems:
        raise ConfigError(
            f"el contrato de {contract.cooperativa} no coincide con el formato común:\n  - "
            + "\n  - ".join(problems)
        )


def current_batches(con: duckdb.DuckDBPyConnection) -> list[Batch]:
    """Batches that are not replaced and were written to bronze."""
    found = catalog.rows(
        con,
        "SELECT batch_id, cooperativa, entidad, archivo, hoja, formato, periodo_declarado, "
        "parquet, recibido_el FROM batches "
        "WHERE parquet IS NOT NULL AND estado IN ('procesado', 'con_errores') "
        "ORDER BY cooperativa, batch_id",
    )
    return [
        Batch(
            str(b), str(c), str(e), str(a), None if h is None else str(h), str(f),
            None if p is None else str(p), str(q), r,
        )
        for b, c, e, a, h, f, p, q, r in found
    ]  # fmt: skip


def classify(batch: Batch, contract: Contract, *, by_contract_only: bool = False) -> Batch:
    """The batch with its entity.

    A batch ingested without contract (`sin_clasificar`) takes the entity the contract gives
    its file name and sheet; any other batch keeps its own. With `by_contract_only` (a dry-run
    of a proposed contract) every batch takes the contract's entity, or `sin_clasificar`.
    """
    if batch.entidad != UNCLASSIFIED and not by_contract_only:
        return batch
    found = contract.rule_for(PurePosixPath(batch.archivo).name)
    rule = None if found is None else found[0]
    entity = None if rule is None else rule.entidad or (rule.hojas or {}).get(batch.hoja or "")
    if entity is None:
        return replace(batch, entidad=UNCLASSIFIED) if by_contract_only else batch
    return replace(batch, entidad=entity)


def read_records(paths: LakePaths, batch: Batch) -> list[dict[str, object]]:
    return arrow.to_records(arrow.read_parquet(paths.data_dir / batch.parquet))


def silver_schema(schema: CanonicalSchema) -> list[tuple[str, arrow.ArrowKind]]:
    return [
        ("cooperativa_id", "string"),
        *((c.nombre, KIND_BY_TYPE[c.tipo]) for c in schema.columnas),
        ("periodo_declarado", "string"),
        *LINEAGE,
    ]


def build_silver(
    paths: LakePaths,
    schemas: dict[CanonicalEntity, CanonicalSchema],
    refs: References,
    contracts_dir: Path = CONTRACTS_DIR,
) -> BuildReport:
    """Rebuild silver and quarantine from the current bronze batches."""
    report = BuildReport()
    con = catalog.connect(paths)
    try:
        batches = current_batches(con)
        contracts: dict[str, Contract | None] = {}
        for coop in sorted({b.cooperativa for b in batches}):
            try:
                contract = load_contract(coop, contracts_dir)
                if contract is not None:
                    check_contract(contract, schemas)
            except ConfigError as exc:
                report.errores_contrato[coop] = str(exc)
                contract = None
            contracts[coop] = contract
        for stored in batches:
            contract = contracts[stored.cooperativa]
            batch = stored if contract is None else classify(stored, contract)
            if contract is None:
                if batch.cooperativa not in report.errores_contrato:
                    report.sin_contrato[batch.cooperativa] = (
                        report.sin_contrato.get(batch.cooperativa, 0) + 1
                    )
                continue
            entity = cast("CanonicalEntity", batch.entidad)
            mapping = contract.entidades.get(entity) if entity in CANONICAL_ENTITIES else None
            if mapping is None:
                unmapped = report.sin_mapeo.setdefault(batch.cooperativa, [])
                if batch.entidad not in unmapped:
                    unmapped.append(batch.entidad)
                continue
            records = read_records(paths, batch)
            try:
                result = transform_batch(batch, records, mapping, schemas[entity], refs)
            except MappingMismatchError as exc:
                result = BatchResult(batch, error=str(exc), filas_bronze=len(records))
            report.results.append(result)
            con.execute(
                "UPDATE batches SET estado = ?, error = ? WHERE batch_id = ?",
                [
                    "con_errores" if result.error else "procesado",
                    result.error,
                    batch.batch_id,
                ],
            )
        _write(paths, schemas, report.results)
    finally:
        con.close()
    return report


def _write(
    paths: LakePaths,
    schemas: dict[CanonicalEntity, CanonicalSchema],
    results: Sequence[BatchResult],
) -> None:
    for entity in CANONICAL_ENTITIES:
        valid = [row for r in results if r.batch.entidad == entity for row in r.valid]
        quarantined = [row for r in results if r.batch.entidad == entity for row in r.quarantine]
        arrow.write_parquet(
            arrow.typed_table(valid, silver_schema(schemas[entity])),
            paths.silver / f"{entity}.parquet",
        )
        arrow.write_parquet(
            arrow.typed_table(quarantined, QUARANTINE_SCHEMA),
            paths.quarantine / f"{entity}.parquet",
        )
