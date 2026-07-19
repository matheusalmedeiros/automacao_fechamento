"""Componentes visuais reutilizáveis do dashboard SaaS."""
from __future__ import annotations

import html
from typing import Optional

import streamlit as st


def card_start() -> None:
    st.markdown('<div class="ef-card">', unsafe_allow_html=True)


def card_end() -> None:
    st.markdown("</div>", unsafe_allow_html=True)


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
) -> None:
    tip_html = tooltip_icon(tip)
    delta_html = ""
    if delta:
        cls = delta_dir if delta_dir in {"up", "down", "flat"} else "flat"
        delta_html = f'<div class="ef-kpi-delta {cls}">{html.escape(delta)}</div>'
    st.markdown(
        f"""
<div class="ef-kpi">
  <div class="ef-kpi-label">{html.escape(label)} {tip_html}</div>
  <div class="ef-kpi-value">{html.escape(value)}</div>
  {delta_html}
</div>
        """,
        unsafe_allow_html=True,
    )


def pill(text: str) -> str:
    return f'<span class="ef-pill">{html.escape(text)}</span>'
