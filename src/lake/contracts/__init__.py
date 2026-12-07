"""Ingestion contracts: one YAML per cooperative in config/mappings/ (ADR-003, ADR-008).

- `archivos` (landing -> bronze): which file, sheet or JSON array holds which entity, and how to
  read the declared period.
- `entidades` (bronze -> silver): where the header is, which source column feeds each common
  column, which transformations apply (a closed list) and which rows to ignore.

A contract is applied only if a person approved it (ADR-004): `estado: aprobado` with
`aprobado_por`, `aprobado_el` and `version`.
"""

import re
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from lake.config import CONFIG_DIR, ConfigError, NonEmpty, StrictModel, load_yaml

CONTRACTS_DIR = CONFIG_DIR / "mappings"

Entity = Literal[
    "asociados",
    "recepciones",
    "liquidaciones",
    "despachos",
    "ventas_insumos",
    "stock_declarado",
    "catalogo_productos",
]
UNCLASSIFIED = "sin_clasificar"
CanonicalEntity = Literal[
    "asociados",
    "recepciones",
    "liquidaciones",
    "despachos",
    "ventas_insumos",
    "stock_declarado",
]
CANONICAL_ENTITIES: tuple[CanonicalEntity, ...] = (
    "asociados",
    "recepciones",
    "liquidaciones",
    "despachos",
    "ventas_insumos",
    "stock_declarado",
)


class FileRule(StrictModel):
    """How to recognize one kind of file sent by the cooperative."""

    patron: NonEmpty  # regular expression, matched against the whole file name
    entidad: Entity | None = None  # CSV or JSON: the entity in the file
    hojas: dict[str, Entity] | None = None  # Excel: sheet name -> entity
    arreglo: str | None = None  # JSON: key of the array with the records
    formato_periodo: str | None = None  # strptime format for the named group `periodo`
    periodo_json: str | None = None  # JSON: dotted path to a date inside the envelope

    @model_validator(mode="after")
    def _consistent(self) -> "FileRule":
        if (self.entidad is None) == (self.hojas is None):
            raise ValueError("give exactly one of `entidad` (CSV/JSON) or `hojas` (Excel)")
        try:
            pattern = re.compile(self.patron)
        except re.error as exc:
            raise ValueError(f"`patron` is not a valid regular expression: {exc}") from exc
        if "periodo" in pattern.groupindex and self.formato_periodo is None:
            raise ValueError("group `periodo` needs `formato_periodo`")
        return self

    def matches(self, file_name: str) -> re.Match[str] | None:
        return re.fullmatch(self.patron, file_name)


# --- column mapping (bronze -> silver) -----------------------------------------------------
# The transformations are a closed list: anything else is a validation error, so an approved
# contract can only do what a reviewer can read in the YAML.


class Strip(StrictModel):
    """Trim spaces at both ends."""

    op: Literal["strip"]


class Upper(StrictModel):
    """Upper case."""

    op: Literal["upper"]


class ParseDate(StrictModel):
    """Read a date with the first matching strptime format; the result is AAAA-MM-DD."""

    op: Literal["parse_date"]
    formatos: list[NonEmpty] = Field(min_length=1)


class ParseNumber(StrictModel):
    """Read a number with the given thousands and decimal separators."""

    op: Literal["parse_number"]
    miles: Literal[".", ",", " "] | None = None
    decimal: Literal[".", ","] = "."

    @model_validator(mode="after")
    def _distinct(self) -> "ParseNumber":
        if self.miles == self.decimal:
            raise ValueError("`miles` and `decimal` must be different separators")
        return self


class Unit(StrictModel):
    """Convert a number between kilograms and tonnes."""

    op: Literal["unit"]
    de: Literal["kg", "t"]
    a: Literal["kg", "t"]


class MapValues(StrictModel):
    """Replace exact values using a dictionary; values not in it pass unchanged."""

    op: Literal["map_values"]
    valores: dict[str, str] = Field(min_length=1)


class FillDown(StrictModel):
    """Empty cell -> value of the previous row (merged cells in hand-made sheets)."""

    op: Literal["fill_down"]


class Extract(StrictModel):
    """Keep the part of the text matched by the named group `valor` of a regular expression."""

    op: Literal["extract"]
    patron: NonEmpty

    @model_validator(mode="after")
    def _has_group(self) -> "Extract":
        try:
            pattern = re.compile(self.patron)
        except re.error as exc:
            raise ValueError(f"`patron` is not a valid regular expression: {exc}") from exc
        if "valor" not in pattern.groupindex:
            raise ValueError("`patron` needs a named group `valor`")
        return self


Transform = Annotated[
    Strip | Upper | ParseDate | ParseNumber | Unit | MapValues | FillDown | Extract,
    Field(discriminator="op"),
]
TRANSFORM_OPS = (
    "strip", "upper", "parse_date", "parse_number", "unit", "map_values", "fill_down", "extract",
)  # fmt: skip


class Concat(StrictModel):
    """Join several source columns with a separator."""

    partes: list[NonEmpty] = Field(min_length=2)
    separador: str = ""


class ColumnMapping(StrictModel):
    """Where one common column comes from: exactly one of desde, json_path or concat."""

    desde: NonEmpty | None = None  # source column (rename)
    json_path: NonEmpty | None = None  # dotted path inside a JSON record (flatten)
    concat: Concat | None = None
    transformaciones: list[Transform] = Field(default_factory=lambda: [])

    @model_validator(mode="after")
    def _one_source(self) -> "ColumnMapping":
        given = [s for s in (self.desde, self.json_path, self.concat) if s is not None]
        if len(given) != 1:
            raise ValueError("give exactly one of `desde`, `json_path` or `concat`")
        for position, transform in enumerate(self.transformaciones):
            if isinstance(transform, FillDown) and position != 0:
                raise ValueError("`fill_down` must be the first transformation")
        return self

    @property
    def sources(self) -> list[str]:
        """Source columns (or JSON paths) this mapping reads."""
        if self.concat is not None:
            return list(self.concat.partes)
        return [self.desde or self.json_path or ""]

    @property
    def fills_down(self) -> bool:
        return any(isinstance(t, FillDown) for t in self.transformaciones)


class IgnoreRule(StrictModel):
    """Rows whose source column starts with a text are not data (totals, footers)."""

    columna: NonEmpty
    empieza_con: NonEmpty


class EntityMapping(StrictModel):
    encabezado_fila: int | None = Field(default=None, ge=1)  # Excel: row number of the header
    expandir: NonEmpty | None = None  # JSON: one row per element of this list (path "_item")
    ignorar_filas: list[IgnoreRule] = Field(default_factory=lambda: [])
    columnas: dict[NonEmpty, ColumnMapping] = Field(min_length=1)


class Contract(StrictModel):
    schema_version: Literal[1]
    cooperativa: NonEmpty
    nombre: NonEmpty
    estado: Literal["propuesto", "aprobado"]
    aprobado_por: str | None = None
    aprobado_el: date | None = None
    version: int | None = Field(default=None, ge=1)
    archivos: list[FileRule] = Field(min_length=1)
    entidades: dict[CanonicalEntity, EntityMapping] = Field(default_factory=lambda: {})

    @model_validator(mode="after")
    def _approval_recorded(self) -> "Contract":
        if self.estado == "aprobado" and (
            not self.aprobado_por or self.aprobado_el is None or self.version is None
        ):
            raise ValueError(
                "an approved contract needs `aprobado_por`, `aprobado_el` and `version`"
            )
        return self

    def rule_for(self, file_name: str) -> tuple[FileRule, re.Match[str]] | None:
        for rule in self.archivos:
            match = rule.matches(file_name)
            if match is not None:
                return rule, match
        return None


def load_contract(cooperativa: str, contracts_dir: Path = CONTRACTS_DIR) -> Contract | None:
    """The approved contract of a cooperative, or None if it has none or it is not approved."""
    path = contracts_dir / f"{cooperativa}.yaml"
    if not path.exists():
        return None
    contract = load_yaml(path, Contract)
    if contract.cooperativa != cooperativa:
        raise ConfigError(
            f"{path.as_posix()}: cooperativa es {contract.cooperativa}, no {cooperativa}"
        )
    return contract if contract.estado == "aprobado" else None
