"""Audit data lake dashboard (fictitious data): `uv run streamlit run app/Inicio.py`."""

import streamlit as st

from comun import banner, ensure_lake

st.set_page_config(
    page_title="Lago de auditoría · Federación Demo",
    page_icon="🌾",
    layout="wide",
)
banner()
ensure_lake()

navigation = st.navigation(
    [
        st.Page("paginas/resumen.py", title="Resumen", icon="📊", default=True),
        st.Page("paginas/cooperativa.py", title="Cooperativa", icon="🏢"),
        st.Page("paginas/hallazgos.py", title="Hallazgos", icon="🔎"),
        st.Page("paginas/stock.py", title="Stock", icon="🌾"),
        st.Page("paginas/recorrido.py", title="Recorrido de un dato", icon="🧭"),
        st.Page("paginas/incorporar.py", title="Incorporar una cooperativa", icon="🤝"),
        st.Page("paginas/como_funciona.py", title="Cómo funciona", icon="📘"),
    ]
)
navigation.run()
