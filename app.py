import streamlit as st
import pandas as pd

from utils import HOY, fmt_mes_es

st.set_page_config(
    page_title="Monitor Macro Argentina",
    layout="wide",
    initial_sidebar_state="collapsed"
)

# Inicializar rango por defecto en memoria compartida
meses_disponibles = pd.date_range("2020-01-01", pd.Timestamp(HOY.year, HOY.month, 1), freq="MS").tolist()
default_ini = pd.Timestamp(2024, 1, 1) if pd.Timestamp(2024, 1, 1) in meses_disponibles else meses_disponibles[0]
default_fin = meses_disponibles[-1]

if "f_ini" not in st.session_state:
    st.session_state["f_ini"] = default_ini
if "f_fin" not in st.session_state:
    st.session_state["f_fin"] = default_fin
st.session_state["f_fin_limite"] = st.session_state["f_fin"] + pd.offsets.MonthEnd(0)

# Navegación horizontal superior (7 áreas macroeconómicas, sin barra lateral izquierda)
paginas = [
    st.Page("views/inicio.py", title="Inicio", default=True),
    st.Page("views/inflacion.py", title="Inflación"),
    st.Page("views/actividad.py", title="Actividad y Empleo"),
    st.Page("views/monetario.py", title="Monetario y BCRA"),
    st.Page("views/externo.py", title="Sector Externo"),
    st.Page("views/fiscal.py", title="Fiscal y Deuda"),
    st.Page("views/rem.py", title="Expectativas REM"),
]

try:
    pg = st.navigation(paginas, position="top")
except TypeError:
    pg = st.navigation(paginas)

# Barrita minimalista superior de controles (reemplaza por completo a la barra lateral)
col_sp, col_per, col_ref = st.columns([3.4, 1.4, 0.7])
with col_per:
    etq_rango = f"Período: {fmt_mes_es(st.session_state['f_ini'])} – {fmt_mes_es(st.session_state['f_fin'])}"
    with st.popover(etq_rango, use_container_width=True):
        f_ini_sel, f_fin_sel = st.select_slider(
            "Seleccioná el rango (Mes y Año):",
            options=meses_disponibles,
            value=(st.session_state["f_ini"], st.session_state["f_fin"]),
            format_func=fmt_mes_es
        )
        if f_ini_sel != st.session_state["f_ini"] or f_fin_sel != st.session_state["f_fin"]:
            st.session_state["f_ini"] = f_ini_sel
            st.session_state["f_fin"] = f_fin_sel
            st.session_state["f_fin_limite"] = f_fin_sel + pd.offsets.MonthEnd(0)
            st.rerun()

with col_ref:
    if st.button("Actualizar", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

pg.run()
