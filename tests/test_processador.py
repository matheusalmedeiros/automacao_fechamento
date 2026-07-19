"""Testes do módulo processador."""
import pandas as pd

from src.processador import reconciliar_anomalias_custo


def test_deducao_cmv_ana():
    dados = {
        "movimento": pd.DataFrame([
            {"Periodo": "04.07", "Filial": 2, "Secao": "VAREJO", "Desconto": 0, "Receita": 1000},
            {"Periodo": "04.07", "Filial": 2, "Secao": "REQUISICAO", "Desconto": 0, "Receita": 500},
        ]),
        "cmv": pd.DataFrame([
            {"Periodo": "04.07", "Filial": 2, "Secao": "VAREJO", "Valor_Compra": 400},
            {"Periodo": "04.07", "Filial": 2, "Secao": "REQUISICAO", "Valor_Compra": 300},
        ]),
        "cmv_ana": pd.DataFrame([
            {"Periodo": "04.07", "Filial": 2, "Preco_Real": 10, "Preco_Compra": 50},
            {"Periodo": "04.07", "Filial": 2, "Preco_Real": 20, "Preco_Compra": 15},
        ]),
    }

    df = reconciliar_anomalias_custo(dados, ano_referencia=2026)
    filial_2 = df[df["Filial de Origem"] == 2].iloc[0]

    assert filial_2["Deducao CMV ANA"] == 50.0
    assert filial_2["CMV Requisicao Final"] == 250.0
    assert filial_2["CHECK1"] == "OK"


def test_check_erro_cmv_maior_que_venda():
    dados = {
        "movimento": pd.DataFrame([
            {"Periodo": "04.07", "Filial": 2, "Secao": "VAREJO", "Desconto": 0, "Receita": 100},
        ]),
        "cmv": pd.DataFrame([
            {"Periodo": "04.07", "Filial": 2, "Secao": "VAREJO", "Valor_Compra": 500},
        ]),
        "cmv_ana": pd.DataFrame(),
    }

    df = reconciliar_anomalias_custo(dados, ano_referencia=2026)
    filial_2 = df[df["Filial de Origem"] == 2].iloc[0]
    assert filial_2["CHECK1"] == "ERRO"
