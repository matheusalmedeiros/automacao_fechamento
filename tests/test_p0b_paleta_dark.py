"""Testes permanentes da Fase 2 (P0-B): Paleta 6, zero azuis, Dark Mode e margens Plotly."""
from __future__ import annotations

import ast
import datetime as dt
import re
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from ui import theme
from ui.pages import caixa as caixa_page
from ui.pages import operacional as ops_page
from ui.pages import tesouraria as tes_page

RAIZ = Path(__file__).resolve().parents[1]

_PALETA6_EXATA = {
    "#2D6A4F", "#3D906B", "#5DDCA3", "#7DFFB3", "#C8E6C9",
    "#F8FAFB", "#FFFFFF", "#FFF", "#1A2E24", "#5A6F64", "#D5E5DA", "#B91C1C",
    "#0B1210", "#14201A", "#2A3D34", "#E8EEEA", "#9CA3AF", "#4E6B5C", "#1B2E24",
    "#F0B429",
}
_AZUIS_PROIBIDOS = (
    "#2563eb", "#636efa", "#1f77b4", "#4c78a8", "#00b4d8", "#0ea5e9", "#3b82f6",
)
_RE_HEX = re.compile(r"#[0-9A-Fa-f]{3,8}\b")


def _fmt_br(val, prefix: str = "R$ ", precision: int = 2) -> str:
    s = f"{abs(float(val)):,.{precision}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"-{prefix}{s}" if float(val) < 0 else f"{prefix}{s}"


def test_zero_hex_fora_paleta6_e_zero_azul_em_arquivos_p0b() -> None:
    alvos = (
        RAIZ / "ui" / "pages" / "tesouraria.py",
        RAIZ / "ui" / "pages" / "caixa.py",
        RAIZ / "ui" / "pages" / "operacional.py",
        RAIZ / "ui" / "pages" / "forecast.py",
    )
    for arq in alvos:
        src = arq.read_text(encoding="utf-8")
        ast.parse(src, filename=str(arq))
        assert "use_container_width" not in src
        for m in _RE_HEX.finditer(src):
            hx = m.group(0).upper()
            assert hx in _PALETA6_EXATA, f"Hex fora da Paleta 6 em {arq.name}: {hx}"
        src_l = src.lower()
        for azul in _AZUIS_PROIBIDOS:
            assert azul not in src_l, f"Azul proibido {azul} em {arq.name}"

    # Verifica ausência de cores inline antigas no KPI Ciclo Financeiro em Tesouraria
    tes_src = (RAIZ / "ui" / "pages" / "tesouraria.py").read_text(encoding="utf-8")
    assert 'class="ef-kpi ef-kpi-destaque"' in tes_src
    assert 'style="color:#1A2E24;"' not in tes_src
    assert 'style="color:#2D6A4F;"' not in tes_src

    # Verifica ausência de hex antigos nos Stylers FP&A e HTML de e-mail em dashboard.py
    dash_src = (RAIZ / "dashboard.py").read_text(encoding="utf-8")
    for hex_banido in (
        "#e8eef5", "#fff3cd", "#f8d7da", "#1f2937",
        "#d9ead3", "#c6efce", "#a9d08e", "#1b4332", "#d9e2de",
    ):
        assert hex_banido not in dash_src.lower(), f"Hex antigo {hex_banido} ainda em dashboard.py"


def test_graficos_tesouraria_light_dark_sem_pastel_claro_e_hover_closest() -> None:
    serie_prev = [
        {
            "data": (dt.date(2026, 12, 29) + dt.timedelta(days=i)).isoformat(),
            "saldo_livre": v,
            "tipo_dia": "previsto",
        }
        for i, v in enumerate([50_000.0, -20_000.0, -100_000.0, 30_000.0])
    ]
    df_prev = tes_page.preparar_tabela_previsao(serie_prev)
    df_ev = pd.DataFrame(
        [
            {
                "Mês/Ano": "11/2026",
                "Mes_Label": "Nov/26",
                "Caixa Bancário": 30_000.0,
                "A Receber Total": 300_000.0,
                "Dívidas Totais": 450_000.0,
                "Posição Líquida": -120_000.0,
                "Estoque Total": 900_000.0,
            },
            {
                "Mês/Ano": "12/2026",
                "Mes_Label": "Dez/26",
                "Caixa Bancário": 60_000.0,
                "A Receber Total": 320_000.0,
                "Dívidas Totais": 400_000.0,
                "Posição Líquida": -20_000.0,
                "Estoque Total": 950_000.0,
            },
        ]
    )

    for tema in ("light", "dark"):
        with patch.object(tes_page, "_theme_type", return_value=tema):
            f_prev = tes_page.construir_grafico_previsao(df_prev, dias=7)
            f_ev = tes_page.construir_grafico_evolucao_patrimonial(df_ev, "Últimos 12 meses")
            f_end = tes_page.construir_grafico_endividamento(df_ev, "Últimos 12 meses")
            f_est = tes_page.construir_grafico_estoque(df_ev, "Últimos 12 meses")
            for fig in (f_prev, f_ev, f_end, f_est):
                assert fig.layout.hovermode == "closest"
                assert fig.layout.xaxis.showspikes is False
                assert fig.layout.yaxis.showspikes is False
                js = fig.to_json().lower()
                for azul in _AZUIS_PROIBIDOS:
                    assert azul not in js, f"Azul Plotly em tesouraria ({tema}): {azul}"
            if tema == "dark":
                for ann in f_prev.layout.annotations:
                    bg = str(ann.bgcolor).lower()
                    assert "#fee2e2" not in bg and "#fef3c7" not in bg
                assert f_est.data[0].line.color == theme.MINT_BRIGHT
                assert f_ev.data[3].line.color == theme.TEXT_DARK
            else:
                assert f_est.data[0].line.color == theme.FOREST
                assert f_ev.data[3].line.color == theme.TEXT


def test_graficos_caixa_margens_preservadas_e_zero_azul() -> None:
    df_d = pd.DataFrame([{"Macro_Categoria": "FORNECEDORES", "Valor Abs": 120_000.0}])
    df_e = pd.DataFrame(
        [
            {"Macro_Categoria": "RECEITA_OPERACIONAL_BRUTA", "Valor (R$)": 500_000.0},
            {"Macro_Categoria": "DESPESAS_FINANCEIRAS", "Valor (R$)": 10_000.0},
            {"Macro_Categoria": "EMPRESTIMOS_FINANCIAMENTOS", "Valor (R$)": 20_000.0},
            {"Macro_Categoria": "DEVOLUCOES", "Valor (R$)": 5_000.0},
        ]
    )
    df_c = pd.DataFrame(
        [
            {"Período": "11/2026", "Métrica": "EBITDA Caixa", "Valor": 100_000.0},
            {"Período": "10/2026", "Métrica": "EBITDA Caixa", "Valor": 80_000.0},
        ]
    )

    for tema in ("light", "dark"):
        with patch.object(caixa_page, "_theme_type", return_value=tema):
            fd = caixa_page.construir_fig_despesas_caixa(df_d, _fmt_br)
            fe = caixa_page.construir_fig_entradas_caixa(df_e, _fmt_br)
            fc = caixa_page.construir_fig_comparativo_caixa(df_c, _fmt_br)
            # Margens customizadas preservadas APÓS aplicar_tema_plotly
            assert int(fe.layout.margin.r) == 125
            assert int(fc.layout.margin.t) == 90
            # Paridade semântica em Entradas por categoria (nunca verde em empréstimo/devolução)
            cores_ent = {tr.name: str(tr.marker.color).lower() for tr in fe.data}
            assert cores_ent["Não operacional"] == theme.AMBER.lower()
            assert "240, 180, 41" in cores_ent["Abaixo do EBITDA"] or "240,180,41" in cores_ent["Abaixo do EBITDA"]
            assert "185, 28, 28" in cores_ent["Ajuste/Estorno"] or "185,28,28" in cores_ent["Ajuste/Estorno"]
            assert "93, 220, 163" not in cores_ent["Não operacional"]
            assert "61, 144, 107" not in cores_ent["Não operacional"]
            assert "45, 106, 79" not in cores_ent["Não operacional"]
            assert "93, 220, 163" not in cores_ent["Ajuste/Estorno"]
            assert "61, 144, 107" not in cores_ent["Ajuste/Estorno"]
            assert "45, 106, 79" not in cores_ent["Ajuste/Estorno"]
            for fig in (fd, fe, fc):
                assert fig.layout.hovermode == "closest"
                assert fig.layout.xaxis.showspikes is False
                assert fig.layout.yaxis.showspikes is False
                js = fig.to_json().lower()
                for azul in _AZUIS_PROIBIDOS:
                    assert azul not in js, f"Azul Plotly em caixa ({tema}): {azul}"


def test_operacional_styler_dark_e_fig1_margem_preservada() -> None:
    df = pd.DataFrame({"Métrica": ["Venda"], "Δ%": ["+10,0%"], "Δ% CMV": ["-5,0%"]})
    with patch.object(ops_page, "_theme_type", return_value="light"):
        css_l = ops_page._estilo_variacao(df).to_html()
    assert "#E8F5E9" not in css_l and "#FEE2E2" not in css_l
    assert "61, 144, 107" in css_l and "185, 28, 28" in css_l

    with patch.object(ops_page, "_theme_type", return_value="dark"):
        css_d = ops_page._estilo_variacao(df).to_html()
    assert "#E8F5E9" not in css_d and "#FEE2E2" not in css_d
    assert theme.MINT_BRIGHT.lower() in css_d.lower()
    assert theme.AMBER.lower() in css_d.lower()

    # Margem r=55, t=55 em fig1 preservada pós-aplicar_tema_plotly
    ops_src = (RAIZ / "ui" / "pages" / "operacional.py").read_text(encoding="utf-8")
    idx_tema = ops_src.index("aplicar_tema_plotly(fig1)")
    idx_margin = ops_src.index("fig1.update_layout(xaxis_title=", idx_tema)
    assert idx_margin > idx_tema
    assert "_desativar_spikes_e_hover_unico(fig1)" in ops_src


def test_styler_ultimos_8d_e_dashboard_fpa_dark_light() -> None:
    import dashboard

    df_8 = pd.DataFrame({"Indicador": ["Recebimentos", "Caixa livre", "Caixa total"], "28/12 (seg.)": ["1", "2", "3"]})
    with patch.object(tes_page, "_theme_type", return_value="dark"):
        html_8d = tes_page.estilizar_tabela_ultimos_8d(df_8).to_html()
    assert theme.CARD_DARK.lower() in html_8d.lower()
    assert theme.MINT_SOFT_DARK.lower() in html_8d.lower()
    assert "#E2F2E8" not in html_8d

    matriz = pd.DataFrame({"11/2026": [100.0, 200.0]}, index=["Fornecedor A", "Saldo"])
    om = pd.DataFrame({"fornecedor": ["Fornecedor A"]})
    fl = pd.DataFrame({"fornecedor": ["Fornecedor A"]})
    for tema in ("light", "dark"):
        with patch.object(dashboard, "_theme_type", return_value=tema):
            h1 = dashboard._estilizar_matriz_risco(matriz, om, fl, "11/2026").to_html()
            h2 = dashboard._estilizar_matriz_ax(matriz, "11/2026").to_html()
            h3 = dashboard._estilizar_matriz_ax_qtd(pd.DataFrame({"11/2026": [2, 2]}, index=["Fornecedor A", "Saldo"]), "11/2026").to_html()
        for h in (h1, h2, h3):
            for ban in ("#e8eef5", "#fff3cd", "#f8d7da", "#d9ead3", "#c6efce", "#a9d08e", "#1f2937"):
                assert ban not in h.lower()


def test_auditorias_estruturais_cards_e_scorecard_ptbr() -> None:
    import dashboard

    df_aud = pd.DataFrame(
        [
            {"regra": "BPV_41497", "status": "ALERTA", "detalhe": "Saldo 41497 pendente", "valor_ref": 1858.0},
            {"regra": "ESTORNOS", "status": "OK", "detalhe": "Sintético soma zero", "valor_ref": 0.0},
            {"regra": "IMOBILIZADO", "status": "INFO", "detalhe": "Aquisição TI <100%", "valor_ref": 833.33},
            {"regra": "TRANSFERENCIAS", "status": "ERRO", "detalhe": "Diferença interna", "valor_ref": 155.8},
            {"regra": "VARIACAO", "status": "OK", "detalhe": "Sem desvios", "valor_ref": 0.0},
        ]
    )
    cards = dashboard.construir_cards_auditorias_estruturais_html(df_aud)
    assert len(cards) == 5
    cards_joined = "\n".join(cards)
    assert "ef-fc-hero is-compact" in cards_joined
    assert "ef-fc-pill is-warn" in cards_joined
    assert "ef-fc-pill is-neg" in cards_joined
    assert "ef-fc-pill is-pos" in cards_joined
    assert "ef-dre-badge-muted" in cards_joined
    assert "BPV · 41497" in cards_joined
    assert "R$ 1.858,00" in cards_joined
    assert "Sem divergência" in cards_joined
    for emoji in ("✅", "⚠️", "ℹ️", "❌"):
        assert emoji not in cards_joined

    tabela = dashboard.construir_tabela_auditorias_estruturais_html(df_aud)
    assert 'class="ef-fc-scorecard"' in tabela
    assert "Valor de Referência" in tabela
    assert "Detalhe da Auditoria" in tabela
    assert "valor_ref" not in tabela
    assert "R$ 1.858,00" in tabela
    assert "R$ 833,33" in tabela
    assert "R$ 155,80" in tabela
    assert "R$ 0,00" in tabela
    assert "&lt;100%" in tabela
    assert 'class="is-highlight"' in tabela
    assert "ef-fc-pill is-warn" in tabela

    # Confirma ausência de st.metric em render_aba_conciliacao_fpna
    dash_src = (RAIZ / "dashboard.py").read_text(encoding="utf-8")
    bloco_fpna = dash_src.split("def render_aba_conciliacao_fpna():", 1)[1].split("\ndef ", 1)[0]
    assert "st.metric(" not in bloco_fpna
    assert 'st.dataframe(df_aud[["regra"' not in bloco_fpna

    # _agrupar_entradas marca cauda como Grupo="Outros"
    df_many = pd.DataFrame(
        [{"Macro_Categoria": f"CAT_{i}", "Valor (R$)": float(100 - i)} for i in range(15)]
    )
    ag = caixa_page._agrupar_entradas(df_many, top_n=12)
    assert ag.loc[ag["Macro_Categoria"] == "Outros", "Grupo"].iloc[0] == "Outros"
