"""
Módulo Extrator (extrator.py)
Responsabilidade: Camada 'Extract' do ETL. Lê arquivos brutos em lote (TXT do FCERTA e XLS do Conta Azul),
trata os tipos de dados, executa Expressões Regulares e entrega DataFrames padronizados.
"""

import os
import re
import pandas as pd
from pathlib import Path
from typing import Dict, Optional, List

from src.config import PATHS, MAPA_CONTA_AZUL, CHAVES_TRANSFERENCIA, mapear_macro_por_categoria
from src.plano_contas import extrair_codigo_conta
from src.utils import configurar_logger

logger = configurar_logger("extrator")

# Linhas mínimas com data DD/MM/YY no CMV ANA (relatório sintético costuma ter 0).
MIN_LINHAS_CMV_ANA = 50
_RE_LINHA_ANA = re.compile(r"^\s*\d{2}/\d{2}/\d{2}\b")
_RE_ARQUIVO_FCERTA = re.compile(
    r"^(Movimento|CMV ANA|CMV)\s+(\d{2}\.\d{2}(?:\.\d{4})?)\.TXT$",
    re.IGNORECASE,
)
_RE_FAIXA_CABECALHO = re.compile(
    r"\b(\d{2})/(\d{2})/(\d{4})\s+a\s+(\d{2})/(\d{2})/(\d{4})\b",
    re.IGNORECASE,
)
_RE_DATA_4DIG = re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\b")
_RE_DATA_ANALITICA_2DIG = re.compile(r"^\s*\d{2}/\d{2}/(\d{2})\b")
# Nome típico: extrato_financeiro 08-26.xls → mês de apuração 08/2026
_RE_MES_EXTRATO = re.compile(r"(?<!\d)(0[1-9]|1[0-2])-(\d{2})(?!\d)")
_RE_ANO_MES_EXTRATO = re.compile(r"(?<!\d)(20\d{2})[-_.](0[1-9]|1[0-2])(?!\d)")
_RE_MES_ANO4_EXTRATO = re.compile(r"(?<!\d)(0[1-9]|1[0-2])[-_.](20\d{2})(?!\d)")


def _chave_cronologica_extrato(path: Path) -> tuple[int, int, int, str]:
    """Chave de ordenação cronológica por (ano, mês) no nome do extrato, com fallback alfabético."""
    stem = path.stem
    m_ym = _RE_ANO_MES_EXTRATO.search(stem)
    if m_ym:
        return (0, int(m_ym.group(1)), int(m_ym.group(2)), path.name.casefold())
    m_my4 = _RE_MES_ANO4_EXTRATO.search(stem)
    if m_my4:
        return (0, int(m_my4.group(2)), int(m_my4.group(1)), path.name.casefold())
    m_my2 = _RE_MES_EXTRATO.search(stem)
    if m_my2:
        return (0, 2000 + int(m_my2.group(2)), int(m_my2.group(1)), path.name.casefold())
    return (1, 9999, 99, path.name.casefold())


def classificar_arquivo_fcerta(nome: str) -> Optional[tuple[str, str]]:
    """
    Classifica um nome de arquivo FCERTA canônico.
    Retorna (tipo, periodo_nome) onde tipo ∈ {'movimento', 'cmv', 'cmv_ana'},
    ou None se não casar com o padrão estrito (ignora '*teste.TXT' e afins).
    """
    match = _RE_ARQUIVO_FCERTA.match(nome.strip())
    if not match:
        return None
    prefixo = match.group(1).upper()
    periodo_nome = match.group(2)
    if prefixo == "MOVIMENTO":
        tipo = "movimento"
    elif prefixo == "CMV ANA":
        tipo = "cmv_ana"
    else:
        tipo = "cmv"
    return tipo, periodo_nome


def extrair_periodo_arquivo_fcerta(caminho: Path | str) -> Optional[str]:
    """
    Extrai o período canônico de um arquivo FCERTA:
    1. Se o nome tiver DD.MM.YYYY, retorna 'DD.MM.YYYY'.
    2. Se o nome tiver DD.MM, lê até as primeiras 25 linhas procurando
       'DD/MM/YYYY a DD/MM/YYYY' (usa o ano da data final).
    3. Fallback nas primeiras 25 linhas: data analítica DD/MM/YY (20YY)
       ou data de geração DD/MM/YYYY.
    4. Fallback final (fixtures sem cabeçalho): retorna 'DD.MM'.
    """
    path = Path(caminho)
    info = classificar_arquivo_fcerta(path.name)
    if info is None:
        m = re.search(r"(\d{2}\.\d{2}(?:\.\d{4})?)", path.name)
        if not m:
            return None
        periodo_nome = m.group(1)
    else:
        _, periodo_nome = info

    if re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", periodo_nome):
        return periodo_nome

    ano: Optional[int] = None
    if path.exists() and path.is_file():
        try:
            with path.open("r", encoding="latin-1") as f:
                cabecalho = [f.readline() for _ in range(25)]
        except OSError:
            cabecalho = []

        for linha in cabecalho:
            m_faixa = _RE_FAIXA_CABECALHO.search(linha)
            if m_faixa:
                ano = int(m_faixa.group(6))
                break

        if ano is None:
            for linha in cabecalho:
                m_ana = _RE_DATA_ANALITICA_2DIG.match(linha)
                if m_ana:
                    ano = 2000 + int(m_ana.group(1))
                    break

        if ano is None:
            for linha in cabecalho:
                m_dt = _RE_DATA_4DIG.search(linha)
                if m_dt:
                    ano = int(m_dt.group(3))
                    break

    if ano is not None:
        return f"{periodo_nome}.{ano:04d}"
    return periodo_nome

# Índices 0-based das colunas Excel do Conta Azul (L=11, Y=24, AA=26)
COL_VALOR_IDX = 11
COL_CATEGORIA_IDX = 24
COL_CENTRO_CUSTO_IDX = 26

NOMES_DATA_PAGAMENTO = (
    "Data pagamento",
    "Data Pagamento",
    "Data Pagamento/Recebimento",
    "Data de pagamento",
    "Data movimento",
    "Data Movimento",
)


def contar_linhas_analiticas_cmv_ana(caminho: Path | str) -> int:
    """Conta linhas no formato analítico (data DD/MM/YY + ≥8 tokens)."""
    path = Path(caminho)
    if not path.exists() or not path.is_file():
        return 0
    try:
        with path.open("r", encoding="latin-1") as f:
            n = 0
            for linha in f:
                if _RE_LINHA_ANA.match(linha) and len(linha.split()) >= 8:
                    n += 1
            return n
    except OSError:
        return 0


def validar_arquivo_cmv_ana(caminho: Path | str) -> dict:
    """
    Verifica se o arquivo é CMV Analítico (itens com data), não o CMV sintético.
    Retorna dict: ok, periodo, arquivo, linhas, mensagem.
    """
    path = Path(caminho)
    nome = path.name
    periodo = extrair_periodo_arquivo_fcerta(path) or "?"
    if not path.exists():
        return {
            "ok": False,
            "periodo": periodo,
            "arquivo": nome,
            "linhas": 0,
            "mensagem": f"{nome}: arquivo não encontrado.",
        }
    linhas = contar_linhas_analiticas_cmv_ana(path)
    if linhas == 0:
        return {
            "ok": False,
            "periodo": periodo,
            "arquivo": nome,
            "linhas": 0,
            "mensagem": (
                f"{nome}: parece CMV sintético (0 linhas analíticas). "
                "No FCERTA exporte o relatório CMV Analítico (itens com data), "
                "não o CMV geral por setor."
            ),
        }
    if linhas < MIN_LINHAS_CMV_ANA:
        return {
            "ok": False,
            "periodo": periodo,
            "arquivo": nome,
            "linhas": linhas,
            "mensagem": (
                f"{nome}: só {linhas} linha(s) analítica(s) (mínimo {MIN_LINHAS_CMV_ANA}). "
                "Confira se o arquivo está completo."
            ),
        }
    return {
        "ok": True,
        "periodo": periodo,
        "arquivo": nome,
        "linhas": linhas,
        "mensagem": f"{nome}: OK ({linhas} linhas analíticas).",
    }


def auditar_integridade_cmv_ana(caminho_raw: Path | str | None = None) -> List[dict]:
    """Audita todos os CMV ANA em data/raw/. Retorna lista de resultados (ok/erro)."""
    root = Path(caminho_raw) if caminho_raw else Path(PATHS["RAW"])
    if not root.exists():
        return []
    resultados = []
    for path in sorted(root.iterdir()):
        if not path.is_file():
            continue
        info = classificar_arquivo_fcerta(path.name)
        if info is None:
            continue
        tipo, _ = info
        if tipo != "cmv_ana":
            continue
        resultados.append(validar_arquivo_cmv_ana(path))
    return resultados

ALIAS_DESCRICAO = (
    "fornecedor",
    "favorecido",
    "cliente/fornecedor",
    "descrição",
    "descricao",
    "histórico",
    "historico",
)


def _parse_data_br(serie: pd.Series) -> pd.Series:
    """Converte datas no padrão brasileiro (DD/MM/AAAA), evitando ambiguidade MM/DD."""
    return pd.to_datetime(serie, errors="coerce", dayfirst=True)


def _eh_transferencia(categoria_str: str) -> bool:
    texto = categoria_str.casefold()
    return any(chave.casefold() in texto for chave in CHAVES_TRANSFERENCIA)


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
            return mapear_macro_por_categoria(categoria_bruta)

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
                df['Data_Caixa_Real'] = _parse_data_br(df['Data movimento'])
            elif 'Data de competência' in df.columns:
                df['Data_Caixa_Real'] = _parse_data_br(df['Data de competência'])
                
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


def _detectar_coluna_data(df: pd.DataFrame) -> Optional[str]:
    for nome in NOMES_DATA_PAGAMENTO:
        if nome in df.columns:
            return nome
    for col in df.columns:
        col_str = str(col).lower()
        if "pagamento" in col_str or "recebimento" in col_str:
            return col
        if "movimento" in col_str and "data" in col_str:
            return col
    return None


def _detectar_coluna_descricao(df: pd.DataFrame) -> Optional[str]:
    """Prioriza Fornecedor/Favorecido/Descrição por alias exato e depois contains."""
    mapa = {str(c).strip().lower(): c for c in df.columns}
    for alias in ALIAS_DESCRICAO:
        if alias in mapa:
            return mapa[alias]
    for header, original in mapa.items():
        for alias in ALIAS_DESCRICAO:
            if alias in header:
                return original
    return None


def extrair_extrato_caixa_fpna(caminho) -> Optional[pd.DataFrame]:
    """
    Extrai extrato Conta Azul no formato FP&A (colunas L/Y/AA + data de pagamento).
    Retorna DataFrame canônico: data_pagamento, codigo_conta, categoria_bruta,
    centro_custo, valor, origem, mes_ano.
    """
    try:
        caminho = Path(caminho)
        if not caminho.exists():
            logger.error(f"Arquivo Conta Azul não encontrado: {caminho}")
            return None

        logger.info(f"Extraindo extrato FP&A: {caminho.name}")
        df_raw = pd.read_excel(caminho, header=0)

        if df_raw.shape[1] <= max(COL_VALOR_IDX, COL_CATEGORIA_IDX, COL_CENTRO_CUSTO_IDX):
            # Fallback por nome de coluna quando o layout não tem índice AA
            mapa = {}
            for col in df_raw.columns:
                c = str(col).strip().lower()
                if "valor" in c and "valor" not in mapa:
                    mapa["valor"] = col
                elif ("categoria" in c) and "categoria" not in mapa:
                    mapa["categoria"] = col
                elif ("centro" in c or "filial" in c or "custo" in c) and "centro" not in mapa:
                    mapa["centro"] = col
            if "valor" not in mapa or "categoria" not in mapa:
                logger.error(
                    f"Layout insuficiente em {caminho.name}: "
                    f"{df_raw.shape[1]} colunas (esperado índice AA=26 ou nomes Valor/Categoria)."
                )
                return None
            serie_valor = df_raw[mapa["valor"]]
            serie_cat = df_raw[mapa["categoria"]]
            serie_cc = df_raw[mapa["centro"]] if "centro" in mapa else pd.Series([""] * len(df_raw))
        else:
            serie_valor = df_raw.iloc[:, COL_VALOR_IDX]
            serie_cat = df_raw.iloc[:, COL_CATEGORIA_IDX]
            serie_cc = df_raw.iloc[:, COL_CENTRO_CUSTO_IDX]

        col_data = _detectar_coluna_data(df_raw)
        if col_data is None:
            logger.error(f"Coluna de Data de Pagamento/Recebimento não encontrada em {caminho.name}.")
            return None

        col_desc = _detectar_coluna_descricao(df_raw)
        if col_desc is not None:
            serie_desc = df_raw[col_desc].astype(str).replace("nan", "").fillna("")
        else:
            serie_desc = serie_cat.astype(str)

        df = pd.DataFrame({
            "data_pagamento": _parse_data_br(df_raw[col_data]),
            "categoria_bruta": serie_cat.astype(str),
            "centro_custo": serie_cc.astype(str).replace("nan", "").fillna(""),
            "valor": pd.to_numeric(serie_valor, errors="coerce").fillna(0.0),
            "descricao": serie_desc,
        })
        df["codigo_conta"] = df["categoria_bruta"].apply(extrair_codigo_conta)
        vazios = df["descricao"].str.strip().isin(["", "nan", "None"])
        df.loc[vazios, "descricao"] = df.loc[vazios, "categoria_bruta"]
        df["origem"] = "CONTA_AZUL"
        df["mes_ano"] = df["data_pagamento"].dt.strftime("%m/%Y")
        df = df.dropna(subset=["mes_ano"])
        df = df[df["codigo_conta"] != ""].reset_index(drop=True)

        logger.info(f"Extrato FP&A: {len(df)} lançamentos extraídos de {caminho.name}.")
        return df

    except Exception as e:
        logger.exception(f"Falha ao extrair extrato FP&A: {e}")
        return None


def localizar_extratos_conta_azul(diretorio_raw: Optional[str] = None) -> List[Path]:
    """Lista arquivos .xls/.xlsx em data/raw em ordem cronológica (exceto ajustes Ax)."""
    caminho = Path(diretorio_raw or PATHS["RAW"])
    if not caminho.exists():
        return []
    arquivos = list(caminho.glob("*.xls")) + list(caminho.glob("*.xlsx"))
    return sorted(
        [a for a in arquivos if not a.name.upper().startswith("AX_")],
        key=_chave_cronologica_extrato,
    )


def meses_apuracao_extratos(diretorio_raw: Optional[str] = None) -> List[str]:
    """Meses MM/AAAA sugeridos pelo nome do arquivo (08-26 → 08/2026), mais recentes primeiro."""
    vistos: set[str] = set()
    for path in localizar_extratos_conta_azul(diretorio_raw):
        m = _RE_MES_EXTRATO.search(path.stem)
        if not m:
            continue
        vistos.add(f"{m.group(1)}/20{m.group(2)}")
    return sorted(
        vistos,
        key=lambda mes: pd.to_datetime(mes, format="%m/%Y", errors="coerce"),
        reverse=True,
    )


def consolidar_lote_extratos_fpna(lista_dfs: List[pd.DataFrame]) -> pd.DataFrame:
    """Concatena DataFrames de extratos FP&A já extraídos (útil para testes e lote)."""
    frames = [df for df in lista_dfs if df is not None and not df.empty]
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


def filtrar_lote_por_mes(df_lote: pd.DataFrame, mes_ano: str) -> pd.DataFrame:
    """Filtra o lote consolidado pelo mês de apuração (MM/AAAA)."""
    if df_lote is None or df_lote.empty or "mes_ano" not in df_lote.columns:
        return pd.DataFrame()
    return df_lote[df_lote["mes_ano"] == mes_ano].copy()


def extrair_lote_extratos_caixa_fpna(diretorio_raw: Optional[str] = None) -> Optional[pd.DataFrame]:
    """
    Extrai e concatena todos os extratos Conta Azul em data/raw (layout FP&A).
    Cada linha mantém mes_ano derivado da data de pagamento (dayfirst).
    """
    arquivos = localizar_extratos_conta_azul(diretorio_raw)
    if not arquivos:
        logger.warning("Nenhum extrato Conta Azul encontrado para lote FP&A.")
        return None

    frames: List[pd.DataFrame] = []
    for path in arquivos:
        df = extrair_extrato_caixa_fpna(path)
        if df is None or df.empty:
            logger.warning(f"Extrato vazio ou inválido no lote: {path.name}")
            continue
        df = df.copy()
        df["arquivo_origem"] = path.name
        frames.append(df)

    if not frames:
        return None

    lote = consolidar_lote_extratos_fpna(frames)
    meses = sorted(lote["mes_ano"].dropna().unique().tolist())
    logger.info(
        f"Lote FP&A: {len(arquivos)} arquivo(s), {len(lote)} lançamentos, meses={meses}"
    )
    return lote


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

        arquivos_candidatos: List[tuple[Path, str, str]] = []
        vistos: dict[tuple[str, str], str] = {}
        duplicatas: List[str] = []

        for path in sorted(caminho_raw.iterdir()):
            if not path.is_file() or not path.name.upper().endswith(".TXT"):
                continue
            info = classificar_arquivo_fcerta(path.name)
            if info is None:
                logger.warning(f"Arquivo .TXT ignorado (fora do padrão FCERTA): {path.name}")
                continue
            tipo, _ = info
            periodo = extrair_periodo_arquivo_fcerta(path) or "00.00"
            chave = (tipo, periodo)
            if chave in vistos:
                duplicatas.append(f"{tipo}/{periodo}: '{vistos[chave]}' e '{path.name}'")
            else:
                vistos[chave] = path.name
                arquivos_candidatos.append((path, tipo, periodo))

        if duplicatas:
            raise ValueError(
                "Arquivos FCERTA duplicados para o mesmo tipo/período: "
                + "; ".join(duplicatas)
            )

        if not arquivos_candidatos:
            logger.warning("Nenhum arquivo .TXT FCERTA válido encontrado na pasta raw.")
            return dados_extraidos

        logger.info(f"Iniciando extração legada em {len(arquivos_candidatos)} arquivos FCERTA.")

        dados_mov, dados_cmv, dados_cmv_ana = [], [], []

        for caminho_arquivo, tipo, periodo in arquivos_candidatos:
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
                    if tipo == "movimento":
                        if "VENDA DIARIA" in linha and "====>>" in linha and filial and secao:
                            partes = linha.split("====>>")[1].split()
                            if len(partes) >= 6:
                                dados_mov.append({
                                    "Periodo": periodo, "Filial": filial, "Secao": secao,
                                    "Desconto": limpar_valor_numerico(partes[3]),
                                    "Receita": limpar_valor_numerico(partes[5])
                                })

                    # 2. CMV GERAL
                    elif tipo == "cmv":
                        if "T O T A I S" in linha and "---->>" in linha and filial and secao:
                            partes = linha.split("---->>")[1].split()
                            if len(partes) >= 3:
                                dados_cmv.append({
                                    "Periodo": periodo, "Filial": filial, "Secao": secao,
                                    "Valor_Compra": limpar_valor_numerico(partes[2])
                                })

                    # 3. CMV ANALÍTICO
                    elif tipo == "cmv_ana":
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

    except ValueError:
        raise
    except Exception as e:
        logger.exception(f"Falha na extração de texto do FCERTA: {str(e)}")
        return dados_extraidos