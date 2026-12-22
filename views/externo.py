import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go

from utils import (
    AZUL, MARINO, TERRACOTA, OCRE, VERDE, GRIS, BORDO, HOY_STR,
    fmt_ar, fmt_mes_es, obtener_rango_fechas, buscar_columna,
    cargar_catalogo_bcra, buscar_id_bcra, cargar_bcra_serie,
    cargar_tc_mayorista, cargar_ipc_general, obtener_csv_ckan_inteligente
)

st.header("Sector Externo y Tipo de Cambio")
st.caption("Fuentes oficiales: Banco Central (BCRA) e INDEC (Intercambio Comercial Argentino)")

f_ini, f_fin_limite = obtener_rango_fechas()

tab_tc, tab_ica = st.tabs([
    "Tipo de Cambio y Bandas",
    "Comercio Exterior (ICA)"
])

# ==================== SUBSECCIÓN 1: TIPO DE CAMBIO Y BANDAS ====================
with tab_tc:
    try:
        st.subheader("1. Tipo de Cambio Mayorista y Bandas de Flotación")
        cat_bcra = cargar_catalogo_bcra()
        df_tc_global, ult_tc_global = cargar_tc_mayorista()
        df_ipc_ng, _ = cargar_ipc_general()

        df_tc = df_tc_global[(df_tc_global["fecha"] >= f_ini) & (df_tc_global["fecha"] <= f_fin_limite)]

        id_techo, _ = buscar_id_bcra(cat_bcra, ["banda|limite", "superior|techo"], solo_diaria=True)
        id_piso, _ = buscar_id_bcra(cat_bcra, ["banda|limite", "inferior|piso"], solo_diaria=True)

        fig_tc = go.Figure()
        fig_tc.add_trace(go.Scatter(
            x=df_tc["fecha"], y=df_tc["valor"],
            name="Tipo de Cambio Mayorista", line=dict(color=AZUL, width=2.5)
        ))

        c1, c2, c3 = st.columns(3)
        tc_cierre = float(df_tc.iloc[-1]["valor"]) if not df_tc.empty else ult_tc_global
        c1.metric("Tipo de Cambio Mayorista", f"${fmt_ar(tc_cierre, 2)}")

        if id_techo and id_piso:
            df_techo = cargar_bcra_serie(id_techo, desde="2025-04-01")
            df_piso = cargar_bcra_serie(id_piso, desde="2025-04-01")
            df_techo_f = df_techo[(df_techo["fecha"] >= f_ini) & (df_techo["fecha"] <= f_fin_limite)]
            df_piso_f = df_piso[(df_piso["fecha"] >= f_ini) & (df_piso["fecha"] <= f_fin_limite)]
        else:
            f_regimen = pd.Timestamp("2025-04-14")
            fechas_b = pd.date_range(start=f_regimen, end=pd.Timestamp(HOY_STR), freq="B")
            meses_t = (fechas_b - f_regimen).days / 30.4375
            df_techo_f = pd.DataFrame({"fecha": fechas_b, "valor": 1400.0 * (1.01 ** meses_t)})
            df_piso_f = pd.DataFrame({"fecha": fechas_b, "valor": 1000.0 * (0.99 ** meses_t)})
            df_techo_f = df_techo_f[(df_techo_f["fecha"] >= f_ini) & (df_techo_f["fecha"] <= f_fin_limite)]
            df_piso_f = df_piso_f[(df_piso_f["fecha"] >= f_ini) & (df_piso_f["fecha"] <= f_fin_limite)]

        if not df_techo_f.empty and not df_piso_f.empty:
            fig_tc.add_trace(go.Scatter(x=df_techo_f["fecha"], y=df_techo_f["valor"], name="Techo de Banda", line=dict(color=TERRACOTA, dash="dash", width=2)))
            fig_tc.add_trace(go.Scatter(
                x=df_piso_f["fecha"], y=df_piso_f["valor"], name="Piso de Banda",
                line=dict(color=GRIS, dash="dash", width=2),
                fill="tonexty", fillcolor="rgba(43,91,108,0.08)"
            ))
            techo_u = float(df_techo_f.iloc[-1]["valor"])
            piso_u = float(df_piso_f.iloc[-1]["valor"])
            c2.metric("Margen hasta el Techo", f"+{fmt_ar((techo_u / tc_cierre - 1) * 100, 1)}%", delta=f"Techo ${fmt_ar(techo_u, 0)}")
            c3.metric("Distancia sobre el Piso", f"+{fmt_ar((tc_cierre / piso_u - 1) * 100, 1)}%", delta=f"Piso ${fmt_ar(piso_u, 0)}")

        fig_tc.update_layout(
            title="Tipo de Cambio Mayorista y Bandas de Flotación (Pesos por Dólar)",
            xaxis_title="Fecha", yaxis_title="Pesos por USD", hovermode="x unified"
        )
        st.plotly_chart(fig_tc, use_container_width=True)

        # --- Bloque 2: Variación del Tipo de Cambio vs Inflación ---
        st.markdown("---")
        st.subheader("2. Tipo de Cambio vs. Inflación — ¿Se apreció o se depreció el peso?")

        if not df_tc_global.empty and not df_ipc_ng.empty:
            tc_m = df_tc_global.set_index("fecha")["valor"].resample("MS").mean()
            df_comp = pd.DataFrame({"tc": tc_m})
            df_comp["var_tc_m"] = df_comp["tc"].pct_change(fill_method=None) * 100.0
            df_comp = df_comp.join(df_ipc_ng.set_index("fecha")[["indice", "var_mensual"]], how="inner").dropna()

            comp_f = df_comp[(df_comp.index >= f_ini) & (df_comp.index <= f_fin_limite)].copy()

            if len(comp_f) >= 2:
                var_tc_acum = (comp_f["tc"].iloc[-1] / comp_f["tc"].iloc[0] - 1) * 100.0
                var_ipc_acum = (comp_f["indice"].iloc[-1] / comp_f["indice"].iloc[0] - 1) * 100.0
                var_tcr_acum = (((1 + var_tc_acum / 100.0) / (1 + var_ipc_acum / 100.0)) - 1) * 100.0
                estado = "Apreciación real del peso" if var_tcr_acum < 0 else "Depreciación real del peso"
                comp_f["tcr_base100"] = ((comp_f["tc"] / comp_f["indice"]) / (comp_f["tc"].iloc[0] / comp_f["indice"].iloc[0])) * 100.0

                r1, r2, r3 = st.columns(3)
                r1.metric(f"Variación del Dólar ({fmt_mes_es(comp_f.index[0])} – {fmt_mes_es(comp_f.index[-1])})", f"{fmt_ar(var_tc_acum, 1)}%")
                r2.metric("Inflación acumulada (mismo período)", f"{fmt_ar(var_ipc_acum, 1)}%")
                r3.metric(estado, f"{fmt_ar(abs(var_tcr_acum), 1)}%", delta=f"Tipo de cambio real {fmt_ar(var_tcr_acum, 1)}%")

                col_tc1, col_tc2 = st.columns(2)
                with col_tc1:
                    fig_vs = go.Figure()
                    fig_vs.add_trace(go.Bar(x=comp_f.index, y=comp_f["var_tc_m"], name="Variación mensual Dólar (%)", marker_color=AZUL))
                    fig_vs.add_trace(go.Bar(x=comp_f.index, y=comp_f["var_mensual"], name="Inflación mensual IPC (%)", marker_color=TERRACOTA))
                    fig_vs.update_layout(barmode="group", title="Variación Mensual: Dólar vs. Inflación (%)", xaxis_title="Mes", yaxis_title="% mensual", hovermode="x unified")
                    st.plotly_chart(fig_vs, use_container_width=True)

                with col_tc2:
                    fig_tcr = px.line(
                        comp_f.reset_index(), x="fecha", y="tcr_base100",
                        title="Tipo de Cambio Real Local (Base 100 al inicio del rango)",
                        labels={"fecha": "Mes", "tcr_base100": "Índice Real (Base 100)"},
                        color_discrete_sequence=[MARINO]
                    )
                    fig_tcr.add_hline(y=100, line_dash="dot", line_color=GRIS)
                    fig_tcr.update_layout(hovermode="x unified")
                    st.plotly_chart(fig_tcr, use_container_width=True)
    except Exception:
        st.error("No se pudieron cargar los datos de tipo de cambio.")

# ==================== SUBSECCIÓN 2: COMERCIO EXTERIOR (ICA) ====================
with tab_ica:
    try:
        st.subheader("1. Balanza Comercial — Exportaciones (FOB), Importaciones (CIF) y Saldo")
        df_ica = obtener_csv_ckan_inteligente(
            [
                "sspm-intercambio-comercial-argentino-ica",
                "sspm-comercio-exterior-intercambio-comercial-argentino",
            ],
            "intercambio comercial argentino exportaciones importaciones",
            palabras_recurso=["mensual", "valor", "millones", "ica"],
            excluir_recurso=["anual", "trimestral", "precio", "cantidad"],
            min_cols=3
        )

        if df_ica.empty:
            st.info("Los datos de Comercio Exterior (ICA) no respondieron en esta consulta.")
        else:
            col_f = df_ica.columns[0]
            c_expo = buscar_columna(df_ica, ["exportacion.*total|total.*exportacion|exportaciones_fob"], excluir=["var", "pp", "moa", "moi", "combust", "precio"])
            if not c_expo:
                c_expo = buscar_columna(df_ica, ["exportacion"], excluir=["var", "pp", "moa", "moi", "combust", "primar", "agro", "indus", "precio", "cantidad"])

            c_impo = buscar_columna(df_ica, ["importacion.*total|total.*importacion|importaciones_cif"], excluir=["var", "capital", "intermed", "consumo", "combust", "vehic", "precio"])
            if not c_impo:
                c_impo = buscar_columna(df_ica, ["importacion"], excluir=["var", "capital", "intermed", "consumo", "combust", "vehic", "piezas", "precio", "cantidad"])

            if not c_expo or not c_impo:
                st.warning("No se pudieron identificar automáticamente las columnas totales de exportaciones e importaciones.")
            else:
                df_bal = pd.DataFrame({
                    "fecha": df_ica[col_f],
                    "expo": df_ica[c_expo],
                    "impo": df_ica[c_impo],
                }).dropna().sort_values("fecha")
                df_bal["saldo"] = df_bal["expo"] - df_bal["impo"]
                df_bal["saldo_12m"] = df_bal["saldo"].rolling(12).sum()

                bal_f = df_bal[(df_bal["fecha"] >= f_ini) & (df_bal["fecha"] <= f_fin_limite)]

                if not bal_f.empty:
                    ult_b = bal_f.iloc[-1]
                    k1, k2, k3, k4 = st.columns(4)
                    k1.metric("Último dato oficial", fmt_mes_es(ult_b["fecha"]))
                    k2.metric("Exportaciones (FOB)", f"USD {fmt_ar(ult_b['expo'], 0)} mill.")
                    k3.metric("Importaciones (CIF)", f"USD {fmt_ar(ult_b['impo'], 0)} mill.")
                    k4.metric(
                        "Saldo Comercial del Mes",
                        f"USD {fmt_ar(ult_b['saldo'], 0)} mill.",
                        delta=f"Acum. 12M: USD {fmt_ar(ult_b['saldo_12m'], 0)} M" if pd.notna(ult_b["saldo_12m"]) else None
                    )

                    fig_ica = go.Figure()
                    fig_ica.add_trace(go.Bar(
                        x=bal_f["fecha"], y=bal_f["saldo"], name="Saldo Comercial (Mill. USD)",
                        marker_color=[VERDE if v >= 0 else TERRACOTA for v in bal_f["saldo"]], opacity=0.55
                    ))
                    fig_ica.add_trace(go.Scatter(x=bal_f["fecha"], y=bal_f["expo"], name="Exportaciones FOB", line=dict(color=AZUL, width=2.5)))
                    fig_ica.add_trace(go.Scatter(x=bal_f["fecha"], y=bal_f["impo"], name="Importaciones CIF", line=dict(color=BORDO, width=2.2, dash="dot")))
                    fig_ica.add_hline(y=0, line_color=GRIS, line_width=1)
                    fig_ica.update_layout(
                        title="Intercambio Comercial Argentino — Exportaciones, Importaciones y Saldo (Millones de USD)",
                        xaxis_title="Mes", yaxis_title="Millones de USD", hovermode="x unified"
                    )
                    st.plotly_chart(fig_ica, use_container_width=True)

                # --- Bloque 2: Grandes Rubros de Exportación (PP, MOA, MOI, CyE) ---
                c_pp = buscar_columna(df_ica, ["primarios|pp"], excluir=["var", "import", "precio"])
                c_moa = buscar_columna(df_ica, ["agropecuario|moa"], excluir=["var", "import", "precio"])
                c_moi = buscar_columna(df_ica, ["industrial|moi"], excluir=["var", "import", "precio"])
                c_cye = buscar_columna(df_ica, ["combustibles|energia|cye"], excluir=["var", "import", "lubricant", "precio"])

                rubros_ok = {
                    "Productos Primarios (PP)": c_pp,
                    "Manuf. Agropecuarias (MOA)": c_moa,
                    "Manuf. Industriales (MOI)": c_moi,
                    "Combustibles y Energía (CyE)": c_cye,
                }
                rubros_ok = {k: v for k, v in rubros_ok.items() if v is not None}

                if len(rubros_ok) >= 3:
                    st.markdown("---")
                    st.subheader("2. Exportaciones por Grandes Rubros")
                    df_rub = df_ica[[col_f] + list(rubros_ok.values())].dropna().sort_values(col_f)
                    df_rub.columns = ["fecha"] + list(rubros_ok.keys())
                    rub_f = df_rub[(df_rub["fecha"] >= f_ini) & (df_rub["fecha"] <= f_fin_limite)]

                    if not rub_f.empty:
                        col_r1, col_r2 = st.columns([1.65, 1.0])
                        with col_r1:
                            fig_rub = px.bar(
                                rub_f, x="fecha", y=list(rubros_ok.keys()),
                                title="Evolución Mensual de Exportaciones por Gran Rubro (Millones de USD)",
                                labels={"fecha": "Mes", "value": "Millones de USD", "variable": "Rubro"},
                                color_discrete_sequence=[VERDE, AZUL, MARINO, OCRE]
                            )
                            fig_rub.update_layout(hovermode="x unified")
                            st.plotly_chart(fig_rub, use_container_width=True)

                        with col_r2:
                            totales_rub = rub_f[list(rubros_ok.keys())].sum()
                            fig_pie = go.Figure(data=[go.Pie(
                                labels=totales_rub.index.tolist(),
                                values=totales_rub.values.tolist(),
                                hole=0.5,
                                marker_colors=[VERDE, AZUL, MARINO, OCRE]
                            )])
                            fig_pie.update_layout(title="Participación Acumulada en el Período")
                            st.plotly_chart(fig_pie, use_container_width=True)

                with st.expander("¿Qué significan FOB, CIF y los 4 Grandes Rubros de Exportación?"):
                    st.markdown(
                        "- **Exportaciones FOB (*Free on Board*):** Valor de la mercadería puesta en puerto/aduana de salida en Argentina, sin flete ni seguro internacional.\n"
                        "- **Importaciones CIF (*Cost, Insurance and Freight*):** Valor de la mercadería ingresada al país incluyendo el costo del flete y el seguro hasta puerto argentino.\n"
                        "- **Grandes Rubros:** **PP** (granos, semillas, frutas, pesca sin procesar), **MOA** (harina y aceite de soja, carnes, lácteos, vino), **MOI** (autos, autopartes, químicos, acero) y **CyE** (petróleo crudo, gas natural, energía eléctrica — hoy el rubro de mayor crecimiento estructural por Vaca Muerta)."
                    )
    except Exception:
        st.error("No se pudieron cargar los datos de Comercio Exterior.")
