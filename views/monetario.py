import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go

from utils import (
    AZUL, MARINO, TERRACOTA, OCRE, VERDE, GRIS, BORDO,
    norm, fmt_ar, fmt_mes_es, obtener_rango_fechas,
    cargar_catalogo_bcra, buscar_id_bcra, cargar_bcra_serie,
    cargar_tc_mayorista, cargar_ipc_general, cargar_balance_bcra_oficial
)

st.header("Monetario, Crédito y Balance del BCRA")
st.caption("Fuentes oficiales: Banco Central de la República Argentina (BCRA) e INDEC")

f_ini, f_fin_limite = obtener_rango_fechas()
cat_bcra = cargar_catalogo_bcra()
df_tc_global, ult_tc_global = cargar_tc_mayorista()
df_ipc_ng, _ = cargar_ipc_general()

tab_ag, tab_bal, tab_tasas = st.tabs([
    "Agregados y Crédito",
    "Balance BCRA y Reservas",
    "Tasas de Interés"
])

# ==================== SUBSECCIÓN 1: AGREGADOS Y CRÉDITO ====================
with tab_ag:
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
        df_ag_ia = df_ag.pct_change(12, fill_method=None) * 100.0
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
                    ag_real = (ag_real / ag_real.iloc[0]) * 100.0
                    fig_ag = px.line(
                        ag_real.reset_index(), x="fecha", y=cols_sel,
                        title="Agregados Monetarios en Términos Reales (Base 100 al inicio del rango, aj. IPC)",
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
                df_cr["Real_Base100"] = df_cr["Pesos_Bill"] / df_cr["indice"]
            cr_f = df_cr[(df_cr.index >= f_ini) & (df_cr.index <= f_fin_limite)].copy()

            if not cr_f.empty:
                with col_cr1:
                    if "Real_Base100" in cr_f.columns and cr_f["Real_Base100"].notna().any():
                        cr_f["Real_Base100"] = (cr_f["Real_Base100"] / cr_f["Real_Base100"].dropna().iloc[0]) * 100.0
                        var_real_cr = cr_f["Real_Base100"].dropna().iloc[-1] - 100.0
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
                    fig_sp.add_trace(go.Bar(x=sp_f["fecha"], y=sp_f["Brecha de Riesgo (p.p.)"], name="Brecha familias vs. empresas (p.p.)", marker_color=TERRACOTA, opacity=0.5))
                    fig_sp.add_trace(go.Scatter(x=sp_f["fecha"], y=sp_f["Préstamos Personales (TNA %)"], name="Préstamos Personales (%)", line=dict(color=BORDO, width=2.2)))
                    fig_sp.add_trace(go.Scatter(x=sp_f["fecha"], y=sp_f["Adelantos a Empresas (TNA %)"], name="Adelantos a Empresas (%)", line=dict(color=AZUL, width=2.2)))
                    fig_sp.update_layout(
                        title="Termómetro de Riesgo Crediticio: Préstamos Personales vs. Adelantos Comerciales",
                        xaxis_title="Mes", yaxis_title="% / Puntos porcentuales", hovermode="x unified"
                    )
                    st.plotly_chart(fig_sp, use_container_width=True)
                    st.caption("Una brecha más ancha entre préstamos personales y adelantos comerciales refleja mayor prima bancaria por riesgo de mora en consumo de familias.")
    except Exception:
        st.error("No se pudieron cargar los datos de agregados monetarios y crédito.")

# ==================== SUBSECCIÓN 2: BALANCE BCRA Y RESERVAS ====================
with tab_bal:
    try:
        st.subheader("1. Reservas Internacionales — Brutas vs. Netas de Encajes en Moneda Extranjera")
        df_res = cargar_bcra_serie(1, desde="2020-01-01")
        id_pas_me, _ = buscar_id_bcra(cat_bcra, ["pasivos monetarios"], categoria="activos y pasivos", solo_diaria=True)
        df_bm_d = cargar_bcra_serie(15, desde="2020-01-01")

        df_rn = df_res.rename(columns={"valor": "brutas"}).sort_values("fecha").copy()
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
                    "- **Reservas Brutas:** Total de dólares, oro, divisas y activos externos contabilizados en el activo del BCRA.\n"
                    "- **Encajes Bancarios en USD:** Dólares depositados por ahorristas en bancos comerciales que las entidades guardan en el BCRA como respaldo. No son fondos propios del Banco Central.\n"
                    "- **Reservas Netas:** Al descontar encajes bancarios (y otras obligaciones externas de corto plazo como el swap con China o depósitos del Tesoro en USD según el balance semanal) se obtiene el poder de fuego propio del BCRA."
                )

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

            val_ref = float(fila_bal[c_tot_act]) if (c_tot_act and pd.notna(fila_bal[c_tot_act])) else 0.0
            divisor_bill = 1e9 if val_ref > 1e9 else (1e6 if val_ref > 1e5 else 1.0)

            if not df_tc_global.empty:
                tc_bal_df = df_tc_global[df_tc_global["fecha"] <= fecha_bal]
                tc_bal = float(tc_bal_df.iloc[-1]["valor"]) if not tc_bal_df.empty else ult_tc_global
            else:
                tc_bal = ult_tc_global

            def _val_bal(col_name):
                if not col_name or pd.isna(fila_bal[col_name]):
                    return 0.0
                v_bill_ars = float(fila_bal[col_name]) / divisor_bill
                return ((v_bill_ars * 1e6) / tc_bal) if "Dólares" in moneda_bal else v_bill_ars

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

            fig_bal = go.Figure()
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
                    "- **Otros Activos:** Aportes a organismos internacionales y créditos al sistema financiero.\n\n"
                    "**PASIVO (lo que el BCRA debe):**\n"
                    "- **Base Monetaria:** Billetes y monedas en circulación más los pesos depositados por los bancos en el BCRA.\n"
                    "- **Depósitos del Gobierno:** Pesos y dólares guardados por el Tesoro Nacional en sus cuentas dentro del BCRA.\n"
                    "- **Otros Pasivos:** Encajes bancarios en dólares, acuerdos de intercambio de monedas (swap), BOPREAL y obligaciones con organismos.\n\n"
                    "**PATRIMONIO NETO (Activo − Pasivo):**\n"
                    "- Integra el capital del Banco Central, sus reservas contables y los resultados acumulados. Aunque un banco central puede operar con patrimonio neto bajo o negativo porque emite moneda local, un activo más líquido y sólido frente a sus pasivos fortalece la credibilidad monetaria."
                )
        else:
            st.info("El archivo oficial del Estado Resumido del BCRA no respondió en este momento.")
    except Exception:
        st.error("No se pudieron cargar los datos de Balance y Reservas del BCRA.")

# ==================== SUBSECCIÓN 3: TASAS DE INTERÉS ====================
with tab_tasas:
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
