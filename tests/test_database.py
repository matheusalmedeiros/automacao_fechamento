"""Testes do módulo database."""
import sqlite3
import pandas as pd
import pytest

from src.database import salvar_no_banco_sql, salvar_caixa_conta_azul
from src.schema import garantir_schema, obter_caminho_db


@pytest.fixture
def db_temporario(tmp_path, monkeypatch):
    processed = tmp_path / "processed"
    processed.mkdir()
    monkeypatch.setitem(__import__("src.config", fromlist=["PATHS"]).PATHS, "PROCESSED", str(processed))
    caminho = obter_caminho_db(str(processed))
    garantir_schema(caminho)
    return caminho


def _df_fcerta_exemplo():
    return pd.DataFrame([{
        "Data inicial": "01/07/2026",
        "Data Fim": "04/07/2026",
        "Qtde Dias Uteis": 3.0,
        "Filial de Origem": 2,
        "Nome da Loja": "Brasil",
        "Venda Revenda": 1000.0,
        "Venda Requisição": 0.0,
        "DESC VER": 0.0,
        "DESC REQ": 0.0,
        "CMV Revenda": 400.0,
        "CMV Requisição": 0.0,
        "Deducao CMV ANA": 0.0,
        "CMV Requisicao Final": 0.0,
        "Venda Total": 1000.0,
        "Desconto Total": 0.0,
        "Venda/DU": 333.33,
        "% Desconto": 0.0,
        "Margem Bruta Total": 424.7,
        "Markup Total": 2.5,
        "CHECK1": "OK",
        "CHECK2": "OK",
        "Semana do ano": 27,
    }])


def test_salvar_lancamentos_com_descricao(db_temporario):
    from src.database import salvar_lancamentos_caixa

    df = pd.DataFrame([{
        "mes_ano": "07/2026",
        "data_pagamento": "2026-07-15",
        "codigo_conta": "41499",
        "conta_analitica": "41499 - Outras",
        "centro_custo": "Filial 2",
        "valor": -100.0,
        "origem": "CONTA_AZUL",
        "flags": None,
        "row_hash": "abc",
        "descricao": "Tangerino mensal",
    }])
    assert salvar_lancamentos_caixa(df) is True
    import sqlite3
    conn = sqlite3.connect(db_temporario)
    row = conn.execute("SELECT descricao FROM caixa_lancamentos").fetchone()
    conn.close()
    assert row[0] == "Tangerino mensal"


def test_salvar_fcerta_upsert(db_temporario):
    df = _df_fcerta_exemplo()
    assert salvar_no_banco_sql(df) is True
    assert salvar_no_banco_sql(df) is True

    conn = sqlite3.connect(db_temporario)
    count = pd.read_sql("SELECT COUNT(*) as n FROM resultados_consolidados WHERE \"Data Fim\" = '04/07/2026'", conn).iloc[0]["n"]
    conn.close()
    assert count == 1


def test_salvar_caixa_conta_azul(db_temporario):
    df = pd.DataFrame([
        {"Mês/Ano": "07/2026", "Macro_Categoria": "RECEITA_OPERACIONAL_BRUTA", "Valor (R$)": 50000.0},
        {"Mês/Ano": "07/2026", "Macro_Categoria": "CMV_MATERIAIS", "Valor (R$)": -20000.0},
    ])
    assert salvar_caixa_conta_azul(df) is True

    conn = sqlite3.connect(db_temporario)
    count = pd.read_sql("SELECT COUNT(*) as n FROM fluxo_caixa_consolidado WHERE \"Mês/Ano\" = '07/2026'", conn).iloc[0]["n"]
    conn.close()
    assert count == 2


def test_salvar_fcerta_vazio():
    assert salvar_no_banco_sql(pd.DataFrame()) is False
