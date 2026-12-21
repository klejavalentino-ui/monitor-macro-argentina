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
import plotly.express as px
import plotly.graph_objects as go

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
BASE_BCRA = "https://api.bcra.gob.ar/estadisticas/v4.0/monetarias"
HOY = datetime.date.today()
HOY_STR = HOY.strftime("%Y-%m-%d")

# Paleta ejecutiva sobria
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

st.set_page_config(page_title="Monitor Macro Argentina", layout="wide")
st.title("Monitor Macroeconómico — Argentina")
st.caption("Fuentes oficiales: INDEC, Banco Central (BCRA) y Ministerio de Economía (MECON)")

# ------------------------------------------------------------------
# 1. UTILIDADES GENERALES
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
    return f"{MESES_ES[dt.month]} {dt.year}"

def a_num(serie):
    return pd.to_numeric(
        serie.astype(str).str.strip().str.replace(".", "", regex=False).str.replace(",", ".", regex=False),
        errors="coerce"
    )

def a_num_smart(serie):
    """Convierte textos numéricos con coma o punto decimal sin destruir decimales."""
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

# ------------------------------------------------------------------
# 2. EXTRACCIÓN DE DATOS OFICIALES (CON CACHÉ)
# ------------------------------------------------------------------
@st.cache_data(ttl=3600)
def cargar_datos_gob(ids_str, start_date="2016-12-01"):
    url = "https://apis.datos.gob.ar/series/api/series/"
    params = {"ids": ids_str, "start_date": start_date, "limit": 1000, "format": "csv"}
    r = requests.get(url, params=params, headers=HEADERS, timeout=35)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text), parse_dates=[0])
    col_fecha = df.columns[0]
    df[col_fecha] = pd.to_datetime(df[col_fecha], errors="coerce")
    for c in df.columns[1:]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna(subset=[col_fecha]).sort_values(col_fecha).reset_index(drop=True)

@st.cache_data(ttl=7200)
def obtener_csv_ckan(package_id, palabra_clave=""):
    """Obtiene la URL oficial de descarga CSV desde el catálogo de datos.gob.ar."""
    url = f"https://datos.gob.ar/api/3/action/package_show?id={package_id}"
    r = requests.get(url, headers=HEADERS, timeout=25)
    r.raise_for_status()
    recursos = r.json().get("result", {}).get("resources", [])
    csvs = [res for res in recursos if str(res.get("format", "")).upper() == "CSV" and res.get("url")]
    if palabra_clave:
        filtrados = [res for res in csvs if palabra_clave in norm(res.get("name", "") + " " + res.get("url", ""))]
        if filtrados:
            csvs = filtrados
    if not csvs:
        return pd.DataFrame()
    r_csv = requests.get(csvs[0]["url"], headers=HEADERS, timeout=35)
    r_csv.raise_for_status()
    df = pd.read_csv(io.StringIO(r_csv.text))
    col_f = df.columns[0]
    df[col_f] = pd.to_datetime(df[col_f], errors="coerce")
    for c in df.columns[1:]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna(subset=[col_f]).sort_values(col_f).reset_index(drop=True)

@st.cache_data(ttl=3600)
def cargar_ipc_indec_completo():
    """Lee directo el CSV oficial del INDEC (actualizado el mismo día del dato)."""
    url = "https://www.indec.gob.ar/ftp/cuadros/economia/serie_ipc_divisiones.csv"
    r = requests.get(url, headers=HEADERS, verify=False, timeout=35)
    r.raise_for_status()
    texto = r.content.decode("latin-1", errors="replace")
    sep = ";" if texto.splitlines()[0].count(";") >= 3 else ","
    df = pd.read_csv(io.StringIO(texto), sep=sep, dtype=str)
    df.columns = [norm(c) for c in df.columns]

    col_desc = next((c for c in df.columns if "descrip" in c), df.columns[1])
    col_clas = next((c for c in df.columns if "clasif" in c), None)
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
    df["clasificador"] = df[col_clas].apply(norm) if col_clas else ""
    df["indice"] = a_num_smart(df[col_ind]) if col_ind else np.nan
    df["var_mensual"] = a_num_smart(df[col_vm]) if col_vm else np.nan
    df["var_interanual"] = a_num_smart(df[col_via]) if col_via else np.nan

    df = df.dropna(subset=["fecha"]).sort_values("fecha").reset_index(drop=True)
    return df

@st.cache_data(ttl=3600)
def cargar_ipim_mayorista():
    """Descarga IPIM Nivel General desde el Excel oficial del INDEC o respaldo datos.gob.ar."""
    # Intento 1: Excel oficial del INDEC (actualizado al último mes publicado)
    try:
        url = "https://www.indec.gob.ar/ftp/cuadros/economia/series_sipm_dic2015.xls"
        r = requests.get(url, headers=HEADERS, verify=False, timeout=35)
        r.raise_for_status()
        xls = pd.ExcelFile(io.BytesIO(r.content))
        hoja = next((s for s in xls.sheet_names if "ipim" in norm(s)), xls.sheet_names[0])
        raw = pd.read_excel(xls, sheet_name=hoja, header=None)

        # Detectar columna de Nivel General y filas de fechas
        col_ng = None
        for idx, row in raw.head(25).iterrows():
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
            for idx, row in raw.iterrows():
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
                df_ipim["var_mensual"] = df_ipim["ipim"].pct_change() * 100
                df_ipim["var_interanual"] = df_ipim["ipim"].pct_change(12) * 100
                return df_ipim.reset_index(drop=True)
    except Exception:
        pass

    # Intento 2: Respaldo oficial desde datos.gob.ar
    df_ck = obtener_csv_ckan("sspm-indice-precios-internos-al-por-mayor-ipim-dic-2015-100")
    if not df_ck.empty:
        col_f = df_ck.columns[0]
        col_ng = next((c for c in df_ck.columns[1:] if "nivel_general" in norm(c)), df_ck.columns[1])
        df_ipim = df_ck[[col_f, col_ng]].dropna().copy()
        df_ipim.columns = ["fecha", "ipim"]
        df_ipim["var_mensual"] = df_ipim["ipim"].pct_change() * 100
        df_ipim["var_interanual"] = df_ipim["ipim"].pct_change(12) * 100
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

@st.cache_data(ttl=7200)
def cargar_balance_bcra_oficial():
    """Obtiene el Estado Resumido de Activos, Pasivos y Patrimonio Neto del BCRA (datos.gob.ar)."""
    return obtener_csv_ckan("sspm-activos-pasivos-banco-central-republica-argentina")

@st.cache_data(ttl=7200)
def cargar_deuda_mecon_oficial():
    """Busca y descarga automáticamente el último Excel oficial de Deuda Pública en argentina.gob.ar."""
    urls_paginas = [
        "https://www.argentina.gob.ar/economia/finanzas/datos-mensuales",
        "https://www.argentina.gob.ar/economia/finanzas/datos-mensuales-de-la-deuda/informes-mensuales",
    ]
    enlaces_xlsx = []
    for pag in urls_paginas:
        try:
            r = requests.get(pag, headers=HEADERS, timeout=25)
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a["href"].strip()
                if ".xlsx" in href.lower() or ".xls" in href.lower():
                    full_url = urljoin(pag, href)
                    txt = norm(a.get_text(" ", strip=True) + " " + href)
                    enlaces_xlsx.append((full_url, txt))
        except Exception:
            continue

    # Priorizar archivos que mencionen perfil/vencimientos/boletin/serie
    enlaces_unicos = []
    vistos = set()
    for u, t in enlaces_xlsx:
        if u not in vistos:
            vistos.add(u)
            enlaces_unicos.append((u, t))

    resultado = {"vencimientos": pd.DataFrame(), "stock_moneda": pd.DataFrame(), "url_fuente": None}

    def _extraer_vencimientos(xls):
        """Busca la hoja de perfil de vencimientos y extrae columnas de período, pesos y dólares."""
        hojas_cand = sorted(
            xls.sheet_names,
            key=lambda s: (
                0 if ("vencim" in norm(s) or "perfil" in norm(s)) else
                1 if ("cuadro" in norm(s) or "serv" in norm(s)) else 2
            )
        )
        meses_pat = r"(ene|feb|mar|abr|may|jun|jul|ago|sep|oct|nov|dic|202\d|203\d)"
        for hoja in hojas_cand:
            try:
                raw = pd.read_excel(xls, sheet_name=hoja, header=None)
                if raw.shape[0] < 5 or raw.shape[1] < 3:
                    continue
                texto_hoja = " ".join(norm(x) for x in raw.head(25).values.ravel() if pd.notna(x))
                if not (("vencim" in texto_hoja or "perfil" in texto_hoja or "servicios" in texto_hoja)
                        and ("pesos" in texto_hoja or "moneda local" in texto_hoja or "moneda nacional" in texto_hoja)
                        and ("dolar" in texto_hoja or "extranjera" in texto_hoja or "usd" in texto_hoja)):
                    continue

                # Ubicar fila de encabezado con Moneda / Pesos / Dólares
                hdr_idx = None
                col_pesos, col_usd = None, None
                for i in range(min(25, len(raw))):
                    vals = [norm(v) for v in raw.iloc[i].tolist()]
                    p_idx = next((j for j, v in enumerate(vals) if ("pesos" in v or "moneda nacional" in v or "moneda local" in v) and "total" not in v), None)
                    u_idx = next((j for j, v in enumerate(vals) if ("dolar" in v or "moneda extranjera" in v or "usd" in v) and "total" not in v), None)
                    if p_idx is not None and u_idx is not None:
                        hdr_idx, col_pesos, col_usd = i, p_idx, u_idx
                        break

                if hdr_idx is not None:
                    filas = []
                    for i in range(hdr_idx + 1, min(hdr_idx + 40, len(raw))):
                        lbl = str(raw.iloc[i, 0]).strip() if pd.notna(raw.iloc[i, 0]) else ""
                        if not lbl and raw.shape[1] > 1 and pd.notna(raw.iloc[i, 1]):
                            lbl = str(raw.iloc[i, 1]).strip()
                        nlbl = norm(lbl)
                        if not nlbl or "total" in nlbl or "fuente" in nlbl or "nota" in nlbl:
                            continue
                        if re.search(meses_pat, nlbl):
                            vp = a_num_smart(pd.Series([raw.iloc[i, col_pesos]])).iloc[0]
                            vu = a_num_smart(pd.Series([raw.iloc[i, col_usd]])).iloc[0]
                            if pd.notna(vp) or pd.notna(vu):
                                filas.append({
                                    "Periodo": lbl[:15],
                                    "Pesos_USD_M": 0.0 if pd.isna(vp) else float(vp),
                                    "Dolares_USD_M": 0.0 if pd.isna(vu) else float(vu),
                                })
                    if len(filas) >= 3:
                        return pd.DataFrame(filas)
            except Exception:
                continue
        return pd.DataFrame()

    def _extraer_stock_moneda(xls):
        """Extrae composición histórica o actual de deuda en Pesos vs. Moneda Extranjera."""
        for hoja in xls.sheet_names:
            try:
                raw = pd.read_excel(xls, sheet_name=hoja, header=None)
                texto = " ".join(norm(x) for x in raw.head(20).values.ravel() if pd.notna(x))
                if "moneda" not in texto and "pesos" not in texto:
                    continue
                for i in range(min(25, len(raw))):
                    vals = [norm(v) for v in raw.iloc[i].tolist()]
                    p_idx = next((j for j, v in enumerate(vals) if ("pesos" in v or "moneda nacional" in v) and "total" not in v), None)
                    u_idx = next((j for j, v in enumerate(vals) if ("moneda extranjera" in v or "dolares" in v or "usd" in v) and "total" not in v), None)
                    if p_idx is not None and u_idx is not None:
                        filas = []
                        for k in range(i + 1, len(raw)):
                            f_val = raw.iloc[k, 0]
                            dt = pd.to_datetime(f_val, errors="coerce")
                            if pd.notna(dt):
                                vp = a_num_smart(pd.Series([raw.iloc[k, p_idx]])).iloc[0]
                                vu = a_num_smart(pd.Series([raw.iloc[k, u_idx]])).iloc[0]
                                if pd.notna(vp) and pd.notna(vu):
                                    filas.append({"fecha": dt, "Pesos_USD_M": float(vp), "Dolares_USD_M": float(vu)})
                        if len(filas) >= 6:
                            return pd.DataFrame(filas).sort_values("fecha").reset_index(drop=True)
            except Exception:
                continue
        return pd.DataFrame()

    for url_x, _ in enlaces_unicos[:6]:
        try:
            rx = requests.get(url_x, headers=HEADERS, timeout=35)
            if rx.status_code != 200:
                continue
            xls = pd.ExcelFile(io.BytesIO(rx.content))
            if resultado["vencimientos"].empty:
                df_v = _extraer_vencimientos(xls)
                if not df_v.empty:
                    resultado["vencimientos"] = df_v
                    resultado["url_fuente"] = url_x
            if resultado["stock_moneda"].empty:
                df_s = _extraer_stock_moneda(xls)
                if not df_s.empty:
                    resultado["stock_moneda"] = df_s
                    if not resultado["url_fuente"]:
                        resultado["url_fuente"] = url_x
            if not resultado["vencimientos"].empty and not resultado["stock_moneda"].empty:
                break
        except Exception:
            continue

    return resultado

# ------------------------------------------------------------------
# 3. CARGA COMPARTIDA (IPC, CATÁLOGO BCRA Y TIPO DE CAMBIO)
# ------------------------------------------------------------------
try:
    df_ipc_raw = cargar_ipc_indec_completo()
    df_ipc_ng = df_ipc_raw[df_ipc_raw["desc_norm"] == "nivel general"].sort_values("fecha").copy()
    if df_ipc_ng["var_mensual"].isna().all() and not df_ipc_ng["indice"].isna().all():
        df_ipc_ng["var_mensual"] = df_ipc_ng["indice"].pct_change() * 100
        df_ipc_ng["var_interanual"] = df_ipc_ng["indice"].pct_change(12) * 100
    df_ipc_ng["mm3"] = df_ipc_ng["var_mensual"].rolling(3).mean()
    err_ipc = None
except Exception as e:
    # Respaldo automático en datos.gob.ar si INDEC FTP fallara
    df_ipc_raw = pd.DataFrame()
    try:
        df_ipc_ng = cargar_datos_gob("145.3_INGNACNAL_DICI_M_15", start_date="2016-12-01")
        df_ipc_ng.columns = ["fecha", "indice"]
        df_ipc_ng["var_mensual"] = df_ipc_ng["indice"].pct_change() * 100
        df_ipc_ng["var_interanual"] = df_ipc_ng["indice"].pct_change(12) * 100
        df_ipc_ng["mm3"] = df_ipc_ng["var_mensual"].rolling(3).mean()
        err_ipc = None
    except Exception as e2:
        df_ipc_ng = pd.DataFrame()
        err_ipc = str(e2)

try:
    cat_bcra = cargar_catalogo_bcra()
    id_tc_3500, _ = buscar_id_bcra(cat_bcra, ["3500|mayorista"], solo_diaria=True)
    id_tc_3500 = id_tc_3500 or 5
    df_tc_global = cargar_bcra_serie(id_tc_3500, desde="2020-01-01")
    ult_tc_global = float(df_tc_global.iloc[-1]["valor"]) if not df_tc_global.empty else 1100.0
except Exception:
    cat_bcra = pd.DataFrame()
    df_tc_global = pd.DataFrame()
    ult_tc_global = 1100.0

# ------------------------------------------------------------------
# 4. FILTRO LATERAL GLOBAL (AÑO Y MES)
# ------------------------------------------------------------------
st.sidebar.header("Período de análisis")
meses_disponibles = pd.date_range("2020-01-01", pd.Timestamp(HOY.year, HOY.month, 1), freq="MS").tolist()
default_ini = pd.Timestamp(2024, 1, 1) if pd.Timestamp(2024, 1, 1) in meses_disponibles else meses_disponibles[0]
default_fin = meses_disponibles[-1]

f_ini, f_fin = st.sidebar.select_slider(
    "Rango (Mes y Año):",
    options=meses_disponibles,
    value=(default_ini, default_fin),
    format_func=fmt_mes_es
)
f_fin_limite = (f_fin + pd.offsets.MonthEnd(0))

st.sidebar.markdown("---")
st.sidebar.metric("Tipo de Cambio Mayorista", f"${fmt_ar(ult_tc_global, 2)}")
if st.sidebar.button("Actualizar datos"):
    st.cache_data.clear()
    st.rerun()

# ------------------------------------------------------------------
# 5. 6 PESTAÑAS DEL TABLERO
# ------------------------------------------------------------------
tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
    "Inflación",
    "Agregados y Crédito",
    "Balance BCRA y Reservas",
    "Tasas de Interés",
    "Tipo de Cambio",
    "Fiscal y Deuda"
])

# ==================== PESTAÑA 1: INFLACIÓN ====================
with tab1:
    if err_ipc or df_ipc_ng.empty:
        st.error("No se pudieron cargar los datos de inflación en este momento.")
    else:
        ipc_f = df_ipc_ng[(df_ipc_ng["fecha"] >= f_ini) & (df_ipc_ng["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual"])

        if ipc_f.empty:
            st.warning("No hay datos de inflación para el período seleccionado.")
        else:
            ult = ipc_f.iloc[-1]
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Último dato oficial", fmt_mes_es(ult["fecha"]))
            c2.metric("Inflación mensual", f"{fmt_ar(ult['var_mensual'])}%")
            c3.metric("Media móvil 3 meses", f"{fmt_ar(ult['mm3'])}%")
            c4.metric("Inflación interanual", f"{fmt_ar(ult['var_interanual'])}%")

            fig_ipc_m = go.Figure()
            fig_ipc_m.add_trace(go.Bar(x=ipc_f["fecha"], y=ipc_f["var_mensual"], name="Variación mensual (%)", marker_color=AZUL))
            fig_ipc_m.add_trace(go.Scatter(x=ipc_f["fecha"], y=ipc_f["mm3"], name="Media móvil 3M (%)", line=dict(color=TERRACOTA, width=2.5)))
            fig_ipc_m.update_layout(
                title="IPC Nivel General — Variación Mensual y Media Móvil de 3 Meses (%)",
                xaxis_title="Mes", yaxis_title="Porcentaje (%)", hovermode="x unified"
            )
            st.plotly_chart(fig_ipc_m, use_container_width=True)

            with st.expander("¿Cómo se calcula la Media Móvil de 3 meses?"):
                st.markdown(
                    "Para cada mes, la **Media Móvil 3M** promedia la inflación mensual de ese mes y los dos meses anteriores: "
                    "$\\text{MM3}_t = (\\pi_t + \\pi_{t-1} + \\pi_{t-2}) / 3$. "
                    "Sirve para ver la tendencia real de fondo eliminando saltos puntuales de un solo mes."
                )

            # --- Categorías: Núcleo, Estacional y Regulados ---
            if not df_ipc_raw.empty:
                st.markdown("---")
                st.subheader("Inflación por Categorías: Núcleo, Estacional y Regulados")
                cat_map = {
                    "IPC Núcleo": ["nucleo"],
                    "Estacional": ["estacional"],
                    "Regulados": ["regulados"],
                }
                df_cats = []
                for etiqueta, claves in cat_map.items():
                    sub = df_ipc_raw[df_ipc_raw["desc_norm"].apply(lambda x: any(k in x for k in claves))].copy()
                    if not sub.empty:
                        sub = sub[(sub["fecha"] >= f_ini) & (sub["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual"])
                        sub["Categoria"] = etiqueta
                        df_cats.append(sub[["fecha", "Categoria", "var_mensual"]])

                if df_cats:
                    df_cat_all = pd.concat(df_cats, ignore_index=True)
                    fig_cat = px.line(
                        df_cat_all, x="fecha", y="var_mensual", color="Categoria",
                        title="Evolución Mensual por Categoría (% mensual)",
                        labels={"fecha": "Mes", "var_mensual": "% mensual", "Categoria": "Categoría"},
                        color_discrete_map={"IPC Núcleo": MARINO, "Estacional": VERDE, "Regulados": TERRACOTA}
                    )
                    fig_cat.update_layout(hovermode="x unified")
                    st.plotly_chart(fig_cat, use_container_width=True)

                # --- Divisiones COICOP (Ranking del último mes del rango) ---
                st.markdown("---")
                st.subheader("Inflación por Divisiones de la Canasta")
                excluir_div = {"nivel general", "estacional", "estacionales", "nucleo", "ipc nucleo", "regulados", "bienes", "servicios"}
                df_div = df_ipc_raw[
                    (~df_ipc_raw["desc_norm"].isin(excluir_div)) &
                    (df_ipc_raw["fecha"] >= f_ini) & (df_ipc_raw["fecha"] <= f_fin_limite)
                ].dropna(subset=["var_mensual"])

                if not df_div.empty:
                    meses_div = sorted(df_div["fecha"].unique())
                    mes_sel_div = st.selectbox(
                        "Seleccioná el mes para ver el ranking por división:",
                        options=meses_div[::-1],
                        format_func=fmt_mes_es
                    )
                    df_div_m = df_div[df_div["fecha"] == mes_sel_div].drop_duplicates("descripcion").sort_values("var_mensual")
                    ng_mes = df_ipc_ng[df_ipc_ng["fecha"] == mes_sel_div]["var_mensual"]
                    ng_val = float(ng_mes.iloc[0]) if not ng_mes.empty else None

                    fig_div = px.bar(
                        df_div_m, x="var_mensual", y="descripcion", orientation="h",
                        title=f"Variación Mensual por División — {fmt_mes_es(pd.Timestamp(mes_sel_div))} (%)",
                        labels={"var_mensual": "% mensual", "descripcion": ""},
                        color_discrete_sequence=[AZUL],
                        text=df_div_m["var_mensual"].apply(lambda v: f"{fmt_ar(v)}%")
                    )
                    if ng_val is not None:
                        fig_div.add_vline(
                            x=ng_val, line_dash="dash", line_color=TERRACOTA,
                            annotation_text=f"Nivel General: {fmt_ar(ng_val)}%", annotation_position="top right"
                        )
                    fig_div.update_traces(textposition="outside")
                    fig_div.update_layout(height=460)
                    st.plotly_chart(fig_div, use_container_width=True)

            # --- Inflación Mayorista (IPIM) vs IPC ---
            st.markdown("---")
            st.subheader("Inflación Mayorista (IPIM) vs. Minorista (IPC)")
            df_ipim = cargar_ipim_mayorista()
            if not df_ipim.empty:
                ipim_f = df_ipim[(df_ipim["fecha"] >= f_ini) & (df_ipim["fecha"] <= f_fin_limite)].dropna(subset=["var_mensual"])
                if not ipim_f.empty:
                    ult_ip = ipim_f.iloc[-1]
                    m1, m2, m3 = st.columns(3)
                    m1.metric("Último dato IPIM", fmt_mes_es(ult_ip["fecha"]))
                    m2.metric("Mayorista mensual (IPIM)", f"{fmt_ar(ult_ip['var_mensual'])}%")
                    m3.metric("Mayorista interanual", f"{fmt_ar(ult_ip['var_interanual'])}%")

                    comp_p = pd.merge(
                        ipc_f[["fecha", "var_mensual"]].rename(columns={"var_mensual": "Minorista (IPC)"}),
                        ipim_f[["fecha", "var_mensual"]].rename(columns={"var_mensual": "Mayorista (IPIM)"}),
                        on="fecha", how="inner"
                    )
                    fig_ipim = px.line(
                        comp_p, x="fecha", y=["Minorista (IPC)", "Mayorista (IPIM)"],
                        title="Precios Mayoristas (IPIM) vs. Precios al Consumidor (IPC) — Variación Mensual (%)",
                        labels={"fecha": "Mes", "value": "% mensual", "variable": "Índice"},
                        color_discrete_map={"Minorista (IPC)": AZUL, "Mayorista (IPIM)": OCRE}
                    )
                    fig_ipim.update_layout(hovermode="x unified")
                    st.plotly_chart(fig_ipim, use_container_width=True)
            else:
                st.info("Los datos de precios mayoristas no respondieron en esta consulta. Probá actualizar en unos minutos.")

# ==================== PESTAÑA 2: AGREGADOS Y CRÉDITO ====================
with tab2:
    try:
        st.subheader("1. Agregados Monetarios en Pesos")
        vista_ag = st.radio(
            "Expresión de las series:",
            ["Nominal (Billones de Pesos)", "Variación Interanual (%)", "Términos Reales (Base 100, ajustado por inflación)"],
            horizontal=True
        )
        series_map = {"Base Monetaria": 15, "M1 (Pesos)": 1232, "M2 (Pesos)": 1233}
        dfs_ag = {}
        for nombre, iv in series_map.items():
            s = cargar_bcra_serie(iv, desde="2020-01-01")
            dfs_ag[nombre] = s.set_index("fecha")["valor"].resample("MS").mean() / 1e6

        df_ag = pd.DataFrame(dfs_ag).dropna()
        df_ag_ia = df_ag.pct_change(12) * 100
        df_ag["Multiplicador (M2 / Base Monetaria)"] = df_ag["M2 (Pesos)"] / df_ag["Base Monetaria"]

        ag_f = df_ag[(df_ag.index >= f_ini) & (df_ag.index <= f_fin_limite)]
        ag_ia_f = df_ag_ia[(df_ag_ia.index >= f_ini) & (df_ag_ia.index <= f_fin_limite)].dropna()

        ult = ag_f.iloc[-1] if not ag_f.empty else df_ag.iloc[-1]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Base Monetaria", f"${fmt_ar(ult['Base Monetaria'], 2)} bill.")
        c2.metric("M1 en Pesos", f"${fmt_ar(ult['M1 (Pesos)'], 2)} bill.")
        c3.metric("M2 en Pesos", f"${fmt_ar(ult['M2 (Pesos)'], 2)} bill.")
        c4.metric("Multiplicador Bancario", f"{fmt_ar(ult['Multiplicador (M2 / Base Monetaria)'], 2)}x")

        cols_sel = st.multiselect(
            "Series a mostrar:",
            ["Base Monetaria", "M1 (Pesos)", "M2 (Pesos)"],
            default=["Base Monetaria", "M1 (Pesos)", "M2 (Pesos)"]
        )

        if cols_sel and not ag_f.empty:
            if vista_ag == "Nominal (Billones de Pesos)":
                fig_ag = px.line(
                    ag_f[cols_sel].reset_index(), x="fecha", y=cols_sel,
                    title="Agregados Monetarios en Pesos — Promedio Mensual (Billones de ARS)",
                    labels={"value": "Billones de ARS", "fecha": "Mes", "variable": "Agregado"},
                    color_discrete_sequence=[AZUL, OCRE, TERRACOTA]
                )
            elif vista_ag == "Variación Interanual (%)":
                fig_ag = px.line(
                    ag_ia_f[cols_sel].reset_index(), x="fecha", y=cols_sel,
                    title="Agregados Monetarios — Crecimiento Interanual (%)",
                    labels={"value": "Variación interanual (%)", "fecha": "Mes", "variable": "Agregado"},
                    color_discrete_sequence=[AZUL, OCRE, TERRACOTA]
                )
            else:
                ipc_idx = df_ipc_ng.set_index("fecha")["indice"] if not df_ipc_ng.empty else pd.Series(dtype=float)
                ag_real = ag_f[cols_sel].div(ipc_idx, axis=0).dropna()
                if not ag_real.empty:
                    ag_real = (ag_real / ag_real.iloc[0]) * 100
                    fig_ag = px.line(
                        ag_real.reset_index(), x="fecha", y=cols_sel,
                        title="Agregados Monetarios en Términos Reales (Base 100 al inicio del rango, ajustado por IPC)",
                        labels={"value": "Índice Real (Base 100)", "fecha": "Mes", "variable": "Agregado"},
                        color_discrete_sequence=[AZUL, OCRE, TERRACOTA]
                    )
                else:
                    fig_ag = None
            if fig_ag is not None:
                fig_ag.update_layout(hovermode="x unified")
                st.plotly_chart(fig_ag, use_container_width=True)

        # --- Bloque 2: Crédito al Sector Privado y Riesgo Crediticio ---
        st.markdown("---")
        st.subheader("2. Crédito al Sector Privado e Indicadores de Riesgo Crediticio")

        id_cred_ars, _ = buscar_id_bcra(
            cat_bcra, ["prestamos", "sector privado", "pesos|moneda local"],
            excluir=["tasa", "variacion", "factor", "tarjeta", "hipotec", "prendar", "personal", "adelanto"],
            moneda="ML", solo_diaria=True
        )
        if not id_cred_ars:
            id_cred_ars, _ = buscar_id_bcra(cat_bcra, ["prestamos", "sector privado"], excluir=["tasa", "dolares", "extranjera", "variacion"], moneda="ML", solo_diaria=True)

        id_cred_usd, _ = buscar_id_bcra(
            cat_bcra, ["prestamos", "sector privado"],
            excluir=["tasa", "variacion", "factor", "tarjeta", "hipotec", "prendar", "personal", "adelanto"],
            moneda="ME", solo_diaria=True
        )

        col_cr1, col_cr2 = st.columns(2)

        if id_cred_ars:
            s_cr_ars = cargar_bcra_serie(id_cred_ars, desde="2020-01-01")
            cr_m = s_cr_ars.set_index("fecha")["valor"].resample("MS").mean() / 1e6
            df_cr = pd.DataFrame({"Pesos_Bill": cr_m}).dropna()
            if not df_ipc_ng.empty:
                df_cr = df_cr.join(df_ipc_ng.set_index("fecha")[["indice"]], how="left")
                df_cr["indice"] = df_cr["indice"].ffill()
                df_cr["Real_Base100"] = (df_cr["Pesos_Bill"] / df_cr["indice"])
            cr_f = df_cr[(df_cr.index >= f_ini) & (df_cr.index <= f_fin_limite)].copy()

            if not cr_f.empty:
                with col_cr1:
                    if "Real_Base100" in cr_f.columns and cr_f["Real_Base100"].notna().any():
                        cr_f["Real_Base100"] = (cr_f["Real_Base100"] / cr_f["Real_Base100"].dropna().iloc[0]) * 100
                        var_real_cr = cr_f["Real_Base100"].dropna().iloc[-1] - 100
                        st.metric("Préstamos en Pesos al Sector Privado", f"${fmt_ar(cr_f['Pesos_Bill'].iloc[-1], 2)} bill.", delta=f"{fmt_ar(var_real_cr, 1)}% real en el período")
                        fig_cr1 = px.area(
                            cr_f.reset_index(), x="fecha", y="Real_Base100",
                            title="Crédito en Pesos al Sector Privado en Términos Reales (Base 100)",
                            labels={"fecha": "Mes", "Real_Base100": "Índice Real (Base 100)"},
                            color_discrete_sequence=[VERDE]
                        )
                    else:
                        st.metric("Préstamos en Pesos al Sector Privado", f"${fmt_ar(cr_f['Pesos_Bill'].iloc[-1], 2)} bill.")
                        fig_cr1 = px.area(
                            cr_f.reset_index(), x="fecha", y="Pesos_Bill",
                            title="Préstamos en Pesos al Sector Privado (Billones ARS)",
                            labels={"fecha": "Mes", "Pesos_Bill": "Billones ARS"},
                            color_discrete_sequence=[VERDE]
                        )
                    fig_cr1.update_layout(hovermode="x unified")
                    st.plotly_chart(fig_cr1, use_container_width=True)

        # Columna derecha: Préstamos en Dólares o Irregularidad/Mora + Spread de Riesgo
        with col_cr2:
            if id_cred_usd:
                s_cr_usd = cargar_bcra_serie(id_cred_usd, desde="2020-01-01")
                cr_u_m = s_cr_usd.set_index("fecha")["valor"].resample("MS").mean()
                cr_u_f = cr_u_m[(cr_u_m.index >= f_ini) & (cr_u_m.index <= f_fin_limite)]
                if not cr_u_f.empty:
                    st.metric("Préstamos en Dólares al Sector Privado", f"USD {fmt_ar(cr_u_f.iloc[-1], 0)} mill.")
                    fig_cr2 = px.area(
                        cr_u_f.reset_index(), x="fecha", y="valor",
                        title="Crédito en Dólares al Sector Privado (Millones de USD)",
                        labels={"fecha": "Mes", "valor": "Millones de USD"},
                        color_discrete_sequence=[MARINO]
                    )
                    fig_cr2.update_layout(hovermode="x unified")
                    st.plotly_chart(fig_cr2, use_container_width=True)

        # Termómetro de mora / riesgo de crédito: Irregularidad si existe, o Spread Personales vs Adelantos
        id_mora, _ = buscar_id_bcra(cat_bcra, ["irregularidad|cartera irregular|morosidad"])
        if id_mora:
            s_mora = cargar_bcra_serie(id_mora, desde="2020-01-01")
            mora_f = s_mora[(s_mora["fecha"] >= f_ini) & (s_mora["fecha"] <= f_fin_limite)]
            if not mora_f.empty:
                fig_mora = px.line(
                    mora_f, x="fecha", y="valor",
                    title="Irregularidad (Mora) del Crédito al Sector Privado (%)",
                    labels={"fecha": "Fecha", "valor": "% de cartera irregular"},
                    color_discrete_sequence=[TERRACOTA]
                )
                st.plotly_chart(fig_mora, use_container_width=True)
        else:
            id_pers, _ = buscar_id_bcra(cat_bcra, ["prestamos personales", "tasa|tna"], excluir=["tea", "dolares"], solo_diaria=True)
            id_adel, _ = buscar_id_bcra(cat_bcra, ["adelantos en cuenta corriente", "tasa|tna"], excluir=["tea", "dolares"], solo_diaria=True)
            if id_pers and id_adel:
                s_p = cargar_bcra_serie(id_pers, desde="2020-01-01").set_index("fecha")["valor"].resample("MS").mean()
                s_a = cargar_bcra_serie(id_adel, desde="2020-01-01").set_index("fecha")["valor"].resample("MS").mean()
                df_sp = pd.DataFrame({"Préstamos Personales (TNA %)": s_p, "Adelantos a Empresas (TNA %)": s_a}).dropna()
                df_sp["Brecha de Riesgo (p.p.)"] = df_sp["Préstamos Personales (TNA %)"] - df_sp["Adelantos a Empresas (TNA %)"]
                sp_f = df_sp[(df_sp.index >= f_ini) & (df_sp.index <= f_fin_limite)].reset_index()
                if not sp_f.empty:
                    fig_sp = go.Figure()
                    fig_sp.add_trace(go.Bar(x=sp_f["fecha"], y=sp_f["Brecha de Riesgo (p.p.)"], name="Brecha de riesgo familiar vs. empresas (p.p.)", marker_color=TERRACOTA, opacity=0.5))
                    fig_sp.add_trace(go.Scatter(x=sp_f["fecha"], y=sp_f["Préstamos Personales (TNA %)"], name="Tasa Préstamos Personales (%)", line=dict(color=BORDO, width=2.2)))
                    fig_sp.add_trace(go.Scatter(x=sp_f["fecha"], y=sp_f["Adelantos a Empresas (TNA %)"], name="Tasa Adelantos a Empresas (%)", line=dict(color=AZUL, width=2.2)))
                    fig_sp.update_layout(
                        title="Termómetro de Riesgo Crediticio: Tasas de Préstamos Personales vs. Adelantos Comerciales",
                        xaxis_title="Mes", yaxis_title="Porcentaje (%) / Puntos porcentuales", hovermode="x unified"
                    )
                    st.plotly_chart(fig_sp, use_container_width=True)
                    st.caption("Cuando la brecha entre préstamos personales y adelantos a empresas se ensancha, refleja mayor percepción bancaria de riesgo de mora en el consumo de familias.")
    except Exception:
        st.error("No se pudieron cargar los datos de agregados monetarios y crédito en este momento.")

# ==================== PESTAÑA 3: BALANCE BCRA Y RESERVAS ====================
with tab3:
    try:
        st.subheader("1. Reservas Internacionales — Brutas vs. Netas de Pasivos Monetarios en Moneda Extranjera")
        df_res = cargar_bcra_serie(1, desde="2020-01-01")  # Reservas Internacionales Brutas (Mill. USD)

        # Series oficiales del balance diario del BCRA para deducir pasivos monetarios en ME (encajes bancarios en USD)
        id_pas_me, _ = buscar_id_bcra(cat_bcra, ["pasivos monetarios"], categoria="activos y pasivos", solo_diaria=True)
        df_bm_d = cargar_bcra_serie(15, desde="2020-01-01")

        df_rn = df_res.rename(columns={"valor": "brutas"}).sort_values("fecha").copy()

        # En el balance diario del BCRA: Pasivos Monetarios Totales - Base Monetaria = Depósitos y otros pasivos monetarios en ME (en pesos)
        if id_pas_me and not df_bm_d.empty and not df_tc_global.empty:
            df_pm = cargar_bcra_serie(id_pas_me, desde="2020-01-01").rename(columns={"valor": "pas_mon"})
            df_calc = pd.merge_asof(df_rn, df_pm.sort_values("fecha"), on="fecha")
            df_calc = pd.merge_asof(df_calc, df_bm_d.rename(columns={"valor": "bm"}).sort_values("fecha"), on="fecha")
            df_calc = pd.merge_asof(df_calc, df_tc_global.rename(columns={"valor": "tc"}).sort_values("fecha"), on="fecha")
            df_calc["encajes_me_usd"] = ((df_calc["pas_mon"] - df_calc["bm"]).clip(lower=0)) / df_calc["tc"]
            df_calc["netas_sin_encajes"] = df_calc["brutas"] - df_calc["encajes_me_usd"]
        else:
            df_calc = df_rn.copy()
            df_calc["encajes_me_usd"] = np.nan
            df_calc["netas_sin_encajes"] = np.nan

        rn_f = df_calc[(df_calc["fecha"] >= f_ini) & (df_calc["fecha"] <= f_fin_limite)]

        if not rn_f.empty:
            ult_rn = rn_f.iloc[-1]
            k1, k2, k3 = st.columns(3)
            k1.metric("Reservas Internacionales Brutas", f"USD {fmt_ar(ult_rn['brutas'], 0)} mill.")
            if pd.notna(ult_rn["netas_sin_encajes"]):
                k2.metric("Reservas Netas de Encajes en USD", f"USD {fmt_ar(ult_rn['netas_sin_encajes'], 0)} mill.")
                k3.metric("Encajes Bancarios en USD en BCRA", f"USD {fmt_ar(ult_rn['encajes_me_usd'], 0)} mill.")
            else:
                k2.metric("Última fecha informada", ult_rn["fecha"].strftime("%d/%m/%Y"))

            fig_res = go.Figure()
            fig_res.add_trace(go.Scatter(
                x=rn_f["fecha"], y=rn_f["brutas"],
                name="Reservas Brutas", line=dict(color=AZUL, width=2.5),
                fill="tozeroy", fillcolor="rgba(43,91,108,0.12)"
            ))
            if rn_f["netas_sin_encajes"].notna().any():
                fig_res.add_trace(go.Scatter(
                    x=rn_f["fecha"], y=rn_f["netas_sin_encajes"],
                    name="Reservas Netas de Encajes Bancarios en USD",
                    line=dict(color=TERRACOTA, width=2.5)
                ))
            fig_res.add_hline(y=0, line_dash="dot", line_color=GRIS)
            fig_res.update_layout(
                title="Evolución de las Reservas Internacionales del BCRA (Millones de USD)",
                xaxis_title="Fecha", yaxis_title="Millones de USD", hovermode="x unified"
            )
            st.plotly_chart(fig_res, use_container_width=True)

            with st.expander("¿Cuál es la diferencia entre Reservas Brutas y Reservas Netas?"):
                st.markdown(
                    "- **Reservas Brutas:** Es todo el stock de dólares, oro, divisas y otros activos externos que figuran en las arcas del BCRA.\n"
                    "- **Encajes Bancarios en USD:** Son los dólares que los ahorristas tienen depositados en los bancos comerciales y que los bancos depositan en el BCRA como respaldo. **No pertenecen al Banco Central.**\n"
                    "- **Reservas Netas (criterio amplio / FMI):** Al descontar esos encajes bancarios (y además obligaciones externas de corto plazo como el swap con China o depósitos del Tesoro, según el balance semanal auditado) se obtiene el poder de fuego propio del BCRA."
                )

        # --- BLOQUE 2: HOJA DE BALANCE DEL BCRA (ACTIVO | PASIVO | PATRIMONIO NETO) ---
        st.markdown("---")
        st.subheader("2. Hoja de Balance del BCRA — Activo, Pasivo y Patrimonio Neto")

        moneda_bal = st.radio(
            "Expresión de la hoja de balance:",
            ["En Pesos (Billones de ARS)", "En Dólares (Millones de USD al TC Mayorista)"],
            horizontal=True
        )

        df_bal = cargar_balance_bcra_oficial()
        if not df_bal.empty:
            col_fb = df_bal.columns[0]
            bal_f = df_bal[(df_bal[col_fb] >= f_ini) & (df_bal[col_fb] <= f_fin_limite)]
            fila_bal = bal_f.iloc[-1] if not bal_f.empty else df_bal.iloc[-1]
            fecha_bal = fila_bal[col_fb]

            # Detección de columnas oficiales del Estado Resumido de Activos y Pasivos (en miles o millones según origen)
            cols_norm = {c: norm(c) for c in df_bal.columns[1:]}

            def _buscar_col(palabras, excluir=None):
                for c, cn in cols_norm.items():
                    if all(p in cn for p in palabras):
                        if not excluir or not any(e in cn for e in excluir):
                            return c
                return None

            c_tot_act = _buscar_col(["total", "activo"]) or _buscar_col(["activo_total"])
            c_tot_pas = _buscar_col(["total", "pasivo"]) or _buscar_col(["pasivo_total"])
            c_pn = _buscar_col(["patrimonio", "neto"])
            c_res_b = _buscar_col(["reservas", "internacionales"])
            c_tit_b = _buscar_col(["titulos", "publicos"])
            c_ade_b = _buscar_col(["adelantos", "transitorios"])
            c_bm_b = _buscar_col(["base", "monetaria"])
            c_dep_g = _buscar_col(["depositos", "gobierno"])

            # Normalizar escala automática a Billones de ARS (si total activo > 1e9 está en miles de ARS; si > 1e6 en millones)
            val_ref = float(fila_bal[c_tot_act]) if (c_tot_act and pd.notna(fila_bal[c_tot_act])) else 0.0
            if val_ref > 1e9:
                divisor_bill = 1e9   # miles de ARS -> billones de ARS
            elif val_ref > 1e5:
                divisor_bill = 1e6   # millones de ARS -> billones de ARS
            else:
                divisor_bill = 1.0

            # Buscar TC correspondiente a la fecha del balance para conversión justa
            if not df_tc_global.empty:
                tc_bal_df = df_tc_global[df_tc_global["fecha"] <= fecha_bal]
                tc_bal = float(tc_bal_df.iloc[-1]["valor"]) if not tc_bal_df.empty else ult_tc_global
            else:
                tc_bal = ult_tc_global

            def _val_bal(col_name):
                if not col_name or pd.isna(fila_bal[col_name]):
                    return 0.0
                v_bill_ars = float(fila_bal[col_name]) / divisor_bill
                if "Dólares" in moneda_bal:
                    return (v_bill_ars * 1e6) / tc_bal  # a Millones de USD
                return v_bill_ars

            tot_act = _val_bal(c_tot_act)
            tot_pas = _val_bal(c_tot_pas)
            pat_neto = _val_bal(c_pn) if c_pn else (tot_act - tot_pas)

            res_v = _val_bal(c_res_b)
            tit_v = _val_bal(c_tit_b)
            ade_v = _val_bal(c_ade_b)
            otros_act_v = max(tot_act - (res_v + tit_v + ade_v), 0.0)

            bm_v = _val_bal(c_bm_b)
            dep_g_v = _val_bal(c_dep_g)
            otros_pas_v = max(tot_pas - (bm_v + dep_g_v), 0.0)

            sufijo = "mill. USD" if "Dólares" in moneda_bal else "bill. ARS"
            prefijo = "USD " if "Dólares" in moneda_bal else "$"
            dec_b = 0 if "Dólares" in moneda_bal else 1

            b1, b2, b3, b4 = st.columns(4)
            b1.metric("Total Activo", f"{prefijo}{fmt_ar(tot_act, dec_b)} {sufijo}")
            b2.metric("Total Pasivo", f"{prefijo}{fmt_ar(tot_pas, dec_b)} {sufijo}")
            b3.metric("Patrimonio Neto", f"{prefijo}{fmt_ar(pat_neto, dec_b)} {sufijo}")
            b4.metric("Cierre contable", fmt_mes_es(fecha_bal))

            # Gráfico de 3 barras independientes: ACTIVO | PASIVO | PATRIMONIO NETO
            fig_bal = go.Figure()

            # Barra 1: ACTIVO
            for nom, val, col in [
                ("Reservas Internacionales", res_v, AZUL),
                ("Títulos Públicos", tit_v, MARINO),
                ("Adelantos Transitorios", ade_v, OCRE),
                ("Otros Activos", otros_act_v, GRIS),
            ]:
                if val > 0:
                    fig_bal.add_trace(go.Bar(
                        x=["ACTIVO"], y=[val], name=nom, marker_color=col,
                        text=f"{prefijo}{fmt_ar(val, dec_b)}" if val > tot_act * 0.06 else "",
                        textposition="inside"
                    ))

            # Barra 2: PASIVO
            for nom, val, col in [
                ("Base Monetaria", bm_v, TERRACOTA),
                ("Depósitos del Gobierno", dep_g_v, VERDE),
                ("Otros Pasivos (Encajes ME, Swap, Obligaciones)", otros_pas_v, BORDO),
            ]:
                if val > 0:
                    fig_bal.add_trace(go.Bar(
                        x=["PASIVO"], y=[val], name=nom, marker_color=col,
                        text=f"{prefijo}{fmt_ar(val, dec_b)}" if val > tot_pas * 0.06 else "",
                        textposition="inside"
                    ))

            # Barra 3: PATRIMONIO NETO (barra propia)
            fig_bal.add_trace(go.Bar(
                x=["PATRIMONIO NETO"], y=[pat_neto], name="Patrimonio Neto (Activo − Pasivo)",
                marker_color="#0F766E" if pat_neto >= 0 else "#991B1B",
                text=f"{prefijo}{fmt_ar(pat_neto, dec_b)}", textposition="outside"
            ))

            fig_bal.update_layout(
                barmode="stack",
                title=f"Hoja de Balance del BCRA al {fmt_mes_es(fecha_bal)} ({moneda_bal})",
                yaxis_title=moneda_bal,
                legend=dict(orientation="h", yanchor="top", y=-0.18),
                height=500
            )
            st.plotly_chart(fig_bal, use_container_width=True)

            with st.expander("¿Qué significa cada cuenta del Balance del BCRA?"):
                st.markdown(
                    "**ACTIVO (lo que el BCRA tiene o le deben):**\n"
                    "- **Reservas Internacionales:** Dólares, oro, divisas y colocaciones externas.\n"
                    "- **Títulos Públicos:** Bonos y letras del Estado Nacional en cartera del BCRA (incluyendo Letras Intransferibles).\n"
                    "- **Adelantos Transitorios:** Préstamos directos otorgados históricamente al Tesoro Nacional.\n"
                    "- **Otros Activos:** Aportes a organismos internacionales, créditos al sistema financiero y otros bienes.\n\n"
                    "**PASIVO (lo que el BCRA debe):**\n"
                    "- **Base Monetaria:** Todos los billetes y monedas en circulación más los pesos que los bancos tienen depositados en el BCRA.\n"
                    "- **Depósitos del Gobierno:** Pesos y dólares guardados por el Tesoro Nacional en sus cuentas dentro del BCRA.\n"
                    "- **Otros Pasivos:** Encajes bancarios en dólares, acuerdos de intercambio de monedas (como el swap con China), BOPREAL y obligaciones con organismos.\n\n"
                    "**PATRIMONIO NETO (Activo − Pasivo):**\n"
                    "- Representa el capital propio del Banco Central más las reservas contables y resultados acumulados de ejercicios anteriores. "
                    "A diferencia de una empresa privada, un banco central puede operar con patrimonio neto bajo o negativo porque emite su propia moneda, pero cuanto más sólido y líquido es su activo frente a su pasivo, mayor es su credibilidad para sostener el valor del peso."
                )
        else:
            st.info("El archivo oficial del Estado Resumido del BCRA no respondió en este momento.")
    except Exception:
        st.error("No se pudieron cargar los datos del Balance y Reservas del BCRA.")

# ==================== PESTAÑA 4: TASAS DE INTERÉS ====================
with tab4:
    try:
        id_tpm, _ = buscar_id_bcra(cat_bcra, ["politica monetaria", "tna"], solo_diaria=True)
        if not id_tpm:
            id_tpm, _ = buscar_id_bcra(cat_bcra, ["politica monetaria"], excluir=["tea"], solo_diaria=True)
        id_tamar, _ = buscar_id_bcra(cat_bcra, ["tamar", "privados", "tna"], solo_diaria=True)
        if not id_tamar:
            id_tamar, _ = buscar_id_bcra(cat_bcra, ["tamar", "privados"], excluir=["tea"], solo_diaria=True)
        id_badlar, _ = buscar_id_bcra(cat_bcra, ["badlar", "privados", "tna"], solo_diaria=True)
        if not id_badlar:
            id_badlar, _ = buscar_id_bcra(cat_bcra, ["badlar", "privados"], excluir=["tea", "dolares"], solo_diaria=True)

        tasas_cfg = {
            "Política Monetaria": id_tpm,
            "TAMAR Bancos Privados": id_tamar,
            "BADLAR Bancos Privados": id_badlar,
        }
        dfs_tasas = {}
        for nom, iv in tasas_cfg.items():
            if iv:
                s = cargar_bcra_serie(iv, desde="2020-01-01")
                if not s.empty:
                    dfs_tasas[nom] = s.set_index("fecha")["valor"]

        if dfs_tasas:
            df_tasas = pd.DataFrame(dfs_tasas).sort_index()
            tasas_f = df_tasas[(df_tasas.index >= f_ini) & (df_tasas.index <= f_fin_limite)]

            ref_col = next((c for c in ["TAMAR Bancos Privados", "BADLAR Bancos Privados", "Política Monetaria"] if c in df_tasas.columns), df_tasas.columns[0])
            ult_ref_tna = float(tasas_f[ref_col].dropna().iloc[-1]) if not tasas_f[ref_col].dropna().empty else float(df_tasas[ref_col].dropna().iloc[-1])
            tem_ult = (ult_ref_tna / 100.0) * (30.0 / 365.0) * 100.0

            cols_kpi = st.columns(4)
            idx_k = 0
            for nom in dfs_tasas.keys():
                ser_v = tasas_f[nom].dropna() if nom in tasas_f.columns else pd.Series(dtype=float)
                if not ser_v.empty:
                    cols_kpi[idx_k].metric(f"{nom} (TNA)", f"{fmt_ar(ser_v.iloc[-1], 1)}%")
                    idx_k += 1

            if not df_ipc_ng.empty:
                ipc_r = df_ipc_ng[(df_ipc_ng["fecha"] >= f_ini) & (df_ipc_ng["fecha"] <= f_fin_limite)]["var_mensual"].dropna()
                if not ipc_r.empty:
                    tasa_real_ult = (((1 + tem_ult / 100.0) / (1 + float(ipc_r.iloc[-1]) / 100.0)) - 1) * 100.0
                    cols_kpi[min(idx_k, 3)].metric("Tasa Real Mensual (vs. IPC)", f"{fmt_ar(tasa_real_ult, 2)}%", delta=f"TEM {fmt_ar(tem_ult, 2)}%")

            fig_t = px.line(
                tasas_f.reset_index(), x="fecha", y=list(dfs_tasas.keys()),
                title="Tasas de Interés de Referencia en Pesos — Tasa Nominal Anual (%)",
                labels={"fecha": "Fecha", "value": "TNA (%)", "variable": "Tasa"},
                color_discrete_sequence=[AZUL, TERRACOTA, OCRE]
            )
            fig_t.update_layout(hovermode="x unified")
            st.plotly_chart(fig_t, use_container_width=True)

            if not df_ipc_ng.empty:
                t_mens = df_tasas[ref_col].resample("MS").mean().dropna()
                df_real = pd.DataFrame({"tna_m": t_mens})
                df_real["tem"] = (df_real["tna_m"] / 100.0) * (30.0 / 365.0) * 100.0
                df_real = df_real.join(df_ipc_ng.set_index("fecha")[["var_mensual"]], how="inner").dropna()
                df_real["tasa_real"] = (((1 + df_real["tem"] / 100.0) / (1 + df_real["var_mensual"] / 100.0)) - 1) * 100.0
                df_real_f = df_real[(df_real.index >= f_ini) & (df_real.index <= f_fin_limite)].reset_index()

                if not df_real_f.empty:
                    fig_tr = go.Figure()
                    fig_tr.add_trace(go.Bar(
                        x=df_real_f["fecha"], y=df_real_f["tasa_real"],
                        name="Tasa Real Mensual (%)",
                        marker_color=[VERDE if v >= 0 else TERRACOTA for v in df_real_f["tasa_real"]],
                        opacity=0.65
                    ))
                    fig_tr.add_trace(go.Scatter(x=df_real_f["fecha"], y=df_real_f["tem"], name=f"Tasa Mensual ({ref_col})", line=dict(color=AZUL, width=2.5)))
                    fig_tr.add_trace(go.Scatter(x=df_real_f["fecha"], y=df_real_f["var_mensual"], name="Inflación mensual (%)", line=dict(color=OCRE, width=2.5, dash="dot")))
                    fig_tr.add_hline(y=0, line_color=GRIS, line_width=1)
                    fig_tr.update_layout(
                        title=f"Rendimiento Real Mensual: Tasa ({ref_col}) frente a la Inflación (%)",
                        xaxis_title="Mes", yaxis_title="% mensual", hovermode="x unified"
                    )
                    st.plotly_chart(fig_tr, use_container_width=True)
    except Exception:
        st.error("No se pudieron cargar las series de tasas de interés.")

# ==================== PESTAÑA 5: TIPO DE CAMBIO Y APRECIACIÓN REAL ====================
with tab5:
    try:
        st.subheader("1. Tipo de Cambio Mayorista y Bandas Cambiarias")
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
            # Regla oficial del régimen de bandas cambiarias vigente desde el 14/04/2025 ($1.000 - $1.400, +/-1% mensual)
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

        # --- Bloque 2: Variación del Tipo de Cambio vs. Inflación (Apreciación / Depreciación Real) ---
        st.markdown("---")
        st.subheader("2. Tipo de Cambio vs. Inflación — ¿Se apreció o se depreció el peso?")

        if not df_tc_global.empty and not df_ipc_ng.empty:
            tc_m = df_tc_global.set_index("fecha")["valor"].resample("MS").mean()
            df_comp_tc = pd.DataFrame({"tc": tc_m})
            df_comp_tc["var_tc_m"] = df_comp_tc["tc"].pct_change() * 100
            df_comp_tc = df_comp_tc.join(df_ipc_ng.set_index("fecha")[["indice", "var_mensual"]], how="inner").dropna()
            df_comp_tc["var_real_m"] = (((1 + df_comp_tc["var_tc_m"] / 100.0) / (1 + df_comp_tc["var_mensual"] / 100.0)) - 1) * 100.0

            comp_f = df_comp_tc[(df_comp_tc.index >= f_ini) & (df_comp_tc.index <= f_fin_limite)].copy()

            if len(comp_f) >= 2:
                # Variación acumulada en el período elegido
                var_tc_acum = (comp_f["tc"].iloc[-1] / comp_f["tc"].iloc[0] - 1) * 100.0
                var_ipc_acum = (comp_f["indice"].iloc[-1] / comp_f["indice"].iloc[0] - 1) * 100.0
                var_tcr_acum = (((1 + var_tc_acum / 100.0) / (1 + var_ipc_acum / 100.0)) - 1) * 100.0

                estado_moneda = "Apreciación real del peso" if var_tcr_acum < 0 else "Depreciación real del peso"
                comp_f["tcr_base100"] = ((comp_f["tc"] / comp_f["indice"]) / (comp_f["tc"].iloc[0] / comp_f["indice"].iloc[0])) * 100.0

                r1, r2, r3 = st.columns(3)
                r1.metric(f"Variación del Dólar ({fmt_mes_es(comp_f.index[0])} – {fmt_mes_es(comp_f.index[-1])})", f"{fmt_ar(var_tc_acum, 1)}%")
                r2.metric("Inflación acumulada (mismo período)", f"{fmt_ar(var_ipc_acum, 1)}%")
                r3.metric(estado_moneda, f"{fmt_ar(abs(var_tcr_acum), 1)}%", delta=f"Tipo de cambio real {fmt_ar(var_tcr_acum, 1)}%")

                col_tc1, col_tc2 = st.columns(2)
                with col_tc1:
                    fig_vs = go.Figure()
                    fig_vs.add_trace(go.Bar(x=comp_f.index, y=comp_f["var_tc_m"], name="Variación mensual Dólar (%)", marker_color=AZUL))
                    fig_vs.add_trace(go.Bar(x=comp_f.index, y=comp_f["var_mensual"], name="Inflación mensual IPC (%)", marker_color=TERRACOTA))
                    fig_vs.update_layout(
                        barmode="group",
                        title="Carrera mensual: Variación del Dólar vs. Inflación (%)",
                        xaxis_title="Mes", yaxis_title="% mensual", hovermode="x unified"
                    )
                    st.plotly_chart(fig_vs, use_container_width=True)

                with col_tc2:
                    fig_tcr = px.line(
                        comp_f.reset_index(), x="fecha", y="tcr_base100",
                        title="Tipo de Cambio Real Bilateral Local (Base 100 al inicio del rango)",
                        labels={"fecha": "Mes", "tcr_base100": "Índice Real (Base 100)"},
                        color_discrete_sequence=[MARINO]
                    )
                    fig_tcr.add_hline(y=100, line_dash="dot", line_color=GRIS)
                    fig_tcr.update_layout(hovermode="x unified")
                    st.plotly_chart(fig_tcr, use_container_width=True)

                st.caption(
                    "Lectura rápida: cuando el índice real cae debajo de 100 (la inflación supera la suba del dólar), el peso se **aprecia en términos reales** (los precios locales suben en dólares). "
                    "Cuando sube por encima de 100, el peso se **deprecia en términos reales**."
                )
    except Exception:
        st.error("No se pudieron cargar los datos de tipo de cambio.")

# ==================== PESTAÑA 6: SITUACIÓN FISCAL Y DEUDA ====================
with tab6:
    st.subheader("1. Resultado Fiscal Trimestral — Base Caja (% del PBI)")
    try:
        base_pbi = st.radio(
            "Referencia de comparación con el PBI:",
            ["Aporte al PBI anual", "Proporción del PBI del trimestre"],
            horizontal=True
        )
        ids_fis = "452.2_RESULTADO_RIO_0_T_18_21,452.2_RESULTADO_ERO_0_T_20_32,4.4_OGP_2004_T_17"
        try:
            df_fis = cargar_datos_gob(ids_fis, start_date="2020-01-01")
        except Exception:
            df_fis = cargar_datos_gob("452.2_RESULTADO_RIO_0_T_18_21,452.2_RESULTADO_ERO_0_T_20_32,8.2_PIBPM_2004_T_38", start_date="2020-01-01")

        df_fis.columns = ["fecha", "primario", "financiero", "pbi_anual"]
        df_fis = df_fis.dropna()

        denom = df_fis["pbi_anual"] if "anual" in base_pbi else (df_fis["pbi_anual"] / 4.0)
        df_fis["primario_pbi"] = (df_fis["primario"] / denom) * 100.0
        df_fis["financiero_pbi"] = (df_fis["financiero"] / denom) * 100.0
        df_fis["intereses_caja_pbi"] = df_fis["primario_pbi"] - df_fis["financiero_pbi"]
        df_fis["trimestre"] = df_fis["fecha"].dt.to_period("Q").astype(str)

        fis_f = df_fis[(df_fis["fecha"] >= f_ini) & (df_fis["fecha"] <= f_fin_limite)]

        if not fis_f.empty:
            ult_f = fis_f.iloc[-1]
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Último trimestre", ult_f["trimestre"])
            c2.metric("Resultado Primario", f"{fmt_ar(ult_f['primario_pbi'], 2)}% PBI")
            c3.metric("Resultado Financiero", f"{fmt_ar(ult_f['financiero_pbi'], 2)}% PBI")
            c4.metric("Intereses pagados (caja)", f"{fmt_ar(ult_f['intereses_caja_pbi'], 2)}% PBI")

            fig_fis = go.Figure()
            fig_fis.add_trace(go.Bar(x=fis_f["trimestre"], y=fis_f["primario_pbi"], name="Resultado Primario (% PBI)", marker_color=AZUL))
            fig_fis.add_trace(go.Bar(x=fis_f["trimestre"], y=fis_f["financiero_pbi"], name="Resultado Financiero (% PBI)", marker_color=TERRACOTA))
            fig_fis.add_trace(go.Scatter(x=fis_f["trimestre"], y=fis_f["intereses_caja_pbi"], name="Intereses Caja (% PBI)", line=dict(color=OCRE, width=2.5)))
            fig_fis.add_hline(y=0, line_color=GRIS, line_width=1)
            fig_fis.update_layout(
                title="Sector Público Nacional No Financiero — Resultado Primario y Financiero (% del PBI)",
                barmode="group", xaxis_title="Trimestre", yaxis_title="% del PBI", hovermode="x unified"
            )
            st.plotly_chart(fig_fis, use_container_width=True)
    except Exception:
        st.error("No se pudieron cargar las cuentas fiscales trimestrales.")

    # --- BLOQUE 2: DEUDA PÚBLICA Y VENCIMIENTOS POR MONEDA (AUTOMÁTICO DESDE MECON) ---
    st.markdown("---")
    st.subheader("2. Deuda Pública y Perfil de Vencimientos por Moneda (Pesos vs. Dólares)")

    datos_deuda = cargar_deuda_mecon_oficial()
    df_venc = datos_deuda["vencimientos"]
    df_stock = datos_deuda["stock_moneda"]

    if not df_venc.empty:
        tot_p = df_venc["Pesos_USD_M"].sum()
        tot_u = df_venc["Dolares_USD_M"].sum()
        tot_g = tot_p + tot_u
        d1, d2, d3 = st.columns(3)
        d1.metric("Vencimientos Totales (USD eq.)", f"USD {fmt_ar(tot_g, 0)} mill.")
        d2.metric("Tramo en Pesos (USD eq.)", f"USD {fmt_ar(tot_p, 0)} mill.", delta=f"{fmt_ar(tot_p / tot_g * 100, 1)}% del total" if tot_g else None)
        d3.metric("Tramo en Moneda Extranjera", f"USD {fmt_ar(tot_u, 0)} mill.", delta=f"{fmt_ar(tot_u / tot_g * 100, 1)}% del total" if tot_g else None)

        col_d1, col_d2 = st.columns([1.65, 1.0])
        with col_d1:
            fig_v = go.Figure()
            fig_v.add_trace(go.Bar(x=df_venc["Periodo"], y=df_venc["Pesos_USD_M"], name="En Pesos (eq. Mill. USD)", marker_color=AZUL))
            fig_v.add_trace(go.Bar(x=df_venc["Periodo"], y=df_venc["Dolares_USD_M"], name="En Moneda Extranjera (Mill. USD)", marker_color=TERRACOTA))
            fig_v.update_layout(
                barmode="stack",
                title="Perfil de Vencimientos de Deuda por Moneda (Millones de USD equivalentes)",
                xaxis_title="Período", yaxis_title="Millones de USD eq.", hovermode="x unified"
            )
            st.plotly_chart(fig_v, use_container_width=True)
        with col_d2:
            fig_pie = go.Figure(data=[go.Pie(
                labels=["En Pesos (USD eq.)", "En Moneda Extranjera"],
                values=[tot_p, tot_u], hole=0.52, marker_colors=[AZUL, TERRACOTA]
            )])
            fig_pie.update_layout(title="Composición de Vencimientos")
            st.plotly_chart(fig_pie, use_container_width=True)

    if not df_stock.empty:
        st_f = df_stock[(df_stock["fecha"] >= f_ini) & (df_stock["fecha"] <= f_fin_limite)]
        if not st_f.empty:
            ult_s = st_f.iloc[-1]
            tot_st = ult_s["Pesos_USD_M"] + ult_s["Dolares_USD_M"]
            s1, s2, s3 = st.columns(3)
            s1.metric("Deuda Bruta Total (USD eq.)", f"USD {fmt_ar(tot_st, 0)} mill.")
            s2.metric("Deuda en Pesos (USD eq.)", f"USD {fmt_ar(ult_s['Pesos_USD_M'], 0)} mill.", delta=f"{fmt_ar(ult_s['Pesos_USD_M'] / tot_st * 100, 1)}%" if tot_st else None)
            s3.metric("Deuda en Moneda Extranjera", f"USD {fmt_ar(ult_s['Dolares_USD_M'], 0)} mill.", delta=f"{fmt_ar(ult_s['Dolares_USD_M'] / tot_st * 100, 1)}%" if tot_st else None)

            fig_st = px.area(
                st_f, x="fecha", y=["Pesos_USD_M", "Dolares_USD_M"],
                title="Evolución del Stock de Deuda Pública por Moneda (Millones de USD equivalentes)",
                labels={"fecha": "Mes", "value": "Millones de USD eq.", "variable": "Moneda"},
                color_discrete_map={"Pesos_USD_M": AZUL, "Dolares_USD_M": TERRACOTA}
            )
            fig_st.update_layout(hovermode="x unified")
            st.plotly_chart(fig_st, use_container_width=True)

    if df_venc.empty and df_stock.empty:
        st.info(
            "La Secretaría de Finanzas publica el perfil mensual de vencimientos dentro de sus planillas en "
            "argentina.gob.ar/economia/finanzas/datos-mensuales. En este momento el sitio de MECON no devolvió una tabla legible automáticamente; "
            "podemos fijar el enlace exacto de la hoja de vencimientos apenas verifiques el archivo."
        )
    elif datos_deuda["url_fuente"]:
        st.caption("Fuente: Secretaría de Finanzas — Ministerio de Economía (descarga oficial automática).")
