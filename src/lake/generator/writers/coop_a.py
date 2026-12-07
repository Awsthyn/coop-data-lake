"""COOP-A "Laguna Seca Demo": legacy ERP export.

One CSV per entity, `;` separator, decimal comma and thousands dot, dd/mm/yyyy dates, Latin-1,
CRLF line endings and abbreviated headers. Source row = physical line (header is line 1).
In May it re-sends April's member file byte for byte.
"""

from datetime import date
from pathlib import Path

from lake.generator.model import IMPOSSIBLE_DAY, Coop, Period, Recepcion, Row
from lake.generator.writers.common import (
    Context,
    WriteResult,
    collect,
    members_snapshot,
    thousands,
    write_text,
)

GRAIN_CODES = {"soja": "SJ", "maiz": "MZ", "trigo": "TR", "girasol": "GI", "sorgo": "SG"}
UNKNOWN_CODE = "CZ"
ENCODING = "latin-1"
RECEP_HEADER: list[str] = [
    "NRO_REC", "FEC", "NRO_CTG", "COD_SOC", "PLTA", "GRANO", "CAMP", "KGS_BRUT", "KGS_TARA", "HUM",
    "MERMA_KG", "KGS_NETO",
]  # fmt: skip
FACT_HEADER: list[str] = [
    "TIPO", "PTO_VTA", "NRO_CPTE", "FEC", "COD_SOC", "CUIT", "COD_ART", "DESC_ART", "CANT", "UNID",
    "P_UNIT", "IMPORTE",
]  # fmt: skip


def _date(day: date | None) -> str:
    return "" if day is None else day.strftime("%d/%m/%Y")


def _grain(code: str) -> str:
    return GRAIN_CODES.get(code, UNKNOWN_CODE)


def _campaign(campania: str) -> str:
    return campania[2:]  # "2025/26" -> "25/26"


def _write(path: Path, header: list[str], lines: list[list[str]]) -> None:
    text = "\n".join(";".join(cells) for cells in [header, *lines]) + "\n"
    write_text(path, text, ENCODING, newline="\r\n")


def _reception(row: Row[Recepcion]) -> list[str]:
    r = row.rec
    fecha = "{2:02d}/{1:02d}/{0}".format(*IMPOSSIBLE_DAY) if row.impossible_date else _date(r.fecha)
    return [
        str(r.numero),
        fecha,
        "" if "ctg" in row.blank else r.ctg,
        "" if "asociado_id" in row.blank else r.asociado_id,
        r.planta,
        _grain(r.grano),
        _campaign(r.campania),
        thousands(r.kg_brutos),
        thousands(r.kg_tara),
        f"{r.humedad:.1f}".replace(".", ","),
        thousands(r.merma_kg),
        thousands(r.kg_netos),
    ]


def write(coop: Coop, landing: Path) -> WriteResult:
    result = WriteResult()
    first = coop.periods[0].periodo
    members_path: Path | None = None
    for index, period in enumerate(coop.periods):
        folder = landing / coop.code / period.periodo
        stamp = period.periodo.replace("-", "")
        ctx = Context(coop, period.periodo, landing)

        if index == 0:
            members = members_snapshot(coop, first)
            members_path = folder / f"ASOC_{stamp}.csv"
            _write(
                members_path,
                ["COD_SOC", "CUIT", "APE_NOM", "LOCALIDAD", "PCIA", "F_ALTA", "F_BAJA"],
                [
                    [
                        m.rec.asociado_id,
                        m.rec.cuit,
                        m.rec.nombre.upper(),
                        m.rec.localidad.upper(),
                        m.rec.provincia.upper(),
                        _date(m.rec.fecha_alta),
                        _date(m.rec.fecha_baja),
                    ]
                    for m in members
                ],
            )
            collect(result, members, ctx, members_path, "asociados", 2)
        else:
            if members_snapshot(coop, period.periodo) != members_snapshot(coop, first):
                raise RuntimeError("COOP-A must not change its member list between periods")
            assert members_path is not None
            resent = folder / members_path.name
            resent.parent.mkdir(parents=True, exist_ok=True)
            resent.write_bytes(members_path.read_bytes())
            result.files.append(resent)

        _write_period(result, ctx, period, folder, stamp)
    return result


def _write_period(
    result: WriteResult, ctx: Context, period: Period, folder: Path, stamp: str
) -> None:
    path = folder / f"RECEP_{stamp}.csv"
    _write(
        path,
        RECEP_HEADER,
        [_reception(r) for r in period.recepciones],
    )
    collect(result, period.recepciones, ctx, path, "recepciones", 2)

    path = folder / f"LIQ_{stamp}.csv"
    _write(
        path,
        ["NRO_LIQ", "FEC_LIQ", "COD_SOC", "GRANO", "CAMP", "KGS", "PRECIO_TN", "MON", "IMPORTE"],
        [
            [
                str(r.rec.numero),
                _date(r.rec.fecha),
                r.rec.asociado_id,
                _grain(r.rec.grano),
                _campaign(r.rec.campania),
                thousands(r.rec.kg),
                thousands(r.rec.precio_tn, 2),
                "$",
                thousands(r.rec.importe, 2),
            ]
            for r in period.liquidaciones
        ],
    )
    collect(result, period.liquidaciones, ctx, path, "liquidaciones", 2)

    path = folder / f"DESP_{stamp}.csv"
    _write(
        path,
        ["NRO_DESP", "FEC", "NRO_CTG", "PLTA", "GRANO", "DESTINO", "KGS_NETO"],
        [
            [
                str(r.rec.numero),
                _date(r.rec.fecha),
                r.rec.ctg,
                r.rec.planta,
                _grain(r.rec.grano),
                r.rec.destino.upper(),
                thousands(r.rec.kg_netos),
            ]
            for r in period.despachos
        ],
    )
    collect(result, period.despachos, ctx, path, "despachos", 2)

    path = folder / f"FACT_INS_{stamp}.csv"
    lines: list[list[str]] = []
    for r in period.ventas:
        item = r.rec.items[0]
        lines.append(
            [
                f"F{r.rec.tipo}",
                f"{r.rec.punto_venta:04d}",
                f"{r.rec.numero:08d}",
                _date(r.rec.fecha),
                r.rec.asociado_id,
                r.rec.cuit,
                str(1000 + int(item.codigo.split("-")[1])),
                item.descripcion.upper(),
                thousands(item.cantidad),
                item.unidad.upper(),
                thousands(item.precio_unitario, 2),
                thousands(r.rec.total, 2),
            ]
        )
    _write(
        path,
        FACT_HEADER,
        lines,
    )
    collect(result, period.ventas, ctx, path, "ventas_insumos", 2)

    path = folder / f"STOCK_{stamp}.csv"
    _write(
        path,
        ["PLTA", "GRANO", "FEC_CIERRE", "KGS"],
        [
            [r.rec.planta, _grain(r.rec.grano), _date(r.rec.fecha_cierre), thousands(r.rec.kg)]
            for r in period.stock
        ],
    )
    collect(result, period.stock, ctx, path, "stock_declarado", 2)
