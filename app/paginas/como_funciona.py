"""Page 7 · Cómo funciona: the layers in plain words and links to the catalog and the evals."""

import streamlit as st

from comun import REPO_DIR, REPO_URL

LAYERS = """
digraph capas {
    rankdir=TB;
    nodesep=0.5;
    bgcolor="transparent";
    node [shape=box, style="rounded,filled", fillcolor="#eef1f4", color="#5b7083",
          fontname="Helvetica", fontsize=16, margin="0.25,0.12"];
    edge [color="#5b7083", fontname="Helvetica", fontsize=13];
    coops [label="Cooperativas\\nCSV, planillas Excel, JSON", fillcolor="#ffffff"];
    landing [label="Landing\\nel archivo tal cual llegó\\n(nunca se modifica)"];
    bronze [label="Bronze\\nel contenido crudo\\n+ lote, archivo y fila"];
    silver [label="Silver\\nformato común validado"];
    cuarentena [label="Cuarentena\\nfilas mal formadas\\ncon su motivo", fillcolor="#f6ecec",
                color="#9b3b3b"];
    gold [label="Gold\\nmodelos de auditoría\\ny hallazgos con evidencia"];
    tablero [label="Tablero e informes", fillcolor="#ffffff"];
    coops -> landing [label="envío"];
    landing -> bronze [label="lake ingest"];
    bronze -> silver [label="lake build\\n(contrato YAML)"];
    bronze -> cuarentena [label="no valida"];
    silver -> gold [label="lake audit\\n(8 pruebas en SQL)"];
    gold -> tablero;
    cuarentena -> tablero [label="reporte de calidad", style=dashed];
}
"""

st.title("Cómo funciona")
st.markdown(
    "La federación recibe todos los meses los datos de cooperativas que usan sistemas "
    "distintos. El lago los junta sin perder de dónde salió cada número, separa los errores de "
    "carga de los hallazgos de auditoría y deja todo listo para revisar con la cooperativa."
)
st.graphviz_chart(LAYERS)  # pyright: ignore[reportUnknownMemberType]

st.markdown(
    """
**Landing.** El archivo queda guardado tal como llegó, byte por byte. Si la cooperativa manda
una versión corregida, es un archivo nuevo que convive con el anterior; si manda el mismo
archivo dos veces, el segundo se registra como duplicado y no se procesa.

**Bronze.** El contenido del archivo, todo como texto y con los nombres de columna originales,
más los datos del lote: qué cooperativa lo mandó, cuándo, su huella (hash) y el número de fila
de origen de cada registro.

**Silver.** Cada cooperativa tiene un contrato (un archivo YAML) que dice cómo pasar sus
columnas al formato común: nombres, fechas, decimales, unidades y códigos de grano. Las filas que
no cumplen el formato común van a **cuarentena** con su motivo; nunca se descartan en silencio.

**Gold.** Con las filas bien formadas se arman los modelos de auditoría (conciliación de stock,
posición de cada asociado, merma recalculada) y corren las ocho pruebas. Cada hallazgo guarda la
lista de **todas** las filas de origen que lo explican: se puede seguir hasta el archivo y la
fila (ver *Recorrido de un dato*).

**Dos cosas distintas.** Un error de carga (una fecha imposible, un número ilegible) es un
problema de **calidad del dato** y se le devuelve a la cooperativa. Un **hallazgo de
auditoría** sale solo de registros bien formados: es un indicio para revisar, no una
conclusión.

**La IA, con límites.** Para una cooperativa nueva, la IA propone el contrato de ingesta
mirando solo los encabezados y una muestra de filas ficticias. Ningún contrato se aplica sin
la aprobación de una persona (ver *Incorporar una cooperativa*). Las pruebas de auditoría no
usan IA.
"""
)

st.subheader("Para leer más")
links = (
    ("Catálogo de pruebas de auditoría", "docs/PRUEBAS-DE-AUDITORIA.md",
     "qué controla cada prueba, con qué datos, su tolerancia y sus falsos positivos"),
    ("Resultados de las evaluaciones", "evals/RESULTS.md",
     "las pruebas contra los errores plantados (recall y falsos positivos) y el asistente de "
     "mapeo contra los contratos hechos a mano"),
    ("Decisiones de diseño", "docs/DECISIONS.md", "por qué el lago está armado así"),
    ("Datos ficticios", "docs/DATOS-FICTICIOS.md", "cómo se generan y qué errores se plantan"),
)  # fmt: skip
for title, path, what in links:
    st.markdown(f"- [{title}]({REPO_URL}/{path}): {what}.")

for title, path, _ in links[:2]:
    with st.expander(f"{title} ({path})"):
        st.markdown((REPO_DIR / path).read_text(encoding="utf-8"))
