import io
import re
from concurrent.futures import ThreadPoolExecutor

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from utils import (
    HEADERS, SESSION, HOY,
    AZUL, MARINO, TERRACOTA, OCRE, VERDE, GRIS, CELESTE, BORDO, TEAL_OSCURO,
    TTL_MENSUAL, TTL_TRIMESTRAL,
    norm, fmt_ar, fmt_mes_es, fmt_trim_es, a_num_smart, obtener_rango_fechas,
    estilizar_fig, _parsear_fecha_fila_indec, buscar_id_dg_vigente,
    cargar_emae_oficial, cargar_emae_sectores_oficial,
    cargar_ipc_general, cargar_tc_mayorista, cargar_datos_gob,
    cargar_ucii_industria, cargar_ipi_sectores, cargar_isac_insumos,
    cargar_empleo_sipa_modalidad, cargar_empleo_sipa_ramas,
    cargar_empresas_oede, cargar_salarios_indec_ripte, cargar_salarios_oede
)

st.header("Actividad Económica, Sectores, Empleo y Salarios")
st.caption("Elaboración: Valentino Kleja  ·  Fuentes oficiales: INDEC (Cuentas Nacionales, EMAE, IPI, UCII, ISAC, EPH, Salarios), Secretaría de Trabajo (SIPA, OEDE y RIPTE) y Banco Mundial")

f_ini, f_fin_limite = obtener_rango_fechas()

# ------------------------------------------------------------------
# 1. PARSERS OFICIALES PARA CUENTAS NACIONALES (PBI CONSTANTE, CORRIENTE Y FBKF), IPI, ISAC Y EPH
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

def _parse_hoja_og(raw):
    if raw.shape[0] < 8 or raw.shape[1] < 4:
        return pd.DataFrame()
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
                return pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)

    # Formato vertical (ej. sh_oferta_demanda_desest_*.xls: Año | Trimestre | PIB | Importaciones | Consumo privado | ...)
    r_vhdr, cols_map = None, {}
    for i in range(min(12, len(raw))):
        fila_norm = [norm(raw.iloc[i, j]) if pd.notna(raw.iloc[i, j]) else "" for j in range(raw.shape[1])]
        if any(c in ("pib", "pbi") or "producto interno bruto" in c for c in fila_norm):
            r_vhdr = i
            for j, c in enumerate(fila_norm):
                if (c in ("pib", "pbi") or "producto interno bruto" in c) and "pbi" not in cols_map:
                    cols_map["pbi"] = j
                elif "consumo privado" in c and "c_priv" not in cols_map:
                    cols_map["c_priv"] = j
                elif "consumo publico" in c and "c_pub" not in cols_map:
                    cols_map["c_pub"] = j
                elif "formacion bruta de capital fijo" in c and "fbkf" not in cols_map:
                    cols_map["fbkf"] = j
                elif "exportaciones" in c and "expo" not in cols_map:
                    cols_map["expo"] = j
                elif "importaciones" in c and "impo" not in cols_map:
                    cols_map["impo"] = j
            break
    if r_vhdr is not None and "pbi" in cols_map:
        filas_v, curr_yr = [], None
        for i in range(r_vhdr + 1, len(raw)):
            v_yr = raw.iloc[i, 0]
            if pd.notna(v_yr):
                m_yr = re.search(r"\b(19\d{2}|20\d{2})\b", str(v_yr).replace(".0", ""))
                if m_yr:
                    curr_yr = int(m_yr.group(1))
            q = _detectar_q(raw.iloc[i, 1]) if raw.shape[1] > 1 else None
            if curr_yr and q:
                item = {"fecha": pd.Timestamp(curr_yr, (q - 1) * 3 + 1, 1)}
                for k, c_j in cols_map.items():
                    item[k] = a_num_smart(pd.Series([raw.iloc[i, c_j]])).iloc[0]
                if pd.notna(item["pbi"]) and item["pbi"] > 10000:
                    filas_v.append(item)
        if len(filas_v) >= 8:
            return pd.DataFrame(filas_v).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True)
    return pd.DataFrame()

def _parse_cuadro6_fbkf(raw):
    """Extrae los rubros trimestrales de la FBKF desde el Cuadro 6 del INDEC para actualizar sus pesos automáticamente."""
    if raw.shape[0] < 10 or raw.shape[1] < 4:
        return pd.DataFrame()
    r_hdr, col_a_dt = _extraer_trimestres_horizontales(raw)
    if r_hdr is None:
        return pd.DataFrame()
    rows_map = {}
    for i in range(r_hdr + 1, min(r_hdr + 30, len(raw))):
        lbl = norm(raw.iloc[i, 1] if raw.shape[1] > 1 and pd.notna(raw.iloc[i, 1]) else raw.iloc[i, 0])
        if "formacion bruta de capital fijo" in lbl and "fbkf_tot" not in rows_map:
            rows_map["fbkf_tot"] = i
        elif lbl == "construcciones" and "construcciones" not in rows_map:
            rows_map["construcciones"] = i
        elif lbl.startswith("otras construcciones") and "otras_construcciones" not in rows_map:
            rows_map["otras_construcciones"] = i
        elif "maquinaria y equipo" in lbl and "maquinaria_equipo" not in rows_map:
            rows_map["maquinaria_equipo"] = i
        elif "equipo de transporte" in lbl and "equipo_transporte" not in rows_map:
            rows_map["equipo_transporte"] = i
        elif lbl.startswith("otros activos fijos") and "otros_activos" not in rows_map:
            rows_map["otros_activos"] = i
    if "fbkf_tot" not in rows_map or len(rows_map) < 4:
        return pd.DataFrame()
    filas = []
    for j, dt in sorted(col_a_dt.items(), key=lambda kv: kv[1]):
        item = {"fecha": dt}
        for k, r_i in rows_map.items():
            item[k] = a_num_smart(pd.Series([raw.iloc[r_i, j]])).iloc[0]
        if pd.notna(item["fbkf_tot"]) and item["fbkf_tot"] > 1000:
            filas.append(item)
    return pd.DataFrame(filas).drop_duplicates("fecha").sort_values("fecha").reset_index(drop=True) if filas else pd.DataFrame()

def _leer_oferta_demanda_xls(url, es_desest=False):
    try:
        r = SESSION.get(url, verify=False, timeout=25)
        if r.status_code != 200:
            return {}
        xls = pd.ExcelFile(io.BytesIO(r.content))
        hojas_map = {norm(s): s for s in xls.sheet_names}
        out = {}

        if not es_desest:
            if "cuadro 1" in hojas_map:
                out["const"] = _parse_hoja_og(pd.read_excel(xls, sheet_name=hojas_map["cuadro 1"], header=None))
            if "cuadro 8" in hojas_map:
                out["corr"] = _parse_hoja_og(pd.read_excel(xls, sheet_name=hojas_map["cuadro 8"], header=None))
            if "cuadro 6" in hojas_map:
                out["fbkf_det"] = _parse_cuadro6_fbkf(pd.read_excel(xls, sheet_name=hojas_map["cuadro 6"], header=None))
            if out.get("const", pd.DataFrame()).empty:
                for hn, s_real in hojas_map.items():
                    if hn not in {"indice", "notas", "portada"} and "corriente" not in hn and "implicito" not in hn and "var" not in hn:
                        d_try = _parse_hoja_og(pd.read_excel(xls, sheet_name=s_real, header=None))
                        if not d_try.empty:
                            out["const"] = d_try
                            break
        else:
            for hn, s_real in hojas_map.items():
                if hn in {"indice", "notas", "portada"} or "var" in hn:
                    continue
                d_try = _parse_hoja_og(pd.read_excel(xls, sheet_name=s_real, header=None))
                if not d_try.empty:
                    if "tendencia" in hn or "ciclo" in hn:
                        out["tend"] = d_try
                    elif "des" not in out:
                        out["des"] = d_try
        return out
    except Exception:
        return {}

@st.cache_data(ttl=TTL_TRIMESTRAL, show_spinner=False)
def cargar_pbi_completo():
    """Devuelve dict con PBI y componentes a precios constantes (2004), corrientes, desestacionalizado, tendencia y Cuadro 6 FBKF."""
    # Generar sufijos dinámicos según año actual y adyacentes para captar nuevas publicaciones automáticamente
    anios_s = [str(y)[2:] for y in [HOY.year + 1, HOY.year, HOY.year - 1]]
    sufijos = []
    for yy in anios_s:
        for mm in ["12", "09", "06", "03"]:
            sufijos.append(f"{mm}_{yy}")
    for s_fijo in ["12_26", "09_26", "06_26", "03_27"]:
        if s_fijo not in sufijos:
            sufijos.append(s_fijo)

    df_orig, df_corr, df_fbkf6 = pd.DataFrame(), pd.DataFrame(), pd.DataFrame()
    df_des, df_tend = pd.DataFrame(), pd.DataFrame()

    for suf in sufijos:
        if df_orig.empty:
            res_o = _leer_oferta_demanda_xls(f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_oferta_demanda_{suf}.xls", es_desest=False)
            df_orig = res_o.get("const", pd.DataFrame())
            df_corr = res_o.get("corr", pd.DataFrame())
            df_fbkf6 = res_o.get("fbkf_det", pd.DataFrame())
        if df_des.empty:
            res_d = _leer_oferta_demanda_xls(f"https://www.indec.gob.ar/ftp/cuadros/economia/sh_oferta_demanda_desest_{suf}.xls", es_desest=True)
            df_des = res_d.get("des", pd.DataFrame())
            df_tend = res_d.get("tend", pd.DataFrame())
        if not df_orig.empty and not df_des.empty:
            break

    return {
        "orig": df_orig,
        "corr": df_corr,
        "fbkf6": df_fbkf6,
        "des": df_des,
        "tend": df_tend,
    }

@st.cache_data(ttl=TTL_TRIMESTRAL, show_spinner=False)
def cargar_wb_indicador(codigo_ind):
    try:
        url = f"https://api.worldbank.org/v2/country/ARG/indicator/{codigo_ind}?format=json&per_page=40"
        r = SESSION.get(url, timeout=18)
        if r.status_code != 200:
            return pd.DataFrame()
        data = r.json()
        if not isinstance(data, list) or len(data) < 2 or not data[1]:
            return pd.DataFrame()
        filas = [{"anio": int(it["date"]), "valor": float(it["value"])} for it in data[1] if it.get("value") is not None]
        return pd.DataFrame(filas).sort_values("anio").reset_index(drop=True)
    except Exception:
        return pd.DataFrame()

@st.cache_data(ttl=TTL_MENSUAL, show_spinner=False)
def cargar_indice_mensual_indec(nombre_tipo):
    """Carga rápida por CSV oficial de infra.datos.gob.ar (0.05s) con respaldo en planillas del INDEC."""
    if nombre_tipo == "IPI":
        url_csv = "https://infra.datos.gob.ar/catalog/sspm/dataset/453/distribution/453.1/download/ipi-manufacturero.csv"
        c_o, c_d, c_t = "serie_original", "serie_desestacionalizada", "serie_tendencia_ciclo"
    else:
        url_csv = "https://infra.datos.gob.ar/catalog/sspm/dataset/33/distribution/33.2/download/indicador-sintetico-actividad-construccion-valores-mensuales-base-2004.csv"
        c_o, c_d, c_t = "isac_nivel_general", "isac_sin_estacionalidad", "isac_ciclo_tendencia"

    try:
        r = SESSION.get(url_csv, timeout=15)
        if r.status_code == 200:
            raw = pd.read_csv(io.StringIO(r.text))
            df = pd.DataFrame({
                "fecha": pd.to_datetime(raw.iloc[:, 0], errors="coerce"),
                "original": pd.to_numeric(raw.get(c_o), errors="coerce"),
                "desest": pd.to_numeric(raw.get(c_d), errors="coerce"),
                "tendencia": pd.to_numeric(raw.get(c_t), errors="coerce") if c_t in raw.columns else np.nan,
            }).dropna(subset=["fecha", "original"]).sort_values("fecha").reset_index(drop=True)
            if not df.empty:
                df["desest"] = df["desest"].fillna(df["original"])
                df["var_m_desest"] = df["desest"].pct_change(fill_method=None) * 100.0
                df["var_ia"] = df["original"].pct_change(12, fill_method=None) * 100.0
                return df
    except Exception:
        pass
    return pd.DataFrame()

@st.cache_data(ttl=TTL_TRIMESTRAL, show_spinner=False)
def cargar_eph_oficial():
    anios_s = [str(y)[2:] for y in [HOY.year + 1, HOY.year, HOY.year - 1]]
    urls_eph = []
    for yy in anios_s:
        for mm in ["12", "09", "06", "03"]:
            urls_eph.append(f"https://www.indec.gob.ar/ftp/cuadros/sociedad/cuadros_eph_informe_{mm}_{yy}.xls")
    for u_fijo in [
        "https://www.indec.gob.ar/ftp/cuadros/sociedad/cuadros_eph_informe_12_26.xls",
        "https://www.indec.gob.ar/ftp/cuadros/sociedad/cuadros_eph_informe_09_26.xls",
        "https://www.indec.gob.ar/ftp/cuadros/sociedad/cuadros_tasas_indicadores_eph_12_26.xls",
    ]:
        if u_fijo not in urls_eph:
            urls_eph.append(u_fijo)

    for u in urls_eph:
        try:
            r = SESSION.get(u, verify=False, timeout=20)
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
    return pd.DataFrame()

def _render_indice_mensual(df, titulo_ind, key_prefix):
    if df.empty:
        st.info(f"Los datos de {titulo_ind} no respondieron en esta consulta.")
        return
    df_f = df[(df["fecha"] >= f_ini) & (df["fecha"] <= f_fin_limite)].dropna(subset=["desest"])
    if df_f.empty:
        df_f = df.dropna(subset=["desest"]).tail(24)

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
        fig1 = estilizar_fig(fig1, titulo_y="% mensual", dec_hover=1, sufijo_y="%", fuente=f"INDEC ({titulo_ind})")
        fig1.update_layout(title=f"{titulo_ind} — Variación Mensual Desestacionalizada (%)")
        st.plotly_chart(fig1, use_container_width=True, key=f"{key_prefix}_bar")

    with col2:
        fig2 = go.Figure()
        fig2.add_trace(go.Scatter(x=df_f["fecha"], y=df_f["desest"], name="Desestacionalizada", line=dict(color=AZUL, width=2.5)))
        if "tendencia" in df_f.columns and df_f["tendencia"].notna().any():
            fig2.add_trace(go.Scatter(x=df_f["fecha"], y=df_f["tendencia"], name="Tendencia-Ciclo", line=dict(color=TERRACOTA, width=2.2, dash="dash")))
        fig2 = estilizar_fig(fig2, titulo_y="Índice (2004=100)", zoom_y=True, dec_hover=1, fuente=f"INDEC ({titulo_ind})")
        fig2.update_layout(title=f"{titulo_ind} — Nivel de Actividad (Base 2004 = 100)")
        st.plotly_chart(fig2, use_container_width=True, key=f"{key_prefix}_lin")

    st.markdown("---")
    col_b1, col_b2 = st.columns([1.4, 1.0])
    with col_b1:
        colores_ia = [VERDE if v >= 0 else TERRACOTA for v in df_f["var_ia"].fillna(0)]
        fig3 = go.Figure()
        fig3.add_trace(go.Bar(x=df_f["fecha"], y=df_f["var_ia"], name="Var. interanual (%)", marker_color=colores_ia))
        fig3.add_hline(y=0, line_color=GRIS, line_width=1)
        fig3 = estilizar_fig(fig3, titulo_y="% interanual", dec_hover=1, sufijo_y="%", fuente=f"INDEC ({titulo_ind})")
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
# 2. PRECARGA CONCURRENTE Y NAVEGACIÓN POR PESTAÑAS
# ------------------------------------------------------------------
with ThreadPoolExecutor(max_workers=10) as _ex:
    _futs = [
        _ex.submit(cargar_emae_oficial),
        _ex.submit(cargar_emae_sectores_oficial),
        _ex.submit(cargar_pbi_completo),
        _ex.submit(cargar_tc_mayorista),
        _ex.submit(cargar_ipc_general),
        _ex.submit(cargar_indice_mensual_indec, "IPI"),
        _ex.submit(cargar_ucii_industria),
        _ex.submit(cargar_ipi_sectores),
        _ex.submit(cargar_indice_mensual_indec, "ISAC"),
        _ex.submit(cargar_isac_insumos),
        _ex.submit(cargar_eph_oficial),
        _ex.submit(cargar_empleo_sipa_modalidad),
        _ex.submit(cargar_empleo_sipa_ramas),
        _ex.submit(cargar_empresas_oede),
        _ex.submit(cargar_salarios_indec_ripte),
        _ex.submit(cargar_salarios_oede),
    ]
    for _f in _futs:
        try:
            _f.result()
        except Exception:
            pass

tab_emae, tab_pbi, tab_ipi, tab_isac, tab_lab, tab_sal = st.tabs([
    "EMAE y Sectores",
    "PBI y Demanda Agregada",
    "Industria (IPI)",
    "Construcción (ISAC)",
    "Mercado Laboral y Empresas",
    "Salarios e Ingresos"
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
                fig_em = estilizar_fig(fig_em, titulo_y="% mensual", dec_hover=1, sufijo_y="%", fuente="INDEC (EMAE)")
                fig_em.update_layout(title="EMAE — Variación Mensual Desestacionalizada (%)")
                st.plotly_chart(fig_em, use_container_width=True)

            with col_e2:
                fig_en = go.Figure()
                fig_en.add_trace(go.Scatter(x=emae_f["fecha"], y=emae_f["desest"], name="Desestacionalizada", line=dict(color=AZUL, width=2.5)))
                if "tendencia" in emae_f.columns and emae_f["tendencia"].notna().any():
                    fig_en.add_trace(go.Scatter(x=emae_f["fecha"], y=emae_f["tendencia"], name="Tendencia-Ciclo", line=dict(color=TERRACOTA, width=2.2, dash="dash")))
                fig_en = estilizar_fig(fig_en, titulo_y="Índice (2004=100)", zoom_y=True, dec_hover=1, fuente="INDEC (EMAE)")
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
                fig_sec = estilizar_fig(fig_sec, titulo_x="Variación (%)", es_fecha=False, horizontal=True, dec_hover=1, sufijo_y="%", altura=590, fuente="INDEC (EMAE Sectores)")
                fig_sec.update_layout(title=f"Variación por Sector: {fmt_mes_es(mes_sel)} vs. {fmt_mes_es(mes_base)} (%)", showlegend=False)
                fig_sec.update_xaxes(range=[min(vmin - pad, -5), max(vmax + pad, 5)])
                st.plotly_chart(fig_sec, use_container_width=True)

# ==================== TAB 2: PBI Y DEMANDA AGREGADA ====================
with tab_pbi:
    pbi_pack = cargar_pbi_completo()
    df_orig = pbi_pack["orig"]
    df_corr = pbi_pack["corr"]
    df_fbkf6 = pbi_pack["fbkf6"]
    df_des = pbi_pack["des"]
    df_tend = pbi_pack["tend"]
    df_tc_d, _ = cargar_tc_mayorista()

    # Calcular TC promedio trimestral para valuación en Dólares (Com. A 3500)
    tc_q_df = pd.DataFrame(columns=["fecha", "tc_q"])
    if not df_tc_d.empty:
        dq = df_tc_d.copy()
        dq["fecha"] = dq["fecha"].dt.to_period("Q").dt.start_time
        tc_q_df = dq.groupby("fecha", as_index=False)["valor"].mean().rename(columns={"valor": "tc_q"})

    if df_orig.empty and df_des.empty:
        st.info("Las series de Oferta y Demanda Global del INDEC no respondieron en esta consulta.")
    else:
        df_p = df_orig[["fecha", "pbi"]].rename(columns={"pbi": "pbi_orig"}) if not df_orig.empty else pd.DataFrame(columns=["fecha", "pbi_orig"])
        if not df_des.empty and "pbi" in df_des.columns:
            df_p = pd.merge(df_p, df_des[["fecha", "pbi"]].rename(columns={"pbi": "pbi_desest"}), on="fecha", how="outer")
        if not df_tend.empty and "pbi" in df_tend.columns:
            df_p = pd.merge(df_p, df_tend[["fecha", "pbi"]].rename(columns={"pbi": "pbi_tend"}), on="fecha", how="outer")
        if not df_corr.empty and "pbi" in df_corr.columns:
            df_p = pd.merge(df_p, df_corr[["fecha", "pbi"]].rename(columns={"pbi": "pbi_corr"}), on="fecha", how="left")
        if not tc_q_df.empty and "pbi_corr" in df_p.columns:
            df_p = pd.merge(df_p, tc_q_df, on="fecha", how="left")
            df_p["pbi_usd_mm"] = (df_p["pbi_corr"] / df_p["tc_q"]) / 1000.0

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
        if p_f.empty:
            p_f = df_p.tail(12)

        if not p_f.empty:
            ult_p = p_f.iloc[-1]
            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Último trimestre oficial", ult_p["trimestre"])
            k2.metric("PBI Desest. (vs. trim. ant.)", f"{fmt_ar(ult_p.get('var_q_desest'), 1)}%")
            k3.metric("PBI Original (Var. i.a.)", f"{fmt_ar(ult_p.get('var_ia'), 1)}%")
            k4.metric("Tendencia-Ciclo (vs. trim. ant.)", f"{fmt_ar(ult_p.get('var_q_tend'), 1)}%")

            # Selector de valuación en Pesos o Dólares debajo de los KPIs del PBI
            opciones_val_pbi = ["Pesos constantes (base 2004)"]
            if "pbi_corr" in p_f.columns and p_f["pbi_corr"].notna().any():
                opciones_val_pbi.append("Pesos corrientes")
            if "pbi_usd_mm" in p_f.columns and p_f["pbi_usd_mm"].notna().any():
                opciones_val_pbi.append("Dólares (al TC oficial)")

            modo_pbi_mon = st.radio(
                "Expresar nivel del PBI en:",
                options=opciones_val_pbi,
                horizontal=True,
                key="pbi_moneda_sel"
            )

            col_p1, col_p2 = st.columns(2)
            with col_p1:
                fig_bar_pbi = go.Figure()
                if "var_q_desest" in p_f.columns:
                    fig_bar_pbi.add_trace(go.Bar(x=p_f["trimestre"], y=p_f["var_q_desest"], name="Trimestral desest. (%)", marker_color=AZUL))
                if "var_ia" in p_f.columns:
                    fig_bar_pbi.add_trace(go.Bar(x=p_f["trimestre"], y=p_f["var_ia"], name="Interanual (%)", marker_color=TERRACOTA))
                fig_bar_pbi.add_hline(y=0, line_color=GRIS, line_width=1)
                fig_bar_pbi = estilizar_fig(fig_bar_pbi, titulo_y="Variación %", es_fecha=False, dec_hover=1, sufijo_y="%", fuente="INDEC (Cuentas Nacionales)")
                fig_bar_pbi.update_layout(barmode="group", title="PBI Real — Variación Trimestral Desestacionalizada e Interanual (%)")
                fig_bar_pbi.update_xaxes(tickangle=-35)
                st.plotly_chart(fig_bar_pbi, use_container_width=True)

            with col_p2:
                fig_lin_pbi = go.Figure()
                if "Pesos corrientes" in modo_pbi_mon:
                    sub_pc = p_f.dropna(subset=["pbi_corr"])
                    fig_lin_pbi.add_trace(go.Scatter(x=sub_pc["trimestre"], y=sub_pc["pbi_corr"] / 1e6, name="PIB ($ corrientes anualiz.)", mode="lines+markers", line=dict(color=MARINO, width=2.5)))
                    fig_lin_pbi = estilizar_fig(fig_lin_pbi, titulo_y="Billones de $ corrientes", es_fecha=False, zoom_y=True, dec_hover=1, fuente="INDEC (Cuadro 8)")
                    fig_lin_pbi.update_layout(title="PIB a Precios Corrientes (Billones de $, tasa anualizada)")
                elif "Dólares" in modo_pbi_mon:
                    sub_pu = p_f.dropna(subset=["pbi_usd_mm"])
                    fig_lin_pbi.add_trace(go.Scatter(x=sub_pu["trimestre"], y=sub_pu["pbi_usd_mm"], name="PIB (Miles de mill. USD)", mode="lines+markers", line=dict(color=VERDE, width=2.6)))
                    fig_lin_pbi = estilizar_fig(fig_lin_pbi, titulo_y="Miles de mill. USD", es_fecha=False, zoom_y=True, dec_hover=1, fuente="INDEC y BCRA (Com. A 3500)")
                    fig_lin_pbi.update_layout(title="PIB Valuado en Dólares al TC Oficial (Miles de mill. USD, anualiz.)")
                else:
                    if "pbi_orig" in p_f.columns and p_f["pbi_orig"].notna().any():
                        fig_lin_pbi.add_trace(go.Scatter(x=p_f["trimestre"], y=p_f["pbi_orig"] / 1000.0, name="PIB Original", line=dict(color=MARINO, width=2.2)))
                    if "pbi_desest" in p_f.columns and p_f["pbi_desest"].notna().any():
                        fig_lin_pbi.add_trace(go.Scatter(x=p_f["trimestre"], y=p_f["pbi_desest"] / 1000.0, name="PIB Desestacionalizado", line=dict(color=VERDE, width=2.2, dash="dot")))
                    if "pbi_tend" in p_f.columns and p_f["pbi_tend"].notna().any():
                        lbl_t = "PIB Tendencia-Ciclo (suavizado)" if tend_estimada else "PIB Tendencia-Ciclo"
                        fig_lin_pbi.add_trace(go.Scatter(x=p_f["trimestre"], y=p_f["pbi_tend"] / 1000.0, name=lbl_t, line=dict(color=CELESTE, width=2.6)))
                    fig_lin_pbi = estilizar_fig(fig_lin_pbi, titulo_y="Miles de mill. $ (2004)", es_fecha=False, zoom_y=True, dec_hover=1, fuente="INDEC (Cuentas Nacionales)")
                    fig_lin_pbi.update_layout(title="PIB Real — Original, Desestacionalizado y Tendencia-Ciclo ($ de 2004)")
                fig_lin_pbi.update_xaxes(tickangle=-35)
                st.plotly_chart(fig_lin_pbi, use_container_width=True)

            # ==================== COMPONENTES DE LA DEMANDA AGREGADA Y OFERTA ====================
            if not df_orig.empty and {"c_priv", "c_pub", "fbkf", "expo", "impo"}.issubset(df_orig.columns):
                st.markdown("---")
                st.subheader("Componentes de la Demanda Agregada y Oferta")

                df_dem = df_orig.copy()
                df_dem["trimestre"] = df_dem["fecha"].apply(fmt_trim_es)
                pbi_lag4 = df_dem["pbi"].shift(4)
                for col_c in ["c_priv", "c_pub", "fbkf", "expo", "impo"]:
                    df_dem[f"{col_c}_ia"] = df_dem[col_c].pct_change(4, fill_method=None) * 100.0
                    df_dem[f"{col_c}_pct"] = (df_dem[col_c] / df_dem["pbi"]) * 100.0
                    signo = -1.0 if col_c == "impo" else 1.0
                    df_dem[f"{col_c}_inc"] = signo * ((df_dem[col_c] - df_dem[col_c].shift(4)) / pbi_lag4) * 100.0

                if not df_corr.empty:
                    corr_ren = df_corr[["fecha", "pbi", "c_priv", "c_pub", "fbkf", "expo", "impo"]].rename(
                        columns={c: f"{c}_corr" for c in ["pbi", "c_priv", "c_pub", "fbkf", "expo", "impo"]}
                    )
                    df_dem = pd.merge(df_dem, corr_ren, on="fecha", how="left")
                    if not tc_q_df.empty:
                        df_dem = pd.merge(df_dem, tc_q_df, on="fecha", how="left")
                        for col_c in ["pbi", "c_priv", "c_pub", "fbkf", "expo", "impo"]:
                            df_dem[f"{col_c}_usd"] = (df_dem[f"{col_c}_corr"] / df_dem["tc_q"]) / 1000.0

                df_dem_f = df_dem[(df_dem["fecha"] >= f_ini) & (df_dem["fecha"] <= f_fin_limite)].copy()
                if df_dem_f.empty:
                    df_dem_f = df_dem.tail(12).copy()

                if not df_dem_f.empty:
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
                        fig_cd = estilizar_fig(fig_cd, titulo_x="% interanual", es_fecha=False, horizontal=True, dec_hover=1, sufijo_y="%", altura=430, fuente="INDEC (Cuentas Nacionales)")
                        fig_cd.update_layout(title=f"Variación Interanual por Componente — {trim_sel} (%)", showlegend=False)
                        fig_cd.update_xaxes(range=[min(cmin - cpad, -3), max(cmax + cpad, 3)])
                        st.plotly_chart(fig_cd, use_container_width=True)

                    with col_d2:
                        inc_bar = pd.DataFrame({
                            "Componente": ["Consumo Privado", "Consumo Público", "Inversión (FBKF)", "Exportaciones", "Importaciones (−)"],
                            "Inc_PP": [fila_t["c_priv_inc"], fila_t["c_pub_inc"], fila_t["fbkf_inc"], fila_t["expo_inc"], fila_t["impo_inc"]],
                        }).dropna().sort_values("Inc_PP")
                        colores_inc = [AZUL if v >= 0 else TERRACOTA for v in inc_bar["Inc_PP"]]
                        fig_inc = go.Figure(go.Bar(
                            x=inc_bar["Inc_PP"],
                            y=inc_bar["Componente"],
                            orientation="h",
                            marker_color=colores_inc,
                            text=inc_bar["Inc_PP"].apply(lambda v: f"{'+' if v >= 0 else ''}{fmt_ar(v, 1)} pp"),
                            textposition="outside",
                            cliponaxis=False,
                            hovertemplate="<b>%{y}</b>: %{x:+.2f} puntos %<extra></extra>"
                        ))
                        fig_inc.add_vline(x=0, line_color=GRIS, line_width=1)
                        imin, imax = float(inc_bar["Inc_PP"].min()), float(inc_bar["Inc_PP"].max())
                        ipad = max((imax - imin) * 0.30, 1.5)
                        fig_inc = estilizar_fig(fig_inc, titulo_x="Puntos porcentuales (pp)", es_fecha=False, horizontal=True, dec_hover=2, sufijo_y=" pp", altura=430, fuente="INDEC (Cuentas Nacionales)")
                        fig_inc.update_layout(title=f"Incidencia en la Variación Interanual del PBI — {trim_sel} (pp)", showlegend=False)
                        fig_inc.update_xaxes(range=[min(imin - ipad, -1.5), max(imax + ipad, 1.5)])
                        st.plotly_chart(fig_inc, use_container_width=True)

                    # ==================== EVOLUCIÓN DE LOS COMPONENTES ====================
                    st.markdown("---")
                    st.subheader("Evolución de los Componentes")

                    opciones_comp = ["% del PBI", "Pesos constantes (base 2004)"]
                    if "fbkf_corr" in df_dem_f.columns and df_dem_f["fbkf_corr"].notna().any():
                        opciones_comp.append("Pesos corrientes")
                    if "fbkf_usd" in df_dem_f.columns and df_dem_f["fbkf_usd"].notna().any():
                        opciones_comp.append("Dólares (al TC oficial)")

                    modo_comp_u = st.radio(
                        "Seleccioná la unidad para visualizar los componentes:",
                        options=opciones_comp,
                        horizontal=True,
                        key="comp_unidad_sel"
                    )

                    def _serie_comp(col_base):
                        if modo_comp_u == "% del PBI":
                            return df_dem_f[f"{col_base}_pct"], "% del PBI", "%", "INDEC (Cuentas Nacionales)"
                        if modo_comp_u == "Pesos corrientes":
                            return df_dem_f[f"{col_base}_corr"] / 1e6, "Billones de $ corrientes", "", "INDEC (Cuadro 8)"
                        if "Dólares" in modo_comp_u:
                            return df_dem_f[f"{col_base}_usd"], "Miles de mill. USD", "", "INDEC y BCRA (Com. A 3500)"
                        return df_dem_f[col_base] / 1000.0, "Miles de mill. $ (2004)", "", "INDEC (Cuadro 1)"

                    # Calcular pesos dinámicos del Cuadro 6 de FBKF para el trimestre seleccionado (se actualiza solo en cada nuevo dato)
                    pesos_fbkf_map = {}
                    etq_trim_fbkf = trim_sel
                    if not df_fbkf6.empty:
                        df_f6 = df_fbkf6.copy()
                        df_f6["trimestre"] = df_f6["fecha"].apply(fmt_trim_es)
                        sub_f6 = df_f6[df_f6["trimestre"] == trim_sel]
                        if sub_f6.empty:
                            sub_f6 = df_f6.tail(1)
                            etq_trim_fbkf = sub_f6["trimestre"].iloc[0]
                        r6 = sub_f6.iloc[0]
                        tot6 = float(r6["fbkf_tot"]) if pd.notna(r6.get("fbkf_tot")) and r6["fbkf_tot"] > 0 else None
                        if tot6:
                            for k6, nom6 in [
                                ("maquinaria_equipo", "Maquinaria y equipo"),
                                ("construcciones", "Construcciones"),
                                ("equipo_transporte", "Equipo de transporte"),
                                ("otras_construcciones", "Otras construcciones"),
                                ("otros_activos", "Otros activos fijos"),
                            ]:
                                if k6 in r6 and pd.notna(r6[k6]):
                                    pesos_fbkf_map[nom6] = f"{fmt_ar(float(r6[k6]) / tot6 * 100.0, 1)}%"

                    col_m1, col_m2 = st.columns(2)
                    with col_m1:
                        y_fbkf, lbl_y, suf_y, fte_y = _serie_comp("fbkf")
                        fig_fbkf = go.Figure(go.Scatter(x=df_dem_f["trimestre"], y=y_fbkf, name="Inversión (FBKF)", mode="lines+markers", line=dict(color=VERDE, width=2.5)))
                        fig_fbkf = estilizar_fig(fig_fbkf, titulo_y=lbl_y, es_fecha=False, zoom_y=True, dec_hover=1, sufijo_y=suf_y, fuente=fte_y)
                        fig_fbkf.update_layout(title=f"Inversión — FBKF ({modo_comp_u})")
                        fig_fbkf.update_xaxes(tickangle=-35)
                        st.plotly_chart(fig_fbkf, use_container_width=True)

                        st.markdown(f"**Componentes de la FBKF (INDEC — Cuadro 6, {etq_trim_fbkf})**")
                        rubros_fbkf_base = [
                            ("Maquinaria y equipo", "Bienes de capital nacionales e importados"),
                            ("Construcciones", "Viviendas residenciales y obras no residenciales"),
                            ("Equipo de transporte", "Vehículos de carga y transporte (nac. e imp.)"),
                            ("Otras construcciones", "Cuenta propia, agro y pozos petroleros"),
                            ("Otros activos fijos", "I+D, recursos biológicos y exploración minera"),
                        ]
                        if pesos_fbkf_map:
                            df_comp_fbkf = pd.DataFrame({
                                "Rubro FBKF": [r[0] for r in rubros_fbkf_base],
                                f"Peso ({etq_trim_fbkf})": [pesos_fbkf_map.get(r[0], "—") for r in rubros_fbkf_base],
                                "Qué incluye": [r[1] for r in rubros_fbkf_base],
                            })
                        else:
                            df_comp_fbkf = pd.DataFrame({
                                "Rubro FBKF": [r[0] for r in rubros_fbkf_base],
                                "Qué incluye": [r[1] for r in rubros_fbkf_base],
                            })
                        st.dataframe(df_comp_fbkf, use_container_width=True, hide_index=True)

                    with col_m2:
                        y_cp, lbl_y, suf_y, fte_y = _serie_comp("c_priv")
                        fig_cp = go.Figure(go.Scatter(x=df_dem_f["trimestre"], y=y_cp, name="Consumo Privado", mode="lines+markers", line=dict(color=AZUL, width=2.5)))
                        fig_cp = estilizar_fig(fig_cp, titulo_y=lbl_y, es_fecha=False, zoom_y=True, dec_hover=1, sufijo_y=suf_y, fuente=fte_y)
                        fig_cp.update_layout(title=f"Consumo Privado ({modo_comp_u})")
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
                            "Qué incluye": [
                                "Alimentos, bebidas, indumentaria y combustibles",
                                "Electrodomésticos, vehículos y equipamiento del hogar",
                                "Alquileres efectivos, alquileres imputados y servicios básicos",
                                "Transporte, salud, educación, gastronomía y turismo",
                                "Impuestos, compra de vivienda nueva (va a FBKF) y ahorro"
                            ]
                        })
                        st.dataframe(df_comp_cp, use_container_width=True, hide_index=True)

                    col_m3, col_m4 = st.columns(2)
                    with col_m3:
                        y_g, lbl_y, suf_y, fte_y = _serie_comp("c_pub")
                        fig_g = go.Figure(go.Scatter(x=df_dem_f["trimestre"], y=y_g, name="Consumo Público", mode="lines+markers", line=dict(color=OCRE, width=2.5)))
                        fig_g = estilizar_fig(fig_g, titulo_y=lbl_y, es_fecha=False, zoom_y=True, dec_hover=1, sufijo_y=suf_y, fuente=fte_y)
                        fig_g.update_layout(title=f"Consumo Público ({modo_comp_u})")
                        fig_g.update_xaxes(tickangle=-35)
                        st.plotly_chart(fig_g, use_container_width=True)

                        st.markdown("**Componentes del Consumo Público (SCN / INDEC)**")
                        df_comp_pub = pd.DataFrame({
                            "Categoría": [
                                "Remuneraciones estatales",
                                "Bienes y servicios corrientes",
                                "Servicios públicos individuales",
                                "Servicios públicos colectivos",
                                "Exclusiones clave"
                            ],
                            "Qué incluye": [
                                "Salarios de administración pública, docentes, médicos y fuerzas",
                                "Insumos médicos, mantenimiento, energía y papelería del Estado",
                                "Educación y salud pública provistas gratuitamente a los hogares",
                                "Defensa nacional, seguridad interior, justicia y administración",
                                "Jubilaciones, planes y subsidios (son transferencias) y obra pública (FBKF)"
                            ]
                        })
                        st.dataframe(df_comp_pub, use_container_width=True, hide_index=True)

                    with col_m4:
                        y_ex, lbl_y, suf_y, fte_y = _serie_comp("expo")
                        y_im, _, _, _ = _serie_comp("impo")
                        fig_xm = go.Figure()
                        fig_xm.add_trace(go.Scatter(x=df_dem_f["trimestre"], y=y_ex, name="Exportaciones", mode="lines+markers", line=dict(color=AZUL, width=2.4)))
                        fig_xm.add_trace(go.Scatter(x=df_dem_f["trimestre"], y=y_im, name="Importaciones", mode="lines+markers", line=dict(color=TERRACOTA, width=2.4)))
                        fig_xm = estilizar_fig(fig_xm, titulo_y=lbl_y, es_fecha=False, zoom_y=True, dec_hover=1, sufijo_y=suf_y, fuente=fte_y)
                        fig_xm.update_layout(title=f"Exportaciones e Importaciones ({modo_comp_u})")
                        fig_xm.update_xaxes(tickangle=-35)
                        st.plotly_chart(fig_xm, use_container_width=True)

                        st.markdown("**Comercio Exterior en Cuentas Nacionales (SCN / INDEC)**")
                        df_comp_xm = pd.DataFrame({
                            "Concepto": [
                                "Exportaciones (X)",
                                "Importaciones (M)",
                                "Servicios reales incluidos",
                                "Por qué M resta en el PIB",
                                "Exportaciones netas (X − M)"
                            ],
                            "Qué incluye": [
                                "Ventas externas de bienes (FOB) y servicios producidos en el país",
                                "Compras externas de bienes (valuadas FOB en SCN) y servicios",
                                "Turismo receptivo/emisivo, fletes, software y servicios empresariales",
                                "Porque los bienes importados ya están sumados dentro de C, G e I",
                                "Demanda externa neta que suma (+) o resta (−) al PIB"
                            ]
                        })
                        st.dataframe(df_comp_xm, use_container_width=True, hide_index=True)

        # Bloque histórico largo plazo: PIB y PIB per cápita en USD constantes de 2015 (Banco Mundial WDI)
        st.markdown("---")
        st.subheader("Perspectiva de Largo Plazo: PIB Total y per Cápita en Dólares Constantes (USD de 2015)")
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
                fig_wt = estilizar_fig(fig_wt, titulo_y="Miles de mill. USD (2015)", es_fecha=False, zoom_y=True, dec_hover=1, fuente="Banco Mundial (WDI)")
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
                fig_wpc = estilizar_fig(fig_wpc, titulo_y="USD por habitante (2015)", es_fecha=False, zoom_y=True, dec_hover=0, fuente="Banco Mundial (WDI)")
                fig_wpc.update_layout(title="PIB per Cápita de Argentina (USD constantes de 2015)")
                fig_wpc.update_xaxes(tickangle=-35)
                st.plotly_chart(fig_wpc, use_container_width=True)
            else:
                st.info("No respondió la serie de PIB per cápita en USD constantes del Banco Mundial.")

# ==================== TAB 3: INDUSTRIA (IPI + CAPACIDAD INSTALADA + RAMAS) ====================
with tab_ipi:
    df_ipi = cargar_indice_mensual_indec("IPI")
    _render_indice_mensual(df_ipi, "IPI Manufacturero", "ipi")

    # --- Bloque adicional 1: Utilización de la Capacidad Instalada en la Industria (UCII) ---
    df_ucii = cargar_ucii_industria()
    if not df_ucii.empty:
        st.markdown("---")
        st.subheader("Utilización de la Capacidad Instalada en la Industria (UCII — INDEC)")
        uc_f = df_ucii[(df_ucii["fecha"] >= f_ini) & (df_ucii["fecha"] <= f_fin_limite)].copy()
        if uc_f.empty:
            uc_f = df_ucii.tail(24).copy()

        meses_uc = uc_f["fecha"].tolist()[::-1]
        mes_uc_sel = st.selectbox("Mes de referencia para Capacidad Instalada por bloque:", options=meses_uc, format_func=fmt_mes_es, key="ucii_mes_sel")
        fila_uc = uc_f[uc_f["fecha"] == mes_uc_sel].iloc[0]
        bloques_uc = [c for c in uc_f.columns if c not in ("fecha", "Nivel General")]
        serie_bloq = pd.Series({b: fila_uc[b] for b in bloques_uc if pd.notna(fila_uc.get(b))}).sort_values()

        u1, u2, u3 = st.columns(3)
        u1.metric(f"Capacidad Instalada General ({fmt_mes_es(mes_uc_sel)})", f"{fmt_ar(fila_uc['Nivel General'], 1)}%")
        if not serie_bloq.empty:
            u2.metric(f"Mayor uso ({serie_bloq.index[-1]})", f"{fmt_ar(serie_bloq.iloc[-1], 1)}%")
            u3.metric(f"Menor uso ({serie_bloq.index[0]})", f"{fmt_ar(serie_bloq.iloc[0], 1)}%")

        col_u1, col_u2 = st.columns([1.05, 1.35])
        with col_u1:
            fig_ug = go.Figure(go.Scatter(
                x=uc_f["fecha"], y=uc_f["Nivel General"],
                name="UCII Nivel General (%)", mode="lines+markers",
                line=dict(color=MARINO, width=2.5), fill="tozeroy", fillcolor="rgba(29,53,87,0.09)"
            ))
            fig_ug = estilizar_fig(fig_ug, titulo_y="% de capacidad", zoom_y=True, dec_hover=1, sufijo_y="%", altura=470, fuente="INDEC (UCII)")
            fig_ug.update_layout(title="Evolución de la Capacidad Instalada Industrial (%)")
            st.plotly_chart(fig_ug, use_container_width=True)

        with col_u2:
            if not serie_bloq.empty:
                ng_uc = float(fila_uc["Nivel General"])
                fig_ub = go.Figure(go.Bar(
                    x=serie_bloq.values, y=serie_bloq.index.tolist(), orientation="h",
                    marker_color=[VERDE if v >= ng_uc else AZUL for v in serie_bloq.values],
                    text=[f"{fmt_ar(v, 1)}%" for v in serie_bloq.values],
                    textposition="outside", cliponaxis=False,
                    hovertemplate="<b>%{y}</b>: %{x:.1f}%<extra></extra>"
                ))
                fig_ub.add_vline(
                    x=ng_uc, line_dash="dash", line_color=TERRACOTA, line_width=2,
                    annotation_text=f"Nivel General ({fmt_ar(ng_uc, 1)}%)",
                    annotation_position="top right",
                    annotation_font=dict(color=TERRACOTA, size=11)
                )
                fig_ub = estilizar_fig(fig_ub, titulo_x="% de utilización", es_fecha=False, horizontal=True, dec_hover=1, sufijo_y="%", altura=470, fuente="INDEC (UCII)")
                fig_ub.update_layout(title=f"Capacidad Instalada por Bloque Industrial — {fmt_mes_es(mes_uc_sel)}", showlegend=False)
                fig_ub.update_xaxes(range=[0, 108])
                st.plotly_chart(fig_ub, use_container_width=True)

    # --- Bloque adicional 2: Ranking de Ramas Manufactureras del IPI ---
    df_ipi_sec = cargar_ipi_sectores()
    if not df_ipi_sec.empty:
        st.markdown("---")
        st.subheader("Desempeño por Ramas Manufactureras (16 Divisiones del IPI — Variación Interanual)")
        cols_ramas = [c for c in df_ipi_sec.columns if c != "fecha"]
        ipi_ia = df_ipi_sec.set_index("fecha")[cols_ramas].pct_change(12, fill_method=None) * 100.0
        ipi_ia_f = ipi_ia[(ipi_ia.index >= f_ini) & (ipi_ia.index <= f_fin_limite)].dropna(how="all")
        if ipi_ia_f.empty:
            ipi_ia_f = ipi_ia.dropna(how="all").tail(12)

        if not ipi_ia_f.empty:
            mes_ipi_r = st.selectbox("Mes para ranking de ramas industriales:", options=ipi_ia_f.index[::-1], format_func=fmt_mes_es, key="ipi_rama_mes")
            s_ram = ipi_ia_f.loc[mes_ipi_r].dropna().sort_values()
            fig_ir = go.Figure(go.Bar(
                x=s_ram.values, y=s_ram.index.tolist(), orientation="h",
                marker_color=[VERDE if v >= 0 else TERRACOTA for v in s_ram.values],
                text=[f"{fmt_ar(v, 1)}%" for v in s_ram.values],
                textposition="outside", cliponaxis=False,
                hovertemplate="<b>%{y}</b>: %{x:.1f}% i.a.<extra></extra>"
            ))
            fig_ir.add_vline(x=0, line_color=GRIS, line_width=1)
            rmin, rmax = float(s_ram.min()), float(s_ram.max())
            rpad = max((rmax - rmin) * 0.20, 4.0)
            fig_ir = estilizar_fig(fig_ir, titulo_x="Variación interanual (%)", es_fecha=False, horizontal=True, dec_hover=1, sufijo_y="%", altura=540, fuente="INDEC (IPI Divisiones)")
            fig_ir.update_layout(title=f"Variación Interanual por División Industrial — {fmt_mes_es(mes_ipi_r)} (%)", showlegend=False)
            fig_ir.update_xaxes(range=[min(rmin - rpad, -5), max(rmax + rpad, 5)])
            st.plotly_chart(fig_ir, use_container_width=True)

# ==================== TAB 4: CONSTRUCCIÓN (ISAC + INSUMOS + EMPLEO SECTORIAL) ====================
with tab_isac:
    df_isac = cargar_indice_mensual_indec("ISAC")
    _render_indice_mensual(df_isac, "ISAC (Construcción)", "isac")

    df_ins_c = cargar_isac_insumos()
    df_ramas_sipa = cargar_empleo_sipa_ramas()

    if not df_ins_c.empty or (not df_ramas_sipa.empty and "Construcción" in df_ramas_sipa.columns):
        st.markdown("---")
        st.subheader("Insumos de la Construcción y Puestos de Trabajo Formales del Sector")

        col_c1, col_c2 = st.columns([1.25, 1.0])
        with col_c1:
            if not df_ins_c.empty:
                cols_ic = [c for c in df_ins_c.columns if c != "fecha"]
                ins_ia = df_ins_c.set_index("fecha")[cols_ic].pct_change(12, fill_method=None) * 100.0
                ins_ia_f = ins_ia[(ins_ia.index >= f_ini) & (ins_ia.index <= f_fin_limite)].dropna(how="all")
                if ins_ia_f.empty:
                    ins_ia_f = ins_ia.dropna(how="all").tail(12)
                if not ins_ia_f.empty:
                    mes_ic = st.selectbox("Mes para variación de insumos:", options=ins_ia_f.index[::-1], format_func=fmt_mes_es, key="isac_ins_mes")
                    s_ic = ins_ia_f.loc[mes_ic].dropna().sort_values()
                    fig_ic = go.Figure(go.Bar(
                        x=s_ic.values, y=s_ic.index.tolist(), orientation="h",
                        marker_color=[AZUL if v >= 0 else TERRACOTA for v in s_ic.values],
                        text=[f"{fmt_ar(v, 1)}%" for v in s_ic.values],
                        textposition="outside", cliponaxis=False,
                        hovertemplate="<b>%{y}</b>: %{x:.1f}% i.a.<extra></extra>"
                    ))
                    fig_ic.add_vline(x=0, line_color=GRIS, line_width=1)
                    ic_min, ic_max = float(s_ic.min()), float(s_ic.max())
                    ic_pad = max((ic_max - ic_min) * 0.22, 4.0)
                    fig_ic = estilizar_fig(fig_ic, titulo_x="Variación interanual (%)", es_fecha=False, horizontal=True, dec_hover=1, sufijo_y="%", altura=480, fuente="INDEC (ISAC Insumos)")
                    fig_ic.update_layout(title=f"Despachos de Insumos al Mercado Interno — {fmt_mes_es(mes_ic)} (% i.a.)", showlegend=False)
                    fig_ic.update_xaxes(range=[min(ic_min - ic_pad, -5), max(ic_max + ic_pad, 5)])
                    st.plotly_chart(fig_ic, use_container_width=True)

        with col_c2:
            if not df_ramas_sipa.empty and "Construcción" in df_ramas_sipa.columns:
                emp_c = df_ramas_sipa[["fecha", "Construcción"]].dropna().copy()
                emp_c["var_ia"] = emp_c["Construcción"].pct_change(12, fill_method=None) * 100.0
                emp_c["var_m"] = emp_c["Construcción"].pct_change(1, fill_method=None) * 100.0
                ec_f = emp_c[(emp_c["fecha"] >= f_ini) & (emp_c["fecha"] <= f_fin_limite)]
                if ec_f.empty:
                    ec_f = emp_c.tail(24)
                u_ec = ec_f.iloc[-1]
                st.metric(
                    f"Asalariados Registrados Construcción ({fmt_mes_es(u_ec['fecha'])})",
                    f"{fmt_ar(u_ec['Construcción'], 1)} mil puestos",
                    delta=f"{fmt_ar(u_ec['var_m'], 1)}% m/m  |  {fmt_ar(u_ec['var_ia'], 1)}% i.a.",
                    delta_color="off"
                )
                fig_ec = go.Figure(go.Scatter(
                    x=ec_f["fecha"], y=ec_f["Construcción"],
                    name="Empleo Construcción (miles)", mode="lines+markers",
                    line=dict(color=OCRE, width=2.5), fill="tozeroy", fillcolor="rgba(217,119,36,0.10)"
                ))
                fig_ec = estilizar_fig(fig_ec, titulo_y="Miles de trabajadores (desest.)", zoom_y=True, dec_hover=1, altura=400, fuente="Sec. de Trabajo (SIPA)")
                fig_ec.update_layout(title="Empleo Privado Formal en la Construcción (Miles, desest.)")
                st.plotly_chart(fig_ec, use_container_width=True)

# ==================== TAB 5: MERCADO LABORAL Y EMPRESAS ====================
with tab_lab:
    # --- 1. EPH (Tasas Trimestrales INDEC) ---
    st.subheader("1. Tasas del Mercado de Trabajo (EPH — INDEC, 31 Aglomerados Urbanos)")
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
            fig_act = go.Figure()
            if "actividad" in eph_f.columns:
                fig_act.add_trace(go.Scatter(
                    x=eph_f["trimestre"], y=eph_f["actividad"],
                    mode="lines+markers", name="Tasa de Actividad (%)",
                    line=dict(color=AZUL, width=2.6),
                    fill="tozeroy", fillcolor="rgba(43,108,176,0.08)"
                ))
            fig_act = estilizar_fig(fig_act, titulo_y="% población total", es_fecha=False, zoom_y=True, dec_hover=1, sufijo_y="%", fuente="INDEC (EPH)")
            fig_act.update_layout(title="Tasa de Actividad (% de la Población)", showlegend=False)
            fig_act.update_xaxes(tickangle=-35)
            st.plotly_chart(fig_act, use_container_width=True)

        with r1c2:
            fig_emp_t = go.Figure()
            if "empleo" in eph_f.columns:
                fig_emp_t.add_trace(go.Scatter(
                    x=eph_f["trimestre"], y=eph_f["empleo"],
                    mode="lines+markers", name="Tasa de Empleo (%)",
                    line=dict(color=VERDE, width=2.6),
                    fill="tozeroy", fillcolor="rgba(42,157,143,0.08)"
                ))
            fig_emp_t = estilizar_fig(fig_emp_t, titulo_y="% población total", es_fecha=False, zoom_y=True, dec_hover=1, sufijo_y="%", fuente="INDEC (EPH)")
            fig_emp_t.update_layout(title="Tasa de Empleo (% de la Población)", showlegend=False)
            fig_emp_t.update_xaxes(tickangle=-35)
            st.plotly_chart(fig_emp_t, use_container_width=True)

        fig_des = go.Figure()
        fig_des.add_trace(go.Bar(x=eph_f["trimestre"], y=eph_f["desocupacion"], name="Desocupación (%)", marker_color=TERRACOTA))
        if "subocupacion" in eph_f.columns and eph_f["subocupacion"].notna().any():
            fig_des.add_trace(go.Bar(x=eph_f["trimestre"], y=eph_f["subocupacion"], name="Subocupación (%)", marker_color=MARINO))
        fig_des = estilizar_fig(fig_des, titulo_y="% de la PEA", es_fecha=False, dec_hover=1, sufijo_y="%", fuente="INDEC (EPH)")
        fig_des.update_layout(barmode="group", title="Tasas de Desocupación y Subocupación (% de la PEA)")
        fig_des.update_xaxes(tickangle=-35)
        st.plotly_chart(fig_des, use_container_width=True)

    # --- 2. Empleo Registrado SIPA: Privado, Público e Independientes ---
    st.markdown("---")
    st.subheader("2. Empleo Registrado en Argentina: Privado, Público e Independientes (SIPA)")
    df_sipa = cargar_empleo_sipa_modalidad()
    df_sipa_r = cargar_empleo_sipa_ramas()

    if df_sipa.empty:
        st.info("No se pudieron cargar las series mensuales de empleo registrado (SIPA).")
    else:
        sp_f = df_sipa[(df_sipa["fecha"] >= f_ini) & (df_sipa["fecha"] <= f_fin_limite)].copy()
        if sp_f.empty:
            sp_f = df_sipa.tail(24).copy()

        u_sp = sp_f.iloc[-1]
        i_sp = sp_f.iloc[0]
        indep_u = float(u_sp.get("independientes_monotributo_sin_estac", 0) + u_sp.get("independientes_autonomos_sin_estac", 0) + u_sp.get("independientes_monotributo_social_sin_estac", 0))
        indep_i = float(i_sp.get("independientes_monotributo_sin_estac", 0) + i_sp.get("independientes_autonomos_sin_estac", 0) + i_sp.get("independientes_monotributo_social_sin_estac", 0))

        s1, s2, s3, s4 = st.columns(4)
        s1.metric(
            f"Total Registrados ({fmt_mes_es(u_sp['fecha'])})",
            f"{fmt_ar(u_sp['total_sin_estac'] / 1000.0, 2)} M",
            delta=f"{fmt_ar(u_sp['total_sin_estac'] - i_sp['total_sin_estac'], 1)} mil en el rango"
        )
        s2.metric(
            "Asalariados Privados",
            f"{fmt_ar(u_sp['asalariados_priv_sin_estac'] / 1000.0, 2)} M",
            delta=f"{fmt_ar(u_sp['asalariados_priv_sin_estac'] - i_sp['asalariados_priv_sin_estac'], 1)} mil en el rango"
        )
        s3.metric(
            "Asalariados Públicos",
            f"{fmt_ar(u_sp['asalariados_pub_sin_estac'] / 1000.0, 2)} M",
            delta=f"{fmt_ar(u_sp['asalariados_pub_sin_estac'] - i_sp['asalariados_pub_sin_estac'], 1)} mil en el rango"
        )
        s4.metric(
            "Independientes (Monotrib. + Autón.)",
            f"{fmt_ar(indep_u / 1000.0, 2)} M",
            delta=f"{fmt_ar(indep_u - indep_i, 1)} mil en el rango"
        )

        # Tres gráficos de barras verticales independientes: Privado, Público y Monotributo
        b_col1, b_col2, b_col3 = st.columns(3)
        for col_w, col_df, tit_b, col_bar in [
            (b_col1, "asalariados_priv_sin_estac", "Asalariados Privados (Miles)", AZUL),
            (b_col2, "asalariados_pub_sin_estac", "Asalariados Públicos (Miles)", TERRACOTA),
            (b_col3, "independientes_monotributo_sin_estac", "Monotributistas (Miles)", VERDE),
        ]:
            with col_w:
                s_vals = sp_f[col_df].dropna()
                fig_bv = go.Figure(go.Bar(
                    x=sp_f["fecha"], y=sp_f[col_df],
                    name=tit_b, marker_color=col_bar
                ))
                fig_bv = estilizar_fig(fig_bv, titulo_y="Miles de puestos", dec_hover=1, altura=360, fuente="Sec. de Trabajo (SIPA)")
                fig_bv.update_layout(title=tit_b, showlegend=False)
                if not s_vals.empty:
                    vmin_b, vmax_b = float(s_vals.min()), float(s_vals.max())
                    pad_b = max((vmax_b - vmin_b) * 0.25, vmax_b * 0.015)
                    fig_bv.update_yaxes(range=[max(0, vmin_b - pad_b), vmax_b + pad_b])
                st.plotly_chart(fig_bv, use_container_width=True)

        # Variación neta de puestos en el rango seleccionado por modalidad + ramas
        col_sp1, col_sp2 = st.columns([1.05, 1.25])
        with col_sp1:
            mods = [
                ("Asalariados Privados", float(u_sp["asalariados_priv_sin_estac"] - i_sp["asalariados_priv_sin_estac"])),
                ("Asalariados Públicos", float(u_sp["asalariados_pub_sin_estac"] - i_sp["asalariados_pub_sin_estac"])),
                ("Monotributistas", float(u_sp["independientes_monotributo_sin_estac"] - i_sp["independientes_monotributo_sin_estac"])),
                ("Autónomos", float(u_sp["independientes_autonomos_sin_estac"] - i_sp["independientes_autonomos_sin_estac"])),
                ("Casas Particulares", float(u_sp["asalariados_casas_particulares_sin_estac"] - i_sp["asalariados_casas_particulares_sin_estac"])),
                ("Monotributo Social", float(u_sp["independientes_monotributo_social_sin_estac"] - i_sp["independientes_monotributo_social_sin_estac"])),
            ]
            df_mod_v = pd.DataFrame(mods, columns=["Modalidad", "Cambio_Miles"]).sort_values("Cambio_Miles")
            fig_mv = go.Figure(go.Bar(
                x=df_mod_v["Cambio_Miles"], y=df_mod_v["Modalidad"], orientation="h",
                marker_color=[VERDE if v >= 0 else TERRACOTA for v in df_mod_v["Cambio_Miles"]],
                text=df_mod_v["Cambio_Miles"].apply(lambda v: f"{'+' if v >= 0 else ''}{fmt_ar(v, 1)} mil"),
                textposition="outside", cliponaxis=False,
                hovertemplate="<b>%{y}</b>: %{x:+.1f} mil puestos<extra></extra>"
            ))
            fig_mv.add_vline(x=0, line_color=GRIS, line_width=1)
            vmin_m, vmax_m = float(df_mod_v["Cambio_Miles"].min()), float(df_mod_v["Cambio_Miles"].max())
            mpad = max((vmax_m - vmin_m) * 0.30, 15.0)
            fig_mv = estilizar_fig(fig_mv, titulo_x="Miles de puestos", es_fecha=False, horizontal=True, dec_hover=1, altura=490, fuente="Sec. de Trabajo (SIPA)")
            fig_mv.update_layout(title=f"Creación / Pérdida Neta ({fmt_mes_es(i_sp['fecha'])} – {fmt_mes_es(u_sp['fecha'])})", showlegend=False)
            fig_mv.update_xaxes(range=[min(vmin_m - mpad, -20), max(vmax_m + mpad, 20)])
            st.plotly_chart(fig_mv, use_container_width=True)

        with col_sp2:
            if not df_sipa_r.empty:
                ramas_cols = [c for c in df_sipa_r.columns if c not in ("fecha", "Total Privado")]
                u_sr = df_sipa_r.iloc[-1]
                s_ramas = pd.Series({c: u_sr[c] for c in ramas_cols if pd.notna(u_sr.get(c))}).sort_values()
                fig_sr = go.Figure(go.Bar(
                    x=s_ramas.values, y=s_ramas.index.tolist(), orientation="h",
                    marker_color=MARINO,
                    text=[f"{fmt_ar(v, 1)} mil" for v in s_ramas.values],
                    textposition="outside", cliponaxis=False,
                    hovertemplate="<b>%{y}</b>: %{x:,.1f} mil trabajadores<extra></extra>"
                ))
                fig_sr = estilizar_fig(fig_sr, titulo_x="Miles de asalariados registrados", es_fecha=False, horizontal=True, dec_hover=1, altura=490, fuente="Sec. de Trabajo (SIPA)")
                fig_sr.update_layout(title=f"Empleo Privado Formal por Sector — {fmt_mes_es(u_sr['fecha'])} (Miles)", showlegend=False)
                fig_sr.update_xaxes(range=[0, float(s_ramas.max()) * 1.26])
                st.plotly_chart(fig_sr, use_container_width=True)

        with st.expander("¿Qué significa cada modalidad del SIPA? (Autónomos, Monotributo, Casas Particulares y Monotributo Social)"):
            st.markdown(
                "Estos datos surgen de las declaraciones juradas mensuales del **SIPA (Sistema Integrado Previsional Argentino — ARCA / Secretaría de Trabajo)**:\n"
                "- **Monotributistas:** Trabajadores independientes en el *Régimen Simplificado* (pequeños contribuyentes con tope de facturación anual; pagan una cuota fija mensual que integra impuestos, jubilación y obra social).\n"
                "- **Autónomos:** Trabajadores independientes en el *Régimen General* (Responsables Inscriptos: profesionales, directores de sociedades o comercios que superan los topes del Monotributo y liquidan IVA, Ganancias y aportes previsionales aparte).\n"
                "- **Casas Particulares:** Personal doméstico registrado (limpieza, cuidado de personas, jardinería) bajo el régimen especial de la Ley 26.844.\n"
                "- **Monotributo Social:** Régimen subsidiado por el Estado destinado a emprendedores de la economía social o trabajadores de bajos ingresos en situación de vulnerabilidad."
            )

    # --- 3. Empresas Empleadoras en Argentina: Aperturas, Cierres y Total Activas (OEDE / ARCA) ---
    st.markdown("---")
    st.subheader("3. Empresas Empleadoras en Argentina — Aperturas, Cierres y Stock Activo (OEDE / ARCA)")
    emp_pack = cargar_empresas_oede()
    df_emp = emp_pack["original"] if not emp_pack["original"].empty else emp_pack["desest"]

    if df_emp.empty:
        st.info("No se pudieron cargar los datos de demografía empresarial del OEDE en esta consulta.")
    else:
        df_emp = df_emp.copy()
        df_emp["trimestre"] = df_emp["fecha"].apply(fmt_trim_es)
        emp_f = df_emp[(df_emp["fecha"] >= f_ini) & (df_emp["fecha"] <= f_fin_limite)].copy()
        if len(emp_f) < 3:
            emp_f = df_emp.tail(16).copy()

        u_em = emp_f.iloc[-1]
        i_em = emp_f.iloc[0]
        diff_emp = float(u_em["empresas_activas"] - i_em["empresas_activas"])

        em1, em2, em3, em4 = st.columns(4)
        em1.metric(
            f"Empresas Activas ({u_em['trimestre']})",
            f"{fmt_ar(u_em['empresas_activas'], 0)}",
            delta=f"{fmt_ar(diff_emp, 0)} vs. {i_em['trimestre']}"
        )
        em2.metric("Empresas Abiertas (Aperturas trim.)", f"+{fmt_ar(u_em['aperturas'], 0)}")
        em3.metric("Empresas Cerradas (Cierres trim.)", f"−{fmt_ar(u_em['cierres'], 0)}")
        em4.metric("Saldo Neto del Trimestre", f"{'+' if u_em['cambio_neto'] >= 0 else ''}{fmt_ar(u_em['cambio_neto'], 0)} empresas")

        col_em1, col_em2 = st.columns(2)
        with col_em1:
            fig_ea = go.Figure(go.Scatter(
                x=emp_f["trimestre"], y=emp_f["empresas_activas"],
                name="Empresas empleadoras activas", mode="lines+markers",
                line=dict(color=MARINO, width=2.6), fill="tozeroy", fillcolor="rgba(29,53,87,0.08)"
            ))
            fig_ea = estilizar_fig(fig_ea, titulo_y="Cantidad de empresas", es_fecha=False, zoom_y=True, dec_hover=0, fuente="OEDE — Sec. de Trabajo / ARCA (Serie original)")
            fig_ea.update_layout(title="Total de Empresas Empleadoras Activas en Argentina")
            fig_ea.update_xaxes(tickangle=-35)
            st.plotly_chart(fig_ea, use_container_width=True)

        with col_em2:
            fig_ef = go.Figure()
            fig_ef.add_trace(go.Bar(x=emp_f["trimestre"], y=emp_f["aperturas"], name="Aperturas (Nuevas)", marker_color=VERDE))
            fig_ef.add_trace(go.Bar(x=emp_f["trimestre"], y=-emp_f["cierres"], name="Cierres (Bajas)", marker_color=TERRACOTA))
            fig_ef.add_trace(go.Scatter(
                x=emp_f["trimestre"], y=emp_f["cambio_neto"],
                name="Cambio Neto", mode="lines+markers", line=dict(color=MARINO, width=2.6)
            ))
            fig_ef.add_hline(y=0, line_color=GRIS, line_width=1)
            fig_ef = estilizar_fig(fig_ef, titulo_y="Empresas por trimestre", es_fecha=False, dec_hover=0, fuente="OEDE — Sec. de Trabajo / ARCA (Serie original)")
            fig_ef.update_layout(barmode="relative", title="Aperturas (+) vs. Cierres (−) y Saldo Neto de Empresas")
            fig_ef.update_xaxes(tickangle=-35)
            st.plotly_chart(fig_ef, use_container_width=True)

        st.caption(
            "Nota metodológica OEDE: Esta serie cuenta únicamente **empleadores del sector privado que declaran al menos 1 trabajador en relación de dependencia en el SIPA**. "
            "Si un comercio o pyme deja de tener empleados en blanco (por ejemplo, pasando a operar como monotributista o con colaboradores monotributistas), figura como baja del padrón de empleadores aunque el negocio siga abierto."
        )

# ==================== TAB 6: SALARIOS E INGRESOS ====================
with tab_sal:
    df_sal, df_rip = cargar_salarios_indec_ripte()
    oede_sal = cargar_salarios_oede()
    df_oede_res = oede_sal.get("resumen", pd.DataFrame())
    df_oede_sec = oede_sal.get("sectores", pd.DataFrame())
    df_ipc_ng, _ = cargar_ipc_general()
    df_tc_s, _ = cargar_tc_mayorista()

    tc_m_s = pd.DataFrame(columns=["fecha", "tc_m"])
    if not df_tc_s.empty:
        tc_m_s = df_tc_s.set_index("fecha")["valor"].resample("MS").mean().reset_index().rename(columns={"valor": "tc_m"})

    # --- 1. SALARIO PROMEDIO Y MEDIANA REGISTRADA + SECTORES MEJOR PAGOS (OEDE / SIPA) ---
    st.subheader("1. Salario Promedio Registrado del Sector Privado y Ranking por Sector (OEDE / SIPA)")
    if not df_oede_res.empty:
        os_df = df_oede_res.copy()
        if not tc_m_s.empty:
            os_df = pd.merge(os_df, tc_m_s, on="fecha", how="left")
            os_df["prom_usd"] = os_df["promedio_normal"] / os_df["tc_m"]
        os_f = os_df[(os_df["fecha"] >= f_ini) & (os_df["fecha"] <= f_fin_limite)].copy()
        if os_f.empty:
            os_f = os_df.tail(24).copy()

        u_os = os_f.iloc[-1]
        k_s1, k_s2, k_s3, k_s4 = st.columns(4)
        k_s1.metric("Último dato oficial (OEDE)", fmt_mes_es(u_os["fecha"]))
        k_s2.metric(
            "Salario Promedio Privado (sin aguinaldo)",
            f"${fmt_ar(u_os['promedio_normal'], 0)}",
            delta=f"Con aguinaldo/todo concepto: ${fmt_ar(u_os['promedio_total'], 0)}",
            delta_color="off"
        )
        k_s3.metric(
            "Salario Mediano Privado (50% cobra menos)",
            f"${fmt_ar(u_os['mediana_normal'], 0)}" if pd.notna(u_os.get("mediana_normal")) else "—",
            delta=f"Mediana / Promedio: {fmt_ar(u_os['mediana_normal'] / u_os['promedio_normal'] * 100.0, 1)}%" if pd.notna(u_os.get("mediana_normal")) else None,
            delta_color="off"
        )
        k_s4.metric(
            "Salario Promedio en USD Oficial",
            f"USD {fmt_ar(u_os['prom_usd'], 0)}" if pd.notna(u_os.get("prom_usd")) else "—"
        )

        col_os1, col_os2 = st.columns([1.05, 1.35])
        with col_os1:
            fig_pm = go.Figure()
            fig_pm.add_trace(go.Scatter(x=os_f["fecha"], y=os_f["promedio_normal"] / 1000.0, name="Salario Promedio (Miles $)", mode="lines+markers", line=dict(color=MARINO, width=2.6)))
            if "mediana_normal" in os_f.columns and os_f["mediana_normal"].notna().any():
                fig_pm.add_trace(go.Scatter(x=os_f["fecha"], y=os_f["mediana_normal"] / 1000.0, name="Salario Mediano (Miles $)", mode="lines+markers", line=dict(color=VERDE, width=2.4)))
            fig_pm = estilizar_fig(fig_pm, titulo_y="Miles de $ (normal y perm.)", zoom_y=True, dec_hover=1, altura=490, fuente="OEDE — Sec. de Trabajo (SIPA)")
            fig_pm.update_layout(title="Evolución del Salario Promedio vs. Mediano Privado (Miles $)")
            st.plotly_chart(fig_pm, use_container_width=True)

        with col_os2:
            if not df_oede_sec.empty:
                u_sec = df_oede_sec.iloc[-1]
                prom_tot_s = float(u_sec.get("Promedio Total Privado", np.nan))
                ramas_sal = [c for c in df_oede_sec.columns if c not in ("fecha", "Promedio Total Privado")]
                s_sal = pd.Series({c: u_sec[c] for c in ramas_sal if pd.notna(u_sec.get(c))}).sort_values()
                fig_rs = go.Figure(go.Bar(
                    x=s_sal.values / 1000.0, y=s_sal.index.tolist(), orientation="h",
                    marker_color=[VERDE if (pd.notna(prom_tot_s) and v >= prom_tot_s) else AZUL for v in s_sal.values],
                    text=[f"${fmt_ar(v / 1000.0, 0)} mil" for v in s_sal.values],
                    textposition="outside", cliponaxis=False,
                    hovertemplate="<b>%{y}</b>: $%{x:,.1f} mil<extra></extra>"
                ))
                if pd.notna(prom_tot_s):
                    fig_rs.add_vline(
                        x=prom_tot_s / 1000.0, line_dash="dash", line_color=TERRACOTA, line_width=2,
                        annotation_text=f"Promedio ({fmt_ar(prom_tot_s / 1000.0, 0)} mil)",
                        annotation_position="top right",
                        annotation_font=dict(color=TERRACOTA, size=11)
                    )
                fig_rs = estilizar_fig(fig_rs, titulo_x="Miles de pesos por mes (bruto, sin aguinaldo)", es_fecha=False, horizontal=True, dec_hover=0, altura=490, fuente="OEDE — Sec. de Trabajo (SIPA)")
                fig_rs.update_layout(title=f"¿Cuáles son los sectores mejor pagos? — {fmt_mes_es(u_sec['fecha'])}", showlegend=False)
                fig_rs.update_xaxes(range=[0, float(s_sal.max() / 1000.0) * 1.28])
                st.plotly_chart(fig_rs, use_container_width=True)
    else:
        st.info("No se pudieron cargar las remuneraciones promedio por sector (OEDE) en esta consulta.")

    # --- 2. PODER ADQUISITIVO DE LOS SALARIOS POR SECTOR (INDEC vs. IPC) ---
    st.markdown("---")
    st.subheader("2. Poder Adquisitivo de los Salarios por Sector (Índice de Salarios INDEC vs. IPC)")
    if df_sal.empty or df_ipc_ng.empty:
        st.info("No se pudieron cruzar los datos del Índice de Salarios del INDEC con el IPC en esta consulta.")
    else:
        df_sr = pd.merge(df_sal, df_ipc_ng[["fecha", "indice", "var_mensual"]], on="fecha", how="inner").dropna(subset=["general", "indice"])
        df_sr["sal_gen_m"] = df_sr["general"].pct_change(fill_method=None) * 100.0
        for col_s in ["general", "privado_reg", "publico", "no_registrado"]:
            df_sr[f"{col_s}_real"] = df_sr[col_s] / df_sr["indice"]
            df_sr[f"{col_s}_real_ia"] = df_sr[f"{col_s}_real"].pct_change(12, fill_method=None) * 100.0

        sr_f = df_sr[(df_sr["fecha"] >= f_ini) & (df_sr["fecha"] <= f_fin_limite)].copy()
        if len(sr_f) < 2:
            sr_f = df_sr.tail(24).copy()

        # Reescalar a Base 100 en el primer mes del rango seleccionado
        for col_s in ["general", "privado_reg", "publico", "no_registrado"]:
            base_v = float(sr_f[f"{col_s}_real"].dropna().iloc[0]) if sr_f[f"{col_s}_real"].notna().any() else 1.0
            sr_f[f"{col_s}_b100"] = (sr_f[f"{col_s}_real"] / base_v) * 100.0

        u_sr = sr_f.iloc[-1]
        i_sr = sr_f.iloc[0]
        w1, w2, w3, w4 = st.columns(4)
        w1.metric(
            f"Salario Real General ({fmt_mes_es(u_sr['fecha'])})",
            f"{fmt_ar(u_sr['general_real_ia'], 1)}% i.a.",
            delta=f"{fmt_ar(u_sr['general_b100'] - 100.0, 1)}% vs. {fmt_mes_es(i_sr['fecha'])}"
        )
        w2.metric(
            "Privado Registrado (Real)",
            f"{fmt_ar(u_sr['privado_reg_real_ia'], 1)}% i.a.",
            delta=f"{fmt_ar(u_sr['privado_reg_b100'] - 100.0, 1)}% en el rango"
        )
        w3.metric(
            "Sector Público (Real)",
            f"{fmt_ar(u_sr['publico_real_ia'], 1)}% i.a.",
            delta=f"{fmt_ar(u_sr['publico_b100'] - 100.0, 1)}% en el rango"
        )
        w4.metric(
            "Privado No Registrado / Informal",
            f"{fmt_ar(u_sr['no_registrado_real_ia'], 1)}% i.a.",
            delta=f"{fmt_ar(u_sr['no_registrado_b100'] - 100.0, 1)}% en el rango"
        )

        col_w1, col_w2 = st.columns(2)
        with col_w1:
            fig_sb = go.Figure()
            fig_sb.add_trace(go.Scatter(x=sr_f["fecha"], y=sr_f["privado_reg_b100"], name="Privado Registrado", mode="lines", line=dict(color=AZUL, width=2.6)))
            fig_sb.add_trace(go.Scatter(x=sr_f["fecha"], y=sr_f["publico_b100"], name="Sector Público", mode="lines", line=dict(color=TERRACOTA, width=2.5)))
            fig_sb.add_trace(go.Scatter(x=sr_f["fecha"], y=sr_f["no_registrado_b100"], name="Privado No Registrado (Informal)", mode="lines", line=dict(color=OCRE, width=2.3)))
            fig_sb.add_trace(go.Scatter(x=sr_f["fecha"], y=sr_f["general_b100"], name="Índice General", mode="lines", line=dict(color=MARINO, width=2.6, dash="dot")))
            fig_sb.add_hline(y=100, line_dash="dot", line_color=GRIS)
            fig_sb = estilizar_fig(fig_sb, titulo_y=f"Índice Real ({fmt_mes_es(i_sr['fecha'])}=100)", zoom_y=True, dec_hover=1, fuente="INDEC (Índice de Salarios e IPC)")
            fig_sb.update_layout(title=f"Salario Real por Sector (Base 100 = {fmt_mes_es(i_sr['fecha'])})")
            st.plotly_chart(fig_sb, use_container_width=True)

        with col_w2:
            fig_sm = go.Figure()
            fig_sm.add_trace(go.Bar(x=sr_f["fecha"], y=sr_f["sal_gen_m"], name="Índice de Salarios m/m (%)", marker_color=VERDE))
            fig_sm.add_trace(go.Scatter(x=sr_f["fecha"], y=sr_f["var_mensual"], name="Inflación IPC m/m (%)", mode="lines+markers", line=dict(color=TERRACOTA, width=2.5)))
            fig_sm = estilizar_fig(fig_sm, titulo_y="% mensual", dec_hover=1, sufijo_y="%", fuente="INDEC (Salarios e IPC)")
            fig_sm.update_layout(title="Variación Mensual Nominal: Salarios vs. Inflación (%)")
            st.plotly_chart(fig_sm, use_container_width=True)

        st.caption("Nota metodológica INDEC: El capítulo de **salarios no registrados (informales)** tiene un rezago estadístico de 5 meses en la EPH respecto del mes de publicación del índice.")

    # --- 3. RIPTE (Remuneración Imponible Promedio de los Trabajadores Estables) ---
    if not df_rip.empty:
        st.markdown("---")
        st.subheader("3. Remuneración Imponible Promedio de Trabajadores Estables (RIPTE — Real y Dólares)")
        rp = df_rip.copy()
        if not df_ipc_ng.empty:
            rp = pd.merge(rp, df_ipc_ng[["fecha", "indice"]], on="fecha", how="inner")
            ult_idx_r = float(rp["indice"].iloc[-1])
            rp["ripte_real"] = rp["ripte"] * (ult_idx_r / rp["indice"])
            rp["ripte_real_ia"] = rp["ripte_real"].pct_change(12, fill_method=None) * 100.0
        if not tc_m_s.empty:
            rp = pd.merge(rp, tc_m_s, on="fecha", how="left")
            rp["ripte_usd"] = rp["ripte"] / rp["tc_m"]

        rp_f = rp[(rp["fecha"] >= f_ini) & (rp["fecha"] <= f_fin_limite)].copy()
        if rp_f.empty:
            rp_f = rp.tail(24).copy()

        u_rp = rp_f.iloc[-1]
        r1, r2, r3 = st.columns(3)
        r1.metric(f"RIPTE Nominal ({fmt_mes_es(u_rp['fecha'])})", f"${fmt_ar(u_rp['ripte'], 0)}")
        r2.metric("Variación Real Interanual", f"{fmt_ar(u_rp.get('ripte_real_ia'), 1)}%" if pd.notna(u_rp.get("ripte_real_ia")) else "—")
        r3.metric("RIPTE en Dólares Oficiales", f"USD {fmt_ar(u_rp.get('ripte_usd'), 0)}" if pd.notna(u_rp.get("ripte_usd")) else "—")

        col_rp1, col_rp2 = st.columns(2)
        with col_rp1:
            if "ripte_real" in rp_f.columns:
                fig_rr = go.Figure(go.Scatter(
                    x=rp_f["fecha"], y=rp_f["ripte_real"] / 1000.0,
                    name="RIPTE Real (Miles $ const.)", mode="lines+markers",
                    line=dict(color=MARINO, width=2.5), fill="tozeroy", fillcolor="rgba(29,53,87,0.08)"
                ))
                fig_rr = estilizar_fig(fig_rr, titulo_y="Miles de $ constantes", zoom_y=True, dec_hover=1, fuente="Sec. de Trabajo e INDEC")
                fig_rr.update_layout(title="RIPTE en Términos Reales (a precios del último IPC, Miles de $)")
                st.plotly_chart(fig_rr, use_container_width=True)

        with col_rp2:
            if "ripte_usd" in rp_f.columns and rp_f["ripte_usd"].notna().any():
                sub_ru = rp_f.dropna(subset=["ripte_usd"])
                fig_ru = go.Figure(go.Scatter(
                    x=sub_ru["fecha"], y=sub_ru["ripte_usd"],
                    name="RIPTE (USD Oficial)", mode="lines+markers",
                    line=dict(color=VERDE, width=2.5)
                ))
                fig_ru = estilizar_fig(fig_ru, titulo_y="USD por mes", zoom_y=True, dec_hover=0, fuente="Sec. de Trabajo y BCRA")
                fig_ru.update_layout(title="RIPTE Medido al Tipo de Cambio Oficial Mayorista (USD)")
                st.plotly_chart(fig_ru, use_container_width=True)
