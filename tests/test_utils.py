"""Testes do módulo utils."""
from datetime import date

from src.utils import apurar_calendario_comercial, inferir_ano_periodo


def test_inferir_ano_periodo_explicito():
    assert inferir_ano_periodo(1, 15, ano_referencia=2025) == 2025


def test_inferir_ano_cross_year(monkeypatch):
    # Simula execução em janeiro (data 31/12 ainda não ocorreu → ano anterior; 10/01 já ocorreu → ano atual)
    class _FakeDate(date):
        @classmethod
        def today(cls):
            return cls(2027, 1, 15)

    monkeypatch.setattr("src.utils.date", _FakeDate)
    assert inferir_ano_periodo(12, 31, ano_referencia=None) == 2026
    assert inferir_ano_periodo(1, 16, ano_referencia=None) == 2026
    assert inferir_ano_periodo(1, 15, ano_referencia=None) == 2027
    assert inferir_ano_periodo(1, 10, ano_referencia=None) == 2027


def test_apurar_calendario_semana_util():
    # Seg a Sex de uma semana = 5 dias
    resultado = apurar_calendario_comercial(date(2026, 3, 2), date(2026, 3, 6))
    assert resultado == 5.0


def test_apurar_calendario_data_invalida():
    assert apurar_calendario_comercial(date(2026, 3, 10), date(2026, 3, 1)) == 0.0
