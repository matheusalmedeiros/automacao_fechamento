"""Catálogo de cards do Hub Executivo (KPIs + widgets)."""
from __future__ import annotations

from calendar import monthcalendar
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable, Dict, List, Optional

import pandas as pd
import plotly.express as px
import streamlit as st

from src.utils import (
    apurar_calendario_comercial,
    feriados_comerciais,
    nome_feriado_comercial,
    peso_comercial_dia,
)
from src.config import LOJAS_OCULTAS_GRAFICOS
from src.forecast_baseline import _eh_ultimo_dia_mes, dias_uteis_mes_cheio
from ui.caixa_metrics import totais_operacionais_mes
from ui.components import ef_card, kpi_card, tooltip_icon, tooltip_label
from ui.pages.tesouraria import fmt_data_br, fmt_delta_diario, fmt_moeda_tesouraria
from ui.theme import ACCENT, CHART_LINE, DANGER, mapa_cores_status, aplicar_tema_plotly, estilo_linha_stenix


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


def _mes_ano(ctx: HubCtx) -> str:
    if not ctx.df_atual.empty and "Mês/Ano" in ctx.df_atual.columns:
        return str(ctx.df_atual["Mês/Ano"].iloc[0])
    return ""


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


# ----- KPI compute -----

def _kpi_venda(ctx: HubCtx) -> Dict[str, Any]:
    at, ant = _sum(ctx.df_atual, "Venda Total"), _sum(ctx.df_ant, "Venda Total")
    return {"value": ctx.fmt_br(at, precision=2), "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None, "dir": _delta_dir(at, ant)}


def _kpi_margem(ctx: HubCtx) -> Dict[str, Any]:
    at, ant = _sum(ctx.df_atual, "Margem Bruta Total"), _sum(ctx.df_ant, "Margem Bruta Total")
    return {"value": ctx.fmt_br(at, precision=2), "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None, "dir": _delta_dir(at, ant)}


def _kpi_cmv(ctx: HubCtx) -> Dict[str, Any]:
    at, ant = _sum(ctx.df_atual, "CMV Total"), _sum(ctx.df_ant, "CMV Total")
    return {"value": ctx.fmt_br(at, precision=2), "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None, "dir": _delta_dir(at, ant)}


def _kpi_venda_du(ctx: HubCtx) -> Dict[str, Any]:
    du = _max(ctx.df_atual, "Qtde Dias Uteis")
    du_ant = _max(ctx.df_ant, "Qtde Dias Uteis")
    at = _sum(ctx.df_atual, "Venda Total") / du if du > 0 else 0.0
    ant = _sum(ctx.df_ant, "Venda Total") / du_ant if du_ant > 0 else 0.0
    return {"value": ctx.fmt_br(at, precision=2), "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None, "dir": _delta_dir(at, ant)}


def _kpi_pct_margem(ctx: HubCtx) -> Dict[str, Any]:
    v, m = _sum(ctx.df_atual, "Venda Total"), _sum(ctx.df_atual, "Margem Bruta Total")
    va, ma = _sum(ctx.df_ant, "Venda Total"), _sum(ctx.df_ant, "Margem Bruta Total")
    at = (m / v * 100) if v else 0.0
    ant = (ma / va * 100) if va else 0.0
    return {
        "value": f"{at:,.1f}%".replace(".", ","),
        "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None,
        "dir": _delta_dir(at, ant),
    }


def _kpi_markup(ctx: HubCtx) -> Dict[str, Any]:
    # Markup Total na base é por loja; média ponderada aproximada: venda/cmv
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
    return {"value": ctx.fmt_br(at, precision=2), "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None, "dir": _delta_dir(at, ant)}


def _kpi_pct_desconto(ctx: HubCtx) -> Dict[str, Any]:
    v, d = _sum(ctx.df_atual, "Venda Total"), _sum(ctx.df_atual, "Desconto Total")
    va, da = _sum(ctx.df_ant, "Venda Total"), _sum(ctx.df_ant, "Desconto Total")
    base = v + d
    base_a = va + da
    at = (d / base * 100) if base else 0.0
    ant = (da / base_a * 100) if base_a else 0.0
    return {
        "value": f"{at:,.1f}%".replace(".", ","),
        "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None,
        "dir": _delta_dir(at, ant),
    }


def _kpi_venda_rev(ctx: HubCtx) -> Dict[str, Any]:
    at, ant = _sum(ctx.df_atual, "Venda Revenda"), _sum(ctx.df_ant, "Venda Revenda")
    return {"value": ctx.fmt_br(at, precision=2), "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None, "dir": _delta_dir(at, ant)}


def _kpi_venda_req(ctx: HubCtx) -> Dict[str, Any]:
    at, ant = _sum(ctx.df_atual, "Venda Requisição"), _sum(ctx.df_ant, "Venda Requisição")
    return {"value": ctx.fmt_br(at, precision=2), "delta": ctx.calcular_variacao(at, ant) if not ctx.df_ant.empty else None, "dir": _delta_dir(at, ant)}


def _kpi_caixa_op(ctx: HubCtx, chave: str) -> Dict[str, Any]:
    mes = _mes_ano(ctx)
    if not mes or ctx.df_caixa is None or ctx.df_caixa.empty:
        return {"value": "—", "delta": None, "dir": "flat"}
    if mes not in ctx.df_caixa["Mês/Ano"].astype(str).values:
        return {"value": "—", "delta": None, "dir": "flat"}
    info = totais_operacionais_mes(ctx.df_caixa, mes)
    val = float(info.get(chave, 0.0))
    direction = "flat"
    if chave in ("ebitda_caixa", "saldo_liquido"):
        direction = "up" if val > 0.01 else ("down" if val < -0.01 else "flat")
    return {"value": ctx.fmt_br(val, precision=2), "delta": None, "dir": direction}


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
    """Dias úteis comerciais ponderados do mês cheio do período selecionado."""
    if ctx.df_atual.empty or "Data Fim DT" not in ctx.df_atual.columns:
        return {"value": "—", "delta": None, "dir": "flat"}
    dt = ctx.df_atual["Data Fim DT"].dropna()
    if dt.empty:
        return {"value": "—", "delta": None, "dir": "flat"}
    du = dias_uteis_mes_cheio(dt.iloc[0])
    return {"value": f"{du:.1f}".replace(".", ","), "delta": None, "dir": "flat"}


def _kpi_tesouraria_caixa_livre(ctx: HubCtx) -> Dict[str, Any]:
    pos = ctx.tesouraria_posicao or {}
    if not pos.get("dia_ref") or pos.get("caixa_livre") is None:
        return {"value": "—", "delta": None, "dir": "flat"}
    delta_txt, direcao = fmt_delta_diario(pos.get("caixa_livre_delta_pct"))
    return {
        "value": fmt_moeda_tesouraria(pos.get("caixa_livre")),
        "delta": delta_txt,
        "dir": direcao,
    }


def _kpi_tesouraria_pagbank(ctx: HubCtx) -> Dict[str, Any]:
    pos = ctx.tesouraria_posicao or {}
    if not pos.get("dia_ref") or pos.get("pagbank_a_receber") is None:
        return {"value": "—", "delta": None, "dir": "flat"}
    delta_txt, direcao = fmt_delta_diario(pos.get("pagbank_delta_pct"))
    return {
        "value": fmt_moeda_tesouraria(pos.get("pagbank_a_receber")),
        "delta": delta_txt,
        "dir": direcao,
    }


def _kpi_tesouraria_dias_negativo(ctx: HubCtx) -> Dict[str, Any]:
    pos = ctx.tesouraria_posicao or {}
    if not pos.get("dia_ref"):
        return {"value": "—", "delta": None, "dir": "flat"}
    dias = pos.get("dias_ate_negativo")
    prox = pos.get("proximo_dia_negativo")
    if dias is None:
        return {"value": "Sem previsão negativa", "delta": "Horizonte positivo", "dir": "up"}
    valor_txt = "Hoje (0 dias)" if int(dias) == 0 else f"{int(dias)} dias"
    sub = (
        f"{fmt_data_br(prox.get('data'))} · {fmt_moeda_tesouraria(prox.get('valor'))}"
        if prox
        else None
    )
    return {
        "value": valor_txt,
        "delta": sub,
        "dir": "down" if int(dias) <= 7 else "flat",
    }


# ----- Widgets -----

def _render_calendario_du(ctx: HubCtx) -> None:
    import html as html_mod

    df = ctx.df_atual
    if df.empty or "Data inicial" not in df.columns:
        st.markdown("#### Calendário comercial")
        st.info("Sem datas para montar o calendário comercial.")
        return

    dt_ini = pd.to_datetime(df["Data inicial"].iloc[0], dayfirst=True, errors="coerce")
    dt_fim = pd.to_datetime(df["Data Fim"].iloc[0], dayfirst=True, errors="coerce")
    if pd.isna(dt_ini) or pd.isna(dt_fim):
        st.markdown("#### Calendário comercial")
        st.info("Datas do período inválidas.")
        return

    d0, d1 = dt_ini.date(), dt_fim.date()
    du = _max(df, "Qtde Dias Uteis")
    if du <= 0:
        du = apurar_calendario_comercial(d0, d1)
    # Mês cheio (1º → último dia), mesmo com fechamento parcial / dias ainda fora do período
    du_mes = dias_uteis_mes_cheio(d1)
    venda = _sum(df, "Venda Total")
    vdu = venda / du if du > 0 else 0.0

    tip_du_mes = (
        "Total de dias úteis comerciais do mês "
        f"({d1.strftime('%m/%Y')}), do dia 1 ao último dia — "
        "inclui dias ainda fora do período de fechamento. "
        "Seg–sex 1,0; sáb 0,2; domingo/feriado 0,0."
    )
    tip_du = (
        "Soma dos pesos comerciais do intervalo filtrado. "
        "Seg–sex 1,0; sáb 0,2; domingo/feriado 0,0."
    )
    tip_vdu = (
        "Ritmo de venda no período. "
        "Venda Total ÷ DU ponderados."
    )
    du_txt = str(round(du, 1)).replace(".", ",")
    du_mes_txt = str(round(du_mes, 1)).replace(".", ",")
    vdu_txt = ctx.fmt_br(vdu, precision=2)

    st.markdown("#### Calendário comercial")
    tip_html = tooltip_icon(tip_du_mes)
    st.markdown(
        f"<div class='ef-cal-du-badge'>"
        f"<span class='ef-cal-du-label'>DU mês {d1.strftime('%m/%Y')} {tip_html}</span>"
        f"<span class='ef-cal-du-value'>{du_mes_txt}</span>"
        f"</div>",
        unsafe_allow_html=True,
    )
    st.markdown(
        f"<div class='ef-cal-hint'>"
        f"{tooltip_label('Peso DU por dia', 'Mostra quanto cada dia conta no calendário comercial. Seg–sex 1,0; sábado 0,2; domingo/feriado 0,0 — passe o mouse no ponto âmbar para o nome do feriado.')}</div>",
        unsafe_allow_html=True,
    )
    st.markdown(
        f"<div class='ef-cal-meta'>"
        f"<b>Período:</b> {d0.strftime('%d/%m/%Y')} → {d1.strftime('%d/%m/%Y')} · "
        f"{tooltip_label('DU período', tip_du)}: <b>{du_txt}</b> · "
        f"{tooltip_label('Venda/DU', tip_vdu)}: <b>{vdu_txt}</b>"
        f"</div>",
        unsafe_allow_html=True,
    )

    year, month = d1.year, d1.month
    feriados = feriados_comerciais([year])
    weeks = monthcalendar(year, month)
    headers = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
    cells = [f'<div class="ef-cal-cell header">{h}</div>' for h in headers]

    for week in weeks:
        for i, day in enumerate(week):
            if day == 0:
                cells.append('<div class="ef-cal-cell empty"></div>')
                continue
            cur = date(year, month, day)
            peso = peso_comercial_dia(cur, feriados)
            peso_txt = f"{peso:.1f}".replace(".", ",")
            in_range = d0 <= cur <= d1
            nome_fer = nome_feriado_comercial(cur)
            eh_feriado = nome_fer is not None

            cls = "ef-cal-cell"
            if eh_feriado:
                cls += " holiday"
            if in_range:
                cls += " in-range"
            else:
                cls += " out-range"
            if i >= 5 and not in_range and not eh_feriado:
                cls += " weekend"

            title_attr = ""
            dot = ""
            if eh_feriado:
                safe_nome = html_mod.escape(nome_fer, quote=True)
                title_attr = f' title="{safe_nome}" data-feriado="{safe_nome}"'
                dot = '<span class="ef-cal-holiday-dot" aria-hidden="true"></span>'

            cells.append(
                f'<div class="{cls}"{title_attr}>'
                f"{dot}"
                f'<span class="ef-cal-day">{day}</span>'
                f'<span class="ef-cal-peso">{peso_txt}</span>'
                f"</div>"
            )

    st.markdown(f'<div class="ef-cal-grid">{"".join(cells)}</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="ef-cal-legend">'
        "1,0 útil · 0,2 sábado · 0,0 domingo · "
        "<strong>feriado</strong> (ponto âmbar — passe o mouse para o nome)"
        "</div>",
        unsafe_allow_html=True,
    )


def _render_trend(ctx: HubCtx, col: str, titulo: str, kind: str = "line", show_omit_toggle: bool = False) -> None:
    st.markdown(f"#### {titulo}")
    df_agg = _hist_mensal(ctx)
    eh_parcial = len(df_agg) > 1 and ultimo_mes_eh_parcial(df_agg)
    if "hub_omit_ultimo_mes" not in st.session_state:
        st.session_state["hub_omit_ultimo_mes"] = eh_parcial

    if show_omit_toggle:
        st.toggle(
            "Omitir último mês da tendência",
            key="hub_omit_ultimo_mes",
            help="Ativado automaticamente quando o mês mais recente ainda está aberto (corte parcial).",
        )
        if eh_parcial and st.session_state.get("hub_omit_ultimo_mes"):
            st.caption("Mês mais recente ainda aberto — omitido automaticamente das tendências de Venda e Margem.")
        else:
            st.caption("Quando ativo, remove o último ponto das tendências de Venda e Margem.")

    if df_agg.empty or len(df_agg) < 1:
        st.info("Sem histórico para tendência.")
        return
    df_agg = df_agg.tail(8).copy()
    if st.session_state.get("hub_omit_ultimo_mes") and len(df_agg) > 1:
        df_agg = df_agg.iloc[:-1]
    df_agg["Mês"] = df_agg["Data Fim DT"].dt.strftime("%m/%Y")
    if kind == "bar":
        fig = px.bar(df_agg, x="Mês", y=col, color_discrete_sequence=[ACCENT])
    else:
        fig = px.line(
            df_agg,
            x="Mês",
            y=col,
            markers=True,
            color_discrete_sequence=[CHART_LINE],
        )
        estilo_linha_stenix(fig)
    aplicar_tema_plotly(fig)
    st.plotly_chart(fig, use_container_width=True)


def _render_ranking(ctx: HubCtx, col: str, titulo: str) -> None:
    st.markdown(f"#### {titulo}")
    m = _ranking_delta(ctx, col)
    if m.empty:
        st.info("Selecione um período comparativo para o ranking.")
        return
    m = m.copy()
    m["Status"] = m["Delta"].apply(lambda x: "Queda" if x < 0 else "Crescimento")

    def _fmt_delta(x: float) -> str:
        txt = ctx.fmt_br(x, precision=0)
        if x > 0 and txt and not txt.startswith("+"):
            return f"+{txt}"
        return txt

    min_v = float(m["Delta"].min())
    max_v = float(m["Delta"].max())
    span = max(abs(min_v), abs(max_v), 1.0)
    x_min = min(0.0, min_v) - span * 0.32
    x_max = max(0.0, max_v) + span * 0.32

    fig = px.bar(
        m,
        y="Nome da Loja",
        x="Delta",
        orientation="h",
        color="Status",
        color_discrete_map=mapa_cores_status(),
        text=m["Delta"].apply(_fmt_delta),
    )
    fig.update_traces(textposition="outside", cliponaxis=False)
    fig.update_xaxes(range=[x_min, x_max])
    fig.update_yaxes(automargin=True, title="")
    fig.update_layout(margin=dict(l=130, r=90, t=30, b=40))
    aplicar_tema_plotly(fig)
    st.plotly_chart(fig, use_container_width=True)


def _render_alertas(ctx: HubCtx) -> None:
    st.markdown("#### Alertas CHECK1 / CHECK2")
    if ctx.df_atual.empty:
        st.info("Sem dados do período.")
        return
    cols = [c for c in ["Nome da Loja", "CHECK1", "CHECK2", "Venda Total", "CMV Total"] if c in ctx.df_atual.columns]
    mask = pd.Series(False, index=ctx.df_atual.index)
    if "CHECK1" in ctx.df_atual.columns:
        mask = mask | (ctx.df_atual["CHECK1"] == "ERRO")
    if "CHECK2" in ctx.df_atual.columns:
        mask = mask | (ctx.df_atual["CHECK2"] == "ERRO")
    err = ctx.df_atual[mask]
    if err.empty:
        st.markdown(
            "<div class='ef-check-ok'>Nenhum erro CHECK1/CHECK2 no período.</div>",
            unsafe_allow_html=True,
        )
        return
    st.dataframe(err[cols], use_container_width=True, hide_index=True)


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
    CardDef(
        "venda_total", "Competência", "Venda Total", "kpi",
        "Faturamento de competência da seleção (loja e período). Soma da coluna Venda Total do FCERTA.",
        _kpi_venda,
    ),
    CardDef(
        "venda_du", "Competência", "Venda/DU", "kpi",
        "Ritmo de venda por dia útil do período. Venda Total ÷ DU ponderados (seg–sex 1,0; sáb 0,2; domingo/feriado 0,0).",
        _kpi_venda_du,
    ),
    CardDef(
        "margem_bruta", "Competência", "Margem Bruta", "kpi",
        "Resultado bruto após CMV no regime de competência. Soma da Margem Bruta Total do período filtrado.",
        _kpi_margem,
    ),
    CardDef(
        "pct_margem", "Competência", "% Margem", "kpi",
        "Quanto da venda sobra como margem bruta. Margem Bruta Total ÷ Venda Total × 100.",
        _kpi_pct_margem,
    ),
    CardDef(
        "cmv_total", "Competência", "CMV Total", "kpi",
        "Custo das mercadorias do período. CMV Revenda + CMV Requisição Final (após deduções ANA).",
        _kpi_cmv,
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
        "ebitda_caixa", "Caixa", "EBITDA Caixa (Operacional)", "kpi",
        "Resultado operacional de caixa no mês (Entradas Op. − Saídas Op., Conta Azul). "
        "Exclui financeiras, juros, IR/CSLL, empréstimos, retiradas e transferências.",
        lambda c: _kpi_caixa_op(c, "ebitda_caixa"),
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
    CardDef(
        "du_mes", "Competência", "DU mês cheio", "kpi",
        "Total de dias úteis comerciais ponderados do mês corrente (1º ao último dia). "
        "Seg–sex 1,0; sáb 0,2; domingo/feriado 0,0.",
        _kpi_du_mes,
    ),
    CardDef(
        "tesouraria_caixa_livre", "Tesouraria", "Caixa Livre", "kpi",
        "Saldo final livre diário consolidado (BB + CEF + Caixinha) na última posição da Tesouraria.",
        _kpi_tesouraria_caixa_livre,
    ),
    CardDef(
        "tesouraria_pagbank_receber", "Tesouraria", "A Receber PagBank", "kpi",
        "Previsto líquido PagBank (Agenda PagSeguro Lojas — 213 dias) na última posição da Tesouraria.",
        _kpi_tesouraria_pagbank,
    ),
    CardDef(
        "tesouraria_dias_negativo", "Tesouraria", "Dias até o Negativo", "kpi",
        "Dias corridos até o primeiro dia previsto com Saldo Livre abaixo de R$ 0,00 (com data e valor previsto).",
        _kpi_tesouraria_dias_negativo,
    ),
    CardDef(
        "calendario_du", "Widgets", "Calendário comercial", "widget",
        "Mapa do mês com peso de cada dia útil e feriados. Seg–sex 1,0; sáb 0,2; domingo/feriado 0,0 — hover no feriado mostra o nome.",
        None,
        _render_calendario_du,
    ),
    CardDef(
        "trend_venda", "Widgets", "Tendência de Venda", "widget",
        "Evolução recente da venda mensal da seleção. Últimos meses cheios agregados por Mês/Ano.",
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
        "Lista rápida de lojas com erro estrutural de CMV. Filtra CHECK1 ou CHECK2 = ERRO no período atual.",
        None,
        _render_alertas,
    ),
]

CATALOG_BY_ID: Dict[str, CardDef] = {c.id: c for c in CATALOG}


def list_kpis() -> List[CardDef]:
    return [c for c in CATALOG if c.tipo == "kpi"]


def list_widgets() -> List[CardDef]:
    return [c for c in CATALOG if c.tipo == "widget"]


def render_kpi_card(card: CardDef, ctx: HubCtx) -> None:
    if not card.compute:
        return
    data = card.compute(ctx)
    eh_caixa_filial = (
        card.grupo == "Caixa"
        and bool(ctx.loja_selecionada)
        and ctx.loja_selecionada != "Toda a Rede"
    )
    titulo = f"{card.titulo} · Rede" if eh_caixa_filial else card.titulo
    delta = data.get("delta")
    delta_dir = data.get("dir", "flat")
    if eh_caixa_filial and not delta:
        delta = "Escopo: Rede"
        delta_dir = "flat"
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
    with ef_card():
        card.render(ctx)
