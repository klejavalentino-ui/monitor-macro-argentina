import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from utils import (
    HOY_STR, AZUL, MARINO, TERRACOTA, OCRE, VERDE, GRIS, CELESTE, BORDO,
    fmt_ar, fmt_mes_es, obtener_rango_fechas, estilizar_fig,
    cargar_bcra_multi, cargar_itcrm_oficial,
    cargar_balance_bcra_oficial, cargar_ipc_general
)

st.header("Sector Monetario, Cambiario y Balance del BCRA")
st.caption("Elaboración: Valentino Kleja  ·  Fuente oficial: Banco Central de la República Argentina (BCRA), INDEC y datos.gob.ar")

f_ini, f_fin_limite = obtener_rango_fechas()

# Carga concurrente de todas las series diarias oficiales del BCRA v4.0 (una sola ronda paralela)
IDS_BCRA = (
    1,    # Reservas internacionales brutas (USD M)
    4,    # Tipo de cambio minorista promedio vendedor ($/USD)
    5,    # Tipo de cambio mayorista Com. A 3500 ($/USD)
    7,    # BADLAR bancos privados (TNA %)
    12,   # Plazo fijo 30 días (TNA %)
    15,   # Base monetaria (Mill. $)
    44,   # TAMAR bancos privados (TNA %)
    47,   # Factor BM: Compras netas de divisas sector privado
    48,   # Factor BM: Compras netas de divisas Tesoro Nacional
    49,   # Factor BM: Adelantos transitorios al Tesoro
    50,   # Factor BM: Transferencia de utilidades al Tesoro
    51,   # Factor BM: Resto operaciones con el Tesoro
    52,   # Factor BM: Operaciones de pases
    58,   # Factor BM: Operaciones con LEFI
    59,   # Factor BM: Otras operaciones
    78,   # Factor Reservas: Compra de divisas (USD M)
    79,   # Factor Reservas: Organismos internacionales (USD M)
    80,   # Factor Reservas: Otras operaciones sector público (USD M)
    81,   # Factor Reservas: Efectivo mínimo (USD M)
    100,  # Depósitos sector privado en pesos (Mill. $)
    108,  # Depósitos sector privado en dólares (USD M)
    109,  # M2 Total (Mill. $)
    117,  # Préstamos sector privado en pesos (Mill. $)
    125,  # Préstamos sector privado en dólares (USD M)
    197,  # M2 Transaccional del sector privado (Mill. $)
)

bcra = cargar_bcra_multi(IDS_BCRA, desde="2020-01-01")

try:
    df_ipc_ng, _ = cargar_ipc_general()
except Exception:
    df_ipc_ng = pd.DataFrame()

def _get_bcra(id_var):
    return bcra.get(id_var, pd.DataFrame(columns=["fecha", "valor"]))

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

def _a_mensual_suma(df):
    if df.empty:
        return pd.Series(dtype=float)
    d = df.copy()
    d["mes"] = d["fecha"].dt.to_period("M").dt.to_timestamp()
    return d.groupby("mes")["valor"].sum()

# ------------------------------------------------------------------
# 7 PESTAÑAS DEL MÓDULO MONETARIO Y CAMBIARIO
# ------------------------------------------------------------------
tab_tc, tab_res, tab_bm, tab_agg, tab_tasas, tab_cred, tab_bal = st.tabs([
    "Tipo de Cambio y Bandas",
    "Reservas Internacionales",
    "Base Monetaria",
    "Agregados y Depósitos",
    "Tasas y Rendimiento Real",
    "Crédito al Sector Privado",
    "Balance del BCRA"
])

# ==================== TAB 1: TIPO DE CAMBIO, BANDAS E ITCRM ====================
with tab_tc:
    st.subheader("1. Tipo de Cambio Mayorista, Minorista y Bandas de Flotación")
    df_tc_may = _get_bcra(5)
    df_tc_min = _get_bcra(4)

    tc_f = df_tc_may[(df_tc_may["fecha"] >= f_ini) & (df_tc_may["fecha"] <= f_fin_limite)] if not df_tc_may.empty else pd.DataFrame()
    tc_min_f = df_tc_min[(df_tc_min["fecha"] >= f_ini) & (df_tc_min["fecha"] <= f_fin_limite)] if not df_tc_min.empty else pd.DataFrame()

    if not tc_f.empty:
        tc_cierre = float(tc_f.iloc[-1]["valor"])
        fecha_tc = tc_f.iloc[-1]["fecha"].strftime("%d/%m/%Y")
        var_30d = ((tc_cierre / float(tc_f.iloc[-22]["valor"])) - 1.0) * 100.0 if len(tc_f) > 22 else np.nan
        tc_min_u = float(tc_min_f.iloc[-1]["valor"]) if not tc_min_f.empty else None

        # Bandas de flotación del régimen cambiario vigente desde 14/04/2025 ($1.000 - $1.400 con ajuste ±1% mensual)
        f_regimen = pd.Timestamp("2025-04-14")
        fechas_b = pd.date_range(start=f_regimen, end=max(tc_f["fecha"].max(), pd.Timestamp(HOY_STR)), freq="B")
        meses_t = (fechas_b - f_regimen).days / 30.4375
        df_techo_f = pd.DataFrame({"fecha": fechas_b, "valor": 1400.0 * (1.01 ** meses_t)})
        df_piso_f = pd.DataFrame({"fecha": fechas_b, "valor": 1000.0 * (0.99 ** meses_t)})
        df_techo_f = df_techo_f[(df_techo_f["fecha"] >= f_ini) & (df_techo_f["fecha"] <= f_fin_limite)]
        df_piso_f = df_piso_f[(df_piso_f["fecha"] >= f_ini) & (df_piso_f["fecha"] <= f_fin_limite)]

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Dólar Mayorista (A 3500)", f"${fmt_ar(tc_cierre, 2)}", delta=f"Al {fecha_tc}", delta_color="off")
        c2.metric("Dólar Minorista (Prom. BCRA)", f"${fmt_ar(tc_min_u, 2)}" if tc_min_u else "—")
        c3.metric("Variación (~30 días)", f"{fmt_ar(var_30d, 1)}%" if pd.notna(var_30d) else "—")
        if not df_techo_f.empty:
            techo_u = float(df_techo_f.iloc[-1]["valor"])
            piso_u = float(df_piso_f.iloc[-1]["valor"])
            c4.metric(
                "Margen al Techo de Banda",
                f"{fmt_ar((techo_u / tc_cierre - 1.0) * 100.0, 1)}%",
                delta=f"Banda: ${fmt_ar(piso_u, 0)} – ${fmt_ar(techo_u, 0)}",
                delta_color="off"
            )
        else:
            c4.metric("Margen al Techo de Banda", "—")

        fig_tc = go.Figure()
        fig_tc.add_trace(go.Scatter(
            x=tc_f["fecha"], y=tc_f["valor"],
            name="TC Mayorista (A 3500)", line=dict(color=AZUL, width=2.5)
        ))
        if not tc_min_f.empty:
            fig_tc.add_trace(go.Scatter(
                x=tc_min_f["fecha"], y=tc_min_f["valor"],
                name="TC Minorista (Prom. Vendedor)", line=dict(color=CELESTE, width=1.8, dash="dot")
            ))
        if not df_techo_f.empty and not df_piso_f.empty:
            fig_tc.add_trace(go.Scatter(
                x=df_techo_f["fecha"], y=df_techo_f["valor"],
                name="Techo de Banda", line=dict(color=TERRACOTA, dash="dash", width=2)
            ))
            fig_tc.add_trace(go.Scatter(
                x=df_piso_f["fecha"], y=df_piso_f["valor"],
                name="Piso de Banda", line=dict(color=GRIS, dash="dash", width=2),
                fill="tonexty", fillcolor="rgba(43,91,108,0.07)"
            ))
        fig_tc = estilizar_fig(fig_tc, titulo_y="Pesos por USD", es_diaria=True, zoom_y=True, dec_hover=2, fuente="BCRA")
        fig_tc.update_layout(title="Tipo de Cambio Nominal y Bandas de Flotación ($/USD)")
        st.plotly_chart(fig_tc, use_container_width=True)
    else:
        st.info("No se pudo cargar el Tipo de Cambio Mayorista del BCRA en esta consulta.")

    # --- Bloque 2: Variación del Tipo de Cambio vs Inflación ---
    st.markdown("---")
    st.subheader("2. Tipo de Cambio vs. Inflación — ¿Se apreció o se depreció el peso?")

    if not df_tc_may.empty and not df_ipc_ng.empty:
        tc_m = df_tc_may.set_index("fecha")["valor"].resample("MS").mean()
        df_comp = pd.DataFrame({"tc": tc_m})
        df_comp["var_tc_m"] = df_comp["tc"].pct_change(fill_method=None) * 100.0
        df_comp = df_comp.join(df_ipc_ng.set_index("fecha")[["indice", "var_mensual"]], how="inner").dropna()
        comp_f = df_comp[(df_comp.index >= f_ini) & (df_comp.index <= f_fin_limite)].copy()

        if len(comp_f) >= 2:
            var_tc_acum = (comp_f["tc"].iloc[-1] / comp_f["tc"].iloc[0] - 1.0) * 100.0
            var_ipc_acum = (comp_f["indice"].iloc[-1] / comp_f["indice"].iloc[0] - 1.0) * 100.0
            var_tcr_acum = (((1.0 + var_tc_acum / 100.0) / (1.0 + var_ipc_acum / 100.0)) - 1.0) * 100.0
            estado = "Apreciación real del peso" if var_tcr_acum < 0 else "Depreciación real del peso"
            comp_f["tcr_base100"] = ((comp_f["tc"] / comp_f["indice"]) / (comp_f["tc"].iloc[0] / comp_f["indice"].iloc[0])) * 100.0

            r1, r2, r3 = st.columns(3)
            r1.metric(f"Variación del Dólar ({fmt_mes_es(comp_f.index[0])} – {fmt_mes_es(comp_f.index[-1])})", f"{fmt_ar(var_tc_acum, 1)}%")
            r2.metric("Inflación acumulada (mismo período)", f"{fmt_ar(var_ipc_acum, 1)}%")
            r3.metric(estado, f"{fmt_ar(abs(var_tcr_acum), 1)}%", delta=f"TCR local: {fmt_ar(var_tcr_acum, 1)}%", delta_color="off")

            col_tc1, col_tc2 = st.columns(2)
            with col_tc1:
                fig_vs = go.Figure()
                fig_vs.add_trace(go.Bar(x=comp_f.index, y=comp_f["var_tc_m"], name="Var. mensual Dólar (%)", marker_color=AZUL))
                fig_vs.add_trace(go.Bar(x=comp_f.index, y=comp_f["var_mensual"], name="Inflación mensual IPC (%)", marker_color=TERRACOTA))
                fig_vs = estilizar_fig(fig_vs, titulo_y="% mensual", dec_hover=2, sufijo_y="%", fuente="BCRA e INDEC")
                fig_vs.update_layout(barmode="group", title="Variación Mensual: Dólar Mayorista vs. IPC (%)")
                st.plotly_chart(fig_vs, use_container_width=True)

            with col_tc2:
                fig_tcr = go.Figure(go.Scatter(
                    x=comp_f.index, y=comp_f["tcr_base100"],
                    name="TCR Local (Base 100)", mode="lines+markers",
                    line=dict(color=MARINO, width=2.4)
                ))
                fig_tcr.add_hline(y=100, line_dash="dot", line_color=GRIS)
                fig_tcr = estilizar_fig(fig_tcr, titulo_y="Índice (Base 100)", zoom_y=True, dec_hover=1, fuente="BCRA e INDEC")
                fig_tcr.update_layout(title="Tipo de Cambio Real Local (Base 100 al inicio del rango)")
                st.plotly_chart(fig_tcr, use_container_width=True)

    # --- Bloque 3: ITCRM (Tipo de Cambio Real Multilateral y Bilaterales) ---
    st.markdown("---")
    st.subheader("3. Índice de Tipo de Cambio Real Multilateral (ITCRM — BCRA)")
    df_itcrm = cargar_itcrm_oficial()
    if not df_itcrm.empty:
        it_f = df_itcrm[(df_itcrm["fecha"] >= f_ini) & (df_itcrm["fecha"] <= f_fin_limite)]
        if it_f.empty:
            it_f = df_itcrm.tail(24)
        ult_it = it_f.iloc[-1]
        prom_hist = float(df_itcrm["ITCRM"].mean())

        i1, i2, i3, i4 = st.columns(4)
        i1.metric(f"ITCRM ({fmt_mes_es(ult_it['fecha'])})", f"{fmt_ar(ult_it['ITCRM'], 1)}", delta=f"Prom. 2017–hoy: {fmt_ar(prom_hist, 1)}", delta_color="off")
        i2.metric("TCR Bilateral EE.UU.", f"{fmt_ar(ult_it.get('EE.UU.'), 1)}")
        i3.metric("TCR Bilateral Brasil", f"{fmt_ar(ult_it.get('Brasil'), 1)}")
        i4.metric("TCR Bilateral China", f"{fmt_ar(ult_it.get('China'), 1)}")

        paises_it = st.multiselect(
            "Series de Tipo de Cambio Real a graficar (Base 17-Dic-2015 = 100):",
            options=["ITCRM", "EE.UU.", "Brasil", "China", "Zona Euro"],
            default=["ITCRM", "EE.UU.", "Brasil"],
            key="sel_itcrm"
        )
        if paises_it:
            col_it = {"ITCRM": MARINO, "EE.UU.": AZUL, "Brasil": VERDE, "China": TERRACOTA, "Zona Euro": OCRE}
            fig_it = go.Figure()
            for p in paises_it:
                if p in it_f.columns:
                    fig_it.add_trace(go.Scatter(
                        x=it_f["fecha"], y=it_f[p], name=p, mode="lines",
                        line=dict(color=col_it.get(p, AZUL), width=2.8 if p == "ITCRM" else 2.0)
                    ))
            fig_it.add_hline(y=100, line_dash="dot", line_color=GRIS, annotation_text="Base 100 (Dic-2015)")
            fig_it = estilizar_fig(fig_it, titulo_y="Índice (Dic-2015 = 100)", zoom_y=True, dec_hover=1, fuente="BCRA / datos.gob.ar")
            fig_it.update_layout(title="Competitividad Cambiaria — ITCRM y Bilaterales Principales")
            st.plotly_chart(fig_it, use_container_width=True)
    else:
        st.info("No se pudieron cargar las series del ITCRM en esta consulta.")

# ==================== TAB 2: RESERVAS INTERNACIONALES ====================
with tab_res:
    df_res = _get_bcra(1)
    res_f = df_res[(df_res["fecha"] >= f_ini) & (df_res["fecha"] <= f_fin_limite)] if not df_res.empty else pd.DataFrame()

    c1, c2, c3, c4 = st.columns(4)
    if not res_f.empty:
        ult_r = float(res_f.iloc[-1]["valor"])
        prev_r = float(res_f.iloc[0]["valor"])
        max_r = float(res_f["valor"].max())
        min_r = float(res_f["valor"].min())
        diff_r = ult_r - prev_r
        c1.metric("Reservas Brutas BCRA", f"USD {fmt_ar(ult_r, 0)} M", delta=f"Al {res_f.iloc[-1]['fecha'].strftime('%d/%m/%Y')}", delta_color="off")
        c2.metric("Variación en el rango", f"{'+' if diff_r >= 0 else ''}{fmt_ar(diff_r, 0)} M USD")
        c3.metric("Máximo en el rango", f"USD {fmt_ar(max_r, 0)} M")
        c4.metric("Mínimo en el rango", f"USD {fmt_ar(min_r, 0)} M")
    else:
        c1.metric("Reservas Brutas BCRA", "—")
        c2.metric("Variación en el rango", "—")
        c3.metric("Máximo en el rango", "—")
        c4.metric("Mínimo en el rango", "—")

    col1, col2 = st.columns(2)
    with col1:
        if not res_f.empty:
            fig_r = go.Figure(go.Scatter(
                x=res_f["fecha"], y=res_f["valor"],
                name="Reservas Brutas (USD M)", mode="lines",
                line=dict(color=AZUL, width=2.4), fill="tozeroy", fillcolor="rgba(43,91,108,0.10)"
            ))
            fig_r = estilizar_fig(fig_r, titulo_y="Millones de USD", es_diaria=True, zoom_y=True, dec_hover=0, fuente="BCRA")
            fig_r.update_layout(title="Reservas Internacionales Brutas del BCRA (USD Millones)")
            st.plotly_chart(fig_r, use_container_width=True)
        else:
            st.info("No se pudieron cargar las Reservas Internacionales en esta consulta.")

    with col2:
        # Factores mensuales de variación de Reservas (BCRA IDs 78, 79, 80, 81)
        partes_r = {}
        for nom_r, iv_r in [
            ("Compra de Divisas (MULC)", 78),
            ("Organismos Internacionales", 79),
            ("Otras Oper. Sector Público", 80),
            ("Efectivo Mínimo (Encajes)", 81),
        ]:
            s_m = _a_mensual_suma(_get_bcra(iv_r))
            if not s_m.empty:
                partes_r[nom_r] = s_m
        if partes_r:
            df_fr = pd.DataFrame(partes_r).fillna(0.0).reset_index().rename(columns={"mes": "fecha"})
            df_fr = df_fr[(df_fr["fecha"] >= f_ini) & (df_fr["fecha"] <= f_fin_limite)]
            if not df_fr.empty:
                col_fr = {
                    "Compra de Divisas (MULC)": VERDE,
                    "Organismos Internacionales": AZUL,
                    "Otras Oper. Sector Público": TERRACOTA,
                    "Efectivo Mínimo (Encajes)": OCRE,
                }
                fig_fr = go.Figure()
                for col in [c for c in df_fr.columns if c != "fecha"]:
                    fig_fr.add_trace(go.Bar(x=df_fr["fecha"], y=df_fr[col], name=col, marker_color=col_fr.get(col, GRIS)))
                fig_fr.add_hline(y=0, line_color=GRIS, line_width=1)
                fig_fr = estilizar_fig(fig_fr, titulo_y="Millones de USD", dec_hover=0, fuente="BCRA")
                fig_fr.update_layout(barmode="relative", title="Factores de Variación Mensual de Reservas (USD Millones)")
                st.plotly_chart(fig_fr, use_container_width=True)
        else:
            st.info("Sin datos de factores de variación de reservas.")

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

# ==================== TAB 3: BASE MONETARIA Y FACTORES ====================
with tab_bm:
    df_bm = _get_bcra(15)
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
                fig_bm = estilizar_fig(fig_bm, titulo_y="Billones de $", zoom_y=True, dec_hover=2, fuente="BCRA")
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
                    fig_bmr = estilizar_fig(fig_bmr, titulo_y="Billones de $ constantes", zoom_y=True, dec_hover=2, fuente="BCRA e INDEC")
                    fig_bmr.update_layout(title="Base Monetaria Real (a precios del último IPC)")
                    st.plotly_chart(fig_bmr, use_container_width=True)
                else:
                    st.info("Sin datos de IPC para deflactar la Base Monetaria.")

    # Factores de Explicación de la Base Monetaria (IDs exactos BCRA 47-59)
    st.markdown("---")
    st.subheader("Factores de Explicación de la Base Monetaria (Variación Mensual)")
    s_priv = _a_mensual_suma(_get_bcra(47))
    s_tes = (
        _a_mensual_suma(_get_bcra(48)).add(_a_mensual_suma(_get_bcra(49)), fill_value=0)
        .add(_a_mensual_suma(_get_bcra(50)), fill_value=0)
        .add(_a_mensual_suma(_get_bcra(51)), fill_value=0)
    )
    s_bcra = (
        _a_mensual_suma(_get_bcra(52)).add(_a_mensual_suma(_get_bcra(58)), fill_value=0)
        .add(_a_mensual_suma(_get_bcra(59)), fill_value=0)
    )
    partes = {k: v for k, v in [
        ("Divisas Sector Privado", s_priv),
        ("Sector Público / Tesoro", s_tes),
        ("Operaciones BCRA / Esterilización / Otros", s_bcra),
    ] if not v.empty}

    if partes:
        df_fac = pd.DataFrame(partes).fillna(0.0).reset_index().rename(columns={"mes": "fecha"})
        df_fac = df_fac[(df_fac["fecha"] >= f_ini) & (df_fac["fecha"] <= f_fin_limite)]
        if not df_fac.empty:
            fig_fac = go.Figure()
            colores_f = {
                "Divisas Sector Privado": VERDE,
                "Sector Público / Tesoro": TERRACOTA,
                "Operaciones BCRA / Esterilización / Otros": AZUL,
            }
            for col in [c for c in df_fac.columns if c != "fecha"]:
                fig_fac.add_trace(go.Bar(x=df_fac["fecha"], y=df_fac[col] / 1e6, name=col, marker_color=colores_f.get(col, GRIS)))
            fig_fac.add_hline(y=0, line_color=GRIS, line_width=1)
            fig_fac = estilizar_fig(fig_fac, titulo_y="Billones de $", dec_hover=2, fuente="BCRA")
            fig_fac.update_layout(barmode="relative", title="Creación (+) y Absorción (−) Mensual de Base Monetaria")
            st.plotly_chart(fig_fac, use_container_width=True)
    else:
        st.info("Los factores de explicación de Base Monetaria no respondieron en esta consulta.")

# ==================== TAB 4: AGREGADOS MONETARIOS Y DEPÓSITOS ====================
with tab_agg:
    m2_m = _a_mensual_prom(_get_bcra(109))
    m2p_m = _a_mensual_prom(_get_bcra(197))
    bm_am = _a_mensual_prom(_get_bcra(15))
    dep_ars_m = _a_mensual_fin(_get_bcra(100))
    dep_usd_m = _a_mensual_fin(_get_bcra(108))

    if not m2_m.empty and not bm_am.empty:
        df_ag = pd.merge(m2_m.rename(columns={"valor": "m2"}), bm_am.rename(columns={"valor": "bm"}), on="fecha", how="inner")
        if not m2p_m.empty:
            df_ag = pd.merge(df_ag, m2p_m.rename(columns={"valor": "m2_priv"}), on="fecha", how="left")
        df_ag["multiplicador"] = df_ag["m2"] / df_ag["bm"]

        if not df_ipc_ng.empty:
            df_ag = pd.merge(df_ag, df_ipc_ng[["fecha", "indice"]], on="fecha", how="left")
            if df_ag["indice"].notna().any():
                ult_idx = float(df_ag["indice"].dropna().iloc[-1])
                df_ag["m2_real"] = df_ag["m2"] * (ult_idx / df_ag["indice"])
                if "m2_priv" in df_ag.columns:
                    df_ag["m2_priv_real"] = df_ag["m2_priv"] * (ult_idx / df_ag["indice"])

        ag_f = df_ag[(df_ag["fecha"] >= f_ini) & (df_ag["fecha"] <= f_fin_limite)]
        if not ag_f.empty:
            ult_a = ag_f.iloc[-1]
            a1, a2, a3, a4 = st.columns(4)
            a1.metric(f"M2 Total ({fmt_mes_es(ult_a['fecha'])})", f"${fmt_ar(ult_a['m2'] / 1e6, 2)} B")
            a2.metric("M2 Transaccional Privado", f"${fmt_ar(ult_a['m2_priv'] / 1e6, 2)} B" if pd.notna(ult_a.get("m2_priv")) else "—")
            a3.metric("Multiplicador (M2 / BM)", f"{fmt_ar(ult_a['multiplicador'], 2)}x")
            if not dep_usd_m.empty:
                a4.metric("Depósitos Privados en USD", f"USD {fmt_ar(dep_usd_m.iloc[-1]['valor'], 0)} M")
            else:
                a4.metric("Base Monetaria (prom.)", f"${fmt_ar(ult_a['bm'] / 1e6, 2)} B")

            col_a1, col_a2 = st.columns(2)
            with col_a1:
                fig_ag = go.Figure()
                if "m2_real" in ag_f.columns and ag_f["m2_real"].notna().any():
                    ag_rf = ag_f.dropna(subset=["m2_real"])
                    fig_ag.add_trace(go.Scatter(x=ag_rf["fecha"], y=ag_rf["m2_real"] / 1e6, name="M2 Total Real", line=dict(color=AZUL, width=2.5)))
                    if "m2_priv_real" in ag_rf.columns and ag_rf["m2_priv_real"].notna().any():
                        fig_ag.add_trace(go.Scatter(x=ag_rf["fecha"], y=ag_rf["m2_priv_real"] / 1e6, name="M2 Transaccional Privado Real", line=dict(color=VERDE, width=2.3)))
                    fig_ag = estilizar_fig(fig_ag, titulo_y="Billones de $ constantes", zoom_y=True, dec_hover=2, fuente="BCRA e INDEC")
                    fig_ag.update_layout(title="Agregados Monetarios Reales (a precios del último IPC)")
                else:
                    fig_ag.add_trace(go.Scatter(x=ag_f["fecha"], y=ag_f["m2"] / 1e6, name="M2 Nominal", line=dict(color=AZUL, width=2.5)))
                    fig_ag = estilizar_fig(fig_ag, titulo_y="Billones de $", zoom_y=True, dec_hover=2, fuente="BCRA")
                    fig_ag.update_layout(title="M2 Nominal (Billones de $)")
                st.plotly_chart(fig_ag, use_container_width=True)

            with col_a2:
                fig_mult = go.Figure(go.Scatter(
                    x=ag_f["fecha"], y=ag_f["multiplicador"],
                    name="Multiplicador (M2 / BM)", mode="lines+markers",
                    line=dict(color=OCRE, width=2.5)
                ))
                fig_mult = estilizar_fig(fig_mult, titulo_y="Veces (x)", zoom_y=True, dec_hover=2, fuente="BCRA")
                fig_mult.update_layout(title="Multiplicador Monetario (M2 / Base Monetaria)")
                st.plotly_chart(fig_mult, use_container_width=True)

    # Depósitos Privados en Pesos (Reales) y en Dólares
    if not dep_usd_m.empty or not dep_ars_m.empty:
        st.markdown("---")
        col_d1, col_d2 = st.columns(2)
        with col_d1:
            if not dep_ars_m.empty and not df_ipc_ng.empty:
                da = pd.merge(dep_ars_m, df_ipc_ng[["fecha", "indice"]], on="fecha", how="inner")
                if not da.empty:
                    ult_i = float(da.iloc[-1]["indice"])
                    da["real_b"] = (da["valor"] * (ult_i / da["indice"])) / 1e6
                    da_f = da[(da["fecha"] >= f_ini) & (da["fecha"] <= f_fin_limite)]
                    if not da_f.empty:
                        fig_da = go.Figure(go.Scatter(x=da_f["fecha"], y=da_f["real_b"], name="Depósitos $ (real)", mode="lines+markers", line=dict(color=MARINO, width=2.4)))
                        fig_da = estilizar_fig(fig_da, titulo_y="Billones de $ constantes", zoom_y=True, dec_hover=2, fuente="BCRA e INDEC")
                        fig_da.update_layout(title="Depósitos del Sector Privado en Pesos (Términos Reales)")
                        st.plotly_chart(fig_da, use_container_width=True)
        with col_d2:
            if not dep_usd_m.empty:
                du_f = dep_usd_m[(dep_usd_m["fecha"] >= f_ini) & (dep_usd_m["fecha"] <= f_fin_limite)]
                if not du_f.empty:
                    fig_du = go.Figure(go.Scatter(
                        x=du_f["fecha"], y=du_f["valor"], name="Depósitos Privados USD",
                        mode="lines+markers", line=dict(color=VERDE, width=2.4),
                        fill="tozeroy", fillcolor="rgba(42,157,143,0.10)"
                    ))
                    fig_du = estilizar_fig(fig_du, titulo_y="Millones de USD", zoom_y=True, dec_hover=0, fuente="BCRA")
                    fig_du.update_layout(title="Depósitos del Sector Privado en Dólares (USD Millones)")
                    st.plotly_chart(fig_du, use_container_width=True)

# ==================== TAB 5: TASAS Y RENDIMIENTO REAL ====================
with tab_tasas:
    df_tamar = _get_bcra(44)
    df_badlar = _get_bcra(7)
    df_pf30 = _get_bcra(12)

    df_tasa_ref = df_tamar if not df_tamar.empty else df_badlar
    nom_tasa = "TAMAR Bancos Privados" if not df_tamar.empty else "BADLAR Bancos Privados"

    tasa_m = _a_mensual_prom(df_tasa_ref)
    if not tasa_m.empty and not df_ipc_ng.empty:
        tasa_m["tem"] = tasa_m["valor"] / 12.0
        df_tr = pd.merge(tasa_m[["fecha", "valor", "tem"]], df_ipc_ng[["fecha", "var_mensual"]], on="fecha", how="inner").dropna()
        df_tr["tasa_real_m"] = (((1.0 + df_tr["tem"] / 100.0) / (1.0 + df_tr["var_mensual"] / 100.0)) - 1.0) * 100.0
        tr_f = df_tr[(df_tr["fecha"] >= f_ini) & (df_tr["fecha"] <= f_fin_limite)]

        if not tr_f.empty:
            ult_tr = tr_f.iloc[-1]
            ult_tna_d = float(df_tasa_ref.iloc[-1]["valor"])
            ult_pf_d = float(df_pf30.iloc[-1]["valor"]) if not df_pf30.empty else None

            t1, t2, t3, t4 = st.columns(4)
            t1.metric(f"{nom_tasa} (TNA)", f"{fmt_ar(ult_tna_d, 1)}%", delta=f"Al {df_tasa_ref.iloc[-1]['fecha'].strftime('%d/%m/%Y')}", delta_color="off")
            t2.metric("Plazo Fijo 30 días (TNA)", f"{fmt_ar(ult_pf_d, 1)}%" if ult_pf_d else "—")
            t3.metric(f"TEM ({fmt_mes_es(ult_tr['fecha'])})", f"{fmt_ar(ult_tr['tem'], 2)}%", delta=f"IPC: {fmt_ar(ult_tr['var_mensual'], 1)}%", delta_color="off")
            t4.metric("Tasa Real Mensual (Fisher)", f"{fmt_ar(ult_tr['tasa_real_m'], 2)}%")

            col_t1, col_t2 = st.columns(2)
            with col_t1:
                fig_ti = go.Figure()
                fig_ti.add_trace(go.Scatter(x=tr_f["fecha"], y=tr_f["tem"], name="Tasa Efectiva Mensual (TEM %)", mode="lines+markers", line=dict(color=AZUL, width=2.5)))
                fig_ti.add_trace(go.Scatter(x=tr_f["fecha"], y=tr_f["var_mensual"], name="Inflación IPC Mensual (%)", mode="lines+markers", line=dict(color=TERRACOTA, width=2.5)))
                fig_ti = estilizar_fig(fig_ti, titulo_y="% mensual", dec_hover=2, sufijo_y="%", fuente="BCRA e INDEC")
                fig_ti.update_layout(title="Tasa Mensual (TEM) vs. Inflación Mensual (%)")
                st.plotly_chart(fig_ti, use_container_width=True)

            with col_t2:
                colores_tr = [VERDE if v >= 0 else TERRACOTA for v in tr_f["tasa_real_m"]]
                fig_tr = go.Figure(go.Bar(x=tr_f["fecha"], y=tr_f["tasa_real_m"], name="Tasa Real Mensual (%)", marker_color=colores_tr))
                fig_tr.add_hline(y=0, line_color=GRIS, line_width=1)
                fig_tr = estilizar_fig(fig_tr, titulo_y="% real mensual", dec_hover=2, sufijo_y="%", fuente="BCRA e INDEC")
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

# ==================== TAB 6: CRÉDITO AL SECTOR PRIVADO ====================
with tab_cred:
    cr_ars_m = _a_mensual_fin(_get_bcra(117))
    cr_usd_m = _a_mensual_fin(_get_bcra(125))

    col_c1, col_c2 = st.columns(2)
    with col_c1:
        if not cr_ars_m.empty and not df_ipc_ng.empty:
            df_ca = pd.merge(cr_ars_m, df_ipc_ng[["fecha", "indice"]], on="fecha", how="inner")
            ult_ipc_c = float(df_ca.iloc[-1]["indice"])
            df_ca["real_b"] = (df_ca["valor"] * (ult_ipc_c / df_ca["indice"])) / 1e6
            df_ca["var_ia"] = df_ca["real_b"].pct_change(12, fill_method=None) * 100.0
            ca_f = df_ca[(df_ca["fecha"] >= f_ini) & (df_ca["fecha"] <= f_fin_limite)]
            if not ca_f.empty:
                u_ca = ca_f.iloc[-1]
                st.metric(
                    f"Préstamos en Pesos ({fmt_mes_es(u_ca['fecha'])})",
                    f"${fmt_ar(u_ca['real_b'], 2)} B (reales)",
                    delta=f"Var. real i.a.: {fmt_ar(u_ca['var_ia'], 1)}%" if pd.notna(u_ca["var_ia"]) else None
                )
                fig_ca = go.Figure(go.Scatter(x=ca_f["fecha"], y=ca_f["real_b"], name="Crédito en $ (real)", mode="lines+markers", line=dict(color=AZUL, width=2.5)))
                fig_ca = estilizar_fig(fig_ca, titulo_y="Billones de $ constantes", zoom_y=True, dec_hover=2, fuente="BCRA e INDEC")
                fig_ca.update_layout(title="Préstamos al Sector Privado en Pesos (Términos Reales)")
                st.plotly_chart(fig_ca, use_container_width=True)
        else:
            st.info("No se pudo cargar la serie de préstamos al sector privado en pesos.")

    with col_c2:
        if not cr_usd_m.empty:
            cr_usd_m["var_ia"] = cr_usd_m["valor"].pct_change(12, fill_method=None) * 100.0
            cu_f = cr_usd_m[(cr_usd_m["fecha"] >= f_ini) & (cr_usd_m["fecha"] <= f_fin_limite)]
            if not cu_f.empty:
                u_cu = cu_f.iloc[-1]
                st.metric(
                    f"Préstamos en Dólares ({fmt_mes_es(u_cu['fecha'])})",
                    f"USD {fmt_ar(u_cu['valor'], 0)} M",
                    delta=f"Var. i.a.: {fmt_ar(u_cu['var_ia'], 1)}%" if pd.notna(u_cu["var_ia"]) else None
                )
                fig_cu = go.Figure(go.Scatter(x=cu_f["fecha"], y=cu_f["valor"], name="Crédito en USD", mode="lines+markers", line=dict(color=VERDE, width=2.5)))
                fig_cu = estilizar_fig(fig_cu, titulo_y="Millones de USD", zoom_y=True, dec_hover=0, fuente="BCRA")
                fig_cu.update_layout(title="Préstamos al Sector Privado en Dólares (USD Millones)")
                st.plotly_chart(fig_cu, use_container_width=True)
        else:
            st.info("No se pudo cargar la serie de préstamos al sector privado en dólares.")

# ==================== TAB 7: HOJA DE BALANCE DEL BCRA ====================
with tab_bal:
    df_bal = cargar_balance_bcra_oficial()
    if df_bal.empty:
        st.info("El balance mensual oficial del BCRA (datos.gob.ar) no respondió en esta consulta.")
    else:
        bal_f = df_bal[(df_bal["fecha"] >= f_ini) & (df_bal["fecha"] <= f_fin_limite)].copy()
        if bal_f.empty:
            bal_f = df_bal.tail(24).copy()

        ult_b = bal_f.iloc[-1]
        st.caption(f"Último corte disponible en el balance mensual oficial (dataset 300.1): **{fmt_mes_es(ult_b['fecha'])}** — Expresado en Billones de $")

        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Reservas (Activo)", f"${fmt_ar(ult_b.get('Reservas Internacionales'), 2)} B")
        k2.metric("Títulos Públicos (Activo)", f"${fmt_ar(ult_b.get('Títulos Públicos'), 2)} B")
        k3.metric("Base Monetaria (Pasivo)", f"${fmt_ar(ult_b.get('Base Monetaria'), 2)} B")
        k4.metric("Depósitos Gobierno (Pasivo)", f"${fmt_ar(ult_b.get('Depósitos del Gobierno'), 2)} B")

        cols_act = [c for c in ["Reservas Internacionales", "Títulos Públicos", "Otros Activos"] if c in bal_f.columns]
        cols_pas = [c for c in ["Base Monetaria", "Depósitos del Gobierno", "Obligaciones Org. Internac.", "Títulos Emitidos por BCRA", "Operaciones de Pase"] if c in bal_f.columns]

        col_ba, col_bp = st.columns(2)
        with col_ba:
            fig_act = go.Figure()
            pal_a = [AZUL, MARINO, OCRE]
            for idx, col_a in enumerate(cols_act):
                fig_act.add_trace(go.Bar(x=bal_f["fecha"], y=bal_f[col_a], name=col_a, marker_color=pal_a[idx % len(pal_a)]))
            fig_act = estilizar_fig(fig_act, titulo_y="Billones de $", dec_hover=2, fuente="BCRA / datos.gob.ar")
            fig_act.update_layout(barmode="stack", title="Principales Partidas del ACTIVO del BCRA")
            st.plotly_chart(fig_act, use_container_width=True)

        with col_bp:
            fig_pas = go.Figure()
            pal_p = [VERDE, TERRACOTA, MARINO, OCRE, GRIS]
            for idx, col_p in enumerate(cols_pas):
                if bal_f[col_p].abs().sum() > 0.01:
                    fig_pas.add_trace(go.Bar(x=bal_f["fecha"], y=bal_f[col_p], name=col_p, marker_color=pal_p[idx % len(pal_p)]))
            fig_pas = estilizar_fig(fig_pas, titulo_y="Billones de $", dec_hover=2, fuente="BCRA / datos.gob.ar")
            fig_pas.update_layout(barmode="stack", title="Principales Partidas del PASIVO del BCRA")
            st.plotly_chart(fig_pas, use_container_width=True)
