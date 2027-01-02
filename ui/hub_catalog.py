"""Catálogo de cards do Hub Executivo (8 KPIs padrão + catálogo expandido + widgets)."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Callable, Dict, List, Optional

import pandas as pd
import plotly.express as px
import streamlit as st

from src.config import LOJAS_OCULTAS_GRAFICOS
from src.forecast_baseline import _eh_ultimo_dia_mes, dias_uteis_mes_cheio
from src.tesouraria_metrics import mes_anterior_mm_aaaa
from ui.caixa_metrics import totais_operacionais_mes
from ui.components import ef_card, esc_md, kpi_card
from ui.hub_calendar import render_calendario_comercial
from ui.pages.tesouraria import (
    fmt_data_br,
    fmt_delta_diario,
    fmt_mes_curto,
    fmt_moeda_compacta,
    fmt_moeda_tesouraria,
)
from ui.theme import (
    ACCENT,
    CHART_LINE,
    CHART_LINE_DARK,
    FOREST,
    _theme_type,
    aplicar_tema_plotly,
    estilo_linha_stenix,
    mapa_cores_status,
)


@dataclass
class HubCtx:
    df_atual: pd.DataFrame
    df_ant: pd.DataFrame
    df_historico: pd.DataFrame
    df_caixa: pd.DataFrame
    periodo_selecionado: str
    periodo_anterior: str
    loja_selecionada: str
    fmt_br: Callable
    calcular_variacao: Callable
    tesouraria_posicao: Optional[Dict[str, Any]] = None
    tesouraria_bloco_mensal: Optional[Dict[str, Any]] = None
    tesouraria_patrimonio: Optional[Dict[str, Any]] = None
    dre_resumo: Optional[Dict[str, Any]] = None


def _sum(df: pd.DataFrame, col: str) -> float:
    if df is None or df.empty or col not in df.columns:
        return 0.0
    return float(df[col].sum())


def _max(df: pd.DataFrame, col: str) -> float:
    if df is None or df.empty or col not in df.columns:
        return 0.0
    return float(df[col].max())


def _delta_dir(atual: float, anterior: float) -> str:
    if anterior == 0 or pd.isna(anterior) or pd.isna(atual):
        return "flat"
    if atual > anterior:
        return "up"
    if atual < anterior:
        return "down"
    return "flat"


def _fmt_pct_br(val: float, precision: int = 1) -> str:
    return f"{val:,.{precision}f}%".replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_data_curta(iso: str | None) -> str:
    full = fmt_data_br(iso)
    return full[:5] if len(full) >= 10 else full


def _dt_fim_atual(df: pd.DataFrame) -> pd.Timestamp | None:
    if df is None or df.empty:
        return None
    if "Data Fim DT" in df.columns:
        s = pd.to_datetime(df["Data Fim DT"], errors="coerce").dropna()
        if not s.empty:
            return pd.Timestamp(s.iloc[0])
    if "Data Fim" in df.columns:
        s = pd.to_datetime(df["Data Fim"], dayfirst=True, errors="coerce").dropna()
        if not s.empty:
            return pd.Timestamp(s.iloc[0])
    return None


def _mes_ano(ctx: HubCtx) -> str:
    if ctx.df_atual is not None and not ctx.df_atual.empty and "Mês/Ano" in ctx.df_atual.columns:
        return str(ctx.df_atual["Mês/Ano"].iloc[0])
    dt = _dt_fim_atual(ctx.df_atual)
    if dt is not None:
        return dt.strftime("%m/%Y")
    return ""


def _mes_caixa_alvo(ctx: HubCtx) -> str:
    if ctx.df_caixa is None or ctx.df_caixa.empty or "Mês/Ano" not in ctx.df_caixa.columns:
        return ""
    meses_disp = [str(m) for m in ctx.df_caixa["Mês/Ano"].dropna().unique().tolist()]
    if not meses_disp:
        return ""
    mes_base = _mes_ano(ctx)
    if mes_base and mes_base in meses_disp:
        return mes_base
    # Fallback: último mês disponível em fluxo_caixa_consolidado
    ordenados = sorted(
        set(meses_disp),
        key=lambda m: pd.to_datetime(m, format="%m/%Y", errors="coerce"),
    )
    return ordenados[-1] if ordenados else ""


def _hist_mensal(ctx: HubCtx) -> pd.DataFrame:
    if ctx.df_historico.empty:
        return pd.DataFrame()
    idx_max = ctx.df_historico.groupby(["Nome da Loja", "Mês/Ano"])["Data Fim DT"].idxmax()
    df_m = ctx.df_historico.loc[idx_max].copy()
    return (
        df_m.groupby("Mês/Ano")
        .agg(
            {
                "Venda Total": "sum",
                "Margem Bruta Total": "sum",
                "Data Fim DT": "max",
            }
        )
        .reset_index()
        .sort_values("Data Fim DT")
    )


def _ranking_delta(ctx: HubCtx, col: str) -> pd.DataFrame:
    if ctx.df_atual.empty or ctx.df_ant.empty or "Nome da Loja" not in ctx.df_atual.columns:
        return pd.DataFrame()
    if col not in ctx.df_atual.columns or col not in ctx.df_ant.columns:
        return pd.DataFrame()
    a = ctx.df_atual[["Nome da Loja", col]].copy()
    b = ctx.df_ant[["Nome da Loja", col]].copy()
    m = a.merge(b, on="Nome da Loja", how="outer", suffixes=("_at", "_ant")).fillna(0)
    m["Delta"] = m[f"{col}_at"] - m[f"{col}_ant"]
    if ctx.loja_selecionada == "Toda a Rede":
        m = m[~m["Nome da Loja"].isin(LOJAS_OCULTAS_GRAFICOS)]
    return m.sort_values("Delta")


# ----- KPI compute (8 padrão + catálogo expandido) -----

def _kpi_venda(ctx: HubCtx) -> Dict[str, Any]:
    at, ant = _sum(ctx.df_atual, "Venda Total"), _sum(ctx.df_ant, "Venda Total")
    sub = f"vs. {ctx.periodo_anterior}" if ctx.periodo_anterior and not ctx.df_ant.empty else None
    return {
        "value": ctx.fmt_br(at, precision=2),
        "subtitle": sub,
        "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None,
        "dir": _delta_dir(at, ant),
    }


def _kpi_margem(ctx: HubCtx) -> Dict[str, Any]:
    at, ant = _sum(ctx.df_atual, "Margem Bruta Total"), _sum(ctx.df_ant, "Margem Bruta Total")
    v = _sum(ctx.df_atual, "Venda Total")
    pct = (at / v * 100.0) if v > 0 else None
    sub = f"{_fmt_pct_br(pct)} da Venda" if pct is not None else None
    return {
        "value": ctx.fmt_br(at, precision=2),
        "subtitle": sub,
        "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None,
        "dir": _delta_dir(at, ant),
    }


def _kpi_cmv(ctx: HubCtx) -> Dict[str, Any]:
    at, ant = _sum(ctx.df_atual, "CMV Total"), _sum(ctx.df_ant, "CMV Total")
    v = _sum(ctx.df_atual, "Venda Total")
    pct = (at / v * 100.0) if v > 0 else None
    sub = f"{_fmt_pct_br(pct)} da Venda" if pct is not None else None
    return {
        "value": ctx.fmt_br(at, precision=2),
        "subtitle": sub,
        "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None,
        "dir": _delta_dir(at, ant),
    }


def _kpi_venda_du(ctx: HubCtx) -> Dict[str, Any]:
    du = _max(ctx.df_atual, "Qtde Dias Uteis")
    du_ant = _max(ctx.df_ant, "Qtde Dias Uteis")
    at = _sum(ctx.df_atual, "Venda Total") / du if du > 0 else 0.0
    ant = _sum(ctx.df_ant, "Venda Total") / du_ant if du_ant > 0 else 0.0

    sub: Optional[str] = None
    dt_fim = _dt_fim_atual(ctx.df_atual)
    if dt_fim is not None and du > 0:
        du_mes = dias_uteis_mes_cheio(dt_fim)
        if not _eh_ultimo_dia_mes(dt_fim):
            proj = at * du_mes
            sub = f"Projeção mês: {fmt_moeda_compacta(proj, com_prefixo=True)}"
        else:
            sub = f"{du:.1f}".replace(".", ",") + " DU · mês fechado"

    return {
        "value": ctx.fmt_br(at, precision=2),
        "subtitle": sub,
        "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None,
        "dir": _delta_dir(at, ant),
    }


def _kpi_projecao_venda_mes(ctx: HubCtx) -> Dict[str, Any]:
    du = _max(ctx.df_atual, "Qtde Dias Uteis")
    dt_fim = _dt_fim_atual(ctx.df_atual)
    if du <= 0 or dt_fim is None:
        return {"value": "—", "subtitle": None, "delta": None, "dir": "flat"}
    du_mes = dias_uteis_mes_cheio(dt_fim)
    vdu = _sum(ctx.df_atual, "Venda Total") / du
    proj = vdu * du_mes
    du_txt = f"{du_mes:.1f}".replace(".", ",")
    sub = f"Ritmo {fmt_moeda_compacta(vdu, com_prefixo=True)}/DU × {du_txt} DU"

    delta: Optional[str] = None
    direcao = "flat"
    if ctx.df_ant is not None and not ctx.df_ant.empty:
        du_ant = _max(ctx.df_ant, "Qtde Dias Uteis")
        dt_ant = _dt_fim_atual(ctx.df_ant)
        if du_ant > 0 and dt_ant is not None:
            venda_ant = _sum(ctx.df_ant, "Venda Total")
            ref_ant = (
                venda_ant
                if _eh_ultimo_dia_mes(dt_ant)
                else (venda_ant / du_ant) * dias_uteis_mes_cheio(dt_ant)
            )
            if ref_ant > 0:
                delta = ctx.calcular_variacao(proj, ref_ant)
                direcao = _delta_dir(proj, ref_ant)

    return {"value": ctx.fmt_br(proj, precision=2), "subtitle": sub, "delta": delta, "dir": direcao}


def _kpi_pct_margem(ctx: HubCtx) -> Dict[str, Any]:
    v, m = _sum(ctx.df_atual, "Venda Total"), _sum(ctx.df_atual, "Margem Bruta Total")
    va, ma = _sum(ctx.df_ant, "Venda Total"), _sum(ctx.df_ant, "Margem Bruta Total")
    at = (m / v * 100.0) if v else 0.0
    ant = (ma / va * 100.0) if va else 0.0
    return {
        "value": _fmt_pct_br(at),
        "subtitle": f"Margem: {fmt_moeda_compacta(m, com_prefixo=True)}" if v > 0 else None,
        "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None,
        "dir": _delta_dir(at, ant),
    }


def _kpi_cmv_pct(ctx: HubCtx) -> Dict[str, Any]:
    v, c = _sum(ctx.df_atual, "Venda Total"), _sum(ctx.df_atual, "CMV Total")
    va, ca = _sum(ctx.df_ant, "Venda Total"), _sum(ctx.df_ant, "CMV Total")
    if v <= 0:
        return {"value": "—", "subtitle": None, "delta": None, "dir": "flat"}
    at = (c / v * 100.0)
    ant = (ca / va * 100.0) if va > 0 else 0.0
    delta: Optional[str] = None
    direcao = "flat"
    if not ctx.df_ant.empty and va > 0:
        delta = ctx.calcular_variacao(at, ant)
        # CMV% menor é favorável
        direcao = "up" if at < ant else ("down" if at > ant else "flat")
    return {
        "value": _fmt_pct_br(at),
        "subtitle": f"CMV: {fmt_moeda_compacta(c, com_prefixo=True)}",
        "delta": delta,
        "dir": direcao,
    }


def _kpi_markup(ctx: HubCtx) -> Dict[str, Any]:
    v, c = _sum(ctx.df_atual, "Venda Total"), _sum(ctx.df_atual, "CMV Total")
    va, ca = _sum(ctx.df_ant, "Venda Total"), _sum(ctx.df_ant, "CMV Total")
    at = v / c if c else 0.0
    ant = va / ca if ca else 0.0
    return {
        "value": f"{at:,.2f}".replace(".", ","),
        "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None,
        "dir": _delta_dir(at, ant),
    }


def _kpi_desconto(ctx: HubCtx) -> Dict[str, Any]:
    at, ant = _sum(ctx.df_atual, "Desconto Total"), _sum(ctx.df_ant, "Desconto Total")
    return {
        "value": ctx.fmt_br(at, precision=2),
        "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None,
        "dir": _delta_dir(at, ant),
    }


def _kpi_pct_desconto(ctx: HubCtx) -> Dict[str, Any]:
    v, d = _sum(ctx.df_atual, "Venda Total"), _sum(ctx.df_atual, "Desconto Total")
    va, da = _sum(ctx.df_ant, "Venda Total"), _sum(ctx.df_ant, "Desconto Total")
    base = v + d
    base_a = va + da
    at = (d / base * 100.0) if base else 0.0
    ant = (da / base_a * 100.0) if base_a else 0.0
    return {
        "value": _fmt_pct_br(at),
        "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None,
        "dir": _delta_dir(at, ant),
    }


def _kpi_venda_rev(ctx: HubCtx) -> Dict[str, Any]:
    at, ant = _sum(ctx.df_atual, "Venda Revenda"), _sum(ctx.df_ant, "Venda Revenda")
    return {
        "value": ctx.fmt_br(at, precision=2),
        "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None,
        "dir": _delta_dir(at, ant),
    }


def _kpi_venda_req(ctx: HubCtx) -> Dict[str, Any]:
    at, ant = _sum(ctx.df_atual, "Venda Requisição"), _sum(ctx.df_ant, "Venda Requisição")
    return {
        "value": ctx.fmt_br(at, precision=2),
        "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None,
        "dir": _delta_dir(at, ant),
    }


def _mes_caixa_eh_parcial(ctx: HubCtx, mes: str) -> bool:
    """Retorna True quando o mês de caixa consultado ainda está aberto (último corte < fim do mês)."""
    if not mes:
        return False
    for df_ref in (ctx.df_historico, ctx.df_atual):
        if df_ref is None or df_ref.empty:
            continue
        if "Data Fim DT" in df_ref.columns:
            dts = pd.to_datetime(df_ref["Data Fim DT"], errors="coerce")
        elif "Data Fim" in df_ref.columns:
            dts = pd.to_datetime(df_ref["Data Fim"], dayfirst=True, errors="coerce")
        else:
            continue
        if "Mês/Ano" in df_ref.columns:
            mask = df_ref["Mês/Ano"].astype(str) == mes
        else:
            mask = dts.dt.strftime("%m/%Y") == mes
        dts_mes = dts[mask].dropna()
        if not dts_mes.empty:
            return not _eh_ultimo_dia_mes(pd.Timestamp(dts_mes.max()))
    return False


def _kpi_caixa_op(ctx: HubCtx, chave: str) -> Dict[str, Any]:
    mes = _mes_caixa_alvo(ctx)
    if not mes or ctx.df_caixa is None or ctx.df_caixa.empty:
        return {"value": "—", "subtitle": None, "delta": None, "dir": "flat"}
    info = totais_operacionais_mes(ctx.df_caixa, mes)
    val = float(info.get(chave, 0.0))
    rec_op = float(info.get("receitas_op", 0.0))

    direction = "flat"
    if chave in ("ebitda_caixa", "saldo_liquido"):
        direction = "up" if val > 0.01 else ("down" if val < -0.01 else "flat")

    sub: Optional[str] = None
    delta: Optional[str] = None
    if chave == "ebitda_caixa":
        mes_curto = fmt_mes_curto(mes)
        eh_parcial = _mes_caixa_eh_parcial(ctx, mes)
        rotulo_mes = f"{mes_curto} (parcial)" if eh_parcial else mes_curto
        if rec_op > 0:
            sub = f"{rotulo_mes} · {_fmt_pct_br((val / rec_op) * 100.0)} da rec."
        else:
            sub = rotulo_mes

        mes_ant = mes_anterior_mm_aaaa(mes)
        meses_set = set(ctx.df_caixa["Mês/Ano"].astype(str).unique().tolist())
        if mes_ant and mes_ant in meses_set:
            info_ant = totais_operacionais_mes(ctx.df_caixa, mes_ant)
            val_ant = float(info_ant.get("ebitda_caixa", 0.0))
            if abs(val_ant) > 1e-6:
                pct_mom = ((val - val_ant) / abs(val_ant)) * 100.0
                sinal = "+" if pct_mom > 0 else ""
                pct_txt = f"{sinal}{pct_mom:,.1f}%".replace(",", "X").replace(".", ",").replace("X", ".")
                delta = f"{pct_txt} vs. {fmt_mes_curto(mes_ant)}"
                direction = "up" if val > val_ant else ("down" if val < val_ant else "flat")

    return {"value": ctx.fmt_br(val, precision=2), "subtitle": sub, "delta": delta, "dir": direction}


def _kpi_pessoal_pct_fat(ctx: HubCtx) -> Dict[str, Any]:
    bm = ctx.tesouraria_bloco_mensal or {}
    mom = bm.get("comparativo_mom") or {}
    pct = mom.get("pessoal_pct_faturamento")
    pessoal = bm.get("pessoal")
    mes_ref = bm.get("mes_ano")

    # Fallback somente-leitura sobre df_caixa + df_atual quando bloco mensal não veio injetado
    if pct is None and ctx.df_caixa is not None and not ctx.df_caixa.empty:
        mes_cx = _mes_caixa_alvo(ctx)
        fat = _sum(ctx.df_atual, "Venda Total")
        if mes_cx and fat > 0 and "Macro_Categoria" in ctx.df_caixa.columns:
            df_m = ctx.df_caixa[
                (ctx.df_caixa["Mês/Ano"].astype(str) == mes_cx)
                & (ctx.df_caixa["Macro_Categoria"].isin(["DESPESAS_PESSOAL", "ENCARGOS_PESSOAL"]))
            ]
            if not df_m.empty:
                pessoal = float(abs(df_m["Valor (R$)"].sum()))
                pct = round((pessoal / fat) * 100.0, 2)
                mes_ref = mes_cx

    if pct is None:
        return {"value": "—", "subtitle": None, "delta": None, "dir": "flat"}

    sub_partes: List[str] = []
    if pessoal is not None:
        sub_partes.append(fmt_moeda_compacta(pessoal, com_prefixo=True))
    if mes_ref:
        sub_partes.append(fmt_mes_curto(str(mes_ref)))
    sub = " · ".join(sub_partes) if sub_partes else "Critério 1A (Folha + Encargos)"

    delta_txt: Optional[str] = None
    direcao = "flat"
    p_mom = mom.get("pessoal_mom_pct")
    m_ant = mom.get("mes_anterior")
    if p_mom is not None:
        sinal = "+" if p_mom > 0 else ""
        ref_ant = f" vs. {fmt_mes_curto(str(m_ant))}" if m_ant else " MoM"
        pct_txt = f"{sinal}{p_mom:,.1f}%".replace(",", "X").replace(".", ",").replace("X", ".")
        delta_txt = f"Pessoal {pct_txt}{ref_ant}"
        direcao = "down" if p_mom > 0 else ("up" if p_mom < 0 else "flat")

    return {"value": _fmt_pct_br(float(pct)), "subtitle": sub, "delta": delta_txt, "dir": direcao}


def ultimo_mes_eh_parcial(df_agg: pd.DataFrame) -> bool:
    """Retorna True quando o último mês da série ainda não fechou no último dia do calendário."""
    if df_agg is None or df_agg.empty or "Data Fim DT" not in df_agg.columns:
        return False
    dt_last = pd.to_datetime(df_agg["Data Fim DT"].iloc[-1], errors="coerce")
    if pd.isna(dt_last):
        return False
    return not _eh_ultimo_dia_mes(dt_last)


def _kpi_check(ctx: HubCtx, col: str) -> Dict[str, Any]:
    if ctx.df_atual.empty or col not in ctx.df_atual.columns:
        return {"value": "0", "delta": None, "dir": "flat"}
    n = int((ctx.df_atual[col] == "ERRO").sum())
    return {"value": str(n), "delta": None, "dir": "down" if n else "flat"}


def _kpi_deducoes(ctx: HubCtx) -> Dict[str, Any]:
    at = _sum(ctx.df_atual, "Deducao CMV ANA")
    return {"value": ctx.fmt_br(at, precision=2), "delta": None, "dir": "flat"}


def _kpi_du_mes(ctx: HubCtx) -> Dict[str, Any]:
    dt = _dt_fim_atual(ctx.df_atual)
    if dt is None:
        return {"value": "—", "delta": None, "dir": "flat"}
    du = dias_uteis_mes_cheio(dt)
    return {"value": f"{du:.1f}".replace(".", ","), "delta": None, "dir": "flat"}


def _kpi_tesouraria_caixa_livre(ctx: HubCtx) -> Dict[str, Any]:
    pos = ctx.tesouraria_posicao or {}
    if not pos.get("dia_ref") or pos.get("caixa_livre") is None:
        return {"value": "—", "subtitle": None, "delta": None, "dir": "flat"}
    delta_txt, direcao = fmt_delta_diario(pos.get("caixa_livre_delta_pct"))
    return {
        "value": fmt_moeda_tesouraria(pos.get("caixa_livre")),
        "subtitle": f"Ref. {fmt_data_br(pos.get('dia_ref'))}",
        "delta": delta_txt,
        "dir": direcao,
    }


def _kpi_tesouraria_caixa_total(ctx: HubCtx) -> Dict[str, Any]:
    pos = ctx.tesouraria_posicao or {}
    if not pos.get("dia_ref") or pos.get("caixa_total") is None:
        return {"value": "—", "subtitle": None, "delta": None, "dir": "flat"}
    delta_txt, direcao = fmt_delta_diario(pos.get("caixa_total_delta_pct"))
    return {
        "value": fmt_moeda_tesouraria(pos.get("caixa_total")),
        "subtitle": f"Livre + PagBank + Outros · {_fmt_data_curta(pos.get('dia_ref'))}",
        "delta": delta_txt,
        "dir": direcao,
    }


def _kpi_tesouraria_pagbank(ctx: HubCtx) -> Dict[str, Any]:
    pos = ctx.tesouraria_posicao or {}
    if not pos.get("dia_ref") or pos.get("pagbank_a_receber") is None:
        return {"value": "—", "subtitle": None, "delta": None, "dir": "flat"}
    delta_txt, direcao = fmt_delta_diario(pos.get("pagbank_delta_pct"))
    return {
        "value": fmt_moeda_tesouraria(pos.get("pagbank_a_receber")),
        "subtitle": f"Recebíveis PagBank · Ref. {fmt_data_br(pos.get('dia_ref'))}",
        "delta": delta_txt,
        "dir": direcao,
    }


def _kpi_tesouraria_dias_negativo(ctx: HubCtx) -> Dict[str, Any]:
    pos = ctx.tesouraria_posicao or {}
    if not pos.get("dia_ref"):
        return {"value": "—", "subtitle": None, "delta": None, "dir": "flat"}
    dias = pos.get("dias_ate_negativo")
    prox = pos.get("proximo_dia_negativo")
    if dias is None:
        return {
            "value": "Sem previsão negativa",
            "subtitle": f"Projeção desde {_fmt_data_curta(pos.get('dia_ref'))}",
            "delta": "Horizonte positivo",
            "dir": "up",
        }
    valor_txt = "Hoje (0 dias)" if int(dias) == 0 else f"{int(dias)} dias"
    sub = (
        f"{fmt_data_br(prox.get('data'))} · {fmt_moeda_tesouraria(prox.get('valor'))}"
        if prox
        else None
    )
    return {
        "value": valor_txt,
        "subtitle": sub,
        "delta": "Atenção imediata" if int(dias) <= 7 else "Monitorar fluxo",
        "dir": "down" if int(dias) <= 7 else "flat",
    }


def _kpi_tesouraria_dividas_totais(ctx: HubCtx) -> Dict[str, Any]:
    bm = ctx.tesouraria_bloco_mensal or {}
    total = bm.get("total_dividas")
    mes_ref = bm.get("mes_ano")
    mom = bm.get("comparativo_mom") or {}
    d_mom = mom.get("total_dividas_mom_pct")
    m_ant = mom.get("mes_anterior")

    if total is None:
        pat = ctx.tesouraria_patrimonio or {}
        serie = pat.get("serie_historica") or []
        if serie:
            ultimo = serie[-1]
            total = ultimo.get("total_dividas")
            mes_ref = ultimo.get("mes_ano")

    if total is None:
        return {"value": "—", "subtitle": None, "delta": None, "dir": "flat"}

    delta_txt: Optional[str] = None
    direcao = "flat"
    if d_mom is not None:
        sinal = "+" if d_mom > 0 else ""
        ref_ant = f" vs. {fmt_mes_curto(str(m_ant))}" if m_ant else " MoM"
        pct_txt = f"{sinal}{d_mom:,.1f}%".replace(",", "X").replace(".", ",").replace("X", ".")
        delta_txt = f"{pct_txt}{ref_ant}"
        # Dívida menor é favorável
        direcao = "up" if d_mom < 0 else ("down" if d_mom > 0 else "flat")

    sub = f"Saldos {fmt_mes_curto(str(mes_ref))}" if mes_ref else None
    return {"value": fmt_moeda_tesouraria(total), "subtitle": sub, "delta": delta_txt, "dir": direcao}


def _kpi_tesouraria_ciclo_financeiro(ctx: HubCtx) -> Dict[str, Any]:
    bm = ctx.tesouraria_bloco_mensal or {}
    deriv = bm.get("derivados") or {}
    ciclo = deriv.get("ciclo_financeiro")
    if ciclo is None:
        return {"value": "—", "subtitle": None, "delta": None, "dir": "flat"}
    mom = bm.get("comparativo_mom") or {}
    d_dias = mom.get("ciclo_financeiro_delta_dias")
    m_ant = mom.get("mes_anterior")
    mes_ref = bm.get("mes_ano")

    delta_txt: Optional[str] = None
    direcao = "flat"
    if d_dias is not None:
        sinal = "+" if d_dias > 0 else ""
        ref_ant = f" vs. {fmt_mes_curto(str(m_ant))}" if m_ant else " MoM"
        dias_txt = f"{sinal}{d_dias:,.1f} dias".replace(",", "X").replace(".", ",").replace("X", ".")
        delta_txt = f"{dias_txt}{ref_ant}"
        direcao = "up" if d_dias < 0 else ("down" if d_dias > 0 else "flat")

    sub = f"PME + PMR − PMP · {fmt_mes_curto(str(mes_ref))}" if mes_ref else "PME + PMR − PMP"
    val_txt = f"{float(ciclo):,.1f} dias".replace(",", "X").replace(".", ",").replace("X", ".")
    return {"value": val_txt, "subtitle": sub, "delta": delta_txt, "dir": direcao}


# ----- Widgets polidos -----

def _calcular_ticks_eixo_y(y_min: float, y_max: float, col: str) -> tuple[List[float], List[str]]:
    """Calcula ticks limpos e únicos no padrão BR para evitar rótulos repetidos (ex.: 2M, 2M, 1M)."""
    span = max(float(y_max) - float(y_min), 1e-9)
    raw_step = span / 4.5
    exp = math.floor(math.log10(raw_step))
    base = 10.0 ** exp
    step = base * 10.0
    for mult in (1.0, 2.0, 2.5, 5.0, 10.0):
        cand = mult * base
        if cand >= raw_step:
            step = cand
            break

    def _gerar_vals(s: float) -> List[float]:
        first = math.ceil(float(y_min) / s - 1e-9) * s
        vals: List[float] = []
        v = first
        while v <= float(y_max) + s * 1e-6 and len(vals) < 12:
            vals.append(round(v, 10))
            v += s
        return vals

    tickvals = _gerar_vals(step)
    if len(tickvals) < 2:
        step = step / 2.0
        tickvals = _gerar_vals(step)
    if len(tickvals) < 2:
        tickvals = [round(float(y_min), 10), round(float(y_max), 10)]

    col_l = str(col or "").lower()
    eh_pct = "%" in col_l or "pct" in col_l
    eh_markup = "markup" in col_l
    max_abs = max(abs(float(y_min)), abs(float(y_max)), 1.0)

    def _fmt_val(v: float, casas: int) -> str:
        if eh_pct:
            return f"{v:.{casas}f}%".replace(".", ",")
        if eh_markup:
            return f"{v:.{casas}f}".replace(".", ",")
        sinal = "-" if v < -1e-9 else ""
        av = abs(v)
        if max_abs >= 1_000_000:
            txt = f"{av / 1_000_000:.{casas}f}".replace(".", ",")
            return f"{sinal}R$ {txt}M"
        if max_abs >= 1_000:
            txt = f"{av / 1_000:.{casas}f}".replace(".", ",")
            return f"{sinal}R$ {txt}k"
        txt = f"{av:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"{sinal}R$ {txt}"

    if eh_pct:
        casas = 1 if step >= 0.1 else 2
    elif eh_markup:
        casas = 2
    elif max_abs >= 1_000_000:
        casas = 1 if step >= 100_000 else 2
    elif max_abs >= 1_000:
        casas = 0 if step >= 1_000 else 1
    else:
        casas = 0 if step >= 1.0 else 2

    ticktext = [_fmt_val(v, casas) for v in tickvals]
    while len(set(ticktext)) < len(ticktext) and casas < 3:
        casas += 1
        ticktext = [_fmt_val(v, casas) for v in tickvals]
    return tickvals, ticktext


def construir_grafico_tendencia_hub(
    df_agg: pd.DataFrame,
    col: str,
    kind: str = "line",
    *,
    fmt_br: Optional[Callable] = None,
):
    """Monta gráfico de tendência do Hub com escala Y focada e rótulos compactos."""
    df_plot = df_agg.copy()
    if "Mês" not in df_plot.columns:
        df_plot["Mês"] = df_plot["Data Fim DT"].dt.strftime("%m/%Y")

    textos = [fmt_moeda_compacta(v, com_prefixo=True) for v in df_plot[col].tolist()]
    n = len(df_plot)
    if kind == "bar":
        fig = px.bar(df_plot, x="Mês", y=col, text=textos, color_discrete_sequence=[ACCENT])
        fig.update_traces(textposition="outside", cliponaxis=False)
        aplicar_tema_plotly(fig)
        max_v = float(df_plot[col].max() or 0.0)
        y_min_b, y_max_b = 0.0, (max_v * 1.22 if max_v > 0 else 1.0)
        tv_b, tt_b = _calcular_ticks_eixo_y(y_min_b, y_max_b, col)
        fig.update_yaxes(
            range=[y_min_b, y_max_b],
            tickvals=tv_b,
            ticktext=tt_b,
            automargin=True,
        )
        fig.update_layout(xaxis_title="", yaxis_title="", margin=dict(l=64, r=28, t=28, b=46))
        return fig

    fig = px.line(
        df_plot,
        x="Mês",
        y=col,
        markers=True,
        text=textos,
        color_discrete_sequence=[CHART_LINE],
    )
    estilo_linha_stenix(fig)
    aplicar_tema_plotly(fig)

    # Sem área tozeroy quando escala não começa em zero — mantém variação mensal legível
    vals = pd.to_numeric(df_plot[col], errors="coerce").dropna().tolist()
    if vals:
        min_v, max_v = min(vals), max(vals)
        if min_v > 0 and max_v > min_v:
            span = max_v - min_v
            pad_inf = max(span * 0.28, max_v * 0.04)
            pad_sup = max(span * 0.36, max_v * 0.06)
            y_min = max(0.0, min_v - pad_inf)
            y_max = max_v + pad_sup
        else:
            span = max(abs(max_v - min_v), abs(max_v), 1.0)
            y_min = min_v - span * 0.20 if min_v < 0 else 0.0
            y_max = max_v + span * 0.30
    else:
        y_min, y_max = 0.0, 1.0

    dark = _theme_type() == "dark"
    line_color = CHART_LINE_DARK if dark else CHART_LINE
    marker_sizes = [9 if dark else 8] * n
    marker_line_widths = [0] * n
    marker_line_colors = [line_color] * n
    if n >= 1:
        marker_sizes[-1] = 12
        marker_line_widths[-1] = 2.5
        marker_line_colors[-1] = FOREST if not dark else "#FFFFFF"

    textos_destaque = list(textos)
    if textos_destaque:
        textos_destaque[-1] = f"<b>{textos_destaque[-1]}</b>"

    fig.update_traces(
        fill="none",
        text=textos_destaque,
        textposition="top center",
        cliponaxis=False,
        line=dict(color=line_color, width=3.0 if dark else 2.5),
        marker=dict(
            size=marker_sizes,
            color=line_color,
            line=dict(width=marker_line_widths, color=marker_line_colors),
        ),
        selector=dict(type="scatter"),
    )
    if fmt_br is not None:
        custom = [fmt_br(v, precision=2) for v in df_plot[col].tolist()]
        fig.update_traces(
            customdata=custom,
            hovertemplate="%{x}: %{customdata}<extra></extra>",
            selector=dict(type="scatter"),
        )
    tv_l, tt_l = _calcular_ticks_eixo_y(y_min, y_max, col)
    fig.update_xaxes(range=[-0.45, max(n - 0.55, 0.55)], title="")
    fig.update_yaxes(
        range=[y_min, y_max],
        title="",
        tickvals=tv_l,
        ticktext=tt_l,
        automargin=True,
    )
    fig.update_layout(showlegend=False, margin=dict(l=68, r=32, t=28, b=46))
    return fig


def _render_trend(ctx: HubCtx, col: str, titulo: str, kind: str = "line", show_omit_toggle: bool = False) -> None:
    st.markdown(f"#### {titulo}")
    df_agg = _hist_mensal(ctx)
    eh_parcial = len(df_agg) > 1 and ultimo_mes_eh_parcial(df_agg)
    if "hub_omit_ultimo_mes" not in st.session_state:
        st.session_state["hub_omit_ultimo_mes"] = eh_parcial

    if show_omit_toggle:
        st.toggle(
            "Omitir último mês aberto",
            key="hub_omit_ultimo_mes",
            help="Ativado automaticamente quando o mês mais recente ainda está aberto (corte parcial).",
        )
        if eh_parcial and st.session_state.get("hub_omit_ultimo_mes"):
            st.caption("Último mês aberto omitido — destaque no último mês fechado.")
        elif len(df_agg) >= 1:
            st.caption("Destaque visual no último mês da série.")

    if df_agg.empty:
        st.info("Sem histórico para tendência.")
        return
    df_agg = df_agg.tail(8).copy()
    if st.session_state.get("hub_omit_ultimo_mes") and len(df_agg) > 1:
        df_agg = df_agg.iloc[:-1]
    fig = construir_grafico_tendencia_hub(df_agg, col, kind=kind, fmt_br=ctx.fmt_br)
    st.plotly_chart(fig, width="stretch")


def construir_grafico_ranking_hub(
    m: pd.DataFrame,
    col: str,
    fmt_br: Callable,
):
    """Monta ranking horizontal Δ com folga lateral suficiente após aplicar tema."""
    df_plot = m.copy()
    df_plot["Status"] = df_plot["Delta"].apply(lambda x: "Queda" if x < 0 else "Crescimento")

    def _fmt_delta(x: float) -> str:
        txt = fmt_br(x, precision=0)
        if x > 0 and txt and not txt.startswith("+"):
            return f"+{txt}"
        return txt

    min_v = float(df_plot["Delta"].min())
    max_v = float(df_plot["Delta"].max())
    span = max(abs(min_v), abs(max_v), 1.0)
    x_min = min(0.0, min_v) - span * 0.44
    x_max = max(0.0, max_v) + span * 0.44

    fig = px.bar(
        df_plot,
        y="Nome da Loja",
        x="Delta",
        orientation="h",
        color="Status",
        color_discrete_map=mapa_cores_status(),
        text=df_plot["Delta"].apply(_fmt_delta),
    )
    fig.update_traces(textposition="outside", cliponaxis=False)
    aplicar_tema_plotly(fig)
    # Aplicado DEPOIS do tema para garantir que margin e range não sejam sobrescritos
    fig.update_xaxes(range=[x_min, x_max], title="")
    fig.update_yaxes(automargin=True, title="")
    fig.update_layout(margin=dict(l=140, r=105, t=24, b=44))
    return fig


def _render_ranking(ctx: HubCtx, col: str, titulo: str) -> None:
    st.markdown(f"#### {titulo}")
    if ctx.periodo_selecionado and ctx.periodo_anterior:
        st.markdown(
            f"<div class='ef-hub-rank-sub'>Comparativo: <b>{esc_md(ctx.periodo_selecionado)}</b> vs <b>{esc_md(ctx.periodo_anterior)}</b></div>",
            unsafe_allow_html=True,
        )
    m = _ranking_delta(ctx, col)
    if m.empty:
        st.info("Selecione um período comparativo para o ranking.")
        return
    fig = construir_grafico_ranking_hub(m, col, fmt_br=ctx.fmt_br)
    st.plotly_chart(fig, width="stretch")


def resumir_integridade_checks(df_atual: pd.DataFrame) -> Dict[str, Any]:
    """Resume status CHECK1 / CHECK2 em 1 linha compacta separando alertas técnicos."""
    if df_atual is None or df_atual.empty:
        return {
            "total": 0,
            "ok": 0,
            "erros_n": 0,
            "todos_ok": True,
            "eh_tecnico": False,
            "nomes": [],
            "resumo": "Integridade FCerta: sem dados no período selecionado.",
            "df_erros": pd.DataFrame(),
        }

    cols = [c for c in ["Nome da Loja", "CHECK1", "CHECK2", "Venda Total", "CMV Total"] if c in df_atual.columns]
    mask = pd.Series(False, index=df_atual.index)
    if "CHECK1" in df_atual.columns:
        mask = mask | (df_atual["CHECK1"] == "ERRO")
    if "CHECK2" in df_atual.columns:
        mask = mask | (df_atual["CHECK2"] == "ERRO")
    err = df_atual[mask].copy()
    total = len(df_atual)
    erros_n = len(err)
    ok_n = max(0, total - erros_n)

    if err.empty:
        return {
            "total": total,
            "ok": total,
            "erros_n": 0,
            "todos_ok": True,
            "eh_tecnico": False,
            "nomes": [],
            "resumo": f"Integridade FCerta: {total}/{total} unidades OK · Nenhum erro CHECK1/CHECK2",
            "df_erros": err,
        }

    nomes = [str(x) for x in err["Nome da Loja"].dropna().tolist()] if "Nome da Loja" in err.columns else []
    eh_tecnico = bool(nomes) and all(n in LOJAS_OCULTAS_GRAFICOS for n in nomes)
    if eh_tecnico:
        tipo_txt = "alerta técnico" if erros_n == 1 else "alertas técnicos"
    else:
        tipo_txt = "alerta" if erros_n == 1 else "alertas"
    nomes_txt = f" ({', '.join(nomes)})" if nomes else ""
    resumo = f"Integridade FCerta: {ok_n}/{total} unidades OK · {erros_n} {tipo_txt}{nomes_txt}"
    return {
        "total": total,
        "ok": ok_n,
        "erros_n": erros_n,
        "todos_ok": False,
        "eh_tecnico": eh_tecnico,
        "nomes": nomes,
        "resumo": resumo,
        "df_erros": err[cols] if cols else err,
    }


def _dre_ytd_alvo(ctx: HubCtx) -> Optional[Dict[str, Any]]:
    resumo = ctx.dre_resumo or {}
    ytd_map = resumo.get("ytd_por_ano") or {}
    if not ytd_map:
        return None
    mes_base = _mes_ano(ctx)
    ano_base = mes_base[3:7] if len(mes_base) == 7 else ""
    if ano_base and ano_base in ytd_map:
        return ytd_map[ano_base]
    anos = sorted(ytd_map.keys())
    return ytd_map[anos[-1]] if anos else None


def _kpi_dre_ebitda_ytd(ctx: HubCtx) -> Dict[str, Any]:
    bloco = _dre_ytd_alvo(ctx)
    if not bloco or bloco.get("ebitda") is None:
        return {"value": "—", "subtitle": "Sem base DRE", "delta": None, "dir": "flat"}
    val = float(bloco["ebitda"])
    ano = bloco.get("ano", "")
    suf = " (incl. PDF*)" if bloco.get("tem_preliminar") else ""
    m_pct = bloco.get("margem_ebitda_pct")
    sub = f"YTD {ano}{suf}" + (f" · {_fmt_pct_br(float(m_pct))} da RL" if m_pct is not None else "")
    yoy = bloco.get("ebitda_yoy_pct")
    delta = f"{'+' if float(yoy) > 0 else ''}{_fmt_pct_br(float(yoy))} YoY" if yoy is not None else None
    direcao = "up" if (yoy is not None and float(yoy) > 0) else ("down" if (yoy is not None and float(yoy) < 0) else "flat")
    return {"value": fmt_moeda_tesouraria(val), "subtitle": sub, "delta": delta, "dir": direcao}


def _kpi_dre_resultado_liquido_ytd(ctx: HubCtx) -> Dict[str, Any]:
    bloco = _dre_ytd_alvo(ctx)
    if not bloco or bloco.get("resultado_liquido") is None:
        return {"value": "—", "subtitle": "Sem base DRE", "delta": None, "dir": "flat"}
    val = float(bloco["resultado_liquido"])
    ano = bloco.get("ano", "")
    suf = " (incl. PDF*)" if bloco.get("tem_preliminar") else ""
    m_pct = bloco.get("margem_liquida_pct")
    sub = f"YTD {ano}{suf}" + (f" · {_fmt_pct_br(float(m_pct))} da RL" if m_pct is not None else "")
    return {"value": fmt_moeda_tesouraria(val), "subtitle": sub, "delta": None, "dir": "flat"}


def _kpi_dre_ebitda_ultimo_mes(ctx: HubCtx) -> Dict[str, Any]:
    resumo = ctx.dre_resumo or {}
    meses = resumo.get("meses") or []
    if not meses:
        return {"value": "—", "subtitle": "Sem base DRE", "delta": None, "dir": "flat"}
    ult = sorted(meses, key=lambda r: str(r.get("ano_mes") or ""))[-1]
    val = ult.get("ebitda")
    if val is None:
        return {"value": "—", "subtitle": "Sem base DRE", "delta": None, "dir": "flat"}
    mm_aaaa = str(ult.get("mes_ano") or ult.get("ano_mes") or "")
    eh_pre = str(ult.get("fonte_tipo") or "") == "PDF_PRELIMINAR"
    m_lbl = fmt_mes_curto(mm_aaaa) if "/" in mm_aaaa else mm_aaaa
    sub = f"{m_lbl}" + (" (PDF·R$ mil)" if eh_pre else " (XLSX)")
    m_pct = ult.get("margem_ebitda_pct")
    if m_pct is not None:
        sub += f" · {_fmt_pct_br(float(m_pct))} da RL"
    mom = ult.get("ebitda_mom_pct")
    delta = f"{'+' if float(mom) > 0 else ''}{_fmt_pct_br(float(mom))} MoM" if mom is not None else None
    direcao = "up" if (mom is not None and float(mom) > 0) else ("down" if (mom is not None and float(mom) < 0) else "flat")
    return {"value": fmt_moeda_tesouraria(float(val)), "subtitle": sub, "delta": delta, "dir": direcao}


def _render_alertas(ctx: HubCtx) -> None:
    info = resumir_integridade_checks(ctx.df_atual)
    if info["total"] == 0:
        st.markdown(
            f"<div class='ef-hub-integrity-ok'>{esc_md(info['resumo'])}</div>",
            unsafe_allow_html=True,
        )
        return
    if info["todos_ok"]:
        st.markdown(
            f"<div class='ef-hub-integrity-ok'>✓ {esc_md(info['resumo'])}</div>",
            unsafe_allow_html=True,
        )
        return
    with st.expander(esc_md(f"⚠️ {info['resumo']}"), expanded=False):
        st.dataframe(info["df_erros"], width="stretch", hide_index=True)


@dataclass
class CardDef:
    id: str
    grupo: str
    titulo: str
    tipo: str  # kpi | widget
    tip: str
    compute: Optional[Callable[[HubCtx], Dict[str, Any]]] = None
    render: Optional[Callable[[HubCtx], None]] = None


CATALOG: List[CardDef] = [
    # --- Linha 1 padrão (Performance Operacional) ---
    CardDef(
        "venda_total", "Competência", "Venda Total", "kpi",
        "Faturamento de competência da seleção (loja e período). Soma da coluna Venda Total do FCERTA.",
        _kpi_venda,
    ),
    CardDef(
        "margem_bruta", "Competência", "Margem Bruta", "kpi",
        "Resultado bruto após CMV no regime de competência. Soma da Margem Bruta Total do período filtrado.",
        _kpi_margem,
    ),
    CardDef(
        "cmv_total", "Competência", "CMV Total", "kpi",
        "Custo das mercadorias do período. CMV Revenda + CMV Requisição Final (após deduções ANA).",
        _kpi_cmv,
    ),
    CardDef(
        "venda_du", "Competência", "Venda/DU", "kpi",
        "Ritmo de venda por dia útil do período. Venda Total ÷ DU ponderados (seg–sex 1,0; sáb 0,2; domingo/feriado 0,0).",
        _kpi_venda_du,
    ),
    # --- Linha 2 padrão (Resultado & Pulso de Caixa) ---
    CardDef(
        "ebitda_caixa", "Caixa", "EBITDA Caixa", "kpi",
        "Resultado operacional de caixa no mês (Entradas Op. − Saídas Op., Conta Azul). "
        "Exclui financeiras, juros, IR/CSLL, empréstimos, retiradas e transferências.",
        lambda c: _kpi_caixa_op(c, "ebitda_caixa"),
    ),
    CardDef(
        "tesouraria_caixa_livre", "Tesouraria", "Caixa Livre", "kpi",
        "Saldo final livre diário consolidado (BB + CEF + Caixinha) na última posição da Tesouraria.",
        _kpi_tesouraria_caixa_livre,
    ),
    CardDef(
        "tesouraria_caixa_total", "Tesouraria", "Caixa Total", "kpi",
        "Disponibilidade consolidada diária: Caixa Livre + A Receber PagBank + A Receber Outros.",
        _kpi_tesouraria_caixa_total,
    ),
    CardDef(
        "tesouraria_dias_negativo", "Tesouraria", "Dias até o Negativo", "kpi",
        "Dias corridos até o primeiro dia previsto com Saldo Livre abaixo de R$ 0,00 (com data e valor previsto).",
        _kpi_tesouraria_dias_negativo,
    ),
    # --- Catálogo opcional expandido ---
    CardDef(
        "tesouraria_pagbank_receber", "Tesouraria", "A Receber PagBank", "kpi",
        "Previsto líquido de recebíveis PagBank na última posição da Tesouraria.",
        _kpi_tesouraria_pagbank,
    ),
    CardDef(
        "projecao_venda_mes", "Competência", "Projeção de Fechamento do Mês", "kpi",
        "Estimativa linear de fechamento do mês: ritmo Venda/DU × DU totais do mês cheio.",
        _kpi_projecao_venda_mes,
    ),
    CardDef(
        "margem_bruta_pct", "Competência", "Margem Bruta (%)", "kpi",
        "Quanto da venda sobra como margem bruta. Margem Bruta Total ÷ Venda Total × 100.",
        _kpi_pct_margem,
    ),
    CardDef(
        "cmv_pct", "Competência", "CMV (%)", "kpi",
        "Peso do custo das mercadorias sobre a venda: CMV Total ÷ Venda Total × 100.",
        _kpi_cmv_pct,
    ),
    CardDef(
        "pessoal_pct_fat", "Tesouraria", "Pessoal (% do Fat.)", "kpi",
        "Gasto com Pessoal (critério 1A: DESPESAS_PESSOAL + ENCARGOS_PESSOAL) dividido pelo faturamento do mês.",
        _kpi_pessoal_pct_fat,
    ),
    CardDef(
        "tesouraria_dividas_totais", "Tesouraria", "Dívidas Totais", "kpi",
        "Total consolidado de dívidas financeiras em aberto no último fechamento da aba Saldos.",
        _kpi_tesouraria_dividas_totais,
    ),
    CardDef(
        "tesouraria_ciclo_financeiro", "Tesouraria", "Ciclo Financeiro (dias)", "kpi",
        "Dias de capital financiado pela operação: Prazo Médio de Estoque + Recebimento − Pagamento.",
        _kpi_tesouraria_ciclo_financeiro,
    ),
    CardDef(
        "markup_total", "Competência", "Markup", "kpi",
        "Multiplicador preço sobre custo da seleção. Venda Total ÷ CMV Total (quanto maior, melhor).",
        _kpi_markup,
    ),
    CardDef(
        "desconto_total", "Competência", "Desconto Total", "kpi",
        "Descontos concedidos no período filtrado. Soma da coluna Desconto Total do FCERTA.",
        _kpi_desconto,
    ),
    CardDef(
        "pct_desconto", "Competência", "% Desconto", "kpi",
        "Peso dos descontos sobre a venda cheia. Desconto ÷ (Venda Total + Desconto) × 100.",
        _kpi_pct_desconto,
    ),
    CardDef(
        "venda_revenda", "Competência", "Venda Revenda", "kpi",
        "Venda de produtos de prateleira/revenda. Soma de Venda Revenda no filtro atual.",
        _kpi_venda_rev,
    ),
    CardDef(
        "venda_requisicao", "Competência", "Venda Requisição", "kpi",
        "Venda de manipulação/requisição. Soma de Venda Requisição no filtro atual.",
        _kpi_venda_req,
    ),
    CardDef(
        "du_mes", "Competência", "DU mês cheio", "kpi",
        "Total de dias úteis comerciais ponderados do mês corrente (1º ao último dia). "
        "Seg–sex 1,0; sáb 0,2; domingo/feriado 0,0.",
        _kpi_du_mes,
    ),
    CardDef(
        "dre_ebitda_ytd", "DRE", "EBITDA DRE (YTD)", "kpi",
        "EBITDA acumulado no ano na visão Gerencial da Contabilidade (inclui PDF preliminar quando aplicável).",
        _kpi_dre_ebitda_ytd,
    ),
    CardDef(
        "dre_resultado_liquido_ytd", "DRE", "Res. Líquido DRE (YTD)", "kpi",
        "Resultado líquido acumulado no ano na visão Gerencial da Contabilidade.",
        _kpi_dre_resultado_liquido_ytd,
    ),
    CardDef(
        "dre_ebitda_ultimo_mes", "DRE", "EBITDA DRE (Últ. Mês)", "kpi",
        "EBITDA do último mês carregado na visão Gerencial da Contabilidade (indica se XLSX ou PDF preliminar).",
        _kpi_dre_ebitda_ultimo_mes,
    ),
    CardDef(
        "caixa_receita", "Caixa", "Receita Caixa (Op.)", "kpi",
        "Entradas operacionais de caixa no mês (Conta Azul). "
        "Exclui empréstimos, rendimentos financeiros e transferências internas.",
        lambda c: _kpi_caixa_op(c, "receitas_op"),
    ),
    CardDef(
        "caixa_despesas", "Caixa", "Despesas Caixa (Op.)", "kpi",
        "Saídas operacionais de caixa no mês (Conta Azul). "
        "Exclui financeiras, juros, IR/CSLL, empréstimos, retiradas e transferências.",
        lambda c: _kpi_caixa_op(c, "despesas_op"),
    ),
    CardDef(
        "caixa_saldo", "Caixa", "Saldo Líquido Caixa", "kpi",
        "Resultado líquido total de caixa do mês (ex-transferências): EBITDA Caixa + Abaixo do EBITDA / Não Op.",
        lambda c: _kpi_caixa_op(c, "saldo_liquido"),
    ),
    CardDef(
        "check1_erros", "Auditoria", "Erros CHECK1", "kpi",
        "Lojas com inconsistência CMV de revenda. Conta filiais em que CMV Revenda > Venda Revenda.",
        lambda c: _kpi_check(c, "CHECK1"),
    ),
    CardDef(
        "check2_erros", "Auditoria", "Erros CHECK2", "kpi",
        "Lojas com inconsistência CMV de requisição. Conta filiais em que CMV Requisição > Venda Requisição.",
        lambda c: _kpi_check(c, "CHECK2"),
    ),
    CardDef(
        "deducoes_ana", "Auditoria", "Deduções CMV ANA", "kpi",
        "Ajustes automáticos de CMV aplicados na carga. Soma de Deducao CMV ANA no período.",
        _kpi_deducoes,
    ),
    # --- Widgets ---
    CardDef(
        "calendario_du", "Widgets", "Calendário comercial", "widget",
        "Mapa interativo do mês com navegação para meses anteriores e futuros, peso DU e feriados.",
        None,
        render_calendario_comercial,
    ),
    CardDef(
        "trend_venda", "Widgets", "Tendência de Venda", "widget",
        "Evolução recente da venda mensal da seleção. Escala focada e rótulos compactos.",
        None,
        lambda c: _render_trend(c, "Venda Total", "Tendência — Venda", "line", show_omit_toggle=True),
    ),
    CardDef(
        "trend_margem", "Widgets", "Tendência de Margem", "widget",
        "Evolução recente da margem bruta mensal. Últimos meses cheios agregados por Mês/Ano.",
        None,
        lambda c: _render_trend(c, "Margem Bruta Total", "Tendência — Margem", "bar", show_omit_toggle=False),
    ),
    CardDef(
        "ranking_delta_venda", "Widgets", "Ranking Δ Venda", "widget",
        "Quem ganhou ou perdeu venda vs o período de comparação. Diferença de Venda Total por loja (atual − anterior).",
        None,
        lambda c: _render_ranking(c, "Venda Total", "Ranking Δ Venda por loja"),
    ),
    CardDef(
        "ranking_delta_margem", "Widgets", "Ranking Δ Margem", "widget",
        "Quem ganhou ou perdeu margem vs o período de comparação. Diferença de Margem Bruta por loja (atual − anterior).",
        None,
        lambda c: _render_ranking(c, "Margem Bruta Total", "Ranking Δ Margem por loja"),
    ),
    CardDef(
        "alertas_check", "Widgets", "Alertas CHECK", "widget",
        "Faixa compacta de integridade FCerta (CHECK1/CHECK2) no período atual.",
        None,
        _render_alertas,
    ),
]

CATALOG_BY_ID: Dict[str, CardDef] = {c.id: c for c in CATALOG}
# Alias de retrocompatibilidade para layouts antigos
CATALOG_BY_ID["pct_margem"] = CATALOG_BY_ID["margem_bruta_pct"]


def list_kpis() -> List[CardDef]:
    return [c for c in CATALOG if c.tipo == "kpi"]


def list_widgets() -> List[CardDef]:
    return [c for c in CATALOG if c.tipo == "widget"]


def render_kpi_card(card: CardDef, ctx: HubCtx) -> None:
    if not card.compute:
        return
    data = card.compute(ctx)
    eh_escopo_rede = (
        card.grupo in ("Caixa", "Tesouraria", "DRE")
        and bool(ctx.loja_selecionada)
        and ctx.loja_selecionada != "Toda a Rede"
    )
    titulo = f"{card.titulo} · Rede" if eh_escopo_rede else card.titulo
    delta = data.get("delta")
    delta_dir = data.get("dir", "flat")
    subtitle = data.get("subtitle")
    if eh_escopo_rede and not delta:
        delta = "Escopo: Rede"
        delta_dir = "flat"
    try:
        kpi_card(
            titulo,
            data.get("value", "—"),
            delta=delta,
            tip=card.tip,
            delta_dir=delta_dir,
            subtitle=subtitle,
        )
    except TypeError:
        kpi_card(
            titulo,
            data.get("value", "—"),
            delta=delta,
            tip=card.tip,
            delta_dir=delta_dir,
        )


def render_widget(card: CardDef, ctx: HubCtx) -> None:
    if not card.render:
        return
    if card.id == "alertas_check":
        card.render(ctx)
        return
    with ef_card():
        card.render(ctx)
