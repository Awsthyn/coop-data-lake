"""Ingestion contracts: one YAML per cooperative in config/contracts/ (ADR-003).

This phase only uses the `archivos` section: which file (and sheet, or JSON array) holds which
entity, and how to read the declared period. Column mapping comes in the next phase. A contract
is applied only if a person approved it (ADR-004).
"""

import re
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from lake.config import CONFIG_DIR, ConfigError, NonEmpty, StrictModel, load_yaml

CONTRACTS_DIR = CONFIG_DIR / "contracts"

Entity = Literal[
    "asociados",
    "recepciones",
    "liquidaciones",
    "despachos",
    "ventas_insumos",
    "stock_declarado",
    "catalogo_productos",
]
UNCLASSIFIED = "sin_clasificar"


class FileRule(StrictModel):
    """How to recognize one kind of file sent by the cooperative."""

    patron: NonEmpty  # regular expression, matched against the whole file name
    entidad: Entity | None = None  # CSV or JSON: the entity in the file
    hojas: dict[str, Entity] | None = None  # Excel: sheet name -> entity
    arreglo: str | None = None  # JSON: key of the array with the records
    formato_periodo: str | None = None  # strptime format for the named group `periodo`
    periodo_json: str | None = None  # JSON: dotted path to a date inside the envelope

    @model_validator(mode="after")
    def _consistent(self) -> "FileRule":
        if (self.entidad is None) == (self.hojas is None):
            raise ValueError("give exactly one of `entidad` (CSV/JSON) or `hojas` (Excel)")
        try:
            pattern = re.compile(self.patron)
        except re.error as exc:
            raise ValueError(f"`patron` is not a valid regular expression: {exc}") from exc
        if "periodo" in pattern.groupindex and self.formato_periodo is None:
            raise ValueError("group `periodo` needs `formato_periodo`")
        return self

    def matches(self, file_name: str) -> re.Match[str] | None:
        return re.fullmatch(self.patron, file_name)


class Contract(StrictModel):
    schema_version: Literal[1]
    cooperativa: NonEmpty
    nombre: NonEmpty
    estado: Literal["propuesto", "aprobado"]
    aprobado_por: str | None = None
    aprobado_el: date | None = None
    archivos: list[FileRule] = Field(min_length=1)

    @model_validator(mode="after")
    def _approval_recorded(self) -> "Contract":
        if self.estado == "aprobado" and (not self.aprobado_por or self.aprobado_el is None):
            raise ValueError("an approved contract needs `aprobado_por` and `aprobado_el`")
        return self

    def rule_for(self, file_name: str) -> tuple[FileRule, re.Match[str]] | None:
        for rule in self.archivos:
            match = rule.matches(file_name)
            if match is not None:
                return rule, match
        return None


def load_contract(cooperativa: str, contracts_dir: Path = CONTRACTS_DIR) -> Contract | None:
    """The approved contract of a cooperative, or None if it has none or it is not approved."""
    path = contracts_dir / f"{cooperativa}.yaml"
    if not path.exists():
        return None
    contract = load_yaml(path, Contract)
    if contract.cooperativa != cooperativa:
        raise ConfigError(
            f"{path.as_posix()}: cooperativa es {contract.cooperativa}, no {cooperativa}"
        )
    return contract if contract.estado == "aprobado" else None
