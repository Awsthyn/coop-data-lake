"""Batch catalog in data/lake.duckdb and the bronze views over the Parquet files."""

import re
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb

from lake.paths import LakePaths

LINEAGE = ("_batch_id", "_source_file", "_source_row", "_ingested_at")

SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    batch_id VARCHAR PRIMARY KEY,
    cooperativa VARCHAR NOT NULL,
    archivo VARCHAR NOT NULL,
    nombre VARCHAR NOT NULL,
    hoja VARCHAR,
    hash VARCHAR NOT NULL,
    tamano_bytes BIGINT NOT NULL,
    recibido_el TIMESTAMP NOT NULL,
    periodo_declarado VARCHAR,
    entidad VARCHAR NOT NULL,
    formato VARCHAR NOT NULL,
    codificacion VARCHAR,
    separador VARCHAR,
    filas BIGINT,
    parquet VARCHAR,
    estado VARCHAR NOT NULL
        CHECK (estado IN ('recibido', 'procesado', 'con_errores', 'reemplazado')),
    reemplaza_a VARCHAR,
    error VARCHAR
);
CREATE TABLE IF NOT EXISTS duplicados_omitidos (
    cooperativa VARCHAR NOT NULL,
    archivo VARCHAR NOT NULL,
    hash VARCHAR NOT NULL,
    recibido_el TIMESTAMP NOT NULL,
    duplicado_de VARCHAR NOT NULL
);
"""


def connect(paths: LakePaths) -> duckdb.DuckDBPyConnection:
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(paths.catalog))
    con.execute(SCHEMA)
    return con


def rows(
    con: duckdb.DuckDBPyConnection, sql: str, params: list[Any] | None = None
) -> list[tuple[Any, ...]]:
    return con.execute(sql, params or []).fetchall()


def batch_with_hash(
    con: duckdb.DuckDBPyConnection, cooperativa: str, digest: str
) -> tuple[str, str] | None:
    """(batch_id, archivo) of a batch of this cooperative with this file hash, if any."""
    found = rows(
        con,
        "SELECT batch_id, archivo FROM batches WHERE cooperativa = ? AND hash = ? "
        "ORDER BY batch_id LIMIT 1",
        [cooperativa, digest],
    )
    return (str(found[0][0]), str(found[0][1])) if found else None


def next_batch_id(con: duckdb.DuckDBPyConnection, cooperativa: str) -> str:
    found = rows(con, "SELECT count(*) FROM batches WHERE cooperativa = ?", [cooperativa])
    return f"{cooperativa}-{int(found[0][0]) + 1:05d}"


def log_duplicate(
    con: duckdb.DuckDBPyConnection,
    cooperativa: str,
    archivo: str,
    digest: str,
    received: datetime,
    duplicate_of: str,
) -> bool:
    """Record a skipped duplicate once per file path; True if it was new."""
    seen = rows(
        con,
        "SELECT 1 FROM duplicados_omitidos WHERE cooperativa = ? AND archivo = ? AND hash = ?",
        [cooperativa, archivo, digest],
    )
    if seen:
        return False
    con.execute(
        "INSERT INTO duplicados_omitidos VALUES (?, ?, ?, ?, ?)",
        [cooperativa, archivo, digest, received, duplicate_of],
    )
    return True


def current_batch(
    con: duckdb.DuckDBPyConnection,
    cooperativa: str,
    entidad: str,
    periodo: str | None,
    archivo_sin_clasificar: str | None,
    hoja: str | None,
) -> str | None:
    """The batch a new one would replace: same cooperative, entity and declared period.

    Unclassified files have no entity to compare, so they match by file name and sheet.
    """
    sql = (
        "SELECT batch_id FROM batches WHERE cooperativa = ? AND entidad = ? "
        "AND periodo_declarado IS NOT DISTINCT FROM ? AND estado IN ('procesado', 'con_errores')"
    )
    params: list[Any] = [cooperativa, entidad, periodo]
    if archivo_sin_clasificar is not None:
        sql += " AND nombre = ? AND hoja IS NOT DISTINCT FROM ?"
        params += [archivo_sin_clasificar, hoja]
    sql += " ORDER BY recibido_el DESC, batch_id DESC LIMIT 1"
    found = rows(con, sql, params)
    return str(found[0][0]) if found else None


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _sql_text(text: str) -> str:
    return text.replace("'", "''")


def _sql_path(path: Path) -> str:
    return _sql_text(path.resolve().as_posix())


def refresh_layer_views(con: duckdb.DuckDBPyConnection, paths: LakePaths) -> list[str]:
    """Views over silver (silver_<entidad>), quarantine (cuarentena_<entidad>) and gold."""
    created: list[str] = []
    layers = (("silver", paths.silver), ("cuarentena", paths.quarantine), ("", paths.gold))
    for prefix, folder in layers:
        if not folder.exists():
            continue
        for parquet in sorted(folder.glob("*.parquet")):
            view = f"{prefix}_{_slug(parquet.stem)}" if prefix else _slug(parquet.stem)
            con.execute(
                f"CREATE OR REPLACE VIEW {view} AS "
                f"SELECT * FROM read_parquet('{_sql_path(parquet)}')"
            )
            created.append(view)
    return created


def refresh_views(con: duckdb.DuckDBPyConnection, paths: LakePaths) -> list[str]:
    """Create bronze views from the Parquet files on disk; returns the view names.

    - bronze_<entidad>_<coop>: the raw columns of one cooperative (schemas differ by source).
    - bronze_<entidad>: every cooperative, with lineage and the raw row packed as JSON.
      A single wide union is not possible: DuckDB matches names case-insensitively, and the
      same name can be text in one cooperative and a struct in another (DESTINO vs destino).
    """
    created: list[str] = []
    if not paths.bronze.exists():
        return created
    by_entity: dict[str, list[tuple[str, str]]] = {}
    for coop_dir in sorted(p for p in paths.bronze.iterdir() if p.is_dir()):
        for entity_dir in sorted(p for p in coop_dir.iterdir() if p.is_dir()):
            if not any(entity_dir.glob("*.parquet")):
                continue
            view = f"bronze_{_slug(entity_dir.name)}_{_slug(coop_dir.name)}"
            glob = _sql_path(entity_dir) + "/*.parquet"
            con.execute(
                f"CREATE OR REPLACE VIEW {view} AS "
                f"SELECT * FROM read_parquet('{glob}', union_by_name = true)"
            )
            created.append(view)
            by_entity.setdefault(entity_dir.name, []).append((coop_dir.name, view))
    for entity, views in by_entity.items():
        parts: list[str] = []
        for coop, view in views:
            columns = [str(r[0]) for r in rows(con, f"DESCRIBE {view}")]
            raw = [c for c in columns if c not in LINEAGE]
            packed = ", ".join(f"'{_sql_text(c)}': {_quote(c)}" for c in raw)
            parts.append(
                f"SELECT '{coop}' AS cooperativa, _batch_id, _source_file, _source_row, "
                f"_ingested_at, to_json({{{packed}}}) AS fila FROM {view}"
            )
        name = f"bronze_{_slug(entity)}"
        con.execute(f"CREATE OR REPLACE VIEW {name} AS " + " UNION ALL ".join(parts))
        created.append(name)
    return created
