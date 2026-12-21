import io
import unicodedata
import streamlit as st
import pandas as pd
import requests
import urllib3
import plotly.express as px
import plotly.graph_objects as go

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
BASE_BCRA = "https://api.bcra.gob.ar/estadisticas/v4.0/monetarias"

st.set_page_config(page_title="Monitor Macro Argentina", layout="wide")
st.title("Monitor Macroeconómico — Argentina")
st.caption("Fuentes: INDEC, MECON (datos.gob.ar) y BCRA (API Pública v4.0)")

# ------------------------------------------------------------------
# UTILIDADES Y EXTRACCIÓN CON CACHÉ
# ------------------------------------------------------------------
def norm(txt):
    if pd.isna(txt):
        return ""
    s = unicodedata.normalize("NFKD", str(txt)).encode("ascii", "ignore").decode("ascii")
    return " ".join(s.lower().strip().split())

def fmt_ar(val, dec=1):
    return f"{val:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")

@st.cache_data(ttl=3600)
def cargar_datos_gob(ids_str, start_date="2017-01-01"):
    url = "https://apis.datos.gob.ar/series/api/series/"
    params = {"ids": ids_str, "start_date": start_date, "limit": 1000, "format": "csv"}
    r = requests.get(url, params=params, headers=HEADERS, timeout=30)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text))
    df.iloc[:, 0] = pd.to_datetime(df.iloc[:, 0])
    return df

@st.cache_data(ttl=7200)
def cargar_catalogo_bcra():
    catalogo, offset, limit = [], 0, 1000
    while True:
        r = requests.get(f"{BASE_BCRA}?limit={limit}&offset={offset}", headers=HEADERS, verify=False, timeout=25)
        r.raise_for_status()
        js = r.json()
        bloque = js.get("results", [])
        if not bloque:
            break
        catalogo.extend(bloque)
        total = (js.get("metadata", {}).get("resultset", {}) or {}).get("count", 0)
        offset += len(bloque)
        if offset >= total:
            break
    df = pd.DataFrame(catalogo)
    df["_d"] = df["descripcion"].apply(norm)
    return df

@st.cache_data(ttl=3600)
def cargar_bcra_serie(id_var, desde="2020-01-01", hasta="2026-12-31"):
    url = f"{BASE_BCRA}/{id_var}?desde={desde}&hasta={hasta}&limit=3000"
    r = requests.get(url, headers=HEADERS, verify=False, timeout=25)
    r.raise_for_status()
    res = r.json().get("results", [])
    if not res:
        return pd.DataFrame(columns=["fecha", "valor"])
    df = pd.DataFrame(res[0].get("detalle", []))
    df["fecha"] = pd.to_datetime(df["fecha"])
    df["valor"] = pd.to_numeric(df["valor"], errors="coerce")
    return df.sort_values("fecha").dropna()

# ------------------------------------------------------------------
# FILTRO LATERAL GLOBAL (RANGO DE AÑOS)
# ------------------------------------------------------------------
st.sidebar.header("Filtros globales")
rango_anios = st.sidebar.slider("Rango de años:", 2020, 2026, (2024, 2026))
a_ini, a_fin = rango_anios

# ------------------------------------------------------------------
# 5 PESTAÑAS DEL TABLERO
# ------------------------------------------------------------------
tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "Inflación (INDEC)",
    "Agregados Monetarios",
    "Balance BCRA y Reservas",
    "Tipo de Cambio y Bandas",
    "Situación Fiscal"
])

# ==================== PESTAÑA 1: INFLACIÓN ====================
with tab1:
    try:
        df_ipc = cargar_datos_gob("145.3_INGNACNAL_DICI_M_15", start_date="2016-12-01")
        df_ipc.columns = ["fecha", "ipc"]
        df_ipc["var_mensual"] = df_ipc["ipc"].pct_change() * 100
        df_ipc["var_interanual"] = df_ipc["ipc"].pct_change(12) * 100
        df_ipc["mm3"] = df_ipc["var_mensual"].rolling(3).mean()

        ipc_f = df_ipc[(df_ipc["fecha"].dt.year >= a_ini) & (df_ipc["fecha"].dt.year <= a_fin)].dropna(subset=["var_mensual"])

        if ipc_f.empty:
            st.warning("No hay datos de IPC para el rango seleccionado.")
        else:
            ult = ipc_f.iloc[-1]
            c1, c2, c3 = st.columns(3)
            c1.metric("Último mes publicado", ult["fecha"].strftime("%b %Y"))
            c2.metric("Inflación mensual", f"{fmt_ar(ult['var_mensual'])}%")
            c3.metric("Inflación interanual", f"{fmt_ar(ult['var_interanual'])}%")

            fig_ipc = go.Figure()
            fig_ipc.add_trace(go.Bar(
                x=ipc_f["fecha"], y=ipc_f["var_mensual"],
                name="Var. mensual (%)", marker_color="#2B5B6C"
            ))
            fig_ipc.add_trace(go.Scatter(
                x=ipc_f["fecha"], y=ipc_f["mm3"],
                name="Media móvil 3M", line=dict(color="#C85A32", width=2.5)
            ))
            fig_ipc.update_layout(
                title="IPC Nivel General — Variación Mensual y Media Móvil 3M (%)",
                xaxis_title="Mes", yaxis_title="Porcentaje (%)", hovermode="x unified"
            )
            st.plotly_chart(fig_ipc, use_container_width=True)
    except Exception as e:
        st.error(f"Error al cargar IPC desde datos.gob.ar: {e}")

# ==================== PESTAÑA 2: AGREGADOS MONETARIOS ====================
with tab2:
    try:
        vista_ag = st.radio(
            "Expresión de las series:",
            ["Nominal (Billones ARS)", "Variación Interanual (% i.a.)"],
            horizontal=True
        )
        series_map = {"Base Monetaria": 15, "M1 (Pesos)": 1232, "M2 (Pesos)": 1233}
        dfs_ag = {}
        for nombre, iv in series_map.items():
            s = cargar_bcra_serie(iv, desde="2020-01-01")
            s_m = s.set_index("fecha")["valor"].resample("MS").mean() / 1e6  # a billones
            dfs_ag[nombre] = s_m

        df_ag = pd.DataFrame(dfs_ag).dropna()
        df_ag_ia = df_ag.pct_change(12) * 100
        df_ag["Multiplicador (M2/BM)"] = df_ag["M2 (Pesos)"] / df_ag["Base Monetaria"]

        ag_f = df_ag[(df_ag.index.year >= a_ini) & (df_ag.index.year <= a_fin)]
        ag_ia_f = df_ag_ia[(df_ag_ia.index.year >= a_ini) & (df_ag_ia.index.year <= a_fin)].dropna()

        ult = df_ag.iloc[-1]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Base Monetaria", f"${fmt_ar(ult['Base Monetaria'], 2)} bill.")
        c2.metric("M1 (Pesos)", f"${fmt_ar(ult['M1 (Pesos)'], 2)} bill.")
        c3.metric("M2 (Pesos)", f"${fmt_ar(ult['M2 (Pesos)'], 2)} bill.")
        c4.metric("Multiplicador M2/BM", f"{fmt_ar(ult['Multiplicador (M2/BM)'], 2)}x")

        if vista_ag == "Nominal (Billones ARS)":
            fig_ag = px.line(
                ag_f[["Base Monetaria", "M1 (Pesos)", "M2 (Pesos)"]],
                title="Agregados Monetarios en Pesos — Promedio Mensual (Billones de ARS)",
                labels={"value": "Billones ARS", "fecha": "Mes", "variable": "Agregado"}
            )
        else:
            fig_ag = px.line(
                ag_ia_f[["Base Monetaria", "M1 (Pesos)", "M2 (Pesos)"]],
                title="Agregados Monetarios — Variación Interanual (% i.a.)",
                labels={"value": "Var. i.a. (%)", "fecha": "Mes", "variable": "Agregado"}
            )
        fig_ag.update_layout(hovermode="x unified")
        st.plotly_chart(fig_ag, use_container_width=True)
    except Exception as e:
        st.error(f"Error al cargar Agregados Monetarios del BCRA: {e}")

# ==================== PESTAÑA 3: BALANCE BCRA Y RESERVAS ====================
with tab3:
    try:
        df_res = cargar_bcra_serie(1, desde="2020-01-01")  # id=1 Reservas Internacionales (mill. USD)
        res_f = df_res[(df_res["fecha"].dt.year >= a_ini) & (df_res["fecha"].dt.year <= a_fin)]

        ult_res = df_res.iloc[-1]
        c1, c2 = st.columns(2)
        c1.metric("Reservas Internacionales Brutas", f"USD {fmt_ar(ult_res['valor'], 0)} mill.")
        c2.metric("Última fecha informada", ult_res["fecha"].strftime("%d/%m/%Y"))

        fig_res = px.area(
            res_f, x="fecha", y="valor",
            title="Reservas Internacionales Brutas del BCRA (Millones de USD)",
            labels={"fecha": "Fecha", "valor": "Millones de USD"},
            color_discrete_sequence=["#2B5B6C"]
        )
        st.plotly_chart(fig_res, use_container_width=True)

        st.info(
            "Nota metodológica: El BCRA publica Reservas Brutas (id=1). Para sumar **Reservas Netas** "
            "(criterio FMI) en la próxima iteración, descontaremos encajes en USD, swap con China y depósitos del Tesoro en USD."
        )

        # Factores de explicación de la Base Monetaria (flujos mensuales)
        factores_ids = {
            "Divisas (s. privado)": 47,
            "Divisas con Tesoro": 48,
            "Transf. utilidades": 50,
            "Sector público / Tesoro": 51,
            "LEFI": 58,
            "Otras operaciones BCRA": 59
        }
        fac_m = {}
        for nom, iv in factores_ids.items():
            s = cargar_bcra_serie(iv, desde=f"{a_ini}-01-01", hasta=f"{a_fin}-12-31")
            if not s.empty:
                fac_m[nom] = s.set_index("fecha")["valor"].resample("MS").sum() / 1e6
        df_fac = pd.DataFrame(fac_m).fillna(0)

        if not df_fac.empty:
            fig_fac = px.bar(
                df_fac, barmode="relative",
                title="Factores de Explicación de la Base Monetaria — Flujo Mensual (Billones ARS)",
                labels={"value": "Billones ARS", "fecha": "Mes", "variable": "Factor"}
            )
            fig_fac.update_layout(hovermode="x unified")
            st.plotly_chart(fig_fac, use_container_width=True)
    except Exception as e:
        st.error(f"Error al cargar Balance y Reservas del BCRA: {e}")

# ==================== PESTAÑA 4: TIPO DE CAMBIO Y BANDAS ====================
with tab4:
    try:
        cat = cargar_catalogo_bcra()
        id_tc = 5  # Com. A 3500 estándar en API v4.0 (verificado abajo si cambia)
        cand_tc = cat[cat["_d"].str.contains("3500|mayorista", na=False)]
        if not cand_tc.empty:
            id_tc = int(cand_tc.iloc[0]["idVariable"])

        cand_techo = cat[cat["_d"].str.contains("banda|limite superior|techo", na=False) & cat["_d"].str.contains("superior|techo", na=False)]
        cand_piso = cat[cat["_d"].str.contains("banda|limite inferior|piso", na=False) & cat["_d"].str.contains("inferior|piso", na=False)]

        df_tc = cargar_bcra_serie(id_tc, desde=f"{max(a_ini, 2024)}-01-01")
        fig_tc = go.Figure()
        fig_tc.add_trace(go.Scatter(x=df_tc["fecha"], y=df_tc["valor"], name="TC Mayorista (A 3500)", line=dict(color="#2B5B6C", width=2.5)))

        ult_tc = df_tc.iloc[-1]["valor"]
        col_a, col_b = st.columns(2)
        col_a.metric("Tipo de Cambio Mayorista (A 3500)", f"${fmt_ar(ult_tc, 2)}")

        if not cand_techo.empty and not cand_piso.empty:
            df_techo = cargar_bcra_serie(int(cand_techo.iloc[0]["idVariable"]), desde="2025-04-01")
            df_piso = cargar_bcra_serie(int(cand_piso.iloc[0]["idVariable"]), desde="2025-04-01")
            fig_tc.add_trace(go.Scatter(x=df_techo["fecha"], y=df_techo["valor"], name="Techo de Banda", line=dict(color="#C85A32", dash="dash")))
            fig_tc.add_trace(go.Scatter(x=df_piso["fecha"], y=df_piso["valor"], name="Piso de Banda", line=dict(color="#475569", dash="dash"), fill="tonexty", fillcolor="rgba(43,91,108,0.08)"))
            dist_techo = (df_techo.iloc[-1]["valor"] / ult_tc - 1) * 100
            col_b.metric("Distancia al techo de banda", f"{fmt_ar(dist_techo, 1)}%")
        else:
            col_b.info("Bandas cambiarias: agregaremos sus IDs exactos apenas los verifiquemos en el catálogo.")

        fig_tc.update_layout(title="Tipo de Cambio Mayorista y Bandas Cambiarias (ARS/USD)", xaxis_title="Fecha", yaxis_title="$ por USD", hovermode="x unified")
        st.plotly_chart(fig_tc, use_container_width=True)
    except Exception as e:
        st.error(f"Error al cargar Tipo de Cambio y Bandas: {e}")

# ==================== PESTAÑA 5: SITUACIÓN FISCAL ====================
with tab5:
    try:
        ids_fis = "452.2_RESULTADO_RIO_0_T_18_21,452.2_RESULTADO_ERO_0_T_20_32,4.4_OGP_2004_T_17"
        df_fis = cargar_datos_gob(ids_fis, start_date="2022-01-01")
        df_fis.columns = ["fecha", "primario", "financiero", "pbi_anual"]
        df_fis = df_fis.dropna()
        # PBI nominal trimestral (anualizado / 4) -> Resultado en % del PBI trimestral
        df_fis["primario_pbi"] = (df_fis["primario"] / (df_fis["pbi_anual"] / 4)) * 100
        df_fis["financiero_pbi"] = (df_fis["financiero"] / (df_fis["pbi_anual"] / 4)) * 100
        fis_f = df_fis[(df_fis["fecha"].dt.year >= a_ini) & (df_fis["fecha"].dt.year <= a_fin)]

        if fis_f.empty:
            st.warning("No hay trimestres fiscales publicados para el rango elegido.")
        else:
            ult_f = fis_f.iloc[-1]
            c1, c2 = st.columns(2)
            c1.metric("Último Primario (% PBI trim.)", f"{fmt_ar(ult_f['primario_pbi'], 2)}%")
            c2.metric("Último Financiero (% PBI trim.)", f"{fmt_ar(ult_f['financiero_pbi'], 2)}%")

            fig_fis = go.Figure()
            fig_fis.add_trace(go.Bar(x=fis_f["fecha"], y=fis_f["primario_pbi"], name="Resultado Primario (% PBI)", marker_color="#2B5B6C"))
            fig_fis.add_trace(go.Bar(x=fis_f["fecha"], y=fis_f["financiero_pbi"], name="Resultado Financiero (% PBI)", marker_color="#C85A32"))
            fig_fis.update_layout(
                title="Resultado Fiscal Trimestral SPNNF — Base Caja (% del PBI)",
                barmode="group", xaxis_title="Trimestre", yaxis_title="% del PBI", hovermode="x unified"
            )
            st.plotly_chart(fig_fis, use_container_width=True)
    except Exception as e:
        st.error(f"Error al cargar Situación Fiscal desde datos.gob.ar: {e}")
