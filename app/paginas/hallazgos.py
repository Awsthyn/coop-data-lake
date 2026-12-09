"""Page 3 · Hallazgos: filterable findings, the detail of one and its evidence from bronze."""

import streamlit as st

from comun import PATHS, SEVERITY_LABELS, coop_label, findings, pick, table
from lake.audit import SEVERITIES
from lake.audit.catalog import TEXTS
from lake.dashboard import data, fmt

EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@st.cache_data
def _evidence(finding_id: str) -> list[data.Evidence]:
    return data.evidence(PATHS, data.finding_sources(PATHS, finding_id))


st.title("Hallazgos de auditoría")
everything = findings()
if not everything:
    st.warning("Todavía no hay hallazgos: el lago no tiene gold/hallazgos.parquet.")
    st.stop()

tests = sorted({(str(f["codigo_prueba"]), str(f["prueba"])) for f in everything})
c1, c2, c3 = st.columns(3)
chosen_coops = c1.multiselect(
    "Cooperativa",
    sorted({str(f["cooperativa_id"]) for f in everything}),
    format_func=coop_label,
    placeholder="Todas",
)
chosen_tests = c2.multiselect(
    "Prueba",
    [code for code, _ in tests],
    format_func=lambda code: f"{code} · {dict(tests)[code]}",
    placeholder="Todas",
)
chosen_severities = c3.multiselect(
    "Severidad",
    list(SEVERITIES),
    format_func=lambda s: SEVERITY_LABELS[s],
    placeholder="Todas",
)
rows = data.sort_findings(
    [
        f
        for f in everything
        if (not chosen_coops or f["cooperativa_id"] in chosen_coops)
        and (not chosen_tests or f["codigo_prueba"] in chosen_tests)
        and (not chosen_severities or f["severidad"] in chosen_severities)
    ]
)

total_kg = sum(int(str(r["kg_involucrados"] or 0)) for r in rows)
total_ars = sum(float(str(r["monto_ars"] or 0)) for r in rows)
st.markdown(f"**{fmt.number(len(rows))} hallazgos** · {fmt.kg(total_kg)} · {fmt.ars(total_ars)}")
table(
    [
        {
            "Id": r["id"],
            "Cooperativa": r["cooperativa_id"],
            "Prueba": f"{r['codigo_prueba']} · {r['prueba']}",
            "Severidad": SEVERITY_LABELS.get(str(r["severidad"]), str(r["severidad"])),
            "Estado": r["estado"],
            "Período": r["periodo"] or "-",
            "Kilos": fmt.kg(r["kg_involucrados"]),
            "Monto": fmt.ars(r["monto_ars"]),
            "Filas de origen": fmt.number(r["filas_origen"]),
            "Descripción": r["descripcion"],
        }
        for r in rows
    ],
    right=("Kilos", "Monto", "Filas de origen"),
)
st.download_button(
    "Descargar la tabla filtrada (Excel)",
    data.findings_excel(rows),
    "hallazgos.xlsx",
    EXCEL,
    disabled=not rows,
)

st.divider()
st.subheader("Detalle de un hallazgo")
by_id = {str(r["id"]): r for r in rows}
chosen = pick(
    "Hallazgo",
    list(by_id),
    lambda i: (
        f"{i} · {by_id[i]['cooperativa_id']} · {by_id[i]['codigo_prueba']} · {by_id[i]['prueba']}"
    ),
    key="hallazgo",
)
if chosen is None:
    st.caption("No hay hallazgos con esos filtros.")
    st.stop()

finding = by_id[chosen]
texts = TEXTS.get(str(finding["codigo_prueba"]))
st.markdown(
    f"#### {finding['codigo_prueba']} · {finding['prueba']}\n"
    f"`{finding['id']}` · {coop_label(str(finding['cooperativa_id']))} · severidad "
    f"**{finding['severidad']}** · estado **{finding['estado']}** · período "
    f"{finding['periodo'] or '-'}"
)
st.markdown(f"**Observación.** {finding['descripcion']}.")
impact = [
    part
    for part in (
        fmt.kg(finding["kg_involucrados"]) if finding["kg_involucrados"] is not None else "",
        fmt.ars(finding["monto_ars"]) if finding["monto_ars"] is not None else "",
    )
    if part
]
if texts is not None:
    st.markdown(
        f"**Impacto.** {' y '.join(impact) or 'Sin impacto económico directo medible'}"
        + (f" ({texts.impacto})." if impact else ".")
    )
    st.markdown(f"**Riesgo.** {texts.riesgo}")
    st.markdown(f"**Pedido a la cooperativa.** {texts.pedido}")

st.markdown("**Evidencia: las filas de origen como las mandó la cooperativa (desde bronze)**")
for block in _evidence(chosen):
    where = f"«{block.archivo}»" + (f", hoja «{block.hoja}»" if block.hoja else "")
    label = data.ENTITY_LABELS.get(block.entidad, block.entidad)
    rows_text = fmt.number(len(block.filas))
    st.markdown(f"{label} · {where} · lote {block.lote} · {rows_text} filas")
    table(block.filas, height=min(400, 38 + 35 * len(block.filas)))
st.caption(
    "«Fila» es la línea del CSV (el encabezado es la 1), la fila de la planilla o la posición "
    "del registro en el JSON. Las planillas se guardan en bronze con columnas por letra; al "
    "lado va el nombre del encabezado de la planilla."
)
