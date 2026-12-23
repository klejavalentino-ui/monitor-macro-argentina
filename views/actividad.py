import io
import re
import requests
import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go

from utils import (
    HEADERS, HOY, AZUL, MARINO, TERRACOTA, OCRE, VERDE, GRIS, CELESTE,
    TTL_MENSUAL, TTL_TRIMESTRAL,
    norm, fmt_ar, fmt_mes_es, fmt_trim_es, a_num_smart, obtener_rango_fechas,
    estilizar_fig, _parsear_fecha_fila_indec, buscar_id_dg_vigente,
    cargar_emae_oficial, cargar_emae_sectores_oficial, cargar_ipc_general, cargar_datos_gob
)

st.header("Actividad Económica, Sectores y Mercado Laboral")
st.caption("Elaboración: Valentino Kleja  ·  Fuente oficial: INDEC (Cuentas Nacionales, EMAE, IPI, ISAC y EPH) y Banco Mundial")

f_ini, f_fin_limite = obtener_rango_fechas()

# ------------------------------------------------------------------
# 1. PARSERS UNIVERSALES PARA PLANILLAS DEL INDEC Y BANCO MUNDIAL
# ------------------------------------------------------------------
def _detectar_q(texto):
    s = norm(str(texto).replace("*", "").replace("°", "").replace("º", ""))
    if not s or "total" in s or "ano" in s:
        return None
    if re.search(r"(^1$|^i$|1er|1ro|primero|1\s*trim|trim.*\b1\b|^1t$|^t1$|\bi\b.*20\d{2})", s):
        return 1
    if re.search(r"(^2$|^ii$|2do|segundo|2\s*trim|trim.*\b2\b|^2t$|^t2$|\bii\b.*20\d{2})", s):
        return 2
    if re.search(r"(^3$|^iii$|3er|3ro|tercero|3\s*trim|trim.*\b3\b|^3t$|^t3$|\biii\b.*20\d{2})", s):
        return 3
    if re.search(r"(^4$|^iv$|4to|cuarto|4\s*trim|trim.*\b4\b|^4t$|^t4$|\biv\b.*20\d{2})", s):
        return 4
    return None

def _extraer_trimestres_horizontales(raw):
    for i in range(min(18, len(raw))):
        qs = {}
        for j in range(1, raw.shape[1]):
            q = _detectar_q(raw.iloc[i, j])
            if q:
                qs[j] = q
        if len(qs) >= 8:
            cols_ord = sorted(qs.keys())
            anios = []
            for j in cols_ord:
                yr = None
                for ry in range(max(0, i - 3), i + 1):
                    vy = raw.iloc[ry, j]
                    if pd.notna(vy):
                        my = re.search(r"\b(20\d{2}|19\d{2})\b", str(vy).replace("*", "").replace(".0", ""))
                        if my:
                            yr = int(my.group(1))
                            break
                anios.append(yr)
            curr = None
            for idx in range(len(cols_ord)):
                if anios[idx] is not None:
                    curr = anios[idx]
                elif curr is not None:
                    if idx > 0 and qs[cols_ord[idx]] < qs[cols_ord[idx - 1]]:
                        curr += 1
                    anios[idx] = curr
            col_a_dt = {
                cols_ord[idx]: pd.Timestamp(anios[idx], (qs[cols_ord[idx]] - 1) * 3 + 1, 1)
                for idx in range(len(cols_ord)) if anios[idx] is not None
            }
            if len(col_a_dt) >= 8:
                return i, col_a_dt
    return None, {}

def _leer_og_excel(url):
    try:
        r = requests.get(url, headers=HEADERS, verify=False, timeout=35)
        if r.status_code != 200:
            return pd.DataFrame(), pd.DataFrame()
        xls = pd.ExcelFile(io.BytesIO(r.content))
        df_principal, df_tend = pd.DataFrame(), pd.DataFrame()

        for hoja in xls.sheet_names:
            hn = norm(hoja)
            if hn in {"indice", "notas", "portada"} or "corriente" in hn or "implicito" in hn or "var" in hn:
                continue
            raw = pd.read_excel(xls, sheet_name=hoja, header=None)
            if raw.shape[0] < 8 or raw.shape[1] < 4:
                continue

            r_hdr, col_a_dt = _extraer_trimestres_horizontales(raw)
            if r_hdr is not None:
                rows_map = {}
                for i in range(r_hdr + 1, min(r_hdr + 45, len(raw))):
                    lbl = " ".join(norm(raw.iloc[i, k]) for k in range(min(3, raw.shape[1])) if pd.notna(raw.iloc[i, k]))
                    if ("producto interno bruto" in lbl or re.search(r"\bpib\b", lbl)) and "pbi" not in rows_map:
                        rows_map["pbi"] = i
                    elif "consumo privado" in lbl and "c_priv" not in rows_map:
                        rows_map["c_priv"] = i
                    elif "consumo publico" in lbl and "c_pub" not in rows_map:
                        rows_map["c_pub"] = i
                    elif "formacion bruta de capital fijo" in lbl and "fbkf" not in rows_map:
                        rows_map["fbkf"] = i
                    elif "exportaciones" in lbl and "expo" not in rows_map:
                        rows_map["expo"] = i
                    elif "importaciones" in lbl and "impo" not in rows_map:
                        rows_map["impo"] = i
                if "pbi" in rows_map:
                    filas = []
                    for j, dt in sorted(col_a_dt.items(), key=lambda kv: kv[1]):
                        item = {"fecha": dt}
                        for k, r_i in rows_map.items():
                            item[k] = a_num_smart(pd.Series([raw.iloc[r_i, j]])).iloc[0]
                        if pd.notna(item["pbi"]) and item["pbi"] > 10000:
                            filas.append(item)
                    if len(filas) >= 8:
                        df_h = pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
                        if "tendencia" in hn or "ciclo" in hn:
                            df_tend = df_h
                        elif df_principal.empty:
                            df_principal = df_h
                        continue

            cols_map = {}
            for j in range(raw.shape[1]):
                hdr = " ".join(norm(raw.iloc[i, j]) for i in range(min(15, len(raw))) if pd.notna(raw.iloc[i, j]))
                if ("producto interno" in hdr or re.search(r"\bpib\b", hdr)) and "pbi" not in cols_map:
                    cols_map["pbi"] = j
                elif "consumo privado" in hdr and "c_priv" not in cols_map:
                    cols_map["c_priv"] = j
                elif "consumo publico" in hdr and "c_pub" not in cols_map:
                    cols_map["c_pub"] = j
                elif "formacion bruta" in hdr and "fbkf" not in cols_map:
                    cols_map["fbkf"] = j
                elif "exportaciones" in hdr and "expo" not in cols_map:
                    cols_map["expo"] = j
                elif "importaciones" in hdr and "impo" not in cols_map:
                    cols_map["impo"] = j
            if "pbi" in cols_map:
                filas, yr_act = [], None
                for i in range(4, len(raw)):
                    for kc in (0, 1):
                        if kc < raw.shape[1] and pd.notna(raw.iloc[i, kc]):
                            my = re.search(r"\b(20\d{2}|19\d{2})\b", str(raw.iloc[i, kc]).replace("*", ""))
                            if my:
                                yr_act = int(my.group(1))
                    q = _detectar_q(raw.iloc[i, 1] if raw.shape[1] > 1 else raw.iloc[i, 0])
                    if q and yr_act:
                        dt = pd.Timestamp(yr_act, (q - 1) * 3 + 1, 1)
                        item = {"fecha": dt}
                        for k, jc in cols_map.items():
                            item[k] = a_num_smart(pd.Series([raw.iloc[i, jc]])).iloc[0]
                        if pd.notna(item["pbi"]) and item["pbi"] > 10000:
                            filas.append(item)
                if len(filas) >= 8:
                    df_v = pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
                    if "tendencia" in hn or "ciclo" in hn:
                        df_tend = df_v
                    elif df_principal.empty:
                        df_principal = df_v
        return df_principal, df_tend
    except Exception:
        return pd.DataFrame(), pd.DataFrame()

@st.cache_data(ttl=TTL_TRIMESTRAL, show_spinner=False)
def cargar_pbi_completo():
    sufijos = ["12_26", "09_26", "06_26", "03_27"]
    df_orig, df_des, df_tend = pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    for suf in sufijos:
        if df_orig.empty:
            df_orig, _ = _leer_og_excel(f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_oferta_demanda_{suf}.xls")
        if df_des.empty:
            df_des, df_tend = _leer_og_excel(f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_oferta_demanda_desest_{suf}.xls")
        if not df_orig.empty and not df_des.empty:
            break

    if df_orig.empty:
        ids = {}
        for k, q, inc, exc in [
            ("pbi", "pib precios constantes 2004", ["pib|producto interno"], ["desest", "var", "corriente", "per capita"]),
            ("c_priv", "consumo privado precios constantes 2004", ["consumo privado"], ["desest", "var", "corriente"]),
            ("c_pub", "consumo publico precios constantes 2004", ["consumo publico"], ["desest", "var", "corriente"]),
            ("fbkf", "formacion bruta capital fijo 2004", ["formacion bruta"], ["desest", "var", "corriente", "construc", "maquin"]),
            ("expo", "exportaciones bienes servicios 2004", ["exportaciones"], ["desest", "var", "corriente"]),
            ("impo", "importaciones bienes servicios 2004", ["importaciones"], ["desest", "var", "corriente"]),
        ]:
            fid = buscar_id_dg_vigente(q, inc, exc)
            if fid:
                ids[k] = fid
        if "pbi" in ids:
            df_orig = cargar_datos_gob(",".join(ids.values()), start_date="2016-01-01")
            df_orig.columns = ["fecha"] + list(ids.keys())

    if df_des.empty:
        fid_d = buscar_id_dg_vigente("pib desestacionalizado precios 2004", ["pib|producto interno", "desest"], ["var", "corriente"])
        if fid_d:
            df_des = cargar_datos_gob(fid_d, start_date="2016-01-01")
            df_des.columns = ["fecha", "pbi"]

    return df_orig, df_des, df_tend

@st.cache_data(ttl=86400)
def cargar_wb_indicador(codigo_ind):
    try:
        url = f"https://api.worldbank.org/v2/country/ARG/indicator/{codigo_ind}?format=json&per_page=40"
        r = requests.get(url, headers=HEADERS, timeout=20)
        if r.status_code != 200:
            return pd.DataFrame()
        data = r.json()
        if not isinstance(data, list) or len(data) < 2 or not data[1]:
            return pd.DataFrame()
        filas = []
        for item in data[1]:
            if item.get("value") is not None:
                filas.append({"anio": int(item["date"]), "valor": float(item["value"])})
        return pd.DataFrame(filas).sort_values("anio").reset_index(drop=True)
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_indice_mensual_indec(nombre_tipo):
    if nombre_tipo == "IPI":
        urls = [
            f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_ipi_manufacturero_{HOY.year}.xls",
            "https://www.indec.gob.ar/ftp/cuadros/economia/sh_ipi_manufacturero_12_26.xls",
            "https://www.indec.gob.ar/ftp/cuadros/economia/sh_ipi_manufacturero_11_26.xls",
        ]
        q_o, q_d, q_t = "ipi manufacturero nivel general", "ipi manufacturero desestacionalizado", "ipi manufacturero tendencia ciclo"
        inc_base = ["ipi|industrial"]
    else:
        urls = [
            f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_isac_{HOY.year}.xls",
            "https://www.indec.gob.ar/ftp/cuadros/economia/sh_isac_12_26.xls",
            "https://www.indec.gob.ar/ftp/cuadros/economia/sh_isac_11_26.xls",
            f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_isac_{HOY.year - 1}.xls",
        ]
        q_o, q_d, q_t = "isac construccion nivel general", "isac construccion desestacionalizado", "isac construccion tendencia ciclo"
        inc_base = ["isac|construccion"]

    for u in urls:
        try:
            r = requests.get(u, headers=HEADERS, verify=False, timeout=25)
            if r.status_code != 200:
                continue
            xls = pd.ExcelFile(io.BytesIO(r.content))
            raw = pd.read_excel(xls, sheet_name=xls.sheet_names[0], header=None)
            co, cd, ct = None, None, None
            for i in range(min(15, len(raw))):
                for j in range(raw.shape[1]):
                    vn = norm(raw.iloc[i, j])
                    if ("original" in vn or "nivel general" in vn) and "var" not in vn and co is None:
                        co = j
                    elif "desest" in vn and "var" not in vn and cd is None:
                        cd = j
                    elif "tendencia" in vn and "var" not in vn and ct is None:
                        ct = j
            if co is None and raw.shape[1] >= 5:
                co, cd, ct = 2, 4, (6 if raw.shape[1] > 6 else None)
            if co is not None:
                filas, anio_act = [], None
                for i in range(3, len(raw)):
                    dt, anio_act = _parsear_fecha_fila_indec(raw.iloc[i, 0], raw.iloc[i, 1] if raw.shape[1] > 1 else None, anio_act)
                    if dt is None:
                        continue
                    vo = a_num_smart(pd.Series([raw.iloc[i, co]])).iloc[0]
                    vd = a_num_smart(pd.Series([raw.iloc[i, cd]])).iloc[0] if cd is not None else vo
                    vt = a_num_smart(pd.Series([raw.iloc[i, ct]])).iloc[0] if ct is not None else np.nan
                    if pd.notna(vo) and vo > 15:
                        filas.append({
                            "fecha": dt,
                            "original": float(vo),
                            "desest": float(vd) if pd.notna(vd) else float(vo),
                            "tendencia": float(vt) if pd.notna(vt) else np.nan,
                        })
                if len(filas) >= 18:
                    df = pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
                    df["var_m_desest"] = df["desest"].pct_change(fill_method=None) * 100.0
                    df["var_ia"] = df["original"].pct_change(12, fill_method=None) * 100.0
                    return df
        except Exception:
            continue

    try:
        id_o = buscar_id_dg_vigente(q_o, inc_base, ["desest", "tendencia", "var", "insumo", "cemento", "asfalto"])
        id_d = buscar_id_dg_vigente(q_d, inc_base + ["desest"], ["var", "insumo", "cemento"])
        id_t = buscar_id_dg_vigente(q_t, inc_base + ["tendencia"], ["var", "insumo"])
        ids_map = {k: v for k, v in [("original", id_o), ("desest", id_d), ("tendencia", id_t)] if v}
        if ids_map:
            df = cargar_datos_gob(",".join(ids_map.values()), start_date="2016-01-01")
            df.columns = ["fecha"] + list(ids_map.keys())
            if "original" not in df.columns and "desest" in df.columns:
                df["original"] = df["desest"]
            if "desest" not in df.columns and "original" in df.columns:
                df["desest"] = df["original"]
            if "tendencia" not in df.columns:
                df["tendencia"] = np.nan
            df["var_m_desest"] = df["desest"].pct_change(fill_method=None) * 100.0
            df["var_ia"] = df["original"].pct_change(12, fill_method=None) * 100.0
            return df.dropna(subset=["original"]).reset_index(drop=True)
    except Exception:
        pass
    return pd.DataFrame()

@st.cache_data(ttl=TTL_TRIMESTRAL, show_spinner=False)
def cargar_eph_oficial():
    urls_eph = [
        "https://www.indec.gob.ar/ftp/cuadros/sociedad/cuadros_eph_informe_12_26.xls",
        "https://www.indec.gob.ar/ftp/cuadros/sociedad/cuadros_eph_informe_09_26.xls",
        "https://www.indec.gob.ar/ftp/cuadros/sociedad/cuadros_tasas_indicadores_eph_12_26.xls",
    ]
    for u in urls_eph:
        try:
            r = requests.get(u, headers=HEADERS, verify=False, timeout=30)
            if r.status_code != 200:
                continue
            xls = pd.ExcelFile(io.BytesIO(r.content))
            for hoja in xls.sheet_names:
                raw = pd.read_excel(xls, sheet_name=hoja, header=None)
                if raw.shape[0] < 8 or raw.shape[1] < 5:
                    continue
                r_hdr, col_a_dt = _extraer_trimestres_horizontales(raw)
                if r_hdr is None:
                    continue
                rows_map = {}
                for i in range(r_hdr + 1, min(r_hdr + 35, len(raw))):
                    lbl = norm(raw.iloc[i, 0])
                    if not lbl and raw.shape[1] > 1:
                        lbl = norm(raw.iloc[i, 1])
                    if lbl.startswith("actividad") and "actividad" not in rows_map:
                        rows_map["actividad"] = i
                    elif lbl == "empleo" and "empleo" not in rows_map:
                        rows_map["empleo"] = i
                    elif "desocupacion" in lbl and "desocupacion" not in rows_map:
                        rows_map["desocupacion"] = i
                    elif lbl.startswith("subocupacion") and "demand" not in lbl and "subocupacion" not in rows_map:
                        rows_map["subocupacion"] = i
                if {"actividad", "empleo", "desocupacion"}.issubset(rows_map.keys()):
                    filas = []
                    for j, dt in sorted(col_a_dt.items(), key=lambda kv: kv[1]):
                        item = {"fecha": dt}
                        for k, ri in rows_map.items():
                            item[k] = a_num_smart(pd.Series([raw.iloc[ri, j]])).iloc[0]
                        if pd.notna(item["desocupacion"]) and 1.0 < item["desocupacion"] < 35.0:
                            filas.append(item)
                    if len(filas) >= 4:
                        return pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
        except Exception:
            continue

    try:
        ids = {}
        for k, q, inc in [
            ("actividad", "tasa actividad 31 aglomerados", ["actividad", "31|total"]),
            ("empleo", "tasa empleo 31 aglomerados", ["empleo", "31|total"]),
            ("desocupacion", "tasa desocupacion 31 aglomerados", ["desocupacion", "31|total"]),
            ("subocupacion", "tasa subocupacion 31 aglomerados", ["subocupacion", "31|total"]),
        ]:
            fid = buscar_id_dg_vigente(q, inc, ["demandante", "varon", "mujer", "joven", "gba", "interior"])
            if fid:
                ids[k] = fid
        if "desocupacion" in ids:
            df = cargar_datos_gob(",".join(ids.values()), start_date="2016-04-01")
            df.columns = ["fecha"] + list(ids.keys())
            for c in ids.keys():
                if df[c].dropna().max() <= 1.0:
                    df[c] = df[c] * 100.0
            return df.dropna(subset=["desocupacion"]).sort_values("fecha").reset_index(drop=True)
    except Exception:
        pass
    return pd.DataFrame()

def _render_indice_mensual(df, titulo_ind, key_prefix):
    if df.empty:
        st.info(f"Los datos de {titulo_ind} no respondieron en esta consulta.")
        return
    df_f = df[(df["fecha"] >= f_ini) & (df["fecha"] <= f_fin_limite)].dropna(subset=["desest"])
    if df_f.empty:
        st.warning(f"No hay datos de {titulo_ind} para el rango seleccionado.")
        return

    ult = df_f.iloc[-1]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Último dato oficial", fmt_mes_es(ult["fecha"]))
    c2.metric("Var. mensual desest.", f"{fmt_ar(ult['var_m_desest'], 1)}%")
    c3.metric("Var. interanual", f"{fmt_ar(ult['var_ia'], 1)}%")
    c4.metric("Índice Desestacionalizado", f"{fmt_ar(ult['desest'], 1)}")

    col1, col2 = st.columns(2)
    with col1:
        colores = [AZUL if v >= 0 else TERRACOTA for v in df_f["var_m_desest"].fillna(0)]
        fig1 = go.Figure()
        fig1.add_trace(go.Bar(x=df_f["fecha"], y=df_f["var_m_desest"], name="Var. mensual desest. (%)", marker_color=colores))
        fig1.add_hline(y=0, line_color=GRIS, line_width=1)
        fig1 = estilizar_fig(fig1, titulo_x="", titulo_y="% mensual", dec_hover=1, sufijo_y="%")
        fig1.update_layout(title=f"{titulo_ind} — Variación Mensual Desestacionalizada (%)")
        st.plotly_chart(fig1, use_container_width=True, key=f"{key_prefix}_bar")

    with col2:
        fig2 = go.Figure()
        fig2.add_trace(go.Scatter(x=df_f["fecha"], y=df_f["desest"], name="Desestacionalizada", line=dict(color=AZUL, width=2.5)))
        if "tendencia" in df_f.columns and df_f["tendencia"].notna().any():
            fig2.add_trace(go.Scatter(x=df_f["fecha"], y=df_f["tendencia"], name="Tendencia-Ciclo", line=dict(color=TERRACOTA, width=2.2, dash="dash")))
        fig2 = estilizar_fig(fig2, titulo_x="", titulo_y="Índice (2004=100)", zoom_y=True, dec_hover=1)
        fig2.update_layout(title=f"{titulo_ind} — Nivel de Actividad (Base 2004 = 100)")
        st.plotly_chart(fig2, use_container_width=True, key=f"{key_prefix}_lin")

    st.markdown("---")
    col_b1, col_b2 = st.columns([1.4, 1])
    with col_b1:
        colores_ia = [VERDE if v >= 0 else TERRACOTA for v in df_f["var_ia"].fillna(0)]
        fig3 = go.Figure()
        fig3.add_trace(go.Bar(x=df_f["fecha"], y=df_f["var_ia"], name="Var. interanual (%)", marker_color=colores_ia))
        fig3.add_hline(y=0, line_color=GRIS, line_width=1)
        fig3 = estilizar_fig(fig3, titulo_x="", titulo_y="% interanual", dec_hover=1, sufijo_y="%")
        fig3.update_layout(title=f"{titulo_ind} — Variación Interanual (%)")
        st.plotly_chart(fig3, use_container_width=True, key=f"{key_prefix}_ia")

    with col_b2:
        st.markdown(f"**Últimos 12 meses — {titulo_ind}**")
        df_tab = df.tail(12).iloc[::-1][["fecha", "desest", "var_m_desest", "var_ia"]].copy()
        df_tab["Mes"] = df_tab["fecha"].apply(fmt_mes_es)
        df_tab["Índice Desest."] = df_tab["desest"].apply(lambda x: fmt_ar(x, 1))
        df_tab["Var. m/m (%)"] = df_tab["var_m_desest"].apply(lambda x: f"{fmt_ar(x, 1)}%")
        df_tab["Var. i.a. (%)"] = df_tab["var_ia"].apply(lambda x: f"{fmt_ar(x, 1)}%")
        st.dataframe(
            df_tab[["Mes", "Índice Desest.", "Var. m/m (%)", "Var. i.a. (%)"]],
            use_container_width=True, hide_index=True, height=340
        )


# ------------------------------------------------------------------
# 2. PESTAÑAS DE ACTIVIDAD Y EMPLEO (PRECARGA CONCURRENTE)
# ------------------------------------------------------------------
from concurrent.futures import ThreadPoolExecutor

with ThreadPoolExecutor(max_workers=8) as _ex:
    _futs = [
        _ex.submit(cargar_emae_oficial),
        _ex.submit(cargar_emae_sectores_oficial),
        _ex.submit(cargar_pbi_completo),
        _ex.submit(cargar_indice_mensual_indec, "IPI"),
        _ex.submit(cargar_indice_mensual_indec, "ISAC"),
        _ex.submit(cargar_eph_oficial),
        _ex.submit(cargar_wb_indicador, "NY.GDS.TOTL.ZS"),
        _ex.submit(cargar_wb_indicador, "NE.GDI.TOTL.ZS"),
        _ex.submit(cargar_wb_indicador, "NY.GDP.MKTP.KD"),
        _ex.submit(cargar_wb_indicador, "NY.GDP.PCAP.KD"),
    ]
    for _f in _futs:
        try:
            _f.result()
        except Exception:
            pass

tab_emae, tab_pbi, tab_ipi, tab_isac, tab_eph = st.tabs([
    "EMAE y Sectores",
    "PBI y Demanda Agregada",
    "Industria (IPI)",
    "Construcción (ISAC)",
    "Mercado Laboral (EPH)"
])

# ==================== TAB 1: EMAE Y SECTORES ====================
with tab_emae:
    df_emae = cargar_emae_oficial()
    if df_emae.empty:
        st.error("No se pudieron cargar las series del EMAE en este momento.")
    else:
        emae_f = df_emae[(df_emae["fecha"] >= f_ini) & (df_emae["fecha"] <= f_fin_limite)].dropna(subset=["desest"])
        if not emae_f.empty:
            ult = emae_f.iloc[-1]
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Último dato oficial", fmt_mes_es(ult["fecha"]))
            c2.metric("Variación mensual desest.", f"{fmt_ar(ult['var_m_desest'], 1)}%")
            c3.metric("Variación interanual", f"{fmt_ar(ult['var_ia'], 1)}%")
            c4.metric("Índice Desestacionalizado", f"{fmt_ar(ult['desest'], 1)}")

            col_e1, col_e2 = st.columns(2)
            with col_e1:
                colores_bar = [AZUL if v >= 0 else TERRACOTA for v in emae_f["var_m_desest"].fillna(0)]
                fig_em = go.Figure()
                fig_em.add_trace(go.Bar(x=emae_f["fecha"], y=emae_f["var_m_desest"], name="Var. mensual desest. (%)", marker_color=colores_bar))
                fig_em.add_hline(y=0, line_color=GRIS, line_width=1)
                fig_em = estilizar_fig(fig_em, titulo_x="", titulo_y="% mensual", dec_hover=1, sufijo_y="%")
                fig_em.update_layout(title="EMAE — Variación Mensual Desestacionalizada (%)")
                st.plotly_chart(fig_em, use_container_width=True)

            with col_e2:
                fig_en = go.Figure()
                fig_en.add_trace(go.Scatter(x=emae_f["fecha"], y=emae_f["desest"], name="Desestacionalizada", line=dict(color=AZUL, width=2.5)))
                if "tendencia" in emae_f.columns and emae_f["tendencia"].notna().any():
                    fig_en.add_trace(go.Scatter(x=emae_f["fecha"], y=emae_f["tendencia"], name="Tendencia-Ciclo", line=dict(color=TERRACOTA, width=2.2, dash="dash")))
                fig_en = estilizar_fig(fig_en, titulo_x="", titulo_y="Índice (2004=100)", zoom_y=True, dec_hover=1)
                fig_en.update_layout(title="EMAE — Nivel de Actividad (Base 2004 = 100)")
                st.plotly_chart(fig_en, use_container_width=True)

        st.markdown("---")
        st.subheader("Desempeño Sectorial del EMAE (Comparación contra igual mes)")
        df_sec = cargar_emae_sectores_oficial()
        if not df_sec.empty:
            col_fs = df_sec.columns[0]
            sec_cols = [
                c for c in df_sec.columns[1:]
                if not any(k in norm(c) for k in ["nivel_general", "desest", "tendencia", "emae_total", "indice_general"])
            ]
            col_sel1, col_sel2 = st.columns([2.3, 1.7])
            with col_sel1:
                horizonte_anios = st.radio(
                    "Comparar mismo mes contra:",
                    options=[1, 2, 3, 4, 5],
                    format_func=lambda a: "1 año (i.a.)" if a == 1 else f"{a} años",
                    horizontal=True,
                    key="emae_horiz_anios"
                )
            df_sec_var = df_sec.set_index(col_fs)[sec_cols].pct_change(12 * horizonte_anios, fill_method=None) * 100.0
            df_sec_f = df_sec_var[(df_sec_var.index >= f_ini) & (df_sec_var.index <= f_fin_limite)].dropna(how="all")

            if not df_sec_f.empty:
                with col_sel2:
                    mes_sel = st.selectbox(
                        "Mes de referencia:",
                        options=df_sec_f.index[::-1],
                        format_func=fmt_mes_es,
                        key="emae_mes_sec"
                    )
                fila_s = df_sec_f.loc[mes_sel].dropna()
                df_rank = pd.DataFrame({
                    "Sector": [c.replace("_", " ").capitalize() for c in fila_s.index],
                    "Var_Pct": fila_s.values
                })

                if not df_emae.empty and "original" in df_emae.columns:
                    em_s = df_emae.set_index("fecha")["original"].pct_change(12 * horizonte_anios, fill_method=None) * 100.0
                    if mes_sel in em_s.index and pd.notna(em_s.loc[mes_sel]):
                        df_rank = pd.concat([
                            df_rank,
                            pd.DataFrame({"Sector": ["ÍNDICE GENERAL (EMAE)"], "Var_Pct": [float(em_s.loc[mes_sel])]})
                        ], ignore_index=True)

                df_rank = df_rank.sort_values("Var_Pct").reset_index(drop=True)
                colores_s = [
                    OCRE if s == "ÍNDICE GENERAL (EMAE)" else (AZUL if v >= 0 else TERRACOTA)
                    for s, v in zip(df_rank["Sector"], df_rank["Var_Pct"])
                ]

                mes_base = mes_sel - pd.DateOffset(years=horizonte_anios)
                fig_sec = go.Figure(go.Bar(
                    x=df_rank["Var_Pct"],
                    y=df_rank["Sector"],
                    orientation="h",
                    marker_color=colores_s,
                    text=df_rank["Var_Pct"].apply(lambda v: f"{fmt_ar(v, 1)}%"),
                    textposition="outside",
                    cliponaxis=False,
                    hovertemplate="<b>%{y}</b>: %{x:.1f}%<extra></extra>"
                ))
                fig_sec.add_vline(x=0, line_color=GRIS, line_width=1)
                vmin, vmax = float(df_rank["Var_Pct"].min()), float(df_rank["Var_Pct"].max())
                pad = max((vmax - vmin) * 0.18, 4.0)
                fig_sec = estilizar_fig(fig_sec, titulo_x="%", es_fecha=False, horizontal=True, dec_hover=1, sufijo_y="%", altura=590)
                fig_sec.update_layout(title=f"Variación por Sector: {fmt_mes_es(mes_sel)} vs. {fmt_mes_es(mes_base)} (%)", showlegend=False)
                fig_sec.update_xaxes(range=[min(vmin - pad, -5), max(vmax + pad, 5)])
                st.plotly_chart(fig_sec, use_container_width=True)

# ==================== TAB 2: PBI Y DEMANDA AGREGADA ====================
with tab_pbi:
    df_orig, df_des, df_tend = cargar_pbi_completo()
    if df_orig.empty and df_des.empty:
        st.info("Las series de Oferta y Demanda Global del INDEC no respondieron en esta consulta.")
    else:
        df_p = df_orig[["fecha", "pbi"]].rename(columns={"pbi": "pbi_orig"}) if not df_orig.empty else pd.DataFrame(columns=["fecha", "pbi_orig"])
        if not df_des.empty and "pbi" in df_des.columns:
            df_p = pd.merge(df_p, df_des[["fecha", "pbi"]].rename(columns={"pbi": "pbi_desest"}), on="fecha", how="outer")
        if not df_tend.empty and "pbi" in df_tend.columns:
            df_p = pd.merge(df_p, df_tend[["fecha", "pbi"]].rename(columns={"pbi": "pbi_tend"}), on="fecha", how="outer")

        df_p = df_p.sort_values("fecha").reset_index(drop=True)
        tend_estimada = False
        if ("pbi_tend" not in df_p.columns or df_p["pbi_tend"].isna().all()) and "pbi_desest" in df_p.columns:
            df_p["pbi_tend"] = df_p["pbi_desest"].rolling(3, center=True, min_periods=1).mean()
            tend_estimada = True

        df_p["trimestre"] = df_p["fecha"].apply(fmt_trim_es)
        if "pbi_orig" in df_p.columns:
            df_p["var_ia"] = df_p["pbi_orig"].pct_change(4, fill_method=None) * 100.0
        if "pbi_desest" in df_p.columns:
            df_p["var_q_desest"] = df_p["pbi_desest"].pct_change(1, fill_method=None) * 100.0
        if "pbi_tend" in df_p.columns:
            df_p["var_q_tend"] = df_p["pbi_tend"].pct_change(1, fill_method=None) * 100.0

        p_f = df_p[(df_p["fecha"] >= f_ini) & (df_p["fecha"] <= f_fin_limite)]
        if not p_f.empty:
            ult_p = p_f.iloc[-1]
            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Último trimestre oficial", ult_p["trimestre"])
            k2.metric("PBI Desest. (vs. trim. ant.)", f"{fmt_ar(ult_p.get('var_q_desest'), 1)}%")
            k3.metric("PBI Original (Var. i.a.)", f"{fmt_ar(ult_p.get('var_ia'), 1)}%")
            k4.metric("Tendencia-Ciclo (vs. trim. ant.)", f"{fmt_ar(ult_p.get('var_q_tend'), 1)}%")

            col_p1, col_p2 = st.columns(2)
            with col_p1:
                fig_bar_pbi = go.Figure()
                if "var_q_desest" in p_f.columns:
                    fig_bar_pbi.add_trace(go.Bar(x=p_f["trimestre"], y=p_f["var_q_desest"], name="Trimestral desest. (%)", marker_color=AZUL))
                if "var_ia" in p_f.columns:
                    fig_bar_pbi.add_trace(go.Bar(x=p_f["trimestre"], y=p_f["var_ia"], name="Interanual (%)", marker_color=TERRACOTA))
                fig_bar_pbi.add_hline(y=0, line_color=GRIS, line_width=1)
                fig_bar_pbi = estilizar_fig(fig_bar_pbi, titulo_x="", titulo_y="Variación %", es_fecha=False, dec_hover=1, sufijo_y="%")
                fig_bar_pbi.update_layout(barmode="group", title="PBI Real — Variación Trimestral Desestacionalizada e Interanual (%)")
                fig_bar_pbi.update_xaxes(tickangle=-35)
                st.plotly_chart(fig_bar_pbi, use_container_width=True)

            with col_p2:
                fig_lin_pbi = go.Figure()
                if "pbi_orig" in p_f.columns and p_f["pbi_orig"].notna().any():
                    fig_lin_pbi.add_trace(go.Scatter(x=p_f["trimestre"], y=p_f["pbi_orig"] / 1000.0, name="PIB Original", line=dict(color=MARINO, width=2.2)))
                if "pbi_desest" in p_f.columns and p_f["pbi_desest"].notna().any():
                    fig_lin_pbi.add_trace(go.Scatter(x=p_f["trimestre"], y=p_f["pbi_desest"] / 1000.0, name="PIB Desestacionalizado", line=dict(color=VERDE, width=2.2, dash="dot")))
                if "pbi_tend" in p_f.columns and p_f["pbi_tend"].notna().any():
                    lbl_t = "PIB Tendencia-Ciclo (suavizado)" if tend_estimada else "PIB Tendencia-Ciclo"
                    fig_lin_pbi.add_trace(go.Scatter(x=p_f["trimestre"], y=p_f["pbi_tend"] / 1000.0, name=lbl_t, line=dict(color=CELESTE, width=2.6)))
                fig_lin_pbi = estilizar_fig(fig_lin_pbi, titulo_x="", titulo_y="Miles de mill. $ (2004)", es_fecha=False, zoom_y=True, dec_hover=1)
                fig_lin_pbi.update_layout(title="PIB Real — Original, Desestacionalizado y Tendencia-Ciclo")
                fig_lin_pbi.update_xaxes(tickangle=-35)
                st.plotly_chart(fig_lin_pbi, use_container_width=True)

            # Componentes de la Demanda Agregada + Ahorro e Inversión (Oferta)
            if not df_orig.empty and {"c_priv", "c_pub", "fbkf", "expo", "impo"}.issubset(df_orig.columns):
                st.markdown("---")
                st.subheader("Componentes de la Demanda Agregada y Fundamentos de Oferta")
                df_dem = df_orig.copy()
                df_dem["trimestre"] = df_dem["fecha"].apply(fmt_trim_es)
                for col_c in ["c_priv", "c_pub", "fbkf", "expo", "impo"]:
                    df_dem[f"{col_c}_ia"] = df_dem[col_c].pct_change(4, fill_method=None) * 100.0
                    df_dem[f"{col_c}_pct"] = (df_dem[col_c] / df_dem["pbi"]) * 100.0
                df_dem_f = df_dem[(df_dem["fecha"] >= f_ini) & (df_dem["fecha"] <= f_fin_limite)]

                if not df_dem_f.empty:
                    # Selector de trimestre para explorar componentes
                    trims_disp = df_dem_f["trimestre"].tolist()[::-1]
                    trim_sel = st.selectbox("Trimestre de referencia para componentes:", options=trims_disp, key="pbi_trim_comp")
                    fila_t = df_dem_f[df_dem_f["trimestre"] == trim_sel].iloc[0]

                    st.markdown(f"**Peso de cada componente sobre el PBI Real — {trim_sel}**")
                    w1, w2, w3, w4, w5 = st.columns(5)
                    w1.metric("Consumo Privado", f"{fmt_ar(fila_t['c_priv_pct'], 1)}% PBI")
                    w2.metric("Consumo Público", f"{fmt_ar(fila_t['c_pub_pct'], 1)}% PBI")
                    w3.metric("Inversión (FBKF)", f"{fmt_ar(fila_t['fbkf_pct'], 1)}% PBI")
                    w4.metric("Exportaciones", f"{fmt_ar(fila_t['expo_pct'], 1)}% PBI")
                    w5.metric("Importaciones", f"{fmt_ar(fila_t['impo_pct'], 1)}% PBI")

                    col_d1, col_d2 = st.columns(2)
                    with col_d1:
                        comp_bar = pd.DataFrame({
                            "Componente": ["Consumo Privado", "Consumo Público", "Inversión (FBKF)", "Exportaciones", "Importaciones"],
                            "Var_IA": [fila_t["c_priv_ia"], fila_t["c_pub_ia"], fila_t["fbkf_ia"], fila_t["expo_ia"], fila_t["impo_ia"]],
                        }).dropna().sort_values("Var_IA")
                        colores_c = [VERDE if v >= 0 else TERRACOTA for v in comp_bar["Var_IA"]]
                        fig_cd = go.Figure(go.Bar(
                            x=comp_bar["Var_IA"],
                            y=comp_bar["Componente"],
                            orientation="h",
                            marker_color=colores_c,
                            text=comp_bar["Var_IA"].apply(lambda v: f"{fmt_ar(v, 1)}%"),
                            textposition="outside",
                            cliponaxis=False,
                            hovertemplate="<b>%{y}</b>: %{x:.1f}% i.a.<extra></extra>"
                        ))
                        fig_cd.add_vline(x=0, line_color=GRIS, line_width=1)
                        cmin, cmax = float(comp_bar["Var_IA"].min()), float(comp_bar["Var_IA"].max())
                        cpad = max((cmax - cmin) * 0.28, 3.5)
                        fig_cd = estilizar_fig(fig_cd, titulo_x="% interanual", es_fecha=False, horizontal=True, dec_hover=1, sufijo_y="%")
                        fig_cd.update_layout(title=f"Variación Interanual por Componente — {trim_sel} (%)", showlegend=False)
                        fig_cd.update_xaxes(range=[min(cmin - cpad, -3), max(cmax + cpad, 3)])
                        st.plotly_chart(fig_cd, use_container_width=True)

                    with col_d2:
                        # Enfoque de Oferta / Crecimiento: Ahorro Bruto vs Inversión (% PBI) - Banco Mundial
                        df_ah = cargar_wb_indicador("NY.GDS.TOTL.ZS")
                        df_inv = cargar_wb_indicador("NE.GDI.TOTL.ZS")
                        if not df_ah.empty and not df_inv.empty:
                            df_si = pd.merge(
                                df_ah.rename(columns={"valor": "ahorro"}),
                                df_inv.rename(columns={"valor": "inversion"}),
                                on="anio", how="inner"
                            )
                            df_si = df_si[df_si["anio"] >= 2004]
                            fig_si = go.Figure()
                            fig_si.add_trace(go.Scatter(x=df_si["anio"].astype(str), y=df_si["ahorro"], name="Ahorro Interno Bruto (% PBI)", mode="lines+markers", line=dict(color=MARINO, width=2.4)))
                            fig_si.add_trace(go.Scatter(x=df_si["anio"].astype(str), y=df_si["inversion"], name="Inversión Bruta (% PBI)", mode="lines+markers", line=dict(color=VERDE, width=2.4)))
                            fig_si.add_hline(y=20, line_color=TERRACOTA, line_dash="dot", annotation_text="Ref. 20% PBI")
                            fig_si = estilizar_fig(fig_si, titulo_x="", titulo_y="% del PBI", es_fecha=False, zoom_y=True, dec_hover=1, sufijo_y="%")
                            fig_si.update_layout(title="Oferta y Crecimiento: Ahorro Interno vs. Inversión (% del PBI, WDI)")
                            fig_si.update_xaxes(tickangle=-35)
                            st.plotly_chart(fig_si, use_container_width=True)
                        else:
                            st.info("No respondieron las series de Ahorro e Inversión del Banco Mundial.")

                    # Evolución de los 5 componentes como % del PBI (2 filas x 2 columnas)
                    st.markdown("---")
                    st.subheader("Evolución de los Componentes como % del PBI Real")

                    col_m1, col_m2 = st.columns(2)
                    with col_m1:
                        fig_fbkf = go.Figure(go.Scatter(x=df_dem_f["trimestre"], y=df_dem_f["fbkf_pct"], name="Inversión (% PBI)", mode="lines+markers", line=dict(color=VERDE, width=2.5)))
                        fig_fbkf = estilizar_fig(fig_fbkf, titulo_x="", titulo_y="% del PBI", es_fecha=False, zoom_y=True, dec_hover=1, sufijo_y="%")
                        fig_fbkf.update_layout(title="Inversión — FBKF (% del PBI Real)")
                        fig_fbkf.update_xaxes(tickangle=-35)
                        st.plotly_chart(fig_fbkf, use_container_width=True)

                        st.markdown("**Componentes de la FBKF (INDEC — Cuadro 6, 3T 2026)**")
                        df_comp_fbkf = pd.DataFrame({
                            "Rubro FBKF": [
                                "Maquinaria y equipo",
                                "Construcciones",
                                "Equipo de transporte",
                                "Otras construcciones",
                                "Otros activos fijos"
                            ],
                            "Peso (3T 2026)": ["42,7%", "34,3%", "14,7%", "6,4%", "1,9%"],
                            "Qué incluye": [
                                "Bienes de capital nacionales e importados",
                                "Viviendas residenciales y obras no residenciales",
                                "Vehículos de carga y transporte (nac. e imp.)",
                                "Cuenta propia, agro y pozos petroleros",
                                "I+D, recursos biológicos y exploración minera"
                            ]
                        })
                        st.dataframe(df_comp_fbkf, use_container_width=True, hide_index=True)

                    with col_m2:
                        fig_cp = go.Figure(go.Scatter(x=df_dem_f["trimestre"], y=df_dem_f["c_priv_pct"], name="Consumo Privado (% PBI)", mode="lines+markers", line=dict(color=AZUL, width=2.5)))
                        fig_cp = estilizar_fig(fig_cp, titulo_x="", titulo_y="% del PBI", es_fecha=False, zoom_y=True, dec_hover=1, sufijo_y="%")
                        fig_cp.update_layout(title="Consumo Privado (% del PBI Real)")
                        fig_cp.update_xaxes(tickangle=-35)
                        st.plotly_chart(fig_cp, use_container_width=True)

                        st.markdown("**Componentes del Consumo Privado (SCN / INDEC)**")
                        df_comp_cp = pd.DataFrame({
                            "Categoría": [
                                "Bienes no durables",
                                "Bienes durables",
                                "Servicios de vivienda",
                                "Servicios privados",
                                "Exclusiones clave"
                            ],
                            "Peso INDEC": [
                                "Sin apertura trim.",
                                "Sin apertura trim.",
                                "Sin apertura trim.",
                                "Sin apertura trim.",
                                "0% (va a FBKF/Ahorro)"
                            ],
                            "Qué incluye": [
                                "Alimentos, bebidas, indumentaria, combustibles",
                                "Electrodomésticos, vehículos y equipamiento",
                                "Alquileres efectivos, imputados y servicios",
                                "Transporte, salud, educación y turismo",
                                "Impuestos, compra de vivienda y ahorro"
                            ]
                        })
                        st.dataframe(df_comp_cp, use_container_width=True, hide_index=True)

                    col_m3, col_m4 = st.columns(2)
                    with col_m3:
                        fig_g = go.Figure(go.Scatter(x=df_dem_f["trimestre"], y=df_dem_f["c_pub_pct"], name="Consumo Público (% PBI)", mode="lines+markers", line=dict(color=OCRE, width=2.5)))
                        fig_g = estilizar_fig(fig_g, titulo_x="", titulo_y="% del PBI", es_fecha=False, zoom_y=True, dec_hover=1, sufijo_y="%")
                        fig_g.update_layout(title="Consumo Público (% del PBI Real)")
                        fig_g.update_xaxes(tickangle=-35)
                        st.plotly_chart(fig_g, use_container_width=True)

                    with col_m4:
                        fig_xm = go.Figure()
                        fig_xm.add_trace(go.Scatter(x=df_dem_f["trimestre"], y=df_dem_f["expo_pct"], name="Exportaciones (% PBI)", mode="lines+markers", line=dict(color=AZUL, width=2.4)))
                        fig_xm.add_trace(go.Scatter(x=df_dem_f["trimestre"], y=df_dem_f["impo_pct"], name="Importaciones (% PBI)", mode="lines+markers", line=dict(color=TERRACOTA, width=2.4)))
                        fig_xm = estilizar_fig(fig_xm, titulo_x="", titulo_y="% del PBI", es_fecha=False, zoom_y=True, dec_hover=1, sufijo_y="%")
                        fig_xm.update_layout(title="Exportaciones e Importaciones (% del PBI Real)")
                        fig_xm.update_xaxes(tickangle=-35)
                        st.plotly_chart(fig_xm, use_container_width=True)

        # Bloque PIB y PIB per cápita en USD constantes de 2015 (Banco Mundial WDI)
        st.markdown("---")
        st.subheader("PIB Total y PIB per Cápita en Dólares Constantes (USD de 2015)")
        df_wb_tot = cargar_wb_indicador("NY.GDP.MKTP.KD")
        df_wb_pc = cargar_wb_indicador("NY.GDP.PCAP.KD")

        col_w1, col_w2 = st.columns(2)
        with col_w1:
            if not df_wb_tot.empty:
                w_tot_f = df_wb_tot[df_wb_tot["anio"] >= 2004].copy()
                w_tot_f["val_mm"] = w_tot_f["valor"] / 1e9
                fig_wt = go.Figure(go.Scatter(
                    x=w_tot_f["anio"].astype(str), y=w_tot_f["val_mm"],
                    mode="lines+markers", name="PIB (USD const. 2015)",
                    line=dict(color=MARINO, width=2.5)
                ))
                fig_wt = estilizar_fig(fig_wt, titulo_x="", titulo_y="Miles de mill. USD (2015)", es_fecha=False, zoom_y=True, dec_hover=1)
                fig_wt.update_layout(title="PIB Real de Argentina (USD constantes de 2015)")
                fig_wt.update_xaxes(tickangle=-35)
                st.plotly_chart(fig_wt, use_container_width=True)
            else:
                st.info("No respondió la serie de PIB total en USD constantes del Banco Mundial.")

        with col_w2:
            if not df_wb_pc.empty:
                w_pc_f = df_wb_pc[df_wb_pc["anio"] >= 2004].copy()
                fig_wpc = go.Figure(go.Scatter(
                    x=w_pc_f["anio"].astype(str), y=w_pc_f["valor"],
                    mode="lines+markers", name="PIB per cápita (USD const. 2015)",
                    line=dict(color=AZUL, width=2.5)
                ))
                fig_wpc = estilizar_fig(fig_wpc, titulo_x="", titulo_y="USD por habitante (2015)", es_fecha=False, zoom_y=True, dec_hover=0)
                fig_wpc.update_layout(title="PIB per Cápita de Argentina (USD constantes de 2015)")
                fig_wpc.update_xaxes(tickangle=-35)
                st.plotly_chart(fig_wpc, use_container_width=True)
            else:
                st.info("No respondió la serie de PIB per cápita en USD constantes del Banco Mundial.")

# ==================== TAB 3: IPI MANUFACTURERO ====================
with tab_ipi:
    df_ipi = cargar_indice_mensual_indec("IPI")
    _render_indice_mensual(df_ipi, "IPI Manufacturero", "ipi")

# ==================== TAB 4: CONSTRUCCIÓN (ISAC) ====================
with tab_isac:
    df_isac = cargar_indice_mensual_indec("ISAC")
    _render_indice_mensual(df_isac, "ISAC (Construcción)", "isac")

# ==================== TAB 5: MERCADO LABORAL (EPH) ====================
with tab_eph:
    df_eph = cargar_eph_oficial()
    if df_eph.empty:
        st.info("No se pudieron cargar las tasas de la EPH (31 aglomerados) en esta consulta.")
    else:
        df_eph["trimestre"] = df_eph["fecha"].apply(fmt_trim_es)
        eph_f = df_eph[(df_eph["fecha"] >= f_ini) & (df_eph["fecha"] <= f_fin_limite)]
        if eph_f.empty:
            eph_f = df_eph.tail(12)

        ult_e = eph_f.iloc[-1]
        e1, e2, e3, e4 = st.columns(4)
        e1.metric(f"Tasa de Actividad ({ult_e['trimestre']})", f"{fmt_ar(ult_e.get('actividad'), 1)}%")
        e2.metric("Tasa de Empleo", f"{fmt_ar(ult_e.get('empleo'), 1)}%")
        e3.metric("Tasa de Desocupación", f"{fmt_ar(ult_e.get('desocupacion'), 1)}%")
        e4.metric("Tasa de Subocupación", f"{fmt_ar(ult_e.get('subocupacion'), 1)}%")

        r1c1, r1c2 = st.columns(2)
        with r1c1:
            if "actividad" in eph_f.columns:
                fig_act = go.Figure(go.Scatter(x=eph_f["trimestre"], y=eph_f["actividad"], mode="lines+markers", name="Actividad (%)", line=dict(color=AZUL, width=2.5)))
                fig_act = estilizar_fig(fig_act, titulo_x="", titulo_y="% pob. total", es_fecha=False, zoom_y=True, dec_hover=1, sufijo_y="%")
                fig_act.update_layout(title="Tasa de Actividad (%)")
                fig_act.update_xaxes(tickangle=-35)
                st.plotly_chart(fig_act, use_container_width=True)

        with r1c2:
            if "empleo" in eph_f.columns:
                fig_emp = go.Figure(go.Scatter(x=eph_f["trimestre"], y=eph_f["empleo"], mode="lines+markers", name="Empleo (%)", line=dict(color=VERDE, width=2.5)))
                fig_emp = estilizar_fig(fig_emp, titulo_x="", titulo_y="% pob. total", es_fecha=False, zoom_y=True, dec_hover=1, sufijo_y="%")
                fig_emp.update_layout(title="Tasa de Empleo (%)")
                fig_emp.update_xaxes(tickangle=-35)
                st.plotly_chart(fig_emp, use_container_width=True)

        r2c1, r2c2 = st.columns(2)
        with r2c1:
            fig_des = go.Figure(go.Bar(x=eph_f["trimestre"], y=eph_f["desocupacion"], name="Desocupación (%)", marker_color=TERRACOTA))
            fig_des = estilizar_fig(fig_des, titulo_x="", titulo_y="% de la PEA", es_fecha=False, dec_hover=1, sufijo_y="%")
            fig_des.update_layout(title="Tasa de Desocupación Abierta (%)")
            fig_des.update_xaxes(tickangle=-35)
            st.plotly_chart(fig_des, use_container_width=True)

        with r2c2:
            if "subocupacion" in eph_f.columns and eph_f["subocupacion"].notna().any():
                fig_sub = go.Figure(go.Bar(x=eph_f["trimestre"], y=eph_f["subocupacion"], name="Subocupación (%)", marker_color=MARINO))
                fig_sub = estilizar_fig(fig_sub, titulo_x="", titulo_y="% de la PEA", es_fecha=False, dec_hover=1, sufijo_y="%")
                fig_sub.update_layout(title="Tasa de Subocupación Horaria (%)")
                fig_sub.update_xaxes(tickangle=-35)
                st.plotly_chart(fig_sub, use_container_width=True)
