"""Loaders for the files in `config/`, validated with Pydantic.

CLAUDE.md: domain values are never invented or hardcoded. Every reference file cites its
source; a file that does not, or that misses a field, is rejected here with a message naming
the file and the field.
"""

import itertools
import unicodedata
from collections.abc import Mapping
from datetime import date
from functools import cache
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"

MERMAS_FILE = Path("reference/mermas_humedad.yaml")
PRECIOS_FILE = Path("reference/rangos_precios.yaml")
GRANOS_FILE = Path("reference/granos.yaml")
AUDIT_FILE = Path("audit.yaml")
GENERATOR_FILE = Path("generator.yaml")

NonEmpty = Annotated[str, Field(min_length=1)]
Page = Annotated[int, Field(ge=1)]
Grain = Literal["soja", "maiz", "trigo", "girasol", "sorgo"]
Severity = Literal["alta", "media", "baja"]
Currency = Literal["ARS", "USD"]


class ConfigError(RuntimeError):
    """A config file is missing, unreadable, or lacks a required field or source."""


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _check_range(pair: tuple[float, float], name: str) -> None:
    if pair[0] > pair[1]:
        raise ValueError(f"{name}: expected [min, max] with min <= max")


def by_grain[V](mapping: Mapping[Grain, V], grain: str) -> V:
    """Look up a per-grain config entry with a plain string, failing with a clear message."""
    for key, value in mapping.items():
        if key == grain:
            return value
    raise KeyError(f"no config entry for grain '{grain}'")


def normalize_text(value: str) -> str:
    """Trim, lowercase and strip accents, for synonym matching."""
    decomposed = unicodedata.normalize("NFKD", value.strip().lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


# --- reference/mermas_humedad.yaml ---------------------------------------------------------


class NormSource(StrictModel):
    publisher: NonEmpty
    url: NonEmpty
    retrieved_on: date
    file: NonEmpty


class ReceiptTolerance(StrictModel):
    moisture_pct: float = Field(gt=0, lt=100)
    page: Page
    section: NonEmpty


class HandlingShrink(StrictModel):
    pct: float = Field(ge=0, lt=100)
    page: Page


class DryingShrinkTable(StrictModel):
    pages: list[Page] = Field(min_length=1)
    rows: list[tuple[float, float]] = Field(min_length=1)

    @model_validator(mode="after")
    def _rows_are_ordered(self) -> "DryingShrinkTable":
        moistures = [moisture for moisture, _ in self.rows]
        if moistures != sorted(set(moistures)):
            raise ValueError("rows must be sorted by moisture without repeats")
        if any(shrink < 0 for _, shrink in self.rows):
            raise ValueError("drying shrink cannot be negative")
        return self


class GrainShrink(StrictModel):
    standard: NonEmpty
    version: NonEmpty
    source: NormSource
    receipt_tolerance: ReceiptTolerance
    handling_shrink: HandlingShrink
    drying_shrink_table: DryingShrinkTable

    def total_shrink_pct(self, moisture_pct: float) -> float | None:
        """Drying + handling shrink for a moisture measured to 0.1.

        Returns 0.0 at or below the receipt tolerance and None when the moisture is above
        the last row of the table (the standard leaves it to agreement between parties).
        """
        tenths = round(moisture_pct * 10)
        if tenths <= round(self.receipt_tolerance.moisture_pct * 10):
            return 0.0
        for moisture, shrink in self.drying_shrink_table.rows:
            if round(moisture * 10) == tenths:
                return round(shrink + self.handling_shrink.pct, 2)
        return None


class MermasConfig(StrictModel):
    schema_version: Literal[1]
    grains: dict[Grain, GrainShrink] = Field(min_length=1)


# --- reference/rangos_precios.yaml ---------------------------------------------------------


class PriceSource(StrictModel):
    description: NonEmpty
    url: NonEmpty
    publisher: NonEmpty
    retrieved_on: date
    note: str | None = None


class PriceBand(StrictModel):
    grano: Grain
    moneda: Currency
    desde: date
    hasta: date
    referencia: float = Field(gt=0)
    ruedas: int = Field(ge=1)

    @model_validator(mode="after")
    def _dates_ordered(self) -> "PriceBand":
        if self.desde > self.hasta:
            raise ValueError("desde must be on or before hasta")
        return self


class PriceReferences(StrictModel):
    metodo: NonEmpty
    unidad: NonEmpty
    fuente: PriceSource
    bandas: list[PriceBand] = Field(min_length=1)

    @model_validator(mode="after")
    def _no_overlaps(self) -> "PriceReferences":
        by_key: dict[tuple[str, str], list[PriceBand]] = {}
        for band in self.bandas:
            by_key.setdefault((band.grano, band.moneda), []).append(band)
        for key, bands in by_key.items():
            ordered = sorted(bands, key=lambda b: b.desde)
            for prev, nxt in itertools.pairwise(ordered):
                if nxt.desde <= prev.hasta:
                    raise ValueError(f"overlapping bands for {key}: {prev.desde} and {nxt.desde}")
        return self


class PlausibleRange(StrictModel):
    grano: Grain
    moneda: Currency
    observed: tuple[float, float]
    min: float = Field(gt=0)
    max: float = Field(gt=0)

    @model_validator(mode="after")
    def _band_contains_observed(self) -> "PlausibleRange":
        low, high = self.observed
        if not self.min <= low <= high <= self.max:
            raise ValueError("expected min <= observed[0] <= observed[1] <= max")
        return self


class PlausibleRanges(StrictModel):
    method: NonEmpty
    sources: dict[Literal["ars", "usd"], PriceSource] = Field(min_length=1)
    ranges: list[PlausibleRange] = Field(min_length=1)


class PreciosConfig(StrictModel):
    schema_version: Literal[1]
    ilustrativo: Literal[True]
    referencias: PriceReferences
    rangos_plausibles: PlausibleRanges

    def reference(self, grano: str, moneda: str, day: date) -> float | None:
        """Weekly reference price for a grain, currency and day, or None if there is none."""
        for band in self.referencias.bandas:
            if band.grano == grano and band.moneda == moneda and band.desde <= day <= band.hasta:
                return band.referencia
        return None


# --- reference/granos.yaml -----------------------------------------------------------------


class GrainEntry(StrictModel):
    nombre: NonEmpty
    sinonimos: list[NonEmpty] = Field(min_length=1)


class GranosConfig(StrictModel):
    schema_version: Literal[1]
    fuente: NonEmpty
    granos: dict[Grain, GrainEntry] = Field(min_length=1)

    @model_validator(mode="after")
    def _synonyms_unique(self) -> "GranosConfig":
        seen: dict[str, str] = {}
        for code, entry in self.granos.items():
            for synonym in entry.sinonimos:
                key = normalize_text(synonym)
                if key in seen and seen[key] != code:
                    raise ValueError(f"synonym '{synonym}' maps to both {seen[key]} and {code}")
                seen[key] = code
        return self

    def resolve(self, raw: str) -> str | None:
        """Canonical grain code for a raw spelling, or None if unknown."""
        key = normalize_text(raw)
        for code, entry in self.granos.items():
            if key in (normalize_text(s) for s in entry.sinonimos):
                return code
        return None


# --- audit.yaml ----------------------------------------------------------------------------


class _Test(StrictModel):
    nombre: NonEmpty
    severidad: Severity


class Aud02(_Test):
    tolerancia_kg: float = Field(ge=0)


class Aud03(_Test):
    tolerancia_pp: float = Field(ge=0)
    tolerancia_kg: float = Field(ge=0)


class Aud04(_Test):
    banda_pct: float = Field(gt=0, lt=100)
    moneda_por_omision: Currency  # currency of a liquidation that does not state one


class Aud07(_Test):
    salto_minimo: int = Field(ge=1)


class Aud08(_Test):
    tolerancia_pct: float = Field(ge=0)
    tolerancia_kg: float = Field(ge=0)


class AuditTests(StrictModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    aud_01: _Test = Field(alias="AUD-01")
    aud_02: Aud02 = Field(alias="AUD-02")
    aud_03: Aud03 = Field(alias="AUD-03")
    aud_04: Aud04 = Field(alias="AUD-04")
    aud_05: _Test = Field(alias="AUD-05")
    aud_06: _Test = Field(alias="AUD-06")
    aud_07: Aud07 = Field(alias="AUD-07")
    aud_08: Aud08 = Field(alias="AUD-08")


class AuditConfig(StrictModel):
    schema_version: Literal[1]
    fuente: NonEmpty
    pruebas: AuditTests


# --- generator.yaml ------------------------------------------------------------------------


class CoopParams(StrictModel):
    nombre: NonEmpty
    asociados: int = Field(ge=20)
    recepciones_por_mes: int = Field(ge=50)
    ventas_insumos_por_mes: int = Field(ge=20)
    plantas: list[NonEmpty] = Field(min_length=2, max_length=2)
    localidades: list[NonEmpty] = Field(min_length=1)


class TruckParams(StrictModel):
    carga_kg: tuple[int, int]
    tara_kg: tuple[int, int]

    @model_validator(mode="after")
    def _ranges(self) -> "TruckParams":
        _check_range(self.carga_kg, "carga_kg")
        _check_range(self.tara_kg, "tara_kg")
        return self


class MoistureParams(StrictModel):
    media: float
    desvio: float = Field(gt=0)
    min: float
    max: float


class LiquidationParams(StrictModel):
    probabilidad: float = Field(gt=0, le=1)
    fraccion_saldo: tuple[float, float]
    descuento_precio: tuple[float, float]


class InputProduct(StrictModel):
    codigo: NonEmpty
    descripcion: NonEmpty
    unidad: NonEmpty
    precio: int = Field(gt=0)
    cantidad: tuple[int, int]


class GeneratorConfig(StrictModel):
    schema_version: Literal[1]
    fuente: NonEmpty
    periodos: list[Annotated[str, Field(pattern=r"^\d{4}-\d{2}$")]] = Field(
        min_length=2, max_length=2
    )
    campania: NonEmpty
    rango_documento: tuple[int, int]
    cooperativas: dict[Literal["COOP-A", "COOP-B", "COOP-C", "COOP-D"], CoopParams]
    camion: TruckParams
    mezcla_recepciones: dict[str, dict[Grain, float]]
    humedad: dict[Grain, MoistureParams]
    peso_dia_semana: list[float] = Field(min_length=7, max_length=7)
    stock_inicial_kg: dict[Grain, tuple[int, int]]
    despacho_fraccion: dict[Grain, tuple[float, float]]
    destinos: dict[Grain, list[NonEmpty]]
    perdida_almacenamiento: tuple[float, float]
    liquidacion: LiquidationParams
    insumos: list[InputProduct] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> "GeneratorConfig":
        if len(self.cooperativas) != 4:
            raise ValueError("cooperativas must define COOP-A, COOP-B, COOP-C and COOP-D")
        for period in self.periodos:
            if period not in self.mezcla_recepciones:
                raise ValueError(f"mezcla_recepciones has no entry for {period}")
        for period, mix in self.mezcla_recepciones.items():
            if abs(sum(mix.values()) - 1) > 1e-9:
                raise ValueError(f"mezcla_recepciones[{period}] must add up to 1")
            for grain in mix:
                if grain not in self.humedad:
                    raise ValueError(f"humedad has no entry for {grain}")
        _check_range(self.rango_documento, "rango_documento")
        return self


# --- loading -------------------------------------------------------------------------------


def _format_errors(path: Path, exc: ValidationError) -> str:
    lines = [
        f"{path.as_posix()} no es válido (cada campo obligatorio y su fuente tienen que estar):"
    ]
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "<raíz>"
        lines.append(f"  - {location}: {error['msg']}")
    return "\n".join(lines)


def load_yaml[T: BaseModel](path: Path, model: type[T]) -> T:
    """Read a YAML file and validate it, raising ConfigError with a readable message."""
    try:
        raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"falta el archivo de configuración: {path.as_posix()}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path.as_posix()} no es YAML válido: {exc}") from exc
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(_format_errors(path, exc)) from None


class Settings(StrictModel):
    mermas: MermasConfig
    precios: PreciosConfig
    granos: GranosConfig
    audit: AuditConfig
    generator: GeneratorConfig


def load_settings(config_dir: Path = CONFIG_DIR) -> Settings:
    """Load and validate every config file."""
    return Settings(
        mermas=load_yaml(config_dir / MERMAS_FILE, MermasConfig),
        precios=load_yaml(config_dir / PRECIOS_FILE, PreciosConfig),
        granos=load_yaml(config_dir / GRANOS_FILE, GranosConfig),
        audit=load_yaml(config_dir / AUDIT_FILE, AuditConfig),
        generator=load_yaml(config_dir / GENERATOR_FILE, GeneratorConfig),
    )


@cache
def default_settings() -> Settings:
    """Settings from the repository's config/ folder, loaded once."""
    return load_settings()


# --- reference/ctg.yaml and quality.yaml (loaded on their own, not part of Settings) -------

CTG_FILE = Path("reference/ctg.yaml")
QUALITY_FILE = Path("quality.yaml")


class CtgSource(StrictModel):
    descripcion: NonEmpty
    publisher: NonEmpty
    url: NonEmpty
    retrieved_on: date
    norma: NonEmpty


class CtgConfig(StrictModel):
    schema_version: Literal[1]
    digitos: int = Field(ge=1, le=20)
    fuente: CtgSource


class Timeliness(StrictModel):
    plazo_dias: int = Field(ge=0)
    plazo_maximo_dias: int = Field(ge=1)

    @model_validator(mode="after")
    def _ordered(self) -> "Timeliness":
        if self.plazo_maximo_dias <= self.plazo_dias:
            raise ValueError("plazo_maximo_dias must be greater than plazo_dias")
        return self


Dimension = Literal["completitud", "validez", "unicidad", "consistencia", "oportunidad"]
DIMENSIONS: tuple[Dimension, ...] = (
    "completitud",
    "validez",
    "unicidad",
    "consistencia",
    "oportunidad",
)


class QualityConfig(StrictModel):
    schema_version: Literal[1]
    fuente: NonEmpty
    umbral_puntaje: float = Field(gt=0, le=1)
    oportunidad: Timeliness
    pesos: dict[Dimension, float]

    @model_validator(mode="after")
    def _all_weights(self) -> "QualityConfig":
        missing = [d for d in DIMENSIONS if d not in self.pesos]
        if missing:
            raise ValueError(f"pesos has no weight for {', '.join(missing)}")
        if any(w < 0 for w in self.pesos.values()) or sum(self.pesos.values()) <= 0:
            raise ValueError("pesos must be non-negative and add up to more than 0")
        return self


def load_ctg(config_dir: Path = CONFIG_DIR) -> CtgConfig:
    return load_yaml(config_dir / CTG_FILE, CtgConfig)


def load_quality(config_dir: Path = CONFIG_DIR) -> QualityConfig:
    return load_yaml(config_dir / QUALITY_FILE, QualityConfig)
