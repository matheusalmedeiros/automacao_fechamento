"""Baseline do Forecast DRE a partir do Fluxo de Caixa (Conta Azul)."""
from __future__ import annotations

import calendar
from datetime import date
from typing import Dict, List, Tuple, Union

import pandas as pd
from dateutil.relativedelta import relativedelta

from src.utils import apurar_calendario_comercial

EXCLUDE_MACROS = ("_TOTAL_ENTRADAS", "_TOTAL_SAIDAS", "TRANSFERENCIAS")

# (Macro_Categoria, rótulo DRE) — ordem da planilha Forecast
LINHAS_VARIAVEIS: List[Tuple[str, str]] = [
    ("CMV_MATERIAIS", "CMV - Materiais"),
    ("CSP_MATERIAIS", "CSP - Materiais"),
    ("MARKETING_DIGITAL", "Marketing Digital"),
    ("IMPOSTOS_SOBRE_VENDA", "Impostos sobre Venda PIS, Cofins, ISS e ICMS"),
    ("DESPESAS_POSTAIS", "Despesas Postais"),
    ("COMISSAO_SOBRE_VENDAS", "Comissão sobre Vendas"),
    ("TAXA_CARTAO_CREDITO", "Taxa de Cartão de Crédito"),
    ("MARKETING_PARCEIROS", "Marketing Parceiros"),
    ("DEVOLUCOES", "Devoluções"),
]

LINHAS_FIXAS: List[Tuple[str, str]] = [
    ("DESPESAS_PESSOAL", "Despesas de Pessoal"),
    ("ENCARGOS_PESSOAL", "Encargos de Pessoal"),
    ("SERVICOS_TERCEIROS", "Serviços de Terceiros"),
    ("ALUGUEL_AGUA_LUZ_TELEFONE", "Aluguel / Água / Luz / Telefone"),
    ("PROVISAO_SALARIO_FGTS_INSS", "Provisão - Salário, FGTS e INSS Sobre 13º"),
    ("DESPESAS_TRANSPORTE", "Despesas de Transporte"),
    ("DESPESAS_GERAIS", "Despesas Gerais"),
    ("COMPRA_BENS_PEQUENO_VALOR", "Compra de Bens de Pequeno Valor"),
    ("MARKETING_SAZONAL", "Marketing Sazonal - Publicidade"),
    ("TARIFAS_BANCARIAS", "Tarifas Bancárias e Financeiras"),
]

# % variáveis sobre ROB — fallbacks quando não há caixa no trimestre
DEFAULT_PCT_VARIAVEIS: Dict[str, float] = {
    "MARKETING_DIGITAL": 2.0,
    "IMPOSTOS_SOBRE_VENDA": 8.5,
    "DESPESAS_POSTAIS": 1.0,
    "COMISSAO_SOBRE_VENDAS": 3.0,
    "TAXA_CARTAO_CREDITO": 2.5,
    "MARKETING_PARCEIROS": 1.0,
    "DEVOLUCOES": 0.5,
}

# Categorias usadas no ajuste run-rate (totais do trimestre, não média)
CAT_CSP_MANI = "CSP_MATERIAIS"
CAT_CMV_IND = "CMV_MATERIAIS"
CAT_ROB = "RECEITA_OPERACIONAL_BRUTA"
CAT_REC_FIN = "RECEITA_APLICACAO_FINANCEIRA"
CAT_DESP_FIN = "DESPESAS_FINANCEIRAS"
CAT_JUROS = "JUROS_ANTECIPACAO"


def meses_ultimo_trimestre(dt_base: Union[date, pd.Timestamp]) -> List[str]:
    """Retorna os 3 meses imediatamente anteriores a dt_base no formato mm/aaaa."""
    base = pd.Timestamp(dt_base).to_pydatetime()
    return [(base - relativedelta(months=i)).strftime("%m/%Y") for i in range(1, 4)]


def baseline_trimestre_caixa(
    df_caixa: pd.DataFrame,
    dt_base: Union[date, pd.Timestamp],
) -> Dict[str, float]:
    """
    Soma Valor (R$) por Macro_Categoria nos 3 meses anteriores a dt_base.

    Exclui transferências e totais auxiliares. Ausência de dados → dict vazio.
    """
    if df_caixa is None or df_caixa.empty or dt_base is None:
        return {}

    meses = meses_ultimo_trimestre(dt_base)
    df = df_caixa[df_caixa["Mês/Ano"].isin(meses)].copy()
    if df.empty:
        return {}

    df = df[~df["Macro_Categoria"].isin(EXCLUDE_MACROS)]
    if df.empty:
        return {}

    agrupado = df.groupby("Macro_Categoria", as_index=False)["Valor (R$)"].sum()
    return {str(r["Macro_Categoria"]): float(r["Valor (R$)"]) for _, r in agrupado.iterrows()}


def media_mensal_trimestre(baseline: Dict[str, float], categoria: str) -> float:
    """Média mensal (= total do trimestre / 3) para uma categoria."""
    return float(baseline.get(categoria, 0.0)) / 3.0


def pct_sobre_rob(
    baseline: Dict[str, float],
    categoria: str,
    default_pct: float,
) -> float:
    """
    Percentual absoluto da categoria sobre ROB do trimestre.

    Retorna valor em % (ex.: 2.5 para 2,5%). Usa default se ROB ≈ 0.
    """
    rob = float(baseline.get(CAT_ROB, 0.0))
    if abs(rob) < 1e-9:
        return float(default_pct)
    valor = float(baseline.get(categoria, 0.0))
    return abs(valor / rob) * 100.0


def dias_uteis_mes_cheio(dt_base: Union[date, pd.Timestamp]) -> float:
    """Dias úteis comerciais ponderados do mês cheio de dt_base."""
    base = pd.Timestamp(dt_base).to_pydatetime().date()
    primeiro = date(base.year, base.month, 1)
    ultimo = date(base.year, base.month, calendar.monthrange(base.year, base.month)[1])
    return float(apurar_calendario_comercial(primeiro, ultimo))
