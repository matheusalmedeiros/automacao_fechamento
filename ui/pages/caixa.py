"""Fluxo de Caixa (Conta Azul) — KPIs + gráficos + comparação opcional."""
from __future__ import annotations

from typing import Callable, Optional, Tuple

import pandas as pd
import plotly.express as px
import streamlit as st

from ui.caixa_metrics import df_dre_mes, grupo_macro, totais_mes, totais_operacionais_mes
from ui.components import _esc_md, ef_card, kpi_card, section_header
from ui.export_excel import download_excel_button
from ui.theme import (
    ACCENT,
    AMBER,
    BORDER_DARK,
    DANGER,
    FOREST,
    MINT,
    MINT_BRIGHT,
    MUTED,
    _theme_type,
    aplicar_tema_plotly,
    hex_to_rgba,
)


def _desativar_spikes_e_hover_unico(fig) -> None:
    fig.update_layout(hovermode="closest")
    fig.update_xaxes(showspikes=False)
    fig.update_yaxes(showspikes=False)


def construir_fig_despesas_caixa(df_desp_op: pd.DataFrame, fmt_br: Callable):
    dark = _theme_type() == "dark"
    df_plot_d = df_desp_op.sort_values("Valor Abs", ascending=False)
    cor_desp = hex_to_rgba(DANGER, 0.82) if dark else DANGER
    fig_desp = px.bar(
        df_plot_d,
        x="Macro_Categoria",
        y="Valor Abs",
        text=df_plot_d["Valor Abs"].apply(lambda x: fmt_br(x, prefix="R$ ", precision=2)),
        title="",
        color_discrete_sequence=[cor_desp],
    )
    fig_desp.update_traces(textposition="outside", cliponaxis=False)
    aplicar_tema_plotly(fig_desp)
    fig_desp.update_layout(height=368, xaxis_tickangle=-45, yaxis_title="Valor (R$)", xaxis_title="")
    _desativar_spikes_e_hover_unico(fig_desp)
    return fig_desp


def construir_fig_entradas_caixa(df_ent: pd.DataFrame, fmt_br: Callable):
    dark = _theme_type() == "dark"
    df_plot_e = _agrupar_entradas(df_ent)
    df_plot_e = df_plot_e.sort_values("Valor (R$)", ascending=True)
    max_ent = float(df_plot_e["Valor (R$)"].max()) if not df_plot_e.empty else 0.0
    fig_ent = px.bar(
        df_plot_e,
        x="Valor (R$)",
        y="Macro_Categoria",
        color="Grupo",
        orientation="h",
        text=df_plot_e["Valor (R$)"].apply(lambda x: fmt_br(x, prefix="R$ ", precision=2)),
        title="",
        color_discrete_map={
            "Operacional": MINT if dark else FOREST,
            "Não operacional": AMBER,
            "Abaixo do EBITDA": hex_to_rgba(AMBER, 0.65 if dark else 0.68),
            "Ajuste/Estorno": hex_to_rgba(DANGER, 0.85 if dark else 0.82),
            "Outros": BORDER_DARK if dark else MUTED,
        },
    )
    fig_ent.update_traces(textposition="outside", cliponaxis=False)
    aplicar_tema_plotly(fig_ent)
    if max_ent > 0:
        fig_ent.update_xaxes(range=[0, max_ent * 1.28])
    fig_ent.update_layout(
        xaxis_title="Valor (R$)",
        yaxis_title="",
        margin=dict(t=40, l=10, r=125, b=40),
        height=max(368, 32 * len(df_plot_e) + 80),
    )
    _desativar_spikes_e_hover_unico(fig_ent)
    return fig_ent


def construir_fig_comparativo_caixa(df_cmp: pd.DataFrame, fmt_br: Callable):
    dark = _theme_type() == "dark"
    cores_cmp = [MINT_BRIGHT, ACCENT] if dark else [FOREST, MINT]
    fig_cmp = px.bar(
        df_cmp,
        x="Métrica",
        y="Valor",
        color="Período",
        barmode="group",
        text=df_cmp["Valor"].apply(lambda x: fmt_br(x, prefix="R$ ", precision=2)),
        color_discrete_sequence=cores_cmp,
    )
    fig_cmp.update_traces(textposition="outside", cliponaxis=False)
    aplicar_tema_plotly(fig_cmp)
    fig_cmp.update_layout(height=368, yaxis_title="Valor (R$)", xaxis_title="", margin=dict(t=90))
    _desativar_spikes_e_hover_unico(fig_cmp)
    return fig_cmp

TIP_EBITDA = (
    "Resultado operacional de caixa (Entradas Op. − Saídas Op.). "
    "Exclui financeiras, juros, IR/CSLL, empréstimos, retiradas e transferências."
)
TIP_ABAIXO = (
    "Somatório líquido de itens abaixo do EBITDA e não operacionais: "
    "financeiras, juros de antecipação, rendimentos, IR/CSLL, empréstimos e retiradas de sócios."
)
TIP_SALDO = (
    "Saldo líquido do mês em regime de caixa (ex-transferências). "
    "EBITDA Caixa (Operacional) + Abaixo do EBITDA / Não Op."
)

OPCAO_SEM_CMP = "— (somente mês base)"
TOP_N_ENTRADAS = 12
_ORDEM_GRUPO = {"Operacional": 0, "Abaixo do EBITDA": 1, "Não operacional": 2}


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
    df["Grupo"] = df["Macro_Categoria"].apply(
        lambda c: "Ajuste/Estorno" if c == "DEVOLUCOES" else grupo_macro(c)
    )
    df["Macro_Categoria"] = df["Macro_Categoria"].apply(
        lambda c: "DEVOLUCOES (Ajuste/Estorno líquido)" if c == "DEVOLUCOES" else c
    )
    if len(df) <= top_n:
        return df
    head = df.iloc[:top_n]
    tail_sum = float(df.iloc[top_n:]["Valor (R$)"].sum())
    outros = pd.DataFrame([{"Macro_Categoria": "Outros", "Valor (R$)": tail_sum, "Grupo": "Outros"}])
    return pd.concat([head[["Macro_Categoria", "Valor (R$)", "Grupo"]], outros], ignore_index=True)


def render_caixa(
    df_caixa: pd.DataFrame,
    fmt_br: Callable,
    calcular_variacao_fn: Optional[Callable] = None,
) -> None:
    section_header(
        "Fluxo de Caixa",
        "Separação clara entre EBITDA Caixa (Operacional), itens abaixo do EBITDA / não operacionais e Saldo Líquido.",
        tip="Visão Conta Azul em regime de caixa. Transferências internas ficam fora dos totais.",
        kicker="Conta Azul",
    )

    if df_caixa is None or df_caixa.empty:
        st.info("Sem dados de caixa sincronizados para este período. Verifique o status do sync automático do Conta Azul.")
        return

    meses_caixa = sorted(
        df_caixa["Mês/Ano"].unique(),
        key=lambda m: pd.to_datetime(m, format="%m/%Y"),
    )

    col_m1, col_m2 = st.columns(2, gap="small")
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
    op_info = totais_operacionais_mes(df_caixa, mes_caixa)
    df_ent, df_desp = _split_ent_desp(df_dre)

    op_cmp = totais_operacionais_mes(df_caixa, mes_cmp) if mes_cmp else None

    transf = df_caixa[
        (df_caixa["Mês/Ano"] == mes_caixa) & (df_caixa["Macro_Categoria"] == "TRANSFERENCIAS")
    ]
    net_transf = float(transf["Valor (R$)"].sum()) if not transf.empty else 0.0

    def _kpi_com_delta(label: str, valor: float, ant: Optional[float], tip: str) -> None:
        if mes_cmp is not None and ant is not None and calcular_variacao_fn:
            delta = calcular_variacao_fn(valor, ant)
            kpi_card(label, fmt_br(valor, prefix="R$ ", precision=2), tip=tip, delta=delta, delta_dir=_delta_dir(delta))
        elif mes_cmp is not None and ant is not None:
            if ant == 0:
                delta = "+0,0%" if valor == 0 else "n/a"
            else:
                pct = (valor / ant - 1) * 100
                sinal = "+" if pct > 0 else ""
                delta = f"{sinal}{pct:,.1f}%".replace(".", ",")
            kpi_card(label, fmt_br(valor, prefix="R$ ", precision=2), tip=tip, delta=delta, delta_dir=_delta_dir(delta))
        else:
            kpi_card(label, fmt_br(valor, prefix="R$ ", precision=2), tip=tip)

    c1, c2, c3 = st.columns(3, gap="small")
    with c1:
        _kpi_com_delta(
            "EBITDA Caixa (Operacional)",
            op_info["ebitda_caixa"],
            op_cmp["ebitda_caixa"] if op_cmp else None,
            TIP_EBITDA,
        )
    with c2:
        _kpi_com_delta(
            "Abaixo do EBITDA / Não Op.",
            op_info["abaixo_ebitda_liquido"],
            op_cmp["abaixo_ebitda_liquido"] if op_cmp else None,
            TIP_ABAIXO,
        )
    with c3:
        _kpi_com_delta(
            "Saldo Líquido do Mês",
            op_info["saldo_liquido"],
            op_cmp["saldo_liquido"] if op_cmp else None,
            TIP_SALDO,
        )

    if op_info["ebitda_caixa"] < -0.01 and op_info["saldo_liquido"] >= 0:
        st.warning(
            _esc_md(
                f"Atenção ({mes_caixa}): EBITDA Caixa operacional negativo "
                f"({fmt_br(op_info['ebitda_caixa'], prefix='R$ ', precision=2)}) compensado por itens "
                f"abaixo do EBITDA / não operacionais "
                f"({fmt_br(op_info['abaixo_ebitda_liquido'], prefix='R$ ', precision=2)}), "
                f"gerando saldo líquido positivo ({fmt_br(op_info['saldo_liquido'], prefix='R$ ', precision=2)})."
            )
        )

    if mes_cmp:
        st.caption(f"Δ% vs **{mes_cmp}**. Gráficos de categoria abaixo são só do mês base (**{mes_caixa}**).")
    else:
        st.caption(f"Exibindo somente o mês base (**{mes_caixa}**).")

    st.caption(
        _esc_md(
            f"Operacional ({mes_caixa}) — "
            f"Entradas Op.: {fmt_br(op_info['receitas_op'], prefix='R$ ', precision=2)} · "
            f"Saídas Op.: {fmt_br(op_info['despesas_op'], prefix='R$ ', precision=2)} · "
            f"EBITDA Caixa: {fmt_br(op_info['ebitda_caixa'], prefix='R$ ', precision=2)}."
        )
    )

    det_abaixo_partes = []
    if abs(op_info["abaixo_fin_ir"]) > 0.01:
        det_abaixo_partes.append(
            f"Financeiras/Juros/IR: {fmt_br(op_info['abaixo_fin_ir'], prefix='R$ ', precision=2)}"
        )
    if abs(op_info["emprestimos"]) > 0.01:
        det_abaixo_partes.append(
            f"Empréstimos/Financiamentos: {fmt_br(op_info['emprestimos'], prefix='R$ ', precision=2)}"
        )
    if abs(op_info["retiradas"]) > 0.01:
        det_abaixo_partes.append(
            f"Retiradas de Sócios: {fmt_br(op_info['retiradas'], prefix='R$ ', precision=2)}"
        )
    if det_abaixo_partes:
        st.caption(_esc_md("Abaixo do EBITDA / Não operacional — " + " · ".join(det_abaixo_partes) + "."))

    if not transf.empty:
        st.caption(
            _esc_md(
                f"Transferências internas excluídas dos totais "
                f"(líquido no mês: {fmt_br(net_transf, prefix='R$ ', precision=2)})."
            )
        )

    # --- 1) Despesas operacionais (mês base) ---
    with ef_card():
        st.markdown(f"#### Despesas operacionais por categoria — {mes_caixa}")
        df_desp_op = (
            df_desp[df_desp["Macro_Categoria"].apply(grupo_macro) == "Operacional"].copy()
            if not df_desp.empty
            else df_desp
        )
        df_desp_fora = (
            df_desp[df_desp["Macro_Categoria"].apply(grupo_macro) != "Operacional"].copy()
            if not df_desp.empty
            else pd.DataFrame()
        )
        if not df_desp_fora.empty:
            tot_fora = float(df_desp_fora["Valor Abs"].sum())
            st.caption(
                _esc_md(
                    "Somente saídas operacionais (em módulo). "
                    f"Saídas abaixo do EBITDA / não operacionais ({fmt_br(tot_fora, prefix='R$ ', precision=2)}) "
                    "não inflam este gráfico e aparecem separadas no Detalhamento abaixo."
                )
            )
        else:
            st.caption("Somente saídas operacionais do mês base (valores em módulo).")
        if df_desp_op.empty:
            st.info("Sem despesas operacionais classificadas no mês base.")
        else:
            fig_desp = construir_fig_despesas_caixa(df_desp_op, fmt_br)
            st.plotly_chart(fig_desp, width="stretch")

    # --- 2) Entradas — barras horizontais + Outros ---
    with ef_card():
        st.markdown(f"#### Entradas por categoria — {mes_caixa}")
        st.caption("Entradas do mês base separadas por Grupo (Top categorias + “Outros”).")
        if df_ent.empty:
            st.info("Sem entradas classificadas no mês base.")
        else:
            fig_ent = construir_fig_entradas_caixa(df_ent, fmt_br)
            st.plotly_chart(fig_ent, width="stretch")

    # --- 3) Comparativo total (só se houver cmp) ---
    if mes_cmp and op_cmp:
        with ef_card():
            st.markdown("#### Comparativo total (EBITDA Caixa × Abaixo do EBITDA × Saldo Líquido)")
            st.caption(f"Totais de **{mes_caixa}** vs **{mes_cmp}**.")
            rows = [
                {"Período": mes_caixa, "Métrica": "EBITDA Caixa", "Valor": op_info["ebitda_caixa"]},
                {"Período": mes_caixa, "Métrica": "Abaixo EBITDA / Não Op.", "Valor": op_info["abaixo_ebitda_liquido"]},
                {"Período": mes_caixa, "Métrica": "Saldo Líquido", "Valor": op_info["saldo_liquido"]},
                {"Período": mes_cmp, "Métrica": "EBITDA Caixa", "Valor": op_cmp["ebitda_caixa"]},
                {"Período": mes_cmp, "Métrica": "Abaixo EBITDA / Não Op.", "Valor": op_cmp["abaixo_ebitda_liquido"]},
                {"Período": mes_cmp, "Métrica": "Saldo Líquido", "Valor": op_cmp["saldo_liquido"]},
            ]
            df_cmp = pd.DataFrame(rows)
            fig_cmp = construir_fig_comparativo_caixa(df_cmp, fmt_br)
            st.plotly_chart(fig_cmp, width="stretch")

    # --- Tabela mês base ---
    with ef_card():
        st.markdown(f"#### Detalhamento — {mes_caixa}")
        df_listagem = df_dre[["Macro_Categoria", "Valor (R$)"]].copy()
        df_listagem["Grupo"] = df_listagem["Macro_Categoria"].apply(grupo_macro)
        df_listagem["_ord_g"] = df_listagem["Grupo"].map(_ORDEM_GRUPO).fillna(9)
        df_listagem = df_listagem.sort_values(["_ord_g", "Valor (R$)"], ascending=[True, True])
        df_listagem["Valor"] = df_listagem["Valor (R$)"].apply(
            lambda x: fmt_br(x, prefix="R$ ", precision=2)
        )
        st.dataframe(
            df_listagem[["Macro_Categoria", "Grupo", "Valor"]],
            width="stretch",
            hide_index=True,
        )

    sheets = {"DRE_Mes_Base": df_dre}
    if mes_cmp and op_cmp:
        sheets["DRE_Mes_Comparacao"] = df_dre_mes(df_caixa, mes_cmp)
        sheets["Totais"] = pd.DataFrame(
            [
                {
                    "Mês": mes_caixa,
                    "Entradas Op.": op_info["receitas_op"],
                    "Saídas Op.": op_info["despesas_op"],
                    "EBITDA Caixa": op_info["ebitda_caixa"],
                    "Abaixo EBITDA / Não Op.": op_info["abaixo_ebitda_liquido"],
                    "Saldo Líquido": op_info["saldo_liquido"],
                },
                {
                    "Mês": mes_cmp,
                    "Entradas Op.": op_cmp["receitas_op"],
                    "Saídas Op.": op_cmp["despesas_op"],
                    "EBITDA Caixa": op_cmp["ebitda_caixa"],
                    "Abaixo EBITDA / Não Op.": op_cmp["abaixo_ebitda_liquido"],
                    "Saldo Líquido": op_cmp["saldo_liquido"],
                },
            ]
        )
    else:
        sheets["Totais"] = pd.DataFrame(
            [
                {
                    "Mês": mes_caixa,
                    "Entradas Op.": op_info["receitas_op"],
                    "Saídas Op.": op_info["despesas_op"],
                    "EBITDA Caixa": op_info["ebitda_caixa"],
                    "Abaixo EBITDA / Não Op.": op_info["abaixo_ebitda_liquido"],
                    "Saldo Líquido": op_info["saldo_liquido"],
                }
            ]
        )
    download_excel_button(
        "Baixar DRE de caixa (Excel)",
        sheets,
        file_name=f"caixa_{str(mes_caixa).replace('/', '-')}.xlsx",
        key="caixa_dl_excel",
    )
