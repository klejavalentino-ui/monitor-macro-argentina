# Monitor Macroeconómico — Argentina

[![Streamlit App](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://monitor-macro-argentina-bhapxgghddmuylpyuxsv4w.streamlit.app)

Tablero interactivo de coyuntura macroeconómica argentina construido en **Python + Streamlit + Plotly**, conectado automáticamente a fuentes oficiales públicas del **INDEC**, el **Banco Central (BCRA)** y el **Ministerio de Economía (MECON)**.

**Accedé al tablero en vivo:** [Abrir Monitor Macro Argentina](https://monitor-macro-argentina-bhapxgghddmuylpyuxsv4w.streamlit.app)

---

## Qué incluye el monitor

- **Pulso Ejecutivo (Inicio):** Tablero resumen con los últimos cortes oficiales de inflación, actividad, tipo de cambio, reservas, tasas y resultado fiscal.
- **Inflación y Precios (INDEC):** IPC Nivel General (mensual, media móvil 3M e interanual), apertura por categorías (**Núcleo, Estacionales y Regulados**), las **12 divisiones COICOP** y precios mayoristas (**IPIM**).
- **Actividad, Sectores y Mercado Laboral (INDEC):** EMAE mensual y sectorial, PBI y componentes de la Demanda Agregada (incluyendo Formación Bruta de Capital Fijo), IPI Manufacturero, Construcción (ISAC), sectores clave y mercado laboral.
- **Monetario y BCRA:** Base Monetaria, M1, M2, multiplicador bancario, crédito al sector privado, Reservas Internacionales (brutas y netas de encajes), Hoja de Balance del BCRA (en ARS y USD) y tasas reales.
- **Sector Externo:** Tipo de Cambio Mayorista (Com. A 3500), bandas cambiarias, apreciación/depreciación real frente al IPC y Balanza Comercial (ICA).
- **Fiscal y Deuda Pública (MECON):** Resultado primario y financiero en % del PBI (Base Caja) y perfil/composición de deuda pública por moneda.
- **Expectativas de Mercado (REM — BCRA):** Proyecciones de inflación, crecimiento económico y variables nominales.

---

## Arquitectura del proyecto

```text
monitor-macro-argentina/
├── .streamlit/config.toml   # Tema editorial claro y paleta institucional
├── app.py                   # Enrutador multipágina y filtros globales
├── utils.py                 # Motor ETL, caché, conexiones a APIs y estandarización visual
├── requirements.txt         # Dependencias de Python
└── views/                   # Vistas modulares por área macroeconómica
