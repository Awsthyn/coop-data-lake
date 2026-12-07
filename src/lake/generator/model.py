"""In-memory records of the fictitious scenario, before each cooperative writes them its way.

These records use the common-format vocabulary so the generator can reason about them, but they
are NOT the silver schema: silver is defined by the ingestion contracts in a later phase.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

ErrorType = Literal["calidad", "auditoria"]
GrainCode = str  # canonical grain code, or an unknown one planted as a quality error

UNKNOWN_GRAIN = "colza"


@dataclass(frozen=True)
class Planted:
    """A planted error, as it will appear in the answer key."""

    tipo: ErrorType
    codigo: str  # AUD-xx for audit errors, quarantine reason for quality errors
    detalle: str


@dataclass
class Asociado:
    asociado_id: str
    cuit: str
    nombre: str
    localidad: str
    provincia: str
    fecha_alta: date
    fecha_baja: date | None
    es_persona: bool
    condicion_iva: Literal["A", "B"]  # invoice type the member receives

    def active_on(self, day: date) -> bool:
        return self.fecha_alta <= day and (self.fecha_baja is None or day <= self.fecha_baja)


@dataclass
class Recepcion:
    fecha: date
    ctg: str
    asociado_id: str
    planta: str
    grano: GrainCode
    campania: str
    kg_brutos: int
    kg_tara: int
    humedad: float
    merma_kg: int
    materias_extranas: float
    danados: float
    numero: int = 0

    @property
    def kg_carga(self) -> int:
        """Scale net weight (gross - tare), before shrink."""
        return self.kg_brutos - self.kg_tara

    @property
    def kg_netos(self) -> int:
        """Net weight after shrink: what the member is credited."""
        return self.kg_carga - self.merma_kg


@dataclass
class Liquidacion:
    fecha: date
    asociado_id: str
    grano: GrainCode
    campania: str
    kg: int
    precio_tn: int
    moneda: str
    numero: int = 0

    @property
    def importe(self) -> Decimal:
        return (Decimal(self.kg) * Decimal(self.precio_tn) / Decimal(1000)).quantize(
            Decimal("0.01")
        )


@dataclass
class Despacho:
    fecha: date
    ctg: str
    planta: str
    grano: GrainCode
    destino: str
    kg_netos: int
    numero: int = 0


@dataclass
class Item:
    codigo: str
    descripcion: str
    unidad: str
    cantidad: int
    precio_unitario: int

    @property
    def subtotal(self) -> Decimal:
        return Decimal(self.cantidad * self.precio_unitario)


@dataclass
class VentaInsumo:
    fecha: date
    tipo: Literal["A", "B"]
    punto_venta: int
    asociado_id: str
    cuit: str
    items: list[Item]
    numero: int = 0

    @property
    def total(self) -> Decimal:
        return sum((item.subtotal for item in self.items), Decimal(0))


@dataclass
class Stock:
    planta: str
    grano: GrainCode
    fecha_cierre: date
    kg: int


@dataclass
class Row[T]:
    """A record as it will be written, with the planted error it carries, if any.

    `impossible_date` and `blank` are rendering instructions for quality errors that a typed
    record cannot hold (a date like 31/04 or an empty required field).
    """

    rec: T
    planted: Planted | None = None
    impossible_date: bool = False
    blank: tuple[str, ...] = ()


@dataclass
class Period:
    periodo: str  # AAAA-MM
    recepciones: list[Row[Recepcion]] = field(default_factory=lambda: [])
    liquidaciones: list[Row[Liquidacion]] = field(default_factory=lambda: [])
    despachos: list[Row[Despacho]] = field(default_factory=lambda: [])
    ventas: list[Row[VentaInsumo]] = field(default_factory=lambda: [])
    stock: list[Row[Stock]] = field(default_factory=lambda: [])


@dataclass(frozen=True)
class Correction:
    """A file sent with a typo and re-sent corrected in the next batch (COOP-B)."""

    periodo: str
    stock_index: int
    wrong_kg: int


@dataclass
class Coop:
    code: str
    nombre: str
    plantas: list[str]
    asociados: list[Row[Asociado]]
    periods: list[Period]
    correction: Correction | None = None


@dataclass(frozen=True)
class AnswerRow:
    """One planted error in data/answer_key.csv."""

    cooperativa: str
    periodo: str
    archivo: str  # relative to data/landing, with forward slashes
    hoja: str  # sheet (xlsx) or array key (json); empty for csv
    fila_origen: int
    entidad: str
    tipo: ErrorType
    codigo: str
    detalle: str


IMPOSSIBLE_DAY = (2026, 4, 31)  # rendered as a date that does not exist
