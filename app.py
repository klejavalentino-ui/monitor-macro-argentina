import io
import datetime
import unicodedata
import streamlit as st
import pandas as pd
import numpy as np
import requests
import urllib3
import plotly.express as px
import plotly.graph_objects as go

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
BASE_BCRA = "https://api.bcra.gob.ar/estadisticas/v4.0/monetarias"
HOY_STR = datetime.date.today().strftime("%Y-%m-%d")
ANIO_MAX = max(2026, datetime.date.today().year)

# Paleta ejecutiva sobria (estilo consultora macro)
AZUL = "#2B5B6C"
TERRACOTA = "#C85A32"
OCRE = "#D97724"
VERDE = "#2A9D8F"
GRIS = "#64748B"
MARINO = "#1D3557"

st.set_page_config(page_title="Monitor Macro Argentina", layout="wide")
st.title("Monitor Macroeconómico Integral — Argentina")
st.caption("Fuentes en vivo: INDEC y MECON (datos.gob.ar) | BCRA (API Pública v4.0) | Deuda: Secretaría de Finanzas / OPC")

# ------------------------------------------------------------------
# 1. UTILIDADES Y CONEXIÓN A APIs (COMPATIBLE CON PANDAS 3.0)
# ------------------------------------------------------------------
def norm(txt):
    if pd.isna(txt):
        return ""
    s = unicodedata.normalize("NFKD", str(txt)).encode("ascii", "ignore").decode("ascii")
    return " ".join(s.lower().strip().split())

def fmt_ar(val, dec=1):
    if pd.isna(val):
        return "s/d"
    return f"{val:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")

@st.cache_data(ttl=3600)
def cargar_datos_gob(ids_str, start_date="2016-12-01"):
    url = "https://apis.datos.gob.ar/series/api/series/"
    params = {"ids": ids_str, "start_date": start_date, "limit": 1000, "format": "csv"}
    r = requests.get(url, params=params, headers=HEADERS, timeout=35)
    r.raise_for_status()
    # parse_dates=[0] + asignación por nombre de columna evita el TypeError de Pandas 3.0
    df = pd.read_csv(io.StringIO(r.text), parse_dates=[0])
    col_fecha = df.columns[0]
    df[col_fecha] = pd.to_datetime(df[col_fecha], errors="coerce")
    for c in df.columns[1:]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna(subset=[col_fecha]).sort_values(col_fecha).reset_index(drop=True)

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
    if "ultFechaInformada" in df.columns:
        df["_ult_dt"] = pd.to_datetime(df["ultFechaInformada"], errors="coerce")
    else:
        df["_ult_dt"] = pd.NaT
    return df

def buscar_id_bcra(cat, incluir, excluir=None, moneda=None, solo_diaria=False):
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

# Carga compartida (IPC, catálogo BCRA y TC A 3500 usados en múltiples pestañas)
try:
    df_ipc_base = cargar_datos_gob("145.3_INGNACNAL_DICI_M_15", start_date="2016-12-01")
    df_ipc_base.columns = ["fecha", "ipc"]
    df_ipc_base["var_mensual"] = df_ipc_base["ipc"].pct_change() * 100
    df_ipc_base["var_interanual"] = df_ipc_base["ipc"].pct_change(12) * 100
    df_ipc_base["mm3"] = df_ipc_base["var_mensual"].rolling(3).mean()
    err_ipc = None
except Exception as e:
    df_ipc_base = pd.DataFrame()
    err_ipc = str(e)

try:
    cat_bcra = cargar_catalogo_bcra()
    id_tc_3500, _ = buscar_id_bcra(cat_bcra, ["3500|mayorista"], solo_diaria=True)
    id_tc_3500 = id_tc_3500 or 5
    df_tc_global = cargar_bcra_serie(id_tc_3500, desde="2020-01-01")
    ult_tc_global = float(df_tc_global.iloc[-1]["valor"]) if not df_tc_global.empty else 1100.0
    err_bcra_cat = None
except Exception as e:
    cat_bcra = pd.DataFrame()
    df_tc_global = pd.DataFrame()
    ult_tc_global = 1100.0
    err_bcra_cat = str(e)

# ------------------------------------------------------------------
# 2. FILTRO LATERAL GLOBAL
# ------------------------------------------------------------------
st.sidebar.header("Filtros globales")
a_ini, a_fin = st.sidebar.slider("Rango de años:", 2020, ANIO_MAX, (2024, ANIO_MAX))
st.sidebar.markdown("---")
st.sidebar.caption(f"TC Mayorista (A 3500) vigente: **${fmt_ar(ult_tc_global, 2)}**")
if st.sidebar.button("Actualizar datos ahora"):
    st.cache_data.clear()
    st.rerun()

# ------------------------------------------------------------------
# 3. 6 PESTAÑAS DEL TABLERO
# ------------------------------------------------------------------
tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
    "Inflación (INDEC)",
    "Agregados Monetarios",
    "Balance BCRA y Reservas",
    "Tasas de Interés",
    "Tipo de Cambio y Bandas",
    "Situación Fiscal y Deuda"
])

# ==================== PESTAÑA 1: INFLACIÓN ====================
with tab1:
    if err_ipc or df_ipc_base.empty:
        st.error(f"Error al cargar IPC desde datos.gob.ar: {err_ipc}")
    else:
        ipc_f = df_ipc_base[
            (df_ipc_base["fecha"].dt.year >= a_ini) &
            (df_ipc_base["fecha"].dt.year <= a_fin)
        ].dropna(subset=["var_mensual"])

        if ipc_f.empty:
            st.warning("No hay datos de IPC para el rango seleccionado.")
        else:
            ult = ipc_f.iloc[-1]
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Último mes publicado", ult["fecha"].strftime("%b %Y"))
            c2.metric("Inflación mensual", f"{fmt_ar(ult['var_mensual'])}%")
            c3.metric("Media móvil 3M", f"{fmt_ar(ult['mm3'])}%")
            c4.metric("Inflación interanual", f"{fmt_ar(ult['var_interanual'])}%")

            fig_ipc_m = go.Figure()
            fig_ipc_m.add_trace(go.Bar(
                x=ipc_f["fecha"], y=ipc_f["var_mensual"],
                name="Var. mensual (%)", marker_color=AZUL
            ))
            fig_ipc_m.add_trace(go.Scatter(
                x=ipc_f["fecha"], y=ipc_f["mm3"],
                name="Media móvil 3M", line=dict(color=TERRACOTA, width=2.5)
            ))
            fig_ipc_m.update_layout(
                title="IPC Nivel General — Variación Mensual y Media Móvil 3M (%)",
                xaxis_title="Mes", yaxis_title="% mensual", hovermode="x unified"
            )
            st.plotly_chart(fig_ipc_m, use_container_width=True)

            fig_ipc_ia = px.line(
                ipc_f.dropna(subset=["var_interanual"]),
                x="fecha", y="var_interanual",
                title="IPC Nivel General — Variación Interanual (% i.a.)",
                labels={"fecha": "Mes", "var_interanual": "% i.a."},
                color_discrete_sequence=[TERRACOTA]
            )
            fig_ipc_ia.update_layout(hovermode="x unified")
            st.plotly_chart(fig_ipc_ia, use_container_width=True)

# ==================== PESTAÑA 2: AGREGADOS MONETARIOS ====================
with tab2:
    try:
        vista_ag = st.radio(
            "Expresión de las series:",
            ["Nominal (Billones ARS)", "Variación Interanual (% i.a.)", "Términos Reales (Base 100 = inicio rango, aj. IPC)"],
            horizontal=True
        )
        series_map = {"Base Monetaria": 15, "M1 (Pesos)": 1232, "M2 (Pesos)": 1233}
        dfs_ag = {}
        for nombre, iv in series_map.items():
            s = cargar_bcra_serie(iv, desde="2020-01-01")
            dfs_ag[nombre] = s.set_index("fecha")["valor"].resample("MS").mean() / 1e6

        df_ag = pd.DataFrame(dfs_ag).dropna()
        df_ag_ia = df_ag.pct_change(12) * 100
        df_ag["Multiplicador (M2/BM)"] = df_ag["M2 (Pesos)"] / df_ag["Base Monetaria"]

        ag_f = df_ag[(df_ag.index.year >= a_ini) & (df_ag.index.year <= a_fin)]
        ag_ia_f = df_ag_ia[(df_ag_ia.index.year >= a_ini) & (df_ag_ia.index.year <= a_fin)].dropna()

        ult = df_ag.iloc[-1]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Base Monetaria", f"${fmt_ar(ult['Base Monetaria'], 2)} bill.")
        c2.metric("M1 (Pesos)", f"${fmt_ar(ult['M1 (Pesos)'], 2)} bill.")
        c3.metric("M2 (Pesos)", f"${fmt_ar(ult['M2 (Pesos)'], 2)} bill.")
        c4.metric("Multiplicador M2/BM", f"{fmt_ar(ult['Multiplicador (M2/BM)'], 2)}x")

        cols_sel = st.multiselect(
            "Series a graficar:",
            ["Base Monetaria", "M1 (Pesos)", "M2 (Pesos)"],
            default=["Base Monetaria", "M1 (Pesos)", "M2 (Pesos)"]
        )

        if cols_sel:
            if vista_ag == "Nominal (Billones ARS)":
                fig_ag = px.line(
                    ag_f[cols_sel].reset_index(), x="fecha", y=cols_sel,
                    title="Agregados Monetarios en Pesos — Promedio Mensual (Billones ARS)",
                    labels={"value": "Billones ARS", "fecha": "Mes", "variable": "Agregado"},
                    color_discrete_sequence=[AZUL, OCRE, TERRACOTA]
                )
            elif vista_ag == "Variación Interanual (% i.a.)":
                fig_ag = px.line(
                    ag_ia_f[cols_sel].reset_index(), x="fecha", y=cols_sel,
                    title="Agregados Monetarios — Variación Interanual (% i.a.)",
                    labels={"value": "% i.a.", "fecha": "Mes", "variable": "Agregado"},
                    color_discrete_sequence=[AZUL, OCRE, TERRACOTA]
                )
            else:
                if df_ipc_base.empty:
                    st.warning("No se pudo deflactar porque falta la serie del IPC.")
                    fig_ag = None
                else:
                    ipc_idx = df_ipc_base.set_index("fecha")["ipc"]
                    ag_real = ag_f[cols_sel].div(ipc_idx, axis=0).dropna()
                    ag_real = (ag_real / ag_real.iloc[0]) * 100
                    fig_ag = px.line(
                        ag_real.reset_index(), x="fecha", y=cols_sel,
                        title="Agregados Monetarios en Términos Reales (Base 100 = inicio del rango, aj. IPC)",
                        labels={"value": "Índice Real (Base 100)", "fecha": "Mes", "variable": "Agregado"},
                        color_discrete_sequence=[AZUL, OCRE, TERRACOTA]
                    )
            if fig_ag is not None:
                fig_ag.update_layout(hovermode="x unified")
                st.plotly_chart(fig_ag, use_container_width=True)

        fig_mult = px.line(
            ag_f.reset_index(), x="fecha", y="Multiplicador (M2/BM)",
            title="Multiplicador Monetario (M2 en pesos / Base Monetaria)",
            labels={"fecha": "Mes", "Multiplicador (M2/BM)": "Ratio (x)"},
            color_discrete_sequence=[VERDE]
        )
        fig_mult.update_layout(hovermode="x unified")
        st.plotly_chart(fig_mult, use_container_width=True)
    except Exception as e:
        st.error(f"Error al cargar Agregados Monetarios del BCRA: {e}")

# ==================== PESTAÑA 3: BALANCE BCRA Y RESERVAS ====================
with tab3:
    try:
        st.subheader("1. Reservas Internacionales — Brutas vs. Netas (Estimación FMI)")
        df_res = cargar_bcra_serie(1, desde="2020-01-01")  # id=1 Reservas Brutas (mill. USD)

        # Intento automático de encajes bancarios en USD desde catálogo BCRA
        id_enc_me, meta_enc_me = buscar_id_bcra(
            cat_bcra,
            ["moneda extranjera", "bcra|cuenta corriente|efectivo minimo"],
            excluir=["prestamo", "tasa", "variacion", "factor"],
            solo_diaria=True
        )
        df_enc_me = pd.DataFrame()
        enc_api_ok = False
        if id_enc_me:
            s_enc = cargar_bcra_serie(id_enc_me, desde="2020-01-01")
            if not s_enc.empty:
                mon = str(meta_enc_me.get("moneda", "")).upper()
                if "ME" in mon or "USD" in norm(meta_enc_me.get("descripcion", "")) or "dolar" in norm(meta_enc_me.get("descripcion", "")):
                    df_enc_me = s_enc.rename(columns={"valor": "encajes_usd"})
                    enc_api_ok = True
                elif not df_tc_global.empty:
                    m_tmp = pd.merge_asof(s_enc, df_tc_global.rename(columns={"valor": "tc"}), on="fecha")
                    m_tmp["encajes_usd"] = m_tmp["valor"] / m_tmp["tc"]
                    df_enc_me = m_tmp[["fecha", "encajes_usd"]]
                    enc_api_ok = True

        with st.expander("Parámetros de estimación de Reservas Netas (criterio FMI — ajustables)", expanded=False):
            p1, p2, p3 = st.columns(3)
            swap_china = p1.number_input("Swap con China (Mill. USD)", min_value=0.0, max_value=30000.0, value=18000.0, step=500.0)
            otros_pas_usd = p2.number_input("Otros pasivos CP en USD (SEDESA, BIS, BOPREAL CP, Tesoro)", min_value=0.0, max_value=30000.0, value=6500.0, step=500.0)
            enc_manual = p3.number_input(
                "Encajes bancarios en USD (fallback si no se usa serie API)",
                min_value=0.0, max_value=35000.0, value=12500.0, step=500.0
            )
            usar_enc_api = st.checkbox(
                f"Usar encajes en ME en vivo desde API BCRA (id={id_enc_me})" if enc_api_ok else "Serie diaria de encajes en ME no detectada — usando valor manual",
                value=enc_api_ok,
                disabled=not enc_api_ok
            )

        df_rn = df_res.rename(columns={"valor": "brutas"}).copy()
        if usar_enc_api and not df_enc_me.empty:
            df_rn = pd.merge_asof(df_rn.sort_values("fecha"), df_enc_me.sort_values("fecha"), on="fecha")
            df_rn["encajes_usd"] = df_rn["encajes_usd"].ffill().fillna(enc_manual)
        else:
            df_rn["encajes_usd"] = enc_manual

        df_rn["netas_est"] = df_rn["brutas"] - df_rn["encajes_usd"] - swap_china - otros_pas_usd
        rn_f = df_rn[(df_rn["fecha"].dt.year >= a_ini) & (df_rn["fecha"].dt.year <= a_fin)]

        ult_rn = df_rn.iloc[-1]
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Reservas Brutas", f"USD {fmt_ar(ult_rn['brutas'], 0)} M")
        k2.metric("Reservas Netas (est.)", f"USD {fmt_ar(ult_rn['netas_est'], 0)} M")
        k3.metric("Deducciones totales", f"USD {fmt_ar(ult_rn['brutas'] - ult_rn['netas_est'], 0)} M")
        k4.metric("Última fecha BCRA", ult_rn["fecha"].strftime("%d/%m/%Y"))

        fig_res = go.Figure()
        fig_res.add_trace(go.Scatter(
            x=rn_f["fecha"], y=rn_f["brutas"],
            name="Reservas Brutas (oficial BCRA)",
            line=dict(color=AZUL, width=2.5),
            fill="tozeroy", fillcolor="rgba(43,91,108,0.12)"
        ))
        fig_res.add_trace(go.Scatter(
            x=rn_f["fecha"], y=rn_f["netas_est"],
            name="Reservas Netas (estimación FMI)",
            line=dict(color=TERRACOTA, width=2.5)
        ))
        fig_res.add_hline(y=0, line_dash="dot", line_color=GRIS)
        fig_res.update_layout(
            title="Reservas Internacionales del BCRA — Brutas vs. Netas Estimadas (Millones de USD)",
            xaxis_title="Fecha", yaxis_title="Millones de USD", hovermode="x unified"
        )
        st.plotly_chart(fig_res, use_container_width=True)

        # --- BLOQUE B: HOJA DE BALANCE DEL BCRA (ACTIVOS VS PASIVOS) ---
        st.markdown("---")
        st.subheader("2. Hoja de Balance del BCRA — Activos vs. Pasivos")

        df_bm_bal = cargar_bcra_serie(15, desde="2020-01-01")
        df_circ_bal = cargar_bcra_serie(16, desde="2020-01-01")

        # Búsqueda de Depósitos del Gobierno Nacional en pesos y Pasivos Remunerados / LEFI
        id_dep_gob, meta_dep_gob = buscar_id_bcra(
            cat_bcra, ["depositos", "gobierno nacional|tesoro"],
            excluir=["moneda extranjera", "variacion", "dolares"], solo_diaria=True
        )
        df_dep_gob = cargar_bcra_serie(id_dep_gob, desde="2020-01-01") if id_dep_gob else pd.DataFrame()

        id_pases, _ = buscar_id_bcra(
            cat_bcra, ["pases pasivos|leliq|lefi"],
            excluir=["tasa", "variacion", "factor", "exterior"], solo_diaria=True
        )
        df_pases = cargar_bcra_serie(id_pases, desde="2020-01-01") if id_pases else pd.DataFrame()

        # Valores vigentes en billones de ARS
        bm_act = float(df_bm_bal.iloc[-1]["valor"]) / 1e6 if not df_bm_bal.empty else 0.0
        circ_act = float(df_circ_bal.iloc[-1]["valor"]) / 1e6 if not df_circ_bal.empty else 0.0
        cta_cte_ars = max(bm_act - circ_act, 0.0)
        res_ars_act = (float(ult_rn["brutas"]) * ult_tc_global) / 1e6
        enc_usd_ars = (float(ult_rn["encajes_usd"]) * ult_tc_global) / 1e6
        dep_gob_act = (float(df_dep_gob.iloc[-1]["valor"]) / 1e6) if not df_dep_gob.empty else 0.0
        pas_rem_act = (float(df_pases.iloc[-1]["valor"]) / 1e6) if not df_pases.empty else 0.0
        swap_ars_act = (swap_china * ult_tc_global) / 1e6

        with st.expander("Rubros del Balance Semanal del BCRA (no diarios en API — ajustables en Billones ARS)", expanded=False):
            b1, b2, b3 = st.columns(3)
            tit_pub_ars = b1.number_input("Títulos Públicos + Letras Intransferibles (Bill. ARS)", min_value=0.0, value=95.0, step=5.0)
            adelantos_otros_act = b2.number_input("Adelantos Transitorios y Otros Activos (Bill. ARS)", min_value=0.0, value=18.0, step=2.0)
            otros_pas_ars = b3.number_input("Otros Pasivos (BOPREAL, Oblig. Org. Int., etc. — Bill. ARS)", min_value=0.0, value=25.0, step=2.0)

        total_activo = res_ars_act + tit_pub_ars + adelantos_otros_act
        total_pasivo = circ_act + cta_cte_ars + dep_gob_act + pas_rem_act + enc_usd_ars + swap_ars_act + otros_pas_ars
        patrimonio_neto = total_activo - total_pasivo

        col_bal1, col_bal2 = st.columns([1.05, 1.25])

        with col_bal1:
            fig_bal = go.Figure()
            # Barras del ACTIVO
            activos_items = [
                ("Reservas Brutas (en $)", res_ars_act, AZUL),
                ("Títulos Públicos y Letras", tit_pub_ars, MARINO),
                ("Adelantos y Otros Activos", adelantos_otros_act, GRIS),
            ]
            for nom, val, col in activos_items:
                fig_bal.add_trace(go.Bar(
                    x=["ACTIVO"], y=[val], name=nom, marker_color=col,
                    text=f"${fmt_ar(val, 1)}B" if val > 3 else "", textposition="inside"
                ))

            # Barras del PASIVO + PN
            pasivos_items = [
                ("Circulación Monetaria", circ_act, TERRACOTA),
                ("Cta. Cte. Bancos ($)", cta_cte_ars, OCRE),
                ("Depósitos Gobierno ($)", dep_gob_act, VERDE),
                ("Encajes Bancos (USD en $)", enc_usd_ars, "#4C956C"),
                ("Swap China + Otros Pasivos", swap_ars_act + otros_pas_ars + pas_rem_act, "#8B2635"),
            ]
            if patrimonio_neto >= 0:
                pasivos_items.append(("Patrimonio Neto", patrimonio_neto, "#94A3B8"))

            for nom, val, col in pasivos_items:
                if val > 0.05:
                    fig_bal.add_trace(go.Bar(
                        x=["PASIVO + PN"], y=[val], name=nom, marker_color=col,
                        text=f"${fmt_ar(val, 1)}B" if val > 3 else "", textposition="inside"
                    ))

            fig_bal.update_layout(
                barmode="stack",
                title="Estructura del Balance del BCRA (Billones ARS)",
                yaxis_title="Billones de ARS",
                legend=dict(orientation="h", yanchor="top", y=-0.18)
            )
            st.plotly_chart(fig_bal, use_container_width=True)

        with col_bal2:
            # Evolución histórica en vivo de los principales pasivos en pesos del BCRA
            pas_hist = pd.DataFrame({
                "Circulación Monetaria": df_circ_bal.set_index("fecha")["valor"].resample("MS").mean() / 1e6,
                "Cta. Cte. Bancos ($)": (df_bm_bal.set_index("fecha")["valor"].resample("MS").mean() -
                                         df_circ_bal.set_index("fecha")["valor"].resample("MS").mean()) / 1e6,
            })
            if not df_dep_gob.empty:
                pas_hist["Depósitos Gobierno ($)"] = df_dep_gob.set_index("fecha")["valor"].resample("MS").mean() / 1e6
            if not df_pases.empty:
                pas_hist["Pasivos Remunerados"] = df_pases.set_index("fecha")["valor"].resample("MS").mean() / 1e6

            pas_hist = pas_hist[(pas_hist.index.year >= a_ini) & (pas_hist.index.year <= a_fin)].fillna(0)
            fig_ph = px.area(
                pas_hist.reset_index(), x="fecha", y=pas_hist.columns.tolist(),
                title="Evolución de Principales Pasivos del BCRA en Pesos (Billones ARS)",
                labels={"value": "Billones ARS", "fecha": "Mes", "variable": "Pasivo"},
                color_discrete_sequence=[TERRACOTA, OCRE, AZUL, GRIS]
            )
            fig_ph.update_layout(hovermode="x unified")
            st.plotly_chart(fig_ph, use_container_width=True)

        st.caption(
            f"Auditoría Balance: Base Monetaria (id=15), Circulación (id=16), Reservas Brutas (id=1), "
            f"Depósitos Gobierno (id={id_dep_gob or 'n/d'}), Encajes ME (id={id_enc_me or 'manual'}). "
            f"Activo total estimado: ${fmt_ar(total_activo, 1)} bill. | Pasivo total: ${fmt_ar(total_pasivo, 1)} bill."
        )
    except Exception as e:
        st.error(f"Error al cargar Balance y Reservas del BCRA: {e}")

# ==================== PESTAÑA 4: TASAS DE INTERÉS ====================
with tab4:
    try:
        id_tpm, meta_tpm = buscar_id_bcra(cat_bcra, ["politica monetaria", "tna"], solo_diaria=True)
        if not id_tpm:
            id_tpm, meta_tpm = buscar_id_bcra(cat_bcra, ["politica monetaria"], excluir=["tea"], solo_diaria=True)

        id_tamar, meta_tamar = buscar_id_bcra(cat_bcra, ["tamar", "privados", "tna"], solo_diaria=True)
        if not id_tamar:
            id_tamar, meta_tamar = buscar_id_bcra(cat_bcra, ["tamar", "privados"], excluir=["tea"], solo_diaria=True)

        id_badlar, meta_badlar = buscar_id_bcra(cat_bcra, ["badlar", "privados", "tna"], solo_diaria=True)
        if not id_badlar:
            id_badlar, meta_badlar = buscar_id_bcra(cat_bcra, ["badlar", "privados"], excluir=["tea", "dolares"], solo_diaria=True)

        tasas_cfg = {
            "Política Monetaria (TNA)": id_tpm,
            "TAMAR Bancos Privados (TNA)": id_tamar,
            "BADLAR Bancos Privados (TNA)": id_badlar,
        }
        dfs_tasas = {}
        for nom, iv in tasas_cfg.items():
            if iv:
                s = cargar_bcra_serie(iv, desde="2020-01-01")
                if not s.empty:
                    dfs_tasas[nom] = s.set_index("fecha")["valor"]

        if not dfs_tasas:
            st.warning("No se pudieron detectar series diarias de tasas en el catálogo BCRA.")
        else:
            df_tasas = pd.DataFrame(dfs_tasas).sort_index()
            tasas_f = df_tasas[(df_tasas.index.year >= a_ini) & (df_tasas.index.year <= a_fin)]

            # Tasa de referencia para calcular TEM y Tasa Real (prioriza TAMAR -> BADLAR -> TPM)
            ref_col = next((c for c in ["TAMAR Bancos Privados (TNA)", "BADLAR Bancos Privados (TNA)", "Política Monetaria (TNA)"] if c in df_tasas.columns), df_tasas.columns[0])
            ult_ref_tna = float(df_tasas[ref_col].dropna().iloc[-1])
            tem_ult = (ult_ref_tna / 100.0) * (30.0 / 365.0) * 100.0

            cols_kpi = st.columns(4)
            idx_k = 0
            for nom in dfs_tasas.keys():
                val_u = float(df_tasas[nom].dropna().iloc[-1])
                cols_kpi[idx_k].metric(nom.replace(" Bancos Privados", ""), f"{fmt_ar(val_u, 1)}%")
                idx_k += 1
            if not df_ipc_base.empty:
                ult_ipc_m = float(df_ipc_base["var_mensual"].dropna().iloc[-1])
                tasa_real_ult = (((1 + tem_ult / 100.0) / (1 + ult_ipc_m / 100.0)) - 1) * 100.0
                cols_kpi[min(idx_k, 3)].metric("Tasa Real Mensual (vs. IPC)", f"{fmt_ar(tasa_real_ult, 2)}%", delta=f"TEM {fmt_ar(tem_ult, 2)}%")

            fig_t = px.line(
                tasas_f.reset_index(), x="fecha", y=list(dfs_tasas.keys()),
                title="Tasas de Interés de Referencia en Pesos — TNA (%)",
                labels={"fecha": "Fecha", "value": "TNA (%)", "variable": "Tasa"},
                color_discrete_sequence=[AZUL, TERRACOTA, OCRE]
            )
            fig_t.update_layout(hovermode="x unified")
            st.plotly_chart(fig_t, use_container_width=True)

            # Tasa Efectiva Mensual vs Inflación Mensual (Tasa Real Ex-Post)
            if not df_ipc_base.empty:
                t_mens = df_tasas[ref_col].resample("MS").mean().dropna()
                df_real = pd.DataFrame({"tna_m": t_mens})
                df_real["tem"] = (df_real["tna_m"] / 100.0) * (30.0 / 365.0) * 100.0
                df_real = df_real.join(df_ipc_base.set_index("fecha")[["var_mensual"]], how="inner").dropna()
                df_real["tasa_real"] = (((1 + df_real["tem"] / 100.0) / (1 + df_real["var_mensual"] / 100.0)) - 1) * 100.0
                df_real_f = df_real[(df_real.index.year >= a_ini) & (df_real.index.year <= a_fin)].reset_index()

                fig_tr = go.Figure()
                fig_tr.add_trace(go.Bar(
                    x=df_real_f["fecha"], y=df_real_f["tasa_real"],
                    name="Tasa Real Mensual (%)",
                    marker_color=[VERDE if v >= 0 else TERRACOTA for v in df_real_f["tasa_real"]],
                    opacity=0.65
                ))
                fig_tr.add_trace(go.Scatter(
                    x=df_real_f["fecha"], y=df_real_f["tem"],
                    name=f"TEM {ref_col.split()[0]} (%)", line=dict(color=AZUL, width=2.5)
                ))
                fig_tr.add_trace(go.Scatter(
                    x=df_real_f["fecha"], y=df_real_f["var_mensual"],
                    name="Inflación mensual IPC (%)", line=dict(color=OCRE, width=2.5, dash="dot")
                ))
                fig_tr.add_hline(y=0, line_dash="solid", line_color=GRIS, line_width=1)
                fig_tr.update_layout(
                    title=f"Tasa Real Mensual Ex-Post: TEM ({ref_col.split()[0]}) vs. Inflación Mensual (%)",
                    xaxis_title="Mes", yaxis_title="% mensual", hovermode="x unified"
                )
                st.plotly_chart(fig_tr, use_container_width=True)
    except Exception as e:
        st.error(f"Error al cargar Tasas de Interés del BCRA: {e}")

# ==================== PESTAÑA 5: TIPO DE CAMBIO Y BANDAS ====================
with tab5:
    try:
        df_tc = df_tc_global[(df_tc_global["fecha"].dt.year >= a_ini) & (df_tc_global["fecha"].dt.year <= a_fin)]

        id_techo, _ = buscar_id_bcra(cat_bcra, ["banda|limite", "superior|techo"], solo_diaria=True)
        id_piso, _ = buscar_id_bcra(cat_bcra, ["banda|limite", "inferior|piso"], solo_diaria=True)

        fig_tc = go.Figure()
        fig_tc.add_trace(go.Scatter(
            x=df_tc["fecha"], y=df_tc["valor"],
            name="TC Mayorista (Com. A 3500)", line=dict(color=AZUL, width=2.5)
        ))

        c1, c2, c3 = st.columns(3)
        c1.metric("TC Mayorista (A 3500)", f"${fmt_ar(ult_tc_global, 2)}")

        if id_techo and id_piso:
            df_techo = cargar_bcra_serie(id_techo, desde="2025-04-01")
            df_piso = cargar_bcra_serie(id_piso, desde="2025-04-01")
            df_techo_f = df_techo[(df_techo["fecha"].dt.year >= a_ini) & (df_techo["fecha"].dt.year <= a_fin)]
            df_piso_f = df_piso[(df_piso["fecha"].dt.year >= a_ini) & (df_piso["fecha"].dt.year <= a_fin)]
            techo_ult = float(df_techo.iloc[-1]["valor"])
            piso_ult = float(df_piso.iloc[-1]["valor"])
            fuente_banda = "Oficial API BCRA"
        else:
            with st.expander("Parámetros de Bandas Cambiarias (régimen abril 2025 — editables)", expanded=False):
                bc1, bc2, bc3, bc4 = st.columns(4)
                f_ini_b = bc1.date_input("Inicio del esquema", value=datetime.date(2025, 4, 14))
                piso_ini = bc2.number_input("Piso inicial ($)", value=1000.0, step=10.0)
                techo_ini = bc3.number_input("Techo inicial ($)", value=1400.0, step=10.0)
                crawl_m = bc4.number_input("Ajuste mensual (+/- %)", value=1.0, step=0.1)

            fechas_b = pd.date_range(start=pd.Timestamp(f_ini_b), end=pd.Timestamp(HOY_STR), freq="B")
            meses_trans = (fechas_b - pd.Timestamp(f_ini_b)).days / 30.4375
            df_techo_f = pd.DataFrame({"fecha": fechas_b, "valor": techo_ini * ((1 + crawl_m / 100.0) ** meses_trans)})
            df_piso_f = pd.DataFrame({"fecha": fechas_b, "valor": piso_ini * ((1 - crawl_m / 100.0) ** meses_trans)})
            df_techo_f = df_techo_f[(df_techo_f["fecha"].dt.year >= a_ini) & (df_techo_f["fecha"].dt.year <= a_fin)]
            df_piso_f = df_piso_f[(df_piso_f["fecha"].dt.year >= a_ini) & (df_piso_f["fecha"].dt.year <= a_fin)]
            techo_ult = float(df_techo_f.iloc[-1]["valor"]) if not df_techo_f.empty else techo_ini
            piso_ult = float(df_piso_f.iloc[-1]["valor"]) if not df_piso_f.empty else piso_ini
            fuente_banda = "Proyección paramétrica (ajustable)"

        if not df_techo_f.empty and not df_piso_f.empty:
            fig_tc.add_trace(go.Scatter(
                x=df_techo_f["fecha"], y=df_techo_f["valor"],
                name=f"Techo de Banda ({fuente_banda})", line=dict(color=TERRACOTA, dash="dash", width=2)
            ))
            fig_tc.add_trace(go.Scatter(
                x=df_piso_f["fecha"], y=df_piso_f["valor"],
                name=f"Piso de Banda ({fuente_banda})", line=dict(color=GRIS, dash="dash", width=2),
                fill="tonexty", fillcolor="rgba(43,91,108,0.08)"
            ))
            dist_techo = (techo_ult / ult_tc_global - 1) * 100
            dist_piso = (ult_tc_global / piso_ult - 1) * 100
            c2.metric("Distancia al techo de banda", f"+{fmt_ar(dist_techo, 1)}%", delta=f"Techo ${fmt_ar(techo_ult, 0)}")
            c3.metric("Distancia sobre el piso", f"+{fmt_ar(dist_piso, 1)}%", delta=f"Piso ${fmt_ar(piso_ult, 0)}")

        fig_tc.update_layout(
            title="Tipo de Cambio Mayorista (A 3500) y Bandas Cambiarias (ARS/USD)",
            xaxis_title="Fecha", yaxis_title="$ por USD", hovermode="x unified"
        )
        st.plotly_chart(fig_tc, use_container_width=True)
    except Exception as e:
        st.error(f"Error al cargar Tipo de Cambio y Bandas: {e}")

# ==================== PESTAÑA 6: SITUACIÓN FISCAL Y DEUDA ====================
with tab6:
    st.subheader("1. Resultado Fiscal Trimestral SPNNF — Base Caja (% del PBI)")
    try:
        base_pbi = st.radio(
            "Denominador del ratio % del PBI:",
            ["Aporte al PBI anual (estándar informe: Res. Trim. / PBI anualizado)", "% del PBI del trimestre (Res. Trim. / PBI trim.)"],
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

        fis_f = df_fis[(df_fis["fecha"].dt.year >= a_ini) & (df_fis["fecha"].dt.year <= a_fin)]

        if fis_f.empty:
            st.warning("No hay trimestres fiscales publicados para el rango elegido.")
        else:
            ult_f = fis_f.iloc[-1]
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Último trimestre", ult_f["trimestre"])
            c2.metric("Resultado Primario", f"{fmt_ar(ult_f['primario_pbi'], 2)}% PBI")
            c3.metric("Resultado Financiero", f"{fmt_ar(ult_f['financiero_pbi'], 2)}% PBI")
            c4.metric("Intereses caja implícitos", f"{fmt_ar(ult_f['intereses_caja_pbi'], 2)}% PBI")

            fig_fis = go.Figure()
            fig_fis.add_trace(go.Bar(x=fis_f["trimestre"], y=fis_f["primario_pbi"], name="Resultado Primario (% PBI)", marker_color=AZUL))
            fig_fis.add_trace(go.Bar(x=fis_f["trimestre"], y=fis_f["financiero_pbi"], name="Resultado Financiero (% PBI)", marker_color=TERRACOTA))
            fig_fis.add_trace(go.Scatter(x=fis_f["trimestre"], y=fis_f["intereses_caja_pbi"], name="Intereses Caja (% PBI)", line=dict(color=OCRE, width=2.5)))
            fig_fis.add_hline(y=0, line_color=GRIS, line_width=1)
            fig_fis.update_layout(
                title="Sector Público Nacional No Financiero — Resultado Primario, Financiero e Intereses Caja (% del PBI)",
                barmode="group", xaxis_title="Trimestre", yaxis_title="% del PBI", hovermode="x unified"
            )
            st.plotly_chart(fig_fis, use_container_width=True)
    except Exception as e:
        st.error(f"Error al cargar Situación Fiscal desde datos.gob.ar: {e}")

    # --- BLOQUE B: VENCIMIENTOS MENSUALES DE DEUDA (PESOS VS. DÓLARES) ---
    st.markdown("---")
    st.subheader("2. Perfil de Vencimientos Mensuales de Deuda del Tesoro (Pesos vs. Dólares)")
    st.info(
        "Ni datos.gob.ar ni el BCRA publican por API el calendario futuro de vencimientos por moneda. "
        "La tabla de abajo carga una **plantilla ilustrativa editable**: podés modificar cada mes en vivo o subir un CSV "
        "con los datos oficiales de la Secretaría de Finanzas (MECON) o la OPC."
    )

    col_up, col_fx = st.columns([1.4, 1.0])
    archivo_deuda = col_up.file_uploader(
        "Subir CSV de vencimientos (columnas: Mes, Pesos_Bill_ARS, Dolares_Mill_USD)",
        type=["csv"]
    )
    tc_deuda = col_fx.number_input(
        "TC de conversión para deuda en Pesos (default = A 3500 en vivo)",
        min_value=100.0, value=round(ult_tc_global, 2), step=10.0
    )

    plantilla_deuda = pd.DataFrame({
        "Mes": ["Ene 27", "Feb 27", "Mar 27", "Abr 27", "May 27", "Jun 27",
                "Jul 27", "Ago 27", "Sep 27", "Oct 27", "Nov 27", "Dic 27"],
        "Pesos_Bill_ARS": [6.5, 5.2, 7.8, 4.9, 6.1, 7.2, 5.8, 6.4, 5.1, 7.0, 5.5, 6.2],
        "Dolares_Mill_USD": [4200.0, 850.0, 1100.0, 600.0, 950.0, 700.0, 4400.0, 900.0, 650.0, 1050.0, 800.0, 750.0]
    })

    if archivo_deuda is not None:
        try:
            df_deuda_in = pd.read_csv(archivo_deuda)
            df_deuda_in = df_deuda_in[["Mes", "Pesos_Bill_ARS", "Dolares_Mill_USD"]].copy()
        except Exception as e:
            st.warning(f"El CSV debe tener columnas Mes, Pesos_Bill_ARS y Dolares_Mill_USD ({e}). Usando plantilla.")
            df_deuda_in = plantilla_deuda
    else:
        df_deuda_in = plantilla_deuda

    df_deuda = st.data_editor(
        df_deuda_in,
        num_rows="dynamic",
        use_container_width=True,
        column_config={
            "Mes": st.column_config.TextColumn("Mes"),
            "Pesos_Bill_ARS": st.column_config.NumberColumn("Venc. en Pesos (Bill. ARS)", format="%.2f", min_value=0.0),
            "Dolares_Mill_USD": st.column_config.NumberColumn("Venc. en Dólares (Mill. USD)", format="%.0f", min_value=0.0),
        }
    )

    df_deuda["Pesos_Bill_ARS"] = pd.to_numeric(df_deuda["Pesos_Bill_ARS"], errors="coerce").fillna(0.0)
    df_deuda["Dolares_Mill_USD"] = pd.to_numeric(df_deuda["Dolares_Mill_USD"], errors="coerce").fillna(0.0)
    # 1 Billón ARS = 1.000.000 Millones ARS -> dividido TC = Millones de USD equivalentes
    df_deuda["Pesos_eq_USD_M"] = (df_deuda["Pesos_Bill_ARS"] * 1e6) / tc_deuda
    df_deuda["Total_USD_M"] = df_deuda["Pesos_eq_USD_M"] + df_deuda["Dolares_Mill_USD"]

    tot_ars = df_deuda["Pesos_Bill_ARS"].sum()
    tot_ars_usd = df_deuda["Pesos_eq_USD_M"].sum()
    tot_usd = df_deuda["Dolares_Mill_USD"].sum()
    tot_gen = tot_ars_usd + tot_usd
    pct_ars = (tot_ars_usd / tot_gen * 100.0) if tot_gen > 0 else 0.0
    pct_usd = (tot_usd / tot_gen * 100.0) if tot_gen > 0 else 0.0
    mes_pico = df_deuda.loc[df_deuda["Total_USD_M"].idxmax(), "Mes"] if not df_deuda.empty else "s/d"

    d1, d2, d3, d4 = st.columns(4)
    d1.metric("Total Vencimientos (USD eq.)", f"USD {fmt_ar(tot_gen, 0)} M")
    d2.metric("Tramo Pesos", f"${fmt_ar(tot_ars, 1)} bill.", delta=f"{fmt_ar(pct_ars, 1)}% del total")
    d3.metric("Tramo Dólares", f"USD {fmt_ar(tot_usd, 0)} M", delta=f"{fmt_ar(pct_usd, 1)}% del total")
    d4.metric("Mes pico de exigencia", str(mes_pico))

    col_dg1, col_dg2 = st.columns([1.65, 1.0])
    with col_dg1:
        fig_dm = go.Figure()
        fig_dm.add_trace(go.Bar(
            x=df_deuda["Mes"], y=df_deuda["Pesos_eq_USD_M"],
            name="Vencimientos en Pesos (eq. Mill. USD)", marker_color=AZUL
        ))
        fig_dm.add_trace(go.Bar(
            x=df_deuda["Mes"], y=df_deuda["Dolares_Mill_USD"],
            name="Vencimientos en Dólares (Mill. USD)", marker_color=TERRACOTA
        ))
        fig_dm.update_layout(
            barmode="stack",
            title=f"Perfil Mensual de Vencimientos por Moneda (Millones USD eq. a TC ${fmt_ar(tc_deuda, 0)})",
            xaxis_title="Mes", yaxis_title="Millones de USD eq.", hovermode="x unified"
        )
        st.plotly_chart(fig_dm, use_container_width=True)

    with col_dg2:
        fig_pie = go.Figure(data=[go.Pie(
            labels=["En Pesos (USD eq.)", "En Dólares"],
            values=[tot_ars_usd, tot_usd],
            hole=0.52,
            marker_colors=[AZUL, TERRACOTA]
        )])
        fig_pie.update_layout(title="Composición de Vencimientos por Moneda")
        st.plotly_chart(fig_pie, use_container_width=True)
