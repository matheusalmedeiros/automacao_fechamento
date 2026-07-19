"""Testes do módulo extrator."""
import pandas as pd

from src.extrator import limpar_valor_numerico, _parse_data_br, _eh_transferencia


def test_limpar_valor_numerico_formato_brasileiro():
    assert limpar_valor_numerico("1.029.490,41") == 1029490.41


def test_limpar_valor_numerico_vazio():
    assert limpar_valor_numerico("") == 0.0


def test_limpar_valor_numerico_invalido():
    assert limpar_valor_numerico("abc") == 0.0


def test_limpar_valor_numerico_float_direto():
    assert limpar_valor_numerico(123.45) == 123.45


def test_parse_data_br_dia_primeiro():
    """01/06/2026 deve ser 1 de junho, não 6 de janeiro."""
    serie = _parse_data_br(pd.Series(["01/06/2026", "15/06/2026"]))
    assert serie.iloc[0].month == 6
    assert serie.iloc[0].day == 1
    assert serie.dt.strftime("%m/%Y").iloc[0] == "06/2026"
    assert serie.dt.strftime("%m/%Y").iloc[1] == "06/2026"


def test_eh_transferencia():
    assert _eh_transferencia("Transferência de Entrada") is True
    assert _eh_transferencia("Transferencia de Saida - Banco") is True
    assert _eh_transferencia("10404 - Recebimento cartão") is False
