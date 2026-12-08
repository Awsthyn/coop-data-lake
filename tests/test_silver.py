"""bronze -> silver -> quality: contracts, common format, quarantine, lineage and scores."""

import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import duckdb
import pytest
from openpyxl import load_workbook
from typer.testing import CliRunner

from lake import arrow
from lake.cli import app
from lake.config import ConfigError, load_quality
from lake.contracts import CANONICAL_ENTITIES, CONTRACTS_DIR, ParseNumber, Unit, load_contract
from lake.generator.model import AnswerRow
from lake.ingest import ingest_folder
from lake.paths import LakePaths
from lake.pipeline import BuildOutcome, build
from lake.quality.report import write_quality_report
from lake.quality.schema import (
    Column,
    InvalidValueError,
    default_references,
    load_schemas,
    parse_typed,
)
from lake.quality.scores import timeliness
from lake.transform import check_contract
from lake.transform.ops import apply, parse_date, parse_number

CONTRACTED = ("COOP-A", "COOP-B", "COOP-C", "COOP-D")  # COOP-D: approved with map-approve
# Reception dates of the demo (supuesto del escenario): COOP-B sends late, and re-sends April
# corrected together with May.
RECEIVED = {
    "COOP-A": ("2026-05-07", "2026-06-08"),
    "COOP-B": ("2026-05-14", "2026-06-12"),
    "COOP-C": ("2026-05-04", "2026-06-03"),
    "COOP-D": ("2026-05-11", "2026-06-10"),
}
PERIODS = ("2026-04", "2026-05")
JARGON = ("cuarentena", "silver", "bronze", "parquet", "lote", "contrato", "batch", "_source")


def _ingest(paths: LakePaths, coops: tuple[str, ...], use_contract: bool = True) -> None:
    for coop in coops:
        for period, day in zip(PERIODS, RECEIVED[coop], strict=True):
            when = datetime.combine(date.fromisoformat(day), datetime.min.time(), UTC)
            folder = paths.landing / coop / period
            ingest_folder(coop, folder, paths, use_contract=use_contract, received=when)


def _lake(source: Path, target: Path, coops: tuple[str, ...]) -> LakePaths:
    paths = LakePaths(target)
    shutil.copytree(source / "landing", paths.landing)
    _ingest(paths, coops)
    return paths


@pytest.fixture(scope="session")
def built(
    generated: tuple[Path, list[AnswerRow]], tmp_path_factory: pytest.TempPathFactory
) -> tuple[LakePaths, BuildOutcome]:
    """The generated landing, ingested (four coops, two months, demo dates) and built."""
    source, _ = generated
    paths = _lake(
        source, tmp_path_factory.mktemp("silver"), ("COOP-A", "COOP-B", "COOP-C", "COOP-D")
    )
    return paths, build(paths)


def _records(path: Path) -> list[dict[str, object]]:
    return arrow.to_records(arrow.read_parquet(path))


def _silver(paths: LakePaths) -> list[dict[str, object]]:
    return [r for e in CANONICAL_ENTITIES for r in _records(paths.silver / f"{e}.parquet")]


def _quarantine(paths: LakePaths) -> list[dict[str, object]]:
    return [r for e in CANONICAL_ENTITIES for r in _records(paths.quarantine / f"{e}.parquet")]


def _place(row: dict[str, object]) -> tuple[str, str, int]:
    return (str(row["_source_file"]), str(row["_source_sheet"] or ""), int(str(row["_source_row"])))


def _answer_place(answer: AnswerRow) -> tuple[str, str, int]:
    return (answer.archivo, answer.hoja, answer.fila_origen)


# --- the answer key ------------------------------------------------------------------------


def test_every_planted_quality_error_is_quarantined_with_its_reason(
    built: tuple[LakePaths, BuildOutcome],
    generated: tuple[Path, list[AnswerRow]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Protects quality detection (target 100 %); rejects a planted error missed or misfiled."""
    paths, _ = built
    _, answers = generated
    quality = [a for a in answers if a.tipo == "calidad"]
    expected = [a for a in quality if a.cooperativa in CONTRACTED]
    assert len(expected) == len(quality)  # every cooperative has an approved contract
    reasons = {_place(r): str(r["motivo_codigo"]) for r in _quarantine(paths)}
    detected = [a for a in expected if reasons.get(_answer_place(a)) == a.codigo]
    rate = len(detected) / len(expected)
    with capsys.disabled():
        print(
            f"\nErrores de calidad detectados con el motivo esperado (COOP-A, B, C y D): "
            f"{len(detected)}/{len(expected)} = {100 * rate:.1f} %"
        )
    missed = [a for a in expected if a not in detected]
    assert rate == 1.0, missed


def test_no_clean_row_goes_to_quarantine(
    built: tuple[LakePaths, BuildOutcome], generated: tuple[Path, list[AnswerRow]]
) -> None:
    """Protects clean data; rejects any quarantined row that is not a planted quality error."""
    paths, _ = built
    _, answers = generated
    planted = {_answer_place(a) for a in answers if a.tipo == "calidad"}
    unexpected = [r for r in _quarantine(paths) if _place(r) not in planted]
    assert unexpected == []


def test_rows_with_audit_errors_reach_silver(
    built: tuple[LakePaths, BuildOutcome], generated: tuple[Path, list[AnswerRow]]
) -> None:
    """Protects quality != finding; rejects quarantining a well-formed row an audit must see."""
    paths, _ = built
    _, answers = generated
    in_silver = {_place(r) for r in _silver(paths)}
    audit = [a for a in answers if a.tipo == "auditoria" and a.cooperativa in CONTRACTED]
    assert audit
    assert [a for a in audit if _answer_place(a) not in in_silver] == []


# --- lineage and versions ------------------------------------------------------------------


def test_lineage_survives_every_transformation(built: tuple[LakePaths, BuildOutcome]) -> None:
    """Protects the lineage rule; rejects a silver row that does not point to its bronze row."""
    paths, _ = built
    con = duckdb.connect(str(paths.catalog), read_only=True)
    try:
        parquets = dict(con.execute("SELECT batch_id, parquet FROM batches").fetchall())
    finally:
        con.close()
    bronze_rows: dict[str, set[int]] = {}
    for row in [*_silver(paths), *_quarantine(paths)]:
        batch = str(row["_batch_id"])
        assert row["_source_file"] and row["_source_row"] is not None
        if batch not in bronze_rows:
            table = arrow.read_parquet(paths.data_dir / str(parquets[batch]))
            bronze_rows[batch] = {int(str(r["_source_row"])) for r in arrow.to_records(table)}
        assert int(str(row["_source_row"])) in bronze_rows[batch], row


def test_every_bronze_row_is_accounted_for(built: tuple[LakePaths, BuildOutcome]) -> None:
    """Protects 'never discard silently'; rejects rows that vanish between bronze and silver."""
    _, outcome = built
    for r in outcome.report.results:
        assert len(r.valid) + len(r.quarantine) == r.filas_evaluadas, r.batch
        if r.batch.batch_id.startswith("COOP-C") and r.batch.entidad == "ventas_insumos":
            continue  # one row per invoice item: more rows than records, checked above
        assert r.filas_previas + r.filas_ignoradas + r.filas_evaluadas == r.filas_bronze, r.batch


def test_only_current_batches_reach_silver(built: tuple[LakePaths, BuildOutcome]) -> None:
    """Protects 'silver uses the latest version'; rejects rows from a replaced file."""
    paths, _ = built
    files = {str(r["_source_file"]) for r in _silver(paths)}
    assert "COOP-B/2026-04/Planilla Abril 2026.xlsx" not in files
    assert "COOP-B/2026-05/Planilla Abril 2026 - CORREGIDA.xlsx" in files


def test_coop_without_contract_stays_in_bronze(
    generated: tuple[Path, list[AnswerRow]], tmp_path: Path
) -> None:
    """Protects ADR-004; rejects COOP-D data in silver without an approved contract."""
    source, _ = generated
    paths = LakePaths(tmp_path / "data")
    shutil.copytree(source / "landing" / "COOP-D", paths.landing / "COOP-D")
    _ingest(paths, ("COOP-D",), use_contract=False)
    contracts = tmp_path / "mappings"  # the repository's contracts, before COOP-D's approval
    contracts.mkdir()
    for path in CONTRACTS_DIR.glob("*.yaml"):
        if path.stem != "COOP-D":
            shutil.copy(path, contracts / path.name)
    outcome = build(paths, contracts_dir=contracts)
    assert outcome.report.sin_contrato == {"COOP-D": 12}
    assert "COOP-D" not in {r["cooperativa_id"] for r in _silver(paths)}


def test_ventas_items_are_one_row_each(built: tuple[LakePaths, BuildOutcome]) -> None:
    """Protects JSON flattening; rejects losing the 2nd and 3rd product of a COOP-C invoice."""
    paths, _ = built
    rows = _records(paths.silver / "ventas_insumos.parquet")
    coop_c = [r for r in rows if r["cooperativa_id"] == "COOP-C"]
    assert max(int(str(r["item"])) for r in coop_c) > 1
    assert all(r["item"] is None for r in rows if r["cooperativa_id"] != "COOP-C")


def test_build_is_idempotent(built: tuple[LakePaths, BuildOutcome]) -> None:
    """Protects re-running the build; rejects rows that double on a second run."""
    paths, first = built
    second = build(paths)
    assert sum(len(r.valid) for r in second.report.results) == sum(
        len(r.valid) for r in first.report.results
    )
    assert len(_quarantine(paths)) == 21  # 16 planted in COOP-A/B/C, 5 in COOP-D


def test_catalog_views(built: tuple[LakePaths, BuildOutcome]) -> None:
    """Protects the queryable catalog; rejects missing silver, quarantine or score views."""
    paths, _ = built
    con = duckdb.connect(str(paths.catalog), read_only=True)
    try:
        (count,) = con.execute("SELECT count(*) FROM silver_recepciones").fetchone() or (0,)
        (quarantined,) = con.execute("SELECT count(*) FROM cuarentena_recepciones").fetchone() or (
            0,
        )
        (scores,) = con.execute("SELECT count(*) FROM quality_scores").fetchone() or (0,)
    finally:
        con.close()
    # 14 planted reception errors in COOP-A/B/C plus 5 in COOP-D; one score per current batch
    assert int(str(count)) > 8000 and int(str(quarantined)) == 19 and int(str(scores)) == 47


# --- a format change -----------------------------------------------------------------------


def test_format_change_breaks_only_that_coop(
    built: tuple[LakePaths, BuildOutcome],
    generated: tuple[Path, list[AnswerRow]],
    tmp_path: Path,
) -> None:
    """Protects isolation; rejects a renamed column stopping other coops or passing silently."""
    source, _ = generated
    paths = LakePaths(tmp_path / "data")
    shutil.copytree(source / "landing", paths.landing)
    recep = paths.landing / "COOP-A" / "2026-04" / "RECEP_202604.csv"
    recep.write_bytes(recep.read_bytes().replace(b"KGS_BRUT", b"KG_BRUTO", 1))
    _ingest(paths, ("COOP-A", "COOP-C"))
    outcome = build(paths)

    broken = [r for r in outcome.report.results if r.error]
    assert [r.batch.archivo for r in broken] == ["COOP-A/2026-04/RECEP_202604.csv"]
    assert "'KGS_BRUT'" in str(broken[0].error)
    con = duckdb.connect(str(paths.catalog), read_only=True)
    try:
        state = con.execute(
            "SELECT estado, error FROM batches WHERE archivo = 'COOP-A/2026-04/RECEP_202604.csv'"
        ).fetchall()
    finally:
        con.close()
    assert state[0][0] == "con_errores" and "KGS_BRUT" in str(state[0][1])

    baseline, _ = built

    def coop_c(p: LakePaths) -> int:
        return sum(1 for r in _silver(p) if r["cooperativa_id"] == "COOP-C")

    assert coop_c(paths) == coop_c(baseline)
    may = [r for r in _silver(paths) if r["_source_file"] == "COOP-A/2026-05/RECEP_202605.csv"]
    assert may  # the other COOP-A files still load

    result = CliRunner().invoke(app, ["check", "--data-dir", str(paths.data_dir)])
    assert result.exit_code == 1
    assert "COOP-A" in result.output


# --- contracts -----------------------------------------------------------------------------


def _contract_yaml(tmp_path: Path, transform: str, extra: str = "") -> Path:
    (tmp_path / "COOP-X.yaml").write_text(
        "schema_version: 1\ncooperativa: COOP-X\nnombre: X Demo\nestado: aprobado\n"
        f"aprobado_por: alguien\naprobado_el: 2026-12-07\n{extra}"
        "archivos: [{patron: '^a\\.csv$', entidad: stock_declarado}]\n"
        "entidades:\n  stock_declarado:\n    columnas:\n"
        f"      planta: {{desde: P, transformaciones: [{transform}]}}\n"
        "      grano: {desde: G}\n      fecha_cierre: {desde: F}\n      kg: {desde: K}\n",
        encoding="utf-8",
    )
    return tmp_path


def test_transformation_outside_the_closed_list_is_rejected(tmp_path: Path) -> None:
    """Protects the closed list of transformations; rejects a contract with an unknown op."""
    folder = _contract_yaml(tmp_path, "{op: eval_python}", "version: 1\n")
    with pytest.raises(ConfigError, match="eval_python"):
        load_contract("COOP-X", folder)


def test_approved_contract_needs_its_metadata(tmp_path: Path) -> None:
    """Protects ADR-004 metadata; rejects an approved contract without a version."""
    folder = _contract_yaml(tmp_path, "{op: strip}")
    with pytest.raises(ConfigError, match="version"):
        load_contract("COOP-X", folder)


def test_valid_contract_with_every_column_loads(tmp_path: Path) -> None:
    """Protects the contract format itself; rejects a valid contract being refused."""
    contract = load_contract("COOP-X", _contract_yaml(tmp_path, "{op: strip}", "version: 2\n"))
    assert contract is not None and contract.version == 2
    check_contract(contract, load_schemas())


def test_contract_must_map_required_columns(tmp_path: Path) -> None:
    """Protects the common format; rejects a contract that leaves a required column unmapped."""
    contract = load_contract("COOP-X", _contract_yaml(tmp_path, "{op: strip}", "version: 1\n"))
    assert contract is not None
    stock = contract.entidades["stock_declarado"]
    reduced = stock.model_copy(update={"columnas": {"planta": stock.columnas["planta"]}})
    broken = contract.model_copy(update={"entidades": {"stock_declarado": reduced}})
    with pytest.raises(ConfigError, match="faltan columnas obligatorias"):
        check_contract(broken, load_schemas())


def test_repository_contracts_match_the_common_format() -> None:
    """Protects the hand-written contracts; rejects one that maps a column that does not exist."""
    schemas = load_schemas()
    for coop in CONTRACTED:
        contract = load_contract(coop)
        assert contract is not None and contract.version is not None
        check_contract(contract, schemas)
        assert contract.aprobado_por and contract.aprobado_el is not None


# --- transformations and types -------------------------------------------------------------


def test_parse_number_with_each_separator_style() -> None:
    """Protects number reading; rejects '28.540' read as 28.54 or '1.234,5' as 1.2345."""
    assert parse_number("28.540", ".", ",") == "28540"
    assert parse_number("412.800,00", ".", ",") == "412800"
    assert parse_number("13,4", ".", ",") == "13.4"
    assert parse_number("17.4", None, ".") == "17.4"
    with pytest.raises(InvalidValueError, match="numero_invalido"):
        parse_number("12 kg", None, ".")


def test_parse_date_rejects_days_that_do_not_exist() -> None:
    """Protects date reading; rejects 31/04/2026 rolled over to 01/05/2026."""
    assert parse_date("2026-04-03T00:00:00", ["%Y-%m-%dT%H:%M:%S", "%d/%m/%Y"]) == "2026-04-03"
    assert parse_date("03/04/2026", ["%Y-%m-%dT%H:%M:%S", "%d/%m/%Y"]) == "2026-04-03"
    with pytest.raises(InvalidValueError, match="fecha_invalida"):
        parse_date("31/04/2026", ["%d/%m/%Y"])


def test_unit_conversion() -> None:
    """Protects kg <-> t; rejects a conversion factor applied the wrong way."""
    assert apply(Unit(op="unit", de="t", a="kg"), "28.54") == "28540"
    assert apply(Unit(op="unit", de="kg", a="t"), "28540") == "28.54"
    assert apply(ParseNumber(op="parse_number", miles=".", decimal=","), None) is None


def _column(tipo: str) -> Column:
    return Column.model_validate(
        {"nombre": "x", "tipo": tipo, "obligatoria": True, "descripcion": "x"}
    )


def test_cuit_format_is_quality_but_check_digit_is_audit() -> None:
    """Protects the AUD-06 boundary; rejects quarantining a CUIT whose only flaw is its digit."""
    refs = default_references()
    assert parse_typed(_column("cuit"), "20-88270299-6", refs) == "20882702996"
    assert parse_typed(_column("cuit"), "20 88270299 0", refs) == "20882702990"  # wrong digit
    with pytest.raises(InvalidValueError, match="cuit_formato_invalido"):
        parse_typed(_column("cuit"), "2088685016", refs)


def test_ctg_grain_and_campaign_types() -> None:
    """Protects the common types; rejects an 11-digit CTG or an unknown grain getting through."""
    refs = default_references()
    assert parse_typed(_column("ctg"), "101000083830", refs) == "101000083830"
    with pytest.raises(InvalidValueError, match="ctg_formato_invalido"):
        parse_typed(_column("ctg"), "10100008383", refs)
    assert parse_typed(_column("grano"), "Maíz tardío", refs) == "maiz"
    with pytest.raises(InvalidValueError, match="grano_desconocido"):
        parse_typed(_column("grano"), "Colza", refs)
    assert parse_typed(_column("campania"), "25/26", refs) == "2025/26"
    assert parse_typed(_column("campania"), "2025/2026", refs) == "2025/26"


# --- scores, check and report --------------------------------------------------------------


def test_timeliness_score() -> None:
    """Protects the timeliness scale; rejects a late batch scored as on time."""
    config = load_quality()
    plazo = config.oportunidad.plazo_dias
    maximo = config.oportunidad.plazo_maximo_dias
    assert timeliness(plazo, config) == 1.0
    assert timeliness(maximo, config) == 0.0
    assert 0 < timeliness((plazo + maximo) // 2, config) < 1


def test_scores_and_check_threshold(built: tuple[LakePaths, BuildOutcome]) -> None:
    """Protects `lake check`; rejects exit 0 while a cooperative is below the threshold."""
    paths, outcome = built
    by_coop = {c.cooperativa: c for c in outcome.coops}
    assert set(by_coop) == set(CONTRACTED)
    assert by_coop["COOP-A"].aprobada and by_coop["COOP-C"].aprobada
    assert not by_coop["COOP-B"].aprobada  # late, and April re-sent six weeks after close
    assert all(c.dimensiones["consistencia"] == 1.0 for c in outcome.coops)
    result = CliRunner().invoke(
        app, ["check", "--data-dir", str(paths.data_dir)], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 1
    assert "COOP-B" in result.output


def test_check_passes_when_every_coop_is_above_threshold(
    generated: tuple[Path, list[AnswerRow]], tmp_path: Path
) -> None:
    """Protects the passing side of `lake check`; rejects exit 1 for an on-time cooperative."""
    source, _ = generated
    paths = _lake(source, tmp_path / "data", ("COOP-C",))
    build(paths)
    result = CliRunner().invoke(app, ["check", "--data-dir", str(paths.data_dir)])
    assert result.exit_code == 0, result.output


def test_quality_report_speaks_to_the_cooperative(
    built: tuple[LakePaths, BuildOutcome], tmp_path: Path
) -> None:
    """Protects the cooperative's report; rejects jargon or problems without their exact place."""
    paths, _ = built
    report = write_quality_report(
        paths, "COOP-B", load_quality(), tmp_path, "2026-05", date(2026, 12, 7)
    )
    text = report.markdown.read_text(encoding="utf-8")
    assert "En la hoja Padrón, fila 146" in text
    assert "En la hoja Recepciones, fila 656" in text
    assert "En la hoja Recepciones, fila 776" in text
    assert "## Cómo mandarlo la próxima vez" in text
    assert [word for word in JARGON if word in text.lower()] == []
    sheet = load_workbook(report.excel).active
    assert sheet is not None and sheet.max_row == 4  # header + 3 rows to fix

    april = write_quality_report(paths, "COOP-B", load_quality(), tmp_path, "2026-04")
    april_text = april.markdown.read_text(encoding="utf-8")
    assert "la fecha «31/04/2026» no existe" in april_text
    assert "es igual a la fila 73" in april_text
