"""Agronomic plausibility of the simulated records, and no accidental audit findings.

The bounds here are written independently of config/generator.yaml on purpose: they are what a
person from the sector would accept for the south of Santa Fe and Córdoba in April-May.
"""

from collections import defaultdict
from datetime import date

from lake.config import Settings, by_grain
from lake.generator.model import Coop, Recepcion, Row
from lake.generator.simulate import shrink_kg

TRUCK_KG = (25_000, 32_000)
MOISTURE = {"soja": (9.0, 20.0), "maiz": (11.0, 25.0)}
HARVEST = (date(2026, 4, 1), date(2026, 5, 31))


def _clean_receptions(coops: list[Coop]) -> list[Row[Recepcion]]:
    return [
        r
        for coop in coops
        for period in coop.periods
        for r in period.recepciones
        if r.planted is None or r.planted.tipo == "auditoria"
    ]


def test_truck_loads_are_25_to_32_tonnes(coops: list[Coop]) -> None:
    """Protects realism of weights; rejects a truck load outside 25-32 t in or out of a plant."""
    for row in _clean_receptions(coops):
        assert TRUCK_KG[0] <= row.rec.kg_carga <= TRUCK_KG[1], row.rec
        assert 13_000 <= row.rec.kg_tara <= 18_000, row.rec
    for coop in coops:
        for period in coop.periods:
            for d in period.despachos:
                assert TRUCK_KG[0] <= d.rec.kg_netos <= TRUCK_KG[1], d.rec


def test_moisture_is_plausible_and_inside_the_table(coops: list[Coop], settings: Settings) -> None:
    """Protects realism of moisture; rejects values off range or with no row in the standard."""
    grains = {row.rec.grano for row in _clean_receptions(coops)}
    assert grains == {"soja", "maiz"}
    for row in _clean_receptions(coops):
        low, high = MOISTURE[row.rec.grano]
        assert low <= row.rec.humedad <= high, row.rec
        shrink = by_grain(settings.mermas.grains, row.rec.grano)
        assert shrink.total_shrink_pct(row.rec.humedad) is not None, row.rec


def test_shrink_follows_the_standard_except_planted(coops: list[Coop], settings: Settings) -> None:
    """Protects AUD-03 measurability; rejects a wrong shrink that was not planted on purpose."""
    for row in _clean_receptions(coops):
        rec = row.rec
        pct = by_grain(settings.mermas.grains, rec.grano).total_shrink_pct(rec.humedad)
        assert pct is not None
        planted = row.planted is not None and row.planted.codigo == "AUD-03"
        assert (rec.merma_kg == shrink_kg(rec.kg_carga, pct)) != planted, rec


def test_dates_fall_in_the_coarse_harvest(coops: list[Coop]) -> None:
    """Protects the scenario timeline; rejects operations outside April-May 2026."""
    for coop in coops:
        for period in coop.periods:
            for row in period.recepciones:
                assert HARVEST[0] <= row.rec.fecha <= HARVEST[1]
            for row in period.liquidaciones:
                assert HARVEST[0] <= row.rec.fecha <= HARVEST[1]
            for row in period.ventas:
                assert HARVEST[0] <= row.rec.fecha <= HARVEST[1]


def test_stock_is_positive(coops: list[Coop]) -> None:
    """Protects the stock chain; rejects a negative or zero declared stock."""
    for coop in coops:
        for period in coop.periods:
            assert all(s.rec.kg > 0 for s in period.stock)


def test_clean_prices_stay_inside_the_band(coops: list[Coop], settings: Settings) -> None:
    """Protects AUD-04 precision; rejects a clean liquidation price outside the reference band."""
    band = settings.audit.pruebas.aud_04.banda_pct / 100
    for coop in coops:
        for period in coop.periods:
            for row in period.liquidaciones:
                liq = row.rec
                reference = settings.precios.reference(liq.grano, liq.moneda, liq.fecha)
                assert reference is not None
                inside = abs(liq.precio_tn / reference - 1) <= band
                planted = row.planted is not None and row.planted.codigo == "AUD-04"
                assert inside != planted, liq


def test_clean_liquidations_are_backed_by_receptions(coops: list[Coop]) -> None:
    """Protects AUD-02 precision; rejects liquidated kg above received kg unless planted."""
    for coop in coops:
        received: dict[tuple[str, str], int] = defaultdict(int)
        liquidated: dict[tuple[str, str], int] = defaultdict(int)
        planted_pairs: set[tuple[str, str]] = set()
        for period in coop.periods:
            for r in period.recepciones:
                if r.planted is None or r.planted.tipo == "auditoria":
                    received[(r.rec.asociado_id, r.rec.grano)] += r.rec.kg_netos
            for row in period.liquidaciones:
                key = (row.rec.asociado_id, row.rec.grano)
                liquidated[key] += row.rec.kg
                if row.planted is not None and row.planted.codigo == "AUD-02":
                    planted_pairs.add(key)
        excess = {k for k, kg in liquidated.items() if kg > received[k]}
        assert excess == planted_pairs, coop.code
