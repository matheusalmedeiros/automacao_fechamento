"""Testes da Fase 1 (P0-A): token AMBER, camadas Dark Mode, tabelas, pills e hover Plotly."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import plotly.graph_objects as go

from ui import theme

RAIZ = Path(__file__).resolve().parents[1]


def test_token_amber_oficializado_e_retrocompativel() -> None:
    assert theme.AMBER == "#F0B429"
    assert theme.DELTA_NEG_DARK == theme.AMBER

    theme_src = (RAIZ / "ui" / "theme.py").read_text(encoding="utf-8")
    tokens_css = (RAIZ / "design-handoff" / "tokens.css").read_text(encoding="utf-8")

    assert "--ef-amber: {AMBER};" in theme_src
    assert "--ef-danger: {DANGER};" in theme_src
    assert "--ef-amber: #F0B429;" in tokens_css
    assert "tr.is-group" in tokens_css
    assert "tr.is-highlight" in tokens_css
    assert "rgba(240, 180, 41, 0.12)" in tokens_css


def test_contraste_ef_fc_warn_light_e_dark() -> None:
    theme_src = (RAIZ / "ui" / "theme.py").read_text(encoding="utf-8")

    bloco_light = theme_src.split("  .ef-fc-warn {{", 1)[1].split("}}", 1)[0]
    assert "color: {DANGER};" in bloco_light
    assert "{AMBER}" not in bloco_light
    assert "{DELTA_NEG_DARK}" not in bloco_light
    assert "#F0B429" not in bloco_light

    bloco_dark = theme_src.split('html[data-ef-theme="dark"] .ef-fc-warn {{', 1)[1].split("}}", 1)[0]
    assert "color: {AMBER};" in bloco_dark

    bloco_hl_light = theme_src.split("table.ef-fc-scorecard tbody tr.is-highlight .ef-fc-warn {{", 1)[1].split("}}", 1)[0]
    assert "color: {DANGER};" in bloco_hl_light

    bloco_hl_dark = theme_src.split(
        'html[data-ef-theme="dark"] table.ef-fc-scorecard tbody tr.is-highlight .ef-fc-warn {{', 1
    )[1].split("}}", 1)[0]
    assert "color: {AMBER};" in bloco_hl_dark


def test_regras_dark_paineis_tabelas_pills_e_limpeza_css() -> None:
    theme_src = (RAIZ / "ui" / "theme.py").read_text(encoding="utf-8")

    # Painéis Dark em SIDEBAR_BG_DARK com borda sutil e padding var(--ef-space-3)
    assert 'html[data-ef-theme="dark"] .ef-card,' in theme_src
    assert 'html[data-ef-theme="dark"] div[data-testid="stVerticalBlockBorderWrapper"]:has(.ef-card-mark) {{' in theme_src
    bloco_painel_dark = theme_src.split('html[data-ef-theme="dark"] .ef-card,', 1)[1].split("}}", 1)[0]
    assert "background: {SIDEBAR_BG_DARK} !important;" in bloco_painel_dark
    assert "rgba(78, 107, 92, 0.45)" in bloco_painel_dark

    bloco_painel_base = theme_src.split('  div[data-testid="stVerticalBlockBorderWrapper"]:has(.ef-card-mark) {{', 1)[1].split("}}", 1)[0]
    assert "padding: var(--ef-space-3) !important;" in bloco_painel_base

    # KPI delta e .ef-pill no Dark
    assert 'html[data-ef-theme="dark"] .ef-kpi .ef-kpi-delta.up {{ color: {MINT_BRIGHT}; }}' in theme_src
    assert 'html[data-ef-theme="dark"] .ef-kpi .ef-kpi-delta.down {{ color: {AMBER}; }}' in theme_src
    assert 'html[data-ef-theme="dark"] .ef-pill {{' in theme_src

    # Tabelas HTML (.ef-fc-scorecard, .ef-dre-table, .ef-cmv-contab)
    for tabela in ("table.ef-fc-scorecard", "table.ef-dre-table", ".ef-cmv-contab"):
        assert f'html[data-ef-theme="dark"] {tabela} tbody tr:nth-child(odd) td' in theme_src
        assert f'html[data-ef-theme="dark"] {tabela} tbody tr:nth-child(even) td' in theme_src
        assert f'html[data-ef-theme="dark"] {tabela} tbody tr:hover td' in theme_src
    assert "rgba(78, 107, 92, 0.30)" in theme_src
    assert "rgba(93, 220, 163, 0.08)" in theme_src

    # Desacoplamento tr.is-group vs tr.is-highlight (Meta Alvo âmbar 3px)
    assert "table.ef-fc-scorecard tbody tr.is-group td {{" in theme_src
    assert 'html[data-ef-theme="dark"] table.ef-fc-scorecard tbody tr.is-group td {{' in theme_src
    assert "border-left: 3px solid {AMBER};" in theme_src
    assert "rgba(240, 180, 41, 0.12)" in theme_src

    # Pills semânticas Dark — alerta âmbar vs erro crítico vermelho translúcido
    for sel_neg in (
        'html[data-ef-theme="dark"] .ef-fc-pill.is-neg {{',
        'html[data-ef-theme="dark"] .ef-dre-badge-err {{',
    ):
        bloco_neg = theme_src.split(sel_neg, 1)[1].split("}}", 1)[0]
        assert "rgba(185, 28, 28, 0.22)" in bloco_neg
        assert "rgba(185, 28, 28, 0.50)" in bloco_neg
        assert "color: {TEXT_DARK};" in bloco_neg

    # Sem #94A3B8 e sem regra duplicada de [data-testid="stDataFrame"]
    assert "#94A3B8" not in theme_src
    assert "#94a3b8" not in theme_src
    ocorrencias_df = re.findall(r'^\s*\[data-testid="stDataFrame"\] \{\{', theme_src, flags=re.MULTILINE)
    assert len(ocorrencias_df) == 1

    # Blocos protegidos contra hex literal continuam 100% livres de #RRGGBB
    bloco_tabs = theme_src.split("st-key-ef_dre_subtabs", 1)[1].split("Cockpit Executivo FP&A", 1)[0]
    bloco_fc = theme_src.split("Cockpit Executivo FP&A", 1)[1].split("/* Plotly:", 1)[0]
    assert not re.findall(r"#[0-9A-Fa-f]{6}\b", bloco_tabs)
    assert not re.findall(r"#[0-9A-Fa-f]{6}\b", bloco_fc)


def test_hover_e_grid_plotly_dark_e_light() -> None:
    fig_dark = go.Figure(go.Scatter(x=["A", "B"], y=[10, 20], name="Série"))
    theme._aplicar_hover_plotly(fig_dark, theme="dark")
    assert fig_dark.layout.hoverlabel.bgcolor == theme.CARD_DARK
    assert fig_dark.layout.hoverlabel.bordercolor == theme.BORDER_DARK
    assert fig_dark.layout.hoverlabel.font.color == theme.TEXT_DARK
    assert fig_dark.layout.xaxis.spikecolor == theme.BORDER_DARK

    fig_light = go.Figure(go.Scatter(x=["A", "B"], y=[10, 20], name="Série"))
    theme._aplicar_hover_plotly(fig_light, theme="light")
    assert fig_light.layout.hoverlabel.bgcolor == theme.CARD
    assert fig_light.layout.hoverlabel.bordercolor == theme.BORDER
    assert fig_light.layout.hoverlabel.font.color == theme.TEXT
    assert fig_light.layout.xaxis.spikecolor == theme.BORDER

    # aplicar_tema_plotly aplica grade translúcida no dark
    orig = theme._theme_type
    try:
        theme._theme_type = lambda: "dark"
        fig_tema_d = go.Figure(go.Scatter(x=["A", "B"], y=[10, 20], name="Série"))
        theme.aplicar_tema_plotly(fig_tema_d)
        assert fig_tema_d.layout.yaxis.gridcolor == "rgba(78, 107, 92, 0.30)"
        assert fig_tema_d.layout.hoverlabel.bgcolor == theme.CARD_DARK
        assert fig_tema_d.layout.hoverlabel.font.color == theme.TEXT_DARK
    finally:
        theme._theme_type = orig


def test_arquivos_fase1_sem_use_container_width_e_ast_valida() -> None:
    for rel in (
        "ui/theme.py",
        "ui/pages/balanco_patrimonial.py",
        "ui/pages/forecast.py",
    ):
        caminho = RAIZ / rel
        src = caminho.read_text(encoding="utf-8")
        assert "use_container_width" not in src, f"use_container_width encontrado em {rel}"
        ast.parse(src, filename=str(caminho))


def test_theme_type_prioriza_session_state_e_rejeita_invalidos() -> None:
    from types import SimpleNamespace
    from unittest.mock import patch

    def _ctx(bg: str | None = None, ttype: str | None = None):
        return SimpleNamespace(theme=SimpleNamespace(backgroundColor=bg, type=ttype))

    # Prioridade 1: ef_synced_theme
    fake_st = SimpleNamespace(
        session_state={theme.THEME_STATE_KEY: "dark"},
        context=_ctx(bg="#FFFFFF", ttype="light"),
    )
    with patch.object(theme, "st", fake_st):
        assert theme._theme_type() == "dark"

    # Prioridade 2: ef_theme_bridge (dict ou objeto com .theme)
    fake_st.session_state = {theme.THEME_BRIDGE_KEY: {"theme": "dark"}}
    with patch.object(theme, "st", fake_st):
        assert theme._theme_type() == "dark"

    fake_st.session_state = {theme.THEME_BRIDGE_KEY: SimpleNamespace(theme="light")}
    with patch.object(theme, "st", fake_st):
        assert theme._theme_type() == "light"

    # Rejeição de valores inválidos -> fallback para st.context.theme
    for invalido in ("auto", "system", "", 123, None, {"theme": "blue"}):
        fake_st.session_state = {
            theme.THEME_STATE_KEY: invalido,
            theme.THEME_BRIDGE_KEY: invalido,
        }
        fake_st.context = _ctx(bg="#0B1210", ttype="dark")
        with patch.object(theme, "st", fake_st):
            assert theme._theme_type() == "dark"

        fake_st.context = _ctx(bg=None, ttype="light")
        with patch.object(theme, "st", fake_st):
            assert theme._theme_type() == "light"

        fake_st.context = _ctx(bg=None, ttype=None)
        with patch.object(theme, "st", fake_st):
            assert theme._theme_type() == "light"


def test_bridge_tema_sem_reload_com_trava_antiloop_e_sem_v1() -> None:
    theme_src = (RAIZ / "ui" / "theme.py").read_text(encoding="utf-8")
    bridge_js = theme._THEME_BRIDGE_JS

    # Proibições estritas: zero polling, zero observer, zero head, zero reload, zero v1
    assert "setInterval" not in theme_src
    assert "MutationObserver" not in theme_src
    assert "document.head" not in bridge_js
    assert "doc.head" not in bridge_js
    assert "window.location.reload" not in theme_src
    assert "location.reload" not in theme_src
    assert "components.v1" not in theme_src
    assert "setTimeout" not in bridge_js

    # Chave exata do Streamlit 1.62.0 + arquitetura 100% orientada a evento
    assert 'v2, "component"' in theme_src
    assert '"stActiveTheme-"' in bridge_js
    assert '"-v2"' in bridge_js
    assert "window.location.pathname" in bridge_js
    assert "Storage.prototype.setItem" in bridge_js
    assert "window.__efThemeHookInstalled" in bridge_js
    assert "window.__efLastSentTheme" in bridge_js
    assert "window.__efInitialThemeSynced" in bridge_js
    assert "window.__efBridgeRef" in bridge_js
    assert "requestAnimationFrame" in bridge_js
    assert "prefers-color-scheme: dark" in bridge_js
    assert 'addEventListener("storage"' in bridge_js
    assert 'setStateValue("theme", nextTheme)' in bridge_js
    assert 'setStateValue("theme", initialTheme)' in bridge_js


def test_apptest_hot_swap_tema_preserva_aba_e_atualiza_plotly() -> None:
    import warnings
    from streamlit.testing.v1 import AppTest

    script = f"""
import sys
sys.path.insert(0, {str(RAIZ)!r})
import json
import plotly.graph_objects as go
import streamlit as st
from ui.theme import _theme_type, aplicar_tema_plotly, inject_styles
from ui.pages.forecast import construir_fig_sankey_forecast

inject_styles()
st.session_state.setdefault("ef_nav_page", "dre")
st.session_state.setdefault("dre_subtab_ativa", "Balanço Patrimonial")

fig = go.Figure(go.Scatter(x=["A", "B"], y=[10, 20], name="Série"))
aplicar_tema_plotly(fig)
sk = construir_fig_sankey_forecast({{
    "rob_fc": 1_000_000.0,
    "gasto_variavel_com_deducoes_fc": -400_000.0,
    "mc_fc": 600_000.0,
    "gasto_fixo_total_fc": -450_000.0,
    "ebitda_fc": 150_000.0,
    "pos_ebitda_fc": -50_000.0,
    "lucro_liquido_fc": 100_000.0,
}})
st.write(json.dumps({{
    "theme": _theme_type(),
    "page": st.session_state["ef_nav_page"],
    "subtab": st.session_state["dre_subtab_ativa"],
    "hover_bg": fig.layout.hoverlabel.bgcolor,
    "grid": fig.layout.yaxis.gridcolor,
    "sankey_gv_node": sk.data[0].node.color[2],
}}))
"""
    import json

    with warnings.catch_warnings(record=True) as wlist:
        warnings.simplefilter("always")
        at = AppTest.from_string(script, default_timeout=25)
        at.session_state["ef_synced_theme"] = "light"
        at.run()
        assert not at.exception
        d_light = json.loads(at.markdown[-1].value)
        assert d_light["theme"] == "light"
        assert d_light["page"] == "dre"
        assert d_light["subtab"] == "Balanço Patrimonial"
        assert d_light["hover_bg"] == theme.CARD
        assert d_light["grid"] == theme.BORDER

        # Hot-swap para Dark preservando aba e sub-aba
        at.session_state["ef_synced_theme"] = "dark"
        at.run()
        assert not at.exception
        d_dark = json.loads(at.markdown[-1].value)
        assert d_dark["theme"] == "dark"
        assert d_dark["page"] == "dre"
        assert d_dark["subtab"] == "Balanço Patrimonial"
        assert d_dark["hover_bg"] == theme.CARD_DARK
        assert d_dark["grid"] == "rgba(78, 107, 92, 0.30)"
        assert d_dark["sankey_gv_node"] == "rgba(185,28,28,0.78)"

        # Volta para Light preservando aba e sub-aba
        at.session_state["ef_synced_theme"] = "light"
        at.run()
        assert not at.exception
        d_light2 = json.loads(at.markdown[-1].value)
        assert d_light2["theme"] == "light"
        assert d_light2["page"] == "dre"
        assert d_light2["subtab"] == "Balanço Patrimonial"
        assert d_light2["hover_bg"] == theme.CARD
        assert d_light2["grid"] == theme.BORDER
        assert not wlist, f"Warnings inesperados: {[str(w.message) for w in wlist]}"


def test_feriados_calendario_ambar_e_barra_filtros_compacta() -> None:
    import json
    from streamlit.testing.v1 import AppTest
    from ui import filters_panel

    theme_src = (RAIZ / "ui" / "theme.py").read_text(encoding="utf-8")

    # 1. Feriados em AMBER (#F0B429) com alto contraste escuro e sem DANGER
    bloco_hol_l = theme_src.split("  .ef-cal-cell.day-holiday {{", 1)[1].split("}}", 1)[0]
    assert "background: {AMBER} !important;" in bloco_hol_l
    assert "color: {TEXT} !important;" in bloco_hol_l
    assert "{DANGER}" not in bloco_hol_l

    bloco_hol_d = theme_src.split('html[data-ef-theme="dark"] .ef-cal-cell.day-holiday {{', 1)[1].split("}}", 1)[0]
    assert "background: {AMBER} !important;" in bloco_hol_d
    assert "color: {BG_DARK} !important;" in bloco_hol_d
    assert "{DANGER}" not in bloco_hol_d

    bloco_sw_l = theme_src.split("  .ef-cal-swatch.hol {{", 1)[1].split("}}", 1)[0]
    assert "background: {AMBER};" in bloco_sw_l and "{DANGER}" not in bloco_sw_l
    bloco_sw_d = theme_src.split('html[data-ef-theme="dark"] .ef-cal-swatch.hol {{', 1)[1].split("}}", 1)[0]
    assert "background: {AMBER};" in bloco_sw_d and "{DANGER}" not in bloco_sw_d

    bloco_fac_l = theme_src.split("  .ef-cal-cell.day-facultativo {{", 1)[1].split("}}", 1)[0]
    assert "1px solid {AMBER}" in bloco_fac_l and "rgba(240, 180, 41, 0.20)" in bloco_fac_l

    # Sem bolinha amarela sobre fundo âmbar sólido em feriados
    cal_src = (RAIZ / "ui" / "hub_calendar.py").read_text(encoding="utf-8")
    assert 'class="ef-cal-holiday-dot"' not in cal_src
    assert 'class="ef-cal-holiday-dot facultativo"' in cal_src

    # 2. Barra compacta e CTA Filtros em destaque (Light FOREST/ACCENT, Dark MINT/BG_DARK/MINT_BRIGHT)
    assert ".ef-filter-bar-compact-mark" in theme_src
    bloco_cta_l = theme_src.split(
        '[data-testid="stHorizontalBlock"]:has(.ef-filter-bar-compact-mark) [data-testid="stPopover"] button {{', 1
    )[1].split("}}", 1)[0]
    assert "background: {FOREST} !important;" in bloco_cta_l
    assert "color: {CARD} !important;" in bloco_cta_l
    bloco_cta_d = theme_src.split(
        'html[data-ef-theme="dark"] [data-testid="stHorizontalBlock"]:has(.ef-filter-bar-compact-mark) [data-testid="stPopover"] button {{', 1
    )[1].split("}}", 1)[0]
    assert "background: {MINT} !important;" in bloco_cta_d
    assert "color: {BG_DARK} !important;" in bloco_cta_d
    assert "background: {MINT_BRIGHT} !important;" in theme_src

    # HTML da barra compacta com escape seguro
    html_bar = filters_panel.construir_barra_filtros_compacta_html(
        "Visão Operacional", 'Loja <A> & "B"', "31/12/2026", "30/11/2026"
    )
    assert "ef-filter-bar-compact-mark" in html_bar
    assert "Unidade:" in html_bar and "Base:" in html_bar and "Comp.:" in html_bar
    assert "Loja &lt;A&gt; &amp; &quot;B&quot;" in html_bar

    # 3. AppTest validando popover + reatividade dos 3 filtros em modo compacto
    script = f"""
import sys, json
sys.path.insert(0, {str(RAIZ)!r})
import pandas as pd
import streamlit as st
from ui.filters_panel import render_topbar_filters

df_g = pd.DataFrame([
    {{"Nome da Loja": "Centro", "Data inicial": "01/11/2026", "Data Fim": "30/11/2026", "Qtde Dias Uteis": 21.0, "Venda Total": 100.0}},
    {{"Nome da Loja": "Centro", "Data inicial": "01/12/2026", "Data Fim": "31/12/2026", "Qtde Dias Uteis": 22.0, "Venda Total": 120.0}},
    {{"Nome da Loja": "Sul", "Data inicial": "01/11/2026", "Data Fim": "30/11/2026", "Qtde Dias Uteis": 21.0, "Venda Total": 80.0}},
    {{"Nome da Loja": "Sul", "Data inicial": "01/12/2026", "Data Fim": "31/12/2026", "Qtde Dias Uteis": 22.0, "Venda Total": 90.0}},
])
f = render_topbar_filters(df_g, pagina_label="Visão Operacional", exibir_topbar=True, compacto=True, pagina_key="operacional")
st.write(json.dumps({{
    "loja": f["loja_selecionada"],
    "per": f["periodo_selecionado"],
    "ant": f["periodo_anterior"],
}}))
"""
    at = AppTest.from_string(script, default_timeout=20).run()
    assert not at.exception
    md_init = "\n".join(str(m.value) for m in at.markdown)
    assert "Unidade:" in md_init and "Toda a Rede" in md_init
    assert "Base:" in md_init and "31/12/2026" in md_init
    assert "Comp.:" in md_init and "30/11/2026" in md_init

    at.selectbox(key="ef_filtro_loja").set_value("Sul").run()
    assert not at.exception
    md_sul = "\n".join(str(m.value) for m in at.markdown)
    assert "Sul" in md_sul
    payload = json.loads(at.markdown[-1].value)
    assert payload["loja"] == "Sul"
    assert payload["per"] == "31/12/2026"
    assert payload["ant"] == "30/11/2026"

