import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from utils import (
    AZUL, MARINO, TERRACOTA, OCRE, VERDE,
    fmt_ar, fmt_mes_es, obtener_rango_fechas,
    cargar_ipc_general, cargar_ipim_mayorista
)

st.header("Inflación y Precios")
st.caption("Fuente oficial: INDEC — Índice de Precios al Consumidor (IPC Nacional) y Sistema de Precios Mayoristas (IPIM)")

f_ini, f_fin_limite = obtener_rango_fechas()
df_ipc_ng, df_ipc_raw = cargar_ipc_general()

tab_gen, tab_div, tab_may = st.tabs([
    "IPC General y Categorías",
    "Divisiones de la Canasta",
    "Precios Mayoristas (IPIM)"
])

# ==================== SUBSECCIÓN 1: IPC GENERAL Y CATEGORÍAS ====================
with tab_gen:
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
                fig_ipc_m.update_layout(
                    title="IPC Nivel General — Variación Mensual y Media Móvil 3M (%)",
                    xaxis_title="Mes", yaxis_title="% mensual", hovermode="x unified"
                )
                st.plotly_chart(fig_ipc_m, use_container_width=True)

            with col_i2:
                fig_ipc_ia = px.line(
                    ipc_f.dropna(subset=["var_interanual"]),
                    x="fecha", y="var_interanual",
                    title="IPC Nivel General — Variación Interanual (%)",
                    labels={"fecha": "Mes", "var_interanual": "% interanual"},
                    color_discrete_sequence=[TERRACOTA]
                )
                fig_ipc_ia.update_layout(hovermode="x unified")
                st.plotly_chart(fig_ipc_ia, use_container_width=True)

            with st.expander("¿Cómo se calcula la Media Móvil de 3 meses?"):
                st.markdown(
                    "Para cada mes, la **Media Móvil 3M** promedia la inflación mensual de ese mes y los dos meses anteriores: "
                    "$\\text{MM3}_t = (\\pi_t + \\pi_{t-1} + \\pi_{t-2}) / 3$. "
                    "Sirve para ver la tendencia de fondo eliminando saltos aislados de un solo mes."
                )

            if not df_ipc_raw.empty:
                st.markdown("---")
                st.subheader("Evolución por Categorías: Núcleo, Estacional y Regulados")
                cat_map = {
                    "IPC Núcleo": ["nucleo"],
                    "Estacional": ["estacional"],
                    "Regulados": ["regulados"],
                }
                df_cats = []
                for etiqueta, claves in cat_map.items():
                    sub = df_ipc_raw[df_ipc_raw["desc_norm"].apply(lambda x: any(k in x for k in claves))].copy()
                    if not sub.empty:
                        sub = sub[(sub["fecha"] >= f_ini) & (sub["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual"])
                        sub["Categoria"] = etiqueta
                        df_cats.append(sub[["fecha", "Categoria", "var_mensual"]])

                if df_cats:
                    df_cat_all = pd.concat(df_cats, ignore_index=True)
                    fig_cat = px.line(
                        df_cat_all, x="fecha", y="var_mensual", color="Categoria",
                        title="Inflación Mensual por Categoría (%)",
                        labels={"fecha": "Mes", "var_mensual": "% mensual", "Categoria": "Categoría"},
                        color_discrete_map={"IPC Núcleo": MARINO, "Estacional": VERDE, "Regulados": TERRACOTA}
                    )
                    fig_cat.update_layout(hovermode="x unified")
                    st.plotly_chart(fig_cat, use_container_width=True)

                with st.expander("¿Qué mide cada categoría del IPC?"):
                    st.markdown(
                        "- **IPC Núcleo (~68% de la canasta):** Bienes y servicios sin fuerte estacionalidad ni regulación estatal. Marca la inercia inflacionaria de fondo.\n"
                        "- **Regulados (~21%):** Tarifas de luz, gas, agua, transporte público, prepagas, educación formal y combustibles.\n"
                        "- **Estacionales (~11%):** Frutas, verduras, indumentaria y turismo, con fuertes subas y bajas según la época del año."
                    )

# ==================== SUBSECCIÓN 2: DIVISIONES COICOP ====================
with tab_div:
    if df_ipc_raw.empty:
        st.info("El desglose por divisiones no estuvo disponible en esta consulta.")
    else:
        excluir_div = {"nivel general", "estacional", "estacionales", "nucleo", "ipc nucleo", "regulados", "bienes", "servicios"}
        df_div = df_ipc_raw[
            (~df_ipc_raw["desc_norm"].isin(excluir_div)) &
            (df_ipc_raw["fecha"] >= f_ini) & (df_ipc_raw["fecha"] <= f_fin_limite)
        ].dropna(subset=["var_mensual"])

        if df_div.empty:
            st.warning("No hay datos por divisiones para el período seleccionado.")
        else:
            meses_div = sorted(df_div["fecha"].unique())
            mes_sel_div = st.selectbox(
                "Seleccioná el mes para analizar el ranking por división:",
                options=meses_div[::-1],
                format_func=fmt_mes_es
            )
            df_div_m = df_div[df_div["fecha"] == mes_sel_div].drop_duplicates("descripcion").sort_values("var_mensual")
            ng_mes = df_ipc_ng[df_ipc_ng["fecha"] == mes_sel_div]["var_mensual"]
            ng_val = float(ng_mes.iloc[0]) if not ng_mes.empty else None

            fig_div = px.bar(
                df_div_m, x="var_mensual", y="descripcion", orientation="h",
                title=f"Variación Mensual por División — {fmt_mes_es(pd.Timestamp(mes_sel_div))} (%)",
                labels={"var_mensual": "% mensual", "descripcion": ""},
                color_discrete_sequence=[AZUL],
                text=df_div_m["var_mensual"].apply(lambda v: f"{fmt_ar(v)}%")
            )
            if ng_val is not None:
                fig_div.add_vline(
                    x=ng_val, line_dash="dash", line_color=TERRACOTA,
                    annotation_text=f"Nivel General: {fmt_ar(ng_val)}%", annotation_position="top right"
                )
            fig_div.update_traces(textposition="outside")
            fig_div.update_layout(height=500)
            st.plotly_chart(fig_div, use_container_width=True)

# ==================== SUBSECCIÓN 3: INFLACIÓN MAYORISTA (IPIM) ====================
with tab_may:
    df_ipim = cargar_ipim_mayorista()
    if df_ipim.empty:
        st.info("Los datos de precios mayoristas (IPIM) no respondieron en esta consulta. Probá actualizar en unos minutos.")
    else:
        ipim_f = df_ipim[(df_ipim["fecha"] >= f_ini) & (df_ipim["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual"])
        if ipim_f.empty:
            st.warning("No hay datos de IPIM para el período seleccionado.")
        else:
            ult_ip = ipim_f.iloc[-1]
            m1, m2, m3 = st.columns(3)
            m1.metric("Último dato IPIM", fmt_mes_es(ult_ip["fecha"]))
            m2.metric("Mayorista mensual (IPIM)", f"{fmt_ar(ult_ip['var_mensual'])}%")
            m3.metric("Mayorista interanual", f"{fmt_ar(ult_ip['var_interanual'])}%")

            ipc_f = df_ipc_ng[(df_ipc_ng["fecha"] >= f_ini) & (df_ipc_ng["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual"])
            comp_p = pd.merge(
                ipc_f[["fecha", "var_mensual"]].rename(columns={"var_mensual": "Minorista (IPC)"}),
                ipim_f[["fecha", "var_mensual"]].rename(columns={"var_mensual": "Mayorista (IPIM)"}),
                on="fecha", how="inner"
            )
            if not comp_p.empty:
                fig_ipim = px.line(
                    comp_p, x="fecha", y=["Minorista (IPC)", "Mayorista (IPIM)"],
                    title="Precios Mayoristas (IPIM) vs. Minoristas (IPC) — Variación Mensual (%)",
                    labels={"fecha": "Mes", "value": "% mensual", "variable": "Índice"},
                    color_discrete_map={"Minorista (IPC)": AZUL, "Mayorista (IPIM)": OCRE}
                )
                fig_ipim.update_layout(hovermode="x unified")
                st.plotly_chart(fig_ipim, use_container_width=True)

            with st.expander("¿Por qué seguir los Precios Mayoristas (IPIM) junto al IPC?"):
                st.markdown(
                    "El **IPIM** mide los precios a la salida de fábrica e importados (sin incluir servicios personales). "
                    "Al ser mucho más sensible al tipo de cambio y a los costos industriales, suele funcionar como un **indicador adelantado** de futuras presiones —o alivios— sobre el precio de los bienes en góndola."
                )
