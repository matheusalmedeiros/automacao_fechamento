"""Módulo C — Simulador / Forecast (Run-Rate)."""
from __future__ import annotations

from typing import Callable

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from dateutil.relativedelta import relativedelta
from scipy.stats import linregress

from ui.components import ef_card, section_header
from ui.export_excel import download_excel_button
from ui.theme import ACCENT, FOREST, MINT, MINT_BRIGHT, aplicar_tema_plotly

TIP_ROB = (
    "Receita operacional bruta projetada para o mês. "
    "Run-rate do período atual escalado pelos dias úteis e ajustado pela diferença vs último trimestre."
)
TIP_PAINEL = (
    "Complete variáveis que ainda não vêm do FCERTA. "
    "Esses inputs alimentam despesas % sobre ROB, fixos e a DRE projetada abaixo."
)


def render_forecast(
    df_historico: pd.DataFrame,
    df_atual: pd.DataFrame,
    periodo_selecionado: str,
    dt_base,
    fmt_br: Callable,
) -> None:
    section_header(
        "Simulador / Forecast",
        "Histórico de meses cheios + projeção de DRE pelo ritmo atual (run-rate).",
        tip=TIP_PAINEL,
        kicker="Projeção",
    )

    st.info(
        "Duas camadas: (1) estatística só com meses oficiais fechados; "
        "(2) DRE projetada com ritmo do período atual e hipóteses que você preenche no painel."
    )

    with ef_card():
        st.subheader("1. Análise Estatística (Histórico Oficial)")
        omitir_ultimo = st.toggle(
            "Omitir último mês da análise (usar se o mês atual estiver incompleto)",
            key="fc_omitir_ultimo",
        )

        idx_max = df_historico.groupby(["Nome da Loja", "Mês/Ano"])["Data Fim DT"].idxmax()
        df_meses_cheios = df_historico.loc[idx_max].copy()

        df_agrupado_mes = (
            df_meses_cheios.groupby("Mês/Ano")
            .agg({"Venda Total": "sum", "Margem Bruta Total": "sum", "Data Fim DT": "max"})
            .reset_index()
            .sort_values("Data Fim DT")
        )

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

                fig_forecast = go.Figure()
                fig_forecast.add_trace(
                    go.Scatter(
                        x=df_agrupado_mes["Mês_Exibicao"],
                        y=y_vendas,
                        mode="lines+markers+text",
                        name="Realizado",
                        line=dict(color=FOREST, width=3),
                        text=[fmt_br(v) for v in y_vendas],
                        textposition="top center",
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
                        textposition="bottom center",
                    )
                )
                aplicar_tema_plotly(fig_forecast)
                st.plotly_chart(fig_forecast, use_container_width=True)

    with ef_card():
        st.subheader("2. Simulador DRE Projetada (Run-Rate)")
        st.caption(
            f"Ritmo do período {periodo_selecionado} projetado para o mês cheio, "
            "com ajuste pelas quebras do último trimestre informado no painel."
        )

        ultimos_3_meses = [(dt_base - relativedelta(months=i)).strftime("%m/%Y") for i in range(1, 4)]
        df_trimestre = df_meses_cheios[df_meses_cheios["Mês/Ano"].isin(ultimos_3_meses)]

        dias_uteis_periodo = df_atual["Qtde Dias Uteis"].max()
        faturamento_atual = (df_atual["Venda Revenda"].sum() + df_atual["Venda Requisição"].sum()) - (
            df_atual["DESC VER"].sum() + df_atual["DESC REQ"].sum()
        )
        cmv_req_atual = df_atual["CMV Requisicao Final"].sum()
        cmv_rev_atual = df_atual["CMV Revenda"].sum()

        fat_trimestre = (df_trimestre["Venda Revenda"].sum() + df_trimestre["Venda Requisição"].sum()) - (
            df_trimestre["DESC VER"].sum() + df_trimestre["DESC REQ"].sum()
        )
        cmv_req_trimestre = df_trimestre["CMV Requisicao Final"].sum()
        cmv_rev_trimestre = df_trimestre["CMV Revenda"].sum()

        st.markdown("#### Painel de controle")
        st.caption(
            "Informe trimestre, % variáveis sobre ROB e despesas fixas. "
            "O botão calcula a DRE sem gravar nada no banco."
        )
        col1, col2, col3 = st.columns(3)
        with col1:
            st.markdown("**Variáveis do Trimestre**")
            csp_mani_tri = st.number_input("CSP Manipulação Último Tri (R$):", value=0.0, key="fc_csp")
            cmv_ind_tri = st.number_input("CMV Industrializado Último Tri (R$):", value=0.0, key="fc_cmv_ind")
            rec_total_tri = st.number_input("Recebimento Total Último Tri (R$):", value=0.0, key="fc_rec")
            dias_uteis_mes = st.number_input("Dias Úteis Totais deste Mês:", value=22, min_value=1, key="fc_du")
        with col2:
            st.markdown("**% Despesas Variáveis (ROB)**")
            p_mkt_dig = st.number_input("% Marketing Digital:", value=2.0, key="fc_mkt") / 100
            p_imp = st.number_input("% Impostos (PIS/COFINS/ISS/ICMS):", value=8.5, key="fc_imp") / 100
            p_postais = st.number_input("% Despesas Postais:", value=1.0, key="fc_post") / 100
            p_comissao = st.number_input("% Comissão Vendas:", value=3.0, key="fc_com") / 100
            p_cartao = st.number_input("% Taxa Cartão:", value=2.5, key="fc_cart") / 100
            p_mkt_parc = st.number_input("% Mkt Parceiros:", value=1.0, key="fc_mktp") / 100
            p_dev = st.number_input("% Devoluções:", value=0.5, key="fc_dev") / 100
        with col3:
            st.markdown("**Despesas Fixas e Outros**")
            fixo_pessoal = st.number_input("Pessoal + Encargos + Terceiros (R$):", value=0.0, key="fc_pes")
            fixo_infra = st.number_input("Aluguel/Luz/Gerais/Transporte (R$):", value=0.0, key="fc_infra")
            fixo_outros = st.number_input("Mkt Sazonal/Bens/Tarifas (R$):", value=0.0, key="fc_out")
            depreciacao = st.number_input("Depreciação (R$):", value=0.0, key="fc_dep")
            p_ir_csll = st.number_input("% IR e CSLL:", value=4.0, key="fc_ir") / 100
            rec_fin = st.number_input("Receita Financeira (R$):", value=0.0, key="fc_rfin")
            desp_fin = st.number_input("Despesas Financeiras (R$):", value=0.0, key="fc_dfin")
            p_juros_ant = st.number_input("% Juros Antecipação:", value=1.5, key="fc_juros") / 100

        if st.button("Calcular Forecast (DRE)", type="primary", key="fc_calcular"):
            if dias_uteis_periodo == 0:
                st.error("Erro: Período Atual tem 0 Dias Úteis mapeados.")
            else:
                fc_cmv_req = (cmv_req_atual / dias_uteis_periodo) * dias_uteis_mes
                fc_cmv_rev = (cmv_rev_atual / dias_uteis_periodo) * dias_uteis_mes
                fc_recebimento = (faturamento_atual / dias_uteis_periodo) * dias_uteis_mes

                dif_cmv_req = (csp_mani_tri / cmv_req_trimestre) - 1 if cmv_req_trimestre > 0 else 0
                dif_cmv_rev = (cmv_ind_tri / cmv_rev_trimestre) - 1 if cmv_rev_trimestre > 0 else 0
                dif_recebimento = (rec_total_tri / fat_trimestre) - 1 if fat_trimestre > 0 else 0

                rob = (1 + dif_recebimento) * fc_recebimento
                cmv_mat = -(1 + dif_cmv_rev) * fc_cmv_rev
                csp_mat = -(1 + dif_cmv_req) * fc_cmv_req

                mkt_dig = -(rob * p_mkt_dig)
                impostos = -(rob * p_imp)
                postais = -(rob * p_postais)
                comissao = -(rob * p_comissao)
                cartao = -(rob * p_cartao)
                mkt_parc = -(rob * p_mkt_parc)
                dev = -(rob * p_dev)

                gasto_variavel = cmv_mat + csp_mat + mkt_dig + impostos + postais + comissao + cartao + mkt_parc + dev
                margem_contrib = rob + gasto_variavel

                gasto_fixo = -(fixo_pessoal + fixo_infra + fixo_outros)
                ebitda = margem_contrib + gasto_fixo

                ir_csll = -(rob * p_ir_csll)
                juros_ant = -(rob * p_juros_ant)

                lucro_liquido = ebitda - depreciacao + ir_csll + rec_fin - desp_fin + juros_ant
                markup = rob / abs(cmv_mat + csp_mat) if (cmv_mat + csp_mat) != 0 else 0

                linhas_dre = [
                    {"Conta": "Receita Operacional Bruta (ROB)", "Valor": rob, "Dif % (Trimestre)": f"{dif_recebimento*100:.1f}%"},
                    {"Conta": "(-) CMV Materiais", "Valor": cmv_mat, "Dif % (Trimestre)": f"{dif_cmv_rev*100:.1f}%"},
                    {"Conta": "(-) CSP Materiais", "Valor": csp_mat, "Dif % (Trimestre)": f"{dif_cmv_req*100:.1f}%"},
                    {"Conta": "(-) Mkt Digital", "Valor": mkt_dig, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Impostos s/ Venda", "Valor": impostos, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Despesas Postais", "Valor": postais, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Comissão", "Valor": comissao, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Taxa de Cartão", "Valor": cartao, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Mkt Parceiros", "Valor": mkt_parc, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Devoluções", "Valor": dev, "Dif % (Trimestre)": "-"},
                    {"Conta": "(=) Gasto Variável Total", "Valor": gasto_variavel, "Dif % (Trimestre)": "-"},
                    {"Conta": "(=) MARGEM DE CONTRIBUIÇÃO", "Valor": margem_contrib, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Gasto Fixo Total", "Valor": gasto_fixo, "Dif % (Trimestre)": "-"},
                    {"Conta": "(=) EBITDA", "Valor": ebitda, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Depreciação", "Valor": -depreciacao, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) IR e CSLL", "Valor": ir_csll, "Dif % (Trimestre)": "-"},
                    {"Conta": "(+) Receita Financeira", "Valor": rec_fin, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Despesas Financeiras", "Valor": -desp_fin, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Juros Antecipação", "Valor": juros_ant, "Dif % (Trimestre)": "-"},
                    {"Conta": "(=) LUCRO LÍQUIDO", "Valor": lucro_liquido, "Dif % (Trimestre)": "-"},
                    {"Conta": "MARKUP GERAL (Multiplicador)", "Valor": markup, "Dif % (Trimestre)": "-"},
                ]

                df_dre = pd.DataFrame(linhas_dre)

                def estilizador_dre(val):
                    if isinstance(val, float):
                        if val == markup:
                            return f"{val:.2f}x"
                        return fmt_br(val)
                    return val

                df_dre["Valor Projetado"] = df_dre["Valor"].apply(estilizador_dre)
                from ui.components import tooltip_label

                st.markdown("### Demonstração de Resultado (Projeção)")
                st.markdown(
                    f"<div style='margin-bottom:0.5rem;'>{tooltip_label('O que é o ROB', TIP_ROB)}</div>",
                    unsafe_allow_html=True,
                )
                st.dataframe(
                    df_dre[["Conta", "Valor Projetado", "Dif % (Trimestre)"]],
                    use_container_width=True,
                    hide_index=True,
                )
                download_excel_button(
                    "Baixar DRE projetada (Excel)",
                    {"DRE_Projetada": df_dre[["Conta", "Valor", "Dif % (Trimestre)"]]},
                    file_name=f"forecast_dre_{str(periodo_selecionado).replace('/', '-')}.xlsx",
                    key="forecast_dl_dre",
                )
