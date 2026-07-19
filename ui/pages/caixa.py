"""Fluxo de Caixa (Conta Azul) — KPIs + 3 gráficos + comparativo mensal."""
from __future__ import annotations

from typing import Callable, List, Optional, Tuple

import pandas as pd
import plotly.express as px
import streamlit as st

from ui.caixa_metrics import df_dre_mes, totais_mes
from ui.components import kpi_card, section_header
from ui.theme import ACCENT, DANGER, SUCCESS, aplicar_tema_plotly

TIP_REC = (
    "Quanto entrou em caixa no mês selecionado. "
    "Total de entradas Conta Azul, excluindo transferências internas."
)
TIP_DESP = (
    "Quanto saiu de caixa no mês selecionado. "
    "Total de saídas Conta Azul, excluindo transferências internas."
)
TIP_SALDO = (
    "Resultado líquido do mês em regime de caixa. "
    "Receita realizada − Despesas realizadas (sem transferências)."
)


def _split_ent_desp(df_dre: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
    df_ent = df_dre[df_dre["Valor (R$)"] > 0].copy()
    df_desp = df_dre[df_dre["Valor (R$)"] < 0].copy()
    if not df_desp.empty:
        df_desp["Valor Abs"] = df_desp["Valor (R$)"].abs()
    return df_ent, df_desp


def _default_mes_comparacao(meses: List[str], mes_base: str) -> Optional[str]:
    if mes_base not in meses:
        return meses[-2] if len(meses) >= 2 else None
    idx = meses.index(mes_base)
    if idx > 0:
        return meses[idx - 1]
    if len(meses) >= 2:
        return meses[1] if meses[0] == mes_base else meses[0]
    return None


def render_caixa(df_caixa: pd.DataFrame, fmt_br: Callable) -> None:
    section_header(
        "Fluxo de Caixa",
        "Veja saídas e entradas por categoria e compare o saldo entre dois meses.",
        tip="Visão Conta Azul em regime de caixa. Transferências internas ficam fora dos totais de receita e despesa.",
        kicker="Conta Azul",
    )

    if df_caixa is None or df_caixa.empty:
        st.info("Nenhum dado de caixa encontrado. Execute o pipeline Conta Azul via main.py.")
        return

    meses_caixa = sorted(
        df_caixa["Mês/Ano"].unique(),
        key=lambda m: pd.to_datetime(m, format="%m/%Y"),
    )

    col_m1, col_m2 = st.columns(2)
    with col_m1:
        mes_caixa = st.selectbox("Mês base:", meses_caixa, key="mes_caixa", index=len(meses_caixa) - 1)
    with col_m2:
        if len(meses_caixa) < 2:
            st.selectbox(
                "Mês comparação:",
                ["—"],
                disabled=True,
                key="mes_caixa_cmp_disabled",
            )
            mes_cmp = None
            st.caption("Grave ao menos dois meses de caixa no banco para liberar a comparação entre períodos.")
        else:
            default_cmp = _default_mes_comparacao(meses_caixa, mes_caixa)
            opcoes_cmp = [m for m in meses_caixa if m != mes_caixa]
            idx_cmp = opcoes_cmp.index(default_cmp) if default_cmp in opcoes_cmp else 0
            mes_cmp = st.selectbox(
                "Mês comparação:",
                opcoes_cmp,
                index=idx_cmp,
                key="mes_caixa_cmp",
            )

    df_dre = df_dre_mes(df_caixa, mes_caixa)
    receitas, despesas, saldo = totais_mes(df_caixa, mes_caixa)
    df_ent, df_desp = _split_ent_desp(df_dre)

    transf = df_caixa[
        (df_caixa["Mês/Ano"] == mes_caixa) & (df_caixa["Macro_Categoria"] == "TRANSFERENCIAS")
    ]
    net_transf = float(transf["Valor (R$)"].sum()) if not transf.empty else 0.0

    c1, c2, c3 = st.columns(3)
    with c1:
        kpi_card("Receita realizada", fmt_br(receitas, prefix="R$", precision=2), tip=TIP_REC)
    with c2:
        kpi_card("Despesas realizadas", fmt_br(despesas, prefix="R$", precision=2), tip=TIP_DESP)
    with c3:
        kpi_card("Saldo do Mês (ex-transf.)", fmt_br(saldo, prefix="R$", precision=2), tip=TIP_SALDO)

    if not transf.empty:
        st.caption(
            f"Transferências internas excluídas dos totais "
            f"(líquido no mês: {fmt_br(net_transf, prefix='R$', precision=2)})."
        )

    # --- 1) Despesas ---
    st.markdown('<div class="ef-card">', unsafe_allow_html=True)
    st.markdown(f"#### Despesas por categoria — {mes_caixa}")
    st.caption("Só saídas do mês base (valores em módulo). Categorias com valor negativo no DRE de caixa.")
    if df_desp.empty:
        st.info("Sem despesas classificadas no mês base.")
    else:
        df_plot_d = df_desp.sort_values("Valor Abs", ascending=False)
        fig_desp = px.bar(
            df_plot_d,
            x="Macro_Categoria",
            y="Valor Abs",
            text=df_plot_d["Valor Abs"].apply(lambda x: fmt_br(x, prefix="R$", precision=2)),
            title="",
            color_discrete_sequence=[DANGER],
        )
        fig_desp.update_traces(textposition="outside", cliponaxis=False)
        fig_desp.update_layout(xaxis_tickangle=-45, yaxis_title="Valor (R$)", xaxis_title="")
        aplicar_tema_plotly(fig_desp)
        st.plotly_chart(fig_desp, use_container_width=True)
    st.markdown("</div>", unsafe_allow_html=True)

    # --- 2) Entradas ---
    st.markdown('<div class="ef-card">', unsafe_allow_html=True)
    st.markdown(f"#### Entradas por categoria — {mes_caixa}")
    st.caption("Só entradas do mês base. Categorias com valor positivo no DRE de caixa.")
    if df_ent.empty:
        st.info("Sem entradas classificadas no mês base.")
    else:
        df_plot_e = df_ent.sort_values("Valor (R$)", ascending=False)
        fig_ent = px.bar(
            df_plot_e,
            x="Macro_Categoria",
            y="Valor (R$)",
            text=df_plot_e["Valor (R$)"].apply(lambda x: fmt_br(x, prefix="R$", precision=2)),
            title="",
            color_discrete_sequence=[ACCENT],
        )
        fig_ent.update_traces(textposition="outside", cliponaxis=False)
        fig_ent.update_layout(xaxis_tickangle=-45, yaxis_title="Valor (R$)", xaxis_title="")
        aplicar_tema_plotly(fig_ent)
        st.plotly_chart(fig_ent, use_container_width=True)
    st.markdown("</div>", unsafe_allow_html=True)

    # --- 3) Comparativo total ---
    st.markdown('<div class="ef-card">', unsafe_allow_html=True)
    st.markdown("#### Comparativo total (Receita × Despesas × Saldo)")
    st.caption("Totais do mês base e do mês de comparação lado a lado — mesma regra dos cards acima.")
    rows = [
        {"Período": mes_caixa, "Métrica": "Receita", "Valor": receitas},
        {"Período": mes_caixa, "Métrica": "Despesas", "Valor": despesas},
        {"Período": mes_caixa, "Métrica": "Saldo", "Valor": saldo},
    ]
    if mes_cmp:
        r2, d2, s2 = totais_mes(df_caixa, mes_cmp)
        rows.extend(
            [
                {"Período": mes_cmp, "Métrica": "Receita", "Valor": r2},
                {"Período": mes_cmp, "Métrica": "Despesas", "Valor": d2},
                {"Período": mes_cmp, "Métrica": "Saldo", "Valor": s2},
            ]
        )
        st.caption(f"Comparando **{mes_caixa}** com **{mes_cmp}**.")
    else:
        st.caption(f"Exibindo apenas o mês base (**{mes_caixa}**).")

    df_cmp = pd.DataFrame(rows)
    fig_cmp = px.bar(
        df_cmp,
        x="Métrica",
        y="Valor",
        color="Período",
        barmode="group",
        text=df_cmp["Valor"].apply(lambda x: fmt_br(x, prefix="R$", precision=2)),
        color_discrete_sequence=[ACCENT, SUCCESS] if mes_cmp else [ACCENT],
    )
    fig_cmp.update_traces(textposition="outside", cliponaxis=False)
    fig_cmp.update_layout(yaxis_title="Valor (R$)", xaxis_title="")
    aplicar_tema_plotly(fig_cmp)
    st.plotly_chart(fig_cmp, use_container_width=True)
    st.markdown("</div>", unsafe_allow_html=True)

    # --- Tabela mês base ---
    st.markdown('<div class="ef-card">', unsafe_allow_html=True)
    st.markdown(f"#### Detalhamento — {mes_caixa}")
    df_listagem = df_dre[["Macro_Categoria", "Valor (R$)"]].copy()
    df_listagem["Valor"] = df_listagem["Valor (R$)"].apply(
        lambda x: fmt_br(x, prefix="R$", precision=2)
    )
    st.dataframe(
        df_listagem[["Macro_Categoria", "Valor"]],
        use_container_width=True,
        hide_index=True,
    )
    st.markdown("</div>", unsafe_allow_html=True)
