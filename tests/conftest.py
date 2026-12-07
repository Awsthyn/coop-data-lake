"""Shared fixtures: one generation and one simulation per test session (both take seconds)."""

from pathlib import Path

import pytest

from lake.config import Settings, default_settings
from lake.generator import generate
from lake.generator.model import AnswerRow, Coop
from lake.generator.simulate import simulate

SEED = 42


@pytest.fixture(scope="session")
def settings() -> Settings:
    return default_settings()


@pytest.fixture(scope="session")
def generated(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, list[AnswerRow]]:
    data_dir = tmp_path_factory.mktemp("gen1")
    return data_dir, generate(SEED, data_dir).answers


@pytest.fixture(scope="session")
def coops(settings: Settings) -> list[Coop]:
    return simulate(SEED, settings)
