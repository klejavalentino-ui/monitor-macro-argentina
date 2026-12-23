import importlib
import os

import streamlit as st
import pandas as pd
import utils

# En Streamlit Cloud, un git push actualiza los archivos pero no reinicia el proceso Python,
# por lo que sys.modules["utils"] puede quedar con una versión anterior en memoria.
# Recargamos utils automáticamente una única vez cada vez que utils.py cambia en disco.
_utils_mtime = os.path.getmtime(utils.__file__)
if getattr(utils, "_LOADED_MTIME", None) != _utils_mtime or not hasattr(utils, "cargar_deuda_tesoro_mecon"):
    utils = importlib.reload(utils)
    utils._LOADED_MTIME = _utils_mtime

from utils import HOY, fmt_mes_es

st.set_page_config(
    page_title="Monitor Macro Argentina",
    layout="wide",
    initial_sidebar_state="collapsed"
)

# CSS editorial: centra el contenido simétricamente y deja espacio limpio debajo del menú superior
st.markdown(
    """
    <style>
        .stMainBlockContainer, .block-container {
            max-width: 1180px !important;
            margin-left: auto !important;
            margin-right: auto !important;
            padding-top: 4.6rem !important;
            padding-left: 2rem !important;
            padding-right: 2rem !important;
            padding-bottom: 3rem !important;
        }
        [data-testid="stHeader"] {
            background-color: #FFFFFF;
            border-bottom: 1px solid #E5E7EB;
        }
        [data-testid="stNavSectionHeader"], [data-testid="stTopNav"] {
            justify-content: center !important;
        }
    </style>
    """,
    unsafe_allow_html=True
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

# Navegación horizontal superior (7 áreas macroeconómicas)
paginas = [
    st.Page("views/inicio.py", title="Inicio", default=True),
    st.Page("views/inflacion.py", title="Inflación"),
    st.Page("views/actividad.py", title="Actividad y Empleo"),
    st.Page("views/monetario.py", title="Monetario y BCRA"),
    st.Page("views/externo.py", title="Comercio Exterior"),
    st.Page("views/fiscal.py", title="Fiscal y Deuda"),
    st.Page("views/rem.py", title="Expectativas REM"),
]

try:
    pg = st.navigation(paginas, position="top")
except TypeError:
    pg = st.navigation(paginas)

# Franja compacta y visible de filtro temporal debajo del menú superior
col_lbl, col_per, col_ref = st.columns([2.6, 1.5, 0.7], vertical_alignment="center")
with col_lbl:
    st.caption(
        f"Monitor Macroeconómico Argentina  ·  Corte seleccionado: "
        f"**{fmt_mes_es(st.session_state['f_ini'])} – {fmt_mes_es(st.session_state['f_fin'])}**"
    )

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
