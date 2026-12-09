"""What the dashboard shows, read from the lake: plain records, no Streamlit here.

Every function reads the files `lake build` and `lake audit` wrote (silver, quarantine, gold,
bronze and the batch catalog) and never writes. Domain values (tolerances, severities,
the quality threshold) come from config/ through the loaders the pipeline uses.
"""

import io
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import duckdb
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from lake.audit import FINDINGS_FILE, SEVERITIES, SourceRef, read_findings
from lake.config import CONFIG_DIR, QualityConfig
from lake.contracts import CANONICAL_ENTITIES, CONTRACTS_DIR, CanonicalEntity, load_contract
from lake.ingest.readers import cell_text, find_path
from lake.onboarding import STATE_LABELS, STATES, load_onboarding
from lake.paths import LakePaths
from lake.quality.scores import CoopScore, read_scores, summarize

OPEN = "abierto"
GOLD_TABLES = {
    "hallazgos": "Hallazgos de auditoría",
    "stock_conciliacion": "Conciliación de stock",
    "posicion_asociado": "Posición de cada asociado",
    "merma_recalculada": "Merma recalculada por recepción",
}
ENTITY_LABELS = {
    "asociados": "Padrón de asociados",
    "recepciones": "Recepciones de granos",
    "liquidaciones": "Liquidaciones",
    "despachos": "Despachos",
    "ventas_insumos": "Ventas de insumos",
    "stock_declarado": "Stock declarado",
}
LINEAGE_COLUMNS = ("_batch_id", "_source_file", "_source_sheet", "_source_row", "_ingested_at")

Record = dict[str, object]


# --- helpers ---------------------------------------------------------------------------------


def _sql_path(path: Path) -> str:
    return path.resolve().as_posix().replace("'", "''")


def _records(
    con: duckdb.DuckDBPyConnection, sql: str, params: Sequence[object] = ()
) -> list[Record]:
    cursor = con.execute(sql, list(params))
    names = [str(d[0]) for d in cursor.description or []]
    return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def _query(sql: str, params: Sequence[object] = ()) -> list[Record]:
    con = duckdb.connect()
    try:
        return _records(con, sql, params)
    finally:
        con.close()


def _int(value: object) -> int:
    return int(str(value)) if value is not None else 0


def _float(value: object) -> float:
    return float(str(value)) if value is not None else 0.0


def _shown(value: object) -> object:
    """Nested bronze values (JSON structs and lists) as text, scalars as they are."""
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False)
    return value


# --- cooperatives and batches ----------------------------------------------------------------


def coop_names(coops: Iterable[str], contracts_dir: Path = CONTRACTS_DIR) -> dict[str, str]:
    """Each cooperative's name from its approved contract (its id when it has none)."""
    names: dict[str, str] = {}
    for coop in coops:
        contract = load_contract(coop, contracts_dir)
        names[coop] = contract.nombre if contract else coop
    return names


def batches(paths: LakePaths) -> list[Record]:
    """Every batch in the catalog (replaced ones included), newest first."""
    if not paths.catalog.exists():
        return []
    con = duckdb.connect(str(paths.catalog), read_only=True)
    try:
        return _records(
            con,
            "SELECT batch_id, cooperativa, archivo, nombre, hoja, entidad, formato, codificacion, "
            "separador, periodo_declarado, recibido_el, filas, estado, reemplaza_a, hash, "
            "tamano_bytes, parquet, error FROM batches ORDER BY recibido_el DESC, batch_id",
        )
    finally:
        con.close()


def omitted_duplicates(paths: LakePaths) -> list[Record]:
    """Files received again with identical bytes: logged, never ingested twice."""
    if not paths.catalog.exists():
        return []
    con = duckdb.connect(str(paths.catalog), read_only=True)
    try:
        return _records(
            con,
            "SELECT cooperativa, archivo, recibido_el, duplicado_de, hash FROM "
            "duplicados_omitidos ORDER BY recibido_el DESC, archivo",
        )
    finally:
        con.close()


def batch(paths: LakePaths, batch_id: str) -> Record | None:
    found = [b for b in batches(paths) if b["batch_id"] == batch_id]
    return found[0] if found else None


# --- findings --------------------------------------------------------------------------------


def findings(paths: LakePaths) -> list[Record]:
    """gold/hallazgos.parquet without the lineage list (with how many source rows it has)."""
    target = paths.gold / FINDINGS_FILE
    if not target.exists():
        return []
    return _query(
        "SELECT id, codigo_prueba, prueba, cooperativa_id, periodo, severidad, descripcion, "
        "monto_ars, kg_involucrados, estado, len(linaje) AS filas_origen "
        f"FROM read_parquet('{_sql_path(target)}') ORDER BY cooperativa_id, codigo_prueba, id"
    )


def finding_sources(paths: LakePaths, finding_id: str) -> tuple[SourceRef, ...]:
    for finding in read_findings(paths):
        if finding.id == finding_id:
            return finding.linaje
    return ()


def _severity_order(severity: object) -> int:
    return SEVERITIES.index(str(severity)) if severity in SEVERITIES else len(SEVERITIES)


def sort_findings(rows: list[Record]) -> list[Record]:
    """Most severe first, then cooperative, test and id."""
    return sorted(
        rows,
        key=lambda r: (
            _severity_order(r["severidad"]),
            str(r["cooperativa_id"]),
            str(r["codigo_prueba"]),
            str(r["id"]),
        ),
    )


def findings_excel(rows: list[Record]) -> bytes:
    """The (filtered) findings table as an Excel workbook, numbers kept as numbers."""
    columns = (
        ("id", "Id"),
        ("cooperativa_id", "Cooperativa"),
        ("codigo_prueba", "Prueba"),
        ("prueba", "Nombre de la prueba"),
        ("severidad", "Severidad"),
        ("estado", "Estado"),
        ("periodo", "Período"),
        ("descripcion", "Descripción"),
        ("kg_involucrados", "Kilos involucrados"),
        ("monto_ars", "Monto involucrado ($)"),
        ("filas_origen", "Filas de origen"),
    )
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "Hallazgos"
    sheet.append([label for _, label in columns])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for row in rows:
        values: list[Any] = []
        for key, _ in columns:
            value = row.get(key)
            values.append(float(value) if isinstance(value, Decimal) else value)
        sheet.append(values)
    for letter in ("I", "J"):
        for cell in sheet[letter][1:]:
            cell.number_format = "#,##0"
    sheet.column_dimensions["H"].width = 90
    sheet.freeze_panes = "A2"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


# --- overview (page 1) -----------------------------------------------------------------------


@dataclass
class CoopOverview:
    cooperativa: str
    nombre: str
    ultimo_lote: datetime | None
    ultimo_archivo: str | None
    lotes: int
    puntaje: float | None
    aprobada: bool
    abiertos: dict[str, int] = field(default_factory=lambda: {})  # severity -> open findings
    kg: int = 0
    monto: float = 0.0
    semaforo: str = "verde"  # verde, amarillo, rojo


def traffic_light(score: CoopScore | None, open_by_severity: dict[str, int]) -> str:
    """rojo: below the quality threshold or an open high-severity finding; amarillo: other open
    findings; verde: nothing open and quality over the threshold."""
    if score is None or not score.aprobada or open_by_severity.get(SEVERITIES[0], 0):
        return "rojo"
    if any(open_by_severity.values()):
        return "amarillo"
    return "verde"


def overview(
    paths: LakePaths, quality: QualityConfig, contracts_dir: Path = CONTRACTS_DIR
) -> list[CoopOverview]:
    """One row per cooperative in the lake: last batch, quality score and open findings."""
    all_batches = batches(paths)
    scores = {s.cooperativa: s for s in summarize(read_scores(paths), quality)}
    open_findings = [f for f in findings(paths) if f["estado"] == OPEN]
    coops = sorted({str(b["cooperativa"]) for b in all_batches} | set(scores))
    names = coop_names(coops, contracts_dir)
    result: list[CoopOverview] = []
    for coop in coops:
        mine = [b for b in all_batches if b["cooperativa"] == coop]
        last = max(mine, key=lambda b: cast(datetime, b["recibido_el"]), default=None)
        open_mine = [f for f in open_findings if f["cooperativa_id"] == coop]
        by_severity = {s: sum(1 for f in open_mine if f["severidad"] == s) for s in SEVERITIES}
        score = scores.get(coop)
        result.append(
            CoopOverview(
                cooperativa=coop,
                nombre=names[coop],
                ultimo_lote=None if last is None else cast(datetime, last["recibido_el"]),
                ultimo_archivo=None if last is None else str(last["nombre"]),
                lotes=len(mine),
                puntaje=None if score is None else score.puntaje,
                aprobada=score is not None and score.aprobada,
                abiertos=by_severity,
                kg=sum(_int(f["kg_involucrados"]) for f in open_mine),
                monto=sum(_float(f["monto_ars"]) for f in open_mine),
                semaforo=traffic_light(score, by_severity),
            )
        )
    return result


@dataclass
class OnboardingRow:
    cooperativa: str
    nombre: str
    estado: str  # label, e.g. "En el lago"
    paso: int  # 1-based position of the state in the procedure
    fechas: dict[str, date | None]  # state label -> date, in procedure order
    proximos_pasos: list[str]


def onboarding(
    config_dir: Path = CONFIG_DIR, contracts_dir: Path = CONTRACTS_DIR
) -> list[OnboardingRow]:
    """The onboarding tracker of config/onboarding.yaml, one row per cooperative."""
    tracked = load_onboarding(config_dir).cooperativas
    names = coop_names([t.cooperativa for t in tracked], contracts_dir)
    return [
        OnboardingRow(
            cooperativa=t.cooperativa,
            nombre=names[t.cooperativa],
            estado=STATE_LABELS[t.estado],
            paso=STATES.index(t.estado) + 1,
            fechas={STATE_LABELS[s]: t.fechas.of(s) for s in STATES},
            proximos_pasos=list(t.proximos_pasos),
        )
        for t in tracked
    ]


# --- quality (page 2) ------------------------------------------------------------------------


def coop_score(paths: LakePaths, coop: str, quality: QualityConfig) -> CoopScore | None:
    found = [s for s in summarize(read_scores(paths), quality) if s.cooperativa == coop]
    return found[0] if found else None


def batch_scores(paths: LakePaths, coop: str) -> list[Record]:
    return [r for r in read_scores(paths) if r["cooperativa_id"] == coop]


def quarantine(paths: LakePaths, coop: str) -> list[Record]:
    """Rows of `coop` in quarantine, with the reason and the row as the cooperative sent it."""
    rows: list[Record] = []
    for entity in CANONICAL_ENTITIES:
        path = paths.quarantine / f"{entity}.parquet"
        if not path.exists():
            continue
        rows.extend(
            {**r, "entidad": entity}
            for r in _query(
                f"SELECT * FROM read_parquet('{_sql_path(path)}') WHERE cooperativa_id = ? "
                "ORDER BY _source_file, _source_row",
                [coop],
            )
        )
    return rows


# --- stock (page 4) --------------------------------------------------------------------------


def stock(paths: LakePaths) -> list[Record]:
    """gold stock_conciliacion; `fuera_de_tolerancia` when an AUD-08 finding covers the row.

    The test decides the tolerance (config/audit.yaml): the page does not compute it again,
    it marks the rows that became findings (same lineage).
    """
    model = paths.gold / "stock_conciliacion.parquet"
    if not model.exists():
        return []
    found = paths.gold / FINDINGS_FILE
    join = (
        f"LEFT JOIN (SELECT id, linaje FROM read_parquet('{_sql_path(found)}') "
        "WHERE codigo_prueba = 'AUD-08') h ON h.linaje = s.linaje"
        if found.exists()
        else "LEFT JOIN (SELECT NULL AS id, NULL AS linaje) h ON false"
    )
    return _query(
        "SELECT s.* EXCLUDE (linaje), len(s.linaje) AS filas_origen, h.id AS hallazgo, "
        "h.id IS NOT NULL AS fuera_de_tolerancia "
        f"FROM read_parquet('{_sql_path(model)}') s {join} "
        "ORDER BY s.cooperativa_id, s.planta, s.grano, s.fecha_cierre"
    )


# --- lineage: gold -> silver -> bronze -> landing (pages 3 and 5) ----------------------------


def gold_records(paths: LakePaths, table: str, coop: str) -> list[Record]:
    """Rows of a gold table for one cooperative, each with its lineage list."""
    if table not in GOLD_TABLES:
        raise ValueError(f"no es una tabla de gold: {table}")
    path = paths.gold / f"{table}.parquet"
    if not path.exists():
        return []
    return _query(
        f"SELECT * FROM read_parquet('{_sql_path(path)}') WHERE cooperativa_id = ?", [coop]
    )


def refs_of(record: Record) -> tuple[SourceRef, ...]:
    """The lineage list of a gold record as source references."""
    return tuple(
        SourceRef(
            str(r["entidad"]),
            str(r["_batch_id"]),
            str(r["_source_file"]),
            None if r["_source_sheet"] is None else str(r["_source_sheet"]),
            int(str(r["_source_row"])),
        )
        for r in cast(list[dict[str, object]], record.get("linaje") or [])
    )


def silver_rows(paths: LakePaths, ref: SourceRef) -> list[Record]:
    """The silver rows that came from one source row (a JSON record can give several)."""
    path = paths.silver / f"{ref.entidad}.parquet"
    if not path.exists():
        return []
    return _query(
        f"SELECT * FROM read_parquet('{_sql_path(path)}') "
        "WHERE _batch_id = ? AND _source_row = ? AND _source_sheet IS NOT DISTINCT FROM ?",
        [ref.batch_id, ref.fila, ref.hoja],
    )


def _header_names(paths: LakePaths, info: Record, letters: list[str]) -> dict[str, str]:
    """Excel bronze columns are letters: name them with the header row of the contract."""
    if info["formato"] != "xlsx":
        return {}
    contract = load_contract(str(info["cooperativa"]))
    entity = cast(CanonicalEntity, info["entidad"])
    mapping = contract.entidades.get(entity) if contract else None
    if mapping is None or mapping.encabezado_fila is None:
        return {}
    header = _bronze_rows(paths, info, [mapping.encabezado_fila], rename=False)
    if not header:
        return {}
    return {
        letter: f"{letter} · {header[0][letter]}"
        for letter in letters
        if header[0].get(letter) not in (None, "")
    }


def _bronze_rows(
    paths: LakePaths, info: Record, rows: Sequence[int], rename: bool = True
) -> list[Record]:
    if not info.get("parquet") or not rows:
        return []
    path = paths.data_dir / str(info["parquet"])
    if not path.exists():
        return []
    found = _query(
        f"SELECT * FROM read_parquet('{_sql_path(path)}') "
        "WHERE list_contains(?, _source_row) ORDER BY _source_row",
        [list(rows)],
    )
    shown: list[Record] = []
    for row in found:
        out: Record = {"fila": row["_source_row"]}
        out.update({k: _shown(v) for k, v in row.items() if k not in LINEAGE_COLUMNS})
        shown.append(out)
    if rename and shown:
        names = _header_names(paths, info, [k for k in shown[0] if k != "fila"])
        shown = [{names.get(k, k): v for k, v in r.items()} for r in shown]
    return shown


@dataclass
class Evidence:
    entidad: str
    archivo: str
    hoja: str | None
    lote: str
    filas: list[Record]  # bronze rows as sent, with their source row number


def evidence(paths: LakePaths, refs: Iterable[SourceRef]) -> list[Evidence]:
    """The bronze rows behind a finding, grouped by batch (one file, or one sheet)."""
    by_batch: dict[str, list[SourceRef]] = {}
    for ref in refs:
        by_batch.setdefault(ref.batch_id, []).append(ref)
    catalog = {str(b["batch_id"]): b for b in batches(paths)}
    out: list[Evidence] = []
    for batch_id, mine in by_batch.items():
        info = catalog.get(batch_id)
        rows = sorted({r.fila for r in mine})
        out.append(
            Evidence(
                entidad=mine[0].entidad,
                archivo=mine[0].archivo,
                hoja=mine[0].hoja,
                lote=batch_id,
                filas=[] if info is None else _bronze_rows(paths, info, rows),
            )
        )
    return out


@dataclass
class LandingRow:
    archivo: str
    formato: str
    ubicacion: str  # where the row is in the file, in words
    encabezado: str | None  # CSV: the header line as received
    original: str  # the row as received: the raw line, the cells or the JSON record


def landing_row(paths: LakePaths, info: Record, row: int) -> LandingRow:
    """The source row read again from the landing file, as the cooperative sent it."""
    path = paths.landing / str(info["archivo"])
    formato = str(info["formato"])
    if formato == "csv":
        text = path.read_bytes().decode(str(info["codificacion"] or "utf-8"))
        lines = text.splitlines()
        header = lines[0].lstrip("﻿") if lines else None
        original = lines[row - 1] if 0 < row <= len(lines) else ""
        return LandingRow(str(info["archivo"]), formato, f"línea {row}", header, original)
    if formato == "xlsx":
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            sheet = book[str(info["hoja"])]
            cells = next(sheet.iter_rows(min_row=row, max_row=row, values_only=True), ())
            shown = [cell_text(v) for v in cells]
        finally:
            book.close()
        original = " · ".join(
            f"{get_column_letter(i)}: {v}" for i, v in enumerate(shown, start=1) if v
        )
        where = f"hoja «{info['hoja']}», fila {row}"
        return LandingRow(str(info["archivo"]), formato, where, None, original)
    payload: object = json.loads(path.read_text(encoding="utf-8"))
    key = info.get("hoja")
    records = find_path(payload, str(key)) if key else payload
    items = cast(list[object], records) if isinstance(records, list) else []
    record = items[row - 1] if 0 < row <= len(items) else None
    where = f"arreglo «{key}», registro {row}" if key else f"registro {row}"
    original = json.dumps(record, ensure_ascii=False, indent=2)
    return LandingRow(str(info["archivo"]), formato, where, None, original)


@dataclass
class Trace:
    ref: SourceRef
    silver: list[Record]
    bronze: list[Record]
    lote: Record | None
    landing: LandingRow | None


def trace(paths: LakePaths, ref: SourceRef) -> Trace:
    """One source row through the layers: silver rows, bronze row, batch and landing row."""
    info = batch(paths, ref.batch_id)
    bronze = [] if info is None else _bronze_rows(paths, info, [ref.fila])
    landing = None if info is None else landing_row(paths, info, ref.fila)
    return Trace(ref, silver_rows(paths, ref), bronze, info, landing)
