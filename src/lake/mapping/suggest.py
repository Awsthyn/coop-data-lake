"""`lake map-suggest`: ask the model for a contract proposal from bronze samples."""

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import cast

from lake.config import ConfigError, load_settings
from lake.contracts import CanonicalEntity
from lake.llm import LLMProvider
from lake.mapping.prompt import build_prompt
from lake.mapping.proposal import (
    ContractProposal,
    ProposalFile,
    ProposalPaths,
    build_proposal,
    write_proposal,
)
from lake.mapping.sources import SAMPLE_ROWS, SourceTable, source_tables
from lake.paths import LakePaths
from lake.quality.schema import CanonicalSchema, References


class MappingError(RuntimeError):
    """The assistant cannot run (no batches in bronze, no proposal, ...)."""


@dataclass
class SuggestResult:
    path: Path
    proposal: ProposalFile
    tables: list[SourceTable]
    caracteres_enviados: int


def cooperative_name(cooperativa: str) -> str:
    """The display name of a demo cooperative, or its code for one that is not in the scenario."""
    try:
        coops = cast("dict[str, object]", load_settings().generator.cooperativas)
    except ConfigError:
        return cooperativa
    params = coops.get(cooperativa)
    return str(getattr(params, "nombre", cooperativa))


def suggest(
    cooperativa: str,
    paths: LakePaths,
    provider: LLMProvider,
    schemas: dict[CanonicalEntity, CanonicalSchema],
    refs: References,
    where: ProposalPaths,
    today: date,
    nombre: str | None = None,
) -> SuggestResult:
    """Propose a contract for `cooperativa` and write it to the proposals folder only."""
    tables = source_tables(paths, cooperativa)
    if not tables:
        raise MappingError(
            f"no hay lotes de {cooperativa} en bronze: corré `lake ingest {cooperativa} <carpeta>`"
        )
    system, prompt = build_prompt(cooperativa, tables, schemas, refs)
    answer = provider.generate_structured(prompt, ContractProposal, system=system)
    proposal = build_proposal(
        cooperativa,
        nombre or cooperative_name(cooperativa),
        answer,
        tables,
        schemas,
        generado_por=f"{provider.name}/{provider.model}",
        generado_el=today,
        filas_muestra=SAMPLE_ROWS,
    )
    path = write_proposal(proposal, where)
    return SuggestResult(path, proposal, tables, len(system) + len(prompt))
