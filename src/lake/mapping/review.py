"""`lake map-dry-run` and `lake map-approve`: try a proposed contract, then approve it.

The dry-run applies the proposal to the cooperative's current bronze batches with the same
engine as `lake build`, in memory: it writes neither silver, quarantine nor the catalog.
Approval is refused while a required common column has no source or the contract does not
fit a file; when it goes through, the contract is moved to config/mappings/ with who approved
it, when and its version, and the changes a person made to the AI's proposal are logged.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from lake.config import ConfigError, load_yaml
from lake.contracts import (
    CANONICAL_ENTITIES,
    CONTRACTS_DIR,
    UNCLASSIFIED,
    CanonicalEntity,
    Contract,
    EntityMapping,
)
from lake.ingest import catalog
from lake.mapping.proposal import (
    ProposalFile,
    ProposalPaths,
    contract_paths,
    dump_yaml,
    load_proposal,
)
from lake.mapping.suggest import MappingError
from lake.paths import LakePaths
from lake.quality.schema import CanonicalSchema, References
from lake.transform import (
    ITEM_KEY,
    LINEAGE,
    MappingMismatchError,
    SourceRow,
    check_contract,
    classify,
    current_batches,
    raw_value,
    read_records,
    read_source_rows,
    transform_batch,
)

EXAMPLES = 5
MAPPINGS_LOG = Path("docs/mappings-log.md")
AI_ARCHIVE = Path("historial") / "ia"  # under the contracts folder: approved AI originals


def archived_ai_proposal(
    cooperativa: str, version: int, contracts_dir: Path = CONTRACTS_DIR
) -> Path:
    """Where `map-approve` keeps the AI's untouched proposal behind an approved version."""
    return contracts_dir / AI_ARCHIVE / f"{cooperativa}.v{version}.yaml"


LINEAGE_NAMES = {name for name, _ in LINEAGE} | {"cooperativa_id", "periodo_declarado"}


@dataclass
class EntityDryRun:
    entidad: str
    lotes: int = 0
    filas_validas: int = 0
    cuarentena: Counter[str] = field(default_factory=Counter[str])
    obligatorias_sin_origen: list[str] = field(default_factory=lambda: [])
    errores: list[str] = field(default_factory=lambda: [])  # contract does not fit a file


@dataclass
class ExampleColumn:
    """One line of an example: a common column next to the source text it was built from."""

    comun: str | None  # None: a source column the contract does not read
    origen: str | None  # None: a common column not read from the file; "a + b" for concat
    valor_original: object
    valor_transformado: object


@dataclass
class Example:
    entidad: str
    archivo: str
    hoja: str | None
    fila: int
    original: dict[str, object]
    transformada: dict[str, object]
    columnas: list[ExampleColumn] = field(default_factory=lambda: [])


@dataclass
class DryRunReport:
    cooperativa: str
    entidades: dict[str, EntityDryRun]
    sin_clasificar: list[str]  # files no rule of the contract recognizes
    ejemplos: list[Example]

    @property
    def obligatorias_sin_origen(self) -> dict[str, list[str]]:
        return {
            e: r.obligatorias_sin_origen
            for e, r in self.entidades.items()
            if r.obligatorias_sin_origen
        }

    @property
    def errores(self) -> list[str]:
        return [f"{e}: {m}" for e, r in self.entidades.items() for m in r.errores]

    @property
    def filas_validas(self) -> int:
        return sum(r.filas_validas for r in self.entidades.values())

    @property
    def filas_cuarentena(self) -> int:
        return sum(r.cuarentena.total() for r in self.entidades.values())


def dry_run(
    paths: LakePaths,
    contract: Contract,
    schemas: dict[CanonicalEntity, CanonicalSchema],
    refs: References,
    examples: int = EXAMPLES,
) -> DryRunReport:
    """Apply `contract` to the current bronze batches of its cooperative, without writing."""
    con = catalog.connect(paths)
    try:
        batches = [b for b in current_batches(con) if b.cooperativa == contract.cooperativa]
    finally:
        con.close()
    if not batches:
        raise MappingError(f"no hay lotes de {contract.cooperativa} en bronze")
    entities: dict[str, EntityDryRun] = {}
    for entity, mapping in contract.entidades.items():
        missing = [n for n in schemas[entity].required if n not in mapping.columnas]
        entities[entity] = EntityDryRun(entity, obligatorias_sin_origen=missing)
    unmatched: list[str] = []
    candidates: dict[str, list[Example]] = {}
    for stored in batches:
        batch = classify(stored, contract, by_contract_only=True)
        if batch.entidad == UNCLASSIFIED or batch.entidad not in CANONICAL_ENTITIES:
            name = f"{batch.archivo}" + (f" / {batch.hoja}" if batch.hoja else "")
            if batch.entidad == UNCLASSIFIED:
                unmatched.append(name)
            continue
        entity: CanonicalEntity = batch.entidad  # pyright: ignore[reportAssignmentType]  # checked above
        mapping = contract.entidades.get(entity)
        if mapping is None:
            continue
        summary = entities[entity]
        summary.lotes += 1
        records = read_records(paths, batch)
        try:
            result = transform_batch(batch, records, mapping, schemas[entity], refs)
        except MappingMismatchError as exc:
            summary.errores.append(f"{batch.archivo}: {exc}")
            continue
        summary.filas_validas += len(result.valid)
        summary.cuarentena.update(str(q["motivo_codigo"]) for q in result.quarantine)
        pool = candidates.setdefault(entity, [])
        if len(pool) < examples and result.valid:
            sources = read_source_rows(batch, records, mapping).rows
            for source, row in _paired(sources, result.valid)[: examples - len(pool)]:
                pool.append(
                    Example(
                        entity,
                        batch.archivo,
                        batch.hoja,
                        source.number,
                        source.values,
                        {k: v for k, v in row.items() if k not in LINEAGE_NAMES},
                        _example_columns(mapping, source, row),
                    )
                )
    return DryRunReport(
        contract.cooperativa, entities, sorted(set(unmatched)), _spread(candidates, examples)
    )


def _paired(
    sources: list[SourceRow], valid: list[dict[str, object]]
) -> list[tuple[SourceRow, dict[str, object]]]:
    """Each valid row with the source row it came from.

    An expanded JSON list gives several source rows with the same number, in order; when
    one of them went to quarantine the order no longer tells which is which, so that
    source row is not used as an example.
    """
    by_number: dict[int, list[SourceRow]] = {}
    for source in sources:
        by_number.setdefault(source.number, []).append(source)
    valid_per_number = Counter(int(str(row["_source_row"])) for row in valid)
    taken: Counter[int] = Counter()
    pairs: list[tuple[SourceRow, dict[str, object]]] = []
    for row in valid:
        number = int(str(row["_source_row"]))
        candidates = by_number.get(number, [])
        if len(candidates) != valid_per_number[number]:
            continue
        pairs.append((candidates[taken[number]], row))
        taken[number] += 1
    return pairs


def _example_columns(
    mapping: EntityMapping, source: SourceRow, row: dict[str, object]
) -> list[ExampleColumn]:
    """Common columns in output order, each next to its source; then unused source columns."""
    lines: list[ExampleColumn] = []
    read: set[str] = set()
    for name, value in row.items():
        if name in LINEAGE_NAMES:
            continue
        column = mapping.columnas.get(name)
        if column is None:
            lines.append(ExampleColumn(name, None, None, value))
            continue
        read.update(column.sources)
        read.update(s.split(".")[0] for s in column.sources)  # JSON path roots
        lines.append(
            ExampleColumn(name, " + ".join(column.sources), raw_value(column, source.values), value)
        )
    for key, value in source.values.items():
        if key in read or key == ITEM_KEY or isinstance(value, dict | list):
            continue
        lines.append(ExampleColumn(None, key, value, None))
    return lines


def _spread(candidates: dict[str, list[Example]], limit: int) -> list[Example]:
    """Up to `limit` examples taken in turns from each entity, so every entity shows up."""
    chosen: list[Example] = []
    depth = 0
    while len(chosen) < limit and any(depth < len(v) for v in candidates.values()):
        for pool in candidates.values():
            if depth < len(pool) and len(chosen) < limit:
                chosen.append(pool[depth])
        depth += 1
    return chosen


# --- approval ------------------------------------------------------------------------------


class ApprovalError(RuntimeError):
    """The proposal cannot be approved yet; the message says why."""


@dataclass
class ApproveResult:
    path: Path
    contract: Contract
    cambios: list[str] | None  # None: the AI's original was not there to compare
    report: DryRunReport
    propuesta_ia: Path | None = None  # the AI's original, archived next to the contracts


def hand_changes(original: Contract, reviewed: Contract) -> list[str]:
    """What a person changed in `archivos` and `entidades`, as dotted paths."""
    before, after = contract_paths(original), contract_paths(reviewed)
    changes: list[str] = []
    for key in sorted(set(before) | set(after)):
        old, new = before.get(key), after.get(key)
        if old == new:
            continue
        if old is None:
            changes.append(f"`{key}`: agregado → {new}")
        elif new is None:
            changes.append(f"`{key}`: quitado (era {old})")
        else:
            changes.append(f"`{key}`: {old} → {new}")
    return changes


def _previous_version(path: Path) -> int:
    if not path.exists():
        return 0
    return load_yaml(path, Contract).version or 0


def approve(
    cooperativa: str,
    by: str,
    paths: LakePaths,
    schemas: dict[CanonicalEntity, CanonicalSchema],
    refs: References,
    where: ProposalPaths,
    today: date,
    contracts_dir: Path = CONTRACTS_DIR,
    log_path: Path = MAPPINGS_LOG,
) -> ApproveResult:
    """Approve the reviewed proposal of `cooperativa` if its dry-run allows it."""
    approver = by.strip()
    if not approver:
        raise ApprovalError('falta quién aprueba: usá --by "Nombre"')
    proposal = load_proposal(cooperativa, where)
    reviewed = proposal.contract()
    report = dry_run(paths, reviewed, schemas, refs)
    if report.obligatorias_sin_origen:
        listed = "; ".join(
            f"{e}: {', '.join(c)}" for e, c in report.obligatorias_sin_origen.items()
        )
        raise ApprovalError(
            f"no se puede aprobar {cooperativa}: hay columnas obligatorias sin origen ({listed}). "
            f"Completalas en {where.proposal(cooperativa).as_posix()} y volvé a correr el dry-run."
        )
    if report.errores:
        raise ApprovalError(
            f"no se puede aprobar {cooperativa}: el contrato no coincide con los archivos:\n  - "
            + "\n  - ".join(report.errores)
        )
    try:
        check_contract(reviewed, schemas)
    except ConfigError as exc:
        raise ApprovalError(str(exc)) from None

    target = contracts_dir / f"{cooperativa}.yaml"
    version = _previous_version(target) + 1
    approved = reviewed.model_copy(
        update={
            "estado": "aprobado",
            "aprobado_por": approver,
            "aprobado_el": today,
            "version": version,
        }
    )
    approved = Contract.model_validate(approved.model_dump())  # re-check the approval rule
    original_path = where.ai_original(cooperativa)
    changes: list[str] | None = None
    if original_path.exists():
        changes = hand_changes(load_yaml(original_path, ProposalFile).contract(), reviewed)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        _approved_header(proposal, approver, today)
        + dump_yaml(approved.model_dump(mode="json", exclude_none=True)),
        encoding="utf-8",
    )
    _append_log(log_path, approved, proposal, report, changes)
    where.proposal(cooperativa).unlink()
    if original_path.exists():
        archive = archived_ai_proposal(cooperativa, version, contracts_dir)
        archive.parent.mkdir(parents=True, exist_ok=True)
        original_path.replace(archive)
    archived = archived_ai_proposal(cooperativa, version, contracts_dir)
    return ApproveResult(target, approved, changes, report, archived if archived.exists() else None)


def _approved_header(proposal: ProposalFile, approver: str, today: date) -> str:
    meta = proposal.propuesta
    return (
        f"# Contrato de ingesta de {proposal.cooperativa}, propuesto por el asistente de mapeo\n"
        f"# ({meta.generado_por}, {meta.generado_el.isoformat()}) y aprobado por {approver} el\n"
        f"# {today.isoformat()}. Los cambios hechos a mano están en docs/mappings-log.md.\n"
    )


LOG_TITLE = (
    "# Registro de contratos aprobados con el asistente de mapeo\n\n"
    "Cada aprobación de `lake map-approve` agrega una entrada: quién aprobó, cuándo, qué versión\n"
    "y qué campos se cambiaron a mano respecto de la propuesta de la IA.\n"
)


def _append_log(
    log_path: Path,
    contract: Contract,
    proposal: ProposalFile,
    report: DryRunReport,
    changes: list[str] | None,
) -> None:
    meta = proposal.propuesta
    lines = [
        "",
        f"## {contract.cooperativa} · versión {contract.version} · "
        f"{contract.aprobado_el.isoformat() if contract.aprobado_el else '-'}",
        "",
        f"- Aprobado por: {contract.aprobado_por}",
        f"- Propuesta: {meta.generado_por}, generada el {meta.generado_el.isoformat()} "
        f"con {meta.filas_muestra} filas de muestra por tabla",
        f"- Dry-run al aprobar: {report.filas_validas} filas pasarían, "
        f"{report.filas_cuarentena} irían a cuarentena",
        "- Campos cambiados a mano respecto de la propuesta de la IA: "
        + (
            "no se pudo comparar (falta la propuesta original)"
            if changes is None
            else str(len(changes))
        ),
        *(f"  - {c}" for c in changes or []),
        "",
    ]
    if not log_path.exists():
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(LOG_TITLE, encoding="utf-8")
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines))
