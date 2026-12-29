"""Testes unitários da Onda 2 da Análise Crítica (faxina, UX executiva e Report EBITDA Caixa)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

import dashboard
from src.conciliador_caixa import _auditar_estornos
from src.report_executivo import montar_corpo_email_executivo
from ui import components, filters_panel
from ui.pages import caixa as caixa_page


RAIZ = Path(__file__).resolve().parent.parent


# --- [CRIT-03], [CRIT-04], [CRIT-05], [CRIT-17], [CRIT-27] Faxina de fósseis ---

def test_onda2_fosseis_e_controles_mortos_removidos():
    # [CRIT-03] ui/raw_alerts.py aposentado e sem referências
    assert not (RAIZ / "ui" / "raw_alerts.py").exists()
    hub_src = (RAIZ / "ui" / "pages" / "hub.py").read_text(encoding="utf-8")
    ops_src = (RAIZ / "ui" / "pages" / "operacional.py").read_text(encoding="utf-8")
    assert "raw_alerts" not in hub_src
    assert "raw_alerts" not in ops_src

    # [CRIT-04] Tutorial POP removido (mantendo [CRIT-24] intacto: fig1..fig11 e Colunas-chave preservados!)
    assert "Tutorial POP" not in ops_src
    assert "_render_tutorial_pop" not in ops_src
    assert "_painel_sticky_keys" in ops_src  # [CRIT-24] preservado

    # [CRIT-17] Modo auditoria removido da topbar e das assinaturas
    fp_src = (RAIZ / "ui" / "filters_panel.py").read_text(encoding="utf-8")
    dash_src = (RAIZ / "dashboard.py").read_text(encoding="utf-8")
    assert "Modo auditoria" not in fp_src
    assert "KEY_AUD" not in fp_src
    assert "modo_auditoria" not in ops_src
    assert "modo_auditoria" not in dash_src

    # [CRIT-05] Sem mensagens mandando rodar main.py nas telas web
    caixa_src = (RAIZ / "ui" / "pages" / "caixa.py").read_text(encoding="utf-8")
    fc_src = (RAIZ / "ui" / "pages" / "forecast.py").read_text(encoding="utf-8")
    assert "main.py" not in caixa_src
    assert "main.py" not in fc_src
    assert "Execute o `main.py`" not in dash_src

    # [CRIT-27] Copy de persistência compartilhada no Hub
    assert "salvo neste computador" not in hub_src
    assert "Layout padrão do painel (compartilhado)" in hub_src

    # [CRIT-24] Garantir que _render_comparativo no Forecast e os 11 gráficos continuam intactos
    assert "def _render_comparativo" in fc_src
    assert 'figs["fig11"]' in dash_src

    # [CRIT-25] Expander de premissas presente no Forecast
    assert 'st.expander("Simular cenários / Ajustar premissas", expanded=False)' in fc_src


# --- [CRIT-02] + [CRIT-26] 3 sub-abas FP&A + guarda Passos A-C zerados ---

def test_crit02_crit26_fpa_tres_subabas_e_passos_ac_guard():
    dash_src = (RAIZ / "dashboard.py").read_text(encoding="utf-8")
    assert '["Auditoria & Riscos", "Despesas Ax", "Conciliação Manual A–C"]' in dash_src
    # Título duplicado "Ax automático" removido
    assert 'tooltip_label(\n            "Ax automático"' not in dash_src

    row_zerada = pd.Series({
        "saldo_inicial_receber": 0.0,
        "valor_nf_mes": 0.0,
        "saldo_final_real": 0.0,
        "despesas_comerciais": -1599840.72,
    })
    row_ok = pd.Series({
        "saldo_inicial_receber": 10000.0,
        "valor_nf_mes": 50000.0,
        "saldo_final_real": 8000.0,
    })
    assert dashboard._passos_ac_preenchidos(row_zerada) is False
    assert dashboard._passos_ac_preenchidos(row_ok) is True


# --- [CRIT-16] Escape centralizado _esc_md + formatação monetária unificada ---

def test_crit16_esc_md_e_formatacao_monetaria_unificada():
    assert components.esc_md("R$ 100,00 vs -R$ 50,00") == r"R\$ 100,00 vs -R\$ 50,00"
    # Idempotente (não escapa duas vezes \$)
    assert components.esc_md(r"R\$ 2.000") == r"R\$ 2.000"
    assert components._esc_md is components.esc_md

    # Formatação unificada -R$ 1.234,00 (sem R$ -1.234,00 nem R$ (1.234,00))
    assert dashboard._fmt_moeda_ax_contabil(-1234.5) == "-R$ 1.234,50"
    assert dashboard._fmt_moeda_ax_contabil(1234.5) == "R$ 1.234,50"
    assert dashboard._fmt_moeda_ax_contabil(0.0) == "R$ 0,00"


# --- [CRIT-18] ESTORNOS sem ERRO permanente + DEVOLUCOES rotulada em Caixa ---

def test_crit18_estornos_info_vs_alerta_e_devolucoes_rotulada():
    df_peq = pd.DataFrame([{"codigo_conta": "41517", "valor": 1358.61}])
    aud_peq = _auditar_estornos(df_peq, "12/2026")
    assert aud_peq[0]["status"] == "INFO"

    df_zero = pd.DataFrame([{"codigo_conta": "41517", "valor": -50.0}, {"codigo_conta": "00023", "valor": 50.0}])
    assert _auditar_estornos(df_zero, "12/2026")[0]["status"] == "OK"

    df_grande = pd.DataFrame([{"codigo_conta": "41517", "valor": -6200.0}])
    assert _auditar_estornos(df_grande, "12/2026")[0]["status"] == "ALERTA"

    df_ent = pd.DataFrame([
        {"Macro_Categoria": "RECEITA_OPERACIONAL_BRUTA", "Valor (R$)": 1000000.0},
        {"Macro_Categoria": "DEVOLUCOES", "Valor (R$)": 1358.61},
    ])
    ag = caixa_page._agrupar_entradas(df_ent)
    dev_row = ag[ag["Valor (R$)"] == 1358.61].iloc[0]
    assert dev_row["Macro_Categoria"] == "DEVOLUCOES (Ajuste/Estorno líquido)"
    assert dev_row["Grupo"] == "Ajuste/Estorno"


# --- [CRIT-15] Botão SMTP restrito à Visão Operacional ---

def test_crit15_sidebar_oculta_botao_email_fora_do_operacional(monkeypatch: pytest.MonkeyPatch):
    botoes: list[str] = []
    captions: list[str] = []
    monkeypatch.setattr(filters_panel.st, "markdown", lambda *a, **k: None)
    monkeypatch.setattr(filters_panel.st, "caption", lambda m: captions.append(str(m)))
    monkeypatch.setattr(filters_panel.st, "button", lambda label, *a, **k: botoes.append(str(label)) or False)
    monkeypatch.setattr(filters_panel.st, "session_state", {})

    df_dummy = pd.DataFrame({
        "Nome da Loja": ["Brasil"],
        "Qtde Dias Uteis": [17.8],
        "Venda Total": [100.0],
        "CMV Requisicao Final": [20.0],
        "CMV Revenda": [5.0],
    })
    filtros = {
        "df_atual": df_dummy,
        "df_ant": df_dummy,
        "loja_selecionada": "Toda a Rede",
        "periodo_selecionado": "26/12/2026",
        "periodo_anterior": "26/11/2026",
        "df_historico": df_dummy,
    }
    filters_panel.render_sidebar_resumo(filtros, dashboard.fmt_br, lambda *a, **k: (True, ""), pagina_atual="caixa")
    assert botoes == []
    assert any("Visão Operacional" in c for c in captions)

    filters_panel.render_sidebar_resumo(filtros, dashboard.fmt_br, lambda *a, **k: (True, ""), pagina_atual="operacional")
    assert botoes == ["Enviar Report Operacional (E-mail)"]


# --- [CRIT-10] Report Executivo com bloco EBITDA Caixa + escopo explícito ---

def test_crit10_report_executivo_inclui_ebitda_caixa_alerta_e_escopo_explicito():
    df_at = pd.DataFrame([{
        "Data inicial": "01/12/2026",
        "Data Fim": "26/12/2026",
        "Qtde Dias Uteis": 17.8,
        "Filial de Origem": 2,
        "Nome da Loja": "Brasil",
        "Venda Total": 100000.0,
        "CMV Revenda": 5000.0,
        "CMV Requisição": 10000.0,
        "Deducao CMV ANA": 0.0,
        "CMV Requisicao Final": 10000.0,
        "Margem Bruta Total": 85000.0,
        "CHECK1": "OK",
        "CHECK2": "OK",
    }])
    df_caixa = pd.DataFrame([
        {"Mês/Ano": "12/2026", "Macro_Categoria": "RECEITA_OPERACIONAL_BRUTA", "Valor (R$)": 1081376.47},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "DESPESAS_PESSOAL", "Valor (R$)": -1261655.07},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "DESPESAS_FINANCEIRAS", "Valor (R$)": -8426.05},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "JUROS_ANTECIPACAO", "Valor (R$)": -9736.44},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "RECEITA_APLICACAO_FINANCEIRA", "Valor (R$)": -601.84},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "EMPRESTIMOS_FINANCIAMENTOS", "Valor (R$)": 305686.25},
    ])

    html_out = montar_corpo_email_executivo(
        df_at,
        None,
        "26/12/2026",
        "",
        "Toda a Rede",
        df_caixa=df_caixa,
    )
    assert "Toda a Rede &#8212; inclui unidades internas" in html_out
    assert "Resumo de Fluxo de Caixa" in html_out
    assert "12/2026" in html_out
    assert "EBITDA Caixa (Operacional)" in html_out
    assert "-R$ 180.278,60" in html_out
    assert "R$ 106.643,32" in html_out
    assert "EBITDA Caixa Negativo Mascarado" in html_out

    # Fallback gracioso quando mês não tem caixa consolidado
    html_sem_cx = montar_corpo_email_executivo(
        df_at,
        None,
        "26/12/2026",
        "",
        "Brasil",
        df_caixa=pd.DataFrame(columns=["Mês/Ano", "Macro_Categoria", "Valor (R$)"]),
    )
    assert "Resultados da Sele&#231;&#227;o (Brasil)" in html_sem_cx
    assert "Resumo de Fluxo de Caixa" not in html_sem_cx


def test_fig9_markup_total_tem_folga_lateral_e_superior_sem_colisao_eixo_y():
    df_at = pd.DataFrame([{
        "Data Fim": "26/12/2026",
        "Data Fim DT": pd.Timestamp("2026-12-26"),
        "Nome da Loja": "Brasil",
        "Qtde Dias Uteis": 17.8,
        "Venda Total": 8260.0,
        "Desconto Total": 200.0,
        "Margem Bruta Total": 7260.0,
        "CMV Total": 1000.0,
        "Markup Total": 8.26,
    }])
    df_ant = pd.DataFrame([{
        "Data Fim": "26/11/2026",
        "Data Fim DT": pd.Timestamp("2026-11-26"),
        "Nome da Loja": "Brasil",
        "Qtde Dias Uteis": 17.6,
        "Venda Total": 7530.0,
        "Desconto Total": 180.0,
        "Margem Bruta Total": 6530.0,
        "CMV Total": 1000.0,
        "Markup Total": 7.53,
    }])
    df_hist = pd.concat([df_ant, df_at], ignore_index=True)
    figs = dashboard.construir_graficos_tela(df_hist, df_at, df_ant, "26/12/2026", "26/11/2026", "Toda a Rede")
    fig9 = figs["fig9"]
    x_range = list(fig9.layout.xaxis.range)
    y_range = list(fig9.layout.yaxis.range)
    assert x_range[0] < 0.0 and x_range[1] > 1.0
    assert y_range[0] == 0.0 and y_range[1] > 8.26 * 1.15
