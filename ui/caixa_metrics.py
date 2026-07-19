"""Totais de fluxo de caixa compartilhados (Hub + página Caixa)."""
from __future__ import annotations

from typing import Tuple

import pandas as pd

EXCLUDE_MACROS = ("_TOTAL_ENTRADAS", "_TOTAL_SAIDAS", "TRANSFERENCIAS")


def df_dre_mes(df_caixa: pd.DataFrame, mes: str) -> pd.DataFrame:
    df_mes = df_caixa[df_caixa["Mês/Ano"] == mes].copy()
    return df_mes[~df_mes["Macro_Categoria"].isin(EXCLUDE_MACROS)].copy()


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
