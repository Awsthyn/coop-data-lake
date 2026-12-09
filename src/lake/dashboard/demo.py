"""Build the demo lake from data/landing: ingest every shipment, `lake build`, `lake audit`.

The dashboard calls `ensure_lake` on start. On a fresh clone (or Streamlit Community Cloud)
only data/landing exists: the shipments of config/demo.yaml are ingested with their reception
dates, then silver, quality and gold are built. Locally, batches already in the catalog are
kept (ingesting them again would only log them as omitted duplicates).
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Literal

from pydantic import Field

from lake.audit import FINDINGS_FILE, run_audit
from lake.config import CONFIG_DIR, NonEmpty, StrictModel, load_yaml
from lake.ingest import catalog, ingest_folder
from lake.paths import LakePaths
from lake.pipeline import build

REPO_DIR = CONFIG_DIR.parent
SQL_DIR = REPO_DIR / "sql"
DEMO_FILE = Path("demo.yaml")
RECEIVED_AT = time(12)  # same hour `lake ingest --recibido-el` uses


class Shipment(StrictModel):
    cooperativa: NonEmpty
    carpeta: NonEmpty
    recibido_el: date


class DemoConfig(StrictModel):
    schema_version: Literal[1]
    fuente: NonEmpty
    envios: list[Shipment] = Field(min_length=1)


def load_demo(config_dir: Path = CONFIG_DIR) -> DemoConfig:
    return load_yaml(config_dir / DEMO_FILE, DemoConfig)


@dataclass
class DemoBuild:
    ingestados: int  # shipments ingested now (0 if the catalog already had batches)
    hallazgos: int


def _has_batches(paths: LakePaths) -> bool:
    if not paths.catalog.exists():
        return False
    con = catalog.connect(paths)
    try:
        return bool(catalog.rows(con, "SELECT 1 FROM batches LIMIT 1"))
    finally:
        con.close()


def build_demo_lake(paths: LakePaths, config_dir: Path = CONFIG_DIR) -> DemoBuild:
    """Ingest the demo shipments if the catalog is empty, then build silver and gold."""
    ingested = 0
    if not _has_batches(paths):
        for shipment in load_demo(config_dir).envios:
            folder = paths.landing / shipment.cooperativa / shipment.carpeta
            when = datetime.combine(shipment.recibido_el, RECEIVED_AT, UTC)
            ingest_folder(shipment.cooperativa, folder, paths, received=when)
            ingested += 1
    build(paths)
    run = run_audit(paths, sql_dir=SQL_DIR)
    return DemoBuild(ingested, len(run.findings))


def lake_ready(paths: LakePaths) -> bool:
    """Whether gold and its findings exist (the dashboard builds the lake otherwise)."""
    return (paths.gold / FINDINGS_FILE).exists()
