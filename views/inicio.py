import streamlit as st
import pandas as pd
import plotly.graph_objects as go

from utils import (
    AZUL, MARINO, TERRACOTA, VERDE, GRIS, HOY_STR,
    fmt_ar, fmt_mes_es, obtener_rango_fechas, estilizar_fig,
    cargar_ipc_general, cargar_emae_oficial,
    cargar_tc_mayorista, cargar_bcra_serie, cargar_tasa_referencia_ult
)

st.title("Monitor Macroeconómico de Argentina")
st.caption("Tablero ejecutivo con datos oficiales en vivo de INDEC, BCRA y Ministerio de Economía")

f_ini, f_fin_limite = obtener_rango_fechas()

# --- Carga aislada de indicadores clave ---
try:
    df_ipc_ng, _ = cargar_ipc_general()
except Exception:
    df_ipc_ng = pd.DataFrame()

try:
    df_emae = cargar_emae_oficial()
except Exception:
    df_emae = pd.DataFrame()

try:
    df_tc, ult_tc = cargar_tc_mayorista()
except Exception:
    df_tc, ult_tc = pd.DataFrame(), None

try:
    df_res = cargar_bcra_serie(1, desde="2023-01-01", hasta=HOY_STR)
except Exception:
    df_res = pd.DataFrame()

try:
    nom_tasa, ult_tasa, fecha_tasa = cargar_tasa_referencia_ult()
except Exception:
    nom_tasa, ult_tasa, fecha_tasa = "Tasa de Referencia", None, "—"

# --- Fila 1: KPIs principales ---
c1, c2, c3, c4 = st.columns(4)

with c1:
    if not df_ipc_ng.empty:
        ult_ipc = df_ipc_ng.iloc[-1]
        val_m = ult_ipc.get("var_mensual")
        val_ia = ult_ipc.get("var_interanual")
        st.metric(
            f"Inflación IPC ({fmt_mes_es(ult_ipc['fecha'])})",
            f"{fmt_ar(val_m, 1)}%" if pd.notna(val_m) else "—",
            delta=f"Interanual: {fmt_ar(val_ia, 1)}%" if pd.notna(val_ia) else None
        )
    else:
        st.metric("Inflación IPC", "—")

with c2:
    if not df_emae.empty:
        ult_emae = df_emae.iloc[-1]
        val_em = ult_emae.get("var_m_desest")
        val_eia = ult_emae.get("var_ia")
        st.metric(
            f"Actividad EMAE ({fmt_mes_es(ult_emae['fecha'])})",
            f"{fmt_ar(val_em, 1)}% m/m" if pd.notna(val_em) else "—",
            delta=f"Interanual: {fmt_ar(val_eia, 1)}%" if pd.notna(val_eia) else None
        )
    else:
        st.metric("Actividad EMAE", "—")

with c3:
    tc_val_str = f"${fmt_ar(ult_tc, 2)}" if isinstance(ult_tc, (int, float)) else "—"
    fecha_tc = df_tc.iloc[-1]["fecha"].strftime("%d/%m/%Y") if not df_tc.empty else "—"
    st.metric(
        "Dólar Mayorista (Com. A 3500)",
        tc_val_str,
        delta=f"Al {fecha_tc}" if fecha_tc != "—" else None
    )

with c4:
    if not df_res.empty:
        ult_r = float(df_res.iloc[-1]["valor"])
        fecha_r = df_res.iloc[-1]["fecha"].strftime("%d/%m/%Y")
        st.metric(
            "Reservas Brutas BCRA",
            f"USD {fmt_ar(ult_r, 0)} M",
            delta=f"Al {fecha_r}"
        )
    else:
        st.metric("Reservas Brutas BCRA", "—")

if ult_tasa is not None:
    st.caption(f"Tasa de referencia vigente: **{nom_tasa}** — **{fmt_ar(ult_tasa, 2)}% TNA** (al {fecha_tasa}).")

st.markdown("---")

# --- Fila 2: Mini-gráficos de pulso macro ---
col_g1, col_g2 = st.columns(2)

with col_g1:
    st.subheader("Evolución de la Inflación Mensual (IPC)")
    if not df_ipc_ng.empty:
        ipc_f = df_ipc_ng[(df_ipc_ng["fecha"] >= f_ini) & (df_ipc_ng["fecha"] <= f_fin_limite)]
        if not ipc_f.empty:
            fig_ipc = go.Figure()
            fig_ipc.add_trace(go.Bar(
                x=ipc_f["fecha"], y=ipc_f["var_mensual"],
                name="IPC mensual (%)", marker_color=TERRACOTA
            ))
            if "mm3" in ipc_f.columns:
                fig_ipc.add_trace(go.Scatter(
                    x=ipc_f["fecha"], y=ipc_f["mm3"],
                    name="Media móvil 3M", line=dict(color=MARINO, width=2.2)
                ))
            fig_ipc = estilizar_fig(fig_ipc, titulo_x="Mes", titulo_y="% mensual", dec_hover=1, sufijo_y="%")
            st.plotly_chart(fig_ipc, use_container_width=True)
        else:
            st.info("No hay datos de IPC para el rango seleccionado.")
    else:
        st.info("No se pudieron cargar los datos de IPC.")

with col_g2:
    st.subheader("Actividad Económica (EMAE Desestacionalizado)")
    if not df_emae.empty:
        emae_f = df_emae[(df_emae["fecha"] >= f_ini) & (df_emae["fecha"] <= f_fin_limite)]
        if not emae_f.empty:
            fig_em = go.Figure()
            fig_em.add_trace(go.Scatter(
                x=emae_f["fecha"], y=emae_f["desest"],
                name="EMAE desestacionalizado", line=dict(color=AZUL, width=2.5)
            ))
            fig_em = estilizar_fig(fig_em, titulo_x="Mes", titulo_y="Índice (2004=100)", zoom_y=True, dec_hover=1)
            st.plotly_chart(fig_em, use_container_width=True)
        else:
            st.info("No hay datos de EMAE para el rango seleccionado.")
    else:
        st.info("No se pudieron cargar los datos de EMAE.")
