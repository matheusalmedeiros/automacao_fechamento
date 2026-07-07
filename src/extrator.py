"""
Módulo Extrator (extrator.py)
Responsabilidade: Camada 'Extract' do ETL. Lê arquivos brutos em lote (TXT do FCERTA e XLS do Conta Azul),
trata os tipos de dados, executa Expressões Regulares e entrega DataFrames padronizados.
"""

import os
import re
import logging
import pandas as pd
from pathlib import Path
from typing import Dict, Optional, List

from src.config import PATHS, MAPA_CONTA_AZUL

logger = logging.getLogger(__name__)

def limpar_valor_numerico(valor_str: str) -> float:
    """
    Converte o padrão numérico brasileiro (ex: 1.029.490,41) para float limpo.
    """
    if not isinstance(valor_str, str):
        return float(valor_str) if pd.notnull(valor_str) else 0.0
        
    try:
        valor_limpo = valor_str.strip().replace('.', '').replace(',', '.')
        return float(valor_limpo) if valor_limpo else 0.0
    except ValueError:
        logger.warning(f"Falha ao converter valor numérico: '{valor_str}'. Retornando 0.0")
        return 0.0

def processar_lote_conta_azul(diretorio_raw: str) -> Optional[pd.DataFrame]:
    """
    Lê a pasta RAW, encontra TODOS os extratos financeiros (.xls/.xlsx) do Conta Azul,
    categoriza as movimentações e consolida em um único DataFrame.
    
    Args:
        diretorio_raw (str): Caminho para a pasta contendo os arquivos brutos.
        
    Returns:
        Optional[pd.DataFrame]: DataFrame consolidado com o lote de arquivos, ou None.
    """
    try:
        caminho_raw = Path(diretorio_raw)
        if not caminho_raw.exists():
            logger.error(f"Diretório RAW não encontrado: {caminho_raw}")
            return None

        # Busca todos os arquivos de planilhas na pasta
        arquivos_excel = list(caminho_raw.glob("*.xls")) + list(caminho_raw.glob("*.xlsx"))
        
        if not arquivos_excel:
            logger.warning("Nenhum arquivo Excel do Conta Azul encontrado na pasta raw.")
            return None

        logger.info(f"Iniciando extração em lote de {len(arquivos_excel)} arquivos do Conta Azul.")
        lista_dfs = []

        def mapear_categoria(categoria_bruta: str) -> str:
            if pd.isna(categoria_bruta): return "NAO_CLASSIFICADO"
            categoria_str = str(categoria_bruta).strip()
            for macro_categoria, lista_chaves in MAPA_CONTA_AZUL.items():
                if any(chave in categoria_str for chave in lista_chaves):
                    return macro_categoria
            return "OUTROS_NAO_MAPEADOS"

        # Varre e processa cada arquivo Excel encontrado
        for arquivo_path in arquivos_excel:
            logger.info(f"Processando arquivo: {arquivo_path.name}")
            df = pd.read_excel(arquivo_path)
            
            coluna_categoria = 'Categoria 1'
            if coluna_categoria not in df.columns:
                logger.warning(f"Coluna esperada '{coluna_categoria}' não encontrada no arquivo {arquivo_path.name}. Pulando.")
                continue

            df['Macro_Categoria'] = df[coluna_categoria].apply(mapear_categoria)
            
            if 'Valor (R$)' in df.columns:
                df['Valor (R$)'] = pd.to_numeric(df['Valor (R$)'], errors='coerce').fillna(0.0)
            
            # Garante o Regime de Caixa apontando prioritariamente para 'Data movimento'
            if 'Data movimento' in df.columns:
                df['Data_Caixa_Real'] = pd.to_datetime(df['Data movimento'], errors='coerce')
            elif 'Data de competência' in df.columns:
                df['Data_Caixa_Real'] = pd.to_datetime(df['Data de competência'], errors='coerce')
                
            lista_dfs.append(df)

        # Se nenhum DataFrame for gerado, aborta
        if not lista_dfs:
            return None

        # Empilha (concatena) todos os DataFrames de todos os meses em um só
        df_consolidado = pd.concat(lista_dfs, ignore_index=True)
        logger.info(f"Extração em lote do Conta Azul concluída: {len(df_consolidado)} registros totais consolidados.")
        return df_consolidado

    except Exception as e:
        logger.exception(f"Falha crítica ao extrair lote do Conta Azul: {str(e)}")
        return None

def processar_extrato_erp() -> Dict[str, pd.DataFrame]:
    """
    Lê a pasta de arquivos RAW, identifica relatórios em TXT do FCERTA (Movimento,
    CMV e CMV ANA) e extrai os blocos financeiros via leitura posicional (Legado).
    """
    dados_extraidos = {
        'movimento': pd.DataFrame(),
        'cmv': pd.DataFrame(), 
        'cmv_ana': pd.DataFrame()
    }
    
    try:
        caminho_raw = Path(PATHS["RAW"])
        if not caminho_raw.exists() or not caminho_raw.is_dir():
            logger.error(f"Diretório RAW não encontrado: {caminho_raw}")
            return dados_extraidos

        arquivos_txt = [f for f in os.listdir(caminho_raw) if f.upper().endswith('.TXT')]
        if not arquivos_txt:
            logger.warning("Nenhum arquivo .TXT encontrado na pasta raw.")
            return dados_extraidos
            
        logger.info(f"Iniciando extração legada em {len(arquivos_txt)} arquivos FCERTA.")
        
        dados_mov, dados_cmv, dados_cmv_ana = [], [], []
        
        for nome_arquivo in arquivos_txt:
            match_periodo = re.search(r'(\d{2}\.\d{2})', nome_arquivo)
            periodo = match_periodo.group(1) if match_periodo else "00.00"
            caminho_arquivo = caminho_raw / nome_arquivo
            
            with open(caminho_arquivo, 'r', encoding='latin-1') as f:
                filial = secao = None
                for linha in f:
                    if "Filial de Origem" in linha:
                        match_filial = re.search(r"Filial de Origem[:\s]*0*(\d+)", linha)
                        if match_filial:
                            filial = int(match_filial.group(1))
                            continue
                        
                    if "V A R E J O" in linha: secao = "VAREJO"
                    elif "R E Q U I S I C O E S" in linha: secao = "REQUISICAO"
                        
                    # 1. MOVIMENTO
                    if "Movimento" in nome_arquivo:
                        if "VENDA DIARIA" in linha and "====>>" in linha and filial and secao:
                            partes = linha.split("====>>")[1].split()
                            if len(partes) >= 6:
                                dados_mov.append({
                                    "Periodo": periodo, "Filial": filial, "Secao": secao,
                                    "Desconto": limpar_valor_numerico(partes[3]),
                                    "Receita": limpar_valor_numerico(partes[5])
                                })
                                
                    # 2. CMV GERAL
                    elif "CMV" in nome_arquivo and "ANA" not in nome_arquivo:
                        if "T O T A I S" in linha and "---->>" in linha and filial and secao:
                            partes = linha.split("---->>")[1].split()
                            if len(partes) >= 3:
                                dados_cmv.append({
                                    "Periodo": periodo, "Filial": filial, "Secao": secao,
                                    "Valor_Compra": limpar_valor_numerico(partes[2])
                                })
                                
                    # 3. CMV ANALÍTICO
                    elif "CMV ANA" in nome_arquivo:
                        valores = linha.split()
                        if len(valores) >= 8 and re.match(r"^\d{2}/\d{2}/\d{2}$", valores[0]) and filial:
                            dados_cmv_ana.append({
                                "Periodo": periodo, "Filial": filial,
                                "Preco_Real": limpar_valor_numerico(valores[3]),
                                "Preco_Compra": limpar_valor_numerico(valores[6])
                            })

        df_cmv = pd.DataFrame(dados_cmv)
        df_cmv_ana = pd.DataFrame(dados_cmv_ana)
        
        if not df_cmv.empty: logger.info(f"Validação CMV: {len(df_cmv)} registros extraídos.")
        if not df_cmv_ana.empty: logger.info(f"Validação CMV ANA: {len(df_cmv_ana)} anomalias mapeadas.")

        dados_extraidos = {"movimento": pd.DataFrame(dados_mov), "cmv": df_cmv, "cmv_ana": df_cmv_ana}
        return dados_extraidos

    except Exception as e:
        logger.exception(f"Falha na extração de texto do FCERTA: {str(e)}")
        return dados_extraidos