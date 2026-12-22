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
    _scrapear_links_excel, _parsear_fecha_fila_indec, _parsear_trimestre_celda,
    _trim_a_fecha, _ultimos_meses_sufijos, _extraer_fechas_trimestrales_horizontales,
    cargar_emae_oficial, cargar_emae_sectores_oficial, cargar_pbi_indec, cargar_ipc_general
)

st.header("Actividad Económica, Sectores y Mercado Laboral")
st.caption("Fuente oficial: INDEC — Cuentas Nacionales, Estadísticas de Producción y Encuesta Permanente de Hogares (EPH)")

f_ini, f_fin_limite = obtener_rango_fechas()


# ------------------------------------------------------------------
# EXTRACTORES ESPECÍFICOS DE ACTIVIDAD (ROBUSTOS: EXCEL INDEC + API)
# ------------------------------------------------------------------
def _parsear_excel_indice_mensual_indec(content, min_val=15):
    """Parser universal para Excel mensuales del INDEC (IPI Manufacturero, ISAC) con Original, Desest y Tendencia."""
    xls = pd.ExcelFile(io.BytesIO(content))
    for hoja in xls.sheet_names:
        hn = norm(hoja)
        if any(k in hn for k in ["nota", "glosario", "indice", "pondera", "cuadro 3", "cuadro 4", "insumo", "superficie"]):
            continue
        raw = pd.read_excel(xls, sheet_name=hoja, header=None)
        if raw.shape[0] < 15 or raw.shape[1] < 3:
            continue
        col_o, col_d, col_t = None, None, None
        for j in range(raw.shape[1]):
            hdr = " ".join(norm(raw.iloc[i, j]) for i in range(min(14, len(raw))) if pd.notna(raw.iloc[i, j]))
            if ("original" in hdr or "nivel general" in hdr) and "var" not in hdr and "desest" not in hdr and "tendencia" not in hdr and col_o is None:
                col_o = j
            elif "desestacionaliz" in hdr and "var" not in hdr and col_d is None:
                col_d = j
            elif "tendencia" in hdr and "var" not in hdr and col_t is None:
                col_t = j
        if col_o is None and col_d is None and raw.shape[1] >= 7:
            col_o, col_d, col_t = 2, 4, 6
        if col_o is None and col_d is None:
            continue

        filas, anio_act = [], None
        for i in range(len(raw)):
            dt, anio_act = _parsear_fecha_fila_indec(raw.iloc[i, 0], raw.iloc[i, 1] if raw.shape[1] > 1 else None, anio_act)
            if dt is None:
                continue
            vo = a_num_smart(pd.Series([raw.iloc[i, col_o]])).iloc[0] if col_o is not None else np.nan
            vd = a_num_smart(pd.Series([raw.iloc[i, col_d]])).iloc[0] if col_d is not None else np.nan
            vt = a_num_smart(pd.Series([raw.iloc[i, col_t]])).iloc[0] if col_t is not None else np.nan
            ref = vo if pd.notna(vo) else vd
            if pd.notna(ref) and ref > min_val:
                filas.append({
                    "fecha": dt,
                    "original": vo if pd.notna(vo) else vd,
                    "desest": vd if pd.notna(vd) else vo,
                    "tendencia": vt
                })
        if len(filas) >= 18:
            return pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
    return pd.DataFrame()


@st.cache_data(ttl=3600)
def cargar_ipi_manufacturero():
    """Descarga el IPI Manufacturero (Nivel General) desde Excel oficial del INDEC con respaldo en datos.gob.ar."""
    candidatos = []
    urls = [f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_ipi_manufacturero_{suf}.xls" for _, _, suf in _ultimos_meses_sufijos(8)]
    urls.append("https://www.indec.gob.ar/ftp/cuadros/economia/sh_ipi_manufacturero.xls")
    for u, _ in _scrapear_links_excel("https://www.indec.gob.ar/indec/web/Nivel4-Tema-3-6-14", ["ipi", "manufacturero"]):
        if u not in urls:
            urls.insert(0, u)

    for url in dict.fromkeys(urls):
        try:
            r = requests.get(url, headers=HEADERS, verify=False, timeout=25)
            if r.status_code == 200:
                df_p = _parsear_excel_indice_mensual_indec(r.content, min_val=30)
                if not df_p.empty:
                    candidatos.append(df_p)
                    break
        except Exception:
            continue

    # Respaldo API datos.gob.ar (búsqueda por serie)
    if not candidatos:
        try:
            r = requests.get(URL_SEARCH_DG, params={"q": "ipi manufacturero nivel general", "limit": 30}, headers=HEADERS, timeout=20)
            if r.status_code == 200:
                sids = {}
                for it in r.json().get("data", []):
                    fld = it.get("field") or {}
                    dn = norm(fld.get("description", ""))
                    if "nivel general" in dn and "var" not in dn and ("ipi" in dn or "industria" in dn):
                        fin = str(fld.get("time_index_end", ""))[:10]
                        if "desest" in dn and ("desest" not in sids or fin > sids["desest"][1]):
                            sids["desest"] = (fld.get("id"), fin)
                        elif "tendencia" in dn and ("tendencia" not in sids or fin > sids["tendencia"][1]):
                            sids["tendencia"] = (fld.get("id"), fin)
                        elif "desest" not in dn and "tendencia" not in dn and ("original" not in sids or fin > sids["original"][1]):
                            sids["original"] = (fld.get("id"), fin)
                if sids:
                    cols_k = list(sids.keys())
                    d_api = cargar_datos_gob(",".join(sids[k][0] for k in cols_k), start_date="2016-01-01")
                    d_api.columns = ["fecha"] + cols_k
                    if "original" not in d_api.columns and "desest" in d_api.columns:
                        d_api["original"] = d_api["desest"]
                    if "desest" not in d_api.columns and "original" in d_api.columns:
                        d_api["desest"] = d_api["original"]
                    if "tendencia" not in d_api.columns:
                        d_api["tendencia"] = np.nan
                    candidatos.append(d_api.dropna(subset=["original"]).reset_index(drop=True))
        except Exception:
            pass

    if not candidatos:
        return pd.DataFrame()
    mejor = max(candidatos, key=lambda d: d["fecha"].max())
    mejor["var_m_desest"] = mejor["desest"].pct_change(fill_method=None) * 100.0
    mejor["var_ia"] = mejor["original"].pct_change(12, fill_method=None) * 100.0
    return mejor


@st.cache_data(ttl=3600)
def cargar_isac_construccion():
    """Descarga el ISAC (Construcción) directo del Excel oficial del INDEC con respaldo en datos.gob.ar."""
    candidatos = []
    urls = [f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_isac_{suf}.xls" for _, _, suf in _ultimos_meses_sufijos(8)]
    urls += [
        f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_isac_{HOY.year}.xls",
        f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_isac_{HOY.year - 1}.xls",
    ]
    for pag in (
        "https://www.indec.gob.ar/indec/web/Nivel4-Tema-3-3-42",
        "https://www.indec.gob.ar/indec/web/Nivel4-Tema-3-3-43",
    ):
        for u, _ in _scrapear_links_excel(pag, ["isac", "sh_isac"]):
            if u not in urls:
                urls.insert(0, u)

    for url in dict.fromkeys(urls):
        try:
            r = requests.get(url, headers=HEADERS, verify=False, timeout=25)
            if r.status_code == 200:
                df_p = _parsear_excel_indice_mensual_indec(r.content, min_val=15)
                if not df_p.empty:
                    candidatos.append(df_p)
                    break
        except Exception:
            continue

    if not candidatos:
        try:
            r = requests.get(URL_SEARCH_DG, params={"q": "isac construccion nivel general", "limit": 30}, headers=HEADERS, timeout=20)
            if r.status_code == 200:
                sids = {}
                for it in r.json().get("data", []):
                    fld = it.get("field") or {}
                    dn = norm(fld.get("description", ""))
                    if ("isac" in dn or "construccion" in dn) and "var" not in dn and ("general" in dn or "serie" in dn or "indice" in dn):
                        fin = str(fld.get("time_index_end", ""))[:10]
                        if "desest" in dn and ("desest" not in sids or fin > sids["desest"][1]):
                            sids["desest"] = (fld.get("id"), fin)
                        elif "tendencia" in dn and ("tendencia" not in sids or fin > sids["tendencia"][1]):
                            sids["tendencia"] = (fld.get("id"), fin)
                        elif "desest" not in dn and "tendencia" not in dn and ("original" not in sids or fin > sids["original"][1]):
                            sids["original"] = (fld.get("id"), fin)
                if sids:
                    cols_k = list(sids.keys())
                    d_api = cargar_datos_gob(",".join(sids[k][0] for k in cols_k), start_date="2016-01-01")
                    d_api.columns = ["fecha"] + cols_k
                    if "original" not in d_api.columns and "desest" in d_api.columns:
                        d_api["original"] = d_api["desest"]
                    if "desest" not in d_api.columns and "original" in d_api.columns:
                        d_api["desest"] = d_api["original"]
                    if "tendencia" not in d_api.columns:
                        d_api["tendencia"] = np.nan
                    candidatos.append(d_api.dropna(subset=["original"]).reset_index(drop=True))
        except Exception:
            pass

    if not candidatos:
        return pd.DataFrame()
    mejor = max(candidatos, key=lambda d: d["fecha"].max())
    mejor["var_m_desest"] = mejor["desest"].pct_change(fill_method=None) * 100.0
    mejor["var_ia"] = mejor["original"].pct_change(12, fill_method=None) * 100.0
    return mejor


def _validar_identidad_eph(df):
    """Audita integridad estadística de EPH: Tasa de Actividad > Tasa de Empleo y TD ≈ (1 - TE/TA)*100."""
    req = {"Tasa de Actividad", "Tasa de Empleo", "Tasa de Desocupación"}
    if df.empty or not req.issubset(df.columns):
        return False
    d = df.dropna(subset=list(req))
    if len(d) < 4:
        return False
    ult = d.tail(4)
    if (ult["Tasa de Actividad"] <= ult["Tasa de Empleo"]).any():
        return False
    if (ult["Tasa de Actividad"] < 35).any() or (ult["Tasa de Actividad"] > 60).any():
        return False
    td_teor = (1.0 - ult["Tasa de Empleo"] / ult["Tasa de Actividad"]) * 100.0
    if (ult["Tasa de Desocupación"] - td_teor).abs().max() > 2.0:
        return False
    return True


def _parsear_excel_eph_indec(content):
    """Extrae Total 31 aglomerados urbanos desde cuadros_eph_informe_*.xls o cuadros_tasas_indicadores_eph_*.xls."""
    xls = pd.ExcelFile(io.BytesIO(content))
    for hoja in xls.sheet_names:
        raw = pd.read_excel(xls, sheet_name=hoja, header=None)
        if raw.shape[0] < 8 or raw.shape[1] < 4:
            continue
        enc = " ".join(norm(v) for v in raw.head(10).values.ravel() if pd.notna(v))
        if "31" not in enc and "aglomerados" not in enc:
            continue

        # Formato A: Horizontal (trimestres en columnas, tasas en filas)
        r_hdr, col_f = _extraer_fechas_trimestrales_horizontales(raw, max_rows=16)
        if col_f:
            filas_t = {}
            for i in range(r_hdr + 1, min(r_hdr + 40, len(raw))):
                lbl = " ".join(norm(raw.iloc[i, k]) for k in range(min(3, raw.shape[1])) if pd.notna(raw.iloc[i, k]))
                if "intervalo" in lbl or "poblacion" in lbl or "14 anos" in lbl:
                    continue
                if re.search(r"\bactividad\b", lbl) and "inact" not in lbl and "Tasa de Actividad" not in filas_t:
                    filas_t["Tasa de Actividad"] = i
                elif re.search(r"\bempleo\b", lbl) and "demandante" not in lbl and "formal" not in lbl and "informal" not in lbl and "Tasa de Empleo" not in filas_t:
                    filas_t["Tasa de Empleo"] = i
                elif "desocupacion" in lbl and "Tasa de Desocupación" not in filas_t:
                    filas_t["Tasa de Desocupación"] = i
                elif "subocupacion" in lbl and "demandante" not in lbl and "no demandante" not in lbl and "Tasa de Subocupación" not in filas_t:
                    filas_t["Tasa de Subocupación"] = i
            if {"Tasa de Actividad", "Tasa de Empleo", "Tasa de Desocupación"}.issubset(filas_t.keys()):
                rows = []
                for j, dt in sorted(col_f.items(), key=lambda kv: kv[1]):
                    item = {"fecha": dt}
                    for k, r_idx in filas_t.items():
                        item[k] = a_num_smart(pd.Series([raw.iloc[r_idx, j]])).iloc[0]
                    rows.append(item)
                d_h = pd.DataFrame(rows).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
                if _validar_identidad_eph(d_h):
                    return d_h

        # Formato B: Vertical (trimestres en filas, tasas en columnas)
        cols_t = {}
        for j in range(raw.shape[1]):
            hcol = " ".join(norm(raw.iloc[i, j]) for i in range(min(14, len(raw))) if pd.notna(raw.iloc[i, j]))
            if "actividad" in hcol and "inact" not in hcol and "Tasa de Actividad" not in cols_t:
                cols_t["Tasa de Actividad"] = j
            elif "empleo" in hcol and "demandante" not in hcol and "formal" not in hcol and "Tasa de Empleo" not in cols_t:
                cols_t["Tasa de Empleo"] = j
            elif "desocupacion" in hcol and "Tasa de Desocupación" not in cols_t:
                cols_t["Tasa de Desocupación"] = j
            elif "subocupacion" in hcol and "demandante" not in hcol and "Tasa de Subocupación" not in cols_t:
                cols_t["Tasa de Subocupación"] = j
        if {"Tasa de Actividad", "Tasa de Empleo", "Tasa de Desocupación"}.issubset(cols_t.keys()):
            rows, anio_act = [], None
            for i in range(3, len(raw)):
                c0, c1 = raw.iloc[i, 0], raw.iloc[i, 1] if raw.shape[1] > 1 else None
                my = re.search(r"\b(19\d{2}|20\d{2})\b", norm(c0))
                if my:
                    anio_act = int(my.group(1))
                q, yr = _parsear_trimestre_celda(c1 if pd.notna(c1) else c0)
                if q is None:
                    q, yr2 = _parsear_trimestre_celda(c0)
                    yr = yr or yr2
                yr = yr or anio_act
                if q is None or yr is None:
                    continue
                item = {"fecha": _trim_a_fecha(yr, q)}
                for k, c_idx in cols_t.items():
                    item[k] = a_num_smart(pd.Series([raw.iloc[i, c_idx]])).iloc[0]
                rows.append(item)
            if rows:
                d_v = pd.DataFrame(rows).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
                if _validar_identidad_eph(d_v):
                    return d_v
    return pd.DataFrame()


@st.cache_data(ttl=7200)
def cargar_eph_tasas():
    """Obtiene Tasa de Actividad, Empleo, Desocupación y Subocupación (Total 31 aglomerados urbanos — EPH INDEC)
    con validación matemática de identidad (TE < TA y TD ≈ 1 - TE/TA).
    """
    # Fuente 1: Excel oficiales del INDEC (serie continua desde T2 2016)
    for _, _, suf in _ultimos_meses_sufijos(15):
        for pref in ("cuadros_eph_informe", "cuadros_tasas_indicadores_eph"):
            try:
                u = f"https://www.indec.gob.ar/ftp/cuadros/sociedad/{pref}_{suf}.xls"
                r = requests.get(u, headers=HEADERS, verify=False, timeout=25)
                if r.status_code == 200:
                    d_eph = _parsear_excel_eph_indec(r.content)
                    if not d_eph.empty:
                        return d_eph
            except Exception:
                continue

    # Fuente 2: Respaldo en API datos.gob.ar filtrando estrictamente "total 31 aglomerados"
    try:
        series_buscadas = {}
        for etq, q, inc in [
            ("Tasa de Actividad", "tasa actividad total 31 aglomerados", ["actividad", "31"]),
            ("Tasa de Empleo", "tasa empleo total 31 aglomerados", ["empleo", "31"]),
            ("Tasa de Desocupación", "tasa desocupacion total 31 aglomerados", ["desocupacion", "31"]),
            ("Tasa de Subocupación", "tasa subocupacion total 31 aglomerados", ["subocupacion", "31"]),
        ]:
            r = requests.get(URL_SEARCH_DG, params={"q": q, "limit": 20}, headers=HEADERS, timeout=20)
            if r.status_code == 200:
                hits = []
                for it in r.json().get("data", []):
                    fld = it.get("field") or {}
                    dn = norm(fld.get("description", ""))
                    exc = ["varon", "mujer", "jefe", "joven", "interior", "gba", "cuyo", "noa", "nea", "patagonia", "pampeana", "demandante", "formal", "informal", "500"]
                    if all(k in dn for k in inc) and not any(e in dn for e in exc):
                        hits.append((fld.get("id"), str(fld.get("time_index_end", ""))[:10]))
                if hits:
                    hits.sort(key=lambda x: x[1], reverse=True)
                    series_buscadas[etq] = hits[0][0]
        if {"Tasa de Actividad", "Tasa de Empleo", "Tasa de Desocupación"}.issubset(series_buscadas.keys()):
            df_s = cargar_datos_gob(",".join(series_buscadas.values()), start_date="2016-04-01")
            df_s.columns = ["fecha"] + list(series_buscadas.keys())
            for c in list(series_buscadas.keys()):
                if df_s[c].dropna().median() < 1.0:
                    df_s[c] = df_s[c] * 100.0
            df_s = df_s.sort_values("fecha").reset_index(drop=True)
            if _validar_identidad_eph(df_s):
                return df_s
    except Exception:
        pass
    return pd.DataFrame()


@st.cache_data(ttl=7200)
def cargar_salarios_ripte():
    """Obtiene RIPTE desde datos.gob.ar."""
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
    "Construcción (ISAC)",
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
                    estilizar_fig(fig_em, titulo_y="% mensual", dec_hover=2, fuente="INDEC (EMAE)")
                    st.plotly_chart(fig_em, use_container_width=True)

                with col_e2:
                    fig_en = go.Figure()
                    fig_en.add_trace(go.Scatter(x=emae_f["fecha"], y=emae_f["desest"], name="Serie Desestacionalizada", mode="lines+markers", marker=dict(size=4), line=dict(color=AZUL, width=2.5)))
                    if "tendencia" in emae_f.columns and emae_f["tendencia"].notna().any():
                        fig_en.add_trace(go.Scatter(x=emae_f["fecha"], y=emae_f["tendencia"], name="Tendencia-Ciclo", line=dict(color=TERRACOTA, width=2.2, dash="dash")))
                    fig_en.update_layout(title="EMAE — Nivel de Actividad con Zoom (Base 2004 = 100)")
                    estilizar_fig(fig_en, titulo_y="Índice (2004=100)", zoom_y=True, dec_hover=2, fuente="INDEC (EMAE)")
                    st.plotly_chart(fig_en, use_container_width=True)

                # --- Desempeño sectorial multi-año (1 a 5 años atrás, siempre mismo mes) ---
                st.markdown("---")
                st.subheader("Desempeño Sectorial del EMAE (16 Ramas de Actividad)")
                df_sec = cargar_emae_sectores_oficial()

                if not df_sec.empty:
                    sec_cols = [
                        c for c in df_sec.columns
                        if c != "fecha" and not any(k in norm(c) for k in ["nivel_general", "desest", "tendencia", "emae_total", "indice_general"])
                    ]
                    df_sec_idx = df_sec.set_index("fecha")[sec_cols].sort_index()
                    fechas_validas = df_sec_idx[(df_sec_idx.index >= f_ini) & (df_sec_idx.index <= f_fin_limite)].index

                    if len(fechas_validas) > 0:
                        col_s1, col_s2 = st.columns([1.6, 1.4])
                        with col_s1:
                            mes_sel = st.selectbox(
                                "Seleccioná el mes de referencia:",
                                options=fechas_validas[::-1],
                                format_func=fmt_mes_es,
                                key="emae_mes_sec_v7"
                            )
                        with col_s2:
                            anios_atras = st.select_slider(
                                "Comparar contra igual mes de hace (años):",
                                options=[1, 2, 3, 4, 5],
                                value=1,
                                format_func=lambda x: f"{x} año atrás (i.a.)" if x == 1 else f"{x} años atrás (mismo mes)",
                                key="emae_horizonte_anios"
                            )

                        fecha_base = mes_sel - pd.DateOffset(years=anios_atras)
                        if fecha_base not in df_sec_idx.index:
                            st.warning(f"No hay datos sectoriales disponibles para {fmt_mes_es(fecha_base)}.")
                        else:
                            fila_act = df_sec_idx.loc[mes_sel].dropna()
                            fila_base = df_sec_idx.loc[fecha_base].reindex(fila_act.index)
                            var_comp = ((fila_act / fila_base) - 1.0) * 100.0

                            fecha_1y = mes_sel - pd.DateOffset(years=1)
                            var_1y = ((fila_act / df_sec_idx.loc[fecha_1y].reindex(fila_act.index)) - 1.0) * 100.0 if fecha_1y in df_sec_idx.index else pd.Series(np.nan, index=fila_act.index)

                            df_rank = pd.DataFrame({
                                "Sector": [c.replace("_", " ").capitalize() for c in fila_act.index],
                                "Indice_Act": fila_act.values,
                                "Indice_Base": fila_base.values,
                                "Var_Comp": var_comp.values,
                                "Var_1Y": var_1y.values,
                            }).dropna(subset=["Var_Comp"]).sort_values("Var_Comp")

                            etq_comp = "Interanual (1 año)" if anios_atras == 1 else f"vs. igual mes {anios_atras} años atrás ({fmt_mes_es(fecha_base)})"
                            fig_sec = go.Figure(go.Bar(
                                x=df_rank["Var_Comp"], y=df_rank["Sector"], orientation="h",
                                marker_color=[AZUL if v >= 0 else TERRACOTA for v in df_rank["Var_Comp"]],
                                text=df_rank["Var_Comp"].apply(lambda v: f"{fmt_ar(v, 1)}%"),
                                textposition="outside"
                            ))
                            fig_sec.add_vline(x=0, line_color=GRIS, line_width=1)
                            fig_sec.update_layout(title=f"Desempeño Sectorial EMAE — {fmt_mes_es(mes_sel)} {etq_comp} (%)")
                            estilizar_fig(fig_sec, titulo_x=f"% variación ({etq_comp})", horizontal=True, dec_hover=2, altura=540, fuente="INDEC (EMAE por rama)")
                            st.plotly_chart(fig_sec, use_container_width=True)

                            tbl_sec = df_rank.sort_values("Var_Comp", ascending=False).copy()
                            tbl_sec["Indice_Act"] = tbl_sec["Indice_Act"].round(2)
                            tbl_sec["Indice_Base"] = tbl_sec["Indice_Base"].round(2)
                            tbl_sec["Var_Comp"] = tbl_sec["Var_Comp"].round(2)
                            tbl_sec["Var_1Y"] = tbl_sec["Var_1Y"].round(2)
                            tbl_sec.columns = [
                                "Rama de Actividad",
                                f"Índice ({fmt_mes_es(mes_sel)})",
                                f"Índice ({fmt_mes_es(fecha_base)})",
                                f"Var. {fmt_mes_es(mes_sel)} vs. {fmt_mes_es(fecha_base)} (%)",
                                "Var. Interanual 1 año (%)"
                            ]
                            st.dataframe(tbl_sec, use_container_width=True, hide_index=True)

                            st.info(
                                "**Nota metodológica sobre estacionalidad:** El INDEC publica las 16 ramas del EMAE en **serie original** "
                                "(sin desestacionalizar). Comparar siempre contra el **mismo mes de años anteriores** (1, 2, 3, 4 o 5 años atrás) "
                                "elimina el sesgo estacional (cosechas, turismo, paradas de planta) y permite evaluar cambios estructurales reales."
                            )
    except Exception:
        st.error("No se pudieron cargar las series del EMAE en este momento.")

# ==================== SUBSECCIÓN 2: PBI Y DEMANDA AGREGADA ====================
with tab_pbi:
    try:
        df_pbi = cargar_pbi_indec()
        if df_pbi.empty:
            st.info("Las series oficiales de PBI y Demanda Agregada del INDEC no respondieron en esta consulta. Probá actualizar en unos minutos.")
        else:
            p_f = df_pbi[(df_pbi["fecha"] >= f_ini) & (df_pbi["fecha"] <= f_fin_limite)].copy()
            if p_f.empty:
                st.warning("No hay trimestres de PBI publicados para el período seleccionado.")
            else:
                ult_p = p_f.iloc[-1]
                k1, k2, k3, k4 = st.columns(4)
                k1.metric(
                    f"PBI Desest. ({ult_p['trimestre']})",
                    f"{fmt_ar(ult_p.get('pib_qq'), 1)}% t/t" if pd.notna(ult_p.get("pib_qq")) else "N/D",
                    delta="vs. trimestre anterior",
                    delta_color="off"
                )
                k2.metric(
                    f"PBI Interanual ({ult_p['trimestre']})",
                    f"{fmt_ar(ult_p.get('pib_ia'), 1)}% i.a." if pd.notna(ult_p.get("pib_ia")) else "N/D",
                    delta="vs. igual trim. año ant.",
                    delta_color="off"
                )
                k3.metric(
                    "Inversión (FBKF)",
                    f"{fmt_ar(ult_p.get('fbcf_ia'), 1)}% i.a." if pd.notna(ult_p.get("fbcf_ia")) else "N/D",
                    delta=f"{fmt_ar(ult_p.get('fbcf_qq'), 1)}% t/t desest." if pd.notna(ult_p.get("fbcf_qq")) else None,
                    delta_color="off"
                )
                k4.metric(
                    "Tasa de Inversión (FBKF / PBI)",
                    f"{fmt_ar(ult_p.get('fbcf_pct_pbi'), 1)}%" if pd.notna(ult_p.get("fbcf_pct_pbi")) else "N/D"
                )

                # Fila 1: Barras verticales PBI Desestacionalizado (t/t) e Interanual (i.a.)
                col_p1, col_p2 = st.columns(2)
                with col_p1:
                    if "pib_qq" in p_f.columns and p_f["pib_qq"].notna().any():
                        d_qq = p_f.dropna(subset=["pib_qq"])
                        fig_pqq = go.Figure(go.Bar(
                            x=d_qq["fecha"], y=d_qq["pib_qq"],
                            name="Var. Desestacionalizada (% t/t)",
                            marker_color=[AZUL if v >= 0 else TERRACOTA for v in d_qq["pib_qq"]],
                            text=d_qq["pib_qq"].apply(lambda v: f"{fmt_ar(v, 1)}%"),
                            textposition="outside"
                        ))
                        fig_pqq.add_hline(y=0, line_color=GRIS, line_width=1)
                        fig_pqq.update_layout(title="PBI Real — Variación Desestacionalizada vs. Trimestre Anterior (% t/t)")
                        estilizar_fig(fig_pqq, titulo_y="% t/t", es_trimestral=True, dec_hover=2, fuente="INDEC (Cuentas Nacionales)")
                        st.plotly_chart(fig_pqq, use_container_width=True)

                with col_p2:
                    if "pib_ia" in p_f.columns and p_f["pib_ia"].notna().any():
                        d_ia = p_f.dropna(subset=["pib_ia"])
                        fig_pia = go.Figure(go.Bar(
                            x=d_ia["fecha"], y=d_ia["pib_ia"],
                            name="Var. Interanual (% i.a.)",
                            marker_color=[MARINO if v >= 0 else TERRACOTA for v in d_ia["pib_ia"]],
                            text=d_ia["pib_ia"].apply(lambda v: f"{fmt_ar(v, 1)}%"),
                            textposition="outside"
                        ))
                        fig_pia.add_hline(y=0, line_color=GRIS, line_width=1)
                        fig_pia.update_layout(title="PBI Real — Variación Interanual (% i.a.)")
                        estilizar_fig(fig_pia, titulo_y="% i.a.", es_trimestral=True, dec_hover=2, fuente="INDEC (Cuentas Nacionales)")
                        st.plotly_chart(fig_pia, use_container_width=True)

                # Fila 2: Gráfico de líneas PBI Original, Tendencia-Ciclo y Desestacionalizado
                st.markdown("---")
                fig_pbi_niv = go.Figure()
                if "pib_orig" in p_f.columns and p_f["pib_orig"].notna().any():
                    fig_pbi_niv.add_trace(
