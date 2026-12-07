"""Quality scores per cooperative, entity and batch, in five dimensions (gold/quality_scores).

- completitud: required cells with a value / required cells, over the rows read.
- validez: rows that meet the common format / rows read (duplicates count only in unicidad).
- unicidad: 1 - rows identical to an earlier one in the same batch / rows read.
- consistencia: valid rows that pass the entity's cross checks (for example, a dispatch from a
  plant where the cooperative receives grain) / valid rows. Empty when the entity has none.
- oportunidad: days from the end of the declared period to the reception of the batch, scored
  with config/quality.yaml. Empty when the batch has no period (catalogs).

The score is the weighted mean of the dimensions that apply. A batch the contract could not
read scores 0. A cooperative's score weights its batches by rows.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import cast

from lake import arrow
from lake.config import DIMENSIONS, Dimension, QualityConfig
from lake.contracts import CanonicalEntity
from lake.paths import LakePaths
from lake.quality.schema import CanonicalSchema, Consistency
from lake.transform import BatchResult

SCORES_FILE = "quality_scores.parquet"
SCHEMA: tuple[tuple[str, arrow.ArrowKind], ...] = (
    ("cooperativa_id", "string"),
    ("entidad", "string"),
    ("_batch_id", "string"),
    ("archivo", "string"),
    ("hoja", "string"),
    ("periodo_declarado", "string"),
    ("recibido_el", "timestamp"),
    ("estado", "string"),
    ("error", "string"),
    ("filas_bronze", "int64"),
    ("filas_ignoradas", "int64"),
    ("filas_evaluadas", "int64"),
    ("filas_validas", "int64"),
    ("filas_cuarentena", "int64"),
    ("dias_desde_cierre", "int64"),
    ("completitud", "float64"),
    ("validez", "float64"),
    ("unicidad", "float64"),
    ("consistencia", "float64"),
    ("oportunidad", "float64"),
    ("puntaje", "float64"),
)


def _decimal(value: object) -> Decimal:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _passes(check: Consistency, row: dict[str, object], plants: set[str]) -> bool:
    tolerance = _decimal(check.tolerancia)
    match check.chequeo:
        case "neto_igual_bruto_menos_tara_y_merma":
            expected = (
                _decimal(row["kg_brutos"]) - _decimal(row["kg_tara"]) - _decimal(row["merma_kg"])
            )
            return abs(expected - _decimal(row["kg_netos"])) <= tolerance
        case "importe_igual_kilos_por_precio":
            expected = _decimal(row["kg"]) * _decimal(row["precio_tn"]) / 1000
            return abs(expected - _decimal(row["importe"])) <= tolerance
        case "importe_igual_cantidad_por_precio":
            expected = _decimal(row["cantidad"]) * _decimal(row["precio_unitario"])
            return abs(expected - _decimal(row["importe"])) <= tolerance
        case "planta_con_recepciones":
            return row["planta"] in plants
        case "baja_posterior_al_alta":
            alta, baja = row["fecha_alta"], row["fecha_baja"]
            return baja is None or (
                isinstance(alta, date) and isinstance(baja, date) and baja >= alta
            )


def _period_end(periodo: str | None) -> date | None:
    if periodo is None:
        return None
    year, month = int(periodo[:4]), int(periodo[5:7])
    following = date(year + month // 12, month % 12 + 1, 1)
    return date.fromordinal(following.toordinal() - 1)


def timeliness(days: int, config: QualityConfig) -> float:
    """1 up to the deadline, 0 from the maximum delay on, linear in between."""
    plazo = config.oportunidad.plazo_dias
    maximo = config.oportunidad.plazo_maximo_dias
    if days <= plazo:
        return 1.0
    if days >= maximo:
        return 0.0
    return 1 - (days - plazo) / (maximo - plazo)


def weighted(values: dict[Dimension, float | None], config: QualityConfig) -> float | None:
    present = [(config.pesos[d], v) for d, v in values.items() if v is not None]
    total = sum(w for w, _ in present)
    return None if total == 0 else sum(w * v for w, v in present) / total


def score_batches(
    results: Sequence[BatchResult],
    schemas: dict[CanonicalEntity, CanonicalSchema],
    config: QualityConfig,
) -> list[dict[str, object]]:
    plants: dict[str, set[str]] = {}
    for r in results:
        if r.batch.entidad == "recepciones":
            plants.setdefault(r.batch.cooperativa, set()).update(
                str(row["planta"]) for row in r.valid
            )
    rows: list[dict[str, object]] = []
    for r in results:
        batch = r.batch
        end = _period_end(batch.periodo)
        days = None if end is None else (batch.recibido_el.date() - end).days
        dims: dict[Dimension, float | None] = dict.fromkeys(DIMENSIONS)
        dims["oportunidad"] = None if days is None else timeliness(days, config)
        if r.error is None and r.filas_evaluadas:
            evaluated = r.filas_evaluadas
            invalid = len(r.quarantine) - r.duplicadas
            dims["completitud"] = (
                r.celdas_completas / r.celdas_obligatorias if r.celdas_obligatorias else None
            )
            dims["validez"] = 1 - invalid / evaluated
            dims["unicidad"] = 1 - r.duplicadas / evaluated
            checks = schemas[cast("CanonicalEntity", batch.entidad)].consistencia
            if checks and r.valid:
                coop_plants = plants.get(batch.cooperativa, set())
                passing = sum(
                    1 for row in r.valid if all(_passes(c, row, coop_plants) for c in checks)
                )
                dims["consistencia"] = passing / len(r.valid)
            score = weighted(dims, config)
        elif r.error is None:
            score = weighted(dims, config)
        else:
            for dimension in ("completitud", "validez", "unicidad", "consistencia"):
                dims[dimension] = 0.0
            score = 0.0
        rows.append(
            {
                "cooperativa_id": batch.cooperativa,
                "entidad": batch.entidad,
                "_batch_id": batch.batch_id,
                "archivo": batch.archivo,
                "hoja": batch.hoja,
                "periodo_declarado": batch.periodo,
                "recibido_el": batch.recibido_el,
                "estado": "con_errores" if r.error else "procesado",
                "error": r.error,
                "filas_bronze": r.filas_bronze,
                "filas_ignoradas": r.filas_ignoradas,
                "filas_evaluadas": r.filas_evaluadas,
                "filas_validas": len(r.valid),
                "filas_cuarentena": len(r.quarantine),
                "dias_desde_cierre": days,
                **dims,
                "puntaje": score,
            }
        )
    return rows


def write_scores(paths: LakePaths, rows: list[dict[str, object]]) -> None:
    arrow.write_parquet(arrow.typed_table(rows, SCHEMA), paths.gold / SCORES_FILE)


def read_scores(paths: LakePaths) -> list[dict[str, object]]:
    path = paths.gold / SCORES_FILE
    return arrow.to_records(arrow.read_parquet(path)) if path.exists() else []


@dataclass
class CoopScore:
    cooperativa: str
    lotes: int
    lotes_con_errores: int
    filas: int
    filas_cuarentena: int
    dimensiones: dict[Dimension, float | None]
    puntaje: float
    aprobada: bool


def _weight(row: dict[str, object]) -> int:
    """Rows a batch stands for: rows read, or bronze rows when the contract could not read it."""
    evaluated = int(str(row["filas_evaluadas"]))
    return evaluated if row["estado"] == "procesado" else int(str(row["filas_bronze"]))


def summarize(rows: list[dict[str, object]], config: QualityConfig) -> list[CoopScore]:
    """One score per cooperative: each dimension and the score weighted by batch rows."""
    result: list[CoopScore] = []
    for coop in sorted({str(r["cooperativa_id"]) for r in rows}):
        mine = [r for r in rows if r["cooperativa_id"] == coop]
        dims: dict[Dimension, float | None] = {}
        for dimension in DIMENSIONS:
            pairs = [(_weight(r), r[dimension]) for r in mine if r[dimension] is not None]
            total = sum(w for w, _ in pairs)
            dims[dimension] = sum(w * float(str(v)) for w, v in pairs) / total if total else None
        weights = [(_weight(r), float(str(r["puntaje"] or 0))) for r in mine]
        total = sum(w for w, _ in weights)
        score = sum(w * v for w, v in weights) / total if total else 0.0
        result.append(
            CoopScore(
                coop,
                len(mine),
                sum(1 for r in mine if r["estado"] == "con_errores"),
                sum(_weight(r) for r in mine),
                sum(int(str(r["filas_cuarentena"])) for r in mine),
                dims,
                score,
                score >= config.umbral_puntaje,
            )
        )
    return result
