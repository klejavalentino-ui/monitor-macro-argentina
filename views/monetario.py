import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from utils import (
    HOY_STR, AZUL, MARINO, TERRACOTA, OCRE, VERDE, GRIS,
    norm, fmt_ar, fmt_mes_es, obtener_rango_fechas,
    buscar_columna, estilizar_fig,
    cargar_catalogo_bcra, buscar_id_bcra, cargar_bcra_serie,
    cargar_tc_mayorista, cargar_tasa_referencia_ult,
    cargar_balance_bcra_oficial, cargar_ipc_general
)

st.header("Sector Monetario, Tasas y Balance del BCRA")
st.caption("Elaboración: Valentino Kleja  ·  Fuente oficial: Banco Central de la República Argentina (BCRA) e INDEC")

f_ini, f_fin_limite = obtener_rango_fechas()

# Carga compartida con tolerancia a fallos
try:
    cat_bcra = cargar_catalogo_bcra()
except Exception:
    cat_bcra = pd.DataFrame()

try:
    df_ipc_ng, _ = cargar_ipc_general()
except Exception:
    df_ipc_ng = pd.DataFrame()

def _traer_serie_bcra(incluir, excluir=None, fallback_id=None, desde="2020-01-01", solo_diaria=False):
    iv = None
    if not cat_bcra.empty:
        iv, _ = buscar_id_bcra(cat_bcra, incluir, excluir=excluir, solo_diaria=solo_diaria)
    id_usar = iv or fallback_id
    if not id_usar:
        return pd.DataFrame(columns=["fecha", "valor"])
    try:
        return cargar_bcra_serie(id_usar, desde=desde, hasta=HOY_STR)
    except Exception:
        return pd.DataFrame(columns=["fecha", "valor"])

def _a_mensual_fin(df):
    if df.empty:
        return pd.DataFrame(columns=["fecha", "valor"])
    d = df.copy()
    d["mes"] = d["fecha"].dt.to_period("M").dt.to_timestamp()
    return d.groupby("mes", as_index=False)["valor"].last().rename(columns={"mes": "fecha"})

def _a_mensual_prom(df):
    if df.empty:
        return pd.DataFrame(columns=["fecha", "valor"])
    d = df.copy()
    d["mes"] = d["fecha"].dt.to_period("M").dt.to_timestamp()
    return d.groupby("mes", as_index=False)["valor"].mean().rename(columns={"mes": "fecha"})

# ------------------------------------------------------------------
# 6 PESTAÑAS DEL MÓDULO MONETARIO
# ------------------------------------------------------------------
tab_res, tab_bm, tab_agg, tab_tasas, tab_cred, tab_bal = st.tabs([
    "Reservas y TC",
    "Base Monetaria",
    "Agregados y Multiplicador",
    "Tasas y Rendimiento Real",
    "Crédito al Sector Privado",
    "Hoja de Balance BCRA"
])

# ==================== TAB 1: RESERVAS Y TIPO DE CAMBIO ====================
with tab_res:
    df_res = _traer_serie_bcra(["reservas internacionales"], fallback_id=1, desde="2020-01-01", solo_diaria=True)
    df_tc, ult_tc = cargar_tc_mayorista()

    res_f = df_res[(df_res["fecha"] >= f_ini) & (df_res["fecha"] <= f_fin_limite)] if not df_res.empty else pd.DataFrame()
    tc_f = df_tc[(df_tc["fecha"] >= f_ini) & (df_tc["fecha"] <= f_fin_limite)] if not df_tc.empty else pd.DataFrame()

    c1, c2, c3, c4 = st.columns(4)
    if not res_f.empty:
        ult_r = float(res_f.iloc[-1]["valor"])
        prev_r = float(res_f.iloc[0]["valor"])
        diff_r = ult_r - prev_r
        c1.metric("Reservas Brutas BCRA", f"USD {fmt_ar(ult_r, 0)} M", delta=f"Al {res_f.iloc[-1]['fecha'].strftime('%d/%m/%Y')}")
        c2.metric("Variación en el rango", f"{'+' if diff_r >= 0 else ''}{fmt_ar(diff_r, 0)} M USD")
    else:
        c1.metric("Reservas Brutas BCRA", "—")
        c2.metric("Variación en el rango", "—")

    if not tc_f.empty:
        ult_t = float(tc_f.iloc[-1]["valor"])
        var_t_30 = ((ult_t / float(tc_f.iloc[-22]["valor"])) - 1) * 100 if len(tc_f) > 22 else np.nan
        c3.metric("Dólar Mayorista (A 3500)", f"${fmt_ar(ult_t, 2)}", delta=f"Al {tc_f.iloc[-1]['fecha'].strftime('%d/%m/%Y')}")
        c4.metric("Ritmo cambiario (~30 días)", f"{fmt_ar(var_t_30, 1)}%" if pd.notna(var_t_30) else "—")
    else:
        c3.metric("Dólar Mayorista (A 3500)", "—")
        c4.metric("Ritmo cambiario (~30 días)", "—")

    col1, col2 = st.columns(2)
    with col1:
        if not res_f.empty:
            fig_r = go.Figure(go.Scatter(
                x=res_f["fecha"], y=res_f["valor"],
                name="Reservas Brutas (USD M)", mode="lines",
                line=dict(color=AZUL, width=2.4), fill="tozeroy", fillcolor="rgba(43,91,108,0.10)"
            ))
            fig_r = estilizar_fig(fig_r, titulo_x="", titulo_y="Millones de USD", es_diaria=True, zoom_y=True, dec_hover=0)
            fig_r.update_layout(title="Reservas Internacionales Brutas del BCRA (USD Millones)")
            st.plotly_chart(fig_r, use_container_width=True)
        else:
            st.info("No se pudieron cargar las Reservas Internacionales en esta consulta.")

    with col2:
        if not tc_f.empty:
            fig_tc = go.Figure(go.Scatter(
                x=tc_f["fecha"], y=tc_f["valor"],
                name="TC Mayorista A 3500 ($/USD)", mode="lines",
                line=dict(color=MARINO, width=2.4)
            ))
            fig_tc = estilizar_fig(fig_tc, titulo_x="", titulo_y="Pesos por USD", es_diaria=True, zoom_y=True, dec_hover=2)
            fig_tc.update_layout(title="Tipo de Cambio Mayorista — Com. A 3500 ($/USD)")
            st.plotly_chart(fig_tc, use_container_width=True)
        else:
            st.info("No se pudo cargar el Tipo de Cambio Mayorista.")

    st.markdown("---")
    st.markdown("**Guía rápida: Reservas Brutas vs. Reservas Netas e Instrumentos**")
    df_guia_res = pd.DataFrame({
        "Partida / Instrumento": [
            "Reservas Brutas",
            "Swap de monedas (China / PBOC)",
            "Encajes de depósitos en USD",
            "LECAPs / BONCAPs",
            "Reservas Netas (Metodología FMI)"
        ],
        "Dónde se registra": [
            "Activo del BCRA",
            "Pasivo del BCRA (en ME)",
            "Pasivo del BCRA (cuentas corrientes en USD)",
            "Tesoro Nacional (NO es pasivo del BCRA)",
            "Cálculo analítico (Brutas − Pasivos de corto plazo en ME)"
        ],
        "Impacto en liquidez": [
            "Stock total bruto en poder del BCRA",
            "Se resta de las Brutas para estimar Netas",
            "Son dólares de depositantes; se restan para estimar Netas",
            "Financian al Tesoro; el BCRA puede tener títulos en su Activo",
            "Mide el poder de fuego genuino del Banco Central"
        ]
    })
    st.dataframe(df_guia_res, use_container_width=True, hide_index=True)

# ==================== TAB 2: BASE MONETARIA Y FACTORES ====================
with tab_bm:
    df_bm = _traer_serie_bcra(["base monetaria", "total"], excluir=["variacion", "factores"], fallback_id=15, desde="2020-01-01", solo_diaria=True)
    bm_m = _a_mensual_fin(df_bm)

    if not bm_m.empty:
        bm_m["var_m"] = bm_m["valor"].pct_change(fill_method=None) * 100.0
        bm_m["var_ia"] = bm_m["valor"].pct_change(12, fill_method=None) * 100.0
        if not df_ipc_ng.empty:
            bm_real = pd.merge(bm_m, df_ipc_ng[["fecha", "indice"]], on="fecha", how="inner")
            if not bm_real.empty:
                ult_ipc_val = float(bm_real.iloc[-1]["indice"])
                bm_real["bm_real"] = bm_real["valor"] * (ult_ipc_val / bm_real["indice"])
                bm_m = pd.merge(bm_m, bm_real[["fecha", "bm_real"]], on="fecha", how="left")

        bm_f = bm_m[(bm_m["fecha"] >= f_ini) & (bm_m["fecha"] <= f_fin_limite)]
        if not bm_f.empty:
            ult_bm = bm_f.iloc[-1]
            b1, b2, b3 = st.columns(3)
            b1.metric(f"Base Monetaria ({fmt_mes_es(ult_bm['fecha'])})", f"${fmt_ar(ult_bm['valor'] / 1e6, 2)} B")
            b2.metric("Variación mensual", f"{fmt_ar(ult_bm['var_m'], 1)}%")
            b3.metric("Variación interanual", f"{fmt_ar(ult_bm['var_ia'], 1)}%")

            col_b1, col_b2 = st.columns(2)
            with col_b1:
                fig_bm = go.Figure(go.Scatter(
                    x=bm_f["fecha"], y=bm_f["valor"] / 1e6,
                    name="Base Monetaria ($ Billones)", mode="lines+markers",
                    line=dict(color=MARINO, width=2.5)
                ))
                fig_bm = estilizar_fig(fig_bm, titulo_x="", titulo_y="Billones de $", zoom_y=True, dec_hover=2)
                fig_bm.update_layout(title="Base Monetaria Nominal (Billones de $)")
                st.plotly_chart(fig_bm, use_container_width=True)

            with col_b2:
                if "bm_real" in bm_f.columns and bm_f["bm_real"].notna().any():
                    bm_rf = bm_f.dropna(subset=["bm_real"])
                    fig_bmr = go.Figure(go.Scatter(
                        x=bm_rf["fecha"], y=bm_rf["bm_real"] / 1e6,
                        name="Base Monetaria Real ($ const.)", mode="lines+markers",
                        line=dict(color=AZUL, width=2.5)
                    ))
                    fig_bmr = estilizar_fig(fig_bmr, titulo_x="", titulo_y="Billones de $ constantes", zoom_y=True, dec_hover=2)
                    fig_bmr.update_layout(title="Base Monetaria Real (a precios del último IPC)")
                    st.plotly_chart(fig_bmr, use_container_width=True)
                else:
                    st.info("Sin datos de IPC para deflactar la Base Monetaria.")

    # Factores de Explicación de la Base Monetaria (creación / absorción mensual)
    st.markdown("---")
    st.subheader("Factores de Explicación de la Base Monetaria (Variación Mensual)")
    df_f_priv = _traer_serie_bcra(["factores", "sector privado"], fallback_id=None, desde="2023-01-01")
    df_f_pub = _traer_serie_bcra(["factores", "sector publico"], fallback_id=None, desde="2023-01-01")
    df_f_bcra = _traer_serie_bcra(["factores", "operaciones", "bcra"], fallback_id=None, desde="2023-01-01")

    partes = {}
    for nom, d_raw in [("Divisas Sector Privado", df_f_priv), ("Sector Público / Tesoro", df_f_pub), ("Operaciones BCRA / Esterilización", df_f_bcra)]:
        if not d_raw.empty:
            d_tmp = d_raw.copy()
            d_tmp["mes"] = d_tmp["fecha"].dt.to_period("M").dt.to_timestamp()
            partes[nom] = d_tmp.groupby("mes")["valor"].sum()

    if partes:
        df_fac = pd.DataFrame(partes).fillna(0.0).reset_index().rename(columns={"mes": "fecha"})
        df_fac = df_fac[(df_fac["fecha"] >= f_ini) & (df_fac["fecha"] <= f_fin_limite)]
        if not df_fac.empty:
            fig_fac = go.Figure()
            colores_f = {"Divisas Sector Privado": VERDE, "Sector Público / Tesoro": TERRACOTA, "Operaciones BCRA / Esterilización": AZUL}
            for col in [c for c in df_fac.columns if c != "fecha"]:
                fig_fac.add_trace(go.Bar(x=df_fac["fecha"], y=df_fac[col] / 1e6, name=col, marker_color=colores_f.get(col, GRIS)))
            fig_fac.add_hline(y=0, line_color=GRIS, line_width=1)
            fig_fac = estilizar_fig(fig_fac, titulo_x="", titulo_y="Billones de $", dec_hover=2)
            fig_fac.update_layout(barmode="relative", title="Creación (+) y Absorción (−) Mensual de Base Monetaria")
            st.plotly_chart(fig_fac, use_container_width=True)
    else:
        st.info("Los factores diarios de explicación de Base Monetaria no respondieron en esta consulta del BCRA.")

# ==================== TAB 3: AGREGADOS MONETARIOS Y MULTIPLICADOR ====================
with tab_agg:
    df_m2 = _traer_serie_bcra(["m2", "privado"], excluir=["variacion", "pbi"], fallback_id=109, desde="2020-01-01")
    if df_m2.empty:
        df_m2 = _traer_serie_bcra(["m2"], excluir=["variacion", "pbi", "transaccional"], fallback_id=25, desde="2020-01-01")
    df_m3 = _traer_serie_bcra(["m3", "privado"], excluir=["variacion", "pbi"], fallback_id=None, desde="2020-01-01")
    df_bm_a = _traer_serie_bcra(["base monetaria", "total"], excluir=["variacion", "factores"], fallback_id=15, desde="2020-01-01", solo_diaria=True)

    m2_m = _a_mensual_prom(df_m2)
    m3_m = _a_mensual_prom(df_m3)
    bm_am = _a_mensual_prom(df_bm_a)

    if not m2_m.empty and not bm_am.empty:
        df_ag = pd.merge(m2_m.rename(columns={"valor": "m2"}), bm_am.rename(columns={"valor": "bm"}), on="fecha", how="inner")
        if not m3_m.empty:
            df_ag = pd.merge(df_ag, m3_m.rename(columns={"valor": "m3"}), on="fecha", how="left")
        df_ag["multiplicador"] = df_ag["m2"] / df_ag["bm"]

        if not df_ipc_ng.empty:
            df_ag = pd.merge(df_ag, df_ipc_ng[["fecha", "indice"]], on="fecha", how="left")
            if df_ag["indice"].notna().any():
                ult_idx = float(df_ag["indice"].dropna().iloc[-1])
                df_ag["m2_real"] = df_ag["m2"] * (ult_idx / df_ag["indice"])
                if "m3" in df_ag.columns:
                    df_ag["m3_real"] = df_ag["m3"] * (ult_idx / df_ag["indice"])

        ag_f = df_ag[(df_ag["fecha"] >= f_ini) & (df_ag["fecha"] <= f_fin_limite)]
        if not ag_f.empty:
            ult_a = ag_f.iloc[-1]
            a1, a2, a3 = st.columns(3)
            a1.metric(f"M2 ({fmt_mes_es(ult_a['fecha'])})", f"${fmt_ar(ult_a['m2'] / 1e6, 2)} B")
            a2.metric("Multiplicador (M2 / BM)", f"{fmt_ar(ult_a['multiplicador'], 2)}x")
            if "m3" in ag_f.columns and pd.notna(ult_a.get("m3")):
                a3.metric("M3 Privado", f"${fmt_ar(ult_a['m3'] / 1e6, 2)} B")
            else:
                a3.metric("Base Monetaria (prom.)", f"${fmt_ar(ult_a['bm'] / 1e6, 2)} B")

            col_a1, col_a2 = st.columns(2)
            with col_a1:
                fig_ag = go.Figure()
                if "m2_real" in ag_f.columns and ag_f["m2_real"].notna().any():
                    ag_rf = ag_f.dropna(subset=["m2_real"])
                    fig_ag.add_trace(go.Scatter(x=ag_rf["fecha"], y=ag_rf["m2_real"] / 1e6, name="M2 Real ($ const.)", line=dict(color=AZUL, width=2.5)))
                    if "m3_real" in ag_rf.columns and ag_rf["m3_real"].notna().any():
                        fig_ag.add_trace(go.Scatter(x=ag_rf["fecha"], y=ag_rf["m3_real"] / 1e6, name="M3 Real ($ const.)", line=dict(color=VERDE, width=2.3)))
                    fig_ag = estilizar_fig(fig_ag, titulo_x="", titulo_y="Billones de $ constantes", zoom_y=True, dec_hover=2)
                    fig_ag.update_layout(title="Agregados Monetarios Reales (a precios del último IPC)")
                else:
                    fig_ag.add_trace(go.Scatter(x=ag_f["fecha"], y=ag_f["m2"] / 1e6, name="M2 Nominal", line=dict(color=AZUL, width=2.5)))
                    fig_ag = estilizar_fig(fig_ag, titulo_x="", titulo_y="Billones de $", zoom_y=True, dec_hover=2)
                    fig_ag.update_layout(title="M2 Nominal (Billones de $)")
                st.plotly_chart(fig_ag, use_container_width=True)

            with col_a2:
                fig_mult = go.Figure(go.Scatter(
                    x=ag_f["fecha"], y=ag_f["multiplicador"],
                    name="Multiplicador (M2 / BM)", mode="lines+markers",
                    line=dict(color=OCRE, width=2.5)
                ))
                fig_mult = estilizar_fig(fig_mult, titulo_x="", titulo_y="Veces (x)", zoom_y=True, dec_hover=2)
                fig_mult.update_layout(title="Multiplicador Monetario (M2 / Base Monetaria)")
                st.plotly_chart(fig_mult, use_container_width=True)
    else:
        st.info("No se pudieron cargar los agregados monetarios (M2/M3) en esta consulta.")

# ==================== TAB 4: TASAS Y RENDIMIENTO REAL (SIMPLIFICADO) ====================
with tab_tasas:
    nom_tasa, ult_tasa, fecha_tasa = cargar_tasa_referencia_ult()
    df_tasa = _traer_serie_bcra(["tamar", "privados"], excluir=["tea", "dolares", "me"], fallback_id=44, desde="2022-01-01", solo_diaria=True)
    if df_tasa.empty:
        df_tasa = _traer_serie_bcra(["badlar", "privados"], excluir=["tea", "dolares", "me"], fallback_id=7, desde="2022-01-01", solo_diaria=True)

    tasa_m = _a_mensual_prom(df_tasa)
    if not tasa_m.empty and not df_ipc_ng.empty:
        tasa_m["tem"] = (tasa_m["valor"] / 12.0)
        df_tr = pd.merge(tasa_m[["fecha", "valor", "tem"]], df_ipc_ng[["fecha", "var_mensual"]], on="fecha", how="inner").dropna()
        # Ecuación de Fisher mensual exacta: (1 + TEM) / (1 + pi) - 1
        df_tr["tasa_real_m"] = (((1.0 + df_tr["tem"] / 100.0) / (1.0 + df_tr["var_mensual"] / 100.0)) - 1.0) * 100.0
        tr_f = df_tr[(df_tr["fecha"] >= f_ini) & (df_tr["fecha"] <= f_fin_limite)]

        if not tr_f.empty:
            ult_tr = tr_f.iloc[-1]
            t1, t2, t3, t4 = st.columns(4)
            t1.metric(f"{nom_tasa} (TNA)", f"{fmt_ar(ult_tasa, 1)}%" if ult_tasa else f"{fmt_ar(ult_tr['valor'], 1)}%")
            t2.metric(f"TEM ({fmt_mes_es(ult_tr['fecha'])})", f"{fmt_ar(ult_tr['tem'], 2)}%")
            t3.metric("Inflación IPC mensual", f"{fmt_ar(ult_tr['var_mensual'], 1)}%")
            t4.metric("Tasa Real Mensual (Fisher)", f"{fmt_ar(ult_tr['tasa_real_m'], 2)}%")

            col_t1, col_t2 = st.columns(2)
            with col_t1:
                fig_ti = go.Figure()
                fig_ti.add_trace(go.Scatter(x=tr_f["fecha"], y=tr_f["tem"], name="Tasa Efectiva Mensual (TEM %)", mode="lines+markers", line=dict(color=AZUL, width=2.5)))
                fig_ti.add_trace(go.Scatter(x=tr_f["fecha"], y=tr_f["var_mensual"], name="Inflación IPC Mensual (%)", mode="lines+markers", line=dict(color=TERRACOTA, width=2.5)))
                fig_ti = estilizar_fig(fig_ti, titulo_x="", titulo_y="% mensual", dec_hover=2, sufijo_y="%")
                fig_ti.update_layout(title="Tasa Mensual (TEM) vs. Inflación Mensual (%)")
                st.plotly_chart(fig_ti, use_container_width=True)

            with col_t2:
                colores_tr = [VERDE if v >= 0 else TERRACOTA for v in tr_f["tasa_real_m"]]
                fig_tr = go.Figure(go.Bar(x=tr_f["fecha"], y=tr_f["tasa_real_m"], name="Tasa Real Mensual (%)", marker_color=colores_tr))
                fig_tr.add_hline(y=0, line_color=GRIS, line_width=1)
                fig_tr = estilizar_fig(fig_tr, titulo_x="", titulo_y="% real mensual", dec_hover=2, sufijo_y="%")
                fig_tr.update_layout(title="Rendimiento Real Mensual ex-post (Ecuación de Fisher)")
                st.plotly_chart(fig_tr, use_container_width=True)

            st.markdown("**Resumen últimos 6 meses**")
            tbl_tr = tr_f.tail(6).iloc[::-1].copy()
            tbl_tr["Mes"] = tbl_tr["fecha"].apply(fmt_mes_es)
            tbl_tr["TNA (%)"] = tbl_tr["valor"].apply(lambda x: f"{fmt_ar(x, 1)}%")
            tbl_tr["TEM (%)"] = tbl_tr["tem"].apply(lambda x: f"{fmt_ar(x, 2)}%")
            tbl_tr["IPC (%)"] = tbl_tr["var_mensual"].apply(lambda x: f"{fmt_ar(x, 1)}%")
            tbl_tr["Tasa Real (%)"] = tbl_tr["tasa_real_m"].apply(lambda x: f"{fmt_ar(x, 2)}%")
            st.dataframe(tbl_tr[["Mes", "TNA (%)", "TEM (%)", "IPC (%)", "Tasa Real (%)"]], use_container_width=True, hide_index=True)
    else:
        st.info("No se pudieron cruzar las tasas de interés del BCRA con el IPC en esta consulta.")

# ==================== TAB 5: CRÉDITO AL SECTOR PRIVADO ====================
with tab_cred:
    df_cr_ars = _traer_serie_bcra(["prestamos", "sector privado", "pesos"], excluir=["variacion", "tasa"], fallback_id=None, desde="2020-01-01")
    df_cr_usd = _traer_serie_bcra(["prestamos", "sector privado", "dolares"], excluir=["variacion", "tasa"], fallback_id=None, desde="2020-01-01")

    cr_ars_m = _a_mensual_fin(df_cr_ars)
    cr_usd_m = _a_mensual_fin(df_cr_usd)

    col_c1, col_c2 = st.columns(2)
    with col_c1:
        if not cr_ars_m.empty and not df_ipc_ng.empty:
            df_ca = pd.merge(cr_ars_m, df_ipc_ng[["fecha", "indice"]], on="fecha", how="inner")
            ult_ipc_c = float(df_ca.iloc[-1]["indice"])
            df_ca["real_b"] = (df_ca["valor"] * (ult_ipc_c / df_ca["indice"])) / 1e6
            ca_f = df_ca[(df_ca["fecha"] >= f_ini) & (df_ca["fecha"] <= f_fin_limite)]
            if not ca_f.empty:
                st.metric(f"Préstamos en Pesos ({fmt_mes_es(ca_f.iloc[-1]['fecha'])})", f"${fmt_ar(ca_f.iloc[-1]['real_b'], 2)} B (reales)")
                fig_ca = go.Figure(go.Scatter(x=ca_f["fecha"], y=ca_f["real_b"], name="Crédito en $ (real)", mode="lines+markers", line=dict(color=AZUL, width=2.5)))
                fig_ca = estilizar_fig(fig_ca, titulo_x="", titulo_y="Billones de $ constantes", zoom_y=True, dec_hover=2)
                fig_ca.update_layout(title="Préstamos al Sector Privado en Pesos (Términos Reales)")
                st.plotly_chart(fig_ca, use_container_width=True)
        else:
            st.info("No se pudo cargar la serie de préstamos al sector privado en pesos.")

    with col_c2:
        if not cr_usd_m.empty:
            cu_f = cr_usd_m[(cr_usd_m["fecha"] >= f_ini) & (cr_usd_m["fecha"] <= f_fin_limite)]
            if not cu_f.empty:
                st.metric(f"Préstamos en Dólares ({fmt_mes_es(cu_f.iloc[-1]['fecha'])})", f"USD {fmt_ar(cu_f.iloc[-1]['valor'], 0)} M")
                fig_cu = go.Figure(go.Scatter(x=cu_f["fecha"], y=cu_f["valor"], name="Crédito en USD", mode="lines+markers", line=dict(color=VERDE, width=2.5)))
                fig_cu = estilizar_fig(fig_cu, titulo_x="", titulo_y="Millones de USD", zoom_y=True, dec_hover=0)
                fig_cu.update_layout(title="Préstamos al Sector Privado en Dólares (USD Millones)")
                st.plotly_chart(fig_cu, use_container_width=True)
        else:
            st.info("No se pudo cargar la serie de préstamos al sector privado en dólares.")

# ==================== TAB 6: HOJA DE BALANCE DEL BCRA (DETALLADA) ====================
with tab_bal:
    df_bal = cargar_balance_bcra_oficial()
    if df_bal.empty:
        st.info("El archivo oficial de Activos y Pasivos del BCRA (datos.gob.ar) no respondió en esta consulta.")
    else:
        col_fb = df_bal.columns[0]
        c_res = buscar_columna(df_bal, ["reservas"], excluir=["var"])
        c_tit = buscar_columna(df_bal, ["titulos_publicos|titulos"], excluir=["var"])
        c_ade = buscar_columna(df_bal, ["adelantos_transitorios|adelantos"], excluir=["var"])
        c_bm = buscar_columna(df_bal, ["base_monetaria"], excluir=["var"])
        c_gob = buscar_columna(df_bal, ["depositos_gobierno|gobierno_nacional|sector_publico"], excluir=["var"])
        c_pas_me = buscar_columna(df_bal, ["pasivos_moneda_extranjera|obligaciones_organismos|otros_pasivos"], excluir=["var"])

        cols_act = {k: v for k, v in [("Reservas Internacionales", c_res), ("Títulos Públicos", c_tit), ("Adelantos Transitorios", c_ade)] if v}
        cols_pas = {k: v for k, v in [("Base Monetaria", c_bm), ("Depósitos del Gobierno", c_gob), ("Pasivos en ME / Swap / Otros", c_pas_me)] if v}

        bal_f = df_bal[(df_bal[col_fb] >= f_ini) & (df_bal[col_fb] <= f_fin_limite)].copy()
        if bal_f.empty:
            bal_f = df_bal.tail(24).copy()

        ult_b = bal_f.iloc[-1]
        st.caption(f"Último corte disponible en el balance mensual oficial: **{fmt_mes_es(ult_b[col_fb])}**")

        col_ba, col_bp = st.columns(2)
        with col_ba:
            if cols_act:
                fig_act = go.Figure()
                pal_a = [AZUL, MARINO, OCRE]
                for idx, (nom_a, col_a) in enumerate(cols_act.items()):
                    fig_act.add_trace(go.Bar(x=bal_f[col_fb], y=bal_f[col_a] / 1e6, name=nom_a, marker_color=pal_a[idx % len(pal_a)]))
                fig_act = estilizar_fig(fig_act, titulo_x="", titulo_y="Billones de $", dec_hover=2)
                fig_act.update_layout(barmode="stack", title="Principales Partidas del ACTIVO del BCRA")
                st.plotly_chart(fig_act, use_container_width=True)
            else:
                st.info("No se identificaron columnas de Activo en el CSV del balance.")

        with col_bp:
            if cols_pas:
                fig_pas = go.Figure()
                pal_p = [VERDE, TERRACOTA, GRIS]
                for idx, (nom_p, col_p) in enumerate(cols_pas.items()):
                    fig_pas.add_trace(go.Bar(x=bal_f[col_fb], y=bal_f[col_p] / 1e6, name=nom_p, marker_color=pal_p[idx % len(pal_p)]))
                fig_pas = estilizar_fig(fig_pas, titulo_x="", titulo_y="Billones de $", dec_hover=2)
                fig_pas.update_layout(barmode="stack", title="Principales Partidas del PASIVO del BCRA")
                st.plotly_chart(fig_pas, use_container_width=True)
            else:
                st.info("No se identificaron columnas de Pasivo en el CSV del balance.")
