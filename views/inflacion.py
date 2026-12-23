import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from concurrent.futures import ThreadPoolExecutor

from utils import (
    AZUL, MARINO, TERRACOTA, OCRE, VERDE, GRIS, BORDO, CELESTE, TEAL_OSCURO,
    norm, fmt_ar, fmt_mes_es, obtener_rango_fechas, estilizar_fig,
    cargar_ipc_general, cargar_ipc_indec_todas_regiones,
    cargar_ipc_categorias, cargar_sipm_completo, cargar_canasta_basica_indec,
    cargar_pobreza_indigencia_indec
)

st.header("Inflación y Precios")
st.caption("Elaboración: Valentino Kleja  ·  Fuente oficial: INDEC (IPC Nacional y Regional, Canastas CBA/CBT, Pobreza EPH y SIPM)")

f_ini, f_fin_limite = obtener_rango_fechas()

with ThreadPoolExecutor(max_workers=5) as _ex:
    _fut_ipc = _ex.submit(cargar_ipc_general)
    _fut_cat = _ex.submit(cargar_ipc_categorias)
    _fut_sipm = _ex.submit(cargar_sipm_completo)
    _fut_cb = _ex.submit(cargar_canasta_basica_indec)
    _fut_pob = _ex.submit(cargar_pobreza_indigencia_indec)
    df_ipc_ng, df_ipc_raw = _fut_ipc.result()
    for _f in (_fut_cat, _fut_sipm, _fut_cb, _fut_pob):
        try:
            _f.result()
        except Exception:
            pass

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

def obtener_ponderacion(nombre_div):
    nd = norm(nombre_div)
    if nd in PONDERACIONES_IPC_NACIONAL:
        return PONDERACIONES_IPC_NACIONAL[nd]
    for clave, peso in PONDERACIONES_IPC_NACIONAL.items():
        if clave.split()[0] in nd and clave.split()[-1] in nd:
            return peso
    return np.nan

tab_gen, tab_div, tab_reg, tab_cb, tab_may = st.tabs([
    "IPC General y Categorías",
    "Divisiones y Ponderadores",
    "Inflación por Regiones",
    "Canasta Básica, Pobreza e Indigencia",
    "Precios Mayoristas (SIPM)"
])

# ==================== SUBSECCIÓN 1: IPC GENERAL Y CATEGORÍAS ====================
with tab_gen:
    try:
        if df_ipc_ng.empty:
            st.error("No se pudieron cargar los datos de inflación.")
        else:
            ipc_f = df_ipc_ng[(df_ipc_ng["fecha"] >= f_ini) & (df_ipc_ng["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual"])
            if not ipc_f.empty:
                ult = ipc_f.iloc[-1]
                c1, c2, c3, c4 = st.columns(4)
                c1.metric("Último dato oficial", fmt_mes_es(ult["fecha"]))
                c2.metric("Inflación mensual", f"{fmt_ar(ult['var_mensual'])}%")
                c3.metric("Media móvil 3 meses", f"{fmt_ar(ult['mm3'])}%")
                c4.metric("Inflación interanual", f"{fmt_ar(ult['var_interanual'])}%")

                col_i1, col_i2 = st.columns(2)
                with col_i1:
                    fig_ipc_m = go.Figure()
                    fig_ipc_m.add_trace(go.Bar(x=ipc_f["fecha"], y=ipc_f["var_mensual"], name="Variación mensual (%)", marker_color=AZUL))
                    fig_ipc_m.add_trace(go.Scatter(x=ipc_f["fecha"], y=ipc_f["mm3"], name="Media móvil 3M (%)", line=dict(color=TERRACOTA, width=2.5)))
                    fig_ipc_m.update_layout(title="IPC Nivel General — Variación Mensual y Media Móvil 3M (%)")
                    estilizar_fig(fig_ipc_m, titulo_y="% mensual", dec_hover=2, fuente="INDEC (IPC Nacional)")
                    st.plotly_chart(fig_ipc_m, use_container_width=True)

                with col_i2:
                    ipc_ia_df = ipc_f.dropna(subset=["var_interanual"])
                    fig_ipc_ia = go.Figure()
                    fig_ipc_ia.add_trace(go.Scatter(x=ipc_ia_df["fecha"], y=ipc_ia_df["var_interanual"], name="IPC Interanual (%)", line=dict(color=TERRACOTA, width=2.5)))
                    fig_ipc_ia.update_layout(title="IPC Nivel General — Variación Interanual (%)")
                    estilizar_fig(fig_ipc_ia, titulo_y="% interanual", dec_hover=2, fuente="INDEC (IPC Nacional)")
                    st.plotly_chart(fig_ipc_ia, use_container_width=True)

                with st.expander("¿Cómo se calcula la Media Móvil de 3 meses?"):
                    st.markdown("Para cada mes, la **Media Móvil 3M** promedia la inflación mensual de ese mes y los dos meses anteriores: $\\text{MM3}_t = (\\pi_t + \\pi_{t-1} + \\pi_{t-2}) / 3$.")

                st.markdown("---")
                st.subheader("Evolución por Categorías: Núcleo, Estacional y Regulados")
                df_cats = cargar_ipc_categorias()
                if not df_cats.empty:
                    cats_f = df_cats[(df_cats["fecha"] >= f_ini) & (df_cats["fecha"] <= f_fin_limite)].copy()
                    col_opt1, col_opt2 = st.columns([1.6, 1.0])
                    opciones_cat = [c for c in ["IPC Núcleo", "Estacional", "Regulados", "Nivel General"] if f"{c}_m" in df_cats.columns]
                    sel_cats = col_opt1.multiselect("Seleccioná las categorías a comparar:", options=opciones_cat, default=[c for c in ["IPC Núcleo", "Estacional", "Regulados"] if c in opciones_cat])
                    tipo_var_cat = col_opt2.radio("Variación:", ["Mensual (%)", "Interanual (%)"], horizontal=True)
                    suf = "_m" if "Mensual" in tipo_var_cat else "_ia"

                    if sel_cats and not cats_f.empty:
                        sub_kpi = cats_f.dropna(subset=[f"{sel_cats[0]}{suf}"])
                        if not sub_kpi.empty:
                            ult_c = sub_kpi.iloc[-1]
                            kpi_cols = st.columns(len(sel_cats))
                            for idx_c, nom_c in enumerate(sel_cats):
                                kpi_cols[idx_c].metric(f"{nom_c} ({fmt_mes_es(ult_c['fecha'])})", f"{fmt_ar(ult_c.get(f'{nom_c}{suf}'), 1)}%")

                        colores_cat = {"IPC Núcleo": MARINO, "Estacional": VERDE, "Regulados": TERRACOTA, "Nivel General": GRIS}
                        fig_cat = go.Figure()
                        for nom_c in sel_cats:
                            col_v = f"{nom_c}{suf}"
                            if col_v in cats_f.columns:
                                fig_cat.add_trace(go.Bar(x=cats_f["fecha"], y=cats_f[col_v], name=nom_c, marker_color=colores_cat.get(nom_c, AZUL)))
                        fig_cat.update_layout(barmode="group", title=f"IPC por Categorías — Variación {tipo_var_cat}")
                        estilizar_fig(fig_cat, titulo_y=tipo_var_cat, dec_hover=2, fuente="INDEC (IPC Categorías)")
                        st.plotly_chart(fig_cat, use_container_width=True)

                with st.expander("Definición oficial de las categorías del IPC y peso en la canasta (INDEC — Metodología N° 32)"):
                    st.markdown(
                        "Los porcentajes indican la **ponderación aproximada dentro de la canasta total del IPC Nacional** (ENGHo 2004/05, base dic-2016=100):\n\n"
                        "- **IPC Núcleo (~68,3% de la canasta):** Resto de los grupos del IPC una vez excluidos estacionales y regulados.\n"
                        "- **Regulados (~20,8% de la canasta):** Bienes y servicios sujetos a regulación o alto componente impositivo (electricidad, gas, agua, combustibles, transporte público, salud prepaga, correo, teléfono, educación formal y cigarrillos).\n"
                        "- **Estacional (~10,9% de la canasta):** Bienes y servicios con comportamiento estacional marcado (frutas, verduras, ropa exterior, transporte por turismo y alojamiento/excursiones)."
                    )
    except Exception:
        st.error("Ocurrió un inconveniente al graficar IPC General y Categorías.")

# ==================== SUBSECCIÓN 2: DIVISIONES Y PONDERADORES ====================
with tab_div:
    try:
        if not df_ipc_raw.empty:
            excluir_div = {"nivel general", "estacional", "estacionales", "nucleo", "ipc nucleo", "regulados", "bienes", "servicios"}
            df_div = df_ipc_raw[(~df_ipc_raw["desc_norm"].isin(excluir_div)) & (df_ipc_raw["fecha"] >= f_ini) & (df_ipc_raw["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual", "descripcion"]).copy()
            df_div["descripcion"] = df_div["descripcion"].astype(str).str.strip()
            df_div = df_div[~df_div["descripcion"].str.lower().isin(["", "nan", "none"])]

            if not df_div.empty:
                meses_div = sorted(df_div["fecha"].dropna().unique())
                col_d1, col_d2 = st.columns([1.2, 1.0])
                mes_sel_div = col_d1.selectbox("Mes para el ranking por división:", options=meses_div[::-1], format_func=fmt_mes_es)
                metrica_div = col_d2.radio("Comparar por:", ["Variación mensual (%)", "Variación interanual (%)"], horizontal=True)
                col_met = "var_mensual" if "mensual" in metrica_div else "var_interanual"

                df_div_m = df_div[df_div["fecha"] == mes_sel_div].drop_duplicates("descripcion").dropna(subset=[col_met]).sort_values(col_met).copy()
                ng_row = df_ipc_ng[df_ipc_ng["fecha"] == mes_sel_div]
                ng_val = float(ng_row[col_met].iloc[0]) if not ng_row.empty and pd.notna(ng_row[col_met].iloc[0]) else None

                etiquetas_div = df_div_m[col_met].apply(lambda v: f"{fmt_ar(v, 1)}%")
                fig_div = go.Figure(go.Bar(
                    x=df_div_m[col_met], y=df_div_m["descripcion"], orientation="h", name="",
                    marker_color=[TERRACOTA if (ng_val is not None and v > ng_val) else AZUL for v in df_div_m[col_met]],
                    text=etiquetas_div, textposition="outside",
                    customdata=etiquetas_div, hovertemplate="%{customdata}<extra></extra>"
                ))
                if ng_val is not None:
                    fig_div.add_vline(x=ng_val, line_dash="dash", line_color=MARINO, line_width=2)
                    fig_div.add_annotation(
                        x=ng_val, y=1.03, yref="paper", yanchor="bottom",
                        text=f"Nivel General: {fmt_ar(ng_val, 1)}%", showarrow=False,
                        font=dict(color="#FFFFFF", size=12), bgcolor=MARINO, borderpad=5
                    )
                fig_div.update_layout(title=f"{metrica_div} por División — {fmt_mes_es(pd.Timestamp(mes_sel_div))}")
                estilizar_fig(fig_div, titulo_x=metrica_div, horizontal=True, dec_hover=1, sufijo_y="%", altura=520, fuente="INDEC (IPC Divisiones)")
                fig_div.update_layout(margin=dict(t=90, b=94, l=50, r=35))
                st.plotly_chart(fig_div, use_container_width=True)

                st.markdown("---")
                st.subheader("Ponderadores de la Canasta Nacional (ENGHo 2004/05)")
                df_div_m["ponderacion"] = df_div_m["descripcion"].apply(obtener_ponderacion)
                df_div_m["incidencia_aprox"] = (df_div_m["var_mensual"] * df_div_m["ponderacion"]) / 100.0
                col_w1, col_w2 = st.columns([1.35, 1.0])
                with col_w1:
                    df_peso = df_div_m.dropna(subset=["ponderacion"]).sort_values("ponderacion")
                    etq_peso = df_peso["ponderacion"].apply(lambda v: f"{fmt_ar(v, 1)}%")
                    fig_peso = go.Figure(go.Bar(
                        x=df_peso["ponderacion"], y=df_peso["descripcion"], orientation="h", name="",
                        marker_color=MARINO, text=etq_peso, textposition="outside",
                        customdata=etq_peso, hovertemplate="%{customdata}<extra></extra>"
                    ))
                    fig_peso.update_layout(title="Peso de cada División en el IPC Nacional (%)")
                    estilizar_fig(fig_peso, titulo_x="Ponderación (%)", horizontal=True, dec_hover=1, sufijo_y="%", altura=440, fuente="INDEC (ENGHo 2004/05)")
                    st.plotly_chart(fig_peso, use_container_width=True)
                with col_w2:
                    st.info(
                        "**Encuesta base vigente: ENGHo 2004/05**\n\n"
                        "Las ponderaciones del IPC Nacional (base dic-2016 = 100) surgen de la **ENGHo 2004/05** actualizada por precios relativos a diciembre de 2015.\n\n"
                        "- **Peso regional:** GBA 44,7%, Pampeana 34,2%, NOA 6,9%, Cuyo 5,2%, Patagonia 4,6% y NEA 4,5%.\n"
                        "- **Alimentos (26,9%)** pesa casi 12 veces más que **Educación (2,3%)**."
                    )

                st.markdown("---")
                st.subheader("Seguimiento Histórico y Brecha de Precios Relativos")
                todas_divs = sorted([str(x) for x in df_div["descripcion"].dropna().unique().tolist() if str(x).strip()])
                defaults_div = [d for d in todas_divs if any(k in d.lower() for k in ["alimentos", "vivienda", "transporte"])][:3]
                sel_divs = st.multiselect("Elegí divisiones para comparar:", options=todas_divs, default=defaults_div)
                if sel_divs:
                    paleta_div = [AZUL, TERRACOTA, VERDE, OCRE, BORDO, CELESTE]
                    fig_ev = go.Figure()
                    for idx_d, nom_d in enumerate(sel_divs):
                        sub_d = df_div[df_div["descripcion"] == nom_d].sort_values("fecha")
                        fig_ev.add_trace(go.Scatter(x=sub_d["fecha"], y=sub_d["var_mensual"], name=nom_d, mode="lines", line=dict(color=paleta_div[idx_d % len(paleta_div)], width=2.2)))
                    ipc_ref = df_ipc_ng[(df_ipc_ng["fecha"] >= f_ini) & (df_ipc_ng["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual"])
                    fig_ev.add_trace(go.Scatter(x=ipc_ref["fecha"], y=ipc_ref["var_mensual"], name="Nivel General", mode="lines", line=dict(color=MARINO, width=2.3, dash="dot")))
                    fig_ev.update_layout(title="Evolución Mensual de las Divisiones Seleccionadas (%)")
                    estilizar_fig(fig_ev, titulo_y="% mensual", dec_hover=2, fuente="INDEC (IPC Divisiones)")
                    st.plotly_chart(fig_ev, use_container_width=True)
    except Exception:
        st.error("Ocurrió un inconveniente al cargar Divisiones.")

# ==================== SUBSECCIÓN 3: PRECIOS MAYORISTAS (IPIM + IPIB + IPP) ====================
with tab_may:
    try:
        sipm = cargar_sipm_completo()
        if not sipm:
            st.info("Los datos del SIPM (IPIM, IPIB e IPP) no respondieron en esta consulta. Probá pulsar 'Actualizar'.")
        else:
            df_ipim = sipm.get("IPIM", pd.DataFrame())
            indices_disp = [k for k in ["IPIM", "IPIB", "IPP"] if k in sipm]

            # KPIs del último mes para los 3 índices del SIPM
            cols_k = st.columns(len(indices_disp))
            for i_k, nom_i in enumerate(indices_disp):
                d_tmp = sipm[nom_i].dropna(subset=["var_mensual"])
                if not d_tmp.empty:
                    u = d_tmp.iloc[-1]
                    cols_k[i_k].metric(
                        f"{nom_i} ({fmt_mes_es(u['fecha'])})",
                        f"{fmt_ar(u['var_mensual'], 1)}% m/m",
                        delta=f"i.a.: {fmt_ar(u['var_interanual'], 1)}%  |  Acum.: {fmt_ar(u['var_acumulada'], 1)}%",
                        delta_color="off"
                    )

            c_sel1, c_sel2 = st.columns([1.4, 1.0])
            sel_idx = c_sel1.multiselect("Índices mayoristas en el gráfico:", options=indices_disp, default=indices_disp)
            tipo_var_s = c_sel2.radio("Variación:", ["Mensual (%)", "Interanual (%)", "Acumulada del año (%)"], horizontal=True)
            col_s = "var_mensual" if "Mensual" in tipo_var_s else ("var_interanual" if "Interanual" in tipo_var_s else "var_acumulada")

            if sel_idx:
                colores_s = {"IPIM": MARINO, "IPIB": VERDE, "IPP": CELESTE}
                fig_s = go.Figure()
                for nom_i in sel_idx:
                    d_f = sipm[nom_i]
                    d_f = d_f[(d_f["fecha"] >= f_ini) & (d_f["fecha"] <= f_fin_limite)].dropna(subset=[col_s])
                    if not d_f.empty:
                        fig_s.add_trace(go.Bar(x=d_f["fecha"], y=d_f[col_s], name=nom_i, marker_color=colores_s.get(nom_i, AZUL)))
                fig_s.add_hline(y=0, line_color=GRIS, line_width=1)
                fig_s.update_layout(barmode="group", title=f"Sistema de Precios Mayoristas (IPIM, IPIB e IPP) — {tipo_var_s}")
                estilizar_fig(fig_s, titulo_y=tipo_var_s, dec_hover=2, fuente="INDEC (SIPM)")
                st.plotly_chart(fig_s, use_container_width=True)

            if not df_ipim.empty:
                ipim_f = df_ipim[(df_ipim["fecha"] >= f_ini) & (df_ipim["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual"])
                col_m1, col_m2 = st.columns(2)
                with col_m1:
                    ipc_f = df_ipc_ng[(df_ipc_ng["fecha"] >= f_ini) & (df_ipc_ng["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual"])
                    comp_p = pd.merge(
                        ipc_f[["fecha", "var_mensual"]].rename(columns={"var_mensual": "Minorista (IPC)"}),
                        ipim_f[["fecha", "var_mensual"]].rename(columns={"var_mensual": "Mayorista (IPIM)"}),
                        on="fecha", how="inner"
                    )
                    if not comp_p.empty:
                        fig_ipim = go.Figure()
                        fig_ipim.add_trace(go.Scatter(x=comp_p["fecha"], y=comp_p["Minorista (IPC)"], name="Minorista (IPC)", line=dict(color=AZUL, width=2.4)))
                        fig_ipim.add_trace(go.Scatter(x=comp_p["fecha"], y=comp_p["Mayorista (IPIM)"], name="Mayorista (IPIM)", line=dict(color=OCRE, width=2.4)))
                        fig_ipim.add_hline(y=0, line_color=GRIS, line_width=1)
                        fig_ipim.update_layout(title="Mayorista (IPIM) vs. Minorista (IPC) — % Mensual")
                        estilizar_fig(fig_ipim, titulo_y="% mensual", dec_hover=2, fuente="INDEC (IPC y SIPM)")
                        st.plotly_chart(fig_ipim, use_container_width=True)
                with col_m2:
                    sub_cols = [(c, nom, col) for c, nom, col in [
                        ("prim_m", "Productos Primarios", OCRE),
                        ("manuf_m", "Manufacturados y Energía", AZUL),
                        ("imp_m", "Productos Importados", TERRACOTA),
                    ] if c in ipim_f.columns and ipim_f[c].notna().any()]
                    if sub_cols:
                        fig_sub = go.Figure()
                        for col_c, nom_c, color_c in sub_cols:
                            fig_sub.add_trace(go.Bar(x=ipim_f["fecha"], y=ipim_f[col_c], name=nom_c, marker_color=color_c))
                        fig_sub.add_hline(y=0, line_color=GRIS, line_width=1)
                        fig_sub.update_layout(barmode="group", title="IPIM por Grandes Componentes — % Mensual")
                        estilizar_fig(fig_sub, titulo_y="% mensual", dec_hover=2, fuente="INDEC (SIPM)")
                        st.plotly_chart(fig_sub, use_container_width=True)

            # Tabla resumen del último mes de IPIM, IPIB e IPP
            filas_sipm = []
            for nom_i in indices_disp:
                d_tmp = sipm[nom_i].dropna(subset=["var_mensual"])
                if not d_tmp.empty:
                    u = d_tmp.iloc[-1]
                    filas_sipm.append({
                        "Índice": nom_i,
                        "Último mes": fmt_mes_es(u["fecha"]),
                        "Mensual (%)": round(float(u["var_mensual"]), 2),
                        "Interanual (%)": round(float(u["var_interanual"]), 2),
                        "Acumulada año (%)": round(float(u["var_acumulada"]), 2) if pd.notna(u["var_acumulada"]) else np.nan,
                        "Nacionales m/m (%)": round(float(u["nac_m"]), 2) if pd.notna(u.get("nac_m")) else np.nan,
                        "Importados m/m (%)": round(float(u["imp_m"]), 2) if pd.notna(u.get("imp_m")) else np.nan,
                        "Impuestos": "Sí" if nom_i == "IPIM" else "No",
                    })
            if filas_sipm:
                st.markdown("---")
                st.subheader("Cuadro Resumen — Último Corte SIPM")
                st.dataframe(pd.DataFrame(filas_sipm), use_container_width=True, hide_index=True)

            with st.expander("Metodología SIPM (INDEC): diferencias entre IPIM, IPIB e IPP y ponderaciones"):
                st.markdown(
                    "- **IPIM:** Precios de productos nacionales e importados vendidos en el mercado interno, **incluyendo impuestos** (IVA, internos y combustibles, netos de subsidios).\n"
                    "- **IPIB:** Igual cobertura que el IPIM, pero **excluyendo el efecto impositivo**.\n"
                    "- **IPP:** Precios percibidos por el productor local (excluye importados, incluye exportaciones), **sin impuestos**.\n"
                    "- **Ponderaciones oficiales del IPIM (Base 1993):** Nacionales **92,71%** (Manufacturados 71,49%, Primarios 19,36%, Energía eléctrica 1,86%) e Importados **7,29%**."
                )
    except Exception:
        st.error("Ocurrió un inconveniente al cargar Precios Mayoristas (SIPM).")

# ==================== SUBSECCIÓN 4: INFLACIÓN POR REGIONES ====================
with tab_reg:
    try:
        df_all_reg = cargar_ipc_indec_todas_regiones()
        df_ng_reg = df_all_reg[(df_all_reg["desc_norm"] == "nivel general") & (df_all_reg["reg_norm"] != "nacional")].copy()
        if df_ng_reg.empty:
            st.info("No se encontraron aperturas regionales del IPC en esta consulta.")
        else:
            reg_f = df_ng_reg[(df_ng_reg["fecha"] >= f_ini) & (df_ng_reg["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual"]).copy()
            if reg_f.empty:
                reg_f = df_ng_reg.dropna(subset=["var_mensual"]).tail(72).copy()

            meses_reg = sorted(reg_f["fecha"].dropna().unique())
            cr1, cr2 = st.columns([1.2, 1.0])
            mes_sel_reg = cr1.selectbox("Mes de comparación regional:", options=meses_reg[::-1], format_func=fmt_mes_es, key="ipc_mes_reg")
            met_reg = cr2.radio("Métrica regional:", ["Variación mensual (%)", "Variación interanual (%)"], horizontal=True, key="ipc_met_reg")
            col_mr = "var_mensual" if "mensual" in met_reg else "var_interanual"

            sub_rm = reg_f[reg_f["fecha"] == mes_sel_reg].drop_duplicates("region").dropna(subset=[col_mr]).sort_values(col_mr).copy()
            nac_row = df_ipc_ng[df_ipc_ng["fecha"] == mes_sel_reg]
            nac_val = float(nac_row[col_mr].iloc[0]) if not nac_row.empty and pd.notna(nac_row[col_mr].iloc[0]) else None

            if not sub_rm.empty:
                r_max = sub_rm.iloc[-1]
                r_min = sub_rm.iloc[0]
                kr1, kr2, kr3, kr4 = st.columns(4)
                kr1.metric("Período", fmt_mes_es(pd.Timestamp(mes_sel_reg)))
                kr2.metric("Total Nacional", f"{fmt_ar(nac_val, 1)}%" if nac_val is not None else "—")
                kr3.metric(f"Mayor suba ({r_max['region']})", f"{fmt_ar(r_max[col_mr], 1)}%")
                kr4.metric(f"Menor suba ({r_min['region']})", f"{fmt_ar(r_min[col_mr], 1)}%")

                col_rg1, col_rg2 = st.columns([1.15, 1.35])
                with col_rg1:
                    etq_r = sub_rm[col_mr].apply(lambda v: f"{fmt_ar(v, 1)}%")
                    fig_rb = go.Figure(go.Bar(
                        x=sub_rm[col_mr], y=sub_rm["region"], orientation="h", name="",
                        marker_color=[TERRACOTA if (nac_val is not None and v > nac_val) else AZUL for v in sub_rm[col_mr]],
                        text=etq_r, textposition="outside", cliponaxis=False,
                        hovertemplate="<b>%{y}</b>: %{x:.1f}%<extra></extra>"
                    ))
                    if nac_val is not None:
                        fig_rb.add_vline(x=nac_val, line_dash="dash", line_color=MARINO, line_width=2)
                    vmax_r = float(sub_rm[col_mr].max())
                    vmin_r = min(0.0, float(sub_rm[col_mr].min()))
                    fig_rb = estilizar_fig(fig_rb, titulo_x=met_reg, es_fecha=False, horizontal=True, dec_hover=1, sufijo_y="%", altura=430, fuente="INDEC (IPC Regiones)")
                    fig_rb.update_layout(title=f"IPC por Región — {fmt_mes_es(pd.Timestamp(mes_sel_reg))}", showlegend=False)
                    fig_rb.update_xaxes(range=[vmin_r, vmax_r * 1.28 if vmax_r > 0 else 5])
                    st.plotly_chart(fig_rb, use_container_width=True)

                with col_rg2:
                    regs_disp = sorted(reg_f["region"].unique().tolist())
                    sel_regs = st.multiselect(
                        "Regiones a comparar en la serie:",
                        options=regs_disp,
                        default=[r for r in ["GBA", "Pampeana", "Patagonia"] if r in regs_disp] or regs_disp[:3],
                        key="ipc_sel_regs"
                    )
                    pal_reg = {"GBA": AZUL, "Pampeana": VERDE, "Patagonia": TERRACOTA, "Cuyo": OCRE, "Noroeste": BORDO, "Noreste": CELESTE}
                    fig_rl = go.Figure()
                    for rg in sel_regs:
                        sr = reg_f[reg_f["region"] == rg].sort_values("fecha")
                        fig_rl.add_trace(go.Scatter(x=sr["fecha"], y=sr[col_mr], name=rg, mode="lines+markers", line=dict(color=pal_reg.get(rg, AZUL), width=2.2)))
                    nac_s = df_ipc_ng[(df_ipc_ng["fecha"] >= f_ini) & (df_ipc_ng["fecha"] <= f_fin_limite)].dropna(subset=[col_mr])
                    if not nac_s.empty:
                        fig_rl.add_trace(go.Scatter(x=nac_s["fecha"], y=nac_s[col_mr], name="Total Nacional", mode="lines", line=dict(color=MARINO, width=2.6, dash="dot")))
                    fig_rl = estilizar_fig(fig_rl, titulo_y=met_reg, dec_hover=1, sufijo_y="%", altura=430, fuente="INDEC (IPC Regiones)")
                    fig_rl.update_layout(title=f"Evolución Regional — {met_reg}")
                    st.plotly_chart(fig_rl, use_container_width=True)

                # Tabla resumen regional con la división que más subió en cada región
                st.markdown("---")
                st.subheader(f"Resumen Regional y Rubro de Mayor Alza — {fmt_mes_es(pd.Timestamp(mes_sel_reg))}")
                excluir_d = {"nivel general", "estacional", "estacionales", "nucleo", "ipc nucleo", "regulados", "bienes", "servicios"}
                div_mes = df_all_reg[(df_all_reg["fecha"] == mes_sel_reg) & (~df_all_reg["desc_norm"].isin(excluir_d))].dropna(subset=["var_mensual"])
                pesos_reg = {"gba": "44,7%", "pampeana": "34,2%", "noroeste": "6,9%", "cuyo": "5,2%", "patagonia": "4,6%", "noreste": "4,5%"}
                filas_rg = []
                for _, row_r in sub_rm.iloc[::-1].iterrows():
                    rn = row_r["reg_norm"]
                    sub_d = div_mes[div_mes["reg_norm"] == rn].sort_values("var_mensual", ascending=False)
                    top_rub = f"{sub_d.iloc[0]['descripcion']} ({fmt_ar(sub_d.iloc[0]['var_mensual'], 1)}%)" if not sub_d.empty else "—"
                    filas_rg.append({
                        "Región": row_r["region"],
                        "Peso en IPC Nacional": pesos_reg.get(rn, "—"),
                        "Mensual (%)": f"{fmt_ar(row_r['var_mensual'], 1)}%",
                        "Interanual (%)": f"{fmt_ar(row_r['var_interanual'], 1)}%",
                        "División con mayor suba en el mes": top_rub,
                    })
                st.dataframe(pd.DataFrame(filas_rg), use_container_width=True, hide_index=True)
    except Exception:
        st.error("Ocurrió un inconveniente al cargar la inflación por regiones.")

# ==================== SUBSECCIÓN 5: CANASTA BÁSICA (CBA Y CBT) ====================
with tab_cb:
    try:
        df_cb = cargar_canasta_basica_indec()
        if df_cb.empty:
            st.info("Los datos de Canasta Básica Alimentaria y Total (INDEC) no respondieron en esta consulta.")
        else:
            tipo_hogar = st.radio(
                "Referencia de valuación de las canastas:",
                ["Hogar Tipo 2 (Familia de 4 integrantes = 3,09 adultos eq.)", "Adulto Equivalente (1 persona de referencia)"],
                horizontal=True,
                key="cb_tipo_hogar"
            )
            col_cba_val = "linea_indigencia" if "Hogar" in tipo_hogar else "canasta_basica_alimentaria"
            col_cbt_val = "linea_pobreza" if "Hogar" in tipo_hogar else "canasta_basica_total"
            etq_hogar = "Hogar 4 integrantes" if "Hogar" in tipo_hogar else "Adulto equivalente"

            cb_f = df_cb[(df_cb["fecha"] >= f_ini) & (df_cb["fecha"] <= f_fin_limite)].copy()
            if cb_f.empty:
                cb_f = df_cb.tail(24).copy()

            ult_cb = cb_f.iloc[-1]
            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Último dato oficial", fmt_mes_es(ult_cb["fecha"]))
            k2.metric(
                f"CBA — Línea de Indigencia ({etq_hogar})",
                f"${fmt_ar(ult_cb[col_cba_val], 0)}",
                delta=f"{fmt_ar(ult_cb['cba_m'], 1)}% m/m  |  {fmt_ar(ult_cb['cba_ia'], 1)}% i.a.",
                delta_color="off"
            )
            k3.metric(
                f"CBT — Línea de Pobreza ({etq_hogar})",
                f"${fmt_ar(ult_cb[col_cbt_val], 0)}",
                delta=f"{fmt_ar(ult_cb['cbt_m'], 1)}% m/m  |  {fmt_ar(ult_cb['cbt_ia'], 1)}% i.a.",
                delta_color="off"
            )
            engel_v = ult_cb.get("inversa_coeficiente_engel")
            k4.metric("Inversa Coef. de Engel (CBT / CBA)", f"{fmt_ar(engel_v, 2)}x" if pd.notna(engel_v) else "—")

            col_cb1, col_cb2 = st.columns(2)
            with col_cb1:
                modo_var_cb = st.radio("Comparar contra el IPC:", ["Variación mensual (%)", "Variación interanual (%)"], horizontal=True, key="cb_modo_var")
                c_cba_v = "cba_m" if "mensual" in modo_var_cb else "cba_ia"
                c_cbt_v = "cbt_m" if "mensual" in modo_var_cb else "cbt_ia"
                c_ipc_v = "var_mensual" if "mensual" in modo_var_cb else "var_interanual"

                fig_cbv = go.Figure()
                fig_cbv.add_trace(go.Scatter(x=cb_f["fecha"], y=cb_f[c_cba_v], name="CBA — Indigencia (%)", mode="lines+markers", line=dict(color=OCRE, width=2.3)))
                fig_cbv.add_trace(go.Scatter(x=cb_f["fecha"], y=cb_f[c_cbt_v], name="CBT — Pobreza (%)", mode="lines+markers", line=dict(color=TERRACOTA, width=2.4)))
                if not df_ipc_ng.empty:
                    ipc_sub = df_ipc_ng[(df_ipc_ng["fecha"] >= cb_f["fecha"].min()) & (df_ipc_ng["fecha"] <= cb_f["fecha"].max())]
                    fig_cbv.add_trace(go.Scatter(x=ipc_sub["fecha"], y=ipc_sub[c_ipc_v], name="IPC Nivel General (%)", mode="lines", line=dict(color=MARINO, width=2.5, dash="dot")))
                fig_cbv = estilizar_fig(fig_cbv, titulo_y=modo_var_cb, dec_hover=1, sufijo_y="%", fuente="INDEC (CBA/CBT e IPC)")
                fig_cbv.update_layout(title=f"CBA y CBT vs. Inflación General — {modo_var_cb}")
                st.plotly_chart(fig_cbv, use_container_width=True)

            with col_cb2:
                escala_mil = 1000.0
                fig_cbm = go.Figure()
                fig_cbm.add_trace(go.Scatter(
                    x=cb_f["fecha"], y=cb_f[col_cbt_val] / escala_mil,
                    name="CBT — Línea de Pobreza (Miles de $)", mode="lines+markers",
                    line=dict(color=TERRACOTA, width=2.5), fill="tozeroy", fillcolor="rgba(200,90,50,0.09)"
                ))
                fig_cbm.add_trace(go.Scatter(
                    x=cb_f["fecha"], y=cb_f[col_cba_val] / escala_mil,
                    name="CBA — Línea de Indigencia (Miles de $)", mode="lines+markers",
                    line=dict(color=VERDE, width=2.5), fill="tozeroy", fillcolor="rgba(42,157,143,0.12)"
                ))
                fig_cbm = estilizar_fig(fig_cbm, titulo_y="Miles de $", zoom_y=True, dec_hover=1, fuente="INDEC (Canasta Básica GBA)")
                fig_cbm.update_layout(title=f"Valor Mensual de la CBA y CBT — {etq_hogar} (Miles de $)")
                st.plotly_chart(fig_cbm, use_container_width=True)

            with st.expander("¿Qué miden la Canasta Básica Alimentaria (CBA) y la Canasta Básica Total (CBT)?"):
                st.markdown(
                    "- **Canasta Básica Alimentaria (CBA — Línea de Indigencia):** Conjunto de alimentos y bebidas esenciales para cubrir los requerimientos kilocalóricos y proteicos mensuales. Si los ingresos de un hogar no alcanzan la CBA, se considera en situación de **indigencia**.\n"
                    "- **Canasta Básica Total (CBT — Línea de Pobreza):** Amplía la CBA sumando bienes y servicios no alimentarios (vestimenta, transporte, salud, educación, vivienda) mediante la **Inversa del Coeficiente de Engel**. Marca el umbral de **pobreza**.\n"
                    "- **Hogar Tipo 2 (4 integrantes):** Compuesto por un varón de 35 años, una mujer de 31 años, un hijo de 6 años y una hija de 8 años, equivalente a **3,09 adultos equivalentes**."
                )

        # --- Bloque de Pobreza e Indigencia (EPH Semestral — INDEC) ---
        df_pob = cargar_pobreza_indigencia_indec()
        if not df_pob.empty:
            st.markdown("---")
            st.subheader("Incidencia de la Pobreza y la Indigencia (EPH — INDEC, 31 Aglomerados Urbanos)")
            pob_f = df_pob[(df_pob["fecha"] >= f_ini) & (df_pob["fecha"] <= f_fin_limite)].copy()
            if len(pob_f) < 2:
                pob_f = df_pob.tail(10).copy()

            u_p = pob_f.iloc[-1]
            prev_p = pob_f.iloc[-2] if len(pob_f) >= 2 else None
            p1, p2, p3, p4 = st.columns(4)
            p1.metric(
                f"Pobreza — Personas ({u_p['semestre']})",
                f"{fmt_ar(u_p['pobreza_personas'], 1)}%",
                delta=f"{fmt_ar(u_p['pobreza_personas'] - prev_p['pobreza_personas'], 1)} p.p. vs. {prev_p['semestre']}" if prev_p is not None else None,
                delta_color="inverse"
            )
            p2.metric(
                "Pobreza — Hogares",
                f"{fmt_ar(u_p['pobreza_hogares'], 1)}%",
                delta=f"{fmt_ar(u_p['pobreza_hogares'] - prev_p['pobreza_hogares'], 1)} p.p." if prev_p is not None else None,
                delta_color="inverse"
            )
            p3.metric(
                "Indigencia — Personas",
                f"{fmt_ar(u_p['indigencia_personas'], 1)}%",
                delta=f"{fmt_ar(u_p['indigencia_personas'] - prev_p['indigencia_personas'], 1)} p.p." if prev_p is not None else None,
                delta_color="inverse"
            )
            p4.metric(
                "Indigencia — Hogares",
                f"{fmt_ar(u_p['indigencia_hogares'], 1)}%",
                delta=f"{fmt_ar(u_p['indigencia_hogares'] - prev_p['indigencia_hogares'], 1)} p.p." if prev_p is not None else None,
                delta_color="inverse"
            )

            col_p1, col_p2 = st.columns(2)
            with col_p1:
                fig_pp = go.Figure()
                fig_pp.add_trace(go.Bar(
                    x=pob_f["semestre"], y=pob_f["pobreza_personas"], name="Pobreza — Personas (%)",
                    marker_color=TERRACOTA, text=pob_f["pobreza_personas"].apply(lambda v: f"{fmt_ar(v, 1)}%"),
                    textposition="outside"
                ))
                fig_pp.add_trace(go.Bar(
                    x=pob_f["semestre"], y=pob_f["pobreza_hogares"], name="Pobreza — Hogares (%)",
                    marker_color=OCRE, text=pob_f["pobreza_hogares"].apply(lambda v: f"{fmt_ar(v, 1)}%"),
                    textposition="outside"
                ))
                fig_pp = estilizar_fig(fig_pp, titulo_y="% de la población / hogares", es_fecha=False, dec_hover=1, sufijo_y="%", fuente="INDEC (EPH — Semestral)")
                fig_pp.update_layout(barmode="group", title="Tasa de Pobreza Semestral: Personas y Hogares (%)")
                fig_pp.update_yaxes(range=[0, float(pob_f["pobreza_personas"].max()) * 1.18])
                st.plotly_chart(fig_pp, use_container_width=True)

            with col_p2:
                fig_pi = go.Figure()
                fig_pi.add_trace(go.Bar(
                    x=pob_f["semestre"], y=pob_f["indigencia_personas"], name="Indigencia — Personas (%)",
                    marker_color=BORDO, text=pob_f["indigencia_personas"].apply(lambda v: f"{fmt_ar(v, 1)}%"),
                    textposition="outside"
                ))
                fig_pi.add_trace(go.Bar(
                    x=pob_f["semestre"], y=pob_f["indigencia_hogares"], name="Indigencia — Hogares (%)",
                    marker_color=MARINO, text=pob_f["indigencia_hogares"].apply(lambda v: f"{fmt_ar(v, 1)}%"),
                    textposition="outside"
                ))
                fig_pi = estilizar_fig(fig_pi, titulo_y="% de la población / hogares", es_fecha=False, dec_hover=1, sufijo_y="%", fuente="INDEC (EPH — Semestral)")
                fig_pi.update_layout(barmode="group", title="Tasa de Indigencia Semestral: Personas y Hogares (%)")
                fig_pi.update_yaxes(range=[0, float(pob_f["indigencia_personas"].max()) * 1.22])
                st.plotly_chart(fig_pi, use_container_width=True)
    except Exception:
        st.error("Ocurrió un inconveniente al cargar la Canasta Básica.")
