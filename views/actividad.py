import io
import re
import requests
import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go

from utils import (
    HEADERS, HOY, URL_SEARCH_DG, AZUL, MARINO, TERRACOTA, OCRE, VERDE, GRIS, BORDO,
    norm, fmt_ar, fmt_mes_es, fmt_trim_es, a_num_smart, obtener_rango_fechas,
    buscar_columna, estilizar_fig, cargar_datos_gob, obtener_csv_ckan_inteligente,
    _scrapear_links_excel, _parsear_fecha_fila_indec,
    cargar_emae_oficial, cargar_emae_sectores_oficial, cargar_ipc_general
)

st.header("Actividad Económica, Sectores y Mercado Laboral")
st.caption("Fuente oficial: INDEC — Cuentas Nacionales, Estadísticas de Producción y Encuesta Permanente de Hogares (EPH)")

f_ini, f_fin_limite = obtener_rango_fechas()

# ------------------------------------------------------------------
# EXTRACTORES ESPECÍFICOS DE ACTIVIDAD (CON CACHÉ)
# ------------------------------------------------------------------
@st.cache_data(ttl=3600)
def cargar_isac_construccion():
    """Descarga el ISAC (Construcción) directo del Excel del INDEC o respaldo en datos.gob.ar."""
    candidatos = []
    urls = [
        f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_isac_{HOY.year}.xls",
        f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_isac_{HOY.year - 1}.xls",
    ]
    for u, _ in _scrapear_links_excel("https://www.indec.gob.ar/indec/web/Nivel4-Tema-3-3-42", ["isac", "sh_isac"]):
        if ".xls" in u.lower() and u not in urls:
            urls.insert(0, u)

    for url in dict.fromkeys(urls):
        try:
            r = requests.get(url, headers=HEADERS, verify=False, timeout=35)
            if r.status_code != 200:
                continue
            xls = pd.ExcelFile(io.BytesIO(r.content))
            raw = pd.read_excel(xls, sheet_name=xls.sheet_names[0], header=None)
            col_o, col_d, col_t = None, None, None
            for i in range(min(15, len(raw))):
                for j in range(raw.shape[1]):
                    vn = norm(raw.iloc[i, j])
                    if "original" in vn and "var" not in vn and col_o is None:
                        col_o = j
                    elif "desestacionalizada" in vn and "var" not in vn and col_d is None:
                        col_d = j
                    elif "tendencia" in vn and "var" not in vn and col_t is None:
                        col_t = j
            if col_o is None and raw.shape[1] >= 7:
                col_o, col_d, col_t = 2, 4, 6

            if col_o is not None and col_d is not None:
                filas, anio_act = [], None
                for i in range(len(raw)):
                    dt, anio_act = _parsear_fecha_fila_indec(raw.iloc[i, 0], raw.iloc[i, 1] if raw.shape[1] > 1 else None, anio_act)
                    if dt is None:
                        continue
                    vo = a_num_smart(pd.Series([raw.iloc[i, col_o]])).iloc[0]
                    vd = a_num_smart(pd.Series([raw.iloc[i, col_d]])).iloc[0]
                    vt = a_num_smart(pd.Series([raw.iloc[i, col_t]])).iloc[0] if col_t is not None else np.nan
                    if pd.notna(vo) and pd.notna(vd) and vo > 15:
                        filas.append({"fecha": dt, "original": vo, "desest": vd, "tendencia": vt})
                if len(filas) >= 18:
                    candidatos.append(pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True))
                    break
        except Exception:
            continue

    try:
        df_ck = obtener_csv_ckan_inteligente(
            ["sspm-indicador-sintetico-actividad-construccion-isac"],
            "indicador sintetico actividad construccion isac",
            palabras_recurso=["isac", "mensual"],
            min_cols=3
        )
        if not df_ck.empty:
            col_f = df_ck.columns[0]
            co = buscar_columna(df_ck, ["original|nivel_general"], excluir=["desest", "tendencia", "var"]) or df_ck.columns[1]
            cd = buscar_columna(df_ck, ["desest"], excluir=["var"])
            ct = buscar_columna(df_ck, ["tendencia"], excluir=["var"])
            d2 = pd.DataFrame({"fecha": df_ck[col_f], "original": df_ck[co]})
            d2["desest"] = df_ck[cd] if cd else df_ck[co]
            d2["tendencia"] = df_ck[ct] if ct else np.nan
            candidatos.append(d2.dropna(subset=["original"]).sort_values("fecha").reset_index(drop=True))
    except Exception:
        pass

    if not candidatos:
        return pd.DataFrame()
    mejor = max(candidatos, key=lambda d: d["fecha"].max())
    mejor["var_m_desest"] = mejor["desest"].pct_change(fill_method=None) * 100.0
    mejor["var_ia"] = mejor["original"].pct_change(12, fill_method=None) * 100.0
    return mejor

@st.cache_data(ttl=7200)
def cargar_eph_tasas():
    """Obtiene Tasa de Actividad, Empleo y Desocupación (Total 31 aglomerados urbanos — EPH INDEC)."""
    try:
        df_ck = obtener_csv_ckan_inteligente(
            [
                "sspm-mercado-trabajo-tasas-indicadores-socioeconomicos-eph",
                "sspm-principales-tasas-del-mercado-de-trabajo",
            ],
            "tasas principales mercado trabajo eph desocupacion empleo actividad",
            palabras_recurso=["tasas", "eph", "trimestral"],
            excluir_recurso=["anual", "provincia", "region"],
            min_cols=4
        )
        if not df_ck.empty:
            col_f = df_ck.columns[0]
            c_act = buscar_columna(df_ck, ["actividad"], excluir=["var", "sub", "gba", "interior", "varon", "mujer"])
            c_emp = buscar_columna(df_ck, ["empleo"], excluir=["var", "sub", "gba", "interior", "varon", "mujer"])
            c_des = buscar_columna(df_ck, ["desocupacion|desempleo"], excluir=["var", "sub", "gba", "interior", "varon", "mujer"])
            c_sub = buscar_columna(df_ck, ["subocupacion"], excluir=["demandante", "no_demandante", "var", "gba"])
            cols_ok = {"Tasa de Actividad": c_act, "Tasa de Empleo": c_emp, "Tasa de Desocupación": c_des, "Tasa de Subocupación": c_sub}
            cols_ok = {k: v for k, v in cols_ok.items() if v is not None}
            if len(cols_ok) >= 3:
                out = df_ck[[col_f] + list(cols_ok.values())].copy()
                out.columns = ["fecha"] + list(cols_ok.keys())
                # Normalizar a % si viene en proporción decimal (0.07 -> 7.0)
                for c in list(cols_ok.keys()):
                    if out[c].dropna().median() < 1.0:
                        out[c] = out[c] * 100.0
                return out.dropna(subset=["fecha"]).sort_values("fecha").reset_index(drop=True)
    except Exception:
        pass

    # Respaldo directo por API de búsqueda de datos.gob.ar
    try:
        series_buscadas = {}
        for etq, q in [
            ("Tasa de Actividad", "tasa actividad total 31 aglomerados"),
            ("Tasa de Empleo", "tasa empleo total 31 aglomerados"),
            ("Tasa de Desocupación", "tasa desocupacion total 31 aglomerados"),
        ]:
            r = requests.get(URL_SEARCH_DG, params={"q": q, "limit": 10}, headers=HEADERS, timeout=20)
            if r.status_code == 200:
                hits = []
                for it in r.json().get("data", []):
                    fld = it.get("field") or {}
                    dn = norm(fld.get("description", ""))
                    if "31" in dn or "total" in dn:
                        hits.append((fld.get("id"), str(fld.get("time_index_end", ""))[:10]))
                if hits:
                    hits.sort(key=lambda x: x[1], reverse=True)
                    series_buscadas[etq] = hits[0][0]
        if len(series_buscadas) >= 2:
            df_s = cargar_datos_gob(",".join(series_buscadas.values()), start_date="2017-01-01")
            df_s.columns = ["fecha"] + list(series_buscadas.keys())
            for c in list(series_buscadas.keys()):
                if df_s[c].dropna().median() < 1.0:
                    df_s[c] = df_s[c] * 100.0
            return df_s.sort_values("fecha").reset_index(drop=True)
    except Exception:
        pass
    return pd.DataFrame()

@st.cache_data(ttl=7200)
def cargar_salarios_ripte():
    """Obtiene RIPTE o Índice de Salarios (INDEC) desde datos.gob.ar."""
    try:
        df_s = cargar_datos_gob("158.1_REPTE_0_0_5", start_date="2017-01-01")
        df_s.columns = ["fecha", "salario_nom"]
        if len(df_s) >= 24:
            return df_s, "RIPTE (Remuneración Imponible Promedio)"
    except Exception:
        pass
    try:
        r = requests.get(URL_SEARCH_DG, params={"q": "ripte remuneracion promedio", "limit": 10}, headers=HEADERS, timeout=20)
        if r.status_code == 200:
            hits = sorted(
                [(it["field"]["id"], str(it["field"].get("time_index_end", ""))[:10]) for it in r.json().get("data", []) if it.get("field")],
                key=lambda x: x[1], reverse=True
            )
            if hits:
                df_s = cargar_datos_gob(hits[0][0], start_date="2017-01-01")
                df_s.columns = ["fecha", "salario_nom"]
                return df_s, "RIPTE (Remuneración Imponible Promedio)"
    except Exception:
        pass
    return pd.DataFrame(), ""

# ------------------------------------------------------------------
# 5 SUBPESTAÑAS DE ACTIVIDAD Y EMPLEO
# ------------------------------------------------------------------
tab_emae, tab_pbi, tab_ipi, tab_sectores, tab_laboral = st.tabs([
    "EMAE (Actividad Mensual)",
    "PBI y Demanda Agregada",
    "Industria (IPI)",
    "Construcción y Sectores",
    "Mercado Laboral"
])

# ==================== SUBSECCIÓN 1: EMAE ====================
with tab_emae:
    try:
        df_emae = cargar_emae_oficial()
        if df_emae.empty:
            st.warning("No se pudieron cargar los datos del EMAE en este momento.")
        else:
            emae_f = df_emae[(df_emae["fecha"] >= f_ini) & (df_emae["fecha"] <= f_fin_limite)].dropna(subset=["desest"])
            if emae_f.empty:
                st.warning("No hay datos de EMAE para el período seleccionado.")
            else:
                ult = emae_f.iloc[-1]
                vm_clean = 0.0 if abs(ult["var_m_desest"]) < 0.05 else ult["var_m_desest"]
                c1, c2, c3, c4 = st.columns(4)
                c1.metric("Último dato oficial", fmt_mes_es(ult["fecha"]))
                c2.metric("Variación mensual desest.", f"{fmt_ar(vm_clean, 1)}%")
                c3.metric("Variación interanual", f"{fmt_ar(ult['var_ia'], 1)}%")
                c4.metric("Índice Desestacionalizado", f"{fmt_ar(ult['desest'], 1)}")

                col_e1, col_e2 = st.columns(2)
                with col_e1:
                    colores_bar = [AZUL if v >= 0 else TERRACOTA for v in emae_f["var_m_desest"].fillna(0)]
                    fig_em = go.Figure()
                    fig_em.add_trace(go.Bar(x=emae_f["fecha"], y=emae_f["var_m_desest"], name="Var. mensual desest. (%)", marker_color=colores_bar))
                    fig_em.add_hline(y=0, line_color=GRIS, line_width=1)
                    fig_em.update_layout(title="EMAE — Variación Mensual Desestacionalizada (%)")
                    estilizar_fig(fig_em, titulo_x="Período (Mes/Año)", titulo_y="% mensual", dec_hover=2)
                    st.plotly_chart(fig_em, use_container_width=True)

                with col_e2:
                    fig_en = go.Figure()
                    fig_en.add_trace(go.Scatter(x=emae_f["fecha"], y=emae_f["desest"], name="Serie Desestacionalizada", mode="lines+markers", marker=dict(size=4), line=dict(color=AZUL, width=2.5)))
                    if "tendencia" in emae_f.columns and emae_f["tendencia"].notna().any():
                        fig_en.add_trace(go.Scatter(x=emae_f["fecha"], y=emae_f["tendencia"], name="Tendencia-Ciclo", line=dict(color=TERRACOTA, width=2.2, dash="dash")))
                    fig_en.update_layout(title="EMAE — Nivel de Actividad con Zoom (Base 2004 = 100)")
                    estilizar_fig(fig_en, titulo_x="Período (Mes/Año)", titulo_y="Índice (2004=100)", zoom_y=True, dec_hover=2)
                    st.plotly_chart(fig_en, use_container_width=True)

                # --- Desempeño sectorial + Tabla de datos + Advertencia de estacionalidad ---
                st.markdown("---")
                st.subheader("Desempeño Sectorial del EMAE (16 Ramas de Actividad)")
                df_sec = cargar_emae_sectores_oficial()

                if not df_sec.empty:
                    sec_cols = [
                        c for c in df_sec.columns
                        if c != "fecha" and not any(k in norm(c) for k in ["nivel_general", "desest", "tendencia", "emae_total", "indice_general"])
                    ]
                    df_sec_idx = df_sec.set_index("fecha")[sec_cols].sort_index()
                    df_sec_ia = df_sec_idx.pct_change(12, fill_method=None) * 100.0
                    df_sec_f = df_sec_ia[(df_sec_ia.index >= f_ini) & (df_sec_ia.index <= f_fin_limite)].dropna(how="all")

                    if not df_sec_f.empty:
                        mes_sel = st.selectbox(
                            "Seleccioná el mes para analizar los sectores (comparación interanual):",
                            options=df_sec_f.index[::-1],
                            format_func=fmt_mes_es,
                            key="emae_mes_sec_v6"
                        )
                        fila_ia = df_sec_f.loc[mes_sel].dropna()
                        fila_nv = df_sec_idx.loc[mes_sel].reindex(fila_ia.index)
                        mes_ant_idx = df_sec_idx.index.get_loc(mes_sel) - 1
                        fila_prev = df_sec_idx.iloc[mes_ant_idx].reindex(fila_ia.index) if mes_ant_idx >= 0 else pd.Series(index=fila_ia.index, dtype=float)
                        fila_ia_prev_yr = df_sec_idx.loc[mes_sel - pd.DateOffset(years=1)].reindex(fila_ia.index) if (mes_sel - pd.DateOffset(years=1)) in df_sec_idx.index else pd.Series(index=fila_ia.index, dtype=float)

                        df_rank = pd.DataFrame({
                            "Sector": [c.replace("_", " ").capitalize() for c in fila_ia.index],
                            "Indice": fila_nv.values,
                            "Indice_12m_atras": fila_ia_prev_yr.values,
                            "Var_IA": fila_ia.values,
                        }).sort_values("Var_IA")

                        fig_sec = go.Figure(go.Bar(
                            x=df_rank["Var_IA"], y=df_rank["Sector"], orientation="h",
                            marker_color=[AZUL if v >= 0 else TERRACOTA for v in df_rank["Var_IA"]],
                            text=df_rank["Var_IA"].apply(lambda v: f"{fmt_ar(v, 1)}%"),
                            textposition="outside"
                        ))
                        fig_sec.add_vline(x=0, line_color=GRIS, line_width=1)
                        fig_sec.update_layout(title=f"Variación Interanual por Rama de Actividad — {fmt_mes_es(mes_sel)} (%)")
                        estilizar_fig(fig_sec, titulo_x="% interanual", horizontal=True, dec_hover=2, altura=520)
                        st.plotly_chart(fig_sec, use_container_width=True)

                        # Tabla detallada debajo del gráfico sectorial
                        tbl_sec = df_rank.sort_values("Var_IA", ascending=False).copy()
                        tbl_sec["Indice"] = tbl_sec["Indice"].round(2)
                        tbl_sec["Indice_12m_atras"] = tbl_sec["Indice_12m_atras"].round(2)
                        tbl_sec["Var_IA"] = tbl_sec["Var_IA"].round(2)
                        tbl_sec.columns = [
                            "Rama de Actividad",
                            f"Índice ({fmt_mes_es(mes_sel)})",
                            f"Índice ({fmt_mes_es(mes_sel - pd.DateOffset(years=1))})",
                            "Variación Interanual (%)"
                        ]
                        st.dataframe(tbl_sec, use_container_width=True, hide_index=True)

                        st.info(
                            "**Recomendación metodológica sobre estacionalidad:** El INDEC publica las ramas sectoriales del EMAE "
                            "únicamente en **serie original** (sin desestacionalizar). Para evitar conclusiones erróneas, compará siempre "
                            "**en términos interanuales** (mismo mes contra igual mes del año anterior) o usá la **serie desestacionalizada** "
                            "en el Nivel General. Comparar meses distintos del año en serie original (por ejemplo, enero contra agosto) "
                            "puede mostrar caídas o subas artificiales por factores estacionales como cosechas, vacaciones, consumo eléctrico o paradas de planta."
                        )
    except Exception:
        st.error("No se pudieron cargar las series del EMAE en este momento.")

# ==================== SUBSECCIÓN 2: PBI Y DEMANDA AGREGADA COMPLETA ====================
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
            c_cpriv = buscar_columna(df_og, ["consumo_privado"], excluir=["var", "desest"])
            c_cpub = buscar_columna(df_og, ["consumo_publico"], excluir=["var", "desest"])
            c_fbkf = buscar_columna(df_og, ["formacion_bruta|capital_fijo|inversion"], excluir=["var", "desest", "construccion", "equipo", "maquinaria", "transporte"])
            c_expo = buscar_columna(df_og, ["exportaciones"], excluir=["var", "desest", "bienes", "servicios"])
            c_impo = buscar_columna(df_og, ["importaciones"], excluir=["var", "desest", "bienes", "servicios"])

            if not c_pbi:
                st.warning("No se pudo identificar la columna de PBI real dentro del archivo oficial.")
            else:
                comps = {
                    "PBI Real": c_pbi,
                    "Consumo Privado": c_cpriv,
                    "Consumo Público": c_cpub,
                    "Inversión (FBKF)": c_fbkf,
                    "Exportaciones": c_expo,
                    "Importaciones": c_impo,
                }
                comps = {k: v for k, v in comps.items() if v is not None}

                df_p = df_og[[col_f] + list(comps.values())].copy()
                df_p.columns = ["fecha"] + list(comps.keys())
                df_p = df_p.dropna(subset=["PBI Real"]).sort_values("fecha").reset_index(drop=True)
                df_p["trimestre"] = df_p["fecha"].apply(fmt_trim_es)

                for nom_c in comps.keys():
                    df_p[f"{nom_c}_ia"] = df_p[nom_c].pct_change(4, fill_method=None) * 100.0
                    if nom_c != "PBI Real":
                        df_p[f"{nom_c}_pct_pbi"] = (df_p[nom_c] / df_p["PBI Real"]) * 100.0

                p_f = df_p[(df_p["fecha"] >= f_ini) & (df_p["fecha"] <= f_fin_limite)].dropna(subset=["PBI Real_ia"]).copy()

                if p_f.empty:
                    st.warning("No hay trimestres de PBI publicados para el período seleccionado.")
                else:
                    ult_p = p_f.iloc[-1]
                    k1, k2, k3, k4 = st.columns(4)
                    k1.metric(f"PBI Real ({ult_p['trimestre']})", f"{fmt_ar(ult_p['PBI Real_ia'], 1)}% i.a.")
                    if "Consumo Privado_ia" in p_f.columns:
                        k2.metric("Consumo Privado", f"{fmt_ar(ult_p['Consumo Privado_ia'], 1)}% i.a.", delta=f"{fmt_ar(ult_p['Consumo Privado_pct_pbi'], 1)}% del PBI", delta_color="off")
                    if "Inversión (FBKF)_ia" in p_f.columns:
                        k3.metric("Inversión (FBKF)", f"{fmt_ar(ult_p['Inversión (FBKF)_ia'], 1)}% i.a.")
                        k4.metric("Tasa de Inversión (FBKF / PBI)", f"{fmt_ar(ult_p['Inversión (FBKF)_pct_pbi'], 1)}%")

                    # Fila 1: PBI vs FBKF + Tasa de Inversión
                    col_p1, col_p2 = st.columns(2)
                    with col_p1:
                        fig_pbi = go.Figure()
                        fig_pbi.add_trace(go.Bar(x=p_f["trimestre"], y=p_f["PBI Real_ia"], name="PBI Real (% i.a.)", marker_color=AZUL))
                        if "Inversión (FBKF)_ia" in p_f.columns:
                            fig_pbi.add_trace(go.Bar(x=p_f["trimestre"], y=p_f["Inversión (FBKF)_ia"], name="Inversión FBKF (% i.a.)", marker_color=TERRACOTA))
                        fig_pbi.add_hline(y=0, line_color=GRIS, line_width=1)
                        fig_pbi.update_layout(barmode="group", title="PBI Real vs. Formación Bruta de Capital Fijo (% interanual)")
                        estilizar_fig(fig_pbi, titulo_x="Trimestre", titulo_y="% interanual", es_fecha=False, dec_hover=2)
                        st.plotly_chart(fig_pbi, use_container_width=True)

                    with col_p2:
                        if "Inversión (FBKF)_pct_pbi" in p_f.columns:
                            fig_inv = go.Figure()
                            fig_inv.add_trace(go.Scatter(
                                x=p_f["trimestre"], y=p_f["Inversión (FBKF)_pct_pbi"],
                                name="Tasa de Inversión (% PBI)", mode="lines+markers",
                                line=dict(color=MARINO, width=2.5)
                            ))
                            fig_inv.add_hline(y=20, line_dash="dot", line_color=VERDE, annotation_text="Umbral expansión (20%)")
                            fig_inv.update_layout(title="Tasa de Inversión Real — FBKF como % del PBI")
                            estilizar_fig(fig_inv, titulo_x="Trimestre", titulo_y="% del PBI", es_fecha=False, zoom_y=True, dec_hover=2)
                            st.plotly_chart(fig_inv, use_container_width=True)

                    # Fila 2: Todos los componentes de la Demanda Agregada (Base 100 + Ranking último trimestre)
                    st.markdown("---")
                    st.subheader("Componentes de la Demanda Agregada (Y = C + I + G + X − M)")
                    cols_da = [c for c in ["Consumo Privado", "Consumo Público", "Inversión (FBKF)", "Exportaciones", "Importaciones"] if c in p_f.columns]

                    sel_da = st.multiselect("Seleccioná los componentes de la Demanda Agregada a comparar:", options=["PBI Real"] + cols_da, default=["PBI Real"] + cols_da[:4])
                    col_da1, col_da2 = st.columns(2)

                    with col_da1:
                        if sel_da:
                            df_b100 = p_f[["trimestre"] + sel_da].copy()
                            for c in sel_da:
                                base_v = df_b100[c].dropna().iloc[0]
                                df_b100[c] = (df_b100[c] / base_v) * 100.0 if base_v else np.nan
                            fig_da = px.line(
                                df_b100, x="trimestre", y=sel_da, markers=True,
                                title="Evolución Real de la Demanda Agregada (Base 100 = inicio del rango)",
                                color_discrete_sequence=[MARINO, AZUL, GRIS, TERRACOTA, VERDE, OCRE]
                            )
                            fig_da.add_hline(y=100, line_dash="dot", line_color=GRIS)
                            estilizar_fig(fig_da, titulo_x="Trimestre", titulo_y="Índice (Base 100)", es_fecha=False, zoom_y=True, dec_hover=2)
                            st.plotly_chart(fig_da, use_container_width=True)

                    with col_da2:
                        filas_dem = []
                        for nom_c in cols_da:
                            v_ia = ult_p.get(f"{nom_c}_ia")
                            v_sh = ult_p.get(f"{nom_c}_pct_pbi")
                            if pd.notna(v_ia):
                                filas_dem.append({"Componente": nom_c, "Var_IA": float(v_ia), "Peso_PBI": float(v_sh) if pd.notna(v_sh) else np.nan})
                        if filas_dem:
                            df_dem = pd.DataFrame(filas_dem).sort_values("Var_IA")
                            fig_dem = go.Figure(go.Bar(
                                x=df_dem["Var_IA"], y=df_dem["Componente"], orientation="h",
                                marker_color=[VERDE if v >= 0 else TERRACOTA for v in df_dem["Var_IA"]],
                                text=df_dem["Var_IA"].apply(lambda v: f"{fmt_ar(v, 1)}%"),
                                textposition="outside"
                            ))
                            fig_dem.add_vline(x=0, line_color=GRIS, line_width=1)
                            fig_dem.update_layout(title=f"Variación Interanual de la Demanda Agregada — {ult_p['trimestre']} (%)")
                            estilizar_fig(fig_dem, titulo_x="% interanual", horizontal=True, dec_hover=2)
                            st.plotly_chart(fig_dem, use_container_width=True)

                    # Tabla resumen de todos los componentes de la DA
                    filas_tbl_da = [{
                        "Componente": "PBI Real (Total)",
                        f"Var. Interanual {ult_p['trimestre']} (%)": round(float(ult_p["PBI Real_ia"]), 2),
                        "Participación en el PBI (%)": 100.0
                    }]
                    for nom_c in cols_da:
                        filas_tbl_da.append({
                            "Componente": nom_c,
                            f"Var. Interanual {ult_p['trimestre']} (%)": round(float(ult_p[f"{nom_c}_ia"]), 2) if pd.notna(ult_p.get(f"{nom_c}_ia")) else np.nan,
                            "Participación en el PBI (%)": round(float(ult_p[f"{nom_c}_pct_pbi"]), 1) if pd.notna(ult_p.get(f"{nom_c}_pct_pbi")) else np.nan
                        })
                    st.dataframe(pd.DataFrame(filas_tbl_da), use_container_width=True, hide_index=True)

                    with st.expander("¿Cómo se interpreta la ecuación de la Demanda Agregada y la FBKF?"):
                        st.markdown(
                            "El Producto Bruto Interno se descompone en $PBI = C_{priv} + C_{pub} + I\\ (FBKF) + X - M$.\n"
                            "- **Consumo Privado:** Representa cerca del 65%–70% del PBI y refleja el gasto de los hogares.\n"
                            "- **Formación Bruta de Capital Fijo (FBKF):** Mide la inversión real en construcción, maquinaria y equipo de transporte; determina la capacidad de crecer sin cuellos de botella en el futuro.\n"
                            "- **Exportaciones e Importaciones:** Cuando la economía se reactiva en Argentina, las importaciones suelen crecer más rápido que el PBI por la demanda de insumos y bienes de capital."
                        )
    except Exception:
        st.error("No se pudieron cargar los datos de PBI y Demanda Agregada.")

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
            c_orig = buscar_columna(df_ipi, ["nivel_general"], excluir=["desest", "tendencia", "var"]) or df_ipi.columns[1]
            c_des = buscar_columna(df_ipi, ["desest"], excluir=["var"])
            c_tend = buscar_columna(df_ipi, ["tendencia"], excluir=["var"])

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
                        fig_im = go.Figure(go.Bar(x=ipi_f["fecha"], y=ipi_f["var_m_desest"], name="Var. mensual desest. (%)", marker_color=[AZUL if v >= 0 else TERRACOTA for v in ipi_f["var_m_desest"].fillna(0)]))
                        fig_im.add_hline(y=0, line_color=GRIS, line_width=1)
                        fig_im.update_layout(title="IPI Manufacturero — Variación Mensual Desestacionalizada (%)")
                        estilizar_fig(fig_im, titulo_x="Período (Mes/Año)", titulo_y="% mensual", dec_hover=2)
                    else:
                        fig_im = px.bar(ipi_f, x="fecha", y="var_ia", title="IPI Manufacturero — Variación Interanual (%)", color_discrete_sequence=[AZUL])
                        estilizar_fig(fig_im, titulo_x="Período (Mes/Año)", titulo_y="% interanual", dec_hover=2)
                    st.plotly_chart(fig_im, use_container_width=True)

                with col_i2:
                    fig_il = go.Figure()
                    serie_lv = ipi_f["desest"] if "desest" in ipi_f.columns else ipi_f["original"]
                    fig_il.add_trace(go.Scatter(x=ipi_f["fecha"], y=serie_lv, name="Nivel Desestacionalizado" if "desest" in ipi_f.columns else "Serie Original", line=dict(color=AZUL, width=2.5)))
                    if "tendencia" in ipi_f.columns:
                        fig_il.add_trace(go.Scatter(x=ipi_f["fecha"], y=ipi_f["tendencia"], name="Tendencia-Ciclo", line=dict(color=TERRACOTA, width=2.2, dash="dash")))
                    fig_il.update_layout(title="IPI Manufacturero — Nivel de Producción (Base 2004 = 100)")
                    estilizar_fig(fig_il, titulo_x="Período (Mes/Año)", titulo_y="Índice (2004=100)", zoom_y=True, dec_hover=2)
                    st.plotly_chart(fig_il, use_container_width=True)

                div_cols = [c for c in df_ipi.columns[1:] if c not in {c_orig, c_des, c_tend} and not any(k in norm(c) for k in ["nivel_general", "desest", "tendencia", "var_"])]
                if len(div_cols) >= 4:
                    st.markdown("---")
                    st.subheader("Desempeño por Divisiones Industriales (Variación Interanual)")
                    df_div_ia = df_ipi.set_index(col_fi)[div_cols].pct_change(12, fill_method=None) * 100.0
                    df_div_f = df_div_ia[(df_div_ia.index >= f_ini) & (df_div_ia.index <= f_fin_limite)].dropna(how="all")
                    if not df_div_f.empty:
                        mes_i = st.selectbox("Mes para comparar divisiones industriales:", options=df_div_f.index[::-1], format_func=fmt_mes_es, key="ipi_mes_v6")
                        fs = df_div_f.loc[mes_i].dropna()
                        df_ri = pd.DataFrame({"División Industrial": [c.replace("_", " ").capitalize() for c in fs.index], "Var_IA": fs.values}).sort_values("Var_IA")
                        fig_di = go.Figure(go.Bar(
                            x=df_ri["Var_IA"], y=df_ri["División Industrial"], orientation="h",
                            marker_color=[AZUL if v >= 0 else TERRACOTA for v in df_ri["Var_IA"]],
                            text=df_ri["Var_IA"].apply(lambda v: f"{fmt_ar(v, 1)}%"), textposition="outside"
                        ))
                        fig_di.add_vline(x=0, line_color=GRIS, line_width=1)
                        fig_di.update_layout(title=f"Industria por División — {fmt_mes_es(mes_i)} (% interanual)")
                        estilizar_fig(fig_di, titulo_x="% interanual", horizontal=True, dec_hover=2, altura=520)
                        st.plotly_chart(fig_di, use_container_width=True)
    except Exception:
        st.error("No se pudieron cargar los datos del IPI Manufacturero.")

# ==================== SUBSECCIÓN 4: CONSTRUCCIÓN (ISAC) Y SECTORES CLAVE ====================
with tab_sectores:
    st.subheader("1. Construcción — Indicador Sintético de la Actividad (ISAC — INDEC)")
    try:
        df_isac = cargar_isac_construccion()
        if not df_isac.empty:
            isac_f = df_isac[(df_isac["fecha"] >= f_ini) & (df_isac["fecha"] <= f_fin_limite)].dropna(subset=["desest"])
            if not isac_f.empty:
                ult_c = isac_f.iloc[-1]
                sc1, sc2, sc3, sc4 = st.columns(4)
                sc1.metric("Último dato ISAC", fmt_mes_es(ult_c["fecha"]))
                sc2.metric("Variación mensual desest.", f"{fmt_ar(ult_c['var_m_desest'], 1)}%")
                sc3.metric("Variación interanual", f"{fmt_ar(ult_c['var_ia'], 1)}%")
                sc4.metric("Índice Desestacionalizado", f"{fmt_ar(ult_c['desest'], 1)}")

                col_c1, col_c2 = st.columns(2)
                with col_c1:
                    fig_cm = go.Figure(go.Bar(
                        x=isac_f["fecha"], y=isac_f["var_m_desest"], name="Var. mensual desest. (%)",
                        marker_color=[AZUL if v >= 0 else TERRACOTA for v in isac_f["var_m_desest"].fillna(0)]
                    ))
                    fig_cm.add_hline(y=0, line_color=GRIS, line_width=1)
                    fig_cm.update_layout(title="Construcción (ISAC) — Variación Mensual Desestacionalizada (%)")
                    estilizar_fig(fig_cm, titulo_x="Período (Mes/Año)", titulo_y="% mensual", dec_hover=2)
                    st.plotly_chart(fig_cm, use_container_width=True)

                with col_c2:
                    fig_cl = go.Figure()
                    fig_cl.add_trace(go.Scatter(x=isac_f["fecha"], y=isac_f["desest"], name="ISAC Desestacionalizado", line=dict(color=MARINO, width=2.5)))
                    if "tendencia" in isac_f.columns and isac_f["tendencia"].notna().any():
                        fig_cl.add_trace(go.Scatter(x=isac_f["fecha"], y=isac_f["tendencia"], name="Tendencia-Ciclo", line=dict(color=TERRACOTA, width=2.2, dash="dash")))
                    fig_cl.update_layout(title="Construcción (ISAC) — Nivel de Actividad (Base 2004=100)")
                    estilizar_fig(fig_cl, titulo_x="Período (Mes/Año)", titulo_y="Índice (2004=100)", zoom_y=True, dec_hover=2)
                    st.plotly_chart(fig_cl, use_container_width=True)
        else:
            st.info("Los datos del ISAC (Construcción) no respondieron en esta consulta.")
    except Exception:
        st.error("No se pudieron cargar los datos de Construcción (ISAC).")

    st.markdown("---")
    st.subheader("2. Sectores Estratégicos: Agropecuario, Sistema Financiero y Turismo")
    try:
        df_sec_all = cargar_emae_sectores_oficial()
        if not df_sec_all.empty:
            mapa_estrat = {
                "Sector Agropecuario": ["agricultura|ganaderia"],
                "Sistema Financiero": ["financiera|intermediacion"],
                "Turismo (Hoteles y Restaurantes)": ["hoteles|restaurantes"],
                "Minería y Energía": ["minas|canteras"],
            }
            cols_encontradas = {}
            for nom_e, pats in mapa_estrat.items():
                col_hit = next((c for c in df_sec_all.columns if c != "fecha" and any(re.search(p, norm(c)) for p in pats)), None)
                if col_hit:
                    cols_encontradas[nom_e] = col_hit

            if cols_encontradas:
                df_es = df_sec_all[["fecha"] + list(cols_encontradas.values())].copy()
                df_es.columns = ["fecha"] + list(cols_encontradas.keys())
                df_es = df_es.set_index("fecha").sort_index()
                df_es_ia = df_es.pct_change(12, fill_method=None) * 100.0
                es_ia_f = df_es_ia[(df_es_ia.index >= f_ini) & (df_es_ia.index <= f_fin_limite)].dropna(how="all")

                if not es_ia_f.empty:
                    ult_es = es_ia_f.iloc[-1]
                    cols_k_es = st.columns(len(cols_encontradas))
                    for idx_e, nom_e in enumerate(cols_encontradas.keys()):
                        cols_k_es[idx_e].metric(f"{nom_e} ({fmt_mes_es(es_ia_f.index[-1])})", f"{fmt_ar(ult_es[nom_e], 1)}% i.a.")

                    fig_est = px.line(
                        es_ia_f.reset_index(), x="fecha", y=list(cols_encontradas.keys()),
                        title="Sectores Clave — Evolución de la Variación Interanual (% i.a., elimina estacionalidad)",
                        color_discrete_sequence=[VERDE, MARINO, OCRE, TERRACOTA]
                    )
                    fig_est.add_hline(y=0, line_color=GRIS, line_width=1)
                    estilizar_fig(fig_est, titulo_x="Período (Mes/Año)", titulo_y="% interanual", dec_hover=2)
                    st.plotly_chart(fig_est, use_container_width=True)
                    st.caption("Se grafica la variación interanual (% contra igual mes del año previo) para neutralizar la fuerte estacionalidad propia de las cosechas agropecuarias y las temporadas turísticas.")
    except Exception:
        st.error("No se pudieron cargar las series sectoriales estratégicas.")

# ==================== SUBSECCIÓN 5: MERCADO LABORAL (EPH Y SALARIOS REALES) ====================
with tab_laboral:
    st.subheader("1. Tasas del Mercado de Trabajo — Encuesta Permanente de Hogares (EPH — INDEC)")
    try:
        df_eph = cargar_eph_tasas()
        if not df_eph.empty:
            eph_f = df_eph[(df_eph["fecha"] >= f_ini) & (df_eph["fecha"] <= f_fin_limite)].copy()
            if eph_f.empty:
                eph_f = df_eph.tail(12).copy()
            eph_f["trimestre"] = eph_f["fecha"].apply(fmt_trim_es)
            ult_l = eph_f.iloc[-1]

            l1, l2, l3, l4 = st.columns(4)
            l1.metric("Último trimestre EPH", ult_l["trimestre"])
            if "Tasa de Actividad" in eph_f.columns:
                l2.metric("Tasa de Actividad", f"{fmt_ar(ult_l['Tasa de Actividad'], 1)}%")
            if "Tasa de Empleo" in eph_f.columns:
                l3.metric("Tasa de Empleo", f"{fmt_ar(ult_l['Tasa de Empleo'], 1)}%")
            if "Tasa de Desocupación" in eph_f.columns:
                l4.metric("Tasa de Desocupación", f"{fmt_ar(ult_l['Tasa de Desocupación'], 1)}%")

            col_l1, col_l2 = st.columns(2)
            with col_l1:
                if "Tasa de Desocupación" in eph_f.columns:
                    fig_des = go.Figure()
                    fig_des.add_trace(go.Bar(
                        x=eph_f["trimestre"], y=eph_f["Tasa de Desocupación"],
                        name="Desocupación (%)", marker_color=TERRACOTA,
                        text=eph_f["Tasa de Desocupación"].apply(lambda v: f"{fmt_ar(v, 1)}%"), textposition="outside"
                    ))
                    if "Tasa de Subocupación" in eph_f.columns and eph_f["Tasa de Subocupación"].notna().any():
                        fig_des.add_trace(go.Scatter(
                            x=eph_f["trimestre"], y=eph_f["Tasa de Subocupación"],
                            name="Subocupación (%)", mode="lines+markers", line=dict(color=OCRE, width=2.4)
                        ))
                    fig_des.update_layout(title="Tasa de Desocupación y Subocupación (% de la PEA)")
                    estilizar_fig(fig_des, titulo_x="Trimestre", titulo_y="Porcentaje (%)", es_fecha=False, dec_hover=2)
                    st.plotly_chart(fig_des, use_container_width=True)

            with col_l2:
                cols_ae = [c for c in ["Tasa de Actividad", "Tasa de Empleo"] if c in eph_f.columns]
                if cols_ae:
                    fig_ae = px.line(
                        eph_f, x="trimestre", y=cols_ae, markers=True,
                        title="Tasa de Actividad y Tasa de Empleo (% de la población total)",
                        color_discrete_sequence=[MARINO, VERDE]
                    )
                    estilizar_fig(fig_ae, titulo_x="Trimestre", titulo_y="Porcentaje (%)", es_fecha=False, zoom_y=True, dec_hover=2)
                    st.plotly_chart(fig_ae, use_container_width=True)

            with st.expander("¿Cómo leer juntas las tasas de Actividad, Empleo y Desocupación?"):
                st.markdown(
                    "- **Tasa de Actividad:** Porcentaje de la población total que trabaja o busca trabajo activamente (PEA).\n"
                    "- **Tasa de Empleo:** Porcentaje de la población total que efectivamente tiene empleo.\n"
                    "- **Tasa de Desocupación:** Porcentaje de la PEA que busca trabajo y no consigue. **Ojo al dato:** la desocupación puede subir aunque crezca el empleo si más personas salen a buscar trabajo (suba de la tasa de actividad)."
                )
        else:
            st.info("Las tasas trimestrales de la EPH no respondieron en esta consulta.")
    except Exception:
        st.error("No se pudieron cargar los indicadores de la EPH.")

    st.markdown("---")
    st.subheader("2. Poder Adquisitivo — Salario Formal (RIPTE) vs. Inflación (IPC)")
    try:
        df_sal, nom_sal = cargar_salarios_ripte()
        df_ipc_ng, _ = cargar_ipc_general()
        if not df_sal.empty and not df_ipc_ng.empty:
            df_sr = pd.merge(
                df_sal, df_ipc_ng[["fecha", "indice", "var_interanual"]],
                on="fecha", how="inner"
            ).dropna().sort_values("fecha")
            df_sr["sal_real_idx"] = df_sr["salario_nom"] / df_sr["indice"]
            df_sr["sal_real_ia"] = df_sr["sal_real_idx"].pct_change(12, fill_method=None) * 100.0

            sr_f = df_sr[(df_sr["fecha"] >= f_ini) & (df_sr["fecha"] <= f_fin_limite)].copy()
            if not sr_f.empty:
                sr_f["Salario_Real_B100"] = (sr_f["sal_real_idx"] / sr_f["sal_real_idx"].iloc[0]) * 100.0
                ult_sr = sr_f.iloc[-1]
                s1, s2, s3 = st.columns(3)
                s1.metric("Último dato RIPTE", fmt_mes_es(ult_sr["fecha"]))
                s2.metric("RIPTE Nominal", f"${fmt_ar(ult_sr['salario_nom'], 0)}")
                s3.metric("Variación Real Interanual", f"{fmt_ar(ult_sr['sal_real_ia'], 1)}%", delta=f"vs. inicio rango: {fmt_ar(ult_sr['Salario_Real_B100'] - 100, 1)}%")

                fig_sr = go.Figure()
                fig_sr.add_trace(go.Scatter(
                    x=sr_f["fecha"], y=sr_f["Salario_Real_B100"],
                    name="Salario Real RIPTE (Base 100)", mode="lines+markers", marker=dict(size=4),
                    line=dict(color=AZUL, width=2.6)
                ))
                fig_sr.add_hline(y=100, line_dash="dot", line_color=GRIS)
                fig_sr.update_layout(title="Evolución del Salario Real Formal (RIPTE deflactado por IPC — Base 100 al inicio del rango)")
                estilizar_fig(fig_sr, titulo_x="Período (Mes/Año)", titulo_y="Índice Real (Base 100)", zoom_y=True, dec_hover=2)
                st.plotly_chart(fig_sr, use_container_width=True)
    except Exception:
        st.info("No se pudo cruzar el RIPTE con el IPC en esta consulta.")
