import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go

from utils import (
    AZUL, MARINO, TERRACOTA, OCRE, VERDE, GRIS,
    norm, fmt_ar, fmt_mes_es, fmt_trim_es, obtener_rango_fechas,
    buscar_columna, cargar_datos_gob, obtener_csv_ckan_inteligente
)

st.header("Actividad Económica")
st.caption("Fuente oficial: INDEC — Cuentas Nacionales y Estadísticas de la Producción (Base 2004=100)")

f_ini, f_fin_limite = obtener_rango_fechas()

tab_emae, tab_pbi, tab_ipi = st.tabs([
    "EMAE (Actividad Mensual)",
    "PBI e Inversión (FBKF)",
    "Industria (IPI Manufacturero)"
])

# ==================== SUBSECCIÓN 1: EMAE ====================
with tab_emae:
    try:
        # Series oficiales nivel general: Original, Desestacionalizada y Tendencia-Ciclo
        df_emae = cargar_datos_gob(
            "143.3_NO_PR_2004_A_21,143.3_NO_PR_2004_A_31,143.3_NO_PR_2004_A_28",
            start_date="2016-01-01"
        )
        df_emae.columns = ["fecha", "original", "desest", "tendencia"]
        df_emae["var_m_desest"] = df_emae["desest"].pct_change(fill_method=None) * 100.0
        df_emae["var_ia"] = df_emae["original"].pct_change(12, fill_method=None) * 100.0

        emae_f = df_emae[(df_emae["fecha"] >= f_ini) & (df_emae["fecha"] <= f_fin_limite)].dropna(subset=["desest"])

        if emae_f.empty:
            st.warning("No hay datos de EMAE para el período seleccionado.")
        else:
            ult = emae_f.iloc[-1]
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Último dato oficial", fmt_mes_es(ult["fecha"]))
            c2.metric("Variación mensual desest.", f"{fmt_ar(ult['var_m_desest'], 1)}%")
            c3.metric("Variación interanual", f"{fmt_ar(ult['var_ia'], 1)}%")
            c4.metric("Índice Desestacionalizado", f"{fmt_ar(ult['desest'], 1)}")

            col_e1, col_e2 = st.columns(2)
            with col_e1:
                colores_bar = [AZUL if v >= 0 else TERRACOTA for v in emae_f["var_m_desest"]]
                fig_em = go.Figure()
                fig_em.add_trace(go.Bar(
                    x=emae_f["fecha"], y=emae_f["var_m_desest"],
                    name="Var. mensual desest. (%)", marker_color=colores_bar
                ))
                fig_em.add_hline(y=0, line_color=GRIS, line_width=1)
                fig_em.update_layout(
                    title="EMAE — Variación Mensual Desestacionalizada (%)",
                    xaxis_title="Mes", yaxis_title="% respecto al mes anterior", hovermode="x unified"
                )
                st.plotly_chart(fig_em, use_container_width=True)

            with col_e2:
                fig_en = go.Figure()
                fig_en.add_trace(go.Scatter(x=emae_f["fecha"], y=emae_f["desest"], name="Serie Desestacionalizada", line=dict(color=AZUL, width=2.5)))
                fig_en.add_trace(go.Scatter(x=emae_f["fecha"], y=emae_f["tendencia"], name="Tendencia-Ciclo", line=dict(color=TERRACOTA, width=2.2, dash="dash")))
                fig_en.update_layout(
                    title="EMAE — Nivel de Actividad (Índice Base 2004 = 100)",
                    xaxis_title="Mes", yaxis_title="Índice (2004=100)", hovermode="x unified"
                )
                st.plotly_chart(fig_en, use_container_width=True)

            # Desempeño sectorial del EMAE (16 ramas)
            st.markdown("---")
            st.subheader("Desempeño Sectorial del EMAE (Variación Interanual)")
            df_sec = obtener_csv_ckan_inteligente(
                ["sspm-estimador-mensual-actividad-economica-emae-base-2004"],
                "estimador mensual actividad economica emae sectores",
                palabras_recurso=["mensual", "sectores", "emae"],
                excluir_recurso=["desestacionalizada"],
                min_cols=10
            )
            if not df_sec.empty:
                col_fs = df_sec.columns[0]
                sec_cols = [
                    c for c in df_sec.columns[1:]
                    if not any(k in norm(c) for k in ["nivel_general", "desest", "tendencia", "emae_total", "indice_general"])
                ]
                df_sec_ia = df_sec.set_index(col_fs)[sec_cols].pct_change(12, fill_method=None) * 100.0
                df_sec_f = df_sec_ia[(df_sec_ia.index >= f_ini) & (df_sec_ia.index <= f_fin_limite)].dropna(how="all")

                if not df_sec_f.empty:
                    mes_sel = st.selectbox(
                        "Seleccioná el mes para comparar sectores:",
                        options=df_sec_f.index[::-1],
                        format_func=fmt_mes_es,
                        key="emae_mes_sec"
                    )
                    fila_s = df_sec_f.loc[mes_sel].dropna()
                    df_rank = pd.DataFrame({
                        "Sector": [c.replace("_", " ").capitalize() for c in fila_s.index],
                        "Var_IA": fila_s.values
                    }).sort_values("Var_IA")

                    fig_sec = px.bar(
                        df_rank, x="Var_IA", y="Sector", orientation="h",
                        title=f"Variación Interanual por Rama de Actividad — {fmt_mes_es(mes_sel)} (%)",
                        labels={"Var_IA": "% interanual", "Sector": ""},
                        color=df_rank["Var_IA"] >= 0,
                        color_discrete_map={True: AZUL, False: TERRACOTA},
                        text=df_rank["Var_IA"].apply(lambda v: f"{fmt_ar(v, 1)}%")
                    )
                    fig_sec.update_traces(textposition="outside", showlegend=False)
                    fig_sec.add_vline(x=0, line_color=GRIS, line_width=1)
                    fig_sec.update_layout(height=520)
                    st.plotly_chart(fig_sec, use_container_width=True)

            with st.expander("¿Cómo leer el EMAE? (Original vs. Desestacionalizado vs. Tendencia-Ciclo)"):
                st.markdown(
                    "- **Serie Original:** Refleja el volumen físico tal cual ocurre cada mes (incluye efectos estacionales como cosechas, vacaciones o fiestas). Se usa para comparaciones **interanuales** (mismo mes contra igual mes del año anterior).\n"
                    "- **Serie Desestacionalizada:** Elimina los patrones repetitivos del calendario (metodología X-13ARIMA-SEATS del INDEC) para poder comparar un mes contra el mes inmediato anterior.\n"
                    "- **Tendencia-Ciclo:** Filtra además ruidos o shocks puntuales de un solo mes, mostrando la dirección de fondo de la economía."
                )
    except Exception:
        st.error("No se pudieron cargar las series del EMAE en este momento.")

# ==================== SUBSECCIÓN 2: PBI E INVERSIÓN (FBKF) ====================
with tab_pbi:
    try:
        df_og = obtener_csv_ckan_inteligente(
            [
                "sspm-oferta-demanda-globales-precios-constantes-2004",
                "sspm-oferta-y-demanda-globales-datos-trimestrales",
            ],
            "oferta demanda globales precios constantes 2004",
            palabras_recurso=["constantes", "2004", "trimestral"],
            excluir_recurso=["corrientes", "deflactores", "desest"],
            min_cols=5
        )

        if df_og.empty:
            st.info("Las series de Oferta y Demanda Global no respondieron en esta consulta. Probá actualizar en unos minutos.")
        else:
            col_f = df_og.columns[0]
            c_pbi = buscar_columna(df_og, ["pib|producto_interno"], excluir=["per_capita", "desest", "var"])
            c_fbkf = buscar_columna(df_og, ["formacion_bruta|capital_fijo|inversion"], excluir=["var", "desest", "construccion", "equipo", "maquinaria", "transporte"])
            c_cpriv = buscar_columna(df_og, ["consumo_privado"], excluir=["var", "desest"])
            c_cpub = buscar_columna(df_og, ["consumo_publico"], excluir=["var", "desest"])
            c_expo = buscar_columna(df_og, ["exportaciones"], excluir=["var", "desest", "bienes", "servicios"])
            c_impo = buscar_columna(df_og, ["importaciones"], excluir=["var", "desest", "bienes", "servicios"])

            if not c_pbi:
                st.warning("No se pudo identificar la columna de PBI real dentro del archivo oficial.")
            else:
                df_p = pd.DataFrame({"fecha": df_og[col_f], "pbi": df_og[c_pbi]}).dropna().sort_values("fecha")
                df_p["trimestre"] = df_p["fecha"].apply(fmt_trim_es)
                df_p["pbi_ia"] = df_p["pbi"].pct_change(4, fill_method=None) * 100.0

                if c_fbkf:
                    df_p["fbkf"] = df_og.set_index(col_f)[c_fbkf].reindex(df_p["fecha"]).values
                    df_p["fbkf_ia"] = df_p["fbkf"].pct_change(4, fill_method=None) * 100.0
                    df_p["tasa_inversion"] = (df_p["fbkf"] / df_p["pbi"]) * 100.0

                # Componentes de Demanda Agregada para el último trimestre
                comps_map = {
                    "Consumo Privado": c_cpriv,
                    "Consumo Público": c_cpub,
                    "Inversión (FBKF)": c_fbkf,
                    "Exportaciones": c_expo,
                    "Importaciones": c_impo,
                }
                for nom_c, col_c in comps_map.items():
                    if col_c:
                        s_tmp = df_og.set_index(col_f)[col_c].reindex(df_p["fecha"])
                        df_p[f"ia_{nom_c}"] = s_tmp.pct_change(4, fill_method=None).values * 100.0

                p_f = df_p[(df_p["fecha"] >= f_ini) & (df_p["fecha"] <= f_fin_limite)].dropna(subset=["pbi_ia"])

                if p_f.empty:
                    st.warning("No hay trimestres de PBI publicados para el período seleccionado.")
                else:
                    ult_p = p_f.iloc[-1]
                    k1, k2, k3, k4 = st.columns(4)
                    k1.metric("Último trimestre oficial", ult_p["trimestre"])
                    k2.metric("PBI Real (Var. interanual)", f"{fmt_ar(ult_p['pbi_ia'], 1)}%")
                    if c_fbkf and pd.notna(ult_p.get("fbkf_ia")):
                        k3.metric("Inversión — FBKF (Var. i.a.)", f"{fmt_ar(ult_p['fbkf_ia'], 1)}%")
                        k4.metric("Tasa de Inversión (FBKF / PBI)", f"{fmt_ar(ult_p['tasa_inversion'], 1)}%")

                    col_p1, col_p2 = st.columns(2)
                    with col_p1:
                        fig_pbi = go.Figure()
                        fig_pbi.add_trace(go.Bar(x=p_f["trimestre"], y=p_f["pbi_ia"], name="PBI Real (% i.a.)", marker_color=AZUL))
                        if c_fbkf:
                            fig_pbi.add_trace(go.Bar(x=p_f["trimestre"], y=p_f["fbkf_ia"], name="Inversión — FBKF (% i.a.)", marker_color=TERRACOTA))
                        fig_pbi.add_hline(y=0, line_color=GRIS, line_width=1)
                        fig_pbi.update_layout(
                            barmode="group",
                            title="PBI Real vs. Formación Bruta de Capital Fijo (% interanual)",
                            xaxis_title="Trimestre", yaxis_title="% interanual", hovermode="x unified"
                        )
                        st.plotly_chart(fig_pbi, use_container_width=True)

                    with col_p2:
                        if c_fbkf:
                            fig_inv = px.area(
                                p_f, x="trimestre", y="tasa_inversion",
                                title="Tasa de Inversión Real — FBKF como % del PBI",
                                labels={"trimestre": "Trimestre", "tasa_inversion": "% del PBI"},
                                color_discrete_sequence=[MARINO]
                            )
                            fig_inv.update_layout(hovermode="x unified")
                            st.plotly_chart(fig_inv, use_container_width=True)

                    # Desglose de Demanda Agregada del último trimestre
                    filas_dem = []
                    for nom_c in comps_map.keys():
                        col_ia = f"ia_{nom_c}"
                        if col_ia in p_f.columns and pd.notna(ult_p.get(col_ia)):
                            filas_dem.append({"Componente": nom_c, "Var_IA": float(ult_p[col_ia])})
                    if filas_dem:
                        df_dem = pd.DataFrame(filas_dem).sort_values("Var_IA")
                        fig_dem = px.bar(
                            df_dem, x="Var_IA", y="Componente", orientation="h",
                            title=f"Componentes de la Demanda Agregada — Variación Interanual en {ult_p['trimestre']} (%)",
                            labels={"Var_IA": "% interanual", "Componente": ""},
                            color=df_dem["Var_IA"] >= 0,
                            color_discrete_map={True: VERDE, False: TERRACOTA},
                            text=df_dem["Var_IA"].apply(lambda v: f"{fmt_ar(v, 1)}%")
                        )
                        fig_dem.update_traces(textposition="outside", showlegend=False)
                        fig_dem.add_vline(x=0, line_color=GRIS, line_width=1)
                        st.plotly_chart(fig_dem, use_container_width=True)

                    with st.expander("¿Qué es la Formación Bruta de Capital Fijo (FBKF) y por qué importa?"):
                        st.markdown(
                            "La **Formación Bruta de Capital Fijo (FBKF)** mide la inversión física de la economía en **construcción, maquinaria, equipos de transporte y equipamiento productivo**. "
                            "Es el principal motor del crecimiento a mediano plazo: cuando la tasa de inversión (`FBKF / PBI`) supera el **20% del PBI**, la economía amplía su capacidad instalada; cuando cae por debajo del 15%, apenas alcanza para reponer el desgaste del capital existente."
                        )
    except Exception:
        st.error("No se pudieron cargar los datos de PBI e Inversión.")

# ==================== SUBSECCIÓN 3: IPI MANUFACTURERO ====================
with tab_ipi:
    try:
        df_ipi = obtener_csv_ckan_inteligente(
            [
                "sspm-indice-produccion-industrial-manufacturero",
                "sspm-indice-de-produccion-industrial-manufacturero-ipi-manufacturero",
            ],
            "indice produccion industrial manufacturero ipi",
            palabras_recurso=["mensual", "ipi", "nivel", "divisiones"],
            excluir_recurso=["ponderador"],
            min_cols=4
        )

        if df_ipi.empty:
            st.info("Los datos del IPI Manufacturero no respondieron en esta consulta.")
        else:
            col_fi = df_ipi.columns[0]
            c_orig = buscar_columna(df_ipi, ["nivel_general"], excluir=["desest", "tendencia", "var"])
            c_des = buscar_columna(df_ipi, ["desest"], excluir=["var"])
            c_tend = buscar_columna(df_ipi, ["tendencia"], excluir=["var"])

            if not c_orig:
                c_orig = df_ipi.columns[1]

            df_ig = pd.DataFrame({"fecha": df_ipi[col_fi], "original": df_ipi[c_orig]}).dropna().sort_values("fecha")
            df_ig["var_ia"] = df_ig["original"].pct_change(12, fill_method=None) * 100.0
            if c_des:
                df_ig["desest"] = df_ipi.set_index(col_fi)[c_des].reindex(df_ig["fecha"]).values
                df_ig["var_m_desest"] = df_ig["desest"].pct_change(fill_method=None) * 100.0
            if c_tend:
                df_ig["tendencia"] = df_ipi.set_index(col_fi)[c_tend].reindex(df_ig["fecha"]).values

            ipi_f = df_ig[(df_ig["fecha"] >= f_ini) & (df_ig["fecha"] <= f_fin_limite)]

            if not ipi_f.empty:
                ult_i = ipi_f.iloc[-1]
                i1, i2, i3 = st.columns(3)
                i1.metric("Último dato oficial", fmt_mes_es(ult_i["fecha"]))
                i2.metric("IPI Manufacturero (Var. i.a.)", f"{fmt_ar(ult_i['var_ia'], 1)}%")
                if "var_m_desest" in ipi_f.columns and pd.notna(ult_i.get("var_m_desest")):
                    i3.metric("Variación mensual desest.", f"{fmt_ar(ult_i['var_m_desest'], 1)}%")
                else:
                    i3.metric("Índice Nivel General", f"{fmt_ar(ult_i['original'], 1)}")

                col_i1, col_i2 = st.columns(2)
                with col_i1:
                    if "var_m_desest" in ipi_f.columns:
                        cols_ib = [AZUL if v >= 0 else TERRACOTA for v in ipi_f["var_m_desest"].fillna(0)]
                        fig_im = go.Figure()
                        fig_im.add_trace(go.Bar(x=ipi_f["fecha"], y=ipi_f["var_m_desest"], name="Var. mensual desest. (%)", marker_color=cols_ib))
                        fig_im.add_hline(y=0, line_color=GRIS, line_width=1)
                        fig_im.update_layout(title="IPI Manufacturero — Variación Mensual Desestacionalizada (%)", xaxis_title="Mes", yaxis_title="% mensual", hovermode="x unified")
                        st.plotly_chart(fig_im, use_container_width=True)
                    else:
                        fig_im = px.bar(ipi_f, x="fecha", y="var_ia", title="IPI Manufacturero — Variación Interanual (%)", color_discrete_sequence=[AZUL])
                        st.plotly_chart(fig_im, use_container_width=True)

                with col_i2:
                    fig_il = go.Figure()
                    if "desest" in ipi_f.columns:
                        fig_il.add_trace(go.Scatter(x=ipi_f["fecha"], y=ipi_f["desest"], name="Desestacionalizado", line=dict(color=AZUL, width=2.5)))
                    else:
                        fig_il.add_trace(go.Scatter(x=ipi_f["fecha"], y=ipi_f["original"], name="Serie Original", line=dict(color=AZUL, width=2.5)))
                    if "tendencia" in ipi_f.columns:
                        fig_il.add_trace(go.Scatter(x=ipi_f["fecha"], y=ipi_f["tendencia"], name="Tendencia-Ciclo", line=dict(color=TERRACOTA, width=2.2, dash="dash")))
                    fig_il.update_layout(title="IPI Manufacturero — Nivel de Producción (Base 2004 = 100)", xaxis_title="Mes", yaxis_title="Índice", hovermode="x unified")
                    st.plotly_chart(fig_il, use_container_width=True)

                # Ranking por divisiones industriales si están presentes en el archivo
                div_cols = [
                    c for c in df_ipi.columns[1:]
                    if c not in {c_orig, c_des, c_tend} and not any(k in norm(c) for k in ["nivel_general", "desest", "tendencia", "var_"])
                ]
                if len(div_cols) >= 4:
                    st.markdown("---")
                    st.subheader("Desempeño por Divisiones Industriales (Variación Interanual)")
                    df_div_ia = df_ipi.set_index(col_fi)[div_cols].pct_change(12, fill_method=None) * 100.0
                    df_div_f = df_div_ia[(df_div_ia.index >= f_ini) & (df_div_ia.index <= f_fin_limite)].dropna(how="all")
                    if not df_div_f.empty:
                        mes_i = st.selectbox("Seleccioná el mes para comparar ramas industriales:", options=df_div_f.index[::-1], format_func=fmt_mes_es, key="ipi_mes_div")
                        fs = df_div_f.loc[mes_i].dropna()
                        df_ri = pd.DataFrame({
                            "División Industrial": [c.replace("_", " ").capitalize() for c in fs.index],
                            "Var_IA": fs.values
                        }).sort_values("Var_IA")
                        fig_di = px.bar(
                            df_ri, x="Var_IA", y="División Industrial", orientation="h",
                            title=f"Industria por División — {fmt_mes_es(mes_i)} (% interanual)",
                            labels={"Var_IA": "% interanual", "División Industrial": ""},
                            color=df_ri["Var_IA"] >= 0,
                            color_discrete_map={True: AZUL, False: TERRACOTA},
                            text=df_ri["Var_IA"].apply(lambda v: f"{fmt_ar(v, 1)}%")
                        )
                        fig_di.update_traces(textposition="outside", showlegend=False)
                        fig_di.add_vline(x=0, line_color=GRIS, line_width=1)
                        fig_di.update_layout(height=520)
                        st.plotly_chart(fig_di, use_container_width=True)

                with st.expander("¿Qué mide el IPI Manufacturero?"):
                    st.markdown(
                        "El **Índice de Producción Industrial Manufacturero (IPI)** mide la evolución mensual en cantidades físicas de la industria argentina (toneladas, litros, unidades, metros y horas trabajadas), ponderando cada rama por su aporte al Valor Agregado Bruto del año base 2004."
                    )
    except Exception:
        st.error("No se pudieron cargar los datos del IPI Manufacturero.")
