"""Which errors are planted where. This is the generator's script, not domain data.

Audit errors go in rows that pass data quality; quality errors are extra rows that do not feed
liquidations or stock, so quarantining them never creates an audit finding.
"""

from dataclasses import dataclass
from typing import Literal

CoopCode = Literal["COOP-A", "COOP-B", "COOP-C", "COOP-D"]


@dataclass(frozen=True)
class AuditCase:
    prueba: str
    coop: CoopCode
    periodo: str
    variante: str


AUDIT_PLAN: tuple[AuditCase, ...] = (
    AuditCase("AUD-01", "COOP-A", "2026-04", "mismo_mes"),
    AuditCase("AUD-01", "COOP-C", "2026-05", "mes_anterior"),
    AuditCase("AUD-01", "COOP-D", "2026-04", "mismo_mes"),
    AuditCase("AUD-02", "COOP-A", "2026-05", "exceso"),
    AuditCase("AUD-02", "COOP-B", "2026-04", "exceso"),
    AuditCase("AUD-02", "COOP-C", "2026-04", "exceso"),
    AuditCase("AUD-03", "COOP-A", "2026-04", "merma_de_mas"),
    AuditCase("AUD-03", "COOP-B", "2026-05", "merma_sin_humedad"),
    AuditCase("AUD-03", "COOP-C", "2026-05", "merma_de_menos"),
    AuditCase("AUD-04", "COOP-A", "2026-05", "alto"),
    AuditCase("AUD-04", "COOP-B", "2026-04", "bajo"),
    AuditCase("AUD-04", "COOP-C", "2026-05", "alto"),
    AuditCase("AUD-05", "COOP-A", "2026-05", "recepcion_post_baja"),
    AuditCase("AUD-05", "COOP-B", "2026-04", "venta_post_baja"),
    AuditCase("AUD-05", "COOP-C", "2026-05", "recepcion_fuera_padron"),
    AuditCase("AUD-06", "COOP-A", "2026-04", "padron"),
    AuditCase("AUD-06", "COOP-B", "2026-05", "venta"),
    AuditCase("AUD-06", "COOP-C", "2026-05", "padron_alta_nueva"),
    AuditCase("AUD-07", "COOP-A", "2026-04", "salto_2"),
    AuditCase("AUD-07", "COOP-B", "2026-05", "salto_1"),
    AuditCase("AUD-07", "COOP-C", "2026-04", "duplicado"),
    AuditCase("AUD-08", "COOP-A", "2026-05", "faltante"),
    AuditCase("AUD-08", "COOP-C", "2026-04", "faltante"),
    AuditCase("AUD-08", "COOP-D", "2026-05", "sobrante"),
)

QualityReason = Literal[
    "fecha_invalida",
    "kg_negativo",
    "grano_desconocido",
    "campo_obligatorio_vacio",
    "fila_duplicada",
    "cuit_formato_invalido",
]


@dataclass(frozen=True)
class QualityCase:
    motivo: QualityReason
    coop: CoopCode
    periodo: str
    entidad: Literal["recepciones", "ventas_insumos", "asociados"]
    campo: str = ""  # for campo_obligatorio_vacio: which field is blank


# fecha_invalida only in April: it is rendered as 31/04, a day that does not exist.
QUALITY_PLAN: tuple[QualityCase, ...] = (
    QualityCase("fecha_invalida", "COOP-A", "2026-04", "recepciones"),
    QualityCase("kg_negativo", "COOP-A", "2026-04", "recepciones"),
    QualityCase("fila_duplicada", "COOP-A", "2026-04", "recepciones"),
    QualityCase("grano_desconocido", "COOP-A", "2026-05", "recepciones"),
    QualityCase("campo_obligatorio_vacio", "COOP-A", "2026-05", "recepciones", "ctg"),
    QualityCase("fecha_invalida", "COOP-B", "2026-04", "recepciones"),
    QualityCase("kg_negativo", "COOP-B", "2026-04", "recepciones"),
    QualityCase("fila_duplicada", "COOP-B", "2026-04", "ventas_insumos"),
    QualityCase("grano_desconocido", "COOP-B", "2026-05", "recepciones"),
    QualityCase("campo_obligatorio_vacio", "COOP-B", "2026-05", "recepciones", "asociado_id"),
    QualityCase("cuit_formato_invalido", "COOP-B", "2026-05", "asociados"),
    QualityCase("fecha_invalida", "COOP-C", "2026-04", "recepciones"),
    QualityCase("campo_obligatorio_vacio", "COOP-C", "2026-04", "recepciones", "ctg"),
    QualityCase("kg_negativo", "COOP-C", "2026-05", "recepciones"),
    QualityCase("grano_desconocido", "COOP-C", "2026-05", "recepciones"),
    QualityCase("fila_duplicada", "COOP-C", "2026-05", "recepciones"),
    QualityCase("fecha_invalida", "COOP-D", "2026-04", "recepciones"),
    QualityCase("fila_duplicada", "COOP-D", "2026-04", "recepciones"),
    QualityCase("kg_negativo", "COOP-D", "2026-05", "recepciones"),
    QualityCase("grano_desconocido", "COOP-D", "2026-05", "recepciones"),
    QualityCase("campo_obligatorio_vacio", "COOP-D", "2026-05", "recepciones", "ctg"),
)

# COOP-B sends April with a typo in one stock cell and re-sends it corrected with May.
CORRECTED_COOP: CoopCode = "COOP-B"
# COOP-A re-sends its April member list, byte for byte, with May.
RESENT_COOP: CoopCode = "COOP-A"
