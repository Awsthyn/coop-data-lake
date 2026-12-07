"""Mapping assistant (ADR-004, ADR-009): the AI proposes an ingestion contract, a person approves.

- `lake map-suggest`: column names and a 20-row sample of each source table in bronze go to
  the model; its answer is validated by the engine's contract model and written to
  config/mappings/proposed/ (never to config/mappings/).
- `lake map-dry-run`: the proposal is applied to bronze in memory, with no silver written.
- `lake map-approve`: refused while a required column has no source; otherwise the contract is
  moved to config/mappings/ with who approved it, when and its version, and the hand changes
  are logged in docs/mappings-log.md.
"""

from lake.mapping.proposal import (
    ContractProposal,
    ProposalFile,
    ProposalPaths,
    ProposalRejectedError,
    load_proposal,
)
from lake.mapping.review import (
    ApprovalError,
    ApproveResult,
    DryRunReport,
    approve,
    dry_run,
)
from lake.mapping.sources import SAMPLE_ROWS, SourceTable, source_tables
from lake.mapping.suggest import MappingError, SuggestResult, suggest

__all__ = [
    "SAMPLE_ROWS",
    "ApprovalError",
    "ApproveResult",
    "ContractProposal",
    "DryRunReport",
    "MappingError",
    "ProposalFile",
    "ProposalPaths",
    "ProposalRejectedError",
    "SourceTable",
    "SuggestResult",
    "approve",
    "dry_run",
    "load_proposal",
    "source_tables",
    "suggest",
]
