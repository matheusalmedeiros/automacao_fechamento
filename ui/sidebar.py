"""Navegação lateral estilo Stravix (pills + ícones)."""
from __future__ import annotations

import streamlit as st

PAGINAS = [
    ("hub", "Hub Executivo", "▣"),
    ("operacional", "Visão Operacional", "▤"),
    ("caixa", "Fluxo de Caixa", "⇄"),
    ("fpna", "Conciliação FP&A", "☑"),
    ("forecast", "Simulador / Forecast", "↗"),
]

DEFAULT_PAGE = "hub"

PAGINA_TITULOS = {k: label for k, label, _ in PAGINAS}


def _ensure_nav_state() -> str:
    if "ef_nav_page" not in st.session_state:
        st.session_state["ef_nav_page"] = DEFAULT_PAGE
    valid = {p[0] for p in PAGINAS}
    if st.session_state["ef_nav_page"] not in valid:
        st.session_state["ef_nav_page"] = DEFAULT_PAGE
    return st.session_state["ef_nav_page"]


def render_brand() -> None:
    st.markdown(
        """
<div class="ef-brand">
  <div class="ef-brand-mark">FE</div>
  <div class="ef-brand-text">
    <div class="ef-brand-name">Farmácia Eficácia</div>
    <div class="ef-brand-sub">Painel executivo · FCERTA + Caixa</div>
  </div>
</div>
        """,
        unsafe_allow_html=True,
    )


def render_sidebar_nav() -> str:
    """Renderiza marca + menu pill; retorna a chave da página ativa."""
    render_brand()
    ativo = _ensure_nav_state()

    st.markdown('<div class="ef-nav-label">Menu</div>', unsafe_allow_html=True)

    clicked_key = None
    for key, label, icon in PAGINAS:
        is_active = key == ativo
        clicked = st.button(
            f"{icon}  {label}",
            key=f"ef_nav_btn_{key}",
            use_container_width=True,
            type="primary" if is_active else "secondary",
        )
        if clicked and not is_active:
            st.session_state["ef_nav_page"] = key
            clicked_key = key

    # Rerun para atualizar o pill ativo no mesmo clique. Filtros sobrevivem via ef_persist_*.
    if clicked_key is not None:
        st.rerun()
    return st.session_state["ef_nav_page"]
