"""Baseline do Forecast DRE a partir do Fluxo de Caixa (Conta Azul)."""
from __future__ import annotations

import calendar
from datetime import date
from typing import Dict, List, Tuple, Union

import pandas as pd
from dateutil.relativedelta import relativedelta

from src.plano_contas import CONTAS_RECEBIMENTO_MANIPULACAO_REVENDA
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
CAT_IR_CSLL = "IMPOSTOS_SOBRE_LUCRO"
CAT_REC_FIN = "RECEITA_APLICACAO_FINANCEIRA"
CAT_DESP_FIN = "DESPESAS_FINANCEIRAS"
CAT_JUROS = "JUROS_ANTECIPACAO"
CAT_EMPRESTIMOS = "EMPRESTIMOS_FINANCIAMENTOS"
CAT_RETIRADAS = "RETIRADAS_SOCIOS"
MACROS_NAO_OPERACIONAIS_FC = (CAT_EMPRESTIMOS, CAT_RETIRADAS)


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
    *,
    somente_despesa: bool = False,
) -> float:
    """
    Percentual da categoria sobre ROB do trimestre (em %, ex.: 2.5 para 2,5%).

    Usa default se ROB ≈ 0. Quando ``somente_despesa=True``, saldo líquido >= 0
    (ex.: DEVOLUCOES líquida positiva) retorna 0.0 em vez de inflar gasto variável.
    """
    rob = float(baseline.get(CAT_ROB, 0.0))
    if abs(rob) < 1e-9:
        return float(default_pct)
    valor = float(baseline.get(categoria, 0.0))
    if somente_despesa and valor >= 0.0:
        return 0.0
    return abs(valor / rob) * 100.0


def _preparar_historico(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    if "Data Fim DT" in out.columns:
        out["Data Fim DT"] = pd.to_datetime(out["Data Fim DT"], errors="coerce")
    elif "Data Fim" in out.columns:
        out["Data Fim DT"] = pd.to_datetime(out["Data Fim"], dayfirst=True, errors="coerce")
    else:
        return pd.DataFrame()
    out = out.dropna(subset=["Data Fim DT"])
    if out.empty:
        return out
    if "Mês/Ano" not in out.columns:
        out["Mês/Ano"] = out["Data Fim DT"].dt.strftime("%m/%Y")
    if "Nome da Loja" not in out.columns:
        if "Filial de Origem" in out.columns:
            out["Nome da Loja"] = out["Filial de Origem"].astype(str)
        else:
            out["Nome da Loja"] = out.groupby("Mês/Ano").cumcount().astype(str)
    return out


def _eh_ultimo_dia_mes(dt: Union[date, pd.Timestamp]) -> bool:
    marca = pd.Timestamp(dt)
    return int(marca.day) == calendar.monthrange(int(marca.year), int(marca.month))[1]


def meses_fechados_fcerta(df: pd.DataFrame) -> List[str]:
    """Meses cujo fechamento mais recente cai no último dia do calendário."""
    base = _preparar_historico(df)
    if base.empty:
        return []
    ultimo = base.groupby("Mês/Ano")["Data Fim DT"].max()
    pares = [
        (pd.Timestamp(dt), str(mes))
        for mes, dt in ultimo.items()
        if _eh_ultimo_dia_mes(dt)
    ]
    pares.sort(key=lambda item: item[0])
    return [mes for _, mes in pares]


def trimestre_fechado(meses: List[str], n: int = 3) -> List[str]:
    """Os n meses mais recentes, em ordem cronológica."""
    ordenados = sorted(
        {str(m) for m in meses if m},
        key=lambda m: pd.to_datetime(m, format="%m/%Y", errors="coerce"),
    )
    return ordenados[-n:]


def meses_caixa_trimestre_fechado(
    meses_cmv_fechados: List[str],
    meses_caixa_disponiveis: List[str],
    *,
    data_referencia: Union[date, pd.Timestamp, None] = None,
) -> List[str]:
    """
    Alinha os meses de recebimento de caixa ao mesmo trimestre fechado do CMV.

    - Se houver meses fechados no FCERTA, usa exatamente a interseção com os meses de caixa
      (mantendo ordem cronológica), evitando misturar mês aberto (ex.: 12/2026) no card.
    - Caso contrário, exclui meses >= mês corrente (data_referencia) antes de pegar os 3 últimos.
    """
    disp_set = {str(m) for m in meses_caixa_disponiveis if m}
    if not disp_set:
        return []
    if meses_cmv_fechados:
        alinhados = [str(m) for m in meses_cmv_fechados if str(m) in disp_set]
        return alinhados
    ref = pd.Timestamp(data_referencia) if data_referencia is not None else pd.Timestamp(date.today())
    ref_ym = (int(ref.year), int(ref.month))
    fechados = []
    for m in disp_set:
        dt_m = pd.to_datetime(m, format="%m/%Y", errors="coerce")
        if pd.notna(dt_m) and (int(dt_m.year), int(dt_m.month)) < ref_ym:
            fechados.append(m)
    return trimestre_fechado(fechados)


def totais_cmv_trimestre_fechado(df: pd.DataFrame) -> Dict[str, object]:
    """
    CMV de manipulação e de revenda no último trimestre fechado.

    Um mês entra só quando existe fechamento no último dia do calendário.
    Cortes parciais (ex.: dia 05) ficam de fora. Usa o snapshot desse dia.
    """
    vazio: Dict[str, object] = {"meses": [], "cmv_manipulacao": 0.0, "cmv_revenda": 0.0}
    base = _preparar_historico(df)
    if base.empty:
        return vazio
    meses = trimestre_fechado(meses_fechados_fcerta(base))
    if not meses:
        return vazio
    idx = base.groupby(["Nome da Loja", "Mês/Ano"])["Data Fim DT"].idxmax()
    snap = base.loc[idx]
    snap = snap[snap["Mês/Ano"].astype(str).isin(meses)]
    snap = snap[snap["Data Fim DT"].map(_eh_ultimo_dia_mes)]

    def _soma(col: str) -> float:
        if col not in snap.columns or snap.empty:
            return 0.0
        return float(pd.to_numeric(snap[col], errors="coerce").fillna(0).sum())

    return {
        "meses": meses,
        "cmv_manipulacao": _soma("CMV Requisicao Final"),
        "cmv_revenda": _soma("CMV Revenda"),
    }


def recebimento_manipulacao_revenda(df_lanc: pd.DataFrame, meses: List[str]) -> float:
    """Soma 10401 + 10402 + 10404 nos meses informados."""
    if df_lanc is None or df_lanc.empty or not meses:
        return 0.0
    if "codigo_conta" not in df_lanc.columns or "valor" not in df_lanc.columns or "mes_ano" not in df_lanc.columns:
        return 0.0
    codigo = (
        df_lanc["codigo_conta"]
        .astype(str)
        .str.replace(r"\.0$", "", regex=True)
        .str.extract(r"(\d{5})", expand=False)
    )
    mask = df_lanc["mes_ano"].astype(str).isin(set(meses)) & codigo.isin(CONTAS_RECEBIMENTO_MANIPULACAO_REVENDA)
    return float(pd.to_numeric(df_lanc.loc[mask, "valor"], errors="coerce").fillna(0).sum())


def dias_uteis_mes_cheio(dt_base: Union[date, pd.Timestamp]) -> float:
    """Dias úteis comerciais ponderados do mês cheio de dt_base."""
    base = pd.Timestamp(dt_base).to_pydatetime().date()
    primeiro = date(base.year, base.month, 1)
    ultimo = date(base.year, base.month, calendar.monthrange(base.year, base.month)[1])
    return float(apurar_calendario_comercial(primeiro, ultimo))
