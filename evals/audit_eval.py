"""Audit tests evaluation: findings vs the planted errors of the answer key.

No AI involved, so it runs in CI. It copies the committed landing files to a temporary lake,
ingests the four cooperatives with their approved contracts, builds silver, runs `lake audit`
and, per test, counts:

- verdaderos positivos: planted errors of the test that some finding of the test carries in
  its lineage (file, sheet and source row);
- falsos negativos: planted errors no finding carries;
- falsos positivos: findings of the test that carry no planted error of that test.

Threshold (docs/PRUEBAS-DE-AUDITORIA.md): recall 100 % and zero false positives. It also
checks that no finding comes from a quarantined row.

    uv run python -m evals.audit_eval            # writes its section of evals/RESULTS.md
    uv run python -m evals.audit_eval --check    # CI: writes nothing, exit 1 below threshold
"""

import shutil
import sys
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from evals.results import RESULTS, write_section
from lake import arrow
from lake.audit import AUDIT_CODES, Finding, run_audit
from lake.config import default_settings
from lake.contracts import CANONICAL_ENTITIES
from lake.generator import read_answer_key
from lake.generator.model import AnswerRow
from lake.ingest import ingest_folder
from lake.paths import LakePaths
from lake.pipeline import build

DATA_DIR = Path("data")
COOPERATIVES = ("COOP-A", "COOP-B", "COOP-C", "COOP-D")

Place = tuple[str, str, int]  # file, sheet ("" when none), source row


@dataclass(frozen=True)
class TestScore:
    codigo: str
    plantados: int
    hallazgos: int
    verdaderos_positivos: int
    falsos_positivos: int
    falsos_negativos: int

    @property
    def recall(self) -> float | None:
        return self.verdaderos_positivos / self.plantados if self.plantados else None

    @property
    def precision(self) -> float | None:
        if not self.hallazgos:
            return None
        return (self.hallazgos - self.falsos_positivos) / self.hallazgos

    @property
    def passes(self) -> bool:
        return self.falsos_negativos == 0 and self.falsos_positivos == 0


def _places(finding: Finding) -> set[Place]:
    return {(r.archivo, r.hoja or "", r.fila) for r in finding.linaje}


def _answer_place(answer: AnswerRow) -> Place:
    return (answer.archivo, answer.hoja, answer.fila_origen)


def score(findings: list[Finding], answers: list[AnswerRow]) -> list[TestScore]:
    """Per audit test, true positives, false positives and false negatives."""
    scores: list[TestScore] = []
    for code in AUDIT_CODES:
        planted = [a for a in answers if a.tipo == "auditoria" and a.codigo == code]
        mine = [f for f in findings if f.codigo_prueba == code]
        carried = [_places(f) for f in mine]
        detected = [a for a in planted if any(_answer_place(a) in c for c in carried)]
        wanted = {_answer_place(a) for a in planted}
        false_positives = [c for c in carried if not c & wanted]
        scores.append(
            TestScore(
                code,
                len(planted),
                len(mine),
                len(detected),
                len(false_positives),
                len(planted) - len(detected),
            )
        )
    return scores


def quarantined_in_findings(paths: LakePaths, findings: list[Finding]) -> int:
    """Findings that carry a quarantined row (must be 0: audits never read quarantine)."""
    quarantined: set[Place] = set()
    for entity in CANONICAL_ENTITIES:
        parquet = paths.quarantine / f"{entity}.parquet"
        if parquet.exists():
            for r in arrow.to_records(arrow.read_parquet(parquet)):
                sheet = r["_source_sheet"]
                quarantined.add(
                    (str(r["_source_file"]), "" if sheet is None else str(sheet),
                     int(str(r["_source_row"])))
                )  # fmt: skip
    return sum(1 for f in findings if _places(f) & quarantined)


def evaluate_lake(data_dir: Path = DATA_DIR) -> tuple[list[TestScore], int, int]:
    """(scores, findings carrying quarantined rows, total findings) for the committed data."""
    answers = read_answer_key(data_dir / "answer_key.csv")
    with tempfile.TemporaryDirectory(prefix="audit-eval-") as tmp:
        paths = LakePaths(Path(tmp))
        shutil.copytree(data_dir / "landing", paths.landing)
        for coop in COOPERATIVES:
            for period in sorted(p for p in (paths.landing / coop).iterdir() if p.is_dir()):
                ingest_folder(coop, period, paths)
        build(paths)
        findings = run_audit(paths).findings
        leaked = quarantined_in_findings(paths, findings)
    return score(findings, answers), leaked, len(findings)


def _pct(value: float | None) -> str:
    return "no aplica" if value is None else f"{100 * value:.1f} %".replace(".", ",")


def render(scores: list[TestScore], leaked: int, total: int, today: date) -> str:
    settings = default_settings()
    names = {
        code: t["nombre"] for code, t in settings.audit.pruebas.model_dump(by_alias=True).items()
    }
    planted = sum(s.plantados for s in scores)
    found = sum(s.verdaderos_positivos for s in scores)
    false_positives = sum(s.falsos_positivos for s in scores)
    lines = [
        "## Pruebas de auditoría (sin IA)",
        "",
        f"- Fecha: {today.isoformat()}",
        "- Datos: data/landing (semilla 42) de las cuatro cooperativas, ingestados con sus "
        "contratos aprobados, `lake build` y `lake audit`.",
        "- Referencia: los errores de auditoría plantados en data/answer_key.csv.",
        "- Corre en CI: `uv run python -m evals.audit_eval --check` (no usa IA). Para "
        "actualizar esta sección: `uv run python -m evals.audit_eval`.",
        "- Un hallazgo detecta un error plantado si la fila plantada (archivo, hoja y fila de "
        "origen) está entre sus filas de origen.",
        "- Umbral: recall 100 % y cero falsos positivos en cada prueba.",
        "",
        "| Prueba | Plantados | Hallazgos | VP | FP | FN | Recall | Precisión | Estado |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for s in scores:
        lines.append(
            f"| {s.codigo} · {names[s.codigo]} | {s.plantados} | {s.hallazgos} | "
            f"{s.verdaderos_positivos} | {s.falsos_positivos} | {s.falsos_negativos} | "
            f"{_pct(s.recall)} | {_pct(s.precision)} | {'OK' if s.passes else 'NO LLEGA'} |"
        )
    lines += [
        f"| **Total** | **{planted}** | **{total}** | **{found}** | **{false_positives}** | "
        f"**{planted - found}** | {_pct(found / planted if planted else None)} | "
        f"{_pct((total - false_positives) / total if total else None)} | |",
        "",
        f"Hallazgos que usan filas en cuarentena: {leaked} (tiene que ser 0).",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    check = "--check" in argv
    scores, leaked, total = evaluate_lake()
    text = render(scores, leaked, total, date.today())
    print(text)
    if not check:
        write_section("auditoria", text)
        print(f"Resultados: {RESULTS.as_posix()}")
    failing = [s.codigo for s in scores if not s.passes]
    if failing or leaked:
        print(f"No llega al umbral: {', '.join(failing) or 'filas en cuarentena'}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
