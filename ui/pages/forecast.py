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
    BORDER,
    BORDER_DARK,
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


def _fmt_pp(val: float | None, *, casas: int = 1, com_sinal: bool = True) -> str:
    if val is None or pd.isna(val):
        return "—"
    v = float(val)
    neg = v < -1e-9
    txt = f"{abs(v):,.{casas}f} pp".replace(",", "X").replace(".", ",").replace("X", ".")
    if neg:
        return f"-{txt}"
    if com_sinal and v > 1e-9:
        return f"+{txt}"
    return txt


def _fmt_markup(val: float | None) -> str:
    if val is None or pd.isna(val):
        return "—"
    return f"{float(val):.2f}×".replace(".", ",")


def _delta_r_fmt(val: float) -> str:
    v = float(val)
    if v > 0.005:
        return f"+{fmt_moeda_tesouraria(v)}"
    return fmt_moeda_tesouraria(v)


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


def construir_hero_cockpit_html(proj: Dict[str, Any], dias_uteis_mes: float) -> List[str]:
    """Gera os 4 cards HTML do Hero 1×4 (Camada 1 do Cockpit Executivo de FP&A)."""
    du = max(float(dias_uteis_mes), 0.1)
    rob_fc = float(proj.get("rob_fc") or 0.0)
    rob_3m = float(proj.get("rob_3m") or 0.0)
    rob_diff_pct = ((rob_fc - rob_3m) / abs(rob_3m) * 100.0) if abs(rob_3m) > 1e-9 else None
    rob_pill_cls = "is-pos" if (rob_diff_pct is not None and rob_diff_pct > 0.05) else ("is-neg" if (rob_diff_pct is not None and rob_diff_pct < -0.05) else "")
    rob_pill_txt = f"{_pct_fmt(rob_diff_pct, com_sinal=True)} vs 3M" if rob_diff_pct is not None else "Sem base 3M"

    gvar_com_ded = float(proj.get("gasto_variavel_com_deducoes_fc") or 0.0)
    mc_fc = float(proj.get("mc_fc") or 0.0)
    mc_pct = float(proj.get("mc_pct_rob") or 0.0)
    av_fc = proj.get("av_fc") or {}
    gvar_pct = float(av_fc.get("gasto_variavel") or 0.0)
    markup_atual = float(proj.get("markup_geral_atual", proj.get("markup_geral_fc", 0.0)) or 0.0)
    markup_3m = float(proj.get("markup_geral_3m") or 0.0)

    ebitda_fc = float(proj.get("ebitda_fc") or 0.0)
    ebitda_3m = float(proj.get("ebitda_3m") or 0.0)
    ebitda_pct = float(proj.get("ebitda_pct_rob") or 0.0)
    gfix_fc = float(proj.get("gasto_fixo_total_fc") or 0.0)
    gfix_pct = float(av_fc.get("gasto_fixo") or 0.0)
    eb_diff_r = ebitda_fc - ebitda_3m
    delta_pp_map = proj.get("delta_pp") or {}
    eb_dpp = float(delta_pp_map.get("ebitda") or 0.0)
    eb_cls = "ef-fc-pos" if eb_diff_r > 0.005 else ("ef-fc-neg" if eb_diff_r < -0.005 else "ef-fc-flat")

    ll_fc = float(proj.get("lucro_liquido_fc") or 0.0)
    ml_pct = float(proj.get("margem_liquida_rob_pct") or 0.0)
    meta_pct = float(proj.get("meta_margem_liquida_pct") or DEFAULT_META_MARGEM_LIQUIDA)
    meta_ating = float(proj.get("meta_atingida_pct") or 0.0)
    gap_meta = float(proj.get("gap_meta_ll_valor") or 0.0)
    prog_w = max(0.0, min(100.0, meta_ating))
    if meta_ating >= 100.0:
        prog_cls = "is-ok"
    elif meta_ating >= 70.0:
        prog_cls = "is-warn"
    else:
        prog_cls = "is-low"
    if gap_meta > 0.005:
        gap_txt = f"Faltam {fmt_moeda_tesouraria(gap_meta)} para a meta"
    elif gap_meta < -0.005:
        gap_txt = f"Meta superada em +{_delta_r_fmt(abs(gap_meta)).lstrip('+')}"
    else:
        gap_txt = "Meta atingida no alvo"

    c1 = (
        '<div class="ef-fc-hero">'
        '<div class="ef-fc-hero-top">'
        '<span class="ef-fc-hero-label">Receita Operacional Bruta</span>'
        f'<span class="ef-fc-pill {rob_pill_cls}">{html.escape(rob_pill_txt)}</span>'
        '</div>'
        f'<div class="ef-fc-hero-val">{html.escape(fmt_moeda_tesouraria(rob_fc))}</div>'
        '<div class="ef-fc-hero-sub">'
        f'Ritmo: <strong>{html.escape(fmt_moeda_tesouraria(rob_fc / du))}/DU</strong> · '
        f'{html.escape(_fmt_du(du))} DU no mês'
        '</div>'
        '</div>'
    )
    c2 = (
        '<div class="ef-fc-hero">'
        '<div class="ef-fc-hero-top">'
        '<span class="ef-fc-hero-label">Margem de Contribuição</span>'
        f'<span class="ef-fc-pill">{html.escape(_pct_fmt(mc_pct))} da ROB</span>'
        '</div>'
        f'<div class="ef-fc-hero-val">{html.escape(fmt_moeda_tesouraria(mc_fc))}</div>'
        '<div class="ef-fc-hero-sub">'
        f'Gasto Variável: {html.escape(fmt_moeda_compacta(gvar_com_ded, com_prefixo=True))} ({html.escape(_pct_fmt(gvar_pct))})'
        '</div>'
        '<div class="ef-fc-hero-row">'
        f'<span class="ef-fc-pill">Markup Geral: {html.escape(_fmt_markup(markup_atual))} (3M: {html.escape(_fmt_markup(markup_3m))})</span>'
        '</div>'
        '</div>'
    )
    c3 = (
        '<div class="ef-fc-hero">'
        '<div class="ef-fc-hero-top">'
        '<span class="ef-fc-hero-label">EBITDA Projetado</span>'
        f'<span class="ef-fc-pill">{html.escape(_pct_fmt(ebitda_pct))} da ROB</span>'
        '</div>'
        f'<div class="ef-fc-hero-val">{html.escape(fmt_moeda_tesouraria(ebitda_fc))}</div>'
        '<div class="ef-fc-hero-sub">'
        f'Gasto Fixo: {html.escape(fmt_moeda_compacta(gfix_fc, com_prefixo=True))} ({html.escape(_pct_fmt(gfix_pct))})'
        '</div>'
        '<div class="ef-fc-hero-row">'
        f'<span class="{eb_cls}">{html.escape(_delta_r_fmt(eb_diff_r))} · {html.escape(_fmt_pp(eb_dpp))} vs 3M</span>'
        '</div>'
        '</div>'
    )
    c4 = (
        '<div class="ef-fc-hero">'
        '<div class="ef-fc-hero-top">'
        '<span class="ef-fc-hero-label">Lucro Líquido &amp; Meta</span>'
        f'<span class="ef-fc-pill">{html.escape(_pct_fmt(ml_pct))} da ROB</span>'
        '</div>'
        f'<div class="ef-fc-hero-val">{html.escape(fmt_moeda_tesouraria(ll_fc))}</div>'
        '<div>'
        '<div class="ef-fc-prog-head">'
        f'<span>{html.escape(_pct_fmt(meta_ating))} da Meta ({html.escape(_pct_fmt(meta_pct))})</span>'
        '</div>'
        '<div class="ef-fc-prog-track">'
        f'<div class="ef-fc-prog-fill {prog_cls}" style="width:{prog_w:.1f}%;"></div>'
        '</div>'
        '</div>'
        f'<div class="ef-fc-hero-sub">{html.escape(gap_txt)}</div>'
        '</div>'
    )
    return [c1, c2, c3, c4]


def construir_fig_waterfall_forecast(proj: Dict[str, Any]) -> go.Figure:
    """Ponte de Resultado do Mês (Plotly Waterfall, Paleta 6 estrita)."""
    dark = _theme_type() == "dark"
    cor_total = MINT if dark else FOREST
    cor_inc = MINT_BRIGHT if dark else ACCENT
    cor_dec = DELTA_NEG_DARK if dark else DANGER
    cor_conn = BORDER_DARK if dark else BORDER
    cor_label = CHART_LABEL_DARK if dark else CHART_LABEL_LIGHT

    rob_fc = float(proj.get("rob_fc") or 0.0)
    rob_3m = float(proj.get("rob_3m") or 0.0)
    gvar_fc = float(proj.get("gasto_variavel_com_deducoes_fc") or 0.0)
    gvar_3m = float(proj.get("gasto_variavel_com_deducoes_3m") or 0.0)
    mc_fc = float(proj.get("mc_fc") or 0.0)
    mc_3m = float(proj.get("mc_3m") or 0.0)
    gfix_fc = float(proj.get("gasto_fixo_total_fc") or 0.0)
    gfix_3m = float(proj.get("gasto_fixo_total_3m") or 0.0)
    eb_fc = float(proj.get("ebitda_fc") or 0.0)
    eb_3m = float(proj.get("ebitda_3m") or 0.0)
    pos_fc = float(proj.get("pos_ebitda_fc") or 0.0)
    pos_3m = float(proj.get("pos_ebitda_3m") or 0.0)
    ll_fc = float(proj.get("lucro_liquido_fc") or 0.0)
    ll_3m = float(proj.get("ll_3m") or 0.0)

    def _hv(nome: str, fc_v: float, m3_v: float) -> str:
        pct_r = (fc_v / rob_fc * 100.0) if abs(rob_fc) > 1e-9 else 0.0
        return (
            f"<b>{nome}</b><br>"
            f"Forecast: {fmt_moeda_tesouraria(fc_v)} ({_pct_fmt(pct_r)} ROB)<br>"
            f"Média 3M: {fmt_moeda_tesouraria(m3_v)}<br>"
            f"Δ vs 3M: {_delta_r_fmt(fc_v - m3_v)}"
        )

    xs = [
        "ROB",
        "Gasto<br>Variável",
        "Margem<br>Contrib.",
        "Gasto<br>Fixo",
        "EBITDA",
        "Depr./<br>Fin./IR",
        "Lucro<br>Líquido",
    ]
    ys = [rob_fc, gvar_fc, 0.0, gfix_fc, 0.0, pos_fc, 0.0]
    measures = ["absolute", "relative", "total", "relative", "total", "relative", "total"]
    display_vals = [rob_fc, gvar_fc, mc_fc, gfix_fc, eb_fc, pos_fc, ll_fc]
    texts = [fmt_moeda_compacta(v, com_prefixo=True) for v in display_vals]
    hovers = [
        _hv("Receita Operacional Bruta", rob_fc, rob_3m),
        _hv("Gasto Variável (incl. Deduções)", gvar_fc, gvar_3m),
        _hv("Margem de Contribuição", mc_fc, mc_3m),
        _hv("Gasto Fixo", gfix_fc, gfix_3m),
        _hv("EBITDA", eb_fc, eb_3m),
        _hv("Depr. / Res. Fin. / IRPJ-CSLL", pos_fc, pos_3m),
        _hv("Lucro Líquido", ll_fc, ll_3m),
    ]

    fig = go.Figure(
        go.Waterfall(
            name="Ponte DRE",
            orientation="v",
            measure=measures,
            x=xs,
            y=ys,
            text=texts,
            textposition="outside",
            cliponaxis=False,
            textfont=dict(color=cor_label, size=11),
            hovertext=hovers,
            hovertemplate="%{hovertext}<extra></extra>",
            connector=dict(line=dict(color=cor_conn, width=1.2, dash="dot")),
            totals=dict(marker=dict(color=cor_total, line=dict(width=0))),
            increasing=dict(marker=dict(color=cor_inc, line=dict(width=0))),
            decreasing=dict(marker=dict(color=cor_dec, line=dict(width=0))),
        )
    )
    fig.update_layout(
        title=dict(
            text="Ponte de Resultado do Mês (ROB → Lucro Líquido)",
            font=dict(color=MINT if dark else FOREST, size=14),
        ),
        height=372,
        showlegend=False,
    )
    aplicar_tema_plotly(fig)
    for tr in fig.data:
        tr.update(hovertemplate="%{hovertext}<extra></extra>")

    # Garante folga vertical para nenhum rótulo outside encostar na borda
    marcos = [0.0, rob_fc, mc_fc, eb_fc, ll_fc, eb_fc + pos_fc]
    y_min = min(marcos)
    y_max = max(marcos)
    span = max(y_max - y_min, abs(rob_fc), 1.0)
    low = y_min - span * 0.16 if y_min < 0 else 0.0
    high = y_max + span * 0.22
    fig.update_layout(
        margin=dict(t=50, b=52, l=54, r=18),
        yaxis=dict(range=[low, high], showgrid=True),
        xaxis=dict(showgrid=False),
    )
    return fig


def construir_scorecard_forecast_html(proj: Dict[str, Any]) -> str:
    """Scorecard executivo de exatamente 6 linhas (sem linha duplicada de %) + rodapé."""
    av_3m = proj.get("av_3m") or {}
    av_fc = proj.get("av_fc") or {}
    delta_pp = proj.get("delta_pp") or {}

    linhas_sc = [
        ("Receita Operacional Bruta", float(proj.get("rob_3m") or 0.0), 100.0, float(proj.get("rob_fc") or 0.0), 100.0, None, False),
        (
            "Gasto Variável",
            float(proj.get("gasto_variavel_com_deducoes_3m") or 0.0),
            float(av_3m.get("gasto_variavel") or 0.0),
            float(proj.get("gasto_variavel_com_deducoes_fc") or 0.0),
            float(av_fc.get("gasto_variavel") or 0.0),
            float(delta_pp.get("gasto_variavel") or 0.0),
            False,
        ),
        (
            "Margem de Contribuição",
            float(proj.get("mc_3m") or 0.0),
            float(av_3m.get("margem_contribuicao") or 0.0),
            float(proj.get("mc_fc") or 0.0),
            float(av_fc.get("margem_contribuicao") or 0.0),
            float(delta_pp.get("margem_contribuicao") or 0.0),
            False,
        ),
        (
            "Gasto Fixo",
            float(proj.get("gasto_fixo_total_3m") or 0.0),
            float(av_3m.get("gasto_fixo") or 0.0),
            float(proj.get("gasto_fixo_total_fc") or 0.0),
            float(av_fc.get("gasto_fixo") or 0.0),
            float(delta_pp.get("gasto_fixo") or 0.0),
            False,
        ),
        (
            "EBITDA",
            float(proj.get("ebitda_3m") or 0.0),
            float(av_3m.get("ebitda") or 0.0),
            float(proj.get("ebitda_fc") or 0.0),
            float(av_fc.get("ebitda") or 0.0),
            float(delta_pp.get("ebitda") or 0.0),
            True,
        ),
        (
            "Lucro Líquido",
            float(proj.get("ll_3m") or 0.0),
            float(av_3m.get("lucro_liquido") or 0.0),
            float(proj.get("lucro_liquido_fc") or 0.0),
            float(av_fc.get("lucro_liquido") or 0.0),
            float(delta_pp.get("lucro_liquido") or 0.0),
            True,
        ),
    ]

    rows_html: List[str] = []
    for nome, m3, av3, fc, avf, dpp, hl in linhas_sc:
        tr_cls = ' class="is-highlight"' if hl else ""
        dif_r = fc - m3
        # Para ROB/MC/EBITDA/LL positivo = favorável; para gastos (negativos), menos negativo = positivo
        dif_cls = "ef-fc-pos" if dif_r > 0.005 else ("ef-fc-neg" if dif_r < -0.005 else "ef-fc-flat")
        if dpp is None:
            rob_pct_d = ((fc - m3) / abs(m3) * 100.0) if abs(m3) > 1e-9 else None
            sub_delta = f"{_pct_fmt(rob_pct_d, com_sinal=True)}" if rob_pct_d is not None else "—"
        else:
            sub_delta = _fmt_pp(dpp, com_sinal=True)
        rows_html.append(
            f"<tr{tr_cls}>"
            f'<td class="col-left">{html.escape(nome)}</td>'
            f'<td><div class="ef-fc-sc-main">{html.escape(fmt_moeda_tesouraria(m3))}</div>'
            f'<div class="ef-fc-sc-sub">{html.escape(_pct_fmt(av3))} ROB</div></td>'
            f'<td><div class="ef-fc-sc-main">{html.escape(fmt_moeda_tesouraria(fc))}</div>'
            f'<div class="ef-fc-sc-sub">{html.escape(_pct_fmt(avf))} ROB</div></td>'
            f'<td><div class="ef-fc-sc-main {dif_cls}">{html.escape(_delta_r_fmt(dif_r))}</div>'
            f'<div class="ef-fc-sc-sub">{html.escape(sub_delta)}</div></td>'
            "</tr>"
        )

    meta_pct = float(proj.get("meta_margem_liquida_pct") or DEFAULT_META_MARGEM_LIQUIDA)
    meta_ating = float(proj.get("meta_atingida_pct") or 0.0)
    markup_at = float(proj.get("markup_geral_atual", proj.get("markup_geral_fc", 0.0)) or 0.0)
    markup_3m = float(proj.get("markup_geral_3m") or 0.0)
    at_cls = "is-pos" if meta_ating >= 100.0 else ("is-warn" if meta_ating >= 70.0 else "is-neg")

    return (
        '<div class="ef-fc-scorecard-wrap">'
        '<table class="ef-fc-scorecard">'
        "<thead><tr>"
        '<th class="col-left">Indicador</th>'
        "<th>Média 3M</th>"
        "<th>Forecast</th>"
        "<th>Δ R$ · Δ pp</th>"
        "</tr></thead>"
        f'<tbody>{"".join(rows_html)}</tbody>'
        "</table>"
        '<div class="ef-fc-scorecard-foot">'
        f'<span>Meta Margem Líq.: <strong>{html.escape(_pct_fmt(meta_pct, casas=2))}</strong></span>'
        f'<span class="ef-fc-pill {at_cls}">Atingimento: {html.escape(_pct_fmt(meta_ating))}</span>'
        f'<span>Markup Geral: <strong>{html.escape(_fmt_markup(markup_at))}</strong> vs {html.escape(_fmt_markup(markup_3m))} (3M)</span>'
        "</div>"
        "</div>"
    )


def construir_calibracao_3m_html(baseline_dre: Dict[str, Any]) -> List[str]:
    """Gera os 3 cards horizontais da Camada 3: Calibração do Último Trimestre (DRE × FCerta)."""

    def _card(titulo: str, dre_3m: float, media: float, fc_lbl: str, fc_3m: float, diff_pct: Optional[float]) -> str:
        alerta = diff_pct is not None and abs(float(diff_pct)) >= 15.0
        diff_cls = "ef-fc-cal3m-diff is-alert" if alerta else "ef-fc-cal3m-diff"
        diff_txt = f"Δ {_pct_fmt(diff_pct, com_sinal=True)}" if diff_pct is not None else "Sem par FC"
        return (
            '<div class="ef-fc-cal3m-card">'
            '<div class="ef-fc-cal3m-top">'
            f"<span>{html.escape(titulo)}</span>"
            f'<span class="{diff_cls}">{html.escape(diff_txt)}</span>'
            "</div>"
            f'<div class="ef-fc-cal3m-val">{html.escape(fmt_moeda_tesouraria(dre_3m))}</div>'
            '<div class="ef-fc-cal3m-meta">'
            f"<span>Média/mês: <strong>{html.escape(fmt_moeda_tesouraria(media))}</strong></span>"
            f"<span>{html.escape(fc_lbl)}: <strong>{html.escape(fmt_moeda_tesouraria(fc_3m))}</strong></span>"
            "</div>"
            "</div>"
        )

    return [
        _card(
            "Recebimento Total (Últ. Trimestre)",
            float(baseline_dre.get("recebimento_total_trimestre") or baseline_dre.get("rob_media", 0.0) * 3.0),
            float(baseline_dre.get("recebimento_total_media") or baseline_dre.get("rob_media", 0.0)),
            "FCerta 3M",
            float(baseline_dre.get("fc_recebimento_total_trimestre") or baseline_dre.get("faturamento_fcerta_tri", 0.0)),
            baseline_dre.get("diff_pct_recebimento"),
        ),
        _card(
            "CSP Manipulação (Últ. Trimestre)",
            float(baseline_dre.get("csp_manipulacao_trimestre") or 0.0),
            float(baseline_dre.get("csp_manipulacao_media") or 0.0),
            "CMV Manip. FC 3M",
            float(baseline_dre.get("cmv_manipulacao_fc_trimestre") or 0.0),
            baseline_dre.get("diff_pct_cmv_manipulacao"),
        ),
        _card(
            "CMV Industrializado (Últ. Trimestre)",
            float(baseline_dre.get("cmv_industrializado_trimestre") or 0.0),
            float(baseline_dre.get("cmv_industrializado_media") or 0.0),
            "CMV Revenda FC 3M",
            float(baseline_dre.get("cmv_revenda_fc_trimestre") or 0.0),
            baseline_dre.get("diff_pct_cmv_revenda"),
        ),
    ]


def _ler_estado_simulador_dre(
    baseline_dre: Dict[str, Any],
    du_mes_default: float,
    pk: str,
) -> Dict[str, Any]:
    """Lê premissas ativas do session_state (ou defaults exatos) para manter Camadas 1–3 reativas."""
    ss = st.session_state
    base_vars_pct = baseline_dre.get("pct_variaveis_ex_mat_rob") or {}
    base_fix_abs = baseline_dre.get("fixos_abs_medias") or {}
    return {
        "dias_uteis_mes": float(ss.get(f"fcdre_du_{pk}", du_mes_default)),
        "aplicar_fator_rob": bool(ss.get(f"fcdre_frob_{pk}", True)),
        "ajustar_cmv_csp": bool(ss.get(f"fcdre_fcmv_{pk}", False)),
        "ajuste_receita_r": float(ss.get(f"fcdre_ajrec_{pk}", 0.0)),
        "ajuste_fixo_r": float(ss.get(f"fcdre_ajfix_{pk}", 0.0)),
        "pct_ded_ov": float(ss.get(f"fcdre_ded_{pk}", round(float(baseline_dre["pct_deducoes_rob"]), 4))),
        "pct_vars_ov": {
            kg: float(ss.get(f"fcdre_var_{kg}_{pk}", round(float(base_vars_pct.get(kg, 0.0)), 4)))
            for kg, _ in GRUPOS_VARIAVEIS_DRE_FORECAST
        },
        "fixos_ov": {
            kf: float(ss.get(f"fcdre_fix_{kf}_{pk}", round(float(base_fix_abs.get(kf, 0.0)), 2)))
            for kf, _ in GRUPOS_FIXOS_DRE_FORECAST
        },
        "depr_ov": float(ss.get(f"fcdre_dep_{pk}", round(abs(float(baseline_dre["depreciacao_media"])), 2))),
        "rfin_ov": float(ss.get(f"fcdre_rfin_{pk}", round(float(baseline_dre["receitas_financeiras_media"]), 2))),
        "dfin_ov": float(ss.get(f"fcdre_dfin_{pk}", round(abs(float(baseline_dre["despesas_financeiras_media"])), 2))),
        "pjant_ov": float(ss.get(f"fcdre_jant_{pk}", round(float(baseline_dre["pct_juros_antecipacao_rob"]), 4))),
        "aliquota_ir": float(ss.get(f"fcdre_ir_{pk}", float(DEFAULT_ALIQUOTA_IR_CSLL_LUCRO_REAL))),
        "meta_pct": float(ss.get(f"fcdre_meta_{pk}", float(DEFAULT_META_MARGEM_LIQUIDA))),
    }


def _render_cockpit_dre_gerencial(
    *,
    baseline_dre: Dict[str, Any],
    faturamento_atual: float,
    cmv_req_atual: float,
    cmv_rev_atual: float,
    dias_uteis_periodo: float,
    du_mes_default: float,
    periodo_selecionado: str,
    pk: str,
    df_ant: Optional[pd.DataFrame],
    df_atual: pd.DataFrame,
    periodo_anterior: str,
    fmt_br: Callable,
    calcular_variacao_fn: Optional[Callable],
) -> None:
    if dias_uteis_periodo <= 0:
        st.error("Erro: Período Atual tem 0 Dias Úteis mapeados.")
        return

    cfg = _ler_estado_simulador_dre(baseline_dre, du_mes_default, pk)
    dias_uteis_mes = cfg["dias_uteis_mes"]

    proj = projetar_dre_forecast(
        baseline=baseline_dre,
        faturamento_atual=faturamento_atual,
        cmv_req_atual=cmv_req_atual,
        cmv_rev_atual=cmv_rev_atual,
        du_decorridos=dias_uteis_periodo,
        du_mes_total=dias_uteis_mes,
        aplicar_fator_rob_fcerta=cfg["aplicar_fator_rob"],
        ajuste_receita_r=cfg["ajuste_receita_r"],
        ajuste_fixo_r=cfg["ajuste_fixo_r"],
        ajustar_cmv_pelo_csp=cfg["ajustar_cmv_csp"],
        aliquota_ir_csll_pct=cfg["aliquota_ir"],
        modo_ir="LUCRO_REAL",
        meta_margem_liquida_pct=cfg["meta_pct"],
        pct_deducoes_override=cfg["pct_ded_ov"],
        pct_var_ex_mat_override=cfg["pct_vars_ov"],
        fixos_abs_override=cfg["fixos_ov"],
        depreciacao_abs_override=cfg["depr_ov"],
        receitas_fin_override=cfg["rfin_ov"],
        despesas_fin_abs_override=cfg["dfin_ov"],
        pct_juros_ant_override=cfg["pjant_ov"],
    )
    pe = calcular_ponto_equilibrio(
        mc_pct_rob=proj["mc_pct_rob"],
        gasto_fixo=proj["gasto_fixo_total_fc"],
        depreciacao=proj["depreciacao_fc"],
        resultado_financeiro_liquido=proj["resultado_financeiro_fc"],
        aliquota_ir_csll_pct=cfg["aliquota_ir"],
        dias_uteis_mes=dias_uteis_mes,
        receita_projetada=proj["rob_fc"],
        meta_custom_pct=cfg["meta_pct"],
    )

    cmv_tag = "CSP Contábil" if cfg["ajustar_cmv_csp"] else "CMV FCerta"
    ctx_pill = (
        f"Baseline: DRE Gerencial XLSX {baseline_dre['periodo_label']} · "
        f"{cmv_tag} · Lucro Real {_fmt_du(cfg['aliquota_ir'])}% · {_fmt_du(dias_uteis_mes)} DU"
    )
    st.markdown(
        f'<span class="ef-dre-ctx-pill" style="margin-bottom:10px;">{html.escape(ctx_pill)}</span>',
        unsafe_allow_html=True,
    )

    # Camada 1 — Hero 1×4
    hero_cards = construir_hero_cockpit_html(proj, dias_uteis_mes)
    h_cols = st.columns(4, gap="small")
    for col, card_html in zip(h_cols, hero_cards):
        with col:
            st.markdown(card_html, unsafe_allow_html=True)

    # Camada 2 — Painel Central 1.25 : 1 (Waterfall + Scorecard 6 linhas)
    with ef_card():
        w_col, s_col = st.columns([1.25, 1.0], gap="medium")
        with w_col:
            fig_wf = construir_fig_waterfall_forecast(proj)
            st.plotly_chart(fig_wf, use_container_width=True, config={"displayModeBar": False})
        with s_col:
            st.markdown(
                '<div class="ef-dre-section-kicker" style="margin-top:4px;">Scorecard Comparativo (Média 3M × Forecast)</div>',
                unsafe_allow_html=True,
            )
            st.markdown(construir_scorecard_forecast_html(proj), unsafe_allow_html=True)

    # Camada 3 — Faixa 1×3: Calibração do Último Trimestre (sempre visível)
    st.markdown(
        f'<div class="ef-dre-section-kicker">Calibração do Último Trimestre ({html.escape(baseline_dre["periodo_label"])} · DRE × FCerta)</div>',
        unsafe_allow_html=True,
    )
    cal_cards = construir_calibracao_3m_html(baseline_dre)
    c_cols = st.columns(3, gap="small")
    for col, card_html in zip(c_cols, cal_cards):
        with col:
            st.markdown(card_html, unsafe_allow_html=True)
    st.caption(
        _esc_md(
            f"Ritmo do mês ({periodo_selecionado}): {_fmt_du(dias_uteis_periodo)} / {_fmt_du(dias_uteis_mes)} DU · "
            f"Padrão operacional: {cmv_tag} · "
            f"Toggle para fator CSP Contábil disponível na aba Simulador & Exportação Excel."
        )
    )

    # Camada 4 — Sub-abas de profundidade
    tab_pe, tab_dre, tab_sim = st.tabs(
        [
            "Ponto de Equilíbrio & Metas",
            "DRE Completa (Contas Analíticas)",
            "Simulador & Exportação Excel",
        ]
    )
    with tab_pe:
        with ef_card():
            _render_bloco_ponto_equilibrio(pe, proj["rob_fc"], dias_uteis_mes)

    with tab_dre:
        with ef_card():
            st.markdown(construir_tabela_forecast_html(proj["linhas_tabela"]), unsafe_allow_html=True)
            st.caption(
                _esc_md(
                    f"Período base: {periodo_selecionado} ({_fmt_du(dias_uteis_periodo)} DU decorridos / "
                    f"{_fmt_du(dias_uteis_mes)} DU no mês). "
                    f"CMV: {cmv_tag} · Tributação: Lucro Real ({_fmt_du(cfg['aliquota_ir'])}% sobre LAIR positivo)."
                )
            )

    with tab_sim:
        with ef_card():
            st.caption(
                _esc_md(
                    f"Base calibrada automaticamente pelos últimos {baseline_dre['qtd_meses']} meses XLSX fechados "
                    f"({baseline_dre['periodo_label']}). Qualquer ajuste abaixo atualiza imediatamente o Hero, a Ponte e o Scorecard."
                )
            )
            with st.expander("Simular cenários / Ajustar premissas", expanded=False):
                c1, c2, c3 = st.columns(3)
                with c1:
                    st.markdown("**Receita, CMV & Calendário**")
                    st.number_input(
                        "Dias Úteis Totais do Mês:",
                        value=float(du_mes_default),
                        min_value=1.0,
                        key=f"fcdre_du_{pk}",
                    )
                    st.checkbox(
                        f"Aplicar fator histórico ROB / FCerta ({baseline_dre['fator_rob_fcerta']:.4f})".replace(".", ","),
                        value=True,
                        key=f"fcdre_frob_{pk}",
                    )
                    st.checkbox(
                        f"Ajustar CMV pelo fator CSP Contábil ({baseline_dre['fator_csp_cmv_fcerta']:.4f})".replace(".", ","),
                        value=False,
                        help="Desmarcado por padrão: usa CMV FCerta puro como padrão operacional.",
                        key=f"fcdre_fcmv_{pk}",
                    )
                    st.number_input(
                        "Ajuste pontual de Receita / Cenário (R$):",
                        value=0.0,
                        step=10000.0,
                        key=f"fcdre_ajrec_{pk}",
                    )
                    st.number_input(
                        "Ajuste explícito de Gasto Fixo (R$):",
                        value=0.0,
                        step=5000.0,
                        help="Positivo aumenta o gasto fixo; negativo simula redução de custo.",
                        key=f"fcdre_ajfix_{pk}",
                    )
                with c2:
                    st.markdown("**Alíquotas Variáveis (% ROB)**")
                    st.number_input(
                        "% Deduções / Impostos s/ Venda:",
                        value=float(round(baseline_dre["pct_deducoes_rob"], 4)),
                        min_value=0.0,
                        key=f"fcdre_ded_{pk}",
                    )
                    base_vars_pct = baseline_dre.get("pct_variaveis_ex_mat_rob") or {}
                    for kg, label in GRUPOS_VARIAVEIS_DRE_FORECAST:
                        st.number_input(
                            f"% {label}:",
                            value=float(round(base_vars_pct.get(kg, 0.0), 4)),
                            min_value=0.0,
                            key=f"fcdre_var_{kg}_{pk}",
                        )
                with c3:
                    st.markdown("**Fixos, Lucro Real & Meta**")
                    base_fix_abs = baseline_dre.get("fixos_abs_medias") or {}
                    for kf, label in GRUPOS_FIXOS_DRE_FORECAST:
                        st.number_input(
                            f"{label} (R$):",
                            value=float(round(base_fix_abs.get(kf, 0.0), 2)),
                            min_value=0.0,
                            key=f"fcdre_fix_{kf}_{pk}",
                        )
                    st.number_input(
                        "Depreciação / Amortização (R$):",
                        value=float(round(abs(baseline_dre["depreciacao_media"]), 2)),
                        min_value=0.0,
                        key=f"fcdre_dep_{pk}",
                    )
                    st.number_input(
                        "Receitas Financeiras líq. (R$):",
                        value=float(round(baseline_dre["receitas_financeiras_media"], 2)),
                        key=f"fcdre_rfin_{pk}",
                    )
                    st.number_input(
                        "Despesas Financeiras / Emprést. (R$):",
                        value=float(round(abs(baseline_dre["despesas_financeiras_media"]), 2)),
                        min_value=0.0,
                        key=f"fcdre_dfin_{pk}",
                    )
                    st.number_input(
                        "% Juros Antecipação (ROB):",
                        value=float(round(baseline_dre["pct_juros_antecipacao_rob"], 4)),
                        min_value=0.0,
                        key=f"fcdre_jant_{pk}",
                    )
                    st.number_input(
                        "Alíquota IRPJ/CSLL Lucro Real (%):",
                        value=float(DEFAULT_ALIQUOTA_IR_CSLL_LUCRO_REAL),
                        min_value=0.0,
                        max_value=99.0,
                        key=f"fcdre_ir_{pk}",
                    )
                    st.number_input(
                        "Meta de Margem Líquida (%):",
                        value=float(DEFAULT_META_MARGEM_LIQUIDA),
                        min_value=0.1,
                        key=f"fcdre_meta_{pk}",
                    )

            df_dre_exp = pd.DataFrame(proj["linhas_tabela"])
            df_pe_exp = pd.DataFrame(pe.get("degraus") or [])
            df_params_exp = pd.DataFrame([
                {"Parametro": "Fonte Baseline", "Valor": f"DRE Gerencial XLSX {baseline_dre['periodo_label']}"},
                {"Parametro": "Periodo", "Valor": periodo_selecionado},
                {"Parametro": "Dias Uteis Decorridos", "Valor": dias_uteis_periodo},
                {"Parametro": "Dias Uteis Mes Cheio", "Valor": dias_uteis_mes},
                {"Parametro": "Fator ROB/FCerta", "Valor": baseline_dre["fator_rob_fcerta"] if cfg["aplicar_fator_rob"] else 1.0},
                {"Parametro": "CMV Fonte", "Valor": proj["cmv_fonte"]},
                {"Parametro": "Recebimento Total 3M (DRE)", "Valor": baseline_dre.get("recebimento_total_trimestre")},
                {"Parametro": "CSP Manipulacao 3M (DRE)", "Valor": baseline_dre.get("csp_manipulacao_trimestre")},
                {"Parametro": "CMV Industrializado 3M (DRE)", "Valor": baseline_dre.get("cmv_industrializado_trimestre")},
                {"Parametro": "Ajuste Receita (R$)", "Valor": cfg["ajuste_receita_r"]},
                {"Parametro": "Ajuste Fixo (R$)", "Valor": cfg["ajuste_fixo_r"]},
                {"Parametro": "Aliquota IR/CSLL Lucro Real (%)", "Valor": cfg["aliquota_ir"]},
                {"Parametro": "Meta Margem Liquida (%)", "Valor": cfg["meta_pct"]},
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

        _render_comparativo(
            df_ant,
            df_atual,
            periodo_anterior or "",
            periodo_selecionado,
            fmt_br,
            calcular_variacao_fn,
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
    tem_dre = bool(baseline_dre and baseline_dre.get("disponivel"))
    h_top, f_top = st.columns([3.3, 1.7], gap="small")
    with h_top:
        section_header(
            "Forecast DRE & Ponto de Equilíbrio",
            "Cockpit executivo de FP&A calibrado pela DRE Gerencial (Competência), CMV FCerta e Lucro Real.",
            tip=TIP_PAINEL,
            kicker="Projeção",
        )
    opcoes_fonte = [FONTE_DRE, FONTE_CAIXA] if tem_dre else [FONTE_CAIXA]
    with f_top:
        st.markdown('<div style="height:18px;"></div>', unsafe_allow_html=True)
        fonte_sel = st.selectbox(
            "Baseline",
            options=opcoes_fonte,
            index=0,
            label_visibility="collapsed",
            key="fc_fonte_baseline",
        )

    # Prepara meses cheios para estatística e fallback do modo Caixa
    idx_max = df_historico.groupby(["Nome da Loja", "Mês/Ano"])["Data Fim DT"].idxmax()
    df_meses_cheios = df_historico.loc[idx_max].copy()

    if not simulador_dre_permitido(loja_selecionada):
        with ef_card():
            st.warning(
                f"O Simulador DRE usa base consolidada de **Toda a Rede**. "
                f"Com a unidade filtrada em **{loja_selecionada}**, o cálculo foi bloqueado. "
                "Selecione **Toda a Rede** no filtro **Unidade** para simular."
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
    else:
        pk = str(periodo_selecionado).replace("/", "-")
        dias_uteis_periodo = _safe_max(df_atual, "Qtde Dias Uteis")
        faturamento_atual = _faturamento(df_atual)
        cmv_req_atual = _safe_sum(df_atual, "CMV Requisicao Final")
        cmv_rev_atual = _safe_sum(df_atual, "CMV Revenda")
        du_mes_default = dias_uteis_mes_cheio(dt_base) or 22.0

        if fonte_sel == FONTE_DRE and tem_dre:
            venda_total_atual = _safe_sum(df_atual, "Venda Total") or faturamento_atual
            _render_cockpit_dre_gerencial(
                baseline_dre=baseline_dre or {},
                faturamento_atual=venda_total_atual,
                cmv_req_atual=cmv_req_atual,
                cmv_rev_atual=cmv_rev_atual,
                dias_uteis_periodo=dias_uteis_periodo,
                du_mes_default=du_mes_default,
                periodo_selecionado=periodo_selecionado,
                pk=pk,
                df_ant=df_ant,
                df_atual=df_atual,
                periodo_anterior=periodo_anterior or "",
                fmt_br=fmt_br,
                calcular_variacao_fn=calcular_variacao_fn,
            )
        else:
            _render_comparativo(
                df_ant,
                df_atual,
                periodo_anterior or "",
                periodo_selecionado,
                fmt_br,
                calcular_variacao_fn,
            )
            _render_trimestre_fechado(df_historico, loja_selecionada, fmt_br)
            with ef_card():
                st.subheader("Simulador DRE Projetada · Fluxo de Caixa")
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
