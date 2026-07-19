"""Módulo B — Visão Operacional (Matriz + Auditoria + BI)."""
from __future__ import annotations

from typing import Callable, Dict

import pandas as pd
import streamlit as st

from ui.components import pill, section_header
from ui.theme import SUCCESS, DANGER, aplicar_tema_plotly

METRICAS_VAR = [
    ("Venda Total", True),
    ("Margem Bruta Total", True),
    ("CMV Total", True),
    ("Desconto Total", True),
    ("Markup Total", False),
    ("Venda/DU", True),
]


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


def _matriz_com_variacao(
    df_atual: pd.DataFrame,
    df_ant: pd.DataFrame,
    fmt_br: Callable,
) -> pd.DataFrame:
    """Matriz do período atual + colunas de variação % vs período anterior (por loja)."""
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
            if anterior == 0:
                vars_pct.append("—" if atual == 0 else "n/a")
            else:
                pct = (atual / anterior - 1) * 100
                sinal = "+" if pct > 0 else ""
                vars_pct.append(f"{sinal}{pct:,.1f}%".replace(".", ","))
        df_show[f"Δ% {col}"] = vars_pct

    for c in list(df_show.columns):
        if c.startswith("Δ%") or c in ["Data inicial", "Data Fim", "Nome da Loja", "CHECK1", "CHECK2"]:
            continue
        df_show[c] = df_show.apply(lambda row, col=c: _formatar_celula(col, row[col], fmt_br), axis=1)
    return df_show


def _estilo_variacao(df: pd.DataFrame):
    cols_delta = [c for c in df.columns if c.startswith("Δ%")]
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


def render_operacional(
    df_atual: pd.DataFrame,
    df_ant: pd.DataFrame,
    figs: Dict,
    modo_auditoria: bool,
    fmt_br: Callable,
) -> None:
    section_header(
        "Visão Operacional",
        "Matriz por loja, checagens de CMV e gráficos do período atual vs comparação.",
        tip="BI de competência FCERTA. Use a matriz para números, a auditoria para erros e os gráficos para tendência.",
        kicker="Business Intelligence",
    )

    tab_matriz, tab_aud, tab_bi = st.tabs(["Matriz Consolidada", "Auditoria", "Gráficos BI"])

    with tab_matriz:
        st.markdown('<div class="ef-card">', unsafe_allow_html=True)
        st.markdown("#### Matriz bi-período")
        st.caption(
            "Valores do período atual formatados por loja. "
            "Colunas Δ% mostram a variação percentual frente ao período de comparação (verde sobe, vermelho cai)."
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
            if n_err1:
                st.dataframe(
                    df_atual[df_atual["CHECK1"] == "ERRO"][["Nome da Loja", "Venda Revenda", "CMV Revenda"]],
                    hide_index=True,
                    use_container_width=True,
                )
            if n_err2:
                st.dataframe(
                    df_atual[df_atual["CHECK2"] == "ERRO"][["Nome da Loja", "Venda Requisição", "CMV Requisição"]],
                    hide_index=True,
                    use_container_width=True,
                )
            if n_err1 == 0 and n_err2 == 0:
                st.success("Nenhum erro estrutural.")
        with col2:
            st.markdown("#### Deduções CMV ANA")
            if not df_ana.empty:
                st.dataframe(df_ana[["Nome da Loja", "Deducao CMV ANA"]], hide_index=True, use_container_width=True)
            else:
                st.success("Nenhuma anomalia aplicada.")
        if modo_auditoria:
            st.caption("Modo auditoria ativo na sidebar — priorize a matriz e esta aba para conferência linha a linha.")
        st.markdown("</div>", unsafe_allow_html=True)

    with tab_bi:
        if not figs:
            st.info("Gráficos indisponíveis: escolha um período de comparação válido na sidebar.")
            return
        for key in figs:
            aplicar_tema_plotly(figs[key])
        st.markdown('<div class="ef-card">', unsafe_allow_html=True)
        st.plotly_chart(figs["fig1"], use_container_width=True)
        st.markdown("</div>", unsafe_allow_html=True)

        pairs = [
            ("fig2", "fig3"),
            ("fig4", "fig5"),
            ("fig6", "fig7"),
            ("fig8", "fig9"),
            ("fig10", "fig11"),
        ]
        for a, b in pairs:
            c1, c2 = st.columns(2)
            with c1:
                st.markdown('<div class="ef-card">', unsafe_allow_html=True)
                st.plotly_chart(figs[a], use_container_width=True)
                st.markdown("</div>", unsafe_allow_html=True)
            with c2:
                st.markdown('<div class="ef-card">', unsafe_allow_html=True)
                st.plotly_chart(figs[b], use_container_width=True)
                st.markdown("</div>", unsafe_allow_html=True)
