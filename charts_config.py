# charts_config.py
import plotly.graph_objects as go

FUENTE_DEFAULT = "Fuente: INDEC / datos.gob.ar | Elaboración de Valentino Kleja"

def aplicar_estilo_grafico(
    fig: go.Figure,
    titulo: str,
    subtitulo: str = "",
    fuente: str = "INDEC / datos.gob.ar",
    altura: int = 440,
    leyenda_horizontal: bool = True,
) -> go.Figure:
    """Aplica estilo editorial y marca de autoría al pie de cada gráfico Plotly."""
    title_html = f"<b>{titulo}</b>"
    if subtitulo:
        title_html += f"<br><span style='font-size:12px;color:#8b949e'>{subtitulo}</span>"

    fig.update_layout(
        title=dict(text=title_html, x=0.01, xanchor="left", font=dict(size=16)),
        height=altura,
        hovermode="x unified",
        margin=dict(l=45, r=20, t=78, b=82),
        legend=dict(
            orientation="h" if leyenda_horizontal else "v",
            yanchor="bottom",
            y=1.01,
            xanchor="left",
            x=0,
            title_text="",
        ),
    )

    fig.add_annotation(
        text=f"Fuente: {fuente} | Elaboración de Valentino Kleja",
        xref="paper",
        yref="paper",
        x=0,
        y=-0.20,
        xanchor="left",
        yanchor="top",
        showarrow=False,
        font=dict(size=11, color="#8b949e"),
    )
    return fig
