"""Fluxo de Caixa (Conta Azul) — KPIs + gráficos + comparação opcional."""
from __future__ import annotations

from typing import Callable, Optional, Tuple

import pandas as pd
import plotly.express as px
import streamlit as st

from ui.caixa_metrics import df_dre_mes, grupo_macro, totais_mes, totais_operacionais_mes
from ui.components import ef_card, kpi_card, section_header
from ui.export_excel import download_excel_button
from ui.theme import ACCENT, DANGER, FOREST, MINT, aplicar_tema_plotly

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

OPCAO_SEM_CMP = "— (somente mês base)"
TOP_N_ENTRADAS = 12


def _split_ent_desp(df_dre: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
    df_ent = df_dre[df_dre["Valor (R$)"] > 0].copy()
    df_desp = df_dre[df_dre["Valor (R$)"] < 0].copy()
    if not df_desp.empty:
        df_desp["Valor Abs"] = df_desp["Valor (R$)"].abs()
    return df_ent, df_desp


def _delta_dir(delta_str: str) -> str:
    if delta_str.startswith("+"):
        return "up"
    if delta_str.startswith("-"):
        return "down"
    return "flat"


def _agrupar_entradas(df_ent: pd.DataFrame, top_n: int = TOP_N_ENTRADAS) -> pd.DataFrame:
    if df_ent.empty:
        return df_ent
    df = df_ent.sort_values("Valor (R$)", ascending=False).copy()
    if len(df) <= top_n:
        return df
    head = df.iloc[:top_n]
    tail_sum = float(df.iloc[top_n:]["Valor (R$)"].sum())
    outros = pd.DataFrame([{"Macro_Categoria": "Outros", "Valor (R$)": tail_sum}])
    return pd.concat([head[["Macro_Categoria", "Valor (R$)"]], outros], ignore_index=True)


def render_caixa(
    df_caixa: pd.DataFrame,
    fmt_br: Callable,
    calcular_variacao_fn: Optional[Callable] = None,
) -> None:
    section_header(
        "Fluxo de Caixa",
        "Veja saídas e entradas por categoria. A comparação entre meses é opcional.",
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
        opcoes_cmp = [OPCAO_SEM_CMP] + [m for m in meses_caixa if m != mes_caixa]
        if "mes_caixa_cmp" not in st.session_state:
            st.session_state["mes_caixa_cmp"] = OPCAO_SEM_CMP
        elif st.session_state["mes_caixa_cmp"] not in opcoes_cmp:
            st.session_state["mes_caixa_cmp"] = OPCAO_SEM_CMP
        escolha_cmp = st.selectbox(
            "Mês comparação:",
            opcoes_cmp,
            key="mes_caixa_cmp",
            help="Deixe em “somente mês base” para ver só o mês selecionado, sem Δ.",
        )
        mes_cmp = None if escolha_cmp == OPCAO_SEM_CMP else escolha_cmp

    df_dre = df_dre_mes(df_caixa, mes_caixa)
    receitas, despesas, saldo = totais_mes(df_caixa, mes_caixa)
    op_info = totais_operacionais_mes(df_caixa, mes_caixa)
    df_ent, df_desp = _split_ent_desp(df_dre)

    r2 = d2 = s2 = None
    if mes_cmp:
        r2, d2, s2 = totais_mes(df_caixa, mes_cmp)

    transf = df_caixa[
        (df_caixa["Mês/Ano"] == mes_caixa) & (df_caixa["Macro_Categoria"] == "TRANSFERENCIAS")
    ]
    net_transf = float(transf["Valor (R$)"].sum()) if not transf.empty else 0.0

    def _kpi_com_delta(label: str, valor: float, ant: Optional[float], tip: str) -> None:
        if mes_cmp is not None and ant is not None and calcular_variacao_fn:
            delta = calcular_variacao_fn(valor, ant)
            kpi_card(label, fmt_br(valor, prefix="R$", precision=2), tip=tip, delta=delta, delta_dir=_delta_dir(delta))
        elif mes_cmp is not None and ant is not None:
            if ant == 0:
                delta = "+0,0%" if valor == 0 else "n/a"
            else:
                pct = (valor / ant - 1) * 100
                sinal = "+" if pct > 0 else ""
                delta = f"{sinal}{pct:,.1f}%".replace(".", ",")
            kpi_card(label, fmt_br(valor, prefix="R$", precision=2), tip=tip, delta=delta, delta_dir=_delta_dir(delta))
        else:
            kpi_card(label, fmt_br(valor, prefix="R$", precision=2), tip=tip)

    c1, c2, c3 = st.columns(3, gap="small")
    with c1:
        _kpi_com_delta("Receita realizada", receitas, r2, TIP_REC)
    with c2:
        _kpi_com_delta("Despesas realizadas", despesas, d2, TIP_DESP)
    with c3:
        _kpi_com_delta("Saldo do Mês (ex-transf.)", saldo, s2, TIP_SALDO)

    if mes_cmp:
        st.caption(f"Δ% vs **{mes_cmp}**. Gráficos de categoria abaixo são só do mês base (**{mes_caixa}**).")
    else:
        st.caption(f"Exibindo somente o mês base (**{mes_caixa}**).")

    if not transf.empty:
        st.caption(
            f"Transferências internas excluídas dos totais "
            f"(líquido no mês: {fmt_br(net_transf, prefix='R$', precision=2)})."
        )
    if abs(op_info["nao_op_entradas"]) > 0.01 or abs(op_info["nao_op_saidas"]) > 0.01:
        st.caption(
            "Movimentações não operacionais (Empréstimos/Retiradas, fora do EBITDA): "
            f"entradas {fmt_br(op_info['nao_op_entradas'], prefix='R$', precision=2)} · "
            f"saídas {fmt_br(op_info['nao_op_saidas'], prefix='R$', precision=2)} · "
            f"saldo operacional (sem não op.) {fmt_br(op_info['saldo_op'], prefix='R$', precision=2)}."
        )

    # --- 1) Despesas (mês base) ---
    with ef_card():
        st.markdown(f"#### Despesas por categoria — {mes_caixa}")
        st.caption("Só saídas do mês base (valores em módulo).")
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

    # --- 2) Entradas — barras horizontais + Outros ---
    with ef_card():
        st.markdown(f"#### Entradas por categoria — {mes_caixa}")
        st.caption("Só entradas do mês base. Top categorias + “Outros” (cauda agrupada).")
        if df_ent.empty:
            st.info("Sem entradas classificadas no mês base.")
        else:
            df_plot_e = _agrupar_entradas(df_ent)
            df_plot_e = df_plot_e.sort_values("Valor (R$)", ascending=True)
            fig_ent = px.bar(
                df_plot_e,
                x="Valor (R$)",
                y="Macro_Categoria",
                orientation="h",
                text=df_plot_e["Valor (R$)"].apply(lambda x: fmt_br(x, prefix="R$", precision=2)),
                title="",
                color_discrete_sequence=[ACCENT],
            )
            fig_ent.update_traces(textposition="outside", cliponaxis=False)
            fig_ent.update_layout(
                xaxis_title="Valor (R$)",
                yaxis_title="",
                margin=dict(t=40, l=10, r=80, b=40),
                height=max(360, 28 * len(df_plot_e) + 80),
            )
            aplicar_tema_plotly(fig_ent)
            st.plotly_chart(fig_ent, use_container_width=True)

    # --- 3) Comparativo total (só se houver cmp) ---
    if mes_cmp:
        with ef_card():
            st.markdown("#### Comparativo total (Receita × Despesas × Saldo)")
            st.caption(f"Totais de **{mes_caixa}** vs **{mes_cmp}**.")
            rows = [
                {"Período": mes_caixa, "Métrica": "Receita", "Valor": receitas},
                {"Período": mes_caixa, "Métrica": "Despesas", "Valor": despesas},
                {"Período": mes_caixa, "Métrica": "Saldo", "Valor": saldo},
                {"Período": mes_cmp, "Métrica": "Receita", "Valor": r2},
                {"Período": mes_cmp, "Métrica": "Despesas", "Valor": d2},
                {"Período": mes_cmp, "Métrica": "Saldo", "Valor": s2},
            ]
            df_cmp = pd.DataFrame(rows)
            fig_cmp = px.bar(
                df_cmp,
                x="Métrica",
                y="Valor",
                color="Período",
                barmode="group",
                text=df_cmp["Valor"].apply(lambda x: fmt_br(x, prefix="R$", precision=2)),
                color_discrete_sequence=[FOREST, MINT],
            )
            fig_cmp.update_traces(textposition="outside", cliponaxis=False)
            fig_cmp.update_layout(yaxis_title="Valor (R$)", xaxis_title="", margin=dict(t=90))
            aplicar_tema_plotly(fig_cmp)
            st.plotly_chart(fig_cmp, use_container_width=True)

    # --- Tabela mês base ---
    with ef_card():
        st.markdown(f"#### Detalhamento — {mes_caixa}")
        df_listagem = df_dre[["Macro_Categoria", "Valor (R$)"]].copy()
        df_listagem["Grupo"] = df_listagem["Macro_Categoria"].apply(grupo_macro)
        df_listagem["Valor"] = df_listagem["Valor (R$)"].apply(
            lambda x: fmt_br(x, prefix="R$", precision=2)
        )
        st.dataframe(
            df_listagem[["Macro_Categoria", "Grupo", "Valor"]],
            use_container_width=True,
            hide_index=True,
        )

    sheets = {"DRE_Mes_Base": df_dre}
    if mes_cmp:
        sheets["DRE_Mes_Comparacao"] = df_dre_mes(df_caixa, mes_cmp)
        sheets["Totais"] = pd.DataFrame(
            [
                {"Mês": mes_caixa, "Receita": receitas, "Despesas": despesas, "Saldo": saldo},
                {"Mês": mes_cmp, "Receita": r2, "Despesas": d2, "Saldo": s2},
            ]
        )
    else:
        sheets["Totais"] = pd.DataFrame(
            [{"Mês": mes_caixa, "Receita": receitas, "Despesas": despesas, "Saldo": saldo}]
        )
    download_excel_button(
        "Baixar DRE de caixa (Excel)",
        sheets,
        file_name=f"caixa_{str(mes_caixa).replace('/', '-')}.xlsx",
        key="caixa_dl_excel",
    )
