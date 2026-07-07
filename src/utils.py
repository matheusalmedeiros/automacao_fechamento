"""
Módulo de Utilidades (utils.py)
Responsabilidade: Fornecer ferramentas de apoio transversal para todo o sistema,
como a configuração padronizada de logs e o motor de cálculo do calendário comercial.
"""

import os
import logging
from datetime import date, timedelta
from typing import Set

import holidays

from src.config import PATHS

def configurar_logger(nome_modulo: str) -> logging.Logger:
    """
    Configura e retorna um logger padronizado para o módulo solicitante.
    Garante que os logs sejam salvos no console e fisicamente na pasta de logs.
    
    Args:
        nome_modulo (str): Nome do arquivo/módulo que está instanciando o log.
        
    Returns:
        logging.Logger: Instância configurada do logger.
    """
    logger = logging.getLogger(nome_modulo)
    
    # Previne a criação de múltiplos manipuladores (handlers) se chamado várias vezes
    if logger.hasHandlers():
        return logger
        
    logger.setLevel(logging.INFO)
    
    # Formatação corporativa do log
    formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    
    # Handler 1: Saída no terminal (Console)
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)
    
    # Handler 2: Salvamento físico em arquivo .log
    try:
        pasta_logs = PATHS.get("LOGS", "logs")
        os.makedirs(pasta_logs, exist_ok=True)
        arquivo_log = os.path.join(pasta_logs, "automacao.log")
        
        file_handler = logging.FileHandler(arquivo_log, encoding='utf-8')
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except Exception as e:
        logger.warning(f"Fallback de segurança. Não foi possível criar arquivo de log físico: {e}")
        
    return logger


def apurar_calendario_comercial(data_inicial: date, data_final: date) -> float:
    """
    Calcula a quantidade de dias úteis ponderados no período especificado.
    
    Regras de Negócio: 
    - Segunda a Sexta = 1.0
    - Sábado = 0.2
    - Domingos e Feriados (Nacionais, Estaduais MG e Municipais BH) = 0.0
    
    Args:
        data_inicial (date): Data de início da apuração.
        data_final (date): Data de fim da apuração.
        
    Returns:
        float: Soma ponderada dos dias úteis do período.
    """
    logger_local = logging.getLogger(__name__)
    try:
        if data_inicial > data_final:
            logger_local.error("Inconsistência de data: Data inicial maior que a data final.")
            return 0.0

        # Mapeia os anos envolvidos na requisição para instanciar os feriados corretamente
        anos_envolvidos = list(range(data_inicial.year, data_final.year + 1))
        
        # Instancia feriados Nacionais e Estaduais de Minas Gerais
        feriados_mg = holidays.Brazil(state='MG', years=anos_envolvidos)
        
        # Acopla os feriados municipais fixos de Belo Horizonte
        feriados_municipais: Set[date] = set()
        for ano in anos_envolvidos:
            feriados_municipais.add(date(ano, 8, 15))  # Assunção de Nossa Senhora
            feriados_municipais.add(date(ano, 12, 8))  # Imaculada Conceição
        
        dias_uteis_ponderados = 0.0
        data_atual = data_inicial
        
        while data_atual <= data_final:
            # Verifica se é feriado (seja na lista Nacional/MG ou na lista municipal BH)
            eh_feriado = (data_atual in feriados_mg) or (data_atual in feriados_municipais)
            
            if not eh_feriado:
                dia_semana = data_atual.weekday()
                if dia_semana < 5:  # Segunda a Sexta (índices 0 a 4)
                    dias_uteis_ponderados += 1.0
                elif dia_semana == 5:  # Sábado (índice 5)
                    dias_uteis_ponderados += 0.2
                # Domingo (índice 6) soma 0.0, então é ignorado implicitamente
                
            data_atual += timedelta(days=1)
            
        return round(dias_uteis_ponderados, 2)
        
    except Exception as e:
        logger_local.exception(f"Falha ao executar cálculo comercial de calendário: {e}")
        return 0.0