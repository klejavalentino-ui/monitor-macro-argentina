from concurrent.futures import ThreadPoolExecutor

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from utils import (
    AZUL, MARINO, TERRACOTA, OCRE, VERDE, GRIS, BORDO, CELESTE, TEAL_OSCURO,
    fmt_ar, fmt_mes_es, fmt_trim_es, obtener_rango_fechas, estilizar_fig,
    cargar_ica_mensual, cargar_ica_paises, cargar_ica_volumenes_precios,
    cargar_balanza_pagos, cargar_pii_trimestral
)

st.header("Comercio Exterior y Balanza de Pagos")
st.caption("Elaboración: Valentino Kleja  ·  Fuentes oficiales: INDEC (ICA, Índices de Precios y Cantidades, Balanza de Pagos y Posición de Inversión Internacional) vía datos.gob.ar")

f_ini, f_fin_limite = obtener_rango_fechas()

# Descarga concurrente de los 5 bloques oficiales (cacheados 12–24h tras la primera consulta)
def _safe(fn, default):
    try:
        return fn()
    except Exception:
        return default

with ThreadPoolExecutor(max_workers=5) as ex:
    fut_ica = ex.submit(_safe, cargar_ica_mensual, pd.DataFrame())
    fut_paises = ex.submit(_safe, cargar_ica_paises, (pd.DataFrame(), []))
    fut_vol = ex.submit(_safe, cargar_ica_volumenes_precios, pd.DataFrame())
    fut_bp = ex.submit(_safe, cargar_balanza_pagos, pd.DataFrame())
    fut_pii = ex.submit(_safe, cargar_pii_trimestral, pd.DataFrame())

    df_ica = fut_ica.result()
    df_paises, lista_paises = fut_paises.result()
    df_vol = fut_vol.result()
    df_bp = fut_bp.result()
    df_pii = fut_pii.result()

tab_bal, tab_sec, tab_paises, tab_vol, tab_bp = st.tabs([
    "Balanza Comercial (ICA)",
    "Sectores (Rubros y Usos)",
    "Socios Comerciales (Países)",
    "Volúmenes y Precios",
    "Balanza de Pagos y PII"
])

# ==================== TAB 1: BALANZA COMERCIAL (ICA) ====================
with tab_bal:
    if df_ica.empty:
        st.info("Los datos mensuales de Comercio Exterior (ICA) no respondieron en esta consulta.")
    else:
        bal_f = df_ica[(df_ica["fecha"] >= f_ini) & (df_ica["fecha"] <= f_fin_limite)].copy()
        if bal_f.empty:
            bal_f = df_ica.tail(24).copy()

        ult = bal_f.iloc[-1]
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Último mes oficial", fmt_mes_es(ult["fecha"]))
        k2.metric(
            "Exportaciones (FOB)",
            f"USD {fmt_ar(ult['expo'], 0)} M",
            delta=f"Acum. 12M: USD {fmt_ar(ult['expo_12m'], 0)} M" if pd.notna(ult.get("expo_12m")) else None,
            delta_color="off"
        )
        k3.metric(
            "Importaciones (CIF)",
            f"USD {fmt_ar(ult['impo'], 0)} M",
            delta=f"Acum. 12M: USD {fmt_ar(ult['impo_12m'], 0)} M" if pd.notna(ult.get("impo_12m")) else None,
            delta_color="off"
        )
        k4.metric(
            "Saldo Comercial del Mes",
            f"USD {fmt_ar(ult['saldo'], 0)} M",
            delta=f"Acum. 12M: USD {fmt_ar(ult['saldo_12m'], 0)} M" if pd.notna(ult.get("saldo_12m")) else None,
            delta_color="off"
        )

        fig_ica = go.Figure()
        fig_ica.add_trace(go.Bar(
            x=bal_f["fecha"], y=bal_f["saldo"], name="Saldo Comercial (Mill. USD)",
            marker_color=[VERDE if v >= 0 else TERRACOTA for v in bal_f["saldo"]], opacity=0.55
        ))
        fig_ica.add_trace(go.Scatter(x=bal_f["fecha"], y=bal_f["expo"], name="Exportaciones FOB", line=dict(color=AZUL, width=2.5)))
        fig_ica.add_trace(go.Scatter(x=bal_f["fecha"], y=bal_f["impo"], name="Importaciones CIF", line=dict(color=BORDO, width=2.2, dash="dot")))
        fig_ica.add_hline(y=0, line_color=GRIS, line_width=1)
        fig_ica = estilizar_fig(fig_ica, titulo_y="Millones de USD", dec_hover=0, fuente="INDEC (ICA) / datos.gob.ar")
        fig_ica.update_layout(title="Intercambio Comercial Argentino — Exportaciones, Importaciones y Saldo Mensual (Mill. USD)")
        st.plotly_chart(fig_ica, use_container_width=True)

        # Saldo acumulado 12 meses
        bal_12 = bal_f.dropna(subset=["saldo_12m"])
        if not bal_12.empty:
            fig_12 = go.Figure(go.Scatter(
                x=bal_12["fecha"], y=bal_12["saldo_12m"], name="Saldo Acumulado 12M (Mill. USD)",
                mode="lines", line=dict(color=MARINO, width=2.6),
                fill="tozeroy", fillcolor="rgba(29,53,87,0.10)"
            ))
            fig_12.add_hline(y=0, line_color=GRIS, line_width=1)
            fig_12 = estilizar_fig(fig_12, titulo_y="Millones de USD (12M)", zoom_y=True, dec_hover=0, fuente="INDEC (ICA)")
            fig_12.update_layout(title="Saldo Comercial Acumulado Móvil de 12 Meses (Millones de USD)")
            st.plotly_chart(fig_12, use_container_width=True)

# ==================== TAB 2: SECTORES (RUBROS DE EXPO Y USOS DE IMPO) ====================
with tab_sec:
    if df_ica.empty:
        st.info("No se pudieron cargar los datos sectoriales del ICA.")
    else:
        sec_f = df_ica[(df_ica["fecha"] >= f_ini) & (df_ica["fecha"] <= f_fin_limite)].copy()
        if sec_f.empty:
            sec_f = df_ica.tail(24).copy()

        # --- Bloque A: Exportaciones por Grandes Rubros ---
        st.subheader("1. ¿Qué sectores exportan más? — Grandes Rubros de Exportación (FOB)")
        rubros_expo = [
            ("pp", "Productos Primarios (PP)", VERDE),
            ("moa", "Manuf. Agropecuarias (MOA)", AZUL),
            ("moi", "Manuf. Industriales (MOI)", MARINO),
            ("cye", "Combustibles y Energía (CyE)", OCRE),
        ]
        rubros_disp = [(c, nom, col) for c, nom, col in rubros_expo if c in sec_f.columns and sec_f[c].notna().any()]

        if rubros_disp:
            tot_e = {nom: float(sec_f[c].sum()) for c, nom, _ in rubros_disp}
            sum_e = sum(tot_e.values()) or 1.0
            k_cols = st.columns(len(rubros_disp))
            for idx, (c, nom, _) in enumerate(rubros_disp):
                val_tot = tot_e[nom]
                k_cols[idx].metric(nom, f"USD {fmt_ar(val_tot, 0)} M", delta=f"{fmt_ar(val_tot / sum_e * 100, 1)}% del período", delta_color="off")

            col_e1, col_e2 = st.columns([1.65, 1.0])
            with col_e1:
                fig_re = go.Figure()
                for c, nom, color in rubros_disp:
                    fig_re.add_trace(go.Bar(x=sec_f["fecha"], y=sec_f[c], name=nom, marker_color=color))
                fig_re = estilizar_fig(fig_re, titulo_y="Millones de USD", dec_hover=0, fuente="INDEC (ICA)")
                fig_re.update_layout(barmode="stack", title="Evolución Mensual de Exportaciones por Gran Rubro (Mill. USD)")
                st.plotly_chart(fig_re, use_container_width=True)

            with col_e2:
                fig_pe = go.Figure(go.Pie(
                    labels=[nom for _, nom, _ in rubros_disp],
                    values=[tot_e[nom] for _, nom, _ in rubros_disp],
                    hole=0.52,
                    marker_colors=[color for _, _, color in rubros_disp]
                ))
                fig_pe.update_layout(title="Participación Exportadora en el Período", margin=dict(t=55, b=20, l=10, r=10))
                st.plotly_chart(fig_pe, use_container_width=True)

        # --- Bloque B: Importaciones por Usos Económicos ---
        st.markdown("---")
        st.subheader("2. ¿Qué sectores importan más? — Usos Económicos de Importación (CIF)")
        usos_impo = [
            ("imp_bi", "Bienes Intermedios", MARINO),
            ("imp_bk", "Bienes de Capital", AZUL),
            ("imp_piezas", "Piezas y Accesorios (BK)", CELESTE),
            ("imp_cons", "Bienes de Consumo", OCRE),
            ("imp_comb", "Combustibles y Lubricantes", TERRACOTA),
            ("imp_vehic", "Vehículos Automotores", VERDE),
        ]
        usos_disp = [(c, nom, col) for c, nom, col in usos_impo if c in sec_f.columns and sec_f[c].notna().any()]

        if usos_disp:
            tot_i = {nom: float(sec_f[c].sum()) for c, nom, _ in usos_disp}
            sum_i = sum(tot_i.values()) or 1.0
            df_u_rank = pd.DataFrame({
                "Uso Económico": list(tot_i.keys()),
                "Mill_USD": list(tot_i.values()),
                "Pct": [v / sum_i * 100.0 for v in tot_i.values()],
            }).sort_values("Mill_USD")

            col_i1, col_i2 = st.columns([1.65, 1.0])
            with col_i1:
                fig_ri = go.Figure()
                for c, nom, color in usos_disp:
                    fig_ri.add_trace(go.Bar(x=sec_f["fecha"], y=sec_f[c], name=nom, marker_color=color))
                fig_ri = estilizar_fig(fig_ri, titulo_y="Millones de USD", dec_hover=0, fuente="INDEC (ICA)")
                fig_ri.update_layout(barmode="stack", title="Evolución Mensual de Importaciones por Uso Económico (Mill. USD)")
                st.plotly_chart(fig_ri, use_container_width=True)

            with col_i2:
                fig_pi = go.Figure(go.Bar(
                    x=df_u_rank["Mill_USD"], y=df_u_rank["Uso Económico"], orientation="h",
                    marker_color=AZUL,
                    text=[f"USD {fmt_ar(v, 0)} M ({fmt_ar(p, 1)}%)" for v, p in zip(df_u_rank["Mill_USD"], df_u_rank["Pct"])],
                    textposition="outside", cliponaxis=False,
                    hovertemplate="<b>%{y}</b>: USD %{x:,.0f} M<extra></extra>"
                ))
                vmax_i = float(df_u_rank["Mill_USD"].max()) if not df_u_rank.empty else 1000
                fig_pi = estilizar_fig(fig_pi, titulo_x="Millones de USD acumulados", es_fecha=False, horizontal=True, dec_hover=0, fuente="INDEC (ICA)")
                fig_pi.update_layout(title="Ranking de Importaciones por Uso (Período)")
                fig_pi.update_xaxes(range=[0, vmax_i * 1.45])
                st.plotly_chart(fig_pi, use_container_width=True)

        with st.expander("¿Qué incluye cada rubro de exportación y uso económico de importación?"):
            st.markdown(
                "- **Exportaciones (FOB):** **PP** (granos, oleaginosas, frutas, pesca sin procesar), **MOA** (harina y aceite de soja, carnes, lácteos, vino), **MOI** (autos, autopartes, químicos, acero, maquinaria) y **CyE** (petróleo crudo, gas natural, energía — impulsado por Vaca Muerta).\n"
                "- **Importaciones (CIF):** **Bienes Intermedios** (insumos industriales, químicos, metales), **Bienes de Capital** (maquinaria y equipos productivos), **Piezas y Accesorios** (autopartes y repuestos), **Bienes de Consumo** (bienes finales), **Combustibles y Lubricantes**, y **Vehículos Automotores de Pasajeros**."
            )

# ==================== TAB 3: SOCIOS COMERCIALES (PAÍSES) ====================
with tab_paises:
    if df_paises.empty or not lista_paises:
        st.info("Los datos bilaterales por país (INDEC) no respondieron en esta consulta.")
    else:
        ventana_p = st.radio(
            "Ventana de análisis bilateral:",
            ["Últimos 4 trimestres (12M)", "Último trimestre oficial", "Todo el rango seleccionado"],
            horizontal=True,
            key="ventana_paises"
        )
        if ventana_p == "Último trimestre oficial":
            sub_p = df_paises.tail(1)
            etq_p = fmt_trim_es(sub_p["fecha"].iloc[-1])
        elif ventana_p == "Últimos 4 trimestres (12M)":
            sub_p = df_paises.tail(4)
            etq_p = f"{fmt_trim_es(sub_p['fecha'].iloc[0])} – {fmt_trim_es(sub_p['fecha'].iloc[-1])}"
        else:
            sub_p = df_paises[(df_paises["fecha"] >= f_ini) & (df_paises["fecha"] <= f_fin_limite)]
            if sub_p.empty:
                sub_p = df_paises.tail(4)
            etq_p = f"{fmt_trim_es(sub_p['fecha'].iloc[0])} – {fmt_trim_es(sub_p['fecha'].iloc[-1])}"

        filas_p = []
        for pais in lista_paises:
            e_val = float(sub_p[f"expo_{pais}"].sum()) if f"expo_{pais}" in sub_p.columns else 0.0
            i_val = float(sub_p[f"impo_{pais}"].sum()) if f"impo_{pais}" in sub_p.columns else 0.0
            filas_p.append({"País": pais, "Exportaciones": e_val, "Importaciones": i_val, "Saldo": e_val - i_val})
        df_rank_p = pd.DataFrame(filas_p)

        top_exp = df_rank_p.sort_values("Exportaciones", ascending=False).iloc[0]
        top_imp = df_rank_p.sort_values("Importaciones", ascending=False).iloc[0]
        top_sup = df_rank_p.sort_values("Saldo", ascending=False).iloc[0]
        top_def = df_rank_p.sort_values("Saldo", ascending=True).iloc[0]

        p1, p2, p3, p4 = st.columns(4)
        p1.metric(f"Principal destino Expo ({etq_p})", top_exp["País"], delta=f"USD {fmt_ar(top_exp['Exportaciones'], 0)} M", delta_color="off")
        p2.metric("Principal origen Impo", top_imp["País"], delta=f"USD {fmt_ar(top_imp['Importaciones'], 0)} M", delta_color="off")
        p3.metric("Mayor Superávit Bilateral", top_sup["País"], delta=f"+USD {fmt_ar(top_sup['Saldo'], 0)} M", delta_color="off")
        p4.metric("Mayor Déficit Bilateral", top_def["País"], delta=f"USD {fmt_ar(top_def['Saldo'], 0)} M", delta_color="off")

        col_p1, col_p2 = st.columns(2)
        with col_p1:
            r_exp = df_rank_p.sort_values("Exportaciones")
            fig_pe = go.Figure(go.Bar(
                x=r_exp["Exportaciones"], y=r_exp["País"], orientation="h",
                marker_color=AZUL,
                text=r_exp["Exportaciones"].apply(lambda v: f"USD {fmt_ar(v, 0)} M"),
                textposition="outside", cliponaxis=False,
                hovertemplate="<b>%{y}</b>: USD %{x:,.0f} M<extra></extra>"
            ))
            fig_pe = estilizar_fig(fig_pe, titulo_x="Millones de USD (FOB)", es_fecha=False, horizontal=True, dec_hover=0, altura=460, fuente="INDEC / datos.gob.ar")
            fig_pe.update_layout(title=f"¿A qué países exportamos más? ({etq_p})")
            fig_pe.update_xaxes(range=[0, float(r_exp["Exportaciones"].max()) * 1.32])
            st.plotly_chart(fig_pe, use_container_width=True)

        with col_p2:
            r_imp = df_rank_p.sort_values("Importaciones")
            fig_pi = go.Figure(go.Bar(
                x=r_imp["Importaciones"], y=r_imp["País"], orientation="h",
                marker_color=BORDO,
                text=r_imp["Importaciones"].apply(lambda v: f"USD {fmt_ar(v, 0)} M"),
                textposition="outside", cliponaxis=False,
                hovertemplate="<b>%{y}</b>: USD %{x:,.0f} M<extra></extra>"
            ))
            fig_pi = estilizar_fig(fig_pi, titulo_x="Millones de USD", es_fecha=False, horizontal=True, dec_hover=0, altura=460, fuente="INDEC / datos.gob.ar")
            fig_pi.update_layout(title=f"¿De qué países importamos más? ({etq_p})")
            fig_pi.update_xaxes(range=[0, float(r_imp["Importaciones"].max()) * 1.32])
            st.plotly_chart(fig_pi, use_container_width=True)

        # Saldo comercial bilateral por país
        r_sal = df_rank_p.sort_values("Saldo")
        fig_ps = go.Figure(go.Bar(
            x=r_sal["Saldo"], y=r_sal["País"], orientation="h",
            marker_color=[VERDE if v >= 0 else TERRACOTA for v in r_sal["Saldo"]],
            text=r_sal["Saldo"].apply(lambda v: f"{'+' if v >= 0 else ''}USD {fmt_ar(v, 0)} M"),
            textposition="outside", cliponaxis=False,
            hovertemplate="<b>%{y}</b>: USD %{x:,.0f} M<extra></extra>"
        ))
        fig_ps.add_vline(x=0, line_color=GRIS, line_width=1)
        smin, smax = float(r_sal["Saldo"].min()), float(r_sal["Saldo"].max())
        spad = max((smax - smin) * 0.22, 500.0)
        fig_ps = estilizar_fig(fig_ps, titulo_x="Saldo Comercial (Millones de USD)", es_fecha=False, horizontal=True, dec_hover=0, altura=470, fuente="INDEC / datos.gob.ar")
        fig_ps.update_layout(title=f"Saldo Comercial Bilateral por País — Superávit vs. Déficit ({etq_p})")
        fig_ps.update_xaxes(range=[min(smin - spad, -500), max(smax + spad, 500)])
        st.plotly_chart(fig_ps, use_container_width=True)

        st.markdown(f"**Detalle bilateral — {etq_p} (Millones de USD)**")
        tbl_p = df_rank_p.sort_values("Exportaciones", ascending=False).copy()
        tbl_p["Exportaciones (USD M)"] = tbl_p["Exportaciones"].apply(lambda x: fmt_ar(x, 0))
        tbl_p["Importaciones (USD M)"] = tbl_p["Importaciones"].apply(lambda x: fmt_ar(x, 0))
        tbl_p["Saldo (USD M)"] = tbl_p["Saldo"].apply(lambda x: f"{'+' if x >= 0 else ''}{fmt_ar(x, 0)}")
        st.dataframe(tbl_p[["País", "Exportaciones (USD M)", "Importaciones (USD M)", "Saldo (USD M)"]], use_container_width=True, hide_index=True)

# ==================== TAB 4: VOLÚMENES, PRECIOS Y TÉRMINOS DEL INTERCAMBIO ====================
with tab_vol:
    if df_vol.empty:
        st.info("Los índices de precios, cantidades y términos del intercambio no respondieron en esta consulta.")
    else:
        df_vol["trimestre"] = df_vol["fecha"].apply(fmt_trim_es)
        vol_f = df_vol[(df_vol["fecha"] >= f_ini) & (df_vol["fecha"] <= f_fin_limite)].copy()
        if vol_f.empty:
            vol_f = df_vol.tail(16).copy()

        ult_v = vol_f.iloc[-1]
        v1, v2, v3, v4 = st.columns(4)
        v1.metric(
            f"Volumen Exportado ({ult_v['trimestre']})",
            f"{fmt_ar(ult_v['expo_cantidad'], 1)}",
            delta=f"{fmt_ar(ult_v.get('expo_cantidad_ia'), 1)}% i.a." if pd.notna(ult_v.get("expo_cantidad_ia")) else None
        )
        v2.metric(
            "Volumen Importado",
            f"{fmt_ar(ult_v['impo_cantidad'], 1)}",
            delta=f"{fmt_ar(ult_v.get('impo_cantidad_ia'), 1)}% i.a." if pd.notna(ult_v.get("impo_cantidad_ia")) else None
        )
        v3.metric(
            "Precios de Exportación",
            f"{fmt_ar(ult_v['expo_precio'], 1)}",
            delta=f"{fmt_ar(ult_v.get('expo_precio_ia'), 1)}% i.a." if pd.notna(ult_v.get("expo_precio_ia")) else None
        )
        v4.metric(
            "Términos del Intercambio",
            f"{fmt_ar(ult_v['tdi'], 1)}",
            delta=f"{fmt_ar(ult_v.get('tdi_ia'), 1)}% i.a." if pd.notna(ult_v.get("tdi_ia")) else None
        )

        # Gráficos separados: Volúmenes (Cantidades) por un lado, Precios por el otro
        col_v1, col_v2 = st.columns(2)
        with col_v1:
            fig_vq = go.Figure()
            fig_vq.add_trace(go.Scatter(x=vol_f["trimestre"], y=vol_f["expo_cantidad"], name="Volumen Exportado (Cantidades)", mode="lines+markers", line=dict(color=AZUL, width=2.6)))
            fig_vq.add_trace(go.Scatter(x=vol_f["trimestre"], y=vol_f["impo_cantidad"], name="Volumen Importado (Cantidades)", mode="lines+markers", line=dict(color=BORDO, width=2.5)))
            fig_vq.add_hline(y=100, line_dash="dot", line_color=GRIS)
            fig_vq = estilizar_fig(fig_vq, titulo_y="Índice de Cantidades (2004 = 100)", es_fecha=False, zoom_y=True, dec_hover=1, fuente="INDEC / datos.gob.ar")
            fig_vq.update_layout(title="Volúmenes Físicos (Cantidades): Exportaciones vs. Importaciones")
            fig_vq.update_xaxes(tickangle=-35)
            st.plotly_chart(fig_vq, use_container_width=True)

        with col_v2:
            fig_vp = go.Figure()
            fig_vp.add_trace(go.Scatter(x=vol_f["trimestre"], y=vol_f["expo_precio"], name="Precios de Exportación", mode="lines+markers", line=dict(color=VERDE, width=2.6)))
            fig_vp.add_trace(go.Scatter(x=vol_f["trimestre"], y=vol_f["impo_precio"], name="Precios de Importación", mode="lines+markers", line=dict(color=OCRE, width=2.5)))
            fig_vp.add_hline(y=100, line_dash="dot", line_color=GRIS)
            fig_vp = estilizar_fig(fig_vp, titulo_y="Índice de Precios (2004 = 100)", es_fecha=False, zoom_y=True, dec_hover=1, fuente="INDEC / datos.gob.ar")
            fig_vp.update_layout(title="Precios del Comercio Exterior: Exportaciones vs. Importaciones")
            fig_vp.update_xaxes(tickangle=-35)
            st.plotly_chart(fig_vp, use_container_width=True)

        fig_tdi = go.Figure(go.Scatter(
            x=vol_f["trimestre"], y=vol_f["tdi"], name="Términos del Intercambio (2004=100)",
            mode="lines+markers", line=dict(color=TEAL_OSCURO, width=2.6),
            fill="tozeroy", fillcolor="rgba(15,118,110,0.10)"
        ))
        fig_tdi.add_hline(y=100, line_dash="dot", line_color=GRIS)
        fig_tdi = estilizar_fig(fig_tdi, titulo_y="Índice (2004 = 100)", es_fecha=False, zoom_y=True, dec_hover=1, fuente="INDEC / datos.gob.ar")
        fig_tdi.update_layout(title="Índice de Términos del Intercambio (Precio Expo / Precio Impo, Base 2004 = 100)")
        fig_tdi.update_xaxes(tickangle=-35)
        st.plotly_chart(fig_tdi, use_container_width=True)

# ==================== TAB 5: BALANZA DE PAGOS, CUENTA CORRIENTE Y PII ====================
with tab_bp:
    if df_bp.empty:
        st.info("Las series de Balanza de Pagos y Cuenta Corriente (INDEC) no respondieron en esta consulta.")
    else:
        df_bp["trimestre"] = df_bp["fecha"].apply(fmt_trim_es)
        bp_f = df_bp[(df_bp["fecha"] >= f_ini) & (df_bp["fecha"] <= f_fin_limite)].copy()
        if bp_f.empty:
            bp_f = df_bp.tail(16).copy()

        ult_bp = bp_f.iloc[-1]
        st.subheader(f"1. Balanza de Pagos — Principales Resultados ({ult_bp['trimestre']})")
        b1, b2, b3, b4 = st.columns(4)
        b1.metric(
            "Cuenta Corriente",
            f"USD {fmt_ar(ult_bp['cuenta_corriente'], 0)} M",
            delta=f"Acum. 4T: USD {fmt_ar(ult_bp['cc_4t'], 0)} M" if pd.notna(ult_bp.get("cc_4t")) else None,
            delta_color="off"
        )
        b2.metric("Bienes (Saldo FOB-FOB)", f"USD {fmt_ar(ult_bp.get('bienes'), 0)} M")
        b3.metric("Servicios (Turismo, Fletes, SBC)", f"USD {fmt_ar(ult_bp.get('servicios'), 0)} M")
        b4.metric("Ingreso Primario (Intereses/Util.)", f"USD {fmt_ar(ult_bp.get('ingreso_primario'), 0)} M")

        b5, b6, b7, b8 = st.columns(4)
        b5.metric("Cuenta Financiera", f"USD {fmt_ar(ult_bp.get('cuenta_financiera'), 0)} M")
        b6.metric("Inversión Directa (Neta)", f"USD {fmt_ar(ult_bp.get('inversion_directa'), 0)} M")
        b7.metric("Activos de Reserva (Transacc.)", f"USD {fmt_ar(ult_bp.get('var_reservas'), 0)} M")
        b8.metric("Errores y Omisiones", f"USD {fmt_ar(ult_bp.get('errores_omisiones'), 0)} M")

        col_bp1, col_bp2 = st.columns(2)
        with col_bp1:
            fig_cc = go.Figure()
            for col_c, nom_c, color_c in [
                ("bienes", "Bienes", VERDE),
                ("servicios", "Servicios", OCRE),
                ("ingreso_primario", "Ingreso Primario (Intereses/Util.)", TERRACOTA),
                ("ingreso_secundario", "Ingreso Secundario", CELESTE),
            ]:
                if col_c in bp_f.columns and bp_f[col_c].notna().any():
                    fig_cc.add_trace(go.Bar(x=bp_f["trimestre"], y=bp_f[col_c], name=nom_c, marker_color=color_c))
            fig_cc.add_trace(go.Scatter(
                x=bp_f["trimestre"], y=bp_f["cuenta_corriente"],
                name="Cuenta Corriente Total", mode="lines+markers",
                line=dict(color=MARINO, width=2.8)
            ))
            fig_cc.add_hline(y=0, line_color=GRIS, line_width=1)
            fig_cc = estilizar_fig(fig_cc, titulo_y="Millones de USD", es_fecha=False, dec_hover=0, fuente="INDEC (Balanza de Pagos)")
            fig_cc.update_layout(barmode="relative", title="Cuenta Corriente y sus Componentes (Millones de USD)")
            fig_cc.update_xaxes(tickangle=-35)
            st.plotly_chart(fig_cc, use_container_width=True)

        with col_bp2:
            fig_cf = go.Figure()
            for col_c, nom_c, color_c in [
                ("inversion_directa", "Inversión Directa", AZUL),
                ("inversion_cartera", "Inversión de Cartera", OCRE),
                ("otra_inversion", "Otra Inversión (Préstamos/Dep.)", CELESTE),
                ("var_reservas", "Activos de Reserva", VERDE),
            ]:
                if col_c in bp_f.columns and bp_f[col_c].notna().any():
                    fig_cf.add_trace(go.Bar(x=bp_f["trimestre"], y=bp_f[col_c], name=nom_c, marker_color=color_c))
            fig_cf.add_trace(go.Scatter(
                x=bp_f["trimestre"], y=bp_f["cuenta_financiera"],
                name="Cuenta Financiera Total", mode="lines+markers",
                line=dict(color=MARINO, width=2.8)
            ))
            fig_cf.add_hline(y=0, line_color=GRIS, line_width=1)
            fig_cf = estilizar_fig(fig_cf, titulo_y="Millones de USD", es_fecha=False, dec_hover=0, fuente="INDEC (Balanza de Pagos)")
            fig_cf.update_layout(barmode="relative", title="Cuenta Financiera Desagregada (Millones de USD)")
            fig_cf.update_xaxes(tickangle=-35)
            st.plotly_chart(fig_cf, use_container_width=True)

        # Tabla resumen de últimos 8 trimestres de la Balanza de Pagos
        st.markdown("**Resumen trimestral de la Balanza de Pagos (últimos 8 trimestres — Millones de USD)**")
        cols_tbl_bp = [
            ("trimestre", "Trimestre"),
            ("cuenta_corriente", "Cuenta Corriente"),
            ("bienes", "Bienes"),
            ("servicios", "Servicios"),
            ("ingreso_primario", "Ing. Primario"),
            ("ingreso_secundario", "Ing. Secundario"),
            ("cuenta_financiera", "Cta. Financiera"),
            ("inversion_directa", "Inv. Directa"),
            ("inversion_cartera", "Inv. Cartera"),
            ("var_reservas", "Reservas"),
            ("errores_omisiones", "Errores y Om."),
        ]
        tbl_bp = df_bp.tail(8).iloc[::-1].copy()
        out_bp = pd.DataFrame()
        for col_k, nom_k in cols_tbl_bp:
            if col_k in tbl_bp.columns:
                if col_k == "trimestre":
                    out_bp[nom_k] = tbl_bp[col_k]
                else:
                    out_bp[nom_k] = tbl_bp[col_k].apply(lambda v: fmt_ar(v, 0) if pd.notna(v) else "—")
        st.dataframe(out_bp, use_container_width=True, hide_index=True)

    # --- 2. Posición de Inversión Internacional (PII) ---
    if not df_pii.empty:
        st.markdown("---")
        df_pii["trimestre"] = df_pii["fecha"].apply(fmt_trim_es)
        pii_f = df_pii[(df_pii["fecha"] >= f_ini) & (df_pii["fecha"] <= f_fin_limite)].copy()
        if pii_f.empty:
            pii_f = df_pii.tail(16).copy()

        u_pii = pii_f.iloc[-1]
        st.subheader(f"2. Posición de Inversión Internacional Neta (PII — {u_pii['trimestre']})")
        pi1, pi2, pi3, pi4 = st.columns(4)
        pi1.metric(
            "PII Neta Total (Acreedora + / Deudora −)",
            f"USD {fmt_ar(u_pii['pii_neta'], 0)} M"
        )
        pi2.metric("Gobierno General (PII Neta)", f"USD {fmt_ar(u_pii.get('gobierno_gral'), 0)} M")
        pi3.metric("Banco Central — BCRA (PII Neta)", f"USD {fmt_ar(u_pii.get('bcra'), 0)} M")
        pi4.metric("Sector Privado / Otros Sectores", f"USD {fmt_ar(u_pii.get('otros_sectores'), 0)} M")

        col_pi1, col_pi2 = st.columns(2)
        with col_pi1:
            fig_pn = go.Figure(go.Scatter(
                x=pii_f["trimestre"], y=pii_f["pii_neta"] / 1000.0,
                name="PII Neta (Miles de Mill. USD)", mode="lines+markers",
                line=dict(color=MARINO, width=2.7), fill="tozeroy", fillcolor="rgba(29,53,87,0.09)"
            ))
            fig_pn.add_hline(y=0, line_color=GRIS, line_width=1)
            fig_pn = estilizar_fig(fig_pn, titulo_y="Miles de millones de USD", es_fecha=False, zoom_y=True, dec_hover=1, fuente="INDEC (Cuentas Internacionales)")
            fig_pn.update_layout(title="Posición de Inversión Internacional Neta Total (Miles de Mill. USD)")
            fig_pn.update_xaxes(tickangle=-35)
            st.plotly_chart(fig_pn, use_container_width=True)

        with col_pi2:
            fig_ps = go.Figure()
            for col_s, nom_s, col_c in [
                ("otros_sectores", "Sector Privado / Otros Sectores", VERDE),
                ("bcra", "Banco Central (BCRA)", AZUL),
                ("gobierno_gral", "Gobierno General", TERRACOTA),
            ]:
                if col_s in pii_f.columns and pii_f[col_s].notna().any():
                    fig_ps.add_trace(go.Bar(x=pii_f["trimestre"], y=pii_f[col_s] / 1000.0, name=nom_s, marker_color=col_c))
            fig_ps.add_hline(y=0, line_color=GRIS, line_width=1)
            fig_ps = estilizar_fig(fig_ps, titulo_y="Miles de millones de USD", es_fecha=False, dec_hover=1, fuente="INDEC (Cuentas Internacionales)")
            fig_ps.update_layout(barmode="relative", title="PII Neta por Sector Institucional (Miles de Mill. USD)")
            fig_ps.update_xaxes(tickangle=-35)
            st.plotly_chart(fig_ps, use_container_width=True)

    with st.expander("¿Cuál es la diferencia entre Balanza Comercial (ICA), Cuenta Corriente, Balanza de Pagos y PII?"):
        st.markdown(
            "- **Balanza Comercial (ICA):** Mide solo el intercambio físico de **bienes** (Exportaciones FOB menos Importaciones CIF, publicación mensual).\n"
            "- **Cuenta Corriente:** Suma el saldo de **Bienes** + **Servicios** (turismo, fletes, software/SBC) + **Ingreso Primario** (intereses de deuda y giro de utilidades/dividendos) + **Ingreso Secundario** (remesas y transferencias).\n"
            "- **Cuenta Financiera:** Registra los flujos de financiamiento e inversión (inversión directa, inversión de cartera, préstamos/depósitos y variación de reservas internacionales del BCRA).\n"
            "- **Posición de Inversión Internacional (PII):** Es la foto de **stocks** al cierre de cada trimestre: activos externos de residentes argentinos menos pasivos externos (deuda e inversiones extranjeras en el país)."
        )
