"""Testes do plano de contas FP&A."""
from src.plano_contas import (
    PLANO_CONTAS_ANALITICO,
    CONTAS_RECEBIMENTO,
    CONTAS_ESTORNO,
    CONTA_BPV,
    extrair_codigo_conta,
    resolver_conta_analitica,
)


def test_dicionario_contem_contas_obrigatorias():
    obrigatorias = [
        "10901", "10601", "12901", "10401", "10404", "10405",
        "41497", "41517", "00023", "41607", "41608", "20001",
    ]
    for codigo in obrigatorias:
        assert codigo in PLANO_CONTAS_ANALITICO


def test_resolver_conta_analitica():
    assert "Materia prima" in resolver_conta_analitica("10901")
    assert "NAO_MAPEADO" in resolver_conta_analitica("99999")


def test_extrair_codigo_conta():
    assert extrair_codigo_conta("10601 - NF Estoque - Produtos revenda") == "10601"
    assert extrair_codigo_conta("Categoria 10404 Recebimento") == "10404"
    assert extrair_codigo_conta("") == ""


def test_grupos_regras():
    assert set(CONTAS_RECEBIMENTO) == {"10401", "10402", "10403", "10404", "10405"}
    assert "41517" in CONTAS_ESTORNO
    assert CONTA_BPV == "41497"
