"""`lake export-bi`: CSV files for Power BI in Spanish, with lineage and documented measures."""

import csv
import shutil
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import cast

import pytest
from typer.testing import CliRunner

from lake.audit import read_findings
from lake.bi import ENCODING, ExportError, cell, export_powerbi
from lake.cli import app
from lake.config import load_quality
from lake.dashboard.demo import build_demo_lake
from lake.generator.model import AnswerRow
from lake.paths import LakePaths
from lake.quality.scores import read_scores, summarize

FILES = (
    "cooperativas.csv",
    "quality_scores.csv",
    "hallazgos.csv",
    "hallazgos_linaje.csv",
    "stock_conciliacion.csv",
    "stock_conciliacion_linaje.csv",
    "posicion_asociado.csv",
    "posicion_asociado_linaje.csv",
)
KEYS = {
    "hallazgos": "id",
    "stock_conciliacion": "clave_stock",
    "posicion_asociado": "clave_posicion",
}


@pytest.fixture(scope="module")
def exported(
    generated: tuple[Path, list[AnswerRow]], tmp_path_factory: pytest.TempPathFactory
) -> tuple[LakePaths, Path]:
    """The generated landing built and audited, then exported."""
    source, _ = generated
    paths = LakePaths(tmp_path_factory.mktemp("bi"))
    shutil.copytree(source / "landing", paths.landing)
    build_demo_lake(paths)
    out = paths.data_dir / "powerbi"
    export_powerbi(paths, out)
    return paths, out


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding=ENCODING, newline="") as handle:
        return list(csv.DictReader(handle, delimiter=";"))


def _number(text: str) -> Decimal:
    return Decimal(text.replace(",", "."))


def test_cells_use_decimal_comma_and_iso_dates() -> None:
    """Protects what Power BI in Spanish parses; rejects 0.5, 1.2E+7 or a dd/mm date."""
    assert cell(0.5) == "0,5"
    assert cell(-0.0736310462013863) == "-0,0736310462013863"
    assert cell(Decimal("12816804.0000")) == "12816804"
    assert cell(1e-05) == "0,00001"
    assert cell(1234567) == "1234567"
    assert cell(date(2026, 4, 30)) == "2026-04-30"
    assert cell(datetime(2026, 6, 8, 12, 0)) == "2026-06-08 12:00:00"
    assert (cell(None), cell("COOP-A")) == ("", "COOP-A")


def test_every_file_has_bom_semicolons_and_header(exported: tuple[LakePaths, Path]) -> None:
    """Protects opening without settings; rejects a file without BOM or with commas as separator."""
    _, out = exported
    assert sorted(p.name for p in out.glob("*.csv")) == sorted(FILES)
    for name in FILES:
        raw = (out / name).read_bytes()
        assert raw.startswith(b"\xef\xbb\xbf"), name
        header = raw[3:].split(b"\r\n", 1)[0].decode("utf-8")
        assert ";" in header and "," not in header, name


def test_numbers_round_trip_with_decimal_comma(exported: tuple[LakePaths, Path]) -> None:
    """Protects exported values; rejects a difference that changes when read back."""
    paths, out = exported
    rows = {r["clave_stock"]: r for r in _read(out / "stock_conciliacion.csv")}
    findings = {f.id: f for f in read_findings(paths)}
    for row in _read(out / "hallazgos.csv"):
        finding = findings[row["id"]]
        if finding.monto_ars is not None:
            assert _number(row["monto_ars"]) == finding.monto_ars.normalize()
    assert any("," in r["diferencia_pct"] for r in rows.values())
    for r in rows.values():
        expected = _number(r["stock_teorico_kg"]) - _number(r["stock_declarado_kg"])
        assert -_number(r["diferencia_kg"]) == expected


def test_lineage_is_exported_for_every_gold_row(exported: tuple[LakePaths, Path]) -> None:
    """Protects the lineage rule; rejects a gold row whose source rows are not in the export."""
    paths, out = exported
    for model, key in KEYS.items():
        rows = _read(out / f"{model}.csv")
        lineage = _read(out / f"{model}_linaje.csv")
        keys = [r[key] for r in rows]
        assert len(keys) == len(set(keys)), model
        assert len(lineage) == sum(int(r["filas_origen"]) for r in rows), model
        assert {r[key] for r in lineage} == set(keys), model
        assert all(r["_batch_id"] and r["_source_file"] and r["_source_row"] for r in lineage)
    by_id: dict[str, set[tuple[str, str]]] = {}
    for r in _read(out / "hallazgos_linaje.csv"):
        by_id.setdefault(r["id"], set()).add((r["_source_file"], r["_source_row"]))
    for finding in read_findings(paths):
        assert by_id[finding.id] == {(s.archivo, str(s.fila)) for s in finding.linaje}


def test_every_table_relates_to_cooperativas(exported: tuple[LakePaths, Path]) -> None:
    """Protects the cooperativa_id relationship; rejects a row with no cooperative to relate to."""
    _, out = exported
    coops = [r["cooperativa_id"] for r in _read(out / "cooperativas.csv")]
    assert coops == ["COOP-A", "COOP-B", "COOP-C", "COOP-D"]
    assert all(r["nombre"].endswith("Demo") for r in _read(out / "cooperativas.csv"))
    for name in ("quality_scores", *KEYS):
        assert {r["cooperativa_id"] for r in _read(out / f"{name}.csv")} <= set(coops), name


def test_documented_measures_match_the_lake(exported: tuple[LakePaths, Path]) -> None:
    """Protects docs/powerbi/README.md; rejects a DAX recipe that disagrees with the pipeline."""
    paths, out = exported
    scores = _read(out / "quality_scores.csv")
    expected = {s.cooperativa: s.puntaje for s in summarize(read_scores(paths), load_quality())}
    for coop, puntaje in expected.items():
        mine = [r for r in scores if r["cooperativa_id"] == coop]
        weights = [
            int(r["filas_evaluadas"] if r["estado"] == "procesado" else r["filas_bronze"])
            for r in mine
        ]
        values = [_number(r["puntaje"]) if r["puntaje"] else Decimal(0) for r in mine]
        weighted = sum(w * v for w, v in zip(weights, values, strict=True)) / sum(weights)
        assert float(weighted) == pytest.approx(puntaje)
    open_findings = [r for r in _read(out / "hallazgos.csv") if r["estado"] == "abierto"]
    assert len(open_findings) == sum(1 for f in read_findings(paths) if f.estado == "abierto")
    quarantined = sum(int(r["filas_cuarentena"]) for r in scores)
    assert quarantined == sum(cast(int, r["filas_cuarentena"]) for r in read_scores(paths)) > 0


def test_export_is_deterministic(exported: tuple[LakePaths, Path], tmp_path: Path) -> None:
    """Protects reproducible exports; rejects files whose bytes change between runs."""
    paths, out = exported
    again = tmp_path / "again"
    export_powerbi(paths, again)
    for name in FILES:
        assert (again / name).read_bytes() == (out / name).read_bytes(), name


def test_export_without_gold_fails_clearly(tmp_path: Path) -> None:
    """Protects the command's error; rejects writing empty files when gold is missing."""
    paths = LakePaths(tmp_path / "data")
    with pytest.raises(ExportError, match="lake build"):
        export_powerbi(paths, tmp_path / "out")
    assert not (tmp_path / "out").exists()
    result = CliRunner().invoke(
        app, ["export-bi", "--data-dir", str(paths.data_dir), "--salida", str(tmp_path / "out")]
    )
    assert result.exit_code == 1
