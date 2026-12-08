"""The AI's proposal and how it becomes an ingestion contract (ADR-009).

The model answers a `ContractProposal`: for each source table, the entity and, for each common
column, its source (or "sin_origen"), transformations, confidence and a short reason. That
answer is turned into the engine's own `Contract` model and validated by it: a transformation
outside the closed list, or one with wrong parameters, rejects the whole proposal. Nothing is
repaired or partially accepted.

A proposal is written to config/mappings/proposed/<COOP>.yaml (for people to review and edit)
and, untouched, to config/mappings/proposed/ia/<COOP>.yaml (to record later what a person
changed). The engine never reads either folder: only an approved contract is applied.
"""

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal, cast

import yaml
from pydantic import BaseModel, Field, ValidationError

from lake.config import ConfigError, NonEmpty, StrictModel, load_yaml
from lake.contracts import (
    CANONICAL_ENTITIES,
    CONTRACTS_DIR,
    TRANSFORM_OPS,
    CanonicalEntity,
    Contract,
)
from lake.mapping.sources import SourceTable
from lake.quality.schema import CanonicalSchema

PROPOSED_DIR = CONTRACTS_DIR / "proposed"
AI_ORIGINALS = "ia"
NO_SOURCE = "sin_origen"
NO_ENTITY = "ninguna"

Confidence = Literal["alta", "media", "baja"]


class ProposalRejectedError(ValueError):
    """The AI's answer is not a valid contract; nothing was written."""


# --- what the model answers (kept simple: no dicts or unions, for structured output) -------


class ProposedValue(BaseModel):
    origen: str = Field(description="Valor tal como aparece en el archivo.")
    destino: str = Field(description="Valor del formato común.")


class ProposedTransform(BaseModel):
    op: str = Field(
        description="Transformación de la lista cerrada.",
        json_schema_extra={"enum": list(TRANSFORM_OPS)},
    )
    formatos: list[str] = Field(default=[], description="parse_date: formatos strptime.")
    miles: str = Field(default="", description="parse_number: separador de miles o vacío.")
    decimal: str = Field(
        default="",
        description="parse_number: separador decimal, siempre presente y distinto de `miles`.",
    )
    de: str = Field(default="", description="unit: kg o t.")
    a: str = Field(default="", description="unit: kg o t.")
    valores: list[ProposedValue] = Field(default=[], description="map_values: diccionario.")
    patron: str = Field(default="", description="extract: regex con el grupo (?P<valor>...).")


class ProposedColumn(BaseModel):
    columna: str = Field(description="Columna del formato común.")
    origen: str = Field(
        description="Columna de origen (CSV: encabezado; Excel: texto del encabezado; "
        "JSON: ruta con puntos) o sin_origen."
    )
    concat_partes: list[str] = Field(
        default=[], description="Solo si hay que unir dos o más columnas de origen."
    )
    concat_separador: str = ""
    transformaciones: list[ProposedTransform] = []
    confianza: Confidence
    justificacion: str = Field(description="Una oración corta.")


class ProposedIgnore(BaseModel):
    columna: str
    empieza_con: str


class ProposedTable(BaseModel):
    tabla: str = Field(description="Identificador de la tabla, tal como se recibió.")
    entidad: str = Field(
        description="Entidad del formato común, o ninguna.",
        json_schema_extra={"enum": [*CANONICAL_ENTITIES, NO_ENTITY]},
    )
    encabezado_fila: int = Field(default=0, description="Excel: fila del encabezado.")
    expandir: str = Field(default="", description="JSON: lista a expandir en una fila por ítem.")
    ignorar_filas: list[ProposedIgnore] = []
    columnas: list[ProposedColumn] = []


class ContractProposal(BaseModel):
    tablas: list[ProposedTable]


# --- what is written to proposed/ ----------------------------------------------------------


class ColumnReview(StrictModel):
    """What a reviewer needs next to each common column: confidence, reason, missing source."""

    confianza: Confidence
    justificacion: str
    origen: Literal["sin_origen"] | None = None


class ProposalMeta(StrictModel):
    generado_por: NonEmpty  # provider/model
    generado_el: date
    filas_muestra: int = Field(ge=1)
    tablas: dict[str, str]  # source table -> entity (or "ninguna")
    advertencias: list[str] = Field(default_factory=lambda: [])


class ProposalFile(Contract):
    """An ingestion contract in state `propuesto`, plus the AI's notes for the reviewer."""

    propuesta: ProposalMeta
    revision: dict[CanonicalEntity, dict[str, ColumnReview]] = Field(default_factory=lambda: {})

    def contract(self) -> Contract:
        return Contract.model_validate(
            self.model_dump(mode="json", exclude={"propuesta", "revision"})
        )


@dataclass(frozen=True)
class ProposalPaths:
    folder: Path = PROPOSED_DIR

    def proposal(self, cooperativa: str) -> Path:
        return self.folder / f"{cooperativa}.yaml"

    def ai_original(self, cooperativa: str) -> Path:
        return self.folder / AI_ORIGINALS / f"{cooperativa}.yaml"


# --- from the AI's answer to a contract ----------------------------------------------------


def _transform(transform: ProposedTransform, where: str) -> dict[str, object]:
    if transform.op not in TRANSFORM_OPS:
        raise ProposalRejectedError(
            f"{where}: la transformación '{transform.op}' no está en la lista cerrada "
            f"({', '.join(TRANSFORM_OPS)})"
        )
    out: dict[str, object] = {"op": transform.op}
    match transform.op:
        case "parse_date":
            out["formatos"] = transform.formatos
        case "parse_number":
            out["miles"] = transform.miles or None
            out["decimal"] = transform.decimal or "."
        case "unit":
            out["de"], out["a"] = transform.de, transform.a
        case "map_values":
            out["valores"] = {v.origen: v.destino for v in transform.valores}
        case "extract":
            out["patron"] = transform.patron
        case _:
            pass
    return out


def _column(column: ProposedColumn, is_json: bool, where: str) -> dict[str, object] | None:
    transforms = [
        _transform(t, f"{where}, transformación {i}")
        for i, t in enumerate(column.transformaciones, start=1)
    ]
    if len(column.concat_partes) >= 2:
        source: dict[str, object] = {
            "concat": {"partes": column.concat_partes, "separador": column.concat_separador}
        }
    elif column.origen.strip() in ("", NO_SOURCE):
        return None
    else:
        source = {("json_path" if is_json else "desde"): column.origen.strip()}
    return {**source, "transformaciones": transforms}


def _validation_message(exc: ValidationError) -> str:
    problems = [
        f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()[:10]
    ]
    return "; ".join(problems)


def build_proposal(
    cooperativa: str,
    nombre: str,
    answer: ContractProposal,
    tables: list[SourceTable],
    schemas: dict[CanonicalEntity, CanonicalSchema],
    generado_por: str,
    generado_el: date,
    filas_muestra: int,
) -> ProposalFile:
    """Turn the AI's answer into a contract proposal, or raise ProposalRejectedError."""
    by_id = {t.tabla: t for t in tables}
    warnings: list[str] = []
    entity_of: dict[str, str] = {t.tabla: NO_ENTITY for t in tables}
    entities: dict[str, dict[str, object]] = {}
    review: dict[str, dict[str, dict[str, object]]] = {}
    for proposed in answer.tablas:
        table = by_id.get(proposed.tabla)
        if table is None:
            warnings.append(f"la IA nombró una tabla que no existe: '{proposed.tabla}' (ignorada)")
            continue
        if proposed.entidad == NO_ENTITY:
            continue
        if proposed.entidad not in CANONICAL_ENTITIES:
            raise ProposalRejectedError(
                f"tabla '{proposed.tabla}': la entidad '{proposed.entidad}' no existe en el "
                f"formato común ({', '.join(CANONICAL_ENTITIES)})"
            )
        entity_of[table.tabla] = proposed.entidad
        if proposed.entidad in entities:
            warnings.append(
                f"tabla '{proposed.tabla}': {proposed.entidad} ya se mapea desde otra tabla; "
                "se usa el mapeo de la primera"
            )
            continue
        schema = schemas[proposed.entidad]  # pyright: ignore[reportArgumentType]  # checked above
        known = {c.nombre for c in schema.columnas}
        columns: dict[str, object] = {}
        notes: dict[str, dict[str, object]] = {}
        for column in proposed.columnas:
            where = f"{proposed.entidad}.{column.columna}"
            if column.columna not in known:
                warnings.append(f"{where}: no es una columna del formato común (ignorada)")
                continue
            mapped = _column(column, table.es_json, where)
            note: dict[str, object] = {
                "confianza": column.confianza,
                "justificacion": column.justificacion.strip() or "-",
            }
            if mapped is None:
                note["origen"] = NO_SOURCE
            else:
                columns[column.columna] = mapped
            notes[column.columna] = note
        for name in known - set(notes):
            notes[name] = {
                "confianza": "baja",
                "justificacion": "la IA no propuso origen para esta columna",
                "origen": NO_SOURCE,
            }
        mapping: dict[str, object] = {"columnas": columns}
        if table.formato == "xlsx" and proposed.encabezado_fila > 0:
            mapping["encabezado_fila"] = proposed.encabezado_fila
        if proposed.expandir.strip():
            mapping["expandir"] = proposed.expandir.strip()
        if proposed.ignorar_filas:
            mapping["ignorar_filas"] = [i.model_dump() for i in proposed.ignorar_filas]
        entities[proposed.entidad] = mapping
        review[proposed.entidad] = {
            c.nombre: notes[c.nombre] for c in schema.columnas if c.nombre in notes
        }
    if not entities:
        raise ProposalRejectedError("la IA no asignó ninguna tabla a una entidad del formato común")
    raw: dict[str, object] = {
        "schema_version": 1,
        "cooperativa": cooperativa,
        "nombre": nombre,
        "estado": "propuesto",
        "archivos": _file_rules(tables, entity_of),
        "entidades": {e: entities[e] for e in CANONICAL_ENTITIES if e in entities},
        "propuesta": {
            "generado_por": generado_por,
            "generado_el": generado_el,
            "filas_muestra": filas_muestra,
            "tablas": entity_of,
            "advertencias": warnings,
        },
        "revision": review,
    }
    try:
        return ProposalFile.model_validate(raw)
    except ValidationError as exc:
        raise ProposalRejectedError(
            f"la propuesta no es un contrato válido: {_validation_message(exc)}"
        ) from None


def _file_rules(tables: list[SourceTable], entity_of: dict[str, str]) -> list[dict[str, object]]:
    """One rule per file family, with the entity (CSV, JSON) or sheets (Excel) the AI chose."""
    rules: list[dict[str, object]] = []
    families: dict[str, list[SourceTable]] = {}
    for table in tables:
        families.setdefault(table.familia.nombre, []).append(table)
    for members in families.values():
        first = members[0]
        rule: dict[str, object] = {"patron": first.familia.patron}
        if first.familia.formato_periodo:
            rule["formato_periodo"] = first.familia.formato_periodo
        if first.formato == "xlsx":
            sheets = {
                t.hoja or "": entity_of[t.tabla] for t in members if entity_of[t.tabla] != NO_ENTITY
            }
            if not sheets:
                continue
            rule["hojas"] = sheets
        else:
            if entity_of[first.tabla] == NO_ENTITY:
                continue
            rule["entidad"] = entity_of[first.tabla]
            if first.es_json and first.hoja:
                rule["arreglo"] = first.hoja
        rules.append(rule)
    return rules


# --- files ---------------------------------------------------------------------------------

HEADER = (
    "# Contrato de ingesta PROPUESTO por el asistente de mapeo (IA) para {coop}.\n"
    "# No se aplica: revisalo, editalo si hace falta, probalo con `lake map-dry-run {coop}`\n"
    '# y aprobalo con `lake map-approve {coop} --by "Nombre"`.\n'
    "# `revision` tiene la confianza y la justificación de la IA para cada columna común.\n"
)
AI_HEADER = (
    "# Propuesta original de la IA para {coop}, sin cambios. No editar: sirve para registrar\n"
    "# en docs/mappings-log.md qué cambió una persona antes de aprobar.\n"
)


def dump_yaml(data: object) -> str:
    text: str = yaml.safe_dump(  # pyright: ignore[reportUnknownMemberType]  # stub: width is partly unknown
        data, allow_unicode=True, sort_keys=False, width=100
    )
    return text


def write_proposal(proposal: ProposalFile, where: ProposalPaths) -> Path:
    """Write the proposal for review and the untouched AI original next to it."""
    coop = proposal.cooperativa
    body = dump_yaml(proposal.model_dump(mode="json", exclude_none=True))
    target = where.proposal(coop)
    original = where.ai_original(coop)
    original.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(HEADER.format(coop=coop) + body, encoding="utf-8")
    original.write_text(AI_HEADER.format(coop=coop) + body, encoding="utf-8")
    return target


def load_proposal(cooperativa: str, where: ProposalPaths) -> ProposalFile:
    path = where.proposal(cooperativa)
    if not path.exists():
        raise ConfigError(
            f"no hay propuesta para {cooperativa} en {path.as_posix()}: "
            f"corré `lake map-suggest {cooperativa}`"
        )
    proposal = load_yaml(path, ProposalFile)
    if proposal.cooperativa != cooperativa:
        raise ConfigError(f"{path.as_posix()}: cooperativa es {proposal.cooperativa}")
    return proposal


def contract_paths(contract: Contract) -> dict[str, str]:
    """`archivos` and `entidades` as dotted path -> JSON value (to compare two contracts)."""
    data = contract.model_dump(mode="json", include={"archivos", "entidades"}, exclude_none=True)
    flat: dict[str, str] = {}
    _flatten(data, "", flat)
    return flat


def _flatten(node: object, prefix: str, out: dict[str, str]) -> None:
    """Leaves only: an empty list or dict (no transformations, no ignored rows) adds nothing."""
    if isinstance(node, dict | list) and not node:
        return
    if isinstance(node, dict):
        for key, value in cast("dict[str, object]", node).items():
            _flatten(value, f"{prefix}.{key}" if prefix else key, out)
    elif isinstance(node, list):
        for index, value in enumerate(cast("list[object]", node)):
            _flatten(value, f"{prefix}[{index}]", out)
    else:
        out[prefix] = json.dumps(node, ensure_ascii=False)
