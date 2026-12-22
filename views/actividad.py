# views/actividad.py
import requests
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from charts_config import aplicar_estilo_grafico

API_SERIES_URL = "https://apis.datos.gob.ar/series/api/series/"

SERIES_EMAE_SECTORES = {
    "Agricultura y ganadería": "11.3_AGCS_2004_M_41",
    "Industria manufacturera": "11.3_VMFS_2004_M_12",
    "Construcción": "11.3_CM_2004_M_12",
    "Comercio": "11.3_CMM_2004_M_12",
    "Intermediación financiera": "11.3_IF_2004_M_12",
    "Minas y canteras": "11.3_EMC_2004_M_12",
}

SERIES_PBI_NIVELES = {
    "Original": "166.1_PBI_PREA_2004_T_15",
    "Desestacionalizado": "166.2_PBI_DESA_2004_T_17",
    "Tendencia-Ciclo": "166.2_PBI_TEND_2004_T_15",
}

SERIES_PBI_GASTO = {
    "Consumo privado": "166.2_CP_DESA_2004_T_16",
    "Consumo público": "166.2_CPUB_DESA_2004_T_16",
    "Inversión (FBCF)": "166.2_FBKF_DESA_2004_T_16",
    "Exportaciones": "166.2_EXPO_DESA_2004_T_16",
    "Importaciones": "166.2_IMPO_DESA_2004_T_16",
}

# Varios IDs candidatos para IPI e ISAC por si uno deja de responder en datos.gob.ar
IPI_CANDIDATOS = [
    {"IPI Manufacturero": "453.1_SERIE_DESE_0_0_24_53"},
    {"IPI Manufacturero": "453.1_SERIE_ORIN_0_0_14_53"},
]

ISAC_CANDIDATOS = [
    {"ISAC (Construcción)": "116.4_ISAC_DESA_2004_M_12"},
    {"ISAC (Construcción)": "116.3_ISAC_2004_M_12"},
]

SERIES_LABORAL = {
    "Desocupación (%)": "42.3_EPH_PUNTUATOTAL_0_M_30",
}

# Datos oficiales INDEC — Informe de avance del nivel de actividad (3° trim. 2026)
PBI_OFICIAL_RESUMEN = pd.DataFrame({
    "Trimestre": ["3T 2025", "4T 2025", "1T 2026", "2T 2026", "3T 2026"],
    "Desestacionalizado (q/q %)": [0.9, 0.7, 0.7, -1.0, -1.6],
    "Tendencia-Ciclo (q/q %)": [0.4, 0.5, 0.6, 0.2, -0.2],
    "Interanual (i.a. %)": [3.2, 2.2, 2.4, 1.9, -1.3],
}).set_index("Trimestre")

PBI_COMPONENTES_3T26 = pd.DataFrame({
    "Componente": ["Consumo privado", "Gasto público", "Inversión (FBCF)", "Exportaciones", "Importaciones"],
    "Interanual (%)": [-0.8, -3.9, -11.3, 1.2, -6.9],
    "Desest. trimestral (%)": [0.9, 0.2, -4.1, -3.0, 0.1],
}).set_index("Componente")

# Datos oficiales INDEC — Mercado de trabajo EPH (31 aglomerados urbanos, 3T 2025 - 3T 2026)
EPH_OFICIAL = pd.DataFrame({
    "Trimestre": ["3T 2025", "4T 2025", "1T 2026", "2T 2026", "3T 2026"],
    "Actividad (%)": [48.6, 48.6, 48.6, 48.9, 48.6],
    "Empleo (%)": [45.4, 45.0, 44.8, 45.0, 44.6],
    "Desocupación (%)": [6.6, 7.5, 7.8, 7.9, 8.3],
    "Subocupación (%)": [10.9, 11.3, 11.1, 11.5, 11.5],
    "Informalidad (%)": [43.3, 43.0, 44.2, 45.0, 44.1],
}).set_index("Trimestre")


@st.cache_data(ttl=3600, show_spinner=False)
def _fetch_datos_gob(ids_map: dict[str, str], start_date: str = "2016-01-01") -> tuple[pd.DataFrame, list[str]]:
    params = {
        "ids": ",".join(ids_map.values()),
        "start_date": start_date,
        "limit": 5000,
        "format": "json",
    }
    try:
        r = requests.get(API_SERIES_URL, params=params, timeout=20)
        if r.status_code != 200:
            return pd.DataFrame(), [f"HTTP {r.status_code}"]
        payload = r.json()
    except Exception as exc:
        return pd.DataFrame(), [str(exc)]

    data = payload.get("data", [])
    meta = payload.get("meta", [])
    if not data or len(meta) < 2:
        return pd.DataFrame(), ["Respuesta vacía"]

    returned_ids = [m.get("field", {}).get("id") for m in meta[1:]]
    id_to_name = {v: k for k, v in ids_map.items()}
    cols = ["fecha"] + [id_to_name.get(rid, rid) for rid in returned_ids]

    df = pd.DataFrame(data, columns=cols)
    df["fecha"] = pd.to_datetime(df["fecha"])
    df = df.set_index("fecha").sort_index()
    for c in df.columns:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df, []


def _fetch_con_fallback(candidatos: list[dict[str, str]], start_date: str = "2018-01-01") -> pd.DataFrame:
    for cand in candidatos:
        df, _ = _fetch_datos_gob(cand, start_date=start_date)
        if not df.empty and not df.dropna(how="all").empty:
            return df
    return pd.DataFrame()


def render_emae_sectores():
    st.markdown("### Desempeño de sectores (EMAE) — Comparativa interanual multi-año")
    df, _ = _fetch_datos_gob(SERIES_EMAE_SECTORES, start_date="2017-01-01")
    if df.empty:
        st.warning("No se pudieron cargar las series sectoriales del EMAE en esta consulta.")
        return

    df_ia = (df.pct_change(12) * 100).dropna(how="all")
    if df_ia.empty:
        st.warning("No hay suficientes datos para calcular variaciones interanuales.")
        return

    ultima_fecha = df_ia.index[-1]
    anios_sel = st.multiselect(
        "Comparar el mismo mes contra años anteriores (siempre interanual)",
        options=[0, 1, 2, 3, 4, 5],
        default=[0, 1, 2],
        format_func=lambda a: (
            f"Último dato ({ultima_fecha.strftime('%b %Y')})"
            if a == 0
            else f"{a} año{'s' if a > 1 else ''} atrás ({ultima_fecha.strftime('%b')} {ultima_fecha.year - a})"
        ),
    )

    fig = go.Figure()
    sectores = list(df_ia.columns)
    for a in sorted(anios_sel, reverse=True):
        fecha_obj = ultima_fecha - pd.DateOffset(years=a)
        fila = df_ia[df_ia.index == fecha_obj]
        if fila.empty:
            continue
        fig.add_trace(
            go.Bar(
                name=fecha_obj.strftime("%b %Y"),
                x=sectores,
                y=[fila[s].iloc[0] for s in sectores],
            )
        )

    fig.update_layout(barmode="group")
    fig.update_yaxes(title_text="Variación interanual (%)")
    fig = aplicar_estilo_grafico(
        fig,
        titulo="EMAE — Desempeño sectorial interanual",
        subtitulo=f"Comparativa del mes de {ultima_fecha.strftime('%B')} hasta 5 años atrás",
        fuente="INDEC / datos.gob.ar",
    )
    st.plotly_chart(fig, use_container_width=True)


def render_pbi():
    st.markdown("### Producto Bruto Interno (PBI) — Trimestral")
    df_niv, _ = _fetch_datos_gob(SERIES_PBI_NIVELES, start_date="2016-01-01")

    # 1) Barras verticales: variación desestacionalizada q/q e interanual
    if not df_niv.empty and "Desestacionalizado" in df_niv.columns:
        df_var = pd.DataFrame(index=df_niv.index)
        df_var["Desestacionalizado (q/q %)"] = df_niv["Desestacionalizado"].pct_change() * 100
        if "Original" in df_niv.columns:
            df_var["Interanual (i.a. %)"] = df_niv["Original"].pct_change(4) * 100
        df_var = df_var.dropna(how="all").tail(20)
        etiquetas = [f"{d.year}-T{(d.month - 1)//3 + 1}" for d in df_var.index]
    else:
        df_var = PBI_OFICIAL_RESUMEN[["Desestacionalizado (q/q %)", "Interanual (i.a. %)"]]
        etiquetas = list(df_var.index)
        st.caption("Mostrando últimos 5 trimestres oficiales del informe técnico del INDEC (3T 2026).")

    fig_bar = go.Figure()
    for col in df_var.columns:
        fig_bar.add_trace(go.Bar(x=etiquetas, y=df_var[col], name=col))
    fig_bar.update_layout(barmode="group")
    fig_bar.update_yaxes(title_text="Variación (%)")
    fig_bar = aplicar_estilo_grafico(
        fig_bar,
        titulo="PBI — Variación trimestral desestacionalizada e interanual",
        subtitulo="Barras verticales en porcentaje",
        fuente="INDEC (Informe de avance del nivel de actividad)",
    )
    st.plotly_chart(fig_bar, use_container_width=True)

    # 2) Componentes del gasto (Consumo, Gasto Público, Inversión, Exportaciones Netas)
    df_gasto, _ = _fetch_datos_gob(SERIES_PBI_GASTO, start_date="2016-01-01")
    if not df_gasto.empty:
        if "Exportaciones" in df_gasto.columns and "Importaciones" in df_gasto.columns:
            df_gasto["Exportaciones netas"] = df_gasto["Exportaciones"] - df_gasto["Importaciones"]
        cols_g = [c for c in ["Consumo privado", "Consumo público", "Inversión (FBCF)", "Exportaciones netas"] if c in df_gasto.columns]
        df_g_ia = (df_gasto[cols_g].pct_change(4) * 100).dropna(how="all").tail(16)
        et_g = [f"{d.year}-T{(d.month - 1)//3 + 1}" for d in df_g_ia.index]
        fig_g = go.Figure()
        for c in cols_g:
            fig_g.add_trace(go.Bar(x=et_g, y=df_g_ia[c], name=c))
        fig_g.update_layout(barmode="group")
        fig_g.update_yaxes(title_text="Variación interanual (%)")
    else:
        fig_g = go.Figure()
        for col in PBI_COMPONENTES_3T26.columns:
            fig_g.add_trace(go.Bar(x=PBI_COMPONENTES_3T26.index, y=PBI_COMPONENTES_3T26[col], name=col))
        fig_g.update_layout(barmode="group")
        fig_g.update_yaxes(title_text="Variación (%) — 3T 2026")

    fig_g = aplicar_estilo_grafico(
        fig_g,
        titulo="PBI — Componentes de la demanda agregada",
        subtitulo="Consumo privado, Gasto público, Inversión (FBCF), Exportaciones e Importaciones",
        fuente="INDEC (Cuentas Nacionales)",
    )
    st.plotly_chart(fig_g, use_container_width=True)

    # 3) Líneas: Original, Tendencia-Ciclo y Desestacionalizado
    if not df_niv.empty:
        fig_lin = go.Figure()
        for col in ["Original", "Desestacionalizado", "Tendencia-Ciclo"]:
            if col in df_niv.columns:
                fig_lin.add_trace(
                    go.Scatter(x=df_niv.index, y=df_niv[col], mode="lines", name=col, line=dict(width=2.2))
                )
        fig_lin.update_yaxes(title_text="Millones de pesos de 2004")
        fig_lin = aplicar_estilo_grafico(
            fig_lin,
            titulo="PBI — Original, Tendencia-Ciclo y Desestacionalizado",
            subtitulo="A precios constantes de 2004",
            fuente="INDEC / datos.gob.ar",
        )
        st.plotly_chart(fig_lin, use_container_width=True)


def render_ipi_isac_y_laboral():
    col1, col2 = st.columns(2)
    with col1:
        st.markdown("### IPI Manufacturero")
        df_ipi = _fetch_con_fallback(IPI_CANDIDATOS, start_date="2018-01-01")
        if df_ipi.empty:
            st.warning("Los datos del IPI Manufacturero no respondieron en esta consulta.")
        else:
            fig = go.Figure(go.Scatter(x=df_ipi.index, y=df_ipi.iloc[:, 0], mode="lines", name="IPI"))
            fig = aplicar_estilo_grafico(fig, "IPI Manufacturero", "Serie mensual", "INDEC / datos.gob.ar")
            st.plotly_chart(fig, use_container_width=True)

    with col2:
        st.markdown("### ISAC (Construcción)")
        df_isac = _fetch_con_fallback(ISAC_CANDIDATOS, start_date="2018-01-01")
        if df_isac.empty:
            st.warning("Los datos del ISAC (Construcción) no respondieron en esta consulta.")
        else:
            fig = go.Figure(go.Scatter(x=df_isac.index, y=df_isac.iloc[:, 0], mode="lines", name="ISAC"))
            fig = aplicar_estilo_grafico(fig, "ISAC — Construcción", "Serie mensual", "INDEC / datos.gob.ar")
            st.plotly_chart(fig, use_container_width=True)

    st.markdown("### Mercado Laboral (EPH — Total 31 aglomerados urbanos)")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Desocupación (3T 2026)", "8,3%", "+1,7 p.p. i.a.")
    c2.metric("Actividad (3T 2026)", "48,6%")
    c3.metric("Empleo (3T 2026)", "44,6%", "-0,8 p.p. i.a.")
    c4.metric("Informalidad (3T 2026)", "44,1%")

    fig_lab = go.Figure()
    fig_lab.add_trace(
        go.Scatter(
            x=EPH_OFICIAL.index,
            y=EPH_OFICIAL["Desocupación (%)"],
            mode="lines+markers",
            name="Desocupación abierta (%)",
            line=dict(width=2.5, color="#ef4444"),
        )
    )
    fig_lab.add_trace(
        go.Scatter(
            x=EPH_OFICIAL.index,
            y=EPH_OFICIAL["Subocupación (%)"],
            mode="lines+markers",
            name="Subocupación (%)",
            line=dict(width=2.2, color="#f59e0b"),
        )
    )
    fig_lab.update_yaxes(title_text="% de la PEA")
    fig_lab = aplicar_estilo_grafico(
        fig_lab,
        titulo="Tasa de Desocupación y Subocupación (Total 31 aglomerados)",
        subtitulo="Serie oficial EPH (3T 2025 – 3T 2026)",
        fuente="INDEC, Dirección de Encuesta Permanente de Hogares",
    )
    st.plotly_chart(fig_lab, use_container_width=True)


def show():
    """Punto de entrada estándar compatible con views/."""
    st.subheader("Actividad Económica y Empleo")
    render_emae_sectores()
    st.divider()
    render_pbi()
    st.divider()
    render_ipi_isac_y_laboral()
