"""Totais de fluxo de caixa compartilhados (Hub + página Caixa)."""
from __future__ import annotations

from typing import Dict, Tuple

import pandas as pd

from src.config import MACROS_ABAIXO_EBITDA, MACROS_NAO_OPERACIONAIS

EXCLUDE_MACROS = ("_TOTAL_ENTRADAS", "_TOTAL_SAIDAS", "TRANSFERENCIAS")


def df_dre_mes(df_caixa: pd.DataFrame, mes: str) -> pd.DataFrame:
    df_mes = df_caixa[df_caixa["Mês/Ano"] == mes].copy()
    return df_mes[~df_mes["Macro_Categoria"].isin(EXCLUDE_MACROS)].copy()


def grupo_macro(macro: str) -> str:
    """Classifica macro-categoria para exibição clara no painel de Caixa."""
    if macro in MACROS_NAO_OPERACIONAIS:
        return "Não operacional"
    if macro in MACROS_ABAIXO_EBITDA:
        return "Abaixo do EBITDA"
    return "Operacional"


def totais_operacionais_mes(df_caixa: pd.DataFrame, mes: str) -> Dict[str, float]:
    """Separa fluxo operacional, itens abaixo do EBITDA e não operacionais."""
    vazio = {
        "receitas_op": 0.0,
        "despesas_op": 0.0,
        "saldo_op": 0.0,
        "ir_csll": 0.0,
        "nao_op_entradas": 0.0,
        "nao_op_saidas": 0.0,
        "nao_op_liquido": 0.0,
        "receitas_total": 0.0,
        "despesas_total": 0.0,
        "saldo_total": 0.0,
    }
    if df_caixa is None or df_caixa.empty or not mes:
        return vazio

    df_dre = df_dre_mes(df_caixa, mes)
    if df_dre.empty:
        return vazio

    mask_nao_op = df_dre["Macro_Categoria"].isin(MACROS_NAO_OPERACIONAIS)
    df_op = df_dre[~mask_nao_op]
    df_nao_op = df_dre[mask_nao_op]

    receitas_op = float(df_op.loc[df_op["Valor (R$)"] > 0, "Valor (R$)"].sum())
    despesas_op = abs(float(df_op.loc[df_op["Valor (R$)"] < 0, "Valor (R$)"].sum()))
    nao_op_ent = float(df_nao_op.loc[df_nao_op["Valor (R$)"] > 0, "Valor (R$)"].sum())
    nao_op_sai = abs(float(df_nao_op.loc[df_nao_op["Valor (R$)"] < 0, "Valor (R$)"].sum()))
    ir_csll = float(
        df_dre.loc[df_dre["Macro_Categoria"] == "IMPOSTOS_SOBRE_LUCRO", "Valor (R$)"].sum()
    )
    rec_tot, desp_tot, saldo_tot = totais_mes(df_caixa, mes)
    return {
        "receitas_op": round(receitas_op, 2),
        "despesas_op": round(despesas_op, 2),
        "saldo_op": round(receitas_op - despesas_op, 2),
        "ir_csll": round(ir_csll, 2),
        "nao_op_entradas": round(nao_op_ent, 2),
        "nao_op_saidas": round(nao_op_sai, 2),
        "nao_op_liquido": round(nao_op_ent - nao_op_sai, 2),
        "receitas_total": round(rec_tot, 2),
        "despesas_total": round(desp_tot, 2),
        "saldo_total": round(saldo_tot, 2),
    }


def totais_mes(df_caixa: pd.DataFrame, mes: str) -> Tuple[float, float, float]:
    """Retorna (receitas, despesas, saldo) ex-transferências."""
    if df_caixa is None or df_caixa.empty or not mes:
        return 0.0, 0.0, 0.0

    df_mes = df_caixa[df_caixa["Mês/Ano"] == mes].copy()
    if df_mes.empty:
        return 0.0, 0.0, 0.0

    row_ent = df_mes[df_mes["Macro_Categoria"] == "_TOTAL_ENTRADAS"]
    row_sai = df_mes[df_mes["Macro_Categoria"] == "_TOTAL_SAIDAS"]
    df_dre = df_dre_mes(df_caixa, mes)

    if not row_ent.empty:
        receitas = float(row_ent["Valor (R$)"].iloc[0])
    else:
        receitas = float(df_dre.loc[df_dre["Valor (R$)"] > 0, "Valor (R$)"].sum())

    if not row_sai.empty:
        despesas = abs(float(row_sai["Valor (R$)"].iloc[0]))
    else:
        despesas = abs(float(df_dre.loc[df_dre["Valor (R$)"] < 0, "Valor (R$)"].sum()))

    return receitas, despesas, receitas - despesas
