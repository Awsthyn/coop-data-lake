"""Page 1 · Resumen: the cooperatives in the lake, quality and open findings."""

import streamlit as st

from comun import LIGHTS, SEVERITY_COLORS, SEVERITY_LABELS, bar_chart, overview, quality, table
from lake.audit import SEVERITIES
from lake.dashboard import fmt

st.title("Resumen del lago")
rows = overview()
umbral = quality().umbral_puntaje

open_total = sum(sum(o.abiertos.values()) for o in rows)
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Cooperativas en el lago", fmt.number(len(rows)))
c2.metric("Lotes recibidos", fmt.number(sum(o.lotes for o in rows)))
c3.metric("Hallazgos abiertos", fmt.number(open_total))
c4.metric("Kilos involucrados", fmt.kg(sum(o.kg for o in rows)))
c5.metric(
    "Monto involucrado",
    fmt.ars_compact(sum(o.monto for o in rows)),
    help="M = millones de pesos.",
)

st.subheader("Una fila por cooperativa")
table(
    [
        {
            "Semáforo": LIGHTS[o.semaforo],
            "Cooperativa": o.cooperativa,
            "Nombre": o.nombre,
            "Último lote recibido": f"{fmt.day(o.ultimo_lote)} · {o.ultimo_archivo or '-'}",
            "Puntaje de calidad": fmt.score(o.puntaje),
            **{
                f"Abiertos {SEVERITY_LABELS[s].lower()}": fmt.number(o.abiertos[s])
                for s in SEVERITIES
            },
            "Kilos involucrados": fmt.kg(o.kg),
            "Monto involucrado": fmt.ars(o.monto),
        }
        for o in rows
    ],
    right=(
        "Puntaje de calidad",
        *(f"Abiertos {SEVERITY_LABELS[s].lower()}" for s in SEVERITIES),
        "Kilos involucrados",
        "Monto involucrado",
    ),
)
st.caption(
    f"Semáforo: 🔴 rojo si la cooperativa tiene un hallazgo abierto de severidad alta o su "
    f"puntaje de calidad está por debajo del umbral ({fmt.percent(umbral, 0)}, "
    "config/quality.yaml); 🟡 amarillo si tiene otros hallazgos abiertos; 🟢 verde si no tiene "
    "nada abierto. Kilos y montos suman lo que involucran los hallazgos abiertos (ver la "
    "página Hallazgos para el detalle de cada uno)."
)

st.subheader("Hallazgos abiertos por cooperativa y severidad")
labels = [SEVERITY_LABELS[s] for s in SEVERITIES]
bar_chart(
    [
        {"Cooperativa": o.cooperativa, **{SEVERITY_LABELS[s]: o.abiertos[s] for s in SEVERITIES}}
        for o in rows
    ],
    x="Cooperativa",
    y=labels,
    color=list(SEVERITY_COLORS),
    stack=True,
    x_label="Cooperativa",
    y_label="Hallazgos abiertos",
)
st.subheader("Puntaje de calidad por cooperativa")
bar_chart(
    [{"Cooperativa": o.cooperativa, "Puntaje (%)": round(100 * (o.puntaje or 0), 1)} for o in rows],
    x="Cooperativa",
    y="Puntaje (%)",
    color="#5b7083",
    x_label="Cooperativa",
    y_label="Puntaje de calidad (%)",
)
st.caption(f"Umbral de calidad: {fmt.percent(umbral, 0)}.")
