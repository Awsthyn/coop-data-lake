"""Simulate two months of four fictitious cooperatives and plant the errors of plan.py.

Everything is driven by one `random.Random(seed)` consumed in a fixed order, so the same seed
always produces the same records. Domain values come from config/ (shrink table, price
references, scenario parameters); nothing agronomic is hardcoded here.
"""

import calendar
import random
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from lake import cuit
from lake.config import CoopParams, Settings, by_grain
from lake.generator.model import (
    UNKNOWN_GRAIN,
    Asociado,
    Coop,
    Correction,
    Despacho,
    Item,
    Liquidacion,
    Period,
    Planted,
    Recepcion,
    Row,
    Stock,
    VentaInsumo,
)
from lake.generator.plan import AUDIT_PLAN, CORRECTED_COOP, QUALITY_PLAN, AuditCase, QualityCase

RECEIVED_GRAINS = ("soja", "maiz")
STOCK_GRAINS = ("soja", "maiz", "trigo")

FIRST_NAMES_M = (
    "Juan Carlos", "Jorge", "Héctor", "Raúl", "Néstor", "Daniel", "Marcelo", "Gustavo",
    "Sergio", "Martín", "Diego", "Pablo", "Fernando", "Alberto", "Oscar", "Rubén", "Ricardo",
    "Hugo", "Mario", "Ezequiel", "Matías", "Germán", "Iván", "Andrés",
)  # fmt: skip
FIRST_NAMES_F = (
    "María Inés", "Graciela", "Silvia", "Norma", "Patricia", "Mónica", "Analía", "Carina",
    "Lorena", "Valeria", "Romina", "Natalia", "Susana", "Liliana",
)  # fmt: skip
SURNAMES = (
    "Bianchi", "Rossi", "Ferrari", "Gómez", "Fernández", "Martínez", "López", "Pérez",
    "Sánchez", "Romero", "Torres", "Giménez", "Bertolino", "Bonetto", "Cravero", "Gaido",
    "Peretti", "Montenegro", "Zanetti", "Bossio", "Muñoz", "Ibáñez", "Castellano", "Ferreyra",
    "Rinaldi", "Panero", "Allende", "Paviotti", "Lucero", "Chiappero", "Toselli", "Bertone",
    "Cortés", "Núñez", "Bustos", "Ochoa", "Giraudo", "Mansilla",
)  # fmt: skip
COMPANY_PATTERNS = ("{s} Hnos. Demo S.H.", "Agropecuaria {s} Demo S.A.", "{s} y {t} Demo S.R.L.")


def period_bounds(periodo: str) -> tuple[date, date]:
    year, month = (int(part) for part in periodo.split("-"))
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def shrink_kg(load_kg: int, pct: float) -> int:
    """Shrink in kg for a load and a percentage, rounded half up to the kilogram."""
    value = Decimal(load_kg) * Decimal(str(pct)) / Decimal(100)
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def fmt_kg(kg: int) -> str:
    return f"{kg:,}".replace(",", ".")


def fmt_pct(value: float, decimals: int = 2) -> str:
    return f"{value:.{decimals}f}".replace(".", ",")


def plant_label(planta: str) -> str:
    return planta if planta.lower().startswith("planta") else f"Planta {planta}"


def fmt_date(day: date) -> str:
    return day.strftime("%d/%m/%Y")


@dataclass
class CoopState:
    code: str
    params: CoopParams
    asociados: list[Row[Asociado]] = field(default_factory=lambda: [])
    weights: dict[str, float] = field(default_factory=lambda: {})
    preferred_plant: dict[str, str] = field(default_factory=lambda: {})
    no_ops: set[str] = field(default_factory=set[str])
    no_ventas: set[str] = field(default_factory=set[str])
    frozen: set[tuple[str, str]] = field(default_factory=set[tuple[str, str]])
    touched: set[int] = field(default_factory=set[int])  # id() of records already used
    liquidated: dict[tuple[str, str], int] = field(default_factory=lambda: defaultdict(int))
    receptions: list[Recepcion] = field(default_factory=lambda: [])  # well-formed, all periods
    opening: dict[tuple[str, str], int] = field(default_factory=lambda: {})
    invoice_next: dict[tuple[str, int], int] = field(default_factory=lambda: {})
    counters: dict[str, int] = field(default_factory=lambda: {})
    baja_en_periodo: str = ""
    bajas_anteriores: list[str] = field(default_factory=lambda: [])
    correction: Correction | None = None

    def by_id(self, asociado_id: str) -> Asociado:
        for row in self.asociados:
            if row.rec.asociado_id == asociado_id:
                return row.rec
        raise KeyError(asociado_id)


class Simulator:
    def __init__(self, seed: int, settings: Settings) -> None:
        self.rng = random.Random(seed)
        self.settings = settings
        self.cfg = settings.generator
        # CTG: 12 digits (config/reference/ctg.yaml).
        self.ctg_last = 101_000_000_000 + self.rng.randint(0, 99_999)
        self.used_docs: set[int] = set()

    # --- helpers ---------------------------------------------------------------------------

    def grain_label(self, grain: str) -> str:
        try:
            return by_grain(self.settings.granos.granos, grain).nombre.lower()
        except KeyError:
            return grain

    def next_ctg(self) -> str:
        self.ctg_last += self.rng.randint(1, 37)
        return str(self.ctg_last)

    def uniform(self, bounds: tuple[float, float]) -> float:
        return self.rng.uniform(bounds[0], bounds[1])

    def round_kg(self, bounds: tuple[int, int]) -> int:
        return self.rng.randint(bounds[0] // 10, bounds[1] // 10) * 10

    def new_cuit(self, prefix: int) -> str:
        low, high = self.cfg.rango_documento
        while True:
            number = self.rng.randint(low, high)
            if number in self.used_docs:
                continue
            built = cuit.build(prefix, number)
            if built is not None:
                self.used_docs.add(number)
                return built

    def wrong_check_digit(self, valid: str) -> str:
        digit = int(valid[10])
        return valid[:10] + str((digit + self.rng.randint(1, 8)) % 10)

    def day_weights(self, periodo: str) -> tuple[list[date], list[float]]:
        start, end = period_bounds(periodo)
        days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
        weights = [self.cfg.peso_dia_semana[d.weekday()] * self.rng.uniform(0.6, 1.4) for d in days]
        return days, weights

    def counter(self, state: CoopState, name: str, start: int) -> int:
        state.counters[name] = state.counters.get(name, start) + 1
        return state.counters[name]

    def moisture(self, grain: str) -> float:
        params = by_grain(self.cfg.humedad, grain)
        value = self.rng.gauss(params.media, params.desvio)
        return round(min(max(value, params.min), params.max), 1)

    def shrink_pct(self, grain: str, moisture: float) -> float:
        pct = by_grain(self.settings.mermas.grains, grain).total_shrink_pct(moisture)
        if pct is None:
            raise ValueError(f"no shrink row for {grain} at {moisture} %: extend the table")
        return pct

    def make_reception(
        self, state: CoopState, day: date, asociado_id: str, grain: str, planta: str | None = None
    ) -> Recepcion:
        load = self.round_kg(self.cfg.camion.carga_kg)
        tare = self.round_kg(self.cfg.camion.tara_kg)
        moisture = self.moisture(grain)
        if planta is None:
            planta = self.plant_for(state, asociado_id)
        return Recepcion(
            fecha=day,
            ctg=self.next_ctg(),
            asociado_id=asociado_id,
            planta=planta,
            grano=grain,
            campania=self.cfg.campania,
            kg_brutos=load + tare,
            kg_tara=tare,
            humedad=moisture,
            merma_kg=shrink_kg(load, self.shrink_pct(grain, moisture)),
            materias_extranas=round(self.rng.uniform(0.2, 1.5), 1),
            danados=round(self.rng.uniform(0.0, 1.5), 1),
        )

    def plant_for(self, state: CoopState, asociado_id: str) -> str:
        preferred = state.preferred_plant.get(asociado_id, state.params.plantas[0])
        if self.rng.random() < 0.85:
            return preferred
        return next(p for p in state.params.plantas if p != preferred)

    def eligible(self, state: CoopState, day: date, grain: str | None = None) -> list[str]:
        return [
            row.rec.asociado_id
            for row in state.asociados
            if row.rec.active_on(day)
            and row.rec.asociado_id not in state.no_ops
            and (grain is None or (row.rec.asociado_id, grain) not in state.frozen)
        ]

    def pick_member(self, state: CoopState, day: date, grain: str | None = None) -> str:
        ids = self.eligible(state, day, grain)
        return self.rng.choices(ids, weights=[state.weights[i] for i in ids])[0]

    def pick_untouched[T](self, state: CoopState, rows: list[Row[T]]) -> Row[T]:
        candidates = [r for r in rows if r.planted is None and id(r.rec) not in state.touched]
        chosen = self.rng.choice(candidates)
        state.touched.add(id(chosen.rec))
        return chosen

    # --- members ---------------------------------------------------------------------------

    def member_id(self, code: str, index: int) -> str:
        if code == "COOP-A":
            return str(1001 + index)
        if code == "COOP-B":
            return str(101 + index)
        if code == "COOP-C":
            return f"AS-{index + 1:04d}"
        return f"P-{index + 1:03d}"

    def new_member(self, state: CoopState, index: int, alta: date | None = None) -> Asociado:
        is_person = self.rng.random() < 0.8
        if is_person:
            female = self.rng.random() < 0.25
            first = self.rng.choice(FIRST_NAMES_F if female else FIRST_NAMES_M)
            name = f"{self.rng.choice(SURNAMES)} {first}"
            prefix = 27 if female else 20
        else:
            pattern = self.rng.choice(COMPANY_PATTERNS)
            name = pattern.format(s=self.rng.choice(SURNAMES), t=self.rng.choice(SURNAMES))
            prefix = 30
        localidad = self.rng.choice(state.params.localidades)
        if alta is None:
            alta = date(1985, 1, 1) + timedelta(days=self.rng.randint(0, 14_600))
        member = Asociado(
            asociado_id=self.member_id(state.code, index),
            cuit=self.new_cuit(prefix),
            nombre=name,
            localidad=localidad,
            provincia="Córdoba" if state.code in ("COOP-B", "COOP-D") else "Santa Fe",
            fecha_alta=alta,
            fecha_baja=None,
            es_persona=is_person,
            condicion_iva="A" if (not is_person or self.rng.random() < 0.85) else "B",
        )
        state.weights[member.asociado_id] = self.rng.lognormvariate(0, 0.9)
        state.preferred_plant[member.asociado_id] = self.rng.choice(state.params.plantas)
        return member

    def build_members(self, state: CoopState) -> None:
        first_start, _ = period_bounds(self.cfg.periodos[0])
        for index in range(state.params.asociados):
            state.asociados.append(Row(self.new_member(state, index)))
        regular = list(range(len(state.asociados)))
        self.rng.shuffle(regular)
        old_bajas = regular[: max(3, len(regular) // 25)]
        for index in old_bajas:
            member = state.asociados[index].rec
            span = (first_start - timedelta(days=20) - member.fecha_alta).days
            member.fecha_baja = member.fecha_alta + timedelta(days=self.rng.randint(365, span))
            state.bajas_anteriores.append(member.asociado_id)
        mid = state.asociados[regular[len(old_bajas)]].rec
        mid.fecha_baja = first_start.replace(day=20)
        state.baja_en_periodo = mid.asociado_id

    def add_new_member(self, state: CoopState, alta: date) -> Row[Asociado]:
        row = Row(self.new_member(state, len(state.asociados), alta))
        state.asociados.append(row)
        return row

    # --- receptions ------------------------------------------------------------------------

    def gen_receptions(self, state: CoopState, period: Period) -> None:
        days, weights = self.day_weights(period.periodo)
        mix = self.cfg.mezcla_recepciones[period.periodo]
        grains = list(mix)
        count = round(state.params.recepciones_por_mes * self.rng.uniform(0.95, 1.05))
        for _ in range(count):
            day = self.rng.choices(days, weights=weights)[0]
            grain = self.rng.choices(grains, weights=[mix[g] for g in grains])[0]
            member = self.pick_member(state, day, grain)
            period.recepciones.append(Row(self.make_reception(state, day, member, grain)))

    def plant_reception_case(
        self, state: CoopState, period: Period, case: AuditCase, previous: Period | None
    ) -> None:
        start, end = period_bounds(period.periodo)
        if case.prueba == "AUD-01":
            source = period
            if case.variante == "mes_anterior":
                if previous is None:
                    raise ValueError("AUD-01 'mes_anterior' needs a previous period")
                source = previous
            original = self.pick_untouched(state, source.recepciones).rec
            day = start + timedelta(days=self.rng.randint(0, 2))
            if case.variante == "mismo_mes":
                day = min(original.fecha + timedelta(days=self.rng.randint(1, 2)), end)
            if not state.by_id(original.asociado_id).active_on(day):
                raise RuntimeError("AUD-01 duplicate falls outside the member's active dates")
            twin = self.make_reception(
                state, day, original.asociado_id, original.grano, original.planta
            )
            twin.ctg = original.ctg
            detail = (
                f"CTG {original.ctg} registrado dos veces: recepciones del "
                f"{fmt_date(original.fecha)} y del {fmt_date(day)}"
            )
            period.recepciones.append(Row(twin, Planted("auditoria", "AUD-01", detail)))
        elif case.prueba == "AUD-03":
            self.plant_shrink(state, period, case)
        elif case.prueba == "AUD-05" and case.variante == "recepcion_post_baja":
            victim = state.by_id(state.baja_en_periodo)
            day = start + timedelta(days=5)
            rec = self.make_reception(state, day, victim.asociado_id, "soja")
            assert victim.fecha_baja is not None
            detail = (
                f"Recepción del {fmt_date(day)} del asociado {victim.asociado_id}, "
                f"dado de baja el {fmt_date(victim.fecha_baja)}"
            )
            period.recepciones.append(Row(rec, Planted("auditoria", "AUD-05", detail)))
        elif case.prueba == "AUD-05" and case.variante == "recepcion_fuera_padron":
            outsider = self.member_id(state.code, 900)
            day = start + timedelta(days=self.rng.randint(3, 20))
            rec = self.make_reception(state, day, outsider, "soja", state.params.plantas[0])
            detail = (
                f"Recepción del {fmt_date(day)} del asociado {outsider}, que no está en el padrón"
            )
            period.recepciones.append(Row(rec, Planted("auditoria", "AUD-05", detail)))

    def plant_shrink(self, state: CoopState, period: Period, case: AuditCase) -> None:
        def tolerance(rec: Recepcion) -> float:
            grain = by_grain(self.settings.mermas.grains, rec.grano)
            return grain.receipt_tolerance.moisture_pct

        candidates = [
            r
            for r in period.recepciones
            if r.planted is None and id(r.rec) not in state.touched and r.rec.grano == "maiz"
        ]
        if case.variante == "merma_sin_humedad":
            pool = [r for r in candidates if r.rec.humedad <= tolerance(r.rec) - 0.3]
        elif case.variante == "merma_de_menos":
            pool = [r for r in candidates if self.shrink_pct("maiz", r.rec.humedad) >= 2.5]
        else:
            pool = [r for r in candidates if r.rec.humedad > tolerance(r.rec)]
        row = self.rng.choice(pool)
        state.touched.add(id(row.rec))
        rec = row.rec
        due_pct = self.shrink_pct(rec.grano, rec.humedad)
        applied = {"merma_de_mas": due_pct + 1.5, "merma_de_menos": due_pct - 1.2}.get(
            case.variante, 2.0
        )
        due_kg = rec.merma_kg
        rec.merma_kg = shrink_kg(rec.kg_carga, applied)
        row.planted = Planted(
            "auditoria",
            "AUD-03",
            f"Humedad {fmt_pct(rec.humedad, 1)} %: corresponde merma {fmt_pct(due_pct)} % "
            f"({fmt_kg(due_kg)} kg) y se registró {fmt_pct(applied)} % ({fmt_kg(rec.merma_kg)} kg)",
        )

    # --- liquidations ----------------------------------------------------------------------

    def received(self, state: CoopState, member: str, grain: str, until: date) -> int:
        return sum(
            r.kg_netos
            for r in state.receptions
            if r.asociado_id == member and r.grano == grain and r.fecha <= until
        )

    def price(self, grain: str, day: date) -> int:
        reference = self.settings.precios.reference(grain, "ARS", day)
        if reference is None:
            raise ValueError(f"no price reference for {grain} on {day}")
        discount = self.uniform(self.cfg.liquidacion.descuento_precio)
        return round(reference * (1 - discount) / 100) * 100

    def gen_liquidations(self, state: CoopState, period: Period) -> None:
        _, end = period_bounds(period.periodo)
        params = self.cfg.liquidacion
        for row in state.asociados:
            member = row.rec.asociado_id
            if member in state.no_ops:
                continue
            for grain in RECEIVED_GRAINS:
                if (member, grain) in state.frozen or self.rng.random() >= params.probabilidad:
                    continue
                day = end - timedelta(days=self.rng.randint(0, 11))
                if not row.rec.active_on(day):
                    continue
                balance = (
                    self.received(state, member, grain, day) - state.liquidated[(member, grain)]
                )
                if balance < 5000:
                    continue
                kg = int(balance * self.uniform(params.fraccion_saldo)) // 10 * 10
                state.liquidated[(member, grain)] += kg
                liq = Liquidacion(
                    day, member, grain, self.cfg.campania, kg, self.price(grain, day), "ARS"
                )
                period.liquidaciones.append(Row(liq))

    def plant_liquidation_case(self, state: CoopState, period: Period, case: AuditCase) -> None:
        _, end = period_bounds(period.periodo)
        if case.prueba == "AUD-02":
            options: list[tuple[str, str, int]] = []
            for row in state.asociados:
                member = row.rec.asociado_id
                if member == state.baja_en_periodo or not row.rec.active_on(end):
                    continue
                for grain in RECEIVED_GRAINS:
                    got = self.received(state, member, grain, end)
                    if (member, grain) not in state.frozen and got > 60_000:
                        options.append((member, grain, got))
            member, grain, got = self.rng.choice(options)
            done = state.liquidated[(member, grain)]
            extra = self.rng.randint(1500, 4000) * 10
            kg = got - done + extra
            state.liquidated[(member, grain)] += kg
            state.frozen.add((member, grain))
            liq = Liquidacion(
                end, member, grain, self.cfg.campania, kg, self.price(grain, end), "ARS"
            )
            detail = (
                f"Asociado {member}, {self.grain_label(grain)} {self.cfg.campania}: "
                f"liquidados {fmt_kg(done + kg)} kg "
                f"contra {fmt_kg(got)} kg netos recibidos (exceso {fmt_kg(extra)} kg)"
            )
            period.liquidaciones.append(Row(liq, Planted("auditoria", "AUD-02", detail)))
        elif case.prueba == "AUD-04":
            row = self.pick_untouched(state, period.liquidaciones)
            liq = row.rec
            reference = self.settings.precios.reference(liq.grano, liq.moneda, liq.fecha)
            assert reference is not None
            factor = 1.22 if case.variante == "alto" else 0.78
            liq.precio_tn = round(reference * factor / 100) * 100
            band = self.settings.audit.pruebas.aud_04.banda_pct
            row.planted = Planted(
                "auditoria",
                "AUD-04",
                f"Precio $ {fmt_kg(liq.precio_tn)}/t para {self.grain_label(liq.grano)} "
                f"el {fmt_date(liq.fecha)}; "
                f"referencia de la semana $ {fmt_kg(round(reference))}/t (banda ±{band:g} %)",
            )

    # --- dispatches and stock --------------------------------------------------------------

    def period_received(self, period: Period, planta: str, grain: str) -> int:
        return sum(
            r.rec.kg_netos
            for r in period.recepciones
            if r.planted is None or r.planted.tipo == "auditoria"
            if r.rec.planta == planta and r.rec.grano == grain
        )

    def gen_dispatches(self, state: CoopState, period: Period) -> None:
        days, weights = self.day_weights(period.periodo)
        for planta in state.params.plantas:
            for grain in STOCK_GRAINS:
                available = state.opening[(planta, grain)] + self.period_received(
                    period, planta, grain
                )
                target = available * self.uniform(self.cfg.despacho_fraccion[grain])
                shipped = 0
                while True:
                    load = self.round_kg(self.cfg.camion.carga_kg)
                    if shipped + load > target:
                        break
                    shipped += load
                    day = self.rng.choices(days, weights=weights)[0]
                    destino = self.rng.choice(self.cfg.destinos[grain])
                    period.despachos.append(
                        Row(Despacho(day, self.next_ctg(), planta, grain, destino, load))
                    )

    def opening_stock(self, state: CoopState, period: Period) -> None:
        start, _ = period_bounds(period.periodo)
        close = start - timedelta(days=1)
        for planta in state.params.plantas:
            for grain in STOCK_GRAINS:
                kg = self.round_kg(self.cfg.stock_inicial_kg[grain])
                state.opening[(planta, grain)] = kg
                period.stock.append(Row(Stock(planta, grain, close, kg)))

    def closing_stock(self, state: CoopState, period: Period, cases: list[AuditCase]) -> None:
        _, end = period_bounds(period.periodo)
        theoretical: dict[tuple[str, str], int] = {}
        closing_rows: list[Row[Stock]] = []
        for planta in state.params.plantas:
            for grain in STOCK_GRAINS:
                shipped = sum(
                    d.rec.kg_netos
                    for d in period.despachos
                    if d.rec.planta == planta and d.rec.grano == grain
                )
                theo = (
                    state.opening[(planta, grain)]
                    + self.period_received(period, planta, grain)
                    - shipped
                )
                if theo <= 0:
                    raise RuntimeError(f"negative theoretical stock for {planta} {grain}")
                loss = round(theo * self.uniform(self.cfg.perdida_almacenamiento) / 10) * 10
                theoretical[(planta, grain)] = theo
                closing_rows.append(Row(Stock(planta, grain, end, theo - loss)))
        for case in cases:
            row = max(
                (r for r in closing_rows if r.planted is None),
                key=lambda r: theoretical[(r.rec.planta, r.rec.grano)],
            )
            theo = theoretical[(row.rec.planta, row.rec.grano)]
            factor = 0.97 if case.variante == "faltante" else 1.02
            row.rec.kg = round(theo * factor / 10) * 10
            diff = row.rec.kg - theo
            row.planted = Planted(
                "auditoria",
                "AUD-08",
                f"{plant_label(row.rec.planta)}, {self.grain_label(row.rec.grano)}: "
                f"stock declarado {fmt_kg(row.rec.kg)} kg "
                f"contra teórico {fmt_kg(theo)} kg (diferencia {fmt_kg(diff)} kg, "
                f"{fmt_pct(diff / theo * 100, 1)} %)",
            )
        for row in closing_rows:
            state.opening[(row.rec.planta, row.rec.grano)] = row.rec.kg
        period.stock.extend(closing_rows)
        if state.code == CORRECTED_COOP and period.periodo == self.cfg.periodos[0]:
            index = next(
                i
                for i, r in enumerate(period.stock)
                if r.rec.fecha_cierre == end and r.rec.grano == "maiz" and r.planted is None
            )
            state.correction = Correction(period.periodo, index, period.stock[index].rec.kg * 10)

    # --- input sales -----------------------------------------------------------------------

    def gen_sales(self, state: CoopState, period: Period) -> None:
        days, weights = self.day_weights(period.periodo)
        count = round(state.params.ventas_insumos_por_mes * self.rng.uniform(0.95, 1.05))
        sales: list[VentaInsumo] = []
        for _ in range(count):
            day = self.rng.choices(days, weights=weights)[0]
            ids = [i for i in self.eligible(state, day) if i not in state.no_ventas]
            member = state.by_id(self.rng.choices(ids, weights=[state.weights[i] for i in ids])[0])
            n_items = self.rng.randint(1, 3) if state.code == "COOP-C" else 1
            sales.append(
                VentaInsumo(
                    fecha=day,
                    tipo=member.condicion_iva,
                    punto_venta=1 if self.rng.random() < 0.6 else 2,
                    asociado_id=member.asociado_id,
                    cuit=member.cuit,
                    items=[self.make_item() for _ in range(n_items)],
                )
            )
        sales.sort(key=lambda s: s.fecha)
        period.ventas.extend(Row(s) for s in sales)

    def make_item(self) -> Item:
        product = self.rng.choice(self.cfg.insumos)
        low, high = product.cantidad
        step = 10 if high >= 1000 else 1
        quantity = self.rng.randint(low // step, high // step) * step
        return Item(product.codigo, product.descripcion, product.unidad, quantity, product.precio)

    def number_sales(self, state: CoopState, period: Period, cases: list[AuditCase]) -> None:
        gaps = {
            ("A", 1 if c.coop == "COOP-A" else 2): c
            for c in cases
            if c.variante.startswith("salto")
        }
        targets: dict[tuple[str, int], int] = {}
        for key in gaps:
            positions = [
                i for i, r in enumerate(period.ventas) if (r.rec.tipo, r.rec.punto_venta) == key
            ]
            targets[key] = positions[len(positions) // 2]
        for index, row in enumerate(period.ventas):
            key = (row.rec.tipo, row.rec.punto_venta)
            if key not in state.invoice_next:
                state.invoice_next[key] = self.rng.randint(1_000, 20_000)
            if targets.get(key) == index:
                gap = int(gaps[key].variante.split("_")[1])
                first_missing = state.invoice_next[key]
                state.invoice_next[key] += gap
                missing = ", ".join(f"{n:08d}" for n in range(first_missing, first_missing + gap))
                row.planted = Planted(
                    "auditoria",
                    "AUD-07",
                    f"Salto de numeración en {key[0]} {key[1]:04d}: falta {missing}",
                )
                state.touched.add(id(row.rec))
            row.rec.numero = state.invoice_next[key]
            state.invoice_next[key] += 1

    def plant_sale_case(self, state: CoopState, period: Period, case: AuditCase) -> None:
        if case.variante == "duplicado":
            pool = [
                i
                for i, r in enumerate(period.ventas)
                if r.planted is None and (r.rec.tipo, r.rec.punto_venta) == ("A", 1)
            ]
            index = self.rng.choice(pool[len(pool) // 4 : 3 * len(pool) // 4])
            original = period.ventas[index].rec
            state.touched.add(id(original))
            member = state.by_id(self.pick_member(state, original.fecha))
            while member.condicion_iva != "A" or member.asociado_id in state.no_ventas:
                member = state.by_id(self.pick_member(state, original.fecha))
            twin = VentaInsumo(
                original.fecha, "A", 1, member.asociado_id, member.cuit, [self.make_item()]
            )
            twin.numero = original.numero
            detail = f"Número A 0001-{original.numero:08d} usado en dos comprobantes distintos"
            period.ventas.insert(index + 1, Row(twin, Planted("auditoria", "AUD-07", detail)))
        elif case.variante == "venta_post_baja":
            row = self.pick_untouched(state, period.ventas)
            member = state.by_id(self.rng.choice(state.bajas_anteriores))
            row.rec.asociado_id = member.asociado_id
            row.rec.cuit = member.cuit
            assert member.fecha_baja is not None
            row.planted = Planted(
                "auditoria",
                "AUD-05",
                f"Venta del {fmt_date(row.rec.fecha)} al asociado {member.asociado_id}, "
                f"dado de baja el {fmt_date(member.fecha_baja)}",
            )
        elif case.variante == "venta":
            row = self.pick_untouched(state, period.ventas)
            good = row.rec.cuit
            row.rec.cuit = self.wrong_check_digit(good)
            row.planted = Planted(
                "auditoria",
                "AUD-06",
                f"CUIT {cuit.with_dashes(row.rec.cuit)} con dígito verificador inválido "
                f"(corresponde {good[10]})",
            )

    # --- quality errors --------------------------------------------------------------------

    def plant_quality(self, state: CoopState, period: Period, case: QualityCase) -> None:
        start, end = period_bounds(period.periodo)
        if case.entidad == "asociados":
            row = self.add_new_member(state, start + timedelta(days=7))
            state.no_ops.add(row.rec.asociado_id)
            row.rec.cuit = row.rec.cuit[:-1]
            row.planted = Planted(
                "calidad", "cuit_formato_invalido", f"CUIT {row.rec.cuit} tiene 10 dígitos"
            )
            return
        if case.motivo == "fila_duplicada":
            if case.entidad == "recepciones":
                self.duplicate_row(state, period.recepciones)
            else:
                self.duplicate_row(state, period.ventas)
            return
        day = (
            end
            if case.motivo == "fecha_invalida"
            else start + timedelta(days=self.rng.randint(0, 25))
        )
        grain = self.rng.choice(RECEIVED_GRAINS)
        member = self.pick_member(state, day)
        rec = self.make_reception(state, day, member, grain)
        if case.motivo == "fecha_invalida":
            planted = Row(rec, Planted("calidad", case.motivo, "La fecha 31/04/2026 no existe"))
            planted.impossible_date = True
        elif case.motivo == "kg_negativo":
            rec.kg_brutos = -rec.kg_brutos
            planted = Row(
                rec, Planted("calidad", case.motivo, f"Kilos brutos negativos ({rec.kg_brutos})")
            )
        elif case.motivo == "grano_desconocido":
            rec.grano = UNKNOWN_GRAIN
            rec.humedad = 7.5
            rec.merma_kg = 0
            planted = Row(
                rec,
                Planted("calidad", case.motivo, "Grano 'colza' no está en el catálogo de granos"),
            )
        else:
            what = "el CTG" if case.campo == "ctg" else "el asociado"
            planted = Row(rec, Planted("calidad", case.motivo, f"Falta {what}"))
            planted.blank = (case.campo,)
        period.recepciones.append(planted)

    def duplicate_row[T](self, state: CoopState, rows: list[Row[T]]) -> None:
        candidates = [
            i for i, r in enumerate(rows) if r.planted is None and id(r.rec) not in state.touched
        ]
        index = self.rng.choice(candidates)
        original = rows[index]
        state.touched.add(id(original.rec))
        detail = "Fila idéntica a la anterior"
        rows.insert(index + 1, Row(original.rec, Planted("calidad", "fila_duplicada", detail)))

    # --- orchestration ---------------------------------------------------------------------

    def number(self, state: CoopState, period: Period) -> None:
        period.recepciones.sort(key=lambda r: r.rec.fecha)
        for row in period.recepciones:
            row.rec.numero = self.counter(state, "recepcion", 20_000 + self.rng.randint(0, 5_000))
        period.liquidaciones.sort(key=lambda r: r.rec.fecha)
        for row in period.liquidaciones:
            row.rec.numero = self.counter(state, "liquidacion", 3_000 + self.rng.randint(0, 900))
        period.despachos.sort(key=lambda r: r.rec.fecha)
        for row in period.despachos:
            row.rec.numero = self.counter(state, "despacho", 7_000 + self.rng.randint(0, 900))

    def build_coop(self, code: str, params: CoopParams) -> Coop:
        state = CoopState(code=code, params=params)
        self.build_members(state)
        periods: list[Period] = []
        for periodo in self.cfg.periodos:
            start, _ = period_bounds(periodo)
            period = Period(periodo)
            previous = periods[-1] if periods else None
            audit = [c for c in AUDIT_PLAN if c.coop == code and c.periodo == periodo]
            quality = [c for c in QUALITY_PLAN if c.coop == code and c.periodo == periodo]

            if previous is None:
                self.opening_stock(state, period)
            elif code in ("COOP-C", "COOP-D"):
                self.add_new_member(state, start + timedelta(days=4))
            for case in audit:
                if case.variante == "padron":
                    row = self.rng.choice(
                        [
                            r
                            for r in state.asociados
                            if r.rec.fecha_baja is None and r.planted is None
                        ]
                    )
                    self.plant_bad_cuit(state, row)
                elif case.variante == "padron_alta_nueva":
                    row = self.add_new_member(state, start + timedelta(days=11))
                    state.no_ops.add(row.rec.asociado_id)
                    self.plant_bad_cuit(state, row)
            for case in quality:
                if case.entidad == "asociados":
                    self.plant_quality(state, period, case)

            self.gen_receptions(state, period)
            for case in audit:
                if case.prueba in ("AUD-01", "AUD-03") or (
                    case.prueba == "AUD-05" and case.variante.startswith("recepcion")
                ):
                    self.plant_reception_case(state, period, case, previous)
            state.receptions.extend(r.rec for r in period.recepciones)

            self.gen_liquidations(state, period)
            for case in audit:
                if case.prueba in ("AUD-02", "AUD-04"):
                    self.plant_liquidation_case(state, period, case)

            self.gen_dispatches(state, period)
            self.closing_stock(state, period, [c for c in audit if c.prueba == "AUD-08"])

            self.gen_sales(state, period)
            self.number_sales(state, period, [c for c in audit if c.prueba == "AUD-07"])
            for case in audit:
                if case.prueba in ("AUD-05", "AUD-06", "AUD-07") and case.variante in (
                    "duplicado",
                    "venta_post_baja",
                    "venta",
                ):
                    self.plant_sale_case(state, period, case)

            for case in quality:
                if case.entidad != "asociados" and case.motivo != "fila_duplicada":
                    self.plant_quality(state, period, case)
            self.number(state, period)
            for case in quality:
                if case.motivo == "fila_duplicada":
                    self.plant_quality(state, period, case)
            periods.append(period)
        return Coop(code, params.nombre, params.plantas, state.asociados, periods, state.correction)

    def plant_bad_cuit(self, state: CoopState, row: Row[Asociado]) -> None:
        good = row.rec.cuit
        row.rec.cuit = self.wrong_check_digit(good)
        state.no_ventas.add(row.rec.asociado_id)
        row.planted = Planted(
            "auditoria",
            "AUD-06",
            f"CUIT {cuit.with_dashes(row.rec.cuit)} del asociado {row.rec.asociado_id} con "
            f"dígito verificador inválido (corresponde {good[10]})",
        )

    def run(self) -> list[Coop]:
        return [self.build_coop(code, params) for code, params in self.cfg.cooperativas.items()]


def simulate(seed: int, settings: Settings) -> list[Coop]:
    """All four cooperatives, two periods each, with planted errors."""
    return Simulator(seed, settings).run()
