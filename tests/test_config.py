"""Config files: they load, cite their sources, and fail clearly when something is missing."""

import json
import shutil
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml

from lake.config import CONFIG_DIR, ConfigError, Settings, load_settings

SIBLING_MERMAS = CONFIG_DIR.parents[1] / "granos-copilot" / "config" / "mermas_humedad.yaml"


def _copy_config(tmp_path: Path) -> Path:
    target = tmp_path / "config"
    shutil.copytree(CONFIG_DIR, target)
    return target


def _edit(path: Path, edit: Callable[[dict[str, Any]], object]) -> None:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    edit(data)
    # JSON is valid YAML; dates go back as ISO strings, which the models parse.
    path.write_text(json.dumps(data, default=str, ensure_ascii=False), encoding="utf-8")


def test_repository_config_loads(settings: Settings) -> None:
    """Protects the committed config; rejects a file that no longer validates."""
    assert set(settings.mermas.grains) == {"soja", "maiz", "trigo"}
    assert settings.precios.ilustrativo is True
    assert settings.audit.pruebas.aud_03.tolerancia_kg > 0


def test_mermas_is_an_unchanged_copy() -> None:
    """Protects the transcribed standard; rejects any edit to values, source or page."""
    if not SIBLING_MERMAS.exists():
        pytest.skip("granos-copilot is not next to this repo (for example, in CI)")
    copied = CONFIG_DIR / "reference" / "mermas_humedad.yaml"
    assert copied.read_bytes() == SIBLING_MERMAS.read_bytes()


def test_shrink_lookup_follows_the_table(settings: Settings) -> None:
    """Protects the shrink lookup; rejects shrink below tolerance or a missing handling shrink."""
    soja = settings.mermas.grains["soja"]
    assert soja.total_shrink_pct(13.5) == 0.0  # at the receipt tolerance
    assert soja.total_shrink_pct(14.0) == 1.40  # 1.15 drying (table) + 0.25 handling
    assert soja.total_shrink_pct(30.0) is None  # beyond the table: left to agreement


def test_missing_source_fails_with_clear_message(tmp_path: Path) -> None:
    """Protects 'every domain value has a source'; rejects a table without its source."""
    config = _copy_config(tmp_path)
    _edit(config / "reference" / "mermas_humedad.yaml", lambda d: d["grains"]["soja"].pop("source"))
    with pytest.raises(ConfigError, match=r"mermas_humedad\.yaml.*\n.*grains\.soja\.source"):
        load_settings(config)


def test_missing_tolerance_fails_with_clear_message(tmp_path: Path) -> None:
    """Protects audit thresholds living in config; rejects a test without its tolerance."""
    config = _copy_config(tmp_path)
    _edit(config / "audit.yaml", lambda d: d["pruebas"]["AUD-03"].pop("tolerancia_kg"))
    with pytest.raises(ConfigError, match=r"pruebas\.AUD-03\.tolerancia_kg"):
        load_settings(config)


def test_prices_must_be_marked_illustrative(tmp_path: Path) -> None:
    """Protects the 'ilustrativo' label; rejects price references presented as real."""
    config = _copy_config(tmp_path)
    _edit(config / "reference" / "rangos_precios.yaml", lambda d: d.update(ilustrativo=False))
    with pytest.raises(ConfigError, match="ilustrativo"):
        load_settings(config)


def test_missing_file_fails_with_clear_message(tmp_path: Path) -> None:
    """Protects startup; rejects a missing config file surfacing as a bare traceback."""
    config = _copy_config(tmp_path)
    (config / "reference" / "granos.yaml").unlink()
    with pytest.raises(ConfigError, match=r"falta el archivo de configuración: .*granos\.yaml"):
        load_settings(config)


def test_price_reference_covers_the_scenario(settings: Settings) -> None:
    """Protects AUD-04 inputs; rejects a liquidation day of the scenario without a reference."""
    for grain in ("soja", "maiz"):
        for day in (date(2026, 4, 1), date(2026, 4, 5), date(2026, 5, 31)):
            assert settings.precios.reference(grain, "ARS", day) is not None
    assert settings.precios.reference("sorgo", "ARS", date(2026, 4, 1)) is None


def test_grain_synonyms(settings: Settings) -> None:
    """Protects synonym matching; rejects accent or case sensitivity and durum wheat as trigo."""
    assert settings.granos.resolve("  Maíz tardío ") == "maiz"
    assert settings.granos.resolve("SOJA 1RA") == "soja"
    assert settings.granos.resolve("Trigo candeal") is None
    assert settings.granos.resolve("Colza") is None
