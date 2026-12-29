"""Testes de consolidação multi-mês do lote FP&A."""
import pandas as pd

from src.extrator import (
    consolidar_lote_extratos_fpna,
    filtrar_lote_por_mes,
    localizar_extratos_conta_azul,
    meses_apuracao_extratos,
)


def test_localizar_extratos_ordem_cronologica_e_virada_ano(tmp_path):
    nomes = [
        "extrato_financeiro 08-26.xls",
        "extrato_financeiro 01-27.xls",
        "extrato_financeiro 02-26.xls",
        "extrato_financeiro 12-26.xls",
        "extrato_financeiro 01-26.xls",
        "extrato_avulso_z.xlsx",
        "extrato_avulso_a.xls",
        "AX_salarios 08-26.xls",
    ]
    for nome in nomes:
        (tmp_path / nome).write_bytes(b"x")

    ordenados = [p.name for p in localizar_extratos_conta_azul(str(tmp_path))]
    assert ordenados == [
        "extrato_financeiro 01-26.xls",
        "extrato_financeiro 02-26.xls",
        "extrato_financeiro 08-26.xls",
        "extrato_financeiro 12-26.xls",
        "extrato_financeiro 01-27.xls",
        "extrato_avulso_a.xls",
        "extrato_avulso_z.xlsx",
    ]


def test_meses_apuracao_pelo_nome_do_arquivo(tmp_path, monkeypatch):
    (tmp_path / "extrato_financeiro 08-26.xls").write_bytes(b"x")
    (tmp_path / "extrato_financeiro 07-26.xlsx").write_bytes(b"x")
    (tmp_path / "AX_salarios 08-26.xls").write_bytes(b"x")
    (tmp_path / "notas.txt").write_text("nope")
    monkeypatch.setitem(__import__("src.config", fromlist=["PATHS"]).PATHS, "RAW", str(tmp_path))
    assert meses_apuracao_extratos(str(tmp_path)) == ["08/2026", "07/2026"]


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
