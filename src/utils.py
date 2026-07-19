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
        feriados_mg = holidays.Brazil(state="MG", years=anos_envolvidos)

        feriados_municipais: Set[date] = set()
        for ano in anos_envolvidos:
            feriados_municipais.add(date(ano, 8, 15))
            feriados_municipais.add(date(ano, 12, 8))

        dias_uteis_ponderados = 0.0
        data_atual = data_inicial

        while data_atual <= data_final:
            eh_feriado = (data_atual in feriados_mg) or (data_atual in feriados_municipais)

            if not eh_feriado:
                dia_semana = data_atual.weekday()
                if dia_semana < 5:
                    dias_uteis_ponderados += 1.0
                elif dia_semana == 5:
                    dias_uteis_ponderados += 0.2

            data_atual += timedelta(days=1)

        return round(dias_uteis_ponderados, 2)

    except Exception as e:
        logger_local.exception(f"Falha ao executar cálculo comercial de calendário: {e}")
        return 0.0
