"""Navegação lateral estilo Stravix (pills + ícones)."""
from __future__ import annotations

import html

import streamlit as st
import streamlit.components.v1 as components

from src.config import APP_BRAND_INITIALS, APP_BRAND_NAME, APP_BRAND_SUBTITLE

PAGINAS = [
    ("hub", "Hub Executivo", "▣"),
    ("operacional", "Visão Operacional", "▤"),
    ("tesouraria", "Tesouraria & Gestores", "◈"),
    ("caixa", "Fluxo de Caixa", "⇄"),
    ("dre", "Contabilidade (DRE)", "≡"),
    ("fpna", "Conciliação FP&A", "☑"),
    ("forecast", "Simulador / Forecast", "↗"),
]

DEFAULT_PAGE = "hub"

PAGINA_TITULOS = {k: label for k, label, _ in PAGINAS}

# Um disparo + 2 reforços curtos (sem interval) — não prende o usuário no topo.
_SCROLL_TOP_JS = """
<script>
(() => {
  const w = window.parent;
  const d = w.document;
  const go = () => {
    try { w.scrollTo(0, 0); } catch (e) {}
    for (const sel of [
      '[data-testid="stAppViewContainer"]',
      '[data-testid="stMain"]',
      'section.main',
      '.main',
    ]) {
      const el = d.querySelector(sel);
      if (el) { try { el.scrollTop = 0; } catch (e) {} }
    }
    try {
      d.documentElement.scrollTop = 0;
      d.body.scrollTop = 0;
    } catch (e) {}
  };
  go();
  setTimeout(go, 80);
  setTimeout(go, 200);
})();
</script>
"""


def maybe_scroll_to_top(pagina: str | None = None) -> None:
    """Sobe ao topo só na troca de aba — leve, sem polling longo."""
    current = pagina if pagina is not None else st.session_state.get("ef_nav_page")
    prev = st.session_state.get("ef_nav_prev_page")
    flagged = bool(st.session_state.pop("ef_scroll_top", False))
    changed = current is not None and prev is not None and current != prev

    if current is not None:
        st.session_state["ef_nav_prev_page"] = current

    if not (flagged or changed):
        return

    nonce = int(st.session_state.get("ef_scroll_nonce", 0)) + 1
    st.session_state["ef_scroll_nonce"] = nonce
    components.html(f"{_SCROLL_TOP_JS}<!-- s{nonce} -->", height=0, width=0)


def _ensure_nav_state() -> str:
    if "ef_nav_page" not in st.session_state:
        st.session_state["ef_nav_page"] = DEFAULT_PAGE
    valid = {p[0] for p in PAGINAS}
    if st.session_state["ef_nav_page"] not in valid:
        st.session_state["ef_nav_page"] = DEFAULT_PAGE
    return st.session_state["ef_nav_page"]


def render_brand() -> None:
    mark = html.escape(APP_BRAND_INITIALS[:3] or "FF")
    name = html.escape(APP_BRAND_NAME)
    sub = html.escape(APP_BRAND_SUBTITLE)
    st.markdown(
        f"""
<div class="ef-brand">
  <div class="ef-brand-mark">{mark}</div>
  <div class="ef-brand-text">
    <div class="ef-brand-name">{name}</div>
    <div class="ef-brand-sub">{sub}</div>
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
            st.session_state["ef_scroll_top"] = True
            clicked_key = key

    # Rerun para atualizar o pill ativo no mesmo clique. Filtros sobrevivem via ef_persist_*.
    if clicked_key is not None:
        st.rerun()
    return st.session_state["ef_nav_page"]
