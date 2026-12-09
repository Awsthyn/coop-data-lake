"""Onboarding tracker (config/onboarding.yaml): where each cooperative stands on its way in.

The states follow docs/onboarding/PROCEDIMIENTO.md in order. A cooperative has a date for every
state it already went through and none for the states ahead of it, and the dates never go back.
"""

from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from lake.config import CONFIG_DIR, NonEmpty, StrictModel, load_yaml

ONBOARDING_FILE = Path("onboarding.yaml")

State = Literal[
    "contactada",
    "pedido_enviado",
    "datos_recibidos",
    "contrato_aprobado",
    "en_lago",
    "auditada",
]
STATES: tuple[State, ...] = (
    "contactada",
    "pedido_enviado",
    "datos_recibidos",
    "contrato_aprobado",
    "en_lago",
    "auditada",
)
STATE_LABELS: dict[State, str] = {
    "contactada": "Contactada",
    "pedido_enviado": "Pedido enviado",
    "datos_recibidos": "Datos recibidos",
    "contrato_aprobado": "Contrato aprobado",
    "en_lago": "En el lago",
    "auditada": "Auditada",
}


class Dates(StrictModel):
    contactada: date | None = None
    pedido_enviado: date | None = None
    datos_recibidos: date | None = None
    contrato_aprobado: date | None = None
    en_lago: date | None = None
    auditada: date | None = None

    def of(self, state: State) -> date | None:
        return getattr(self, state)


class Tracked(StrictModel):
    cooperativa: NonEmpty
    estado: State
    fechas: Dates
    proximos_pasos: list[NonEmpty] = Field(min_length=1)

    @model_validator(mode="after")
    def _dates_follow_the_state(self) -> "Tracked":
        reached = STATES.index(self.estado)
        previous: date | None = None
        for index, state in enumerate(STATES):
            when = self.fechas.of(state)
            if index <= reached and when is None:
                raise ValueError(f"{self.cooperativa}: falta la fecha de '{state}'")
            if index > reached and when is not None:
                raise ValueError(
                    f"{self.cooperativa}: tiene fecha de '{state}' pero su estado es "
                    f"'{self.estado}'"
                )
            if when is not None and previous is not None and when < previous:
                raise ValueError(
                    f"{self.cooperativa}: la fecha de '{state}' es anterior a la previa"
                )
            previous = when or previous
        return self


class OnboardingConfig(StrictModel):
    schema_version: Literal[1]
    fuente: NonEmpty
    cooperativas: list[Tracked] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self) -> "OnboardingConfig":
        coops = [c.cooperativa for c in self.cooperativas]
        if len(coops) != len(set(coops)):
            raise ValueError("una cooperativa aparece más de una vez")
        return self


def load_onboarding(config_dir: Path = CONFIG_DIR) -> OnboardingConfig:
    return load_yaml(config_dir / ONBOARDING_FILE, OnboardingConfig)
