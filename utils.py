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
    altura=None,
    fuente="INDEC / BCRA / MECON"
):
    """Estandarización global de gráficos:
    - Series mensuales en español corto (Ene 26, Mar 26...) con ticks cada 2 meses.
    - Máximo 2 decimales en tooltips.
    - Pie de autoría estampado dentro de cada gráfico ('Elaboración propia — Valentino Kleja').
    """
    fmt_num = f",.{dec_hover}f"
    tiene_leyenda_abajo = (
        getattr(fig.layout, "legend", None) is not None
        and getattr(fig.layout.legend, "y", None) is not None
        and float(fig.layout.legend.y) < 0
    )
    margen_inf = 96 if tiene_leyenda_abajo else (76 if (horizontal and titulo_x) else 66)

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

    # Estampar pie de fuente y autoría dentro del lienzo del gráfico (sin duplicar)
    ya_tiene_marca = any(
        "valentino kleja" in norm(getattr(a, "text", ""))
        for a in (fig.layout.annotations or [])
    )
    if not ya_tiene_marca:
        y_pos = -0.27 if tiene_leyenda_abajo else (-0.21 if (horizontal and titulo_x) else -0.18)
        fig.add_annotation(
            text=f"Fuente: {fuente}  ·  Elaboración propia — Valentino Kleja",
            xref="paper", yref="paper",
            x=0, y=y_pos,
            xanchor="left", yanchor="top",
            showarrow=False,
            font=dict(size=10, color="#64748B")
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
# 3. INFLACIÓN: IPC GENERAL, DIVISIONES, CATEGORÍAS Y SIPM COMPLETO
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
            cols_ok = {"Nivel General": c_ng, "IPC Núcleo": c_nu, "Estacional": c_es, "Regulados": c_re}
            cols_ok = {k: v for k, v in cols_ok.items() if v is not None}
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
                cols_m = {"IPC Núcleo": c_nu, "Estacional": c_es, "Regulados": c_re}
                cols_m = {k: v for k, v in cols_m.items() if v is not None}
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

def _validar_df_sipm(df, col_main="nivel_general"):
    if df.empty or len(df) < 24 or col_main not in df.columns:
        return False
    df = df.dropna(subset=["fecha", col_main]).sort_values("fecha")
    if df["fecha"].max() < pd.Timestamp(2024, 1, 1):
        return False
    vm = df[col_main].pct_change(fill_method=None).abs().dropna()
    if vm.empty or vm.max() > 1.5:
        return False
    return True

def _leer_sipm_hoja_universal(raw):
    """Extrae Nivel General, Nacionales, Primarios, Manufacturados+Energía e Importados de cualquier cuadro SIPM."""
    if raw.shape[0] < 12 or raw.shape[1] < 3:
        return pd.DataFrame()

    # Intento A: Formato vertical
    col_ng = col_nac = col_pri = col_man = col_imp = None
    for j in range(raw.shape[1]):
        ch = " ".join(norm(raw.iloc[i, j]) for i in range(min(15, len(raw))) if pd.notna(raw.iloc[i, j]))
        if "nivel general" in ch and col_ng is None:
            col_ng = j
        elif "productos nacionales" in ch and "primario" not in ch and "manufactur" not in ch and col_nac is None:
            col_nac = j
        elif "productos primarios" in ch and "agropec" not in ch and col_pri is None:
            col_pri = j
        elif ("manufacturados y energia" in ch or ("productos manufacturados" in ch and col_man is None)):
            if "manufacturados y energia" in ch or col_man is None:
                col_man = j
        elif "productos importados" in ch and col_imp is None:
            col_imp = j

    if col_ng is not None and col_ng >= 1:
        pares_fecha = [(0, 1)] + ([(1, 2), (0, 2)] if col_ng >= 3 else [])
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
                    item = {"fecha": dt, "nivel_general": float(v_ng)}
                    for nom_c, c_idx in [("nacionales", col_nac), ("primarios", col_pri), ("manufacturados", col_man), ("importados", col_imp)]:
                        if c_idx is not None:
                            vv = a_num_smart(pd.Series([raw.iloc[i, c_idx]])).iloc[0]
                            if pd.notna(vv):
                                item[nom_c] = float(vv)
                    filas.append(item)
            if len(filas) >= 24:
                df_v = pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
                if _validar_df_sipm(df_v):
                    return df_v

    # Intento B: Formato horizontal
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
        r_ng = r_nac = r_pri = r_man = r_imp = None
        for i in range(r_hdr_f + 1, min(r_hdr_f + 75, len(raw))):
            lbl = " ".join(norm(raw.iloc[i, k]) for k in range(min(3, raw.shape[1])) if pd.notna(raw.iloc[i, k]))
            c0 = norm(raw.iloc[i, 0])
            if (c0 == "ng" or "nivel general" in lbl) and r_ng is None:
                r_ng = i
            elif (c0 == "n" or "productos nacionales" in lbl) and "primario" not in lbl and "manufactur" not in lbl and r_nac is None:
                r_nac = i
            elif "productos primarios" in lbl and "agropec" not in lbl and r_pri is None:
                r_pri = i
            elif "manufacturados y energia" in lbl and r_man is None:
                r_man = i
            elif "productos manufacturados" in lbl and r_man is None:
                r_man = i
            elif (c0 == "i" or "productos importados" in lbl) and r_imp is None:
                r_imp = i

        if r_ng is not None:
            filas = []
            for j, dt in sorted(col_a_fecha.items(), key=lambda kv: kv[1]):
                v_ng = a_num_smart(pd.Series([raw.iloc[r_ng, j]])).iloc[0]
                if pd.notna(v_ng) and v_ng > 30:
                    item = {"fecha": dt, "nivel_general": float(v_ng)}
                    for nom_c, r_idx in [("nacionales", r_nac), ("primarios", r_pri), ("manufacturados", r_man), ("importados", r_imp)]:
                        if r_idx is not None:
                            vv = a_num_smart(pd.Series([raw.iloc[r_idx, j]])).iloc[0]
                            if pd.notna(vv):
                                item[nom_c] = float(vv)
                    filas.append(item)
            if len(filas) >= 24:
                df_h = pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
                if _validar_df_sipm(df_h):
                    return df_h
    return pd.DataFrame()

def _enriquecer_variaciones_sipm(df, pref):
    df = df.sort_values("fecha").reset_index(drop=True)
    df[f"{pref}_m"] = df["nivel_general"].pct_change(fill_method=None) * 100.0
    df[f"{pref}_ia"] = df["nivel_general"].pct_change(12, fill_method=None) * 100.0
    mapa = df.set_index("fecha")["nivel_general"].to_dict()
    df[f"{pref}_acum"] = [
        ((row["nivel_general"] / mapa[pd.Timestamp(row["fecha"].year - 1, 12, 1)]) - 1.0) * 100.0
        if pd.Timestamp(row["fecha"].year - 1, 12, 1) in mapa else np.nan
        for _, row in df.iterrows()
    ]
    for sub in ["nacionales", "primarios", "manufacturados", "importados"]:
        if sub in df.columns:
            df[f"{sub}_m"] = df[sub].pct_change(fill_method=None) * 100.0
            df[f"{sub}_ia"] = df[sub].pct_change(12, fill_method=None) * 100.0
            m_sub = df.set_index("fecha")[sub].to_dict()
            df[f"{sub}_acum"] = [
                ((row[sub] / m_sub[pd.Timestamp(row["fecha"].year - 1, 12, 1)]) - 1.0) * 100.0
                if pd.notna(row[sub]) and pd.Timestamp(row["fecha"].year - 1, 12, 1) in m_sub and pd.notna(m_sub[pd.Timestamp(row["fecha"].year - 1, 12, 1)]) else np.nan
                for _, row in df.iterrows()
            ]
    return df

@st.cache_data(ttl=3600)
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
                raw = pd.read_excel(xls, sheet_name=hoja, header=None)
                enc_txt = " ".join(norm(x) for x in raw.head(10).values.ravel() if pd.notna(x))
                clave = None
                if "ipim" in hn or "ipim" in enc_txt or ("internos al por mayor" in enc_txt and "basicos" not in enc_txt) or "cuadro 1" in hn:
                    clave = "IPIM"
                elif "ipib" in hn or "ipib" in enc_txt or "basicos al por mayor" in enc_txt or "cuadro 2" in hn:
                    clave = "IPIB"
                elif "ipp" in hn or "ipp" in enc_txt or "basicos del productor" in enc_txt or "cuadro 3" in hn:
                    clave = "IPP"
                if clave and clave not in out:
                    df_c = _leer_sipm_hoja_universal(raw)
                    if not df_c.empty:
                        out[clave] = _enriquecer_variaciones_sipm(df_c, clave.lower())
    except Exception:
        pass

    # Respaldo API datos.gob.ar para IPIM si fallara el Excel del INDEC
    if "IPIM" not in out:
        try:
            r = requests.get(URL_SEARCH_DG, params={"q": "ipim nivel general", "limit": 30}, headers=HEADERS, timeout=25)
            if r.status_code ==
