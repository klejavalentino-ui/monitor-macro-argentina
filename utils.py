import io
import re
import datetime
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin

import streamlit as st
import pandas as pd
import numpy as np
import requests
from requests.adapters import HTTPAdapter
import urllib3
from bs4 import BeautifulSoup

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
BASE_BCRA = "https://api.bcra.gob.ar/estadisticas/v4.0/monetarias"
URL_SERIES_DG = "https://apis.datos.gob.ar/series/api/series/"
URL_SEARCH_DG = "https://apis.datos.gob.ar/series/api/search/"
URL_SIPM_INDEC = "https://www.indec.gob.ar/ftp/cuadros/economia/series_sipm_dic2015.xls"
URL_IPC_CAT_173 = "https://infra.datos.gob.ar/catalog/sspm/dataset/173/distribution/173.1/download/ipc-categorias-tasas-variacionmensual-basedic-2016.csv"
URL_IMIG_MENSUAL = "https://infra.datos.gob.ar/catalog/sspm/dataset/452/distribution/452.3/download/imig-mensual.csv"
URL_FINANZAS_MENSUAL = "https://www.argentina.gob.ar/economia/finanzas/datos-mensuales"

# TTLs de caché diferenciados por frecuencia de publicación oficial
TTL_DIARIO = 14400       # 4 horas (BCRA diario: TC, Reservas, Tasas, BM, ITCRM)
TTL_MENSUAL = 43200      # 12 horas (INDEC/MECON mensual: IPC, EMAE, ICA, IMIG, Deuda, Balance)
TTL_TRIMESTRAL = 86400   # 24 horas (Trimestral/Anual: PBI, Balanza de Pagos, Países, Volúmenes, EPH)

# Sesión HTTP compartida con Keep-Alive y pool de conexiones para acelerar descargas
SESSION = requests.Session()
SESSION.headers.update(HEADERS)
_adapter = HTTPAdapter(pool_connections=16, pool_maxsize=16)
SESSION.mount("https://", _adapter)
SESSION.mount("http://", _adapter)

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
TEAL_OSCURO = "#0F766E"
CELESTE = "#5B8FA8"

MESES_ES = {
    1: "Ene", 2: "Feb", 3: "Mar", 4: "Abr", 5: "May", 6: "Jun",
    7: "Jul", 8: "Ago", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dic"
}
MES_PREFIX_MAP = {
    "ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
    "jul": 7, "ago": 8, "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12
}

# ------------------------------------------------------------------
# 1. FORMATO, NORMALIZACIÓN Y ESTANDARIZACIÓN VISUAL CON AUTORÍA
# ------------------------------------------------------------------
def norm(txt):
    if pd.isna(txt):
        return ""
    s = unicodedata.normalize("NFKD", str(txt)).encode("ascii", "ignore").decode("ascii")
    return " ".join(s.lower().strip().split())

def fmt_ar(val, dec=1):
    if pd.isna(val):
        return "—"
    v = float(val)
    if abs(v) < (0.5 * (10 ** (-dec))):
        v = 0.0
    return f"{v:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")

def fmt_mes_es(dt):
    if pd.isna(dt):
        return "—"
    ts = pd.Timestamp(dt)
    return f"{MESES_ES[ts.month]} {ts.year}"

def fmt_mes_corto(dt):
    if pd.isna(dt):
        return "—"
    ts = pd.Timestamp(dt)
    return f"{MESES_ES[ts.month]} {str(ts.year)[2:]}"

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
        s = str(v).strip().replace("%", "").replace("$", "").replace("*", "").replace(" ", "")
        if not s or s.lower() in {"na", "nan", "none", "...", "-", "s/d", "///"}:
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
    f_ini = st.session_state.get("f_ini", pd.Timestamp(2024, 1, 1))
    f_fin = st.session_state.get("f_fin_limite", pd.Timestamp(HOY.year, HOY.month, 1) + pd.offsets.MonthEnd(0))
    return f_ini, f_fin

def buscar_columna(df, incluir, excluir=None):
    for c in df.columns[1:]:
        cn = norm(c)
        if all(re.search(p, cn) for p in incluir):
            if not excluir or not any(re.search(e, cn) for e in excluir):
                return c
    return None

def _parsear_celda_fecha_excel(v):
    if pd.isna(v):
        return None
    if isinstance(v, (datetime.datetime, pd.Timestamp)):
        return pd.Timestamp(v.year, v.month, 1) if 1990 <= v.year <= 2035 else None
    if isinstance(v, (int, float, np.number)):
        fv = float(v)
        if 35000 <= fv <= 58000:
            try:
                dt = pd.to_datetime(fv, unit="D", origin="1899-12-30")
                if 1995 <= dt.year <= 2035:
                    return pd.Timestamp(dt.year, dt.month, 1)
            except Exception:
                pass
        return None
    sv = norm(str(v).replace("*", ""))
    m_my = re.search(r"\b([a-z]{3})[a-z]*[.\-/\s]+(\d{2,4})\b", sv)
    if m_my and m_my.group(1) in MES_PREFIX_MAP:
        yr = int(m_my.group(2))
        yr = yr + 2000 if yr < 100 else yr
        if 1995 <= yr <= 2035:
            return pd.Timestamp(yr, MES_PREFIX_MAP[m_my.group(1)], 1)
    m_iso = re.match(r"^(20\d{2}|19\d{2})[-/](\d{1,2})", sv)
    if m_iso:
        return pd.Timestamp(int(m_iso.group(1)), int(m_iso.group(2)), 1)
    return None

def estilizar_fig(
    fig,
    titulo_x=None,
    titulo_y=None,
    es_fecha=True,
    es_diaria=False,
    horizontal=False,
    zoom_y=False,
    dec_hover=2,
    sufijo_y="",
    altura=None,
    fuente="INDEC / BCRA / MECON"
):
    """Estandarización visual global con marca de autoría de Valentino Kleja al pie de cada gráfico."""
    fmt_num = f",.{dec_hover}f"
    t_margin, b_margin = 55, 94
    layout_upd = {
        "hovermode": "y unified" if horizontal else "x unified",
        "margin": dict(t=t_margin, b=b_margin, l=50, r=25),
    }
    if altura:
        layout_upd["height"] = altura

    for tr in fig.data:
        if getattr(tr, "type", "") == "pie":
            continue
        if horizontal:
            if not getattr(tr, "hovertemplate", None):
                tr.hovertemplate = f"%{{x:{fmt_num}}}{sufijo_y}<extra></extra>"
        else:
            tr.hovertemplate = None
            if not getattr(tr, "name", None):
                tr.name = titulo_y or "Valor"

    if horizontal:
        layout_upd["xaxis"] = dict(hoverformat=fmt_num, ticksuffix=sufijo_y)
        if titulo_x:
            layout_upd["xaxis"]["title"] = titulo_x
    else:
        if es_fecha and not es_diaria:
            fechas_mes = []
            for tr in fig.data:
                xs = getattr(tr, "x", None)
                if xs is not None:
                    for x in xs:
                        dt = pd.to_datetime(x, errors="coerce")
                        if pd.notna(dt):
                            fechas_mes.append(pd.Timestamp(dt.year, dt.month, 1))
            if len(set(fechas_mes)) >= 2:
                fechas_ord = sorted(set(fechas_mes))
                master_labels = [fmt_mes_corto(d) for d in fechas_ord]
                for tr in fig.data:
                    xs = getattr(tr, "x", None)
                    if xs is not None:
                        tr.x = [
                            fmt_mes_corto(pd.to_datetime(x, errors="coerce"))
                            if pd.notna(pd.to_datetime(x, errors="coerce")) else x
                            for x in xs
                        ]
                paso = 2 if len(master_labels) <= 42 else (3 if len(master_labels) <= 66 else 4)
                tick_labels = master_labels[::paso]
                layout_upd["xaxis"] = dict(
                    title=None,
                    type="category",
                    categoryorder="array",
                    categoryarray=master_labels,
                    tickmode="array",
                    tickvals=tick_labels,
                    ticktext=tick_labels,
                )
            else:
                layout_upd["xaxis"] = dict(title=None)
        elif es_fecha and es_diaria:
            fechas_d = []
            for tr in fig.data:
                xs = getattr(tr, "x", None)
                if xs is not None:
                    for x in xs:
                        dt = pd.to_datetime(x, errors="coerce")
                        if pd.notna(dt):
                            fechas_d.append(dt)
            xaxis_cfg = dict(title=None, hoverformat="%d/%m/%Y")
            if fechas_d:
                m_ini = pd.Timestamp(min(fechas_d).year, min(fechas_d).month, 1)
                m_fin = pd.Timestamp(max(fechas_d).year, max(fechas_d).month, 1)
                n_meses = (m_fin.year - m_ini.year) * 12 + (m_fin.month - m_ini.month) + 1
                paso = 2 if n_meses <= 42 else (3 if n_meses <= 66 else 4)
                tick_vals = pd.date_range(start=m_ini, end=m_fin, freq=f"{paso}MS")
                if len(tick_vals) >= 2:
                    xaxis_cfg["tickmode"] = "array"
                    xaxis_cfg["tickvals"] = tick_vals
                    xaxis_cfg["ticktext"] = [fmt_mes_corto(d) for d in tick_vals]
            layout_upd["xaxis"] = xaxis_cfg
        else:
            tx_clean = None if (not titulo_x or "mes/ano" in norm(titulo_x)) else titulo_x
            layout_upd["xaxis"] = dict(title=tx_clean)

        yaxis_cfg = dict(hoverformat=fmt_num)
        if titulo_y:
            yaxis_cfg["title"] = titulo_y
        if sufijo_y:
            yaxis_cfg["ticksuffix"] = sufijo_y
        if zoom_y:
            ys = []
            for tr in fig.data:
                vals = getattr(tr, "y", None)
                if vals is not None:
                    for v in vals:
                        try:
                            fv = float(v)
                            if np.isfinite(fv):
                                ys.append(fv)
                        except Exception:
                            pass
            if ys:
                ymin, ymax = min(ys), max(ys)
                margen = max((ymax - ymin) * 0.18, abs(ymax) * 0.015, 0.5)
                yaxis_cfg["range"] = [ymin - margen, ymax + margen]
        layout_upd["yaxis"] = yaxis_cfg

    fig.update_layout(**layout_upd)

    # Sello de autoría posicionado a distancia fija en píxeles debajo del eje X (evita recortes en cualquier altura o rotación)
    h_eff = altura or fig.layout.height or 450
    plot_h = max(float(h_eff) - t_margin - b_margin, 180.0)
    y_pie = -66.0 / plot_h
    fig.add_annotation(
        x=0, y=y_pie, xref="paper", yref="paper",
        text=f"Elaboración: Valentino Kleja  |  Fuente: {fuente}",
        showarrow=False, xanchor="left", yanchor="top",
        font=dict(size=10, color="#64748B")
    )
    return fig

# ------------------------------------------------------------------
# 2. CONECTORES OFICIALES CON CACHÉ
# ------------------------------------------------------------------
@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_datos_gob(ids_str, start_date="2016-12-01", collapse=None, limit=1000):
    params = {"ids": ids_str, "start_date": start_date, "limit": limit, "format": "csv"}
    if collapse:
        params["collapse"] = collapse
    r = SESSION.get(URL_SERIES_DG, params=params, timeout=30)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text), parse_dates=[0])
    col_f = df.columns[0]
    df[col_f] = pd.to_datetime(df[col_f], errors="coerce")
    for c in df.columns[1:]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna(subset=[col_f]).sort_values(col_f).reset_index(drop=True)

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def buscar_id_dg_vigente(query, incluir=None, excluir=None, min_fin="2024-01-01"):
    """Busca en apis.datos.gob.ar/series/api/search/ y devuelve el ID más actualizado que cumpla los filtros."""
    try:
        r = SESSION.get(URL_SEARCH_DG, params={"q": query, "limit": 40}, timeout=20)
        if r.status_code != 200:
            return None
        hits = []
        for it in r.json().get("data", []):
            fld = it.get("field") or {}
            fid = fld.get("id", "")
            dn = norm(fld.get("description", ""))
            fin = str(fld.get("time_index_end", ""))[:10]
            if not fid or fin < min_fin:
                continue
            if incluir and not all(re.search(p, dn) for p in incluir):
                continue
            if excluir and any(re.search(e, dn) for e in excluir):
                continue
            hits.append((fid, fin))
        if hits:
            hits.sort(key=lambda x: x[1], reverse=True)
            return hits[0][0]
    except Exception:
        pass
    return None

def _leer_csv_desde_url(url_csv):
    r = requests.get(url_csv, headers=HEADERS, verify=False, timeout=40)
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
            r = requests.get("https://datos.gob.ar/api/3/action/package_search", params={"q": query_busqueda, "rows": 8}, headers=HEADERS, timeout=25)
            if r.status_code == 200 and r.json().get("success"):
                for pkg in r.json().get("result", {}).get("results", []):
                    for res in pkg.get("resources", []):
                        if str(res.get("format", "")).upper() == "CSV" and res.get("url"):
                            recursos_cand.append(res)
        except Exception:
            pass

    def _puntaje(res):
        txt = norm(f"{res.get('name', '')} {res.get('description', '')} {res.get('url', '')}")
        return sum(5 for p in (palabras_recurso or []) if norm(p) in txt) - sum(8 for e in (excluir_recurso or []) if norm(e) in txt)

    vistos = set()
    for res in sorted(recursos_cand, key=_puntaje, reverse=True)[:8]:
        u = res.get("url")
        if not u or u in vistos:
            continue
        vistos.add(u)
        try:
            df = _leer_csv_desde_url(u)
            if not df.empty and df.shape[1] >= min_cols and len(df) >= 8:
                return df
        except Exception:
            continue
    return pd.DataFrame()

def _scrapear_links_excel(url_pagina, patrones_url=None):
    links = []
    try:
        r = requests.get(url_pagina, headers=HEADERS, verify=False, timeout=25)
        if r.status_code != 200:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if ".xls" in href.lower() or ".csv" in href.lower():
                full = urljoin(url_pagina, href)
                txt = norm(a.get_text(" ", strip=True) + " " + href)
                if not patrones_url or any(p in txt for p in patrones_url):
                    links.append((full, txt))
    except Exception:
        pass
    return list(dict.fromkeys(links))

def _parsear_fecha_fila_indec(c0, c1, anio_actual):
    for c in (c0, c1):
        dt_e = _parsear_celda_fecha_excel(c)
        if dt_e is not None:
            return dt_e, dt_e.year
    s0 = norm(str(c0).replace("*", "")) if pd.notna(c0) else ""
    s1 = norm(str(c1).replace("*", "")) if pd.notna(c1) else ""
    m_anio = re.search(r"\b(19\d{2}|20\d{2})\b", s0) or re.search(r"\b(19\d{2}|20\d{2})\b", s1)
    if m_anio:
        anio_actual = int(m_anio.group(1))
    texto_mes = s1 if s1 else s0
    for pref, m_num in MES_PREFIX_MAP.items():
        if re.search(rf"\b{pref}", texto_mes) and anio_actual:
            return pd.Timestamp(anio_actual, m_num, 1), anio_actual
    return None, anio_actual

# ------------------------------------------------------------------
# 3. INFLACIÓN: IPC GENERAL, DIVISIONES, CATEGORÍAS Y SIPM (IPIM/IPIB/IPP)
# ------------------------------------------------------------------
@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_ipc_indec_todas_regiones():
    """Descarga una única vez el CSV completo del IPC INDEC conservando Nacional y las 6 regiones."""
    url = "https://www.indec.gob.ar/ftp/cuadros/economia/serie_ipc_divisiones.csv"
    r = SESSION.get(url, verify=False, timeout=35)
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

    df = df[df[col_desc].notna()].copy()
    df["descripcion"] = df[col_desc].astype(str).str.strip()
    df = df[~df["descripcion"].str.lower().isin(["", "nan", "none"])].copy()

    if col_reg:
        df["region"] = df[col_reg].astype(str).str.strip()
        df["reg_norm"] = df["region"].apply(norm)
    else:
        df["region"] = "Nacional"
        df["reg_norm"] = "nacional"

    per_str = df[col_per].astype(str).str.strip().str.replace(r"[^0-9]", "", regex=True)
    df["fecha"] = pd.to_datetime(per_str.str[:6] + "01", format="%Y%m%d", errors="coerce")
    df["desc_norm"] = df["descripcion"].apply(norm)
    df["indice"] = a_num_smart(df[col_ind]) if col_ind else np.nan
    df["var_mensual"] = a_num_smart(df[col_vm]) if col_vm else np.nan
    df["var_interanual"] = a_num_smart(df[col_via]) if col_via else np.nan
    return df.dropna(subset=["fecha"]).sort_values("fecha").reset_index(drop=True)

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_ipc_indec_completo():
    df = cargar_ipc_indec_todas_regiones()
    return df[df["reg_norm"] == "nacional"].reset_index(drop=True)

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_canasta_basica_indec():
    """Canasta Básica Alimentaria (Indigencia) y Canasta Básica Total (Pobreza) — INDEC GBA (mensual desde 2016)."""
    url = "https://infra.datos.gob.ar/catalog/sspm/dataset/150/distribution/150.1/download/valores-canasta-basica-alimentos-canasta-basica-total-mensual-2016.csv"
    try:
        r = SESSION.get(url, timeout=20)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        df["fecha"] = pd.to_datetime(df.iloc[:, 0], errors="coerce")
        for c in ["canasta_basica_alimentaria", "inversa_coeficiente_engel", "canasta_basica_total", "linea_indigencia", "linea_pobreza"]:
            if c in df.columns:
                df[c] = pd.to_numeric(df[c], errors="coerce")
        df = df.dropna(subset=["fecha", "canasta_basica_alimentaria", "canasta_basica_total"]).sort_values("fecha").reset_index(drop=True)
        # Si linea_indigencia / linea_pobreza (Hogar 4 integrantes = 3,09 adultos equivalentes) tuviera algún nulo, calcular
        if "linea_indigencia" not in df.columns or df["linea_indigencia"].isna().all():
            df["linea_indigencia"] = df["canasta_basica_alimentaria"] * 3.09
        if "linea_pobreza" not in df.columns or df["linea_pobreza"].isna().all():
            df["linea_pobreza"] = df["canasta_basica_total"] * 3.09
        df["cba_m"] = df["canasta_basica_alimentaria"].pct_change(fill_method=None) * 100.0
        df["cba_ia"] = df["canasta_basica_alimentaria"].pct_change(12, fill_method=None) * 100.0
        df["cbt_m"] = df["canasta_basica_total"].pct_change(fill_method=None) * 100.0
        df["cbt_ia"] = df["canasta_basica_total"].pct_change(12, fill_method=None) * 100.0
        return df
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_ipc_general():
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

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_ipc_categorias():
    candidatos = []
    try:
        meses_ref = pd.date_range(end=pd.Timestamp(HOY.year, HOY.month, 1), periods=4, freq="MS")[::-1]
        for dt_pub in meses_ref:
            u_xls = f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_ipc_{dt_pub.month:02d}_{str(dt_pub.year)[2:]}.xls"
            rx = requests.get(u_xls, headers=HEADERS, verify=False, timeout=25)
            if rx.status_code != 200:
                continue
            xls = pd.ExcelFile(io.BytesIO(rx.content))
            hoja = next((s for s in xls.sheet_names if "indice" in norm(s) and "nacional" in norm(s)), None) or next((s for s in xls.sheet_names if "indice" in norm(s)), None)
            if not hoja:
                continue
            raw = pd.read_excel(xls, sheet_name=hoja, header=None)
            fila_fechas, fechas_map = None, {}
            for i in range(min(20, len(raw))):
                tf = {j: _parsear_celda_fecha_excel(raw.iloc[i, j]) for j in range(1, raw.shape[1])}
                tf = {j: d for j, d in tf.items() if d is not None}
                if len(tf) >= 24:
                    fila_fechas, fechas_map = i, tf
                    break
            if fila_fechas is not None:
                inicio_nac = fila_fechas
                for i in range(fila_fechas, min(fila_fechas + 40, len(raw))):
                    if "total nacional" in norm(raw.iloc[i, 0]):
                        inicio_nac = i
                        break
                filas_cat = {}
                for i in range(inicio_nac, min(inicio_nac + 70, len(raw))):
                    lbl = norm(raw.iloc[i, 0])
                    if i > inicio_nac + 5 and ("region gba" in lbl or lbl == "gba" or "region pampeana" in lbl):
                        break
                    if lbl == "nivel general" and "Nivel General" not in filas_cat:
                        filas_cat["Nivel General"] = i
                    elif "nucleo" in lbl and "IPC Núcleo" not in filas_cat:
                        filas_cat["IPC Núcleo"] = i
                    elif "estacional" in lbl and "Estacional" not in filas_cat:
                        filas_cat["Estacional"] = i
                    elif "regulad" in lbl and "Regulados" not in filas_cat:
                        filas_cat["Regulados"] = i
                    if len(filas_cat) == 4:
                        break
                if len(filas_cat) == 4:
                    cols_ord = sorted(fechas_map.keys())
                    data = {"fecha": [fechas_map[j] for j in cols_ord]}
                    for nom_c, r_idx in filas_cat.items():
                        data[nom_c] = [a_num_smart(pd.Series([raw.iloc[r_idx, j]])).iloc[0] for j in cols_ord]
                    d1 = pd.DataFrame(data).dropna(subset=["fecha"]).sort_values("fecha").reset_index(drop=True)
                    for c in filas_cat.keys():
                        d1[f"{c}_m"] = d1[c].pct_change(fill_method=None) * 100.0
                        d1[f"{c}_ia"] = d1[c].pct_change(12, fill_method=None) * 100.0
                    candidatos.append(d1)
                    break
    except Exception:
        pass

    try:
        df_173 = _leer_csv_desde_url(URL_IPC_CAT_173)
        if not df_173.empty:
            col_f = df_173.columns[0]
            reg_exc = ["gba", "pampeana", "noa", "nea", "cuyo", "patagonia"]
            c_nu = buscar_columna(df_173, ["nucleo", "nacional"]) or buscar_columna(df_173, ["nucleo"], excluir=reg_exc)
            c_es = buscar_columna(df_173, ["estacional", "nacional"]) or buscar_columna(df_173, ["estacional"], excluir=reg_exc)
            c_re = buscar_columna(df_173, ["regulad", "nacional"]) or buscar_columna(df_173, ["regulad"], excluir=reg_exc)
            cols_m = {k: v for k, v in {"IPC Núcleo": c_nu, "Estacional": c_es, "Regulados": c_re}.items() if v is not None}
            if len(cols_m) >= 3:
                d3 = pd.DataFrame({"fecha": df_173[col_f]})
                for nom_c, col_c in cols_m.items():
                    s = df_173[col_c].copy()
                    if s.dropna().abs().median() < 0.5:
                        s = s * 100.0
                    d3[f"{nom_c}_m"] = s
                    idx_rec = (1.0 + s.fillna(0.0) / 100.0).cumprod() * 100.0
                    d3[nom_c] = idx_rec
                    d3[f"{nom_c}_ia"] = idx_rec.pct_change(12, fill_method=None) * 100.0
                candidatos.append(d3.dropna(subset=["fecha"]).sort_values("fecha").reset_index(drop=True))
    except Exception:
        pass

    if not candidatos:
        return pd.DataFrame()
    return max(candidatos, key=lambda d: (sum(1 for c in ["IPC Núcleo", "Estacional", "Regulados"] if c in d.columns), d["fecha"].max()))

def _validar_df_ipim(df):
    if df.empty or len(df) < 24:
        return False
    df = df.dropna(subset=["fecha", "ipim"]).sort_values("fecha")
    if df["fecha"].max() < pd.Timestamp(2024, 1, 1):
        return False
    vm = df["ipim"].pct_change(fill_method=None).abs().dropna()
    return (not vm.empty) and (vm.max() <= 1.5)

def _leer_sipm_hoja_universal(raw):
    """Lee cualquier hoja del SIPM (IPIM, IPIB o IPP) tanto en formato vertical como horizontal."""
    if raw.shape[0] < 12 or raw.shape[1] < 3:
        return pd.DataFrame()

    # Intento A: Formato VERTICAL
    cols_idx = {}
    for j in range(raw.shape[1]):
        hdr = " ".join(norm(raw.iloc[i, j]) for i in range(min(15, len(raw))) if pd.notna(raw.iloc[i, j]))
        if "nivel general" in hdr and "ipim" not in cols_idx:
            cols_idx["ipim"] = j
        elif "productos nacionales" in hdr and "primario" not in hdr and "manufactur" not in hdr and "nacionales" not in cols_idx:
            cols_idx["nacionales"] = j
        elif "productos primarios" in hdr and "primarios" not in cols_idx:
            cols_idx["primarios"] = j
        elif "manufacturados" in hdr and "energia" in hdr and "manufacturados" not in cols_idx:
            cols_idx["manufacturados"] = j
        elif "productos importados" in hdr and "importados" not in cols_idx:
            cols_idx["importados"] = j

    col_ng = cols_idx.get("ipim")
    if col_ng is not None and col_ng >= 1:
        pares = [(0, 1)] + ([(1, 2), (0, 2)] if col_ng >= 3 else [])
        for ca, cm in pares:
            if cm >= col_ng:
                continue
            filas, anio_act = [], None
            for i in range(3, len(raw)):
                dt, anio_act = _parsear_fecha_fila_indec(raw.iloc[i, ca], raw.iloc[i, cm], anio_act)
                if dt is None:
                    continue
                v_ng = a_num_smart(pd.Series([raw.iloc[i, col_ng]])).iloc[0]
                if pd.notna(v_ng) and v_ng > 30:
                    item = {"fecha": dt, "ipim": float(v_ng)}
                    for k, j_c in cols_idx.items():
                        if k != "ipim":
                            vv = a_num_smart(pd.Series([raw.iloc[i, j_c]])).iloc[0]
                            if pd.notna(vv):
                                item[k] = float(vv)
                    filas.append(item)
            if len(filas) >= 24:
                df_v = pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
                if _validar_df_ipim(df_v):
                    return df_v

    # Intento B: Formato HORIZONTAL (fechas en columnas, rubros en filas)
    col_a_fecha, r_hdr = {}, None
    for i in range(min(18, len(raw))):
        tf = {j: _parsear_celda_fecha_excel(raw.iloc[i, j]) for j in range(1, raw.shape[1])}
        tf = {j: d for j, d in tf.items() if d is not None}
        if len(tf) >= 24:
            col_a_fecha, r_hdr = tf, i
            break

    if not col_a_fecha:
        r_mes, cols_mes = None, {}
        for i in range(min(18, len(raw))):
            enc = {}
            for j in range(1, raw.shape[1]):
                v = raw.iloc[i, j]
                if pd.isna(v):
                    continue
                s = norm(str(v).replace("*", "").replace(".", ""))
                if s and len(s) <= 12:
                    for pref, m_num in MES_PREFIX_MAP.items():
                        if s == pref or s.startswith(pref):
                            enc[j] = m_num
                            break
            if len(enc) >= 12:
                r_mes, cols_mes = i, enc
                break
        if r_mes is not None:
            cols_ord = sorted(cols_mes.keys())
            anios_res = []
            for j in cols_ord:
                yr_c = None
                for ry in range(max(0, r_mes - 3), r_mes):
                    vy = raw.iloc[ry, j]
                    if pd.notna(vy):
                        my = re.search(r"\b(20\d{2})\b", str(vy).replace("*", "").replace(".0", ""))
                        if my:
                            yr_c = int(my.group(1))
                            break
                anios_res.append(yr_c)
            anio_curr = None
            for idx in range(len(cols_ord)):
                m_num = cols_mes[cols_ord[idx]]
                if anios_res[idx] is not None:
                    anio_curr = anios_res[idx]
                elif anio_curr is not None:
                    if idx > 0 and m_num < cols_mes[cols_ord[idx - 1]]:
                        anio_curr += 1
                    anios_res[idx] = anio_curr
            p_ok = next((idx for idx, y in enumerate(anios_res) if y is not None), None)
            if p_ok is not None and p_ok > 0:
                yb = anios_res[p_ok]
                for idx in range(p_ok - 1, -1, -1):
                    if cols_mes[cols_ord[idx]] > cols_mes[cols_ord[idx + 1]]:
                        yb -= 1
                    anios_res[idx] = yb
            for idx, j in enumerate(cols_ord):
                if anios_res[idx] is not None:
                    col_a_fecha[j] = pd.Timestamp(anios_res[idx], cols_mes[j], 1)
            r_hdr = r_mes

    if col_a_fecha and r_hdr is not None:
        rows_idx = {}
        for i in range(r_hdr + 1, min(r_hdr + 75, len(raw))):
            lbl = " ".join(norm(raw.iloc[i, k]) for k in range(min(3, raw.shape[1])) if pd.notna(raw.iloc[i, k]))
            c0 = norm(raw.iloc[i, 0])
            if (c0 == "ng" or "nivel general" in lbl) and "ipim" not in rows_idx:
                rows_idx["ipim"] = i
            elif (c0 == "n" or "productos nacionales" in lbl) and "primario" not in lbl and "manufactur" not in lbl and "nacionales" not in rows_idx:
                rows_idx["nacionales"] = i
            elif "productos primarios" in lbl and "primarios" not in rows_idx:
                rows_idx["primarios"] = i
            elif "manufacturados" in lbl and "energia" in lbl and "manufacturados" not in rows_idx:
                rows_idx["manufacturados"] = i
            elif (c0 == "i" or "productos importados" in lbl) and "importados" not in rows_idx:
                rows_idx["importados"] = i

        if "ipim" in rows_idx:
            filas = []
            for j, dt in sorted(col_a_fecha.items(), key=lambda kv: kv[1]):
                v_ng = a_num_smart(pd.Series([raw.iloc[rows_idx["ipim"], j]])).iloc[0]
                if pd.notna(v_ng) and v_ng > 30:
                    item = {"fecha": dt, "ipim": float(v_ng)}
                    for k, r_c in rows_idx.items():
                        if k != "ipim":
                            vv = a_num_smart(pd.Series([raw.iloc[r_c, j]])).iloc[0]
                            if pd.notna(vv):
                                item[k] = float(vv)
                    filas.append(item)
            if len(filas) >= 24:
                df_h = pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
                if _validar_df_ipim(df_h):
                    return df_h
    return pd.DataFrame()

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_sipm_completo():
    """Devuelve dict {'IPIM': df, 'IPIB': df, 'IPP': df} desde series_sipm_dic2015.xls del INDEC."""
    out = {}
    try:
        r = requests.get(URL_SIPM_INDEC, headers=HEADERS, verify=False, timeout=35)
        if r.status_code == 200:
            xls = pd.ExcelFile(io.BytesIO(r.content))
            for hoja in xls.sheet_names:
                hn = norm(hoja)
                if hn in {"indice", "notas", "portada", "glosario"}:
                    continue
                etq = "IPIM" if ("ipim" in hn or "cuadro 1" in hn) else (
                      "IPIB" if ("ipib" in hn or "cuadro 2" in hn) else (
                      "IPP" if ("ipp" in hn or "cuadro 3" in hn) else None))
                if not etq or etq in out:
                    continue
                raw = pd.read_excel(xls, sheet_name=hoja, header=None)
                df_c = _leer_sipm_hoja_universal(raw)
                if not df_c.empty:
                    df_c["var_mensual"] = df_c["ipim"].pct_change(fill_method=None) * 100.0
                    df_c["var_interanual"] = df_c["ipim"].pct_change(12, fill_method=None) * 100.0
                    mapa = df_c.set_index("fecha")["ipim"].to_dict()
                    df_c["var_acumulada"] = [
                        ((row["ipim"] / mapa[pd.Timestamp(row["fecha"].year - 1, 12, 1)]) - 1.0) * 100.0
                        if pd.Timestamp(row["fecha"].year - 1, 12, 1) in mapa else np.nan
                        for _, row in df_c.iterrows()
                    ]
                    for col_sub, pref in [("nacionales", "nac"), ("primarios", "prim"), ("manufacturados", "manuf"), ("importados", "imp")]:
                        if col_sub in df_c.columns:
                            df_c[f"{pref}_m"] = df_c[col_sub].pct_change(fill_method=None) * 100.0
                            df_c[f"{pref}_ia"] = df_c[col_sub].pct_change(12, fill_method=None) * 100.0
                    out[etq] = df_c
    except Exception:
        pass
    return out

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_ipim_mayorista():
    return cargar_sipm_completo().get("IPIM", pd.DataFrame())

# ------------------------------------------------------------------
# 4. EMAE OFICIAL DIRECTO DEL INDEC
# ------------------------------------------------------------------
@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_emae_oficial():
    candidatos = []
    try:
        r = requests.get("https://www.indec.gob.ar/ftp/cuadros/economia/sh_emae_mensual_base2004.xls", headers=HEADERS, verify=False, timeout=35)
        if r.status_code == 200:
            xls = pd.ExcelFile(io.BytesIO(r.content))
            raw = pd.read_excel(xls, sheet_name=xls.sheet_names[0], header=None)
            col_orig, col_des, col_tend = None, None, None
            for i in range(min(15, len(raw))):
                for j in range(raw.shape[1]):
                    vn = norm(raw.iloc[i, j])
                    if "original" in vn and "var" not in vn and col_orig is None:
                        col_orig = j
                    elif "desestacionalizada" in vn and "var" not in vn and col_des is None:
                        col_des = j
                    elif "tendencia" in vn and "var" not in vn and col_tend is None:
                        col_tend = j
            if col_orig is None and raw.shape[1] >= 7:
                col_orig, col_des, col_tend = 2, 4, 6
            if col_orig is not None and col_des is not None:
                filas, anio_act = [], None
                for i in range(len(raw)):
                    dt, anio_act = _parsear_fecha_fila_indec(raw.iloc[i, 0], raw.iloc[i, 1] if raw.shape[1] > 1 else None, anio_act)
                    if dt is None:
                        continue
                    vo = a_num_smart(pd.Series([raw.iloc[i, col_orig]])).iloc[0]
                    vd = a_num_smart(pd.Series([raw.iloc[i, col_des]])).iloc[0]
                    vt = a_num_smart(pd.Series([raw.iloc[i, col_tend]])).iloc[0] if col_tend is not None else np.nan
                    if pd.notna(vo) and pd.notna(vd) and vo > 40:
                        filas.append({"fecha": dt, "original": vo, "desest": vd, "tendencia": vt})
                if len(filas) >= 24:
                    candidatos.append(pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True))
    except Exception:
        pass

    try:
        df_dg = cargar_datos_gob("143.3_NO_PR_2004_A_21,143.3_NO_PR_2004_A_31,143.3_NO_PR_2004_A_28", start_date="2016-01-01")
        df_dg.columns = ["fecha", "original", "desest", "tendencia"]
        candidatos.append(df_dg.dropna(subset=["original", "desest"]).reset_index(drop=True))
    except Exception:
        pass

    if not candidatos:
        return pd.DataFrame()
    mejor = max(candidatos, key=lambda d: d["fecha"].max())
    mejor["var_m_desest"] = mejor["desest"].pct_change(fill_method=None) * 100.0
    mejor["var_ia"] = mejor["original"].pct_change(12, fill_method=None) * 100.0
    return mejor

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_emae_sectores_oficial():
    candidatos = []
    try:
        r = requests.get("https://www.indec.gob.ar/ftp/cuadros/economia/sh_emae_actividad_base2004.xls", headers=HEADERS, verify=False, timeout=35)
        if r.status_code == 200:
            xls = pd.ExcelFile(io.BytesIO(r.content))
            raw = pd.read_excel(xls, sheet_name=xls.sheet_names[0], header=None)
            hdr_row = None
            for i in range(min(15, len(raw))):
                txt_r = " ".join(norm(v) for v in raw.iloc[i].tolist() if pd.notna(v))
                if "agricultura" in txt_r and "industria" in txt_r:
                    hdr_row = i
                    break
            if hdr_row is not None:
                nombres_cols = {}
                for j in range(2, raw.shape[1]):
                    nv = str(raw.iloc[hdr_row, j]).strip() if pd.notna(raw.iloc[hdr_row, j]) else ""
                    if nv and "unnamed" not in norm(nv):
                        nombres_cols[j] = re.sub(r"^[A-Z]\s*[-–]\s*", "", nv).strip()
                filas, anio_act = [], None
                for i in range(hdr_row + 1, len(raw)):
                    dt, anio_act = _parsear_fecha_fila_indec(raw.iloc[i, 0], raw.iloc[i, 1], anio_act)
                    if dt is None:
                        continue
                    item = {"fecha": dt}
                    ok_vals = 0
                    for j, nom_s in nombres_cols.items():
                        v = a_num_smart(pd.Series([raw.iloc[i, j]])).iloc[0]
                        item[nom_s] = v
                        if pd.notna(v):
                            ok_vals += 1
                    if ok_vals >= 8:
                        filas.append(item)
                if len(filas) >= 24:
                    candidatos.append(pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True))
    except Exception:
        pass
    return max(candidatos, key=lambda d: d["fecha"].max()) if candidatos else pd.DataFrame()

# ------------------------------------------------------------------
# 5. BCRA (SERIES DIRECTAS, PARALELO, TC, ITCRM Y BALANCE)
# ------------------------------------------------------------------
@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_catalogo_bcra():
    catalogo, offset, limit = [], 0, 1000
    while True:
        r = SESSION.get(f"{BASE_BCRA}?limit={limit}&offset={offset}", verify=False, timeout=20)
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

def _fetch_bcra_raw(id_var, desde="2020-01-01", hasta=None):
    hasta_use = hasta or datetime.date.today().strftime("%Y-%m-%d")
    url = f"{BASE_BCRA}/{id_var}?desde={desde}&hasta={hasta_use}&limit=3000"
    r = SESSION.get(url, verify=False, timeout=20)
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

@st.cache_data(ttl=TTL_DIARIO, show_spinner=False)
def cargar_bcra_serie(id_var, desde="2020-01-01", hasta=HOY_STR):
    return _fetch_bcra_raw(id_var, desde=desde, hasta=hasta)

@st.cache_data(ttl=TTL_DIARIO, show_spinner=False)
def cargar_bcra_multi(ids_tuple, desde="2020-01-01"):
    """Descarga múltiples series de la API v4.0 del BCRA en paralelo para acelerar la carga."""
    hasta_use = datetime.date.today().strftime("%Y-%m-%d")
    out = {}

    def _job(iv):
        try:
            return iv, _fetch_bcra_raw(iv, desde=desde, hasta=hasta_use)
        except Exception:
            return iv, pd.DataFrame(columns=["fecha", "valor"])

    with ThreadPoolExecutor(max_workers=min(8, max(1, len(ids_tuple)))) as ex:
        for iv, df in ex.map(_job, ids_tuple):
            out[iv] = df
    return out

@st.cache_data(ttl=TTL_DIARIO, show_spinner=False)
def cargar_tc_mayorista():
    """Tipo de Cambio Mayorista de Referencia Com. A 3500 (BCRA ID 5)."""
    try:
        df_tc = cargar_bcra_serie(5, desde="2016-01-01")
        ult_tc = float(df_tc.iloc[-1]["valor"]) if not df_tc.empty else None
        return df_tc, ult_tc
    except Exception:
        return pd.DataFrame(columns=["fecha", "valor"]), None

@st.cache_data(ttl=TTL_DIARIO, show_spinner=False)
def cargar_tc_minorista():
    """Tipo de Cambio Minorista promedio vendedor (BCRA ID 4)."""
    try:
        df_tc = cargar_bcra_serie(4, desde="2020-01-01")
        ult_tc = float(df_tc.iloc[-1]["valor"]) if not df_tc.empty else None
        return df_tc, ult_tc
    except Exception:
        return pd.DataFrame(columns=["fecha", "valor"]), None

@st.cache_data(ttl=TTL_DIARIO, show_spinner=False)
def cargar_tasa_referencia_ult():
    """Tasa de referencia en TNA (evita confusión con TEA): TAMAR Privados (ID 44) o BADLAR Privados (ID 7)."""
    for nom, iv in [("TAMAR Bancos Privados", 44), ("BADLAR Bancos Privados", 7)]:
        try:
            s = cargar_bcra_serie(iv, desde="2024-01-01")
            if not s.empty:
                return nom, float(s.iloc[-1]["valor"]), s.iloc[-1]["fecha"].strftime("%d/%m/%Y")
        except Exception:
            continue
    return "Tasa de Referencia", None, "—"

@st.cache_data(ttl=TTL_DIARIO, show_spinner=False)
def cargar_itcrm_oficial():
    """Índice de Tipo de Cambio Real Multilateral y bilaterales clave (datos.gob.ar 116.4, promedio mensual)."""
    series_map = {
        "ITCRM": "116.4_TCRZE_2015_D_36_4",
        "EE.UU.": "116.4_TCRZE_2015_D_31_73",
        "Brasil": "116.4_TCRZE_2015_D_23_88",
        "China": "116.4_TCRZE_2015_D_22_16",
        "Zona Euro": "116.4_TCRZE_2015_D_26_49",
    }
    try:
        df = cargar_datos_gob(",".join(series_map.values()), start_date="2017-01-01", collapse="month", limit=1000)
        df.columns = ["fecha"] + list(series_map.keys())
        return df.dropna(subset=["ITCRM"]).sort_values("fecha").reset_index(drop=True)
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_balance_bcra_oficial():
    """Activos y Pasivos mensuales del BCRA desde apis.datos.gob.ar (dataset 300.1, convertido a Billones de $)."""
    series_map = {
        "Reservas Internacionales": "300.1_AP_ACT_RESTER_0_M_21",
        "Títulos Públicos": "300.1_AP_ACT_TITPUB_0_M_14",
        "Otros Activos": "300.1_AP_ACT_OTRCTS_0_M_17",
        "Base Monetaria": "300.1_AP_PAS_BASRIA_0_M_21",
        "Depósitos del Gobierno": "300.1_AP_PAS_DEPROS_0_M_30",
        "Obligaciones Org. Internac.": "300.1_AP_PAS_OBLTER_0_M_36",
        "Títulos Emitidos por BCRA": "300.1_AP_PAS_TITCRA_0_M_28",
        "Operaciones de Pase": "300.1_AP_PAS_OBLASE_0_M_36",
    }
    try:
        df = cargar_datos_gob(",".join(series_map.values()), start_date="2020-01-01", limit=1000)
        df.columns = ["fecha"] + list(series_map.keys())
        # Dataset 300.1 está expresado en miles de pesos -> dividir por 1e9 para Billones de $
        for c in series_map.keys():
            df[c] = df[c] / 1e9
        return df.dropna(subset=["Reservas Internacionales", "Base Monetaria"], how="all").sort_values("fecha").reset_index(drop=True)
    except Exception:
        return pd.DataFrame()

# ------------------------------------------------------------------
# 6. COMERCIO EXTERIOR (ICA, RUBROS, USOS, PAÍSES, VOLÚMENES Y BALANZA DE PAGOS)
# ------------------------------------------------------------------
@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_ica_mensual():
    """ICA mensual completo en una sola consulta: Totales, 4 Rubros de Exportación y 6 Usos de Importación (Mill. USD)."""
    series_map = {
        "expo": "74.3_IET_0_M_16",
        "impo": "74.3_IIT_0_M_25",
        "saldo": "74.3_ISC_0_M_19",
        "pp": "74.3_IEPP_0_M_35",
        "moa": "74.3_IEMOA_0_M_48",
        "moi": "74.3_IEMOI_0_M_46",
        "cye": "74.3_IECE_0_M_35",
        "imp_bk": "76.3_IBCA_0_M_18",
        "imp_bi": "76.3_IBI_0_M_22",
        "imp_comb": "76.3_IC_0_M_15",
        "imp_piezas": "76.3_IPABC_0_M_36",
        "imp_cons": "76.3_IBC_0_M_18",
        "imp_vehic": "76.3_IVAP_0_M_35",
    }
    try:
        df = cargar_datos_gob(",".join(series_map.values()), start_date="2018-01-01", limit=1000)
        df.columns = ["fecha"] + list(series_map.keys())
        df = df.dropna(subset=["expo", "impo"]).sort_values("fecha").reset_index(drop=True)
        df["saldo"] = df["expo"] - df["impo"]
        df["saldo_12m"] = df["saldo"].rolling(12).sum()
        df["expo_12m"] = df["expo"].rolling(12).sum()
        df["impo_12m"] = df["impo"].rolling(12).sum()
        return df
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=TTL_TRIMESTRAL, show_spinner=False)
def cargar_ica_paises():
    """Exportaciones e Importaciones trimestrales por principales socios comerciales (Mill. USD, datasets 77.2 y 78.2)."""
    socios = [
        ("Brasil", "77.2_IEB_0_A_24", "78.2_IIB_0_A_24"),
        ("China", "77.2_IEC_0_A_23", "78.2_IIC_0_A_23"),
        ("Estados Unidos", "77.2_IEEU_0_A_32", "78.2_IIEU_0_A_32"),
        ("Chile", "77.2_IECH_0_A_23", "78.2_IICH_0_A_23"),
        ("India", "77.2_IEI_0_A_23", "78.2_III_0_A_23"),
        ("Vietnam", "77.2_IEJ_0_A_25_19", "78.2_IIJ_0_A_25_1"),
        ("Paraguay", "77.2_IEP_0_A_26", "78.2_IIP_0_A_26"),
        ("Uruguay", "77.2_IEU_0_A_25", "78.2_IIU_0_A_25"),
        ("Alemania", "77.2_IEA_0_A_26", "78.2_IIA_0_A_26"),
        ("Países Bajos", "77.2_IEPB_0_A_30", "78.2_IIPB_0_A_30"),
        ("España", "77.2_IEE_0_A_24", "78.2_IIE_0_A_24"),
        ("México", "77.2_IEM_0_A_24", "78.2_IIM_0_A_24"),
    ]
    ids = []
    cols = []
    for nom, id_e, id_i in socios:
        ids.extend([id_e, id_i])
        cols.extend([f"expo_{nom}", f"impo_{nom}"])
    try:
        df = cargar_datos_gob(",".join(ids), start_date="2019-01-01", limit=1000)
        df.columns = ["fecha"] + cols
        return df.dropna(how="all", subset=cols).sort_values("fecha").reset_index(drop=True), [s[0] for s in socios]
    except Exception:
        return pd.DataFrame(), []

@st.cache_data(ttl=TTL_TRIMESTRAL, show_spinner=False)
def cargar_ica_volumenes_precios():
    """Índices trimestrales de Valor, Precio y Cantidad (Volumen) de Exportaciones e Importaciones + Términos del Intercambio (Base 2004=100)."""
    series_map = {
        "expo_valor": "80.2_IIVENG_0_T_44",
        "expo_precio": "80.2_IIPENG_0_T_45",
        "expo_cantidad": "80.2_IICENG_0_T_47",
        "impo_valor": "81.2_IIVNIG_0_T_44",
        "impo_precio": "81.2_IIPING_0_T_45",
        "impo_cantidad": "81.2_IICING_0_T_47",
        "tdi": "82.2_ITI_2004_T_27",
    }
    try:
        df = cargar_datos_gob(",".join(series_map.values()), start_date="2018-01-01", limit=1000)
        df.columns = ["fecha"] + list(series_map.keys())
        df = df.dropna(subset=["expo_cantidad", "impo_cantidad"]).sort_values("fecha").reset_index(drop=True)
        for c in ["expo_cantidad", "expo_precio", "impo_cantidad", "impo_precio", "tdi"]:
            df[f"{c}_ia"] = df[c].pct_change(4, fill_method=None) * 100.0
        return df
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=TTL_TRIMESTRAL, show_spinner=False)
def cargar_balanza_pagos():
    """Balanza de Pagos trimestral del INDEC (Millones de USD, dataset 160.2)."""
    series_map = {
        "cuenta_corriente": "160.2_TL_CUENNTE_0_T_22",
        "bienes": "160.2_CTA_CORNES_0_T_46",
        "servicios": "160.2_CTA_CORIOS_0_T_49",
        "ingreso_primario": "160.2_CTA_CORIOS_0_T_41",
        "ingreso_secundario": "160.2_CTA_CORIOS_0_T_37",
        "cuenta_capital": "160.2_TL_CUENTAL_0_T_20",
        "cuenta_financiera": "160.2_TL_CUENERA_0_T_23",
        "inversion_directa": "160.2_CTA_FINCTA_0_T_41",
        "inversion_cartera": "160.2_CTA_FINERA_0_T_41",
        "var_reservas": "160.2_AVOS_RERVA_0_T_15",
        "errores_omisiones": "160.2_ERES_OMTOS_0_T_23",
    }
    try:
        df = cargar_datos_gob(",".join(series_map.values()), start_date="2018-01-01", limit=1000)
        df.columns = ["fecha"] + list(series_map.keys())
        df = df.dropna(subset=["cuenta_corriente"]).sort_values("fecha").reset_index(drop=True)
        df["cc_4t"] = df["cuenta_corriente"].rolling(4).sum()
        df["otra_inversion"] = (
            df["cuenta_financiera"]
            - df["inversion_directa"].fillna(0.0)
            - df["inversion_cartera"].fillna(0.0)
            - df["var_reservas"].fillna(0.0)
        )
        return df
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=TTL_TRIMESTRAL, show_spinner=False)
def cargar_pii_trimestral():
    """Posición de Inversión Internacional (PII) neta trimestral del INDEC (Millones de USD, dataset 144.4)."""
    series_map = {
        "pii_neta": "144.4_PCIONETA_0_T_37",
        "gobierno_gral": "144.4_GERNOGRAL_0_T_22",
        "bcra": "144.4_BOCENTRAL_0_T_19",
        "soc_deposito": "144.4_SEDADESTOS_0_T_31",
        "otros_sectores": "144.4_OSSECTRES_0_T_14",
    }
    try:
        df = cargar_datos_gob(",".join(series_map.values()), start_date="2018-01-01", limit=1000)
        df.columns = ["fecha"] + list(series_map.keys())
        return df.dropna(subset=["pii_neta"]).sort_values("fecha").reset_index(drop=True)
    except Exception:
        return pd.DataFrame()

# ------------------------------------------------------------------
# 7. FISCAL MENSUAL (IMIG) Y DEUDA PÚBLICA DEL TESORO (SEC. FINANZAS)
# ------------------------------------------------------------------
@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_fiscal_imig_mensual():
    """Resultado fiscal mensual Base Caja del SPNF (IMIG 452.3 — Ministerio de Economía, Millones de $)."""
    try:
        r = SESSION.get(URL_IMIG_MENSUAL, timeout=25)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        col_f = df.columns[0]
        df["fecha"] = pd.to_datetime(df[col_f], errors="coerce")
        for c in df.columns[1:]:
            if c != "fecha":
                df[c] = pd.to_numeric(df[c], errors="coerce")
        df = df.dropna(subset=["fecha"]).sort_values("fecha").reset_index(drop=True)

        # Agrupar ingresos y gastos primarios oficiales del IMIG
        cols_trib = [c for c in [
            "iva_neto_reintegros", "ganancias", "aportes_contribuciones_seguridad_social",
            "debitos_creditos", "bienes_personales", "impuestos_internos", "combustibles",
            "derechos_exportacion", "derechos_importacion", "resto_tributarios"
        ] if c in df.columns]
        cols_otros_ing = [c for c in [
            "fgs_cobradas_sector_privado_sector_publico_financiero", "resto_rentas_propiedad",
            "ingresos_no_tributarios", "transferencias_corrientes", "resto_ingresos_corrientes",
            "ingresos_capital"
        ] if c in df.columns]
        df["ingresos_tributarios"] = df[cols_trib].sum(axis=1, min_count=1)
        df["ingresos_totales"] = df[cols_trib + cols_otros_ing].sum(axis=1, min_count=1)

        cols_jub = [c for c in [
            "jubilaciones_pensiones_contributivas", "asignacion_familiares_hijo",
            "pensiones_no_contributivas", "prestaciones_inssjp", "otros_programas"
        ] if c in df.columns]
        cols_sub = [c for c in ["energia", "transporte", "otras_funciones"] if c in df.columns]
        cols_func = [c for c in ["salarios", "otros_gastos_funcionamiento"] if c in df.columns]
        cols_prov = [c for c in df.columns if c.startswith("transferencias_corrientes_provincias_")]
        cols_otros_corr = [c for c in df.columns if c.startswith("otros_corrientes_")]
        cols_cap = [c for c in df.columns if c.startswith("capital_") or c == "fondo_federal_solidario"]

        df["gasto_prestaciones"] = df[cols_jub].sum(axis=1, min_count=1)
        df["gasto_subsidios"] = df[cols_sub].sum(axis=1, min_count=1)
        df["gasto_funcionamiento"] = df[cols_func].sum(axis=1, min_count=1)
        df["gasto_transf_prov"] = df[cols_prov].sum(axis=1, min_count=1)
        df["gasto_otros_corr"] = df[cols_otros_corr].sum(axis=1, min_count=1)
        df["gasto_capital"] = df[cols_cap].sum(axis=1, min_count=1)
        df["gastos_primarios"] = (
            df["gasto_prestaciones"].fillna(0) + df["gasto_subsidios"].fillna(0) +
            df["gasto_funcionamiento"].fillna(0) + df["gasto_transf_prov"].fillna(0) +
            df["gasto_otros_corr"].fillna(0) + df["gasto_capital"].fillna(0)
        )
        return df.dropna(subset=["resultado_primario", "resultado_financiero"]).reset_index(drop=True)
    except Exception:
        return pd.DataFrame()

def _extraer_serie_hoja_deuda(raw, filas_target):
    """Extrae series mensuales horizontales de las hojas A.1/A.2/A.3/A.5 del Boletín Mensual de Deuda."""
    r_hdr, col_a_dt = None, {}
    for i in range(min(18, len(raw))):
        tf = {}
        for j in range(1, raw.shape[1]):
            v = raw.iloc[i, j]
            if isinstance(v, (datetime.datetime, pd.Timestamp)) and 2015 <= v.year <= 2035:
                tf[j] = pd.Timestamp(v.year, v.month, 1)
            else:
                dt_p = _parsear_celda_fecha_excel(v)
                if dt_p is not None and 2015 <= dt_p.year <= 2035:
                    tf[j] = dt_p
        if len(tf) >= 12:
            r_hdr, col_a_dt = i, tf
            break
    if r_hdr is None or not col_a_dt:
        return pd.DataFrame()

    cols_ord = sorted(col_a_dt.keys(), key=lambda j: col_a_dt[j])
    data = {"fecha": [col_a_dt[j] for j in cols_ord]}
    encontrados = {}
    for i in range(r_hdr + 1, len(raw)):
        lbls = [norm(raw.iloc[i, k]) for k in range(min(3, raw.shape[1])) if pd.notna(raw.iloc[i, k])]
        lbl = " ".join(lbls)
        if not lbl:
            continue
        for key, fn_match in filas_target.items():
            if key not in encontrados and fn_match(lbl, i):
                vals = pd.to_numeric(pd.Series([raw.iloc[i, j] for j in cols_ord]), errors="coerce")
                if vals.notna().sum() >= 12:
                    encontrados[key] = vals.tolist()
    if not encontrados:
        return pd.DataFrame()
    for k, v in encontrados.items():
        data[k] = v
    return pd.DataFrame(data).dropna(subset=["fecha"]).sort_values("fecha").reset_index(drop=True)

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_deuda_tesoro_mecon():
    """Descarga y parsea el Boletín Mensual de Deuda de la Secretaría de Finanzas (MECON) en Millones de USD."""
    resultado = {
        "moneda": pd.DataFrame(),
        "legislacion": pd.DataFrame(),
        "instrumentos": pd.DataFrame(),
        "pagos": pd.DataFrame(),
        "url_fuente": None,
    }
    urls_xls = []
    try:
        r_pg = SESSION.get(URL_FINANZAS_MENSUAL, verify=False, timeout=18)
        if r_pg.status_code == 200:
            soup = BeautifulSoup(r_pg.text, "html.parser")
            for a in soup.find_all("a", href=True):
                h = a["href"].strip()
                if ".xlsx" in h.lower() and "boletin_mensual" in h.lower():
                    urls_xls.append(urljoin(URL_FINANZAS_MENSUAL, h))
    except Exception:
        pass
    # Respaldo directo si cambia el HTML de la página
    urls_xls.append("https://www.argentina.gob.ar/sites/default/files/boletin_mensual_30_11_2026.xlsx")

    for u in list(dict.fromkeys(urls_xls)):
        try:
            rx = SESSION.get(u, verify=False, timeout=30)
            if rx.status_code != 200 or len(rx.content) < 50000:
                continue
            xls = pd.ExcelFile(io.BytesIO(rx.content))
            resultado["url_fuente"] = u

            # Hoja A.3: Por Moneda y Tasa (Pesos CER / No CER vs Moneda Extranjera USD / EUR / DEG)
            if "A.3" in xls.sheet_names:
                raw3 = pd.read_excel(xls, sheet_name="A.3", header=None)
                df_m = _extraer_serie_hoja_deuda(raw3, {
                    "total_normal": lambda l, _: "deuda bruta en situacion de pago normal" in l,
                    "pesos_total": lambda l, _: "moneda local" in l,
                    "pesos_no_cer": lambda l, _: "deuda no ajustable por cer" in l,
                    "pesos_cer": lambda l, _: "deuda ajustable por cer" in l,
                    "me_total": lambda l, _: "moneda extranjera" in l,
                    "me_usd": lambda l, _: "dolares estadounidenses" in l,
                    "me_eur": lambda l, _: "deuda en euros" in l,
                    "me_deg": lambda l, _: "derechos especiales de giro" in l,
                    "me_yen": lambda l, _: "deuda en yenes" in l,
                })
                if not df_m.empty and {"pesos_total", "me_total"}.issubset(df_m.columns):
                    resultado["moneda"] = df_m.dropna(subset=["pesos_total", "me_total"]).reset_index(drop=True)

            # Hoja A.2: Por Legislación (Argentina vs Extranjera)
            if "A.2" in xls.sheet_names:
                raw2 = pd.read_excel(xls, sheet_name="A.2", header=None)
                df_leg = _extraer_serie_hoja_deuda(raw2, {
                    "deuda_bruta": lambda l, _: l == "deuda bruta" or l.startswith("deuda bruta "),
                    "leg_argentina": lambda l, _: "i- legislacion argentina" in l or "legislacion argentina" in l,
                    "leg_extranjera": lambda l, _: "ii- legislacion extranjera" in l or "legislacion extranjera" in l,
                })
                if not df_leg.empty and {"leg_argentina", "leg_extranjera"}.issubset(df_leg.columns):
                    resultado["legislacion"] = df_leg.dropna(subset=["leg_argentina", "leg_extranjera"]).reset_index(drop=True)

            # Hoja A.1: Por Instrumento y Plazo
            if "A.1" in xls.sheet_names:
                raw1 = pd.read_excel(xls, sheet_name="A.1", header=None)
                df_ins = _extraer_serie_hoja_deuda(raw1, {
                    "deuda_bruta": lambda l, _: "a- deuda bruta" in l,
                    "mediano_largo": lambda l, _: l == "mediano y largo plazo",
                    "titulos_mlp": lambda l, i: l == "titulos publicos" and i < 60,
                    "letras_mlp": lambda l, i: l == "letras del tesoro" and 60 <= i < 110,
                    "org_internac": lambda l, _: l == "organismos internacionales",
                    "corto_plazo": lambda l, _: "corto plazo" in l,
                    "adelantos_bcra": lambda l, _: "adelantos transitorios bcra - ordinarios" in l,
                    "letras_cp": lambda l, i: l == "letras del tesoro" and i >= 115,
                })
                if not df_ins.empty:
                    resultado["instrumentos"] = df_ins.dropna(subset=["deuda_bruta"]).reset_index(drop=True)

            # Hoja A.5: Pagos mensuales de Deuda (Capital e Interés por moneda)
            if "A.5" in xls.sheet_names:
                raw5 = pd.read_excel(xls, sheet_name="A.5", header=None)
                df_pag = _extraer_serie_hoja_deuda(raw5, {
                    "total_pagado": lambda l, _: "total pagado por moneda" in l,
                    "pagos_ars": lambda l, _: "- moneda nacional" in l or l == "moneda nacional",
                    "pagos_me": lambda l, _: "- moneda extranjera" in l or l == "moneda extranjera",
                })
                if not df_pag.empty and {"pagos_ars", "pagos_me"}.issubset(df_pag.columns):
                    resultado["pagos"] = df_pag.dropna(subset=["pagos_ars", "pagos_me"]).reset_index(drop=True)

            if not resultado["moneda"].empty:
                break
        except Exception:
            continue
    return resultado

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_deuda_mecon_oficial():
    """Wrapper de compatibilidad con la nueva fuente oficial del Boletín Mensual de Deuda."""
    d = cargar_deuda_tesoro_mecon()
    stock = pd.DataFrame()
    if not d["moneda"].empty:
        stock = d["moneda"][["fecha", "pesos_total", "me_total"]].rename(
            columns={"pesos_total": "Pesos_USD_M", "me_total": "Dolares_USD_M"}
        )
    return {"vencimientos": pd.DataFrame(), "stock_moneda": stock, "url_fuente": d["url_fuente"]}

# ------------------------------------------------------------------
# 8. INDUSTRIA (UCII / RAMAS), CONSTRUCCIÓN (INSUMOS), EMPLEO SIPA, EMPRESAS Y SALARIOS
# ------------------------------------------------------------------
@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_ucii_industria():
    """Utilización de la Capacidad Instalada en la Industria (UCII — INDEC, % mensual general y por bloques)."""
    url = "https://infra.datos.gob.ar/catalog/sspm/dataset/31/distribution/31.3/download/utilizacion-capacidad-instalada-industria-valores-mensuales-base-2004.csv"
    nombres = {
        "ucii_nivel_general": "Nivel General",
        "ucii_refinacion_petroleo": "Refinación de petróleo",
        "ucii_industrias_metalicas_basicas": "Industrias metálicas básicas",
        "ucii_papel_carton": "Papel y cartón",
        "ucii_productos_alimenticios_bebidas": "Alimentos y bebidas",
        "ucii_sustancias_productos_quimicos": "Sustancias y prod. químicos",
        "ucii_minerales_no_metalicos": "Minerales no metálicos",
        "ucii_edicion_impresion": "Edición e impresión",
        "ucii_vehiculosautomotores": "Industria automotriz",
        "ucii_productos_tabaco": "Productos del tabaco",
        "ucii_metalmecanica_no_industria_automotriz": "Metalmecánica (excl. automotriz)",
        "ucii_caucho_plastico": "Caucho y plástico",
        "ucii_productos_textiles": "Productos textiles",
    }
    try:
        r = SESSION.get(url, timeout=20)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        out = pd.DataFrame({"fecha": pd.to_datetime(df.iloc[:, 0], errors="coerce")})
        for col_raw, nom in nombres.items():
            if col_raw in df.columns:
                out[nom] = pd.to_numeric(df[col_raw], errors="coerce")
        return out.dropna(subset=["fecha", "Nivel General"]).sort_values("fecha").reset_index(drop=True)
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_ipi_sectores():
    """Las 16 grandes divisiones manufactureras del IPI (INDEC — dataset 453.2)."""
    url = "https://infra.datos.gob.ar/catalog/sspm/dataset/453/distribution/453.2/download/ipi-manufacturero-sectores.csv"
    divisiones = {
        "alimentos_bebidas": "Alimentos y bebidas",
        "productos_tabaco": "Productos de tabaco",
        "productos_textiles": "Productos textiles",
        "prendas_vestir_cuero_calzado": "Prendas de vestir, cuero y calzado",
        "madera_papel_edicion_impresion": "Madera, papel, edición e impresión",
        "refinacion_petroleo_coque_combustible_nuclear": "Refinación de petróleo",
        "sustancias_productos_quimicos": "Sustancias y productos químicos",
        "productos_caucho_plastico": "Caucho y plástico",
        "productos_minerales_no_metalicos": "Minerales no metálicos",
        "industrias_metalicas_basicas": "Industrias metálicas básicas",
        "productos_metal": "Productos de metal",
        "maquinaria_equipo": "Maquinaria y equipo",
        "otros_equipos_aparatos_instrumentos": "Otros equipos e instrumentos",
        "vehiculos_automotores_carrocerias_remolques_autopartes": "Vehículos automotores y autopartes",
        "otro_equipo_de_transporte": "Otro equipo de transporte",
        "muebles_colchones_otras_industrias_manufactureras": "Muebles y otras industrias",
    }
    try:
        r = SESSION.get(url, timeout=20)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        out = pd.DataFrame({"fecha": pd.to_datetime(df.iloc[:, 0], errors="coerce")})
        for col_raw, nom in divisiones.items():
            if col_raw in df.columns:
                out[nom] = pd.to_numeric(df[col_raw], errors="coerce")
        return out.dropna(subset=["fecha"]).sort_values("fecha").reset_index(drop=True)
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_isac_insumos():
    """Despachos mensuales de insumos para la construcción (ISAC — INDEC, dataset 33.4)."""
    url = "https://infra.datos.gob.ar/catalog/sspm/dataset/33/distribution/33.4/download/indicador-sintetico-actividad-construccion-insumos-serie-sin-estacionalidad.csv"
    insumos = {
        "isac_cemento_portland": "Cemento portland",
        "isac_hierro_redondo_y_aceros_para_la_construccion": "Hierro redondo y aceros",
        "isac_hormigon_elaborado": "Hormigón elaborado",
        "isac_asfalto": "Asfalto",
        "isac_ladrillos_huecos": "Ladrillos huecos",
        "isac_pinturas_para_construccion": "Pinturas para construcción",
        "isac_placas_de_yeso": "Placas de yeso",
        "isac_pisos_y_revestimientos_ceramicos": "Pisos y revestimientos cerámicos",
        "isac_articulos_sanitarios_de_ceramica": "Artículos sanitarios de cerámica",
        "isac_cales": "Cales",
        "isac_yeso": "Yeso",
        "isac_mosaicos_graniticos_y_calcareos": "Mosaicos graníticos y calcáreos",
        "isac_resto": "Resto de insumos (tubos, vidrio, etc.)",
    }
    try:
        r = SESSION.get(url, timeout=20)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        out = pd.DataFrame({"fecha": pd.to_datetime(df.iloc[:, 0], errors="coerce")})
        for col_raw, nom in insumos.items():
            if col_raw in df.columns:
                out[nom] = pd.to_numeric(df[col_raw], errors="coerce")
        return out.dropna(subset=["fecha"]).sort_values("fecha").reset_index(drop=True)
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_empleo_sipa_modalidad():
    """Trabajadores registrados en Argentina por modalidad ocupacional (SIPA — miles de personas, dataset 151.1)."""
    url = "https://infra.datos.gob.ar/catalog/sspm/dataset/151/distribution/151.1/download/trabajadores-registrados-modalidad-ocupacional-principal-mensual-total-pais-miles-base-2012.csv"
    try:
        r = SESSION.get(url, timeout=20)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        df["fecha"] = pd.to_datetime(df.iloc[:, 0], errors="coerce")
        for c in df.columns[1:]:
            if c != "fecha":
                df[c] = pd.to_numeric(df[c], errors="coerce")
        return df.dropna(subset=["fecha", "total_sin_estac"]).sort_values("fecha").reset_index(drop=True)
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_empleo_sipa_ramas():
    """Asalariados registrados del sector privado por rama de actividad (SIPA — miles de puestos, dataset 152.1)."""
    url = "https://infra.datos.gob.ar/catalog/sspm/dataset/152/distribution/152.1/download/asalariados-registrados-sector-privado-segun-rama-actividad-ocupacion-mensual-base-2009.csv"
    ramas = {
        "comercio_reparaciones_sin_est": "Comercio y reparaciones",
        "industrias_manufactureras_sin_est": "Industria manufacturera",
        "actividades_inmobiliarias_empresariales_alquiler_sin_est": "Servicios empresariales e inmobiliarios",
        "transporte_almacen_comunicacion_sin_est": "Transporte y comunicaciones",
        "ensenanza_sin_est": "Enseñanza privada",
        "construccion_sin_est": "Construcción",
        "servicios_comunitarios_sociales_personales_sin_est": "Servicios comunitarios y personales",
        "servicios_sociales_salud_sin_est": "Salud privada",
        "agricultura_ganaderia_caza_silvicultura_sin_est": "Agricultura y ganadería",
        "hoteles_restaurantes_sin_est": "Hoteles y restaurantes",
        "intermediacion_financiera_sin_est": "Intermediación financiera",
        "explotacion_minas_canteras_sin_est": "Minería, petróleo y gas",
        "suministro_electricidad_gas_agua_sin_est": "Electricidad, gas y agua",
        "pesca_sin_est": "Pesca",
    }
    try:
        r = SESSION.get(url, timeout=20)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        out = pd.DataFrame({"fecha": pd.to_datetime(df.iloc[:, 0], errors="coerce")})
        for col_raw, nom in ramas.items():
            if col_raw in df.columns:
                out[nom] = pd.to_numeric(df[col_raw], errors="coerce")
        if "total_sin_est" in df.columns:
            out["Total Privado"] = pd.to_numeric(df["total_sin_est"], errors="coerce")
        return out.dropna(subset=["fecha"]).sort_values("fecha").reset_index(drop=True)
    except Exception:
        return pd.DataFrame()

def _parse_tabla_oede_empresas(raw):
    filas = []
    for i in range(4, len(raw)):
        s_per = str(raw.iloc[i, 0]).strip() if pd.notna(raw.iloc[i, 0]) else ""
        m = re.search(r"([1-4])\D*trim\D*(19\d{2}|20\d{2})", norm(s_per))
        if not m:
            continue
        q, yr = int(m.group(1)), int(m.group(2))
        dt = pd.Timestamp(yr, (q - 1) * 3 + 1, 1)
        aperturas = pd.to_numeric(raw.iloc[i, 1], errors="coerce")
        cierres = pd.to_numeric(raw.iloc[i, 6], errors="coerce")
        neto = pd.to_numeric(raw.iloc[i, 8], errors="coerce")
        activas = pd.to_numeric(raw.iloc[i, 9], errors="coerce")
        if pd.notna(activas) and activas > 100000:
            filas.append({
                "fecha": dt,
                "aperturas": float(aperturas) if pd.notna(aperturas) else np.nan,
                "cierres": float(cierres) if pd.notna(cierres) else np.nan,
                "cambio_neto": float(neto) if pd.notna(neto) else (float(aperturas - cierres) if pd.notna(aperturas) and pd.notna(cierres) else np.nan),
                "empresas_activas": float(activas),
            })
    return pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True) if filas else pd.DataFrame()

@st.cache_data(ttl=TTL_TRIMESTRAL, show_spinner=False)
def cargar_empresas_oede():
    """Demografía de Empresas Empleadoras (OEDE / ARCA — Secretaría de Trabajo): Total activas, Aperturas, Cierres y Cambio Neto."""
    url_pag = "https://www.argentina.gob.ar/trabajo/estadisticas/oede-estadisticas-nacionales"
    urls_xls = []
    try:
        rp = SESSION.get(url_pag, verify=False, timeout=15)
        if rp.status_code == 200:
            soup = BeautifulSoup(rp.text, "html.parser")
            for a in soup.find_all("a", href=True):
                h = a["href"].strip().replace("blank:#", "")
                if "flujos_de_creacion_y_destruccion_de_empleo" in h.lower() and ".xls" in h.lower():
                    urls_xls.append(urljoin("https://www.argentina.gob.ar", h))
    except Exception:
        pass
    urls_xls.append("https://www.argentina.gob.ar/sites/default/files/flujos_de_creacion_y_destruccion_de_empleo_3.xlsx")

    for u in list(dict.fromkeys(urls_xls)):
        try:
            rx = SESSION.get(u, verify=False, timeout=25)
            if rx.status_code != 200 or len(rx.content) < 20000:
                continue
            xls = pd.ExcelFile(io.BytesIO(rx.content))
            df_des = _parse_tabla_oede_empresas(pd.read_excel(xls, sheet_name="T5", header=None)) if "T5" in xls.sheet_names else pd.DataFrame()
            df_orig = _parse_tabla_oede_empresas(pd.read_excel(xls, sheet_name="T4", header=None)) if "T4" in xls.sheet_names else pd.DataFrame()
            if not df_des.empty or not df_orig.empty:
                return {"desest": df_des, "original": df_orig, "url_fuente": u}
        except Exception:
            continue
    return {"desest": pd.DataFrame(), "original": pd.DataFrame(), "url_fuente": None}

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_salarios_indec_ripte():
    """Índice de Salarios INDEC (Privado Reg., Público, No Reg. e Índice General) + RIPTE mensual en pesos."""
    url_sal = "https://infra.datos.gob.ar/catalog/sspm/dataset/149/distribution/149.1/download/indice-salarios-periodicidad-mensual-base-octubre-2016.csv"
    url_rip = "https://infra.datos.gob.ar/catalog/sspm/dataset/158/distribution/158.1/download/remuneracion-imponible-promedio-trabajadores-estables-ripte-total-pais-pesos-serie-mensual.csv"
    df_sal, df_rip = pd.DataFrame(), pd.DataFrame()
    try:
        rs = SESSION.get(url_sal, timeout=20)
        if rs.status_code == 200:
            ds = pd.read_csv(io.StringIO(rs.text))
            df_sal = pd.DataFrame({
                "fecha": pd.to_datetime(ds.iloc[:, 0], errors="coerce"),
                "general": pd.to_numeric(ds.get("indice_salarios"), errors="coerce"),
                "registrado": pd.to_numeric(ds.get("indice_salarios_registrado"), errors="coerce"),
                "privado_reg": pd.to_numeric(ds.get("indice_salarios_registrado_sector_privado"), errors="coerce"),
                "publico": pd.to_numeric(ds.get("indice_salarios_registrado_sector_publico"), errors="coerce"),
                "no_registrado": pd.to_numeric(ds.get("indice_salarios_no_registrado_sector_privado"), errors="coerce"),
            }).dropna(subset=["fecha", "general"]).sort_values("fecha").reset_index(drop=True)
    except Exception:
        pass
    try:
        rr = SESSION.get(url_rip, timeout=20)
        if rr.status_code == 200:
            dr = pd.read_csv(io.StringIO(rr.text))
            df_rip = pd.DataFrame({
                "fecha": pd.to_datetime(dr.iloc[:, 0], errors="coerce"),
                "ripte": pd.to_numeric(dr.iloc[:, 1], errors="coerce"),
            }).dropna(subset=["fecha", "ripte"]).sort_values("fecha").reset_index(drop=True)
    except Exception:
        pass
    return df_sal, df_rip

@st.cache_data(ttl=TTL_TRIMESTRAL, show_spinner=False)
def cargar_pobreza_indigencia_indec():
    """Incidencia semestral de la Pobreza e Indigencia en 31 aglomerados urbanos (INDEC — EPH, Cuadro 1)."""
    anios_s = [str(y)[2:] for y in [HOY.year + 1, HOY.year, HOY.year - 1]]
    urls = []
    for yy in anios_s:
        for mm in ["09", "03"]:
            urls.append(f"https://www.indec.gob.ar/ftp/cuadros/sociedad/cuadros_informe_pobreza_{mm}_{yy}.xls")
    for u_fijo in [
        "https://www.indec.gob.ar/ftp/cuadros/sociedad/cuadros_informe_pobreza_09_26.xls",
        "https://www.indec.gob.ar/ftp/cuadros/sociedad/cuadros_informe_pobreza_03_26.xls",
    ]:
        if u_fijo not in urls:
            urls.append(u_fijo)

    for u in urls:
        try:
            r = SESSION.get(u, verify=False, timeout=20)
            if r.status_code != 200 or len(r.content) < 20000:
                continue
            raw = pd.read_excel(io.BytesIO(r.content), sheet_name="Cuadro 1", header=None)
            # Buscar fila de encabezados de semestres
            r_hdr = None
            for i in range(min(10, len(raw))):
                txt_row = " ".join(norm(raw.iloc[i, j]) for j in range(min(6, raw.shape[1])) if pd.notna(raw.iloc[i, j]))
                if "semestre" in txt_row:
                    r_hdr = i
                    break
            if r_hdr is None:
                continue

            # Buscar filas de Pobreza (Hogares/Personas) e Indigencia (Hogares/Personas)
            sec = None
            idx_map = {}
            for i in range(r_hdr + 1, min(r_hdr + 18, len(raw))):
                lbl = norm(raw.iloc[i, 0]) if pd.notna(raw.iloc[i, 0]) else ""
                if "pobreza" in lbl:
                    sec = "pobreza"
                elif "indigencia" in lbl:
                    sec = "indigencia"
                elif lbl == "hogares" and sec:
                    idx_map[f"{sec}_hogares"] = i
                elif lbl == "personas" and sec:
                    idx_map[f"{sec}_personas"] = i

            if len(idx_map) < 4:
                continue

            filas = []
            for j in range(1, raw.shape[1]):
                s_col = str(raw.iloc[r_hdr, j]).strip() if pd.notna(raw.iloc[r_hdr, j]) else ""
                m = re.search(r"([12])\D*semestre\D*(20\d{2})", norm(s_col))
                if not m:
                    continue
                sem, yr = int(m.group(1)), int(m.group(2))
                dt = pd.Timestamp(yr, 1 if sem == 1 else 7, 1)
                item = {"fecha": dt, "semestre": f"{sem}S {yr}"}
                for k, r_i in idx_map.items():
                    item[k] = a_num_smart(pd.Series([raw.iloc[r_i, j]])).iloc[0]
                if pd.notna(item.get("pobreza_personas")):
                    filas.append(item)
            if filas:
                return pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
        except Exception:
            continue
    return pd.DataFrame()

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_salarios_oede():
    """Salario promedio, mediana y salarios promedio por sector de actividad del sector privado registrado (OEDE / SIPA)."""
    url_pag = "https://www.argentina.gob.ar/trabajo/estadisticas/oede-estadisticas-nacionales"
    urls_xls = []
    try:
        rp = SESSION.get(url_pag, verify=False, timeout=15)
        if rp.status_code == 200:
            soup = BeautifulSoup(rp.text, "html.parser")
            for a in soup.find_all("a", href=True):
                h = a["href"].strip().replace("blank:#", "")
                if "nacional_serie_remuneraciones_mensual" in h.lower() and ".xls" in h.lower():
                    urls_xls.append(urljoin("https://www.argentina.gob.ar", h))
    except Exception:
        pass
    urls_xls.append("https://www.argentina.gob.ar/sites/default/files/nacional_serie_remuneraciones_mensual_12.xlsx")

    ciiu_map = {
        "A": "Agricultura y ganadería",
        "B": "Pesca",
        "C": "Minería, petróleo y gas",
        "D": "Industria manufacturera",
        "E": "Electricidad, gas y agua",
        "F": "Construcción",
        "G": "Comercio y reparaciones",
        "H": "Hoteles y restaurantes",
        "I": "Transporte y comunicaciones",
        "J": "Intermediación financiera",
        "K": "Servicios empresariales e inmob.",
        "M": "Enseñanza privada",
        "N": "Salud y servicios sociales",
        "O": "Servicios comunitarios y pers.",
        "Total": "Promedio Total Privado",
    }

    for u in list(dict.fromkeys(urls_xls)):
        try:
            rx = SESSION.get(u, verify=False, timeout=25)
            if rx.status_code != 200 or len(rx.content) < 50000:
                continue
            bio = io.BytesIO(rx.content)
            xls = pd.ExcelFile(bio)

            # C 1: Remuneración promedio
            df_prom = pd.DataFrame()
            if "C 1" in xls.sheet_names:
                c1 = pd.read_excel(xls, sheet_name="C 1", header=None)
                c1["fecha"] = pd.to_datetime(c1.iloc[:, 0], errors="coerce")
                c1 = c1.dropna(subset=["fecha"])
                df_prom = pd.DataFrame({
                    "fecha": c1["fecha"],
                    "promedio_total": pd.to_numeric(c1.iloc[:, 2], errors="coerce"),
                    "promedio_normal": pd.to_numeric(c1.iloc[:, 5], errors="coerce"),
                }).dropna(subset=["promedio_total"]).sort_values("fecha").reset_index(drop=True)

            # C 2: Mediana
            if "C 2" in xls.sheet_names and not df_prom.empty:
                c2 = pd.read_excel(xls, sheet_name="C 2", header=None)
                c2["fecha"] = pd.to_datetime(c2.iloc[:, 0], errors="coerce")
                c2 = c2.dropna(subset=["fecha"])
                df_med = pd.DataFrame({
                    "fecha": c2["fecha"],
                    "mediana_total": pd.to_numeric(c2.iloc[:, 2], errors="coerce"),
                    "mediana_normal": pd.to_numeric(c2.iloc[:, 5], errors="coerce"),
                }).dropna(subset=["mediana_total"])
                df_prom = pd.merge(df_prom, df_med, on="fecha", how="left")

            # C 5.2: Remuneración promedio normal y permanente (sin aguinaldo) por rama CIIU
            df_sec = pd.DataFrame()
            sh_sec = "C 5.2" if "C 5.2" in xls.sheet_names else ("C 5.1" if "C 5.1" in xls.sheet_names else None)
            if sh_sec:
                c5 = pd.read_excel(xls, sheet_name=sh_sec, header=None)
                hdr = [str(x).strip() if pd.notna(x) else "" for x in c5.iloc[4].tolist()]
                c5_dat = c5.iloc[5:].copy()
                c5_dat["fecha"] = pd.to_datetime(c5_dat.iloc[:, 0], errors="coerce")
                c5_dat = c5_dat.dropna(subset=["fecha"])
                out_s = {"fecha": c5_dat["fecha"].values}
                for j, code in enumerate(hdr):
                    if code in ciiu_map and j < c5_dat.shape[1]:
                        out_s[ciiu_map[code]] = pd.to_numeric(c5_dat.iloc[:, j], errors="coerce").values
                df_sec = pd.DataFrame(out_s).dropna(subset=["fecha"]).sort_values("fecha").reset_index(drop=True)

            if not df_prom.empty or not df_sec.empty:
                return {"resumen": df_prom, "sectores": df_sec}
        except Exception:
            continue
    return {"resumen": pd.DataFrame(), "sectores": pd.DataFrame()}



