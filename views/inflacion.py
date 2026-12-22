import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from utils import (
    AZUL, MARINO, TERRACOTA, OCRE, VERDE, GRIS, BORDO, CELESTE,
    norm, fmt_ar, fmt_mes_es, obtener_rango_fechas, estilizar_fig,
    cargar_ipc_general, cargar_ipc_categorias, cargar_sipm_completo
)

st.header("Inflación y Precios")
st.caption("Elaboración: Valentino Kleja  ·  Fuente oficial: INDEC (IPC Nacional y SIPM)")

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

def obtener_ponderacion(nombre_div):
    nd = norm(nombre_div)
    if nd in PONDERACIONES_IPC_NACIONAL:
        return PONDERACIONES_IPC_NACIONAL[nd]
    for clave, peso in PONDERACIONES_IPC_NACIONAL.items():
        if clave.split()[0] in nd and clave.split()[-1] in nd:
            return peso
    return np.nan

tab_gen, tab_div, tab_may = st.tabs([
    "IPC General y Categorías",
    "Divisiones y Ponderadores",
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
                fig_div.update_layout(margin=dict(t=90, b=66, l=50, r=35))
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
