"""Componentes visuais reutilizáveis do dashboard SaaS."""
from __future__ import annotations

import html
from contextlib import contextmanager
from typing import Iterator, Optional

import streamlit as st


@contextmanager
def ef_card() -> Iterator[None]:
    """Card visual real (container Streamlit) — evita faixas vazias do markdown open/close."""
    with st.container(border=True):
        st.markdown('<div class="ef-card-mark"></div>', unsafe_allow_html=True)
        yield


def card_start() -> None:
    """Compat: preferir `with ef_card():`. Abre card via container + marker."""
    # Não usar sozinho sem card_end em bloco with — ver ef_card().
    st.markdown('<div class="ef-card-mark"></div>', unsafe_allow_html=True)


def card_end() -> None:
    """No-op (legado). O chrome vem do container / CSS :has(.ef-card-mark)."""
    return None


def section_header(
    title: str,
    subtitle: str = "",
    tip: str = "",
    kicker: str = "Módulo",
) -> None:
    tip_html = tooltip_icon(tip) if tip else ""
    kicker_html = (
        f'<div class="ef-page-kicker">{html.escape(kicker)}</div>' if kicker else ""
    )
    st.markdown(
        f"{kicker_html}"
        f'<div class="ef-section-title">{html.escape(title)} {tip_html}</div>',
        unsafe_allow_html=True,
    )
    if subtitle:
        st.markdown(
            f'<div class="ef-section-sub">{html.escape(subtitle)}</div>',
            unsafe_allow_html=True,
        )


def side_kpi(label: str, value: str) -> None:
    st.markdown(
        f"""
<div class="ef-side-kpi">
  <div class="ef-side-kpi-label">{html.escape(label)}</div>
  <div class="ef-side-kpi-value">{html.escape(value)}</div>
</div>
        """,
        unsafe_allow_html=True,
    )


def tooltip_icon(tip: str) -> str:
    if not tip:
        return ""
    safe = html.escape(tip, quote=True)
    return f'<span class="ef-tip" data-tip="{safe}" title="{safe}">?</span>'


def tooltip_label(label: str, tip: str = "") -> str:
    if not tip:
        return html.escape(label)
    return f"{html.escape(label)} {tooltip_icon(tip)}"


def kpi_card(
    label: str,
    value: str,
    delta: Optional[str] = None,
    tip: str = "",
    delta_dir: str = "flat",
    subtitle: Optional[str] = None,
) -> None:
    tip_html = tooltip_icon(tip)
    val_str = str(value)
    val_cls = "ef-kpi-value compact" if len(val_str) > 16 else "ef-kpi-value"
    sub_html = f'<div class="ef-kpi-sub">{html.escape(subtitle)}</div>' if subtitle else ""
    delta_html = ""
    if delta:
        cls = delta_dir if delta_dir in {"up", "down", "flat"} else "flat"
        delta_html = f'<div class="ef-kpi-delta {cls}">{html.escape(delta)}</div>'
    st.markdown(
        f"""
<div class="ef-kpi">
  <div class="ef-kpi-label">{html.escape(label)} {tip_html}</div>
  <div class="{val_cls}">{html.escape(val_str)}</div>
  {sub_html}
  {delta_html}
</div>
        """,
        unsafe_allow_html=True,
    )


def esc_md(texto: str) -> str:
    """Escapa cifrões ($) para evitar interpretação indevida como LaTeX/KaTeX no Streamlit."""
    if not texto:
        return ""
    s = str(texto)
    return s.replace(r"\$", "$").replace("$", r"\$")


_esc_md = esc_md


def pill(text: str) -> str:
    return f'<span class="ef-pill">{html.escape(text)}</span>'
