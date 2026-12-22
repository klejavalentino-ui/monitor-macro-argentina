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
    "Precios Mayoristas (IPIM)"
])

# ==================== SUBSECCIÓN 1: IPC GENERAL Y CATEGORÍAS ====================
with tab_gen:
    try:
        if df_ipc_ng.empty:
            st.error("No se pudieron cargar los datos de inflación en este momento.")
        else:
            ipc_f = df_ipc_ng[(df_ipc_ng["fecha"] >= f_ini) & (df_ipc_ng["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual"])

            if ipc_f.empty:
                st.warning("No hay datos de IPC para el período seleccionado.")
            else:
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
                    estilizar_fig(fig_ipc_m, titulo_y="% mensual", dec_hover=2)
                    st.plotly_chart(fig_ipc_m, use_container_width=True)

                with col_i2:
                    ipc_ia_df = ipc_f.dropna(subset=["var_interanual"])
                    fig_ipc_ia = go.Figure()
                    fig_ipc_ia.add_trace(go.Scatter(
                        x=ipc_ia_df["fecha"], y=ipc_ia_df["var_interanual"],
                        name="IPC Interanual (%)", line=dict(color=TERRACOTA, width=2.5)
                    ))
                    fig_ipc_ia.update_layout(title="IPC Nivel General — Variación Interanual (%)")
                    estilizar_fig(fig_ipc_ia, titulo_y="% interanual", dec_hover=2)
                    st.plotly_chart(fig_ipc_ia, use_container_width=True)

                with st.expander("¿Cómo se calcula la Media Móvil de 3 meses?"):
                    st.markdown(
                        "Para cada mes, la **Media Móvil 3M** promedia la inflación mensual de ese mes y los dos meses anteriores: "
                        "$\\text{MM3}_t = (\\pi_t + \\pi_{t-1} + \\pi_{t-2}) / 3$. "
                        "Sirve para ver la tendencia real de fondo eliminando saltos puntuales de un solo mes."
                    )

                # --- Categorías: Núcleo, Estacional y Regulados ---
                st.markdown("---")
                st.subheader("Evolución por Categorías: Núcleo, Estacional y Regulados")

                df_cats = cargar_ipc_categorias()
                if not df_cats.empty:
                    cats_f = df_cats[(df_cats["fecha"] >= f_ini) & (df_cats["fecha"] <= f_fin_limite)].copy()
                    col_opt1, col_opt2 = st.columns([1.6, 1.0])
                    opciones_cat = [c for c in ["IPC Núcleo", "Estacional", "Regulados", "Nivel General"] if f"{c}_m" in df_cats.columns]
                    sel_cats = col_opt1.multiselect(
                        "Seleccioná las categorías a comparar:",
                        options=opciones_cat,
                        default=[c for c in ["IPC Núcleo", "Estacional", "Regulados"] if c in opciones_cat]
                    )
                    tipo_var_cat = col_opt2.radio("Variación:", ["Mensual (%)", "Interanual (%)"], horizontal=True)
                    suf = "_m" if "Mensual" in tipo_var_cat else "_ia"

                    if sel_cats and not cats_f.empty:
                        col_ref = f"{sel_cats[0]}{suf}"
                        sub_kpi = cats_f.dropna(subset=[col_ref])
                        if not sub_kpi.empty:
                            ult_c = sub_kpi.iloc[-1]
                            kpi_cols = st.columns(len(sel_cats))
                            for idx_c, nom_c in enumerate(sel_cats):
                                kpi_cols[idx_c].metric(
                                    f"{nom_c} ({fmt_mes_es(ult_c['fecha'])})",
                                    f"{fmt_ar(ult_c.get(f'{nom_c}{suf}'), 1)}%"
                                )

                        colores_cat = {
                            "IPC Núcleo": MARINO,
                            "Estacional": VERDE,
                            "Regulados": TERRACOTA,
                            "Nivel General": GRIS,
                        }
                        fig_cat = go.Figure()
                        for nom_c in sel_cats:
                            col_v = f"{nom_c}{suf}"
                            if col_v in cats_f.columns:
                                fig_cat.add_trace(go.Bar(
                                    x=cats_f["fecha"], y=cats_f[col_v],
                                    name=nom_c, marker_color=colores_cat.get(nom_c, AZUL)
                                ))
                        fig_cat.update_layout(
                            barmode="group",
                            title=f"IPC por Categorías — Variación {tipo_var_cat}"
                        )
                        estilizar_fig(fig_cat, titulo_y=tipo_var_cat, dec_hover=2)
                        st.plotly_chart(fig_cat, use_container_width=True)
                else:
                    st.info("Las series de categorías (Núcleo, Estacional y Regulados) no respondieron en esta consulta.")

                with st.expander("Definición oficial de las categorías del IPC y su peso en la canasta (INDEC — Metodología N° 32)"):
                    st.markdown(
                        "Los porcentajes indican la **ponderación aproximada que representa cada categoría dentro de la canasta total del IPC Nacional** "
                        "(ENGHo 2004/05 actualizada a precios de diciembre 2015, base dic-2016 = 100):\n\n"
                        "- **IPC Núcleo (~68,3% de la canasta total):** Comprende el resto de los grupos del IPC una vez excluidos los bienes y servicios estacionales y regulados. "
                        "Refleja la trayectoria subyacente de los precios sin shocks climáticos/estacionales ni ajustes tarifarios o impositivos.\n"
                        "- **Regulados (~20,8% de la canasta total):** Bienes y servicios cuyos precios están sujetos a regulación o tienen alto componente impositivo: "
                        "combustibles para la vivienda, electricidad, agua y servicios sanitarios, sistemas de salud y servicios auxiliares, transporte público de pasajeros, "
                        "funcionamiento y mantenimiento de vehículos, correo, teléfono, educación formal y cigarrillos y accesorios.\n"
                        "- **Estacional (~10,9% de la canasta total):** Bienes y servicios con comportamiento estacional —principalmente frutas, verduras, ropa exterior, "
                        "transporte por turismo y alojamiento y excursiones— que registran alzas y bajas marcadas según la época del año."
                    )
    except Exception:
        st.error("Ocurrió un inconveniente al graficar IPC General y Categorías.")

# ==================== SUBSECCIÓN 2: DIVISIONES Y PONDERADORES ====================
with tab_div:
    try:
        if df_ipc_raw.empty:
            st.info("El desglose por divisiones no estuvo disponible en esta consulta.")
        else:
            excluir_div = {"nivel general", "estacional", "estacionales", "nucleo", "ipc nucleo", "regulados", "bienes", "servicios"}
            df_div = df_ipc_raw[
                (~df_ipc_raw["desc_norm"].isin(excluir_div)) &
                (df_ipc_raw["fecha"] >= f_ini) & (df_ipc_raw["fecha"] <= f_fin_limite)
            ].dropna(subset=["var_mensual", "descripcion"]).copy()
            df_div["descripcion"] = df_div["descripcion"].astype(str).str.strip()
            df_div = df_div[~df_div["descripcion"].str.lower().isin(["", "nan", "none"])]

            if df_div.empty:
                st.warning("No hay datos por divisiones para el período seleccionado.")
            else:
                meses_div = sorted(df_div["fecha"].dropna().unique())
                col_d1, col_d2 = st.columns([1.2, 1.0])
                mes_sel_div = col_d1.selectbox(
                    "Mes para el ranking por división:",
                    options=meses_div[::-1],
                    format_func=fmt_mes_es
                )
                metrica_div = col_d2.radio("Comparar por:", ["Variación mensual (%)", "Variación interanual (%)"], horizontal=True)
                col_met = "var_mensual" if "mensual" in metrica_div else "var_interanual"

                df_div_m = df_div[df_div["fecha"] == mes_sel_div].drop_duplicates("descripcion").dropna(subset=[col_met]).sort_values(col_met).copy()
                ng_row = df_ipc_ng[df_ipc_ng["fecha"] == mes_sel_div]
                ng_val = float(ng_row[col_met].iloc[0]) if not ng_row.empty and pd.notna(ng_row[col_met].iloc[0]) else None

                colores_div = [TERRACOTA if (ng_val is not None and v > ng_val) else AZUL for v in df_div_m[col_met]]
                etiquetas_div = df_div_m[col_met].apply(lambda v: f"{fmt_ar(v, 1)}%")

                fig_div = go.Figure(go.Bar(
                    x=df_div_m[col_met],
                    y=df_div_m["descripcion"],
                    orientation="h",
                    name="",
                    marker_color=colores_div,
                    text=etiquetas_div,
                    textposition="outside",
                    customdata=etiquetas_div,
                    hovertemplate="%{customdata}<extra></extra>"
                ))
                if ng_val is not None:
                    fig_div.add_vline(x=ng_val, line_dash="dash", line_color=MARINO, line_width=2)
                    fig_div.add_annotation(
                        x=ng_val, y=1.03, yref="paper", yanchor="bottom",
                        text=f"Nivel General: {fmt_ar(ng_val, 1)}%",
                        showarrow=False,
                        font=dict(color="#FFFFFF", size=12),
                        bgcolor=MARINO, borderpad=5
                    )
                fig_div.update_layout(title=f"{metrica_div} por División — {fmt_mes_es(pd.Timestamp(mes_sel_div))}")
                estilizar_fig(fig_div, titulo_x=metrica_div, horizontal=True, dec_hover=1, sufijo_y="%", altura=520)
                fig_div.update_layout(margin=dict(t=90, b=42, l=50, r=35))
                st.plotly_chart(fig_div, use_container_width=True)

                # --- Ponderadores y Encuesta Base (ENGHo) ---
                st.markdown("---")
                st.subheader("¿Cuánto pesa cada división en el IPC? — Ponderadores y Encuesta Base")

                df_div_m["ponderacion"] = df_div_m["descripcion"].apply(obtener_ponderacion)
                df_div_m["incidencia_aprox"] = (df_div_m["var_mensual"] * df_div_m["ponderacion"]) / 100.0

                col_w1, col_w2 = st.columns([1.35, 1.0])
                with col_w1:
                    df_peso = df_div_m.dropna(subset=["ponderacion"]).sort_values("ponderacion")
                    etq_peso = df_peso["ponderacion"].apply(lambda v: f"{fmt_ar(v, 1)}%")
                    fig_peso = go.Figure(go.Bar(
                        x=df_peso["ponderacion"],
                        y=df_peso["descripcion"],
                        orientation="h",
                        name="",
                        marker_color=MARINO,
                        text=etq_peso,
                        textposition="outside",
                        customdata=etq_peso,
                        hovertemplate="%{customdata}<extra></extra>"
                    ))
                    fig_peso.update_layout(title="Peso de cada División en la Canasta Nacional (%)")
                    estilizar_fig(fig_peso, titulo_x="Ponderación (%)", horizontal=True, dec_hover=1, sufijo_y="%", altura=440)
                    st.plotly_chart(fig_peso, use_container_width=True)

                with col_w2:
                    st.info(
                        "**Encuesta base vigente: ENGHo 2004/05**\n\n"
                        "Las ponderaciones del IPC Nacional (base diciembre 2016 = 100) se construyeron a partir de la "
                        "**Encuesta Nacional de Gastos de los Hogares (ENGHo) 2004/05**, actualizadas por precios relativos a diciembre de 2015 "
                        "(Metodología N° 32 del INDEC).\n\n"
                        "- **Peso regional del Total Nacional:** GBA **44,7%**, Pampeana **34,2%**, NOA **6,9%**, Cuyo **5,2%**, Patagonia **4,6%** y NEA **4,5%**.\n"
                        "- **Por qué importa:** **Alimentos (26,9%)** pesa casi 12 veces más que **Educación (2,3%)**. Por eso una suba alta en una división chica incide mucho menos en el dato mensual que un movimiento moderado en Alimentos o Transporte.\n"
                        "- **Debate ENGHo 2017/18:** La migración a la encuesta más reciente —donde baja el peso de Alimentos y sube el de Servicios, Vivienda y Transporte— sigue pendiente de implementación."
                    )

                tabla_div = df_div_m[["descripcion", "ponderacion", "var_mensual", "incidencia_aprox", "var_interanual"]].sort_values("var_mensual", ascending=False).copy()
                ng_m_val = float(ng_row["var_mensual"].iloc[0]) if not ng_row.empty and pd.notna(ng_row["var_mensual"].iloc[0]) else None
                if ng_m_val is not None:
                    tabla_div["Brecha vs. NG (p.p.)"] = (tabla_div["var_mensual"] - ng_m_val).round(2)
                tabla_div["ponderacion"] = tabla_div["ponderacion"].round(1)
                tabla_div["var_mensual"] = tabla_div["var_mensual"].round(2)
                tabla_div["incidencia_aprox"] = tabla_div["incidencia_aprox"].round(2)
                tabla_div["var_interanual"] = tabla_div["var_interanual"].round(2)
                tabla_div = tabla_div.rename(columns={
                    "descripcion": "División COICOP",
                    "ponderacion": "Ponderación (%)",
                    "var_mensual": "Var. Mensual (%)",
                    "incidencia_aprox": "Incidencia aprox. (p.p.)",
                    "var_interanual": "Var. Interanual (%)"
                })
                st.dataframe(tabla_div, use_container_width=True, hide_index=True)

                # --- Seguimiento Histórico ---
                st.markdown("---")
                st.subheader("Seguimiento Histórico y Brecha de Precios Relativos")

                todas_divs = sorted([str(x) for x in df_div["descripcion"].dropna().unique().tolist() if str(x).strip()])
                defaults_div = [d for d in todas_divs if any(k in d.lower() for k in ["alimentos", "vivienda", "transporte"])][:3]
                sel_divs = st.multiselect("Elegí divisiones para comparar su evolución mensual:", options=todas_divs, default=defaults_div)

                if sel_divs:
                    paleta_div = [AZUL, TERRACOTA, VERDE, OCRE, BORDO, "#457B9D", "#6D597A"]
                    fig_ev = go.Figure()
                    for idx_d, nom_d in enumerate(sel_divs):
                        sub_d = df_div[df_div["descripcion"] == nom_d].sort_values("fecha")
                        fig_ev.add_trace(go.Scatter(
                            x=sub_d["fecha"], y=sub_d["var_mensual"],
                            name=nom_d, mode="lines",
                            line=dict(color=paleta_div[idx_d % len(paleta_div)], width=2.2)
                        ))
                    ipc_ref = df_ipc_ng[(df_ipc_ng["fecha"] >= f_ini) & (df_ipc_ng["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual"])
                    fig_ev.add_trace(go.Scatter(
                        x=ipc_ref["fecha"], y=ipc_ref["var_mensual"],
                        name="Nivel General", mode="lines",
                        line=dict(color=MARINO, width=2.3, dash="dot")
                    ))
                    fig_ev.update_layout(title="Evolución Mensual de las Divisiones Seleccionadas (%)")
                    estilizar_fig(fig_ev, titulo_y="% mensual", dec_hover=2)
                    st.plotly_chart(fig_ev, use_container_width=True)
    except Exception:
        st.error("Ocurrió un inconveniente al cargar el bloque de Divisiones.")

# ==================== SUBSECCIÓN 3: INFLACIÓN MAYORISTA (IPIM) ====================
with tab_may:
    try:
        df_ipim = cargar_ipim_mayorista()
        if df_ipim.empty:
            st.info("Los datos de precios mayoristas (IPIM) no respondieron en esta consulta. Probá pulsar 'Actualizar' arriba a la derecha.")
        else:
            ipim_f = df_ipim[(df_ipim["fecha"] >= f_ini) & (df_ipim["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual"])
            if ipim_f.empty:
                ipim_f = df_ipim.dropna(subset=["var_mensual"]).tail(24)

            ult_ip = ipim_f.iloc[-1]
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Último dato oficial IPIM", fmt_mes_es(ult_ip["fecha"]))
            m2.metric("Mayorista mensual (IPIM)", f"{fmt_ar(ult_ip['var_mensual'], 1)}%")
            m3.metric("Mayorista interanual", f"{fmt_ar(ult_ip['var_interanual'], 1)}%")
            m4.metric("Acumulada del año", f"{fmt_ar(ult_ip.get('var_acumulada'), 1)}%")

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
                fig_ipim.update_layout(title="Precios Mayoristas (IPIM) vs. Minoristas (IPC) — Variación Mensual (%)")
                estilizar_fig(fig_ipim, titulo_y="% mensual", dec_hover=2)
                st.plotly_chart(fig_ipim, use_container_width=True)

            if "nac_m" in ipim_f.columns and "imp_m" in ipim_f.columns and ipim_f["imp_m"].notna().any():
                fig_ni = go.Figure()
                fig_ni.add_trace(go.Bar(x=ipim_f["fecha"], y=ipim_f["nac_m"], name="Productos Nacionales (%)", marker_color=AZUL))
                fig_ni.add_trace(go.Bar(x=ipim_f["fecha"], y=ipim_f["imp_m"], name="Productos Importados (%)", marker_color=TERRACOTA))
                fig_ni.add_hline(y=0, line_color=GRIS, line_width=1)
                fig_ni.update_layout(barmode="group", title="IPIM: Productos Nacionales vs. Importados — Variación Mensual (%)")
                estilizar_fig(fig_ni, titulo_y="% mensual", dec_hover=2)
                st.plotly_chart(fig_ni, use_container_width=True)

            with st.expander("Metodología SIPM: diferencias entre IPIM, IPIB e IPP y ponderaciones (INDEC — Base 1993, ref. dic-2015=100)"):
                st.markdown(
                    "- **IPIM (Índice de Precios Internos al por Mayor):** Mide los precios de productos nacionales e importados vendidos en el mercado interno, **incluyendo impuestos** (IVA, internos y combustibles, netos de subsidios). Excluye exportaciones.\n"
                    "- **IPIB (Índice de Precios Internos Básicos al por Mayor):** Igual cobertura que el IPIM, pero **sin impuestos**, permitiendo aislar cambios tributarios de decisiones del productor.\n"
                    "- **IPP (Índice de Precios Básicos del Productor):** Mide solo producción local (excluye importados, incluye exportaciones) **sin impuestos**.\n"
                    "- **Ponderaciones oficiales del IPIM (Base 1993):** **Productos Nacionales 92,71%** (Manufacturados 71,49%, Primarios 19,36% y Energía eléctrica 1,86%) y **Productos Importados 7,29%**."
                )
    except Exception:
        st.error("Ocurrió un inconveniente al cargar Precios Mayoristas (IPIM).")
