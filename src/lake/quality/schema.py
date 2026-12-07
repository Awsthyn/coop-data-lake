"""The common format (config/canonical/<entidad>.yaml) and how a value is checked against it.

Each column has a type, says whether it is required and lists validation rules. Parsing a value
to its type and applying the rules either returns the typed value or raises `InvalidValueError`
with a quarantine reason. The CUIT check digit is NOT checked here: a well-formed CUIT with a wrong
check digit is an audit finding (AUD-06), not a data quality problem.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from functools import cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from lake import cuit
from lake.config import (
    CONFIG_DIR,
    ConfigError,
    CtgConfig,
    GranosConfig,
    NonEmpty,
    StrictModel,
    load_ctg,
    load_settings,
    load_yaml,
)
from lake.contracts import CANONICAL_ENTITIES, CanonicalEntity
from lake.quality.reasons import ReasonCode

CANONICAL_DIR = CONFIG_DIR / "canonical"

ColumnType = Literal["texto", "entero", "decimal", "fecha", "cuit", "ctg", "grano", "campania"]
ConsistencyCheck = Literal[
    "neto_igual_bruto_menos_tara_y_merma",
    "importe_igual_kilos_por_precio",
    "importe_igual_cantidad_por_precio",
    "planta_con_recepciones",
    "baja_posterior_al_alta",
]
Value = str | int | Decimal | date


class MayorQue(StrictModel):
    regla: Literal["mayor_que"]
    valor: float
    codigo: ReasonCode


class MayorOIgual(StrictModel):
    regla: Literal["mayor_o_igual"]
    valor: float
    codigo: ReasonCode


class Entre(StrictModel):
    regla: Literal["entre"]
    min: float
    max: float
    codigo: ReasonCode
    fuente: NonEmpty

    @model_validator(mode="after")
    def _ordered(self) -> "Entre":
        if self.min > self.max:
            raise ValueError("min must be <= max")
        return self


class DentroDelPeriodo(StrictModel):
    regla: Literal["dentro_del_periodo"]
    tolerancia_dias: int = Field(ge=0)
    fuente: NonEmpty


Rule = Annotated[MayorQue | MayorOIgual | Entre | DentroDelPeriodo, Field(discriminator="regla")]


class Column(StrictModel):
    nombre: NonEmpty
    tipo: ColumnType
    obligatoria: bool
    descripcion: NonEmpty
    reglas: list[Rule] = Field(default_factory=lambda: [])


class Consistency(StrictModel):
    chequeo: ConsistencyCheck
    descripcion: NonEmpty
    tolerancia: float = Field(default=0, ge=0)
    fuente: str | None = None

    @model_validator(mode="after")
    def _tolerance_has_source(self) -> "Consistency":
        if self.tolerancia and not self.fuente:
            raise ValueError("a tolerance needs `fuente`")
        return self


class CanonicalSchema(StrictModel):
    schema_version: Literal[1]
    entidad: CanonicalEntity
    descripcion: NonEmpty
    columnas: list[Column] = Field(min_length=1)
    consistencia: list[Consistency] = Field(default_factory=lambda: [])

    @model_validator(mode="after")
    def _unique_names(self) -> "CanonicalSchema":
        names = [c.nombre for c in self.columnas]
        if len(names) != len(set(names)):
            raise ValueError("column names must be unique")
        return self

    def column(self, name: str) -> Column:
        for column in self.columnas:
            if column.nombre == name:
                return column
        raise KeyError(name)

    @property
    def required(self) -> list[str]:
        return [c.nombre for c in self.columnas if c.obligatoria]


def load_schemas(canonical_dir: Path = CANONICAL_DIR) -> dict[CanonicalEntity, CanonicalSchema]:
    """Every canonical schema, one file per entity; a missing file is a configuration error."""
    schemas: dict[CanonicalEntity, CanonicalSchema] = {}
    for entity in CANONICAL_ENTITIES:
        path = canonical_dir / f"{entity}.yaml"
        schema = load_yaml(path, CanonicalSchema)
        if schema.entidad != entity:
            raise ConfigError(f"{path.as_posix()}: entidad es {schema.entidad}, no {entity}")
        schemas[entity] = schema
    return schemas


# --- checking values -----------------------------------------------------------------------


class InvalidValueError(ValueError):
    """A value that does not meet the common format, with its quarantine reason."""

    def __init__(self, code: ReasonCode, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code: ReasonCode = code
        self.detail = detail


@dataclass(frozen=True)
class References:
    """Reference data a check needs (grains and CTG length come from config/reference)."""

    granos: GranosConfig
    ctg: CtgConfig

    def grain_names(self) -> str:
        return ", ".join(entry.nombre for entry in self.granos.granos.values())


@cache
def default_references() -> References:
    settings = load_settings()
    return References(settings.granos, load_ctg())


CAMPAIGN = re.compile(r"^(\d{2}|\d{4})\s*[/-]\s*(\d{2}|\d{4})$")
CUIT_CHARS = re.compile(r"^[\d\s.-]+$")


def _number(text: str) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise InvalidValueError("numero_invalido", text) from None
    if not value.is_finite():
        raise InvalidValueError("numero_invalido", text)
    return value


def _campaign(text: str) -> str:
    match = CAMPAIGN.match(text)
    if match is None:
        raise InvalidValueError("campania_invalida", text)
    first, second = match.groups()
    start = int(first) if len(first) == 4 else 2000 + int(first)
    end = int(second) if len(second) == 4 else 2000 + int(second)
    if end != start + 1:
        raise InvalidValueError("campania_invalida", text)
    return f"{start}/{end % 100:02d}"


def parse_typed(column: Column, text: str, refs: References) -> Value:
    """A non-empty text as the column's type, or InvalidValueError."""
    match column.tipo:
        case "texto":
            return text
        case "entero":
            value = _number(text)
            if value != value.to_integral_value():
                raise InvalidValueError("numero_invalido", text)
            return int(value)
        case "decimal":
            return _number(text).quantize(Decimal("0.0001"))
        case "fecha":
            try:
                return date.fromisoformat(text)
            except ValueError:
                raise InvalidValueError("fecha_invalida", text) from None
        case "cuit":
            digits = cuit.digits_only(text)
            if not CUIT_CHARS.match(text) or len(digits) != 11:
                raise InvalidValueError("cuit_formato_invalido", text)
            return digits
        case "ctg":
            if not text.isdigit() or len(text) != refs.ctg.digitos:
                raise InvalidValueError("ctg_formato_invalido", str(refs.ctg.digitos))
            return text
        case "grano":
            grain = refs.granos.resolve(text)
            if grain is None:
                raise InvalidValueError("grano_desconocido", refs.grain_names())
            return grain
        case "campania":
            return _campaign(text)


def check_rules(column: Column, value: Value, period: tuple[date, date] | None) -> None:
    """Apply the column's rules to a typed value; raise on the first that fails."""
    for rule in column.reglas:
        match rule:
            case MayorQue():
                if not isinstance(value, int | Decimal) or value <= Decimal(str(rule.valor)):
                    raise InvalidValueError(rule.codigo, f"mayor que {rule.valor:g}")
            case MayorOIgual():
                if not isinstance(value, int | Decimal) or value < Decimal(str(rule.valor)):
                    raise InvalidValueError(rule.codigo, f"mayor o igual a {rule.valor:g}")
            case Entre():
                low, high = Decimal(str(rule.min)), Decimal(str(rule.max))
                if not isinstance(value, int | Decimal) or not low <= value <= high:
                    raise InvalidValueError(rule.codigo, f"entre {rule.min:g} y {rule.max:g}")
            case DentroDelPeriodo():
                if period is None or not isinstance(value, date):
                    continue
                start, end = period
                margin = timedelta(days=rule.tolerancia_dias)
                if not start - margin <= value <= end + margin:
                    raise InvalidValueError("fecha_fuera_de_periodo", f"{start:%Y-%m}")
