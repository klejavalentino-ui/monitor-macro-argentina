import io
import re
import datetime
import unicodedata
import urllib3
import requests
import streamlit as st
import pandas as pd
import numpy as np

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ------------------------------------------------------------------
# 1. CONSTANTES, PALETA EDITORIAL Y HELPERS GLOBALES
# ------------------------------------------------------------------
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
BASE_BCRA = "https://api.bcra.gob.ar/estadisticas/v4.0/monetarias"
URL_SERIES_DG = "https://apis.datos.gob.ar/series/api/series/"
URL_SEARCH_DG = "https://apis.datos.gob.ar/series/api/search/"
URL_SIPM_INDEC = "https://www.indec.gob.ar/ftp/cuadros/economia/series_sipm_dic2015.xls"

HOY = datetime.date.today()
HOY_STR = HOY.strftime("%Y-%m-%d")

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


def norm(txt):
    s = unicodedata.normalize("NFKD", str(txt)).encode("ascii", "ignore").decode("ascii").lower()
    s = re.sub(r"\s+", " ", s).strip()
    return s


def fmt_ar(val, dec=1):
    if pd.isna(val):
        return "N/D"
    s = f"{float(val):,.{dec}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_mes_es(dt):
    if pd.isna(dt):
        return "N/D"
    dt = pd.to_datetime(dt)
    return f"{MESES_ES[dt.month]} {dt.year}"


def fmt_mes_corto(dt):
    if pd.isna(dt):
        return ""
    dt = pd.to_datetime(dt)
    return f"{MESES_ES[dt.month]} {str(dt.year)[2:]}"


def fmt_trim_es(dt):
    if pd.isna(dt):
        return "N/D"
    dt = pd.to_datetime(dt)
    q = (dt.month - 1) // 3 + 1
    return f"T{q} {dt.year}"


def fmt_trim_corto(dt):
    if pd.isna(dt):
        return ""
    dt = pd.to_datetime(dt)
    q = (dt.month - 1) // 3 + 1
    return f"T{q} {str(dt.year)[2:]}"


def a_num_smart(serie):
    def _conv(v):
        if pd.isna(v):
            return np.nan
        if isinstance(v, (int, float, np.number)):
            return float(v)
        s = str(v).strip()
        if not s or s in {"-", "...", "///", "s/d", "n/d", "nan", "none"}:
            return np.nan
        s = re.sub(r"[^\d,.\-]", "", s)
        if not s or s in {"-", ".", ","}:
            return np.nan
        if "," in s and "." in s:
            if s.rfind(",") > s.rfind("."):
                s = s.replace(".", "").replace(",", ".")
            else:
                s = s.replace(",", "")
        elif "," in s:
            if len(s.split(",")[-1]) == 3 and len(s.split(",")[0].replace("-", "")) >= 1 and s.count(",") >= 1:
                s = s.replace(",", "")
            else:
                s = s.replace(",", ".")
        try:
            return float(s)
        except Exception:
            return np.nan
    return serie.apply(_conv)


def obtener_rango_fechas():
    f_ini = st.session_state.get("f_ini", pd.Timestamp(HOY.year - 5, HOY.month, 1))
    f_fin = st.session_state.get("f_fin_limite", pd.Timestamp(HOY))
    return pd.to_datetime(f_ini), pd.to_datetime(f_fin)


def buscar_columna(df, incluir, excluir=None):
    excluir = excluir or []
    for c in df.columns:
        cn = norm(c)
        if any(re.search(p, cn) for p in incluir) and not any(re.search(e, cn) for e in excluir):
            return c
    return None


def _parsear_celda_fecha_excel(v):
    if pd.isna(v):
        return None
    if isinstance(v, (pd.Timestamp, datetime.datetime, datetime.date)):
        dt = pd.to_datetime(v)
        if 1990 <= dt.year <= HOY.year + 1:
            return pd.Timestamp(dt.year, dt.month, 1)
    if isinstance(v, (int, float, np.number)) and 33000 <= float(v) <= 55000:
        try:
            dt = pd.to_datetime(float(v), origin="1899-12-30", unit="D")
            if 1990 <= dt.year <= HOY.year + 1:
                return pd.Timestamp(dt.year, dt.month, 1)
        except Exception:
            pass
    s = norm(v)
    m_ym = re.match(r"^(19\d{2}|20\d{2})[-/](\d{1,2})(?:[-/]\d{1,2})?$", s)
    if m_ym:
        y, mo = int(m_ym.group(1)), int(m_ym.group(2))
        if 1 <= mo <= 12:
            return pd.Timestamp(y, mo, 1)
    m_my = re.search(r"(ene|feb|mar|abr|may|jun|jul|ago|sep|set|oct|nov|dic)[a-z]*[\s\-./]*(19\d{2}|20\d{2}|\d{2})\b", s)
    if m_my:
        mo = MES_PREFIX_MAP[m_my.group(1)]
        yr = int(m_my.group(2))
        if yr < 100:
            yr += 2000 if yr <= 50 else 1900
        if 1990 <= yr <= HOY.year + 1:
            return pd.Timestamp(yr, mo, 1)
    return None


def _parsear_trimestre_celda(v):
    if pd.isna(v):
        return None, None
    s = norm(v).replace("*", "").strip()
    if not s:
        return None, None
    if "total" in s or "promedio" in s or "anual" in s:
        return None, None

    q = None
    yr = None
    my = re.search(r"\b(19\d{2}|20\d{2})\b", s)
    if my:
        yr = int(my.group(1))

    m_t = re.search(r"\b(?:t|q)\s*([1-4])\b|\b([1-4])\s*(?:t|q|o|er|do|to)?\s*trim", s)
    if m_t:
        q = int(m_t.group(1) or m_t.group(2))
    else:
        m_rom = re.search(r"\b(iv|iii|ii|i)\b", s)
        if m_rom and (yr is not None or len(s) <= 8):
            q = {"i": 1, "ii": 2, "iii": 3, "iv": 4}[m_rom.group(1)]
        else:
            m_num = re.fullmatch(r"([1-4])\s*(?:trimestre|trim\.?|t)?", s)
            if m_num:
                q = int(m_num.group(1))
    return q, yr


def _trim_a_fecha(anio, trim):
    return pd.Timestamp(int(anio), (int(trim) - 1) * 3 + 1, 1)


def _ultimos_meses_sufijos(n_meses=15):
    res = []
    y, m = HOY.year, HOY.month
    for _ in range(n_meses):
        res.append((y, m, f"{m:02d}_{str(y)[2:]}"))
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    return res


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
    """Estandarización global de gráficos con pie de autoría interno (Valentino Kleja)."""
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
                    title=None, type="category", categoryorder="array", categoryarray=master_labels,
                    tickmode="array", tickvals=tick_labels, ticktext=tick_labels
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
                    title=None, type="category", categoryorder="array", categoryarray=master_labels,
                    tickmode="array", tickvals=tick_labels, ticktext=tick_labels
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
# 2. CONECTORES GENÉRICOS (DATOS.GOB.AR, CKAN, SCRAPING INDEC)
# ------------------------------------------------------------------
@st.cache_data(ttl=3600)
def cargar_datos_gob(ids_str, start_date="2016-12-01"):
    params = {"ids": ids_str, "start_date": start_date, "limit": 1000, "format": "csv"}
    r = requests.get(URL_SERIES_DG, params=params, headers=HEADERS, timeout=35)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text), parse_dates=[0])
    col_f = df.columns[0]
    df = df.rename(columns={col_f: "fecha"}).sort_values("fecha").reset_index(drop=True)
    for c in df.columns[1:]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


@st.cache_data(ttl=3600)
def buscar_series_dg(query, limit=30):
    try:
        r = requests.get(URL_SEARCH_DG, params={"q": query, "limit": limit}, headers=HEADERS, timeout=25)
        if r.status_code == 200:
            return r.json().get("data", [])
    except Exception:
        pass
    return []


def _leer_csv_desde_url(url_csv):
    r = requests.get(url_csv, headers=HEADERS, verify=False, timeout=35)
    r.raise_for_status()
    txt = r.content.decode("utf-8", errors="ignore")
    sep = ";" if txt.splitlines()[0].count(";") > txt.splitlines()[0].count(",") else ","
    df = pd.read_csv(io.StringIO(txt), sep=sep)
    if df.empty or df.shape[1] < 2:
        return pd.DataFrame()
    col_f = df.columns[0]
    df[col_f] = pd.to_datetime(df[col_f], errors="coerce")
    df = df.dropna(subset=[col_f]).sort_values(col_f).reset_index(drop=True)
    for c in df.columns[1:]:
        df[c] = a_num_smart(df[c])
    return df


@st.cache_data(ttl=7200)
def obtener_csv_ckan_inteligente(slugs, query_busqueda="", palabras_recurso=None, excluir_recurso=None, min_cols=2):
    palabras_recurso = [norm(p) for p in (palabras_recurso or [])]
    excluir_recurso = [norm(e) for e in (excluir_recurso or [])]
    recursos = []

    for slug in slugs:
        try:
            r = requests.get(f"https://datos.gob.ar/api/3/action/package_show?id={slug}", headers=HEADERS, timeout=20)
            if r.status_code == 200 and r.json().get("success"):
                recursos.extend(r.json()["result"].get("resources", []))
        except Exception:
            continue

    if not recursos and query_busqueda:
        try:
            r = requests.get(
                "https://datos.gob.ar/api/3/action/package_search",
                params={"q": query_busqueda, "rows": 5},
                headers=HEADERS, timeout=20
            )
            if r.status_code == 200 and r.json().get("success"):
                for pkg in r.json()["result"].get("results", []):
                    recursos.extend(pkg.get("resources", []))
        except Exception:
            pass

    cand = []
    for res in recursos:
        url = str(res.get("url", ""))
        fmt = norm(res.get("format", ""))
        nom = norm(res.get("name", "") + " " + url)
        if "csv" not in fmt and not url.lower().endswith(".csv"):
            continue
        if any(e in nom for e in excluir_recurso):
            continue
        score = sum(2 for p in palabras_recurso if p in nom)
        cand.append((score, url))

    cand.sort(key=lambda x: x[0], reverse=True)
    vistos = set()
    for _, url in cand[:8]:
        if url in vistos:
            continue
        vistos.add(url)
        try:
            df = _leer_csv_desde_url(url)
            if not df.empty and df.shape[1] >= min_cols and len(df) >= 8:
                return df
        except Exception:
            continue
    return pd.DataFrame()


def _scrapear_links_excel(url_pagina, patrones_url=None):
    patrones_url = [norm(p) for p in (patrones_url or [])]
    links = []
    try:
        r = requests.get(url_pagina, headers=HEADERS, verify=False, timeout=25)
        if r.status_code != 200:
            return []
        for href in re.findall(r'href=["\']([^"\']+\.xlsx?)["\']', r.text, flags=re.I):
            full = href if href.startswith("http") else f"https://www.indec.gob.ar{href if href.startswith('/') else '/' + href}"
            hn = norm(full)
            if not patrones_url or any(p in hn for p in patrones_url):
                links.append((full, hn))
    except Exception:
        pass
    return list(dict.fromkeys(links))


def _parsear_fecha_fila_indec(c0, c1, anio_actual):
    dt = _parsear_celda_fecha_excel(c0)
    if dt is not None:
        return dt, dt.year
    s0 = norm(c0)
    my = re.search(r"\b(19\d{2}|20\d{2})\b", s0)
    if my:
        anio_actual = int(my.group(1))
    s1 = norm(c1) if pd.notna(c1) else s0
    for pref, mo in MES_PREFIX_MAP.items():
        if re.search(rf"\b{pref}", s1):
            if anio_actual:
                return pd.Timestamp(anio_actual, mo, 1), anio_actual
    return None, anio_actual


def _extraer_fechas_trimestrales_horizontales(raw, max_rows=20):
    best_row, best_map = -1, {}
    n_rows = min(max_rows, len(raw))
    for r in range(n_rows):
        mapa = {}
        anio_act = None
        for j in range(raw.shape[1]):
            if r > 0:
                m_up = re.search(r"\b(19\d{2}|20\d{2})\b", norm(raw.iloc[r - 1, j]))
                if m_up:
                    anio_act = int(m_up.group(1))
            if r > 1:
                m_up2 = re.search(r"\b(19\d{2}|20\d{2})\b", norm(raw.iloc[r - 2, j]))
                if m_up2:
                    anio_act = int(m_up2.group(1))
            q, yr = _parsear_trimestre_celda(raw.iloc[r, j])
            if yr:
                anio_act = yr
            if q is not None and (yr or anio_act):
                mapa[j] = _trim_a_fecha(yr or anio_act, q)
        if len(mapa) > len(best_map):
            best_row, best_map = r, mapa
    return (best_row, best_map) if len(best_map) >= 6 else (-1, {})


# ------------------------------------------------------------------
# 3. PRECIOS: IPC NACIONAL, CATEGORÍAS Y SIPM (IPIM, IPIB, IPP)
# ------------------------------------------------------------------
@st.cache_data(ttl=3600)
def cargar_ipc_indec_completo():
    url_csv = "https://www.indec.gob.ar/ftp/cuadros/economia/serie_ipc_divisiones.csv"
    try:
        r = requests.get(url_csv, headers=HEADERS, verify=False, timeout=35)
        r.raise_for_status()
        txt = r.content.decode("latin1", errors="ignore")
        df = pd.read_csv(io.StringIO(txt), sep=";")
        df.columns = [norm(c).replace(" ", "_") for c in df.columns]
        c_f = buscar_columna(df, ["periodo"])
        c_reg = buscar_columna(df, ["region"])
        c_desc = buscar_columna(df, ["descripcion"])
        c_idx = buscar_columna(df, ["indice_ipc"])
        c_vm = buscar_columna(df, ["v_m_ipc"])
        c_via = buscar_columna(df, ["v_i_a_ipc"])
        if c_f and c_desc:
            df["fecha"] = pd.to_datetime(df[c_f].astype(str), format="%Y%m", errors="coerce")
            df = df.dropna(subset=["fecha"]).copy()
            if c_idx:
                df["indice"] = a_num_smart(df[c_idx])
            if c_vm:
                df["var_mensual"] = a_num_smart(df[c_vm])
            if c_via:
                df["var_interanual"] = a_num_smart(df[c_via])
            df["region_norm"] = df[c_reg].apply(norm) if c_reg else "nacional"
            df["desc_norm"] = df[c_desc].apply(norm)
            df["descripcion"] = df[c_desc].astype(str).str.strip()
            return df.sort_values("fecha").reset_index(drop=True)
    except Exception:
        pass
    return pd.DataFrame()


@st.cache_data(ttl=3600)
def cargar_ipc_general():
    df_raw = cargar_ipc_indec_completo()
    if df_raw.empty:
        return pd.DataFrame(), pd.DataFrame()
    df_ng = df_raw[(df_raw["region_norm"] == "nacional") & (df_raw["desc_norm"] == "nivel general")].copy()
    if df_ng.empty:
        df_ng = df_raw[df_raw["desc_norm"] == "nivel general"].drop_duplicates("fecha").copy()
    df_ng = df_ng.sort_values("fecha").drop_duplicates("fecha").reset_index(drop=True)
    if "var_mensual" not in df_ng.columns or df_ng["var_mensual"].isna().all():
        df_ng["var_mensual"] = df_ng["indice"].pct_change(fill_method=None) * 100.0
    if "var_interanual" not in df_ng.columns or df_ng["var_interanual"].isna().all():
        df_ng["var_interanual"] = df_ng["indice"].pct_change(12, fill_method=None) * 100.0
    df_ng["mm3"] = df_ng["var_mensual"].rolling(3).mean()
    df_ng["var_acumulada"] = _calcular_acum_anio(df_ng, "indice")
    return df_ng, df_raw


@st.cache_data(ttl=3600)
def cargar_ipc_categorias():
    """Devuelve DataFrame mensual con IPC Núcleo, Estacional y Regulados (var. mensual e interanual)."""
    # 1) Intentar desde el Excel oficial sh_ipc_MM_YY.xls del INDEC (hoja Categorías)
    for _, _, suf in _ultimos_meses_sufijos(8):
        try:
            u = f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_ipc_{suf}.xls"
            r = requests.get(u, headers=HEADERS, verify=False, timeout=25)
            if r.status_code != 200:
                continue
            xls = pd.ExcelFile(io.BytesIO(r.content))
            hoja_cat = next((h for h in xls.sheet_names if "categor" in norm(h) and "var" not in norm(h)), None)
            if hoja_cat is None:
                hoja_cat = next((h for h in xls.sheet_names if "categor" in norm(h)), None)
            if hoja_cat is None:
                continue
            raw = pd.read_excel(xls, sheet_name=hoja_cat, header=None)
            # Buscar fila con fechas horizontales
            r_hdr, col_f = -1, {}
            for i in range(min(15, len(raw))):
                mapa = {}
                for j in range(1, raw.shape[1]):
                    dt = _parsear_celda_fecha_excel(raw.iloc[i, j])
                    if dt is not None:
                        mapa[j] = dt
                if len(mapa) > len(col_f):
                    r_hdr, col_f = i, mapa
            if len(col_f) < 12:
                continue
            # Localizar bloque "Total nacional"
            r_ini = r_hdr + 1
            for i in range(r_hdr + 1, min(r_hdr + 40, len(raw))):
                if "total nacional" in norm(raw.iloc[i, 0]):
                    r_ini = i + 1
                    break
            filas_cat = {}
            for i in range(r_ini, min(r_ini + 15, len(raw))):
                lbl = norm(raw.iloc[i, 0])
                if ("nucleo" in lbl or "resto" in lbl) and "nucleo" not in filas_cat:
                    filas_cat["nucleo"] = i
                elif "estacional" in lbl and "estacional" not in filas_cat:
                    filas_cat["estacional"] = i
                elif "regulad" in lbl and "regulados" not in filas_cat:
                    filas_cat["regulados"] = i
            if len(filas_cat) >= 3:
                rows = []
                for j, dt in sorted(col_f.items(), key=lambda kv: kv[1]):
                    row = {"fecha": dt}
                    for k, r_idx in filas_cat.items():
                        row[k] = a_num_smart(pd.Series([raw.iloc[r_idx, j]])).iloc[0]
                    rows.append(row)
                df_c = pd.DataFrame(rows).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
                # Si son índices (>50), calcular variaciones; si ya son variaciones, usar directo
                es_idx = df_c["nucleo"].dropna().median() > 50
                for k in ("nucleo", "estacional", "regulados"):
                    if es_idx:
                        df_c[f"{k}_m"] = df_c[k].pct_change(fill_method=None) * 100.0
                        df_c[f"{k}_ia"] = df_c[k].pct_change(12, fill_method=None) * 100.0
                    else:
                        df_c[f"{k}_m"] = df_c[k]
                        df_c[f"{k}_ia"] = np.nan
                return df_c
        except Exception:
            continue

    # 2) Respaldo en datos.gob.ar
    try:
        ids = "148.3_INIVELNAL_DICI_M_26,148.3_INUCLEONAL_DICI_M_19,148.3_IESTACINAL_DICI_M_24,148.3_IREGULANAL_DICI_M_23"
        d = cargar_datos_gob(ids, start_date="2016-12-01")
        d.columns = ["fecha", "general", "nucleo", "estacional", "regulados"]
        for k in ("nucleo", "estacional", "regulados"):
            d[f"{k}_m"] = d[k].pct_change(fill_method=None) * 100.0
            d[f"{k}_ia"] = d[k].pct_change(12, fill_method=None) * 100.0
        return d
    except Exception:
        return pd.DataFrame()


def _validar_df_sipm(df, col_val="ipim"):
    if df.empty or col_val not in df.columns or len(df) < 24:
        return False
    s = df[col_val].dropna()
    return len(s) >= 24 and s.median() > 50


def _leer_sipm_hoja_universal(raw, col_val="ipim", incluir_origen=True):
    if raw.shape[0] < 10 or raw.shape[1] < 3:
        return pd.DataFrame()

    # Intento A: Vertical (fechas en filas, Nivel General en columnas)
    col_ng, col_nac, col_imp = None, None, None
    for j in range(raw.shape[1]):
        hdr = " ".join(norm(raw.iloc[i, j]) for i in range(min(14, len(raw))) if pd.notna(raw.iloc[i, j]))
        if "nivel general" in hdr and "var" not in hdr and col_ng is None:
            col_ng = j
        elif incluir_origen and "productos nacionales" in hdr and "primarios" not in hdr and "manufactur" not in hdr and "var" not in hdr and col_nac is None:
            col_nac = j
        elif incluir_origen and "productos importados" in hdr and "var" not in hdr and col_imp is None:
            col_imp = j

    if col_ng is not None:
        rows, anio_act = [], None
        for i in range(len(raw)):
            dt, anio_act = _parsear_fecha_fila_indec(raw.iloc[i, 0], raw.iloc[i, 1] if raw.shape[1] > 1 else None, anio_act)
            if dt is None:
                continue
            v = a_num_smart(pd.Series([raw.iloc[i, col_ng]])).iloc[0]
            if pd.notna(v) and v > 20:
                item = {"fecha": dt, col_val: v}
                if col_nac is not None:
                    item["nacionales"] = a_num_smart(pd.Series([raw.iloc[i, col_nac]])).iloc[0]
                if col_imp is not None:
                    item["importados"] = a_num_smart(pd.Series([raw.iloc[i, col_imp]])).iloc[0]
                rows.append(item)
        if rows:
            df_v = pd.DataFrame(rows).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
            if _validar_df_sipm(df_v, col_val):
                return df_v

    # Intento B: Horizontal (fechas en columnas, Nivel General en filas)
    r_hdr, col_f = -1, {}
    for i in range(min(14, len(raw))):
        mapa = {}
        for j in range(1, raw.shape[1]):
            dt = _parsear_celda_fecha_excel(raw.iloc[i, j])
            if dt is not None:
                mapa[j] = dt
        if len(mapa) > len(col_f):
            r_hdr, col_f = i, mapa
    if len(col_f) >= 24:
        r_ng, r_nac, r_imp = None, None, None
        for i in range(r_hdr + 1, min(r_hdr + 35, len(raw))):
            lbl = " ".join(norm(raw.iloc[i, k]) for k in range(min(3, raw.shape[1])) if pd.notna(raw.iloc[i, k]))
            if "nivel general" in lbl and r_ng is None:
                r_ng = i
            elif incluir_origen and "productos nacionales" in lbl and "primarios" not in lbl and "manufactur" not in lbl and r_nac is None:
                r_nac = i
            elif incluir_origen and "productos importados" in lbl and r_imp is None:
                r_imp = i
        if r_ng is not None:
            rows = []
            for j, dt in sorted(col_f.items(), key=lambda kv: kv[1]):
                v = a_num_smart(pd.Series([raw.iloc[r_ng, j]])).iloc[0]
                if pd.notna(v) and v > 20:
                    item = {"fecha": dt, col_val: v}
                    if r_nac is not None:
                        item["nacionales"] = a_num_smart(pd.Series([raw.iloc[r_nac, j]])).iloc[0]
                    if r_imp is not None:
                        item["importados"] = a_num_smart(pd.Series([raw.iloc[r_imp, j]])).iloc[0]
                    rows.append(item)
            if rows:
                df_h = pd.DataFrame(rows).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
                if _validar_df_sipm(df_h, col_val):
                    return df_h
    return pd.DataFrame()


def _calcular_acum_anio(df, col_idx):
    res = pd.Series(np.nan, index=df.index, dtype=float)
    fechas = pd.to_datetime(df["fecha"])
    idx_dic = {}
    for i, dt in enumerate(fechas):
        if dt.month == 12 and pd.notna(df.loc[i, col_idx]):
            idx_dic[dt.year] = float(df.loc[i, col_idx])
    for i, dt in enumerate(fechas):
        base = idx_dic.get(dt.year - 1)
        val = df.loc[i, col_idx]
        if base and base > 0 and pd.notna(val):
            res.iloc[i] = (float(val) / base - 1.0) * 100.0
    return res


@st.cache_data(ttl=3600)
def cargar_ipim_mayorista():
    """Descarga el SIPM completo del INDEC: IPIM (con Nacionales/Importados), IPIB e IPP."""
    df_ipim, df_ipib, df_ipp = pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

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
# 4. ACTIVIDAD: EMAE, EMAE SECTORES Y PBI OFICIAL INDEC
# ------------------------------------------------------------------
@st.cache_data(ttl=3600)
def cargar_emae_oficial():
    candidatos = []
    try:
        r = requests.get("https://www.indec.gob.ar/ftp/cuadros/economia/sh_emae_mensual_base2004.xls", headers=HEADERS, verify=False, timeout=35)
        if r.status_code == 200:
            raw = pd.read_excel(io.BytesIO(r.content), header=None)
            filas, anio_act = [], None
            for i in range(len(raw)):
                dt, anio_act = _parsear_fecha_fila_indec(raw.iloc[i, 0], raw.iloc[i, 1] if raw.shape[1] > 1 else None, anio_act)
                if dt is None:
                    continue
                vo = a_num_smart(pd.Series([raw.iloc[i, 2]])).iloc[0] if raw.shape[1] > 2 else np.nan
                vd = a_num_smart(pd.Series([raw.iloc[i, 4]])).iloc[0] if raw.shape[1] > 4 else np.nan
                vt = a_num_smart(pd.Series([raw.iloc[i, 6]])).iloc[0] if raw.shape[1] > 6 else np.nan
                if pd.notna(vo) and pd.notna(vd) and vo > 50:
                    filas.append({"fecha": dt, "original": vo, "desest": vd, "tendencia": vt})
            if len(filas) >= 24:
                candidatos.append(pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True))
    except Exception:
        pass

    try:
        d_dg = cargar_datos_gob("143.3_NO_PR_2004_A_21,143.3_NO_PR_2004_A_31,143.3_NO_PR_2004_A_28", start_date="2016-01-01")
        d_dg.columns = ["fecha", "original", "desest", "tendencia"]
        if len(d_dg.dropna(subset=["desest"])) >= 24:
            candidatos.append(d_dg.dropna(subset=["desest"]).reset_index(drop=True))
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
    try:
        r = requests.get("https://www.indec.gob.ar/ftp/cuadros/economia/sh_emae_actividad_base2004.xls", headers=HEADERS, verify=False, timeout=35)
        if r.status_code == 200:
            raw = pd.read_excel(io.BytesIO(r.content), header=None)
            r_hdr = None
            for i in range(min(15, len(raw))):
                fila_txt = " ".join(norm(v) for v in raw.iloc[i].values if pd.notna(v))
                if "agricultura" in fila_txt and "industria" in fila_txt:
                    r_hdr = i
                    break
            if r_hdr is not None:
                cols_map = {}
                for j in range(2, raw.shape[1]):
                    nom_c = str(raw.iloc[r_hdr, j]).strip() if pd.notna(raw.iloc[r_hdr, j]) else ""
                    if nom_c and "nan" not in nom_c.lower() and "impuestos" not in norm(nom_c) and "nivel general" not in norm(nom_c):
                        nom_c = re.sub(r"^[A-P]\s*[-–.]\s*", "", nom_c).strip()
                        cols_map[j] = nom_c
                filas, anio_act = [], None
                for i in range(r_hdr + 1, len(raw)):
                    dt, anio_act = _parsear_fecha_fila_indec(raw.iloc[i, 0], raw.iloc[i, 1] if raw.shape[1] > 1 else None, anio_act)
                    if dt is None:
                        continue
                    item = {"fecha": dt}
                    ok = False
                    for j, nom_c in cols_map.items():
                        v = a_num_smart(pd.Series([raw.iloc[i, j]])).iloc[0]
                        item[nom_c] = v
                        if pd.notna(v) and v > 10:
                            ok = True
                    if ok:
                        filas.append(item)
                if len(filas) >= 24:
                    return pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
    except Exception:
        pass
    return pd.DataFrame()


def _parsear_hoja_oferta_demanda(raw, prefijo=""):
    """Lee una hoja de Oferta y Demanda Global (precios de 2004) en orientación horizontal o vertical."""
    if raw.shape[0] < 8 or raw.shape[1] < 4:
        return pd.DataFrame()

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
            for clave, c_idx in cols_obj.items():
                item[f"{clave}{prefijo}"] = a_num_smart(pd.Series([raw.iloc[i, c_idx]])).iloc[0]
            if pd.notna(item.get(f"pib{prefijo}")) and item[f"pib{prefijo}"] > 100:
                rows.append(item)
        if len(rows) >= 8:
            return pd.DataFrame(rows).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)

    return pd.DataFrame()


def _parsear_desest_y_tendencia_pbi(xls):
    df_des, df_tend = pd.DataFrame(), pd.DataFrame()
    for hoja in xls.sheet_names:
        hn = norm(hoja)
        raw = pd.read_excel(xls, sheet_name=hoja, header=None)
        enc = " ".join(norm(v) for v in raw.head(8).values.ravel() if pd.notna(v))
        es_tend = "tendencia" in hn or "tendencia" in enc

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
    desde los Excel oficiales del INDEC (sh_oferta_demanda_*.xls y sh_oferta_demanda_desest_*.xls),
    con respaldo automático en datos.gob.ar. Valores estandarizados en miles de millones de ARS de 2004.
    """
    df_orig, df_des, df_tend = pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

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
            break

    # Respaldo API datos.gob.ar si faltan series
    if df_orig.empty:
        try:
            d_alt = cargar_datos_gob("4.2_OGP_2004_T_17", start_date="2004-01-01")
            d_alt.columns = ["fecha", "pib_orig"]
            df_orig = d_alt.dropna(subset=["pib_orig"]).reset_index(drop=True)
        except Exception:
            pass

    if df_orig.empty and df_des.empty:
        return pd.DataFrame()

    if not df_orig.empty and not df_des.empty:
        df = pd.merge(df_orig, df_des, on="fecha", how="outer")
    elif not df_orig.empty:
        df = df_orig.copy()
    else:
        df = df_des.copy()

    if not df_tend.empty:
        df = pd.merge(df, df_tend[["fecha", "pib_tend"]], on="fecha", how="left")

    df = df.sort_values("fecha").drop_duplicates("fecha").reset_index(drop=True)

    # Estandarizar a miles de millones de ARS a precios de 2004 (si viene en millones > 100.000, dividir por 1000)
    cols_num = [c for c in df.columns if c != "fecha"]
    for c in cols_num:
        med = df[c].dropna().abs().median()
        if pd.notna(med) and med > 20000:
            df[c] = df[c] / 1000.0

    # Si falta Tendencia-Ciclo explícita, estimar suavizado centrado sobre desestacionalizado
    if "pib_tend" not in df.columns or df["pib_tend"].isna().all():
        if "pib_desest" in df.columns:
            df["pib_tend"] = df["pib_desest"].rolling(5, center=True, min_periods=2).mean()

    # Exportaciones Netas (X - M)
    if "x_orig" in df.columns and "m_orig" in df.columns:
        df["xn_orig"] = df["x_orig"] - df["m_orig"]
    if "x_desest" in df.columns and "m_desest" in df.columns:
        df["xn_desest"] = df["x_desest"] - df["m_desest"]

    # Variaciones interanuales (% i.a.) sobre serie original y participaciones % del PBI
    for comp in ("pib", "cp", "cg", "fbcf", "x", "m"):
        co = f"{comp}_orig"
        cd = f"{comp}_desest"
        if co in df.columns:
            df[f"{comp}_ia"] = df[co].pct_change(4, fill_method=None) * 100.0
            if comp != "pib" and "pib_orig" in df.columns:
                df[f"{comp}_pct_pbi"] = (df[co] / df["pib_orig"]) * 100.0
        if cd in df.columns:
            df[f"{comp}_qq"] = df[cd].pct_change(1, fill_method=None) * 100.0

    if "xn_orig" in df.columns and "pib_orig" in df.columns:
        df["xn_pct_pbi"] = (df["xn_orig"] / df["pib_orig"]) * 100.0

    df["trimestre"] = df["fecha"].apply(fmt_trim_es)
    return df


# ------------------------------------------------------------------
# 5. CONECTORES BCRA Y MECON (COMPATIBILIDAD CON TODAS LAS VISTAS)
# ------------------------------------------------------------------
@st.cache_data(ttl=7200)
def cargar_catalogo_bcra():
    try:
        r = requests.get(BASE_BCRA, headers=HEADERS, verify=False, timeout=25)
        r.raise_for_status()
        return r.json().get("results", [])
    except Exception:
        return []


def buscar_id_bcra(catalogo, incluir, excluir=None):
    excluir = [norm(e) for e in (excluir or [])]
    incluir = [norm(p) for p in incluir]
    for item in catalogo or []:
        dn = norm(item.get("descripcion", ""))
        if all(p in dn for p in incluir) and not any(e in dn for e in excluir):
            return item.get("idVariable")
    return None


@st.cache_data(ttl=3600)
def cargar_bcra_serie(id_var, desde="2016-12-01", hasta=None):
    if id_var is None:
        return pd.DataFrame(columns=["fecha", "valor"])
    hasta = hasta or HOY_STR
    try:
        r = requests.get(
            f"{BASE_BCRA}/{id_var}",
            params={"desde": desde, "hasta": hasta, "limit": 3000},
            headers=HEADERS, verify=False, timeout=30
        )
        r.raise_for_status()
        res = r.json().get("results", [])
        if res and isinstance(res[0], dict) and "detalle" in res[0]:
            res = res[0]["detalle"]
        df = pd.DataFrame(res)
        if df.empty:
            return pd.DataFrame(columns=["fecha", "valor"])
        df["fecha"] = pd.to_datetime(df["fecha"], errors="coerce")
        df["valor"] = pd.to_numeric(df["valor"], errors="coerce")
        return df[["fecha", "valor"]].dropna().sort_values("fecha").reset_index(drop=True)
    except Exception:
        return pd.DataFrame(columns=["fecha", "valor"])


@st.cache_data(ttl=3600)
def cargar_tc_mayorista(desde="2016-12-01"):
    df = cargar_bcra_serie(5, desde=desde)
    if df.empty:
        cat = cargar_catalogo_bcra()
        vid = buscar_id_bcra(cat, ["tipo de cambio", "3500"]) or buscar_id_bcra(cat, ["tipo de cambio", "referencia"])
        df = cargar_bcra_serie(vid, desde=desde)
    return df


@st.cache_data(ttl=3600)
def cargar_tasa_referencia_ult():
    cat = cargar_catalogo_bcra()
    for kws in (["tasa de politica monetaria"], ["tamar"], ["badlar", "privados"]):
        vid = buscar_id_bcra(cat, kws)
        if vid:
            df = cargar_bcra_serie(vid, desde=f"{HOY.year - 1}-01-01")
            if not df.empty:
                ult = df.iloc[-1]
                nom = next((it.get("descripcion", "Tasa de Referencia") for it in cat if it.get("idVariable") == vid), "Tasa")
                return float(ult["valor"]), ult["fecha"], nom
    return np.nan, pd.NaT, "Tasa de Referencia"


@st.cache_data(ttl=7200)
def cargar_balance_bcra_oficial():
    return obtener_csv_ckan_inteligente(
        ["sspm-estado-resumido-activos-pasivos-bcra"],
        "estado resumido activos pasivos bcra balance",
        palabras_recurso=["balance", "bcra", "activos"],
        min_cols=3
    )


@st.cache_data(ttl=7200)
def cargar_deuda_mecon_oficial():
    return obtener_csv_ckan_inteligente(
        ["sspm-deuda-publica-administracion-central"],
        "deuda publica administracion central mecon",
        palabras_recurso=["deuda", "publica"],
        min_cols=3
    )
