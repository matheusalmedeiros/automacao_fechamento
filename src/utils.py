"""
Módulo de Utilidades (utils.py)
Responsabilidade: Fornecer ferramentas de apoio transversal para todo o sistema,
como a configuração padronizada de logs e o motor de cálculo do calendário comercial.
"""

import os
import logging
from logging.handlers import RotatingFileHandler
from datetime import date, timedelta
from typing import Optional, Set

import holidays

from src.config import PATHS


def configurar_logger(nome_modulo: str) -> logging.Logger:
    """
    Configura e retorna um logger padronizado para o módulo solicitante.
    Garante que os logs sejam salvos no console e fisicamente na pasta de logs.
    """
    logger = logging.getLogger(nome_modulo)

    if logger.hasHandlers():
        return logger

    logger.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    try:
        pasta_logs = PATHS.get("LOGS", "logs")
        os.makedirs(pasta_logs, exist_ok=True)
        arquivo_log = os.path.join(pasta_logs, "automacao.log")

        file_handler = RotatingFileHandler(
            arquivo_log,
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except Exception as e:
        logger.warning(f"Fallback de segurança. Não foi possível criar arquivo de log físico: {e}")

    return logger


def inferir_ano_periodo(mes: int, dia: int, ano_referencia: Optional[int] = None) -> int:
    """
    Infere o ano civil de um período FCERTA (DD.MM).

    Regras:
    - Se ano_referencia for informado (CLI ou .env), usa esse valor.
    - Se o mês/dia ainda não ocorreu no ano corrente, assume ano anterior (cross-year).
    """
    if ano_referencia is not None:
        return ano_referencia

    hoje = date.today()
    if mes > hoje.month or (mes == hoje.month and dia > hoje.day):
        return hoje.year - 1
    return hoje.year


def _data_pascoa(ano: int) -> date:
    """Calcula a data da Páscoa gregoriana (algoritmo de Meeus/Jones/Butcher)."""
    a = ano % 19
    b = ano // 100
    c = ano % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = ((h + l - 7 * m + 114) % 31) + 1
    return date(ano, mes, dia)


def feriados_comerciais(anos: list[int]) -> Set[date]:
    """
    Feriados comerciais de BH/MG (peso 0.0):
    - Nacionais e estaduais MG (via holidays, subdiv='MG')
    - Municipais BH: 15/08 (Assunção) e 08/12 (Imaculada Conceição)
    - Corpus Christi (Páscoa + 60 dias)
    Nota: Carnaval permanece dia útil comercial (peso 1.0) no calendário das lojas.
    """
    feriados_mg = holidays.Brazil(subdiv="MG", years=anos)
    out: Set[date] = set(feriados_mg)
    for ano in anos:
        out.add(date(ano, 8, 15))
        out.add(date(ano, 12, 8))
        out.add(_data_pascoa(ano) + timedelta(days=60))
    return out


def nome_feriado_comercial(d: date) -> Optional[str]:
    """
    Nome do feriado comercial (MG + municipais BH + Corpus Christi), ou None se útil.
    Municipais BH: 15/08 e 08/12. Carnaval permanece dia útil comercial (peso 1.0).
    """
    if (d.month, d.day) == (8, 15):
        return "Feriado municipal BH — Assunção de Nossa Senhora"
    if (d.month, d.day) == (12, 8):
        return "Feriado municipal BH — Imaculada Conceição"
    if d == _data_pascoa(d.year) + timedelta(days=60):
        return "Corpus Christi"

    feriados_mg = holidays.Brazil(subdiv="MG", years=[d.year])
    nome = feriados_mg.get(d)
    if nome:
        return str(nome)
    return None


def peso_comercial_dia(d: date, feriados: Optional[Set[date]] = None) -> float:
    """
    Peso de dia útil comercial para uma data.

    - Segunda a Sexta = 1.0
    - Sábado = 0.2
    - Domingos e Feriados (Nacionais, Estaduais MG e Municipais BH) = 0.0
    """
    if feriados is None:
        feriados = feriados_comerciais([d.year])
    if d in feriados:
        return 0.0
    dia_semana = d.weekday()
    if dia_semana < 5:
        return 1.0
    if dia_semana == 5:
        return 0.2
    return 0.0


def apurar_calendario_comercial(data_inicial: date, data_final: date) -> float:
    """
    Calcula a quantidade de dias úteis ponderados no período especificado.

    Regras de Negócio:
    - Segunda a Sexta = 1.0
    - Sábado = 0.2
    - Domingos e Feriados (Nacionais, Estaduais MG e Municipais BH) = 0.0
    """
    logger_local = logging.getLogger(__name__)
    try:
        if data_inicial > data_final:
            logger_local.error("Inconsistência de data: Data inicial maior que a data final.")
            return 0.0

        anos_envolvidos = list(range(data_inicial.year, data_final.year + 1))
        feriados = feriados_comerciais(anos_envolvidos)

        dias_uteis_ponderados = 0.0
        data_atual = data_inicial

        while data_atual <= data_final:
            dias_uteis_ponderados += peso_comercial_dia(data_atual, feriados)
            data_atual += timedelta(days=1)

        return round(dias_uteis_ponderados, 2)

    except Exception as e:
        logger_local.exception(f"Falha ao executar cálculo comercial de calendário: {e}")
        return 0.0
