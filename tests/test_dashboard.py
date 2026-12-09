"""The dashboard: the demo lake it builds, the data its pages read and the pages themselves."""

import io
import json
import re
import shutil
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest

from lake.audit import SourceRef, read_findings
from lake.config import DIMENSIONS, load_quality
from lake.dashboard import data, fmt
from lake.dashboard.demo import build_demo_lake, lake_ready, load_demo
from lake.generator.model import AnswerRow
from lake.ingest import catalog
from lake.paths import LakePaths
from lake.quality.scores import CoopScore, read_scores

APP = Path(__file__).resolve().parents[1] / "app"
PAGES = {
    "paginas/resumen.py": "Resumen del lago",
    "paginas/cooperativa.py": "Cooperativa",
    "paginas/hallazgos.py": "Hallazgos de auditoría",
    "paginas/stock.py": "Conciliación de stock",
    "paginas/recorrido.py": "Recorrido de un dato",
    "paginas/incorporar.py": "Incorporar una cooperativa",
    "paginas/como_funciona.py": "Cómo funciona",
}
BANNER = "Datos ficticios. Prototipo de portfolio. Las cooperativas y la federación no existen."


@pytest.fixture(scope="module")
def demo(
    generated: tuple[Path, list[AnswerRow]], tmp_path_factory: pytest.TempPathFactory
) -> LakePaths:
    """A lake built the way the dashboard builds it, from landing only."""
    source, _ = generated
    paths = LakePaths(tmp_path_factory.mktemp("demo"))
    shutil.copytree(source / "landing", paths.landing)
    build_demo_lake(paths)
    return paths


def _count(paths: LakePaths, table: str) -> int:
    con = catalog.connect(paths)
    try:
        return int(catalog.rows(con, f"SELECT count(*) FROM {table}")[0][0])
    finally:
        con.close()


# --- formats ---------------------------------------------------------------------------------


def test_numbers_use_argentine_format() -> None:
    """Protects the dashboard's number format; rejects 1,234.5 or a "-0" for a tiny negative."""
    assert fmt.number(1234567.891, 2) == "1.234.567,89"
    assert fmt.number(-223991) == "-223.991"
    assert fmt.number(-0.04, 1) == "0,0"
    assert fmt.kg(31570) == "31.570 kg"
    assert fmt.ars(5933640.4) == "$ 5.933.640"
    assert fmt.percent(0.8917) == "89,2 %"
    assert fmt.points(-2.96) == "-3,0 %"
    assert (fmt.number(None), fmt.kg(None), fmt.day(None)) == ("-", "-", "-")
    assert fmt.ars_short(110616962.4) == "$ 110,6 millones"
    assert (fmt.value(24576), fmt.value(Decimal("12.7000")), fmt.value(date(2026, 4, 1))) == (
        "24.576", "12,70", "01/04/2026",
    )  # fmt: skip


def test_quality_scores_round_down_like_the_cli() -> None:
    """Protects score display; rejects 99,98 % shown as 100,0 % or 89,17 % as 89,2 %."""
    assert fmt.score(0.99984) == "99,9 %"
    assert fmt.score(0.89173) == "89,1 %"
    assert fmt.score(0.9) == "90,0 %"
    assert fmt.score(1.0) == "100,0 %"


# --- the demo lake ---------------------------------------------------------------------------


def test_demo_lake_is_built_from_landing_alone(
    demo: LakePaths, generated: tuple[Path, list[AnswerRow]]
) -> None:
    """Protects the first start of the app; rejects a lake without gold or missing findings."""
    _, answers = generated
    planted = {a.codigo for a in answers if a.tipo == "auditoria"}
    assert lake_ready(demo)
    findings = read_findings(demo)
    assert len(findings) == sum(1 for a in answers if a.tipo == "auditoria")
    assert {f.codigo_prueba for f in findings} == planted
    assert len(read_scores(demo)) == 47  # current batches of the four contracted cooperatives


def test_rebuilding_the_demo_lake_ingests_nothing_again(demo: LakePaths) -> None:
    """Protects idempotence; rejects a rebuild that re-ingests or logs extra duplicates."""
    batches, duplicates = _count(demo, "batches"), _count(demo, "duplicados_omitidos")
    ids = sorted(f.id for f in read_findings(demo))
    again = build_demo_lake(demo)
    assert again.ingestados == 0
    assert (_count(demo, "batches"), _count(demo, "duplicados_omitidos")) == (batches, duplicates)
    assert sorted(f.id for f in read_findings(demo)) == ids


def test_demo_shipments_are_the_readme_commands() -> None:
    """Protects one source for reception dates; rejects config/demo.yaml drifting from README."""
    readme = Path("README.md").read_text(encoding="utf-8")
    for s in load_demo().envios:
        command = (
            f"lake ingest {s.cooperativa} data/landing/{s.cooperativa}/{s.carpeta} "
            f"--recibido-el {s.recibido_el.isoformat()}"
        )
        assert command in readme


# --- page data -------------------------------------------------------------------------------


def _score(passes: bool) -> CoopScore:
    return CoopScore("COOP-X", 1, 0, 10, 0, dict.fromkeys(DIMENSIONS, 1.0), 1.0, passes)


def test_traffic_light_rule() -> None:
    """Protects the summary's traffic light; rejects green with open findings or poor quality."""
    none = {"alta": 0, "media": 0, "baja": 0}
    assert data.traffic_light(_score(True), none) == "verde"
    assert data.traffic_light(_score(True), {**none, "media": 1}) == "amarillo"
    assert data.traffic_light(_score(True), {**none, "alta": 1}) == "rojo"
    assert data.traffic_light(_score(False), none) == "rojo"
    assert data.traffic_light(None, none) == "rojo"


def test_overview_adds_up_the_open_findings(demo: LakePaths) -> None:
    """Protects the summary totals; rejects counts or kilos that differ from gold/hallazgos."""
    rows = data.overview(demo, load_quality())
    findings = [f for f in data.findings(demo) if f["estado"] == data.OPEN]
    assert [r.cooperativa for r in rows] == ["COOP-A", "COOP-B", "COOP-C", "COOP-D"]
    assert sum(sum(r.abiertos.values()) for r in rows) == len(findings)
    assert sum(r.kg for r in rows) == sum(int(str(f["kg_involucrados"] or 0)) for f in findings)
    assert all(r.nombre.endswith("Demo") and r.puntaje is not None for r in rows)


def test_stock_marks_exactly_the_aud08_findings(demo: LakePaths) -> None:
    """Protects the stock page highlight; rejects a row marked without (or despite) AUD-08."""
    marked = {str(r["hallazgo"]) for r in data.stock(demo) if r["fuera_de_tolerancia"]}
    aud08 = {f.id for f in read_findings(demo) if f.codigo_prueba == "AUD-08"}
    assert marked == aud08
    assert aud08


def test_evidence_shows_every_source_row_from_bronze(demo: LakePaths) -> None:
    """Protects finding evidence; rejects a source row of a finding missing from the page."""
    for finding in read_findings(demo):
        blocks = data.evidence(demo, finding.linaje)
        shown = {(b.lote, int(str(r["fila"]))) for b in blocks for r in b.filas}
        assert shown == {(r.batch_id, r.fila) for r in finding.linaje}, finding.id


def _first_ref(paths: LakePaths, extension: str) -> SourceRef:
    for finding in read_findings(paths):
        for ref in finding.linaje:
            if ref.archivo.lower().endswith(extension):
                return ref
    raise AssertionError(f"no finding comes from a {extension} file")


def test_trace_reaches_the_original_csv_line(demo: LakePaths) -> None:
    """Protects the lineage page for CSV; rejects a landing line that is not the bronze row."""
    ref = _first_ref(demo, ".csv")
    trace = data.trace(demo, ref)
    assert trace.silver and len(trace.bronze) == 1 and trace.landing is not None
    assert trace.lote is not None
    values = [v for k, v in trace.bronze[0].items() if k != "fila"]
    assert trace.landing.original.split(str(trace.lote["separador"])) == values
    assert trace.landing.ubicacion == f"línea {ref.fila}"


def test_trace_reaches_the_original_excel_row(demo: LakePaths) -> None:
    """Protects the lineage page for Excel; rejects showing a different row of the sheet."""
    ref = _first_ref(demo, ".xlsx")
    trace = data.trace(demo, ref)
    assert trace.silver and len(trace.bronze) == 1 and trace.landing is not None
    cells = {k.split(" · ")[0]: v for k, v in trace.bronze[0].items() if k != "fila" and v}
    for letter, value in cells.items():
        assert f"{letter}: {value}" in trace.landing.original
    assert any(" · " in k for k in trace.bronze[0])  # letters carry the sheet's header names


def test_trace_reaches_the_original_json_record(demo: LakePaths) -> None:
    """Protects the lineage page for JSON; rejects a record other than the source position."""
    ref = _first_ref(demo, ".json")
    trace = data.trace(demo, ref)
    assert trace.silver and len(trace.bronze) == 1 and trace.landing is not None
    record = json.loads(trace.landing.original)
    assert set(record) == {k for k in trace.bronze[0] if k != "fila"}
    assert re.search(rf"registro {ref.fila}$", trace.landing.ubicacion)


def test_quarantine_rows_keep_reason_and_original_row(demo: LakePaths) -> None:
    """Protects the cooperative page; rejects a quarantined row without its reason or row."""
    rows = [
        r for coop in ("COOP-A", "COOP-B", "COOP-C", "COOP-D") for r in data.quarantine(demo, coop)
    ]
    assert rows
    assert all(r["motivo"] and r["fila_origen"] and r["_source_row"] for r in rows)


def test_findings_excel_keeps_numbers_as_numbers(demo: LakePaths) -> None:
    """Protects the Excel download; rejects kilos written as text or rows left out."""
    rows = data.findings(demo)
    book = load_workbook(io.BytesIO(data.findings_excel(rows)))
    sheet = book.active
    assert sheet is not None
    assert sheet.max_row == len(rows) + 1
    kilos = [c.value for c in sheet["I"][1:] if c.value is not None]
    assert kilos and all(isinstance(v, int | float) for v in kilos)


# --- the app ---------------------------------------------------------------------------------


def test_app_builds_the_lake_and_every_page_renders(
    generated: tuple[Path, list[AnswerRow]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Protects the dashboard end to end; rejects a missing banner or a page that fails."""
    source, _ = generated
    lake = LakePaths(tmp_path / "data")
    shutil.copytree(source / "landing", lake.landing)
    monkeypatch.setenv("LAKE_DATA_DIR", str(lake.data_dir))
    monkeypatch.setattr(sys, "path", [str(APP.resolve()), *sys.path])
    sys.modules.pop("comun", None)  # it reads LAKE_DATA_DIR when imported

    app = AppTest.from_file(str(APP / "Inicio.py"), default_timeout=600)
    app.run()
    assert not app.exception, [e.value for e in app.exception]
    assert lake_ready(lake)
    assert next(i.value for i in app.info) == BANNER
    for page, title in PAGES.items():
        app.switch_page(page)
        app.run()
        assert not app.exception, (page, [e.value for e in app.exception])
        assert [t.value for t in app.title] == [title]
        assert next(i.value for i in app.info) == BANNER
    sys.modules.pop("comun", None)


def test_metric_amounts_fit_a_narrow_tile() -> None:
    """Protects the summary's amount tile; rejects a long '$ 110,6 millones' that gets cut."""
    assert fmt.ars_compact(110616962.4) == "$ 110,6 M"
    assert fmt.ars_compact(-2500000) == "$ -2,5 M"
    assert fmt.ars_compact(557933) == "$ 557.933"
    assert fmt.ars_compact(None) == "-"
