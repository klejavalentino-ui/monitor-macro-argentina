# views/inflacion.py
import requests
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from charts_config import aplicar_estilo_grafico

API_SERIES_URL = "https://apis.datos.gob.ar/series/api/series/"

# IDs de referencia en datos.gob.ar para SIPM (IPIM, IPIB, IPP)
SERIES_SIPM = {
    "IPIM": "445.1_NIVEL_GENERAL_2015_0_13",
    "IPIB": "445.2_NIVEL_GENERAL_2015_0_13",
    "IPP": "445.3_NIVEL_GENERAL_2015_0_13",
}


@st.cache_data(ttl=3600, show_spinner=False)
def _fetch_datos_gob(ids_map: dict[str, str], start_date: str = "2018-01-01") -> tuple[pd.DataFrame, list[str]]:
    errores: list[str] = []
    params = {
        "ids": ",".join(ids_map.values()),
        "start_date": start_date,
        "limit": 5000,
        "format": "json",
    }
    try:
        r = requests.get(API_SERIES_URL, params=params, timeout=20)
        if r.status_code != 200:
            return pd.DataFrame(), [f"datos.gob.ar respondió HTTP {r.status_code}"]
        payload = r.json()
    except Exception as exc:
        return pd.DataFrame(), [f"Error de conexión con datos.gob.ar: {exc}"]

    data = payload.get("data", [])
    meta = payload.get("meta", [])
    if not data or len(meta) < 2:
        return pd.DataFrame(), ["La API devolvió una respuesta vacía."]

    returned_ids = [m.get("field", {}).get("id") for m in meta[1:]]
    id_to_name = {v: k for k, v in ids_map.items()}
    cols = ["fecha"] + [id_to_name.get(rid, rid) for rid in returned_ids]

    df = pd.DataFrame(data, columns=cols)
    df["fecha"] = pd.to_datetime(df["fecha"])
    df = df.set_index("fecha").sort_index()
    for c in df.columns:
        df[c] = pd.to_numeric(df[c], errors="coerce")

    for name, sid in ids_map.items():
        if name not in df.columns or df[name].dropna().empty:
            errores.append(f"Serie no disponible: {name} ({sid})")
    return df, errores


def render_precios_mayoristas():
    st.subheader("Precios Mayoristas (SIPM): IPIM, IPIB e IPP")

    df_idx, errores = _fetch_datos_gob(SERIES_SIPM, start_date="2018-01-01")
    if df_idx.empty:
        st.error("No se pudieron cargar los datos de precios mayoristas desde datos.gob.ar.")
        for e in errores:
            st.caption(f"• {e}")
        return

    if errores:
        with st.expander("Detalle de series que no respondieron"):
            for e in errores:
                st.write(f"- {e}")

    disponibles = [c for c in ["IPIM", "IPIB", "IPP"] if c in df_idx.columns and not df_idx[c].dropna().empty]
    c1, c2 = st.columns([2, 1])
    with c1:
        seleccion = st.multiselect(
            "Series a graficar en conjunto",
            options=disponibles,
            default=disponibles,
        )
    with c2:
        modo = st.radio(
            "Vista",
            options=["Mensual (%)", "Interanual (%)", "Índice (nivel)"],
            horizontal=True,
        )

    if not seleccion:
        st.info("Seleccioná al menos un índice para visualizar el gráfico.")
        return

    # KPIs del último dato disponible
    cols_kpi = st.columns(len(seleccion))
    for i, nombre in enumerate(seleccion):
        s = df_idx[nombre].dropna()
        if len(s) >= 13:
            var_m = (s.iloc[-1] / s.iloc[-2] - 1) * 100
            var_ia = (s.iloc[-1] / s.iloc[-13] - 1) * 100
            fecha_str = s.index[-1].strftime("%b %Y")
            cols_kpi[i].metric(
                label=f"{nombre} ({fecha_str})",
                value=f"{var_m:.2f}% m/m",
                delta=f"{var_ia:.1f}% i.a.",
            )

    if modo == "Mensual (%)":
        df_plot = df_idx[seleccion].pct_change() * 100
        y_label = "Variación mensual (%)"
    elif modo == "Interanual (%)":
        df_plot = df_idx[seleccion].pct_change(12) * 100
        y_label = "Variación interanual (%)"
    else:
        df_plot = df_idx[seleccion].copy()
        y_label = "Nivel del índice"

    df_plot = df_plot.dropna(how="all")

    colores = {"IPIM": "#3b82f6", "IPIB": "#f59e0b", "IPP": "#10b981"}
    fig = go.Figure()
    for nombre in seleccion:
        if nombre in df_plot.columns:
            fig.add_trace(
                go.Scatter(
                    x=df_plot.index,
                    y=df_plot[nombre],
                    mode="lines",
                    name=nombre,
                    line=dict(width=2.3, color=colores.get(nombre)),
                )
            )
    fig.update_yaxes(title_text=y_label)
    fig = aplicar_estilo_grafico(
        fig,
        titulo=f"Índices de Precios Mayoristas — {modo}",
        subtitulo="IPIM (precios con impuestos), IPIB (precios básicos) e IPP (productor)",
        fuente="INDEC / datos.gob.ar",
    )
    st.plotly_chart(fig, use_container_width=True)

    # Datos adicionales debajo del gráfico
    st.markdown("#### Resumen de variaciones recientes (últimos 12 meses)")
    df_tabla = pd.DataFrame(index=df_idx.index)
    for nombre in seleccion:
        df_tabla[f"{nombre} (m/m %)"] = (df_idx[nombre].pct_change() * 100).round(2)
        df_tabla[f"{nombre} (i.a. %)"] = (df_idx[nombre].pct_change(12) * 100).round(2)
        df_tabla[f"{nombre} (Acum. año %)"] = (
            df_idx[nombre].groupby(df_idx.index.year).transform(lambda x: (x / x.iloc[0] - 1) * 100)
        ).round(2)

    st.dataframe(
        df_tabla.dropna(how="all").tail(12).sort_index(ascending=False),
        use_container_width=True,
    )


def show():
    """Punto de entrada estándar compatible con views/."""
    render_precios_mayoristas()
