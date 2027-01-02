"""Testes offline do Forecast calibrado com DRE Gerencial, Lucro Real e Ponto de Equilíbrio."""

from __future__ import annotations

import ast
import builtins
import sqlite3
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pandas as pd
import pytest

from src.dre_contabil_sync import sincronizar_dre_contabil
from src.forecast_baseline import (
    DEFAULT_ALIQUOTA_IR_CSLL_LUCRO_REAL,
    DEFAULT_META_MARGEM_LIQUIDA,
    GRUPOS_FIXOS_DRE_FORECAST,
    GRUPOS_VARIAVEIS_DRE_FORECAST,
    baseline_trimestre_dre_gerencial,
    calcular_ponto_equilibrio,
    projetar_dre_forecast,
)
from tests.test_dre_contabil import _FakePdfReader, _criar_xlsx_sintetico
from ui.pages import forecast as fc_page

RAIZ = Path(__file__).resolve().parent.parent
_PLOTLY_AZUIS = (
    "#636efa",
    "#1f77b4",
    "#4c78a8",
    "#00b4d8",
    "#0ea5e9",
    "#3b82f6",
    "#2563eb",
)


class _FakeCtx:
    def __enter__(self) -> "_FakeCtx":
        return self

    def __exit__(self, *_args: Any) -> bool:
        return False


class _FakeStForecast:
    """Mock mínimo de Streamlit capaz de executar render_forecast em múltiplos modos."""

    def __init__(self, overrides: dict[str, Any] | None = None) -> None:
        self.session_state: dict[str, Any] = {}
        self._overrides = dict(overrides or {})
        self.markdowns: list[str] = []
        self.captions: list[str] = []
        self.infos: list[str] = []
        self.successes: list[str] = []
        self.warnings: list[str] = []
        self.errors: list[str] = []
        self.charts: list[Any] = []
        self.dataframes: list[Any] = []
        self.downloads: list[str] = []
        self.widget_helps: list[tuple[str, str, Any]] = []

    def columns(self, spec: Any, **_kw: Any) -> list[_FakeCtx]:
        n = spec if isinstance(spec, int) else len(spec)
        return [_FakeCtx() for _ in range(n)]

    def container(self, **_kw: Any) -> _FakeCtx:
        return _FakeCtx()

    def expander(self, _label: str, **_kw: Any) -> _FakeCtx:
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
        self.widget_helps.append(("selectbox", str(label), _kw.get("help")))
        opts = list(options)
        if key and key in self._overrides:
            return self._overrides[key]
        if label in self._overrides:
            return self._overrides[label]
        if format_func is not None and opts:
            _ = [format_func(o) for o in opts]
        return opts[index] if opts else None

    def number_input(
        self,
        label: str,
        value: float = 0.0,
        key: str | None = None,
        **_kw: Any,
    ) -> float:
        self.widget_helps.append(("number_input", str(label), _kw.get("help")))
        if key and key in self._overrides:
            return float(self._overrides[key])
        if label in self._overrides:
            return float(self._overrides[label])
        return float(value)

    def checkbox(
        self,
        label: str,
        value: bool = False,
        key: str | None = None,
        **_kw: Any,
    ) -> bool:
        self.widget_helps.append(("checkbox", str(label), _kw.get("help")))
        if key and key in self._overrides:
            return bool(self._overrides[key])
        if label in self._overrides:
            return bool(self._overrides[label])
        return bool(value)

    def toggle(
        self,
        label: str,
        value: bool = False,
        key: str | None = None,
        **_kw: Any,
    ) -> bool:
        self.widget_helps.append(("toggle", str(label), _kw.get("help")))
        if key and key in self._overrides:
            return bool(self._overrides[key])
        if key and key in self.session_state:
            return bool(self.session_state[key])
        if label in self._overrides:
            return bool(self._overrides[label])
        return bool(value)

    def subheader(self, _body: str, **_kw: Any) -> None:
        return None

    def markdown(self, body: str, **_kw: Any) -> None:
        self.markdowns.append(str(body))

    def caption(self, body: str, **_kw: Any) -> None:
        self.captions.append(str(body))

    def info(self, body: str, **_kw: Any) -> None:
        self.infos.append(str(body))

    def success(self, body: str, **_kw: Any) -> None:
        self.successes.append(str(body))

    def warning(self, body: str, **_kw: Any) -> None:
        self.warnings.append(str(body))

    def error(self, body: str, **_kw: Any) -> None:
        self.errors.append(str(body))

    def plotly_chart(self, fig: Any, **_kw: Any) -> None:
        self.charts.append(fig)

    def dataframe(self, df: Any, **_kw: Any) -> None:
        self.dataframes.append(df)

    def download_button(self, label: str, **_kw: Any) -> bool:
        self.widget_helps.append(("download_button", str(label), _kw.get("help")))
        self.downloads.append(str(label))
        return False


def _preparar_db_forecast_sintetico(tmp_path: Path) -> Path:
    """Cria DB temporário com 01–08/2026 XLSX (+ SUBGRUPO fixo sem filhas) e 09/2026 PDF_PRELIMINAR."""
    dre_dir = tmp_path / "dre_fc"
    db = tmp_path / "forecast_dre.db"
    lock = tmp_path / "forecast_dre.lock"

    _criar_xlsx_sintetico(
        dre_dir / "2026" / "2026.08" / "Eficácia - 202608 - Demonstrações Contábeis Gerenciais.xlsx",
        2026,
        list(range(1, 9)),
        escala=1.0,
    )
    pdf_fake = (
        dre_dir
        / "2026"
        / "2026.09"
        / "Eficácia - 20261027 - Apresentação por Competência - Demonstrações Contábeis Gerenciais.pptx.pdf"
    )
    pdf_fake.parent.mkdir(parents=True, exist_ok=True)
    pdf_fake.write_bytes(b"%PDF-1.4 mock")

    conn = sqlite3.connect(db)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS resultados_consolidados (
            "Data Fim" TEXT,
            "Venda Total" REAL,
            "CMV Revenda" REAL,
            "CMV Requisicao Final" REAL
        )
        """
    )
    for m in range(1, 10):
        ultimo_dia = 28 if m == 2 else (30 if m in (4, 6, 9) else 31)
        conn.execute(
            "INSERT INTO resultados_consolidados VALUES (?, ?, ?, ?)",
            (f"{ultimo_dia:02d}/{m:02d}/2026", 100000.0 + m * 1000.0, 2000.0, 18000.0),
        )
    conn.commit()
    conn.close()

    with patch("src.dre_contabil_sync.pypdf.PdfReader", _FakePdfReader):
        res = sincronizar_dre_contabil(dre_dir, db, lock_path=lock)
    assert len(res["arquivos"]) == 2

    # Injeta exatamente o padrão real do Excel: SUBGRUPO fixo sem linhas ANALITICA filhas
    conn = sqlite3.connect(db)
    for ym in ("2026-06", "2026-07", "2026-08"):
        soma_antiga = conn.execute(
            """
            SELECT COALESCE(SUM(valor), 0.0) FROM dre_contabil_linhas
            WHERE ano_mes = ? AND visao = 'GERENCIAL'
              AND grupo = 'CUSTO E DESPESAS FIXOS' AND subgrupo = 'DESPESAS COMERCIAIS'
              AND tipo_linha = 'ANALITICA'
            """,
            (ym,),
        ).fetchone()[0]
        conn.execute(
            """
            DELETE FROM dre_contabil_linhas
            WHERE ano_mes = ? AND visao = 'GERENCIAL'
              AND grupo = 'CUSTO E DESPESAS FIXOS' AND subgrupo = 'DESPESAS COMERCIAIS'
            """,
            (ym,),
        )
        conn.execute(
            """
            INSERT INTO dre_contabil_linhas (
                ano_mes, visao, ordem, codigo_conta, descricao, grupo, subgrupo,
                nivel, tipo_linha, regime, fixo_variavel, valor,
                fonte_tipo, precisao, arquivo_origem, hash_origem
            ) VALUES (?, 'GERENCIAL', 999, NULL, 'DESPESAS COMERCIAIS',
                      'CUSTO E DESPESAS FIXOS', 'DESPESAS COMERCIAIS',
                      2, 'SUBGRUPO', 'NAO_INFORMADO', 'FIXO', -28000.0,
                      'XLSX', 'CENTAVOS', 'sintetico.xlsx', 'abc123')
            """,
            (ym,),
        )
        delta_fixo = -28000.0 - float(soma_antiga)
        conn.execute(
            """
            UPDATE dre_contabil_mensal
            SET despesas_fixas = ROUND(despesas_fixas + ?, 2),
                ebitda = ROUND(ebitda + ?, 2),
                resultado_liquido = ROUND(resultado_liquido + ?, 2)
            WHERE ano_mes = ? AND visao = 'GERENCIAL'
            """,
            (delta_fixo, delta_fixo, delta_fixo, ym),
        )
        # Garante também uma depreciação real diferente de zero
        conn.execute(
            """
            UPDATE dre_contabil_mensal
            SET depreciacao = -11500.0
            WHERE ano_mes = ? AND visao = 'GERENCIAL'
            """,
            (ym,),
        )
    conn.commit()
    conn.close()
    return db


def _df_historico_sintetico() -> pd.DataFrame:
    linhas = []
    for m, (dt_s, du, venda, cmv_req, cmv_rev) in enumerate(
        [
            ("30/06/2026", 21.0, 1_400_000.0, 240_000.0, 25_000.0),
            ("31/07/2026", 22.8, 1_500_000.0, 260_000.0, 30_000.0),
            ("31/08/2026", 21.4, 1_480_000.0, 255_000.0, 28_000.0),
            ("25/09/2026", 17.8, 1_210_000.0, 210_000.0, 22_000.0),
        ],
        start=1,
    ):
        dt = pd.to_datetime(dt_s, format="%d/%m/%Y")
        linhas.append(
            {
                "Nome da Loja": "Loja Matriz",
                "Mês/Ano": dt.strftime("%m/%Y"),
                "Data Fim": dt_s,
                "Data Fim DT": dt,
                "Qtde Dias Uteis": du,
                "Venda Total": venda,
                "Venda Revenda": venda * 0.15,
                "Venda Requisição": venda * 0.85,
                "DESC VER": 0.0,
                "DESC REQ": venda * 0.25,
                "CMV Requisicao Final": cmv_req,
                "CMV Revenda": cmv_rev,
                "Margem Bruta Total": venda - (cmv_req + cmv_rev),
            }
        )
    return pd.DataFrame(linhas)


def test_baseline_dre_gerencial_seleciona_apenas_xlsx_e_evita_dupla_contagem(
    tmp_path: Path,
) -> None:
    db_vazio = tmp_path / "vazio.db"
    sqlite3.connect(db_vazio).close()
    assert baseline_trimestre_dre_gerencial(db_vazio)["disponivel"] is False
    assert baseline_trimestre_dre_gerencial(tmp_path / "inexistente.db")["disponivel"] is False

    db = _preparar_db_forecast_sintetico(tmp_path)
    base = baseline_trimestre_dre_gerencial(db)

    assert base["disponivel"] is True
    # Ignora 2026-09 (PDF_PRELIMINAR) e usa exatamente os últimos 3 XLSX
    assert base["meses"] == ["2026-06", "2026-07", "2026-08"]
    assert base["periodo_label"] == "06/2026–08/2026"

    # Zero dupla contagem nas despesas variáveis ex-materiais e inclusão do SUBGRUPO fixo sem filhas
    soma_var = sum(base["var_ex_mat_medias"].values())
    esperado_var = base["despesas_variaveis_total_media"] - base["cmv_csp_contabil_media"]
    assert abs(soma_var - esperado_var) <= 0.02

    assert set(base["fixos_medias"].keys()) == {k for k, _ in GRUPOS_FIXOS_DRE_FORECAST}
    assert base["fixos_medias"]["DESPESAS COMERCIAIS"] == pytest.approx(-28000.0, abs=0.01)
    soma_fix = sum(base["fixos_medias"].values())
    assert abs(soma_fix - base["despesas_fixas_total_media"]) <= 0.01

    assert base["depreciacao_media"] == pytest.approx(-11500.0, abs=0.01)
    assert base["fator_rob_fcerta"] > 0
    assert base["fator_csp_cmv_fcerta"] > 0

    # 3 parâmetros explícitos do último trimestre + reconciliação exata de materiais
    assert base["qtd_meses_fc"] == 3
    assert base["recebimento_total_trimestre"] == pytest.approx(base["rob_media"] * 3.0, abs=0.02)
    assert base["recebimento_total_media"] == pytest.approx(base["rob_media"], abs=0.01)
    assert base["fc_recebimento_total_trimestre"] == pytest.approx(base["faturamento_fcerta_tri"], abs=0.01)
    assert base["diff_pct_recebimento"] is not None
    assert base["csp_manipulacao_trimestre"] >= 0
    assert base["cmv_industrializado_trimestre"] >= 0
    assert base["csp_manipulacao_media"] == pytest.approx(base["csp_manipulacao_trimestre"] / 3.0, abs=0.01)
    assert base["cmv_industrializado_media"] == pytest.approx(base["cmv_industrializado_trimestre"] / 3.0, abs=0.01)
    assert base["cmv_manipulacao_fc_trimestre"] > 0
    assert base["cmv_revenda_fc_trimestre"] > 0
    assert base["diff_pct_cmv_manipulacao"] is not None
    assert base["diff_pct_cmv_revenda"] is not None
    soma_mat = base["csp_manipulacao_trimestre"] + base["cmv_industrializado_trimestre"]
    assert abs(soma_mat - abs(base["cmv_csp_contabil_media"] * 3.0)) <= 0.02


def test_projetar_dre_cmv_fcerta_padrao_lucro_real_e_markup() -> None:
    baseline = {
        "rob_media": 1_500_000.0,
        "deducoes_media": -90_000.0,
        "rl_media": 1_410_000.0,
        "cmv_csp_contabil_media": -390_000.0,
        "cmv_total_fcerta_media": 300_000.0,
        "despesas_variaveis_total_media": -690_000.0,
        "mc_media": 720_000.0,
        "despesas_fixas_total_media": -500_000.0,
        "ebitda_media": 220_000.0,
        "depreciacao_media": -12_000.0,
        "receitas_financeiras_media": 200.0,
        "despesas_financeiras_media": -10_000.0,
        "juros_antecipacao_media": -20_000.0,
        "resultado_financeiro_media": -29_800.0,
        "irpj_csll_media": -50_000.0,
        "resultado_liquido_media": 128_200.0,
        "pct_deducoes_rob": 6.0,
        "pct_variaveis_ex_mat_rob": {k: (20.0 if k == "MARKETING_DIGITAL" else 0.0) for k, _ in GRUPOS_VARIAVEIS_DRE_FORECAST},
        "var_ex_mat_medias": {k: (-300_000.0 if k == "MARKETING_DIGITAL" else 0.0) for k, _ in GRUPOS_VARIAVEIS_DRE_FORECAST},
        "fixos_medias": {k: (-500_000.0 if k == "CSP - PESSOAL" else 0.0) for k, _ in GRUPOS_FIXOS_DRE_FORECAST},
        "fixos_abs_medias": {k: (500_000.0 if k == "CSP - PESSOAL" else 0.0) for k, _ in GRUPOS_FIXOS_DRE_FORECAST},
        "pct_juros_antecipacao_rob": 1.0,
        "fator_rob_fcerta": 1.0,
        "fator_csp_cmv_fcerta": 1.3,
    }

    # CMV FCerta puro (default) com LAIR positivo -> IR/CSLL = 34% sobre LAIR
    proj_fc = projetar_dre_forecast(
        baseline=baseline,
        faturamento_atual=800_000.0,
        cmv_req_atual=130_000.0,
        cmv_rev_atual=20_000.0,
        du_decorridos=10.0,
        du_mes_total=20.0,
        ajustar_cmv_pelo_csp=False,
        aliquota_ir_csll_pct=DEFAULT_ALIQUOTA_IR_CSLL_LUCRO_REAL,
        meta_margem_liquida_pct=DEFAULT_META_MARGEM_LIQUIDA,
    )
    assert proj_fc["cmv_fonte"] == "FCERTA"
    assert proj_fc["rob_fc"] == pytest.approx(1_600_000.0)
    assert proj_fc["cmv_total_fc"] == pytest.approx(-300_000.0)
    assert proj_fc["markup_geral_fc"] == pytest.approx(round(1_600_000.0 / 300_000.0, 2))
    assert proj_fc["lair_fc"] > 0
    assert proj_fc["ir_csll_fc"] == pytest.approx(-round(proj_fc["lair_fc"] * 0.34, 2), abs=0.02)
    assert proj_fc["meta_atingida_pct"] == pytest.approx(
        round((proj_fc["margem_liquida_rob_pct"] / DEFAULT_META_MARGEM_LIQUIDA) * 100.0, 1),
        abs=0.1,
    )
    assert proj_fc["markup_geral_atual"] == proj_fc["markup_geral_fc"]
    assert proj_fc["markup_geral_3m"] == pytest.approx(5.0, abs=0.01)
    assert proj_fc["meta_ll_valor"] == pytest.approx(
        round(proj_fc["rob_fc"] * (DEFAULT_META_MARGEM_LIQUIDA / 100.0), 2), abs=0.01
    )
    assert proj_fc["gap_meta_ll_valor"] == pytest.approx(
        round(proj_fc["meta_ll_valor"] - proj_fc["lucro_liquido_fc"], 2), abs=0.01
    )
    assert set(proj_fc["delta_pp"].keys()) == {
        "gasto_variavel",
        "margem_contribuicao",
        "gasto_fixo",
        "ebitda",
        "lucro_liquido",
    }
    # Fechamento exato do Waterfall
    assert proj_fc["rob_fc"] + proj_fc["gasto_variavel_com_deducoes_fc"] == pytest.approx(proj_fc["mc_fc"], abs=0.01)
    assert proj_fc["ebitda_fc"] + proj_fc["pos_ebitda_fc"] == pytest.approx(proj_fc["lucro_liquido_fc"], abs=0.01)

    # Toggle CSP Contábil aplica fator_csp_cmv_fcerta (1.3x)
    proj_csp = projetar_dre_forecast(
        baseline=baseline,
        faturamento_atual=800_000.0,
        cmv_req_atual=130_000.0,
        cmv_rev_atual=20_000.0,
        du_decorridos=10.0,
        du_mes_total=20.0,
        ajustar_cmv_pelo_csp=True,
    )
    assert proj_csp["cmv_fonte"] == "CSP_CONTABIL"
    assert proj_csp["cmv_total_fc"] == pytest.approx(-390_000.0)

    # LAIR negativo -> IRPJ/CSLL = R$ 0,00 no Lucro Real
    proj_prej = projetar_dre_forecast(
        baseline=baseline,
        faturamento_atual=200_000.0,
        cmv_req_atual=60_000.0,
        cmv_rev_atual=10_000.0,
        du_decorridos=10.0,
        du_mes_total=20.0,
        ajustar_cmv_pelo_csp=False,
    )
    assert proj_prej["lair_fc"] < 0
    assert proj_prej["ir_csll_fc"] == 0.0
    assert proj_prej["lucro_liquido_fc"] == proj_prej["lair_fc"]


def test_calcular_ponto_equilibrio_gross_up_e_divisao_zero() -> None:
    mc_pct = 55.0
    fixo = -780_000.0
    depr = -12_000.0
    res_fin = -33_000.0
    aliq = 34.0
    du = 21.8
    rec_proj = 1_650_000.0

    pe = calcular_ponto_equilibrio(
        mc_pct_rob=mc_pct,
        gasto_fixo=fixo,
        depreciacao=depr,
        resultado_financeiro_liquido=res_fin,
        aliquota_ir_csll_pct=aliq,
        dias_uteis_mes=du,
        receita_projetada=rec_proj,
        meta_custom_pct=7.4,
    )
    assert pe["viavel"] is True
    assert pe["pe_ebitda_mes"] == pytest.approx(780_000.0 / 0.55, abs=0.05)
    assert pe["pe_ebitda_du"] == pytest.approx(pe["pe_ebitda_mes"] / du, abs=0.05)
    base_contabil = 780_000.0 + 12_000.0 + 33_000.0
    assert pe["pe_lucro_mes"] == pytest.approx(base_contabil / 0.55, abs=0.05)
    assert pe["pe_lucro_du"] == pytest.approx(pe["pe_lucro_mes"] / du, abs=0.05)
    assert pe["margem_seguranca_lucro_pct"] == pytest.approx(
        ((rec_proj - pe["pe_lucro_mes"]) / rec_proj) * 100.0, abs=0.05
    )

    # Prova numérica round-trip do gross-up Lucro Real para 5%, 7,4%, 10% e 15%
    degraus_meta = {d["meta_pct"]: d for d in pe["degraus"] if d["meta_pct"] > 0}
    assert set(degraus_meta.keys()) == {5.0, 7.4, 10.0, 15.0}
    for m_pct, d in degraus_meta.items():
        assert d["viavel"] is True
        r_nec = d["receita_necessaria"]
        lair = r_nec * (mc_pct / 100.0) - base_contabil
        ll = lair * (1.0 - aliq / 100.0)
        assert (ll / r_nec) * 100.0 == pytest.approx(m_pct, abs=0.01)

    # Proteção contra divisão por zero (MC% <= 0)
    pe_zero = calcular_ponto_equilibrio(
        mc_pct_rob=0.0,
        gasto_fixo=fixo,
        depreciacao=depr,
        resultado_financeiro_liquido=res_fin,
    )
    assert pe_zero["viavel"] is False
    assert pe_zero["pe_ebitda_mes"] is None
    assert pe_zero["status_ritmo"] == "INVIAVEL"

    # Proteção quando meta_lair_frac >= mc_frac (ex.: MC%=10%, Meta=15% -> gross-up 22,7% > 10%)
    pe_baixo = calcular_ponto_equilibrio(
        mc_pct_rob=10.0,
        gasto_fixo=fixo,
        depreciacao=depr,
        resultado_financeiro_liquido=res_fin,
        aliquota_ir_csll_pct=34.0,
        meta_custom_pct=15.0,
    )
    meta_15 = [d for d in pe_baixo["degraus"] if d["meta_pct"] == 15.0][0]
    assert meta_15["viavel"] is False
    assert meta_15["receita_necessaria"] is None


def test_render_forecast_modos_dre_caixa_fallback_ast_e_sem_azul_plotly(
    tmp_path: Path,
) -> None:
    db = _preparar_db_forecast_sintetico(tmp_path)
    baseline = baseline_trimestre_dre_gerencial(db)
    df_hist = _df_historico_sintetico()
    df_atual = df_hist[df_hist["Mês/Ano"] == "09/2026"].copy()
    df_ant = df_hist[df_hist["Mês/Ano"] == "08/2026"].copy()
    dt_base = pd.to_datetime("25/09/2026", format="%d/%m/%Y")

    def _fmt_br(val: float, prefix: str = "R$ ", precision: int = 2) -> str:
        s = f"{abs(float(val)):,.{precision}f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"-{prefix}{s}" if float(val) < 0 else f"{prefix}{s}"

    # 1. Modo padrão DRE Gerencial
    st_dre = _FakeStForecast()
    with (
        patch.object(fc_page, "st", st_dre),
        patch.object(fc_page, "listar_meses_caixa", return_value=[]),
        patch.object(fc_page, "carregar_lancamentos_caixa", return_value=pd.DataFrame()),
        patch("ui.components.st", st_dre),
        patch("ui.export_excel.st", st_dre),
    ):
        fc_page.render_forecast(
            df_historico=df_hist,
            df_atual=df_atual,
            periodo_selecionado="25/09/2026",
            dt_base=dt_base,
            fmt_br=_fmt_br,
            df_ant=df_ant,
            periodo_anterior="31/08/2026",
            df_caixa=pd.DataFrame(),
            loja_selecionada="Toda a Rede",
            baseline_dre=baseline,
        )
    assert not st_dre.errors
    assert len(st_dre.charts) >= 4
    html_dre_joined = "\n".join(st_dre.markdowns)
    assert "ef-dre-table" in html_dre_joined
    assert "PE EBITDA = 0" in html_dre_joined
    assert "ef-fc-prog-fill" in html_dre_joined
    assert html_dre_joined.count('class="ef-fc-hero"') == 4
    assert html_dre_joined.count('class="ef-fc-hero is-compact"') == 4
    assert html_dre_joined.count('class="ef-fc-cal3m-card"') == 3
    assert "Superado (" in html_dre_joined or "Faltam +" in html_dre_joined
    assert "Objetivo configurado no Simulador" in html_dre_joined
    assert "Lucro Real" in html_dre_joined
    assert len(st_dre.dataframes) == 0
    assert "Recebimento Total (Últ. Trimestre)" in html_dre_joined
    assert "CSP Manipulação (Últ. Trimestre)" in html_dre_joined
    assert "CMV Industrializado (Últ. Trimestre)" in html_dre_joined

    # Scorecard exatamente 6 linhas sem duplicação de %
    sc_html = fc_page.construir_scorecard_forecast_html(
        projetar_dre_forecast(
            baseline=baseline,
            faturamento_atual=float(df_atual["Venda Total"].sum()),
            cmv_req_atual=float(df_atual["CMV Requisicao Final"].sum()),
            cmv_rev_atual=float(df_atual["CMV Revenda"].sum()),
            du_decorridos=float(df_atual["Qtde Dias Uteis"].max()),
            du_mes_total=fc_page.dias_uteis_mes_cheio(dt_base) or 22.0,
        )
    )
    tbody_sc = sc_html.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
    assert tbody_sc.count("<tr") == 6
    assert "Δ R$ · Δ pp" in sc_html
    assert "Meta Margem Líq.:" in sc_html
    assert "Atingimento:" in sc_html
    assert "Markup Geral:" in sc_html

    # Sankey padrão (opção 1) sem erro e com links > 0
    sk_figs = [f for f in st_dre.charts if any(getattr(t, "type", "") == "sankey" for t in f.data)]
    assert len(sk_figs) == 1
    assert all(float(v) > 0 for v in sk_figs[0].data[0].link.value)
    assert list(fc_page.LENTES_COCKPIT_FORECAST) == [
        "Fluxo (Sankey)",
        "Régua de Degraus",
        "Sensibilidade",
        "Ponte do Lucro",
    ]

    # Garante renderização de todas as 4 opções (incluindo fallback quando segmented_control retorna None)
    for lente_sel, tipo_esperado in (
        (None, "sankey"),
        (fc_page.LENTE_REGUA, "bar"),
        (fc_page.LENTE_SENSIBILIDADE, "scatter"),
        (fc_page.LENTE_PONTE, "waterfall"),
    ):
        st_l = _FakeStForecast({"fc_dre_25-09-2026_lente_ativa": lente_sel})
        with (
            patch.object(fc_page, "st", st_l),
            patch.object(fc_page, "listar_meses_caixa", return_value=[]),
            patch.object(fc_page, "carregar_lancamentos_caixa", return_value=pd.DataFrame()),
            patch("ui.components.st", st_l),
            patch("ui.export_excel.st", st_l),
        ):
            fc_page.render_forecast(
                df_historico=df_hist,
                df_atual=df_atual,
                periodo_selecionado="25/09/2026",
                dt_base=dt_base,
                fmt_br=_fmt_br,
                df_ant=df_ant,
                periodo_anterior="31/08/2026",
                df_caixa=pd.DataFrame(),
                loja_selecionada="Toda a Rede",
                baseline_dre=baseline,
            )
        assert not st_l.errors
        assert any(getattr(t, "type", "") == tipo_esperado for t in st_l.charts[0].data)
        fig_l_json = st_l.charts[0].to_json().lower()
        for azul in _PLOTLY_AZUIS:
            assert azul not in fig_l_json, f"Azul padrão na lente {lente_sel}: {azul}"

    # Garante que o simulador DRE usa Venda Total (sem subtrair DESC REQ em duplicidade)
    du_mes_esp = fc_page.dias_uteis_mes_cheio(dt_base) or 22.0
    proj_esp = projetar_dre_forecast(
        baseline=baseline,
        faturamento_atual=float(df_atual["Venda Total"].sum()),
        cmv_req_atual=float(df_atual["CMV Requisicao Final"].sum()),
        cmv_rev_atual=float(df_atual["CMV Revenda"].sum()),
        du_decorridos=float(df_atual["Qtde Dias Uteis"].max()),
        du_mes_total=du_mes_esp,
    )
    proj_errado = projetar_dre_forecast(
        baseline=baseline,
        faturamento_atual=fc_page._faturamento(df_atual),
        cmv_req_atual=float(df_atual["CMV Requisicao Final"].sum()),
        cmv_rev_atual=float(df_atual["CMV Revenda"].sum()),
        du_decorridos=float(df_atual["Qtde Dias Uteis"].max()),
        du_mes_total=du_mes_esp,
    )
    assert fc_page.fmt_moeda_tesouraria(proj_esp["rob_fc"]) in html_dre_joined
    assert fc_page.fmt_moeda_tesouraria(proj_errado["rob_fc"]) not in html_dre_joined

    # Zero hex solto em ui/pages/forecast.py e bloco .ef-fc-* de ui/theme.py
    import re
    fc_src = (RAIZ / "ui" / "pages" / "forecast.py").read_text(encoding="utf-8")
    assert not re.findall(r"#[0-9A-Fa-f]{6}\b", fc_src), "Hex literal encontrado em ui/pages/forecast.py"
    theme_src = (RAIZ / "ui" / "theme.py").read_text(encoding="utf-8")
    bloco_fc = theme_src.split("Cockpit Executivo FP&A", 1)[1].split("/* Plotly:", 1)[0]
    assert not re.findall(r"#[0-9A-Fa-f]{6}\b", bloco_fc), "Hex literal encontrado no bloco .ef-fc-* de ui/theme.py"

    # Zero azul padrão do Plotly em todos os gráficos renderizados no modo DRE
    for fig in st_dre.charts:
        fig_json = fig.to_json().lower()
        for azul in _PLOTLY_AZUIS:
            assert azul not in fig_json, f"Azul padrão do Plotly detectado: {azul}"

    # 2. Modo secundário Fluxo de Caixa (a 1 clique)
    st_caixa = _FakeStForecast({"fc_fonte_baseline": fc_page.FONTE_CAIXA})
    with (
        patch.object(fc_page, "st", st_caixa),
        patch.object(fc_page, "listar_meses_caixa", return_value=[]),
        patch.object(fc_page, "carregar_lancamentos_caixa", return_value=pd.DataFrame()),
        patch("ui.components.st", st_caixa),
        patch("ui.export_excel.st", st_caixa),
    ):
        fc_page.render_forecast(
            df_historico=df_hist,
            df_atual=df_atual,
            periodo_selecionado="25/09/2026",
            dt_base=dt_base,
            fmt_br=_fmt_br,
            df_ant=df_ant,
            periodo_anterior="31/08/2026",
            df_caixa=pd.DataFrame(),
            loja_selecionada="Toda a Rede",
            baseline_dre=baseline,
        )
    assert not st_caixa.errors
    assert len(st_caixa.dataframes) >= 1

    # 3. Fallback gracioso quando baseline_dre está indisponível
    st_fb = _FakeStForecast()
    with (
        patch.object(fc_page, "st", st_fb),
        patch.object(fc_page, "listar_meses_caixa", return_value=[]),
        patch.object(fc_page, "carregar_lancamentos_caixa", return_value=pd.DataFrame()),
        patch("ui.components.st", st_fb),
        patch("ui.export_excel.st", st_fb),
    ):
        fc_page.render_forecast(
            df_historico=df_hist,
            df_atual=df_atual,
            periodo_selecionado="25/09/2026",
            dt_base=dt_base,
            fmt_br=_fmt_br,
            loja_selecionada="Toda a Rede",
            baseline_dre={"disponivel": False},
        )
    assert not st_fb.errors
    assert any("indisponível" in c for c in st_fb.captions)

    # 5. Testes dedicados das 4 lentes visuais (Sankey edge cases, Régua, Sensibilidade, Ponte do Lucro)
    proj_lucro = {
        "rob_fc": 1_465_077.17,
        "rob_3m": 1_624_964.76,
        "gasto_variavel_com_deducoes_fc": -560_319.75,
        "gasto_variavel_com_deducoes_3m": -650_320.64,
        "mc_fc": 904_757.42,
        "mc_3m": 974_644.12,
        "mc_pct_rob": 61.75,
        "gasto_fixo_total_fc": -780_272.87,
        "gasto_fixo_total_3m": -780_272.87,
        "ebitda_fc": 124_484.55,
        "ebitda_3m": 194_371.25,
        "depreciacao_fc": -11_854.23,
        "resultado_financeiro_fc": -30_648.30,
        "pos_ebitda_fc": -70_376.42,
        "pos_ebitda_3m": -46_729.38,
        "lucro_liquido_fc": 54_108.13,
        "ll_3m": 147_641.87,
        "meta_margem_liquida_pct": 7.4,
    }
    pe_lucro = calcular_ponto_equilibrio(
        mc_pct_rob=proj_lucro["mc_pct_rob"],
        gasto_fixo=proj_lucro["gasto_fixo_total_fc"],
        depreciacao=proj_lucro["depreciacao_fc"],
        resultado_financeiro_liquido=proj_lucro["resultado_financeiro_fc"],
        aliquota_ir_csll_pct=34.0,
        dias_uteis_mes=21.8,
        receita_projetada=proj_lucro["rob_fc"],
        meta_custom_pct=7.4,
    )

    for tema in ("light", "dark"):
        with patch.object(fc_page, "_theme_type", return_value=tema):
            f_sk = fc_page.construir_fig_sankey_forecast(proj_lucro)
            f_rg = fc_page.construir_fig_regua_degraus(proj_lucro, pe_lucro, dias_uteis_mes=21.8)
            f_sn = fc_page.construir_fig_sensibilidade_lucro(proj_lucro, pe_lucro, aliquota_ir_pct=34.0)
            f_pt = fc_page.construir_fig_ponte_lucro(proj_lucro)
            for fig in (f_sk, f_rg, f_sn, f_pt):
                assert fig.layout.hovermode == "closest"
                assert fig.layout.xaxis.showspikes is False
                assert fig.layout.yaxis.showspikes is False
                js = fig.to_json().lower()
                for azul in _PLOTLY_AZUIS:
                    assert azul not in js, f"Azul padrão ({tema}): {azul}"

    # Sankey Light & Dark: paridade semântica (GV=DANGER, GF/Pós-EB=AMBER, sem borda, sem texto âmbar no Light)
    with patch.object(fc_page, "_theme_type", return_value="light"):
        sk_ok = fc_page.construir_fig_sankey_forecast(proj_lucro)
    assert all(s == "" for s in sk_ok.data[0].node.label)
    assert float(sk_ok.data[0].node.line.width) == 0.0
    ann_sk = [str(a.text) for a in sk_ok.layout.annotations]
    assert any("EBITDA" in t for t in ann_sk)
    assert any("Lucro Líquido" in t for t in ann_sk)
    # No Light, ZERO rótulo com texto amarelo #F0B429 sobre fundo branco
    assert all(str(a.font.color).lower() != "#f0b429" for a in sk_ok.layout.annotations)
    cores_sk = [str(c).lower().replace(" ", "") for c in sk_ok.data[0].node.color]
    links_sk = [str(c).lower().replace(" ", "") for c in sk_ok.data[0].link.color]
    # Índices: 0=ROB, 1=MC, 2=Gasto Variável, 3=EBITDA, 4=Gasto Fixo
    assert cores_sk[2] == "#b91c1c"
    assert "rgba(185,28,28,0.22)" in links_sk
    assert cores_sk[4] == "#f0b429"
    assert "rgba(240,180,41,0.28)" in links_sk
    assert all("#5a6f64" not in c and "#9ca3af" not in c and "90,111,100" not in c for c in cores_sk + links_sk)
    assert cores_sk[2] != cores_sk[4]

    # Sankey Dark: Gasto Variável usa DANGER translúcido (sem cinza frio #9CA3AF / 156,163,175) e sem borda
    with patch.object(fc_page, "_theme_type", return_value="dark"):
        sk_dark = fc_page.construir_fig_sankey_forecast(proj_lucro)
    assert float(sk_dark.data[0].node.line.width) == 0.0
    cores_sk_dark = [str(c).lower().replace(" ", "") for c in sk_dark.data[0].node.color]
    links_sk_dark = [str(c).lower().replace(" ", "") for c in sk_dark.data[0].link.color]
    assert "rgba(185,28,28,0.78)" == cores_sk_dark[2]
    assert "rgba(185,28,28,0.35)" in links_sk_dark
    assert cores_sk_dark[4] == "#f0b429"
    assert "rgba(240,180,41,0.32)" in links_sk_dark
    assert all("#9ca3af" not in c and "156,163,175" not in c for c in cores_sk_dark + links_sk_dark)
    assert cores_sk_dark[2] != cores_sk_dark[4]
    assert sk_dark.layout.hovermode == "closest"
    assert sk_dark.layout.xaxis.showspikes is False
    assert sk_dark.layout.yaxis.showspikes is False
    js_sk_dark = sk_dark.to_json().lower()
    for azul in _PLOTLY_AZUIS:
        assert azul not in js_sk_dark, f"Azul padrão Sankey Dark: {azul}"

    # Sankey edge cases: todos os links > 0 e nós de déficit/prejuízo em annotations + customdata
    sk_ll_neg = fc_page.construir_fig_sankey_forecast(
        {**proj_lucro, "ebitda_fc": 40_000.0, "pos_ebitda_fc": -70_000.0, "lucro_liquido_fc": -30_000.0}
    )
    assert all(float(v) > 0 for v in sk_ll_neg.data[0].link.value)
    assert all(s == "" for s in sk_ll_neg.data[0].node.label)
    assert any("Prejuízo Líquido" in str(a.text) for a in sk_ll_neg.layout.annotations)

    sk_eb_neg = fc_page.construir_fig_sankey_forecast(
        {**proj_lucro, "ebitda_fc": -80_000.0, "gasto_fixo_total_fc": -984_757.42, "lucro_liquido_fc": -150_376.42}
    )
    assert all(float(v) > 0 for v in sk_eb_neg.data[0].link.value)
    assert any("Déficit Operacional" in str(a.text) for a in sk_eb_neg.layout.annotations)

    sk_rf_pos = fc_page.construir_fig_sankey_forecast(
        {**proj_lucro, "ebitda_fc": 100_000.0, "pos_ebitda_fc": 20_000.0, "lucro_liquido_fc": 120_000.0}
    )
    assert all(float(v) > 0 for v in sk_rf_pos.data[0].link.value)
    assert any("Res. Fin. Líq. (+)" in str(a.text) for a in sk_rf_pos.layout.annotations)

    sk_zero = fc_page.construir_fig_sankey_forecast({**proj_lucro, "rob_fc": 0.0})
    assert len(sk_zero.layout.annotations) == 1

    # Régua de Degraus: zoom X dinâmico (> 0 quando PE > 500k), 4 zonas Bar interativas + barra Forecast e hastes fora dos textos
    fig_rg = fc_page.construir_fig_regua_degraus(proj_lucro, pe_lucro, dias_uteis_mes=21.8)
    assert float(fig_rg.layout.xaxis.range[0]) > 0.0
    bar_traces = [t for t in fig_rg.data if getattr(t, "type", "") == "bar"]
    assert len(bar_traces) == 5
    for shp in fig_rg.layout.shapes:
        if shp.type == "line":
            assert shp.yref == "y"
            assert float(shp.y0) >= -0.26 - 1e-6
            assert float(shp.y1) <= 0.26 + 1e-6
    hastes_rg = [a for a in fig_rg.layout.annotations if a.showarrow is True and a.arrowhead == 0]
    assert len(hastes_rg) >= 4
    hastes_top = [a for a in hastes_rg if float(a.y) > 0]
    hastes_bot = [a for a in hastes_rg if float(a.y) < 0]
    assert hastes_top and hastes_bot
    for a in hastes_top:
        assert a.yref == "y" and a.ayref == "pixel" and a.yanchor == "bottom" and float(a.ay) < 0
    for a in hastes_bot:
        assert a.yref == "y" and a.ayref == "pixel" and a.yanchor == "top" and float(a.ay) > 0
    assert fig_rg.layout.hovermode == "closest"
    assert fig_rg.layout.xaxis.showspikes is False
    assert fig_rg.layout.yaxis.showspikes is False

    # Ponte do Lucro: fechamento exato <= R$ 0,02, rótulo Estável quando Δ fixo = 0 e hover 3 números
    fig_ponte = fc_page.construir_fig_ponte_lucro(proj_lucro)
    ys_ponte = list(fig_ponte.data[0].y)
    assert abs((ys_ponte[0] + sum(ys_ponte[1:5])) - proj_lucro["lucro_liquido_fc"]) <= 0.02
    assert "Estável" in str(fig_ponte.data[0].text[3])
    assert "Sem ajuste no Simulador" in str(fig_ponte.data[0].hovertext[3])
    assert "Média 3M:" in str(fig_ponte.data[0].hovertext[1])
    assert "Forecast Atual:" in str(fig_ponte.data[0].hovertext[1])

    # Sensibilidade Lucro Real (34%): zonas vermelha/verde corretas, hoverinfo=skip, passagem exata por (PE Lucro, 0) e razão 0.66
    with patch.object(fc_page, "_theme_type", return_value="light"):
        fig_sens = fc_page.construir_fig_sensibilidade_lucro(proj_lucro, pe_lucro, aliquota_ir_pct=34.0)
    assert "185,28,28" in str(fig_sens.data[0].fillcolor).replace(" ", "")
    assert "93,220,163" in str(fig_sens.data[1].fillcolor).replace(" ", "")
    assert fig_sens.data[0].hoverinfo == "skip"
    assert fig_sens.data[1].hoverinfo == "skip"
    fg0 = getattr(fig_sens.data[0], "fillgradient", None)
    assert fg0 is None or getattr(fg0, "type", None) in (None, "none")
    xs_s = list(fig_sens.data[2].x)
    ys_s = list(fig_sens.data[2].y)
    pe_x = pe_lucro["pe_lucro_mes"]
    idx_pe = min(range(len(xs_s)), key=lambda i: abs(xs_s[i] - pe_x))
    assert abs(xs_s[idx_pe] - pe_x) <= 0.05
    assert abs(ys_s[idx_pe]) <= 0.05
    slope_abaixo = (ys_s[idx_pe] - ys_s[0]) / (xs_s[idx_pe] - xs_s[0])
    slope_acima = (ys_s[-1] - ys_s[idx_pe]) / (xs_s[-1] - xs_s[idx_pe])
    assert (slope_acima / slope_abaixo) == pytest.approx(0.66, abs=0.01)
    assert any("+R$ 100k" in str(a.text) for a in fig_sens.layout.annotations)
    assert any("Zona de Prejuízo" in str(a.text) for a in fig_sens.layout.annotations)

    # Sub-aba Ponto de Equilíbrio & Metas: Escada horizontal Opção A (Light + Dark), Forecast como linha vertical, inside/outside e meta inatingível
    for tema in ("light", "dark"):
        with patch.object(fc_page, "_theme_type", return_value=tema):
            f_esc = fc_page.construir_fig_escada_pe(
                pe_lucro,
                receita_projetada=proj_lucro["rob_fc"],
                dias_uteis_mes=21.8,
                meta_pct=7.4,
            )
        assert "Forecast Atual" not in list(f_esc.data[0].y)
        assert any(s.type == "line" and abs(float(s.x0) - proj_lucro["rob_fc"]) <= 0.05 for s in f_esc.layout.shapes)
        assert any("Forecast Atual" in str(a.text) for a in f_esc.layout.annotations)
        assert f_esc.layout.hovermode == "closest"
        assert f_esc.layout.xaxis.showspikes is False
        assert f_esc.layout.yaxis.showspikes is False
        pos_list = list(f_esc.data[0].textposition)
        xs_esc = list(f_esc.data[0].x)
        ys_esc = [str(y) for y in f_esc.data[0].y]
        cores_esc = [str(c).lower().replace(" ", "") for c in f_esc.data[0].marker.color]
        larg_esc = list(f_esc.data[0].marker.line.width)
        # Regra Opção A: zero barra preenchida com MUTED
        for c in cores_esc:
            assert "90,111,100" not in c and "#5a6f64" not in c and "#9ca3af" not in c
        assert cores_esc[0] == ("#5ddca3" if tema == "dark" else "#2d6a4f")
        assert cores_esc[1] == ("#5ddca3" if tema == "dark" else "#2d6a4f")
        # Meta 5,0% pendente não-alvo -> MINT translúcido com borda 1.2
        assert "93,220,163" in cores_esc[2] and larg_esc[2] == pytest.approx(1.2)
        # Meta 7,4% (alvo) pendente -> DELTA_NEG_DARK
        assert cores_esc[3] == "#f0b429"
        # Em 31/12/2026 (ROB = 1.465.077,17), somente PE EBITDA e PE Lucro ficam inside; Meta 5,0%+ ficam outside
        assert pos_list == ["inside", "inside", "outside", "outside", "outside", "outside"]
        assert "Meta 5,0%" in ys_esc[2] and pos_list[2] == "outside"
        for x_val, p in zip(xs_esc, pos_list):
            if x_val >= proj_lucro["rob_fc"]:
                assert p == "outside"
        js_esc = f_esc.to_json().lower()
        for azul in _PLOTLY_AZUIS:
            assert azul not in js_esc, f"Azul padrão escada PE ({tema}): {azul}"

    # Contraste Light na linha is-highlight (.ef-fc-warn usa DANGER no Light, não amarelo sobre MINT_SOFT)
    theme_txt = (RAIZ / "ui" / "theme.py").read_text(encoding="utf-8")
    assert "table.ef-fc-scorecard tbody tr.is-highlight .ef-fc-warn" in theme_txt
    assert "color: {DANGER};" in theme_txt.split("table.ef-fc-scorecard tbody tr.is-highlight .ef-fc-warn", 1)[1].split("}}", 1)[0]

    # Tabela HTML com dados reais (Superado + Faltam + destaque Meta Alvo + rodapé)
    tab_real = fc_page.construir_tabela_pe_html(
        pe_lucro,
        receita_projetada=proj_lucro["rob_fc"],
        dias_uteis_mes=21.8,
        meta_pct=7.4,
        mc_pct_rob=proj_lucro["mc_pct_rob"],
        aliquota_ir_pct=34.0,
        modo_ir="LUCRO_REAL",
    )
    assert "Superado (" in tab_real
    assert "Faltam +" in tab_real
    assert 'class="is-highlight"' in tab_real
    assert "Objetivo configurado no Simulador" in tab_real
    assert "Lucro Real 34%" in tab_real

    # Cenário Forecast abaixo do PE EBITDA + meta inatingível
    pe_inviavel = calcular_ponto_equilibrio(
        mc_pct_rob=10.0,
        gasto_fixo=-780_000.0,
        depreciacao=-12_000.0,
        resultado_financeiro_liquido=-30_000.0,
        aliquota_ir_csll_pct=34.0,
        dias_uteis_mes=21.8,
        receita_projetada=500_000.0,
        meta_custom_pct=15.0,
    )
    cards_ab = fc_page.construir_cards_pe_html(pe_inviavel, rob_fc=500_000.0, du_mes=21.8, meta_pct=15.0)
    joined_ab = "\n".join(cards_ab)
    assert "Déficit" in joined_ab
    assert "Abaixo do PE EBITDA" in joined_ab
    assert "Inatingível" in joined_ab
    tab_inviavel = fc_page.construir_tabela_pe_html(
        pe_inviavel,
        receita_projetada=500_000.0,
        dias_uteis_mes=21.8,
        meta_pct=15.0,
        mc_pct_rob=10.0,
        aliquota_ir_pct=34.0,
    )
    assert "Inatingível" in tab_inviavel
    f_esc_inv = fc_page.construir_fig_escada_pe(pe_inviavel, receita_projetada=500_000.0, dias_uteis_mes=21.8, meta_pct=15.0)
    assert all("15,0%" not in str(y) for y in f_esc_inv.data[0].y)

    # Rodapé no modo Caixa
    tab_cx = fc_page.construir_tabela_pe_html(
        pe_lucro,
        receita_projetada=proj_lucro["rob_fc"],
        dias_uteis_mes=21.8,
        meta_pct=7.4,
        mc_pct_rob=proj_lucro["mc_pct_rob"],
        aliquota_ir_pct=4.0,
        modo_ir="CAIXA",
    )
    assert "Fluxo de Caixa" in tab_cx

    # 4. Varredura AST conservadora (zero nomes indefinidos)
    builtin_names = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__package__"}
    for arq in (
        RAIZ / "src" / "forecast_baseline.py",
        RAIZ / "ui" / "pages" / "forecast.py",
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


def test_tooltips_forecast_cobertura_css_e_escape(tmp_path: Path) -> None:
    """Valida CSS .ef-tip rico, escape HTML, cobertura integral DRE + Caixa e zero hex solto."""
    import re

    theme_src = (RAIZ / "ui" / "theme.py").read_text(encoding="utf-8")
    for sel in (
        ".ef-tip[data-tip]:hover::after",
        'html[data-ef-theme="dark"] .ef-tip[data-tip]:hover::after',
        ".ef-tip:not([data-tip])",
        ".ef-tip-btn",
        ".ef-tip-box",
        ".ef-tip.is-left > .ef-tip-box",
        ".ef-tip.is-right > .ef-tip-box",
        ".ef-tip.is-down > .ef-tip-box",
    ):
        assert sel in theme_src, f"Seletor ausente em ui/theme.py: {sel}"

    bloco_tip = theme_src.split("Tooltip rico reutilizável", 1)[1].split(".ef-pill", 1)[0]
    assert not re.findall(r"#[0-9A-Fa-f]{6}\b", bloco_tip), "Hex literal encontrado no bloco .ef-tip rico"
    bloco_fc = theme_src.split("Cockpit Executivo FP&A", 1)[1].split("/* Plotly:", 1)[0]
    assert not re.findall(r"#[0-9A-Fa-f]{6}\b", bloco_fc), "Hex literal encontrado no bloco .ef-fc-*"
    assert "@media (min-width: 900px)" in bloco_fc and ".ef-fc-scorecard-wrap" in bloco_fc

    # Escape seguro de aspas, tags e e-comercial + classes posicionais e acessibilidade
    tip_raw = 'Valor <10% & "alto" \'real\'>'
    tip_l = fc_page._render_tip(tip_raw, align="left", down=True)
    assert 'class="ef-tip is-left is-down"' in tip_l
    assert 'tabindex="0"' in tip_l
    assert 'role="tooltip"' in tip_l
    assert "aria-label=" in tip_l
    assert "&lt;10% &amp; &quot;alto&quot; &#x27;real&#x27;&gt;" in tip_l
    assert "<10%" not in tip_l
    tip_r = fc_page._render_tip("ok", align="right")
    assert 'class="ef-tip is-right"' in tip_r

    # Execução completa modo DRE Gerencial
    db = _preparar_db_forecast_sintetico(tmp_path)
    baseline = baseline_trimestre_dre_gerencial(db)
    df_hist = _df_historico_sintetico()
    df_atual = df_hist[df_hist["Mês/Ano"] == "09/2026"].copy()
    df_ant = df_hist[df_hist["Mês/Ano"] == "08/2026"].copy()
    dt_base = pd.to_datetime("25/09/2026", format="%d/%m/%Y")

    def _fmt_br(val: float, prefix: str = "R$ ", precision: int = 2) -> str:
        s = f"{abs(float(val)):,.{precision}f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"-{prefix}{s}" if float(val) < 0 else f"{prefix}{s}"

    st_dre = _FakeStForecast()
    with (
        patch.object(fc_page, "st", st_dre),
        patch.object(fc_page, "listar_meses_caixa", return_value=[]),
        patch.object(fc_page, "carregar_lancamentos_caixa", return_value=pd.DataFrame()),
        patch("ui.components.st", st_dre),
        patch("ui.export_excel.st", st_dre),
    ):
        fc_page.render_forecast(
            df_historico=df_hist,
            df_atual=df_atual,
            periodo_selecionado="25/09/2026",
            dt_base=dt_base,
            fmt_br=_fmt_br,
            df_ant=df_ant,
            periodo_anterior="31/08/2026",
            df_caixa=pd.DataFrame(),
            loja_selecionada="Toda a Rede",
            baseline_dre=baseline,
        )
    assert not st_dre.errors
    assert st_dre.widget_helps, "Nenhum widget registrado no modo DRE"
    sem_help_dre = [
        (kind, lbl) for kind, lbl, hlp in st_dre.widget_helps if not str(hlp or "").strip()
    ]
    assert not sem_help_dre, f"Widgets sem help= no modo DRE: {sem_help_dre}"

    # Verifica contagem mínima de .ef-tip-btn por bloco HTML
    proj = projetar_dre_forecast(
        baseline=baseline,
        faturamento_atual=float(df_atual["Venda Total"].sum()),
        cmv_req_atual=float(df_atual["CMV Requisicao Final"].sum()),
        cmv_rev_atual=float(df_atual["CMV Revenda"].sum()),
        du_decorridos=float(df_atual["Qtde Dias Uteis"].max()),
        du_mes_total=fc_page.dias_uteis_mes_cheio(dt_base) or 22.0,
    )
    pe = calcular_ponto_equilibrio(
        mc_pct_rob=proj["mc_pct_rob"],
        gasto_fixo=proj["gasto_fixo_total_fc"],
        depreciacao=proj["depreciacao_fc"],
        resultado_financeiro_liquido=proj["resultado_financeiro_fc"],
        aliquota_ir_csll_pct=34.0,
        dias_uteis_mes=21.8,
        receita_projetada=proj["rob_fc"],
        meta_custom_pct=7.4,
    )
    assert "\n".join(fc_page.construir_hero_cockpit_html(proj, 21.8)).count("ef-tip-btn") >= 5
    assert fc_page.construir_scorecard_forecast_html(proj).count("ef-tip-btn") >= 12
    assert "\n".join(fc_page.construir_calibracao_3m_html(baseline)).count("ef-tip-btn") >= 3
    assert "\n".join(fc_page.construir_cards_pe_html(pe, rob_fc=proj["rob_fc"], du_mes=21.8, meta_pct=7.4)).count("ef-tip-btn") >= 4
    assert fc_page.construir_tabela_pe_html(pe, receita_projetada=proj["rob_fc"], dias_uteis_mes=21.8, meta_pct=7.4).count("ef-tip-btn") >= 3
    assert fc_page.construir_tabela_forecast_html(proj["linhas_tabela"]).count("ef-tip-btn") >= 15

    html_dre = "\n".join(st_dre.markdowns)
    assert "2. Análise Estatística (Histórico Oficial FCerta)" in html_dre
    assert "Histórico Mensal: Venda Total × Margem Bruta" in html_dre
    assert "Tendência Linear &amp; Projeção Estatística (+2 meses)" in html_dre
    assert html_dre.count("ef-tip-btn") >= 45

    # Execução completa modo secundário Fluxo de Caixa
    st_cx = _FakeStForecast({"fc_fonte_baseline": fc_page.FONTE_CAIXA})
    with (
        patch.object(fc_page, "st", st_cx),
        patch.object(fc_page, "listar_meses_caixa", return_value=[]),
        patch.object(fc_page, "carregar_lancamentos_caixa", return_value=pd.DataFrame()),
        patch("ui.components.st", st_cx),
        patch("ui.export_excel.st", st_cx),
    ):
        fc_page.render_forecast(
            df_historico=df_hist,
            df_atual=df_atual,
            periodo_selecionado="25/09/2026",
            dt_base=dt_base,
            fmt_br=_fmt_br,
            df_ant=df_ant,
            periodo_anterior="31/08/2026",
            df_caixa=pd.DataFrame(),
            loja_selecionada="Toda a Rede",
            baseline_dre=baseline,
        )
    assert not st_cx.errors
    sem_help_cx = [
        (kind, lbl) for kind, lbl, hlp in st_cx.widget_helps if not str(hlp or "").strip()
    ]
    assert not sem_help_cx, f"Widgets sem help= no modo Fluxo de Caixa: {sem_help_cx}"
    html_cx = "\n".join(st_cx.markdowns)
    assert "Simulador DRE Projetada · Fluxo de Caixa" in html_cx
    assert "Demonstração de Resultado (Projeção · Fluxo de Caixa)" in html_cx
    assert "Margem líquida projetada em regime de caixa dividida pela meta" in html_cx
    assert html_cx.count("ef-tip-btn") >= 8

    # Zero hex literal em ui/pages/forecast.py
    fc_src = (RAIZ / "ui" / "pages" / "forecast.py").read_text(encoding="utf-8")
    assert not re.findall(r"#[0-9A-Fa-f]{6}\b", fc_src), "Hex literal encontrado em ui/pages/forecast.py"


def test_tendencia_estatistica_forecast_fill_exclusivo_e_vrect() -> None:
    df_mes = pd.DataFrame(
        [
            {"Mês_Exibicao": "09/2026", "Data Fim DT": pd.Timestamp("2026-09-30"), "Venda Total": 1_350_000.0},
            {"Mês_Exibicao": "10/2026", "Data Fim DT": pd.Timestamp("2026-10-31"), "Venda Total": 1_450_000.0},
            {"Mês_Exibicao": "11/2026", "Data Fim DT": pd.Timestamp("2026-11-30"), "Venda Total": 1_520_000.0},
            {"Mês_Exibicao": "12/2026", "Data Fim DT": pd.Timestamp("2026-12-31"), "Venda Total": 1_590_000.0},
        ]
    )
    for tema in ("light", "dark"):
        with patch.object(fc_page, "_theme_type", return_value=tema):
            fig = fc_page.construir_fig_tendencia_estatistica_forecast(df_mes)
        por_nome = {t.name: t for t in fig.data}
        assert set(por_nome) == {"Realizado", "Regressão Linear", "Projeção"}
        assert por_nome["Realizado"].fill == "tozeroy"
        fg_real = getattr(por_nome["Realizado"], "fillgradient", None)
        assert fg_real is None or getattr(fg_real, "type", None) in (None, "none")
        for nome_sem_fill in ("Regressão Linear", "Projeção"):
            tr = por_nome[nome_sem_fill]
            assert tr.fill in (None, "none"), f"{nome_sem_fill} com fill inesperado ({tema}): {tr.fill}"
            fg = getattr(tr, "fillgradient", None)
            assert fg is None or getattr(fg, "type", None) in (None, "none")
        assert fig.layout.yaxis.tickprefix == "R$ "
        assert fig.layout.hovermode == "closest"
        assert fig.layout.xaxis.showspikes is False
        assert fig.layout.yaxis.showspikes is False
        assert any(s.type == "rect" for s in fig.layout.shapes)
        assert any("Projeção (+2m)" in str(a.text) for a in fig.layout.annotations)
        js = fig.to_json().lower()
        for azul in ("#2563eb", "#636efa", "#1f77b4", "#3b82f6"):
            assert azul not in js, f"Azul Plotly em tendência estatística ({tema}): {azul}"
