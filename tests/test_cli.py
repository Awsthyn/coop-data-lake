"""The `lake` CLI: its subcommands exist and the unfinished ones say so."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from lake.cli import app

runner = CliRunner()
COMMANDS = [
    "generate",
    "ingest",
    "build",
    "check",
    "audit",
    "audit-report",
    "map-suggest",
    "map-approve",
]
# D4: mapping; D5: audit
IMPLEMENTED = {
    "generate",
    "ingest",
    "build",
    "check",
    "audit",
    "audit-report",
    "map-suggest",
    "map-approve",
}


def test_help_lists_every_subcommand() -> None:
    """Protects the CLI surface; rejects a missing or renamed subcommand."""
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in COMMANDS:
        assert command in result.output


@pytest.mark.parametrize("command", [c for c in COMMANDS if c not in IMPLEMENTED])
def test_unfinished_commands_fail_loudly(command: str) -> None:
    """Protects against silent no-ops; rejects a placeholder that exits 0."""
    result = runner.invoke(app, [command])
    assert result.exit_code == 1
    assert "Todavía no implementado" in result.output


def test_generate_refuses_existing_landing(tmp_path: Path) -> None:
    """Protects committed data; rejects overwriting data/landing without --force."""
    (tmp_path / "landing").mkdir()
    (tmp_path / "landing" / "x.csv").write_text("x", encoding="utf-8")
    result = runner.invoke(app, ["generate", "--data-dir", str(tmp_path)])
    assert result.exit_code == 1
    assert "--force" in result.output
