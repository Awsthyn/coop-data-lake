"""Fictitious data generator: four cooperatives, two monthly batches, planted errors."""

import csv
import io
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from lake.config import Settings, default_settings
from lake.generator.model import AnswerRow, Coop
from lake.generator.simulate import simulate
from lake.generator.writers import coop_a, coop_b, coop_c, coop_d
from lake.generator.writers.common import WriteResult, write_text

WRITERS: dict[str, Callable[[Coop, Path], WriteResult]] = {
    "COOP-A": coop_a.write,
    "COOP-B": coop_b.write,
    "COOP-C": coop_c.write,
    "COOP-D": coop_d.write,
}
ANSWER_KEY_COLUMNS = (
    "id", "cooperativa", "periodo", "archivo", "hoja", "fila_origen", "entidad", "tipo", "codigo",
    "detalle",
)  # fmt: skip


class LandingNotEmptyError(RuntimeError):
    """data/landing already has files and --force was not given."""


def write_answer_key(path: Path, answers: list[AnswerRow]) -> None:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(ANSWER_KEY_COLUMNS)
    for number, a in enumerate(answers, start=1):
        writer.writerow(
            [f"E{number:03d}", a.cooperativa, a.periodo, a.archivo, a.hoja, a.fila_origen,
             a.entidad, a.tipo, a.codigo, a.detalle]
        )  # fmt: skip
    write_text(path, buffer.getvalue(), "utf-8")


def read_answer_key(path: Path) -> list[AnswerRow]:
    """The planted errors of data/answer_key.csv. Only tests and evals read it."""
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    answers: list[AnswerRow] = []
    for row in rows:
        tipo = row["tipo"]
        if tipo not in ("calidad", "auditoria"):
            raise ValueError(f"{path.as_posix()}: tipo desconocido {tipo!r}")
        answers.append(
            AnswerRow(
                row["cooperativa"],
                row["periodo"],
                row["archivo"],
                row["hoja"],
                int(row["fila_origen"]),
                row["entidad"],
                tipo,
                row["codigo"],
                row["detalle"],
            )
        )
    return answers


@dataclass(frozen=True)
class GenerateResult:
    files: list[Path]  # relative to data_dir
    answers: list[AnswerRow]
    unchanged: bool  # data_dir already had exactly these files


def _write_all(seed: int, data_dir: Path, settings: Settings) -> GenerateResult:
    landing = data_dir / "landing"
    files: list[Path] = []
    answers: list[AnswerRow] = []
    for coop in simulate(seed, settings):
        result = WRITERS[coop.code](coop, landing)
        files.extend(result.files)
        answers.extend(result.answers)
    answers.sort(key=lambda a: (a.cooperativa, a.periodo, a.archivo, a.hoja, a.fila_origen))
    key_path = data_dir / "answer_key.csv"
    write_answer_key(key_path, answers)
    relative = [p.relative_to(data_dir) for p in [*files, key_path]]
    return GenerateResult(relative, answers, unchanged=False)


def _snapshot(data_dir: Path) -> dict[str, bytes]:
    paths = [*(data_dir / "landing").rglob("*"), data_dir / "answer_key.csv"]
    return {p.relative_to(data_dir).as_posix(): p.read_bytes() for p in paths if p.is_file()}


def generate(
    seed: int, data_dir: Path, settings: Settings | None = None, force: bool = False
) -> GenerateResult:
    """Write data/landing/<COOP>/<AAAA-MM>/ and data/answer_key.csv. Same seed, same bytes.

    If landing already has files, the data is generated aside first: identical output leaves
    everything untouched; different output needs `force` to replace landing.
    """
    settings = settings or default_settings()
    landing = data_dir / "landing"
    if landing.exists() and any(p.is_file() for p in landing.rglob("*")):
        with tempfile.TemporaryDirectory() as tmp:
            fresh = _write_all(seed, Path(tmp), settings)
            if _snapshot(Path(tmp)) == _snapshot(data_dir):
                return GenerateResult(fresh.files, fresh.answers, unchanged=True)
        if not force:
            raise LandingNotEmptyError(
                f"{landing.as_posix()} ya tiene archivos distintos de los que genera "
                f"la semilla {seed}"
            )
        shutil.rmtree(landing)
    return _write_all(seed, data_dir, settings)
