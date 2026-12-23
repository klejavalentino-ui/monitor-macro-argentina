from concurrent.futures import ThreadPoolExecutor

import streamlit as st
import pandas as pd
import plotly.graph_objects as go

from utils import (
    AZUL, MARINO, TERRACOTA, VERDE, GRIS, OCRE, BORDO, HOY_STR,
    fmt_ar, fmt_mes_es, obtener_rango_fechas, estilizar_fig,
    cargar_ipc_general, cargar_emae_oficial,
    cargar_tc_mayorista, cargar_bcra_serie, cargar_tasa_referencia_ult,
    cargar_ica_mensual, cargar_fiscal_imig_mensual, cargar_salarios_indec_ripte
)

st.title("Monitor Macroeconómico de Argentina")
st.caption("Elaboración: Valentino Kleja  ·  Tablero ejecutivo con datos oficiales en vivo de INDEC, BCRA y Ministerio de Economía")

f_ini, f_fin_limite = obtener_rango_fechas()

# --- Carga concurrente de indicadores clave para acelerar el inicio ---
def _safe(fn, default):
    try:
        return fn()
    except Exception:
        return default

with ThreadPoolExecutor(max_workers=8) as ex:
    fut_ipc = ex.submit(_safe, cargar_ipc_general, (pd.DataFrame(), pd.DataFrame()))
    fut_emae = ex.submit(_safe, cargar_emae_oficial, pd.DataFrame())
    fut_tc = ex.submit(_safe, cargar_tc_mayorista, (pd.DataFrame(), None))
    fut_res = ex.submit(_safe, lambda: cargar_bcra_serie(1, desde="2020-01-01", hasta=HOY_STR), pd.DataFrame())
    fut_tasa = ex.submit(_safe, cargar_tasa_referencia_ult, ("Tasa de Referencia", None, "—"))
    fut_ica = ex.submit(_safe, cargar_ica_mensual, pd.DataFrame())
    fut_fis = ex.submit(_safe, cargar_fiscal_imig_mensual, pd.DataFrame())
    fut_sal = ex.submit(_safe, cargar_salarios_indec_ripte, (pd.DataFrame(), pd.DataFrame()))

    df_ipc_ng, _ = fut_ipc.result()
    df_emae = fut_emae.result()
    df_tc, ult_tc = fut_tc.result()
    df_res = fut_res.result()
    nom_tasa, ult_tasa, fecha_tasa = fut_tasa.result()
    df_ica = fut_ica.result()
    df_fis = fut_fis.result()
    _, df_rip = fut_sal.result()

# ==================== FILA 1: PULSO MONETARIO, PRECIOS Y ACTIVIDAD ====================
st.subheader("Tablero de Control — Últimos Datos Oficiales")
c1, c2, c3, c4 = st.columns(4)

with c1:
    if not df_ipc_ng.empty:
        ult_ipc = df_ipc_ng.iloc[-1]
        val_m = ult_ipc.get("var_mensual")
        val_ia = ult_ipc.get("var_interanual")
        st.metric(
            f"Inflación IPC ({fmt_mes_es(ult_ipc['fecha'])})",
            f"{fmt_ar(val_m, 1)}% m/m" if pd.notna(val_m) else "—",
            delta=f"{fmt_ar(val_ia, 1)}% i.a." if pd.notna(val_ia) else None,
            delta_color="inverse"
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
            delta=f"{fmt_ar(val_eia, 1)}% i.a." if pd.notna(val_eia) else None
        )
    else:
        st.metric("Actividad EMAE", "—")

with c3:
    if not df_tc.empty and isinstance(ult_tc, (int, float)):
        fecha_tc = df_tc.iloc[-1]["fecha"].strftime("%d/%m/%Y")
        tc_30 = df_tc[df_tc["fecha"] <= df_tc.iloc[-1]["fecha"] - pd.Timedelta(days=30)]
        delta_tc = None
        if not tc_30.empty and float(tc_30.iloc[-1]["valor"]) > 0:
            v_tc30 = (ult_tc / float(tc_30.iloc[-1]["valor"]) - 1.0) * 100.0
            delta_tc = f"{fmt_ar(v_tc30, 1)}% en 30d"
        st.metric(
            f"Dólar Mayorista ({fecha_tc})",
            f"${fmt_ar(ult_tc, 2)}",
            delta=delta_tc,
            delta_color="off"
        )
    else:
        st.metric("Dólar Mayorista (A 3500)", "—")

with c4:
    if not df_res.empty:
        ult_r = float(df_res.iloc[-1]["valor"])
        fecha_r = df_res.iloc[-1]["fecha"].strftime("%d/%m/%Y")
        r_30 = df_res[df_res["fecha"] <= df_res.iloc[-1]["fecha"] - pd.Timedelta(days=30)]
        delta_r = None
        if not r_30.empty:
            diff_r30 = ult_r - float(r_30.iloc[-1]["valor"])
            delta_r = f"{fmt_ar(diff_r30, 0)} M en 30d"
        st.metric(
            f"Reservas Brutas ({fecha_r})",
            f"USD {fmt_ar(ult_r, 0)} M",
            delta=delta_r
        )
    else:
        st.metric("Reservas Brutas BCRA", "—")

# ==================== FILA 2: EXTERNO, FISCAL, SALARIOS Y TASAS ====================
d1, d2, d3, d4 = st.columns(4)

with d1:
    if not df_ica.empty:
        ult_ica = df_ica.iloc[-1]
        s_mes = ult_ica.get("saldo")
        s_12m = ult_ica.get("saldo_12m")
        st.metric(
            f"Saldo Comercial ({fmt_mes_es(ult_ica['fecha'])})",
            f"USD {fmt_ar(s_mes, 0)} M" if pd.notna(s_mes) else "—",
            delta=f"Acum. 12M: USD {fmt_ar(s_12m, 0)} M" if pd.notna(s_12m) else None,
            delta_color="off"
        )
    else:
        st.metric("Saldo Comercial (ICA)", "—")

with d2:
    if not df_fis.empty and "resultado_primario" in df_fis.columns:
        ult_f = df_fis.iloc[-1]
        prim_b = float(ult_f["resultado_primario"]) / 1e6
        fin_b = float(ult_f["resultado_financiero"]) / 1e6 if pd.notna(ult_f.get("resultado_financiero")) else None
        st.metric(
            f"Resultado Primario ({fmt_mes_es(ult_f['fecha'])})",
            f"${fmt_ar(prim_b, 2)} B",
            delta=f"Financiero: ${fmt_ar(fin_b, 2)} B" if fin_b is not None else None,
            delta_color="off"
        )
    else:
        st.metric("Resultado Fiscal Primario", "—")

with d3:
    if not df_rip.empty:
        ult_rp = df_rip.iloc[-1]
        rp_val = float(ult_rp["ripte"])
        rp_usd_txt = None
        if not df_tc.empty:
            tc_m = df_tc.set_index("fecha")["valor"].resample("MS").mean()
            tc_mes = tc_m.get(ult_rp["fecha"])
            if pd.notna(tc_mes) and tc_mes > 0:
                rp_usd_txt = f"USD {fmt_ar(rp_val / tc_mes, 0)} al TC oficial"
        st.metric(
            f"Salario RIPTE ({fmt_mes_es(ult_rp['fecha'])})",
            f"${fmt_ar(rp_val, 0)}",
            delta=rp_usd_txt,
            delta_color="off"
        )
    else:
        st.metric("Salario RIPTE", "—")

with d4:
    if ult_tasa is not None:
        st.metric(
            f"{nom_tasa} (TNA)",
            f"{fmt_ar(ult_tasa, 1)}%",
            delta=f"Al {fecha_tasa}",
            delta_color="off"
        )
    else:
        st.metric("Tasa de Referencia", "—")

st.markdown("---")

# ==================== FILA 3: GRÁFICOS DE PULSO (PRECIOS Y ACTIVIDAD) ====================
col_g1, col_g2 = st.columns(2)

with col_g1:
    st.subheader("1. Inflación Mensual (IPC)")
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
            fig_ipc = estilizar_fig(fig_ipc, titulo_x="Mes", titulo_y="% mensual", dec_hover=1, sufijo_y="%", fuente="INDEC")
            st.plotly_chart(fig_ipc, use_container_width=True)
        else:
            st.info("No hay datos de IPC para el rango seleccionado.")
    else:
        st.info("No se pudieron cargar los datos de IPC.")

with col_g2:
    st.subheader("2. Actividad Económica (EMAE Desestacionalizado)")
    if not df_emae.empty:
        emae_f = df_emae[(df_emae["fecha"] >= f_ini) & (df_emae["fecha"] <= f_fin_limite)]
        if not emae_f.empty:
            fig_em = go.Figure()
            fig_em.add_trace(go.Scatter(
                x=emae_f["fecha"], y=emae_f["desest"],
                name="EMAE desestacionalizado", line=dict(color=AZUL, width=2.5),
                fill="tozeroy", fillcolor="rgba(43,108,176,0.08)"
            ))
            fig_em = estilizar_fig(fig_em, titulo_x="Mes", titulo_y="Índice (2004=100)", zoom_y=True, dec_hover=1, fuente="INDEC")
            st.plotly_chart(fig_em, use_container_width=True)
        else:
            st.info("No hay datos de EMAE para el rango seleccionado.")
    else:
        st.info("No se pudieron cargar los datos de EMAE.")

# ==================== FILA 4: GRÁFICOS DE PULSO (RESERVAS Y COMERCIO EXTERIOR) ====================
col_g3, col_g4 = st.columns(2)

with col_g3:
    st.subheader("3. Reservas Internacionales Brutas (BCRA)")
    if not df_res.empty:
        res_f = df_res[(df_res["fecha"] >= f_ini) & (df_res["fecha"] <= f_fin_limite)]
        if res_f.empty:
            res_f = df_res.tail(180)
        fig_r = go.Figure(go.Scatter(
            x=res_f["fecha"], y=res_f["valor"],
            name="Reservas Brutas (Mill. USD)", line=dict(color=VERDE, width=2.4),
            fill="tozeroy", fillcolor="rgba(42,157,143,0.09)"
        ))
        fig_r = estilizar_fig(fig_r, titulo_x="Fecha", titulo_y="Millones de USD", zoom_y=True, dec_hover=0, fuente="BCRA")
        st.plotly_chart(fig_r, use_container_width=True)
    else:
        st.info("No se pudieron cargar las reservas del BCRA.")

with col_g4:
    st.subheader("4. Balanza Comercial Mensual (ICA)")
    if not df_ica.empty:
        ica_f = df_ica[(df_ica["fecha"] >= f_ini) & (df_ica["fecha"] <= f_fin_limite)]
        if ica_f.empty:
            ica_f = df_ica.tail(24)
        fig_ic = go.Figure()
        fig_ic.add_trace(go.Bar(
            x=ica_f["fecha"], y=ica_f["saldo"], name="Saldo Comercial",
            marker_color=[VERDE if v >= 0 else TERRACOTA for v in ica_f["saldo"]], opacity=0.6
        ))
        fig_ic.add_trace(go.Scatter(x=ica_f["fecha"], y=ica_f["expo"], name="Exportaciones", line=dict(color=AZUL, width=2.2)))
        fig_ic.add_trace(go.Scatter(x=ica_f["fecha"], y=ica_f["impo"], name="Importaciones", line=dict(color=BORDO, width=2.0, dash="dot")))
        fig_ic.add_hline(y=0, line_color=GRIS, line_width=1)
        fig_ic = estilizar_fig(fig_ic, titulo_x="Mes", titulo_y="Millones de USD", dec_hover=0, fuente="INDEC (ICA)")
        st.plotly_chart(fig_ic, use_container_width=True)
    else:
        st.info("No se pudieron cargar los datos de comercio exterior.")

st.markdown("---")
st.caption(
    "Navegá por las secciones del menú superior para analizar en profundidad: "
    "**Inflación** (IPC, Regiones, Canasta Básica y Pobreza), **Actividad y Empleo** (EMAE, PBI, IPI, ISAC, SIPA, Empresas y Salarios), "
    "**Monetario y BCRA** (Dólar, Bandas, ITCRM, Reservas y Tasas), **Comercio Exterior** (ICA, Países, Volúmenes y Balanza de Pagos), "
    "**Fiscal y Deuda** (SPNF y Deuda del Tesoro) y **Expectativas (REM)**."
)
