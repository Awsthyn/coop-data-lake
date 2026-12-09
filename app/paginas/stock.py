"""Page 4 · Stock: reconciliation by cooperative, plant and grain; differences out of tolerance."""

import streamlit as st

from comun import PATHS, bar_chart, coop_label, coops, grain_label, settings, table
from lake.dashboard import data, fmt
from lake.quality.report import month_label

OUT = "🔴 Fuera de tolerancia"
OUT_SERIES = "Fuera de tolerancia"
IN = "Dentro de tolerancia"


@st.cache_data
def _stock() -> list[data.Record]:
    return data.stock(PATHS)


def _pct(row: data.Record) -> float:
    return round(float(str(row["diferencia_pct"] or 0)), 2)


def _month(periodo: object) -> str:
    """'2026-05' -> '05/2026', short enough for a chart label."""
    year, month = str(periodo).split("-")
    return f"{month}/{year}"


def _plant(value: object) -> str:
    text = str(value)
    return text if text.lower().startswith("planta") else f"Planta {text}"


st.title("Conciliación de stock")
aud08 = settings().audit.pruebas.aud_08
st.markdown(
    "Por planta, grano y período: **stock inicial** (el cierre declarado del período anterior) "
    "**+ recepciones netas - despachos = stock teórico**, contra el **stock declarado** al "
    f"cierre. Una diferencia queda fuera de tolerancia cuando supera el "
    f"{fmt.number(aud08.tolerancia_pct, 1)} % del stock teórico **y** los "
    f"{fmt.kg(aud08.tolerancia_kg)} (AUD-08, config/audit.yaml); esas filas son hallazgos."
)

rows = _stock()
c1, c2, c3 = st.columns(3)
coop = c1.selectbox("Cooperativa", coops(), format_func=coop_label)
mine = [r for r in rows if r["cooperativa_id"] == coop]
plants = sorted({str(r["planta"]) for r in mine})
grains = sorted({str(r["grano"]) for r in mine})
chosen_plants = c2.multiselect("Planta", plants, format_func=_plant, placeholder="Todas")
chosen_grains = c3.multiselect("Grano", grains, format_func=grain_label, placeholder="Todos")
shown = [
    r
    for r in mine
    if (not chosen_plants or r["planta"] in chosen_plants)
    and (not chosen_grains or r["grano"] in chosen_grains)
]
out = [r for r in shown if r["fuera_de_tolerancia"]]

if out:
    what = "diferencia" if len(out) == 1 else "diferencias"
    st.error(f"{fmt.number(len(out))} {what} fuera de tolerancia en la selección.")
else:
    st.success("Ninguna diferencia fuera de tolerancia en la selección.")

table(
    [
        {
            "Control": OUT if r["fuera_de_tolerancia"] else IN,
            "Período": month_label(str(r["periodo"])),
            "Planta": _plant(r["planta"]),
            "Grano": grain_label(r["grano"]),
            "Desde": fmt.day(r["fecha_desde"]),
            "Cierre": fmt.day(r["fecha_cierre"]),
            "Stock inicial": fmt.kg(r["stock_inicial_kg"]),
            "+ Recepciones netas": fmt.kg(r["recepciones_netas_kg"]),
            "- Despachos": fmt.kg(r["despachos_kg"]),
            "= Stock teórico": fmt.kg(r["stock_teorico_kg"]),
            "Stock declarado": fmt.kg(r["stock_declarado_kg"]),
            "Diferencia": fmt.kg(r["diferencia_kg"]),
            "Diferencia %": fmt.points(r["diferencia_pct"], 2),
            "Hallazgo": r["hallazgo"] or "-",
        }
        for r in sorted(shown, key=lambda r: (not r["fuera_de_tolerancia"], str(r["periodo"])))
    ],
    right=(
        "Stock inicial",
        "+ Recepciones netas",
        "- Despachos",
        "= Stock teórico",
        "Stock declarado",
        "Diferencia",
        "Diferencia %",
    ),
)
st.caption(
    "Las filas fuera de tolerancia van primero. El detalle y la evidencia de cada una están en "
    "la página Hallazgos (prueba AUD-08), con su id."
)

st.subheader("Diferencia en % del stock teórico")
st.caption("Planta · grano · período. Negativo: falta grano respecto del teórico.")
bar_chart(
    [
        {
            "Planta y grano": f"{r['planta']} · {grain_label(r['grano'])} · {_month(r['periodo'])}",
            IN: 0.0 if r["fuera_de_tolerancia"] else _pct(r),
            OUT_SERIES: _pct(r) if r["fuera_de_tolerancia"] else 0.0,
        }
        for r in shown
    ],
    x="Planta y grano",
    y=[IN, OUT_SERIES],
    color=["#7d8b99", "#9b3b3b"],
    stack=True,
    horizontal=True,
    sort=False,
    x_label="Planta y grano",
    y_label="Diferencia (%)",
)
