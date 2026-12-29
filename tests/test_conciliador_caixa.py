"""Testes do motor de conciliação de caixa FP&A."""
import pandas as pd

from src.conciliador_caixa import executar_conciliacao_caixa, mes_anterior


def _lanc(codigo, valor, categoria="", origem="CONTA_AZUL", mes="07/2026", descricao=""):
    cat = categoria or f"{codigo} - teste"
    return {
        "data_pagamento": pd.Timestamp("2026-07-15"),
        "codigo_conta": codigo,
        "categoria_bruta": cat,
        "descricao": descricao or cat,
        "centro_custo": "Filial 2",
        "valor": valor,
        "origem": origem,
        "mes_ano": mes,
    }


def test_mes_anterior():
    assert mes_anterior("07/2026") == "06/2026"
    assert mes_anterior("01/2026") == "12/2025"


def test_transferencias_zeram():
    df = pd.DataFrame([
        _lanc("99999", 1000, "Transferência Interna Saída"),
        _lanc("99999", -1000, "Transferencia Interna Entrada"),
        _lanc("10601", -500),
    ])
    r = executar_conciliacao_caixa(df, {}, "07/2026", 0, 0, 0)
    row = r.auditorias[r.auditorias["regra"] == "TRANSFERENCIAS"].iloc[0]
    assert row["status"] == "OK"


def test_transferencias_nao_zeram():
    df = pd.DataFrame([
        _lanc("99999", 1000, "Transferência Interna"),
        _lanc("10601", -500),
    ])
    r = executar_conciliacao_caixa(df, {}, "07/2026", 0, 0, 0)
    row = r.auditorias[r.auditorias["regra"] == "TRANSFERENCIAS"].iloc[0]
    assert row["status"] == "ERRO"


def test_bpv_acima_limite():
    df = pd.DataFrame([_lanc("41497", -1500)])
    r = executar_conciliacao_caixa(df, {}, "07/2026", 0, 0, 0)
    bpv = r.auditorias[r.auditorias["regra"] == "BPV_41497"]
    assert (bpv["status"] == "ERRO").any()


def test_estorno_nao_zera():
    # Saldo pequeno (<= R$ 5.000): INFO (sem falso ERRO permanente em 12/12 meses)
    df = pd.DataFrame([
        _lanc("41517", -100),
        _lanc("00023", 50),
    ])
    r = executar_conciliacao_caixa(df, {}, "07/2026", 0, 0, 0)
    row = r.auditorias[r.auditorias["regra"] == "ESTORNOS"].iloc[0]
    assert row["status"] == "INFO"

    # Saldo acima do limiar relevante (> R$ 5.000): ALERTA
    df_alto = pd.DataFrame([
        _lanc("41517", -6500),
        _lanc("00023", 500),
    ])
    r_alto = executar_conciliacao_caixa(df_alto, {}, "07/2026", 0, 0, 0)
    row_alto = r_alto.auditorias[r_alto.auditorias["regra"] == "ESTORNOS"].iloc[0]
    assert row_alto["status"] == "ALERTA"


def test_variacao_acima_limiar_and():
    # Δ% alto e ΔR$ > 2000 → ALERTA
    atual = pd.DataFrame([_lanc("10601", -5000, mes="07/2026")])
    anterior = pd.DataFrame([_lanc("10601", -1000, mes="06/2026")])
    r = executar_conciliacao_caixa(atual, {}, "07/2026", 0, 0, 0, df_mes_anterior=anterior)
    var = r.auditorias[r.auditorias["regra"] == "VARIACAO"]
    assert (var["status"] == "ALERTA").any()

    # Só Δ% alto com delta baixo → OK (regra AND)
    atual2 = pd.DataFrame([_lanc("10601", -1500, mes="07/2026")])
    anterior2 = pd.DataFrame([_lanc("10601", -1000, mes="06/2026")])
    r2 = executar_conciliacao_caixa(atual2, {}, "07/2026", 0, 0, 0, df_mes_anterior=anterior2)
    var2 = r2.auditorias[r2.auditorias["regra"] == "VARIACAO"]
    assert (var2["status"] == "OK").any()


def test_formula_faturamento_vs_recebimento():
    # Saldo inicial 10000 + NF 5000 = 15000
    # Recebimentos 10404 = 8000 → teórico 7000
    # Saldo real 6500 → despesas comerciais = 500
    df = pd.DataFrame([
        _lanc("10404", 8000),
        _lanc("10601", -1000),
    ])
    r = executar_conciliacao_caixa(
        df, {}, "07/2026",
        saldo_inicial_receber=10000,
        valor_nf_mes=5000,
        saldo_final_real=6500,
    )
    conc = r.conciliacao.iloc[0]
    assert conc["valor_a_receber_total"] == 15000.0
    assert conc["recebimentos_104xx"] == 8000.0
    assert conc["saldo_final_teorico"] == 7000.0
    assert conc["despesas_comerciais"] == 500.0


def test_imobilizado_alerta():
    df = pd.DataFrame([_lanc("12901", -2500)])
    r = executar_conciliacao_caixa(df, {}, "07/2026", 0, 0, 0)
    imob = r.auditorias[r.auditorias["regra"] == "IMOBILIZADO"]
    assert (imob["status"] == "ALERTA").any()
