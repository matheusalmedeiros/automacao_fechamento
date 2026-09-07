"""Tema visual SaaS (Stravix-inspired) para o dashboard Farmácia Eficácia."""
from __future__ import annotations

import streamlit as st

# Paleta base (gráficos + menu lateral)
# 2D6A4F → 3D906B → 5DDCA3 → 6BFFD0 → E8F5E9
FOREST = "#2D6A4F"
ACCENT = "#3D906B"
MINT = "#5DDCA3"
MINT_BRIGHT = "#6BFFD0"
MINT_SOFT = "#E8F5E9"

BG = "#F8FAFB"
SIDEBAR_BG = MINT_SOFT
CARD = "#FFFFFF"
TEXT = "#1F2937"
MUTED = "#6B7280"
BORDER = "#E5E7EB"
DANGER = "#B91C1C"
SUCCESS = ACCENT

# Paleta dark (espelho do design system; usada via CSS [data-theme="dark"])
BG_DARK = "#0B1210"
SIDEBAR_BG_DARK = "#14201A"
CARD_DARK = "#1A2420"
TEXT_DARK = "#E8EEEA"
MUTED_DARK = "#9CA3AF"
BORDER_DARK = "#2D3B34"
MINT_SOFT_DARK = "#1B2E24"

PLOTLY_COLORS = [FOREST, ACCENT, MINT, MINT_BRIGHT, MINT_SOFT]
# Comparação de períodos
PERIOD_PREV = MINT
PERIOD_CURR = FOREST
# Rankings Δ
STATUS_DOWN = DANGER
STATUS_UP = ACCENT
# Linhas / área
CHART_LINE = FOREST
CHART_FILL = "rgba(93, 220, 163, 0.22)"  # #5DDCA3 @ ~22%

# Escala 8-pt (meio passo 4px só para hairlines)
SPACE_0 = 4
SPACE_1 = 8
SPACE_2 = 16
SPACE_3 = 24
SPACE_4 = 32
RADIUS_SM = 8
RADIUS_MD = 12
RADIUS_LG = 16
TEXT_XS = 12
TEXT_SM = 14
TEXT_MD = 16
TEXT_LG = 24


def mapa_cores_periodo(periodo_anterior, periodo_selecionado) -> dict:
    """Hex explícitos para comparação de períodos (UI + export Kaleido)."""
    return {periodo_anterior: PERIOD_PREV, periodo_selecionado: PERIOD_CURR}


def mapa_cores_status() -> dict:
    """Queda / Crescimento nos rankings horizontais."""
    return {"Queda": STATUS_DOWN, "Crescimento": STATUS_UP}


def estilo_linha_stenix(fig, color: str | None = None) -> None:
    """Linha + área suave no estilo da paleta."""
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


def _theme_type() -> str:
    """Retorna 'light' | 'dark'. Prefere cookie ef_theme (JS); fallback st.context.theme."""
    try:
        cookies = getattr(st.context, "cookies", None)
        if cookies is not None:
            c = cookies.get("ef_theme") if hasattr(cookies, "get") else None
            if str(c).lower() in {"dark", "light"}:
                return str(c).lower()
    except Exception:
        pass
    try:
        theme = getattr(st.context, "theme", None)
        if theme is None:
            return "light"
        t = getattr(theme, "type", None)
        if t is None and isinstance(theme, dict):
            t = theme.get("type")
        if str(t).lower() == "dark":
            return "dark"
    except Exception:
        pass
    return "light"


def inject_styles() -> None:
    # Light em :root; dark via html[data-ef-theme="dark"] (JS lê localStorage do Streamlit).
    _css = f"""
<style>
  :root {{
    --ef-bg: {BG};
    --ef-sidebar: {SIDEBAR_BG};
    --ef-card: {CARD};
    --ef-forest: {FOREST};
    --ef-mint: {MINT};
    --ef-mint-bright: {MINT_BRIGHT};
    --ef-mint-soft: {MINT_SOFT};
    --ef-accent: {ACCENT};
    --ef-text: {TEXT};
    --ef-muted: {MUTED};
    --ef-border: {BORDER};
    --ef-label: {FOREST};
    --ef-weekend: #F3F4F6;
    --ef-space-0: {SPACE_0}px;
    --ef-space-1: {SPACE_1}px;
    --ef-space-2: {SPACE_2}px;
    --ef-space-3: {SPACE_3}px;
    --ef-space-4: {SPACE_4}px;
    --ef-radius-sm: {RADIUS_SM}px;
    --ef-radius-md: {RADIUS_MD}px;
    --ef-radius-lg: {RADIUS_LG}px;
    --ef-radius-pill: 999px;
    --ef-text-xs: {TEXT_XS}px;
    --ef-text-sm: {TEXT_SM}px;
    --ef-text-md: {TEXT_MD}px;
    --ef-text-lg: {TEXT_LG}px;
  }}
  html[data-ef-theme="dark"] {{
    --ef-bg: {BG_DARK};
    --ef-sidebar: {SIDEBAR_BG_DARK};
    --ef-card: {CARD_DARK};
    --ef-mint-soft: {MINT_SOFT_DARK};
    --ef-text: {TEXT_DARK};
    --ef-muted: {MUTED_DARK};
    --ef-border: {BORDER_DARK};
    --ef-label: {MINT};
    --ef-weekend: #24302A;
    color-scheme: dark;
  }}

  html, body, [class*="css"] {{
    font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif;
  }}

  /* NÃO forçar background/color no .stApp — deixa o tema nativo (Light/Dark/System) + config.toml */

  /* —— Sidebar (Stravix) —— */
  [data-testid="stSidebar"] {{
    background: var(--ef-sidebar) !important;
    border-right: 1px solid var(--ef-border);
  }}
  [data-testid="stSidebar"] > div:first-child {{
    background: var(--ef-sidebar) !important;
    padding-top: var(--ef-space-0) !important;
  }}
  [data-testid="stSidebarHeader"] {{
    padding-top: var(--ef-space-0) !important;
    padding-bottom: 0 !important;
    min-height: var(--ef-space-4) !important;
  }}
  [data-testid="stSidebarCollapseButton"] {{
    margin-top: 0 !important;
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
    color: var(--ef-label) !important;
  }}

  /* Inputs na sidebar */
  [data-testid="stSidebar"] [data-baseweb="select"] > div,
  [data-testid="stSidebar"] [data-baseweb="input"] > div,
  [data-testid="stSidebar"] input,
  [data-testid="stSidebar"] .stSelectbox div[data-baseweb="select"] > div {{
    background: var(--ef-card) !important;
    color: var(--ef-text) !important;
    border-color: var(--ef-border) !important;
    border-radius: var(--ef-radius-md) !important;
  }}
  [data-testid="stSidebar"] [data-baseweb="select"] * {{
    color: var(--ef-text) !important;
  }}

  /* Nav pills: secondary = inativo, primary = ativo / CTA */
  [data-testid="stSidebar"] .stButton {{
    margin-bottom: var(--ef-space-1);
  }}
  [data-testid="stSidebar"] .stButton > button {{
    width: 100%;
    border-radius: var(--ef-radius-pill) !important;
    padding: var(--ef-space-1) var(--ef-space-2) !important;
    font-weight: 600 !important;
    font-size: var(--ef-text-sm) !important;
    justify-content: flex-start !important;
    align-items: center !important;
    display: inline-flex !important;
    text-align: left !important;
    line-height: 1.25 !important;
    min-height: 40px !important;
    box-shadow: none !important;
    transition: background 0.15s ease, color 0.15s ease;
  }}
  [data-testid="stSidebar"] .stButton [data-testid="stMarkdownContainer"] {{
    display: flex !important;
    align-items: center !important;
    margin: 0 !important;
    line-height: 1.25 !important;
  }}
  [data-testid="stSidebar"] .stButton [data-testid="stMarkdownContainer"] p {{
    margin: 0 !important;
    line-height: 1.25 !important;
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
    color: var(--ef-label) !important;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="secondary"]:hover *,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"]:hover * {{
    color: var(--ef-label) !important;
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
    gap: var(--ef-space-2);
    padding: 0 var(--ef-space-1) var(--ef-space-2) var(--ef-space-1);
    margin: 0;
  }}
  .ef-brand-mark {{
    width: 32px;
    height: 32px;
    border-radius: var(--ef-radius-sm);
    background: var(--ef-forest);
    color: #fff;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 800;
    font-size: var(--ef-text-sm);
    letter-spacing: -0.02em;
    flex-shrink: 0;
  }}
  .ef-brand-text {{
    line-height: 1.25;
  }}
  .ef-brand-name {{
    font-size: var(--ef-text-md);
    font-weight: 700;
    color: var(--ef-label);
  }}
  .ef-brand-sub {{
    font-size: var(--ef-text-xs);
    color: var(--ef-muted);
    margin-top: var(--ef-space-0);
  }}

  .ef-nav-label {{
    font-size: var(--ef-text-xs);
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--ef-muted);
    padding: var(--ef-space-0) var(--ef-space-1) var(--ef-space-1);
  }}

  .ef-filter-chip {{
    display: flex;
    flex-direction: column;
    flex-wrap: nowrap;
    align-items: flex-start;
    justify-content: center;
    gap: var(--ef-space-0);
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    padding: var(--ef-space-1) var(--ef-space-2);
    margin: 0 !important;
    font-size: var(--ef-text-xs);
    min-height: 56px;
    box-sizing: border-box;
    line-height: 1.25;
  }}
  .ef-filter-chip-page {{
    font-weight: 700;
    color: var(--ef-label);
    font-size: var(--ef-text-sm);
    line-height: 1.25;
  }}
  .ef-filter-chip-meta {{
    color: var(--ef-muted);
    font-size: var(--ef-text-xs);
    line-height: 1.25;
  }}

  .ef-context-bar {{
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: var(--ef-space-1) var(--ef-space-2);
    margin: 0 0 var(--ef-space-2) 0;
    padding: var(--ef-space-1) var(--ef-space-2);
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
  }}
  .ef-context-page {{
    font-weight: 700;
    color: var(--ef-label);
    font-size: var(--ef-text-sm);
  }}
  .ef-context-meta {{
    color: var(--ef-muted);
    font-size: var(--ef-text-sm);
  }}

  /* Topbar: centraliza chip/toggle com os selects (label + input) */
  [data-testid="stHorizontalBlock"]:has(.ef-topbar-mark) {{
    align-items: center !important;
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-lg);
    padding: var(--ef-space-2);
    margin: 0 0 var(--ef-space-2) 0;
    box-shadow: 0 1px 0 rgba(45, 106, 79, 0.06);
    gap: var(--ef-space-2) !important;
  }}
  .ef-topbar-mark {{
    display: none !important;
  }}
  [data-testid="stHorizontalBlock"]:has(.ef-topbar-mark) [data-testid="stWidgetLabel"] p {{
    font-size: var(--ef-text-xs) !important;
    color: var(--ef-muted) !important;
    font-weight: 600 !important;
  }}
  [data-testid="stHorizontalBlock"]:has(.ef-topbar-mark) [data-testid="stMarkdownContainer"],
  [data-testid="stHorizontalBlock"]:has(.ef-topbar-mark) [data-testid="stMarkdownContainer"] p {{
    margin: 0 !important;
    padding: 0 !important;
  }}
  [data-testid="stHorizontalBlock"]:has(.ef-topbar-mark) .ef-filter-chip {{
    margin: 0 !important;
    background: var(--ef-mint-soft);
    border-color: transparent;
    width: 100%;
  }}
  /* Selects da topbar — contraste no dark */
  [data-testid="stHorizontalBlock"]:has(.ef-topbar-mark) [data-baseweb="select"] > div {{
    background: var(--ef-card) !important;
    color: var(--ef-text) !important;
    border-color: var(--ef-border) !important;
  }}
  [data-testid="stHorizontalBlock"]:has(.ef-topbar-mark) [data-baseweb="select"] * {{
    color: var(--ef-text) !important;
  }}

  .ef-sticky-keys {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    padding: var(--ef-space-2);
    margin-bottom: var(--ef-space-2);
  }}
  .ef-sticky-keys-title {{
    font-size: var(--ef-text-xs);
    font-weight: 700;
    color: var(--ef-label);
    margin-bottom: var(--ef-space-1);
    letter-spacing: 0.02em;
    text-transform: uppercase;
  }}

  .ef-help-capsule {{
    background: var(--ef-mint-soft);
    border: 1px solid {MINT};
    border-radius: var(--ef-radius-md);
    padding: var(--ef-space-2);
    margin: 0 0 var(--ef-space-2) 0;
    color: var(--ef-text);
    font-size: var(--ef-text-sm);
    line-height: 1.45;
  }}

  [data-testid="stSidebar"] details {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    padding: var(--ef-space-0) var(--ef-space-1);
    margin-bottom: var(--ef-space-1);
  }}
  [data-testid="stSidebar"] details summary {{
    color: var(--ef-label) !important;
    font-weight: 600;
  }}

  .ef-side-kpi {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    padding: var(--ef-space-2);
    margin-bottom: var(--ef-space-1);
  }}
  .ef-side-kpi-label {{
    font-size: var(--ef-text-xs);
    color: var(--ef-muted);
    font-weight: 600;
    margin-bottom: var(--ef-space-0);
  }}
  .ef-side-kpi-value {{
    font-size: var(--ef-text-md);
    font-weight: 700;
    color: var(--ef-text);
  }}

  .ef-card {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    box-shadow: 0 8px 24px rgba(26, 51, 46, 0.06);
    padding: var(--ef-space-3);
    margin-bottom: var(--ef-space-2);
  }}
  /* Marker invisível — chrome no container/bloco pai (evita faixa vazia) */
  .ef-card-mark {{
    display: none !important;
    height: 0 !important;
    margin: 0 !important;
    padding: 0 !important;
  }}
  /* Esconde shells vazios do padrão antigo open/close markdown */
  [data-testid="stMarkdownContainer"]:has(> div.ef-card:only-child:empty),
  [data-testid="stElementContainer"]:has(> div [class="ef-card"]:only-child:empty),
  [data-testid="stElementContainer"]:has(> div > div.ef-card:only-child:empty) {{
    display: none !important;
    height: 0 !important;
    min-height: 0 !important;
    margin: 0 !important;
    padding: 0 !important;
    border: none !important;
  }}
  div.ef-card:empty {{
    display: none !important;
  }}
  div[data-testid="stVerticalBlockBorderWrapper"]:has(.ef-card-mark) {{
    background: var(--ef-card) !important;
    border: 1px solid var(--ef-border) !important;
    border-radius: var(--ef-radius-md) !important;
    box-shadow: 0 8px 24px rgba(26, 51, 46, 0.06);
    padding: var(--ef-space-2) !important;
    margin-bottom: var(--ef-space-2) !important;
  }}
  /* 8px entre linhas (e colunas) de KPI */
  [data-testid="stHorizontalBlock"]:has(.ef-kpi) {{
    margin-bottom: var(--ef-space-1) !important;
    gap: var(--ef-space-1) !important;
  }}

  .ef-kpi {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    box-shadow: 0 6px 18px rgba(26, 51, 46, 0.05);
    padding: var(--ef-space-2);
    height: 100%;
    min-height: 112px;
    margin-bottom: 0;
  }}
  .ef-kpi .ef-kpi-label {{
    color: var(--ef-muted);
    font-size: var(--ef-text-sm);
    font-weight: 600;
    letter-spacing: 0.01em;
    margin-bottom: var(--ef-space-1);
    display: flex;
    align-items: center;
    gap: var(--ef-space-1);
  }}
  .ef-kpi .ef-kpi-value {{
    color: var(--ef-text);
    font-size: var(--ef-text-lg);
    font-weight: 700;
    line-height: 1.25;
  }}
  .ef-kpi .ef-kpi-delta {{
    margin-top: var(--ef-space-1);
    font-size: var(--ef-text-xs);
    font-weight: 600;
  }}
  .ef-kpi .ef-kpi-delta.up {{ color: {SUCCESS}; }}
  .ef-kpi .ef-kpi-delta.down {{ color: {DANGER}; }}
  .ef-kpi .ef-kpi-delta.flat {{ color: var(--ef-muted); }}

  .ef-section-title {{
    font-size: var(--ef-text-lg);
    font-weight: 700;
    color: var(--ef-label);
    margin: 0 0 var(--ef-space-0) 0;
    letter-spacing: -0.01em;
  }}
  .ef-section-sub {{
    color: var(--ef-muted);
    font-size: var(--ef-text-sm);
    margin-bottom: var(--ef-space-2);
  }}
  .ef-hub-meta {{
    color: var(--ef-muted);
    font-size: var(--ef-text-xs);
    margin: -0.35rem 0 var(--ef-space-2) 0;
    letter-spacing: 0.01em;
  }}
  .ef-hub-meta b {{
    color: var(--ef-text);
    font-weight: 600;
  }}
  .ef-page-kicker {{
    font-size: var(--ef-text-xs);
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--ef-muted);
    margin-bottom: var(--ef-space-1);
  }}

  .ef-tip {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 16px;
    height: 16px;
    border-radius: var(--ef-radius-pill);
    background: var(--ef-mint);
    color: var(--ef-label);
    font-size: 10px;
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
    padding: var(--ef-space-1) var(--ef-space-2);
    border-radius: var(--ef-radius-sm);
    font-size: var(--ef-text-xs);
    font-weight: 500;
    width: max-content;
    max-width: 296px;
    z-index: 1000;
    white-space: normal;
    line-height: 1.35;
    box-shadow: 0 8px 20px rgba(0,0,0,0.18);
  }}

  .ef-pill {{
    display: inline-block;
    padding: var(--ef-space-0) var(--ef-space-1);
    border-radius: var(--ef-radius-pill);
    background: var(--ef-mint-soft);
    color: var(--ef-accent);
    font-size: var(--ef-text-xs);
    font-weight: 600;
  }}

  .ef-cal-grid {{
    display: grid;
    grid-template-columns: repeat(7, 1fr);
    gap: var(--ef-space-1);
  }}
  .ef-cal-cell {{
    background: var(--ef-mint-soft);
    border-radius: var(--ef-radius-sm);
    padding: var(--ef-space-1) var(--ef-space-0);
    text-align: center;
    font-size: var(--ef-text-xs);
    color: var(--ef-text);
    min-height: 44px;
  }}
  .ef-cal-cell.weekend {{
    background: var(--ef-weekend);
    color: var(--ef-muted);
  }}
  .ef-cal-cell.empty {{
    background: transparent;
    border: 1px dashed var(--ef-border);
    opacity: 0.35;
    min-height: 44px;
  }}
  .ef-cal-cell.header {{
    background: transparent;
    font-weight: 700;
    color: var(--ef-muted);
    min-height: auto;
  }}
  .ef-cal-cell .ef-cal-day {{
    display: block;
    font-weight: 700;
    font-size: var(--ef-text-sm);
    line-height: 1.25;
  }}
  .ef-cal-cell .ef-cal-peso {{
    display: block;
    margin-top: var(--ef-space-0);
    font-size: 10px;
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
    border: 2px solid #D97706;
    box-shadow: inset 0 0 0 1px rgba(217, 119, 6, 0.12);
  }}
  .ef-cal-cell.holiday.in-range {{
    background: #B45309;
    border-color: #FBBF24;
  }}
  .ef-cal-holiday-dot {{
    position: absolute;
    top: 4px;
    right: 4px;
    width: 6px;
    height: 6px;
    border-radius: var(--ef-radius-pill);
    background: #F59E0B;
  }}
  .ef-cal-cell.holiday.in-range .ef-cal-holiday-dot {{
    background: #FDE68A;
  }}
  .ef-cal-cell[data-feriado]:hover::after {{
    content: attr(data-feriado);
    position: absolute;
    left: 50%;
    bottom: calc(100% + 8px);
    transform: translateX(-50%);
    background: {FOREST};
    color: #fff;
    padding: var(--ef-space-1);
    border-radius: var(--ef-radius-sm);
    font-size: var(--ef-text-xs);
    font-weight: 500;
    width: max-content;
    max-width: 200px;
    z-index: 20;
    line-height: 1.25;
    box-shadow: 0 8px 16px rgba(0,0,0,0.18);
    pointer-events: none;
  }}
  .ef-cal-legend {{
    margin-top: var(--ef-space-2);
    font-size: var(--ef-text-xs);
    color: var(--ef-muted);
  }}
  .ef-cal-meta {{
    margin: 0.35rem 0 0.75rem 0;
    font-size: 0.92rem;
    color: var(--ef-text);
  }}
  .ef-cal-hint {{
    margin-bottom: 0.5rem;
    color: var(--ef-muted);
    font-size: 0.88rem;
  }}

  /* Dataframes / matrizes — não herdar texto claro sobre fundo pastel do Styler */
  [data-testid="stDataFrame"] {{
    border-radius: var(--ef-radius-md);
    overflow: hidden;
  }}
  [data-testid="stDataFrame"] [role="gridcell"],
  [data-testid="stDataFrame"] td,
  [data-testid="stDataFrame"] th {{
    color: inherit;
  }}
  section.main div[data-testid="stMetric"] {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    padding: var(--ef-space-2);
    box-shadow: 0 4px 16px rgba(26, 51, 46, 0.04);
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
    border-color: var(--ef-label) !important;
    color: #fff !important;
    border-radius: var(--ef-radius-sm) !important;
  }}

  [data-testid="stDataFrame"] {{
    border-radius: var(--ef-radius-md);
    overflow: hidden;
  }}

  /* Header transparente; NÃO esconder stToolbar — nele fica stExpandSidebarButton */
  header[data-testid="stHeader"] {{
    background: transparent !important;
  }}
  div[data-testid="stDecoration"],
  div[data-testid="stStatusWidget"],
  div[data-testid="stAppDeployButton"],
  div[data-testid="stToolbar"] [data-testid="stToolbarActions"] {{
    display: none !important;
  }}
  /* Botão nativo para reabrir a sidebar (Streamlit 1.58+) */
  [data-testid="stExpandSidebarButton"] {{
    display: flex !important;
    visibility: visible !important;
    opacity: 1 !important;
    z-index: 1000000 !important;
  }}
  [data-testid="stExpandSidebarButton"] button,
  button[data-testid="stExpandSidebarButton"] {{
    background: var(--ef-card) !important;
    border: 1px solid var(--ef-border) !important;
    border-radius: var(--ef-radius-sm) !important;
    box-shadow: 0 2px 8px rgba(45, 106, 79, 0.14) !important;
    color: var(--ef-label) !important;
    width: 40px !important;
    height: 40px !important;
  }}
  .stApp [data-testid="stMainBlockContainer"],
  .stApp .main .block-container {{
    padding-top: var(--ef-space-2) !important;
  }}

  @media (max-width: 768px) {{
    .ef-kpi .ef-kpi-value {{ font-size: var(--ef-text-md); }}
    .ef-card {{ padding: var(--ef-space-2); }}
    .ef-brand-name {{ font-size: var(--ef-text-sm); }}
  }}
</style>
"""
    st.html(_css)
    # Sync tema do menu Streamlit (localStorage) -> data-ef-theme + cookie.
    import streamlit.components.v1 as _components

    _components.html(
        """
<script>
(function () {
  function resolve() {
    var mode = "light";
    try {
      var store = window.parent.localStorage;
      var keys = Object.keys(store).filter(function (k) {
        return k.indexOf("stActiveTheme-") === 0;
      });
      var raw = null;
      for (var i = 0; i < keys.length; i++) {
        raw = store.getItem(keys[i]);
        if (raw) break;
      }
      var v = raw ? JSON.parse(raw) : null;
      if (v === "Dark") mode = "dark";
      else if (v === "Light") mode = "light";
      else {
        mode = window.parent.matchMedia("(prefers-color-scheme: dark)").matches
          ? "dark"
          : "light";
      }
    } catch (e) {
      try {
        mode = window.parent.matchMedia("(prefers-color-scheme: dark)").matches
          ? "dark"
          : "light";
      } catch (e2) {}
    }
    try {
      window.parent.document.documentElement.setAttribute("data-ef-theme", mode);
      window.parent.document.cookie =
        "ef_theme=" + mode + "; path=/; SameSite=Lax";
    } catch (e3) {}
  }
  resolve();
  setInterval(resolve, 400);
})();
</script>
        """,
        height=0,
        width=0,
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
    dark = _theme_type() == "dark"
    # Fundo transparente: acompanha o card (evita gráfico preto no Light quando type atrasa).
    paper = "rgba(0,0,0,0)"
    text = TEXT_DARK if dark else TEXT
    grid = MINT_SOFT_DARK if dark else MINT_SOFT
    border = BORDER_DARK if dark else BORDER
    _layout_kw = dict(
        paper_bgcolor=paper,
        plot_bgcolor=paper,
        font=dict(color=text, family="Segoe UI, Helvetica Neue, Arial, sans-serif", size=12),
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
    fig.update_xaxes(gridcolor=grid, zerolinecolor=border, showgrid=False)
    fig.update_yaxes(gridcolor=grid, zerolinecolor=border, showgrid=True)
    fig.update_traces(marker_line_width=0, selector=dict(type="scatter"))
    try:
        fig.update_traces(marker_cornerradius=8, selector=dict(type="bar"))
    except Exception:
        pass
    _aplicar_hover_plotly(fig)
