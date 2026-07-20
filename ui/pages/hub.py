"""Módulo A — Hub Executivo customizável."""
from __future__ import annotations

from typing import Callable, List

import pandas as pd
import streamlit as st

from ui.components import section_header
from ui.hub_catalog import (
    CATALOG_BY_ID,
    HubCtx,
    list_kpis,
    list_widgets,
    render_kpi_card,
    render_widget,
)
from ui.hub_prefs import default_layout, load_layout, save_layout


def _ensure_layout_state() -> None:
    if "hub_pinned_kpis" not in st.session_state or "hub_pinned_widgets" not in st.session_state:
        layout = load_layout()
        st.session_state["hub_pinned_kpis"] = layout["pinned_kpis"]
        st.session_state["hub_pinned_widgets"] = layout["pinned_widgets"]
    # Restaurar padrão: hidrata multiselects ANTES de instanciar os widgets
    if st.session_state.pop("_hub_reset_ms", False):
        st.session_state["hub_ms_kpis"] = list(st.session_state["hub_pinned_kpis"])
        st.session_state["hub_ms_widgets"] = list(st.session_state["hub_pinned_widgets"])
    if "hub_ms_kpis" not in st.session_state:
        st.session_state["hub_ms_kpis"] = list(st.session_state["hub_pinned_kpis"])
    if "hub_ms_widgets" not in st.session_state:
        st.session_state["hub_ms_widgets"] = list(st.session_state["hub_pinned_widgets"])


def _render_customizer() -> None:
    kpis = list_kpis()
    widgets = list_widgets()
    kpi_labels = {c.id: f"{c.grupo} · {c.titulo}" for c in kpis}
    widget_labels = {c.id: f"{c.titulo}" for c in widgets}

    with st.expander("Personalizar Hub", expanded=False):
        st.caption(
            "Escolha o que aparece no Hub: KPIs no topo e widgets abaixo. "
            "Use Salvar layout para manter a escolha na próxima abertura."
        )
        col_a, col_b = st.columns(2)
        with col_a:
            sel_kpis = st.multiselect(
                "KPIs fixados",
                options=list(kpi_labels.keys()),
                format_func=lambda i: kpi_labels.get(i, i),
                key="hub_ms_kpis",
            )
        with col_b:
            sel_widgets = st.multiselect(
                "Widgets fixados",
                options=list(widget_labels.keys()),
                format_func=lambda i: widget_labels.get(i, i),
                key="hub_ms_widgets",
            )

        c1, c2, _ = st.columns([1, 1, 2])
        with c1:
            if st.button("Salvar layout", type="primary", key="hub_save_layout"):
                st.session_state["hub_pinned_kpis"] = list(sel_kpis)
                st.session_state["hub_pinned_widgets"] = list(sel_widgets)
                if save_layout(sel_kpis, sel_widgets):
                    st.success("Layout salvo.")
                else:
                    st.error("Falha ao salvar layout.")
        with c2:
            if st.button("Restaurar padrão", key="hub_reset_layout"):
                d = default_layout()
                st.session_state["hub_pinned_kpis"] = d["pinned_kpis"]
                st.session_state["hub_pinned_widgets"] = d["pinned_widgets"]
                # Não atribui hub_ms_* aqui (widget já instanciado). Flag + rerun hidrata no próximo frame.
                st.session_state["_hub_reset_ms"] = True
                save_layout(d["pinned_kpis"], d["pinned_widgets"])
                st.rerun()

        # Preview imediato com a seleção do multiselect
        st.session_state["hub_pinned_kpis"] = list(sel_kpis)
        st.session_state["hub_pinned_widgets"] = list(sel_widgets)


def _chunk(items: List[str], n: int) -> List[List[str]]:
    return [items[i : i + n] for i in range(0, len(items), n)]


def render_hub(
    df_atual: pd.DataFrame,
    df_ant: pd.DataFrame,
    df_historico: pd.DataFrame,
    df_caixa: pd.DataFrame,
    periodo_selecionado: str,
    periodo_anterior: str,
    loja_selecionada: str,
    fmt_br: Callable,
    calcular_variacao: Callable,
) -> None:
    _ensure_layout_state()

    section_header(
        "Hub Executivo",
        f"Painel resumido de {loja_selecionada} · {periodo_selecionado}"
        + (f" vs {periodo_anterior}" if periodo_anterior else "")
        + ". Fixe os cards que importam para a sua rotina.",
        tip="Visão rápida de competência, caixa e alertas. Personalize os cards; o layout fica salvo neste computador.",
        kicker="Visão geral",
    )

    _render_customizer()

    ctx = HubCtx(
        df_atual=df_atual,
        df_ant=df_ant,
        df_historico=df_historico,
        df_caixa=df_caixa if df_caixa is not None else pd.DataFrame(),
        periodo_selecionado=periodo_selecionado,
        periodo_anterior=periodo_anterior or "",
        loja_selecionada=loja_selecionada,
        fmt_br=fmt_br,
        calcular_variacao=calcular_variacao,
    )

    pinned_kpis = [i for i in st.session_state["hub_pinned_kpis"] if i in CATALOG_BY_ID]
    pinned_widgets = [i for i in st.session_state["hub_pinned_widgets"] if i in CATALOG_BY_ID]

    if pinned_kpis:
        for row in _chunk(pinned_kpis, 4):
            cols = st.columns(len(row))
            for col, kid in zip(cols, row):
                with col:
                    render_kpi_card(CATALOG_BY_ID[kid], ctx)
    else:
        st.info("Nenhum KPI fixado. Abra **Personalizar Hub** para escolher cards.")

    st.markdown("")

    if pinned_widgets:
        # calendário + um chart lado a lado quando ambos presentes no início
        remaining = list(pinned_widgets)
        if "calendario_du" in remaining and len(remaining) >= 2:
            other = next((w for w in remaining if w != "calendario_du"), None)
            if other:
                c1, c2 = st.columns([1.1, 1.4])
                with c1:
                    render_widget(CATALOG_BY_ID["calendario_du"], ctx)
                with c2:
                    render_widget(CATALOG_BY_ID[other], ctx)
                remaining = [w for w in remaining if w not in ("calendario_du", other)]

        for wid in remaining:
            render_widget(CATALOG_BY_ID[wid], ctx)
    else:
        st.caption("Nenhum widget fixado.")
