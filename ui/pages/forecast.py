"""Módulo C — Simulador / Forecast DRE calibrado com DRE Gerencial, Lucro Real e Ponto de Equilíbrio."""
from __future__ import annotations

import html
from typing import Any, Callable, Dict, List, Optional, Tuple

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from dateutil.relativedelta import relativedelta
from scipy.stats import linregress

from src.database import carregar_lancamentos_caixa, listar_meses_caixa
from src.forecast_baseline import (
    CAT_CMV_IND,
    CAT_CSP_MANI,
    CAT_DESP_FIN,
    CAT_EMPRESTIMOS,
    CAT_IR_CSLL,
    CAT_JUROS,
    CAT_REC_FIN,
    CAT_RETIRADAS,
    CAT_ROB,
    DEFAULT_ALIQUOTA_IR_CSLL_LUCRO_REAL,
    DEFAULT_META_MARGEM_LIQUIDA,
    DEFAULT_PCT_VARIAVEIS,
    GRUPOS_FIXOS_DRE_FORECAST,
    GRUPOS_VARIAVEIS_DRE_FORECAST,
    LINHAS_FIXAS,
    LINHAS_VARIAVEIS,
    _eh_ultimo_dia_mes,
    baseline_trimestre_caixa,
    calcular_ponto_equilibrio,
    dias_uteis_mes_cheio,
    media_mensal_trimestre,
    meses_caixa_trimestre_fechado,
    pct_sobre_rob,
    projetar_dre_forecast,
    recebimento_manipulacao_revenda,
    totais_cmv_trimestre_fechado,
)
from ui.components import _esc_md, ef_card, kpi_card, section_header, tooltip_label
from ui.export_excel import download_excel_button
from ui.pages.tesouraria import fmt_moeda_compacta, fmt_moeda_tesouraria
from ui.theme import (
    ACCENT,
    CHART_LABEL_DARK,
    CHART_LABEL_LIGHT,
    DANGER,
    DELTA_NEG_DARK,
    FOREST,
    MINT,
    MINT_BRIGHT,
    MUTED,
    MUTED_DARK,
    _theme_type,
    aplicar_tema_plotly,
)

TIP_ROB = (
    "Receita operacional bruta projetada para o mês cheio. "
    "Ritmo FCerta por dia útil multiplicado pelos DU totais do mês, "
    "com ajuste opcional pelo fator histórico ROB / FCerta dos mesmos 3 meses."
)
TIP_PAINEL = (
    "Por padrão usa a DRE Gerencial (Competência, últimos 3 meses XLSX fechados) "
    "com CMV FCerta, Depreciação real, Provisões e IRPJ/CSLL no Lucro Real (34% sobre LAIR positivo). "
    "O modo Fluxo de Caixa (Conta Azul) continua disponível a 1 clique."
)

FONTE_DRE = "DRE Gerencial (Competência)"
FONTE_CAIXA = "Fluxo de Caixa (Conta Azul)"

SUBTOTAIS = {
    "Receita Operacional Bruta",
    "Gasto variável",
    "Margem de contribuição",
    "Gasto fixo",
    "EBITDA",
    "Lucro Líquido",
}


def _delta_dir(delta_str: str) -> str:
    if delta_str.startswith("+"):
        return "up"
    if delta_str.startswith("-"):
        return "down"
    return "flat"


def _safe_sum(df: Optional[pd.DataFrame], col: str) -> float:
    if df is None or df.empty or col not in df.columns:
        return 0.0
    return float(pd.to_numeric(df[col], errors="coerce").fillna(0).sum())


def _safe_max(df: Optional[pd.DataFrame], col: str) -> float:
    if df is None or df.empty or col not in df.columns:
        return 0.0
    series = pd.to_numeric(df[col], errors="coerce").dropna()
    return float(series.max()) if not series.empty else 0.0


def _faturamento(df: Optional[pd.DataFrame]) -> float:
    if df is None or df.empty:
        return 0.0
    return (
        _safe_sum(df, "Venda Revenda")
        + _safe_sum(df, "Venda Requisição")
        - _safe_sum(df, "DESC VER")
        - _safe_sum(df, "DESC REQ")
    )


def _pct_fmt(val: float | None, *, casas: int = 1, com_sinal: bool = False) -> str:
    if val is None or pd.isna(val):
        return "—"
    v = float(val)
    neg = v < -1e-9
    txt = f"{abs(v):,.{casas}f}%".replace(",", "X").replace(".", ",").replace("X", ".")
    if neg:
        return f"-{txt}"
    if com_sinal and v > 1e-9:
        return f"+{txt}"
    return txt


def _fmt_du(val: float | None, casas: int = 1) -> str:
    if val is None or pd.isna(val):
        return "—"
    return f"{float(val):.{casas}f}".replace(".", ",")


def _rotulo_meses(meses: List[str]) -> str:
    if not meses:
        return "nenhum mês fechado"
    if len(meses) == 1:
        return meses[0]
    return ", ".join(meses[:-1]) + " e " + meses[-1]


def simulador_dre_permitido(loja_selecionada: str) -> bool:
    """Simulador DRE usa base consolidada (Rede) e só pode rodar para Toda a Rede."""
    loja = str(loja_selecionada or "").strip()
    return not loja or loja == "Toda a Rede"


def ultimo_mes_forecast_parcial(df_agrupado_mes: pd.DataFrame) -> bool:
    """Retorna True se o último mês da série de meses oficiais ainda está em andamento."""
    if df_agrupado_mes is None or df_agrupado_mes.empty or "Data Fim DT" not in df_agrupado_mes.columns:
        return False
    dt_last = pd.to_datetime(df_agrupado_mes["Data Fim DT"].iloc[-1], errors="coerce")
    if pd.isna(dt_last):
        return False
    return not _eh_ultimo_dia_mes(dt_last)


def calcular_defaults_financeiros_baseline(baseline: Dict[str, float]) -> Dict[str, float]:
    """Extrai defaults do baseline Conta Azul preservando o sinal real (sem distorção por abs())."""
    rec_fin_default = media_mensal_trimestre(baseline, CAT_REC_FIN)
    desp_fin_media = media_mensal_trimestre(baseline, CAT_DESP_FIN)
    desp_fin_default = abs(desp_fin_media) if desp_fin_media < 0 else 0.0
    p_juros_default = pct_sobre_rob(baseline, CAT_JUROS, 1.5, somente_despesa=True)
    p_ir_default = pct_sobre_rob(baseline, CAT_IR_CSLL, 4.0, somente_despesa=True) if CAT_IR_CSLL in baseline else 4.0
    return {
        "rec_fin": rec_fin_default,
        "desp_fin": desp_fin_default,
        "p_juros": p_juros_default,
        "p_ir": p_ir_default,
    }


def _render_comparativo(
    df_ant: Optional[pd.DataFrame],
    df_atual: pd.DataFrame,
    periodo_anterior: str,
    periodo_selecionado: str,
    fmt_br: Callable,
    calcular_variacao_fn: Optional[Callable],
) -> None:
    """Bloco Comparativo: Dias Úteis, Faturamento, CMV Req/Rev — anterior vs atual."""
    with ef_card():
        st.subheader("Comparativo (período base × comparação)")
        st.caption(
            f"Mesmos números do Resumo da sidebar + Dias Úteis. "
            f"**Atual:** {periodo_selecionado or '—'} · **Anterior:** {periodo_anterior or '—'}."
        )

        du_atual = _safe_max(df_atual, "Qtde Dias Uteis")
        fat_atual = _safe_sum(df_atual, "Venda Total")
        cmv_req_atual = _safe_sum(df_atual, "CMV Requisicao Final")
        cmv_rev_atual = _safe_sum(df_atual, "CMV Revenda")

        tem_ant = df_ant is not None and not df_ant.empty
        du_ant = _safe_max(df_ant, "Qtde Dias Uteis") if tem_ant else None
        fat_ant = _safe_sum(df_ant, "Venda Total") if tem_ant else None
        cmv_req_ant = _safe_sum(df_ant, "CMV Requisicao Final") if tem_ant else None
        cmv_rev_ant = _safe_sum(df_ant, "CMV Revenda") if tem_ant else None

        def _kpi(label: str, atual: float, ant: Optional[float], tip: str, is_du: bool = False) -> None:
            valor = f"{atual:.2f}".replace(".", ",") if is_du else fmt_br(atual, precision=2)
            if tem_ant and ant is not None and calcular_variacao_fn:
                delta = calcular_variacao_fn(atual, ant)
                kpi_card(label, valor, tip=tip, delta=delta, delta_dir=_delta_dir(delta))
            else:
                kpi_card(label, valor, tip=tip)

        c1, c2, c3, c4 = st.columns(4, gap="small")
        with c1:
            _kpi(
                "Dias Úteis",
                du_atual,
                du_ant,
                "Dias úteis comerciais do período (ponderados).",
                is_du=True,
            )
        with c2:
            _kpi("Faturamento / Venda Total", fat_atual, fat_ant, "Venda Total do período (Resumo).")
        with c3:
            _kpi("CMV Requisição", cmv_req_atual, cmv_req_ant, "CMV Requisição Final do período.")
        with c4:
            _kpi("CMV Revenda", cmv_rev_atual, cmv_rev_ant, "CMV Revenda do período.")

        if tem_ant:
            cap_ant = (
                f"Anterior — DU: {du_ant:.2f}".replace(".", ",")
                + f" · Fat: {fmt_br(fat_ant, precision=2)}"
                + f" · CMV Req: {fmt_br(cmv_req_ant, precision=2)}"
                + f" · CMV Rev: {fmt_br(cmv_rev_ant, precision=2)}"
            )
            st.caption(_esc_md(cap_ant))


def _render_trimestre_fechado(df_historico: pd.DataFrame, loja: str, fmt_br: Callable) -> None:
    """CMV e recebimento do último trimestre, só com meses já encerrados."""
    totais = totais_cmv_trimestre_fechado(df_historico)
    meses_cmv = list(totais["meses"])
    try:
        meses_caixa = meses_caixa_trimestre_fechado(meses_cmv, listar_meses_caixa())
        lancamentos = carregar_lancamentos_caixa()
    except Exception:
        meses_caixa = []
        lancamentos = pd.DataFrame()
    recebimento = recebimento_manipulacao_revenda(lancamentos, meses_caixa)

    with ef_card():
        st.subheader("Último trimestre fechado")
        recorte = ""
        if loja and loja != "Toda a Rede":
            recorte = f" CMV no recorte **{loja}**."
        st.caption(
            "Cortes parciais, como o dia 05, ficam de fora. "
            f"CMV: {_rotulo_meses(meses_cmv)} (fechamento no último dia do mês). "
            f"Recebimento de caixa: {_rotulo_meses(meses_caixa)} (extrato já conciliado, contas 10401, 10402 e 10404)."
            + recorte
        )
        c1, c2, c3 = st.columns(3, gap="small")
        with c1:
            kpi_card(
                "CMV Manipulação",
                fmt_br(float(totais["cmv_manipulacao"]), precision=2),
                tip="Soma do CMV de requisição no fechamento de cada mês encerrado do trimestre.",
            )
        with c2:
            kpi_card(
                "CMV Revenda",
                fmt_br(float(totais["cmv_revenda"]), precision=2),
                tip="Soma do CMV de revenda no fechamento de cada mês encerrado do trimestre.",
            )
        with c3:
            kpi_card(
                "Recebimento Total",
                fmt_br(recebimento, precision=2),
                tip="Recebimento de clientes no Conta Azul: manipulação (10401), revenda (10402) e os dois juntos (10404). Só meses com extrato conciliado.",
            )


def construir_tabela_forecast_html(linhas: List[Dict[str, Any]]) -> str:
    """Tabela hierárquica no padrão .ef-dre-table (LIGHT-PLANILHA.md §7)."""
    if not linhas:
        return '<div class="ef-dre-audit-sub">Sem linhas projetadas para exibir.</div>'

    rows_html: List[str] = []
    for ln in linhas:
        lvl = max(0, min(3, int(ln.get("nivel") or 0)))
        conta = str(ln.get("conta") or "")
        m3 = float(ln.get("media_3m") or 0.0)
        av3 = float(ln.get("av_3m_pct") or 0.0)
        fc = float(ln.get("forecast") or 0.0)
        avf = float(ln.get("av_fc_pct") or 0.0)
        dif = float(ln.get("diferenca") or 0.0)
        varp = ln.get("var_pct")

        m3_cls = "num ef-dre-neg" if m3 < -1e-9 else "num"
        fc_cls = "num ef-dre-neg" if fc < -1e-9 else "num"
        dif_cls = "num ef-dre-pos" if dif > 1e-9 else ("num ef-dre-neg" if dif < -1e-9 else "num")
        var_cls = (
            "num ef-dre-pos"
            if (varp is not None and float(varp) > 0.05)
            else ("num ef-dre-neg" if (varp is not None and float(varp) < -0.05) else "num")
        )
        rows_html.append(
            f'<tr class="lvl-{lvl}">'
            f'<td>{html.escape(conta)}</td>'
            f'<td class="{m3_cls}">{html.escape(fmt_moeda_tesouraria(m3))}</td>'
            f'<td class="num">{html.escape(_pct_fmt(av3, casas=1))}</td>'
            f'<td class="{fc_cls}">{html.escape(fmt_moeda_tesouraria(fc))}</td>'
            f'<td class="num">{html.escape(_pct_fmt(avf, casas=1))}</td>'
            f'<td class="{dif_cls}">{html.escape(fmt_moeda_tesouraria(dif))}</td>'
            f'<td class="{var_cls}">{html.escape(_pct_fmt(varp, casas=1, com_sinal=True))}</td>'
            f'</tr>'
        )

    return (
        '<div class="ef-dre-table-wrap">'
        '<table class="ef-dre-table">'
        '<thead><tr>'
        '<th class="col-left">Conta / Grupo</th>'
        '<th>Média Real 3M</th>'
        '<th>% AV (3M)</th>'
        '<th>Forecast Mês Atual</th>'
        '<th>% AV (Atual)</th>'
        '<th>Diferença (R$)</th>'
        '<th>Var. %</th>'
        '</tr></thead>'
        f'<tbody>{"".join(rows_html)}</tbody>'
        '</table></div>'
    )


def construir_fig_ponto_equilibrio(
    pe_info: Dict[str, Any],
    *,
    receita_projetada: float,
) -> go.Figure:
    """Gráfico horizontal (Paleta 6) comparando Forecast Atual com PE e Metas de Lucro."""
    dark = _theme_type() == "dark"
    cor_label = CHART_LABEL_DARK if dark else CHART_LABEL_LIGHT
    cor_forecast = MINT if dark else FOREST
    cor_pe_ok = ACCENT
    cor_pe_alerta = DELTA_NEG_DARK if dark else DANGER
    cor_meta_sup = MINT_BRIGHT if dark else MINT
    cor_meta_pendente = MUTED_DARK if dark else MUTED

    degraus_validos = [d for d in (pe_info.get("degraus") or []) if d.get("viavel") and d.get("receita_necessaria") is not None]
    labels: List[str] = []
    valores: List[float] = []
    cores: List[str] = []
    textos: List[str] = []
    hovers: List[str] = []

    for d in degraus_validos:
        rec = float(d["receita_necessaria"])
        du_v = float(d.get("receita_du") or 0.0)
        labels.append(str(d["cenario"]))
        valores.append(rec)
        if d["codigo"] in ("PE_EBITDA", "PE_LUCRO"):
            cores.append(cor_pe_ok if receita_projetada >= rec else cor_pe_alerta)
        else:
            cores.append(cor_meta_sup if receita_projetada >= rec else cor_meta_pendente)
        textos.append(f"{fmt_moeda_compacta(rec, com_prefixo=True)} · {fmt_moeda_compacta(du_v, com_prefixo=True)}/DU")
        hovers.append(
            f"{fmt_moeda_tesouraria(rec)} ({fmt_moeda_tesouraria(du_v)}/DU)"
        )

    # Adiciona barra de referência "Forecast Atual" no topo
    labels.append("Forecast Atual")
    valores.append(float(receita_projetada))
    cores.append(cor_forecast)
    textos.append(f"{fmt_moeda_compacta(receita_projetada, com_prefixo=True)}")
    hovers.append(f"{fmt_moeda_tesouraria(receita_projetada)}")

    fig = go.Figure(
        go.Bar(
            name="ROB",
            x=valores,
            y=labels,
            orientation="h",
            marker=dict(color=cores, line=dict(width=0)),
            text=textos,
            textposition="outside",
            cliponaxis=False,
            textfont=dict(color=cor_label, size=11),
            hovertext=hovers,
            hovertemplate="<b>%{y}</b>: %{hovertext}<extra></extra>",
        )
    )
    fig.update_layout(
        title=dict(
            text="Forecast Atual vs Ponto de Equilíbrio & Metas de Lucro (ROB mensal)",
            font=dict(color=MINT if dark else FOREST, size=14),
        ),
        height=max(260, 44 * len(labels) + 70),
        showlegend=False,
    )
    aplicar_tema_plotly(fig)
    for tr in fig.data:
        tr.update(hovertemplate="<b>%{y}</b>: %{hovertext}<extra></extra>")
    max_x = max(valores) if valores else 1.0
    fig.update_layout(
        margin=dict(t=48, b=36, l=156, r=145),
        xaxis=dict(range=[0.0, max_x * 1.38 if max_x > 0 else 1.0], showgrid=True),
        yaxis=dict(showgrid=False),
    )
    return fig


def _estilo_dre(df: pd.DataFrame):
    """Negrito nas linhas de subtotal da DRE (modo legado Fluxo de Caixa)."""

    def _row_style(row):
        if row["Conta"] in SUBTOTAIS:
            return ["font-weight: 700"] * len(row)
        return [""] * len(row)

    return df.style.apply(_row_style, axis=1)


def _montar_linhas_dre(
    *,
    rob_tri: float,
    rob_fc: float,
    cmv_mat_tri: float,
    cmv_mat_fc: float,
    csp_mat_tri: float,
    csp_mat_fc: float,
    vars_tri: Dict[str, float],
    vars_fc: Dict[str, float],
    fixos_tri: Dict[str, float],
    fixos_fc: Dict[str, float],
    depreciacao: float,
    ir_csll_fc: float,
    ir_csll_tri: float,
    rec_fin: float,
    desp_fin: float,
    juros_fc: float,
    juros_tri: float,
) -> List[Dict[str, Any]]:
    """Monta linhas da DRE no formato legado (modo Fluxo de Caixa)."""

    def _row(conta: str, tri: float, fc: float) -> Dict[str, Any]:
        pct_rob = (fc / rob_fc) if abs(rob_fc) > 1e-9 else 0.0
        return {
            "Conta": conta,
            "Trimestre (R$)": tri,
            "Forecast (R$)": fc,
            "Diferença (R$)": fc - tri,
            "% ROB (Forecast)": pct_rob,
        }

    gasto_var_tri = cmv_mat_tri + csp_mat_tri + sum(vars_tri.values())
    gasto_var_fc = cmv_mat_fc + csp_mat_fc + sum(vars_fc.values())
    margem_tri = rob_tri + gasto_var_tri
    margem_fc = rob_fc + gasto_var_fc
    gasto_fixo_tri = sum(fixos_tri.values())
    gasto_fixo_fc = sum(fixos_fc.values())
    ebitda_tri = margem_tri + gasto_fixo_tri
    ebitda_fc = margem_fc + gasto_fixo_fc
    lucro_tri = ebitda_tri - depreciacao + ir_csll_tri + rec_fin - desp_fin + juros_tri
    lucro_fc = ebitda_fc - depreciacao + ir_csll_fc + rec_fin - desp_fin + juros_fc

    linhas: List[Dict[str, Any]] = []
    linhas.append(_row("Receita Operacional Bruta", rob_tri, rob_fc))
    linhas.append(_row("Gasto variável", gasto_var_tri, gasto_var_fc))
    linhas.append(_row("CMV - Materiais", cmv_mat_tri, cmv_mat_fc))
    linhas.append(_row("CSP - Materiais", csp_mat_tri, csp_mat_fc))
    for cat, label in LINHAS_VARIAVEIS:
        if cat in ("CMV_MATERIAIS", "CSP_MATERIAIS"):
            continue
        linhas.append(_row(label, vars_tri.get(cat, 0.0), vars_fc.get(cat, 0.0)))
    linhas.append(_row("Margem de contribuição", margem_tri, margem_fc))
    linhas.append(_row("Gasto fixo", gasto_fixo_tri, gasto_fixo_fc))
    for cat, label in LINHAS_FIXAS:
        linhas.append(_row(label, fixos_tri.get(cat, 0.0), fixos_fc.get(cat, 0.0)))
    linhas.append(_row("EBITDA", ebitda_tri, ebitda_fc))
    linhas.append(_row("Depreciação", -depreciacao, -depreciacao))
    linhas.append(_row("Impostos sobre Lucro IR e CSLL", ir_csll_tri, ir_csll_fc))
    linhas.append(_row("Receita de Aplicação Financeira", rec_fin, rec_fin))
    linhas.append(_row("Despesas Financeiras", -desp_fin, -desp_fin))
    linhas.append(_row("Juros de Antecipação de Recebíveis", juros_tri, juros_fc))
    linhas.append(_row("Lucro Líquido", lucro_tri, lucro_fc))

    return linhas


def _render_bloco_ponto_equilibrio(pe: Dict[str, Any], rob_fc: float, du_mes: float) -> None:
    if not pe.get("viavel"):
        st.warning(_esc_md("Margem de Contribuição <= 0%: não é possível calcular o Ponto de Equilíbrio."))
        return

    status = str(pe.get("status_ritmo") or "")
    if status == "ACIMA_PE_LUCRO":
        b_cls, badge_cls, badge_txt = "", "ef-dre-badge-ok", "Acima do PE Lucro"
    elif status == "ENTRE_PE_EBITDA_E_LUCRO":
        b_cls, badge_cls, badge_txt = "is-prelim", "ef-dre-badge-prelim", "Acima do PE EBITDA · Abaixo do PE Lucro"
    else:
        b_cls, badge_cls, badge_txt = "is-err", "ef-dre-badge-err", "Abaixo do PE EBITDA"

    ms_ll = pe.get("margem_seguranca_lucro_pct")
    ms_eb = pe.get("margem_seguranca_ebitda_pct")

    st.markdown(
        f"<div class='ef-dre-audit-banner {b_cls}'>"
        f"<div class='ef-dre-audit-title'>"
        f"Ponto de Equilíbrio &amp; Metas de Lucro"
        f"<span class='{badge_cls}'>{html.escape(badge_txt)}</span>"
        f"</div>"
        f"<div class='ef-dre-audit-sub'>"
        f"<strong>PE EBITDA = 0:</strong> {html.escape(fmt_moeda_tesouraria(pe['pe_ebitda_mes']))}/mês "
        f"({html.escape(fmt_moeda_tesouraria(pe['pe_ebitda_du']))}/DU) · "
        f"<strong>PE Lucro Líq. = 0:</strong> {html.escape(fmt_moeda_tesouraria(pe['pe_lucro_mes']))}/mês "
        f"({html.escape(fmt_moeda_tesouraria(pe['pe_lucro_du']))}/DU) · "
        f"<strong>Margem de Segurança (LL):</strong> {html.escape(_pct_fmt(ms_ll, com_sinal=True))} "
        f"(EBITDA: {html.escape(_pct_fmt(ms_eb, com_sinal=True))} · {_fmt_du(du_mes)} DU)"
        f"</div></div>",
        unsafe_allow_html=True,
    )

    fig_pe = construir_fig_ponto_equilibrio(pe, receita_projetada=rob_fc)
    st.plotly_chart(fig_pe, use_container_width=True, config={"displayModeBar": False})

    df_deg = pd.DataFrame(
        [
            {
                "Cenário": d["cenario"],
                "ROB Necessária (R$/mês)": fmt_moeda_tesouraria(d["receita_necessaria"]) if d["viavel"] else "Inviável",
                "Ritmo (R$/DU)": fmt_moeda_tesouraria(d["receita_du"]) if d["viavel"] else "—",
                "Δ vs Forecast (R$)": fmt_moeda_tesouraria(d["delta_vs_forecast_r"]) if d["viavel"] else "—",
                "Δ vs Forecast (%)": _pct_fmt(d["delta_vs_forecast_pct"], com_sinal=True) if d["viavel"] else "—",
                "Lucro Líquido Alvo": fmt_moeda_tesouraria(d["lucro_liquido_alvo"]) if d["viavel"] else "—",
            }
            for d in (pe.get("degraus") or [])
        ]
    )
    st.dataframe(df_deg, use_container_width=True, hide_index=True)


def _render_simulador_dre_gerencial(
    *,
    baseline_dre: Dict[str, Any],
    faturamento_atual: float,
    cmv_req_atual: float,
    cmv_rev_atual: float,
    dias_uteis_periodo: float,
    du_mes_default: float,
    periodo_selecionado: str,
    pk: str,
) -> None:
    if dias_uteis_periodo <= 0:
        st.error("Erro: Período Atual tem 0 Dias Úteis mapeados.")
        return

    with st.expander("Simular cenários / Ajustar premissas", expanded=False):
        st.caption(
            _esc_md(
                f"Base calibrada automaticamente pelos últimos {baseline_dre['qtd_meses']} meses XLSX fechados "
                f"({baseline_dre['periodo_label']}). Ajustes abaixo são explícitos e não gravam no banco."
            )
        )
        c1, c2, c3 = st.columns(3)
        with c1:
            st.markdown("**Receita, CMV & Calendário**")
            dias_uteis_mes = st.number_input(
                "Dias Úteis Totais do Mês:",
                value=float(du_mes_default),
                min_value=1.0,
                key=f"fcdre_du_{pk}",
            )
            aplicar_fator_rob = st.checkbox(
                f"Aplicar fator histórico ROB / FCerta ({baseline_dre['fator_rob_fcerta']:.4f})".replace(".", ","),
                value=True,
                key=f"fcdre_frob_{pk}",
            )
            ajustar_cmv_csp = st.checkbox(
                f"Ajustar CMV pelo fator CSP Contábil ({baseline_dre['fator_csp_cmv_fcerta']:.4f})".replace(".", ","),
                value=False,
                help="Desmarcado por padrão: usa CMV FCerta puro como padrão operacional.",
                key=f"fcdre_fcmv_{pk}",
            )
            ajuste_receita_r = st.number_input(
                "Ajuste pontual de Receita / Cenário (R$):",
                value=0.0,
                step=10000.0,
                key=f"fcdre_ajrec_{pk}",
            )
            ajuste_fixo_r = st.number_input(
                "Ajuste explícito de Gasto Fixo (R$):",
                value=0.0,
                step=5000.0,
                help="Positivo aumenta o gasto fixo; negativo simula redução de custo.",
                key=f"fcdre_ajfix_{pk}",
            )
        with c2:
            st.markdown("**Alíquotas Variáveis (% ROB)**")
            pct_ded_ov = st.number_input(
                "% Deduções / Impostos s/ Venda:",
                value=float(round(baseline_dre["pct_deducoes_rob"], 4)),
                min_value=0.0,
                key=f"fcdre_ded_{pk}",
            )
            pct_vars_ov: Dict[str, float] = {}
            base_vars_pct = baseline_dre.get("pct_variaveis_ex_mat_rob") or {}
            for kg, label in GRUPOS_VARIAVEIS_DRE_FORECAST:
                pct_vars_ov[kg] = st.number_input(
                    f"% {label}:",
                    value=float(round(base_vars_pct.get(kg, 0.0), 4)),
                    min_value=0.0,
                    key=f"fcdre_var_{kg}_{pk}",
                )
        with c3:
            st.markdown("**Fixos, Lucro Real & Meta**")
            fixos_ov: Dict[str, float] = {}
            base_fix_abs = baseline_dre.get("fixos_abs_medias") or {}
            for kf, label in GRUPOS_FIXOS_DRE_FORECAST:
                fixos_ov[kf] = st.number_input(
                    f"{label} (R$):",
                    value=float(round(base_fix_abs.get(kf, 0.0), 2)),
                    min_value=0.0,
                    key=f"fcdre_fix_{kf}_{pk}",
                )
            depr_ov = st.number_input(
                "Depreciação / Amortização (R$):",
                value=float(round(abs(baseline_dre["depreciacao_media"]), 2)),
                min_value=0.0,
                key=f"fcdre_dep_{pk}",
            )
            rfin_ov = st.number_input(
                "Receitas Financeiras líq. (R$):",
                value=float(round(baseline_dre["receitas_financeiras_media"], 2)),
                key=f"fcdre_rfin_{pk}",
            )
            dfin_ov = st.number_input(
                "Despesas Financeiras / Emprést. (R$):",
                value=float(round(abs(baseline_dre["despesas_financeiras_media"]), 2)),
                min_value=0.0,
                key=f"fcdre_dfin_{pk}",
            )
            pjant_ov = st.number_input(
                "% Juros Antecipação (ROB):",
                value=float(round(baseline_dre["pct_juros_antecipacao_rob"], 4)),
                min_value=0.0,
                key=f"fcdre_jant_{pk}",
            )
            aliquota_ir = st.number_input(
                "Alíquota IRPJ/CSLL Lucro Real (%):",
                value=float(DEFAULT_ALIQUOTA_IR_CSLL_LUCRO_REAL),
                min_value=0.0,
                max_value=99.0,
                key=f"fcdre_ir_{pk}",
            )
            meta_pct = st.number_input(
                "Meta de Margem Líquida (%):",
                value=float(DEFAULT_META_MARGEM_LIQUIDA),
                min_value=0.1,
                key=f"fcdre_meta_{pk}",
            )

    proj = projetar_dre_forecast(
        baseline=baseline_dre,
        faturamento_atual=faturamento_atual,
        cmv_req_atual=cmv_req_atual,
        cmv_rev_atual=cmv_rev_atual,
        du_decorridos=dias_uteis_periodo,
        du_mes_total=dias_uteis_mes,
        aplicar_fator_rob_fcerta=aplicar_fator_rob,
        ajuste_receita_r=ajuste_receita_r,
        ajuste_fixo_r=ajuste_fixo_r,
        ajustar_cmv_pelo_csp=ajustar_cmv_csp,
        aliquota_ir_csll_pct=aliquota_ir,
        modo_ir="LUCRO_REAL",
        meta_margem_liquida_pct=meta_pct,
        pct_deducoes_override=pct_ded_ov,
        pct_var_ex_mat_override=pct_vars_ov,
        fixos_abs_override=fixos_ov,
        depreciacao_abs_override=depr_ov,
        receitas_fin_override=rfin_ov,
        despesas_fin_abs_override=dfin_ov,
        pct_juros_ant_override=pjant_ov,
    )

    pe = calcular_ponto_equilibrio(
        mc_pct_rob=proj["mc_pct_rob"],
        gasto_fixo=proj["gasto_fixo_total_fc"],
        depreciacao=proj["depreciacao_fc"],
        resultado_financeiro_liquido=proj["resultado_financeiro_fc"],
        aliquota_ir_csll_pct=aliquota_ir,
        dias_uteis_mes=dias_uteis_mes,
        receita_projetada=proj["rob_fc"],
        meta_custom_pct=meta_pct,
    )

    def _var_badge(atual: float, base: float) -> Tuple[Optional[str], str]:
        if abs(base) < 1e-9:
            return None, "flat"
        pct = ((atual - base) / abs(base)) * 100.0
        dir_ = "up" if pct > 0.05 else ("down" if pct < -0.05 else "flat")
        return f"{_pct_fmt(pct, com_sinal=True)} vs 3M", dir_

    rob_delta, rob_dir = _var_badge(proj["rob_fc"], proj["rob_3m"])
    mc_delta, mc_dir = _var_badge(proj["mc_fc"], proj["mc_3m"])
    eb_delta, eb_dir = _var_badge(proj["ebitda_fc"], proj["ebitda_3m"])
    cmv_tag = "CSP Contábil" if ajustar_cmv_csp else "CMV FCerta"
    ctx_pill = (
        f"Baseline: DRE Gerencial XLSX {baseline_dre['periodo_label']} · "
        f"{cmv_tag} · Lucro Real {_fmt_du(aliquota_ir)}% · {_fmt_du(dias_uteis_mes)} DU"
    )
    st.markdown(
        f'<span class="ef-dre-ctx-pill" style="margin-bottom:8px;">{html.escape(ctx_pill)}</span>',
        unsafe_allow_html=True,
    )

    # Grid 1x4 de KPIs Executivos (sem card órfão)
    k1, k2, k3, k4 = st.columns(4, gap="small")
    with k1:
        kpi_card(
            "ROB Projetada",
            fmt_moeda_tesouraria(proj["rob_fc"]),
            delta=rob_delta,
            delta_dir=rob_dir,
            subtitle=f"{fmt_moeda_tesouraria(proj['rob_fc'] / max(dias_uteis_mes, 0.1))}/DU",
            tip=TIP_ROB,
        )
    with k2:
        kpi_card(
            "Margem de Contribuição",
            fmt_moeda_tesouraria(proj["mc_fc"]),
            delta=mc_delta,
            delta_dir=mc_dir,
            subtitle=f"{_pct_fmt(proj['mc_pct_rob'])} da ROB",
            tip="ROB líquida de deduções, CMV/CSP e despesas variáveis.",
        )
    with k3:
        kpi_card(
            "EBITDA Projetado",
            fmt_moeda_tesouraria(proj["ebitda_fc"]),
            delta=eb_delta,
            delta_dir=eb_dir,
            subtitle=f"{_pct_fmt(proj['ebitda_pct_rob'])} da ROB",
            tip="Resultado operacional antes de depreciação, financeiro e IRPJ/CSLL.",
        )
    with k4:
        meta_dir = "up" if proj["meta_atingida_pct"] >= 100.0 else ("down" if proj["meta_atingida_pct"] < 80.0 else "flat")
        kpi_card(
            "Lucro Líquido Projetado",
            fmt_moeda_tesouraria(proj["lucro_liquido_fc"]),
            delta=f"{_pct_fmt(proj['meta_atingida_pct'])} da meta {_pct_fmt(meta_pct)}",
            delta_dir=meta_dir,
            subtitle=f"{_pct_fmt(proj['margem_liquida_rob_pct'])} da ROB · Markup {proj['markup_geral_fc']:.2f}x".replace(".", ","),
            tip="Resultado líquido final com IRPJ/CSLL no Lucro Real (zero se LAIR <= 0).",
        )

    # Card Ponto de Equilíbrio & Metas de Lucro
    st.markdown('<div class="ef-dre-section-kicker">Análise de Equilíbrio &amp; Metas</div>', unsafe_allow_html=True)
    _render_bloco_ponto_equilibrio(pe, proj["rob_fc"], dias_uteis_mes)

    # Demonstrativo Forecast DRE (substituindo a planilha manual)
    st.markdown('<div class="ef-dre-section-kicker">Demonstrativo Forecast DRE (Média 3M × Mês Atual)</div>', unsafe_allow_html=True)
    st.markdown(construir_tabela_forecast_html(proj["linhas_tabela"]), unsafe_allow_html=True)
    st.caption(
        _esc_md(
            f"Período base: {periodo_selecionado} ({_fmt_du(dias_uteis_periodo)} DU decorridos / "
            f"{_fmt_du(dias_uteis_mes)} DU no mês). "
            f"CMV padrão: {cmv_tag} · Tributação: Lucro Real ({_fmt_du(aliquota_ir)}% sobre LAIR positivo)."
        )
    )

    df_dre_exp = pd.DataFrame(proj["linhas_tabela"])
    df_pe_exp = pd.DataFrame(pe.get("degraus") or [])
    df_params_exp = pd.DataFrame([
        {"Parametro": "Fonte Baseline", "Valor": f"DRE Gerencial XLSX {baseline_dre['periodo_label']}"},
        {"Parametro": "Periodo", "Valor": periodo_selecionado},
        {"Parametro": "Dias Uteis Decorridos", "Valor": dias_uteis_periodo},
        {"Parametro": "Dias Uteis Mes Cheio", "Valor": dias_uteis_mes},
        {"Parametro": "Fator ROB/FCerta", "Valor": baseline_dre["fator_rob_fcerta"] if aplicar_fator_rob else 1.0},
        {"Parametro": "CMV Fonte", "Valor": proj["cmv_fonte"]},
        {"Parametro": "Ajuste Receita (R$)", "Valor": ajuste_receita_r},
        {"Parametro": "Ajuste Fixo (R$)", "Valor": ajuste_fixo_r},
        {"Parametro": "Aliquota IR/CSLL Lucro Real (%)", "Valor": aliquota_ir},
        {"Parametro": "Meta Margem Liquida (%)", "Valor": meta_pct},
        {"Parametro": "PE EBITDA (R$/mes)", "Valor": pe.get("pe_ebitda_mes")},
        {"Parametro": "PE Lucro (R$/mes)", "Valor": pe.get("pe_lucro_mes")},
        {"Parametro": "Margem de Seguranca LL (%)", "Valor": pe.get("margem_seguranca_lucro_pct")},
    ])
    download_excel_button(
        "Baixar Forecast DRE + Ponto de Equilíbrio (Excel)",
        {
            "Forecast_DRE": df_dre_exp,
            "Ponto_Equilibrio": df_pe_exp,
            "Parametros": df_params_exp,
        },
        file_name=f"forecast_dre_{pk}.xlsx",
        key=f"forecast_dl_dre_{pk}",
    )


def _render_simulador_fluxo_caixa(
    *,
    df_caixa: Optional[pd.DataFrame],
    df_meses_cheios: pd.DataFrame,
    dt_base: Any,
    faturamento_atual: float,
    cmv_req_atual: float,
    cmv_rev_atual: float,
    dias_uteis_periodo: float,
    du_mes_default: float,
    periodo_selecionado: str,
    fmt_br: Callable,
    pk: str,
) -> None:
    """Modo secundário Fluxo de Caixa (Conta Azul) — preservado para comparação."""
    baseline = baseline_trimestre_caixa(df_caixa if df_caixa is not None else pd.DataFrame(), dt_base)
    tem_caixa = bool(baseline)
    if tem_caixa:
        st.success("Baseline Conta Azul (Caixa) carregado para o último trimestre.")
    else:
        st.warning("Sem dado de Caixa sincronizado para o trimestre — informe as premissas manualmente.")

    ultimos_3_meses = [(dt_base - relativedelta(months=i)).strftime("%m/%Y") for i in range(1, 4)]
    df_trimestre = df_meses_cheios[df_meses_cheios["Mês/Ano"].isin(ultimos_3_meses)]
    fat_trimestre = _faturamento(df_trimestre)
    cmv_req_trimestre = _safe_sum(df_trimestre, "CMV Requisicao Final")
    cmv_rev_trimestre = _safe_sum(df_trimestre, "CMV Revenda")

    csp_default = abs(float(baseline.get(CAT_CSP_MANI, 0.0)))
    cmv_ind_default = abs(float(baseline.get(CAT_CMV_IND, 0.0)))
    rec_default = abs(float(baseline.get(CAT_ROB, 0.0)))
    fin_defs = calcular_defaults_financeiros_baseline(baseline)
    emprestimos_media = media_mensal_trimestre(baseline, CAT_EMPRESTIMOS)
    retiradas_media = media_mensal_trimestre(baseline, CAT_RETIRADAS)

    with st.expander("Simular cenários / Ajustar premissas (Caixa)", expanded=False):
        col1, col2, col3 = st.columns(3)
        with col1:
            st.markdown("**Variáveis do Trimestre**")
            csp_mani_tri = st.number_input("CSP Manipulação Último Tri (R$):", value=float(csp_default), key=f"fc_csp_{pk}")
            cmv_ind_tri = st.number_input("CMV Industrializado Último Tri (R$):", value=float(cmv_ind_default), key=f"fc_cmv_ind_{pk}")
            rec_total_tri = st.number_input("Recebimento Total Último Tri (R$):", value=float(rec_default), key=f"fc_rec_{pk}")
            dias_uteis_mes = st.number_input("Dias Úteis Totais deste Mês:", value=float(du_mes_default), min_value=1.0, key=f"fc_du_{pk}")
        with col2:
            st.markdown("**% Despesas Variáveis (ROB)**")
            pct_inputs: Dict[str, float] = {}
            for cat, label in LINHAS_VARIAVEIS:
                if cat in ("CMV_MATERIAIS", "CSP_MATERIAIS"):
                    continue
                default_pct = pct_sobre_rob(baseline, cat, DEFAULT_PCT_VARIAVEIS.get(cat, 0.0), somente_despesa=True)
                pct_inputs[cat] = st.number_input(f"% {label}:", value=float(round(default_pct, 4)), key=f"fc_pct_{cat}_{pk}") / 100.0
        with col3:
            st.markdown("**Despesas Fixas (média mensal)**")
            fixos_inputs: Dict[str, float] = {}
            for cat, label in LINHAS_FIXAS:
                fixos_inputs[cat] = st.number_input(f"{label} (R$):", value=float(round(abs(media_mensal_trimestre(baseline, cat)), 2)), key=f"fc_fix_{cat}_{pk}")
            st.markdown("**Outros (manuais)**")
            depreciacao = st.number_input("Depreciação (R$):", value=0.0, key=f"fc_dep_{pk}")
            p_ir_csll = st.number_input("% IR e CSLL:", value=float(round(fin_defs["p_ir"], 4)), key=f"fc_ir_{pk}") / 100.0
            rec_fin = st.number_input("Receita Financeira (R$):", value=float(round(fin_defs["rec_fin"], 2)), key=f"fc_rfin_{pk}")
            desp_fin = st.number_input("Despesas Financeiras (R$):", value=float(round(fin_defs["desp_fin"], 2)), key=f"fc_dfin_{pk}")
            p_juros_ant = st.number_input("% Juros Antecipação:", value=float(round(fin_defs["p_juros"], 4)), key=f"fc_juros_{pk}") / 100.0
            meta_pct = st.number_input("Meta de Margem Líquida (%):", value=float(DEFAULT_META_MARGEM_LIQUIDA), min_value=0.01, key=f"fc_meta_{pk}") / 100.0

    if dias_uteis_periodo == 0:
        st.error("Erro: Período Atual tem 0 Dias Úteis mapeados.")
        return

    fc_cmv_req = (cmv_req_atual / dias_uteis_periodo) * dias_uteis_mes
    fc_cmv_rev = (cmv_rev_atual / dias_uteis_periodo) * dias_uteis_mes
    fc_recebimento = (faturamento_atual / dias_uteis_periodo) * dias_uteis_mes
    dif_cmv_req = (csp_mani_tri / cmv_req_trimestre) - 1 if cmv_req_trimestre > 0 else 0.0
    dif_cmv_rev = (cmv_ind_tri / cmv_rev_trimestre) - 1 if cmv_rev_trimestre > 0 else 0.0
    dif_recebimento = (rec_total_tri / fat_trimestre) - 1 if fat_trimestre > 0 else 0.0

    rob_fc = (1 + dif_recebimento) * fc_recebimento
    cmv_mat_fc = -(1 + dif_cmv_rev) * fc_cmv_rev
    csp_mat_fc = -(1 + dif_cmv_req) * fc_cmv_req
    rob_tri = abs(media_mensal_trimestre(baseline, CAT_ROB)) if tem_caixa else fat_trimestre / 3.0
    cmv_mat_tri = media_mensal_trimestre(baseline, CAT_CMV_IND) if tem_caixa else -(cmv_rev_trimestre / 3.0)
    csp_mat_tri = media_mensal_trimestre(baseline, CAT_CSP_MANI) if tem_caixa else -(cmv_req_trimestre / 3.0)
    if cmv_mat_tri > 0:
        cmv_mat_tri = -cmv_mat_tri
    if csp_mat_tri > 0:
        csp_mat_tri = -csp_mat_tri

    vars_fc: Dict[str, float] = {}
    vars_tri: Dict[str, float] = {}
    for cat, _label in LINHAS_VARIAVEIS:
        if cat in ("CMV_MATERIAIS", "CSP_MATERIAIS"):
            continue
        p = pct_inputs.get(cat, 0.0)
        vars_fc[cat] = -(rob_fc * p)
        v = media_mensal_trimestre(baseline, cat) if tem_caixa else 0.0
        vars_tri[cat] = v if (tem_caixa and abs(v) > 1e-9) else -(rob_tri * p)

    fixos_fc = {cat: -abs(val) for cat, val in fixos_inputs.items()}
    ir_csll_fc = -(rob_fc * p_ir_csll)
    ir_csll_tri = -(rob_tri * p_ir_csll) if rob_tri else ir_csll_fc
    juros_fc = -(rob_fc * p_juros_ant)
    juros_tri = media_mensal_trimestre(baseline, CAT_JUROS) if (tem_caixa and CAT_JUROS in baseline) else -(rob_tri * p_juros_ant)
    if juros_tri > 0:
        juros_tri = -juros_tri

    linhas_dre = _montar_linhas_dre(
        rob_tri=rob_tri, rob_fc=rob_fc,
        cmv_mat_tri=cmv_mat_tri, cmv_mat_fc=cmv_mat_fc,
        csp_mat_tri=csp_mat_tri, csp_mat_fc=csp_mat_fc,
        vars_tri=vars_tri, vars_fc=vars_fc,
        fixos_tri=dict(fixos_fc), fixos_fc=fixos_fc,
        depreciacao=depreciacao,
        ir_csll_fc=ir_csll_fc, ir_csll_tri=ir_csll_tri,
        rec_fin=rec_fin, desp_fin=desp_fin,
        juros_fc=juros_fc, juros_tri=juros_tri,
    )
    df_dre = pd.DataFrame(linhas_dre)
    lucro_fc = float(df_dre.loc[df_dre["Conta"] == "Lucro Líquido", "Forecast (R$)"].iloc[0])
    margem_liq = (lucro_fc / rob_fc) if abs(rob_fc) > 1e-9 else 0.0
    meta_atingida = (margem_liq / meta_pct) if meta_pct > 0 else 0.0
    denom_mat_fc = cmv_mat_fc + csp_mat_fc
    markup_fc = rob_fc / abs(denom_mat_fc) if denom_mat_fc != 0 else 0.0
    markup_tri = rob_tri / abs(cmv_mat_tri + csp_mat_tri) if (cmv_mat_tri + csp_mat_tri) != 0 else 0.0

    st.markdown("### Demonstração de Resultado (Projeção · Fluxo de Caixa)")
    k1, k2, k3 = st.columns(3, gap="small")
    with k1:
        kpi_card("Markup Geral (Trimestre)", f"{markup_tri:.2f}x", tip="ROB ÷ |CMV+CSP| no trimestre.")
    with k2:
        kpi_card("Markup Geral (Forecast)", f"{markup_fc:.2f}x", tip="ROB ÷ |CMV+CSP| no forecast.")
    with k3:
        kpi_card(
            "% da Meta Atingida",
            _pct_fmt(meta_atingida * 100.0),
            delta=f"Meta {_pct_fmt(meta_pct * 100.0)}",
            delta_dir="up" if meta_atingida >= 1 else ("down" if meta_atingida < 0.8 else "flat"),
        )

    df_show = df_dre.copy()
    for col in ("Trimestre (R$)", "Forecast (R$)", "Diferença (R$)"):
        df_show[col] = df_show[col].apply(lambda x: fmt_br(x, precision=2))
    df_show["% ROB (Forecast)"] = df_show["% ROB (Forecast)"].apply(lambda x: _pct_fmt(x * 100.0, casas=2))
    st.dataframe(_estilo_dre(df_show[["Conta", "Trimestre (R$)", "Forecast (R$)", "Diferença (R$)", "% ROB (Forecast)"]]), use_container_width=True, hide_index=True)

    if abs(emprestimos_media) > 0.01 or abs(retiradas_media) > 0.01:
        cap_nao_op = f"Itens não operacionais de caixa (média mensal): Empréstimos {fmt_br(emprestimos_media, prefix='R$ ', precision=2)} · Retiradas {fmt_br(retiradas_media, prefix='R$ ', precision=2)}."
        st.caption(_esc_md(cap_nao_op))

    download_excel_button(
        "Baixar DRE projetada (Excel)",
        {"DRE_Projetada": df_dre},
        file_name=f"forecast_caixa_{pk}.xlsx",
        key=f"forecast_dl_caixa_{pk}",
    )


def render_forecast(
    df_historico: pd.DataFrame,
    df_atual: pd.DataFrame,
    periodo_selecionado: str,
    dt_base: Any,
    fmt_br: Callable,
    df_ant: Optional[pd.DataFrame] = None,
    periodo_anterior: str = "",
    df_caixa: Optional[pd.DataFrame] = None,
    calcular_variacao_fn: Optional[Callable] = None,
    loja_selecionada: str = "",
    baseline_dre: Optional[Dict[str, Any]] = None,
) -> None:
    section_header(
        "Forecast DRE & Ponto de Equilíbrio",
        "Projeção mensal calibrada pela DRE Gerencial (Competência), CMV FCerta e Lucro Real — com comparativo de Caixa.",
        tip=TIP_PAINEL,
        kicker="Projeção",
    )

    _render_comparativo(
        df_ant,
        df_atual,
        periodo_anterior or "",
        periodo_selecionado,
        fmt_br,
        calcular_variacao_fn,
    )
    _render_trimestre_fechado(df_historico, loja_selecionada, fmt_br)

    # Prepara meses cheios para estatística e fallback do modo Caixa
    idx_max = df_historico.groupby(["Nome da Loja", "Mês/Ano"])["Data Fim DT"].idxmax()
    df_meses_cheios = df_historico.loc[idx_max].copy()

    # --- Simulador DRE Projetada & Ponto de Equilíbrio ---
    with ef_card():
        tem_dre = bool(baseline_dre and baseline_dre.get("disponivel"))
        h_col, f_col = st.columns([3.2, 1.8], gap="small")
        with h_col:
            st.subheader("1. Simulador DRE Projetada & Ponto de Equilíbrio")
        opcoes_fonte = [FONTE_DRE, FONTE_CAIXA] if tem_dre else [FONTE_CAIXA]
        with f_col:
            fonte_sel = st.selectbox(
                "Baseline",
                options=opcoes_fonte,
                index=0,
                label_visibility="collapsed",
                key="fc_fonte_baseline",
            )

        if not simulador_dre_permitido(loja_selecionada):
            st.warning(
                f"O Simulador DRE usa base consolidada de **Toda a Rede**. "
                f"Com a unidade filtrada em **{loja_selecionada}**, o cálculo foi bloqueado. "
                "Selecione **Toda a Rede** no filtro **Unidade** para simular."
            )
        else:
            pk = str(periodo_selecionado).replace("/", "-")
            dias_uteis_periodo = _safe_max(df_atual, "Qtde Dias Uteis")
            faturamento_atual = _faturamento(df_atual)
            cmv_req_atual = _safe_sum(df_atual, "CMV Requisicao Final")
            cmv_rev_atual = _safe_sum(df_atual, "CMV Revenda")
            du_mes_default = dias_uteis_mes_cheio(dt_base) or 22.0

            if fonte_sel == FONTE_DRE and tem_dre:
                venda_total_atual = _safe_sum(df_atual, "Venda Total") or faturamento_atual
                _render_simulador_dre_gerencial(
                    baseline_dre=baseline_dre or {},
                    faturamento_atual=venda_total_atual,
                    cmv_req_atual=cmv_req_atual,
                    cmv_rev_atual=cmv_rev_atual,
                    dias_uteis_periodo=dias_uteis_periodo,
                    du_mes_default=du_mes_default,
                    periodo_selecionado=periodo_selecionado,
                    pk=pk,
                )
            else:
                if not tem_dre:
                    st.caption(_esc_md("Base DRE Gerencial (XLSX) indisponível neste ambiente — exibindo fallback Fluxo de Caixa."))
                _render_simulador_fluxo_caixa(
                    df_caixa=df_caixa,
                    df_meses_cheios=df_meses_cheios,
                    dt_base=dt_base,
                    faturamento_atual=faturamento_atual,
                    cmv_req_atual=cmv_req_atual,
                    cmv_rev_atual=cmv_rev_atual,
                    dias_uteis_periodo=dias_uteis_periodo,
                    du_mes_default=du_mes_default,
                    periodo_selecionado=periodo_selecionado,
                    fmt_br=fmt_br,
                    pk=pk,
                )

    # --- Análise Estatística (Histórico Oficial FCerta) ---
    with ef_card():
        st.subheader("2. Análise Estatística (Histórico Oficial FCerta)")

        df_agrupado_mes = (
            df_meses_cheios.groupby("Mês/Ano")
            .agg({"Venda Total": "sum", "Margem Bruta Total": "sum", "Data Fim DT": "max"})
            .reset_index()
            .sort_values("Data Fim DT")
        )

        eh_parcial = len(df_agrupado_mes) > 1 and ultimo_mes_forecast_parcial(df_agrupado_mes)
        if "fc_omitir_ultimo" not in st.session_state:
            st.session_state["fc_omitir_ultimo"] = eh_parcial

        omitir_ultimo = st.toggle(
            "Omitir último mês da análise (usar se o mês atual estiver incompleto)",
            key="fc_omitir_ultimo",
        )
        if eh_parcial and omitir_ultimo:
            st.caption("Último mês parcial detectado automaticamente e omitido da curva e regressão.")

        if omitir_ultimo and len(df_agrupado_mes) > 1:
            df_agrupado_mes = df_agrupado_mes.iloc[:-1]
        df_agrupado_mes["Mês_Exibicao"] = df_agrupado_mes["Data Fim DT"].dt.strftime("%m/%Y")

        if len(df_agrupado_mes) < 2:
            st.warning("É necessário histórico de pelo menos 2 meses.")
            return

        dark = _theme_type() == "dark"
        fig_meses = go.Figure()
        fig_meses.add_trace(
            go.Bar(
                x=df_agrupado_mes["Mês_Exibicao"],
                y=df_agrupado_mes["Venda Total"],
                name="Venda Total",
                text=df_agrupado_mes["Venda Total"].apply(lambda x: fmt_moeda_compacta(x, com_prefixo=True)),
                textposition="outside",
                cliponaxis=False,
                marker_color=ACCENT,
            )
        )
        fig_meses.add_trace(
            go.Bar(
                x=df_agrupado_mes["Mês_Exibicao"],
                y=df_agrupado_mes["Margem Bruta Total"],
                name="Margem Bruta",
                text=df_agrupado_mes["Margem Bruta Total"].apply(lambda x: fmt_moeda_compacta(x, com_prefixo=True)),
                textposition="outside",
                cliponaxis=False,
                marker_color=MINT,
            )
        )
        fig_meses.update_layout(barmode="group", xaxis_title="Mês Oficial", yaxis_title="Reais (R$)")
        aplicar_tema_plotly(fig_meses)
        y_max_b = max(float(df_agrupado_mes["Venda Total"].max()), 1.0)
        fig_meses.update_layout(margin=dict(t=48, b=72, l=54, r=24), yaxis=dict(range=[0, y_max_b * 1.24]))
        st.plotly_chart(fig_meses, use_container_width=True)

        if len(df_agrupado_mes) >= 3:
            y_vendas = df_agrupado_mes["Venda Total"].tolist()
            x_num = list(range(len(y_vendas)))
            slope, intercept, _, _, _ = linregress(x_num, y_vendas)

            x_futuro, y_futuro_reg = [], []
            ultima_data = df_agrupado_mes["Data Fim DT"].iloc[-1]
            for i in range(1, 3):
                x_futuro.append((ultima_data + relativedelta(months=i)).strftime("%m/%Y"))
                y_futuro_reg.append(intercept + slope * (len(y_vendas) - 1 + i))

            x_completo = df_agrupado_mes["Mês_Exibicao"].tolist() + x_futuro
            y_tendencia = [intercept + slope * i for i in x_num] + y_futuro_reg

            pos_real = ["top center" if i % 2 == 0 else "bottom center" for i in range(len(y_vendas))]
            fig_forecast = go.Figure()
            fig_forecast.add_trace(
                go.Scatter(
                    x=df_agrupado_mes["Mês_Exibicao"],
                    y=y_vendas,
                    mode="lines+markers+text",
                    name="Realizado",
                    line=dict(color=MINT_BRIGHT if dark else FOREST, width=3),
                    text=[fmt_moeda_compacta(v, com_prefixo=True) for v in y_vendas],
                    textposition=pos_real,
                    cliponaxis=False,
                )
            )
            fig_forecast.add_trace(
                go.Scatter(
                    x=x_completo,
                    y=y_tendencia,
                    mode="lines",
                    name="Regressão Linear",
                    line=dict(color=MUTED_DARK if dark else MUTED, width=2, dash="dash"),
                )
            )
            fig_forecast.add_trace(
                go.Scatter(
                    x=x_futuro,
                    y=y_futuro_reg,
                    mode="markers+text",
                    name="Projeção",
                    marker=dict(color=MINT_BRIGHT, size=12),
                    text=[fmt_moeda_compacta(v, com_prefixo=True) for v in y_futuro_reg],
                    textposition=["top center", "bottom center"][: len(y_futuro_reg)],
                    cliponaxis=False,
                )
            )
            aplicar_tema_plotly(fig_forecast)
            todos_y = [float(v) for v in (y_vendas + y_tendencia) if pd.notna(v)]
            if todos_y:
                y_min, y_max = min(todos_y), max(todos_y)
                y_pad = max((y_max - y_min) * 0.24, abs(y_max) * 0.08, 1.0)
                fig_forecast.update_yaxes(range=[max(0.0, y_min - y_pad), y_max + y_pad])
            fig_forecast.update_xaxes(range=[-0.65, len(x_completo) - 0.35])
            fig_forecast.update_layout(margin=dict(l=72, r=72, t=50, b=56))
            st.plotly_chart(fig_forecast, use_container_width=True)
