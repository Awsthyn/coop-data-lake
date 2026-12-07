"""Where each layer of the lake lives under a data directory."""

from dataclasses import dataclass
from pathlib import Path

DEFAULT_DATA_DIR = Path("data")


@dataclass(frozen=True)
class LakePaths:
    data_dir: Path

    @property
    def landing(self) -> Path:
        return self.data_dir / "landing"

    @property
    def bronze(self) -> Path:
        return self.data_dir / "bronze"

    @property
    def silver(self) -> Path:
        return self.data_dir / "silver"

    @property
    def quarantine(self) -> Path:
        return self.silver / "quarantine"

    @property
    def gold(self) -> Path:
        return self.data_dir / "gold"

    @property
    def catalog(self) -> Path:
        return self.data_dir / "lake.duckdb"

    def source_name(self, path: Path) -> str:
        """Path as recorded in lineage: relative to landing when inside it, else absolute."""
        resolved = path.resolve()
        try:
            return resolved.relative_to(self.landing.resolve()).as_posix()
        except ValueError:
            return resolved.as_posix()
