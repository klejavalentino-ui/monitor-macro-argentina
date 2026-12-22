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
TEAL_OSCURO = "#0F766E"

MESES_ES = {
    1: "Ene", 2: "Feb", 3: "Mar", 4: "Abr", 5: "May", 6: "Jun",
    7: "Jul", 8: "Ago", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dic"
}
MES_PREFIX_MAP = {
    "ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
    "jul": 7, "ago": 8, "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12
}

# ------------------------------------------------------------------
# 1. FORMATO, NORMALIZACIÓN Y ESTANDARIZACIÓN VISUAL DE GRÁFICOS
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
    """Convierte cualquier celda de encabezado de fecha en Excel del INDEC a Timestamp(año, mes, 1)."""
    if pd.isna(v):
        return None
    if isinstance(v, (datetime.datetime, pd.Timestamp)):
        if 1990 <= v.year <= 2035:
            return pd.Timestamp(v.year, v.month, 1)
        return None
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
    altura=None
):
    """Estandarización global de gráficos Plotly:
    - Elimina '(Mes/Año)' y nombres técnicos internos ('var_mensual=', 'descripcion=').
    - En series mensuales: TODOS los meses (eje y tooltip) se muestran en español corto (Ene 26, Feb 26...), con ticks cada 2 meses.
    - Máximo 2 decimales en tooltips.
    """
    fmt_num = f",.{dec_hover}f"
    layout_upd = {
        "hovermode": "y unified" if horizontal else "x unified",
        "margin": dict(t=55, b=42, l=50, r=25),
    }
    if altura:
        layout_upd["height"] = altura

    # Limpieza global de hovertemplates inyectados por plotly.express
    for tr in fig.data:
        if getattr(tr, "type", "") == "pie":
            continue
        if horizontal:
            if len(fig.data) == 1:
                tr.hovertemplate = f"%{{x:{fmt_num}}}{sufijo_y}<extra></extra>"
            else:
                tr.hovertemplate = None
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
            # Convertir eje mensual a categorías ordenadas en español (evita el salto entre 10/2024 y Nov 24)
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
                        nuevo_x = []
                        for x in xs:
                            dt = pd.to_datetime(x, errors="coerce")
                            nuevo_x.append(fmt_mes_corto(dt) if pd.notna(dt) else x)
                        tr.x = nuevo_x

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
    return fig

# ------------------------------------------------------------------
# 2. CONECTORES OFICIALES CON CACHÉ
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
            r = requests.get(
                "https://datos.gob.ar/api/3/action/package_search",
                params={"q": query_busqueda, "rows": 8},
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
            low = href.lower()
            if ".xls" in low or ".csv" in low:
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
# 3. INFLACIÓN: IPC GENERAL, DIVISIONES, CATEGORÍAS E IPIM MAYORISTA
# ------------------------------------------------------------------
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

    df = df[df[col_desc].notna()].copy()
    df["descripcion"] = df[col_desc].astype(str).str.strip()
    df = df[~df["descripcion"].str.lower().isin(["", "nan", "none"])].copy()

    per_str = df[col_per].astype(str).str.strip().str.replace(r"[^0-9]", "", regex=True)
    df["fecha"] = pd.to_datetime(per_str.str[:6] + "01", format="%Y%m%d", errors="coerce")
    df["desc_norm"] = df["descripcion"].apply(norm)
    df["indice"] = a_num_smart(df[col_ind]) if col_ind else np.nan
    df["var_mensual"] = a_num_smart(df[col_vm]) if col_vm else np.nan
    df["var_interanual"] = a_num_smart(df[col_via]) if col_via else np.nan
    return df.dropna(subset=["fecha"]).sort_values("fecha").reset_index(drop=True)

@st.cache_data(ttl=3600)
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

@st.cache_data(ttl=3600)
def cargar_ipc_categorias():
    """Devuelve DataFrame mensual con Nivel General, IPC Núcleo, Estacional y Regulados.
    Prioriza el Excel oficial sh_ipc_MM_YY.xls del INDEC (actualizado al último dato) y respalda en datos.gob.ar.
    """
    candidatos = []

    # Fuente 1: Excel oficial del INDEC (sh_ipc_12_26.xls, sh_ipc_11_26.xls, etc.)
    try:
        meses_ref = pd.date_range(end=pd.Timestamp(HOY.year, HOY.month, 1), periods=4, freq="MS")[::-1]
        for dt_pub in meses_ref:
            u_xls = f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_ipc_{dt_pub.month:02d}_{str(dt_pub.year)[2:]}.xls"
            rx = requests.get(u_xls, headers=HEADERS, verify=False, timeout=25)
            if rx.status_code != 200:
                continue
            xls = pd.ExcelFile(io.BytesIO(rx.content))
            hoja = next((s for s in xls.sheet_names if "indice" in norm(s) and "nacional" in norm(s)), None)
            if not hoja:
                hoja = next((s for s in xls.sheet_names if "indice" in norm(s)), None)
            if not hoja:
                continue
            raw = pd.read_excel(xls, sheet_name=hoja, header=None)

            fila_fechas, fechas_map = None, {}
            for i in range(min(20, len(raw))):
                temp_f = {}
                for j in range(1, raw.shape[1]):
                    dt_c = _parsear_celda_fecha_excel(raw.iloc[i, j])
                    if dt_c is not None:
                        temp_f[j] = dt_c
                if len(temp_f) >= 24:
                    fila_fechas, fechas_map = i, temp_f
                    break

            if fila_fechas is not None:
                inicio_nac = fila_fechas
                for i in range(fila_fechas, min(fila_fechas + 40, len(raw))):
                    if "total nacional" in norm(raw.iloc[i, 0]):
                        inicio_nac = i
                        break
                filas_cat = {}
                for i in range(inicio_nac, min(inicio_nac + 60, len(raw))):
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
                if len(filas_cat) >= 4:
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

    # Fuente 2: CSV oficial de apertura por categorías en datos.gob.ar (CKAN)
    try:
        df_ck = obtener_csv_ckan_inteligente(
            [
                "sspm-indice-precios-al-consumidor-nacional-ipc",
                "sspm-indice-precios-al-consumidor-nacional-ipc-base-diciembre-2016",
            ],
            "indice precios al consumidor apertura por categorias",
            palabras_recurso=["categorias", "apertura", "mensual"],
            excluir_recurso=["variacion", "tasa", "divisiones"],
            min_cols=4
        )
        if not df_ck.empty:
            col_f = df_ck.columns[0]
            c_ng = buscar_columna(df_ck, ["nivel_general|ng", "nacional"])
            c_nu = buscar_columna(df_ck, ["nucleo", "nacional"])
            c_es = buscar_columna(df_ck, ["estacional", "nacional"])
            c_re = buscar_columna(df_ck, ["regulad", "nacional"])
            cols_ok = {"Nivel General": c_ng, "IPC Núcleo": c_nu, "Estacional": c_es, "Regulados": c_re}
            cols_ok = {k: v for k, v in cols_ok.items() if v is not None}
            if len(cols_ok) >= 4:
                d2 = df_ck[[col_f] + list(cols_ok.values())].copy()
                d2.columns = ["fecha"] + list(cols_ok.keys())
                d2 = d2.dropna(subset=["fecha"]).sort_values("fecha").reset_index(drop=True)
                for c in cols_ok.keys():
                    d2[f"{c}_m"] = d2[c].pct_change(fill_method=None) * 100.0
                    d2[f"{c}_ia"] = d2[c].pct_change(12, fill_method=None) * 100.0
                candidatos.append(d2)
    except Exception:
        pass

    # Fuente 3: Respaldo por API de búsqueda oficial de datos.gob.ar (queries amplias incluyendo Estacional)
    if not candidatos:
        try:
            ids_cat = {"Nivel General": "145.3_INGNACNAL_DICI_M_15"}
            regiones_exc = ["gba", "pampeana", "noa", "nea", "cuyo", "patagonia", "variacion", "tasa"]
            busquedas = [
                ("IPC Núcleo", ["ipc nucleo nacional", "nucleo nacional"], "nucleo"),
                ("Estacional", ["ipc estacional nacional", "estacional nacional", "estacionales nacional"], "estacional"),
                ("Regulados", ["ipc regulados nacional", "regulados nacional"], "regulad"),
            ]
            for etq, queries, inc in busquedas:
                for q in queries:
                    r = requests.get(URL_SEARCH_DG, params={"q": q, "limit": 25}, headers=HEADERS, timeout=20)
                    if r.status_code != 200:
                        continue
                    hits = []
                    for it in r.json().get("data", []):
                        fld = it.get("field") or {}
                        dn = norm(fld.get("description", ""))
                        if inc in dn and ("nacional" in dn or "total" in dn) and not any(rx in dn for rx in regiones_exc):
                            hits.append((fld.get("id"), str(fld.get("time_index_end", ""))[:10]))
                    if hits:
                        hits.sort(key=lambda x: x[1], reverse=True)
                        ids_cat[etq] = hits[0][0]
                        break
            if len(ids_cat) >= 3:
                d3 = cargar_datos_gob(",".join(ids_cat.values()), start_date="2016-12-01")
                d3.columns = ["fecha"] + list(ids_cat.keys())
                for c in ids_cat.keys():
                    d3[f"{c}_m"] = d3[c].pct_change(fill_method=None) * 100.0
                    d3[f"{c}_ia"] = d3[c].pct_change(12, fill_method=None) * 100.0
                candidatos.append(d3)
        except Exception:
            pass

    if not candidatos:
        return pd.DataFrame()
    # Priorizar el dataset que tenga las 4 series y la fecha más reciente
    return max(candidatos, key=lambda d: (sum(1 for c in ["IPC Núcleo", "Estacional", "Regulados"] if c in d.columns), d["fecha"].max()))

@st.cache_data(ttl=3600)
def cargar_ipim_mayorista():
    """Descarga IPIM (Nivel General, Nacionales e Importados) usando 3 fuentes oficiales independientes."""
    candidatos = []

    # Fuente 1: Planillas Excel directas del FTP del INDEC (soporta formato vertical y horizontal)
    urls_probar = [
        "https://www.indec.gob.ar/ftp/cuadros/economia/series_sipm_dic2015.xls",
        "https://www.indec.gob.ar/ftp/cuadros/economia/sh_sipm.xls",
        "https://www.indec.gob.ar/ftp/cuadros/economia/sipm_base2015.xls",
    ]
    meses_ref = pd.date_range(end=pd.Timestamp(HOY.year, HOY.month, 1), periods=3, freq="MS")[::-1]
    for dt_p in meses_ref:
        mm, yy = f"{dt_p.month:02d}", str(dt_p.year)[2:]
        urls_probar.append(f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_sipm_{mm}_{yy}.xls")
        urls_probar.append(f"https://www.indec.gob.ar/ftp/cuadros/economia/indice_sipm_{mm}_{yy}.xls")

    for url in dict.fromkeys(urls_probar):
        try:
            r = requests.get(url, headers=HEADERS, verify=False, timeout=25)
            if r.status_code != 200:
                continue
            xls = pd.ExcelFile(io.BytesIO(r.content))
            hojas = sorted(xls.sheet_names, key=lambda s: (0 if "ipim" in norm(s) else 1))
            for hoja in hojas:
                hn = norm(hoja)
                if hn in {"indice", "notas", "portada", "glosario"}:
                    continue
                raw = pd.read_excel(xls, sheet_name=hoja, header=None)
                if raw.shape[0] < 12 or raw.shape[1] < 3:
                    continue

                # Caso A: Formato vertical (fechas en filas, categorías en columnas)
                col_ng, col_nac, col_imp = None, None, None
                for j in range(raw.shape[1]):
                    col_hdr = " ".join(norm(raw.iloc[i, j]) for i in range(min(15, len(raw))) if pd.notna(raw.iloc[i, j]))
                    if "nivel general" in col_hdr and col_ng is None:
                        col_ng = j
                    elif "productos nacionales" in col_hdr and "primario" not in col_hdr and "manufactur" not in col_hdr and col_nac is None:
                        col_nac = j
                    elif "productos importados" in col_hdr and col_imp is None:
                        col_imp = j

                if col_ng is not None:
                    filas, anio_act = [], None
                    for i in range(3, len(raw)):
                        c0 = raw.iloc[i, 0]
                        c1 = raw.iloc[i, 1] if raw.shape[1] > 1 else None
                        dt, anio_act = _parsear_fecha_fila_indec(c0, c1, anio_act)
                        if dt is None:
                            continue
                        v_ng = a_num_smart(pd.Series([raw.iloc[i, col_ng]])).iloc[0]
                        if pd.notna(v_ng) and v_ng > 30:
                            item = {"fecha": dt, "ipim": v_ng}
                            if col_nac is not None:
                                item["nacionales"] = a_num_smart(pd.Series([raw.iloc[i, col_nac]])).iloc[0]
                            if col_imp is not None:
                                item["importados"] = a_num_smart(pd.Series([raw.iloc[i, col_imp]])).iloc[0]
                            filas.append(item)
                    if len(filas) >= 18:
                        candidatos.append(pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True))
                        break

                # Caso B: Formato horizontal (fechas en una fila de encabezado, rubros en col 0)
                fila_f, fmap = None, {}
                for i in range(min(15, len(raw))):
                    tf = {}
                    for j in range(1, raw.shape[1]):
                        dt_c = _parsear_celda_fecha_excel(raw.iloc[i, j])
                        if dt_c is not None:
                            tf[j] = dt_c
                    if len(tf) >= 18:
                        fila_f, fmap = i, tf
                        break
                if fila_f is not None:
                    r_ng, r_nac, r_imp = None, None, None
                    for i in range(fila_f + 1, min(fila_f + 35, len(raw))):
                        lbl = norm(raw.iloc[i, 0])
                        if "nivel general" in lbl and r_ng is None:
                            r_ng = i
                        elif "productos nacionales" in lbl and r_nac is None:
                            r_nac = i
                        elif "productos importados" in lbl and r_imp is None:
                            r_imp = i
                    if r_ng is not None:
                        cols_ord = sorted(fmap.keys())
                        d_h = {"fecha": [fmap[j] for j in cols_ord], "ipim": [a_num_smart(pd.Series([raw.iloc[r_ng, j]])).iloc[0] for j in cols_ord]}
                        if r_nac is not None:
                            d_h["nacionales"] = [a_num_smart(pd.Series([raw.iloc[r_nac, j]])).iloc[0] for j in cols_ord]
                        if r_imp is not None:
                            d_h["importados"] = [a_num_smart(pd.Series([raw.iloc[r_imp, j]])).iloc[0] for j in cols_ord]
                        df_h = pd.DataFrame(d_h).dropna(subset=["fecha", "ipim"]).sort_values("fecha").reset_index(drop=True)
                        if len(df_h) >= 18:
                            candidatos.append(df_h)
                            break
            if candidatos:
                break
        except Exception:
            continue

    # Fuente 2: CSV oficial de SIPM/IPIM desde el catálogo CKAN de datos.gob.ar
    try:
        df_ck = obtener_csv_ckan_inteligente(
            [
                "sspm-sistema-indices-precios-mayoristas-sipm-base-diciembre-2015",
                "sspm-indice-precios-internos-al-por-mayor-ipim-dic-2015-100",
                "sspm-sistema-indices-precios-mayoristas",
            ],
            "sistema indices precios mayoristas ipim",
            palabras_recurso=["ipim", "sipm", "2015", "mensual"],
            excluir_recurso=["1993", "anual", "trimestral", "ipib", "ipp"],
            min_cols=2
        )
        if not df_ck.empty:
            col_f = df_ck.columns[0]
            c_ng = buscar_columna(df_ck, ["ipim", "nivel_general|general"], excluir=["var", "1993"])
            if not c_ng:
                c_ng = buscar_columna(df_ck, ["nivel_general"], excluir=["ipib", "ipp", "var", "1993"])
            c_nac = buscar_columna(df_ck, ["nacionales"], excluir=["primario", "manufactur", "ipib", "ipp", "var"])
            c_imp = buscar_columna(df_ck, ["importados"], excluir=["ipib", "ipp", "var"])
            if c_ng:
                d_ck = pd.DataFrame({"fecha": df_ck[col_f], "ipim": df_ck[c_ng]})
                if c_nac:
                    d_ck["nacionales"] = df_ck[c_nac]
                if c_imp:
                    d_ck["importados"] = df_ck[c_imp]
                d_ck = d_ck.dropna(subset=["fecha", "ipim"]).sort_values("fecha").reset_index(drop=True)
                if len(d_ck) >= 18:
                    candidatos.append(d_ck)
    except Exception:
        pass

    # Fuente 3: Respaldo directo por API de búsqueda de datos.gob.ar (sin exigir "diciembre 2015")
    if not candidatos:
        try:
            for q in ["ipim nivel general", "precios internos al por mayor nivel general"]:
                r = requests.get(URL_SEARCH_DG, params={"q": q, "limit": 25}, headers=HEADERS, timeout=20)
                if r.status_code != 200:
                    continue
                hits = []
                for it in r.json().get("data", []):
                    fld = it.get("field") or {}
                    dn = norm(fld.get("description", ""))
                    if ("ipim" in dn or "por mayor" in dn) and "nivel general" in dn and not any(e in dn for e in ["variacion", "1993", "ipib", "ipp", "tasa"]):
                        hits.append((fld.get("id"), str(fld.get("time_index_end", ""))[:10]))
                if hits:
                    hits.sort(key=lambda x: x[1], reverse=True)
                    df_ip3 = cargar_datos_gob(hits[0][0], start_date="2016-01-01")
                    df_ip3.columns = ["fecha", "ipim"]
                    candidatos.append(df_ip3.dropna().sort_values("fecha").reset_index(drop=True))
                    break
        except Exception:
            pass

    if not candidatos:
        return pd.DataFrame()

    mejor = max(candidatos, key=lambda d: d["fecha"].max())
    mejor["var_mensual"] = mejor["ipim"].pct_change(fill_method=None) * 100.0
    mejor["var_interanual"] = mejor["ipim"].pct_change(12, fill_method=None) * 100.0
    if "nacionales" in mejor.columns:
        mejor["nac_m"] = mejor["nacionales"].pct_change(fill_method=None) * 100.0
    if "importados" in mejor.columns:
        mejor["imp_m"] = mejor["importados"].pct_change(fill_method=None) * 100.0
    return mejor

# ------------------------------------------------------------------
# 4. EMAE OFICIAL DIRECTO DEL INDEC
# ------------------------------------------------------------------
@st.cache_data(ttl=3600)
def cargar_emae_oficial():
    candidatos = []
    urls_indec = ["https://www.indec.gob.ar/ftp/cuadros/economia/sh_emae_mensual_base2004.xls"]
    for u in urls_indec:
        try:
            r = requests.get(u, headers=HEADERS, verify=False, timeout=35)
            if r.status_code != 200:
                continue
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
                    c0 = raw.iloc[i, 0]
                    c1 = raw.iloc[i, 1] if raw.shape[1] > 1 else None
                    dt, anio_act = _parsear_fecha_fila_indec(c0, c1, anio_act)
                    if dt is None:
                        continue
                    vo = a_num_smart(pd.Series([raw.iloc[i, col_orig]])).iloc[0]
                    vd = a_num_smart(pd.Series([raw.iloc[i, col_des]])).iloc[0]
                    vt = a_num_smart(pd.Series([raw.iloc[i, col_tend]])).iloc[0] if col_tend is not None else np.nan
                    if pd.notna(vo) and pd.notna(vd) and vo > 40:
                        filas.append({"fecha": dt, "original": vo, "desest": vd, "tendencia": vt})
                if len(filas) >= 24:
                    candidatos.append(pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True))
                    break
        except Exception:
            continue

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

@st.cache_data(ttl=3600)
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
                        nv_clean = re.sub(r"^[A-Z]\s*[-–]\s*", "", nv).strip()
                        nombres_cols[j] = nv_clean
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

    try:
        df_ck = obtener_csv_ckan_inteligente(
            ["sspm-estimador-mensual-actividad-economica-emae-base-2004"],
            "estimador mensual actividad economica emae sectores",
            palabras_recurso=["mensual", "sectores", "emae"],
            excluir_recurso=["desestacionalizada"],
            min_cols=10
        )
        if not df_ck.empty:
            df_ck = df_ck.rename(columns={df_ck.columns[0]: "fecha"})
            candidatos.append(df_ck)
    except Exception:
        pass

    if not candidatos:
        return pd.DataFrame()
    return max(candidatos, key=lambda d: d["fecha"].max())

# ------------------------------------------------------------------
# 5. BCRA (CATÁLOGO, SERIES, TC, BALANCE) Y DEUDA MECON
# ------------------------------------------------------------------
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

@st.cache_data(ttl=3600)
def cargar_tasa_referencia_ult():
    try:
        cat = cargar_catalogo_bcra()
        pruebas = [
            ("TAMAR Bancos Privados", ["tamar", "privados"], ["tea", "dolares", "me"]),
            ("BADLAR Bancos Privados", ["badlar", "privados"], ["tea", "dolares", "me"]),
        ]
        for nom, inc, exc in pruebas:
            iv, _ = buscar_id_bcra(cat, inc, excluir=exc, solo_diaria=True)
            if iv:
                s = cargar_bcra_serie(iv, desde="2024-01-01")
                if not s.empty:
                    return nom, float(s.iloc[-1]["valor"]), s.iloc[-1]["fecha"].strftime("%d/%m/%Y")
    except Exception:
        pass
    for nom, iv in [("TAMAR Bancos Privados", 44), ("BADLAR Bancos Privados", 7)]:
        try:
            s = cargar_bcra_serie(iv, desde="2024-01-01")
            if not s.empty:
                return nom, float(s.iloc[-1]["valor"]), s.iloc[-1]["fecha"].strftime("%d/%m/%Y")
        except Exception:
            continue
    return "Tasa de Referencia", None, "—"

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
    resultado = {"vencimientos": pd.DataFrame(), "stock_moneda": pd.DataFrame(), "url_fuente": None}
    try:
        df_d = obtener_csv_ckan_inteligente(
            [
                "sspm-deuda-publica",
                "sspm-deuda-bruta-administracion-central",
                "finanzas-deuda-publica-bruta-administracion-central",
            ],
            "deuda publica bruta administracion central moneda pesos dolares",
            palabras_recurso=["moneda", "deuda", "bruta"],
            excluir_recurso=["pbi", "porcentaje"],
            min_cols=3
        )
        if not df_d.empty:
            col_f = df_d.columns[0]
            c_pesos = buscar_columna(df_d, ["pesos|moneda_nacional|moneda_local"], excluir=["total", "porc", "pct"])
            c_usd = buscar_columna(df_d, ["dolar|moneda_extranjera|usd"], excluir=["total", "porc", "pct"])
            if c_pesos and c_usd:
                df_st = df_d[[col_f, c_pesos, c_usd]].dropna().copy()
                df_st.columns = ["fecha", "Pesos_USD_M", "Dolares_USD_M"]
                resultado["stock_moneda"] = df_st.sort_values("fecha").reset_index(drop=True)
                resultado["url_fuente"] = "Secretaría de Finanzas / datos.gob.ar"
    except Exception:
        pass

    urls_paginas = [
        "https://www.argentina.gob.ar/economia/finanzas/datos-mensuales-de-la-deuda",
        "https://www.argentina.gob.ar/economia/finanzas/datos-mensuales",
        "https://www.argentina.gob.ar/economia/finanzas/datos-mensuales-de-la-deuda/informes-mensuales",
    ]
    enlaces = []
    for pag in urls_paginas:
        for u, _ in _scrapear_links_excel(pag):
            if ".xls" in u.lower():
                enlaces.append(u)

    meses_pat = r"(ene|feb|mar|abr|may|jun|jul|ago|sep|oct|nov|dic|202\d|203\d)"
    for url_x in dict.fromkeys(enlaces):
        try:
            rx = requests.get(url_x, headers=HEADERS, verify=False, timeout=35)
            if rx.status_code != 200:
                continue
            xls = pd.ExcelFile(io.BytesIO(rx.content))
            hojas_ord = sorted(xls.sheet_names, key=lambda s: (0 if ("venc" in norm(s) or "perfil" in norm(s) or "serv" in norm(s)) else 1))
            for hoja in hojas_ord:
                raw = pd.read_excel(xls, sheet_name=hoja, header=None)
                if raw.shape[0] < 4 or raw.shape[1] < 3:
                    continue
                texto = " ".join(norm(x) for x in raw.head(25).values.ravel() if pd.notna(x))
                if not (("vencim" in texto or "perfil" in texto or "servicios" in texto or "amortiz" in texto)
                        and ("pesos" in texto or "moneda nacional" in texto or "moneda local" in texto)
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
                if hdr_idx is not None:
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
                        break

                r_per, r_pesos, r_usd = None, None, None
                cols_per = {}
                for i in range(min(20, len(raw))):
                    cp = {}
                    for j in range(1, raw.shape[1]):
                        v = raw.iloc[i, j]
                        sv = norm(v)
                        if isinstance(v, (datetime.datetime, pd.Timestamp)):
                            cp[j] = fmt_mes_es(v)
                        elif sv and re.search(meses_pat, sv) and "total" not in sv:
                            cp[j] = str(v).strip()[:12]
                    if len(cp) >= 4:
                        r_per, cols_per = i, cp
                        break
                if r_per is not None:
                    for i in range(r_per + 1, min(r_per + 25, len(raw))):
                        lbl = norm(raw.iloc[i, 0])
                        if ("pesos" in lbl or "moneda nacional" in lbl or "moneda local" in lbl) and r_pesos is None:
                            r_pesos = i
                        elif ("dolar" in lbl or "moneda extranjera" in lbl or "usd" in lbl) and r_usd is None:
                            r_usd = i
                    if r_pesos is not None and r_usd is not None:
                        filas = []
                        for j, p_lbl in cols_per.items():
                            vp = a_num_smart(pd.Series([raw.iloc[r_pesos, j]])).iloc[0]
                            vu = a_num_smart(pd.Series([raw.iloc[r_usd, j]])).iloc[0]
                            if pd.notna(vp) or pd.notna(vu):
                                filas.append({
                                    "Periodo": p_lbl,
                                    "Pesos_USD_M": 0.0 if pd.isna(vp) else float(vp),
                                    "Dolares_USD_M": 0.0 if pd.isna(vu) else float(vu),
                                })
                        if len(filas) >= 3:
                            resultado["vencimientos"] = pd.DataFrame(filas)
                            resultado["url_fuente"] = url_x
                            break
            if not resultado["vencimientos"].empty:
                break
        except Exception:
            continue

    return resultado
