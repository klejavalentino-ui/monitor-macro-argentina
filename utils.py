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
URL_SIPM_INDEC = "https://www.indec.gob.ar/ftp/cuadros/economia/series_sipm_dic2015.xls"
URL_IPC_CAT_173 = "https://infra.datos.gob.ar/catalog/sspm/dataset/173/distribution/173.1/download/ipc-categorias-tasas-variacionmensual-basedic-2016.csv"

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

AUTOR_DEFAULT = "Valentino Kleja"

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

def fmt_trim_corto(dt):
    if pd.isna(dt):
        return "—"
    ts = pd.Timestamp(dt)
    return f"T{(ts.month - 1) // 3 + 1} {str(ts.year)[2:]}"

def a_num_smart(serie):
    def _conv(v):
        if pd.isna(v):
            return np.nan
        if isinstance(v, (int, float, np.number)):
            return float(v)
        s = str(v).strip()
        # Eliminar llamadas a notas al pie del INDEC tipo "(1)", "(2)" y asteriscos
        s = re.sub(r"\(\d+\)", "", s)
        s = s.replace("%", "").replace("$", "").replace("*", "").replace(" ", "")
        if not s or s.lower() in {"na", "nan", "none", "...", "-", "s/d", "///", "///."}:
            return np.nan
        if "[" in s or "]" in s or ";" in s:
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

def _parsear_trimestre_celda(v):
    """Extrae número de trimestre (1..4) y año opcional desde textos típicos del INDEC."""
    if pd.isna(v):
        return None, None
    s = norm(str(v).replace("*", "").replace("º", "o").replace("°", "o"))
    if not s or any(k in s for k in ["total", "anual", "promedio", "variacion", "fuente"]):
        return None, None

    anio = None
    m_y = re.search(r"\b(19\d{2}|20\d{2})\b", s)
    if m_y:
        anio = int(m_y.group(1))

    q = None
    # Formatos: "1o trimestre", "3 trimestre", "2t", "t3", "q4", "1er trim"
    m_q = (
        re.search(r"\b([1-4])\s*(?:o|er|do|ro|to)?\s*(?:trim|trimestre|t)\b", s)
        or re.search(r"\b(?:t|q)\s*([1-4])\b", s)
        or re.search(r"\b([1-4])t\b", s)
    )
    if m_q:
        q = int(m_q.group(1))
    else:
        # Romanos estrictos: IV, III, II, I
        if re.search(r"\biv\b", s):
            q = 4
        elif re.search(r"\biii\b", s):
            q = 3
        elif re.search(r"\bii\b", s):
            q = 2
        elif re.search(r"\bi\b", s) and not re.search(r"\b(pib|ipc|ipi|isac|ipim)\b", s):
            q = 1
        elif re.fullmatch(r"[1-4](?:\.0)?", s):
            q = int(float(s))

    # Año corto de 2 dígitos si vino junto a trimestre (ej. "2T 16" o "III 26")
    if q is not None and anio is None:
        m_y2 = re.search(r"(?:trim\w*|t|iv|iii|ii|i)\s*[-/\s]+(\d{2})\b", s)
        if m_y2:
            anio = 2000 + int(m_y2.group(1))

    return q, anio

def _trim_a_fecha(anio, trim):
    return pd.Timestamp(int(anio), int(trim) * 3 - 2, 1)

def _ultimos_meses_sufijos(n_meses=15):
    meses_ref = pd.date_range(end=pd.Timestamp(HOY.year, HOY.month, 1), periods=n_meses, freq="MS")[::-1]
    return [(dt.month, dt.year, f"{dt.month:02d}_{str(dt.year)[2:]}") for dt in meses_ref]

def estilizar_fig(
    fig,
    titulo_x=None,
    titulo_y=None,
    es_fecha=True,
    es_diaria=False,
    es_trimestral=False,
    horizontal=False,
    zoom_y=False,
    dec_hover=2,
    sufijo_y="",
    altura=None,
    fuente="INDEC / BCRA / MECON",
    autor=AUTOR_DEFAULT,
    mostrar_firma=True
):
    """Estandarización global de gráficos:
    - Series mensuales: eje X categórico ordenado en español corto (Ene 24, Mar 24...).
    - Series trimestrales: eje X en formato T1 24, T2 24...
    - Máximo 2 decimales en tooltips.
    - Pie interno con autoría (Valentino Kleja) que se conserva al copiar o descargar PNG.
    """
    fmt_num = f",.{dec_hover}f"
    margen_inf = 74 if mostrar_firma else 42
    layout_upd = {
        "hovermode": "y unified" if horizontal else "x unified",
        "margin": dict(t=58, b=margen_inf, l=50, r=25),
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
            if not getattr(tr, "hovertemplate", None):
                tr.hovertemplate = None
            if not getattr(tr, "name", None):
                tr.name = titulo_y or "Valor"

    if horizontal:
        layout_upd["xaxis"] = dict(hoverformat=fmt_num, ticksuffix=sufijo_y)
        if titulo_x:
            layout_upd["xaxis"]["title"] = titulo_x
    else:
        if es_fecha and es_trimestral:
            fechas_q = []
            for tr in fig.data:
                xs = getattr(tr, "x", None)
                if xs is not None:
                    for x in xs:
                        dt = pd.to_datetime(x, errors="coerce")
                        if pd.notna(dt):
                            fechas_q.append(pd.Timestamp(dt.year, ((dt.month - 1) // 3) * 3 + 1, 1))
            if len(set(fechas_q)) >= 2:
                fechas_ord = sorted(set(fechas_q))
                master_labels = [fmt_trim_corto(d) for d in fechas_ord]
                for tr in fig.data:
                    xs = getattr(tr, "x", None)
                    if xs is not None:
                        tr.x = [
                            fmt_trim_corto(pd.to_datetime(x, errors="coerce"))
                            if pd.notna(pd.to_datetime(x, errors="coerce")) else x
                            for x in xs
                        ]
                paso = 1 if len(master_labels) <= 16 else (2 if len(master_labels) <= 32 else 4)
                tick_labels = master_labels[::paso]
                if master_labels[-1] not in tick_labels:
                    tick_labels.append(master_labels[-1])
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

        elif es_fecha and not es_diaria:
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

    # Pie interno con autoría visible al copiar/descargar el gráfico
    if mostrar_firma:
        anns = list(fig.layout.annotations) if fig.layout.annotations else []
        ya_firmado = any("Elaboración:" in str(getattr(a, "text", "")) for a in anns)
        if not ya_firmado:
            texto_pie = f"<b>Elaboración:</b> {autor}  ·  <b>Fuente:</b> {fuente}" if fuente else f"<b>Elaboración:</b> {autor}"
            fig.add_annotation(
                text=texto_pie,
                xref="paper", yref="paper",
                x=0, y=0,
                xanchor="left", yanchor="top",
                yshift=-46,
                showarrow=False,
                font=dict(size=10.5, color="#64748B")
            )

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

def _extraer_fechas_trimestrales_horizontales(raw, max_rows=20):
    """Detecta encabezados horizontales trimestrales (años combinados arriba + trimestres abajo)."""
    for i in range(min(max_rows, len(raw))):
        q_cols = {}
        y_direct = {}
        for j in range(1, raw.shape[1]):
            q, yr = _parsear_trimestre_celda(raw.iloc[i, j])
            if q is not None:
                q_cols[j] = q
                if yr is not None:
                    y_direct[j] = yr
        if len(q_cols) < 6:
            continue

        cols_ord = sorted(q_cols.keys())
        anios_res = []
        for j in cols_ord:
            yr_c = y_direct.get(j)
            if yr_c is None:
                for ry in range(max(0, i - 3), i):
                    vy = raw.iloc[ry, j]
                    if pd.notna(vy):
                        my = re.search(r"\b(19\d{2}|20\d{2})\b", str(vy).replace("*", "").replace(".0", ""))
                        if my:
                            yr_c = int(my.group(1))
                            break
            anios_res.append(yr_c)

        # Forward-fill inteligente de años (avanza año cuando el trimestre vuelve a bajar, ej. 4 -> 1)
        anio_curr = None
        for idx in range(len(cols_ord)):
            q_act = q_cols[cols_ord[idx]]
            if anios_res[idx] is not None:
                anio_curr = anios_res[idx]
            elif anio_curr is not None:
                if idx > 0 and q_act < q_cols[cols_ord[idx - 1]]:
                    anio_curr += 1
                anios_res[idx] = anio_curr

        # Back-fill si las primeras columnas quedaron sin año arriba
        p_ok = next((idx for idx, y in enumerate(anios_res) if y is not None), None)
        if p_ok is not None and p_ok > 0:
            yb = anios_res[p_ok]
            for idx in range(p_ok - 1, -1, -1):
                if q_cols[cols_ord[idx]] > q_cols[cols_ord[idx + 1]]:
                    yb -= 1
                anios_res[idx] = yb

        col_a_fecha = {}
        for idx, j in enumerate(cols_ord):
            if anios_res[idx] is not None and 1990 <= anios_res[idx] <= 2035:
                col_a_fecha[j] = _trim_a_fecha(anios_res[idx], q_cols[j])

        if len(col_a_fecha) >= 6:
            return i, col_a_fecha
    return None, {}

# ------------------------------------------------------------------
# 3. INFLACIÓN: IPC GENERAL, DIVISIONES, CATEGORÍAS Y SIPM (IPIM/IPIB/IPP)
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
    candidatos = []

    try:
        for _, _, suf in _ultimos_meses_sufijos(4):
            u_xls = f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_ipc_{suf}.xls"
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
        df_ck = obtener_csv_ckan_inteligente(
            [
                "sspm-indice-precios-al-consumidor-categorias-bienes-servicios-base-diciembre-2016",
                "sspm-indice-precios-al-consumidor-nacional-ipc",
            ],
            "indice precios al consumidor categorias bienes servicios base diciembre 2016",
            palabras_recurso=["categorias", "mensual", "2016"],
            excluir_recurso=["variacion", "tasa", "divisiones"],
            min_cols=4
        )
        if not df_ck.empty:
            col_f = df_ck.columns[0]
            reg_exc = ["gba", "pampeana", "noa", "nea", "cuyo", "patagonia"]
            c_ng = buscar_columna(df_ck, ["nivel_general|ng", "nacional"]) or buscar_columna(df_ck, ["nivel_general"], excluir=reg_exc)
            c_nu = buscar_columna(df_ck, ["nucleo", "nacional"]) or buscar_columna(df_ck, ["nucleo"], excluir=reg_exc)
            c_es = buscar_columna(df_ck, ["estacional", "nacional"]) or buscar_columna(df_ck, ["estacional"], excluir=reg_exc)
            c_re = buscar_columna(df_ck, ["regulad", "nacional"]) or buscar_columna(df_ck, ["regulad"], excluir=reg_exc)
            cols_ok = {k: v for k, v in {"Nivel General": c_ng, "IPC Núcleo": c_nu, "Estacional": c_es, "Regulados": c_re}.items() if v is not None}
            if "Estacional" in cols_ok and len(cols_ok) >= 3:
                d2 = df_ck[[col_f] + list(cols_ok.values())].copy()
                d2.columns = ["fecha"] + list(cols_ok.keys())
                d2 = d2.dropna(subset=["fecha"]).sort_values("fecha").reset_index(drop=True)
                for c in cols_ok.keys():
                    d2[f"{c}_m"] = d2[c].pct_change(fill_method=None) * 100.0
                    d2[f"{c}_ia"] = d2[c].pct_change(12, fill_method=None) * 100.0
                candidatos.append(d2)
    except Exception:
        pass

    if not any("Estacional" in d.columns for d in candidatos):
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

    return max(
        candidatos,
        key=lambda d: (sum(1 for c in ["IPC Núcleo", "Estacional", "Regulados"] if c in d.columns), d["fecha"].max())
    )

def _validar_df_sipm(df, col_val="ipim"):
    if df.empty or len(df) < 24 or col_val not in df.columns:
        return False
    df = df.dropna(subset=["fecha", col_val]).sort_values("fecha")
    if df.empty or df["fecha"].max() < pd.Timestamp(2024, 1, 1):
        return False
    vm = df[col_val].pct_change(fill_method=None).abs().dropna()
    if vm.empty or vm.max() > 1.5:
        return False
    return True

def _leer_sipm_hoja_universal(raw, col_val="ipim", incluir_origen=True):
    """Parser universal para hojas SIPM (IPIM, IPIB, IPP): soporta formato vertical y horizontal."""
    if raw.shape[0] < 12 or raw.shape[1] < 3:
        return pd.DataFrame()

    # Intento A: Formato VERTICAL
    col_ng, col_nac, col_imp = None, None, None
    for j in range(raw.shape[1]):
        col_hdr = " ".join(norm(raw.iloc[i, j]) for i in range(min(15, len(raw))) if pd.notna(raw.iloc[i, j]))
        if "nivel general" in col_hdr and col_ng is None:
            col_ng = j
        elif incluir_origen and "productos nacionales" in col_hdr and "primario" not in col_hdr and "manufactur" not in col_hdr and col_nac is None:
            col_nac = j
        elif incluir_origen and "productos importados" in col_hdr and col_imp is None:
            col_imp = j

    if col_ng is not None and col_ng >= 1:
        pares_fecha = [(0, 1)]
        if col_ng >= 3:
            pares_fecha.extend([(1, 2), (0, 2)])
        for ca, cm in pares_fecha:
            if cm >= col_ng:
                continue
            filas, anio_act = [], None
            for i in range(3, len(raw)):
                dt, anio_act = _parsear_fecha_fila_indec(raw.iloc[i, ca], raw.iloc[i, cm], anio_act)
                if dt is None:
                    continue
                v_ng = a_num_smart(pd.Series([raw.iloc[i, col_ng]])).iloc[0]
                if pd.notna(v_ng) and v_ng > 30:
                    item = {"fecha": dt, col_val: float(v_ng)}
                    if col_nac is not None:
                        vn = a_num_smart(pd.Series([raw.iloc[i, col_nac]])).iloc[0]
                        if pd.notna(vn):
                            item["nacionales"] = float(vn)
                    if col_imp is not None:
                        vi = a_num_smart(pd.Series([raw.iloc[i, col_imp]])).iloc[0]
                        if pd.notna(vi):
                            item["importados"] = float(vi)
                    filas.append(item)
            if len(filas) >= 24:
                df_v = pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
                if _validar_df_sipm(df_v, col_val):
                    return df_v

    # Intento B: Formato HORIZONTAL
    col_a_fecha, r_hdr_f = {}, None
    for i in range(min(18, len(raw))):
        tf = {}
        for j in range(1, raw.shape[1]):
            dt_c = _parsear_celda_fecha_excel(raw.iloc[i, j])
            if dt_c is not None:
                tf[j] = dt_c
        if len(tf) >= 24:
            col_a_fecha, r_hdr_f = tf, i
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
                if not s or len(s) > 12:
                    continue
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
            r_hdr_f = r_mes

    if col_a_fecha and r_hdr_f is not None:
        r_ng, r_nac, r_imp = None, None, None
        for i in range(r_hdr_f + 1, min(r_hdr_f + 70, len(raw))):
            lbl = " ".join(norm(raw.iloc[i, k]) for k in range(min(3, raw.shape[1])) if pd.notna(raw.iloc[i, k]))
            c0 = norm(raw.iloc[i, 0])
            if (c0 == "ng" or "nivel general" in lbl) and r_ng is None:
                r_ng = i
            elif incluir_origen and (c0 == "n" or "productos nacionales" in lbl) and "primario" not in lbl and "manufactur" not in lbl and r_nac is None:
                r_nac = i
            elif incluir_origen and (c0 == "i" or "productos importados" in lbl) and r_imp is None:
                r_imp = i

        if r_ng is not None:
            filas = []
            for j, dt in sorted(col_a_fecha.items(), key=lambda kv: kv[1]):
                v_ng = a_num_smart(pd.Series([raw.iloc[r_ng, j]])).iloc[0]
                if pd.notna(v_ng) and v_ng > 30:
                    item = {"fecha": dt, col_val: float(v_ng)}
                    if r_nac is not None:
                        vn = a_num_smart(pd.Series([raw.iloc[r_nac, j]])).iloc[0]
                        if pd.notna(vn):
                            item["nacionales"] = float(vn)
                    if r_imp is not None:
                        vi = a_num_smart(pd.Series([raw.iloc[r_imp, j]])).iloc[0]
                        if pd.notna(vi):
                            item["importados"] = float(vi)
                    filas.append(item)
            if len(filas) >= 24:
                df_h = pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
                if _validar_df_sipm(df_h, col_val):
                    return df_h

    return pd.DataFrame()

def _calcular_acum_anio(df, col_idx):
    mapa = df.set_index("fecha")[col_idx].to_dict()
    res = []
    for _, row in df.iterrows():
        dic_prev = pd.Timestamp(row["fecha"].year - 1, 12, 1)
        if dic_prev in mapa and pd.notna(mapa[dic_prev]) and pd.notna(row[col_idx]) and mapa[dic_prev] != 0:
            res.append(((row[col_idx] / mapa[dic_prev]) - 1.0) * 100.0)
        else:
            res.append(np.nan)
    return res

@st.cache_data(ttl=3600)
def cargar_ipim_mayorista():
    """Descarga el SIPM completo del INDEC: IPIM (con Nacionales/Importados), IPIB e IPP."""
    df_ipim, df_ipib, df_ipp = pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    # Fuente 1: Excel oficial directo del INDEC (series_sipm_dic2015.xls)
    try:
        r = requests.get(URL_SIPM_INDEC, headers=HEADERS, verify=False, timeout=35)
        if r.status_code == 200:
            xls = pd.ExcelFile(io.BytesIO(r.content))
            for hoja in xls.sheet_names:
                hn = norm(hoja)
                if hn in {"indice", "notas", "portada", "glosario", "referencias"}:
                    continue
                raw = pd.read_excel(xls, sheet_name=hoja, header=None)
                enc_txt = " ".join(norm(v) for v in raw.head(8).values.ravel() if pd.notna(v))
                clave = hn + " " + enc_txt

                if df_ipim.empty and ("ipim" in clave or ("internos al por mayor" in clave and "basicos" not in clave) or "cuadro 1" in hn):
                    c = _leer_sipm_hoja_universal(raw, col_val="ipim", incluir_origen=True)
                    if not c.empty:
                        df_ipim = c
                        continue
                if df_ipib.empty and ("ipib" in clave or "internos basicos" in clave or "cuadro 2" in hn):
                    c = _leer_sipm_hoja_universal(raw, col_val="ipib", incluir_origen=False)
                    if not c.empty:
                        df_ipib = c
                        continue
                if df_ipp.empty and (re.search(r"\bipp\b", clave) or "productor" in clave or "cuadro 3" in hn):
                    c = _leer_sipm_hoja_universal(raw, col_val="ipp", incluir_origen=False)
                    if not c.empty:
                        df_ipp = c
                        continue
    except Exception:
        pass

    # Fuente 2: Respaldo por API de búsqueda de datos.gob.ar para cada índice faltante
    def _buscar_sipm_dg(q, col_val, inc_kw, exc_kw):
        try:
            r = requests.get(URL_SEARCH_DG, params={"q": q, "limit": 30}, headers=HEADERS, timeout=25)
            if r.status_code == 200:
                hits = []
                for it in r.json().get("data", []):
                    fld = it.get("field") or {}
                    dn = norm(fld.get("description", ""))
                    fin = str(fld.get("time_index_end", ""))[:10]
                    if (
                        fin >= "2024-01-01"
                        and "nivel general" in dn
                        and "variacion" not in dn
                        and any(k in dn for k in inc_kw)
                        and not any(e in dn for e in exc_kw)
                    ):
                        hits.append((fld.get("id"), fin))
                hits.sort(key=lambda x: x[1], reverse=True)
                for sid, _ in hits[:3]:
                    try:
                        d_alt = cargar_datos_gob(sid, start_date="2016-01-01")
                        d_alt.columns = ["fecha", col_val]
                        if _validar_df_sipm(d_alt, col_val):
                            return d_alt
                    except Exception:
                        continue
        except Exception:
            pass
        return pd.DataFrame()

    if df_ipim.empty:
        df_ipim = _buscar_sipm_dg("ipim nivel general", "ipim", ["ipim", "por mayor"], ["ipib", "ipp", "basicos", "productor"])
    if df_ipib.empty:
        df_ipib = _buscar_sipm_dg("ipib nivel general", "ipib", ["ipib", "internos basicos"], ["ipim", "ipp", "productor"])
    if df_ipp.empty:
        df_ipp = _buscar_sipm_dg("ipp nivel general productor", "ipp", ["ipp", "productor"], ["ipim", "ipib"])

    if df_ipim.empty:
        return pd.DataFrame()

    df_out = df_ipim.copy()
    if not df_ipib.empty:
        df_out = pd.merge(df_out, df_ipib[["fecha", "ipib"]], on="fecha", how="left")
    if not df_ipp.empty:
        df_out = pd.merge(df_out, df_ipp[["fecha", "ipp"]], on="fecha", how="left")

    df_out = df_out.sort_values("fecha").reset_index(drop=True)
    df_out["var_mensual"] = df_out["ipim"].pct_change(fill_method=None) * 100.0
    df_out["var_interanual"] = df_out["ipim"].pct_change(12, fill_method=None) * 100.0
    df_out["var_acumulada"] = _calcular_acum_anio(df_out, "ipim")

    if "nacionales" in df_out.columns:
        df_out["nac_m"] = df_out["nacionales"].pct_change(fill_method=None) * 100.0
        df_out["nac_ia"] = df_out["nacionales"].pct_change(12, fill_method=None) * 100.0
    if "importados" in df_out.columns:
        df_out["imp_m"] = df_out["importados"].pct_change(fill_method=None) * 100.0
        df_out["imp_ia"] = df_out["importados"].pct_change(12, fill_method=None) * 100.0

    for pref in ("ipib", "ipp"):
        if pref in df_out.columns:
            df_out[f"{pref}_m"] = df_out[pref].pct_change(fill_method=None) * 100.0
            df_out[f"{pref}_ia"] = df_out[pref].pct_change(12, fill_method=None) * 100.0
            df_out[f"{pref}_acum"] = _calcular_acum_anio(df_out, pref)

    return df_out

# ------------------------------------------------------------------
# 4. ACTIVIDAD: EMAE, PBI, IPI MANUFACTURERO, ISAC Y EPH / SALARIOS
# ------------------------------------------------------------------
@st.cache_data(ttl=3600)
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

# --- PBI Y OFERTA/DEMANDA GLOBAL (INDEC DIRECTO + RESPLADO) ---
def _parsear_hoja_oferta_demanda(raw, prefijo=""):
    """Lee una hoja de Oferta y Demanda Global (precios de 2004) en orientación horizontal o vertical."""
    if raw.shape[0] < 8 or raw.shape[1] < 4:
        return pd.DataFrame()

    # Mapeo de etiquetas objetivo
    def _clasificar_etiqueta(lbl):
        if not lbl:
            return None
        if ("producto interno bruto" in lbl or re.fullmatch(r"p\.?i\.?b\.?", lbl) or "pib a precios de mercado" in lbl) and "oferta" not in lbl and "importac" not in lbl:
            return "pib"
        if "consumo privado" in lbl:
            return "cp"
        if "consumo publico" in lbl:
            return "cg"
        if "formacion bruta de capital fijo" in lbl or "fbcf" in lbl or "fbkf" in lbl:
            return "fbcf"
        if "exportaciones" in lbl and "netas" not in lbl:
            return "x"
        if "importaciones" in lbl:
            return "m"
        return None

    # Intento A: Horizontal (trimestres en columnas, componentes en filas)
    r_hdr, col_a_fecha = _extraer_fechas_trimestrales_horizontales(raw, max_rows=18)
    if col_a_fecha:
        filas_obj = {}
        for i in range(r_hdr + 1, min(r_hdr + 45, len(raw))):
            lbl = " ".join(norm(raw.iloc[i, k]) for k in range(min(3, raw.shape[1])) if pd.notna(raw.iloc[i, k]))
            clave = _clasificar_etiqueta(lbl)
            if clave and clave not in filas_obj:
                filas_obj[clave] = i
        if "pib" in filas_obj:
            rows = []
            for j, dt in sorted(col_a_fecha.items(), key=lambda kv: kv[1]):
                item = {"fecha": dt}
                for clave, r_idx in filas_obj.items():
                    v = a_num_smart(pd.Series([raw.iloc[r_idx, j]])).iloc[0]
                    item[f"{clave}{prefijo}"] = v
                if pd.notna(item.get(f"pib{prefijo}")) and item[f"pib{prefijo}"] > 100:
                    rows.append(item)
            if len(rows) >= 8:
                return pd.DataFrame(rows).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)

    # Intento B: Vertical (trimestres en filas, componentes en columnas)
    cols_obj = {}
    for j in range(raw.shape[1]):
        hdr = " ".join(norm(raw.iloc[i, j]) for i in range(min(15, len(raw))) if pd.notna(raw.iloc[i, j]))
        clave = _clasificar_etiqueta(hdr)
        if clave and clave not in cols_obj:
            cols_obj[clave] = j
    if "pib" in cols_obj:
        rows, anio_act = [], None
        for i in range(3, len(raw)):
            c0, c1 = raw.iloc[i, 0], raw.iloc[i, 1] if raw.shape[1] > 1 else None
            s0 = norm(c0)
            my = re.search(r"\b(19\d{2}|20\d{2})\b", s0)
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
            for clave, c_idx in cols_obj.items():
                item[f"{clave}{prefijo}"] = a_num_smart(pd.Series([raw.iloc[i, c_idx]])).iloc[0]
            if pd.notna(item.get(f"pib{prefijo}")) and item[f"pib{prefijo}"] > 100:
                rows.append(item)
        if len(rows) >= 8:
            return pd.DataFrame(rows).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)

    return pd.DataFrame()

def _parsear_desest_y_tendencia_pbi(xls):
    """Extrae PIB/componentes desestacionalizados y PIB tendencia-ciclo de sh_oferta_demanda_desest_*.xls."""
    df_des = pd.DataFrame()
    df_tend = pd.DataFrame()

    for hoja in xls.sheet_names:
        hn = norm(hoja)
        raw = pd.read_excel(xls, sheet_name=hoja, header=None)
        enc = " ".join(norm(v) for v in raw.head(8).values.ravel() if pd.notna(v))
        es_tend = "tendencia" in hn or "tendencia" in enc

        # Buscar columnas explícitas de desestacionalizado y tendencia-ciclo en la misma hoja (ej. Gráfico 1 / Cuadro PIB)
        r_hdr, col_a_fecha = _extraer_fechas_trimestrales_horizontales(raw, max_rows=18)
        if col_a_fecha:
            for i in range(r_hdr + 1, min(r_hdr + 35, len(raw))):
                lbl = " ".join(norm(raw.iloc[i, k]) for k in range(min(3, raw.shape[1])) if pd.notna(raw.iloc[i, k]))
                if "tendencia" in lbl and "var" not in lbl and df_tend.empty:
                    vals = [
                        {"fecha": dt, "pib_tend": a_num_smart(pd.Series([raw.iloc[i, j]])).iloc[0]}
                        for j, dt in sorted(col_a_fecha.items(), key=lambda kv: kv[1])
                    ]
                    d_t = pd.DataFrame(vals).dropna(subset=["pib_tend"])
                    if len(d_t) >= 8 and d_t["pib_tend"].median() > 100:
                        df_tend = d_t

        if es_tend and df_tend.empty:
            cand_t = _parsear_hoja_oferta_demanda(raw, prefijo="_tend")
            if not cand_t.empty and "pib_tend" in cand_t.columns:
                df_tend = cand_t[["fecha", "pib_tend"]].copy()
        elif not es_tend and df_des.empty:
            cand_d = _parsear_hoja_oferta_demanda(raw, prefijo="_desest")
            if not cand_d.empty and "pib_desest" in cand_d.columns:
                df_des = cand_d

        # También probar si en formato vertical trae columnas "desestacionalizado" y "tendencia-ciclo"
        if df_des.empty or df_tend.empty:
            c_des, c_ten = None, None
            for j in range(raw.shape[1]):
                hcol = " ".join(norm(raw.iloc[i, j]) for i in range(min(15, len(raw))) if pd.notna(raw.iloc[i, j]))
                if "desestacionaliz" in hcol and "var" not in hcol and c_des is None:
                    c_des = j
                if "tendencia" in hcol and "var" not in hcol and c_ten is None:
                    c_ten = j
            if c_des is not None or c_ten is not None:
                rows_dt, anio_act = [], None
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
                    if c_des is not None:
                        item["pib_desest"] = a_num_smart(pd.Series([raw.iloc[i, c_des]])).iloc[0]
                    if c_ten is not None:
                        item["pib_tend"] = a_num_smart(pd.Series([raw.iloc[i, c_ten]])).iloc[0]
                    rows_dt.append(item)
                d_aux = pd.DataFrame(rows_dt).drop_duplicates("fecha").sort_values("fecha") if rows_dt else pd.DataFrame()
                if df_des.empty and "pib_desest" in d_aux.columns and d_aux["pib_desest"].dropna().median() > 100:
                    df_des = d_aux[["fecha", "pib_desest"]].dropna().reset_index(drop=True)
                if df_tend.empty and "pib_tend" in d_aux.columns and d_aux["pib_tend"].dropna().median() > 100:
                    df_tend = d_aux[["fecha", "pib_tend"]].dropna().reset_index(drop=True)

    return df_des, df_tend

@st.cache_data(ttl=7200)
def cargar_pbi_indec():
    """Carga Oferta y Demanda Global a precios de 2004 (Original, Desestacionalizada y Tendencia-Ciclo)
    directamente desde los Excel oficiales del INDEC, con respaldo automático en datos.gob.ar.
    Unidades estandarizadas a miles de millones de ARS a precios de 2004.
    """
    df_orig = pd.DataFrame()
    df_des = pd.DataFrame()
    df_tend = pd.DataFrame()

    # Fuente 1: Excel oficiales del INDEC (sh_oferta_demanda_MM_YY.xls y sh_oferta_demanda_desest_MM_YY.xls)
    for _, _, suf in _ultimos_meses_sufijos(15):
        if df_orig.empty:
            try:
                u1 = f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_oferta_demanda_{suf}.xls"
                r1 = requests.get(u1, headers=HEADERS, verify=False, timeout=25)
                if r1.status_code == 200:
                    xls1 = pd.ExcelFile(io.BytesIO(r1.content))
                    for hoja in xls1.sheet_names:
                        hn = norm(hoja)
                        if any(k in hn for k in ["corriente", "implicito", "variac", "porcent", "indice", "nota"]):
                            continue
                        raw1 = pd.read_excel(xls1, sheet_name=hoja, header=None)
                        enc1 = " ".join(norm(v) for v in raw1.head(8).values.ravel() if pd.notna(v))
                        if "corriente" in enc1 or "variacion" in enc1 or "implicito" in enc1:
                            continue
                        c1 = _parsear_hoja_oferta_demanda(raw1, prefijo="_orig")
                        if not c1.empty and "pib_orig" in c1.columns:
                            df_orig = c1
                            break
            except Exception:
                pass

        if df_des.empty:
            try:
                u2 = f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_oferta_demanda_desest_{suf}.xls"
                r2 = requests.get(u2, headers=HEADERS, verify=False, timeout=25)
                if r2.status_code == 200:
                    xls2 = pd.ExcelFile(io.BytesIO(r2.content))
                    df_des, df_tend = _parsear_desest_y_tendencia_pbi(xls2)
            except Exception:
                pass

        if not df_orig.empty and not df_des.empty:
