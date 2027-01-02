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
