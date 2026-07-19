"""Testes de consolidação multi-mês do lote FP&A."""
import pandas as pd

from src.extrator import consolidar_lote_extratos_fpna, filtrar_lote_por_mes


def test_consolidar_lote_contem_dois_meses():
    df_mar = pd.DataFrame([
        {"mes_ano": "03/2026", "valor": 100.0, "codigo_conta": "10404", "descricao": "A"},
        {"mes_ano": "03/2026", "valor": -50.0, "codigo_conta": "41607", "descricao": "B"},
    ])
    df_abr = pd.DataFrame([
        {"mes_ano": "04/2026", "valor": 200.0, "codigo_conta": "10404", "descricao": "C"},
    ])
    lote = consolidar_lote_extratos_fpna([df_mar, df_abr])
    assert len(lote) == 3
    assert set(lote["mes_ano"]) == {"03/2026", "04/2026"}


def test_filtrar_lote_por_mes_isola_mes():
    lote = consolidar_lote_extratos_fpna([
        pd.DataFrame([
            {"mes_ano": "03/2026", "valor": 10.0},
            {"mes_ano": "04/2026", "valor": 20.0},
            {"mes_ano": "05/2026", "valor": 30.0},
            {"mes_ano": "03/2026", "valor": 5.0},
        ]),
    ])
    mar = filtrar_lote_por_mes(lote, "03/2026")
    assert len(mar) == 2
    assert (mar["mes_ano"] == "03/2026").all()
    assert mar["valor"].sum() == 15.0

    mai = filtrar_lote_por_mes(lote, "05/2026")
    assert len(mai) == 1
    assert float(mai["valor"].iloc[0]) == 30.0


def test_filtrar_lote_vazio():
    assert filtrar_lote_por_mes(pd.DataFrame(), "03/2026").empty
    assert consolidar_lote_extratos_fpna([]).empty
    assert consolidar_lote_extratos_fpna([pd.DataFrame(), None]).empty
