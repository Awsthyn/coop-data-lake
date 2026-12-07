"""COOP-B "Los Aromos Demo": hand-made Excel workbooks.

One workbook per month, one sheet per entity. Each sheet has a title and blank rows before the
header, merged cells (title, and the date column within a day), a totals row at the end, grains
and CUIT written in several ways and some dates typed as text. Source row = Excel row number.
April is sent with a typo in one stock cell and re-sent corrected together with May.
"""

from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from lake import cuit
from lake.generator.model import IMPOSSIBLE_DAY, Coop, Period, Row, Stock
from lake.generator.writers.common import (
    Context,
    WriteResult,
    collect,
    members_snapshot,
    month_name,
    new_member_ids,
    normalize_zip,
)

GRAIN_SPELLINGS = {
    "soja": ("Soja", "SOJA", "soja", "Soja 1ra", "soja 1ra", "Soja 2da", "SOJA 1RA"),
    "maiz": ("Maíz", "MAIZ", "maiz", "Maiz", "Maíz 1ra", "Maíz tardío"),
    "trigo": ("Trigo", "TRIGO", "Trigo pan"),
}
UNKNOWN_SPELLING = "Colza"
FIXED_TIMESTAMP = datetime(2026, 1, 1)

Cell = str | int | float | datetime | None


def _grain(code: str, seed: int) -> str:
    spellings = GRAIN_SPELLINGS.get(code)
    if spellings is None:
        return UNKNOWN_SPELLING
    return spellings[seed % len(spellings)]


def _cuit(raw: str, seed: int) -> str:
    if len(raw) != 11:
        return raw
    style = seed % 4
    if style == 0:
        return cuit.with_dashes(raw)
    if style == 1:
        return raw
    if style == 2:
        return f"{raw[:2]} {raw[2:10]} {raw[10:]}"
    return f"{cuit.with_dashes(raw)} "


def _date(day: date, impossible: bool = False) -> datetime | str:
    """Most days as real Excel dates; one in three typed as text, as people do."""
    if impossible:
        return "{2:02d}/{1:02d}/{0}".format(*IMPOSSIBLE_DAY)
    if day.toordinal() % 3 == 0:
        return day.strftime("%d/%m/%Y")
    return datetime(day.year, day.month, day.day)


class Sheet:
    """Writes one entity sheet with the layout a person would build by hand."""

    def __init__(self, wb: Workbook, name: str, title: str, subtitle: str, header_row: int) -> None:
        self.ws: Worksheet = wb.create_sheet(name)
        self.title = title
        self.subtitle = subtitle
        self.header_row = header_row

    @property
    def first_data_row(self) -> int:
        return self.header_row + 1

    def fill(
        self,
        headers: list[str],
        rows: list[list[Cell]],
        totals: list[int] | None = None,
        merge_first_column: bool = False,
        footer: str | None = None,
    ) -> None:
        ws = self.ws
        width = len(headers)
        last = get_column_letter(width)
        ws["A1"] = self.title
        ws["A1"].font = Font(bold=True, size=13)
        ws.merge_cells(f"A1:{last}1")
        ws["A2"] = self.subtitle
        ws.merge_cells(f"A2:{last}2")
        for col, header in enumerate(headers, start=1):
            cell = ws.cell(row=self.header_row, column=col, value=header)
            cell.font = Font(bold=True)
            cell.alignment = Alignment(horizontal="center", wrap_text=True)
            ws.column_dimensions[get_column_letter(col)].width = max(12, len(header) + 4)
        for offset, values in enumerate(rows):
            for col, value in enumerate(values, start=1):
                cell = ws.cell(row=self.first_data_row + offset, column=col, value=value)
                if isinstance(value, datetime):
                    cell.number_format = "DD/MM/YYYY"
        if merge_first_column:
            self._merge_runs(rows)
        end = self.first_data_row + len(rows) - 1
        if totals:
            total_row = end + 2
            ws.cell(row=total_row, column=1, value="TOTALES").font = Font(bold=True)
            for col in totals:
                total = sum(v for row in rows if isinstance(v := row[col - 1], int | float))
                ws.cell(row=total_row, column=col, value=total).font = Font(bold=True)
        if footer:
            ws.cell(row=end + 2, column=1, value=footer).font = Font(italic=True)

    def _merge_runs(self, rows: list[list[Cell]]) -> None:
        """Merge consecutive equal dates in column A, as when a date is typed once per day."""
        start = 0
        for index in range(1, len(rows) + 1):
            if index < len(rows) and rows[index][0] == rows[start][0]:
                self.ws.cell(row=self.first_data_row + index, column=1, value=None)
                continue
            if index - start > 1:
                first = self.first_data_row + start
                last = self.first_data_row + index - 1
                self.ws.merge_cells(start_row=first, start_column=1, end_row=last, end_column=1)
                self.ws.cell(row=first, column=1).alignment = Alignment(vertical="top")
            start = index


def _members_by_id(coop: Coop) -> dict[str, tuple[str, str]]:
    return {r.rec.asociado_id: (r.rec.nombre, r.rec.cuit) for r in coop.asociados}


def _workbook(
    coop: Coop,
    ctx: Context,
    period: Period,
    path: Path,
    stock_rows: list[Row[Stock]],
    result: WriteResult | None,
    index: int,
) -> None:
    """Write one month workbook; answers are collected only when `result` is given."""
    wb = Workbook()
    default = wb.active
    if default is not None:
        wb.remove(default)
    wb.properties.creator = "Administración"
    wb.properties.created = FIXED_TIMESTAMP
    wb.properties.modified = FIXED_TIMESTAMP
    month = f"{month_name(period.periodo).upper()} {period.periodo[:4]}"
    title = f"COOP. AGRÍCOLA LOS AROMOS DEMO - {{}} - {month}"
    names = _members_by_id(coop)

    def sheet(name: str, header_row: int = 4) -> Sheet:
        return Sheet(wb, name, title.format(name.upper()), f"Período: {month.lower()}", header_row)

    def record[T](
        rows: Sequence[Row[T]], target: Sheet, entidad: str, only: set[str] | None = None
    ) -> None:
        if result is not None:
            collect(result, rows, ctx, path, entidad, target.first_data_row, target.ws.title, only)

    # Padrón: an extra "updated on" line pushes the header one row down.
    members = members_snapshot(coop, period.periodo)
    padron = sheet("Padrón", header_row=5)
    padron.ws["A3"] = f"Actualizado al {date.fromisoformat(period.periodo + '-01'):%d/%m/%Y}"
    padron.fill(
        [
            "N° Socio",
            "Apellido y Nombre / Razón Social",
            "CUIT",
            "Localidad",
            "Fecha Alta",
            "Fecha Baja",
        ],
        [
            [
                int(m.rec.asociado_id),
                m.rec.nombre,
                _cuit(m.rec.cuit, int(m.rec.asociado_id)),
                m.rec.localidad,
                _date(m.rec.fecha_alta),
                _date(m.rec.fecha_baja) if m.rec.fecha_baja else None,
            ]
            for m in members
        ],
        footer=f"Total socios: {len(members)}",
    )
    record(members, padron, "asociados", new_member_ids(coop, period.periodo, index))

    recep = sheet("Recepciones")
    recep_rows: list[list[Cell]] = []
    for r in period.recepciones:
        rec = r.rec
        blank_member = "asociado_id" in r.blank
        name, raw_cuit = names.get(rec.asociado_id, ("", ""))
        recep_rows.append(
            [
                _date(rec.fecha, r.impossible_date),
                rec.planta,
                None if blank_member else int(rec.asociado_id),
                None if blank_member else name,
                None if blank_member else _cuit(raw_cuit, rec.numero),
                _grain(rec.grano, rec.numero),
                rec.campania,
                None if "ctg" in r.blank else int(rec.ctg),
                rec.kg_brutos,
                rec.kg_tara,
                rec.kg_carga,
                rec.humedad,
                rec.merma_kg,
                rec.kg_netos,
            ]
        )
    recep.fill(
        ["Fecha", "Planta", "N° Socio", "Productor", "CUIT", "Cereal", "Campaña", "C.T.G.",
         "Bruto", "Tara", "Neto", "Hum. %", "Merma", "Neto Final"],
        recep_rows,
        totals=[9, 10, 11, 13, 14],
        merge_first_column=True,
    )  # fmt: skip
    record(period.recepciones, recep, "recepciones")

    liq = sheet("Liquidaciones")
    liq.fill(
        ["Fecha", "N° Liq.", "N° Socio", "Productor", "Cereal", "Campaña", "Kilos",
         "Precio $/tn", "Importe $"],
        [
            [
                _date(r.rec.fecha),
                r.rec.numero,
                int(r.rec.asociado_id),
                names[r.rec.asociado_id][0],
                _grain(r.rec.grano, r.rec.numero),
                r.rec.campania,
                r.rec.kg,
                r.rec.precio_tn,
                float(r.rec.importe),
            ]
            for r in period.liquidaciones
        ],
        totals=[7, 9],
    )  # fmt: skip
    record(period.liquidaciones, liq, "liquidaciones")

    desp = sheet("Despachos")
    desp.fill(
        ["Fecha", "N°", "Planta", "Cereal", "C.T.G.", "Destino", "Kilos"],
        [
            [
                _date(r.rec.fecha),
                r.rec.numero,
                r.rec.planta,
                _grain(r.rec.grano, r.rec.numero),
                int(r.rec.ctg),
                r.rec.destino,
                r.rec.kg_netos,
            ]
            for r in period.despachos
        ],
        totals=[7],
    )
    record(period.despachos, desp, "despachos")

    ins = sheet("Insumos")
    ins_rows: list[list[Cell]] = []
    for r in period.ventas:
        item = r.rec.items[0]
        ins_rows.append(
            [
                _date(r.rec.fecha),
                f"{r.rec.tipo} {r.rec.punto_venta:04d}-{r.rec.numero:08d}",
                int(r.rec.asociado_id),
                names[r.rec.asociado_id][0],
                _cuit(r.rec.cuit, r.rec.numero),
                item.descripcion,
                item.cantidad,
                item.unidad,
                item.precio_unitario,
                float(r.rec.total),
            ]
        )
    ins.fill(
        ["Fecha", "Comprobante", "N° Socio", "Cliente", "CUIT", "Producto", "Cantidad", "Unidad",
         "Precio unit.", "Importe"],
        ins_rows,
        totals=[10],
    )  # fmt: skip
    record(period.ventas, ins, "ventas_insumos")

    stock = sheet("Stock")
    stock.fill(
        ["Planta", "Cereal", "Fecha cierre", "Existencia (kg)"],
        [
            [r.rec.planta, _grain(r.rec.grano, i), _date(r.rec.fecha_cierre), r.rec.kg]
            for i, r in enumerate(stock_rows)
        ],
    )
    record(stock_rows, stock, "stock_declarado")

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    normalize_zip(path)
    if result is not None and path not in result.files:
        result.files.append(path)


def write(coop: Coop, landing: Path) -> WriteResult:
    result = WriteResult()
    correction = coop.correction
    for index, period in enumerate(coop.periods):
        ctx = Context(coop, period.periodo, landing)
        label = f"{month_name(period.periodo).capitalize()} {period.periodo[:4]}"
        path = landing / coop.code / period.periodo / f"Planilla {label}.xlsx"
        if correction is not None and correction.periodo == period.periodo:
            # Original with the typo: superseded, so it adds nothing to the answer key.
            typo = [
                Row(Stock(r.rec.planta, r.rec.grano, r.rec.fecha_cierre, r.rec.kg))
                for r in period.stock
            ]
            typo[correction.stock_index].rec.kg = correction.wrong_kg
            _workbook(coop, ctx, period, path, typo, None, index)
            result.files.append(path)
            following = coop.periods[index + 1].periodo
            fixed = landing / coop.code / following / f"Planilla {label} - CORREGIDA.xlsx"
            _workbook(coop, ctx, period, fixed, period.stock, result, index)
        else:
            _workbook(coop, ctx, period, path, period.stock, result, index)
    return result
