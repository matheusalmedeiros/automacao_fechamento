"""
Orquestrador Principal (main.py)
Responsabilidade: Camada central do ETL. Coordena a auditoria pré-voo, aciona 
a extração em lote (FCERTA e Conta Azul), comanda as transformações de negócio, 
ordena a persistência no banco de dados SQLite e inicializa o Dashboard.
"""
import os
import re
import subprocess
import sys
from pathlib import Path
from dotenv import load_dotenv

from src.utils import configurar_logger
from src.extrator import processar_extrato_erp, processar_lote_conta_azul
from src.processador import reconciliar_anomalias_custo, processar_fluxo_caixa_conta_azul
from src.database import salvar_no_banco_sql, salvar_caixa_conta_azul
from src.config import PATHS

# Carrega variáveis de ambiente (governança de senhas)
load_dotenv()

# Instancia o logger padronizado do projeto
logger = configurar_logger("main")

def auditar_arquivos_fcerta() -> bool:
    """
    Auditoria Pré-voo FCERTA: Verifica se existem trios completos 
    (Movimento, CMV, CMV ANA) para cada período na pasta raw.
    """
    logger.info("Executando auditoria pré-voo do FCERTA na pasta raw...")
    caminho_raw = Path(PATHS["RAW"])
    
    if not caminho_raw.exists():
        logger.error(f"O diretório {caminho_raw} não existe.")
        return False
        
    arquivos = [f for f in os.listdir(caminho_raw) if f.upper().endswith('.TXT')]
    
    if not arquivos:
        logger.warning("Nenhum arquivo .TXT encontrado para o FCERTA.")
        return False
        
    periodos = set()
    for f in arquivos:
        match = re.search(r'(\d{2}\.\d{2})', f)
        if match:
            periodos.add(match.group(1))
            
    arquivos_faltantes = []
    
    for p in periodos:
        tem_mov = any("MOVIMENTO" in f.upper() and p in f for f in arquivos)
        tem_cmv = any("CMV " in f.upper() and "ANA" not in f.upper() and p in f for f in arquivos)
        tem_ana = any("CMV ANA" in f.upper() and p in f for f in arquivos)
        
        if not tem_mov: arquivos_faltantes.append(f"Movimento {p}.TXT")
        if not tem_cmv: arquivos_faltantes.append(f"CMV {p}.TXT")
        if not tem_ana: arquivos_faltantes.append(f"CMV ANA {p}.TXT")
        
    if arquivos_faltantes:
        erro_msg = f"Auditoria FCERTA falhou! Faltam arquivos: {', '.join(arquivos_faltantes)}"
        logger.critical(erro_msg)
        raise ValueError(erro_msg)
        
    logger.info(f"Auditoria FCERTA concluída: Arquivos completos para {len(periodos)} períodos.")
    return True

def auditar_lote_conta_azul() -> bool:
    """
    Auditoria Pré-voo Conta Azul: Verifica se existem arquivos do Excel na pasta raw.
    """
    logger.info("Executando auditoria pré-voo de lote do Conta Azul...")
    caminho_raw = Path(PATHS["RAW"])
    
    if not caminho_raw.exists():
        return False
        
    arquivos_excel = list(caminho_raw.glob("*.xls")) + list(caminho_raw.glob("*.xlsx"))
    
    if not arquivos_excel:
        logger.warning("Nenhum arquivo do Conta Azul (.xls/.xlsx) encontrado na pasta raw.")
        return False
        
    logger.info(f"Auditoria Conta Azul concluída: {len(arquivos_excel)} arquivo(s) na fila de processamento.")
    return True

def executar_pipeline() -> None:
    """
    Função principal que orquestra as chamadas de ETL sequenciais 
    para Regime de Competência (FCERTA) e Regime de Caixa (Conta Azul).
    """
    try:
        # === 1. PIPELINE FCERTA (Regime de Competência) ===
        if auditar_arquivos_fcerta():
            logger.info("Iniciando Pipeline FCERTA...")
            # Extract
            dados_brutos_fcerta = processar_extrato_erp()
            # Transform
            df_consolidado_fcerta = reconciliar_anomalias_custo(dados_brutos_fcerta)
            # Load
            if not df_consolidado_fcerta.empty:
                salvar_no_banco_sql(df_consolidado_fcerta)
                logger.info("Dados do FCERTA salvos com sucesso no banco de dados.")
            else:
                logger.warning("Nenhum dado consolidado do FCERTA para salvar.")

        # === 2. PIPELINE CONTA AZUL (Regime de Caixa) ===
        if auditar_lote_conta_azul():
            logger.info("Iniciando Pipeline Conta Azul (Processamento em Lote)...")
            # Extract
            df_bruto_ca = processar_lote_conta_azul(PATHS["RAW"])
            # Transform
            df_consolidado_ca = processar_fluxo_caixa_conta_azul(df_bruto_ca)
            # Load
            if df_consolidado_ca is not None and not df_consolidado_ca.empty:
                salvar_caixa_conta_azul(df_consolidado_ca)
                logger.info("Dados de Caixa do Conta Azul salvos com sucesso no banco de dados.")
            else:
                logger.warning("Nenhum dado consolidado do Conta Azul para salvar.")

        # === 3. INTERFACE WEB ===
        logger.info("Iniciando Dashboard Executivo (Streamlit)...")
        subprocess.run([sys.executable, "-m", "streamlit", "run", "dashboard.py"])
        
    except Exception as e:
        logger.critical(f"Pipeline abortado devido a erro crítico: {e}")

if __name__ == "__main__":
    executar_pipeline()