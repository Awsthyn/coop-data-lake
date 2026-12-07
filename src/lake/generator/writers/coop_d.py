"""COOP-D "El Ombú Demo": a new format with no ingestion contract yet.

Comma-separated UTF-8 files with BOM, long Spanish headers, dd-mm-yyyy dates, decimal point and
file names that do not match the common entities ("ingresos", "salidas", "existencias").
Stock comes in tonnes, not kilograms. Source row = physical line (header is line 1).
"""

import csv
import io
from datetime import date
from pathlib import Path

from lake.generator.model import IMPOSSIBLE_DAY, Coop, Period, Recepcion, Row
from lake.generator.writers.common import (
    Context,
    WriteResult,
    collect,
    members_snapshot,
    new_member_ids,
    write_text,
)

GRAIN_NAMES = {
    "soja": "Soja",
    "maiz": "Maíz",
    "trigo": "Trigo",
    "girasol": "Girasol",
    "sorgo": "Sorgo",
}
UNKNOWN_NAME = "Colza"


def _date(value: date | None) -> str:
    return "" if value is None else value.strftime("%d-%m-%Y")


def _write(path: Path, header: list[str], lines: list[list[str]]) -> None:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(lines)
    write_text(path, buffer.getvalue(), "utf-8", bom=True)


def _reception(row: Row[Recepcion]) -> list[str]:
    r = row.rec
    fecha = "{2:02d}-{1:02d}-{0}".format(*IMPOSSIBLE_DAY) if row.impossible_date else _date(r.fecha)
    return [
        fecha,
        str(r.numero),
        "" if "ctg" in row.blank else r.ctg,
        "" if "asociado_id" in row.blank else r.asociado_id,
        GRAIN_NAMES.get(r.grano, UNKNOWN_NAME),
        r.campania.replace("/", "-20"),
        r.planta,
        str(r.kg_brutos),
        str(r.kg_tara),
        f"{r.humedad:.1f}",
        str(r.merma_kg),
        str(r.kg_netos),
    ]


def write(coop: Coop, landing: Path) -> WriteResult:
    result = WriteResult()
    for index, period in enumerate(coop.periods):
        _write_period(result, Context(coop, period.periodo, landing), coop, period, index)
    return result


def _write_period(
    result: WriteResult, ctx: Context, coop: Coop, period: Period, index: int
) -> None:
    folder = ctx.landing / coop.code / period.periodo
    suffix = period.periodo

    members = members_snapshot(coop, period.periodo)
    path = folder / f"productores_{suffix}.csv"
    _write(
        path,
        ["Código", "Productor", "CUIT", "Localidad", "Provincia", "Ingreso", "Egreso"],
        [
            [
                m.rec.asociado_id,
                m.rec.nombre,
                m.rec.cuit,
                m.rec.localidad,
                m.rec.provincia,
                _date(m.rec.fecha_alta),
                _date(m.rec.fecha_baja),
            ]
            for m in members
        ],
    )
    collect(
        result, members, ctx, path, "asociados", 2, "", new_member_ids(coop, period.periodo, index)
    )

    path = folder / f"ingresos_cereal_{suffix}.csv"
    _write(
        path,
        ["Fecha Ingreso", "Ticket", "Carta de Porte (CTG)", "Código Productor", "Cereal", "Campaña",
         "Planta", "Peso Bruto", "Tara", "Humedad", "Merma Secado", "Peso Neto"],
        [_reception(r) for r in period.recepciones],
    )  # fmt: skip
    collect(result, period.recepciones, ctx, path, "recepciones", 2)

    path = folder / f"liquidaciones_productores_{suffix}.csv"
    _write(
        path,
        ["Fecha", "Liquidación", "Código Productor", "Cereal", "Campaña", "Kilos",
         "Precio por Tonelada", "Moneda", "Total"],
        [
            [
                _date(r.rec.fecha),
                f"L{r.rec.numero:07d}",
                r.rec.asociado_id,
                GRAIN_NAMES[r.rec.grano],
                r.rec.campania.replace("/", "-20"),
                str(r.rec.kg),
                f"{r.rec.precio_tn:.2f}",
                r.rec.moneda,
                f"{r.rec.importe:.2f}",
            ]
            for r in period.liquidaciones
        ],
    )  # fmt: skip
    collect(result, period.liquidaciones, ctx, path, "liquidaciones", 2)

    path = folder / f"salidas_cereal_{suffix}.csv"
    _write(
        path,
        [
            "Fecha Salida",
            "Remito",
            "Carta de Porte (CTG)",
            "Planta",
            "Cereal",
            "Destino",
            "Peso Neto",
        ],
        [
            [
                _date(r.rec.fecha),
                f"R-{r.rec.numero:06d}",
                r.rec.ctg,
                r.rec.planta,
                GRAIN_NAMES[r.rec.grano],
                r.rec.destino,
                str(r.rec.kg_netos),
            ]
            for r in period.despachos
        ],
    )
    collect(result, period.despachos, ctx, path, "despachos", 2)

    path = folder / f"facturacion_insumos_{suffix}.csv"
    _write(
        path,
        ["Fecha", "Tipo", "Punto de Venta", "Número", "Código Productor", "CUIT", "Producto",
         "Cantidad", "Unidad", "Precio Unitario", "Total"],
        [
            [
                _date(r.rec.fecha),
                f"Factura {r.rec.tipo}",
                str(r.rec.punto_venta),
                str(r.rec.numero),
                r.rec.asociado_id,
                r.rec.cuit,
                r.rec.items[0].descripcion,
                str(r.rec.items[0].cantidad),
                r.rec.items[0].unidad,
                f"{r.rec.items[0].precio_unitario:.2f}",
                f"{r.rec.total:.2f}",
            ]
            for r in period.ventas
        ],
    )  # fmt: skip
    collect(result, period.ventas, ctx, path, "ventas_insumos", 2)

    path = folder / f"existencias_{suffix}.csv"
    _write(
        path,
        ["Planta", "Cereal", "Fecha", "Toneladas"],
        [
            [
                r.rec.planta,
                GRAIN_NAMES[r.rec.grano],
                _date(r.rec.fecha_cierre),
                f"{r.rec.kg / 1000:.3f}",
            ]
            for r in period.stock
        ],
    )
    collect(result, period.stock, ctx, path, "stock_declarado", 2)
