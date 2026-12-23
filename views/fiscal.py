from concurrent.futures import ThreadPoolExecutor

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from utils import (
    AZUL, MARINO, TERRACOTA, OCRE, VERDE, GRIS, BORDO, CELESTE, TEAL_OSCURO,
    fmt_ar, fmt_mes_es, fmt_trim_es, obtener_rango_fechas, estilizar_fig,
    cargar_datos_gob, cargar_ipc_general,
    cargar_fiscal_imig_mensual, cargar_deuda_tesoro_mecon
)

st.header("Situación Fiscal y Deuda Pública del Tesoro")
st.caption("Elaboración: Valentino Kleja  ·  Fuentes oficiales: Ministerio de Economía (Secretaría de Hacienda — IMIG y Secretaría de Finanzas) e INDEC")

f_ini, f_fin_limite = obtener_rango_fechas()

def _cargar_fiscal_trimestral():
    ids_fis = "452.2_RESULTADO_RIO_0_T_18_21,452.2_RESULTADO_ERO_0_T_20_32,4.4_OGP_2004_T_17"
    try:
        df = cargar_datos_gob(ids_fis, start_date="2020-01-01")
    except Exception:
        df = cargar_datos_gob("452.2_RESULTADO_RIO_0_T_18_21,452.2_RESULTADO_ERO_0_T_20_32,8.2_PIBPM_2004_T_38", start_date="2020-01-01")
    df.columns = ["fecha", "primario", "financiero", "pbi_anual"]
    return df.dropna().sort_values("fecha").reset_index(drop=True)

def _safe(fn, default):
    try:
        return fn()
    except Exception:
        return default

# Descarga concurrente de las 4 fuentes oficiales (cacheadas 12h tras la primera consulta)
with ThreadPoolExecutor(max_workers=4) as ex:
    fut_imig = ex.submit(_safe, cargar_fiscal_imig_mensual, pd.DataFrame())
    fut_trim = ex.submit(_safe, _cargar_fiscal_trimestral, pd.DataFrame())
    fut_deuda = ex.submit(_safe, cargar_deuda_tesoro_mecon, {"moneda": pd.DataFrame(), "legislacion": pd.DataFrame(), "instrumentos": pd.DataFrame(), "pagos": pd.DataFrame(), "url_fuente": None})
    fut_ipc = ex.submit(_safe, cargar_ipc_general, (pd.DataFrame(), pd.DataFrame()))

    df_imig = fut_imig.result()
    df_fis_t = fut_trim.result()
    datos_deuda = fut_deuda.result()
    df_ipc_ng, _ = fut_ipc.result()

tab_mensual, tab_pbi, tab_deuda_mon, tab_tesoro = st.tabs([
    "Resultado Fiscal Mensual",
    "Resultado Fiscal (% PBI)",
    "Deuda en Pesos vs. Dólares",
    "Tesoro: Legislación y Pagos"
])

# ==================== TAB 1: RESULTADO FISCAL MENSUAL (IMIG) ====================
with tab_mensual:
    if df_imig.empty:
        st.info("Los datos mensuales del Resultado Fiscal (IMIG) no respondieron en esta consulta.")
    else:
        df_m = df_imig.copy()
        tiene_ipc = False
        if not df_ipc_ng.empty:
            df_m = pd.merge(df_m, df_ipc_ng[["fecha", "indice"]], on="fecha", how="left")
            if df_m["indice"].notna().any():
                ult_ipc = float(df_m["indice"].dropna().iloc[-1])
                df_m["factor_real"] = ult_ipc / df_m["indice"].ffill()
                tiene_ipc = True

        modo_val = st.radio(
            "Expresión de montos mensuales:",
            ["Términos Reales ($ constantes del último IPC)", "Términos Nominales (Billones de $ corrientes)"] if tiene_ipc else ["Términos Nominales (Billones de $ corrientes)"],
            horizontal=True,
            key="fiscal_modo_val"
        )
        es_real = "Reales" in modo_val and tiene_ipc
        mult = df_m["factor_real"] / 1e6 if es_real else pd.Series(1.0 / 1e6, index=df_m.index)
        unidad_lbl = "Billones de $ constantes" if es_real else "Billones de $"

        df_m["prim_u"] = df_m["resultado_primario"] * mult
        df_m["fin_u"] = df_m["resultado_financiero"] * mult
        df_m["int_u"] = df_m["intereses_netos"] * mult
        df_m["ing_u"] = df_m["ingresos_totales"] * mult
        df_m["gas_u"] = df_m["gastos_primarios"] * mult

        m_f = df_m[(df_m["fecha"] >= f_ini) & (df_m["fecha"] <= f_fin_limite)].copy()
        if m_f.empty:
            m_f = df_m.tail(24).copy()

        ult_m = m_f.iloc[-1]
        anio_ult = ult_m["fecha"].year
        acum_anio = df_m[df_m["fecha"].dt.year == anio_ult]
        prim_ytd = float(acum_anio["prim_u"].sum())
        fin_ytd = float(acum_anio["fin_u"].sum())

        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Último mes oficial", fmt_mes_es(ult_m["fecha"]))
        k2.metric(
            "Resultado Primario",
            f"${fmt_ar(ult_m['prim_u'], 2)} B",
            delta=f"Acum. {anio_ult}: ${fmt_ar(prim_ytd, 2)} B",
            delta_color="off"
        )
        k3.metric(
            "Resultado Financiero",
            f"${fmt_ar(ult_m['fin_u'], 2)} B",
            delta=f"Acum. {anio_ult}: ${fmt_ar(fin_ytd, 2)} B",
            delta_color="off"
        )
        k4.metric("Intereses Netos (Caja)", f"${fmt_ar(ult_m['int_u'], 2)} B")

        col_f1, col_f2 = st.columns(2)
        with col_f1:
            fig_res = go.Figure()
            fig_res.add_trace(go.Bar(x=m_f["fecha"], y=m_f["prim_u"], name="Resultado Primario", marker_color=AZUL))
            fig_res.add_trace(go.Bar(x=m_f["fecha"], y=m_f["fin_u"], name="Resultado Financiero", marker_color=TERRACOTA))
            fig_res.add_hline(y=0, line_color=GRIS, line_width=1)
            fig_res = estilizar_fig(fig_res, titulo_y=unidad_lbl, dec_hover=2, fuente="Sec. de Hacienda (IMIG)")
            fig_res.update_layout(barmode="group", title=f"Resultado Primario y Financiero Mensual ({unidad_lbl})")
            st.plotly_chart(fig_res, use_container_width=True)

        with col_f2:
            fig_ig = go.Figure()
            fig_ig.add_trace(go.Scatter(x=m_f["fecha"], y=m_f["ing_u"], name="Ingresos Totales", mode="lines+markers", line=dict(color=VERDE, width=2.5)))
            fig_ig.add_trace(go.Scatter(x=m_f["fecha"], y=m_f["gas_u"], name="Gastos Primarios", mode="lines+markers", line=dict(color=BORDO, width=2.5)))
            fig_ig = estilizar_fig(fig_ig, titulo_y=unidad_lbl, zoom_y=True, dec_hover=2, fuente="Sec. de Hacienda (IMIG)")
            fig_ig.update_layout(title=f"Ingresos Totales vs. Gastos Primarios ({unidad_lbl})")
            st.plotly_chart(fig_ig, use_container_width=True)

        # --- Estructura de Recaudación y Gasto Primario del Período ---
        st.markdown("---")
        st.subheader(f"Estructura de Ingresos y Gastos del Tesoro ({fmt_mes_es(m_f['fecha'].iloc[0])} – {fmt_mes_es(m_f['fecha'].iloc[-1])})")
        col_e1, col_e2 = st.columns(2)

        with col_e1:
            trib_map = [
                ("iva_neto_reintegros", "IVA neto"),
                ("aportes_contribuciones_seguridad_social", "Seguridad Social"),
                ("ganancias", "Ganancias"),
                ("debitos_creditos", "Débitos y Créditos"),
                ("derechos_exportacion", "Derechos de Exportación"),
                ("derechos_importacion", "Derechos de Importación"),
                ("combustibles", "Combustibles"),
                ("resto_tributarios", "Resto Tributarios"),
            ]
            filas_ing = []
            for col_c, nom_c in trib_map:
                if col_c in m_f.columns:
                    val_s = float((m_f[col_c].fillna(0) * (m_f["factor_real"] / 1e6 if es_real else 1.0 / 1e6)).sum())
                    if val_s > 0:
                        filas_ing.append({"Rubro": nom_c, "Monto": val_s})
            if filas_ing:
                df_ri = pd.DataFrame(filas_ing).sort_values("Monto")
                tot_ri = df_ri["Monto"].sum() or 1.0
                fig_ri = go.Figure(go.Bar(
                    x=df_ri["Monto"], y=df_ri["Rubro"], orientation="h", marker_color=VERDE,
                    text=[f"${fmt_ar(v, 1)} B ({fmt_ar(v / tot_ri * 100, 1)}%)" for v in df_ri["Monto"]],
                    textposition="outside", cliponaxis=False,
                    hovertemplate="<b>%{y}</b>: $%{x:,.2f} B<extra></extra>"
                ))
                fig_ri = estilizar_fig(fig_ri, titulo_x=unidad_lbl, es_fecha=False, horizontal=True, dec_hover=2, altura=400, fuente="Sec. de Hacienda (IMIG)")
                fig_ri.update_layout(title="Principales Impuestos (Recaudación Acumulada)")
                fig_ri.update_xaxes(range=[0, float(df_ri["Monto"].max()) * 1.42])
                st.plotly_chart(fig_ri, use_container_width=True)

        with col_e2:
            gas_map = [
                ("gasto_prestaciones", "Jubilaciones y Prestaciones Soc."),
                ("gasto_funcionamiento", "Salarios y Funcionamiento"),
                ("gasto_subsidios", "Subsidios Económicos"),
                ("gasto_transf_prov", "Transferencias a Provincias"),
                ("gasto_otros_corr", "Universidades y Otros Corr."),
                ("gasto_capital", "Gastos de Capital (Obra Pública)"),
            ]
            filas_gas = []
            for col_c, nom_c in gas_map:
                if col_c in m_f.columns:
                    val_s = float((m_f[col_c].fillna(0) * (m_f["factor_real"] / 1e6 if es_real else 1.0 / 1e6)).sum())
                    if val_s > 0:
                        filas_gas.append({"Rubro": nom_c, "Monto": val_s})
            if filas_gas:
                df_rg = pd.DataFrame(filas_gas).sort_values("Monto")
                tot_rg = df_rg["Monto"].sum() or 1.0
                fig_rg = go.Figure(go.Bar(
                    x=df_rg["Monto"], y=df_rg["Rubro"], orientation="h", marker_color=TERRACOTA,
                    text=[f"${fmt_ar(v, 1)} B ({fmt_ar(v / tot_rg * 100, 1)}%)" for v in df_rg["Monto"]],
                    textposition="outside", cliponaxis=False,
                    hovertemplate="<b>%{y}</b>: $%{x:,.2f} B<extra></extra>"
                ))
                fig_rg = estilizar_fig(fig_rg, titulo_x=unidad_lbl, es_fecha=False, horizontal=True, dec_hover=2, altura=400, fuente="Sec. de Hacienda (IMIG)")
                fig_rg.update_layout(title="Composición del Gasto Primario Acumulado")
                fig_rg.update_xaxes(range=[0, float(df_rg["Monto"].max()) * 1.42])
                st.plotly_chart(fig_rg, use_container_width=True)

# ==================== TAB 2: RESULTADO FISCAL (% DEL PBI) ====================
with tab_pbi:
    if df_fis_t.empty:
        st.info("No se pudieron cargar las cuentas fiscales trimestrales (% del PBI).")
    else:
        base_pbi = st.radio(
            "Referencia de comparación con el PBI:",
            ["Aporte al PBI anual", "Proporción del PBI del trimestre"],
            horizontal=True,
            key="fiscal_base_pbi"
        )
        df_fis = df_fis_t.copy()
        denom = df_fis["pbi_anual"] if "anual" in base_pbi else (df_fis["pbi_anual"] / 4.0)
        df_fis["primario_pbi"] = (df_fis["primario"] / denom) * 100.0
        df_fis["financiero_pbi"] = (df_fis["financiero"] / denom) * 100.0
        df_fis["intereses_caja_pbi"] = df_fis["primario_pbi"] - df_fis["financiero_pbi"]
        df_fis["trimestre"] = df_fis["fecha"].apply(fmt_trim_es)

        fis_f = df_fis[(df_fis["fecha"] >= f_ini) & (df_fis["fecha"] <= f_fin_limite)]
        if fis_f.empty:
            fis_f = df_fis.tail(12)

        ult_f = fis_f.iloc[-1]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Último trimestre oficial", ult_f["trimestre"])
        c2.metric("Resultado Primario", f"{fmt_ar(ult_f['primario_pbi'], 2)}% PBI")
        c3.metric("Resultado Financiero", f"{fmt_ar(ult_f['financiero_pbi'], 2)}% PBI")
        c4.metric("Intereses pagados (caja)", f"{fmt_ar(ult_f['intereses_caja_pbi'], 2)}% PBI")

        fig_fis = go.Figure()
        fig_fis.add_trace(go.Bar(x=fis_f["trimestre"], y=fis_f["primario_pbi"], name="Resultado Primario (% PBI)", marker_color=AZUL))
        fig_fis.add_trace(go.Bar(x=fis_f["trimestre"], y=fis_f["financiero_pbi"], name="Resultado Financiero (% PBI)", marker_color=TERRACOTA))
        fig_fis.add_trace(go.Scatter(x=fis_f["trimestre"], y=fis_f["intereses_caja_pbi"], name="Intereses Caja (% PBI)", mode="lines+markers", line=dict(color=OCRE, width=2.5)))
        fig_fis.add_hline(y=0, line_color=GRIS, line_width=1)
        fig_fis = estilizar_fig(fig_fis, titulo_x="Trimestre", titulo_y="% del PBI", es_fecha=False, dec_hover=2, sufijo_y="%", fuente="Sec. de Hacienda e INDEC")
        fig_fis.update_layout(
            barmode="group",
            title="Sector Público Nacional No Financiero — Resultado Primario, Financiero e Intereses Caja (% del PBI)"
        )
        fig_fis.update_xaxes(tickangle=-35)
        st.plotly_chart(fig_fis, use_container_width=True)

        with st.expander("¿Cuál es la diferencia entre Resultado Primario, Financiero y Base Caja vs. Devengado?"):
            st.markdown(
                "- **Resultado Primario:** Ingresos totales menos gastos corrientes y de capital, **antes** de pagar intereses de la deuda.\n"
                "- **Resultado Financiero:** Resultado Primario menos los intereses pagados efectivamente en efectivo (**Base Caja**).\n"
                "- **Intereses capitalizados:** En letras y bonos a descuento (como LECAP o BONCAP), los intereses se capitalizan en vez de pagarse en efectivo mes a mes; no restan del resultado financiero caja del mes, pero sí se reflejan en la evolución del stock de deuda en pesos."
            )

# ==================== TAB 3: DEUDA PÚBLICA EN PESOS VS. DÓLARES ====================
with tab_deuda_mon:
    df_mon = datos_deuda.get("moneda", pd.DataFrame())
    if df_mon.empty:
        st.info("El Boletín Mensual de Deuda de la Secretaría de Finanzas (MECON) no respondió en esta consulta.")
    else:
        mon_f = df_mon[(df_mon["fecha"] >= f_ini) & (df_mon["fecha"] <= f_fin_limite)].copy()
        if mon_f.empty:
            mon_f = df_mon.tail(24).copy()

        ult_d = mon_f.iloc[-1]
        tot_d = float(ult_d["pesos_total"] + ult_d["me_total"])
        ini_d = float(mon_f.iloc[0]["pesos_total"] + mon_f.iloc[0]["me_total"])
        var_d = tot_d - ini_d

        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Último corte oficial", fmt_mes_es(ult_d["fecha"]))
        s2.metric(
            "Deuda Bruta Total (Pago Normal)",
            f"USD {fmt_ar(tot_d, 0)} M",
            delta=f"{'+' if var_d >= 0 else ''}{fmt_ar(var_d, 0)} M en el rango",
            delta_color="off"
        )
        s3.metric(
            "Deuda en Pesos (USD eq.)",
            f"USD {fmt_ar(ult_d['pesos_total'], 0)} M",
            delta=f"{fmt_ar(ult_d['pesos_total'] / tot_d * 100, 1)}% del total",
            delta_color="off"
        )
        s4.metric(
            "Deuda en Moneda Extranjera",
            f"USD {fmt_ar(ult_d['me_total'], 0)} M",
            delta=f"{fmt_ar(ult_d['me_total'] / tot_d * 100, 1)}% del total",
            delta_color="off"
        )

        # Bloque 1: Stock total Pesos vs Moneda Extranjera + Donut
        col_s1, col_s2 = st.columns([1.65, 1.0])
        with col_s1:
            fig_st = go.Figure()
            fig_st.add_trace(go.Bar(x=mon_f["fecha"], y=mon_f["pesos_total"], name="Deuda en Pesos (USD eq.)", marker_color=AZUL))
            fig_st.add_trace(go.Bar(x=mon_f["fecha"], y=mon_f["me_total"], name="Deuda en Moneda Extranjera", marker_color=TERRACOTA))
            fig_st = estilizar_fig(fig_st, titulo_y="Millones de USD eq.", dec_hover=0, fuente="Sec. de Finanzas (MECON)")
            fig_st.update_layout(barmode="stack", title="Stock de Deuda Pública Bruta del Tesoro por Moneda (Mill. USD eq.)")
            st.plotly_chart(fig_st, use_container_width=True)

        with col_s2:
            fig_pie = go.Figure(go.Pie(
                labels=["En Pesos (USD eq.)", "En Moneda Extranjera"],
                values=[ult_d["pesos_total"], ult_d["me_total"]],
                hole=0.52,
                marker_colors=[AZUL, TERRACOTA]
            ))
            fig_pie.update_layout(title=f"Composición al {fmt_mes_es(ult_d['fecha'])}", margin=dict(t=55, b=20, l=10, r=10))
            st.plotly_chart(fig_pie, use_container_width=True)

        # Bloque 2: Apertura de Deuda en Pesos (CER vs No CER) y Moneda Extranjera (USD / DEG / EUR)
        st.markdown("---")
        st.subheader("Detalle por Ajuste (Pesos) y por Divisa (Moneda Extranjera)")
        col_d1, col_d2 = st.columns(2)

        with col_d1:
            if {"pesos_cer", "pesos_no_cer"}.issubset(mon_f.columns):
                fig_ars = go.Figure()
                fig_ars.add_trace(go.Bar(x=mon_f["fecha"], y=mon_f["pesos_no_cer"], name="No ajustable por CER (Tasa Fija / LECAP / Var.)", marker_color=AZUL))
                fig_ars.add_trace(go.Bar(x=mon_f["fecha"], y=mon_f["pesos_cer"], name="Ajustable por CER (Inflación)", marker_color=VERDE))
                fig_ars = estilizar_fig(fig_ars, titulo_y="Millones de USD eq.", dec_hover=0, fuente="Sec. de Finanzas (MECON)")
                fig_ars.update_layout(barmode="stack", title="Deuda en Pesos: Ajustable por CER vs. No CER (USD eq.)")
                st.plotly_chart(fig_ars, use_container_width=True)

        with col_d2:
            me_cols = [
                ("me_usd", "Dólares Estadounidenses (USD)", MARINO),
                ("me_deg", "DEGs (FMI)", OCRE),
                ("me_eur", "Euros (EUR)", CELESTE),
                ("me_yen", "Yenes (JPY)", GRIS),
            ]
            me_disp = [(c, n, col) for c, n, col in me_cols if c in mon_f.columns and mon_f[c].notna().any()]
            if me_disp:
                fig_me = go.Figure()
                for c, n, col in me_disp:
                    fig_me.add_trace(go.Bar(x=mon_f["fecha"], y=mon_f[c], name=n, marker_color=col))
                fig_me = estilizar_fig(fig_me, titulo_y="Millones de USD eq.", dec_hover=0, fuente="Sec. de Finanzas (MECON)")
                fig_me.update_layout(barmode="stack", title="Deuda en Moneda Extranjera por Divisa (Mill. USD eq.)")
                st.plotly_chart(fig_me, use_container_width=True)

        if datos_deuda.get("url_fuente"):
            st.caption(f"Fuente oficial descargada automáticamente: [Boletín Mensual de Deuda — Secretaría de Finanzas (MECON)]({datos_deuda['url_fuente']})")

# ==================== TAB 4: TESORO — LEGISLACIÓN, INSTRUMENTOS Y PAGOS ====================
with tab_tesoro:
    df_leg = datos_deuda.get("legislacion", pd.DataFrame())
    df_pag = datos_deuda.get("pagos", pd.DataFrame())
    df_ins = datos_deuda.get("instrumentos", pd.DataFrame())

    if df_leg.empty and df_pag.empty and df_ins.empty:
        st.info("No se pudieron cargar las hojas complementarias del Boletín de Deuda del Tesoro.")
    else:
        # Bloque 1: Legislación Argentina vs Extranjera
        if not df_leg.empty:
            st.subheader("1. Deuda Pública por Legislación (Local vs. Extranjera)")
            leg_f = df_leg[(df_leg["fecha"] >= f_ini) & (df_leg["fecha"] <= f_fin_limite)].copy()
            if leg_f.empty:
                leg_f = df_leg.tail(24).copy()
            ult_l = leg_f.iloc[-1]
            tot_l = float(ult_l["leg_argentina"] + ult_l["leg_extranjera"]) or 1.0

            l1, l2, l3 = st.columns(3)
            l1.metric(f"Deuda Bruta Total ({fmt_mes_es(ult_l['fecha'])})", f"USD {fmt_ar(tot_l, 0)} M")
            l2.metric("Legislación Argentina", f"USD {fmt_ar(ult_l['leg_argentina'], 0)} M", delta=f"{fmt_ar(ult_l['leg_argentina'] / tot_l * 100, 1)}% del total", delta_color="off")
            l3.metric("Legislación Extranjera (NY/Londres/etc.)", f"USD {fmt_ar(ult_l['leg_extranjera'], 0)} M", delta=f"{fmt_ar(ult_l['leg_extranjera'] / tot_l * 100, 1)}% del total", delta_color="off")

            col_l1, col_l2 = st.columns([1.65, 1.0])
            with col_l1:
                fig_leg = go.Figure()
                fig_leg.add_trace(go.Bar(x=leg_f["fecha"], y=leg_f["leg_argentina"], name="Legislación Argentina", marker_color=AZUL))
                fig_leg.add_trace(go.Bar(x=leg_f["fecha"], y=leg_f["leg_extranjera"], name="Legislación Extranjera", marker_color=BORDO))
                fig_leg = estilizar_fig(fig_leg, titulo_y="Millones de USD eq.", dec_hover=0, fuente="Sec. de Finanzas (MECON)")
                fig_leg.update_layout(barmode="stack", title="Evolución de Deuda Bruta por Legislación (Mill. USD eq.)")
                st.plotly_chart(fig_leg, use_container_width=True)
            with col_l2:
                fig_pl = go.Figure(go.Pie(
                    labels=["Legislación Argentina", "Legislación Extranjera"],
                    values=[ult_l["leg_argentina"], ult_l["leg_extranjera"]],
                    hole=0.52, marker_colors=[AZUL, BORDO]
                ))
                fig_pl.update_layout(title=f"Legislación al {fmt_mes_es(ult_l['fecha'])}", margin=dict(t=55, b=20, l=10, r=10))
                st.plotly_chart(fig_pl, use_container_width=True)

        # Bloque 2: Pagos Mensuales Efectivos de Deuda (Pesos vs Moneda Extranjera)
        if not df_pag.empty:
            st.markdown("---")
            st.subheader("2. Pagos Mensuales de Servicios de Deuda del Tesoro (Capital + Intereses)")
            pag_f = df_pag[(df_pag["fecha"] >= f_ini) & (df_pag["fecha"] <= f_fin_limite)].copy()
            if pag_f.empty:
                pag_f = df_pag.tail(24).copy()

            tot_p_ars = float(pag_f["pagos_ars"].sum())
            tot_p_me = float(pag_f["pagos_me"].sum())
            p1, p2, p3 = st.columns(3)
            p1.metric("Pagos Totales en el Período", f"USD {fmt_ar(tot_p_ars + tot_p_me, 0)} M")
            p2.metric("Pagos en Pesos (USD eq.)", f"USD {fmt_ar(tot_p_ars, 0)} M")
            p3.metric("Pagos en Moneda Extranjera", f"USD {fmt_ar(tot_p_me, 0)} M")

            fig_pag = go.Figure()
            fig_pag.add_trace(go.Bar(x=pag_f["fecha"], y=pag_f["pagos_ars"], name="Pagos en Pesos (USD eq.)", marker_color=AZUL))
            fig_pag.add_trace(go.Bar(x=pag_f["fecha"], y=pag_f["pagos_me"], name="Pagos en Moneda Extranjera", marker_color=TERRACOTA))
            fig_pag = estilizar_fig(fig_pag, titulo_y="Millones de USD eq.", dec_hover=0, fuente="Sec. de Finanzas (MECON)")
            fig_pag.update_layout(barmode="stack", title="Pagos Efectivos Mensuales de Deuda del Tesoro por Moneda (Mill. USD eq.)")
            st.plotly_chart(fig_pag, use_container_width=True)

        # Bloque 3: Plazo de la Deuda (Mediano/Largo Plazo vs Corto Plazo) si disponible
        if not df_ins.empty and {"mediano_largo", "corto_plazo"}.issubset(df_ins.columns):
            st.markdown("---")
            st.subheader("3. Perfil de Plazos del Tesoro (Mediano/Largo Plazo vs. Corto Plazo)")
            ins_f = df_ins[(df_ins["fecha"] >= f_ini) & (df_ins["fecha"] <= f_fin_limite)].copy()
            if ins_f.empty:
                ins_f = df_ins.tail(24).copy()
            fig_ins = go.Figure()
            fig_ins.add_trace(go.Bar(x=ins_f["fecha"], y=ins_f["mediano_largo"], name="Mediano y Largo Plazo", marker_color=MARINO))
            fig_ins.add_trace(go.Bar(x=ins_f["fecha"], y=ins_f["corto_plazo"], name="Corto Plazo (Letras / Adelantos)", marker_color=OCRE))
            fig_ins = estilizar_fig(fig_ins, titulo_y="Millones de USD eq.", dec_hover=0, fuente="Sec. de Finanzas (MECON)")
            fig_ins.update_layout(barmode="stack", title="Deuda del Tesoro por Plazo de Emisión (Millones de USD eq.)")
            st.plotly_chart(fig_ins, use_container_width=True)
