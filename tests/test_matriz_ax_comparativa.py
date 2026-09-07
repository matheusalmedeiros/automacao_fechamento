"""Testes da matriz comparativa Ax Tech / Mkt / 3os."""
import pandas as pd

from src.analise_risco_caixa import construir_matrizes_ax_comparativas, _meses_continuos_ano
from src.plano_contas import rotulo_canonico_ax


def test_meses_continuos_ano():
    assert _meses_continuos_ano(2026, 6) == [
        "01/2026", "02/2026", "03/2026", "04/2026", "05/2026", "06/2026",
    ]


def test_matriz_ax_tech_mes_a_mes():
    df = pd.DataFrame([
        {"mes_ano": "03/2026", "descricao": "Tangerino mensal", "valor": -636.0, "codigo_conta": "41044"},
        {"mes_ano": "04/2026", "descricao": "Tangerino mensal", "valor": -891.0, "codigo_conta": "41044"},
        {"mes_ano": "03/2026", "descricao": "Conta Azul assinatura", "valor": -200.0, "codigo_conta": "41499"},
        {"mes_ano": "03/2026", "descricao": "RD Station Marketing", "valor": -500.0, "codigo_conta": "41607"},
        {"mes_ano": "04/2026", "descricao": "Google Ads", "valor": -300.0, "codigo_conta": "41607"},
        {"mes_ano": "03/2026", "descricao": "PJ Fabio Barcelos", "valor": -1000.0, "codigo_conta": "41234"},
    ])

    matrizes = construir_matrizes_ax_comparativas(df, ano_filtro=2026)
    tech = matrizes["AX_TECH"]
    mkt = matrizes["AX_MKT"]
    tres = matrizes["AX_3OS"]

    assert not tech.empty
    # Fila contínua 01..04 (último mês com dados = 04)
    for m in ("01/2026", "02/2026", "03/2026", "04/2026"):
        assert m in tech.columns
    assert "Saldo" in tech.columns
    assert "Saldo" in tech.index
    assert float(tech.loc["Saldo", "01/2026"]) == 0.0
    assert float(tech.loc["Saldo", "02/2026"]) == 0.0

    assert "Tangerino" in tech.index
    assert "RD Station" not in tech.index and "Google" not in tech.index
    assert not mkt.empty
    assert "RD Station" in mkt.index or "Google" in mkt.index
    assert not tres.empty
    assert "PJ Fabio Barcelos" in tres.index

    assert abs(float(tech.loc["Tangerino", "Saldo"]) - (-1527.0)) < 0.01


def test_matriz_ax_gaps_entre_meses():
    """Só 03 e 06 → colunas 01..06 com 04 e 05 zerados."""
    df = pd.DataFrame([
        {"mes_ano": "03/2026", "descricao": "Tangerino", "valor": -636.0},
        {"mes_ano": "06/2026", "descricao": "Tangerino", "valor": -891.0},
        {"mes_ano": "03/2026", "descricao": "Conta Azul 04 de 12", "valor": -720.0},
        {"mes_ano": "06/2026", "descricao": "Conta Azul 08 de 12", "valor": -720.0},
    ])
    tech = construir_matrizes_ax_comparativas(df, ano_filtro=2026)["AX_TECH"]
    for m in ("01/2026", "02/2026", "03/2026", "04/2026", "05/2026", "06/2026"):
        assert m in tech.columns
    assert float(tech.loc["Tangerino", "04/2026"]) == 0.0
    assert float(tech.loc["Tangerino", "05/2026"]) == 0.0
    # Conta Azul agregada numa linha só
    assert "Conta Azul" in tech.index
    assert abs(float(tech.loc["Conta Azul", "Saldo"]) - (-1440.0)) < 0.01
    assert abs(float(tech.loc["Conta Azul", "03/2026"]) - (-720.0)) < 0.01
    assert abs(float(tech.loc["Conta Azul", "06/2026"]) - (-720.0)) < 0.01


def test_rotulo_canonico_ax():
    assert rotulo_canonico_ax("Conta Azul 04 de 12") == "Conta Azul"
    assert rotulo_canonico_ax("Pagamento Tangerino") == "Tangerino"


def test_matriz_ax_qtd_lancamentos():
    """Vários lançamentos do mesmo item no mês → qtd > 1 (ex.: competências anteriores)."""
    df = pd.DataFrame([
        {"mes_ano": "03/2026", "descricao": "Google referente janeiro/26", "valor": -50000.0},
        {"mes_ano": "03/2026", "descricao": "Google referente fev/26", "valor": -30000.0},
        {"mes_ano": "03/2026", "descricao": "Google", "valor": -2000.0},
        {"mes_ano": "04/2026", "descricao": "Google", "valor": -60000.0},
        {"mes_ano": "03/2026", "descricao": "Tangerino mensal", "valor": -636.0},
        {"mes_ano": "04/2026", "descricao": "Tangerino mensal", "valor": -636.0},
    ])
    matrizes = construir_matrizes_ax_comparativas(df, ano_filtro=2026)
    qtd_mkt = matrizes["_qtd"]["AX_MKT"]
    qtd_tech = matrizes["_qtd"]["AX_TECH"]

    assert int(qtd_mkt.loc["Google", "03/2026"]) == 3
    assert int(qtd_mkt.loc["Google", "04/2026"]) == 1
    assert int(qtd_mkt.loc["Google", "Saldo"]) == 4
    assert int(qtd_tech.loc["Tangerino", "03/2026"]) == 1
    assert int(qtd_mkt.loc["Saldo", "03/2026"]) == 3


def test_matriz_ax_filtro_ano():
    df = pd.DataFrame([
        {"mes_ano": "12/2025", "descricao": "Tangerino", "valor": -100.0},
        {"mes_ano": "01/2026", "descricao": "Tangerino", "valor": -200.0},
    ])
    so_2026 = construir_matrizes_ax_comparativas(df, ano_filtro=2026)["AX_TECH"]
    assert "01/2026" in so_2026.columns
    assert "12/2025" not in so_2026.columns
