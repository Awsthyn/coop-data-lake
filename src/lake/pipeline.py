"""`lake build`: bronze -> silver -> quality, end to end, from the batches already ingested."""

from dataclasses import dataclass
from pathlib import Path

from lake.config import CONFIG_DIR, QualityConfig, load_quality
from lake.contracts import CONTRACTS_DIR
from lake.ingest import catalog
from lake.paths import LakePaths
from lake.quality.schema import CANONICAL_DIR, default_references, load_schemas
from lake.quality.scores import CoopScore, score_batches, summarize, write_scores
from lake.transform import BuildReport, build_silver


@dataclass
class BuildOutcome:
    report: BuildReport
    scores: list[dict[str, object]]
    coops: list[CoopScore]
    quality: QualityConfig


def build(
    paths: LakePaths,
    contracts_dir: Path = CONTRACTS_DIR,
    canonical_dir: Path = CANONICAL_DIR,
    config_dir: Path = CONFIG_DIR,
) -> BuildOutcome:
    """Rebuild silver, quarantine and gold/quality_scores; refresh the catalog views."""
    schemas = load_schemas(canonical_dir)
    quality = load_quality(config_dir)
    report = build_silver(paths, schemas, default_references(), contracts_dir)
    scores = score_batches(report.results, schemas, quality)
    write_scores(paths, scores)
    con = catalog.connect(paths)
    try:
        catalog.refresh_layer_views(con, paths)
    finally:
        con.close()
    return BuildOutcome(report, scores, summarize(scores, quality), quality)
