import pandas as pd

from ui.pages.operacional import (
    _df_cmv_contabilidade,
    _nome_cmv_loja,
    _titulo_cmv_contabilidade,
)


def test_total_cmv_revenda_mais_manipulado_menos_ajuste():
    df = pd.DataFrame(
        {
            "Filial de Origem": [2, 11],
            "Nome da Loja": ["Brasil", "Tele Vendas"],
            "CMV Revenda": [100.0, 20.0],
            "CMV Requisição": [50.0, 10.0],
            "Deducao CMV ANA": [10.0, 0.0],
            "Data Fim DT": pd.to_datetime(["2026-09-07", "2026-09-07"]),
        }
    )
    out = _df_cmv_contabilidade(df)
    brasil = out[out["LOJA"] == "Brasil"].iloc[0]
    assert brasil["TOTAL CMV"] == 140.0
    total = out[out["LOJA"] == "TOTAL"].iloc[0]
    assert total["REVENDA"] == out.iloc[:-1]["REVENDA"].sum()
    assert total["TOTAL CMV"] == out.iloc[:-1]["TOTAL CMV"].sum()


def test_aliases_e_filiais_obrigatorias_na_rede():
    df = pd.DataFrame(
        {
            "Filial de Origem": [2, 38, 55],
            "Nome da Loja": ["Brasil", "Drogaria", "Contagem"],
            "CMV Revenda": [1.0, 2.0, 3.0],
            "CMV Requisição": [0.0, 0.0, 0.0],
            "Deducao CMV ANA": [0.0, 0.0, 0.0],
        }
    )
    out = _df_cmv_contabilidade(df)
    lojas = set(out["LOJA"])
    assert "Revenda" in lojas
    assert "Eldorado" in lojas
    assert "Entrega" in lojas
    assert "Amostras" in lojas
    assert "Drogaria" not in lojas
    assert list(out["LOJA"])[-1] == "TOTAL"


def test_ordenar_por_filial_e_zero_loja_unica_nao_expande():
    df = pd.DataFrame(
        {
            "Filial de Origem": [86],
            "Nome da Loja": ["Curitiba"],
            "CMV Revenda": [0.0],
            "CMV Requisição": [0.0],
            "Deducao CMV ANA": [0.0],
        }
    )
    out = _df_cmv_contabilidade(df)
    assert list(out["LOJA"]) == ["Curitiba", "TOTAL"]


def test_titulo_mes_ano_data_fim():
    df = pd.DataFrame({"Data Fim DT": pd.to_datetime(["2026-09-07", "2026-09-01"])})
    assert _titulo_cmv_contabilidade(df) == "Custo Mercadorias Vendidas - Setembro 2026"


def test_nome_alias():
    assert _nome_cmv_loja(4, "X") == "Entrega"
    assert _nome_cmv_loja(38, "Drogaria") == "Revenda"
    assert _nome_cmv_loja(2, "Brasil") == "Brasil"
