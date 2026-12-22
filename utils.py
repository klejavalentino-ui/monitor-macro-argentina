import io
import re
import datetime
import unicodedata
from urllib.parse import urljoin

import streamlit as st
import pandas as pd
import numpy as np
import requests
import urllib3
from bs4 import BeautifulSoup

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
BASE_BCRA = "https://api.bcra.gob.ar/estadisticas/v4.0/monetarias"
URL_SERIES_DG = "https://apis.datos.gob.ar/series/api/series/"
URL_SEARCH_DG = "https://apis.datos.gob.ar/series/api/search/"
HOY = datetime.date.today()
HOY_STR = HOY.strftime("%Y-%m-%d")

# Paleta editorial sobria
AZUL = "#2B5B6C"
MARINO = "#1D3557"
TERRACOTA = "#C85A32"
OCRE = "#D97724"
VERDE = "#2A9D8F"
GRIS = "#64748B"
BORDO = "#8B2635"

MESES_ES = {
    1: "Ene", 2: "Feb", 3: "Mar", 4: "Abr", 5: "May", 6: "Jun",
    7: "Jul", 8: "Ago", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dic"
}

# ------------------------------------------------------------------
# FORMATO, NORMALIZACIÓN Y FILTRO GLOBAL COMPARTIDO
# ------------------------------------------------------------------
def norm(txt):
    if pd.isna(txt):
        return ""
    s = unicodedata.normalize("NFKD", str(txt)).encode("ascii", "ignore").decode("ascii")
    return " ".join(s.lower().strip().split())

def fmt_ar(val, dec=1):
    if pd.isna(val):
        return "—"
    return f"{val:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")

def fmt_mes_es(dt):
    if pd.isna(dt):
        return "—"
    ts = pd.Timestamp(dt)
    return f"{MESES_ES[ts.month]} {ts.year}"

def fmt_trim_es(dt):
    if pd.isna(dt):
        return "—"
    ts = pd.Timestamp(dt)
    return f"T{(ts.month - 1) // 3 + 1} {ts.year}"

def a_num_smart(serie):
    def _conv(v):
        if pd.isna(v):
            return np.nan
        if isinstance(v, (int, float, np.number)):
            return float(v)
        s = str(v).strip().replace("%", "").replace("$", "").replace(" ", "")
        if not s or s.lower() in {"na", "nan", "none", "...", "-", "s/d"}:
            return np.nan
        if "," in s and "." in s:
            if s.rfind(",") > s.rfind("."):
                s = s.replace(".", "").replace(",", ".")
            else:
                s = s.replace(",", "")
        elif "," in s:
            s = s.replace(",", ".")
        try:
            return float(s)
        except Exception:
            return np.nan
    return serie.apply(_conv)

def obtener_rango_fechas():
    """Devuelve el rango (inicio, fin) elegido en la barra lateral global."""
    f_ini = st.session_state.get("f_ini", pd.Timestamp(2024, 1, 1))
    f_fin = st.session_state.get("f_fin_limite", pd.Timestamp(HOY.year, HOY.month, 1) + pd.offsets.MonthEnd(0))
    return f_ini, f_fin

def buscar_columna(df, incluir, excluir=None):
    """Devuelve el primer nombre de columna que contenga todos los patrones de 'incluir'."""
    for c in df.columns[1:]:
        cn = norm(c)
        if all(re.search(p, cn) for p in incluir):
            if not excluir or not any(re.search(e, cn) for e in excluir):
                return c
    return None

# ------------------------------------------------------------------
# CONECTORES OFICIALES CON CACHÉ (DATOS.GOB.AR, INDEC, BCRA, MECON)
# ------------------------------------------------------------------
@st.cache_data(ttl=3600)
def cargar_datos_gob(ids_str, start_date="2016-12-01"):
    params = {"ids": ids_str, "start_date": start_date, "limit": 1000, "format": "csv"}
    r = requests.get(URL_SERIES_DG, params=params, headers=HEADERS, timeout=35)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text), parse_dates=[0])
    col_f = df.columns[0]
    df[col_f] = pd.to_datetime(df[col_f], errors="coerce")
    for c in df.columns[1:]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna(subset=[col_f]).sort_values(col_f).reset_index(drop=True)

@st.cache_data(ttl=7200)
def buscar_series_dg(query, limit=30):
    r = requests.get(URL_SEARCH_DG, params={"q": query, "limit": limit}, headers=HEADERS, timeout=25)
    r.raise_for_status()
    filas = []
    for it in r.json().get("data", []):
        fld = it.get("field") or {}
        filas.append({
            "id": fld.get("id", ""),
            "frecuencia": fld.get("frequency", ""),
            "fin": str(fld.get("time_index_end", ""))[:10],
            "descripcion": fld.get("description", ""),
            "desc_norm": norm(fld.get("description", "")),
        })
    return pd.DataFrame(filas)

def _leer_csv_desde_url(url_csv):
    r = requests.get(url_csv, headers=HEADERS, timeout=40)
    r.raise_for_status()
    try:
        txt = r.content.decode("utf-8")
    except UnicodeDecodeError:
        txt = r.content.decode("latin-1", errors="replace")
    primera = txt.splitlines()[0] if txt else ""
    sep = ";" if primera.count(";") > primera.count(",") else ","
    df = pd.read_csv(io.StringIO(txt), sep=sep)
    if df.empty or df.shape[1] < 2:
        return pd.DataFrame()
    col_f = df.columns[0]
    df[col_f] = pd.to_datetime(df[col_f], errors="coerce")
    df = df.dropna(subset=[col_f]).sort_values(col_f).reset_index(drop=True)
    for c in df.columns[1:]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df

@st.cache_data(ttl=7200)
def obtener_csv_ckan_inteligente(slugs, query_busqueda="", palabras_recurso=None, excluir_recurso=None, min_cols=3):
    """Prueba slugs conocidos en datos.gob.ar y, si cambian, busca automáticamente el CSV más completo."""
    recursos_cand = []

    for slug in (slugs or []):
        try:
            r = requests.get(f"https://datos.gob.ar/api/3/action/package_show?id={slug}", headers=HEADERS, timeout=20)
            if r.status_code == 200 and r.json().get("success"):
                for res in r.json().get("result", {}).get("resources", []):
                    if str(res.get("format", "")).upper() == "CSV" and res.get("url"):
                        recursos_cand.append(res)
        except Exception:
            continue

    if not recursos_cand and query_busqueda:
        try:
            r = requests.get(
                "https://datos.gob.ar/api/3/action/package_search",
                params={"q": query_busqueda, "rows": 6},
                headers=HEADERS,
                timeout=25
            )
            if r.status_code == 200 and r.json().get("success"):
                for pkg in r.json().get("result", {}).get("results", []):
                    for res in pkg.get("resources", []):
                        if str(res.get("format", "")).upper() == "CSV" and res.get("url"):
                            recursos_cand.append(res)
        except Exception:
            pass

    def _puntaje(res):
        txt = norm(f"{res.get('name', '')} {res.get('description', '')} {res.get('url', '')}")
        pts = 0
        for p in (palabras_recurso or []):
            if norm(p) in txt:
                pts += 5
        for e in (excluir_recurso or []):
            if norm(e) in txt:
                pts -= 8
        return pts

    recursos_ord = sorted(recursos_cand, key=_puntaje, reverse=True)
    vistos = set()
    for res in recursos_ord[:8]:
        u = res.get("url")
        if not u or u in vistos:
            continue
        vistos.add(u)
        try:
            df = _leer_csv_desde_url(u)
            if not df.empty and df.shape[1] >= min_cols and len(df) >= 12:
                return df
        except Exception:
            continue
    return pd.DataFrame()

@st.cache_data(ttl=3600)
def cargar_ipc_indec_completo():
    url = "https://www.indec.gob.ar/ftp/cuadros/economia/serie_ipc_divisiones.csv"
    r = requests.get(url, headers=HEADERS, verify=False, timeout=35)
    r.raise_for_status()
    texto = r.content.decode("latin-1", errors="replace")
    sep = ";" if texto.splitlines()[0].count(";") >= 3 else ","
    df = pd.read_csv(io.StringIO(texto), sep=sep, dtype=str)
    df.columns = [norm(c) for c in df.columns]

    col_desc = next((c for c in df.columns if "descrip" in c), df.columns[1])
    col_reg = next((c for c in df.columns if "region" in c), None)
    col_per = next((c for c in df.columns if "period" in c or "fecha" in c), df.columns[-1])
    col_ind = next((c for c in df.columns if "indice" in c), None)
    col_vm = next((c for c in df.columns if "v_m" in c or "mensual" in c), None)
    col_via = next((c for c in df.columns if "v_i_a" in c or "interanual" in c), None)

    if col_reg:
        df = df[df[col_reg].apply(norm) == "nacional"].copy()

    per_str = df[col_per].astype(str).str.strip().str.replace(r"[^0-9]", "", regex=True)
    df["fecha"] = pd.to_datetime(per_str.str[:6] + "01", format="%Y%m%d", errors="coerce")
    df["descripcion"] = df[col_desc].astype(str).str.strip()
    df["desc_norm"] = df["descripcion"].apply(norm)
    df["indice"] = a_num_smart(df[col_ind]) if col_ind else np.nan
    df["var_mensual"] = a_num_smart(df[col_vm]) if col_vm else np.nan
    df["var_interanual"] = a_num_smart(df[col_via]) if col_via else np.nan
    return df.dropna(subset=["fecha"]).sort_values("fecha").reset_index(drop=True)

@st.cache_data(ttl=3600)
def cargar_ipc_general():
    """Devuelve (df_ipc_ng, df_ipc_raw) con respaldo automático en datos.gob.ar."""
    try:
        df_raw = cargar_ipc_indec_completo()
        df_ng = df_raw[df_raw["desc_norm"] == "nivel general"].sort_values("fecha").copy()
        if df_ng["var_mensual"].isna().all() and not df_ng["indice"].isna().all():
            df_ng["var_mensual"] = df_ng["indice"].pct_change(fill_method=None) * 100
            df_ng["var_interanual"] = df_ng["indice"].pct_change(12, fill_method=None) * 100
        df_ng["mm3"] = df_ng["var_mensual"].rolling(3).mean()
        return df_ng.reset_index(drop=True), df_raw
    except Exception:
        try:
            df_ng = cargar_datos_gob("145.3_INGNACNAL_DICI_M_15", start_date="2016-12-01")
            df_ng.columns = ["fecha", "indice"]
            df_ng["var_mensual"] = df_ng["indice"].pct_change(fill_method=None) * 100
            df_ng["var_interanual"] = df_ng["indice"].pct_change(12, fill_method=None) * 100
            df_ng["mm3"] = df_ng["var_mensual"].rolling(3).mean()
            return df_ng.reset_index(drop=True), pd.DataFrame()
        except Exception:
            return pd.DataFrame(), pd.DataFrame()

@st.cache_data(ttl=3600)
def cargar_ipim_mayorista():
    try:
        url = "https://www.indec.gob.ar/ftp/cuadros/economia/series_sipm_dic2015.xls"
        r = requests.get(url, headers=HEADERS, verify=False, timeout=35)
        r.raise_for_status()
        xls = pd.ExcelFile(io.BytesIO(r.content))
        hoja = next((s for s in xls.sheet_names if "ipim" in norm(s)), xls.sheet_names[0])
        raw = pd.read_excel(xls, sheet_name=hoja, header=None)

        col_ng = None
        for _, row in raw.head(25).iterrows():
            for j, val in enumerate(row):
                if "nivel general" in norm(val):
                    col_ng = j
                    break
            if col_ng is not None:
                break

        if col_ng is not None:
            fechas, valores = [], []
            anio_actual = None
            mes_map = {
                "ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
                "jul": 7, "ago": 8, "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12
            }
            for _, row in raw.iterrows():
                c0, c1 = row.iloc[0], row.iloc[1] if len(row) > 1 else None
                val_ng = row.iloc[col_ng]
                dt = None
                if isinstance(c0, (datetime.datetime, pd.Timestamp)):
                    dt = pd.Timestamp(c0.year, c0.month, 1)
                elif isinstance(c1, (datetime.datetime, pd.Timestamp)):
                    dt = pd.Timestamp(c1.year, c1.month, 1)
                else:
                    s0 = norm(c0)
                    m_anio = re.search(r"(20\d{2})", s0)
                    if m_anio:
                        anio_actual = int(m_anio.group(1))
                    s_mes = norm(c1) if pd.notna(c1) else s0
                    for pref, m_num in mes_map.items():
                        if pref in s_mes and anio_actual:
                            dt = pd.Timestamp(anio_actual, m_num, 1)
                            break
                num_v = a_num_smart(pd.Series([val_ng])).iloc[0]
                if dt is not None and pd.notna(num_v) and num_v > 50:
                    fechas.append(dt)
                    valores.append(num_v)

            if len(fechas) > 24:
                df_ipim = pd.DataFrame({"fecha": fechas, "ipim": valores}).drop_duplicates("fecha").sort_values("fecha")
                df_ipim["var_mensual"] = df_ipim["ipim"].pct_change(fill_method=None) * 100
                df_ipim["var_interanual"] = df_ipim["ipim"].pct_change(12, fill_method=None) * 100
                return df_ipim.reset_index(drop=True)
    except Exception:
        pass

    df_ck = obtener_csv_ckan_inteligente(
        ["sspm-indice-precios-internos-al-por-mayor-ipim-dic-2015-100"],
        "indice precios internos al por mayor ipim",
        palabras_recurso=["ipim", "mensual"],
        min_cols=2
    )
    if not df_ck.empty:
        col_f = df_ck.columns[0]
        col_ng = buscar_columna(df_ck, ["nivel_general|nivel general"]) or df_ck.columns[1]
        df_ipim = df_ck[[col_f, col_ng]].dropna().copy()
        df_ipim.columns = ["fecha", "ipim"]
        df_ipim["var_mensual"] = df_ipim["ipim"].pct_change(fill_method=None) * 100
        df_ipim["var_interanual"] = df_ipim["ipim"].pct_change(12, fill_method=None) * 100
        return df_ipim.reset_index(drop=True)
    return pd.DataFrame()

@st.cache_data(ttl=7200)
def cargar_catalogo_bcra():
    catalogo, offset, limit = [], 0, 1000
    while True:
        r = requests.get(f"{BASE_BCRA}?limit={limit}&offset={offset}", headers=HEADERS, verify=False, timeout=25)
        r.raise_for_status()
        js = r.json()
        bloque = js.get("results", [])
        if not bloque:
            break
        catalogo.extend(bloque)
        total = (js.get("metadata", {}).get("resultset", {}) or {}).get("count", 0)
        offset += len(bloque)
        if offset >= total:
            break
    df = pd.DataFrame(catalogo)
    df["_d"] = df["descripcion"].apply(norm)
    df["_cat"] = df["categoria"].apply(norm) if "categoria" in df.columns else ""
    df["_ult_dt"] = pd.to_datetime(df["ultFechaInformada"], errors="coerce") if "ultFechaInformada" in df.columns else pd.NaT
    return df

def buscar_id_bcra(cat, incluir, excluir=None, moneda=None, categoria=None, solo_diaria=False):
    if cat.empty:
        return None, None
    mask = pd.Series(True, index=cat.index)
    for pat in incluir:
        mask &= cat["_d"].str.contains(pat, na=False, regex=True)
    if excluir:
        for pat in excluir:
            mask &= ~cat["_d"].str.contains(pat, na=False, regex=True)
    if moneda and "moneda" in cat.columns:
        mask &= cat["moneda"].astype(str).str.upper().str.contains(moneda.upper(), na=False)
    if categoria:
        mask &= cat["_cat"].str.contains(norm(categoria), na=False)
    if solo_diaria and "periodicidad" in cat.columns:
        mask &= cat["periodicidad"].astype(str).str.upper().eq("D")
    cand = cat[mask].sort_values("_ult_dt", ascending=False)
    if cand.empty:
        return None, None
    row = cand.iloc[0]
    return int(row["idVariable"]), row.to_dict()

@st.cache_data(ttl=3600)
def cargar_bcra_serie(id_var, desde="2020-01-01", hasta=HOY_STR):
    url = f"{BASE_BCRA}/{id_var}?desde={desde}&hasta={hasta}&limit=3000"
    r = requests.get(url, headers=HEADERS, verify=False, timeout=25)
    r.raise_for_status()
    res = r.json().get("results", [])
    if not res:
        return pd.DataFrame(columns=["fecha", "valor"])
    df = pd.DataFrame(res[0].get("detalle", []))
    if df.empty:
        return pd.DataFrame(columns=["fecha", "valor"])
    df["fecha"] = pd.to_datetime(df["fecha"], errors="coerce")
    df["valor"] = pd.to_numeric(df["valor"], errors="coerce")
    return df.dropna(subset=["fecha", "valor"]).sort_values("fecha").reset_index(drop=True)

@st.cache_data(ttl=3600)
def cargar_tc_mayorista():
    try:
        cat = cargar_catalogo_bcra()
        id_tc, _ = buscar_id_bcra(cat, ["3500|mayorista"], solo_diaria=True)
        df_tc = cargar_bcra_serie(id_tc or 5, desde="2020-01-01")
        ult_tc = float(df_tc.iloc[-1]["valor"]) if not df_tc.empty else 1100.0
        return df_tc, ult_tc
    except Exception:
        return pd.DataFrame(columns=["fecha", "valor"]), 1100.0

@st.cache_data(ttl=7200)
def cargar_balance_bcra_oficial():
    return obtener_csv_ckan_inteligente(
        ["sspm-activos-pasivos-banco-central-republica-argentina"],
        "activos pasivos banco central republica argentina",
        palabras_recurso=["mensual", "activos"],
        min_cols=4
    )

@st.cache_data(ttl=7200)
def cargar_deuda_mecon_oficial():
    urls_paginas = [
        "https://www.argentina.gob.ar/economia/finanzas/datos-mensuales",
        "https://www.argentina.gob.ar/economia/finanzas/datos-mensuales-de-la-deuda/informes-mensuales",
    ]
    enlaces = []
    for pag in urls_paginas:
        try:
            r = requests.get(pag, headers=HEADERS, timeout=25)
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a["href"].strip()
                if ".xlsx" in href.lower() or ".xls" in href.lower():
                    enlaces.append(urljoin(pag, href))
        except Exception:
            continue

    resultado = {"vencimientos": pd.DataFrame(), "stock_moneda": pd.DataFrame(), "url_fuente": None}
    meses_pat = r"(ene|feb|mar|abr|may|jun|jul|ago|sep|oct|nov|dic|202\d|203\d)"

    for url_x in dict.fromkeys(enlaces):
        try:
            rx = requests.get(url_x, headers=HEADERS, timeout=35)
            if rx.status_code != 200:
                continue
            xls = pd.ExcelFile(io.BytesIO(rx.content))
            for hoja in xls.sheet_names:
                raw = pd.read_excel(xls, sheet_name=hoja, header=None)
                if raw.shape[0] < 5 or raw.shape[1] < 3:
                    continue
                texto = " ".join(norm(x) for x in raw.head(25).values.ravel() if pd.notna(x))
                if not (("pesos" in texto or "moneda nacional" in texto or "moneda local" in texto)
                        and ("dolar" in texto or "extranjera" in texto or "usd" in texto)):
                    continue

                hdr_idx, p_idx, u_idx = None, None, None
                for i in range(min(25, len(raw))):
                    vals = [norm(v) for v in raw.iloc[i].tolist()]
                    p_c = next((j for j, v in enumerate(vals) if ("pesos" in v or "moneda nacional" in v or "moneda local" in v) and "total" not in v), None)
                    u_c = next((j for j, v in enumerate(vals) if ("dolar" in v or "moneda extranjera" in v or "usd" in v) and "total" not in v), None)
                    if p_c is not None and u_c is not None:
                        hdr_idx, p_idx, u_idx = i, p_c, u_c
                        break
                if hdr_idx is None:
                    continue

                if resultado["vencimientos"].empty and ("vencim" in texto or "perfil" in texto or "servicios" in texto):
                    filas = []
                    for i in range(hdr_idx + 1, min(hdr_idx + 40, len(raw))):
                        lbl = str(raw.iloc[i, 0]).strip() if pd.notna(raw.iloc[i, 0]) else ""
                        if not lbl and pd.notna(raw.iloc[i, 1]):
                            lbl = str(raw.iloc[i, 1]).strip()
                        nlbl = norm(lbl)
                        if not nlbl or any(k in nlbl for k in ["total", "fuente", "nota"]):
                            continue
                        if re.search(meses_pat, nlbl):
                            vp = a_num_smart(pd.Series([raw.iloc[i, p_idx]])).iloc[0]
                            vu = a_num_smart(pd.Series([raw.iloc[i, u_idx]])).iloc[0]
                            if pd.notna(vp) or pd.notna(vu):
                                filas.append({
                                    "Periodo": lbl[:15],
                                    "Pesos_USD_M": 0.0 if pd.isna(vp) else float(vp),
                                    "Dolares_USD_M": 0.0 if pd.isna(vu) else float(vu),
                                })
                    if len(filas) >= 3:
                        resultado["vencimientos"] = pd.DataFrame(filas)
                        resultado["url_fuente"] = url_x

                if resultado["stock_moneda"].empty:
                    filas_s = []
                    for k in range(hdr_idx + 1, len(raw)):
                        dt = pd.to_datetime(raw.iloc[k, 0], errors="coerce")
                        if pd.notna(dt):
                            vp = a_num_smart(pd.Series([raw.iloc[k, p_idx]])).iloc[0]
                            vu = a_num_smart(pd.Series([raw.iloc[k, u_idx]])).iloc[0]
                            if pd.notna(vp) and pd.notna(vu):
                                filas_s.append({"fecha": dt, "Pesos_USD_M": float(vp), "Dolares_USD_M": float(vu)})
                    if len(filas_s) >= 6:
                        resultado["stock_moneda"] = pd.DataFrame(filas_s).sort_values("fecha").reset_index(drop=True)
                        if not resultado["url_fuente"]:
                            resultado["url_fuente"] = url_x

            if not resultado["vencimientos"].empty and not resultado["stock_moneda"].empty:
                break
        except Exception:
            continue

    return resultado
