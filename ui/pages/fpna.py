"""Conciliação FP&A — wrapper visual em torno da lógica existente."""
from __future__ import annotations

from typing import Callable

import streamlit as st

from ui.components import section_header


def render_fpna(render_aba_fn: Callable) -> None:
    section_header(
        "Conciliação FP&A",
        "Concilie extratos Conta Azul, revise Passos A–C e acompanhe riscos e Ax automático.",
        tip="Painel de fechamento de caixa. Passos A–C medem a receber, saldo teórico e despesas comerciais; Ax Tech/Mkt/3os saem da descrição do lançamento.",
        kicker="Regime de caixa",
    )
    st.markdown('<div class="ef-card">', unsafe_allow_html=True)
    render_aba_fn()
    st.markdown("</div>", unsafe_allow_html=True)
