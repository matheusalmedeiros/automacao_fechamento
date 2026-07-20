"""Tema visual SaaS (Stravix-inspired) para o dashboard Farmácia Eficácia."""
from __future__ import annotations

import streamlit as st

BG = "#F8FAFB"
SIDEBAR_BG = "#F4F7F5"
CARD = "#FFFFFF"
FOREST = "#1A332E"
MINT = "#D1EAD8"
MINT_SOFT = "#E8F5E9"
ACCENT = "#2D6A4F"
TEXT = "#1F2937"
MUTED = "#6B7280"
BORDER = "#E5E7EB"
DANGER = "#B91C1C"
SUCCESS = "#15803D"

PLOTLY_COLORS = [
    FOREST,       # #1A332E — série principal
    ACCENT,       # #2D6A4F
    "#40916C",    # jade
    "#52B788",    # mint vibrante
    "#74C69D",    # mint suave
    "#95D5B2",    # mint claro
    "#B7E4C7",    # sage
]
# Comparação de períodos (Stenix: mint claro vs forest)
PERIOD_PREV = "#74C69D"
PERIOD_CURR = FOREST
# Rankings Δ (semântico, alinhado à paleta)
STATUS_DOWN = DANGER
STATUS_UP = "#52B788"
# Linhas / área
CHART_LINE = ACCENT
CHART_FILL = "rgba(82, 183, 136, 0.20)"  # mint @ 20%


def mapa_cores_periodo(periodo_anterior, periodo_selecionado) -> dict:
    """Hex explícitos para comparação de períodos (UI + export Kaleido)."""
    return {periodo_anterior: PERIOD_PREV, periodo_selecionado: PERIOD_CURR}


def mapa_cores_status() -> dict:
    """Queda / Crescimento nos rankings horizontais."""
    return {"Queda": STATUS_DOWN, "Crescimento": STATUS_UP}


def estilo_linha_stenix(fig, color: str | None = None) -> None:
    """Linha + área suave no estilo Stenix (referência de dashboard)."""
    if fig is None:
        return
    c = color or CHART_LINE
    fig.update_traces(
        line=dict(color=c, width=2.5),
        marker=dict(size=8, color=c, line=dict(width=0)),
        fill="tozeroy",
        fillcolor=CHART_FILL,
        selector=dict(type="scatter"),
    )


def inject_styles() -> None:
    st.markdown(
        f"""
<style>
  :root {{
    --ef-bg: {BG};
    --ef-sidebar: {SIDEBAR_BG};
    --ef-card: {CARD};
    --ef-forest: {FOREST};
    --ef-mint: {MINT};
    --ef-mint-soft: {MINT_SOFT};
    --ef-accent: {ACCENT};
    --ef-text: {TEXT};
    --ef-muted: {MUTED};
    --ef-border: {BORDER};
  }}

  html, body, [class*="css"] {{
    font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif;
  }}

  .stApp {{
    background: var(--ef-bg) !important;
    color: var(--ef-text);
  }}

  /* —— Sidebar clara (Stravix) —— */
  [data-testid="stSidebar"] {{
    background: var(--ef-sidebar) !important;
    border-right: 1px solid var(--ef-border);
  }}
  [data-testid="stSidebar"] > div:first-child {{
    background: var(--ef-sidebar) !important;
    padding-top: 1.25rem;
  }}
  /* Texto da sidebar — NÃO aplicar dentro de botões (quebra contraste do pill ativo) */
  [data-testid="stSidebar"] label,
  [data-testid="stSidebar"] .stCaption,
  [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
  [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] span {{
    color: var(--ef-text) !important;
  }}
  [data-testid="stSidebar"] .stButton [data-testid="stMarkdownContainer"] p,
  [data-testid="stSidebar"] .stButton [data-testid="stMarkdownContainer"] span {{
    color: inherit !important;
  }}
  [data-testid="stSidebar"] h1,
  [data-testid="stSidebar"] h2,
  [data-testid="stSidebar"] h3 {{
    color: var(--ef-forest) !important;
  }}

  /* Inputs claros na sidebar */
  [data-testid="stSidebar"] [data-baseweb="select"] > div,
  [data-testid="stSidebar"] [data-baseweb="input"] > div,
  [data-testid="stSidebar"] input,
  [data-testid="stSidebar"] .stSelectbox div[data-baseweb="select"] > div {{
    background: {CARD} !important;
    color: var(--ef-text) !important;
    border-color: var(--ef-border) !important;
    border-radius: 12px !important;
  }}
  [data-testid="stSidebar"] [data-baseweb="select"] * {{
    color: var(--ef-text) !important;
  }}

  /* Nav pills: secondary = inativo, primary = ativo / CTA */
  [data-testid="stSidebar"] .stButton {{
    margin-bottom: 0.35rem;
  }}
  [data-testid="stSidebar"] .stButton > button {{
    width: 100%;
    border-radius: 999px !important;
    padding: 0.65rem 1.1rem !important;
    font-weight: 600 !important;
    font-size: 0.92rem !important;
    justify-content: flex-start !important;
    text-align: left !important;
    box-shadow: none !important;
    transition: background 0.15s ease, color 0.15s ease;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="secondary"],
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"] {{
    background: transparent !important;
    border: 1px solid transparent !important;
    color: var(--ef-muted) !important;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="secondary"] *,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"] * {{
    color: var(--ef-muted) !important;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="secondary"]:hover,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"]:hover {{
    background: var(--ef-mint-soft) !important;
    border-color: transparent !important;
    color: var(--ef-forest) !important;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="secondary"]:hover *,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"]:hover * {{
    color: var(--ef-forest) !important;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="primary"],
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-primary"] {{
    background: var(--ef-forest) !important;
    border: 1px solid var(--ef-forest) !important;
    color: #ffffff !important;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="primary"] *,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-primary"] *,
  [data-testid="stSidebar"] .stButton > button[kind="primary"] p,
  [data-testid="stSidebar"] .stButton > button[kind="primary"] span,
  [data-testid="stSidebar"] .stButton > button[kind="primary"] div,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-primary"] p,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-primary"] span,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-primary"] div {{
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="primary"]:hover,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-primary"]:hover {{
    background: {ACCENT} !important;
    border-color: {ACCENT} !important;
    color: #ffffff !important;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="primary"]:hover *,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-primary"]:hover * {{
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
  }}

  /* Brand */
  .ef-brand {{
    display: flex;
    align-items: center;
    gap: 0.75rem;
    padding: 0.25rem 0.35rem 1.1rem 0.35rem;
    margin-bottom: 0.35rem;
  }}
  .ef-brand-mark {{
    width: 2.25rem;
    height: 2.25rem;
    border-radius: 10px;
    background: var(--ef-forest);
    color: #fff;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 800;
    font-size: 0.95rem;
    letter-spacing: -0.02em;
    flex-shrink: 0;
  }}
  .ef-brand-text {{
    line-height: 1.2;
  }}
  .ef-brand-name {{
    font-size: 1.05rem;
    font-weight: 700;
    color: var(--ef-forest);
  }}
  .ef-brand-sub {{
    font-size: 0.75rem;
    color: var(--ef-muted);
    margin-top: 0.15rem;
  }}

  .ef-nav-label {{
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--ef-muted);
    padding: 0.35rem 0.5rem 0.55rem;
  }}

  .ef-filter-chip {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.4rem;
    background: {CARD};
    border: 1px solid var(--ef-border);
    border-radius: 999px;
    padding: 0.4rem 0.75rem;
    margin: 0.35rem 0 0.75rem 0;
    font-size: 0.78rem;
  }}
  .ef-filter-chip-page {{
    font-weight: 700;
    color: var(--ef-forest);
  }}
  .ef-filter-chip-meta {{
    color: var(--ef-muted);
  }}

  .ef-context-bar {{
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 0.65rem 1rem;
    margin: 0 0 1rem 0;
    padding: 0.55rem 0.85rem;
    background: {CARD};
    border: 1px solid var(--ef-border);
    border-radius: 12px;
  }}
  .ef-context-page {{
    font-weight: 700;
    color: var(--ef-forest);
    font-size: 0.92rem;
  }}
  .ef-context-meta {{
    color: var(--ef-muted);
    font-size: 0.85rem;
  }}

  .ef-topbar {{
    background: linear-gradient(180deg, {MINT_SOFT} 0%, {CARD} 55%);
    border: 1px solid var(--ef-border);
    border-radius: 16px;
    padding: 0.65rem 1rem 0.35rem 1rem;
    margin: 0 0 1rem 0;
    box-shadow: 0 1px 0 rgba(26, 51, 46, 0.04);
  }}
  .ef-topbar [data-testid="stWidgetLabel"] p {{
    font-size: 0.78rem !important;
    color: var(--ef-forest) !important;
    font-weight: 600 !important;
  }}
  .ef-topbar .ef-filter-chip {{
    margin: 0.15rem 0 0.45rem 0;
    background: {MINT};
    border-color: transparent;
  }}

  .ef-sticky-keys {{
    background: {CARD};
    border: 1px solid var(--ef-border);
    border-radius: 12px;
    padding: 0.65rem 0.85rem;
    margin-bottom: 0.75rem;
  }}
  .ef-sticky-keys-title {{
    font-size: 0.78rem;
    font-weight: 700;
    color: var(--ef-forest);
    margin-bottom: 0.35rem;
    letter-spacing: 0.02em;
    text-transform: uppercase;
  }}

  .ef-help-capsule {{
    background: {MINT_SOFT};
    border: 1px solid {MINT};
    border-radius: 12px;
    padding: 0.7rem 0.9rem;
    margin: 0 0 0.85rem 0;
    color: var(--ef-text);
    font-size: 0.88rem;
    line-height: 1.45;
  }}

  [data-testid="stSidebar"] details {{
    background: {CARD};
    border: 1px solid var(--ef-border);
    border-radius: 12px;
    padding: 0.15rem 0.45rem;
    margin-bottom: 0.55rem;
  }}
  [data-testid="stSidebar"] details summary {{
    color: var(--ef-forest) !important;
    font-weight: 600;
  }}

  .ef-side-kpi {{
    background: {CARD};
    border: 1px solid var(--ef-border);
    border-radius: 14px;
    padding: 0.75rem 0.9rem;
    margin-bottom: 0.5rem;
  }}
  .ef-side-kpi-label {{
    font-size: 0.75rem;
    color: var(--ef-muted);
    font-weight: 600;
    margin-bottom: 0.2rem;
  }}
  .ef-side-kpi-value {{
    font-size: 1rem;
    font-weight: 700;
    color: var(--ef-text);
  }}

  .ef-card {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: 14px;
    box-shadow: 0 8px 24px rgba(26, 51, 46, 0.06);
    padding: 1.25rem 1.35rem;
    margin-bottom: 1rem;
  }}

  .ef-kpi {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: 14px;
    box-shadow: 0 6px 18px rgba(26, 51, 46, 0.05);
    padding: 1.1rem 1.2rem;
    height: 100%;
    min-height: 118px;
  }}
  .ef-kpi .ef-kpi-label {{
    color: var(--ef-muted);
    font-size: 0.85rem;
    font-weight: 600;
    letter-spacing: 0.01em;
    margin-bottom: 0.35rem;
    display: flex;
    align-items: center;
    gap: 0.35rem;
  }}
  .ef-kpi .ef-kpi-value {{
    color: var(--ef-text);
    font-size: 1.55rem;
    font-weight: 700;
    line-height: 1.2;
  }}
  .ef-kpi .ef-kpi-delta {{
    margin-top: 0.4rem;
    font-size: 0.82rem;
    font-weight: 600;
  }}
  .ef-kpi .ef-kpi-delta.up {{ color: {SUCCESS}; }}
  .ef-kpi .ef-kpi-delta.down {{ color: {DANGER}; }}
  .ef-kpi .ef-kpi-delta.flat {{ color: var(--ef-muted); }}

  .ef-section-title {{
    font-size: 1.5rem;
    font-weight: 700;
    color: var(--ef-forest);
    margin: 0 0 0.2rem 0;
    letter-spacing: -0.01em;
  }}
  .ef-section-sub {{
    color: var(--ef-muted);
    font-size: 0.9rem;
    margin-bottom: 1.15rem;
  }}
  .ef-page-kicker {{
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--ef-muted);
    margin-bottom: 0.35rem;
  }}

  .ef-tip {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 1.05rem;
    height: 1.05rem;
    border-radius: 999px;
    background: var(--ef-mint);
    color: var(--ef-accent);
    font-size: 0.7rem;
    font-weight: 700;
    cursor: help;
    position: relative;
  }}
  .ef-tip:hover::after {{
    content: attr(data-tip);
    position: absolute;
    left: 50%;
    bottom: calc(100% + 8px);
    transform: translateX(-50%);
    background: {FOREST};
    color: #fff;
    padding: 0.55rem 0.7rem;
    border-radius: 8px;
    font-size: 0.75rem;
    font-weight: 500;
    width: max-content;
    max-width: 300px;
    z-index: 1000;
    white-space: normal;
    line-height: 1.35;
    box-shadow: 0 8px 20px rgba(0,0,0,0.18);
  }}

  .ef-pill {{
    display: inline-block;
    padding: 0.15rem 0.55rem;
    border-radius: 999px;
    background: var(--ef-mint-soft);
    color: var(--ef-accent);
    font-size: 0.75rem;
    font-weight: 600;
  }}

  .ef-cal-grid {{
    display: grid;
    grid-template-columns: repeat(7, 1fr);
    gap: 0.35rem;
  }}
  .ef-cal-cell {{
    background: var(--ef-mint-soft);
    border-radius: 10px;
    padding: 0.45rem 0.2rem;
    text-align: center;
    font-size: 0.78rem;
    color: var(--ef-text);
  }}
  .ef-cal-cell.weekend {{
    background: #F3F4F6;
    color: var(--ef-muted);
  }}
  .ef-cal-cell.header {{
    background: transparent;
    font-weight: 700;
    color: var(--ef-muted);
  }}
  .ef-cal-cell .ef-cal-day {{
    display: block;
    font-weight: 700;
    font-size: 0.82rem;
    line-height: 1.2;
  }}
  .ef-cal-cell .ef-cal-peso {{
    display: block;
    margin-top: 0.15rem;
    font-size: 0.68rem;
    font-weight: 600;
    opacity: 0.85;
  }}
  .ef-cal-cell.out-range {{
    opacity: 0.45;
  }}
  .ef-cal-cell.in-range {{
    background: {ACCENT};
    color: #fff;
  }}
  .ef-cal-cell.in-range .ef-cal-peso {{
    opacity: 0.9;
  }}
  .ef-cal-cell.holiday {{
    position: relative;
    border: 1.5px solid #D97706;
    box-shadow: inset 0 0 0 1px rgba(217, 119, 6, 0.12);
  }}
  .ef-cal-cell.holiday.in-range {{
    background: #B45309;
    border-color: #FBBF24;
  }}
  .ef-cal-holiday-dot {{
    position: absolute;
    top: 4px;
    right: 5px;
    width: 6px;
    height: 6px;
    border-radius: 999px;
    background: #F59E0B;
  }}
  .ef-cal-cell.holiday.in-range .ef-cal-holiday-dot {{
    background: #FDE68A;
  }}
  .ef-cal-cell[data-feriado]:hover::after {{
    content: attr(data-feriado);
    position: absolute;
    left: 50%;
    bottom: calc(100% + 6px);
    transform: translateX(-50%);
    background: {FOREST};
    color: #fff;
    padding: 0.4rem 0.55rem;
    border-radius: 8px;
    font-size: 0.7rem;
    font-weight: 500;
    width: max-content;
    max-width: 200px;
    z-index: 20;
    line-height: 1.3;
    box-shadow: 0 6px 16px rgba(0,0,0,0.18);
    pointer-events: none;
  }}
  .ef-cal-legend {{
    margin-top: 0.65rem;
    font-size: 0.78rem;
    color: var(--ef-muted);
  }}

  /* Métricas Streamlit no main — sem chrome fantasma */
  section.main div[data-testid="stMetric"] {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: 14px;
    padding: 0.85rem 1rem;
    box-shadow: 0 4px 14px rgba(26, 51, 46, 0.04);
  }}
  [data-testid="stMetricDelta"]:empty,
  [data-testid="stMetricDelta"] svg {{
    display: none !important;
  }}
  div[data-testid="stMetricDelta"]:has(> div:empty) {{
    display: none !important;
  }}

  .stButton > button[kind="primary"],
  .stButton > button[data-testid="baseButton-primary"] {{
    background: var(--ef-forest) !important;
    border-color: var(--ef-forest) !important;
    color: #fff !important;
    border-radius: 10px !important;
  }}

  [data-testid="stDataFrame"] {{
    border-radius: 12px;
    overflow: hidden;
  }}

  /* Esconde decoração excessiva do header Streamlit */
  header[data-testid="stHeader"] {{
    background: transparent !important;
  }}

  @media (max-width: 768px) {{
    .ef-kpi .ef-kpi-value {{ font-size: 1.25rem; }}
    .ef-card {{ padding: 1rem; }}
    .ef-brand-name {{ font-size: 0.95rem; }}
  }}
</style>
        """,
        unsafe_allow_html=True,
    )


def _fig_is_horizontal(fig) -> bool:
    try:
        for tr in fig.data:
            if getattr(tr, "orientation", None) == "h":
                return True
    except Exception:
        pass
    return False


def _trace_has_text(tr) -> bool:
    text = getattr(tr, "text", None)
    if text is None:
        return False
    try:
        if hasattr(text, "__len__") and not isinstance(text, (str, bytes)):
            return len(text) > 0
    except Exception:
        pass
    return bool(text)


def _aplicar_hover_plotly(fig) -> None:
    """Hover unificado + tooltips limpos (prioriza text/fmt_br; evita SI tipo 1.44M)."""
    horizontal = _fig_is_horizontal(fig)
    hovermode = "y unified" if horizontal else "x unified"

    fig.update_layout(
        hovermode=hovermode,
        hoverdistance=100,
        spikedistance=100,
        hoverlabel=dict(
            bgcolor=CARD,
            bordercolor=BORDER,
            font=dict(
                color=TEXT,
                family="Segoe UI, Helvetica Neue, Arial, sans-serif",
                size=12,
            ),
            align="left",
        ),
    )

    spike = dict(
        showspikes=True,
        spikemode="across",
        spikesnap="cursor",
        spikethickness=1,
        spikecolor="#94A3B8",
        spikedash="dot",
    )
    if horizontal:
        fig.update_yaxes(**spike)
        fig.update_xaxes(showspikes=False)
    else:
        fig.update_xaxes(**spike)
        fig.update_yaxes(showspikes=False)

    for tr in fig.data:
        tr_type = getattr(tr, "type", "") or ""
        is_h = getattr(tr, "orientation", None) == "h"
        has_text = _trace_has_text(tr)
        name = getattr(tr, "name", None) or ""

        if is_h:
            if has_text:
                tmpl = (
                    f"<b>%{{y}}</b><br>{name}: %{{text}}<extra></extra>"
                    if name
                    else "<b>%{y}</b><br>%{text}<extra></extra>"
                )
            else:
                tmpl = (
                    f"<b>%{{y}}</b><br>{name}: %{{x:,.2f}}<extra></extra>"
                    if name
                    else "<b>%{y}</b><br>%{x:,.2f}<extra></extra>"
                )
        else:
            if has_text:
                # No modo x unified o cabeçalho já traz o X; só série + valor formatado.
                tmpl = f"{name}: %{{text}}<extra></extra>" if name else "%{text}<extra></extra>"
            else:
                tmpl = (
                    f"{name}: %{{y:,.2f}}<extra></extra>"
                    if name
                    else "%{y:,.2f}<extra></extra>"
                )

        try:
            tr.update(hovertemplate=tmpl)
        except Exception:
            pass

        if tr_type in ("scatter", "scattergl"):
            try:
                mk = getattr(tr, "marker", None)
                size = getattr(mk, "size", None) if mk is not None else None
                if size is None or (isinstance(size, (int, float)) and size < 8):
                    tr.update(marker=dict(size=8))
            except Exception:
                pass


def aplicar_tema_plotly(fig) -> None:
    """Tema Plotly Stenix: verdes monocrômicos, barras arredondadas, hover limpo."""
    if fig is None:
        return
    _layout_kw = dict(
        paper_bgcolor=CARD,
        plot_bgcolor=CARD,
        font=dict(color=TEXT, family="Segoe UI, Helvetica Neue, Arial, sans-serif", size=12),
        legend=dict(
            bgcolor="rgba(255,255,255,0)",
            orientation="h",
            yanchor="top",
            y=-0.18,
            x=0,
            xanchor="left",
        ),
        margin=dict(t=56, b=88, l=40, r=24),
        colorway=PLOTLY_COLORS,
    )
    # Só posiciona título se já houver texto — senão Plotly/JS mostra "undefined".
    _title_obj = getattr(getattr(fig, "layout", None), "title", None)
    _title_txt = getattr(_title_obj, "text", None) if _title_obj is not None else None
    if _title_txt:
        _layout_kw["title"] = dict(text=_title_txt, y=0.98, yanchor="top")
    fig.update_layout(**_layout_kw)
    # Grid leve só no Y (visual Stenix)
    fig.update_xaxes(gridcolor=MINT_SOFT, zerolinecolor=BORDER, showgrid=False)
    fig.update_yaxes(gridcolor=MINT_SOFT, zerolinecolor=BORDER, showgrid=True)
    fig.update_traces(marker_line_width=0, selector=dict(type="scatter"))
    try:
        fig.update_traces(marker_cornerradius=8, selector=dict(type="bar"))
    except Exception:
        pass
    _aplicar_hover_plotly(fig)
