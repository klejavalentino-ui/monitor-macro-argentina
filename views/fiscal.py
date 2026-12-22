import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from utils import (
    AZUL, TERRACOTA, OCRE, GRIS,
    fmt_ar, fmt_trim_es, obtener_rango_fechas,
    cargar_datos_gob, cargar_deuda_mecon_oficial
)

st.header("Situación Fiscal y Deuda Pública")
st.caption("Fuentes oficiales: Ministerio de Economía (Secretaría de Hacienda y Secretaría de Finanzas) e INDEC")

f_ini, f_fin_limite = obtener_rango_fechas()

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
                title="Sector Público Nacional No Financiero — Resultado Primario, Financiero e Intereses Caja (% del PBI)",
                barmode="group", xaxis_title="Trimestre", yaxis_title="% del PBI", hovermode="x unified"
            )
            st.plotly_chart(fig_fis, use_container_width=True)

            with st.expander("¿Cuál es la diferencia entre Resultado Primario, Financiero y Base Caja vs. Devengado?"):
                st.markdown(
                    "- **Resultado Primario:** Ingresos totales menos gastos corrientes y de capital, **antes** de pagar intereses de la deuda.\n"
                    "- **Resultado Financiero:** Resultado Primario menos los intereses pagados efectivamente en efectivo (**Base Caja**).\n"
                    "- **Matiz sobre intereses capitalizados:** En letras y bonos a descuento (como LECAP o BONCAP), los intereses se suman al capital en lugar de pagarse en efectivo mes a mes. Por eso, en Base Caja no restan del resultado financiero del mes, pero sí incrementan el stock de deuda en pesos."
                )
    except Exception:
        st.error("No se pudieron cargar las cuentas fiscales trimestrales.")

# ==================== SUBSECCIÓN 2: DEUDA PÚBLICA Y VENCIMIENTOS ====================
with tab_deuda:
    datos_deuda = cargar_deuda_mecon_oficial()
    df_venc = datos_deuda["vencimientos"]
    df_stock = datos_deuda["stock_moneda"]

    if not df_venc.empty:
        st.subheader("1. Perfil de Vencimientos por Moneda (Pesos vs. Moneda Extranjera)")
        tot_p = df_venc["Pesos_USD_M"].sum()
        tot_u = df_venc["Dolares_USD_M"].sum()
        tot_g = tot_p + tot_u

        d1, d2, d3 = st.columns(3)
        d1.metric("Vencimientos Totales (USD eq.)", f"USD {fmt_ar(tot_g, 0)} mill.")
        d2.metric("Tramo en Pesos (USD eq.)", f"USD {fmt_ar(tot_p, 0)} mill.", delta=f"{fmt_ar(tot_p / tot_g * 100, 1)}% del total" if tot_g else None)
        d3.metric("Tramo en Moneda Extranjera", f"USD {fmt_ar(tot_u, 0)} mill.", delta=f"{fmt_ar(tot_u / tot_g * 100, 1)}% del total" if tot_g else None)

        col_d1, col_d2 = st.columns([1.65, 1.0])
        with col_d1:
            fig_v = go.Figure()
            fig_v.add_trace(go.Bar(x=df_venc["Periodo"], y=df_venc["Pesos_USD_M"], name="En Pesos (eq. Mill. USD)", marker_color=AZUL))
            fig_v.add_trace(go.Bar(x=df_venc["Periodo"], y=df_venc["Dolares_USD_M"], name="En Moneda Extranjera (Mill. USD)", marker_color=TERRACOTA))
            fig_v.update_layout(
                barmode="stack",
                title="Perfil de Vencimientos de Deuda por Moneda (Millones de USD equivalentes)",
                xaxis_title="Período", yaxis_title="Millones de USD eq.", hovermode="x unified"
            )
            st.plotly_chart(fig_v, use_container_width=True)

        with col_d2:
            fig_pie = go.Figure(data=[go.Pie(
                labels=["En Pesos (USD eq.)", "En Moneda Extranjera"],
                values=[tot_p, tot_u], hole=0.52, marker_colors=[AZUL, TERRACOTA]
            )])
            fig_pie.update_layout(title="Composición de Vencimientos")
            st.plotly_chart(fig_pie, use_container_width=True)

    if not df_stock.empty:
        st.markdown("---")
        st.subheader("2. Evolución del Stock de Deuda Pública por Moneda")
        st_f = df_stock[(df_stock["fecha"] >= f_ini) & (df_stock["fecha"] <= f_fin_limite)]
        if not st_f.empty:
            ult_s = st_f.iloc[-1]
            tot_st = ult_s["Pesos_USD_M"] + ult_s["Dolares_USD_M"]
            s1, s2, s3 = st.columns(3)
            s1.metric("Deuda Bruta Total (USD eq.)", f"USD {fmt_ar(tot_st, 0)} mill.")
            s2.metric("Deuda en Pesos (USD eq.)", f"USD {fmt_ar(ult_s['Pesos_USD_M'], 0)} mill.", delta=f"{fmt_ar(ult_s['Pesos_USD_M'] / tot_st * 100, 1)}%" if tot_st else None)
            s3.metric("Deuda en Moneda Extranjera", f"USD {fmt_ar(ult_s['Dolares_USD_M'], 0)} mill.", delta=f"{fmt_ar(ult_s['Dolares_USD_M'] / tot_st * 100, 1)}%" if tot_st else None)

            fig_st = px.area(
                st_f, x="fecha", y=["Pesos_USD_M", "Dolares_USD_M"],
                title="Evolución del Stock de Deuda Pública por Moneda (Millones de USD equivalentes)",
                labels={"fecha": "Mes", "value": "Millones de USD eq.", "variable": "Moneda"},
                color_discrete_map={"Pesos_USD_M": AZUL, "Dolares_USD_M": TERRACOTA}
            )
            fig_st.update_layout(hovermode="x unified")
            st.plotly_chart(fig_st, use_container_width=True)

    if df_venc.empty and df_stock.empty:
        st.info(
            "El sitio de la Secretaría de Finanzas (argentina.gob.ar/economia/finanzas/datos-mensuales) "
            "no devolvió una planilla estructurada legible en esta consulta. Probá actualizar más tarde."
        )
    elif datos_deuda["url_fuente"]:
        st.caption("Fuente: Secretaría de Finanzas — Ministerio de Economía (descarga automática de planillas oficiales).")
