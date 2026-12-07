"""COOP-C "Santa Clara Demo": modern ERP, nested JSON.

One JSON file per entity with an envelope and an array of records; ISO dates; grains and inputs
by product code, with the catalog in a separate file (sent with the first batch). Source row =
1-based position of the record in the entity array.
"""

import json
from pathlib import Path
from typing import Any

from lake.config import by_grain, default_settings
from lake.generator.model import IMPOSSIBLE_DAY, Coop, Period, Recepcion, Row
from lake.generator.simulate import period_bounds
from lake.generator.writers.common import (
    Context,
    WriteResult,
    collect,
    members_snapshot,
    new_member_ids,
    write_text,
)

GRAIN_CODES = {
    "soja": "GR-01",
    "maiz": "GR-02",
    "trigo": "GR-03",
    "girasol": "GR-04",
    "sorgo": "GR-05",
}
UNKNOWN_CODE = "GR-99"
SYSTEM = "ERP Demo v4.2"


def _campaign(campania: str) -> str:
    return f"{campania[:5]}20{campania[5:]}"  # "2025/26" -> "2025/2026"


def _envelope(coop: Coop, periodo: str, key: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    start, end = period_bounds(periodo)
    return {
        "cooperativa": coop.code,
        "sistema": SYSTEM,
        "exportado_el": f"{end.isoformat()}T23:30:00-03:00",
        "periodo": {"desde": start.isoformat(), "hasta": end.isoformat()},
        "cantidad": len(records),
        key: records,
    }


def _dump(path: Path, payload: dict[str, Any]) -> None:
    write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n", "utf-8")


def _reception(row: Row[Recepcion]) -> dict[str, Any]:
    r = row.rec
    fecha = (
        "{}-{:02d}-{:02d}".format(*IMPOSSIBLE_DAY) if row.impossible_date else r.fecha.isoformat()
    )
    return {
        "id": r.numero,
        "fecha": fecha,
        "ctg": None if "ctg" in row.blank else r.ctg,
        "asociado_id": None if "asociado_id" in row.blank else r.asociado_id,
        "planta": r.planta,
        "producto": GRAIN_CODES.get(r.grano, UNKNOWN_CODE),
        "campania": _campaign(r.campania),
        "pesaje": {"bruto_kg": r.kg_brutos, "tara_kg": r.kg_tara, "neto_kg": r.kg_carga},
        "analisis": {
            "humedad_pct": r.humedad,
            "materias_extranas_pct": r.materias_extranas,
            "granos_danados_pct": r.danados,
        },
        "mermas": {"secado_manipuleo_kg": r.merma_kg},
        "neto_final_kg": r.kg_netos,
        "estado": "CONFIRMADA",
    }


def _catalog() -> dict[str, Any]:
    settings = default_settings()
    products: list[dict[str, Any]] = [
        {
            "codigo": code,
            "descripcion": by_grain(settings.granos.granos, grain).nombre,
            "tipo": "GRANO",
            "unidad": "kg",
        }
        for grain, code in GRAIN_CODES.items()
    ]
    products.extend(
        {"codigo": p.codigo, "descripcion": p.descripcion, "tipo": "INSUMO", "unidad": p.unidad}
        for p in settings.generator.insumos
    )
    return {"sistema": SYSTEM, "productos": products}


def write(coop: Coop, landing: Path) -> WriteResult:
    result = WriteResult()
    for index, period in enumerate(coop.periods):
        folder = landing / coop.code / period.periodo
        ctx = Context(coop, period.periodo, landing)
        if index == 0:
            path = folder / "catalogo_productos.json"
            _dump(path, _catalog())
            result.files.append(path)
        _write_period(result, ctx, coop, period, folder, index)
    return result


def _write_period(
    result: WriteResult, ctx: Context, coop: Coop, period: Period, folder: Path, index: int
) -> None:
    members = members_snapshot(coop, period.periodo)
    path = folder / "asociados.json"
    records: list[dict[str, Any]] = [
        {
            "id": m.rec.asociado_id,
            "cuit": f"{m.rec.cuit[:2]}-{m.rec.cuit[2:10]}-{m.rec.cuit[10:]}",
            "razon_social": m.rec.nombre,
            "tipo_persona": "FISICA" if m.rec.es_persona else "JURIDICA",
            "domicilio": {"localidad": m.rec.localidad, "provincia": m.rec.provincia},
            "fecha_alta": m.rec.fecha_alta.isoformat(),
            "fecha_baja": m.rec.fecha_baja.isoformat() if m.rec.fecha_baja else None,
            "estado": "BAJA" if m.rec.fecha_baja else "ACTIVO",
        }
        for m in members
    ]
    _dump(path, _envelope(coop, period.periodo, "asociados", records))
    collect(
        result,
        members,
        ctx,
        path,
        "asociados",
        1,
        "asociados",
        new_member_ids(coop, period.periodo, index),
    )

    path = folder / "recepciones.json"
    _dump(
        path,
        _envelope(coop, period.periodo, "recepciones", [_reception(r) for r in period.recepciones]),
    )
    collect(result, period.recepciones, ctx, path, "recepciones", 1, "recepciones")

    path = folder / "liquidaciones.json"
    records = [
        {
            "numero": f"LP-{r.rec.numero:08d}",
            "fecha": r.rec.fecha.isoformat(),
            "asociado_id": r.rec.asociado_id,
            "producto": GRAIN_CODES[r.rec.grano],
            "campania": _campaign(r.rec.campania),
            "kilos": r.rec.kg,
            "precio": {"valor": r.rec.precio_tn, "moneda": r.rec.moneda, "unidad": "tn"},
            "importe_total": float(r.rec.importe),
        }
        for r in period.liquidaciones
    ]
    _dump(path, _envelope(coop, period.periodo, "liquidaciones", records))
    collect(result, period.liquidaciones, ctx, path, "liquidaciones", 1, "liquidaciones")

    path = folder / "despachos.json"
    records = [
        {
            "numero": f"DS-{r.rec.numero:06d}",
            "fecha": r.rec.fecha.isoformat(),
            "ctg": r.rec.ctg,
            "planta": r.rec.planta,
            "producto": GRAIN_CODES[r.rec.grano],
            "destino": {"nombre": r.rec.destino},
            "kilos_netos": r.rec.kg_netos,
        }
        for r in period.despachos
    ]
    _dump(path, _envelope(coop, period.periodo, "despachos", records))
    collect(result, period.despachos, ctx, path, "despachos", 1, "despachos")

    path = folder / "ventas_insumos.json"
    records = [
        {
            "comprobante": {
                "tipo": f"FACTURA_{r.rec.tipo}",
                "punto_venta": r.rec.punto_venta,
                "numero": r.rec.numero,
            },
            "fecha": r.rec.fecha.isoformat(),
            "cliente": {"asociado_id": r.rec.asociado_id, "cuit": r.rec.cuit},
            "items": [
                {
                    "producto": item.codigo,
                    "cantidad": item.cantidad,
                    "precio_unitario": item.precio_unitario,
                    "subtotal": float(item.subtotal),
                }
                for item in r.rec.items
            ],
            "total": float(r.rec.total),
        }
        for r in period.ventas
    ]
    _dump(path, _envelope(coop, period.periodo, "ventas", records))
    collect(result, period.ventas, ctx, path, "ventas_insumos", 1, "ventas")

    path = folder / "stock.json"
    records = [
        {
            "planta": r.rec.planta,
            "producto": GRAIN_CODES[r.rec.grano],
            "fecha_cierre": r.rec.fecha_cierre.isoformat(),
            "existencia_kg": r.rec.kg,
        }
        for r in period.stock
    ]
    _dump(path, _envelope(coop, period.periodo, "stock", records))
    collect(result, period.stock, ctx, path, "stock_declarado", 1, "stock")
