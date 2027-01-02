"""Módulo A — Hub Executivo (cabeçalho compacto, 2×4 KPIs, modal categorizado e calendário navegável)."""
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
    render_kpi_card,
    render_widget,
)
from ui.hub_prefs import default_layout, load_layout, save_layout

# Categorias curadas exibidas no modal "Personalizar Hub Executivo"
HUB_KPI_CATEGORIAS: Tuple[Tuple[str, Tuple[Tuple[str, str], ...]], ...] = (
    (
        "Operação",
        (
            ("venda_total", "Venda Total"),
            ("margem_bruta", "Margem Bruta"),
            ("cmv_total", "CMV Total"),
            ("venda_du", "Venda/DU"),
            ("projecao_venda_mes", "Projeção do Mês"),
            ("margem_bruta_pct", "Margem Bruta (%)"),
            ("cmv_pct", "CMV (%)"),
        ),
    ),
    (
        "Resultado & Caixa",
        (
            ("ebitda_caixa", "EBITDA Caixa"),
            ("pessoal_pct_fat", "Pessoal (% do Fat.)"),
            ("caixa_saldo", "Saldo Líquido Caixa"),
            ("tesouraria_caixa_livre", "Caixa Livre"),
            ("tesouraria_caixa_total", "Caixa Total"),
            ("dre_ebitda_ytd", "EBITDA DRE (YTD)"),
            ("dre_resultado_liquido_ytd", "Res. Líquido DRE (YTD)"),
            ("dre_ebitda_ultimo_mes", "EBITDA DRE (Últ. Mês)"),
        ),
    ),
    (
        "Tesouraria & Patrimônio",
        (
            ("tesouraria_pagbank_receber", "A Receber PagBank"),
            ("tesouraria_dias_negativo", "Dias até o Negativo"),
            ("tesouraria_dividas_totais", "Dívidas Totais"),
            ("tesouraria_ciclo_financeiro", "Ciclo Financeiro (dias)"),
        ),
    ),
)

HUB_WIDGET_OPCOES: Tuple[Tuple[str, str], ...] = (
    ("calendario_du", "Calendário comercial"),
    ("trend_venda", "Tendência — Venda"),
    ("ranking_delta_venda", "Ranking Δ Venda por loja"),
    ("alertas_check", "Integridade FCerta"),
)

_IDS_KPIS_PRINCIPAIS = {
    kid for _, itens in HUB_KPI_CATEGORIAS for kid, _ in itens
}
_IDS_WIDGETS_PRINCIPAIS = {wid for wid, _ in HUB_WIDGET_OPCOES}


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
    """Garante estado válido de KPIs/widgets em session_state sem nunca zerar silenciosamente."""
    precisa_carregar = (
        "hub_pinned_kpis" not in st.session_state
        or "hub_pinned_widgets" not in st.session_state
        or (
            not st.session_state.get("hub_pinned_kpis")
            and not st.session_state.get("hub_pinned_widgets")
        )
    )
    if precisa_carregar:
        layout = load_layout()
        kpis_validos = [i for i in layout["pinned_kpis"] if i in CATALOG_BY_ID]
        widgets_validos = [i for i in layout["pinned_widgets"] if i in CATALOG_BY_ID]
        if not kpis_validos and not widgets_validos:
            d = default_layout()
            kpis_validos = d["pinned_kpis"]
            widgets_validos = d["pinned_widgets"]
        st.session_state["hub_pinned_kpis"] = kpis_validos
        st.session_state["hub_pinned_widgets"] = widgets_validos


def aplicar_salvar_layout(sel_kpis: List[str], sel_widgets: List[str]) -> bool:
    """Aplica e persiste seleção válida (exige ao menos 1 KPI ou widget)."""
    kpis_ok = [i for i in sel_kpis if i in CATALOG_BY_ID]
    widgets_ok = [i for i in sel_widgets if i in CATALOG_BY_ID]
    if not kpis_ok and not widgets_ok:
        return False
    st.session_state["hub_pinned_kpis"] = kpis_ok
    st.session_state["hub_pinned_widgets"] = widgets_ok
    return save_layout(kpis_ok, widgets_ok)


def aplicar_restaurar_padrao() -> Dict[str, List[str]]:
    """Restaura o layout executivo padrão (8 KPIs + 4 widgets) em memória e em disco."""
    d = default_layout()
    st.session_state["hub_pinned_kpis"] = list(d["pinned_kpis"])
    st.session_state["hub_pinned_widgets"] = list(d["pinned_widgets"])
    save_layout(d["pinned_kpis"], d["pinned_widgets"])
    return d


def _render_personalizar_body(*, nonce: int = 0, modo_modal: bool = True) -> None:
    """Corpo do editor categorizado de KPIs e widgets (sem sobrescrever estado antes de salvar)."""
    atuais_kpis = set(st.session_state.get("hub_pinned_kpis") or [])
    atuais_widgets = set(st.session_state.get("hub_pinned_widgets") or [])

    st.caption(
        "Selecione os indicadores e blocos exibidos na capa. "
        "Layout padrão do painel (compartilhado): clique em Salvar layout para persistir."
    )

    sel_kpis: List[str] = []
    cols_cat = st.columns(len(HUB_KPI_CATEGORIAS), gap="medium")
    for col, (titulo_cat, itens) in zip(cols_cat, HUB_KPI_CATEGORIAS):
        with col:
            st.markdown(
                f"<div class='ef-dlg-cat-title'>{html.escape(titulo_cat)}</div>",
                unsafe_allow_html=True,
            )
            for kid, rotulo in itens:
                card = CATALOG_BY_ID.get(kid)
                tip = card.tip if card else ""
                marcado = st.checkbox(
                    rotulo,
                    value=(kid in atuais_kpis),
                    help=tip or None,
                    key=f"hub_dlg_kpi_{nonce}_{kid}",
                )
                if marcado:
                    sel_kpis.append(kid)

    # Indicadores adicionais do catálogo (opcional, recolhido para não poluir)
    extras_kpi = [c for c in list_kpis() if c.id not in _IDS_KPIS_PRINCIPAIS]
    if extras_kpi:
        with st.expander("Outros indicadores disponíveis (opcional)", expanded=False):
            ecols = st.columns(3, gap="small")
            for idx, card in enumerate(extras_kpi):
                with ecols[idx % 3]:
                    marcado_ex = st.checkbox(
                        card.titulo,
                        value=(card.id in atuais_kpis),
                        help=card.tip or None,
                        key=f"hub_dlg_kpi_{nonce}_{card.id}",
                    )
                    if marcado_ex:
                        sel_kpis.append(card.id)

    st.markdown(
        "<div class='ef-dlg-cat-title' style='margin-top:10px;'>Widgets do Hub</div>",
        unsafe_allow_html=True,
    )
    sel_widgets: List[str] = []
    wcols = st.columns(len(HUB_WIDGET_OPCOES), gap="small")
    for col, (wid, rotulo_w) in zip(wcols, HUB_WIDGET_OPCOES):
        card_w = CATALOG_BY_ID.get(wid)
        with col:
            marcado_w = st.checkbox(
                rotulo_w,
                value=(wid in atuais_widgets),
                help=(card_w.tip if card_w else None),
                key=f"hub_dlg_wid_{nonce}_{wid}",
            )
            if marcado_w:
                sel_widgets.append(wid)

    # Preserva widgets extras se o usuário já os tinha marcados
    for wid_extra in atuais_widgets - _IDS_WIDGETS_PRINCIPAIS:
        if wid_extra in CATALOG_BY_ID:
            sel_widgets.append(wid_extra)

    n_k = len(sel_kpis)
    n_w = len(sel_widgets)
    vazio = (n_k == 0 and n_w == 0)

    st.markdown("---")
    st.markdown(
        f"<div class='ef-dlg-summary'>{n_k} KPI{'s' if n_k != 1 else ''} · "
        f"{n_w} widget{'s' if n_w != 1 else ''} selecionado{'s' if (n_k + n_w) != 1 else ''}</div>",
        unsafe_allow_html=True,
    )
    if vazio:
        st.warning("Selecione pelo menos 1 KPI ou widget.")

    b_reset, b_cancel, b_save = st.columns([1.6, 1.0, 1.2], gap="small")
    with b_reset:
        if st.button(
            "Restaurar padrão (8 KPIs)",
            key=f"hub_dlg_reset_{nonce}",
            use_container_width=True,
        ):
            aplicar_restaurar_padrao()
            st.session_state["hub_customizer_open"] = False
            st.rerun()
    with b_cancel:
        if st.button(
            "Cancelar",
            key=f"hub_dlg_cancel_{nonce}",
            use_container_width=True,
        ):
            st.session_state["hub_customizer_open"] = False
            st.rerun()
    with b_save:
        if st.button(
            "Salvar layout",
            type="primary",
            disabled=vazio,
            key=f"hub_dlg_save_{nonce}",
            use_container_width=True,
        ):
            if aplicar_salvar_layout(sel_kpis, sel_widgets):
                st.session_state["hub_customizer_open"] = False
                st.rerun()
            else:
                st.error("Não foi possível salvar o layout.")


_REAL_ST = st

if callable(getattr(st, "dialog", None)):
    @st.dialog("Personalizar Hub Executivo", width="large")
    def _modal_personalizar_hub() -> None:
        nonce = int(st.session_state.get("_hub_dlg_nonce", 0))
        _render_personalizar_body(nonce=nonce, modo_modal=True)
else:
    _modal_personalizar_hub = None


def _abrir_personalizar_hub() -> None:
    """Abre modal @st.dialog('Personalizar Hub Executivo', width='large') ou fallback expander."""
    if st is _REAL_ST and _modal_personalizar_hub is not None:
        _modal_personalizar_hub()
        return

    nonce = int(st.session_state.get("_hub_dlg_nonce", 0))
    dialog_fn = getattr(st, "dialog", None)
    if callable(dialog_fn):
        try:
            @dialog_fn("Personalizar Hub Executivo", width="large")
            def _modal() -> None:
                _render_personalizar_body(nonce=nonce, modo_modal=True)

            _modal()
            return
        except TypeError:
            @dialog_fn("Personalizar Hub Executivo")
            def _modal_compat() -> None:
                _render_personalizar_body(nonce=nonce, modo_modal=True)

            _modal_compat()
            return

    # Fallback gracioso caso st.dialog não exista
    st.session_state["hub_customizer_open"] = True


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


def _render_header_columns() -> Tuple[Any, Any, Any]:
    try:
        return st.columns([5.0, 1.35, 2.05], gap="small", vertical_alignment="center")
    except TypeError:
        return st.columns([5.0, 1.35, 2.05], gap="small")


def render_hub_header_bar(df_geral: pd.DataFrame) -> Dict[str, Any]:
    """
    Barra executiva compacta em 1 linha exclusiva do Hub Executivo:
    Título + pílula de contexto ativo | ⚙ Filtros (popover) | ⚙ Personalizar Hub (modal @st.dialog).
    """
    _ensure_layout_state()
    ctx_prev = resolver_contexto_filtros(df_geral)
    ctx_txt = _texto_contexto(
        ctx_prev["loja_selecionada"],
        ctx_prev["periodo_selecionado"],
        ctx_prev["periodo_anterior"],
    )

    c_title, c_filtros, c_custom = _render_header_columns()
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
        if st.button("⚙ Personalizar Hub", key="hub_open_customizer", use_container_width=True):
            st.session_state["_hub_dlg_nonce"] = int(st.session_state.get("_hub_dlg_nonce", 0)) + 1
            _abrir_personalizar_hub()

    # Fallback expander quando st.dialog não estiver disponível
    if st.session_state.get("hub_customizer_open") and not callable(getattr(st, "dialog", None)):
        with st.expander("Personalizar Hub Executivo", expanded=True):
            _render_personalizar_body(
                nonce=int(st.session_state.get("_hub_dlg_nonce", 0)),
                modo_modal=False,
            )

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
    dre_resumo: Optional[Dict[str, Any]] = None,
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
            if st.button("⚙ Personalizar Hub", key="hub_open_customizer_standalone", use_container_width=True):
                st.session_state["_hub_dlg_nonce"] = int(st.session_state.get("_hub_dlg_nonce", 0)) + 1
                _abrir_personalizar_hub()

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
        dre_resumo=dre_resumo,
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
        st.info(esc_md("Nenhum KPI fixado. Clique em ⚙ Personalizar Hub para escolher cards."))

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
