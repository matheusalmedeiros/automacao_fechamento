"""Testes do módulo extrator."""
import pandas as pd

from src.extrator import limpar_valor_numerico, _parse_data_br, _eh_transferencia, validar_arquivo_cmv_ana, contar_linhas_analiticas_cmv_ana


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


def test_validar_cmv_ana_rejeita_sintetico(tmp_path):
    """Arquivo no layout CMV sintético (sem linhas DD/MM/YY) deve falhar."""
    path = tmp_path / "CMV ANA 15.08.TXT"
    path.write_text(
        "Analitico - Geral(C)-(COMPRA)- 01/08/2026 a 15/08/2026\n"
        "Filial de Origem 0002-BRASIL\n"
        "V A R E J O\n"
        "      T O T A I S ---->>                 46  13,11               533,32    11,39\n",
        encoding="latin-1",
    )
    r = validar_arquivo_cmv_ana(path)
    assert r["ok"] is False
    assert r["linhas"] == 0
    assert contar_linhas_analiticas_cmv_ana(path) == 0


def test_validar_cmv_ana_aceita_analitico(tmp_path):
    path = tmp_path / "CMV ANA 08.08.TXT"
    linhas = [
        "Filial de Origem 0002-BRASIL\n",
        *[
            f"0{i%9+1}/08/26 87042{i}-0   5          76,50         76,00          0,00            4,86    15,64\n"
            for i in range(60)
        ],
    ]
    path.write_text("".join(linhas), encoding="latin-1")
    r = validar_arquivo_cmv_ana(path)
    assert r["ok"] is True
    assert r["linhas"] >= 50
