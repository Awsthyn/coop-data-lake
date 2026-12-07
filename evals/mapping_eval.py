"""Mapping assistant evaluation: AI proposals vs the hand-written contracts of COOP-A, B and C.

Calls the real model (Gemini, needs GEMINI_API_KEY): it is not part of the test suite and does
not run in CI. Run it by hand:

    uv run python -m evals.mapping_eval

It ingests the committed landing files of the three cooperatives into a temporary lake, runs
the same `suggest` as `lake map-suggest` for each one (writing the proposals to
config/mappings/proposed/, which are committed so the public demo works without an API key),
compares each proposal field by field with the hand-written contract (lake.mapping.compare)
and writes evals/RESULTS.md.
"""

import sys
import tempfile
from datetime import date
from pathlib import Path

from lake.config import ConfigError
from lake.contracts import load_contract
from lake.ingest import ingest_folder
from lake.llm import CsvCallLogger, LLMConfigError, LLMError, LLMProvider, build_provider
from lake.mapping import ProposalPaths, ProposalRejectedError, suggest
from lake.mapping.compare import Comparison, Ratio, compare_contracts
from lake.mapping.proposal import PROPOSED_DIR
from lake.mapping.sources import SAMPLE_ROWS
from lake.paths import LakePaths
from lake.quality.schema import default_references, load_schemas

COOPERATIVES = ("COOP-A", "COOP-B", "COOP-C")
LANDING = Path("data/landing")
RESULTS = Path("evals/RESULTS.md")
LLM_CALLS = Path("data/llm_calls.csv")
MAX_DIFFERENCES = 40


def _pct(ratio: Ratio) -> str:
    share = ratio.share
    if share is None:
        return "no aplica"
    return f"{100 * share:.1f} % ({ratio.ok}/{ratio.total})".replace(".", ",", 1)


def _ingest(paths: LakePaths, coop: str) -> None:
    for period in sorted(p for p in (LANDING / coop).iterdir() if p.is_dir()):
        ingest_folder(coop, period, paths)


def evaluate(provider: LLMProvider, today: date) -> tuple[list[Comparison], dict[str, str]]:
    schemas, refs = load_schemas(), default_references()
    comparisons: list[Comparison] = []
    failures: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="mapping-eval-") as tmp:
        paths = LakePaths(Path(tmp))
        for coop in COOPERATIVES:
            hand = load_contract(coop)
            if hand is None:
                raise ConfigError(f"{coop} no tiene contrato aprobado para comparar")
            _ingest(paths, coop)
            try:
                result = suggest(
                    coop, paths, provider, schemas, refs, ProposalPaths(PROPOSED_DIR), today
                )
            except (LLMError, ProposalRejectedError) as exc:
                failures[coop] = f"{type(exc).__name__}: {exc}"
                continue
            comparisons.append(
                compare_contracts(paths, hand, result.proposal.contract(), schemas, refs)
            )
    return comparisons, failures


def render(comparisons: list[Comparison], failures: dict[str, str], model: str, today: date) -> str:
    lines = [
        "# Evaluación del asistente de mapeo",
        "",
        f"- Fecha: {today.isoformat()}",
        f"- Modelo: {model}",
        f"- Muestra: encabezados y hasta {SAMPLE_ROWS} filas por tabla (datos ficticios).",
        "- Referencia: los contratos escritos a mano de config/mappings/ (COOP-A, B y C).",
        "- Se corre a mano con `uv run python -m evals.mapping_eval` (usa la API real; no corre "
        "en CI).",
        "",
        "Medidas:",
        "",
        "- **Columnas**: columnas comunes con el mismo origen que el contrato a mano (sobre "
        "todas las columnas comunes de las entidades que mapea; sin origen en los dos cuenta "
        "como acierto).",
        "- **Transformaciones**: entre las columnas con el origen correcto, las que dan el mismo "
        "valor tipado que el contrato a mano para cada valor distinto en bronze.",
        "- **Valores categóricos**: en las columnas que el contrato a mano traduce con "
        "`map_values`, los valores distintos en bronze que la propuesta lleva al mismo valor "
        "común.",
        "",
        "| Cooperativa | Columnas | Transformaciones | Valores categóricos |",
        "|---|---|---|---|",
    ]
    for c in comparisons:
        lines.append(
            f"| {c.cooperativa} | {_pct(c.columnas)} | {_pct(c.transformaciones)} | "
            f"{_pct(c.categoricos)} |"
        )
    for coop, message in failures.items():
        lines.append(f"| {coop} | propuesta rechazada | - | - |")
        lines.append("")
        lines.append(f"{coop}: {message}")
    for c in comparisons:
        lines += ["", f"## Diferencias en {c.cooperativa}", ""]
        if not c.diferencias:
            lines.append("Ninguna.")
        lines += [f"- {d}" for d in c.diferencias[:MAX_DIFFERENCES]]
        if len(c.diferencias) > MAX_DIFFERENCES:
            lines.append(f"- … y {len(c.diferencias) - MAX_DIFFERENCES} más")
    return "\n".join(lines) + "\n"


def main() -> int:
    try:
        provider = build_provider(CsvCallLogger(LLM_CALLS))
    except LLMConfigError as exc:
        print(f"No se puede correr la evaluación: {exc}", file=sys.stderr)
        return 1
    today = date.today()
    comparisons, failures = evaluate(provider, today)
    RESULTS.write_text(
        render(comparisons, failures, f"{provider.name}/{provider.model}", today),
        encoding="utf-8",
    )
    print(f"Resultados: {RESULTS.as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
