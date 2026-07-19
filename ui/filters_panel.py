"""Painel retrátil de filtros/resumo da sidebar + chips de contexto."""
from __future__ import annotations

import html
from typing import Any, Callable, Dict

import pandas as pd
import streamlit as st
from dateutil.relativedelta import relativedelta

from ui.components import side_kpi


def render_filter_chip(
    loja: str,
    periodo: str,
    periodo_ant: str = "",
    pagina_label: str = "",
) -> None:
    parts = [loja, periodo]
    if periodo_ant:
        parts.append(f"vs {periodo_ant}")
    chip = " · ".join(html.escape(p) for p in parts if p)
    page = f'<span class="ef-filter-chip-page">{html.escape(pagina_label)}</span>' if pagina_label else ""
    st.markdown(
        f'<div class="ef-filter-chip">{page}<span class="ef-filter-chip-meta">{chip}</span></div>',
        unsafe_allow_html=True,
    )


def render_context_bar(
    pagina_label: str,
    loja: str,
    periodo: str,
    periodo_ant: str = "",
) -> None:
    parts = [loja, periodo]
    if periodo_ant:
        parts.append(f"vs {periodo_ant}")
    meta = " · ".join(html.escape(p) for p in parts if p)
    st.markdown(
        f"""
<div class="ef-context-bar">
  <span class="ef-context-page">{html.escape(pagina_label)}</span>
  <span class="ef-context-meta">{meta}</span>
</div>
        """,
        unsafe_allow_html=True,
    )


def render_sidebar_filters(
    df_geral: pd.DataFrame,
    fmt_br: Callable,
    enviar_email_fn: Callable,
) -> Dict[str, Any]:
    """
    Renderiza chip + expanders Filtros/Resumo na sidebar.
    Retorna dict com loja, períodos, dfs e modo_auditoria.
    """
    lojas_unicas = sorted(df_geral["Nome da Loja"].unique().tolist())

    # Chip acima dos expanders (valores da sessão / última seleção)
    chip_loja = st.session_state.get("ef_filtro_loja", "Toda a Rede")
    chip_per = st.session_state.get("ef_filtro_periodo", "")
    chip_ant = st.session_state.get("ef_filtro_periodo_ant", "")
    if chip_per:
        render_filter_chip(str(chip_loja), str(chip_per), str(chip_ant) if chip_ant else "")
    else:
        st.markdown(
            '<div class="ef-filter-chip"><span class="ef-filter-chip-meta">Abra Filtros para selecionar período</span></div>',
            unsafe_allow_html=True,
        )

    with st.expander("Filtros", expanded=False):
        loja_selecionada = st.selectbox(
            "Filtrar por Unidade:",
            ["Toda a Rede"] + lojas_unicas,
            key="ef_filtro_loja",
        )

        if loja_selecionada != "Toda a Rede":
            df_historico = df_geral[df_geral["Nome da Loja"] == loja_selecionada].copy()
        else:
            df_historico = df_geral.copy()

        periodos_cronologicos = df_historico["Data Fim"].drop_duplicates().tolist()
        opcoes_periodos = periodos_cronologicos[::-1]

        periodo_selecionado = st.selectbox(
            "Período Base (Atual):",
            opcoes_periodos,
            key="ef_filtro_periodo",
        )

        try:
            dt_base = pd.to_datetime(periodo_selecionado, format="%d/%m/%Y")
            str_alvo = (dt_base - relativedelta(months=1)).strftime("%d/%m/%Y")
            idx_sugerido = (
                opcoes_periodos.index(str_alvo)
                if str_alvo in opcoes_periodos
                else (opcoes_periodos.index(periodo_selecionado) + 1 if len(opcoes_periodos) > 1 else 0)
            )
        except Exception:
            dt_base = pd.to_datetime(periodo_selecionado, dayfirst=True, errors="coerce")
            idx_sugerido = 1 if len(opcoes_periodos) > 1 else 0

        idx_sugerido = min(idx_sugerido, len(opcoes_periodos) - 1)

        if "ef_filtro_periodo_ant" not in st.session_state:
            st.session_state["ef_filtro_periodo_ant"] = opcoes_periodos[idx_sugerido]

        if st.session_state["ef_filtro_periodo_ant"] not in opcoes_periodos:
            st.session_state["ef_filtro_periodo_ant"] = opcoes_periodos[idx_sugerido]

        periodo_anterior = st.selectbox(
            "Período de Comparação:",
            opcoes_periodos,
            key="ef_filtro_periodo_ant",
        )

        modo_auditoria = st.toggle("Modo Auditoria (Tabelas)", key="ef_modo_auditoria")

    df_atual = df_historico[df_historico["Data Fim"] == periodo_selecionado].copy()
    df_ant = (
        df_historico[df_historico["Data Fim"] == periodo_anterior].copy()
        if periodo_anterior
        else pd.DataFrame()
    )

    with st.expander("Resumo", expanded=False):
        st.markdown(
            f'<div style="font-size:0.8rem;color:#6B7280;margin-bottom:0.45rem;">'
            f"{html.escape(loja_selecionada)}</div>",
            unsafe_allow_html=True,
        )
        side_kpi("Venda Total", fmt_br(df_atual["Venda Total"].sum(), precision=2))
        side_kpi("CMV Revenda", fmt_br(df_atual["CMV Revenda"].sum(), precision=2))
        side_kpi(
            "CMV Requisição (Líquido)",
            fmt_br(df_atual["CMV Requisicao Final"].sum(), precision=2),
        )

        if st.button("Enviar Report Rápido", use_container_width=True, type="primary", key="ef_email_report"):
            if not periodo_anterior:
                st.error("Período inválido.")
            else:
                with st.spinner("Gerando e-mail..."):
                    sucesso, msg = enviar_email_fn(
                        df_atual, df_ant, periodo_selecionado, periodo_anterior, loja_selecionada
                    )
                    if sucesso:
                        st.success(msg)
                    else:
                        st.error(msg)

    return {
        "loja_selecionada": loja_selecionada,
        "periodo_selecionado": periodo_selecionado,
        "periodo_anterior": periodo_anterior,
        "dt_base": dt_base,
        "df_historico": df_historico,
        "df_atual": df_atual,
        "df_ant": df_ant,
        "modo_auditoria": modo_auditoria,
    }
