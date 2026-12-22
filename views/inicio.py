import streamlit as st
import pandas as pd
import plotly.graph_objects as go

from utils import (
    AZUL, MARINO, TERRACOTA, VERDE, GRIS,
    fmt_ar, fmt_mes_es, fmt_trim_es, obtener_rango_fechas,
    cargar_ipc_general, cargar_datos_gob, cargar_catalogo_bcra,
    buscar_id_bcra, cargar_bcra_serie, cargar_tc_mayorista
)

st.header("Pulso Macroeconómico — Argentina")
st.caption("Resumen ejecutivo en vivo | Fuentes oficiales: INDEC, BCRA y Ministerio de Economía")

f_ini, f_fin_limite = obtener_rango_fechas()

# --- Carga de indicadores cabecera (tolerante a fallos por bloque) ---
df_ipc_ng, _ = cargar_ipc_general()
df_tc_global, ult_tc = cargar_tc_mayorista()

try:
    df_emae = cargar_datos_gob("143.3_NO_PR_2004_A_21,143.3_NO_PR_2004_A_31", start_date="2020-01-01")
    df_emae.columns = ["fecha", "original", "desest"]
    df_emae["var_m_desest"] = df_emae["desest"].pct_change(fill_method=None) * 100.0
    df_emae["var_ia"] = df_emae["original"].pct_change(12, fill_method=None) * 100.0
except Exception:
    df_emae = pd.DataFrame()

try:
    df_res = cargar_bcra_serie(1, desde="2023-01-01")
    ult_res = float(df_res.iloc[-1]["valor"]) if not df_res.empty else None
    fecha_res = df_res.iloc[-1]["fecha"].strftime("%d/%m/%Y") if not df_res.empty else "—"
except Exception:
    ult_res, fecha_res = None, "—"

try:
    cat = cargar_catalogo_bcra()
    id_tasa, _ = buscar_id_bcra(cat, ["tamar", "privados", "tna"], solo_diaria=True)
    if not id_tasa:
        id_tasa, _ = buscar_id_bcra(cat, ["badlar", "privados", "tna"], solo_diaria=True)
    df_tasa = cargar_bcra_serie(id_tasa, desde="2024-01-01") if id_tasa else pd.DataFrame()
    ult_tasa = float(df_tasa.iloc[-1]["valor"]) if not df_tasa.empty else None
except Exception:
    ult_tasa = None

try:
    df_fis = cargar_datos_gob("452.2_RESULTADO_RIO_0_T_18_21,4.4_OGP_2004_T_17", start_date="2023-01-01")
    df_fis.columns = ["fecha", "primario", "pbi_anual"]
    df_fis = df_fis.dropna()
    df_fis["prim_pbi"] = (df_fis["primario"] / df_fis["pbi_anual"]) * 100.0
    ult_fis = df_fis.iloc[-1] if not df_fis.empty else None
except Exception:
    ult_fis = None

# --- Grilla ejecutiva de 6 KPIs (2 filas x 3 columnas) ---
r1c1, r1c2, r1c3 = st.columns(3)

if not df_ipc_ng.empty:
    u_ipc = df_ipc_ng.dropna(subset=["var_mensual"]).iloc[-1]
    r1c1.metric(
        f"Inflación Mensual ({fmt_mes_es(u_ipc['fecha'])})",
        f"{fmt_ar(u_ipc['var_mensual'], 1)}%",
        delta=f"Interanual: {fmt_ar(u_ipc['var_interanual'], 1)}%",
        delta_color="off"
    )
else:
    r1c1.metric("Inflación Mensual", "—")

if not df_emae.empty:
    u_emae = df_emae.dropna(subset=["var_m_desest"]).iloc[-1]
    r1c2.metric(
        f"Actividad EMAE ({fmt_mes_es(u_emae['fecha'])})",
        f"{fmt_ar(u_emae['var_m_desest'], 1)}% m/m",
        delta=f"Interanual: {fmt_ar(u_emae['var_ia'], 1)}%",
        delta_color="off"
    )
else:
    r1c2.metric("Actividad EMAE", "—")

r1c3.metric(
    "Tipo de Cambio Mayorista",
    f"${fmt_ar(ult_tc, 2)}",
    delta=df_tc_global.iloc[-1]["fecha"].strftime("Al %d/%m/%Y") if not df_tc_global.empty else None,
    delta_color="off"
)

r2c1, r2c2, r2c3 = st.columns(3)

r2c1.metric(
    "Reservas Internacionales Brutas",
    f"USD {fmt_ar(ult_res, 0)} mill." if ult_res is not None else "—",
    delta=f"Al {fecha_res}",
    delta_color="off"
)

r2c2.metric(
    "Tasa de Referencia Bancos (TNA)",
    f"{fmt_ar(ult_tasa, 1)}%" if ult_tasa is not None else "—",
    delta="TAMAR / BADLAR Privados",
    delta_color="off"
)

if ult_fis is not None:
    r2c3.metric(
        f"Resultado Primario ({fmt_trim_es(ult_fis['fecha'])})",
        f"{fmt_ar(ult_fis['prim_pbi'], 2)}% PBI",
        delta="Aporte trimestral al PBI anual",
        delta_color="off"
    )
else:
    r2c3.metric("Resultado Primario", "—")

# --- Panel comparativo rápido: Desinflación vs. Actividad ---
st.markdown("---")
st.subheader("Panorama General: Desinflación y Nivel de Actividad en el Período Seleccionado")

col_g1, col_g2 = st.columns(2)

with col_g1:
    if not df_ipc_ng.empty:
        ipc_f = df_ipc_ng[(df_ipc_ng["fecha"] >= f_ini) & (df_ipc_ng["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual"])
        if not ipc_f.empty:
            fig_i = go.Figure()
            fig_i.add_trace(go.Bar(x=ipc_f["fecha"], y=ipc_f["var_mensual"], name="IPC Mensual (%)", marker_color=AZUL))
            fig_i.add_trace(go.Scatter(x=ipc_f["fecha"], y=ipc_f["mm3"], name="Media Móvil 3M", line=dict(color=TERRACOTA, width=2.4)))
            fig_i.update_layout(
                title="Trayectoria de Inflación Mensual (%)",
                xaxis_title="Mes", yaxis_title="% mensual", hovermode="x unified", height=360
            )
            st.plotly_chart(fig_i, use_container_width=True)

with col_g2:
    if not df_emae.empty:
        emae_f = df_emae[(df_emae["fecha"] >= f_ini) & (df_emae["fecha"] <= f_fin_limite)].dropna(subset=["desest"])
        if not emae_f.empty:
            fig_a = go.Figure()
            fig_a.add_trace(go.Scatter(
                x=emae_f["fecha"], y=emae_f["desest"], name="EMAE Desestacionalizado",
                line=dict(color=MARINO, width=2.5), fill="tozeroy", fillcolor="rgba(29,53,87,0.08)"
            ))
            fig_a.update_layout(
                title="Nivel de Actividad — EMAE Desestacionalizado (Base 2004=100)",
                xaxis_title="Mes", yaxis_title="Índice (2004=100)", hovermode="x unified", height=360
            )
            st.plotly_chart(fig_a, use_container_width=True)

# --- Accesos directos a las secciones ---
st.markdown("---")
st.subheader("Explorá las secciones del monitor")
n1, n2, n3, n4, n5 = st.columns(5)
n1.page_link("views/inflacion.py", label="Inflación y Precios")
n2.page_link("views/actividad.py", label="Actividad Económica")
n3.page_link("views/monetario.py", label="Monetario y BCRA")
n4.page_link("views/externo.py", label="Sector Externo")
n5.page_link("views/fiscal.py", label="Fiscal y Deuda")
