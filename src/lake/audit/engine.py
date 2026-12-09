"""`lake audit`: gold models and audit tests over silver, findings with stable ids.

Everything runs in an in-memory DuckDB:

1. `silver_<entidad>` views over silver/<entidad>.parquet. An entity without a file is an
   empty table with the common format's columns. Each row gets `_linaje`, the struct with its
   lineage (entity, batch, file, sheet, row). Quarantine is never read: a malformed row
   cannot produce a finding.
2. Reference tables loaded from config/ (no domain value is written in the SQL):
   `audit_param` (audit.yaml), `ref_merma` and `ref_recibo` (mermas_humedad.yaml),
   `ref_precio` (rangos_precios.yaml), `ref_grano` (granos.yaml) and `ref_cuit` (the check
   digit of every CUIT in silver, computed by lake.cuit).
3. sql/macros.sql, then each gold model of sql/gold/, written to gold/<modelo>.parquet.
4. sql/audit/AUD-0X.sql. Every test returns the same columns; the union becomes
   gold/hallazgos.parquet with `id` = finding_id(test, source rows) and `estado` taken from
   the previous run for the same id (a person may have changed it), else "abierto".
"""

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import cast

import duckdb

from lake import cuit
from lake.config import Settings, default_settings
from lake.contracts import CANONICAL_ENTITIES, CanonicalEntity
from lake.ingest import catalog
from lake.paths import LakePaths
from lake.quality.schema import CanonicalSchema, load_schemas
from lake.transform import silver_schema

SQL_DIR = Path("sql")
GOLD_MODELS = ("merma_recalculada", "posicion_asociado", "stock_conciliacion")
AUDIT_CODES = tuple(f"AUD-{n:02d}" for n in range(1, 9))
FINDINGS_FILE = "hallazgos.parquet"
DEFAULT_STATE = "abierto"
SEVERITIES = ("alta", "media", "baja")

DUCKDB_TYPES = {
    "string": "VARCHAR",
    "int64": "BIGINT",
    "float64": "DOUBLE",
    "decimal": "DECIMAL(18, 4)",
    "date": "DATE",
    "timestamp": "TIMESTAMP",
}
FINDING_COLUMNS = (
    "CAST(codigo_prueba AS VARCHAR) AS codigo_prueba, "
    "CAST(cooperativa_id AS VARCHAR) AS cooperativa_id, "
    "CAST(periodo AS VARCHAR) AS periodo, "
    "CAST(severidad AS VARCHAR) AS severidad, "
    "CAST(descripcion AS VARCHAR) AS descripcion, "
    "CAST(monto_ars AS DECIMAL(18, 2)) AS monto_ars, "
    "CAST(kg_involucrados AS BIGINT) AS kg_involucrados, "
    "linaje"
)


class AuditError(RuntimeError):
    """The audit cannot run (no silver yet, a SQL file missing, a broken finding)."""


@dataclass(frozen=True)
class SourceRef:
    """One source row that explains a finding."""

    entidad: str
    batch_id: str
    archivo: str
    hoja: str | None
    fila: int


@dataclass(frozen=True)
class Finding:
    id: str
    codigo_prueba: str
    prueba: str
    cooperativa_id: str
    periodo: str | None
    severidad: str
    descripcion: str
    monto_ars: Decimal | None
    kg_involucrados: int | None
    estado: str
    linaje: tuple[SourceRef, ...]


@dataclass
class AuditRun:
    findings: list[Finding]
    gold: dict[str, int]  # gold model -> rows
    path: Path  # gold/hallazgos.parquet


def _sql_path(path: Path) -> str:
    return path.resolve().as_posix().replace("'", "''")


def _read_sql(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise AuditError(f"falta el archivo SQL {path.as_posix()}") from exc


def _lineage_struct(entity: str) -> str:
    return (
        f"struct_pack(entidad := '{entity}', _batch_id := _batch_id, "
        "_source_file := _source_file, _source_sheet := _source_sheet, "
        "_source_row := _source_row)"
    )


def _silver_views(
    con: duckdb.DuckDBPyConnection,
    paths: LakePaths,
    schemas: dict[CanonicalEntity, CanonicalSchema],
) -> None:
    found = 0
    for entity in CANONICAL_ENTITIES:
        parquet = paths.silver / f"{entity}.parquet"
        if parquet.exists():
            source = f"read_parquet('{_sql_path(parquet)}')"
            found += 1
        else:
            columns = ", ".join(
                f"{name} {DUCKDB_TYPES[kind]}" for name, kind in silver_schema(schemas[entity])
            )
            con.execute(f"CREATE TABLE vacia_{entity} ({columns})")
            source = f"vacia_{entity}"
        con.execute(
            f"CREATE VIEW silver_{entity} AS "
            f"SELECT *, {_lineage_struct(entity)} AS _linaje FROM {source}"
        )
    if not found:
        raise AuditError("todavía no hay datos en silver: corré `lake build`")


def _reference_tables(con: duckdb.DuckDBPyConnection, settings: Settings) -> None:
    con.execute(
        "CREATE TABLE audit_param (codigo VARCHAR, nombre VARCHAR, severidad VARCHAR, "
        "tolerancia_kg DOUBLE, tolerancia_pp DOUBLE, banda_pct DOUBLE, salto_minimo BIGINT, "
        "tolerancia_pct DOUBLE, moneda_por_omision VARCHAR)"
    )
    tests = cast(dict[str, dict[str, object]], settings.audit.pruebas.model_dump(by_alias=True))
    con.executemany(
        "INSERT INTO audit_param VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            [
                code,
                t["nombre"],
                t["severidad"],
                t.get("tolerancia_kg"),
                t.get("tolerancia_pp"),
                t.get("banda_pct"),
                t.get("salto_minimo"),
                t.get("tolerancia_pct"),
                t.get("moneda_por_omision"),
            ]
            for code, t in tests.items()
        ],
    )
    con.execute(
        "CREATE TABLE ref_merma "
        "(grano VARCHAR, humedad DECIMAL(5, 1), merma_secado_pct DECIMAL(6, 2))"
    )
    con.execute(
        "CREATE TABLE ref_recibo "
        "(grano VARCHAR, humedad_recibo DECIMAL(5, 1), manipuleo_pct DECIMAL(6, 2))"
    )
    for grain, shrink in settings.mermas.grains.items():
        con.execute(
            "INSERT INTO ref_recibo VALUES (?, CAST(? AS DECIMAL(5, 1)), CAST(? AS DECIMAL(6, 2)))",
            [grain, str(shrink.receipt_tolerance.moisture_pct), str(shrink.handling_shrink.pct)],
        )
        con.executemany(
            "INSERT INTO ref_merma VALUES (?, CAST(? AS DECIMAL(5, 1)), CAST(? AS DECIMAL(6, 2)))",
            [[grain, str(m), str(s)] for m, s in shrink.drying_shrink_table.rows],
        )
    con.execute(
        "CREATE TABLE ref_precio (grano VARCHAR, moneda VARCHAR, desde DATE, hasta DATE, "
        "referencia DECIMAL(18, 2))"
    )
    con.executemany(
        "INSERT INTO ref_precio VALUES (?, ?, ?, ?, CAST(? AS DECIMAL(18, 2)))",
        [
            [b.grano, b.moneda, b.desde, b.hasta, str(b.referencia)]
            for b in settings.precios.referencias.bandas
        ],
    )
    con.execute("CREATE TABLE ref_grano (grano VARCHAR, nombre VARCHAR)")
    con.executemany(
        "INSERT INTO ref_grano VALUES (?, ?)",
        [[code, g.nombre] for code, g in settings.granos.granos.items()],
    )
    _cuit_table(con)


def _cuit_table(con: duckdb.DuckDBPyConnection) -> None:
    """ref_cuit: every 11-digit CUIT in silver, whether its check digit is right, the right one."""
    con.execute("CREATE TABLE ref_cuit (cuit VARCHAR, valido BOOLEAN, digito_esperado INTEGER)")
    found = con.execute(
        "SELECT DISTINCT cuit FROM silver_asociados WHERE cuit IS NOT NULL "
        "UNION SELECT DISTINCT cuit FROM silver_ventas_insumos WHERE cuit IS NOT NULL"
    ).fetchall()
    rows: list[list[object]] = []
    for (value,) in cast(list[tuple[str]], found):
        if len(value) != 11 or not value.isdigit():
            continue  # a malformed CUIT is a quality problem; silver should not have one
        rows.append([value, cuit.is_valid(value), cuit.check_digit(value[:10])])
    if rows:
        con.executemany("INSERT INTO ref_cuit VALUES (?, ?, ?)", rows)


def _copy(con: duckdb.DuckDBPyConnection, table: str, target: Path) -> int:
    target.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"COPY (SELECT * FROM {table}) TO '{_sql_path(target)}' (FORMAT parquet)")
    (count,) = cast(tuple[int], con.execute(f"SELECT count(*) FROM {table}").fetchone())
    return count


def _previous_states(con: duckdb.DuckDBPyConnection, path: Path) -> None:
    if path.exists():
        con.execute(
            "CREATE TABLE estados_previos AS "
            f"SELECT id, estado FROM read_parquet('{_sql_path(path)}')"
        )
    else:
        con.execute("CREATE TABLE estados_previos (id VARCHAR, estado VARCHAR)")


def _to_finding(row: tuple[object, ...]) -> Finding:
    (fid, code, name, coop, periodo, severity, text, amount, kg, state, lineage) = row
    refs = tuple(
        SourceRef(
            str(r["entidad"]),
            str(r["_batch_id"]),
            str(r["_source_file"]),
            None if r["_source_sheet"] is None else str(r["_source_sheet"]),
            int(str(r["_source_row"])),
        )
        for r in cast(list[dict[str, object]], lineage)
    )
    return Finding(
        str(fid), str(code), str(name), str(coop), None if periodo is None else str(periodo),
        str(severity), str(text), cast(Decimal | None, amount),
        None if kg is None else int(str(kg)), str(state), refs,
    )  # fmt: skip


def run_audit(
    paths: LakePaths,
    settings: Settings | None = None,
    schemas: dict[CanonicalEntity, CanonicalSchema] | None = None,
    sql_dir: Path = SQL_DIR,
) -> AuditRun:
    """Rebuild the gold models and gold/hallazgos.parquet from silver; refresh catalog views."""
    settings = settings or default_settings()
    schemas = schemas or load_schemas()
    target = paths.gold / FINDINGS_FILE
    con = duckdb.connect()
    try:
        _silver_views(con, paths, schemas)
        _reference_tables(con, settings)
        con.execute(_read_sql(sql_dir / "macros.sql"))
        gold: dict[str, int] = {}
        for model in GOLD_MODELS:
            con.execute(f"CREATE TABLE {model} AS\n{_read_sql(sql_dir / 'gold' / f'{model}.sql')}")
            gold[model] = _copy(con, model, paths.gold / f"{model}.parquet")
        tests = [
            f"SELECT {FINDING_COLUMNS} FROM (\n{_read_sql(sql_dir / 'audit' / f'{code}.sql')}\n)"
            for code in AUDIT_CODES
        ]
        con.execute("CREATE TABLE corrida AS\n" + "\nUNION ALL\n".join(tests))
        (broken,) = cast(
            tuple[int],
            con.execute("SELECT count(*) FROM corrida WHERE len(linaje) = 0").fetchone(),
        )
        if broken:
            raise AuditError(f"{broken} hallazgos sin filas de origen: se rompió el linaje")
        _previous_states(con, target)
        con.execute(
            "CREATE TABLE hallazgos AS SELECT finding_id(c.codigo_prueba, c.linaje) AS id, "
            "c.codigo_prueba, p.nombre AS prueba, c.cooperativa_id, c.periodo, c.severidad, "
            f"c.descripcion, c.monto_ars, c.kg_involucrados, "
            f"coalesce(e.estado, '{DEFAULT_STATE}') AS estado, c.linaje "
            "FROM corrida c JOIN audit_param p ON p.codigo = c.codigo_prueba "
            "LEFT JOIN estados_previos e ON e.id = finding_id(c.codigo_prueba, c.linaje) "
            "ORDER BY c.cooperativa_id, c.codigo_prueba, id"
        )
        (repeated,) = cast(
            tuple[int],
            con.execute("SELECT count(*) - count(DISTINCT id) FROM hallazgos").fetchone(),
        )
        if repeated:
            raise AuditError(f"{repeated} hallazgos repiten id: dos hallazgos con las mismas filas")
        _copy(con, "hallazgos", target)
        rows = con.execute("SELECT * FROM hallazgos").fetchall()
        findings = [_to_finding(cast(tuple[object, ...], r)) for r in rows]
    finally:
        con.close()
    cat = catalog.connect(paths)
    try:
        catalog.refresh_layer_views(cat, paths)
    finally:
        cat.close()
    return AuditRun(findings, gold, target)


def read_findings(paths: LakePaths) -> list[Finding]:
    """The findings of the last `lake audit` (gold/hallazgos.parquet)."""
    target = paths.gold / FINDINGS_FILE
    if not target.exists():
        raise AuditError("todavía no hay hallazgos: corré `lake audit`")
    con = duckdb.connect()
    try:
        rows = con.execute(
            "SELECT id, codigo_prueba, prueba, cooperativa_id, periodo, severidad, descripcion, "
            f"monto_ars, kg_involucrados, estado, linaje FROM read_parquet('{_sql_path(target)}')"
        ).fetchall()
    finally:
        con.close()
    return [_to_finding(cast(tuple[object, ...], r)) for r in rows]
