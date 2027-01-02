"""Testes offline da 4ª sub-aba Balanço Patrimonial em Contabilidade (DRE) — Fase 3B."""

from __future__ import annotations

import ast
import builtins
import io
import re
from pathlib import Path
from typing import Any
from unittest.mock import patch

import openpyxl
import pandas as pd
import pytest

from src.balancete_patrimonial import calcular_indicadores_patrimoniais
from src.dre_metrics import (
    carregar_conciliacao_oficial_gerencial,
    carregar_cruzamento_dre_bi,
    carregar_dre_arvore,
    carregar_dre_resumo_mensal,
)
from tests.test_ui_dre import _preparar_db_dre_sintetico
from ui.export_excel import excel_bytes
from ui.pages import balanco_patrimonial as bal_page
from ui.pages import dre as dre_page

RAIZ = Path(__file__).resolve().parent.parent
_PLOTLY_AZUIS = ("#636efa", "#1f77b4", "#4c78a8", "#00b4d8", "#0ea5e9", "#3b82f6", "#2563eb")


class _FakeCtx:
    def __enter__(self) -> "_FakeCtx":
        return self

    def __exit__(self, *_args: Any) -> bool:
        return False


class _FakeStBalanco:
    """Mock mínimo de Streamlit que registra help= em todos os widgets."""

    def __init__(self, overrides: dict[str, Any] | None = None) -> None:
        self.session_state: dict[str, Any] = {}
        self._overrides = dict(overrides or {})
        self.markdowns: list[str] = []
        self.infos: list[str] = []
        self.warnings: list[str] = []
        self.errors: list[str] = []
        self.captions: list[str] = []
        self.charts: list[Any] = []
        self.dataframes: list[Any] = []
        self.downloads: list[tuple[str, bytes]] = []
        self.widget_helps: list[tuple[str, str, Any]] = []

    def columns(self, spec: Any, **_kw: Any) -> list[_FakeCtx]:
        n = spec if isinstance(spec, int) else len(spec)
        return [_FakeCtx() for _ in range(n)]

    def container(self, **_kw: Any) -> _FakeCtx:
        return _FakeCtx()

    def tabs(self, labels: list[str]) -> list[_FakeCtx]:
        return [_FakeCtx() for _ in labels]

    def segmented_control(
        self,
        label: str,
        options: list[Any],
        default: Any = None,
        key: str | None = None,
        **_kw: Any,
    ) -> Any:
        self.widget_helps.append(("segmented_control", str(label), _kw.get("help")))
        if key and key in self._overrides:
            return self._overrides[key]
        return default

    def selectbox(
        self,
        label: str,
        options: list[Any],
        index: int = 0,
        key: str | None = None,
        format_func: Any = None,
        **_kw: Any,
    ) -> Any:
        self.widget_helps.append(("selectbox", str(label), _kw.get("help")))
        opts = list(options)
        if format_func is not None and opts:
            _ = [format_func(o) for o in opts]
        if key and key in self._overrides:
            return self._overrides[key]
        return opts[index] if opts else None

    def text_input(self, label: str, value: str = "", key: str | None = None, **_kw: Any) -> str:
        self.widget_helps.append(("text_input", str(label), _kw.get("help")))
        if key and key in self._overrides:
            return str(self._overrides[key])
        return value

    def toggle(self, label: str, value: bool = False, key: str | None = None, **_kw: Any) -> bool:
        self.widget_helps.append(("toggle", str(label), _kw.get("help")))
        if key and key in self._overrides:
            return bool(self._overrides[key])
        return bool(value)

    def markdown(self, body: str, **_kw: Any) -> None:
        self.markdowns.append(str(body))

    def caption(self, body: str, **_kw: Any) -> None:
        self.captions.append(str(body))

    def info(self, body: str, **_kw: Any) -> None:
        self.infos.append(str(body))

    def warning(self, body: str, **_kw: Any) -> None:
        self.warnings.append(str(body))

    def error(self, body: str, **_kw: Any) -> None:
        self.errors.append(str(body))

    def plotly_chart(self, fig: Any, **_kw: Any) -> None:
        self.charts.append(fig)

    def dataframe(self, df: Any, **_kw: Any) -> None:
        self.dataframes.append(df)

    def download_button(self, label: str, data: bytes = b"", **_kw: Any) -> bool:
        self.widget_helps.append(("download_button", str(label), _kw.get("help")))
        self.downloads.append((str(label), data))
        return False


def _serie_sintetica_com_lacunas() -> pd.DataFrame:
    def _row(comp: str, ac: float, anc: float, pc: float, pnc: float, pl_c: float, res: float, disp: float, est: float) -> dict[str, Any]:
        at = ac + anc
        pt = pc + pnc
        pl_aj = pl_c + res
        ind = calcular_indicadores_patrimoniais(
            ativo_total=at,
            ativo_circulante=ac,
            passivo_circulante=pc,
            passivo_nao_circulante=pnc,
            pl_ajustado=pl_aj,
            disponibilidades=disp,
            estoques=est,
        )
        return {
            "competencia": comp,
            "tipo_balancete": "MENSAL",
            "ativo_total": at,
            "ativo_circulante": ac,
            "ativo_nao_circulante": anc,
            "passivo_total": pt,
            "passivo_circulante": pc,
            "passivo_nao_circulante": pnc,
            "pl_contabil": pl_c,
            "resultado_aberto": res,
            "pl_ajustado": pl_aj,
            "diff_equacao": 0.0,
            "status_validacao": "OK",
            "disponibilidades": disp,
            "contas_receber": 500_000.0,
            "estoques": est,
            "creditos_tributarios": 65_000.0,
            "imobilizado": anc,
            "obrigacoes_trabalhistas": 280_000.0,
            "obrigacoes_tributarias": 90_000.0,
            "fornecedores": 1_500_000.0,
            "fornecedores_imobilizado": 10_000.0,
            "credores_diversos": 50_000.0,
            "emprestimos_cp": 250_000.0,
            "emprestimos_lp": pnc,
            "emprestimos_totais": 250_000.0 + pnc,
            **ind,
        }

    # Inclui lacunas reais (2024-11 e 2025-11 ausentes)
    return pd.DataFrame(
        [
            _row("2024-10", 2_500_000.0, 1_080_000.0, 2_200_000.0, 330_000.0, 1_410_000.0, -360_000.0, 320_000.0, 1_100_000.0),
            _row("2024-12", 2_216_000.0, 1_080_000.0, 2_100_000.0, 328_000.0, 1_429_000.0, -561_000.0, 86_000.0, 1_220_000.0),
            _row("2025-10", 2_107_000.0, 1_042_000.0, 2_405_000.0, 261_000.0, 853_000.0, -369_000.0, 56_000.0, 1_267_000.0),
            _row("2025-12", 2_127_000.0, 1_054_000.0, 2_625_000.0, 230_000.0, 853_000.0, -526_000.0, 211_000.0, 1_312_000.0),
            _row("2026-01", 2_053_000.0, 1_055_000.0, 2_566_000.0, 220_000.0, 327_000.0, -5_000.0, 33_000.0, 1_296_000.0),
        ]
    )


def _contas_sinteticas() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"competencia": "2026-01", "classificacao": "1", "codigo_reduzido": "60000", "descricao": "ATIVO", "nivel": 1, "grupo": "ATIVO", "eh_sintetica": 1, "saldo_anterior": 3_182_000.0, "natureza_anterior": "D", "debitos": 4_000_000.0, "creditos": 4_074_000.0, "saldo_atual": 3_108_000.0, "natureza_atual": "D"},
            {"competencia": "2026-01", "classificacao": "1.01", "codigo_reduzido": "60001", "descricao": "ATIVO CIRCULANTE", "nivel": 2, "grupo": "ATIVO", "eh_sintetica": 1, "saldo_anterior": 2_127_000.0, "natureza_anterior": "D", "debitos": 4_000_000.0, "creditos": 4_074_000.0, "saldo_atual": 2_053_000.0, "natureza_atual": "D"},
            {"competencia": "2026-01", "classificacao": "1.01.04", "codigo_reduzido": "00135", "descricao": "ESTOQUE", "nivel": 3, "grupo": "ATIVO", "eh_sintetica": 1, "saldo_anterior": 1_312_000.0, "natureza_anterior": "D", "debitos": 260_000.0, "creditos": 276_000.0, "saldo_atual": 1_296_000.0, "natureza_atual": "D"},
            {"competencia": "2026-01", "classificacao": "1.01.04.002", "codigo_reduzido": "00137", "descricao": "BENS PARA REVENDA", "nivel": 4, "grupo": "ATIVO", "eh_sintetica": 0, "saldo_anterior": 114_000.0, "natureza_anterior": "D", "debitos": 3_000.0, "creditos": 6_000.0, "saldo_atual": 111_000.0, "natureza_atual": "D"},
            {"competencia": "2026-01", "classificacao": "2", "codigo_reduzido": "70000", "descricao": "PASSIVO", "nivel": 1, "grupo": "PASSIVO", "eh_sintetica": 1, "saldo_anterior": 2_855_000.0, "natureza_anterior": "C", "debitos": 780_000.0, "creditos": 711_000.0, "saldo_atual": 2_786_000.0, "natureza_atual": "C"},
            {"competencia": "2026-01", "classificacao": "3", "codigo_reduzido": "80000", "descricao": "PATRIMÔNIO LÍQUIDO", "nivel": 1, "grupo": "PL", "eh_sintetica": 1, "saldo_anterior": 327_000.0, "natureza_anterior": "C", "debitos": 0.0, "creditos": 0.0, "saldo_atual": 327_000.0, "natureza_atual": "C"},
            {"competencia": "2026-01", "classificacao": "4", "codigo_reduzido": "90000", "descricao": "RESULTADO", "nivel": 1, "grupo": "RESULTADO", "eh_sintetica": 1, "saldo_anterior": 0.0, "natureza_anterior": None, "debitos": 1_505_000.0, "creditos": 1_500_000.0, "saldo_atual": -5_000.0, "natureza_atual": "D"},
        ]
    )


def test_graficos_balanco_light_dark_lacunas_e_sem_azul() -> None:
    df_s = _serie_sintetica_com_lacunas()
    row_atu = df_s.loc[df_s["competencia"] == "2026-01"].iloc[0].to_dict()
    row_folga = {**row_atu, "ativo_circulante": 2_800_000.0, "passivo_circulante": 2_200_000.0}
    row_pl_neg = {**row_atu, "pl_ajustado": -120_000.0}
    df_pl_neg = df_s.copy()
    df_pl_neg["pl_ajustado"] = -50_000.0
    df_pl_neg["passivo_total"] = df_pl_neg["ativo_total"] + 50_000.0

    for tema in ("light", "dark"):
        with patch.object(bal_page, "_theme_type", return_value=tema):
            f_ev = bal_page.construir_fig_evolucao_patrimonial(df_s, competencia_sel="2026-01")
            f_ev_neg = bal_page.construir_fig_evolucao_patrimonial(df_pl_neg, competencia_sel="2026-01")
            f_lq = bal_page.construir_fig_liquidez_giro(df_s, competencia_sel="2026-01")
            f_cp = bal_page.construir_fig_composicao_balanco(row_atu, competencia_label="01/2026")
            f_cp_fg = bal_page.construir_fig_composicao_balanco(row_folga, competencia_label="01/2026")
            f_cp_neg = bal_page.construir_fig_composicao_balanco(row_pl_neg, competencia_label="01/2026")
            for fig in (f_ev, f_ev_neg, f_lq, f_cp, f_cp_fg, f_cp_neg):
                assert fig.layout.hovermode == "closest"
                assert fig.layout.showlegend is False
                for ax_name in ("xaxis", "xaxis2", "yaxis", "yaxis2"):
                    ax = getattr(fig.layout, ax_name, None)
                    if ax is not None:
                        assert ax.showspikes is False, f"{ax_name}.showspikes != False ({tema})"
                js = fig.to_json().lower()
                for azul in _PLOTLY_AZUIS:
                    assert azul not in js, f"Azul padrão Plotly ({tema}): {azul}"

            # 1. Evolução Patrimonial ("Efeito Tesoura")
            assert f_ev.layout.yaxis.tickprefix == "R$ "
            assert f_ev.layout.xaxis.tickangle == 0
            fills_ev = [t for t in f_ev.data if (getattr(t, "fill", None) or "") in ("tozeroy", "tonexty")]
            assert len(fills_ev) >= 4  # segmentos separados por lacunas
            assert sum(1 for t in fills_ev if t.fill == "tozeroy") == sum(1 for t in fills_ev if t.fill == "tonexty")
            for ft in fills_ev:
                assert ft.hoverinfo == "skip"
                fg = getattr(ft, "fillgradient", None)
                assert fg is None or getattr(fg, "type", None) in (None, "none")
                assert ft.line.width == 0
            ann_ev = [str(a.text) for a in f_ev.layout.annotations]
            assert any("Sem PDF" in t for t in ann_ev)
            assert any("Colchão de PL" in t for t in ann_ev)
            assert any("Pico do PL" in t for t in ann_ev)
            # Curvas principais limpas (mode=lines, connectgaps=False, sem fill/fillgradient)
            linhas_ev = [t for t in f_ev.data if t.name in ("Ativo Total", "Passivo Exigível")]
            assert len(linhas_ev) == 2
            for ln in linhas_ev:
                assert ln.mode == "lines" and ln.connectgaps is False
                assert (getattr(ln, "fill", None) or "none") == "none"
                fg = getattr(ln, "fillgradient", None)
                assert fg is None or getattr(fg, "type", None) in (None, "none")
            # Com PL < 0 em todos os meses, não exibe callout de Pico do PL
            assert not any("Pico do PL" in str(a.text) for a in f_ev_neg.layout.annotations)

            # 2. Liquidez & Giro (painel sincronizado 2 andares: curvas + barras CCL)
            assert getattr(f_lq.layout, "xaxis2", None) is not None
            assert getattr(f_lq.layout, "yaxis2", None) is not None
            assert f_lq.layout.yaxis2.tickprefix == "R$ "
            assert f_lq.layout.xaxis2.tickangle == 0
            assert any(
                s.type == "line" and abs(float(s.y0) - 1.0) < 1e-6 and abs(float(s.y1) - 1.0) < 1e-6
                for s in f_lq.layout.shapes
            )
            assert any(
                s.type == "rect" and abs(float(s.y0) - 0.0) < 1e-6 and abs(float(s.y1) - 1.0) < 1e-6
                for s in f_lq.layout.shapes
            )
            ann_eq = [a for a in f_lq.layout.annotations if "Equilíbrio CP" in str(a.text)]
            assert ann_eq and ann_eq[0].xanchor == "left" and float(ann_eq[0].x) <= 0.05
            ccl_bars = [t for t in f_lq.data if getattr(t, "type", "") == "bar"]
            assert len(ccl_bars) == 1
            linhas_lq = [t for t in f_lq.data if t.name in ("Liquidez Corrente", "Liquidez Seca")]
            assert len(linhas_lq) == 2
            for ln in linhas_lq:
                assert ln.mode == "lines" and ln.connectgaps is False
                assert (getattr(ln, "fill", None) or "none") == "none"
                fg = getattr(ln, "fillgradient", None)
                assert fg is None or getattr(fg, "type", None) in (None, "none")
            fills_lq = [t for t in f_lq.data if (getattr(t, "fill", None) or "") in ("tozeroy", "tonexty")]
            assert len(fills_lq) >= 2 and all(ft.fill == "tonexty" for ft in fills_lq)
            for ft in fills_lq:
                assert ft.hoverinfo == "skip"
                assert ft.line.width == 0
                fg = getattr(ft, "fillgradient", None)
                assert fg is None or getattr(fg, "type", None) in (None, "none")
            cores_ccl = {str(c) for c in ccl_bars[0].marker.color if "0,0,0,0" not in str(c)}
            assert len(cores_ccl) == 2, f"CCL deveria ter cor positiva e negativa ({tema}): {cores_ccl}"
            assert "CCL (AC − PC)" in str(ccl_bars[0].hovertext[-1])

            # 3. Composição do Balanço (Balanço em "T" vertical espelhado)
            traces_por_nome = {t.name: t for t in f_cp.data}
            assert traces_por_nome["PL Ajustado"].marker.color != traces_por_nome["Estoques"].marker.color
            assert traces_por_nome["Clientes / Cartões"].marker.color != traces_por_nome["Estoques"].marker.color
            assert traces_por_nome["Clientes / Cartões"].marker.color != traces_por_nome["PL Ajustado"].marker.color
            # Paridade semântica Light ↔ Dark (sem âmbar/marrom em Fornecedores/Empréstimos)
            cor_forn = str(traces_por_nome["Fornecedores"].marker.color).lower()
            cor_emp = str(traces_por_nome["Empréstimos (CP + LP)"].marker.color).lower()
            cor_obrig = str(traces_por_nome["Obrig. Trab. & Trib."].marker.color).lower()
            assert ("#b91c1c" in cor_forn) or ("185, 28, 28" in cor_forn) or ("185,28,28" in cor_forn), f"Fornecedores fora de DANGER ({tema}): {cor_forn}"
            assert ("#b91c1c" in cor_emp) or ("185, 28, 28" in cor_emp) or ("185,28,28" in cor_emp), f"Empréstimos fora de DANGER ({tema}): {cor_emp}"
            assert ("#f0b429" in cor_obrig) or ("240, 180, 41" in cor_obrig) or ("240,180,41" in cor_obrig), f"Obrig fora de AMBER ({tema}): {cor_obrig}"
            assert "240,180,41" not in cor_forn and "#f0b429" not in cor_forn
            assert "240,180,41" not in cor_emp and "#f0b429" not in cor_emp
            # Descasamento em DANGER nos dois temas
            ann_desc = [a for a in f_cp.layout.annotations if "Descasamento" in str(a.text)]
            assert len(ann_desc) == 1
            bd_desc = str(ann_desc[0].bordercolor).lower()
            assert ("#b91c1c" in bd_desc) or ("185,28,28" in bd_desc) or ("185, 28, 28" in bd_desc), f"Descasamento fora de DANGER ({tema}): {bd_desc}"
            for tr in f_cp.data:
                if getattr(tr, "type", "") == "bar":
                    assert getattr(tr.marker, "cornerradius", 0) == 0
            ann_cp = [str(a.text) for a in f_cp.layout.annotations]
            assert any("APLICAÇÃO (ATIVO)" in t for t in ann_cp)
            assert any("ORIGEM (PASSIVO + PL)" in t for t in ann_cp)
            assert any("Descasamento" in t for t in ann_cp)
            assert any("Folga de Giro" in str(a.text) for a in f_cp_fg.layout.annotations)
            # Verifica afastamento vertical dos rótulos laterais (zero colisão)
            ys_esq = sorted(float(a.ay) for a in f_cp.layout.annotations if a.xanchor == "right" and a.showarrow)
            ys_dir = sorted(float(a.ay) for a in f_cp.layout.annotations if a.xanchor == "left" and a.showarrow)
            min_sep_esp = float(f_cp.layout.yaxis.range[1]) * 0.05
            assert all((ys_esq[i + 1] - ys_esq[i]) >= min_sep_esp for i in range(len(ys_esq) - 1))
            assert all((ys_dir[i + 1] - ys_dir[i]) >= min_sep_esp for i in range(len(ys_dir) - 1))
            # PL negativo exibe aviso sem quebrar barra empilhada
            assert any("negativo" in str(a.text).lower() for a in f_cp_neg.layout.annotations)

    # Zero hex literal em ui/pages/balanco_patrimonial.py e no CSS .st-key-ef_dre_subtabs
    src = (RAIZ / "ui" / "pages" / "balanco_patrimonial.py").read_text(encoding="utf-8")
    assert not re.findall(r"#[0-9A-Fa-f]{6}\b", src)
    theme_src = (RAIZ / "ui" / "theme.py").read_text(encoding="utf-8")
    bloco_tabs = theme_src.split("st-key-ef_dre_subtabs", 1)[1].split("Cockpit Executivo FP&A", 1)[0]
    assert not re.findall(r"#[0-9A-Fa-f]{6}\b", bloco_tabs)

    # Regressão: watermark PATRIMÔNIO LÍQUIDO (COLCHÃO) afastado da caixa Pico do PL
    rows_18 = []
    ano, mes = 2023, 5
    for idx in range(18):
        pl_v = 1_620_000.0 if idx == 6 else (900_000.0 + (idx % 3) * 40_000.0)
        pa_v = 2_550_000.0
        rows_18.append(
            {
                "competencia": f"{ano:04d}-{mes:02d}",
                "ativo_total": pa_v + pl_v,
                "passivo_total": pa_v,
                "pl_ajustado": pl_v,
            }
        )
        mes += 1
        if mes > 12:
            mes = 1
            ano += 1
    with patch.object(bal_page, "_theme_type", return_value="light"):
        f_18 = bal_page.construir_fig_evolucao_patrimonial(pd.DataFrame(rows_18), competencia_sel="2024-10")
    anns_pk = [a for a in f_18.layout.annotations if "Pico do PL" in str(a.text)]
    anns_wm = [a for a in f_18.layout.annotations if "PATRIMÔNIO LÍQUIDO (COLCHÃO)" in str(a.text)]
    assert len(anns_pk) == 1 and len(anns_wm) == 1
    pk_a, wm_a = anns_pk[0], anns_wm[0]
    assert abs(float(wm_a.x) - float(pk_a.x)) >= 6.0
    if pk_a.xanchor == "left":
        assert float(wm_a.x) > float(pk_a.x)


def test_render_balanco_lentes_empty_state_tooltips_e_excel() -> None:
    df_s = _serie_sintetica_com_lacunas()
    df_ct = _contas_sinteticas()

    # Empty state limpo
    st_vazio = _FakeStBalanco()
    with patch.object(bal_page, "st", st_vazio), patch("ui.export_excel.st", st_vazio):
        bal_page.render_balanco_patrimonial(pd.DataFrame(), None)
    assert not st_vazio.errors
    assert not st_vazio.charts
    assert any("balancete_patrimonial" in m for m in st_vazio.infos)

    # Renderização completa para todas as 3 lentes + fallback None
    for lente_sel, tipo_esp in (
        (None, "scatter"),
        (bal_page.LENTE_EVOLUCAO, "scatter"),
        (bal_page.LENTE_LIQUIDEZ, "scatter"),
        (bal_page.LENTE_COMPOSICAO, "bar"),
    ):
        fst = _FakeStBalanco({"bal_lente_ativa": lente_sel})
        with (
            patch.object(bal_page, "st", fst),
            patch("ui.components.st", fst),
            patch("ui.export_excel.st", fst),
        ):
            bal_page.render_balanco_patrimonial(
                df_s,
                lambda comp, grupo=None, nivel_max=None: df_ct,
            )
        assert not fst.errors
        assert len(fst.charts) == 1
        assert any(getattr(t, "type", "") == tipo_esp for t in fst.charts[0].data)
        sem_help = [(k, l) for k, l, h in fst.widget_helps if not str(h or "").strip()]
        assert not sem_help, f"Widgets sem help= na lente {lente_sel}: {sem_help}"

        joined = "\n".join(fst.markdowns)
        assert joined.count('class="ef-fc-hero"') == 4
        assert "Equação Patrimonial: OK (Diff R$ 0,00)" in joined
        assert "11/2024" in joined and "11/2025" in joined
        assert "ef-fc-scorecard" in joined
        assert "ef-dre-table" in joined
        assert joined.count("ef-tip-btn") >= 25

        # Grupos estruturais do Scorecard em accordion HTML5 <details>/<summary> (sem .is-highlight)
        row_atu_sc = df_s.loc[df_s["competencia"] == "2026-01"].iloc[0].to_dict()
        row_cmp_sc = df_s.loc[df_s["competencia"] == "2025-12"].iloc[0].to_dict()
        sc_html = bal_page.construir_scorecard_balanco_html(
            row_atu_sc, row_cmp_sc, label_atual="01/2026", label_comp="12/2025"
        )
        assert sc_html.count('<details class="ef-sc-group">') == 5
        assert sc_html.count('<summary class="ef-sc-row is-group">') == 5
        assert 'is-highlight' not in sc_html
        assert 'onclick' not in sc_html.lower()
        assert '<script' not in sc_html.lower()

        # Valida bytes .xlsx gerados com 2 abas
        assert len(fst.downloads) == 1
        wb = openpyxl.load_workbook(io.BytesIO(fst.downloads[0][1]))
        assert wb.sheetnames == ["Resumo & Indicadores", "Balancete Completo"]
        wb.close()

    # Validação direta de montar_planilhas_excel_balanco + excel_bytes
    row_atu = df_s.loc[df_s["competencia"] == "2026-01"].iloc[0].to_dict()
    row_cmp = df_s.loc[df_s["competencia"] == "2025-12"].iloc[0].to_dict()
    sheets = bal_page.montar_planilhas_excel_balanco(
        row_atu, row_cmp, df_ct, label_atual="01/2026", label_comp="12/2025"
    )
    wb2 = openpyxl.load_workbook(io.BytesIO(excel_bytes(sheets)))
    assert wb2.sheetnames == ["Resumo & Indicadores", "Balancete Completo"]
    assert wb2["Resumo & Indicadores"].max_row > 10
    assert wb2["Balancete Completo"].max_row == len(df_ct) + 1
    wb2.close()


def test_integracao_4a_subaba_em_render_dre(tmp_path: Path) -> None:
    db = _preparar_db_dre_sintetico(tmp_path)
    df_s = _serie_sintetica_com_lacunas()
    df_ct = _contas_sinteticas()
    fst = _FakeStBalanco({"dre_subtab_ativa": "Balanço Patrimonial"})

    with (
        patch.object(dre_page, "st", fst),
        patch.object(bal_page, "st", fst),
        patch("ui.components.st", fst),
        patch("ui.export_excel.st", fst),
    ):
        dre_page.render_dre(
            carregar_dre_resumo_mensal(db, visao="GERENCIAL"),
            carregar_dre_resumo_mensal(db, visao="OFICIAL"),
            lambda **kw: carregar_dre_arvore(db, **kw),
            lambda **kw: carregar_conciliacao_oficial_gerencial(db, **kw),
            lambda **kw: carregar_cruzamento_dre_bi(db, **kw),
            serie_balanco_df=df_s,
            carregar_contas_balanco_fn=lambda comp, grupo=None, nivel_max=None: df_ct,
        )
    assert not fst.errors
    assert list(dre_page.SUBTABS_DRE) == [
        "Demonstrativo (DRE)",
        "Conciliação Oficial ↔ Gerencial",
        "Auditoria Cruzada (DRE × FCerta × Conta Azul)",
        "Balanço Patrimonial",
    ]
    joined = "\n".join(fst.markdowns)
    assert "Contabilidade (DRE)" in joined
    assert "Equação Patrimonial: OK" in joined
    assert len(fst.charts) == 2  # 1 DRE evolução + 1 Balanço (somente sub-aba ativa)


def test_persistencia_subaba_balanco_com_apptest(tmp_path: Path) -> None:
    """Reproduz o fluxo real no Streamlit 1.62 via AppTest: sub-aba nunca reseta ao trocar lente/mês."""
    from streamlit.testing.v1 import AppTest

    db = _preparar_db_dre_sintetico(tmp_path)
    script = f"""
import sys
from pathlib import Path
import pandas as pd
sys.path.insert(0, {str(RAIZ)!r})
from src.dre_metrics import (
    carregar_conciliacao_oficial_gerencial,
    carregar_cruzamento_dre_bi,
    carregar_dre_arvore,
    carregar_dre_resumo_mensal,
)
from tests.test_balancete_ui import _contas_sinteticas, _serie_sintetica_com_lacunas
from ui.pages.dre import render_dre

db = Path({str(db)!r})
df_s = _serie_sintetica_com_lacunas()
df_ct = _contas_sinteticas()
render_dre(
    carregar_dre_resumo_mensal(db, visao="GERENCIAL"),
    carregar_dre_resumo_mensal(db, visao="OFICIAL"),
    lambda **kw: carregar_dre_arvore(db, **kw),
    lambda **kw: carregar_conciliacao_oficial_gerencial(db, **kw),
    lambda **kw: carregar_cruzamento_dre_bi(db, **kw),
    serie_balanco_df=df_s,
    carregar_contas_balanco_fn=lambda comp, grupo=None, nivel_max=None: df_ct,
)
"""
    at = AppTest.from_string(script, default_timeout=20).run()
    assert not at.exception
    assert at.session_state["dre_subtab_ativa"] == "Demonstrativo (DRE)"

    # 1. Abre a 4ª sub-aba Balanço Patrimonial
    at.segmented_control(key="dre_subtab_ativa").set_value("Balanço Patrimonial").run()
    assert not at.exception
    assert at.session_state["dre_subtab_ativa"] == "Balanço Patrimonial"

    # 2. Clica pela 1ª vez em Liquidez & Giro -> DEVE continuar em Balanço Patrimonial
    at.segmented_control(key="bal_lente_ativa").set_value("Liquidez & Giro").run()
    assert not at.exception
    assert at.session_state["dre_subtab_ativa"] == "Balanço Patrimonial"
    assert at.session_state["bal_lente_ativa"] == "Liquidez & Giro"

    # 3. Clica em Composição do Balanço -> DEVE continuar em Balanço Patrimonial
    at.segmented_control(key="bal_lente_ativa").set_value("Composição do Balanço").run()
    assert not at.exception
    assert at.session_state["dre_subtab_ativa"] == "Balanço Patrimonial"
    assert at.session_state["bal_lente_ativa"] == "Composição do Balanço"

    # 4. Troca Competência para 2025-12 -> DEVE continuar em Balanço Patrimonial
    at.selectbox(key="bal_comp_sel").set_value("2025-12").run()
    assert not at.exception
    assert at.session_state["dre_subtab_ativa"] == "Balanço Patrimonial"
    assert at.session_state["bal_comp_sel"] == "2025-12"

    # 5. Alterna toggle Expandir subcontas -> abre os 5 <details> sem resetar sub-aba
    md_fechado = "\n".join(str(m.value) for m in at.markdown)
    assert md_fechado.count('<details class="ef-sc-group">') == 5
    assert md_fechado.count('<details class="ef-sc-group" open>') == 0
    at.toggle(key="ef_bp_sc_expand_all").set_value(True).run()
    assert not at.exception
    assert at.session_state["dre_subtab_ativa"] == "Balanço Patrimonial"
    assert at.session_state["ef_bp_sc_expand_all"] is True
    md_aberto = "\n".join(str(m.value) for m in at.markdown)
    assert md_aberto.count('<details class="ef-sc-group" open>') == 5


def test_scorecard_balanco_accordion_details_summary() -> None:
    df_s = _serie_sintetica_com_lacunas()
    row_atu = df_s.loc[df_s["competencia"] == "2026-01"].iloc[0].to_dict()
    row_cmp = df_s.loc[df_s["competencia"] == "2025-12"].iloc[0].to_dict()

    sc_closed = bal_page.construir_scorecard_balanco_html(
        row_atu, row_cmp, label_atual="01/2026", label_comp="12/2025", expand_all=False
    )
    sc_open = bal_page.construir_scorecard_balanco_html(
        row_atu, row_cmp, label_atual="01/2026", label_comp="12/2025", expand_all=True
    )

    assert sc_closed.count('<details class="ef-sc-group">') == 5
    assert sc_closed.count('<details class="ef-sc-group" open>') == 0
    assert sc_closed.count('<summary class="ef-sc-row is-group">') == 5
    assert sc_open.count('<details class="ef-sc-group" open>') == 5
    assert "is-highlight" not in sc_closed
    assert "onclick" not in sc_closed.lower()
    assert "<script" not in sc_closed.lower()

    blocos = re.findall(r'<details class="ef-sc-group"[^>]*>(.*?)</details>', sc_closed, flags=re.DOTALL)
    assert len(blocos) == 5
    esperado_por_grupo = [
        ("Ativo Circulante", ["Disponibilidades", "Clientes / Cartões", "Estoques", "Créditos Tributários"]),
        ("Ativo Não Circulante", ["Imobilizado (Líq.)"]),
        ("Passivo Circulante", ["Fornecedores", "Obrig. Trabalhistas &amp; Trib.", "Empréstimos CP"]),
        ("Passivo Não Circulante", ["Empréstimos LP"]),
        ("Patrimônio Líquido (Ajustado)", ["PL Contábil", "Resultado Aberto (Exerc.)"]),
    ]
    for bloco, (grupo_lbl, subcontas) in zip(blocos, esperado_por_grupo):
        assert grupo_lbl in bloco
        for sub in subcontas:
            assert sub in bloco, f"Subconta {sub!r} ausente no grupo {grupo_lbl!r}"

    # CSS do accordion presente e sem hex literal fora da Paleta 6
    theme_src = (RAIZ / "ui" / "theme.py").read_text(encoding="utf-8")
    for sel in (".ef-sc-accordion", ".ef-sc-row.is-group", ".ef-sc-caret", "::-webkit-details-marker"):
        assert sel in theme_src, f"Seletor CSS ausente em ui/theme.py: {sel}"
    bloco_sc_css = theme_src.split(".ef-sc-accordion {{", 1)[1].split(".ef-fc-cal3m-card {{", 1)[0]
    assert not re.findall(r"#[0-9A-Fa-f]{6}\b", bloco_sc_css)


def test_ast_sem_nomes_indefinidos_fase3b() -> None:
    builtin_names = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__package__"}
    for arq in (
        RAIZ / "ui" / "pages" / "balanco_patrimonial.py",
        RAIZ / "ui" / "pages" / "dre.py",
        RAIZ / "ui" / "theme.py",
        RAIZ / "dashboard.py",
    ):
        tree = ast.parse(arq.read_text(encoding="utf-8"), filename=str(arq))
        definidos = set(builtin_names)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                definidos.add(node.name)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for a in (
                        list(node.args.posonlyargs)
                        + list(node.args.args)
                        + list(node.args.kwonlyargs)
                    ):
                        definidos.add(a.arg)
                    if node.args.vararg:
                        definidos.add(node.args.vararg.arg)
                    if node.args.kwarg:
                        definidos.add(node.args.kwarg.arg)
            elif isinstance(node, ast.Import):
                for al in node.names:
                    definidos.add(al.asname or al.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                for al in node.names:
                    definidos.add(al.asname or al.name)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                definidos.add(node.id)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                definidos.add(node.name)
            elif isinstance(node, ast.comprehension):
                if isinstance(node.target, ast.Name):
                    definidos.add(node.target.id)
                elif isinstance(node.target, (ast.Tuple, ast.List)):
                    for el in node.target.elts:
                        if isinstance(el, ast.Name):
                            definidos.add(el.id)
            elif isinstance(node, ast.Lambda):
                for a in (
                    list(node.args.posonlyargs)
                    + list(node.args.args)
                    + list(node.args.kwonlyargs)
                ):
                    definidos.add(a.arg)

        indefinidos = {
            node.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in definidos
        }
        assert not indefinidos, f"Possíveis NameErrors em {arq.name}: {sorted(indefinidos)}"
