"""Mapping assistant: proposal, closed transform list, AI input limits, dry-run and approval.

Every test uses the FakeProvider with a scripted answer: no test calls a real LLM API.
"""

import csv
import json
import re
import shutil
from datetime import date
from pathlib import Path

import pytest
from google.genai import errors as genai_errors

from lake import arrow
from lake.config import ConfigError, load_yaml
from lake.contracts import TRANSFORM_OPS, load_contract
from lake.generator.model import AnswerRow
from lake.ingest import catalog, ingest_folder
from lake.llm import (
    CsvCallLogger,
    FakeProvider,
    InMemoryCallLogger,
    LLMResponseError,
    QuotaExceededError,
    TransientLLMError,
)
from lake.llm.gemini import map_gemini_error
from lake.mapping import (
    SAMPLE_ROWS,
    ApprovalError,
    ContractProposal,
    ProposalPaths,
    ProposalRejectedError,
    approve,
    dry_run,
    load_proposal,
    suggest,
)
from lake.mapping.compare import compare_contracts
from lake.mapping.prompt import SYSTEM, transform_catalog
from lake.mapping.proposal import (
    ProposalFile,
    ProposedColumn,
    ProposedTable,
    ProposedTransform,
    ProposedValue,
)
from lake.mapping.review import archived_ai_proposal, hand_changes
from lake.mapping.sources import file_family
from lake.paths import LakePaths
from lake.pipeline import build
from lake.quality.schema import default_references, load_schemas
from lake.transform import current_batches, read_records

TODAY = date(2026, 12, 7)
DATE_D = ProposedTransform(op="parse_date", formatos=["%d-%m-%Y"])
STRIP = ProposedTransform(op="strip")


def _col(name: str, origin: str, *transforms: ProposedTransform) -> ProposedColumn:
    return ProposedColumn(
        columna=name,
        origen=origin,
        transformaciones=list(transforms),
        confianza="alta",
        justificacion="el encabezado y los valores coinciden",
    )


def coop_d_answer() -> ContractProposal:
    """A complete, correct answer for COOP-D, as a scripted model output."""
    tables = {
        "productores_AAAA-MM.csv": ("asociados", [
            _col("asociado_id", "Código", STRIP), _col("cuit", "CUIT"),
            _col("nombre", "Productor", STRIP), _col("localidad", "Localidad"),
            _col("provincia", "Provincia"), _col("fecha_alta", "Ingreso", DATE_D),
            _col("fecha_baja", "Egreso", DATE_D),
        ]),
        "ingresos_cereal_AAAA-MM.csv": ("recepciones", [
            _col("numero", "Ticket"), _col("fecha", "Fecha Ingreso", DATE_D),
            _col("ctg", "Carta de Porte (CTG)"), _col("asociado_id", "Código Productor"),
            _col("planta", "Planta"), _col("grano", "Cereal"), _col("campania", "Campaña"),
            _col("kg_brutos", "Peso Bruto"), _col("kg_tara", "Tara"), _col("humedad", "Humedad"),
            _col("merma_kg", "Merma Secado"), _col("kg_netos", "Peso Neto"),
        ]),
        "liquidaciones_productores_AAAA-MM.csv": ("liquidaciones", [
            _col("numero", "Liquidación"), _col("fecha", "Fecha", DATE_D),
            _col("asociado_id", "Código Productor"), _col("grano", "Cereal"),
            _col("campania", "Campaña"), _col("kg", "Kilos"),
            _col("precio_tn", "Precio por Tonelada"), _col("moneda", "Moneda"),
            _col("importe", "Total"),
        ]),
        "salidas_cereal_AAAA-MM.csv": ("despachos", [
            _col("numero", "Remito"), _col("fecha", "Fecha Salida", DATE_D),
            _col("ctg", "Carta de Porte (CTG)"), _col("planta", "Planta"),
            _col("grano", "Cereal"), _col("destino", "Destino"), _col("kg_netos", "Peso Neto"),
        ]),
        "facturacion_insumos_AAAA-MM.csv": ("ventas_insumos", [
            _col("tipo_comprobante", "Tipo", ProposedTransform(op="map_values", valores=[
                ProposedValue(origen="Factura A", destino="A"),
                ProposedValue(origen="Factura B", destino="B"),
            ])),
            _col("punto_venta", "Punto de Venta"), _col("numero", "Número"),
            _col("fecha", "Fecha", DATE_D), _col("asociado_id", "Código Productor"),
            _col("cuit", "CUIT"), _col("item", "sin_origen"), _col("producto", "Producto"),
            _col("cantidad", "Cantidad"), _col("unidad", "Unidad"),
            _col("precio_unitario", "Precio Unitario"), _col("importe", "Total"),
        ]),
        "existencias_AAAA-MM.csv": ("stock_declarado", [
            _col("planta", "Planta"), _col("grano", "Cereal"),
            _col("fecha_cierre", "Fecha", DATE_D),
            _col("kg", "Toneladas", ProposedTransform(op="unit", de="t", a="kg")),
        ]),
    }  # fmt: skip
    return ContractProposal(
        tablas=[
            ProposedTable(tabla=tabla, entidad=entity, columnas=columns)
            for tabla, (entity, columns) in tables.items()
        ]
    )


def _without(answer: ContractProposal, entity: str, column: str) -> ContractProposal:
    """The answer with `column` of `entity` set to sin_origen."""
    data = answer.model_dump()
    for table in data["tablas"]:
        if table["entidad"] == entity:
            for col in table["columnas"]:
                if col["columna"] == column:
                    col["origen"] = "sin_origen"
    return ContractProposal.model_validate(data)


def _ingest_all(paths: LakePaths, coops: tuple[str, ...]) -> None:
    for coop in coops:
        for period in ("2026-04", "2026-05"):
            # COOP-D is ingested as before its contract was approved: the assistant's input.
            use_contract = coop != "COOP-D"
            ingest_folder(coop, paths.landing / coop / period, paths, use_contract=use_contract)


@pytest.fixture(scope="module")
def lake(
    generated: tuple[Path, list[AnswerRow]], tmp_path_factory: pytest.TempPathFactory
) -> LakePaths:
    """COOP-A (with its contract) and COOP-D (no contract) ingested; nothing built."""
    source, _ = generated
    paths = LakePaths(tmp_path_factory.mktemp("mapping"))
    shutil.copytree(source / "landing", paths.landing)
    _ingest_all(paths, ("COOP-A", "COOP-D"))
    return paths


def _suggest(lake: LakePaths, where: ProposalPaths, answer: object) -> FakeProvider:
    provider = FakeProvider(structured_responses=[answer])  # pyright: ignore[reportArgumentType]
    suggest("COOP-D", lake, provider, load_schemas(), default_references(), where, TODAY)
    return provider


def _proposal_dir(tmp_path: Path) -> ProposalPaths:
    return ProposalPaths(tmp_path / "mappings" / "proposed")


# --- the closed transform list -------------------------------------------------------------


def test_out_of_list_transform_rejects_proposal(lake: LakePaths, tmp_path: Path) -> None:
    """Protects the closed transform list; rejects writing a proposal that uses `regex_replace`."""
    data = coop_d_answer().model_dump()
    data["tablas"][1]["columnas"][1]["transformaciones"] = [{"op": "regex_replace"}]
    where = _proposal_dir(tmp_path)
    with pytest.raises(ProposalRejectedError, match=r"regex_replace.*lista cerrada"):
        _suggest(lake, where, data)
    assert not where.proposal("COOP-D").exists()
    assert not where.ai_original("COOP-D").exists()


def test_bad_transform_parameters_reject_proposal(lake: LakePaths, tmp_path: Path) -> None:
    """Protects validation by the engine's model; rejects `unit` from tonnes to litres."""
    data = coop_d_answer().model_dump()
    data["tablas"][5]["columnas"][3]["transformaciones"] = [{"op": "unit", "de": "t", "a": "l"}]
    where = _proposal_dir(tmp_path)
    with pytest.raises(ProposalRejectedError, match="no es un contrato válido"):
        _suggest(lake, where, data)
    assert not where.proposal("COOP-D").exists()


def test_malformed_model_output_is_rejected(lake: LakePaths, tmp_path: Path) -> None:
    """Protects structured output; rejects accepting an answer without `tablas`."""
    where = _proposal_dir(tmp_path)
    with pytest.raises(LLMResponseError):
        _suggest(lake, where, '{"tables": []}')
    assert not where.proposal("COOP-D").exists()


def test_prompt_documents_every_transform() -> None:
    """Protects the prompt/engine contract; rejects a prompt that omits or invents an op."""
    assert [t["op"] for t in transform_catalog()] == list(TRANSFORM_OPS)


def test_prompt_asks_for_both_number_separators() -> None:
    """Protects COOP-A proposals; rejects a prompt that allows `parse_number` without `decimal`."""
    assert "lleva siempre los dos separadores" in SYSTEM
    assert '"47.110"' in SYSTEM and "nunca el mismo" in SYSTEM
    schema = json.dumps(ContractProposal.model_json_schema(), ensure_ascii=False)
    assert "siempre presente y distinto de `miles`" in schema


# --- what the AI receives ------------------------------------------------------------------

CTG = re.compile(r"\b\d{12}\b")


def test_ai_receives_only_headers_and_20_rows(lake: LakePaths, tmp_path: Path) -> None:
    """Protects ADR-004; rejects sending more than 20 rows per table or any row beyond them."""
    calls = InMemoryCallLogger()
    provider = FakeProvider(structured_responses=[coop_d_answer()], call_logger=calls)
    result = suggest(
        "COOP-D", lake, provider, load_schemas(), default_references(),
        _proposal_dir(tmp_path), TODAY,
    )  # fmt: skip
    (call,) = provider.calls
    sent = call.prompt + (call.system or "")
    assert calls.records[0].caracteres_enviados == len(sent) == result.caracteres_enviados

    blocks = call.prompt.split("### tabla: ")[1:]
    assert len(blocks) == 6
    for block in blocks:
        rows = [line for line in block.splitlines() if line.startswith('{"fila":')]
        assert 1 <= len(rows) <= SAMPLE_ROWS
        assert [int(r.split(",", 1)[0].removeprefix('{"fila":')) for r in rows] == list(
            range(2, len(rows) + 2)
        )

    # Every CTG of COOP-D in bronze outside the 20 sampled rows stays out of the prompt.
    con = catalog.connect(lake)
    try:
        batches = [b for b in current_batches(con) if b.cooperativa == "COOP-D"]
    finally:
        con.close()
    sampled = {t.batch.batch_id: t for t in result.tables}
    outside: set[str] = set()
    inside: set[str] = set()
    for batch in batches:
        records = read_records(lake, batch)
        records.sort(key=lambda r: int(str(r["_source_row"])))
        keep = SAMPLE_ROWS if batch.batch_id in sampled else 0
        for position, record in enumerate(records):
            value = str(record.get("Carta de Porte (CTG)") or "")
            if CTG.fullmatch(value):
                (inside if position < keep else outside).add(value)
    assert len(outside) > 2000
    assert inside
    assert set(CTG.findall(sent)) == inside
    assert len(sent) < sum(len(str(read_records(lake, b))) for b in batches) / 20


# --- proposals never touch approved contracts ----------------------------------------------


def test_suggest_writes_only_to_proposed(lake: LakePaths, tmp_path: Path) -> None:
    """Protects human approval; rejects the AI writing a contract the engine would apply."""
    where = _proposal_dir(tmp_path)
    contracts = where.folder.parent
    _suggest(lake, where, coop_d_answer())
    assert sorted(p.name for p in contracts.iterdir()) == ["proposed"]
    assert load_contract("COOP-D", contracts) is None
    with pytest.raises(ConfigError):  # a proposal is not even loadable as a contract
        load_contract("COOP-D", where.folder)
    proposal = load_proposal("COOP-D", where)
    assert proposal.estado == "propuesto"
    assert proposal.aprobado_por is None
    assert proposal.revision["recepciones"]["kg_netos"].confianza == "alta"
    assert proposal.revision["ventas_insumos"]["item"].origen == "sin_origen"
    assert (
        where.ai_original("COOP-D").read_text(encoding="utf-8").split("\n", 2)[2]
        == (where.proposal("COOP-D").read_text(encoding="utf-8").split("\n", 4)[4])
    )


def test_file_family_generalizes_the_period() -> None:
    """Protects file routing of proposals; rejects a pattern that only matches one month."""
    family = file_family("ingresos_cereal_2026-04.csv")
    assert family.nombre == "ingresos_cereal_AAAA-MM.csv"
    assert family.formato_periodo == "%Y-%m"
    for name in ("ingresos_cereal_2026-05.csv", "ingresos_cereal_2026-05 - CORREGIDA.csv"):
        assert re.fullmatch(family.patron, name)
    assert not re.fullmatch(family.patron, "salidas_cereal_2026-05.csv")
    sheet = file_family("Planilla Abril 2026 - CORREGIDA.xlsx")
    assert sheet.nombre == "Planilla <mes> <año>.xlsx"
    assert re.fullmatch(sheet.patron, "Planilla Mayo 2026.xlsx")


# --- dry-run -------------------------------------------------------------------------------


def test_dry_run_writes_nothing(lake: LakePaths, tmp_path: Path) -> None:
    """Protects the dry-run; rejects writing silver or reclassifying batches in the catalog."""
    where = _proposal_dir(tmp_path)
    _suggest(lake, where, coop_d_answer())
    before = sorted(p.relative_to(lake.data_dir) for p in lake.data_dir.rglob("*") if p.is_file())
    report = dry_run(
        lake, load_proposal("COOP-D", where).contract(), load_schemas(), default_references()
    )
    after = sorted(p.relative_to(lake.data_dir) for p in lake.data_dir.rglob("*") if p.is_file())
    assert before == after
    assert not lake.silver.exists()
    con = catalog.connect(lake)
    try:
        entities = {b.entidad for b in current_batches(con) if b.cooperativa == "COOP-D"}
    finally:
        con.close()
    assert entities == {"sin_clasificar"}
    assert report.filas_validas > 2000
    assert set(report.entidades) == {
        "asociados", "recepciones", "liquidaciones", "despachos", "ventas_insumos",
        "stock_declarado",
    }  # fmt: skip
    assert report.obligatorias_sin_origen == {}
    assert len(report.ejemplos) == 5
    assert all(e.original and e.transformada for e in report.ejemplos)


def test_dry_run_example_pairs_columns_by_contract(lake: LakePaths, tmp_path: Path) -> None:
    """Protects dry-run examples; rejects a source column shown next to the wrong common one."""
    where = _proposal_dir(tmp_path)
    _suggest(lake, where, coop_d_answer())
    contract = load_proposal("COOP-D", where).contract()
    report = dry_run(lake, contract, load_schemas(), default_references(), examples=30)
    assert {e.entidad for e in report.ejemplos} == set(contract.entidades)
    for example in report.ejemplos:
        mapping = contract.entidades[example.entidad]  # pyright: ignore[reportArgumentType]
        shown = [line.origen for line in example.columnas if line.origen]
        assert sorted(shown) == sorted(example.original)  # every source column, once
        for line in example.columnas:
            if line.comun is None or line.origen is None:
                continue
            assert line.origen == mapping.columnas[line.comun].desde
            assert line.valor_original == (example.original[line.origen] or None)  # blank: None
            assert line.valor_transformado == example.transformada[line.comun]
    fecha = next(
        line
        for e in report.ejemplos
        if e.entidad == "recepciones"
        for line in e.columnas
        if line.comun == "fecha"
    )
    assert fecha.origen == "Fecha Ingreso"


def test_dry_run_example_keeps_each_expanded_item(
    generated: tuple[Path, list[AnswerRow]], tmp_path: Path
) -> None:
    """Protects examples of expanded JSON lists; rejects showing another item's source values."""
    source, _ = generated
    paths = LakePaths(tmp_path / "lake")
    shutil.copytree(source / "landing" / "COOP-C", paths.landing / "COOP-C")
    _ingest_all(paths, ("COOP-C",))
    contract = load_contract("COOP-C")
    assert contract is not None
    report = dry_run(paths, contract, load_schemas(), default_references(), examples=30)
    sales = [e for e in report.ejemplos if e.entidad == "ventas_insumos"]
    rows = [e.fila for e in sales]
    assert len(rows) > len(set(rows))  # a record with several items is among the examples
    for example in sales:
        lines = {line.comun: line for line in example.columnas if line.comun}
        assert str(lines["item"].valor_original) == str(lines["item"].valor_transformado)
        for name in ("cantidad", "importe"):
            line = lines[name]
            assert float(str(line.valor_original)) == float(str(line.valor_transformado))


# --- approval ------------------------------------------------------------------------------


def test_approve_fails_with_required_column_without_source(lake: LakePaths, tmp_path: Path) -> None:
    """Protects map-approve; rejects approving a contract where `ctg` has no source."""
    where = _proposal_dir(tmp_path)
    _suggest(lake, where, _without(coop_d_answer(), "recepciones", "ctg"))
    contracts = tmp_path / "approved"
    log = tmp_path / "mappings-log.md"
    with pytest.raises(ApprovalError, match=r"obligatorias sin origen \(recepciones: ctg\)"):
        approve(
            "COOP-D", "Revisora Demo", lake, load_schemas(), default_references(), where,
            TODAY, contracts, log,
        )  # fmt: skip
    assert not contracts.exists()
    assert not log.exists()
    assert where.proposal("COOP-D").exists()


def test_approve_needs_a_name(lake: LakePaths, tmp_path: Path) -> None:
    """Protects recorded approval; rejects an approval with a blank --by."""
    where = _proposal_dir(tmp_path)
    _suggest(lake, where, coop_d_answer())
    with pytest.raises(ApprovalError, match="--by"):
        approve(
            "COOP-D", "  ", lake, load_schemas(), default_references(), where, TODAY,
            tmp_path / "approved", tmp_path / "log.md",
        )  # fmt: skip


def test_approve_records_approval_and_hand_changes(
    generated: tuple[Path, list[AnswerRow]], tmp_path: Path
) -> None:
    """Protects map-approve end to end; rejects losing who approved, the version or hand edits."""
    source, _ = generated
    paths = LakePaths(tmp_path / "data")
    shutil.copytree(source / "landing" / "COOP-D", paths.landing / "COOP-D")
    _ingest_all(paths, ("COOP-D",))
    where = _proposal_dir(tmp_path)
    _suggest(paths, where, _without(coop_d_answer(), "recepciones", "numero"))

    # A person edits the proposal: gives `numero` a source and drops a transformation.
    target = where.proposal("COOP-D")
    text = target.read_text(encoding="utf-8")
    edited = text.replace(
        "      numero:\n        confianza:", "      numero_x:\n        confianza:"
    )
    edited = edited.replace(
        "      ctg:\n        desde: Carta de Porte (CTG)",
        "      numero:\n        desde: Ticket\n        transformaciones: []\n"
        "      ctg:\n        desde: Carta de Porte (CTG)",
        1,
    )
    assert edited != text
    target.write_text(edited.replace("numero_x:", "numero:"), encoding="utf-8")

    contracts = tmp_path / "approved"
    log = tmp_path / "docs" / "mappings-log.md"
    schemas, refs = load_schemas(), default_references()
    result = approve("COOP-D", "Revisora Demo", paths, schemas, refs, where, TODAY, contracts, log)

    contract = load_contract("COOP-D", contracts)
    assert contract is not None
    assert (contract.estado, contract.aprobado_por, contract.aprobado_el, contract.version) == (
        "aprobado", "Revisora Demo", TODAY, 1,
    )  # fmt: skip
    assert result.cambios == ['`entidades.recepciones.columnas.numero.desde`: agregado → "Ticket"']
    logged = log.read_text(encoding="utf-8")
    assert "## COOP-D · versión 1 · 2026-12-07" in logged
    assert "Aprobado por: Revisora Demo" in logged
    assert "entidades.recepciones.columnas.numero.desde" in logged
    assert not target.exists()
    assert not where.ai_original("COOP-D").exists()

    # Approving again (a new proposal) raises the version.
    _suggest(paths, where, coop_d_answer())
    again = approve("COOP-D", "Otra Persona", paths, schemas, refs, where, TODAY, contracts, log)
    assert again.contract.version == 2
    assert again.cambios == []
    assert log.read_text(encoding="utf-8").count("## COOP-D") == 2

    # The approved contract classifies the batches ingested without contract.
    outcome = build(paths, contracts_dir=contracts)
    assert outcome.report.sin_contrato == {}
    silver = arrow.to_records(arrow.read_parquet(paths.silver / "recepciones.parquet"))
    assert {r["cooperativa_id"] for r in silver} == {"COOP-D"}
    assert all(r["_batch_id"] and r["_source_file"] and r["_source_row"] for r in silver)


# --- evaluation measures -------------------------------------------------------------------


def test_compare_scores_identical_contract_as_perfect(lake: LakePaths) -> None:
    """Protects the eval's measures; rejects a hand contract scoring below 100 % against itself."""
    hand = load_contract("COOP-A")
    assert hand is not None
    result = compare_contracts(lake, hand, hand, load_schemas(), default_references())
    for ratio in (result.columnas, result.transformaciones, result.categoricos):
        assert ratio.total > 0
        assert ratio.ok == ratio.total
    assert result.diferencias == []


def test_compare_detects_a_wrong_grain_code(lake: LakePaths) -> None:
    """Protects the categorical measure; rejects counting SJ -> maiz as a correct mapping."""
    hand = load_contract("COOP-A")
    assert hand is not None
    data = hand.model_dump(mode="json")
    for entity in ("recepciones", "liquidaciones", "despachos", "stock_declarado"):
        grain = data["entidades"][entity]["columnas"]["grano"]["transformaciones"][0]
        grain["valores"]["SJ"] = "maiz"
    wrong = type(hand).model_validate(data)
    result = compare_contracts(lake, hand, wrong, load_schemas(), default_references())
    assert result.columnas.ok == result.columnas.total
    assert result.categoricos.total - result.categoricos.ok == 4
    assert result.transformaciones.total - result.transformaciones.ok == 4
    assert "recepciones.grano: valor 'SJ' mal mapeado" in result.diferencias


# --- LLM layer -----------------------------------------------------------------------------


def test_each_call_is_logged_to_csv(tmp_path: Path) -> None:
    """Protects LLM telemetry; rejects a call missing from data/llm_calls.csv."""
    log = tmp_path / "llm_calls.csv"
    provider = FakeProvider(
        structured_responses=[coop_d_answer(), "{}"], call_logger=CsvCallLogger(log)
    )
    provider.generate_structured("primer pedido", ContractProposal)
    with pytest.raises(LLMResponseError):
        provider.generate_structured("segundo pedido", ContractProposal)
    with log.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 2
    assert {"fecha", "modelo", "tokens_entrada", "tokens_salida", "latencia_ms", "ok"} <= set(
        rows[0]
    )
    assert rows[0]["modelo"] == "fake-model"
    assert int(rows[0]["tokens_entrada"]) == 2
    assert rows[0]["ok"] == "True"


def test_gemini_errors_map_to_quota_and_transient() -> None:
    """Protects quota handling; rejects retrying a 429 or treating a 503 as permanent."""
    quota = genai_errors.APIError(429, {"error": {"status": "RESOURCE_EXHAUSTED"}})
    unavailable = genai_errors.APIError(503, {"error": {"status": "UNAVAILABLE"}})
    assert isinstance(map_gemini_error(quota), QuotaExceededError)
    assert isinstance(map_gemini_error(unavailable), TransientLLMError)
    assert map_gemini_error(ValueError("x")) is None


# --- the AI's original kept after approval -------------------------------------------------


def test_approve_archives_the_ai_original(
    generated: tuple[Path, list[AnswerRow]], tmp_path: Path
) -> None:
    """Protects the record of what the AI proposed; rejects deleting it when a person approves."""
    source, _ = generated
    paths = LakePaths(tmp_path / "data")
    shutil.copytree(source / "landing" / "COOP-D", paths.landing / "COOP-D")
    _ingest_all(paths, ("COOP-D",))
    where = _proposal_dir(tmp_path)
    contracts = tmp_path / "approved"
    log = tmp_path / "mappings-log.md"
    schemas, refs = load_schemas(), default_references()
    for version in (1, 2):
        _suggest(paths, where, coop_d_answer())
        original = where.ai_original("COOP-D").read_text(encoding="utf-8")
        result = approve(
            "COOP-D", "Revisora Demo", paths, schemas, refs, where, TODAY, contracts, log
        )
        archived = archived_ai_proposal("COOP-D", version, contracts)
        assert result.propuesta_ia == archived
        assert archived.read_text(encoding="utf-8") == original
        assert not where.ai_original("COOP-D").exists()
    assert load_contract("COOP-D", contracts) is not None  # the archive is not read as a contract


def test_archived_coop_d_proposal_explains_the_logged_hand_changes() -> None:
    """Protects the COOP-D demo page; rejects an archived AI proposal that is not the one logged."""
    original = load_yaml(archived_ai_proposal("COOP-D", 1), ProposalFile).contract()
    approved = load_contract("COOP-D")
    assert approved is not None
    changes = hand_changes(original, approved)
    logged = Path("docs/mappings-log.md").read_text(encoding="utf-8")
    assert len(changes) == 2
    assert all(change in logged for change in changes)
