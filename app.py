import streamlit as st
import pandas as pd

from utils import HOY, fmt_ar, fmt_mes_es, cargar_tc_mayorista

# Configuración general (se define una única vez en el enrutador)
st.set_page_config(
    page_title="Monitor Macro Argentina",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ------------------------------------------------------------------
# BARRA LATERAL GLOBAL (COMPARTIDA POR TODAS LAS SECCIONES)
# ------------------------------------------------------------------
with st.sidebar:
    st.markdown("### Monitor Macro Argentina")
    st.caption("Panel de coyuntura con fuentes oficiales en vivo")
    st.markdown("---")
    st.markdown("**Período de análisis**")

    meses_disponibles = pd.date_range("2020-01-01", pd.Timestamp(HOY.year, HOY.month, 1), freq="MS").tolist()
    default_ini = pd.Timestamp(2024, 1, 1) if pd.Timestamp(2024, 1, 1) in meses_disponibles else meses_disponibles[0]
    default_fin = meses_disponibles[-1]

    f_ini, f_fin = st.select_slider(
        "Rango (Mes y Año):",
        options=meses_disponibles,
        value=(default_ini, default_fin),
        format_func=fmt_mes_es
    )
    st.session_state["f_ini"] = f_ini
    st.session_state["f_fin_limite"] = f_fin + pd.offsets.MonthEnd(0)

    st.markdown("---")
    _, ult_tc = cargar_tc_mayorista()
    st.metric("TC Mayorista (A 3500)", f"${fmt_ar(ult_tc, 2)}")

    if st.button("Actualizar datos oficiales", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

    st.markdown("---")
    st.caption("Elaborado por Valentino Kleja | Datos públicos: INDEC, BCRA y MECON.")

# ------------------------------------------------------------------
# NAVEGACIÓN HORIZONTAL SUPERIOR (6 ÁREAS MACROECONÓMICAS)
# ------------------------------------------------------------------
paginas = [
    st.Page("views/inicio.py", title="Inicio", default=True),
    st.Page("views/inflacion.py", title="Inflación"),
    st.Page("views/actividad.py", title="Actividad"),
    st.Page("views/monetario.py", title="Monetario y BCRA"),
    st.Page("views/externo.py", title="Sector Externo"),
    st.Page("views/fiscal.py", title="Fiscal y Deuda"),
]

try:
    pg = st.navigation(paginas, position="top")
except TypeError:
    pg = st.navigation(paginas)

pg.run()
