"""Testes de classificação automática Ax Tech / Mkt / 3os."""
import pandas as pd

from src.analise_risco_caixa import segregar_lancamentos_ax
from src.plano_contas import classificar_grupo_ax


def test_classificar_tech():
    assert classificar_grupo_ax("Pagamento Tangerino mensal") == "AX_TECH"
    assert classificar_grupo_ax("Conta Azul assinatura") == "AX_TECH"
    assert classificar_grupo_ax("Microsoft Onedrive") == "AX_TECH"


def test_classificar_mkt():
    assert classificar_grupo_ax("Google Ads campanha") == "AX_MKT"
    assert classificar_grupo_ax("RD Station Marketing") == "AX_MKT"
    assert classificar_grupo_ax("PJ Savio Melo") == "AX_MKT"


def test_classificar_3os():
    assert classificar_grupo_ax("PJ Fabio Barcelos") == "AX_3OS"
    assert classificar_grupo_ax("Cloudflare CDN") == "AX_3OS"
    assert classificar_grupo_ax("Linx ERP") == "AX_3OS"


def test_prioridade_tech_sobre_3os():
    # Conta Azul aparece em listas longas do POP 3os, mas TECH tem prioridade
    assert classificar_grupo_ax("Conta Azul assinatura") == "AX_TECH"
    assert classificar_grupo_ax("Tangerino ponto eletrônico") == "AX_TECH"


def test_sem_match():
    assert classificar_grupo_ax("Fornecedor Aleatório XYZ") is None
    assert classificar_grupo_ax("") is None


def test_segregar_totais():
    df = pd.DataFrame([
        {"mes_ano": "07/2026", "descricao": "Tangerino", "valor": -100.0, "codigo_conta": "41044"},
        {"mes_ano": "07/2026", "descricao": "RD Station", "valor": -200.0, "codigo_conta": "41607"},
        {"mes_ano": "07/2026", "descricao": "PJ Fabio Barcelos", "valor": -300.0, "codigo_conta": "41234"},
        {"mes_ano": "07/2026", "descricao": "Outro fornecedor", "valor": -50.0, "codigo_conta": "41499"},
        {"mes_ano": "06/2026", "descricao": "Tangerino", "valor": -90.0, "codigo_conta": "41044"},
    ])
    grupos = segregar_lancamentos_ax(df, mes_ano="07/2026")
    assert len(grupos["AX_TECH"]) == 1
    assert len(grupos["AX_MKT"]) == 1
    assert len(grupos["AX_3OS"]) == 1
    assert grupos["totais"]["AX_TECH"] == -100.0
    assert grupos["totais"]["AX_MKT"] == -200.0
    assert grupos["totais"]["AX_3OS"] == -300.0
