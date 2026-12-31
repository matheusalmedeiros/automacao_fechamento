"""Módulo A — Hub Executivo (Redesign Executivo: cabeçalho compacto, 2×4 KPIs e calendário navegável)."""
from __future__ import annotations

import html
from typing import Any, Callable, Dict, List, Optional, Tuple

import pandas as pd
import streamlit as st

from ui.components import esc_md
from ui.filters_panel import render_filtros_seletores_compactos, resolver_contexto_filtros
from ui.hub_catalog import (
    CATALOG_BY_ID,
    HubCtx,
    list_kpis,
    list_widgets,
    render_kpi_card,
    render_widget,
)
from ui.hub_prefs import default_layout, load_layout, save_layout


def _popover_or_expander(label: str):
    """Usa st.popover com fallback gracioso para st.expander."""
    pop_fn = getattr(st, "popover", None)
    if callable(pop_fn):
        try:
            return pop_fn(label, width="stretch")
        except TypeError:
            try:
                return pop_fn(label)
            except Exception:
                pass
    return st.expander(label, expanded=False)


def _ensure_layout_state() -> None:
    if "hub_pinned_kpis" not in st.session_state or "hub_pinned_widgets" not in st.session_state:
        layout = load_layout()
        st.session_state["hub_pinned_kpis"] = layout["pinned_kpis"]
        st.session_state["hub_pinned_widgets"] = layout["pinned_widgets"]
    if st.session_state.pop("_hub_reset_ms", False):
        st.session_state["hub_ms_kpis"] = list(st.session_state["hub_pinned_kpis"])
        st.session_state["hub_ms_widgets"] = list(st.session_state["hub_pinned_widgets"])
    if "hub_ms_kpis" not in st.session_state:
        st.session_state["hub_ms_kpis"] = [
            i for i in st.session_state["hub_pinned_kpis"] if i in CATALOG_BY_ID
        ]
    if "hub_ms_widgets" not in st.session_state:
        st.session_state["hub_ms_widgets"] = [
            i for i in st.session_state["hub_pinned_widgets"] if i in CATALOG_BY_ID
        ]


def _render_customizer_body() -> None:
    kpis = list_kpis()
    widgets = list_widgets()
    kpi_labels = {c.id: f"{c.grupo} · {c.titulo}" for c in kpis}
    widget_labels = {c.id: f"{c.titulo}" for c in widgets}

    st.caption(
        "Escolha os KPIs e widgets exibidos no Hub. "
        "Layout padrão do painel (compartilhado): use Salvar layout para persistir."
    )
    sel_kpis = st.multiselect(
        "KPIs fixados",
        options=list(kpi_labels.keys()),
        format_func=lambda i: kpi_labels.get(i, i),
        key="hub_ms_kpis",
    )
    sel_widgets = st.multiselect(
        "Widgets fixados",
        options=list(widget_labels.keys()),
        format_func=lambda i: widget_labels.get(i, i),
        key="hub_ms_widgets",
    )

    c1, c2 = st.columns([1, 1.5], gap="small")
    with c1:
        if st.button("Salvar layout", type="primary", key="hub_save_layout", use_container_width=True):
            st.session_state["hub_pinned_kpis"] = list(sel_kpis)
            st.session_state["hub_pinned_widgets"] = list(sel_widgets)
            if save_layout(sel_kpis, sel_widgets):
                st.success("Layout salvo.")
            else:
                st.error("Falha ao salvar layout.")
    with c2:
        if st.button(
            "Restaurar layout executivo padrão",
            key="hub_reset_layout",
            use_container_width=True,
        ):
            d = default_layout()
            st.session_state["hub_pinned_kpis"] = d["pinned_kpis"]
            st.session_state["hub_pinned_widgets"] = d["pinned_widgets"]
            st.session_state["_hub_reset_ms"] = True
            save_layout(d["pinned_kpis"], d["pinned_widgets"])
            st.rerun()

    # Preview imediato com a seleção do multiselect
    st.session_state["hub_pinned_kpis"] = list(sel_kpis)
    st.session_state["hub_pinned_widgets"] = list(sel_widgets)


def _chunk(items: List[str], n: int) -> List[List[str]]:
    return [items[i : i + n] for i in range(0, len(items), n)]


def distribuir_grid_kpis(kpi_ids: List[str]) -> Tuple[int, List[List[str]]]:
    """
    Calcula (n_colunas, linhas) mantendo grade equilibrada sem card órfão em 100% da largura.
    - 0 itens -> (0, [])
    - 1 ou 2 itens -> 2 colunas
    - 3, 5, 6 ou 9 itens -> 3 colunas
    - 4, 7, 8, 10+ itens -> 4 colunas
    """
    n = len(kpi_ids)
    if n == 0:
        return 0, []
    if n <= 2:
        n_cols = 2
    elif n in (3, 5, 6, 9):
        n_cols = 3
    else:
        n_cols = 4
    return n_cols, _chunk(kpi_ids, n_cols)


def _texto_contexto(loja: str, periodo: str, periodo_ant: str) -> str:
    partes = [p for p in (loja, periodo) if p]
    if periodo_ant:
        partes.append(f"vs {periodo_ant}")
    return " · ".join(partes)


def _render_header_columns(ctx_txt: str) -> Tuple[Any, Any, Any]:
    try:
        return st.columns([5.2, 1.35, 1.85], gap="small", vertical_alignment="center")
    except TypeError:
        return st.columns([5.2, 1.35, 1.85], gap="small")


def render_hub_header_bar(df_geral: pd.DataFrame) -> Dict[str, Any]:
    """
    Barra executiva compacta em 1 linha exclusiva do Hub Executivo:
    Título + pílula de contexto ativo | ⚙ Filtros (popover) | Personalizar Hub (popover).
    """
    _ensure_layout_state()
    ctx_prev = resolver_contexto_filtros(df_geral)
    ctx_txt = _texto_contexto(
        ctx_prev["loja_selecionada"],
        ctx_prev["periodo_selecionado"],
        ctx_prev["periodo_anterior"],
    )

    c_title, c_filtros, c_custom = _render_header_columns(ctx_txt)
    with c_title:
        st.markdown(
            f"<div class='ef-hub-header-mark'></div>"
            f"<div class='ef-hub-title-wrap'>"
            f"<span class='ef-hub-title'>Hub Executivo</span>"
            f"<span class='ef-hub-ctx-pill'>{html.escape(ctx_txt)}</span>"
            f"</div>",
            unsafe_allow_html=True,
        )
    with c_filtros:
        with _popover_or_expander("⚙ Filtros"):
            filtros = render_filtros_seletores_compactos(df_geral)
    with c_custom:
        with _popover_or_expander("Personalizar Hub"):
            _render_customizer_body()

    return filtros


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
    *,
    tesouraria_posicao: Optional[Dict[str, Any]] = None,
    tesouraria_bloco_mensal: Optional[Dict[str, Any]] = None,
    tesouraria_patrimonio: Optional[Dict[str, Any]] = None,
    header_ja_renderizado: bool = False,
) -> None:
    _ensure_layout_state()

    if not header_ja_renderizado:
        ctx_txt = _texto_contexto(loja_selecionada, periodo_selecionado, periodo_anterior or "")
        c_title, c_custom = st.columns([6.0, 2.0], gap="small")
        with c_title:
            st.markdown(
                f"<div class='ef-hub-header-mark'></div>"
                f"<div class='ef-hub-title-wrap'>"
                f"<span class='ef-hub-title'>Hub Executivo</span>"
                f"<span class='ef-hub-ctx-pill'>{html.escape(ctx_txt)}</span>"
                f"</div>",
                unsafe_allow_html=True,
            )
        with c_custom:
            with _popover_or_expander("Personalizar Hub"):
                _render_customizer_body()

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
        tesouraria_posicao=tesouraria_posicao,
        tesouraria_bloco_mensal=tesouraria_bloco_mensal,
        tesouraria_patrimonio=tesouraria_patrimonio,
    )

    pinned_kpis = [i for i in st.session_state["hub_pinned_kpis"] if i in CATALOG_BY_ID]
    pinned_widgets = [i for i in st.session_state["hub_pinned_widgets"] if i in CATALOG_BY_ID]

    if pinned_kpis:
        n_cols, rows = distribuir_grid_kpis(pinned_kpis)
        for row in rows:
            # Sempre usa n_cols fixo para impedir que um card órfão ocupe 100% da largura
            cols = st.columns(n_cols, gap="small")
            for col, kid in zip(cols, row):
                with col:
                    render_kpi_card(CATALOG_BY_ID[kid], ctx)
    else:
        st.info(esc_md("Nenhum KPI fixado. Abra Personalizar Hub para escolher cards."))

    if pinned_widgets:
        remaining = list(pinned_widgets)
        if "calendario_du" in remaining and len(remaining) >= 2:
            other = next((w for w in remaining if w not in ("calendario_du", "alertas_check")), None)
            if other:
                c1, c2 = st.columns([1.1, 1.4], gap="small")
                with c1:
                    render_widget(CATALOG_BY_ID["calendario_du"], ctx)
                with c2:
                    render_widget(CATALOG_BY_ID[other], ctx)
                remaining = [w for w in remaining if w not in ("calendario_du", other)]

        for wid in remaining:
            render_widget(CATALOG_BY_ID[wid], ctx)
    else:
        st.caption(esc_md("Nenhum widget fixado."))
