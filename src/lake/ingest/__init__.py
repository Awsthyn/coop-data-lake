"""landing -> bronze: register batches, skip duplicates, keep the trail of replacements.

Every file in the folder is hashed. A hash already seen for the cooperative is a duplicate and
is skipped. Otherwise the file is read without cleaning (see readers.py) and written to
data/bronze/<COOP>/<entidad>/<batch_id>.parquet with lineage columns. A batch is one entity of
one file: an Excel workbook with six sheets gives six batches with the same hash. A new batch
for the same cooperative, entity and declared period replaces the previous one, which stays in
bronze marked as `reemplazado` (the last one received wins).
"""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from lake import arrow
from lake.contracts import UNCLASSIFIED, Contract, FileRule, load_contract
from lake.ingest import catalog
from lake.ingest.readers import (
    RawTable,
    UnreadableFileError,
    find_path,
    read_csv,
    read_excel,
    read_json,
)
from lake.paths import LakePaths

MONTHS = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7,
    "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
}  # fmt: skip
PERIOD_IN_NAME = re.compile(r"(20\d{2})[-_]?(0[1-9]|1[0-2])(?!\d)")
PERIOD_FOLDER = re.compile(r"^(20\d{2})-(0[1-9]|1[0-2])$")


class IngestError(RuntimeError):
    """The ingestion cannot start (for example, the folder does not exist)."""


@dataclass
class IngestReport:
    cooperativa: str
    carpeta: str
    nuevos: list[str] = field(default_factory=lambda: [])  # batch ids
    duplicados: list[tuple[str, str]] = field(default_factory=lambda: [])  # (archivo, de)
    ya_ingestados: list[str] = field(default_factory=lambda: [])
    reemplazos: list[tuple[str, str]] = field(default_factory=lambda: [])  # (anterior, nuevo)
    errores: list[tuple[str, str]] = field(default_factory=lambda: [])  # (archivo, motivo)


@dataclass
class _Parsed:
    formato: str
    tables: list[tuple[str, RawTable]]  # (entidad, tabla)
    periodo: str | None


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _period_from_match(rule: FileRule, match: re.Match[str]) -> str | None:
    groups = match.groupdict()
    if groups.get("periodo") and rule.formato_periodo:
        return datetime.strptime(groups["periodo"], rule.formato_periodo).strftime("%Y-%m")
    if groups.get("mes") and groups.get("anio"):
        month_text = groups["mes"].lower()
        month = int(month_text) if month_text.isdigit() else MONTHS.get(month_text)
        if month is not None:
            return f"{int(groups['anio']):04d}-{month:02d}"
    return None


def declared_period(
    path: Path, rule_match: tuple[FileRule, re.Match[str]] | None, payload: object = None
) -> str | None:
    """Period the cooperative declares for a file: contract first, then name, then folder."""
    if rule_match is not None:
        rule, match = rule_match
        from_name = _period_from_match(rule, match)
        if from_name:
            return from_name
        if rule.periodo_json:
            value = find_path(payload, rule.periodo_json)
            if isinstance(value, str) and re.match(r"^\d{4}-\d{2}", value):
                return value[:7]
        if rule.entidad == "catalogo_productos":
            return None
    found = PERIOD_IN_NAME.search(path.name)
    if found:
        return f"{found.group(1)}-{found.group(2)}"
    folder = PERIOD_FOLDER.match(path.parent.name)
    return folder.group(0) if folder else None


def _parse(path: Path, rule_match: tuple[FileRule, re.Match[str]] | None) -> _Parsed:
    rule = rule_match[0] if rule_match else None
    suffix = path.suffix.lower()
    if suffix in (".csv", ".txt"):
        entity = rule.entidad if rule and rule.entidad else UNCLASSIFIED
        return _Parsed("csv", [(entity, read_csv(path))], declared_period(path, rule_match))
    if suffix in (".xlsx", ".xlsm"):
        sheets = rule.hojas if rule and rule.hojas else {}
        tables = [(sheets.get(t.hoja or "", UNCLASSIFIED), t) for t in read_excel(path)]
        return _Parsed("xlsx", tables, declared_period(path, rule_match))
    if suffix == ".json":
        entity = rule.entidad if rule and rule.entidad else UNCLASSIFIED
        table, payload = read_json(path, rule.arreglo if rule else None)
        return _Parsed("json", [(entity, table)], declared_period(path, rule_match, payload))
    raise UnreadableFileError(f"formato no soportado: {suffix or 'sin extensión'}")


def _insert_batch(
    con: duckdb.DuckDBPyConnection,
    batch_id: str,
    cooperativa: str,
    archivo: str,
    nombre: str,
    hoja: str | None,
    digest: str,
    size: int,
    received: datetime,
    periodo: str | None,
    entidad: str,
    formato: str,
    meta: dict[str, str],
    estado: str,
    error: str | None = None,
) -> None:
    con.execute(
        "INSERT INTO batches (batch_id, cooperativa, archivo, nombre, hoja, hash, tamano_bytes, "
        "recibido_el, periodo_declarado, entidad, formato, codificacion, separador, estado, error) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            batch_id, cooperativa, archivo, nombre, hoja, digest, size,
            received.replace(tzinfo=None), periodo, entidad, formato,
            meta.get("codificacion"), meta.get("separador"), estado, error,
        ],
    )  # fmt: skip


def _ingest_file(
    con: duckdb.DuckDBPyConnection,
    paths: LakePaths,
    cooperativa: str,
    contract: Contract | None,
    path: Path,
    report: IngestReport,
    received: datetime,
) -> None:
    data = path.read_bytes()
    digest = sha256(data)
    archivo = paths.source_name(path)

    seen = catalog.batch_with_hash(con, cooperativa, digest)
    if seen is not None:
        batch_id, first_file = seen
        if first_file == archivo:
            report.ya_ingestados.append(archivo)
        elif catalog.log_duplicate(con, cooperativa, archivo, digest, received, batch_id):
            report.duplicados.append((archivo, first_file))
        else:
            report.ya_ingestados.append(archivo)
        return

    rule_match = contract.rule_for(path.name) if contract else None
    try:
        parsed = _parse(path, rule_match)
    except UnreadableFileError as exc:
        rule = rule_match[0] if rule_match else None
        entity = rule.entidad if rule and rule.entidad else UNCLASSIFIED
        batch_id = catalog.next_batch_id(con, cooperativa)
        _insert_batch(
            con, batch_id, cooperativa, archivo, path.name, None, digest, len(data), received,
            declared_period(path, rule_match), entity, path.suffix.lower().lstrip("."), {},
            "con_errores", str(exc),
        )  # fmt: skip
        report.errores.append((archivo, str(exc)))
        return

    for entity, raw in parsed.tables:
        batch_id = catalog.next_batch_id(con, cooperativa)
        _insert_batch(
            con, batch_id, cooperativa, archivo, path.name, raw.hoja, digest, len(data), received,
            parsed.periodo, entity, parsed.formato, raw.meta, "recibido",
        )  # fmt: skip
        target = paths.bronze / cooperativa / entity / f"{batch_id}.parquet"
        arrow.write_parquet(arrow.with_lineage(raw.table, batch_id, archivo, received), target)
        unclassified = entity == UNCLASSIFIED
        previous = catalog.current_batch(
            con,
            cooperativa,
            entity,
            parsed.periodo,
            path.name if unclassified else None,
            raw.hoja if unclassified else None,
        )
        con.execute(
            "UPDATE batches SET estado = 'procesado', filas = ?, parquet = ?, reemplaza_a = ? "
            "WHERE batch_id = ?",
            [
                arrow.num_rows(raw.table),
                target.relative_to(paths.data_dir).as_posix(),
                previous,
                batch_id,
            ],
        )
        if previous is not None:
            con.execute("UPDATE batches SET estado = 'reemplazado' WHERE batch_id = ?", [previous])
            report.reemplazos.append((previous, batch_id))
        report.nuevos.append(batch_id)


def ingest_folder(
    cooperativa: str,
    folder: Path,
    paths: LakePaths,
    contract: Contract | None = None,
    use_contract: bool = True,
    received: datetime | None = None,
) -> IngestReport:
    """Ingest every file directly inside `folder` as batches of `cooperativa`.

    `received` is when the cooperative sent the files (default: now). Timeliness is measured
    from it, so a file loaded later than it arrived can be registered with its real date.
    """
    if not folder.is_dir():
        raise IngestError(f"no existe la carpeta {folder.as_posix()}")
    if use_contract and contract is None:
        contract = load_contract(cooperativa)
    report = IngestReport(cooperativa, folder.as_posix())
    when = received or datetime.now(UTC)
    files = sorted(p for p in folder.iterdir() if p.is_file() and not p.name.startswith("."))
    con = catalog.connect(paths)
    try:
        for path in files:
            con.begin()
            try:
                _ingest_file(con, paths, cooperativa, contract, path, report, when)
            except Exception:
                con.rollback()
                raise
            con.commit()
        catalog.refresh_views(con, paths)
    finally:
        con.close()
    return report


@dataclass
class CoopStatus:
    cooperativa: str
    archivos: int
    lotes: int
    duplicados_omitidos: int
    reemplazados: int
    con_errores: int
    ultimo_periodo: str | None
    filas: dict[str, int]  # entity -> rows in current (processed) batches


def status(paths: LakePaths) -> list[CoopStatus]:
    """Summary per cooperative, from the catalog."""
    if not paths.catalog.exists():
        return []
    con = catalog.connect(paths)
    try:
        summary = catalog.rows(
            con,
            """
            SELECT cooperativa,
                   count(DISTINCT hash),
                   count(*),
                   count(*) FILTER (WHERE estado = 'reemplazado'),
                   count(*) FILTER (WHERE estado = 'con_errores'),
                   max(periodo_declarado) FILTER (WHERE estado = 'procesado')
            FROM batches GROUP BY cooperativa ORDER BY cooperativa
            """,
        )
        duplicates = dict(
            catalog.rows(con, "SELECT cooperativa, count(*) FROM duplicados_omitidos GROUP BY 1")
        )
        counts = catalog.rows(
            con,
            "SELECT cooperativa, entidad, sum(filas) FROM batches WHERE estado = 'procesado' "
            "GROUP BY 1, 2 ORDER BY 1, 2",
        )
    finally:
        con.close()
    result: list[CoopStatus] = []
    for coop, files, batches, replaced, errors, last in summary:
        rows_by_entity = {str(e): int(n) for c, e, n in counts if c == coop}
        result.append(
            CoopStatus(
                str(coop), int(files), int(batches), int(duplicates.get(coop, 0)), int(replaced),
                int(errors), None if last is None else str(last), rows_by_entity,
            )
        )  # fmt: skip
    return result
