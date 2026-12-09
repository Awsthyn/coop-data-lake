"""Page 6 · Incorporar una cooperativa: the AI's proposal next to the approved contract.

Read only: the public demo shows what happened when COOP-D joined; proposing, trying and
approving a contract are done with the CLI (`lake map-suggest`, `map-dry-run`, `map-approve`).
"""

import difflib
import re
from pathlib import Path

import streamlit as st

from comun import REPO_DIR
from lake.contracts import CONTRACTS_DIR
from lake.mapping.review import AI_ARCHIVE, MAPPINGS_LOG

ARCHIVED = re.compile(r"^(?P<coop>.+)\.v(?P<version>\d+)\.yaml$")


def _archived() -> list[tuple[str, int, Path]]:
    folder = CONTRACTS_DIR / AI_ARCHIVE
    found: list[tuple[str, int, Path]] = []
    for path in sorted(folder.glob("*.yaml")) if folder.is_dir() else []:
        if match := ARCHIVED.match(path.name):
            found.append((match["coop"], int(match["version"]), path))
    return found


def _relative(path: Path) -> str:
    return path.relative_to(REPO_DIR).as_posix()


st.title("Incorporar una cooperativa")
st.info(
    "Solo lectura en la demo pública. El asistente de mapeo se usa desde la línea de comandos: "
    "la IA propone, una persona prueba y corrige, y nada se aplica sin su aprobación.",
    icon="🔒",
)
st.markdown(
    "COOP-D llegó con un formato que el lago no conocía. El recorrido fue:\n\n"
    "1. `lake map-suggest COOP-D`: la IA recibió **solo los encabezados y 20 filas ficticias** "
    "de cada tabla (nunca el archivo completo) y propuso un contrato de ingesta.\n"
    "2. `lake map-dry-run COOP-D`: la propuesta se probó sobre bronze sin escribir nada, "
    "mostrando cuántas filas pasarían y cuántas irían a cuarentena.\n"
    "3. Una persona corrigió a mano lo que hacía falta.\n"
    '4. `lake map-approve COOP-D --by "Nombre"`: el contrato pasó a `config/mappings/` con '
    "quién lo aprobó, cuándo y su versión, y los cambios hechos a mano quedaron registrados."
)

archived = _archived()
if not archived:
    st.warning("No hay propuestas de la IA archivadas en config/mappings/historial/ia/.")
    st.stop()
coop, version, proposal_path = st.selectbox(
    "Contrato",
    archived,
    format_func=lambda item: f"{item[0]} · versión {item[1]}",
)
approved_path = CONTRACTS_DIR / f"{coop}.yaml"
proposal = proposal_path.read_text(encoding="utf-8")
approved = approved_path.read_text(encoding="utf-8") if approved_path.exists() else ""

left, right = st.columns(2)
with left:
    st.subheader("Propuesta de la IA")
    st.caption(f"{_relative(proposal_path)}, sin cambios")
    st.code(proposal, language="yaml", height=520)
with right:
    st.subheader("Contrato aprobado")
    st.caption(_relative(approved_path))
    st.code(approved or "(todavía no hay contrato aprobado)", language="yaml", height=520)

st.subheader("Qué cambió entre la propuesta y el contrato aprobado")
diff = "\n".join(
    difflib.unified_diff(
        proposal.splitlines(),
        approved.splitlines(),
        fromfile="propuesta de la IA",
        tofile="contrato aprobado",
        lineterm="",
        n=2,
    )
)
st.code(diff or "Sin diferencias.", language="diff", height=360)
st.caption(
    "El diff incluye lo que agrega la aprobación (estado, quién, cuándo, versión) y quita lo "
    "que solo sirve para revisar (confianza y comentarios de la IA). Los cambios de fondo "
    "están en el registro de abajo."
)

st.subheader("Registro de aprobaciones")
log = REPO_DIR / MAPPINGS_LOG
st.caption(_relative(log))
st.markdown(log.read_text(encoding="utf-8") if log.exists() else "Sin aprobaciones todavía.")
