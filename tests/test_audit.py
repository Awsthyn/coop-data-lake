"""Gold models and audit tests: each test fires on a minimal dataset and not on a near twin,
findings keep the lineage of every source row and a stable id, and they match the answer key.
"""

import hashlib
import shutil
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import duckdb
import pytest
from typer.testing import CliRunner

from evals.audit_eval import quarantined_in_findings, score
from lake import arrow, cuit
from lake.audit import Finding, read_findings, run_audit, write_audit_report
from lake.cli import app
from lake.config import Settings
from lake.generator.model import AnswerRow
from lake.ingest import ingest_folder
from lake.paths import LakePaths
from lake.pipeline import build
from lake.quality.schema import load_schemas
from lake.transform import silver_schema

COOP = "COOP-T"
SCHEMAS = load_schemas()
TODAY = date(2026, 12, 8)


def _valid_cuit(number: int) -> str:
    while (value := cuit.build(20, number)) is None:
        number += 1
    return value


GOOD_CUIT = _valid_cuit(88_000_001)


@dataclass
class Data:
    """A clean minimal cooperative: one member, two receptions, one liquidation, two invoices."""

    asociados: list[dict[str, object]] = field(default_factory=lambda: [])
    recepciones: list[dict[str, object]] = field(default_factory=lambda: [])
    liquidaciones: list[dict[str, object]] = field(default_factory=lambda: [])
    despachos: list[dict[str, object]] = field(default_factory=lambda: [])
    stock_declarado: list[dict[str, object]] = field(default_factory=lambda: [])
    ventas_insumos: list[dict[str, object]] = field(default_factory=lambda: [])


def _reception(
    day: int, ctg: str, carga: int = 25_000, merma: int = 0, grano: str = "soja",
    humedad: str = "13.0", asociado: str = "S1",
) -> dict[str, object]:  # fmt: skip
    tara = 15_000
    return {
        "numero": f"R{day}{ctg[-2:]}", "fecha": date(2026, 4, day), "ctg": ctg,
        "asociado_id": asociado, "planta": "P1", "grano": grano, "campania": "2025/26",
        "kg_brutos": carga + tara, "kg_tara": tara, "humedad": Decimal(humedad),
        "merma_kg": merma, "kg_netos": carga - merma,
    }  # fmt: skip


def _liquidation(
    kg: int, price: Decimal, day: int = 8, moneda: str | None = "ARS"
) -> dict[str, object]:
    return {
        "numero": "L1", "fecha": date(2026, 4, day), "asociado_id": "S1", "grano": "soja",
        "campania": "2025/26", "kg": kg, "precio_tn": price, "moneda": moneda,
        "importe": (price * kg / 1000).quantize(Decimal("0.01")),
    }  # fmt: skip


def _invoice(numero: int, day: int, cuit_value: str = GOOD_CUIT) -> dict[str, object]:
    return {
        "tipo_comprobante": "A", "punto_venta": 1, "numero": numero, "fecha": date(2026, 4, day),
        "asociado_id": "S1", "cuit": cuit_value, "producto": "Urea", "cantidad": Decimal(10),
        "unidad": "kg", "precio_unitario": Decimal(1000), "importe": Decimal(10_000),
    }  # fmt: skip


def _reference(settings: Settings, day: date) -> Decimal:
    value = settings.precios.reference("soja", "ARS", day)
    assert value is not None
    return Decimal(str(value))


def clean(settings: Settings) -> Data:
    """Clean data: every audit test passes (dates up to 10/04, stock that reconciles)."""
    return Data(
        asociados=[{
            "asociado_id": "S1", "cuit": GOOD_CUIT, "nombre": "Socia Demo",
            "fecha_alta": date(2000, 1, 1), "fecha_baja": None,
        }],
        recepciones=[_reception(6, "101000000001"), _reception(7, "101000000002")],
        liquidaciones=[_liquidation(30_000, _reference(settings, date(2026, 4, 8)))],
        despachos=[{
            "numero": "D1", "fecha": date(2026, 4, 9), "ctg": "101000000003", "planta": "P1",
            "grano": "soja", "destino": "Puerto Demo", "kg_netos": 20_000,
        }],
        stock_declarado=[
            {"planta": "P1", "grano": "soja", "fecha_cierre": date(2026, 3, 31), "kg": 100_000},
            {"planta": "P1", "grano": "soja", "fecha_cierre": date(2026, 4, 30), "kg": 130_000},
        ],
        ventas_insumos=[_invoice(100, 9), _invoice(101, 10)],
    )  # fmt: skip


def _audit(tmp_path: Path, data: Data, name: str = "lake") -> list[Finding]:
    paths = LakePaths(tmp_path / name)
    for entity in SCHEMAS:
        rows: list[dict[str, object]] = getattr(data, entity)
        full = [
            {
                "cooperativa_id": COOP,
                "periodo_declarado": "2026-04",
                "_batch_id": f"T-{entity}",
                "_source_file": f"{COOP}/2026-04/{entity}.csv",
                "_source_sheet": None,
                "_source_row": i + 2,
                **row,
            }
            for i, row in enumerate(rows)
        ]
        table = arrow.typed_table(full, silver_schema(SCHEMAS[entity]))
        arrow.write_parquet(table, paths.silver / f"{entity}.parquet")
    return run_audit(paths).findings


def _of(findings: list[Finding], code: str) -> list[Finding]:
    return [f for f in findings if f.codigo_prueba == code]


def _rows(finding: Finding) -> set[tuple[str, int]]:
    return {(r.entidad, r.fila) for r in finding.linaje}


# --- the clean dataset ---------------------------------------------------------------------


def test_clean_dataset_has_no_findings(tmp_path: Path, settings: Settings) -> None:
    """Protects 'cero hallazgos en un lote limpio'; rejects any test firing on clean data."""
    assert _audit(tmp_path, clean(settings)) == []


# --- one test each: a dataset that fires it and a near twin that does not --------------------


def test_aud01_repeated_ctg(tmp_path: Path, settings: Settings) -> None:
    """Protects AUD-01; rejects missing a repeated CTG or flagging CTGs one digit apart."""
    fires = clean(settings)
    fires.recepciones[1]["ctg"] = fires.recepciones[0]["ctg"]
    (finding,) = _of(_audit(tmp_path, fires, "fires"), "AUD-01")
    assert _rows(finding) == {("recepciones", 2), ("recepciones", 3)}  # both receptions
    assert "registrado 2 veces" in finding.descripcion
    near = clean(settings)
    near.recepciones[1]["ctg"] = "101000000011"
    assert _of(_audit(tmp_path, near, "near"), "AUD-01") == []


def test_aud02_liquidated_over_received(tmp_path: Path, settings: Settings) -> None:
    """Protects AUD-02; rejects missing 1 kg over the tolerance or flagging exactly at it."""
    tolerance = int(settings.audit.pruebas.aud_02.tolerancia_kg)
    received = 50_000
    price = _reference(settings, date(2026, 4, 8))
    fires = clean(settings)
    fires.liquidaciones = [_liquidation(received + tolerance + 1, price)]
    (finding,) = _of(_audit(tmp_path, fires, "fires"), "AUD-02")
    assert finding.kg_involucrados == tolerance + 1
    assert _rows(finding) == {("recepciones", 2), ("recepciones", 3), ("liquidaciones", 2)}
    near = clean(settings)
    near.liquidaciones = [_liquidation(received + tolerance, price)]
    assert _of(_audit(tmp_path, near, "near"), "AUD-02") == []


def _shrink_kg(carga: int, pct: float) -> int:
    value = Decimal(carga) * Decimal(str(pct)) / 100
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def test_aud03_shrink_just_outside_and_inside_tolerance(tmp_path: Path, settings: Settings) -> None:
    """Protects AUD-03; rejects missing tolerance + 1 kg of shrink or flagging exactly at it."""
    params = settings.audit.pruebas.aud_03
    pct = settings.mermas.grains["maiz"].total_shrink_pct(15.2)
    assert pct is not None and pct > 0
    # Load where tolerancia_kg is the binding limit (its pp tolerance is fewer kilos).
    carga = int(params.tolerancia_kg * 100 / params.tolerancia_pp * 0.8)
    due = _shrink_kg(carga, pct)
    over = int(params.tolerancia_kg) + 1

    def dataset(merma: int) -> Data:
        data = clean(settings)
        data.recepciones[0] = _reception(6, "101000000001", carga, merma, "maiz", "15.2")
        return data

    (finding,) = _of(_audit(tmp_path, dataset(due + over), "fires"), "AUD-03")
    assert finding.kg_involucrados == over
    assert f"({due:,} kg".replace(",", ".") in finding.descripcion
    assert _of(_audit(tmp_path, dataset(due + over - 1), "near"), "AUD-03") == []
    assert _of(_audit(tmp_path, dataset(due - over), "under"), "AUD-03") != []  # less shrink too


def test_aud03_needs_both_tolerances(tmp_path: Path, settings: Settings) -> None:
    """Protects AUD-03's AND rule; rejects a finding over the kilos but under the points."""
    params = settings.audit.pruebas.aud_03
    pct = settings.mermas.grains["maiz"].total_shrink_pct(15.2)
    assert pct is not None
    carga = int((params.tolerancia_kg + 10) * 100 / params.tolerancia_pp)  # pp limit is binding
    diff = int(params.tolerancia_kg) + 5
    assert 100 * diff / carga <= params.tolerancia_pp
    data = clean(settings)
    data.recepciones[0] = _reception(
        6, "101000000001", carga, _shrink_kg(carga, pct) + diff, "maiz", "15.2"
    )
    assert _of(_audit(tmp_path, data), "AUD-03") == []


def test_aud03_moisture_within_receipt_tolerance_means_no_shrink(
    tmp_path: Path, settings: Settings
) -> None:
    """Protects AUD-03 below the receipt tolerance; rejects accepting shrink on dry grain."""
    receipt = settings.mermas.grains["maiz"].receipt_tolerance.moisture_pct
    data = clean(settings)
    data.recepciones[0] = _reception(6, "101000000001", 27_510, 550, "maiz", str(receipt - 0.8))
    (finding,) = _of(_audit(tmp_path, data), "AUD-03")
    assert "corresponde merma 0,00 %" in finding.descripcion


def test_aud04_price_at_and_past_the_band(tmp_path: Path, settings: Settings) -> None:
    """Protects AUD-04; rejects flagging a price on the band edge or missing $100/t past it."""
    band = Decimal(str(settings.audit.pruebas.aud_04.banda_pct)) / 100
    reference = _reference(settings, date(2026, 4, 8))
    high, low = reference * (1 + band), reference * (1 - band)

    def dataset(price: Decimal, moneda: str | None = "ARS") -> Data:
        data = clean(settings)
        data.liquidaciones = [_liquidation(30_000, price, moneda=moneda)]
        return data

    assert _of(_audit(tmp_path, dataset(high), "edge-high"), "AUD-04") == []
    assert _of(_audit(tmp_path, dataset(low), "edge-low"), "AUD-04") == []
    (above,) = _of(_audit(tmp_path, dataset(high + 100), "above"), "AUD-04")
    assert above.monto_ars == ((high + 100 - reference) * 30_000 / 1000).quantize(Decimal("0.01"))
    (below,) = _of(_audit(tmp_path, dataset(low - 100, None), "below"), "AUD-04")
    assert "no informa moneda" in below.descripcion


def test_aud05_operation_after_baja_or_outside_the_list(tmp_path: Path, settings: Settings) -> None:
    """Protects AUD-05; rejects flagging an operation on the baja day or missing the day after."""
    on_last_day = clean(settings)
    on_last_day.asociados[0]["fecha_baja"] = date(2026, 4, 10)  # the last invoice is that day
    assert _of(_audit(tmp_path, on_last_day, "same-day"), "AUD-05") == []
    day_after = clean(settings)
    day_after.asociados[0]["fecha_baja"] = date(2026, 4, 9)
    (finding,) = _of(_audit(tmp_path, day_after, "after"), "AUD-05")
    assert _rows(finding) == {("ventas_insumos", 3), ("asociados", 2)}  # operation and member
    assert "dado de baja el 09/04/2026" in finding.descripcion
    outsider = clean(settings)
    outsider.recepciones[0]["asociado_id"] = "X9"
    (finding,) = _of(_audit(tmp_path, outsider, "outsider"), "AUD-05")
    assert "no está en el padrón" in finding.descripcion


def test_aud06_check_digit(tmp_path: Path, settings: Settings) -> None:
    """Protects AUD-06; rejects missing a wrong check digit or flagging a valid CUIT."""
    wrong = GOOD_CUIT[:10] + str((int(GOOD_CUIT[10]) + 1) % 10)
    fires = clean(settings)
    fires.asociados[0]["cuit"] = wrong
    (finding,) = _of(_audit(tmp_path, fires, "fires"), "AUD-06")
    assert f"corresponde {GOOD_CUIT[10]}" in finding.descripcion
    assert _of(_audit(tmp_path, clean(settings), "near"), "AUD-06") == []


def test_aud07_gap_and_repeated_number(tmp_path: Path, settings: Settings) -> None:
    """Protects AUD-07; rejects missing salto_minimo missing numbers or a repeated number."""
    minimum = settings.audit.pruebas.aud_07.salto_minimo

    def dataset(second: int) -> Data:
        data = clean(settings)
        data.ventas_insumos[1] = _invoice(second, 10)
        return data

    (gap,) = _of(_audit(tmp_path, dataset(100 + minimum + 1), "gap"), "AUD-07")
    assert _rows(gap) == {("ventas_insumos", 2), ("ventas_insumos", 3)}  # both sides of the gap
    assert _of(_audit(tmp_path, dataset(100 + minimum), "near"), "AUD-07") == []
    (repeated,) = _of(_audit(tmp_path, dataset(100), "repeated"), "AUD-07")
    assert "usado en 2 facturas distintas" in repeated.descripcion


def test_aud08_stock_difference(tmp_path: Path, settings: Settings) -> None:
    """Protects AUD-08; rejects missing tolerance + 1 kg of difference or flagging exactly at it."""
    tolerance = int(settings.audit.pruebas.aud_08.tolerancia_kg)
    theoretical = 100_000 + 50_000 - 20_000

    def dataset(declared: int) -> Data:
        data = clean(settings)
        data.stock_declarado[1]["kg"] = declared
        return data

    (finding,) = _of(_audit(tmp_path, dataset(theoretical - tolerance - 1), "fires"), "AUD-08")
    assert finding.kg_involucrados == tolerance + 1
    assert _rows(finding) == {
        ("stock_declarado", 2), ("stock_declarado", 3), ("recepciones", 2), ("recepciones", 3),
        ("despachos", 2),
    }  # fmt: skip
    assert _of(_audit(tmp_path, dataset(theoretical - tolerance), "near"), "AUD-08") == []


def test_aud08_needs_both_tolerances(tmp_path: Path, settings: Settings) -> None:
    """Protects AUD-08's AND rule; rejects a finding over the kilos but under the percentage."""
    params = settings.audit.pruebas.aud_08
    data = clean(settings)
    opening = 10_000_000
    data.stock_declarado[0]["kg"] = opening
    theoretical = opening + 50_000 - 20_000
    diff = int(params.tolerancia_kg) + 1
    assert 100 * diff / theoretical <= params.tolerancia_pct
    data.stock_declarado[1]["kg"] = theoretical - diff
    assert _of(_audit(tmp_path, data), "AUD-08") == []


def test_stock_chains_closing_into_next_opening(tmp_path: Path, settings: Settings) -> None:
    """Protects stock_conciliacion; rejects a period whose opening is not the previous closing."""
    data = clean(settings)
    data.stock_declarado.append(
        {"planta": "P1", "grano": "soja", "fecha_cierre": date(2026, 5, 31), "kg": 130_000}
    )
    _audit(tmp_path, data)
    model = (tmp_path / "lake" / "gold" / "stock_conciliacion.parquet").as_posix()
    con = duckdb.connect()
    try:
        rows = con.execute(
            "SELECT periodo, stock_inicial_kg, stock_teorico_kg, diferencia_kg "
            f"FROM read_parquet('{model}') ORDER BY periodo"
        ).fetchall()
    finally:
        con.close()
    assert rows == [("2026-04", 100_000, 130_000, 0), ("2026-05", 130_000, 130_000, 0)]


def test_quarantined_row_never_reaches_a_finding(tmp_path: Path, settings: Settings) -> None:
    """Protects 'ninguna prueba lee cuarentena'; rejects a repeated CTG taken from quarantine."""
    data = clean(settings)
    _audit(tmp_path, data)
    paths = LakePaths(tmp_path / "lake")
    twin = {
        **data.recepciones[0], "cooperativa_id": COOP, "periodo_declarado": "2026-04",
        "_batch_id": "T-q", "_source_file": f"{COOP}/2026-04/q.csv", "_source_sheet": None,
        "_source_row": 9,
    }  # fmt: skip
    schema = silver_schema(SCHEMAS["recepciones"])
    arrow.write_parquet(arrow.typed_table([twin], schema), paths.quarantine / "recepciones.parquet")
    assert run_audit(paths).findings == []


# --- the generated lake: answer key, stable ids, lineage, CLI and report ---------------------


@pytest.fixture(scope="module")
def audited(
    generated: tuple[Path, list[AnswerRow]], tmp_path_factory: pytest.TempPathFactory
) -> LakePaths:
    """The generated landing, ingested (four coops), built and audited."""
    source, _ = generated
    paths = LakePaths(tmp_path_factory.mktemp("audit"))
    shutil.copytree(source / "landing", paths.landing)
    for coop in ("COOP-A", "COOP-B", "COOP-C", "COOP-D"):
        for period in ("2026-04", "2026-05"):
            ingest_folder(coop, paths.landing / coop / period, paths)
    build(paths)
    run_audit(paths)
    return paths


def test_every_planted_audit_error_is_found_without_false_positives(
    audited: LakePaths, generated: tuple[Path, list[AnswerRow]]
) -> None:
    """Protects the audit eval threshold; rejects recall under 100 % or any false positive."""
    _, answers = generated
    scores = score(read_findings(audited), answers)
    assert [(s.codigo, s.falsos_negativos, s.falsos_positivos) for s in scores] == [
        (s.codigo, 0, 0) for s in scores
    ]
    assert all(s.plantados > 0 for s in scores)


def test_no_finding_carries_a_quarantined_row(audited: LakePaths) -> None:
    """Protects quality != finding; rejects a finding explained by a quarantined row."""
    assert (audited.quarantine / "recepciones.parquet").exists()
    assert quarantined_in_findings(audited, read_findings(audited)) == 0


def test_finding_ids_are_stable_and_keep_their_state(audited: LakePaths) -> None:
    """Protects stable ids; rejects ids that change between runs or a reset reviewed state."""
    first = read_findings(audited)
    target = audited.gold / "hallazgos.parquet"
    reviewed = first[0].id
    con = duckdb.connect()
    try:
        con.execute(
            f"COPY (SELECT * REPLACE (CASE WHEN id = '{reviewed}' THEN 'en_revision' "
            f"ELSE estado END AS estado) FROM read_parquet('{target.as_posix()}')) "
            f"TO '{target.as_posix()}.tmp' (FORMAT parquet)"
        )
    finally:
        con.close()
    Path(f"{target}.tmp").replace(target)
    second = run_audit(audited).findings
    assert sorted(f.id for f in second) == sorted(f.id for f in first)
    assert len({f.id for f in second}) == len(second)
    assert {f.id: f.estado for f in second}[reviewed] == "en_revision"
    assert {f.estado for f in second if f.id != reviewed} == {"abierto"}


def test_finding_id_is_the_hash_of_test_and_source_rows(audited: LakePaths) -> None:
    """Protects the id recipe; rejects an id that depends on batch ids or row order."""
    for finding in read_findings(audited):
        rows = sorted(f"{r.archivo}|{r.hoja or ''}|{r.fila}" for r in finding.linaje)
        digest = hashlib.sha256(f"{finding.codigo_prueba}\n{chr(10).join(rows)}".encode())
        assert finding.id == f"H-{digest.hexdigest()[:16]}"


def test_aggregate_findings_keep_every_source_row(audited: LakePaths) -> None:
    """Protects the lineage rule; rejects an AUD-02 or AUD-08 finding missing its rows."""
    findings = read_findings(audited)
    for finding in _of(findings, "AUD-02"):
        entities = {r.entidad for r in finding.linaje}
        assert entities == {"recepciones", "liquidaciones"}
    for finding in _of(findings, "AUD-08"):
        stock = [r for r in finding.linaje if r.entidad == "stock_declarado"]
        assert len(stock) == 2  # opening and closing
        assert {r.entidad for r in finding.linaje} == {
            "stock_declarado", "recepciones", "despachos",
        }  # fmt: skip
    (ctg,) = [f for f in _of(findings, "AUD-01") if f.cooperativa_id == "COOP-C"]
    assert {r.archivo for r in ctg.linaje} == {
        "COOP-C/2026-04/recepciones.json", "COOP-C/2026-05/recepciones.json",
    }  # fmt: skip


def test_audit_command_prints_the_summary(audited: LakePaths) -> None:
    """Protects `lake audit`; rejects a run without the summary per cooperative and severity."""
    result = CliRunner().invoke(
        app, ["audit", "--data-dir", str(audited.data_dir)], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0, result.output
    assert "Hallazgos por cooperativa y severidad" in result.output
    assert "hallazgos: 24" in result.output


def test_audit_report_is_deterministic_and_complete(audited: LakePaths, tmp_path: Path) -> None:
    """Protects `lake audit-report`; rejects a report missing a section or changing between runs."""
    first = write_audit_report(audited, "COOP-A", tmp_path / "a", today=TODAY)
    second = write_audit_report(audited, "COOP-A", tmp_path / "b", today=TODAY)
    text = first.markdown.read_text(encoding="utf-8")
    assert text == second.markdown.read_text(encoding="utf-8")
    assert first.markdown.name == "auditoria_COOP-A_2026-05.md"
    for heading in ("## 1. Alcance", "## 2. Cooperativa", "## 3. Resumen de hallazgos"):
        assert heading in text
    assert text.count("**Observación.**") == len(first.hallazgos) == 8
    for part in ("**Evidencia.**", "**Impacto.**", "**Riesgo.**", "**Pedido a la cooperativa.**"):
        assert text.count(part) == 8
    assert "«COOP-A/2026-04/RECEP_202604.csv», filas" in text  # the CTG evidence
    april = write_audit_report(audited, "COOP-A", tmp_path / "c", "2026-04", TODAY)
    assert {f.periodo for f in april.hallazgos} == {"2026-04"}
