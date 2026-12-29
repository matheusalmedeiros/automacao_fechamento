"""Módulo C — Simulador / Forecast (Run-Rate) com DRE completa auto-alimentada."""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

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
    DEFAULT_PCT_VARIAVEIS,
    LINHAS_FIXAS,
    LINHAS_VARIAVEIS,
    _eh_ultimo_dia_mes,
    baseline_trimestre_caixa,
    dias_uteis_mes_cheio,
    media_mensal_trimestre,
    meses_caixa_trimestre_fechado,
    pct_sobre_rob,
    recebimento_manipulacao_revenda,
    totais_cmv_trimestre_fechado,
)
from ui.components import ef_card, kpi_card, section_header, tooltip_label
from ui.export_excel import download_excel_button
from ui.theme import ACCENT, FOREST, MINT, MINT_BRIGHT, aplicar_tema_plotly

TIP_ROB = (
    "Receita operacional bruta projetada para o mês. "
    "Run-rate do período atual escalado pelos dias úteis e ajustado pela diferença vs último trimestre."
)
TIP_PAINEL = (
    "Trimestre, % variáveis e fixos vêm do Fluxo de Caixa quando disponíveis. "
    "Ajuste o que precisar; Depreciação e % IR/CSLL continuam manuais."
)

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


def _pct_fmt(val: float) -> str:
    return f"{val * 100:.1f}%".replace(".", ",")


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
            st.caption(cap_ant.replace("$", r"\$"))


def _rotulo_meses(meses: List[str]) -> str:
    if not meses:
        return "nenhum mês fechado"
    if len(meses) == 1:
        return meses[0]
    return ", ".join(meses[:-1]) + " e " + meses[-1]


def simulador_dre_permitido(loja_selecionada: str) -> bool:
    """Simulador DRE usa Fluxo de Caixa consolidado (Rede) e só pode rodar para Toda a Rede."""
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


def _estilo_dre(df: pd.DataFrame):
    """Negrito nas linhas de subtotal da DRE."""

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
    """Monta linhas da DRE no formato da planilha (Trimestre / Forecast / Diferença / % ROB)."""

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


def render_forecast(
    df_historico: pd.DataFrame,
    df_atual: pd.DataFrame,
    periodo_selecionado: str,
    dt_base,
    fmt_br: Callable,
    df_ant: Optional[pd.DataFrame] = None,
    periodo_anterior: str = "",
    df_caixa: Optional[pd.DataFrame] = None,
    calcular_variacao_fn: Optional[Callable] = None,
    loja_selecionada: str = "",
) -> None:
    section_header(
        "Simulador / Forecast",
        "Histórico de meses cheios + DRE projetada pelo ritmo atual (run-rate), auto-alimentada pelo Fluxo de Caixa.",
        tip=TIP_PAINEL,
        kicker="Projeção",
    )

    st.info(
        "Três camadas: (1) comparativo do período; (2) estatística com meses oficiais fechados; "
        "(3) DRE projetada com run-rate + baseline Conta Azul (editável)."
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

    with ef_card():
        st.subheader("1. Análise Estatística (Histórico Oficial)")

        idx_max = df_historico.groupby(["Nome da Loja", "Mês/Ano"])["Data Fim DT"].idxmax()
        df_meses_cheios = df_historico.loc[idx_max].copy()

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
        else:
            fig_meses = go.Figure()
            fig_meses.add_trace(
                go.Bar(
                    x=df_agrupado_mes["Mês_Exibicao"],
                    y=df_agrupado_mes["Venda Total"],
                    name="Venda Total",
                    text=df_agrupado_mes["Venda Total"].apply(lambda x: fmt_br(x)),
                    textposition="auto",
                    marker_color=ACCENT,
                )
            )
            fig_meses.add_trace(
                go.Bar(
                    x=df_agrupado_mes["Mês_Exibicao"],
                    y=df_agrupado_mes["Margem Bruta Total"],
                    name="Margem Bruta",
                    text=df_agrupado_mes["Margem Bruta Total"].apply(lambda x: fmt_br(x)),
                    textposition="auto",
                    marker_color=MINT,
                )
            )
            fig_meses.update_layout(barmode="group", xaxis_title="Mês Oficial", yaxis_title="Reais (R$)")
            aplicar_tema_plotly(fig_meses)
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

                pos_real = [
                    "top center" if i % 2 == 0 else "bottom center"
                    for i in range(len(y_vendas))
                ]
                fig_forecast = go.Figure()
                fig_forecast.add_trace(
                    go.Scatter(
                        x=df_agrupado_mes["Mês_Exibicao"],
                        y=y_vendas,
                        mode="lines+markers+text",
                        name="Realizado",
                        line=dict(color=FOREST, width=3),
                        text=[fmt_br(v) for v in y_vendas],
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
                        line=dict(color="#6B7280", width=2, dash="dash"),
                    )
                )
                fig_forecast.add_trace(
                    go.Scatter(
                        x=x_futuro,
                        y=y_futuro_reg,
                        mode="markers+text",
                        name="Projeção",
                        marker=dict(color=MINT_BRIGHT, size=12),
                        text=[fmt_br(v) for v in y_futuro_reg],
                        textposition=["top center", "bottom center"][: len(y_futuro_reg)],
                        cliponaxis=False,
                    )
                )
                todos_y = [float(v) for v in (y_vendas + y_tendencia) if pd.notna(v)]
                if todos_y:
                    y_min, y_max = min(todos_y), max(todos_y)
                    y_pad = max((y_max - y_min) * 0.22, abs(y_max) * 0.08, 1.0)
                    fig_forecast.update_yaxes(range=[max(0.0, y_min - y_pad), y_max + y_pad])
                fig_forecast.update_xaxes(range=[-0.65, len(x_completo) - 0.35])
                fig_forecast.update_layout(margin=dict(l=75, r=75, t=50, b=40))
                aplicar_tema_plotly(fig_forecast)
                st.plotly_chart(fig_forecast, use_container_width=True)

    with ef_card():
        st.subheader("2. Simulador DRE Projetada (Run-Rate)")
        if not simulador_dre_permitido(loja_selecionada):
            st.warning(
                f"O Simulador DRE usa o baseline de Fluxo de Caixa (Conta Azul), que é consolidado para **Toda a Rede**. "
                f"Com a unidade filtrada em **{loja_selecionada}**, o cálculo foi bloqueado para evitar misturar faturamento "
                "de uma filial com despesas da rede inteira. Selecione **Toda a Rede** no filtro **Unidade** para simular."
            )
            return

        st.caption(
            f"Ritmo do período {periodo_selecionado} projetado para o mês cheio, "
            "com ajuste pelas quebras do último trimestre (Caixa + FCERTA)."
        )

        pk = str(periodo_selecionado).replace("/", "-")
        baseline = baseline_trimestre_caixa(df_caixa if df_caixa is not None else pd.DataFrame(), dt_base)
        tem_caixa = bool(baseline)

        if tem_caixa:
            st.success("Baseline Conta Azul carregado para o último trimestre (valores editáveis abaixo).")
        else:
            st.warning(
                "Sem dado de Caixa para o trimestre — informe os campos manualmente "
                "ou execute o pipeline Conta Azul via main.py."
            )

        ultimos_3_meses = [(dt_base - relativedelta(months=i)).strftime("%m/%Y") for i in range(1, 4)]
        df_trimestre = df_meses_cheios[df_meses_cheios["Mês/Ano"].isin(ultimos_3_meses)]

        dias_uteis_periodo = _safe_max(df_atual, "Qtde Dias Uteis")
        faturamento_atual = _faturamento(df_atual)
        cmv_req_atual = _safe_sum(df_atual, "CMV Requisicao Final")
        cmv_rev_atual = _safe_sum(df_atual, "CMV Revenda")

        fat_trimestre = _faturamento(df_trimestre)
        cmv_req_trimestre = _safe_sum(df_trimestre, "CMV Requisicao Final")
        cmv_rev_trimestre = _safe_sum(df_trimestre, "CMV Revenda")

        du_mes_default = dias_uteis_mes_cheio(dt_base) or 22.0
        csp_default = abs(float(baseline.get(CAT_CSP_MANI, 0.0)))
        cmv_ind_default = abs(float(baseline.get(CAT_CMV_IND, 0.0)))
        rec_default = abs(float(baseline.get(CAT_ROB, 0.0)))
        fin_defs = calcular_defaults_financeiros_baseline(baseline)
        rec_fin_default = fin_defs["rec_fin"]
        desp_fin_default = fin_defs["desp_fin"]
        p_juros_default = fin_defs["p_juros"]
        p_ir_default = fin_defs["p_ir"]
        emprestimos_media = media_mensal_trimestre(baseline, CAT_EMPRESTIMOS)
        retiradas_media = media_mensal_trimestre(baseline, CAT_RETIRADAS)

        st.markdown("#### Painel de controle")
        st.caption(
            "Pré-preenchido pelo Fluxo de Caixa quando disponível. "
            "O botão calcula a DRE sem gravar nada no banco."
        )
        col1, col2, col3 = st.columns(3)
        with col1:
            st.markdown("**Variáveis do Trimestre**")
            csp_mani_tri = st.number_input(
                "CSP Manipulação Último Tri (R$):",
                value=float(csp_default),
                key=f"fc_csp_{pk}",
            )
            cmv_ind_tri = st.number_input(
                "CMV Industrializado Último Tri (R$):",
                value=float(cmv_ind_default),
                key=f"fc_cmv_ind_{pk}",
            )
            rec_total_tri = st.number_input(
                "Recebimento Total Último Tri (R$):",
                value=float(rec_default),
                key=f"fc_rec_{pk}",
            )
            dias_uteis_mes = st.number_input(
                "Dias Úteis Totais deste Mês:",
                value=float(du_mes_default),
                min_value=1.0,
                key=f"fc_du_{pk}",
            )
            st.caption(f"Calendário comercial do mês: {du_mes_default:.2f} DU.".replace(".", ","))
        with col2:
            st.markdown("**% Despesas Variáveis (ROB)**")
            pct_inputs: Dict[str, float] = {}
            for cat, label in LINHAS_VARIAVEIS:
                if cat in ("CMV_MATERIAIS", "CSP_MATERIAIS"):
                    continue
                default_pct = pct_sobre_rob(
                    baseline,
                    cat,
                    DEFAULT_PCT_VARIAVEIS.get(cat, 0.0),
                    somente_despesa=True,
                )
                pct_inputs[cat] = (
                    st.number_input(
                        f"% {label}:",
                        value=float(round(default_pct, 4)),
                        key=f"fc_pct_{cat}_{pk}",
                    )
                    / 100.0
                )
        with col3:
            st.markdown("**Despesas Fixas (média mensal)**")
            fixos_inputs: Dict[str, float] = {}
            for cat, label in LINHAS_FIXAS:
                default_fixo = abs(media_mensal_trimestre(baseline, cat))
                fixos_inputs[cat] = st.number_input(
                    f"{label} (R$):",
                    value=float(round(default_fixo, 2)),
                    key=f"fc_fix_{cat}_{pk}",
                )
            st.markdown("**Outros (manuais)**")
            depreciacao = st.number_input("Depreciação (R$):", value=0.0, key=f"fc_dep_{pk}")
            p_ir_csll = (
                st.number_input(
                    "% IR e CSLL:",
                    value=float(round(p_ir_default, 4)),
                    key=f"fc_ir_{pk}",
                )
                / 100.0
            )
            rec_fin = st.number_input(
                "Receita Financeira (R$):",
                value=float(round(rec_fin_default, 2)),
                key=f"fc_rfin_{pk}",
            )
            desp_fin = st.number_input(
                "Despesas Financeiras (R$):",
                value=float(round(desp_fin_default, 2)),
                key=f"fc_dfin_{pk}",
            )
            p_juros_ant = (
                st.number_input(
                    "% Juros Antecipação:",
                    value=float(round(p_juros_default, 4)),
                    key=f"fc_juros_{pk}",
                )
                / 100.0
            )
            meta_pct = st.number_input(
                "Meta de Margem Líquida (%):",
                value=5.0,
                min_value=0.01,
                key=f"fc_meta_{pk}",
            ) / 100.0

        if st.button("Calcular Forecast (DRE)", type="primary", key=f"fc_calcular_{pk}"):
            if dias_uteis_periodo == 0:
                st.error("Erro: Período Atual tem 0 Dias Úteis mapeados.")
            else:
                fc_cmv_req = (cmv_req_atual / dias_uteis_periodo) * dias_uteis_mes
                fc_cmv_rev = (cmv_rev_atual / dias_uteis_periodo) * dias_uteis_mes
                fc_recebimento = (faturamento_atual / dias_uteis_periodo) * dias_uteis_mes

                dif_cmv_req = (csp_mani_tri / cmv_req_trimestre) - 1 if cmv_req_trimestre > 0 else 0.0
                dif_cmv_rev = (cmv_ind_tri / cmv_rev_trimestre) - 1 if cmv_rev_trimestre > 0 else 0.0
                dif_recebimento = (rec_total_tri / fat_trimestre) - 1 if fat_trimestre > 0 else 0.0

                rob_fc = (1 + dif_recebimento) * fc_recebimento
                cmv_mat_fc = -(1 + dif_cmv_rev) * fc_cmv_rev
                csp_mat_fc = -(1 + dif_cmv_req) * fc_cmv_req

                # Trimestre (média mensal Conta Azul / fallbacks)
                rob_tri = abs(media_mensal_trimestre(baseline, CAT_ROB)) if tem_caixa else fat_trimestre / 3.0
                cmv_mat_tri = media_mensal_trimestre(baseline, CAT_CMV_IND) if tem_caixa else -(cmv_rev_trimestre / 3.0)
                csp_mat_tri = media_mensal_trimestre(baseline, CAT_CSP_MANI) if tem_caixa else -(cmv_req_trimestre / 3.0)
                # Garante sinal negativo para custos no trimestre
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
                    if tem_caixa:
                        v = media_mensal_trimestre(baseline, cat)
                        vars_tri[cat] = v if abs(v) > 1e-9 else -(rob_tri * p)
                    else:
                        vars_tri[cat] = -(rob_tri * p)

                fixos_fc = {cat: -abs(val) for cat, val in fixos_inputs.items()}
                fixos_tri = dict(fixos_fc)  # planilha: D = C para fixos

                ir_csll_fc = -(rob_fc * p_ir_csll)
                ir_csll_tri = -(rob_tri * p_ir_csll) if rob_tri else ir_csll_fc
                juros_fc = -(rob_fc * p_juros_ant)
                juros_tri = (
                    media_mensal_trimestre(baseline, CAT_JUROS)
                    if tem_caixa and CAT_JUROS in baseline
                    else -(rob_tri * p_juros_ant)
                )
                if juros_tri > 0:
                    juros_tri = -juros_tri

                linhas_dre = _montar_linhas_dre(
                    rob_tri=rob_tri,
                    rob_fc=rob_fc,
                    cmv_mat_tri=cmv_mat_tri,
                    cmv_mat_fc=cmv_mat_fc,
                    csp_mat_tri=csp_mat_tri,
                    csp_mat_fc=csp_mat_fc,
                    vars_tri=vars_tri,
                    vars_fc=vars_fc,
                    fixos_tri=fixos_tri,
                    fixos_fc=fixos_fc,
                    depreciacao=depreciacao,
                    ir_csll_fc=ir_csll_fc,
                    ir_csll_tri=ir_csll_tri,
                    rec_fin=rec_fin,
                    desp_fin=desp_fin,
                    juros_fc=juros_fc,
                    juros_tri=juros_tri,
                )
                df_dre = pd.DataFrame(linhas_dre)

                lucro_fc = float(df_dre.loc[df_dre["Conta"] == "Lucro Líquido", "Forecast (R$)"].iloc[0])
                margem_liq = (lucro_fc / rob_fc) if abs(rob_fc) > 1e-9 else 0.0
                meta_atingida = (margem_liq / meta_pct) if meta_pct > 0 else 0.0
                denom_mat_fc = cmv_mat_fc + csp_mat_fc
                denom_mat_tri = cmv_mat_tri + csp_mat_tri
                markup_fc = rob_fc / abs(denom_mat_fc) if denom_mat_fc != 0 else 0.0
                markup_tri = rob_tri / abs(denom_mat_tri) if denom_mat_tri != 0 else 0.0

                st.markdown("### Demonstração de Resultado (Projeção)")
                st.markdown(
                    f"<div style='margin-bottom:0.5rem;'>{tooltip_label('O que é o ROB', TIP_ROB)}</div>",
                    unsafe_allow_html=True,
                )
                st.caption(
                    f"Ajustes vs trimestre — Recebimento: {_pct_fmt(dif_recebimento)} · "
                    f"CMV Req: {_pct_fmt(dif_cmv_req)} · CMV Rev: {_pct_fmt(dif_cmv_rev)}"
                )

                k1, k2, k3 = st.columns(3, gap="small")
                with k1:
                    kpi_card("Markup Geral (Trimestre)", f"{markup_tri:.2f}x", tip="ROB ÷ |CMV+CSP| no trimestre.")
                with k2:
                    kpi_card("Markup Geral (Forecast)", f"{markup_fc:.2f}x", tip="ROB ÷ |CMV+CSP| no forecast.")
                with k3:
                    kpi_card(
                        "% da Meta Atingida",
                        f"{meta_atingida * 100:.1f}%".replace(".", ","),
                        tip=f"Margem líquida forecast ({margem_liq*100:.2f}%) ÷ meta ({meta_pct*100:.1f}%).",
                        delta=f"Meta {meta_pct*100:.1f}%".replace(".", ","),
                        delta_dir="up" if meta_atingida >= 1 else ("down" if meta_atingida < 0.8 else "flat"),
                    )

                df_show = df_dre.copy()
                for col in ("Trimestre (R$)", "Forecast (R$)", "Diferença (R$)"):
                    df_show[col] = df_show[col].apply(lambda x: fmt_br(x, precision=2))
                df_show["% ROB (Forecast)"] = df_show["% ROB (Forecast)"].apply(
                    lambda x: f"{x * 100:.2f}%".replace(".", ",")
                )

                st.dataframe(
                    _estilo_dre(df_show[["Conta", "Trimestre (R$)", "Forecast (R$)", "Diferença (R$)", "% ROB (Forecast)"]]),
                    use_container_width=True,
                    hide_index=True,
                )

                if abs(emprestimos_media) > 0.01 or abs(retiradas_media) > 0.01:
                    cap_nao_op = (
                        "Itens não operacionais de caixa (fora do EBITDA e do Lucro Líquido — média mensal do último trimestre): "
                        f"Empréstimos/Financiamentos {fmt_br(emprestimos_media, prefix='R$ ', precision=2)} · "
                        f"Retiradas de Sócios {fmt_br(retiradas_media, prefix='R$ ', precision=2)}."
                    )
                    st.caption(cap_nao_op.replace("$", r"\$"))

                df_baseline_export = pd.DataFrame(
                    [{"Macro_Categoria": k, "Valor Trimestre (R$)": v, "Média Mensal (R$)": v / 3.0} for k, v in sorted(baseline.items())]
                )
                download_excel_button(
                    "Baixar DRE projetada (Excel)",
                    {
                        "DRE_Projetada": df_dre,
                        "Baseline_Caixa": df_baseline_export,
                        "Parametros": pd.DataFrame(
                            [
                                {"Parametro": "Periodo", "Valor": periodo_selecionado},
                                {"Parametro": "Dias Uteis Periodo", "Valor": dias_uteis_periodo},
                                {"Parametro": "Dias Uteis Mes Cheio", "Valor": dias_uteis_mes},
                                {"Parametro": "Dif % Recebimento", "Valor": dif_recebimento},
                                {"Parametro": "Dif % CMV Req", "Valor": dif_cmv_req},
                                {"Parametro": "Dif % CMV Rev", "Valor": dif_cmv_rev},
                                {"Parametro": "Markup Trimestre", "Valor": markup_tri},
                                {"Parametro": "Markup Forecast", "Valor": markup_fc},
                                {"Parametro": "Margem Liquida Forecast", "Valor": margem_liq},
                                {"Parametro": "Meta Margem", "Valor": meta_pct},
                                {"Parametro": "% Meta Atingida", "Valor": meta_atingida},
                            ]
                        ),
                    },
                    file_name=f"forecast_dre_{pk}.xlsx",
                    key=f"forecast_dl_dre_{pk}",
                )
