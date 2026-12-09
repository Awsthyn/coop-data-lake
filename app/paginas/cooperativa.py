"""Page 2 · Cooperativa: quality dimensions, batches, quarantine and the quality report."""

import tempfile
from pathlib import Path

import streamlit as st

from comun import PATHS, bar_chart, batches, coop_label, coops, pick, quality, table
from lake.config import DIMENSIONS
from lake.dashboard import data, fmt
from lake.quality.report import ReportError, month_label, write_quality_report
from lake.quality.scores import CoopScore

DIMENSION_LABELS = {
    "completitud": "Completitud",
    "validez": "Validez",
    "unicidad": "Unicidad",
    "consistencia": "Consistencia",
    "oportunidad": "Oportunidad",
}
BATCH_STATES = {
    "procesado": "Procesado",
    "reemplazado": "Reemplazado por un reenvío",
    "con_errores": "No se pudo leer",
    "recibido": "Recibido",
}


@st.cache_data
def _scores(coop: str) -> tuple[CoopScore | None, list[data.Record]]:
    return data.coop_score(PATHS, coop, quality()), data.batch_scores(PATHS, coop)


@st.cache_data
def _quarantine(coop: str) -> list[data.Record]:
    return data.quarantine(PATHS, coop)


@st.cache_data
def _duplicates() -> list[data.Record]:
    return data.omitted_duplicates(PATHS)


@st.cache_data
def _report(coop: str, periodo: str) -> tuple[str, bytes, str, bytes]:
    """The quality report for the cooperative, written to a temporary folder."""
    with tempfile.TemporaryDirectory(prefix="calidad-") as tmp:
        report = write_quality_report(PATHS, coop, quality(), Path(tmp), periodo)
        return (
            report.markdown.name,
            report.markdown.read_bytes(),
            report.excel.name,
            report.excel.read_bytes(),
        )


st.title("Cooperativa")
coop = pick("Cooperativa", coops(), coop_label, key="coop")
if coop is None:
    st.warning("Todavía no hay cooperativas en el lago.")
    st.stop()

score, by_batch = _scores(coop)
umbral = quality().umbral_puntaje

st.subheader("Calidad del dato")
if score is None:
    st.warning(f"{coop} no tiene puntajes de calidad: no tiene un contrato aprobado.")
else:
    estado = "aprueba" if score.aprobada else "no llega al umbral"
    st.markdown(
        f"**Puntaje: {fmt.score(score.puntaje)}** ({estado}; umbral "
        f"{fmt.percent(umbral, 0)}) · {fmt.number(score.filas)} filas en "
        f"{fmt.number(score.lotes)} lotes · {fmt.number(score.filas_cuarentena)} en cuarentena"
    )
    columns = st.columns(len(DIMENSIONS))
    for column, dimension in zip(columns, DIMENSIONS, strict=True):
        column.metric(DIMENSION_LABELS[dimension], fmt.score(score.dimensiones[dimension]))
    bar_chart(
        [
            {
                "Dimensión": DIMENSION_LABELS[d],
                "Puntaje (%)": round(100 * (score.dimensiones[d] or 0), 1),
            }
            for d in DIMENSIONS
        ],
        x="Dimensión",
        y="Puntaje (%)",
        color="#5b7083",
        horizontal=True,
        sort=False,
        height=240,
    )
    st.caption(
        "Completitud: columnas obligatorias con valor. Validez: valores con el tipo y el rango "
        "del formato común. Unicidad: filas sin duplicar. Consistencia: reglas entre columnas "
        "(por ejemplo, bruto - tara = neto). Oportunidad: días entre el cierre del período y "
        "el envío (config/quality.yaml)."
    )

st.subheader("Lotes recibidos")
mine = [b for b in batches() if b["cooperativa"] == coop]
scores_by_batch = {str(r["_batch_id"]): r for r in by_batch}
table(
    [
        {
            "Lote": b["batch_id"],
            "Archivo": b["nombre"],
            "Hoja o arreglo": b["hoja"] or "-",
            "Entidad": data.ENTITY_LABELS.get(str(b["entidad"]), str(b["entidad"])),
            "Período": b["periodo_declarado"] or "-",
            "Recibido": fmt.day(b["recibido_el"]),
            "Estado": BATCH_STATES.get(str(b["estado"]), str(b["estado"])),
            "Reemplaza a": b["reemplaza_a"] or "-",
            "Filas": fmt.number(b["filas"]),
            "Puntaje": fmt.score(scores_by_batch[str(b["batch_id"])]["puntaje"])
            if str(b["batch_id"]) in scores_by_batch
            else "-",
        }
        for b in mine
    ],
    right=("Filas", "Puntaje"),
)
replaced = [b for b in mine if b["estado"] == "reemplazado"]
if replaced:
    st.caption(
        f"{fmt.number(len(replaced))} lotes quedaron reemplazados por un reenvío corregido: "
        "siguen en landing y bronze, pero silver y gold usan la última versión."
    )

duplicates = [d for d in _duplicates() if d["cooperativa"] == coop]
st.markdown("**Duplicados omitidos** (archivos recibidos de nuevo con el mismo contenido)")
if duplicates:
    table(
        [
            {
                "Archivo": d["archivo"],
                "Recibido": fmt.day(d["recibido_el"]),
                "Igual al lote": d["duplicado_de"],
            }
            for d in duplicates
        ]
    )
else:
    st.caption("Ninguno.")

st.subheader("Filas en cuarentena")
rows = _quarantine(coop)
if rows:
    table(
        [
            {
                "Entidad": data.ENTITY_LABELS.get(str(r["entidad"]), str(r["entidad"])),
                "Archivo": r["_source_file"],
                "Hoja": r["_source_sheet"] or "-",
                "Fila": r["_source_row"],
                "Motivo": r["motivo"],
                "Columna": r["columna_origen"] or r["columna"] or "-",
                "Valor recibido": r["valor_recibido"] if r["valor_recibido"] is not None else "-",
                "Fila como llegó": r["fila_origen"],
            }
            for r in rows
        ]
    )
    st.caption(
        "Estas filas no entran a silver ni a ninguna prueba de auditoría: se le devuelven a la "
        "cooperativa para que las corrija."
    )
else:
    st.caption("Ninguna.")

st.subheader("Reporte de calidad para la cooperativa")
periods = sorted({str(r["periodo_declarado"]) for r in by_batch if r["periodo_declarado"]})
periodo = pick("Período", periods[::-1], month_label, key="periodo")
if periodo is None:
    st.caption("No hay períodos con datos de calidad.")
else:
    try:
        md_name, md_bytes, xlsx_name, xlsx_bytes = _report(coop, periodo)
    except ReportError as exc:
        st.warning(str(exc))
    else:
        left, right = st.columns(2)
        left.download_button(
            "Descargar el reporte (Markdown)", md_bytes, md_name, "text/markdown", key="md"
        )
        right.download_button(
            "Descargar las filas a corregir (Excel)",
            xlsx_bytes,
            xlsx_name,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="xlsx",
        )
        with st.expander("Ver el reporte"):
            st.markdown(md_bytes.decode("utf-8"))
