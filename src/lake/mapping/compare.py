"""Field-by-field comparison of a proposed contract against a hand-written one (for evals/).

Three measures, per cooperative:

- columns: share of the common columns of the entities the hand contract maps whose source
  is the same in the proposal (both without source counts as right).
- transformations: among columns with the right source, share whose transformation chain gives
  the same typed result as the hand contract's for every distinct value in bronze. This
  compares behaviour, not spelling: `strip` + `upper` and `upper` + `strip` are equal.
- categorical values: for each column the hand contract maps with `map_values`, share of the
  distinct values in bronze that the proposal turns into the same common value.

Values are read with the hand contract's header and list expansion, so a wrong header row
counts against the columns measure, not twice.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field

from lake.contracts import CanonicalEntity, ColumnMapping, Contract, MapValues
from lake.ingest import catalog
from lake.paths import LakePaths
from lake.quality.schema import CanonicalSchema, Column, InvalidValueError, References, parse_typed
from lake.transform import (
    MappingMismatchError,
    classify,
    current_batches,
    raw_value,
    read_records,
    read_source_rows,
)
from lake.transform.ops import apply_all


@dataclass
class Ratio:
    ok: int = 0
    total: int = 0

    def add(self, right: bool) -> None:
        self.ok += int(right)
        self.total += 1

    @property
    def share(self) -> float | None:
        return None if self.total == 0 else self.ok / self.total


@dataclass
class Comparison:
    cooperativa: str
    columnas: Ratio = field(default_factory=Ratio)
    transformaciones: Ratio = field(default_factory=Ratio)
    categoricos: Ratio = field(default_factory=Ratio)
    diferencias: list[str] = field(default_factory=lambda: [])


def _source(mapping: ColumnMapping | None) -> tuple[str, ...] | None:
    if mapping is None:
        return None
    kind = "concat" if mapping.concat is not None else "campo"
    return (kind, *mapping.sources)


def _outcome(mapping: ColumnMapping, column: Column, raw: str | None, refs: References) -> object:
    try:
        text = apply_all(mapping.transformaciones, raw)
        return None if text is None else parse_typed(column, text, refs)
    except InvalidValueError as exc:
        return ("cuarentena", exc.code)


def _raw_values(
    paths: LakePaths, hand: Contract, entity: CanonicalEntity
) -> dict[str, list[str | None]]:
    """Distinct raw values per common column of `entity`, read with the hand contract."""
    mapping = hand.entidades[entity]
    con = catalog.connect(paths)
    try:
        batches = [b for b in current_batches(con) if b.cooperativa == hand.cooperativa]
    finally:
        con.close()
    values: dict[str, dict[str | None, None]] = {name: {} for name in mapping.columnas}
    for stored in batches:
        batch = classify(stored, hand, by_contract_only=True)
        if batch.entidad != entity:
            continue
        try:
            rows = read_source_rows(batch, read_records(paths, batch), mapping).rows
        except MappingMismatchError:
            continue
        for row in rows:
            for name, column in mapping.columnas.items():
                values[name][raw_value(column, row.values)] = None
    return {name: list(found) for name, found in values.items()}


def _same(
    left: ColumnMapping,
    right: ColumnMapping,
    column: Column,
    raws: Iterable[str | None],
    refs: References,
) -> bool:
    if left.fills_down != right.fills_down:
        return False
    return all(_outcome(left, column, r, refs) == _outcome(right, column, r, refs) for r in raws)


def compare_contracts(
    paths: LakePaths,
    hand: Contract,
    proposed: Contract,
    schemas: dict[CanonicalEntity, CanonicalSchema],
    refs: References,
) -> Comparison:
    """How close `proposed` is to the hand-written `hand`, measured on the bronze data."""
    result = Comparison(hand.cooperativa)
    for entity, hand_mapping in hand.entidades.items():
        ai_mapping = proposed.entidades.get(entity)
        if ai_mapping is None:
            result.diferencias.append(f"{entity}: la propuesta no mapea la entidad")
        raws = _raw_values(paths, hand, entity)
        for column in schemas[entity].columnas:
            name = column.nombre
            mine = hand_mapping.columnas.get(name)
            theirs = ai_mapping.columnas.get(name) if ai_mapping else None
            same_source = _source(mine) == _source(theirs)
            result.columnas.add(same_source)
            if not same_source and ai_mapping is not None:
                result.diferencias.append(
                    f"{entity}.{name}: origen {_label(theirs)} (a mano: {_label(mine)})"
                )
            if mine is None:
                continue
            column_raws = raws.get(name, [])
            if theirs is not None and same_source:
                same = _same(mine, theirs, column, column_raws, refs)
                result.transformaciones.add(same)
                if not same:
                    result.diferencias.append(
                        f"{entity}.{name}: transformaciones con otro resultado"
                    )
            if any(isinstance(t, MapValues) for t in mine.transformaciones):
                for raw in column_raws:
                    if raw is None:
                        continue
                    right = (
                        theirs is not None
                        and same_source
                        and _outcome(mine, column, raw, refs) == _outcome(theirs, column, raw, refs)
                    )
                    result.categoricos.add(right)
                    if not right:
                        result.diferencias.append(f"{entity}.{name}: valor '{raw}' mal mapeado")
    return result


def _label(mapping: ColumnMapping | None) -> str:
    if mapping is None:
        return "sin_origen"
    return " + ".join(f"'{s}'" for s in mapping.sources)
