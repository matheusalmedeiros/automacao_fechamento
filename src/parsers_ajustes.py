"""
Parsers de arquivos auxiliares de ajuste (Ax) para a Conciliação de Regime de Caixa.
"""
from __future__ import annotations

from typing import BinaryIO, Dict, List, Literal, Optional, Union

import pandas as pd

from src.plano_contas import extrair_codigo_conta
from src.utils import configurar_logger

logger = configurar_logger("parsers_ajustes")

TipoAjuste = Literal[
    "AX_TECH",
    "AX_MKT",
    "AX_3OS",
    "AX_ESTORNOS",
    "SALARIOS",
    "SALDOS_RECEBER",
]

ALIAS_VALOR = ("valor", "valor (r$)", "valor r$", "vlr", "montante")
ALIAS_CATEGORIA = ("categoria", "categoria 1", "conta", "plano de contas", "código", "codigo")
ALIAS_CENTRO = ("centro de custo", "centro_custo", "filial", "cc", "unidade")
ALIAS_DESCRICAO = (
    "fornecedor",
    "favorecido",
    "cliente/fornecedor",
    "descrição",
    "descricao",
    "histórico",
    "historico",
)
ALIAS_DATA = (
    "data pagamento",
    "data de pagamento",
    "data pagamento/recebimento",
    "data movimento",
    "data",
    "dt",
)


def _normalizar_header(nome) -> str:
    return str(nome).strip().lower()


def _encontrar_coluna(df: pd.DataFrame, aliases: tuple) -> Optional[str]:
    mapa = {_normalizar_header(c): c for c in df.columns}
    for alias in aliases:
        if alias in mapa:
            return mapa[alias]
    for header, original in mapa.items():
        for alias in aliases:
            if alias in header:
                return original
    return None


def parse_ajuste_ax(
    file_like: Union[str, BinaryIO],
    tipo: TipoAjuste,
) -> pd.DataFrame:
    """
    Lê Excel de ajuste e retorna DataFrame canônico:
    data_pagamento, codigo_conta, centro_custo, valor, origem, categoria_bruta, mes_ano.
    """
    try:
        df_raw = pd.read_excel(file_like)
    except Exception as e:
        raise ValueError(f"Não foi possível ler o Excel de ajuste ({tipo}): {e}") from e

    if df_raw.empty:
        raise ValueError(f"Arquivo de ajuste {tipo} está vazio.")

    col_valor = _encontrar_coluna(df_raw, ALIAS_VALOR)
    col_cat = _encontrar_coluna(df_raw, ALIAS_CATEGORIA)
    col_cc = _encontrar_coluna(df_raw, ALIAS_CENTRO)
    col_data = _encontrar_coluna(df_raw, ALIAS_DATA)
    col_desc = _encontrar_coluna(df_raw, ALIAS_DESCRICAO)

    if col_valor is None:
        raise ValueError(
            f"Coluna de Valor não encontrada no arquivo {tipo}. "
            f"Cabeçalhos: {list(df_raw.columns)}"
        )

    categoria_serie = (
        df_raw[col_cat].astype(str) if col_cat is not None else pd.Series([""] * len(df_raw))
    )
    centro_serie = (
        df_raw[col_cc].astype(str).replace("nan", "")
        if col_cc is not None
        else pd.Series([""] * len(df_raw))
    )
    if col_desc is not None:
        desc_serie = df_raw[col_desc].astype(str).replace("nan", "").fillna("")
    else:
        desc_serie = categoria_serie.copy()
    if col_data is not None:
        datas = pd.to_datetime(df_raw[col_data], errors="coerce", dayfirst=True)
    else:
        datas = pd.Series([pd.NaT] * len(df_raw))

    df = pd.DataFrame({
        "data_pagamento": datas,
        "categoria_bruta": categoria_serie,
        "centro_custo": centro_serie.fillna(""),
        "valor": pd.to_numeric(df_raw[col_valor], errors="coerce").fillna(0.0),
        "origem": tipo,
        "descricao": desc_serie,
    })
    df["codigo_conta"] = df["categoria_bruta"].apply(extrair_codigo_conta)
    vazios = df["descricao"].str.strip().isin(["", "nan", "None"])
    df.loc[vazios, "descricao"] = df.loc[vazios, "categoria_bruta"]
    df["mes_ano"] = df["data_pagamento"].dt.strftime("%m/%Y")

    logger.info(f"Ajuste {tipo}: {len(df)} linhas parseadas.")
    return df


def parse_saldo_receber(file_like: Union[str, BinaryIO]) -> float:
    """
    Extrai o saldo final a receber da planilha de saldos.
    Usa a coluna Valor (soma) ou a célula 'Saldo' se existir.
    """
    df = pd.read_excel(file_like)
    if df.empty:
        return 0.0

    # Procura coluna explícita de saldo
    for col in df.columns:
        nome = str(col).strip().lower()
        if "saldo" in nome and "final" in nome:
            return float(pd.to_numeric(df[col], errors="coerce").fillna(0.0).sum())
        if nome in ("saldo", "saldo a receber", "saldo_final"):
            return float(pd.to_numeric(df[col], errors="coerce").fillna(0.0).iloc[-1])

    col_valor = _encontrar_coluna(df, ALIAS_VALOR)
    if col_valor is not None:
        return float(pd.to_numeric(df[col_valor], errors="coerce").fillna(0.0).sum())

    raise ValueError(
        f"Não foi possível extrair saldo a receber. Cabeçalhos: {list(df.columns)}"
    )


TIPOS_UPLOAD_UI: Dict[str, TipoAjuste] = {
    "Ax Estornos": "AX_ESTORNOS",
    "Salários": "SALARIOS",
}

ROTULOS_UPLOAD: List[str] = list(TIPOS_UPLOAD_UI.keys())
