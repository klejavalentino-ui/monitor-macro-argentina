import io
import re
import datetime
import requests
import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go

from utils import (
    HEADERS, URL_SEARCH_DG, TTL_MENSUAL, AZUL, MARINO, TERRACOTA, OCRE, VERDE, GRIS,
    norm, fmt_ar, fmt_mes_es, a_num_smart, estilizar_fig,
    cargar_datos_gob, _scrapear_links_excel
)

st.header("Expectativas de Mercado (REM — BCRA)")
st.caption("Fuente oficial: Banco Central de la República Argentina — Relevamiento de Expectativas de Mercado (Mediana y Top 10)")

URL_REM_HIST = "https://www.bcra.gob.ar/archivos/Pdfs/PublicacionesEstadisticas/informes/relevamiento-expectativas-mercado-historico.xlsx"
URL_REM_WEB = "https://www.bcra.gob.ar/relevamiento-expectativas-mercado-rem/"

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_rem_bcra():
    """Descarga la base oficial de resultados del REM del BCRA (Excel histórico o último mensual)."""
    urls = [URL_REM_HIST]
    try:
        for u, txt in _scrapear_links_excel(URL_REM_WEB, ["rem", "expectativas", "resultados", "historico"]):
            if ".xls" in u.lower() and u not in urls:
                urls.append(u)
    except Exception:
        pass

    for url in urls:
        try:
            r = requests.get(url, headers=HEADERS, verify=False, timeout=45)
            if r.status_code != 200:
                continue
            xls = pd.ExcelFile(io.BytesIO(r.content))
            hojas = sorted(
                xls.sheet_names,
                key=lambda s: (0 if "base" in norm(s) else (1 if "cuadro" in norm(s) or "resumen" in norm(s) else 2))
            )
            for hoja in hojas:
                raw = pd.read_excel(xls, sheet_name=hoja, header=None)
                if raw.shape[0] < 10 or raw.shape[1] < 5:
                    continue
                # Buscar fila de encabezados de la Base de Datos Completa del REM
                hdr_idx = None
                for i in range(min(15, len(raw))):
                    vals = [norm(v) for v in raw.iloc[i].tolist()]
                    if any("variable" in v for v in vals) and any("mediana" in v for v in vals):
                        hdr_idx = i
                        break
                if hdr_idx is None:
                    continue

                cols = [str(v).strip() if pd.notna(v) else f"col_{j}" for j, v in enumerate(raw.iloc[hdr_idx].tolist())]
                df = raw.iloc[hdr_idx + 1:].copy()
                df.columns = cols
                cols_n = {c: norm(c) for c in df.columns}

                c_fpron = next((c for c, cn in cols_n.items() if "fecha" in cn and ("pronost" in cn or "relev" in cn or "encuesta" in cn)), df.columns[0])
                c_var = next((c for c, cn in cols_n.items() if "variable" in cn), None)
                c_ref = next((c for c, cn in cols_n.items() if "referencia" in cn), None)
                c_fref = next((c for c, cn in cols_n.items() if "periodo" in cn or ("fecha" in cn and "ref" in cn)), None)
                c_med = next((c for c, cn in cols_n.items() if "mediana" in cn and "top" not in cn), None)
                c_prom = next((c for c, cn in cols_n.items() if "promedio" in cn and "top" not in cn), None)
                c_top10 = next((c for c, cn in cols_n.items() if "top" in cn and ("mediana" in cn or "prom" in cn or "10" in cn)), None)

                if not c_var or not c_med:
                    continue

                out = pd.DataFrame({
                    "fecha_rem": pd.to_datetime(df[c_fpron], errors="coerce"),
                    "variable": df[c_var].astype(str).str.strip(),
                    "var_norm": df[c_var].apply(norm),
                    "referencia": df[c_ref].astype(str).str.strip() if c_ref else "",
                    "ref_norm": df[c_ref].apply(norm) if c_ref else "",
                    "periodo_raw": df[c_fref] if c_fref else "",
                    "mediana": a_num_smart(df[c_med]),
                    "promedio": a_num_smart(df[c_prom]) if c_prom else np.nan,
                    "top10": a_num_smart(df[c_top10]) if c_top10 else np.nan,
                }).dropna(subset=["fecha_rem", "mediana"])

                if not out.empty:
                    return out.sort_values("fecha_rem").reset_index(drop=True)
        except Exception:
            continue
    return pd.DataFrame()

@st.cache_data(ttl=7200)
def cargar_rem_respaldo_dg():
    """Respaldo oficial desde la API de Series de Tiempo de datos.gob.ar (REM BCRA)."""
    try:
        r = requests.get(URL_SEARCH_DG, params={"q": "REM expectativas inflacion mediana", "limit": 30}, headers=HEADERS, timeout=25)
        if r.status_code != 200:
            return pd.DataFrame()
        cands = []
        for it in r.json().get("data", []):
            fld = it.get("field") or {}
            d = norm(fld.get("description", ""))
            if "rem" in d and "mediana" in d and ("inflacion" in d or "ipc" in d or "pib" in d or "tipo de cambio" in d):
                cands.append((fld.get("id"), fld.get("description"), str(fld.get("time_index_end", ""))[:10]))
        cands = sorted(cands, key=lambda x: x[2], reverse=True)[:4]
        if not cands:
            return pd.DataFrame()
        ids_str = ",".join(c[0] for c in cands)
        df = cargar_datos_gob(ids_str, start_date="2022-01-01")
        df.columns = ["fecha"] + [c[1][:45] for c in cands]
        return df
    except Exception:
        return pd.DataFrame()

def _parse_periodo_rem(val):
    if pd.isna(val):
        return "", pd.NaT
    if isinstance(val, (datetime.datetime, pd.Timestamp)):
        ts = pd.Timestamp(val)
        return fmt_mes_es(ts), ts
    s = str(val).strip()
    dt = pd.to_datetime(s, errors="coerce")
    if pd.notna(dt):
        return fmt_mes_es(dt), dt
    return s, pd.NaT

df_rem = cargar_rem_bcra()

if not df_rem.empty:
    ult_fecha_rem = df_rem["fecha_rem"].max()
    df_ult = df_rem[df_rem["fecha_rem"] == ult_fecha_rem].copy()

    # Clasificar bloques clave del último relevamiento
    ipc_m = df_ult[
        df_ult["var_norm"].str.contains("ipc|precios al consumidor", na=False) &
        ~df_ult["var_norm"].str.contains("nucleo", na=False) &
        df_ult["ref_norm"].str.contains("mensual", na=False)
    ].copy()
    ipc_ia = df_ult[
        df_ult["var_norm"].str.contains("ipc|precios al consumidor", na=False) &
        ~df_ult["var_norm"].str.contains("nucleo", na=False) &
        df_ult["ref_norm"].str.contains("interanual|dic|anual", na=False)
    ].copy()
    pbi_rem = df_ult[df_ult["var_norm"].str.contains("pib|pbi|producto", na=False)].copy()
    tc_rem = df_ult[df_ult["var_norm"].str.contains("tipo de cambio", na=False)].copy()
    tasa_rem = df_ult[df_ult["var_norm"].str.contains("tamar|badlar|tasa", na=False)].copy()

    # Parsear etiquetas temporales ordenables
    for sub in (ipc_m, ipc_ia, pbi_rem, tc_rem, tasa_rem):
        if not sub.empty:
            parsed = sub["periodo_raw"].apply(_parse_periodo_rem)
            sub["etiqueta"] = [p[0] for p in parsed]
            sub["dt_ord"] = [p[1] for p in parsed]
            sub.sort_values(["dt_ord", "etiqueta"], inplace=True)

    # --- KPIs de cabecera del último REM ---
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Último Relevamiento REM", fmt_mes_es(ult_fecha_rem))
    if not ipc_m.empty:
        k2.metric(f"Inflación esperada ({ipc_m.iloc[0]['etiqueta']})", f"{fmt_ar(ipc_m.iloc[0]['mediana'], 1)}% m/m")
    else:
        k2.metric("Inflación esperada (próx. mes)", "—")

    pbi_anual = pbi_rem[pbi_rem["ref_norm"].str.contains("anual|var.*%", na=False) & ~pbi_rem["ref_norm"].str.contains("trim", na=False)]
    if not pbi_anual.empty:
        k3.metric(f"PBI Real esperado ({pbi_anual.iloc[0]['etiqueta']})", f"{fmt_ar(pbi_anual.iloc[0]['mediana'], 1)}%")
    elif not pbi_rem.empty:
        k3.metric(f"PBI Real esperado ({pbi_rem.iloc[0]['etiqueta']})", f"{fmt_ar(pbi_rem.iloc[0]['mediana'], 1)}%")
    else:
        k3.metric("PBI Real esperado", "—")

    if not tc_rem.empty:
        k4.metric(f"Dólar esperado ({tc_rem.iloc[0]['etiqueta']})", f"${fmt_ar(tc_rem.iloc[0]['mediana'], 0)}")
    else:
        k4.metric("Dólar esperado", "—")

    # --- Gráficos principales: Inflación esperada + Crecimiento PBI esperado ---
    st.markdown("---")
    col_r1, col_r2 = st.columns(2)

    with col_r1:
        if not ipc_m.empty:
            ipc_m_plot = ipc_m.drop_duplicates("etiqueta").head(8)
            fig_im = go.Figure()
            fig_im.add_trace(go.Bar(
                x=ipc_m_plot["etiqueta"], y=ipc_m_plot["mediana"],
                name="Mediana REM (%)", marker_color=AZUL,
                text=ipc_m_plot["mediana"].apply(lambda v: f"{fmt_ar(v, 1)}%"), textposition="outside"
            ))
            if ipc_m_plot["top10"].notna().any():
                fig_im.add_trace(go.Scatter(
                    x=ipc_m_plot["etiqueta"], y=ipc_m_plot["top10"],
                    name="Top 10 Pronosticadores (%)", mode="lines+markers",
                    line=dict(color=TERRACOTA, width=2.4)
                ))
            fig_im.update_layout(title="Sendero de Inflación Mensual Esperada — REM (%)")
            estilizar_fig(fig_im, titulo_x="Horizonte", titulo_y="% mensual", es_fecha=False, dec_hover=2)
            st.plotly_chart(fig_im, use_container_width=True)

    with col_r2:
        if not pbi_rem.empty:
            pbi_plot = pbi_rem.drop_duplicates(["etiqueta", "referencia"]).head(8).copy()
            pbi_plot["horizonte"] = pbi_plot.apply(
                lambda r: f"{r['etiqueta']}" if len(str(r["etiqueta"])) <= 12 else str(r["etiqueta"])[:12], axis=1
            )
            colores_p = [VERDE if v >= 0 else TERRACOTA for v in pbi_plot["mediana"]]
            fig_pb = go.Figure()
            fig_pb.add_trace(go.Bar(
                x=pbi_plot["horizonte"], y=pbi_plot["mediana"],
                name="Mediana REM (%)", marker_color=colores_p,
                text=pbi_plot["mediana"].apply(lambda v: f"{fmt_ar(v, 1)}%"), textposition="outside"
            ))
            if pbi_plot["top10"].notna().any():
                fig_pb.add_trace(go.Scatter(
                    x=pbi_plot["horizonte"], y=pbi_plot["top10"],
                    name="Top 10 (%)", mode="markers", marker=dict(color=MARINO, size=9, symbol="diamond")
                ))
            fig_pb.add_hline(y=0, line_color=GRIS, line_width=1)
            fig_pb.update_layout(title="Proyecciones de Crecimiento del PBI Real — REM (%)")
            estilizar_fig(fig_pb, titulo_x="Horizonte (Trimestral / Anual)", titulo_y="Variación %", es_fecha=False, dec_hover=2)
            st.plotly_chart(fig_pb, use_container_width=True)

    # --- Segunda fila: Sendero de Tipo de Cambio + Tasa TAMAR esperada ---
    col_r3, col_r4 = st.columns(2)
    with col_r3:
        if not tc_rem.empty:
            tc_plot = tc_rem.drop_duplicates("etiqueta").head(8)
            fig_tc_r = go.Figure()
            fig_tc_r.add_trace(go.Scatter(
                x=tc_plot["etiqueta"], y=tc_plot["mediana"], name="Mediana REM ($)",
                mode="lines+markers+text", text=tc_plot["mediana"].apply(lambda v: f"${fmt_ar(v, 0)}"),
                textposition="top center", line=dict(color=MARINO, width=2.5)
            ))
            if tc_plot["top10"].notna().any():
                fig_tc_r.add_trace(go.Scatter(
                    x=tc_plot["etiqueta"], y=tc_plot["top10"], name="Top 10 ($)",
                    mode="lines+markers", line=dict(color=TERRACOTA, width=2.0, dash="dash")
                ))
            fig_tc_r.update_layout(title="Sendero Esperado de Tipo de Cambio Nominal ($/USD)")
            estilizar_fig(fig_tc_r, titulo_x="Horizonte", titulo_y="Pesos por USD", es_fecha=False, zoom_y=True, dec_hover=2)
            st.plotly_chart(fig_tc_r, use_container_width=True)

    with col_r4:
        if not tasa_rem.empty:
            ts_plot = tasa_rem.drop_duplicates("etiqueta").head(8)
            fig_ts_r = go.Figure()
            fig_ts_r.add_trace(go.Scatter(
                x=ts_plot["etiqueta"], y=ts_plot["mediana"], name="Mediana REM (TNA %)",
                mode="lines+markers", line=dict(color=OCRE, width=2.5)
            ))
            if ts_plot["top10"].notna().any():
                fig_ts_r.add_trace(go.Scatter(
                    x=ts_plot["etiqueta"], y=ts_plot["top10"], name="Top 10 (TNA %)",
                    mode="lines+markers", line=dict(color=AZUL, width=2.0, dash="dash")
                ))
            fig_ts_r.update_layout(title="Tasa de Interés Mayorista Esperada — REM (TNA %)")
            estilizar_fig(fig_ts_r, titulo_x="Horizonte", titulo_y="TNA (%)", es_fecha=False, zoom_y=True, dec_hover=2)
            st.plotly_chart(fig_ts_r, use_container_width=True)

    # --- Tabla completa filtrable del último REM ---
    st.markdown("---")
    st.subheader(f"Tabla de Consenso del Relevamiento — {fmt_mes_es(ult_fecha_rem)}")
    vars_disp = sorted(df_ult["variable"].unique().tolist())
    var_sel = st.selectbox("Filtrar por variable del REM:", ["Todas las principales"] + vars_disp)
    df_t = df_ult.copy() if var_sel == "Todas las principales" else df_ult[df_ult["variable"] == var_sel].copy()
    parsed_t = df_t["periodo_raw"].apply(_parse_periodo_rem)
    df_t["Horizonte"] = [p[0] for p in parsed_t]
    tabla_rem = df_t[["variable", "referencia", "Horizonte", "mediana", "promedio", "top10"]].head(40).copy()
    for c in ["mediana", "promedio", "top10"]:
        tabla_rem[c] = tabla_rem[c].round(2)
    tabla_rem.columns = ["Variable", "Unidad / Referencia", "Horizonte", "Mediana", "Promedio", "Top 10"]
    st.dataframe(tabla_rem, use_container_width=True, hide_index=True)

else:
    df_rem_dg = cargar_rem_respaldo_dg()
    if not df_rem_dg.empty:
        st.info("Mostrando series históricas de expectativas REM vía datos.gob.ar mientras el archivo Excel del BCRA responde.")
        fig_fb = px.line(df_rem_dg, x="fecha", y=df_rem_dg.columns[1:].tolist(), title="Expectativas de Mercado (REM — BCRA)")
        estilizar_fig(fig_fb, titulo_x="Período (Mes/Año)", titulo_y="Valor esperado", dec_hover=2)
        st.plotly_chart(fig_fb, use_container_width=True)
    else:
        st.info("La base oficial del REM en bcra.gob.ar no respondió en esta consulta. Probá pulsar 'Actualizar datos' en unos minutos.")

with st.expander("¿Qué es el REM del BCRA y quiénes son el Top 10?"):
    st.markdown(
        "- **Relevamiento de Expectativas de Mercado (REM):** Encuesta mensual que realiza el BCRA entre las principales consultoras económicas, bancos locales e internacionales y centros de investigación de Argentina.\n"
        "- **Mediana vs. Promedio:** Se prioriza la **mediana** porque no se distorsiona si una consultora aislada proyecta un número extremo.\n"
        "- **Top 10:** Es el subconjunto de los diez participantes que obtuvieron el menor error de pronóstico en el pasado reciente para cada variable específica."
    )
