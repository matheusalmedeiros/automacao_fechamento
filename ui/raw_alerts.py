"""Alertas visuais de integridade dos arquivos em data/raw/."""
from __future__ import annotations

from pathlib import Path

import streamlit as st


def _assinatura_txts_raw(raw_dir: Path) -> tuple[tuple[str, int, int], ...]:
    if not raw_dir.exists():
        return ()
    itens = []
    for p in sorted(raw_dir.iterdir()):
        if not p.is_file() or not p.name.upper().endswith(".TXT"):
            continue
        if "CMV ANA" not in p.name.upper():
            continue
        st_info = p.stat()
        itens.append((p.name, st_info.st_mtime_ns, st_info.st_size))
    return tuple(itens)


@st.cache_data(show_spinner=False)
def _auditar_cmv_ana_cached(
    raw_dir_str: str,
    assinatura: tuple[tuple[str, int, int], ...],
) -> list[dict]:
    if not assinatura:
        return []
    import src.extrator as extrator

    auditar = getattr(extrator, "auditar_integridade_cmv_ana", None)
    if auditar is None:
        return []
    return list(auditar(Path(raw_dir_str)))


def render_alerta_cmv_ana_raw() -> None:
    """
    Banner vermelho se algum CMV ANA em raw/ estiver no formato sintético
    (evita carregar de novo o relatório errado do FCERTA).
    """
    try:
        from src.config import PATHS

        raw_dir = Path(PATHS["RAW"])
        assinatura = _assinatura_txts_raw(raw_dir)
        resultados = _auditar_cmv_ana_cached(str(raw_dir), assinatura)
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
