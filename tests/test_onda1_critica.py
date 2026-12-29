"""Testes unitários da Onda 1 da Análise Crítica (núcleo financeiro, proteção API e virada 2027)."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

import dashboard
from src.analise_risco_caixa import construir_matrizes_ax_comparativas
from src.conciliador_caixa import auditar_lancamentos_persistidos
from src.config import CODIGO_PARA_MACRO, MAPA_CONTA_AZUL, mapear_macro_por_categoria
from src.forecast_baseline import (
    CAT_DESP_FIN,
    CAT_REC_FIN,
    CAT_ROB,
    meses_caixa_trimestre_fechado,
    pct_sobre_rob,
)
from src.graficos_email import _formatar_labels_data_fim
from ui import filters_panel, hub_catalog, hub_prefs
from ui.caixa_metrics import totais_operacionais_mes
from ui.pages.forecast import (
    calcular_defaults_financeiros_baseline,
    simulador_dre_permitido,
    ultimo_mes_forecast_parcial,
)
from ui.pages.operacional import _matriz_comparativo_destaque


# --- [CRIT-07] Amortizações BDMG/BB em EMPRESTIMOS_FINANCIAMENTOS ---

def test_crit07_amortizacoes_bdmg_bb_em_emprestimos_nao_despesas_financeiras():
    for cod in ("21001", "21002", "21003", "21004", "21501"):
        assert CODIGO_PARA_MACRO[cod] == "EMPRESTIMOS_FINANCIAMENTOS"
        assert mapear_macro_por_categoria(f"{cod} - Amortizacao") == "EMPRESTIMOS_FINANCIAMENTOS"
        assert cod not in MAPA_CONTA_AZUL["DESPESAS_FINANCEIRAS"]

    for cod_juros in ("41701", "41702", "41703"):
        assert CODIGO_PARA_MACRO[cod_juros] == "DESPESAS_FINANCEIRAS"

    # Conservação de EBITDA e Saldo Líquido quando principal muda de DESPESAS_FINANCEIRAS -> EMPRESTIMOS
    df_antes = pd.DataFrame([
        {"Mês/Ano": "12/2026", "Macro_Categoria": "RECEITA_OPERACIONAL_BRUTA", "Valor (R$)": 1080017.86},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "DESPESAS_PESSOAL", "Valor (R$)": -1260296.46},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "DESPESAS_FINANCEIRAS", "Valor (R$)": -38071.64},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "EMPRESTIMOS_FINANCIAMENTOS", "Valor (R$)": 335331.84},
    ])
    df_depois = pd.DataFrame([
        {"Mês/Ano": "12/2026", "Macro_Categoria": "RECEITA_OPERACIONAL_BRUTA", "Valor (R$)": 1080017.86},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "DESPESAS_PESSOAL", "Valor (R$)": -1260296.46},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "DESPESAS_FINANCEIRAS", "Valor (R$)": -8426.05},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "EMPRESTIMOS_FINANCIAMENTOS", "Valor (R$)": 305686.25},
    ])
    b = totais_operacionais_mes(df_antes, "12/2026")
    a = totais_operacionais_mes(df_depois, "12/2026")
    assert b["ebitda_caixa"] == a["ebitda_caixa"] == -180278.60
    assert b["saldo_liquido"] == a["saldo_liquido"]


# --- [CRIT-06] + [CRIT-11] Hub alinhado a EBITDA Caixa + badge Rede ---

def test_crit06_hub_usa_totais_operacionais_e_ebitda_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    assert "ebitda_caixa" in hub_prefs.DEFAULT_KPIS
    assert "caixa_saldo" not in hub_prefs.DEFAULT_KPIS
    assert "ebitda_caixa" in hub_catalog.CATALOG_BY_ID
    assert "caixa_saldo" in hub_catalog.CATALOG_BY_ID

    # Auto-upgrade de hub_layout.json legado sem quebrar customizações
    layout_file = tmp_path / "hub_layout.json"
    monkeypatch.setattr(hub_prefs, "LAYOUT_PATH", layout_file)
    hub_prefs.save_layout(list(hub_prefs.LEGACY_DEFAULT_KPIS), list(hub_prefs.DEFAULT_WIDGETS))
    carregado = hub_prefs.load_layout()
    assert carregado["pinned_kpis"] == hub_prefs.DEFAULT_KPIS

    # Layout customizado do usuário é preservado intacto
    hub_prefs.save_layout(["venda_total", "caixa_saldo"], ["trend_venda"])
    assert hub_prefs.load_layout()["pinned_kpis"] == ["venda_total", "caixa_saldo"]

    # Cenário 12/2026: EBITDA -180k mascarado por empréstimo +335k
    df_atual = pd.DataFrame([{"Mês/Ano": "12/2026", "Venda Total": 100.0}])
    df_caixa = pd.DataFrame([
        {"Mês/Ano": "12/2026", "Macro_Categoria": "RECEITA_OPERACIONAL_BRUTA", "Valor (R$)": 1081376.47},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "DESPESAS_PESSOAL", "Valor (R$)": -1261655.07},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "DESPESAS_FINANCEIRAS", "Valor (R$)": -48409.92},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "EMPRESTIMOS_FINANCIAMENTOS", "Valor (R$)": 335331.84},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "_TOTAL_ENTRADAS", "Valor (R$)": 1416708.31},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "_TOTAL_SAIDAS", "Valor (R$)": -1310064.99},
    ])
    ctx = hub_catalog.HubCtx(
        df_atual=df_atual,
        df_ant=pd.DataFrame(),
        df_historico=df_atual,
        df_caixa=df_caixa,
        periodo_selecionado="26/12/2026",
        periodo_anterior="",
        loja_selecionada="Curitiba",
        fmt_br=dashboard.fmt_br,
        calcular_variacao=dashboard.calcular_variacao,
    )
    ebitda_val = hub_catalog.CATALOG_BY_ID["ebitda_caixa"].compute(ctx)
    rec_val = hub_catalog.CATALOG_BY_ID["caixa_receita"].compute(ctx)
    saldo_val = hub_catalog.CATALOG_BY_ID["caixa_saldo"].compute(ctx)
    assert ebitda_val["value"] == "-R$ 180.278,60"
    assert rec_val["value"] == "R$ 1.081.376,47"  # Não inclui empréstimo de 335k!
    assert saldo_val["value"] == "R$ 106.643,32"

    # [CRIT-11] Badge "Rede" nos cards de caixa quando loja != Toda a Rede
    capturados: list[dict] = []
    monkeypatch.setattr(
        hub_catalog,
        "kpi_card",
        lambda label, value, delta=None, tip="", delta_dir="flat": capturados.append(
            {"label": label, "value": value, "delta": delta}
        ),
    )
    hub_catalog.render_kpi_card(hub_catalog.CATALOG_BY_ID["ebitda_caixa"], ctx)
    assert "Rede" in capturados[0]["label"]
    assert capturados[0]["delta"] == "Escopo: Rede"


# --- [CRIT-01] Proteção API na aba FP&A ---

def test_crit01_protecao_sobrescrita_api_e_auditoria_em_memoria():
    assert "12 meses" in dashboard.resumo_cobertura_sqlite_caixa([f"{m:02d}/2026" for m in range(1, 13)])
    assert "01/2026 a 12/2026" in dashboard.resumo_cobertura_sqlite_caixa(["12/2026", "01/2026", "06/2026"])

    df_db = pd.DataFrame([
        {"mes_ano": "07/2026", "origem": "CONTA_AZUL", "codigo_conta": "10401", "valor": 1000.0},
        {"mes_ano": "08/2026", "origem": "CONTA_AZUL_API", "codigo_conta": "10401", "valor": 2000.0},
        {"mes_ano": "12/2026", "origem": "CONTA_AZUL_API", "codigo_conta": "41497", "valor": -1500.0},
    ])
    prot = dashboard.meses_protegidos_api(df_db, ["07/2026", "08/2026", "09/2026"])
    assert prot == ["08/2026"]

    perm, bloq = dashboard.filtrar_meses_legado_permitidos(["07/2026", "08/2026"], prot, permitir_sobrescrever_api=False)
    assert perm == ["07/2026"]
    assert bloq == ["08/2026"]

    perm_conf, bloq_conf = dashboard.filtrar_meses_legado_permitidos(["07/2026", "08/2026"], prot, permitir_sobrescrever_api=True)
    assert perm_conf == ["07/2026", "08/2026"]
    assert bloq_conf == []

    # Auditoria direta sobre lançamentos persistidos (sem .xls e sem escrita em caixa_lancamentos)
    aud = auditar_lancamentos_persistidos(df_db, "12/2026")
    assert set(aud["regra"]) >= {"TRANSFERENCIAS", "IMOBILIZADO", "BPV_41497", "ESTORNOS", "VARIACAO"}
    bpv_status = aud.loc[aud["regra"] == "BPV_41497", "status"].iloc[0]
    assert bpv_status == "ERRO"  # 41497 com 1500 > 1200


# --- [CRIT-08] Markup Total e Venda/DU ponderados na Matriz Consolidada ---

def test_crit08_matriz_comparativo_pondera_markup_e_venda_du():
    df_at = pd.DataFrame([
        {"Nome da Loja": "Brasil", "Venda Total": 1000.0, "Margem Bruta Total": 800.0, "CMV Total": 200.0, "Desconto Total": 50.0, "Markup Total": 5.0, "Venda/DU": 100.0, "Qtde Dias Uteis": 10.0},
        {"Nome da Loja": "Site", "Venda Total": 3000.0, "Margem Bruta Total": 2700.0, "CMV Total": 300.0, "Desconto Total": 100.0, "Markup Total": 10.0, "Venda/DU": 300.0, "Qtde Dias Uteis": 10.0},
    ])
    df_ant = pd.DataFrame([
        {"Nome da Loja": "Brasil", "Venda Total": 800.0, "Margem Bruta Total": 600.0, "CMV Total": 200.0, "Desconto Total": 40.0, "Markup Total": 4.0, "Venda/DU": 80.0, "Qtde Dias Uteis": 10.0},
        {"Nome da Loja": "Site", "Venda Total": 2200.0, "Margem Bruta Total": 1900.0, "CMV Total": 300.0, "Desconto Total": 60.0, "Markup Total": 7.33, "Venda/DU": 220.0, "Qtde Dias Uteis": 10.0},
    ])
    cmp_df = _matriz_comparativo_destaque(df_at, df_ant, dashboard.fmt_br, dashboard.calcular_variacao)
    mk_row = cmp_df[cmp_df["Métrica"] == "Markup Total"].iloc[0]
    vdu_row = cmp_df[cmp_df["Métrica"] == "Venda/DU"].iloc[0]
    # Ponderado = 4000 / 500 = 8,00 (e NÃO 5 + 10 = 15,00!)
    assert mk_row["Atual"] == "8,00"
    assert mk_row["Anterior"] == "6,00"
    # Venda/DU = 4000 / 10 = 400,00
    assert vdu_row["Atual"] == "R$ 400,00"


# --- [CRIT-09] Trimestre fechado alinhado entre CMV e Caixa ---

def test_crit09_meses_caixa_alinhados_ao_trimestre_fechado_cmv():
    meses_cmv = ["09/2026", "10/2026", "11/2026"]
    meses_caixa_db = ["12/2026", "11/2026", "10/2026", "09/2026", "08/2026"]
    assert meses_caixa_trimestre_fechado(meses_cmv, meses_caixa_db) == ["09/2026", "10/2026", "11/2026"]

    # Fallback sem meses_cmv: exclui o mês corrente (12/2026 em 29/12/2026)
    assert meses_caixa_trimestre_fechado([], meses_caixa_db, data_referencia=date(2026, 12, 29)) == [
        "09/2026", "10/2026", "11/2026"
    ]


# --- [CRIT-11] Bloqueio do Simulador DRE por filial + topbar oculta em Caixa/FP&A ---

def test_crit11_simulador_dre_bloqueia_filial_e_oculta_topbar(monkeypatch: pytest.MonkeyPatch):
    assert simulador_dre_permitido("Toda a Rede") is True
    assert simulador_dre_permitido("") is True
    assert simulador_dre_permitido("Curitiba") is False

    fake_state = {
        filters_panel.PERSIST_LOJA: "Curitiba",
        filters_panel.PERSIST_PER: "26/12/2026",
        filters_panel.PERSIST_ANT: "26/11/2026",
    }
    context_calls: list[tuple] = []
    selectbox_calls: list[str] = []
    monkeypatch.setattr(filters_panel.st, "session_state", fake_state)
    monkeypatch.setattr(filters_panel, "render_context_bar", lambda *a, **k: context_calls.append(a))
    monkeypatch.setattr(filters_panel.st, "selectbox", lambda label, *a, **k: selectbox_calls.append(label))

    df_g = pd.DataFrame([
        {"Nome da Loja": "Curitiba", "Data Fim": "26/11/2026", "Qtde Dias Uteis": 17.6},
        {"Nome da Loja": "Curitiba", "Data Fim": "26/12/2026", "Qtde Dias Uteis": 17.8},
    ])
    res = filters_panel.render_topbar_filters(df_g, pagina_label="Fluxo de Caixa", exibir_topbar=False)
    assert selectbox_calls == []  # Topbar FCERTA não renderizada!
    assert len(context_calls) == 1
    assert "Rede Consolidada" in context_calls[0][1]
    # Espelhos preservados para retorno ao Hub/Operacional
    assert res["loja_selecionada"] == "Curitiba"
    assert fake_state[filters_panel.PERSIST_LOJA] == "Curitiba"


# --- [CRIT-12] Preservação de sinal no Forecast ---

def test_crit12_forecast_preserva_sinal_rec_fin_e_devolucoes_positiva():
    baseline = {
        CAT_ROB: 3_000_000.0,
        CAT_REC_FIN: -601.84,  # IRRF > rendimento
        CAT_DESP_FIN: -30_000.0,
        "DEVOLUCOES": 1358.61,  # Líquido positivo
        "MARKETING_DIGITAL": -150_000.0,
    }
    defs = calcular_defaults_financeiros_baseline(baseline)
    assert defs["rec_fin"] < 0  # Não foi invertido para positivo por abs()!
    assert abs(defs["rec_fin"] - (-601.84 / 3.0)) < 1e-6
    assert abs(defs["desp_fin"] - 10_000.0) < 1e-6

    assert pct_sobre_rob(baseline, "DEVOLUCOES", 0.5, somente_despesa=True) == 0.0
    assert pct_sobre_rob(baseline, "MARKETING_DIGITAL", 2.0, somente_despesa=True) == pytest.approx(5.0)


# --- [CRIT-20] Sugestão de período anterior na virada 2026 -> 2027 ---

def test_crit20_sugerir_periodo_ant_nunca_cai_no_mesmo_mes_em_2027():
    opcoes = [
        "09/01/2027",
        "02/01/2027",
        "26/12/2026",
        "19/12/2026",
        "12/12/2026",
        "05/12/2026",
        "30/11/2026",
    ]
    du_map = {
        "09/01/2027": 5.2,
        "02/01/2027": 1.0,
        "26/12/2026": 17.8,
        "19/12/2026": 13.6,
        "12/12/2026": 8.4,
        "05/12/2026": 4.2,
        "30/11/2026": 19.8,
    }
    # 09/01/2027 não tem 09/12/2026 exato -> deve escolher 05/12/2026 (DU 4.2 mais próximo de 5.2), NUNCA 02/01/2027!
    assert filters_panel._sugerir_periodo_ant(opcoes, "09/01/2027", du_map) == "05/12/2026"
    # 02/01/2027 -> deve escolher 05/12/2026 (em 12/2026), não 26/12/2026
    assert filters_panel._sugerir_periodo_ant(opcoes, "02/01/2027", du_map) == "05/12/2026"
    # 31/01/2027 com 12/2026 terminando em 26/12/2026 -> escolhe 26/12/2026 (nunca 09/01/2027)
    opcoes_fim_jan = ["31/01/2027"] + opcoes
    du_map_fim = {**du_map, "31/01/2027": 20.4}
    assert filters_panel._sugerir_periodo_ant(opcoes_fim_jan, "31/01/2027", du_map_fim) == "26/12/2026"


# --- [CRIT-21] Comparativo Ax cross-year + eixo X do e-mail ---

def test_crit21_comparativo_ax_cross_year_e_labels_email(monkeypatch: pytest.MonkeyPatch):
    # Simula 12/2026 e 01/2027 com item Ax Tech ("Conta Azul")
    monkeypatch.setattr("src.plano_contas.CHAVES_AX_TECH", ["Conta Azul"])
    monkeypatch.setattr(
        "src.analise_risco_caixa.classificar_grupo_ax",
        lambda r: "AX_TECH" if "conta azul" in str(r).lower() else None,
    )
    monkeypatch.setattr(
        "src.analise_risco_caixa.rotulo_canonico_ax",
        lambda d: "Conta Azul" if "conta azul" in str(d).lower() else None,
    )

    base = pd.DataFrame([
        {"mes_ano": "12/2026", "descricao": "Conta Azul mensalidade", "valor": -500.0},
        {"mes_ano": "12/2026", "descricao": "Conta Azul extra", "valor": -100.0},
        {"mes_ano": "01/2027", "descricao": "Conta Azul mensalidade", "valor": -550.0},
    ])
    matrizes_2027 = construir_matrizes_ax_comparativas(base, ano_filtro=2027)
    tot_at, tot_ant, qtd_at, qtd_ant = dashboard._resumo_ax_mes_comparativo(
        base,
        matrizes_2027["AX_TECH"],
        matrizes_2027["_qtd"]["AX_TECH"],
        "AX_TECH",
        "01/2027",
        "12/2026",
    )
    assert tot_at == -550.0
    assert qtd_at == 1
    assert tot_ant == -600.0  # NÃO zerou 12/2026!
    assert qtd_ant == 2

    # Labels do Gráfico 1 do e-mail
    df_mesmo_ano = pd.DataFrame({
        "Data Fim": ["19/12/2026", "26/12/2026"],
        "Data Fim DT": pd.to_datetime(["2026-12-19", "2026-12-26"]),
    })
    assert _formatar_labels_data_fim(df_mesmo_ano) == ["19/12", "26/12"]

    df_virada = pd.DataFrame({
        "Data Fim": ["26/12/2026", "09/01/2027"],
        "Data Fim DT": pd.to_datetime(["2026-12-26", "2027-01-09"]),
    })
    assert _formatar_labels_data_fim(df_virada) == ["26/12/26", "09/01/27"]


# --- [CRIT-23] Auto-omissão de mês parcial no Hub e no Forecast ---

def test_crit23_deteccao_automatica_mes_parcial():
    df_parcial = pd.DataFrame({
        "Mês/Ano": ["11/2026", "12/2026"],
        "Data Fim DT": pd.to_datetime(["2026-11-30", "2026-12-26"]),
    })
    df_fechado = pd.DataFrame({
        "Mês/Ano": ["11/2026", "12/2026"],
        "Data Fim DT": pd.to_datetime(["2026-11-30", "2026-12-31"]),
    })
    assert hub_catalog.ultimo_mes_eh_parcial(df_parcial) is True
    assert hub_catalog.ultimo_mes_eh_parcial(df_fechado) is False
    assert ultimo_mes_forecast_parcial(df_parcial) is True
    assert ultimo_mes_forecast_parcial(df_fechado) is False
