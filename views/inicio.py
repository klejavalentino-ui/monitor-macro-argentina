import streamlit as st
import pandas as pd
import plotly.graph_objects as go

from utils import (
    AZUL, MARINO, TERRACOTA,
    fmt_ar, fmt_mes_es, fmt_trim_es, obtener_rango_fechas, estilizar_fig,
    cargar_ipc_general, cargar_emae_oficial, cargar_datos_gob,
    cargar_bcra_serie, cargar_tc_mayorista, cargar_tasa_referencia_ult
)

st.header("Pulso Macroeconómico — Argentina")
st.caption("Elaborado por Valentino Kleja  ·  Resumen ejecutivo en vivo con fuentes oficiales (INDEC, BCRA y MECON)")

f_ini, f_fin_limite = obtener_rango_fechas()

# --- Carga tolerante a fallos de indicadores cabecera ---
df_ipc_ng, _ = cargar_ipc_general()
df_emae = cargar_emae_oficial()
df_tc_global, ult_tc = cargar_tc_mayorista()
nom_tasa, ult_tasa, fecha_tasa = cargar_tasa_referencia_ult()

try:
    df_res = cargar_bcra_serie(1, desde="2023-01-01")
    ult_res = float(df_res.iloc[-1]["valor"]) if not df_res.empty else None
    fecha_res = df_res.iloc[-1]["fecha"].strftime("%d/%m/%Y") if not df_res.empty else "—"
except Exception:
    ult_res, fecha_res = None, "—"

try:
    df_fis = cargar_datos_gob("452.2_RESULTADO_RIO_0_T_18_21,4.4_OGP_2004_T_17", start_date="2023-01-01")
    df_fis.columns = ["fecha", "primario", "pbi_anual"]
    df_fis = df_fis.dropna()
    df_fis["prim_pbi"] = (df_fis["primario"] / df_fis["pbi_anual"]) * 100.0
    ult_fis = df_fis.iloc[-1] if not df_fis.empty else None
except Exception:
    ult_fis = None

# --- Grilla ejecutiva de 6 KPIs ---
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
    f"{nom_tasa} (TNA)",
    f"{fmt_ar(ult_tasa, 1)}%" if ult_tasa is not None else "—",
    delta=f"Al {fecha_tasa}" if ult_tasa is not None else "Sin dato diario",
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

# --- Panel comparativo: Inflación vs. EMAE con zoom real y tooltips a 2 decimales ---
st.markdown("---")
st.subheader("Panorama General: Desinflación y Nivel de Actividad")

col_g1, col_g2 = st.columns(2)

with col_g1:
    if not df_ipc_ng.empty:
        ipc_f = df_ipc_ng[(df_ipc_ng["fecha"] >= f_ini) & (df_ipc_ng["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual"])
        if not ipc_f.empty:
            fig_i = go.Figure()
            fig_i.add_trace(go.Bar(x=ipc_f["fecha"], y=ipc_f["var_mensual"], name="IPC Mensual (%)", marker_color=AZUL))
            fig_i.add_trace(go.Scatter(x=ipc_f["fecha"], y=ipc_f["mm3"], name="Media Móvil 3M (%)", line=dict(color=TERRACOTA, width=2.5)))
            fig_i.update_layout(title="Trayectoria de Inflación Mensual (%)")
            estilizar_fig(fig_i, titulo_x="Período (Mes/Año)", titulo_y="% mensual", dec_hover=2, altura=370)
            st.plotly_chart(fig_i, use_container_width=True)

with col_g2:
    if not df_emae.empty:
        emae_f = df_emae[(df_emae["fecha"] >= f_ini) & (df_emae["fecha"] <= f_fin_limite)].dropna(subset=["desest"])
        if not emae_f.empty:
            fig_a = go.Figure()
            fig_a.add_trace(go.Scatter(
                x=emae_f["fecha"], y=emae_f["desest"], name="EMAE Desestacionalizado",
                mode="lines+markers", marker=dict(size=4),
                line=dict(color=MARINO, width=2.6)
            ))
            if "tendencia" in emae_f.columns and emae_f["tendencia"].notna().any():
                fig_a.add_trace(go.Scatter(
                    x=emae_f["fecha"], y=emae_f["tendencia"], name="Tendencia-Ciclo",
                    line=dict(color=TERRACOTA, width=2.0, dash="dash")
                ))
            fig_a.update_layout(title="Nivel de Actividad — EMAE Desestacionalizado (Base 2004=100)")
            estilizar_fig(fig_a, titulo_x="Período (Mes/Año)", titulo_y="Índice (2004=100)", zoom_y=True, dec_hover=2, altura=370)
            st.plotly_chart(fig_a, use_container_width=True)

# --- Accesos directos ---
st.markdown("---")
st.subheader("Explorá las secciones del monitor")
n1, n2, n3, n4, n5 = st.columns(5)
n1.page_link("views/inflacion.py", label="Inflación y Precios")
n2.page_link("views/actividad.py", label="Actividad y Empleo")
n3.page_link("views/monetario.py", label="Monetario y BCRA")
n4.page_link("views/externo.py", label="Sector Externo")
n5.page_link("views/fiscal.py", label="Fiscal y Deuda")
