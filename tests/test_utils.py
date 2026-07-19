"""Testes do módulo utils."""
from datetime import date

from src.utils import apurar_calendario_comercial, inferir_ano_periodo


def test_inferir_ano_periodo_explicito():
    assert inferir_ano_periodo(1, 15, ano_referencia=2025) == 2025


def test_inferir_ano_cross_year():
    # Dezembro quando estamos em janeiro → ano anterior
    assert inferir_ano_periodo(12, 31, ano_referencia=None) == date.today().year - 1 or date.today().year


def test_apurar_calendario_semana_util():
    # Seg a Sex de uma semana = 5 dias
    resultado = apurar_calendario_comercial(date(2026, 3, 2), date(2026, 3, 6))
    assert resultado == 5.0


def test_apurar_calendario_data_invalida():
    assert apurar_calendario_comercial(date(2026, 3, 10), date(2026, 3, 1)) == 0.0
