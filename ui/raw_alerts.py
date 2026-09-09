"""Alertas visuais de integridade dos arquivos em data/raw/."""
from __future__ import annotations

import streamlit as st


def render_alerta_cmv_ana_raw() -> None:
    """
    Banner vermelho se algum CMV ANA em raw/ estiver no formato sintético
    (evita carregar de novo o relatório errado do FCERTA).
    """
    try:
        import src.extrator as extrator

        auditar = getattr(extrator, "auditar_integridade_cmv_ana", None)
        if auditar is None:
            return
        resultados = auditar()
    except Exception:
        return
    erros = [r for r in resultados if not r.get("ok")]
    if not erros:
        return

    lista = "\n".join(f"- **{r['arquivo']}**: {r['mensagem']}" for r in erros)
    st.error(
        "**CMV ANA inválido em `data/raw/`** — o ETL vai recusar (ou as deduções ficam zeradas).\n\n"
        f"{lista}\n\n"
        "No FCERTA, exporte o **CMV Analítico** (linhas com data `DD/MM/AA` + produto), "
        "não o CMV geral por setor/fórmula."
    )
