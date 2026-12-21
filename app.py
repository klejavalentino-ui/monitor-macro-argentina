import io
import streamlit as st
import pandas as pd
import requests
import urllib3
import plotly.express as px

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

st.set_page_config(page_title="Monitor Macro Argentina", layout="wide")
st.title("Monitor de Inflación y Agregados Monetarios — Argentina")
st.caption("Fuentes: INDEC (datos.gob.ar) y BCRA (API Pública v4.0)")

# ------------------------------------------------------------------
# 1. EXTRACCIÓN CON CACHÉ (User-Agent + ID vigente del IPC)
# ------------------------------------------------------------------
@st.cache_data(ttl=3600)
def cargar_ipc():
    url = "https://apis.datos.gob.ar/series/api/series/"
    params = {"ids": "145.3_INGNACNAL_DICI_M_15", "format": "csv"}
    r = requests.get(url, params=params, headers=HEADERS, timeout=30)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text))
    df.columns = ["fecha", "ipc"]
    df["fecha"] = pd.to_datetime(df["fecha"])
    df["var_mensual"] = df["ipc"].pct_change() * 100
    df["var_interanual"] = df["ipc"].pct_change(12) * 100
    return df.dropna()

@st.cache_data(ttl=3600)
def cargar_bcra(id_var=15, desde="2023-01-01", hasta="2026-12-31"):
    url = f"https://api.bcra.gob.ar/estadisticas/v4.0/monetarias/{id_var}?desde={desde}&hasta={hasta}&limit=3000"
    r = requests.get(url, headers=HEADERS, verify=False, timeout=25)
    r.raise_for_status()
    detalle = r.json()["results"][0]["detalle"]
    df = pd.DataFrame(detalle)
    df["fecha"] = pd.to_datetime(df["fecha"])
    df["valor"] = pd.to_numeric(df["valor"], errors="coerce") / 1e6  # a billones de ARS
    df_m = df.set_index("fecha")["valor"].resample("MS").mean().reset_index()
    df_m["var_ia"] = df_m["valor"].pct_change(12) * 100
    return df_m

df_ipc = cargar_ipc()
df_bm = cargar_bcra(15)

# ------------------------------------------------------------------
# 2. FILTRO LATERAL DE FECHAS
# ------------------------------------------------------------------
anio_min = st.sidebar.slider("Mostrar desde el año:", 2020, 2026, 2024)
ipc_f = df_ipc[df_ipc["fecha"].dt.year >= anio_min]
bm_f = df_bm[df_bm["fecha"].dt.year >= anio_min]

# ------------------------------------------------------------------
# 3. PESTAÑAS DEL INFORME
# ------------------------------------------------------------------
tab1, tab2 = st.tabs(["Inflación (INDEC)", "Agregados Monetarios (BCRA)"])

with tab1:
    ult = ipc_f.iloc[-1]
    c1, c2, c3 = st.columns(3)
    c1.metric("Último mes publicado", ult["fecha"].strftime("%b %Y"))
    c2.metric("Inflación mensual", f"{ult['var_mensual']:.1f}%".replace(".", ","))
    c3.metric("Inflación interanual", f"{ult['var_interanual']:.1f}%".replace(".", ","))

    fig_ipc = px.bar(
        ipc_f, x="fecha", y="var_mensual",
        title="Inflación Mensual — IPC Nivel General (%)",
        labels={"fecha": "Mes", "var_mensual": "Var. mensual (%)"},
        color_discrete_sequence=["#2B5B6C"]
    )
    st.plotly_chart(fig_ipc, use_container_width=True)

with tab2:
    ult_bm = bm_f.dropna().iloc[-1]
    c1, c2 = st.columns(2)
    c1.metric("Base Monetaria (prom. mensual)", f"${ult_bm['valor']:.2f} bill.".replace(".", ","))
    c2.metric("Variación interanual", f"{ult_bm['var_ia']:.1f}%".replace(".", ","))

    fig_bm = px.line(
        bm_f.dropna(), x="fecha", y="var_ia",
        title="Base Monetaria — Variación Interanual (% i.a.)",
        labels={"fecha": "Mes", "var_ia": "Var. i.a. (%)"},
        color_discrete_sequence=["#C85A32"]
    )
    st.plotly_chart(fig_bm, use_container_width=True)
