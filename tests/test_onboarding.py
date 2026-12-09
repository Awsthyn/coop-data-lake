"""The onboarding tracker (config/onboarding.yaml) and its view on the Resumen page."""

from datetime import date
from pathlib import Path

import pytest

from lake.config import ConfigError
from lake.contracts import CONTRACTS_DIR, load_contract
from lake.dashboard import data
from lake.dashboard.demo import load_demo
from lake.onboarding import STATES, load_onboarding

GOOD = """
schema_version: 1
fuente: "supuesto del escenario"
cooperativas:
  - cooperativa: COOP-X
    estado: datos_recibidos
    fechas: {contactada: 2026-04-01, pedido_enviado: 2026-04-02, datos_recibidos: 2026-05-01}
    proximos_pasos: ["Proponer el contrato."]
"""


def test_tracker_dates_match_shipments_and_contracts() -> None:
    """Protects the table's sourced dates; rejects a reception or approval date typed by hand."""
    tracked = load_onboarding().cooperativas
    first_shipment: dict[str, date] = {}
    for shipment in load_demo().envios:
        current = first_shipment.get(shipment.cooperativa, shipment.recibido_el)
        first_shipment[shipment.cooperativa] = min(current, shipment.recibido_el)
    for t in tracked:
        assert t.fechas.datos_recibidos == first_shipment[t.cooperativa], t.cooperativa
        contract = load_contract(t.cooperativa)
        if STATES.index(t.estado) >= STATES.index("contrato_aprobado"):
            assert contract is not None, t.cooperativa
            assert t.fechas.contrato_aprobado == contract.aprobado_el, t.cooperativa
    approved = {p.stem for p in CONTRACTS_DIR.glob("*.yaml") if load_contract(p.stem)}
    assert approved <= {t.cooperativa for t in tracked}


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("pedido_enviado: 2026-04-02, ", "", "falta la fecha de 'pedido_enviado'"),
        ("2026-05-01}", "2026-05-01, en_lago: 2026-06-01}", "tiene fecha de 'en_lago'"),
        ("datos_recibidos: 2026-05-01", "datos_recibidos: 2026-03-01", "anterior a la previa"),
    ],
)
def test_tracker_rejects_dates_that_do_not_follow_the_state(
    tmp_path: Path, old: str, new: str, message: str
) -> None:
    """Protects the tracker's consistency; rejects a missing, early or out-of-order date."""
    text = GOOD.replace(old, new)
    (tmp_path / "onboarding.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match=message):
        load_onboarding(tmp_path)


def test_tracker_accepts_a_consistent_row(tmp_path: Path) -> None:
    """Protects the happy path of the validator; rejects a rule that refuses valid rows."""
    (tmp_path / "onboarding.yaml").write_text(GOOD, encoding="utf-8")
    assert load_onboarding(tmp_path).cooperativas[0].estado == "datos_recibidos"


def test_resumen_rows_follow_the_procedure() -> None:
    """Protects the Resumen view; rejects rows without names, out of order or with steps lost."""
    rows = data.onboarding()
    assert [r.cooperativa for r in rows] == ["COOP-A", "COOP-B", "COOP-C", "COOP-D"]
    for row in rows:
        assert row.nombre.endswith("Demo")
        assert list(row.fechas) == [
            "Contactada",
            "Pedido enviado",
            "Datos recibidos",
            "Contrato aprobado",
            "En el lago",
            "Auditada",
        ]
        assert 1 <= row.paso <= len(STATES) and row.proximos_pasos
