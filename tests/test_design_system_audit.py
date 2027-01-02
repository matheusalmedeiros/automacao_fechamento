"""Testes permanentes de auditoria do Design System (Fase 3 / P1)."""
from __future__ import annotations

import ast
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

from ui import sidebar, theme
from ui.pages import balanco_patrimonial as bal_page
from ui.pages import caixa as caixa_page
from ui.pages import dre as dre_page
from ui.pages import forecast as fc_page
from ui.pages import tesouraria as tes_page

RAIZ = Path(__file__).resolve().parents[1]

_PALETA6_EXATA = {
    "#2D6A4F", "#3D906B", "#5DDCA3", "#7DFFB3", "#C8E6C9",
    "#F8FAFB", "#FFFFFF", "#FFF", "#1A2E24", "#5A6F64", "#D5E5DA", "#B91C1C",
    "#0B1210", "#14201A", "#2A3D34", "#E8EEEA", "#9CA3AF", "#4E6B5C", "#1B2E24",
    "#F0B429",
}
_RE_HEX = re.compile(r"#[0-9A-Fa-f]{3,8}\b")


def test_global_zero_hex_fora_paleta6_zero_v1_zero_ucw() -> None:
    arquivos = sorted(list((RAIZ / "ui").rglob("*.py")) + [RAIZ / "dashboard.py"])
    assert len(arquivos) >= 10
    for arq in arquivos:
        src = arq.read_text(encoding="utf-8")
        ast.parse(src, filename=str(arq))
        assert "use_container_width" not in src, f"use_container_width em {arq}"
        assert "components.v1" not in src, f"components.v1 em {arq}"
        assert "components/v1" not in src, f"components/v1 em {arq}"
        for idx, ln in enumerate(src.splitlines(), 1):
            # Exclui exclusivamente a lista de bloqueio _PLOTLY_DEFAULT_BLUE em ui/theme.py
            if arq.name == "theme.py" and 50 <= idx <= 60:
                continue
            for m in _RE_HEX.finditer(ln):
                hx = m.group(0).upper()
                assert hx in _PALETA6_EXATA, f"Hex fora da Paleta 6 em {arq.name}:{idx}: {hx}"


def test_foco_accordion_raios_limpos_e_bridge_preservado() -> None:
    theme_src = (RAIZ / "ui" / "theme.py").read_text(encoding="utf-8")
    dash_src = (RAIZ / "dashboard.py").read_text(encoding="utf-8")

    # Foco do accordion: sem outline no clique, anel Paleta 6 no :focus-visible
    bloco_focus = theme_src.split("details.ef-sc-group > summary.ef-sc-row:focus {{", 1)[1].split("}}", 1)[0]
    assert "outline: none;" in bloco_focus
    bloco_fv = theme_src.split("details.ef-sc-group > summary.ef-sc-row:focus-visible {{", 1)[1].split("}}", 1)[0]
    assert "var(--ef-accent)" in bloco_fv
    assert 'html[data-ef-theme="dark"] details.ef-sc-group > summary.ef-sc-row:focus-visible' in theme_src
    assert "var(--ef-mint)" in theme_src.split(
        'html[data-ef-theme="dark"] details.ef-sc-group > summary.ef-sc-row:focus-visible {{', 1
    )[1].split("}}", 1)[0]

    # Raios fora do catálogo eliminados
    assert "border-radius: 3px" not in theme_src
    assert "border-radius: 6px" not in dash_src

    # ef_theme_bridge preservado intacto (100% orientado a evento)
    bridge_js = theme._THEME_BRIDGE_JS
    for proibido in ("setInterval", "MutationObserver", "document.head", "window.location.reload"):
        assert proibido not in bridge_js


def test_alturas_plotly_multiplas_de_8_e_titulos_dre() -> None:
    for rel in (
        "ui/pages/balanco_patrimonial.py",
        "ui/pages/forecast.py",
        "ui/pages/dre.py",
        "ui/pages/tesouraria.py",
        "ui/pages/caixa.py",
    ):
        src = (RAIZ / rel).read_text(encoding="utf-8")
        for idx, ln in enumerate(src.splitlines(), 1):
            for m in re.finditer(r"\bheight\s*=\s*(\d+)", ln):
                val = int(m.group(1))
                assert val % 8 == 0, f"height={val} nao multiplo de 8 em {rel}:{idx}"

    # Verifica title.font.size == 16 nos gráficos de dre.py
    dre_src = (RAIZ / "ui" / "pages" / "dre.py").read_text(encoding="utf-8")
    assert dre_src.count("font=dict(color=MINT if dark else FOREST, size=16)") == 2

    # Sanity check em gráficos chave (hovermode closest e showspikes False)
    df_d = pd.DataFrame([{"Macro_Categoria": "FORNECEDORES", "Valor Abs": 1000.0}])
    f_desp = caixa_page.construir_fig_despesas_caixa(df_d, lambda v, prefix="R$ ", precision=2: f"{prefix}{v}")
    assert int(f_desp.layout.height) == 368
    assert f_desp.layout.hovermode == "closest"
    assert f_desp.layout.xaxis.showspikes is False

    # Verifica que as linhas contínuas de balanco_patrimonial continuam mode="lines"
    df_bp = pd.DataFrame(
        [
            {"competencia": "2025-12", "ativo_total": 3_000_000.0, "passivo_total": 2_000_000.0, "pl_ajustado": 1_000_000.0},
            {"competencia": "2026-01", "ativo_total": 3_100_000.0, "passivo_total": 2_050_000.0, "pl_ajustado": 1_050_000.0},
        ]
    )
    f_ev = bal_page.construir_fig_evolucao_patrimonial(df_bp, competencia_sel="2026-01")
    for tr in f_ev.data:
        if tr.name in ("Ativo Total", "Passivo Exigível"):
            assert tr.mode == "lines"


def test_sidebar_maybe_scroll_to_top_v2_sem_v1_e_sem_timers() -> None:
    sb_src = (RAIZ / "ui" / "sidebar.py").read_text(encoding="utf-8")
    assert "components.v1" not in sb_src
    assert "setTimeout" not in sidebar._SCROLL_TOP_V2_JS
    assert "setInterval" not in sidebar._SCROLL_TOP_V2_JS

    calls: list[tuple[str, dict]] = []

    def _fake_comp(**kw):
        calls.append((kw["key"], kw["data"]))

    fake_st = SimpleNamespace(session_state={"ef_nav_prev_page": "hub", "ef_nav_page": "dre"})
    with (
        patch.object(sidebar, "st", fake_st),
        patch.object(sidebar, "_get_scroll_top_component", return_value=_fake_comp),
    ):
        sidebar.maybe_scroll_to_top("dre")
        assert len(calls) == 1
        assert calls[0] == ("ef_scroll_top", {"nonce": 1})
        # Sem mudança de página -> não dispara novamente
        sidebar.maybe_scroll_to_top("dre")
        assert len(calls) == 1
