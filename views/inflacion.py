import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from utils import (
    AZUL, MARINO, TERRACOTA, OCRE, VERDE, GRIS, BORDO,
    norm, fmt_ar, fmt_mes_es, obtener_rango_fechas, estilizar_fig,
    cargar_ipc_general, cargar_ipc_categorias, cargar_ipim_mayorista
)

st.header("Inflación y Precios")
st.caption("Fuente oficial: INDEC — Índice de Precios al Consumidor (IPC Nacional) y Sistema de Precios Mayoristas (SIPM)")

f_ini, f_fin_limite = obtener_rango_fechas()
df_ipc_ng, df_ipc_raw = cargar_ipc_general()

PONDERACIONES_IPC_NACIONAL = {
    "alimentos y bebidas no alcoholicas": 26.9,
    "transporte": 11.0,
    "prendas de vestir y calzado": 9.9,
    "vivienda, agua, electricidad, gas y otros combustibles": 9.4,
    "restaurantes y hoteles": 9.0,
    "salud": 8.0,
    "recreacion y cultura": 7.3,
    "equipamiento y mantenimiento del hogar": 6.4,
    "bebidas alcoholicas y tabaco": 3.5,
    "bienes y servicios varios": 3.5,
    "comunicacion": 2.8,
    "educacion": 2.3,
}

tab_gen, tab_cat, tab_div, tab_may = st.tabs([
    "IPC Nivel General",
    "Núcleo, Regulados y Estacional",
    "Divisiones COICOP",
    "Precios Mayoristas (SIPM: IPIM, IPIB e IPP)"
])

# ==================== SUBSECCIÓN 1: IPC GENERAL ====================
with tab_gen:
    if df_ipc_ng.empty:
        st.warning("No se pudo cargar el IPC Nivel General desde el INDEC.")
    else:
        ipc_f = df_ipc_ng[(df_ipc_ng["fecha"] >= f_ini) & (df_ipc_ng["fecha"] <= f_fin_limite)].copy()
        if ipc_f.empty:
            st.warning("No hay datos de IPC para el rango seleccionado.")
        else:
            ult = ipc_f.iloc[-1]
            prev = ipc_f.iloc[-2] if len(ipc_f) >= 2 else ult
            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Último dato oficial", fmt_mes_es(ult["fecha"]))
            k2.metric(
                "Inflación Mensual",
                f"{fmt_ar(ult['var_mensual'], 1)}%",
                delta=f"{fmt_ar(ult['var_mensual'] - prev['var_mensual'], 1)} p.p. vs. mes ant.",
                delta_color="inverse"
            )
            k3.metric("Inflación Interanual", f"{fmt_ar(ult['var_interanual'], 1)}%")
            k4.metric("Acumulada del Año", f"{fmt_ar(ult['var_acumulada'], 1)}%")

            col1, col2 = st.columns(2)
            with col1:
                fig_m = go.Figure()
                fig_m.add_trace(go.Bar(x=ipc_f["fecha"], y=ipc_f["var_mensual"], name="IPC Mensual (%)", marker_color=AZUL))
                fig_m.add_trace(go.Scatter(x=ipc_f["fecha"], y=ipc_f["mm3"], name="Media Móvil 3M (%)", line=dict(color=TERRACOTA, width=2.4)))
                fig_m.update_layout(title="IPC Nacional — Variación Mensual y Media Móvil 3M (%)")
                estilizar_fig(fig_m, titulo_y="% mensual", dec_hover=2, fuente="INDEC (IPC Nacional)")
                st.plotly_chart(fig_m, use_container_width=True)

            with col2:
                fig_ia = go.Figure()
                fig_ia.add_trace(go.Scatter(
                    x=ipc_f["fecha"], y=ipc_f["var_interanual"],
                    name="IPC Interanual (%)", mode="lines+markers", marker=dict(size=4),
                    line=dict(color=MARINO, width=2.5)
                ))
                fig_ia.update_layout(title="IPC Nacional — Variación Interanual (%)")
                estilizar_fig(fig_ia, titulo_y="% interanual", dec_hover=2, fuente="INDEC (IPC Nacional)")
                st.plotly_chart(fig_ia, use_container_width=True)

# ==================== SUBSECCIÓN 2: CATEGORÍAS ====================
with tab_cat:
    df_cat = cargar_ipc_categorias()
    if df_cat.empty:
        st.info("No se pudieron cargar las categorías del IPC (Núcleo, Regulados y Estacional) en esta consulta.")
    else:
        cat_f = df_cat[(df_cat["fecha"] >= f_ini) & (df_cat["fecha"] <= f_fin_limite)].dropna(subset=["nucleo_m"]).copy()
        if cat_f.empty:
            st.warning("No hay datos de categorías para el período seleccionado.")
        else:
            ult_c = cat_f.iloc[-1]
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Último mes", fmt_mes_es(ult_c["fecha"]))
            c2.metric("IPC Núcleo (m/m)", f"{fmt_ar(ult_c['nucleo_m'], 1)}%", delta=f"{fmt_ar(ult_c.get('nucleo_ia'), 1)}% i.a." if pd.notna(ult_c.get("nucleo_ia")) else None, delta_color="off")
            c3.metric("Regulados (m/m)", f"{fmt_ar(ult_c['regulados_m'], 1)}%", delta=f"{fmt_ar(ult_c.get('regulados_ia'), 1)}% i.a." if pd.notna(ult_c.get("regulados_ia")) else None, delta_color="off")
            c4.metric("Estacional (m/m)", f"{fmt_ar(ult_c['estacional_m'], 1)}%", delta=f"{fmt_ar(ult_c.get('estacional_ia'), 1)}% i.a." if pd.notna(ult_c.get("estacional_ia")) else None, delta_color="off")

            vista_cat = st.radio(
                "Métrica a graficar:",
                options=["Variación Mensual (%)", "Variación Interanual (%)"],
                horizontal=True,
                key="ipc_cat_metrica"
            )
            suf_col = "_m" if "Mensual" in vista_cat else "_ia"

            fig_cat = go.Figure()
            fig_cat.add_trace(go.Scatter(x=cat_f["fecha"], y=cat_f[f"nucleo{suf_col}"], name="IPC Núcleo", line=dict(color=MARINO, width=2.6)))
            fig_cat.add_trace(go.Scatter(x=cat_f["fecha"], y=cat_f[f"regulados{suf_col}"], name="Regulados", line=dict(color=TERRACOTA, width=2.2)))
            fig_cat.add_trace(go.Scatter(x=cat_f["fecha"], y=cat_f[f"estacional{suf_col}"], name="Estacional", line=dict(color=VERDE, width=2.0, dash="dot")))
            fig_cat.add_hline(y=0, line_color=GRIS, line_width=1)
            fig_cat.update_layout(title=f"Categorías del IPC Nacional — {vista_cat}")
            estilizar_fig(fig_cat, titulo_y="%", dec_hover=2, fuente="INDEC (IPC Nacional)")
            st.plotly_chart(fig_cat, use_container_width=True)

# ==================== SUBSECCIÓN 3: DIVISIONES COICOP ====================
with tab_div:
    if df_ipc_raw.empty:
        st.info("No hay datos de divisiones COICOP disponibles.")
    else:
        df_divs = df_ipc_raw[
            (df_ipc_raw["region_norm"] == "nacional")
            & (df_ipc_raw["desc_norm"].isin(PONDERACIONES_IPC_NACIONAL.keys()))
        ].copy()
        df_divs_f = df_divs[(df_divs["fecha"] >= f_ini) & (df_divs["fecha"] <= f_fin_limite)].copy()
        if not df_divs_f.empty:
            fechas_disp = sorted(df_divs_f["fecha"].unique(), reverse=True)
            col_sel1, col_sel2 = st.columns([2, 1])
            with col_sel1:
                mes_div = st.selectbox("Mes de análisis:", options=fechas_disp, format_func=fmt_mes_es, key="ipc_div_mes")
            with col_sel2:
                met_div = st.radio("Variación:", ["Mensual (%)", "Interanual (%)"], horizontal=True, key="ipc_div_met")

            col_val = "var_mensual" if "Mensual" in met_div else "var_interanual"
            sub_d = df_divs_f[df_divs_f["fecha"] == mes_div].dropna(subset=[col_val]).sort_values(col_val)
            if not sub_d.empty:
                fig_d = go.Figure(go.Bar(
                    x=sub_d[col_val], y=sub_d["descripcion"], orientation="h",
                    marker_color=[TERRACOTA if v > sub_d[col_val].median() else AZUL for v in sub_d[col_val]],
                    text=sub_d[col_val].apply(lambda v: f"{fmt_ar(v, 1)}%"),
                    textposition="outside"
                ))
                fig_d.add_vline(x=0, line_color=GRIS, line_width=1)
                fig_d.update_layout(title=f"Inflación por División COICOP ({met_div}) — {fmt_mes_es(mes_div)}")
                estilizar_fig(fig_d, titulo_x=met_div, horizontal=True, dec_hover=2, altura=480, fuente="INDEC (IPC Nacional)")
                st.plotly_chart(fig_d, use_container_width=True)

# ==================== SUBSECCIÓN 4: PRECIOS MAYORISTAS (SIPM) ====================
with tab_may:
    try:
        df_ipim = cargar_ipim_mayorista()
        if df_ipim.empty:
            st.info("No se pudieron cargar las series del Sistema de Precios Mayoristas (SIPM) en esta consulta.")
        else:
            ipim_f = df_ipim[(df_ipim["fecha"] >= f_ini) & (df_ipim["fecha"] <= f_fin_limite)].copy()
            if ipim_f.empty:
                st.warning("No hay datos de Precios Mayoristas para el período seleccionado.")
            else:
                ult_w = ipim_f.iloc[-1]
                w1, w2, w3, w4 = st.columns(4)
                w1.metric("Último dato SIPM", fmt_mes_es(ult_w["fecha"]))
                w2.metric(
                    "IPIM (con impuestos)",
                    f"{fmt_ar(ult_w['var_mensual'], 1)}% m/m",
                    delta=f"{fmt_ar(ult_w['var_interanual'], 1)}% i.a.",
                    delta_color="off"
                )
                if "ipib_m" in ipim_f.columns and pd.notna(ult_w.get("ipib_m")):
                    w3.metric(
                        "IPIB (sin impuestos)",
                        f"{fmt_ar(ult_w['ipib_m'], 1)}% m/m",
                        delta=f"{fmt_ar(ult_w.get('ipib_ia'), 1)}% i.a.",
                        delta_color="off"
                    )
                else:
                    w3.metric("IPIM Acumulado Año", f"{fmt_ar(ult_w.get('var_acumulada'), 1)}%")

                if "ipp_m" in ipim_f.columns and pd.notna(ult_w.get("ipp_m")):
                    w4.metric(
                        "IPP (Productor local)",
                        f"{fmt_ar(ult_w['ipp_m'], 1)}% m/m",
                        delta=f"{fmt_ar(ult_w.get('ipp_ia'), 1)}% i.a.",
                        delta_color="off"
                    )
                else:
                    w4.metric("IPIM Nivel Índice", f"{fmt_ar(ult_w['ipim'], 1)}")

                # Cruce con IPC Minorista para comparar en el mismo gráfico
                comp_p = ipim_f.copy()
                if not df_ipc_ng.empty:
                    comp_p = pd.merge(
                        comp_p,
                        df_ipc_ng[["fecha", "var_mensual", "var_interanual", "var_acumulada"]].rename(
                            columns={"var_mensual": "ipc_m", "var_interanual": "ipc_ia", "var_acumulada": "ipc_acum"}
                        ),
                        on="fecha", how="left"
                    )

                col_ctrl1, col_ctrl2 = st.columns([1.2, 2.3])
                with col_ctrl1:
                    metrica_sipm = st.radio(
                        "Métrica a graficar:",
                        options=["Variación Mensual (%)", "Variación Interanual (%)", "Acumulada del Año (%)"],
                        horizontal=True,
                        key="sipm_metrica_sel"
                    )

                mapa_cols = {
                    "Variación Mensual (%)": {
                        "IPIM (Mayorista c/imp.)": ("var_mensual", OCRE, "solid"),
                        "IPIB (Mayorista s/imp.)": ("ipib_m", VERDE, "solid"),
                        "IPP (Productor local)": ("ipp_m", BORDO, "dash"),
                        "IPC (Minorista)": ("ipc_m", AZUL, "solid"),
                    },
                    "Variación Interanual (%)": {
                        "IPIM (Mayorista c/imp.)": ("var_interanual", OCRE, "solid"),
                        "IPIB (Mayorista s/imp.)": ("ipib_ia", VERDE, "solid"),
                        "IPP (Productor local)": ("ipp_ia", BORDO, "dash"),
                        "IPC (Minorista)": ("ipc_ia", AZUL, "solid"),
                    },
                    "Acumulada del Año (%)": {
                        "IPIM (Mayorista c/imp.)": ("var_acumulada", OCRE, "solid"),
                        "IPIB (Mayorista s/imp.)": ("ipib_acum", VERDE, "solid"),
                        "IPP (Productor local)": ("ipp_acum", BORDO, "dash"),
                        "IPC (Minorista)": ("ipc_acum", AZUL, "solid"),
                    },
                }[metrica_sipm]

                opciones_disp = [k for k, (c, _, _) in mapa_cols.items() if c in comp_p.columns and comp_p[c].notna().any()]
                with col_ctrl2:
                    sel_sipm = st.multiselect(
                        "Series a comparar en el mismo gráfico (SIPM vs. IPC):",
                        options=opciones_disp,
                        default=opciones_disp,
                        key="sipm_series_sel"
                    )

                if sel_sipm:
                    fig_ipim = go.Figure()
                    for etq in sel_sipm:
                        col_s, color_s, dash_s = mapa_cols[etq]
                        fig_ipim.add_trace(go.Scatter(
                            x=comp_p["fecha"], y=comp_p[col_s],
                            name=etq, line=dict(color=color_s, width=2.4, dash=dash_s)
                        ))
                    fig_ipim.add_hline(y=0, line_color=GRIS, line_width=1)
                    fig_ipim.update_layout(title=f"Sistema de Precios Mayoristas (IPIM, IPIB, IPP) vs. IPC — {metrica_sipm}")
                    estilizar_fig(fig_ipim, titulo_y="%", dec_hover=2, fuente="INDEC (SIPM e IPC Nacional)")
                    st.plotly_chart(fig_ipim, use_container_width=True)

                # Tabla resumen comparativa debajo del gráfico principal
                st.subheader(f"Resumen Comparativo SIPM e IPC — {fmt_mes_es(ult_w['fecha'])}")
                ult_c = comp_p.iloc[-1]
                filas_sipm = [
                    {
                        "Índice": "IPIM (Internos al por Mayor)",
                        "Var. Mensual (%)": round(float(ult_c["var_mensual"]), 2) if pd.notna(ult_c.get("var_mensual")) else np.nan,
                        "Var. Interanual (%)": round(float(ult_c["var_interanual"]), 2) if pd.notna(ult_c.get("var_interanual")) else np.nan,
                        "Acumulada Año (%)": round(float(ult_c["var_acumulada"]), 2) if pd.notna(ult_c.get("var_acumulada")) else np.nan,
                        "Nivel Índice": round(float(ult_c["ipim"]), 1) if pd.notna(ult_c.get("ipim")) else np.nan,
                    }
                ]
                if "ipib" in comp_p.columns and pd.notna(ult_c.get("ipib")):
                    filas_sipm.append({
                        "Índice": "IPIB (Internos Básicos s/imp.)",
                        "Var. Mensual (%)": round(float(ult_c["ipib_m"]), 2) if pd.notna(ult_c.get("ipib_m")) else np.nan,
                        "Var. Interanual (%)": round(float(ult_c["ipib_ia"]), 2) if pd.notna(ult_c.get("ipib_ia")) else np.nan,
                        "Acumulada Año (%)": round(float(ult_c["ipib_acum"]), 2) if pd.notna(ult_c.get("ipib_acum")) else np.nan,
                        "Nivel Índice": round(float(ult_c["ipib"]), 1),
                    })
                if "ipp" in comp_p.columns and pd.notna(ult_c.get("ipp")):
                    filas_sipm.append({
                        "Índice": "IPP (Básicos del Productor)",
                        "Var. Mensual (%)": round(float(ult_c["ipp_m"]), 2) if pd.notna(ult_c.get("ipp_m")) else np.nan,
                        "Var. Interanual (%)": round(float(ult_c["ipp_ia"]), 2) if pd.notna(ult_c.get("ipp_ia")) else np.nan,
                        "Acumulada Año (%)": round(float(ult_c["ipp_acum"]), 2) if pd.notna(ult_c.get("ipp_acum")) else np.nan,
                        "Nivel Índice": round(float(ult_c["ipp"]), 1),
                    })
                if "nac_m" in comp_p.columns and pd.notna(ult_c.get("nac_m")):
                    filas_sipm.append({
                        "Índice": "IPIM — Productos Nacionales",
                        "Var. Mensual (%)": round(float(ult_c["nac_m"]), 2),
                        "Var. Interanual (%)": round(float(ult_c["nac_ia"]), 2) if pd.notna(ult_c.get("nac_ia")) else np.nan,
                        "Acumulada Año (%)": np.nan,
                        "Nivel Índice": round(float(ult_c["nacionales"]), 1),
                    })
                if "imp_m" in comp_p.columns and pd.notna(ult_c.get("imp_m")):
                    filas_sipm.append({
                        "Índice": "IPIM — Productos Importados",
                        "Var. Mensual (%)": round(float(ult_c["imp_m"]), 2),
                        "Var. Interanual (%)": round(float(ult_c["imp_ia"]), 2) if pd.notna(ult_c.get("imp_ia")) else np.nan,
                        "Acumulada Año (%)": np.nan,
                        "Nivel Índice": round(float(ult_c["importados"]), 1),
                    })
                if "ipc_m" in comp_p.columns and pd.notna(ult_c.get("ipc_m")):
                    filas_sipm.append({
                        "Índice": "IPC Nacional (Referencia Minorista)",
                        "Var. Mensual (%)": round(float(ult_c["ipc_m"]), 2),
                        "Var. Interanual (%)": round(float(ult_c["ipc_ia"]), 2) if pd.notna(ult_c.get("ipc_ia")) else np.nan,
                        "Acumulada Año (%)": round(float(ult_c["ipc_acum"]), 2) if pd.notna(ult_c.get("ipc_acum")) else np.nan,
                        "Nivel Índice": np.nan,
                    })
                st.dataframe(pd.DataFrame(filas_sipm), use_container_width=True, hide_index=True)

                # Fila inferior: Nacionales vs Importados + Brecha Mayorista vs Minorista / Impuestos
                col_m1, col_m2 = st.columns(2)
                with col_m1:
                    if "nac_m" in ipim_f.columns and "imp_m" in ipim_f.columns and ipim_f["imp_m"].notna().any():
                        fig_ni = go.Figure()
                        fig_ni.add_trace(go.Bar(x=ipim_f["fecha"], y=ipim_f["nac_m"], name="Productos Nacionales (%)", marker_color=AZUL))
                        fig_ni.add_trace(go.Bar(x=ipim_f["fecha"], y=ipim_f["imp_m"], name="Productos Importados (%)", marker_color=TERRACOTA))
                        fig_ni.add_hline(y=0, line_color=GRIS, line_width=1)
                        fig_ni.update_layout(barmode="group", title="IPIM: Nacionales vs. Importados — Variación Mensual (%)")
                        estilizar_fig(fig_ni, titulo_y="% mensual", dec_hover=2, fuente="INDEC (SIPM)")
                        st.plotly_chart(fig_ni, use_container_width=True)

                with col_m2:
                    if "ipc_m" in comp_p.columns and comp_p["ipc_m"].notna().any():
                        comp_p["brecha_ipim_ipc"] = comp_p["var_mensual"] - comp_p["ipc_m"]
                        fig_br = go.Figure()
                        fig_br.add_trace(go.Bar(
                            x=comp_p["fecha"], y=comp_p["brecha_ipim_ipc"],
                            name="Brecha IPIM − IPC (p.p.)",
                            marker_color=[TERRACOTA if v >= 0 else AZUL for v in comp_p["brecha_ipim_ipc"].fillna(0)]
                        ))
                        if "ipib_m" in comp_p.columns and comp_p["ipib_m"].notna().any():
                            comp_p["efecto_imp"] = comp_p["var_mensual"] - comp_p["ipib_m"]
                            fig_br.add_trace(go.Scatter(
                                x=comp_p["fecha"], y=comp_p["efecto_imp"],
                                name="Efecto Impuestos (IPIM − IPIB, p.p.)",
                                line=dict(color=MARINO, width=2.0)
                            ))
                        fig_br.add_hline(y=0, line_color=GRIS, line_width=1)
                        fig_br.update_layout(title="Brecha Mayorista–Minorista y Efecto Impositivo (p.p. mensuales)")
                        estilizar_fig(fig_br, titulo_y="p.p.", dec_hover=2, fuente="INDEC (SIPM e IPC)")
                        st.plotly_chart(fig_br, use_container_width=True)

                with st.expander("Metodología SIPM: diferencias entre IPIM, IPIB e IPP y ponderaciones (INDEC — Base 1993, ref. dic-2015=100)"):
                    st.markdown(
                        "- **IPIM (Índice de Precios Internos al por Mayor):** Mide los precios de productos nacionales e importados vendidos en el mercado interno, **incluyendo impuestos** (IVA, internos y combustibles, netos de subsidios). Excluye exportaciones.\n"
                        "- **IPIB (Índice de Precios Internos Básicos al por Mayor):** Igual cobertura que el IPIM, pero **sin impuestos**, permitiendo aislar cambios tributarios (como subas de impuestos a los combustibles o IVA) de decisiones del productor.\n"
                        "- **IPP (Índice de Precios Básicos del Productor):** Mide solo producción local (excluye importados, incluye exportaciones) **sin impuestos**.\n"
                        "- **Ponderaciones oficiales del IPIM (Base 1993):** **Productos Nacionales 92,71%** (Manufacturados 71,49%, Primarios 19,36% y Energía eléctrica 1,86%) y **Productos Importados 7,29%**."
                    )
    except Exception:
        st.error("Ocurrió un inconveniente al cargar Precios Mayoristas (SIPM).")
