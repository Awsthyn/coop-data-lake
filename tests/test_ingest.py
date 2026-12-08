"""landing -> bronze: batches, duplicates, replacements, lineage and raw reading."""

import shutil
from pathlib import Path

import duckdb
import pytest
from openpyxl import Workbook
from typer.testing import CliRunner

from lake import arrow
from lake.cli import app
from lake.contracts import CANONICAL_ENTITIES, Contract, load_contract
from lake.generator.model import AnswerRow
from lake.ingest import IngestReport, ingest_folder, status
from lake.ingest.readers import detect_delimiter
from lake.paths import LakePaths

COOPS = ("COOP-A", "COOP-B", "COOP-C", "COOP-D")
PERIODS = ("2026-04", "2026-05")
NO_CONTRACT = "COOP-D"  # ingested as before `lake map-approve COOP-D`


def _query(
    paths: LakePaths, sql: str, params: list[object] | None = None
) -> list[tuple[object, ...]]:
    con = duckdb.connect(str(paths.catalog), read_only=True)
    try:
        return con.execute(sql, params or []).fetchall()
    finally:
        con.close()


def _bronze_rows(paths: LakePaths) -> int:
    total = 0
    for parquet in paths.bronze.rglob("*.parquet"):
        total += arrow.num_rows(arrow.read_parquet(parquet))
    return total


@pytest.fixture(scope="session")
def lake(
    generated: tuple[Path, list[AnswerRow]], tmp_path_factory: pytest.TempPathFactory
) -> LakePaths:
    """The generated landing, copied aside and fully ingested (both months, four coops).

    COOP-D is ingested without its contract, so it plays the cooperative that has none.
    """
    source, _ = generated
    paths = LakePaths(tmp_path_factory.mktemp("lake"))
    shutil.copytree(source / "landing", paths.landing)
    for coop in COOPS:
        for period in PERIODS:
            folder = paths.landing / coop / period
            ingest_folder(coop, folder, paths, use_contract=coop != NO_CONTRACT)
    return paths


def _small_lake(tmp_path: Path) -> LakePaths:
    paths = LakePaths(tmp_path / "data")
    paths.landing.mkdir(parents=True)
    return paths


def test_reingesting_the_same_folder_adds_nothing(lake: LakePaths) -> None:
    """Protects idempotency; rejects new batches or bronze rows from a repeated ingestion."""
    batches = _query(lake, "SELECT count(*) FROM batches")
    rows = _bronze_rows(lake)
    report = ingest_folder("COOP-A", lake.landing / "COOP-A" / "2026-04", lake)
    assert report.nuevos == []
    assert len(report.ya_ingestados) == 6
    assert _query(lake, "SELECT count(*) FROM batches") == batches
    assert _bronze_rows(lake) == rows


def test_identical_resend_is_skipped_and_logged(lake: LakePaths) -> None:
    """Protects duplicate detection by hash; rejects ingesting COOP-A's re-sent member list."""
    logged = _query(lake, "SELECT archivo, duplicado_de FROM duplicados_omitidos")
    assert logged == [("COOP-A/2026-05/ASOC_202604.csv", "COOP-A-00001")]
    resent = _query(lake, "SELECT count(*) FROM batches WHERE archivo LIKE 'COOP-A/2026-05/ASOC%'")
    assert resent == [(0,)]


def test_corrected_file_replaces_and_keeps_the_trail(lake: LakePaths) -> None:
    """Protects versioning; rejects losing the original or not linking the correction to it."""
    pairs = _query(
        lake,
        """
        SELECT old.hoja, old.estado, new.estado, new.archivo, old.parquet
        FROM batches new JOIN batches old ON new.reemplaza_a = old.batch_id
        WHERE new.cooperativa = 'COOP-B' ORDER BY old.hoja
        """,
    )
    assert len(pairs) == 6
    for _, old_state, new_state, new_file, old_parquet in pairs:
        assert old_state == "reemplazado"
        assert new_state == "procesado"
        assert new_file == "COOP-B/2026-05/Planilla Abril 2026 - CORREGIDA.xlsx"
        assert (lake.data_dir / str(old_parquet)).exists()  # the original stays in bronze
    may = _query(
        lake,
        "SELECT count(*) FROM batches WHERE archivo LIKE '%Mayo%' AND reemplaza_a IS NOT NULL",
    )
    assert may == [(0,)]  # May does not replace April


def test_every_answer_key_row_is_in_bronze(
    lake: LakePaths, generated: tuple[Path, list[AnswerRow]]
) -> None:
    """Protects lineage end to end; rejects a planted row whose file and row bronze lost."""
    _, answers = generated
    found: set[tuple[str, str, int]] = set()
    for batch_file, hoja in _query(
        lake, "SELECT parquet, hoja FROM batches WHERE parquet IS NOT NULL"
    ):
        table = arrow.read_parquet(lake.data_dir / str(batch_file))
        for record in arrow.to_records(table):
            found.add(
                (str(record["_source_file"]), str(hoja or ""), int(str(record["_source_row"])))
            )
    for answer in answers:
        assert (answer.archivo, answer.hoja, answer.fila_origen) in found, answer


def test_excel_source_row_counts_title_rows(tmp_path: Path) -> None:
    """Protects _source_row in sheets; rejects numbering that skips titles or blank rows."""
    paths = _small_lake(tmp_path)
    folder = paths.landing / "COOP-X" / "2026-04"
    folder.mkdir(parents=True)
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Recepciones"
    ws["A1"] = "COOPERATIVA DEMO - RECEPCIONES"
    ws["A2"] = "Período: abril 2026"
    ws["A3"] = "Planta Casco"
    ws.append(["Fecha", "C.T.G.", "Kilos"])  # row 4
    ws.append(["01/04/2026", "10100000001", 28000])  # row 5
    ws.append([None, None, None])  # row 6, blank
    ws.append(["02/04/2026", "10100000002", 29000])  # row 7
    wb.save(folder / "planilla.xlsx")
    ingest_folder("COOP-X", folder, paths, use_contract=False)
    (parquet,) = paths.bronze.rglob("*.parquet")
    records = arrow.to_records(arrow.read_parquet(parquet))
    assert [(r["A"], r["_source_row"]) for r in records[:3]] == [
        ("COOPERATIVA DEMO - RECEPCIONES", 1),
        ("Período: abril 2026", 2),
        ("Planta Casco", 3),
    ]
    by_ctg = {r["B"]: r["_source_row"] for r in records if r["B"] is not None}
    assert by_ctg == {"C.T.G.": 4, "10100000001": 5, "10100000002": 7}
    assert 6 not in [r["_source_row"] for r in records]  # the blank row is not stored


def test_csv_source_row_is_the_physical_line(tmp_path: Path) -> None:
    """Protects _source_row in CSV; rejects counting that ignores blank lines."""
    paths = _small_lake(tmp_path)
    folder = paths.landing / "COOP-X" / "2026-04"
    folder.mkdir(parents=True)
    (folder / "datos.csv").write_bytes(b"ctg;kg\r\n101;1\r\n\r\n102;2\r\n")
    ingest_folder("COOP-X", folder, paths, use_contract=False)
    (parquet,) = paths.bronze.rglob("*.parquet")
    records = arrow.to_records(arrow.read_parquet(parquet))
    assert [(r["ctg"], r["_source_row"]) for r in records] == [("101", 2), ("102", 4)]


def test_latin1_accents_survive(tmp_path: Path) -> None:
    """Protects text from legacy exports; rejects mojibake like 'CHAÃ\x91AR' in bronze."""
    paths = _small_lake(tmp_path)
    folder = paths.landing / "COOP-X" / "2026-04"
    folder.mkdir(parents=True)
    text = "COD;LOCALIDAD\r\n1;CHAÑAR LADEADO\r\n2;MARCOS JUÁREZ\r\n"
    (folder / "ASOC.csv").write_bytes(text.encode("latin-1"))
    ingest_folder("COOP-X", folder, paths, use_contract=False)
    (parquet,) = paths.bronze.rglob("*.parquet")
    values = [r["LOCALIDAD"] for r in arrow.to_records(arrow.read_parquet(parquet))]
    assert values == ["CHAÑAR LADEADO", "MARCOS JUÁREZ"]
    assert _query(paths, "SELECT codificacion, separador FROM batches") == [("latin-1", ";")]


def test_everything_is_text_and_json_stays_nested(lake: LakePaths) -> None:
    """Protects 'raw, as received'; rejects typed columns or flattened JSON in bronze."""
    (parquet,) = _query(
        lake,
        "SELECT parquet FROM batches WHERE cooperativa = 'COOP-C' AND entidad = 'recepciones' "
        "AND periodo_declarado = '2026-04'",
    )[0:1]
    record = arrow.to_records(arrow.read_parquet(lake.data_dir / str(parquet[0])))[0]
    pesaje = record["pesaje"]
    assert isinstance(pesaje, dict)
    assert all(isinstance(v, str) for v in pesaje.values())  # pyright: ignore[reportUnknownVariableType]
    assert isinstance(record["id"], str)
    assert record["_source_row"] == 1


def test_declared_periods(lake: LakePaths) -> None:
    """Protects the replacement key; rejects a wrong declared period for any source."""
    found = _query(lake, "SELECT DISTINCT archivo, periodo_declarado FROM batches")
    rows: dict[str, object] = {str(archivo): periodo for archivo, periodo in found}
    assert rows["COOP-A/2026-04/RECEP_202604.csv"] == "2026-04"
    assert rows["COOP-B/2026-05/Planilla Abril 2026 - CORREGIDA.xlsx"] == "2026-04"
    assert rows["COOP-C/2026-05/recepciones.json"] == "2026-05"  # from the JSON envelope
    assert rows["COOP-C/2026-04/catalogo_productos.json"] is None
    assert rows["COOP-D/2026-05/ingresos_cereal_2026-05.csv"] == "2026-05"


def test_coop_without_contract_lands_unclassified(lake: LakePaths) -> None:
    """Protects ADR-004 (no contract, no mapping); rejects guessing COOP-D's entities."""
    entities = _query(lake, "SELECT DISTINCT entidad FROM batches WHERE cooperativa = 'COOP-D'")
    assert entities == [("sin_clasificar",)]


def test_approved_contract_classifies_coop_d(
    generated: tuple[Path, list[AnswerRow]], tmp_path: Path
) -> None:
    """Protects map-approve's effect; rejects COOP-D unclassified despite its approved contract."""
    source, _ = generated
    paths = _small_lake(tmp_path)
    for period in PERIODS:
        folder = paths.landing / "COOP-D" / period
        shutil.copytree(source / "landing" / "COOP-D" / period, folder)
        ingest_folder("COOP-D", folder, paths)
    entities = _query(paths, "SELECT DISTINCT entidad FROM batches ORDER BY 1")
    assert [e for (e,) in entities] == sorted(CANONICAL_ENTITIES)


def test_unreadable_file_is_registered_with_errors(tmp_path: Path) -> None:
    """Protects partial batches; rejects one bad file stopping or hiding the others."""
    paths = _small_lake(tmp_path)
    folder = paths.landing / "COOP-X" / "2026-04"
    folder.mkdir(parents=True)
    (folder / "roto.json").write_text("{ no es json", encoding="utf-8")
    (folder / "bien.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    report = ingest_folder("COOP-X", folder, paths, use_contract=False)
    assert len(report.nuevos) == 1
    assert [a for a, _ in report.errores] == ["COOP-X/2026-04/roto.json"]
    state = _query(paths, "SELECT estado, parquet, error FROM batches WHERE nombre = 'roto.json'")
    assert state[0][0] == "con_errores" and state[0][1] is None and "JSON" in str(state[0][2])


def test_bronze_views(lake: LakePaths) -> None:
    """Protects the bronze views; rejects a missing view or a cooperative left out of it."""
    coops = _query(lake, "SELECT DISTINCT cooperativa FROM bronze_despachos ORDER BY 1")
    assert coops == [("COOP-A",), ("COOP-B",), ("COOP-C",)]
    columns = [r[0] for r in _query(lake, "DESCRIBE bronze_recepciones_coop_a")]
    assert "NRO_CTG" in columns and "_source_row" in columns
    sample = _query(
        lake, "SELECT fila->>'NRO_CTG' FROM bronze_recepciones WHERE cooperativa = 'COOP-A' LIMIT 1"
    )
    assert str(sample[0][0]).startswith("101")


def test_status_summary(lake: LakePaths) -> None:
    """Protects `lake status` numbers; rejects miscounted duplicates or replacements."""
    by_coop = {s.cooperativa: s for s in status(lake)}
    assert by_coop["COOP-A"].duplicados_omitidos == 1
    assert by_coop["COOP-B"].reemplazados == 6
    assert by_coop["COOP-B"].archivos == 3
    assert all(s.ultimo_periodo == "2026-05" for s in by_coop.values())
    assert by_coop["COOP-A"].filas["asociados"] == 150


def test_status_command_prints_the_tables(lake: LakePaths) -> None:
    """Protects the CLI surface for D2; rejects a missing `status` command."""
    result = CliRunner().invoke(
        app, ["status", "--data-dir", str(lake.data_dir)], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0, result.output
    assert "COOP-D" in result.output and "sin_clasificar" in result.output


def test_proposed_contract_is_not_applied(tmp_path: Path) -> None:
    """Protects ADR-004; rejects applying a contract nobody approved."""
    (tmp_path / "COOP-X.yaml").write_text(
        "schema_version: 1\ncooperativa: COOP-X\nnombre: X Demo\nestado: propuesto\n"
        "archivos:\n  - {patron: '^a\\.csv$', entidad: recepciones}\n",
        encoding="utf-8",
    )
    assert load_contract("COOP-X", tmp_path) is None


def test_delimiter_detection_ignores_quoted_commas() -> None:
    """Protects CSV reading; rejects splitting '"Glifosato 66,2 %"' into two columns."""
    assert detect_delimiter('Producto,Cantidad\n"Glifosato 66,2 %",10\n') == ","
    assert detect_delimiter("KG;HUM\n28.540;14,5\n") == ";"


def test_report_type_is_exposed() -> None:
    """Protects the public API used by the CLI; rejects renaming the report fields."""
    assert {"nuevos", "duplicados", "reemplazos", "errores"} <= set(
        IngestReport.__dataclass_fields__
    )
    assert Contract.model_fields["estado"].is_required()
