"""Trimestre só com meses encerrados no último dia do calendário."""
import pandas as pd

from src.forecast_baseline import (
    meses_fechados_fcerta,
    recebimento_manipulacao_revenda,
    totais_cmv_trimestre_fechado,
    trimestre_fechado,
)


def _linha(data_fim, loja, cmv_req, cmv_rev):
    return {
        "Data Fim": data_fim,
        "Data Fim DT": pd.to_datetime(data_fim, dayfirst=True),
        "Mês/Ano": pd.to_datetime(data_fim, dayfirst=True).strftime("%m/%Y"),
        "Nome da Loja": loja,
        "CMV Requisicao Final": cmv_req,
        "CMV Revenda": cmv_rev,
    }


def test_ignora_corte_parcial_e_fica_nos_tres_fechamentos():
    df = pd.DataFrame(
        [
            _linha("30/06/2026", "Brasil", 1, 10),
            _linha("31/07/2026", "Brasil", 2, 20),
            _linha("31/08/2026", "Brasil", 4, 40),
            _linha("30/09/2026", "Brasil", 8, 80),
            _linha("31/10/2026", "Brasil", 16, 160),
            _linha("30/11/2026", "Brasil", 32, 320),
            _linha("28/11/2026", "Brasil", 999, 999),
            _linha("05/12/2026", "Brasil", 1000, 1000),
        ]
    )
    assert meses_fechados_fcerta(df)[-3:] == ["09/2026", "10/2026", "11/2026"]
    totais = totais_cmv_trimestre_fechado(df)
    assert totais["meses"] == ["09/2026", "10/2026", "11/2026"]
    assert totais["cmv_manipulacao"] == 8 + 16 + 32
    assert totais["cmv_revenda"] == 80 + 160 + 320


def test_mes_sem_ultimo_dia_nao_entra():
    df = pd.DataFrame(
        [
            _linha("30/09/2026", "Site", 5, 50),
            _linha("21/10/2026", "Site", 9, 90),
            _linha("30/11/2026", "Site", 7, 70),
        ]
    )
    assert meses_fechados_fcerta(df) == ["09/2026", "11/2026"]


def test_recebimento_so_manipulacao_e_revenda_nos_meses_pedidos():
    lanc = pd.DataFrame(
        [
            {"mes_ano": "06/2026", "codigo_conta": "10401", "valor": 100},
            {"mes_ano": "07/2026", "codigo_conta": "10402", "valor": 200},
            {"mes_ano": "08/2026", "codigo_conta": "10404", "valor": 400},
            {"mes_ano": "08/2026", "codigo_conta": "10405", "valor": 999},
            {"mes_ano": "08/2026", "codigo_conta": "10403", "valor": 50},
            {"mes_ano": "09/2026", "codigo_conta": "10401", "valor": 1000},
        ]
    )
    meses = trimestre_fechado(["08/2026", "06/2026", "07/2026", "01/2026"])
    assert meses == ["06/2026", "07/2026", "08/2026"]
    assert recebimento_manipulacao_revenda(lanc, meses) == 700
