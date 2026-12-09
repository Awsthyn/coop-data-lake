"""Page 5 · Recorrido de un dato: one gold record back to the landing file it came from."""

import streamlit as st

from comun import PATHS, coop_label, coops, grain_label, pick, table
from lake.audit import SourceRef
from lake.dashboard import data, fmt


@st.cache_data
def _records(table_name: str, coop: str) -> list[data.Record]:
    return data.gold_records(PATHS, table_name, coop)


@st.cache_data
def _trace(ref: SourceRef) -> data.Trace:
    return data.trace(PATHS, ref)


def _label(table_name: str, r: data.Record) -> str:
    match table_name:
        case "hallazgos":
            return f"{r['id']} · {r['codigo_prueba']} · {str(r['descripcion'])[:90]}"
        case "stock_conciliacion":
            closing = fmt.day(r["fecha_cierre"])
            return f"Planta {r['planta']} · {grain_label(r['grano'])} · cierre {closing}"
        case "posicion_asociado":
            return (
                f"Asociado {r['asociado_id']} · {grain_label(r['grano'])} · campaña {r['campania']}"
            )
        case _:
            return f"Recepción {r['numero']} · CTG {r['ctg']} · {fmt.day(r['fecha'])}"


def _ref_label(ref: SourceRef) -> str:
    sheet = f", hoja «{ref.hoja}»" if ref.hoja else ""
    entity = data.ENTITY_LABELS.get(ref.entidad, ref.entidad)
    return f"{entity} · «{ref.archivo}»{sheet}, fila {ref.fila}"


def _shown(record: data.Record) -> list[dict[str, object]]:
    return [{"Columna": k, "Valor": fmt.value(v)} for k, v in record.items() if k != "linaje"]


st.title("Recorrido de un dato")
st.markdown(
    "Cada número del tablero se puede seguir hasta el archivo que mandó la cooperativa. Elegí un "
    "registro de **gold** y una de sus filas de origen: abajo está su camino **gold → silver → "
    "bronze → landing**. Ninguna capa pierde el linaje (lote, archivo y fila de origen), y un "
    "agregado o un hallazgo guarda la lista de todas las filas que lo explican."
)

c1, c2 = st.columns(2)
table_name = c1.selectbox(
    "Tabla de gold", list(data.GOLD_TABLES), format_func=lambda t: data.GOLD_TABLES[t]
)
coop = c2.selectbox("Cooperativa", coops(), format_func=coop_label)
records = _records(table_name, coop)
record = pick("Registro", records, lambda r: _label(table_name, r), key=f"rec-{table_name}")
if record is None:
    st.caption("Esa tabla no tiene registros de esa cooperativa.")
    st.stop()
refs = data.refs_of(record)
ref = pick(f"Fila de origen ({fmt.number(len(refs))} en total)", list(refs), _ref_label, key="ref")
if ref is None:
    st.stop()
trace = _trace(ref)

st.subheader("1 · Gold: el registro de auditoría")
st.caption(
    f"{data.GOLD_TABLES[table_name]} (data/gold/{table_name}.parquet). Su columna `linaje` "
    f"lista {fmt.number(len(refs))} filas de origen."
)
table(_shown(record))

st.subheader("2 · Silver: la fila en el formato común")
st.caption(
    f"data/silver/{ref.entidad}.parquet, ya validada: nombres, tipos y unidades comunes a todas "
    "las cooperativas. Un registro JSON con varios ítems da una fila por ítem."
)
if trace.silver:
    table([{k: fmt.value(v) for k, v in r.items()} for r in trace.silver])
else:
    st.warning("No se encontró la fila en silver.")

st.subheader("3 · Bronze: la fila tal como se leyó")
lote = trace.lote
if lote is not None:
    st.caption(
        f"Lote {lote['batch_id']} ({lote['parquet']}): todo como texto y con los nombres de "
        f"columna originales. Recibido el {fmt.day(lote['recibido_el'])}; estado "
        f"{lote['estado']}."
    )
if trace.bronze:
    table(trace.bronze)
else:
    st.warning("No se encontró la fila en bronze.")

st.subheader("4 · Landing: el archivo que mandó la cooperativa")
if trace.landing is not None and lote is not None:
    landing = trace.landing
    st.markdown(
        f"`data/landing/{landing.archivo}` · {landing.formato.upper()} · {landing.ubicacion} · "
        f"{fmt.number(lote['tamano_bytes'])} bytes · SHA-256 `{str(lote['hash'])[:16]}…`"
        + (f" · codificación {lote['codificacion']}" if lote["codificacion"] else "")
    )
    if landing.encabezado is not None:
        st.code(f"{landing.encabezado}\n{landing.original}", language=None, wrap_lines=True)
        st.caption(
            "Primera línea: el encabezado del archivo. Segunda: la fila original, sin tocar."
        )
    else:
        language = "json" if landing.formato == "json" else None
        st.code(landing.original, language=language, wrap_lines=True)
    st.caption(
        "Landing es inmutable: el archivo no se modifica ni se borra. Un reenvío corregido es un "
        "archivo nuevo que convive con el anterior."
    )
else:
    st.warning("No se encontró el lote en el catálogo.")
