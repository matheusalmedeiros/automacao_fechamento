"""Testes offline de renderização da aba Contabilidade (DRE) e varredura AST (Fase 2)."""

from __future__ import annotations

import ast
import builtins
import sqlite3
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from src.dre_contabil_sync import garantir_schema_dre, parsear_pdf_preliminar_2026_09, sincronizar_dre_contabil
from src.dre_metrics import (
    carregar_conciliacao_oficial_gerencial,
    carregar_cruzamento_dre_bi,
    carregar_dre_arvore,
    carregar_dre_resumo_mensal,
)
from tests.test_dre_contabil import _FakePdfReader, _criar_xlsx_sintetico
from ui.pages import dre as dre_page

RAIZ = Path(__file__).resolve().parent.parent
_PLOTLY_AZUIS = ("#636efa", "#1f77b4", "#4c78a8", "#00b4d8", "#0ea5e9", "#3b82f6", "#2563eb")


class _FakeCtx:
    def __enter__(self) -> "_FakeCtx":
        return self

    def __exit__(self, *_args: Any) -> bool:
        return False


class _FakeStDRE:
    """Mock mínimo de Streamlit capaz de executar render_dre em múltiplos cenários."""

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

    def columns(self, spec: Any, **_kw: Any) -> list[_FakeCtx]:
        n = spec if isinstance(spec, int) else len(spec)
        return [_FakeCtx() for _ in range(n)]

    def tabs(self, labels: list[str]) -> list[_FakeCtx]:
        return [_FakeCtx() for _ in labels]

    def container(self, **_kw: Any) -> _FakeCtx:
        return _FakeCtx()

    def segmented_control(
        self,
        label: str,
        options: list[Any],
        default: Any = None,
        key: str | None = None,
        **_kw: Any,
    ) -> Any:
        if key and key in self._overrides:
            return self._overrides[key]
        if label in self._overrides:
            return self._overrides[label]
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
        opts = list(options)
        if key and key in self._overrides:
            return self._overrides[key]
        if label in self._overrides:
            return self._overrides[label]
        if format_func is not None and opts:
            _ = [format_func(o) for o in opts]
        return opts[index] if opts else None

    def text_input(self, _label: str, value: str = "", key: str | None = None, **_kw: Any) -> str:
        if key and key in self._overrides:
            return str(self._overrides[key])
        return value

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


def _preparar_db_dre_sintetico(tmp_path: Path) -> Path:
    dre_dir = tmp_path / "dre_src"
    db = tmp_path / "dre_ui.db"
    lock = tmp_path / "dre.lock"

    _criar_xlsx_sintetico(
        dre_dir / "2025" / "2025.12" / "Eficácia - 202512 - Demonstrações Contábeis Customizadas.xlsx",
        2025,
        list(range(1, 13)),
        escala=0.9,
    )
    _criar_xlsx_sintetico(
        dre_dir / "2026" / "2026.08" / "Eficácia - 202608 - Demonstrações Contábeis Gerenciais.xlsx",
        2026,
        list(range(1, 9)),
        escala=1.0,
    )
    pdf_fake = (
        dre_dir / "2026" / "2026.09"
        / "Eficácia - 20261027 - Apresentação por Competência - Demonstrações Contábeis Gerenciais.pptx.pdf"
    )
    pdf_fake.parent.mkdir(parents=True, exist_ok=True)
    pdf_fake.write_bytes(b"%PDF-1.4 mock")

    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS resultados_consolidados (
            "Data Fim" TEXT,
            "Venda Total" REAL,
            "CMV Revenda" REAL,
            "CMV Requisicao Final" REAL
        );
        CREATE TABLE IF NOT EXISTS fluxo_caixa_consolidado (
            "Mês/Ano" TEXT,
            Macro_Categoria TEXT,
            "Valor (R$)" REAL
        );
        """
    )
    for m in range(1, 10):
        ultimo_dia = 28 if m == 2 else (30 if m in (4, 6, 9) else 31)
        conn.execute(
            "INSERT INTO resultados_consolidados VALUES (?, ?, ?, ?)",
            (f"{ultimo_dia:02d}/{m:02d}/2026", 110000.0 + m * 1000.0, 2000.0, 18000.0),
        )
        # Divergência proposital em 2026-05: DRE=1500.00 vs CA=15127.84 -> delta=-13627.84
        juros = 15127.84 if m == 5 else 1500.00
        conn.executemany(
            "INSERT INTO fluxo_caixa_consolidado VALUES (?, ?, ?)",
            [
                (f"{m:02d}/2026", "RECEITA_OPERACIONAL_BRUTA", 112000.0),
                (f"{m:02d}/2026", "DESPESAS_PESSOAL", -25000.0),
                (f"{m:02d}/2026", "ENCARGOS_PESSOAL", -10000.0),
                (f"{m:02d}/2026", "JUROS_ANTECIPACAO", -juros),
            ],
        )
    conn.commit()
    conn.close()

    with patch("src.dre_contabil_sync.pypdf.PdfReader", _FakePdfReader):
        sincronizar_dre_contabil(dre_dir, db, lock_path=lock)
    return db


def _rodar_render(db: Path, overrides: dict[str, Any] | None = None) -> _FakeStDRE:
    fake_st = _FakeStDRE(overrides)
    res_g = carregar_dre_resumo_mensal(db, visao="GERENCIAL")
    res_o = carregar_dre_resumo_mensal(db, visao="OFICIAL")
    with patch.object(dre_page, "st", fake_st), patch("ui.components.st", fake_st):
        dre_page.render_dre(
            res_g,
            res_o,
            lambda **kw: carregar_dre_arvore(db, **kw),
            lambda **kw: carregar_conciliacao_oficial_gerencial(db, **kw),
            lambda **kw: carregar_cruzamento_dre_bi(db, **kw),
        )
    return fake_st


def test_render_dre_gerencial_oficial_preliminar_e_ytd(tmp_path: Path) -> None:
    db = _preparar_db_dre_sintetico(tmp_path)

    # 1. GERENCIAL + 2026-08 (XLSX) + busca nas 3 sub-abas DRE persistentes
    st_08 = _rodar_render(db, {"dre_visao": "GERENCIAL", "dre_recorte": "Mês", "dre_mes_sel": "2026-08", "dre_det_nivel": "Completa", "dre_det_busca": "4.03.04.009", "dre_subtab_ativa": "Demonstrativo (DRE)"})
    joined_08 = "\n".join(st_08.markdowns)
    assert "Contabilidade (DRE)" in joined_08
    assert "4.03.04.009" in joined_08
    assert len(st_08.charts) == 1
    assert not st_08.errors

    st_08_c = _rodar_render(db, {"dre_visao": "GERENCIAL", "dre_recorte": "Mês", "dre_mes_sel": "2026-08", "dre_subtab_ativa": "Conciliação Oficial ↔ Gerencial"})
    assert "Residual: R$ 0,00" in "\n".join(st_08_c.markdowns)
    assert not st_08_c.errors

    st_08_a = _rodar_render(db, {"dre_visao": "GERENCIAL", "dre_recorte": "Mês", "dre_mes_sel": "2026-08", "dre_subtab_ativa": "Auditoria Cruzada (DRE × FCerta × Conta Azul)"})
    joined_08_a = "\n".join(st_08_a.markdowns)
    assert "DIVERGENCIA" in joined_08_a
    assert "-R$ 13.627,84" in joined_08_a
    assert "2026-05" in joined_08_a
    assert any("CMV FCerta" in c for c in st_08_a.captions)
    assert len(st_08_a.charts) == 2
    assert not st_08_a.errors

    # 2. GERENCIAL + 2026-09 (PDF_PRELIMINAR) na conciliação
    st_09 = _rodar_render(db, {"dre_visao": "GERENCIAL", "dre_recorte": "Mês", "dre_mes_sel": "2026-09", "dre_subtab_ativa": "Conciliação Oficial ↔ Gerencial"})
    joined_09 = "\n".join(st_09.markdowns)
    assert "Preliminar · PDF (R$ mil)" in joined_09
    assert any("preliminar" in msg.lower() for msg in st_09.infos)  # aviso na conciliação
    assert "Residual: R$ 0,00" in joined_09  # fallback YTD conciliado abaixo do aviso
    assert not st_09.errors

    # 3. OFICIAL + 2026-08
    st_of = _rodar_render(db, {"dre_visao": "OFICIAL", "dre_recorte": "Mês", "dre_mes_sel": "2026-08"})
    joined_of = "\n".join(st_of.markdowns)
    assert "Lucro Bruto" in joined_of
    assert not st_of.errors

    # 4. Acumulado (YTD) 2026 + série completa
    st_ytd = _rodar_render(db, {"dre_visao": "GERENCIAL", "dre_recorte": "Acumulado (YTD)", "dre_ano_sel": 2026, "dre_evol_janela": "Série completa 2023–2026", "dre_evol_metrica": "Margem EBITDA (%)"})
    joined_ytd = "\n".join(st_ytd.markdowns)
    assert "YTD 2026" in joined_ytd
    assert "Preliminar · PDF (R$ mil)" in joined_ytd
    assert not st_ytd.errors


def test_render_dre_estado_vazio_e_erro_carga(tmp_path: Path) -> None:
    db_vazio = tmp_path / "vazio.db"
    fake_st = _FakeStDRE()
    with patch.object(dre_page, "st", fake_st), patch("ui.components.st", fake_st):
        dre_page.render_dre(
            carregar_dre_resumo_mensal(db_vazio, visao="GERENCIAL"),
            carregar_dre_resumo_mensal(db_vazio, visao="OFICIAL"),
            lambda **kw: carregar_dre_arvore(db_vazio, **kw),
            lambda **kw: carregar_conciliacao_oficial_gerencial(db_vazio, **kw),
            lambda **kw: carregar_cruzamento_dre_bi(db_vazio, **kw),
        )
    assert any("dre_contabil_*" in msg for msg in fake_st.infos)
    assert not fake_st.errors

    fake_err = _FakeStDRE()
    with patch.object(dre_page, "st", fake_err), patch("ui.components.st", fake_err):
        dre_page.render_dre(None, None, lambda **_: {}, lambda **_: {}, lambda **_: {}, erro_carga="Falha simulada")
    assert any("Falha simulada" in e for e in fake_err.errors)


def test_graficos_dre_sem_azul_plotly(tmp_path: Path) -> None:
    db = _preparar_db_dre_sintetico(tmp_path)
    meses = carregar_dre_resumo_mensal(db, visao="GERENCIAL", ano=2026)["meses"]
    cruz = carregar_cruzamento_dre_bi(db, visao="GERENCIAL", ano=2026)["meses"]

    fig1 = dre_page.construir_fig_evolucao_dre(meses, visao="GERENCIAL", metrica_linha="EBITDA")
    fig2 = dre_page.construir_fig_cmv_vs_csp(cruz)
    for fig in (fig1, fig2):
        json_lower = fig.to_json().lower()
        for azul in _PLOTLY_AZUIS:
            assert azul not in json_lower, f"Cor proibida {azul} encontrada no gráfico!"


def test_evolucao_dre_anti_sobreposicao_e_serie_longa() -> None:
    """Valida posicionamento dinâmico em pico (Jul/26) e ocultação de rótulos em > 15 meses."""
    meses_2026 = [
        {"ano_mes": "2026-01", "fonte_tipo": "XLSX", "receita_liquida": 1_468_952.37, "ebitda": 59_690.47, "resultado_liquido": 24_077.02, "margem_ebitda_pct": 4.06},
        {"ano_mes": "2026-02", "fonte_tipo": "XLSX", "receita_liquida": 1_316_900.97, "ebitda": -63_002.22, "resultado_liquido": -98_399.12, "margem_ebitda_pct": -4.78},
        {"ano_mes": "2026-03", "fonte_tipo": "XLSX", "receita_liquida": 1_527_657.18, "ebitda": 158_480.19, "resultado_liquido": 101_287.85, "margem_ebitda_pct": 10.37},
        {"ano_mes": "2026-04", "fonte_tipo": "XLSX", "receita_liquida": 1_394_947.48, "ebitda": -7_773.62, "resultado_liquido": -52_148.33, "margem_ebitda_pct": -0.56},
        {"ano_mes": "2026-05", "fonte_tipo": "XLSX", "receita_liquida": 1_389_037.90, "ebitda": 13_937.73, "resultado_liquido": -18_292.27, "margem_ebitda_pct": 1.00},
        {"ano_mes": "2026-06", "fonte_tipo": "XLSX", "receita_liquida": 1_433_922.14, "ebitda": -3_803.51, "resultado_liquido": -54_410.87, "margem_ebitda_pct": -0.27},
        {"ano_mes": "2026-07", "fonte_tipo": "XLSX", "receita_liquida": 1_622_236.79, "ebitda": 272_074.07, "resultado_liquido": 220_803.50, "margem_ebitda_pct": 16.77},
        {"ano_mes": "2026-08", "fonte_tipo": "XLSX", "receita_liquida": 1_547_375.58, "ebitda": 137_537.06, "resultado_liquido": 99_226.85, "margem_ebitda_pct": 8.89},
        {"ano_mes": "2026-09", "fonte_tipo": "PDF_PRELIMINAR", "receita_liquida": 1_474_300.00, "ebitda": 19_800.00, "resultado_liquido": -25_700.00, "margem_ebitda_pct": 1.34},
    ]

    for metrica in ("EBITDA", "Resultado Líquido", "Margem EBITDA (%)"):
        fig = dre_page.construir_fig_evolucao_dre(meses_2026, visao="GERENCIAL", metrica_linha=metrica)
        bar_tr = fig.data[0]
        line_tr = fig.data[1]
        assert bar_tr.textposition == "outside"
        assert bar_tr.cliponaxis is False
        assert line_tr.cliponaxis is False
        assert list(fig.layout.yaxis.range)[0] == 0.0
        assert list(fig.layout.yaxis.range)[1] > 1_622_236.79 * 1.2
        assert list(fig.layout.yaxis2.range)[1] > list(fig.layout.yaxis2.range)[0]
        positions = list(line_tr.textposition)
        assert len(positions) == len(meses_2026)
        assert positions[6] == "bottom center", f"Jul/26 colidiria em {metrica}: {positions[6]}"
        assert positions[1] == "top center", f"Fev/26 deveria ficar top center em {metrica}: {positions[1]}"
        json_lower = fig.to_json().lower()
        for azul in _PLOTLY_AZUIS:
            assert azul not in json_lower

    # Série longa (> 15 meses): omite rótulos estáticos densos mantendo hover completo
    serie_longa = [
        {
            "ano_mes": f"{2025 + (i // 12):04d}-{(i % 12) + 1:02d}",
            "fonte_tipo": "XLSX",
            "receita_liquida": 1_400_000.0 + i * 5_000.0,
            "ebitda": 50_000.0 + (i % 4) * 20_000.0,
            "resultado_liquido": 10_000.0,
            "margem_ebitda_pct": 4.0,
        }
        for i in range(24)
    ]
    fig_longa = dre_page.construir_fig_evolucao_dre(serie_longa, visao="GERENCIAL", metrica_linha="EBITDA")
    assert fig_longa.data[0].text is None
    assert fig_longa.data[1].text is None
    assert "text" not in (fig_longa.data[1].mode or "")
    assert len(fig_longa.data[0].hovertext) == 24
    assert len(fig_longa.data[1].hovertext) == 24

    # Checagem preventiva no gráfico CMV vs CSP para série longa (> 15 meses)
    cruz_longo = [
        {
            "ano_mes": m["ano_mes"],
            "fonte_tipo": "XLSX",
            "cmv_fcerta": 200_000.0,
            "csp_estoque_contabil": 250_000.0,
            "csp_estoque_media_3m": 240_000.0,
        }
        for m in serie_longa
    ]
    fig_cmv_longo = dre_page.construir_fig_cmv_vs_csp(cruz_longo)
    assert fig_cmv_longo.data[0].text is None
    assert fig_cmv_longo.data[1].text is None
    assert len(fig_cmv_longo.data[0].hovertext) == 24


def test_ast_sem_nomes_indefinidos_em_arquivos_fase2() -> None:
    """Varredura AST conservadora de imports/escopos de topo nos arquivos da Fase 2."""
    alvos = [
        RAIZ / "ui" / "pages" / "dre.py",
        RAIZ / "ui" / "hub_catalog.py",
        RAIZ / "ui" / "pages" / "hub.py",
        RAIZ / "ui" / "sidebar.py",
        RAIZ / "dashboard.py",
    ]
    builtin_names = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__package__"}

    for arq in alvos:
        src = arq.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(arq))
        # Coleta nomes definidos em módulo (imports, defs, classes, atribuições)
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

        indefinidos = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                if node.id not in definidos:
                    indefinidos.add(node.id)

        assert not indefinidos, f"Possíveis NameErrors em {arq.name}: {sorted(indefinidos)}"


def test_zero_use_container_width_em_dashboard_e_ui() -> None:
    """Garante migração completa de use_container_width para width='stretch'/'content' (Streamlit 1.62)."""
    alvos = [RAIZ / "dashboard.py"] + sorted((RAIZ / "ui").rglob("*.py"))
    assert len(alvos) > 1
    achados_ast: list[str] = []
    achados_texto: list[str] = []
    for arq in alvos:
        src = arq.read_text(encoding="utf-8")
        if "use_container_width" in src:
            for ln_no, ln in enumerate(src.splitlines(), 1):
                if "use_container_width" in ln:
                    achados_texto.append(f"{arq.relative_to(RAIZ)}:{ln_no}: {ln.strip()}")
        tree = ast.parse(src, filename=str(arq))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == "use_container_width":
                        achados_ast.append(f"{arq.relative_to(RAIZ)}:{node.lineno} call kw")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                params = [
                    a.arg
                    for a in (
                        list(node.args.posonlyargs)
                        + list(node.args.args)
                        + list(node.args.kwonlyargs)
                    )
                ]
                if "use_container_width" in params:
                    achados_ast.append(f"{arq.relative_to(RAIZ)}:{node.lineno} def {node.name}")
    assert not achados_ast, f"Ocorrências AST de use_container_width: {achados_ast}"
    assert not achados_texto, f"Ocorrências textuais de use_container_width: {achados_texto}"
