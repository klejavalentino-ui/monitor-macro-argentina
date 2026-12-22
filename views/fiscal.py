import requests
import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go

from utils import (
    HEADERS, URL_SEARCH_DG, AZUL, MARINO, TERRACOTA, OCRE, VERDE, GRIS,
    norm, fmt_ar, fmt_mes_es, fmt_trim_es, obtener_rango_fechas,
    estilizar_fig, cargar_datos_gob, cargar_deuda_mecon_oficial
)

st.header("Situación Fiscal y Deuda Pública")
st.caption("Fuentes oficiales: Ministerio de Economía (Secretaría de Hacienda y Secretaría de Finanzas) e INDEC")

f_ini, f_fin_limite = obtener_rango_fechas()

@st.cache_data(ttl=7200)
def cargar_deuda_series_dg():
    """Busca y descarga series oficiales de Deuda Bruta por moneda y % PBI directo desde la API de datos.gob.ar."""
    out = {"stock_moneda": pd.DataFrame(), "deuda_pbi": pd.DataFrame()}
    try:
        r = requests.get(URL_SEARCH_DG, params={"q": "deuda bruta administracion central moneda", "limit": 40}, headers=HEADERS, timeout=25)
        if r.status_code == 200:
            items = [it.get("field") or {} for it in r.json().get("data", [])]
            cand_ars, cand_usd, cand_tot = [], [], []
            for fld in items:
                dn = norm(fld.get("description", ""))
                fid = fld.get("id", "")
                fin = str(fld.get("time_index_end", ""))[:10]
                if not fid or "pbi" in dn or "porcentaje" in dn:
                    continue
                if ("moneda nacional" in dn or "en pesos" in dn or "moneda local" in dn) and "deuda" in dn:
                    cand_ars.append((fid, fin, dn))
                elif ("moneda extranjera" in dn or "en dolares" in dn or "divisa" in dn) and "deuda" in dn:
                    cand_usd.append((fid, fin, dn))
                elif "total" in dn and "bruta" in dn and "deuda" in dn:
                    cand_tot.append((fid, fin, dn))

            cand_ars.sort(key=lambda x: x[1], reverse=True)
            cand_usd.sort(key=lambda x: x[1], reverse=True)
            cand_tot.sort(key=lambda x: x[1], reverse=True)

            if cand_ars and cand_usd:
                df_m = cargar_datos_gob(f"{cand_ars[0][0]},{cand_usd[0][0]}", start_date="2018-01-01")
                df_m.columns = ["fecha", "Pesos_USD_M", "Dolares_USD_M"]
                out["stock_moneda"] = df_m.dropna().sort_values("fecha").reset_index(drop=True)
            elif cand_tot and cand_usd:
                df_m = cargar_datos_gob(f"{cand_tot[0][0]},{cand_usd[0][0]}", start_date="2018-01-01")
                df_m.columns = ["fecha", "Total_USD_M", "Dolares_USD_M"]
                df_m["Pesos_USD_M"] = (df_m["Total_USD_M"] - df_m["Dolares_USD_M"]).clip(lower=0)
                out["stock_moneda"] = df_m[["fecha", "Pesos_USD_M", "Dolares_USD_M"]].dropna().sort_values("fecha").reset_index(drop=True)
    except Exception:
        pass

    try:
        r2 = requests.get(URL_SEARCH_DG, params={"q": "deuda bruta porcentaje pbi administracion central", "limit": 20}, headers=HEADERS, timeout=20)
        if r2.status_code == 200:
            hits = []
            for it in r2.json().get("data", []):
                fld = it.get("field") or {}
                dn = norm(fld.get("description", ""))
                if "deuda" in dn and ("pib" in dn or "pbi" in dn):
                    hits.append((fld.get("id"), str(fld.get("time_index_end", ""))[:10]))
            hits.sort(key=lambda x: x[1], reverse=True)
            if hits:
                df_p = cargar_datos_gob(hits[0][0], start_date="2016-01-01")
                df_p.columns = ["fecha", "deuda_pbi"]
                if df_p["deuda_pbi"].dropna().median() < 2.0:
                    df_p["deuda_pbi"] = df_p["deuda_pbi"] * 100.0
                out["deuda_pbi"] = df_p.dropna().sort_values("fecha").reset_index(drop=True)
    except Exception:
        pass
    return out

tab_res, tab_deuda = st.tabs([
    "Resultado Fiscal (Base Caja)",
    "Deuda Pública y Vencimientos"
])

# ==================== SUBSECCIÓN 1: RESULTADO FISCAL ====================
with tab_res:
    try:
        base_pbi = st.radio(
            "Referencia de comparación con el PBI:",
            ["Aporte al PBI anual", "Proporción del PBI del trimestre"],
            horizontal=True
        )
        ids_fis = "452.2_RESULTADO_RIO_0_T_18_21,452.2_RESULTADO_ERO_0_T_20_32,4.4_OGP_2004_T_17"
        try:
            df_fis = cargar_datos_gob(ids_fis, start_date="2020-01-01")
        except Exception:
            df_fis = cargar_datos_gob("452.2_RESULTADO_RIO_0_T_18_21,452.2_RESULTADO_ERO_0_T_20_32,8.2_PIBPM_2004_T_38", start_date="2020-01-01")

        df_fis.columns = ["fecha", "primario", "financiero", "pbi_anual"]
        df_fis = df_fis.dropna()

        denom = df_fis["pbi_anual"] if "anual" in base_pbi else (df_fis["pbi_anual"] / 4.0)
        df_fis["primario_pbi"] = (df_fis["primario"] / denom) * 100.0
        df_fis["financiero_pbi"] = (df_fis["financiero"] / denom) * 100.0
        df_fis["intereses_caja_pbi"] = df_fis["primario_pbi"] - df_fis["financiero_pbi"]
        df_fis["trimestre"] = df_fis["fecha"].apply(fmt_trim_es)

        fis_f = df_fis[(df_fis["fecha"] >= f_ini) & (df_fis["fecha"] <= f_fin_limite)]

        if fis_f.empty:
            st.warning("No hay trimestres fiscales publicados para el período seleccionado.")
        else:
            ult_f = fis_f.iloc[-1]
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Último trimestre oficial", ult_f["trimestre"])
            c2.metric("Resultado Primario", f"{fmt_ar(ult_f['primario_pbi'], 2)}% PBI")
            c3.metric("Resultado Financiero", f"{fmt_ar(ult_f['financiero_pbi'], 2)}% PBI")
            c4.metric("Intereses pagados (caja)", f"{fmt_ar(ult_f['intereses_caja_pbi'], 2)}% PBI")

            fig_fis = go.Figure()
            fig_fis.add_trace(go.Bar(x=fis_f["trimestre"], y=fis_f["primario_pbi"], name="Resultado Primario (% PBI)", marker_color=AZUL))
            fig_fis.add_trace(go.Bar(x=fis_f["trimestre"], y=fis_f["financiero_pbi"], name="Resultado Financiero (% PBI)", marker_color=TERRACOTA))
            fig_fis.add_trace(go.Scatter(x=fis_f["trimestre"], y=fis_f["intereses_caja_pbi"], name="Intereses Caja (% PBI)", line=dict(color=OCRE, width=2.5)))
            fig_fis.add_hline(y=0, line_color=GRIS, line_width=1)
            fig_fis.update_layout(
                barmode="group",
                title="Sector Público Nacional No Financiero — Resultado Primario, Financiero e Intereses Caja (% del PBI)"
            )
            estilizar_fig(fig_fis, titulo_x="Trimestre", titulo_y="% del PBI", es_fecha=False, dec_hover=2)
            st.plotly_chart(fig_fis, use_container_width=True)

            with st.expander("¿Cuál es la diferencia entre Resultado Primario, Financiero y Base Caja vs. Devengado?"):
                st.markdown(
                    "- **Resultado Primario:** Ingresos totales menos gastos corrientes y de capital, **antes** de pagar intereses de la deuda.\n"
                    "- **Resultado Financiero:** Resultado Primario menos los intereses pagados efectivamente en efectivo (**Base Caja**).\n"
                    "- **Intereses capitalizados:** En letras y bonos a descuento (como LECAP o BONCAP), los intereses se suman al capital en vez de pagarse en efectivo mes a mes; no restan del resultado financiero caja del mes, pero sí engrosan el stock de deuda en pesos."
                )
    except Exception:
        st.error("No se pudieron cargar las cuentas fiscales trimestrales.")

# ==================== SUBSECCIÓN 2: DEUDA PÚBLICA Y VENCIMIENTOS ====================
with tab_deuda:
    datos_mecon = cargar_deuda_mecon_oficial()
    datos_dg = cargar_deuda_series_dg()

    df_venc = datos_mecon["vencimientos"]
    df_stock = datos_mecon["stock_moneda"] if not datos_mecon["stock_moneda"].empty else datos_dg["stock_moneda"]
    df_dpbi = datos_dg["deuda_pbi"]

    # Bloque 1: Perfil de Vencimientos por moneda (si el Excel oficial de MECON respondió)
    if not df_venc.empty:
        st.subheader("1. Perfil de Vencimientos por Moneda (Pesos vs. Moneda Extranjera)")
        tot_p = df_venc["Pesos_USD_M"].sum()
        tot_u = df_venc["Dolares_USD_M"].sum()
        tot_g = tot_p + tot_u

        d1, d2, d3 = st.columns(3)
        d1.metric("Vencimientos Totales (USD eq.)", f"USD {fmt_ar(tot_g, 0)} mill.")
        d2.metric("Tramo en Pesos (USD eq.)", f"USD {fmt_ar(tot_p, 0)} mill.", delta=f"{fmt_ar(tot_p / tot_g * 100, 1)}% del total" if tot_g else None, delta_color="off")
        d3.metric("Tramo en Moneda Extranjera", f"USD {fmt_ar(tot_u, 0)} mill.", delta=f"{fmt_ar(tot_u / tot_g * 100, 1)}% del total" if tot_g else None, delta_color="off")

        col_d1, col_d2 = st.columns([1.65, 1.0])
        with col_d1:
            fig_v = go.Figure()
            fig_v.add_trace(go.Bar(x=df_venc["Periodo"], y=df_venc["Pesos_USD_M"], name="En Pesos (eq. Mill. USD)", marker_color=AZUL))
            fig_v.add_trace(go.Bar(x=df_venc["Periodo"], y=df_venc["Dolares_USD_M"], name="En Moneda Extranjera (Mill. USD)", marker_color=TERRACOTA))
            fig_v.update_layout(barmode="stack", title="Perfil de Vencimientos de Deuda por Moneda (Millones USD eq.)")
            estilizar_fig(fig_v, titulo_x="Período", titulo_y="Millones de USD eq.", es_fecha=False, dec_hover=2)
            st.plotly_chart(fig_v, use_container_width=True)
        with col_d2:
            fig_pie = go.Figure(data=[go.Pie(
                labels=["En Pesos (USD eq.)", "En Moneda Extranjera"],
                values=[tot_p, tot_u], hole=0.52, marker_colors=[AZUL, TERRACOTA]
            )])
            fig_pie.update_layout(title="Composición de Vencimientos")
            st.plotly_chart(fig_pie, use_container_width=True)
        st.markdown("---")

    # Bloque 2: Stock de Deuda Bruta por Moneda (Pesos vs. Dólares)
    if not df_stock.empty:
        st.subheader("Stock de Deuda Pública Bruta por Moneda (Pesos vs. Moneda Extranjera)")
        st_f = df_stock[(df_stock["fecha"] >= f_ini) & (df_stock["fecha"] <= f_fin_limite)]
        if st_f.empty:
            st_f = df_stock.tail(16).copy()

        ult_s = st_f.iloc[-1]
        tot_st = ult_s["Pesos_USD_M"] + ult_s["Dolares_USD_M"]
        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Último corte oficial", fmt_mes_es(ult_s["fecha"]))
        s2.metric("Deuda Bruta Total", f"USD {fmt_ar(tot_st, 0)} mill.")
        s3.metric("Deuda en Pesos (USD eq.)", f"USD {fmt_ar(ult_s['Pesos_USD_M'], 0)} mill.", delta=f"{fmt_ar(ult_s['Pesos_USD_M'] / tot_st * 100, 1)}% del total" if tot_st else None, delta_color="off")
        s4.metric("Deuda en Moneda Extranjera", f"USD {fmt_ar(ult_s['Dolares_USD_M'], 0)} mill.", delta=f"{fmt_ar(ult_s['Dolares_USD_M'] / tot_st * 100, 1)}% del total" if tot_st else None, delta_color="off")

        col_s1, col_s2 = st.columns([1.65, 1.0])
        with col_s1:
            fig_st = go.Figure()
            fig_st.add_trace(go.Bar(x=st_f["fecha"], y=st_f["Pesos_USD_M"], name="En Pesos (eq. Mill. USD)", marker_color=AZUL))
            fig_st.add_trace(go.Bar(x=st_f["fecha"], y=st_f["Dolares_USD_M"], name="En Moneda Extranjera (Mill. USD)", marker_color=TERRACOTA))
            fig_st.update_layout(barmode="stack", title="Evolución de la Deuda Pública Bruta por Moneda (Millones USD eq.)")
            estilizar_fig(fig_st, titulo_x="Período (Mes/Año)", titulo_y="Millones de USD eq.", dec_hover=2)
            st.plotly_chart(fig_st, use_container_width=True)
        with col_s2:
            fig_pie_s = go.Figure(data=[go.Pie(
                labels=["En Pesos (USD eq.)", "En Moneda Extranjera"],
                values=[ult_s["Pesos_USD_M"], ult_s["Dolares_USD_M"]],
                hole=0.52, marker_colors=[AZUL, TERRACOTA]
            )])
            fig_pie_s.update_layout(title=f"Composición al {fmt_mes_es(ult_s['fecha'])}")
            st.plotly_chart(fig_pie_s, use_container_width=True)

    # Bloque 3: Deuda Bruta como % del PBI
    if not df_dpbi.empty:
        dp_f = df_dpbi[(df_dpbi["fecha"] >= f_ini) & (df_dpbi["fecha"] <= f_fin_limite)]
        if dp_f.empty:
            dp_f = df_dpbi.tail(16).copy()
        fig_dp = go.Figure(go.Scatter(
            x=dp_f["fecha"], y=dp_f["deuda_pbi"], name="Deuda Bruta / PBI (%)",
            mode="lines+markers", line=dict(color=MARINO, width=2.5)
        ))
        fig_dp.update_layout(title="Ratio Deuda Pública Bruta de la Administración Central (% del PBI)")
        estilizar_fig(fig_dp, titulo_x="Período (Mes/Año)", titulo_y="% del PBI", zoom_y=True, dec_hover=2)
        st.plotly_chart(fig_dp, use_container_width=True)

    if df_venc.empty:
        st.info(
            "El calendario de vencimientos futuros mes a mes se publica en los reportes mensuales de la "
            "[Secretaría de Finanzas (MECON)](https://www.argentina.gob.ar/economia/finanzas/datos-mensuales) "
            "y el [Monitor de Deuda de la OPC](https://www.opc.gob.ar/)."
        )
