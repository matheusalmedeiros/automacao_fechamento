"""Módulo B — Visão Operacional (BI + Matriz + Auditoria + Tutorial POP)."""
from __future__ import annotations

from typing import Callable, Dict, Optional

import pandas as pd
import plotly.express as px
import streamlit as st
from dateutil.relativedelta import relativedelta

from ui.components import kpi_card, pill, section_header
from ui.export_excel import download_excel_button
from ui.theme import DANGER, SUCCESS, aplicar_tema_plotly, estilo_linha_stenix

METRICAS_VAR = [
    ("Venda Total", True),
    ("Margem Bruta Total", True),
    ("CMV Total", True),
    ("Desconto Total", True),
    ("Markup Total", False),
    ("Venda/DU", True),
]

COLS_STICKY = [
    "Nome da Loja",
    "Venda Total",
    "Margem Bruta Total",
    "CMV Total",
    "Markup Total",
    "Venda/DU",
]

JANELAS_FIG1 = ["Dia", "Semana", "Mês", "3 meses", "6 meses", "Ano", "Todo período"]


def _formatar_celula(coluna, valor, fmt_br: Callable):
    if pd.isna(valor):
        return "-"
    if coluna == "% Desconto":
        return f"{valor * 100:,.0f}%"
    if coluna == "Markup Total":
        return f"{valor:,.2f}".replace(".", ",")
    if coluna == "Qtde Dias Uteis":
        return f"{valor:,.1f}".replace(".", ",")
    if coluna in ["Filial de Origem", "Semana do ano"]:
        return str(int(valor))
    if isinstance(valor, (float, int)):
        if round(float(valor), 2) == 0:
            return "R$ -"
        return fmt_br(valor, precision=2)
    return valor


def _delta_pct(atual: float, anterior: float) -> str:
    if anterior == 0:
        return "—" if atual == 0 else "n/a"
    pct = (atual / anterior - 1) * 100
    sinal = "+" if pct > 0 else ""
    return f"{sinal}{pct:,.1f}%".replace(".", ",")


def _matriz_comparativo_destaque(
    df_atual: pd.DataFrame,
    df_ant: pd.DataFrame,
    fmt_br: Callable,
    calcular_variacao_fn: Optional[Callable],
) -> pd.DataFrame:
    """Tabela só com Δ% / diferenças-chave (topo da aba Matriz)."""
    rows = []
    for col, _ in METRICAS_VAR:
        if col not in df_atual.columns:
            continue
        at = float(df_atual[col].sum()) if col in df_atual.columns else 0.0
        ant = float(df_ant[col].sum()) if df_ant is not None and not df_ant.empty and col in df_ant.columns else 0.0
        if calcular_variacao_fn:
            delta = calcular_variacao_fn(at, ant)
        else:
            delta = _delta_pct(at, ant)
        rows.append(
            {
                "Métrica": col,
                "Atual": fmt_br(at, precision=2) if col != "Markup Total" else f"{at:,.2f}".replace(".", ","),
                "Anterior": fmt_br(ant, precision=2) if col != "Markup Total" else f"{ant:,.2f}".replace(".", ","),
                "Δ%": delta,
                "Δ valor": fmt_br(at - ant, precision=2) if col != "Markup Total" else f"{(at - ant):,.2f}".replace(".", ","),
            }
        )
    return pd.DataFrame(rows)


def _matriz_com_variacao(
    df_atual: pd.DataFrame,
    df_ant: pd.DataFrame,
    fmt_br: Callable,
) -> pd.DataFrame:
    cols_base = [c for c in df_atual.columns if c not in ("Data Fim DT", "CMV Total", "Mês/Ano")]
    df_show = df_atual[cols_base].copy() if cols_base else df_atual.copy()

    if df_ant is None or df_ant.empty or "Nome da Loja" not in df_atual.columns:
        for c in df_show.columns:
            if c not in ["Data inicial", "Data Fim", "Nome da Loja", "CHECK1", "CHECK2"]:
                df_show[c] = df_show.apply(lambda row, col=c: _formatar_celula(col, row[col], fmt_br), axis=1)
        return df_show

    ant = df_ant.set_index("Nome da Loja")
    for col, _ in METRICAS_VAR:
        if col not in df_atual.columns or col not in df_ant.columns:
            continue
        vars_pct = []
        for _, row in df_atual.iterrows():
            loja = row["Nome da Loja"]
            atual = float(row[col]) if pd.notna(row[col]) else 0.0
            anterior = float(ant.loc[loja, col]) if loja in ant.index and pd.notna(ant.loc[loja, col]) else 0.0
            vars_pct.append(_delta_pct(atual, anterior))
        df_show[f"Δ% {col}"] = vars_pct

    for c in list(df_show.columns):
        if c.startswith("Δ%") or c in ["Data inicial", "Data Fim", "Nome da Loja", "CHECK1", "CHECK2"]:
            continue
        df_show[c] = df_show.apply(lambda row, col=c: _formatar_celula(col, row[col], fmt_br), axis=1)
    return df_show


def _estilo_variacao(df: pd.DataFrame):
    cols_delta = [c for c in df.columns if c.startswith("Δ%") or c == "Δ%"]
    if not cols_delta:
        return df

    def _color_cell(val):
        if not isinstance(val, str) or val in ("—", "n/a", ""):
            return ""
        if val.startswith("+"):
            return f"background-color: #E8F5E9; color: {SUCCESS}; font-weight: 600"
        if val.startswith("-"):
            return f"background-color: #FEE2E2; color: {DANGER}; font-weight: 600"
        return ""

    try:
        return df.style.map(_color_cell, subset=cols_delta)
    except Exception:
        return df


def _painel_sticky_keys(df_atual: pd.DataFrame, fmt_br: Callable) -> None:
    cols = [c for c in COLS_STICKY if c in df_atual.columns]
    if not cols:
        return
    st.markdown('<div class="ef-sticky-keys">', unsafe_allow_html=True)
    st.markdown(
        '<div class="ef-sticky-keys-title">Colunas-chave (sempre visíveis)</div>',
        unsafe_allow_html=True,
    )
    st.caption(
        "Painel fixo com as métricas principais do período atual. "
        "A matriz completa abaixo rola com todas as colunas — o Streamlit não congela colunas nativamente."
    )
    sticky = df_atual[cols].copy()
    for c in sticky.columns:
        if c == "Nome da Loja":
            continue
        sticky[c] = sticky.apply(lambda row, col=c: _formatar_celula(col, row[col], fmt_br), axis=1)
    st.dataframe(sticky, use_container_width=True, hide_index=True, height=min(280, int((len(sticky) + 1.5) * 36)))
    st.markdown("</div>", unsafe_allow_html=True)


def _filtrar_janela_vdu(df: pd.DataFrame, janela: str) -> pd.DataFrame:
    if df is None or df.empty or janela == "Todo período":
        return df
    df = df.copy()
    df["Data Fim DT"] = pd.to_datetime(df["Data Fim DT"], errors="coerce")
    df = df.dropna(subset=["Data Fim DT"]).sort_values("Data Fim DT")
    if df.empty:
        return df
    last = df["Data Fim DT"].max()
    mapa = {
        "Dia": relativedelta(days=0),
        "Semana": relativedelta(days=7),
        "Mês": relativedelta(months=1),
        "3 meses": relativedelta(months=3),
        "6 meses": relativedelta(months=6),
        "Ano": relativedelta(months=12),
    }
    delta = mapa.get(janela)
    if delta is None:
        return df
    if janela == "Dia":
        return df.iloc[[-1]]
    inicio = last - delta
    return df[df["Data Fim DT"] >= inicio]


def _render_fig1(figs: Dict, fmt_br: Callable) -> pd.DataFrame:
    df_vdu = figs.get("_df_vdu")
    var_vdu = figs.get("_var_vdu", "")
    if df_vdu is None or (isinstance(df_vdu, pd.DataFrame) and df_vdu.empty):
        st.info("Sem série histórica de Venda/DU.")
        return pd.DataFrame()

    janela = st.selectbox(
        "Janela do gráfico 1 (Venda/DU)",
        JANELAS_FIG1,
        index=JANELAS_FIG1.index("3 meses"),
        key="ops_fig1_janela",
        help="Filtra os pontos relativamente ao último Data Fim da série.",
    )
    df_plot = _filtrar_janela_vdu(df_vdu, janela)
    fig1 = px.line(
        df_plot,
        x="Data Fim",
        y="Venda/DU",
        markers=True,
        text=df_plot["Venda/DU"].apply(lambda x: fmt_br(x) if pd.notna(x) else ""),
        title=f"1. Venda/DU · {janela} · Δ {var_vdu}",
    )
    fig1.update_traces(textposition="top center", cliponaxis=False)
    estilo_linha_stenix(fig1)
    fig1.update_layout(xaxis_title="", yaxis_title="")
    aplicar_tema_plotly(fig1)
    st.plotly_chart(fig1, use_container_width=True)
    return df_plot


def _render_tutorial_pop() -> None:
    st.markdown('<div class="ef-card">', unsafe_allow_html=True)
    st.markdown("#### Tutorial POP — Formula Certa")
    st.caption("Procedimento operacional padrão para extrair dados das planilhas do Formula Certa (aba BD).")

    st.markdown("##### Dias úteis (aba BD)")
    st.markdown(
        """
- **Segunda a sexta:** 1,0 dia útil  
- **Sábado:** 0,2 dias úteis  
- **Domingo e feriados:** 0 (zero) dias úteis  
        """
    )

    st.markdown("##### Receita (aba BD)")
    st.markdown(
        """
1. **FC → Fechamento → Resumo do Movimento**
2. **Filtros:**
   - Emitir por Filial de Origem  
   - Filial de Origem = Todas  
   - Período: primeiro dia do mês ao último sábado (dos dois períodos)  
   - Considerar Vendas = Todas as efetuadas  
   - Considerar Data Entrada  
3. Pegar o **total líquido** da linha de varejo e da linha de requisições  
        """
    )

    st.markdown("##### CMV (aba BD)")
    st.markdown(
        """
1. **FC → Fechamento → CMV**
2. **Filtros:**
   - Emitir por Filial de Origem (todas as filiais)  
   - Selecionar por Data de Entrada  
   - Preço Compra  
   - Período: acumulado desde o início do mês (segunda a domingo)  
   - Relatório: sintético geral (lançar os valores na célula)  
   - Relatório: analítico receitas (detectar erros de valores)  
3. **Obs.:** exportar para o Excel e criar coluna diferença:  
   `= preço de compra > preço real`.  
   Se acusar verdadeiro, subtrair da célula **CMV REQUISIÇÃO** o valor do preço de compra  
   na filial correspondente ao número do protocolo.  
        """
    )
    st.markdown("</div>", unsafe_allow_html=True)


def render_operacional(
    df_atual: pd.DataFrame,
    df_ant: pd.DataFrame,
    figs: Dict,
    modo_auditoria: bool,
    fmt_br: Callable,
    periodo_selecionado: str = "",
    periodo_anterior: str = "",
    calcular_variacao_fn: Optional[Callable] = None,
) -> None:
    section_header(
        "Visão Operacional",
        "Gráficos BI, matriz por loja, checagens de CMV e tutorial POP Formula Certa.",
        tip="BI de competência FCERTA. Use os gráficos para tendência, a matriz para números e a auditoria para erros.",
        kicker="Business Intelligence",
    )

    tab_bi, tab_matriz, tab_aud, tab_pop = st.tabs(
        ["Gráficos BI", "Matriz Consolidada", "Auditoria", "Tutorial POP"]
    )

    with tab_bi:
        if not figs or not any(k.startswith("fig") for k in figs):
            st.info("Gráficos indisponíveis: escolha um período de comparação válido na barra superior.")
        else:
            st.markdown('<div class="ef-card">', unsafe_allow_html=True)
            df_fig1 = _render_fig1(figs, fmt_br)
            st.markdown("</div>", unsafe_allow_html=True)

            plot_keys = [f"fig{i}" for i in range(2, 12) if f"fig{i}" in figs]
            for key in plot_keys:
                aplicar_tema_plotly(figs[key])
                # Rankings horizontais precisam de mais espaço à esquerda para o nome da loja.
                if key in ("fig5", "fig8", "fig11"):
                    figs[key].update_layout(margin=dict(l=120, r=40, t=56, b=88))

            pairs = [
                ("fig2", "fig3"),
                ("fig4", "fig5"),
                ("fig6", "fig7"),
                ("fig8", "fig9"),
                ("fig10", "fig11"),
            ]
            for a, b in pairs:
                if a not in figs or b not in figs:
                    continue
                c1, c2 = st.columns(2)
                with c1:
                    st.markdown('<div class="ef-card">', unsafe_allow_html=True)
                    st.plotly_chart(figs[a], use_container_width=True)
                    st.markdown("</div>", unsafe_allow_html=True)
                with c2:
                    st.markdown('<div class="ef-card">', unsafe_allow_html=True)
                    st.plotly_chart(figs[b], use_container_width=True)
                    st.markdown("</div>", unsafe_allow_html=True)

            if df_fig1 is not None and not df_fig1.empty:
                download_excel_button(
                    "Baixar dados do gráfico 1 (Excel)",
                    {"Venda_DU": df_fig1.drop(columns=["Data Fim DT"], errors="ignore")},
                    file_name=f"ops_venda_du_{periodo_selecionado.replace('/', '-')}.xlsx",
                    key="ops_dl_fig1",
                )

    with tab_matriz:
        st.markdown('<div class="ef-card">', unsafe_allow_html=True)
        st.markdown("#### Comparativo (Δ%)")
        st.caption("Variação agregada do período base vs comparação — destaque antes da matriz completa.")
        df_cmp = _matriz_comparativo_destaque(df_atual, df_ant, fmt_br, calcular_variacao_fn)
        if df_cmp.empty:
            st.info("Sem métricas para comparativo.")
        else:
            # Cards rápidos das 3 principais
            top = df_cmp.head(3)
            cols = st.columns(len(top))
            for idx, (_, row) in enumerate(top.iterrows()):
                with cols[idx]:
                    d = str(row["Δ%"])
                    direction = "up" if d.startswith("+") else ("down" if d.startswith("-") else "flat")
                    kpi_card(str(row["Métrica"]), str(row["Atual"]), delta=d, delta_dir=direction)
            st.dataframe(_estilo_variacao(df_cmp), use_container_width=True, hide_index=True)
        st.markdown("</div>", unsafe_allow_html=True)

        _painel_sticky_keys(df_atual, fmt_br)

        st.markdown('<div class="ef-card">', unsafe_allow_html=True)
        st.markdown("#### Matriz bi-período completa")
        st.caption(
            "Valores do período atual formatados por loja. "
            "Colunas Δ% mostram a variação percentual frente ao período de comparação."
        )
        df_mostrar = _matriz_com_variacao(df_atual, df_ant, fmt_br)
        styled = _estilo_variacao(df_mostrar)
        st.dataframe(
            styled,
            use_container_width=True,
            hide_index=True,
            height=int((len(df_mostrar) + 1.5) * 36),
        )
        st.markdown("</div>", unsafe_allow_html=True)

        # Excel 3 sheets — brutos (não formatados)
        cols_at = [c for c in df_atual.columns if c != "Data Fim DT"]
        cols_ant = [c for c in df_ant.columns if c != "Data Fim DT"] if df_ant is not None and not df_ant.empty else []
        download_excel_button(
            "Baixar matriz (Excel — 3 abas)",
            {
                "Comparativo": df_cmp if not df_cmp.empty else pd.DataFrame({"mensagem": ["Sem comparativo"]}),
                "Periodo_Atual": df_atual[cols_at] if cols_at else df_atual,
                "Periodo_Anterior": df_ant[cols_ant] if cols_ant else pd.DataFrame({"mensagem": ["Sem período anterior"]}),
            },
            file_name=f"ops_matriz_{periodo_selecionado.replace('/', '-')}.xlsx",
            key="ops_dl_matriz",
            help="Comparativo (Δ%), período atual e período anterior em abas separadas.",
        )

    with tab_aud:
        st.markdown('<div class="ef-card">', unsafe_allow_html=True)
        df_ana = df_atual[df_atual["Deducao CMV ANA"] > 0] if "Deducao CMV ANA" in df_atual.columns else pd.DataFrame()
        col1, col2 = st.columns(2)
        with col1:
            n_err1 = len(df_atual[df_atual["CHECK1"] == "ERRO"]) if "CHECK1" in df_atual.columns else 0
            n_err2 = len(df_atual[df_atual["CHECK2"] == "ERRO"]) if "CHECK2" in df_atual.columns else 0
            st.markdown(
                f"#### Alertas CMV "
                f"{pill(f'CHECK1: {n_err1}')} {pill(f'CHECK2: {n_err2}')}",
                unsafe_allow_html=True,
            )
            df_e1 = (
                df_atual[df_atual["CHECK1"] == "ERRO"][["Nome da Loja", "Venda Revenda", "CMV Revenda"]]
                if n_err1
                else pd.DataFrame()
            )
            df_e2 = (
                df_atual[df_atual["CHECK2"] == "ERRO"][["Nome da Loja", "Venda Requisição", "CMV Requisição"]]
                if n_err2
                else pd.DataFrame()
            )
            if n_err1:
                st.dataframe(df_e1, hide_index=True, use_container_width=True)
            if n_err2:
                st.dataframe(df_e2, hide_index=True, use_container_width=True)
            if n_err1 == 0 and n_err2 == 0:
                st.success("Nenhum erro estrutural.")
        with col2:
            st.markdown("#### Deduções CMV ANA")
            if not df_ana.empty:
                st.dataframe(df_ana[["Nome da Loja", "Deducao CMV ANA"]], hide_index=True, use_container_width=True)
            else:
                st.success("Nenhuma anomalia aplicada.")
        if modo_auditoria:
            st.caption("Modo auditoria ativo na barra superior — priorize a matriz e esta aba para conferência linha a linha.")
        st.markdown("</div>", unsafe_allow_html=True)

        sheets_aud = {
            "CHECK1": df_e1 if n_err1 else pd.DataFrame({"mensagem": ["Sem erros CHECK1"]}),
            "CHECK2": df_e2 if n_err2 else pd.DataFrame({"mensagem": ["Sem erros CHECK2"]}),
            "Deducao_ANA": df_ana[["Nome da Loja", "Deducao CMV ANA"]]
            if not df_ana.empty
            else pd.DataFrame({"mensagem": ["Sem deduções ANA"]}),
        }
        download_excel_button(
            "Baixar auditoria (Excel)",
            sheets_aud,
            file_name=f"ops_auditoria_{periodo_selecionado.replace('/', '-')}.xlsx",
            key="ops_dl_auditoria",
        )

    with tab_pop:
        _render_tutorial_pop()
