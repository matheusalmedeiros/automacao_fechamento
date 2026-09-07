"""Testes do Bloco 4 — análise de risco e recorrências."""
import pandas as pd

from src.analise_risco_caixa import (
    construir_matriz_temporal,
    detectar_alto_risco,
    detectar_flutuacoes,
    detectar_omissoes_recorrentes,
    executar_analise_risco_caixa,
    normalizar_chave_fornecedor,
)
from src.plano_contas import LIMITE_ALTO_RISCO, limpar_datas_descricao, resolver_chave_fornecedor


def _row(descricao, valor, mes, codigo="41499"):
    return {
        "mes_ano": mes,
        "descricao": descricao,
        "valor": valor,
        "codigo_conta": codigo,
        "data_pagamento": f"2026-{mes[:2]}-15",
        "centro_custo": "Filial 2",
        "origem": "CONTA_AZUL",
        "conta_analitica": codigo,
    }


def test_normalizar_chave():
    assert normalizar_chave_fornecedor("  PJ  Savio   Melo ") == "pj savio melo"


def test_resolver_chave_consolida_google_com_data():
    variantes = [
        "Google referente janeiro/26",
        "Google referente jan/26",
        "Google referente fev/26",
        "Google",
    ]
    chaves = {resolver_chave_fornecedor(v)[0] for v in variantes}
    assert chaves == {"google"}
    rotulos = {resolver_chave_fornecedor(v)[1] for v in variantes}
    assert rotulos == {"Google"}


def test_limpar_datas_descricao():
    assert limpar_datas_descricao("Fornecedor XYZ referente janeiro/26").lower() == "fornecedor xyz"
    assert "fev" not in limpar_datas_descricao("Acme ref. fev/2026").lower()


def test_omissao_semente_ausente():
    df = pd.DataFrame([
        _row("Pagamento Tangerino mensal", -200, "04/2026"),
        _row("Pagamento Tangerino mensal", -200, "05/2026"),
        _row("Pagamento Tangerino mensal", -200, "06/2026"),
        _row("Outra despesa", -50, "07/2026"),
    ])
    om = detectar_omissoes_recorrentes(df, "07/2026")
    assert not om.empty
    assert om["fornecedor"].str.contains("Tangerino", case=False).any()


def test_omissao_dinamica_2_de_3():
    df = pd.DataFrame([
        _row("Fornecedor XYZ Unico", -300, "05/2026"),
        _row("Fornecedor XYZ Unico", -310, "06/2026"),
        _row("Outra coisa", -10, "07/2026"),
    ])
    om = detectar_omissoes_recorrentes(df, "07/2026")
    assert om["chave_fornecedor"].str.contains("fornecedor xyz unico").any()


def test_flutuacao_exige_and():
    # 50% de variação mas só R$ 500 de delta absoluto — NÃO alarma
    df = pd.DataFrame([
        _row("Servico Alpha", -1000, "06/2026"),
        _row("Servico Alpha", -1500, "07/2026"),
    ])
    flut = detectar_flutuacoes(df, "07/2026")
    assert flut.empty

    # 50% e delta R$ 3000 — alarma
    df2 = pd.DataFrame([
        _row("Servico Beta", -6000, "06/2026"),
        _row("Servico Beta", -9000, "07/2026"),
    ])
    flut2 = detectar_flutuacoes(df2, "07/2026")
    assert not flut2.empty
    assert flut2.iloc[0]["status"] == "ALERTA"


def test_alto_risco():
    df = pd.DataFrame([
        _row("Compra grande", -8000, "07/2026"),
        _row("Compra pequena", -100, "07/2026"),
    ])
    risco = detectar_alto_risco(df, "07/2026")
    assert len(risco) == 1
    assert abs(risco.iloc[0]["valor"]) >= LIMITE_ALTO_RISCO


def test_matriz_saldo_linha_coluna():
    df = pd.DataFrame([
        _row("AWS Cloud", -100, "06/2026"),
        _row("AWS Cloud", -200, "07/2026"),
        _row("Google Ads", -50, "07/2026"),
    ])
    matriz = construir_matriz_temporal(df, ordenar_por="impacto")
    assert "Saldo" in matriz.columns
    assert "Saldo" in matriz.index
    # Rodapé = soma das colunas (exceto a própria linha Saldo)
    corpo = matriz.drop(index="Saldo")
    assert abs(corpo["Saldo"].sum() - matriz.loc["Saldo", "Saldo"]) < 0.01


def test_consolida_fornecedor_com_data_na_descricao():
    """Caso real: variantes 'Google referente jan/fev' devem virar UMA linha."""
    df = pd.DataFrame([
        _row("Google referente janeiro/26", -81861.66, "03/2026", codigo="41607"),
        _row("Google referente fev/26", -58879.91, "03/2026", codigo="41607"),
        _row("Google", -2404.50, "03/2026", codigo="41607"),
        _row("Google", -2450.00, "04/2026", codigo="41607"),
    ])
    matriz = construir_matriz_temporal(df)
    linhas_google = [i for i in matriz.index if "google" in str(i).lower()]
    assert len(linhas_google) == 1
    # Total consolidado de março = soma das 3 variantes
    assert abs(float(matriz.loc[linhas_google[0], "03/2026"]) - (-143146.07)) < 0.02


def test_flutuacao_compara_totais_consolidados_google():
    """Sem fragmentação: flutuações usam total do fornecedor, não cada variante de texto."""
    df = pd.DataFrame([
        _row("Google referente janeiro/26", -50000.00, "03/2026", codigo="41607"),
        _row("Google referente fev/26", -30000.00, "03/2026", codigo="41607"),
        _row("Google", -20000.00, "03/2026", codigo="41607"),
        # Abril: mesmo fornecedor, total estável (~-100k) — NÃO deve alarmar
        _row("Google", -98000.00, "04/2026", codigo="41607"),
        _row("Google", -2000.00, "04/2026", codigo="41607"),
    ])
    flut = detectar_flutuacoes(df, "04/2026")
    google = flut[flut["chave_fornecedor"] == "google"] if not flut.empty else flut
    assert google.empty, "Total 03 vs 04 é estável (~100k); não deveria haver alerta de flutuação"

    # Agora com variação real consolidada (>30% e >R$2k)
    df2 = pd.DataFrame([
        _row("Google referente janeiro/26", -50000.00, "03/2026", codigo="41607"),
        _row("Google referente fev/26", -50000.00, "03/2026", codigo="41607"),
        _row("Google", -40000.00, "04/2026", codigo="41607"),
    ])
    flut2 = detectar_flutuacoes(df2, "04/2026")
    assert not flut2.empty
    row = flut2[flut2["chave_fornecedor"] == "google"].iloc[0]
    assert abs(row["valor_ant"] - (-100000.0)) < 0.01
    assert abs(row["valor_at"] - (-40000.0)) < 0.01


def test_executar_analise_completa():
    df = pd.DataFrame([
        _row("Conta Azul assinatura", -150, "05/2026"),
        _row("Conta Azul assinatura", -150, "06/2026"),
        _row("Compra grande", -9000, "07/2026"),
        _row("Servico Beta", -6000, "06/2026"),
        _row("Servico Beta", -9000, "07/2026"),
    ])
    r = executar_analise_risco_caixa(df, "07/2026")
    assert r.mes_ano == "07/2026"
    assert not r.omissoes.empty or not r.alto_risco.empty
    assert not r.matriz.empty
