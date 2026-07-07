"""
Módulo de Banco de Dados (Load).
Responsabilidade: Camada 'Load' do ETL. Persiste os DataFrames transformados 
no banco SQLite, garantindo integridade e prevenindo duplicação de períodos.
"""
import sqlite3
import pandas as pd
from pathlib import Path
from typing import Optional

from src.config import PATHS
from src.utils import configurar_logger

logger = configurar_logger("database")

def salvar_no_banco_sql(df: pd.DataFrame) -> bool:
    """
    Salva os dados processados de competência (FCERTA) na tabela 'resultados_consolidados'.
    Substitui registros do mesmo período para evitar duplicações.
    
    Args:
        df (pd.DataFrame): DataFrame com dados financeiros e KPIs do ERP.
        
    Returns:
        bool: True se a carga for bem-sucedida, False caso contrário.
    """
    if df is None or df.empty:
        logger.warning("DataFrame FCERTA vazio. Operação de carga abortada.")
        return False
        
    logger.info("Persistindo matriz FCERTA consolidada no banco de dados SQLite.")
    
    # Cast para Path garantindo compatibilidade com o config.py
    caminho_db = Path(PATHS["PROCESSED"]) / "base_fechamentos.db"
    caminho_db.parent.mkdir(parents=True, exist_ok=True)
    
    try:
        # Context manager 'with' cuida do fechamento automático da conexão
        with sqlite3.connect(caminho_db) as conn:
            cursor = conn.cursor()
            
            # Garante que a tabela existe criando um schema vazio caso seja a primeira vez
            df.head(0).to_sql('resultados_consolidados', conn, if_exists='append', index=False)
            
            # Governança: Remove dados antigos dos mesmos períodos antes de inserir
            periodos_atuais = df['Data Fim'].unique().tolist()
            for periodo in periodos_atuais:
                cursor.execute('DELETE FROM resultados_consolidados WHERE "Data Fim" = ?', (periodo,))
            
            # Insere a nova carga analítica
            df.to_sql('resultados_consolidados', conn, if_exists='append', index=False)
            
            logger.info(f"Carga FCERTA salva com sucesso. Histórico atualizado para: {periodos_atuais}")
        return True
        
    except Exception as e:
        logger.exception(f"Falha crítica de I/O no SQLite (FCERTA): {e}")
        return False


def salvar_caixa_conta_azul(df: pd.DataFrame) -> bool:
    """
    NOVA FUNÇÃO: Salva os dados consolidados do Conta Azul na tabela 'fluxo_caixa_consolidado'.
    Garante a substituição atômica por Mês/Ano.
    
    Args:
        df (pd.DataFrame): DataFrame agregado com os valores de caixa.
        
    Returns:
        bool: True se a carga for bem-sucedida, False caso contrário.
    """
    if df is None or df.empty:
        return False
        
    logger.info("Persistindo agregação do Conta Azul no banco de dados SQLite.")
    caminho_db = Path(PATHS["PROCESSED"]) / "base_fechamentos.db"
    
    try:
        with sqlite3.connect(caminho_db) as conn:
            cursor = conn.cursor()
            
            # Cria a tabela de caixa caso não exista
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS fluxo_caixa_consolidado (
                    "Mês/Ano" TEXT,
                    "Macro_Categoria" TEXT,
                    "Valor (R$)" REAL
                )
            ''')
            
            meses_atuais = df['Mês/Ano'].unique().tolist()
            
            # Governança: Limpa os meses que estão sendo importados para não haver duplicação
            for mes in meses_atuais:
                cursor.execute('DELETE FROM fluxo_caixa_consolidado WHERE "Mês/Ano" = ?', (mes,))
            
            df.to_sql('fluxo_caixa_consolidado', conn, if_exists='append', index=False)
            
            logger.info(f"Carga do Conta Azul salva com sucesso para os meses: {meses_atuais}")
        return True
        
    except Exception as e:
        logger.exception(f"Falha crítica de I/O no SQLite (Conta Azul): {e}")
        return False