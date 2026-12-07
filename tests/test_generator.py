"""Generator output: determinism, the answer key, and the scenario's re-sent files."""

import csv
import io
import json
import zipfile
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook

from lake.generator import LandingNotEmptyError, generate
from lake.generator.model import AnswerRow

REPO_DATA = Path(__file__).resolve().parents[1] / "data"
AUDIT_TESTS = [f"AUD-0{n}" for n in range(1, 9)]
QUALITY_REASONS = [
    "fecha_invalida",
    "kg_negativo",
    "grano_desconocido",
    "campo_obligatorio_vacio",
    "fila_duplicada",
]


def _files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _comparable(root: Path) -> dict[str, object]:
    """File contents by path; xlsx compared by archive members, since deflate bytes may differ
    between zlib builds (Windows vs Linux) even when the content is the same."""
    contents: dict[str, object] = {}
    for name, data in _files(root).items():
        if name.endswith(".xlsx"):
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                contents[name] = {n: archive.read(n) for n in archive.namelist()}
        else:
            contents[name] = data
    return contents


def _read_answer_key(data_dir: Path) -> list[dict[str, str]]:
    with (data_dir / "answer_key.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _source_row(landing: Path, answer: AnswerRow) -> list[str]:
    """Cells of the row an answer-key entry points to, as text, whatever the format."""
    path = landing / answer.archivo
    if path.suffix == ".csv":
        encoding = "latin-1" if answer.cooperativa == "COOP-A" else "utf-8-sig"
        lines = path.read_text(encoding=encoding).splitlines()
        delimiter = ";" if answer.cooperativa == "COOP-A" else ","
        return next(csv.reader([lines[answer.fila_origen - 1]], delimiter=delimiter))
    if path.suffix == ".json":
        payload: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        record = payload[answer.hoja][answer.fila_origen - 1]
        return [json.dumps(record, ensure_ascii=False)]
    sheet = load_workbook(path, read_only=True)[answer.hoja]
    row = next(
        sheet.iter_rows(min_row=answer.fila_origen, max_row=answer.fila_origen, values_only=True)
    )
    return ["" if v is None else str(v) for v in row]


def test_same_seed_gives_identical_bytes(
    generated: tuple[Path, list[AnswerRow]], tmp_path: Path
) -> None:
    """Protects reproducibility; rejects any file (xlsx included) that changes between runs."""
    first, _ = generated
    generate(42, tmp_path)
    assert _files(first) == _files(tmp_path)


def test_committed_data_matches_seed_42(generated: tuple[Path, list[AnswerRow]]) -> None:
    """Protects committed landing data; rejects hand edits or a generator change not committed."""
    fresh, _ = generated
    committed = REPO_DATA / "landing"
    assert _comparable(committed) == _comparable(fresh / "landing")
    key = (REPO_DATA / "answer_key.csv").read_bytes()
    assert key == (fresh / "answer_key.csv").read_bytes()


def test_different_seed_gives_different_data(
    generated: tuple[Path, list[AnswerRow]], tmp_path: Path
) -> None:
    """Protects the seed actually driving the data; rejects a generator that ignores it."""
    first, _ = generated
    generate(7, tmp_path)
    original = (first / "landing/COOP-A/2026-04/RECEP_202604.csv").read_bytes()
    assert (tmp_path / "landing/COOP-A/2026-04/RECEP_202604.csv").read_bytes() != original


def test_each_audit_test_has_two_to_four_cases(generated: tuple[Path, list[AnswerRow]]) -> None:
    """Protects measurability of D5; rejects an audit test with under 2 or over 4 cases."""
    data_dir, _ = generated
    rows = _read_answer_key(data_dir)
    counts = Counter(r["codigo"] for r in rows if r["tipo"] == "auditoria")
    assert sorted(counts) == AUDIT_TESTS
    assert all(2 <= counts[test] <= 4 for test in AUDIT_TESTS), counts
    coops = {test: {r["cooperativa"] for r in rows if r["codigo"] == test} for test in AUDIT_TESTS}
    assert all(len(c) >= 2 for c in coops.values()), coops


def test_every_quality_reason_is_planted(generated: tuple[Path, list[AnswerRow]]) -> None:
    """Protects D3's quarantine tests; rejects a quality reason with no planted example."""
    data_dir, _ = generated
    reasons = {r["codigo"] for r in _read_answer_key(data_dir) if r["tipo"] == "calidad"}
    assert set(QUALITY_REASONS) <= reasons


def test_answer_key_points_to_the_planted_rows(generated: tuple[Path, list[AnswerRow]]) -> None:
    """Protects source-row numbering; rejects an answer-key row that points to the wrong row."""
    data_dir, answers = generated
    landing = data_dir / "landing"
    for answer in answers:
        cells = _source_row(landing, answer)
        text = " ".join(cells)
        assert text.strip(), answer
        if answer.codigo == "AUD-01":
            ctg = answer.detalle.split()[1]
            assert ctg in text, answer
        elif answer.codigo == "kg_negativo":
            assert "-" in text, answer
        elif answer.codigo == "grano_desconocido":
            assert any(v in text for v in ("CZ", "Colza", "GR-99")), answer
        elif answer.codigo == "fila_duplicada":
            previous = replace(answer, fila_origen=answer.fila_origen - 1)
            assert cells[1:] == _source_row(landing, previous)[1:], answer
        elif answer.codigo == "fecha_invalida":
            assert any(v in text for v in ("31/04/2026", "2026-04-31", "31-04-2026")), answer


def test_answer_key_stays_outside_landing(generated: tuple[Path, list[AnswerRow]]) -> None:
    """Protects the pipeline from seeing the solutions; rejects an answer key under landing."""
    data_dir, _ = generated
    assert (data_dir / "answer_key.csv").exists()
    assert not list((data_dir / "landing").rglob("answer_key*"))


def test_coop_a_resends_april_members_identically(generated: tuple[Path, list[AnswerRow]]) -> None:
    """Protects the duplicate-batch scenario; rejects a re-sent file that is not byte-identical."""
    data_dir, _ = generated
    april = data_dir / "landing/COOP-A/2026-04/ASOC_202604.csv"
    resent = data_dir / "landing/COOP-A/2026-05/ASOC_202604.csv"
    assert resent.read_bytes() == april.read_bytes()


def test_coop_b_corrected_workbook_fixes_one_stock_cell(
    generated: tuple[Path, list[AnswerRow]],
) -> None:
    """Protects the corrected-version scenario; rejects a correction that changes anything else."""
    data_dir, _ = generated
    original = load_workbook(data_dir / "landing/COOP-B/2026-04/Planilla Abril 2026.xlsx")
    fixed = load_workbook(data_dir / "landing/COOP-B/2026-05/Planilla Abril 2026 - CORREGIDA.xlsx")
    assert original.sheetnames == fixed.sheetnames
    differences: list[tuple[str, str, object, object]] = []
    for name in original.sheetnames:
        for row_a, row_b in zip(original[name].iter_rows(), fixed[name].iter_rows(), strict=True):
            for a, b in zip(row_a, row_b, strict=True):
                if a.value != b.value:
                    differences.append((name, a.coordinate, a.value, b.value))
    assert len(differences) == 1, differences
    sheet, _, wrong, right = differences[0]
    assert sheet == "Stock"
    assert isinstance(wrong, int)
    assert isinstance(right, int)
    assert wrong == right * 10


def test_regenerating_the_same_seed_changes_nothing(
    generated: tuple[Path, list[AnswerRow]],
) -> None:
    """Protects idempotent generation; rejects rewriting landing when the output is identical."""
    data_dir, _ = generated
    before = {p: p.stat().st_mtime_ns for p in data_dir.rglob("*") if p.is_file()}
    result = generate(42, data_dir)
    assert result.unchanged
    assert {p: p.stat().st_mtime_ns for p in data_dir.rglob("*") if p.is_file()} == before


def test_refuses_to_overwrite_landing_without_force(tmp_path: Path) -> None:
    """Protects committed landing data; rejects silently overwriting existing files."""
    (tmp_path / "landing").mkdir()
    (tmp_path / "landing" / "keep.txt").write_text("x", encoding="utf-8")
    with pytest.raises(LandingNotEmptyError):
        generate(42, tmp_path)
    assert (tmp_path / "landing" / "keep.txt").exists()
