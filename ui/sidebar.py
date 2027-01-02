"""Navegação lateral estilo Stravix (pills + ícones)."""
from __future__ import annotations

import html

import streamlit as st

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

# Disparo orientado a mudança de página via st.components.v2 (zero setTimeout/setInterval).
_SCROLL_TOP_V2_JS = """
export default function(component) {
  const { data } = component;
  const nonce = data && data.nonce;
  if (nonce == null) return;
  if (window.__efLastScrollNonce === nonce) return;
  window.__efLastScrollNonce = nonce;
  const go = () => {
    try { window.scrollTo(0, 0); } catch (e) {}
    try { if (window.parent && window.parent !== window) window.parent.scrollTo(0, 0); } catch (e) {}
    const docs = [document];
    try {
      if (window.parent && window.parent.document && window.parent.document !== document) {
        docs.push(window.parent.document);
      }
    } catch (e) {}
    for (const d of docs) {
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
    }
  };
  go();
  if (typeof requestAnimationFrame === "function") {
    requestAnimationFrame(go);
  }
}
"""

_SCROLL_TOP_COMPONENT = None


def _get_scroll_top_component():
    """Lazy singleton do micro-componente st.components.v2 para scroll-to-top."""
    global _SCROLL_TOP_COMPONENT
    if _SCROLL_TOP_COMPONENT is not None:
        return _SCROLL_TOP_COMPONENT
    try:
        comp_mod = getattr(st, "components", None)
        v2 = getattr(comp_mod, "v2", None) if comp_mod is not None else None
        factory = getattr(v2, "component", None) if v2 is not None else None
        if callable(factory):
            _SCROLL_TOP_COMPONENT = factory(
                "ef_scroll_top",
                html="",
                css="",
                js=_SCROLL_TOP_V2_JS,
            )
            return _SCROLL_TOP_COMPONENT
    except Exception:
        return None
    return None


def maybe_scroll_to_top(pagina: str | None = None) -> None:
    """Sobe ao topo só na troca de aba via st.components.v2 (zero warnings)."""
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
    comp = _get_scroll_top_component()
    if callable(comp):
        try:
            comp(key="ef_scroll_top", data={"nonce": nonce}, height=0)
        except Exception:
            pass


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
            width="stretch",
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
