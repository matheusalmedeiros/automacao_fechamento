"""Testes offline (tmp_path + mocks) do pipeline DRE Contábil/Gerencial (Fase 1)."""

from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path
from unittest.mock import patch

import openpyxl
import pytest

from src.dre_contabil_sync import (
    CNPJ_ESPERADO,
    DREDataQualityError,
    exportar_snapshot_dre,
    garantir_schema_dre,
    importar_snapshot_dre,
    parsear_pdf_preliminar_2026_09,
    parsear_xlsx_dre,
    sincronizar_dre_contabil,
)
from src.dre_metrics import (
    carregar_conciliacao_oficial_gerencial,
    carregar_cruzamento_dre_bi,
    carregar_dre_arvore,
    carregar_dre_resumo_mensal,
)


def _ultimos_dias_mes(ano: int) -> list[dt.datetime]:
    out = []
    for m in range(1, 13):
        if m == 12:
            d = dt.datetime(ano, 12, 31)
        else:
            d = dt.datetime(ano, m + 1, 1) - dt.timedelta(days=1)
        out.append(d)
    return out


def _criar_xlsx_sintetico(
    caminho: Path,
    ano: int,
    meses_ativos: list[int],
    *,
    erro_cascata_mes: int | None = None,
    escala: float = 1.0,
) -> Path:
    """Gera workbook sintético com `DRE Gerencial 02` e `DRE` (incluindo header duplicado)."""
    wb = openpyxl.Workbook()
    datas = _ultimos_dias_mes(ano)

    def _vetor(valores_por_mes: dict[int, float]) -> tuple[float, list[float]]:
        vec = [round(valores_por_mes.get(m, 0.0), 2) for m in range(1, 13)]
        return round(sum(vec), 2), vec

    # Base mensal determinística
    rob_ger_m: dict[int, float] = {}
    trib_ger_m: dict[int, float] = {}
    cmv_est_m: dict[int, float] = {}
    csp_est_m: dict[int, float] = {}
    desp_op_var_m: dict[int, float] = {}
    desp_com_var_m: dict[int, float] = {}
    taxa_ant_m: dict[int, float] = {}
    sal_csp_m: dict[int, float] = {}
    inss_csp_m: dict[int, float] = {}
    ferias_csp_m: dict[int, float] = {}
    va_csp_m: dict[int, float] = {}
    pj_csp_m: dict[int, float] = {}
    soft_csp_m: dict[int, float] = {}
    sal_dsp_m: dict[int, float] = {}
    ajuda_dsp_m: dict[int, float] = {}
    desp_trib_m: dict[int, float] = {}
    desp_op_fix_m: dict[int, float] = {}
    desp_adm_m: dict[int, float] = {}
    desp_com_fix_m: dict[int, float] = {}
    res_fin_m: dict[int, float] = {}
    depr_m: dict[int, float] = {}
    irpj_m: dict[int, float] = {}
    mkt_dif_m: dict[int, float] = {}

    for m in meses_ativos:
        fator = (1.0 + (m - 1) * 0.02) * escala
        rob_ger_m[m] = round(100000.0 * fator, 2)
        trib_ger_m[m] = round(-5000.0 * fator, 2)
        cmv_est_m[m] = round(-2000.0 * fator, 2)
        csp_est_m[m] = round(-18000.0 * fator, 2)
        desp_op_var_m[m] = round(-1000.0 * fator, 2)
        taxa_ant_m[m] = round(-1500.00, 2)  # conta 4.03.04.009
        desp_com_var_m[m] = round(-15000.0 * fator + taxa_ant_m[m], 2)
        sal_csp_m[m] = round(-20000.0 * fator, 2)
        inss_csp_m[m] = round(-5000.0 * fator, 2)
        ferias_csp_m[m] = round(-2000.0 * fator, 2)
        va_csp_m[m] = round(-3000.0 * fator, 2)
        pj_csp_m[m] = round(-2500.0 * fator, 2)
        soft_csp_m[m] = round(-500.0 * fator, 2)
        sal_dsp_m[m] = round(-4000.0 * fator, 2)
        ajuda_dsp_m[m] = round(-1000.0 * fator, 2)
        desp_trib_m[m] = round(-500.0 * fator, 2)
        desp_op_fix_m[m] = round(-6000.0 * fator, 2)
        desp_adm_m[m] = round(-4000.0 * fator, 2)
        desp_com_fix_m[m] = round(-2000.0 * fator, 2)
        res_fin_m[m] = round(-1200.0 * fator, 2)
        depr_m[m] = round(-800.0 * fator, 2)
        irpj_m[m] = round(-500.0 * fator, 2)
        mkt_dif_m[m] = round(-10000.0 * fator, 2)  # diferença gerencial vs oficial

    # --- Aba DRE Gerencial 02 ---
    ws_g = wb.active
    ws_g.title = "DRE Gerencial 02"
    ws_g.append([None, None, f"DEMONSTRAÇÃO DO RESULTADO DO EXERCÍCIO - {ano}"])
    ws_g.append([None, None, "EFICACIA FARMACIA DE MANIPULACAO E COMERCIO S/A"])
    ws_g.append([None, None, f"CNPJ: {CNPJ_ESPERADO}", None, "Valores em R$"])
    ws_g.append([])
    ws_g.append([None, "Código", "DESCRIÇÃO", "CAIXA/COMPETENCIA", float(ano)] + datas)

    def _add_g(c0, c1, c2, c3, mdict):
        ac, vec = _vetor(mdict)
        ws_g.append([c0, c1, c2, c3, ac] + vec)

    rl_g = {m: round(rob_ger_m[m] + trib_ger_m[m], 2) for m in meses_ativos}
    desp_var_g = {
        m: round(cmv_est_m[m] + csp_est_m[m] + desp_op_var_m[m] + desp_com_var_m[m], 2)
        for m in meses_ativos
    }
    mc_g = {m: round(rl_g[m] + desp_var_g[m], 2) for m in meses_ativos}
    if erro_cascata_mes is not None and erro_cascata_mes in mc_g:
        mc_g[erro_cascata_mes] = round(mc_g[erro_cascata_mes] + 1.50, 2)

    csp_pess_g = {
        m: round(sal_csp_m[m] + inss_csp_m[m] + ferias_csp_m[m] + va_csp_m[m] + pj_csp_m[m] + soft_csp_m[m], 2)
        for m in meses_ativos
    }
    dsp_pess_g = {m: round(sal_dsp_m[m] + ajuda_dsp_m[m], 2) for m in meses_ativos}
    desp_fix_g = {
        m: round(csp_pess_g[m] + dsp_pess_g[m] + desp_trib_m[m] + desp_op_fix_m[m] + desp_adm_m[m] + desp_com_fix_m[m], 2)
        for m in meses_ativos
    }
    ebitda_g = {m: round(mc_g[m] + desp_fix_g[m], 2) for m in meses_ativos}
    res_liq_g = {m: round(ebitda_g[m] + res_fin_m[m] + depr_m[m] + irpj_m[m], 2) for m in meses_ativos}
    res_liq_of = {m: round(res_liq_g[m] + mkt_dif_m[m] + irpj_m[m] * -1.0, 2) for m in meses_ativos}
    dif_m = {m: round(res_liq_g[m] - res_liq_of[m], 2) for m in meses_ativos}
    simples_m = {m: round(-irpj_m[m], 2) for m in meses_ativos}

    _add_g("RECEITA OPERACIONAL BRUTA", None, None, None, rob_ger_m)
    _add_g("RECEITA DE PRESTAÇÃO DE SERVIÇOS", None, None, None, rob_ger_m)
    _add_g(None, "4.01.01.004", "Serviço - Manipulados", "Competência", rob_ger_m)
    _add_g("TRIBUTOS SOBRE RECEITAS OPERACIONAIS", None, None, None, trib_ger_m)
    _add_g(None, "4.01.02.001", "PIS/COFINS", "Competência", trib_ger_m)
    _add_g("RECEITA LÍQUIDA", None, None, None, rl_g)
    _add_g("CUSTO E DESPESAS VARIÁVEIS", None, None, None, desp_var_g)
    _add_g("CMV - MATERIAIS", None, None, None, cmv_est_m)
    _add_g(None, "4.02.02.001.001", "CMV - Estoque", "Competência", cmv_est_m)
    _add_g("CSP - MATERIAIS", None, None, None, csp_est_m)
    _add_g(None, "4.02.03.001.001", "CSP - Estoque", "Competência", csp_est_m)
    _add_g("DESPESAS OPERACIONAIS", None, None, None, desp_op_var_m)
    _add_g(None, "4.03.01.001", "Frete variável", "Caixa", desp_op_var_m)
    _add_g("DESPESAS COMERCIAIS", None, None, None, desp_com_var_m)
    _add_g(None, "4.03.04.009", "Taxa Antecipação de Recebíveis", "Caixa", taxa_ant_m)
    _add_g(None, "4.03.03.019", "Marketing Digital - Variavel", "Competência", {m: round(desp_com_var_m[m] - taxa_ant_m[m], 2) for m in meses_ativos})
    _add_g("MARGEM DE CONTRIBUIÇÃO", None, None, None, mc_g)
    _add_g("CUSTO E DESPESAS FIXOS", None, None, None, desp_fix_g)
    _add_g("CSP - PESSOAL", None, None, None, csp_pess_g)
    _add_g(None, "4.02.03.002.001", "CSP - Salários", "Competência", sal_csp_m)
    _add_g(None, "4.02.03.002.003", "CSP - Salários - INSS patronal", "Competência", inss_csp_m)
    _add_g(None, "4.02.03.002.006", "CSP - Férias", "Competência", ferias_csp_m)
    _add_g(None, "4.02.03.002.022", "CSP - Vale Alimentação", "Caixa", va_csp_m)
    _add_g(None, "4.02.03.002.034", "CSP - Terceiros PJ", "Caixa", pj_csp_m)
    _add_g(None, "4.02.03.002.032", "CSP - Software para produção", "Caixa", soft_csp_m)
    _add_g("DESPESAS PESSOAL", None, None, None, dsp_pess_g)
    _add_g(None, "4.03.07.001", "DSP - Salários", "Competência", sal_dsp_m)
    _add_g(None, "4.03.07.032", "DSP - Ajuda de Custo", "Caixa", ajuda_dsp_m)
    _add_g("DESPESAS TRIBUTÁRIAS", None, None, None, desp_trib_m)
    _add_g(None, "4.03.05.001", "IPTU/Alvará", "Caixa", desp_trib_m)
    _add_g("DESPESAS OPERACIONAIS", None, None, None, desp_op_fix_m)
    _add_g(None, "4.03.01.050", "Energia/Água", "Caixa", desp_op_fix_m)
    _add_g("DESPESAS ADMINISTRATIVAS", None, None, None, desp_adm_m)
    _add_g(None, "4.03.02.001", "Aluguel", "Caixa", desp_adm_m)
    _add_g("DESPESAS COMERCIAIS", None, None, None, desp_com_fix_m)
    _add_g(None, "4.03.03.001", "Assessoria fixa", "Caixa", desp_com_fix_m)
    _add_g("EBITDA", None, None, None, ebitda_g)
    _add_g("RESULTADO FINANCEIRO", None, None, None, res_fin_m)
    _add_g(None, "4.04.01.001", "Juros empréstimos", "Competência", res_fin_m)
    _add_g("DEPRECIAÇÃO", None, None, None, depr_m)
    _add_g(None, "4.03.06.001", "Depreciação", "Competência", depr_m)
    _add_g("IRPJ - DESPESA", None, None, None, irpj_m)
    _add_g(None, "4.05.01.001.001", "IRPJ anual", "Competência", irpj_m)
    _add_g("CSLL - DESPESA", None, None, None, {m: 0.0 for m in meses_ativos})
    _add_g("RESULTADO LÍQUIDO MENSAL", None, None, None, res_liq_g)
    _add_g("RESULTADO ACUMULADO", None, None, None, res_liq_g)
    ws_g.append(["CONCILIAÇÃO COM OFICIAL"])
    _add_g("RESULTADO MENSAL", None, None, None, res_liq_of)
    _add_g("DIFERENÇA", None, None, None, dif_m)
    ws_g.append(["COMPOSIÇÃO DA DIFERENÇA"])
    _add_g(None, "4.03.03.019", "Marketing Digital - Variavel", "Competência", mkt_dif_m)
    _add_g(None, "Simples", None, None, simples_m)
    _add_g("DIFERENÇA RESIDUAL", None, None, None, {m: 0.0 for m in meses_ativos})

    # --- Aba DRE (OFICIAL) com header duplicado YYYY-01-31 na coluna acumulada ---
    ws_o = wb.create_sheet("DRE")
    ws_o.append([None, None, f"DEMONSTRAÇÃO DO RESULTADO DO EXERCÍCIO - {ano}"])
    ws_o.append([None, None, "EFICACIA FARMACIA DE MANIPULACAO E COMERCIO S/A"])
    ws_o.append([None, None, f"CNPJ: {CNPJ_ESPERADO}", None, "Valores em R$"])
    ws_o.append([])
    ws_o.append([None, "Código", "DESCRIÇÃO", "CAIXA/COMPETENCIA", datas[0]] + datas)

    def _add_o(c0, c1, c2, c3, mdict):
        ac, vec = _vetor(mdict)
        ws_o.append([c0, c1, c2, c3, ac] + vec)

    custo_o = {m: round(cmv_est_m[m] + csp_est_m[m] + csp_pess_g[m], 2) for m in meses_ativos}
    desp_com_o = {m: round(desp_com_var_m[m] + desp_com_fix_m[m] + mkt_dif_m[m], 2) for m in meses_ativos}
    desp_op_o = {m: round(desp_op_var_m[m] + desp_op_fix_m[m], 2) for m in meses_ativos}
    desp_tot_o = {
        m: round(desp_op_o[m] + desp_adm_m[m] + desp_com_o[m] + dsp_pess_g[m] + desp_trib_m[m], 2)
        for m in meses_ativos
    }
    ebitda_o = {m: round(rl_g[m] + custo_o[m] + desp_tot_o[m], 2) for m in meses_ativos}
    res_liq_o = {m: round(ebitda_o[m] + res_fin_m[m] + depr_m[m], 2) for m in meses_ativos}

    _add_o("RECEITA OPERACIONAL BRUTA", None, None, None, rob_ger_m)
    _add_o("RECEITA DE PRESTAÇÃO DE SERVIÇOS", None, None, None, rob_ger_m)
    _add_o(None, "4.01.01.004", "Serviço - Manipulados", "Competência", rob_ger_m)
    _add_o("TRIBUTOS SOBRE RECEITAS OPERACIONAIS", None, None, None, trib_ger_m)
    _add_o(None, "4.01.02.001", "PIS/COFINS", "Competência", trib_ger_m)
    _add_o("RECEITA LÍQUIDA", None, None, None, rl_g)
    _add_o("CUSTO", None, None, None, custo_o)
    _add_o("CMV - MATERIAIS", None, None, None, cmv_est_m)
    _add_o(None, "4.02.02.001.001", "CMV - Estoque", "Competência", cmv_est_m)
    _add_o("CSP - MATERIAIS", None, None, None, csp_est_m)
    _add_o(None, "4.02.03.001.001", "CSP - Estoque", "Competência", csp_est_m)
    _add_o("CSP - PESSOAL", None, None, None, csp_pess_g)
    _add_o(None, "4.02.03.002.001", "CSP - Salários", "Competência", sal_csp_m)
    _add_o("DESPESAS", None, None, None, desp_tot_o)
    _add_o("DESPESAS OPERACIONAIS", None, None, None, desp_op_o)
    _add_o("DESPESAS ADMINISTRATIVAS", None, None, None, desp_adm_m)
    _add_o("DESPESAS COMERCIAIS", None, None, None, desp_com_o)
    _add_o(None, "4.03.04.009", "Taxa Antecipação de Recebíveis", "Caixa", taxa_ant_m)
    _add_o("DESPESAS PESSOAL", None, None, None, dsp_pess_g)
    _add_o("DESPESAS TRIBUTÁRIAS", None, None, None, desp_trib_m)
    _add_o("EBITDA", None, None, None, ebitda_o)
    _add_o("RESULTADO FINANCEIRO", None, None, None, res_fin_m)
    _add_o("DEPRECIAÇÃO", None, None, None, depr_m)
    _add_o("IRPJ - DESPESA", None, None, None, {m: 0.0 for m in meses_ativos})
    _add_o("CSLL - DESPESA", None, None, None, {m: 0.0 for m in meses_ativos})
    _add_o("RESULTADO LÍQUIDO MENSAL", None, None, None, res_liq_o)
    _add_o("RESULTADO ACUMULADO", None, None, None, res_liq_o)

    caminho.parent.mkdir(parents=True, exist_ok=True)
    wb.save(caminho)
    wb.close()
    return caminho


_TEXTO_PDF_P3 = """
DRE Mensal por Competência, Jan a Set/26
R$ mil Jan/26 Fev/26 Mar/26 Abr/26 Mai/26 Jun/26 Jul/26 Ago/26 Set/26 Acum. 2026
Receita líquida 1.469,0 1.316,9 1.527,7 1.394,9 1.389,0 1.433,9 1.622,2 1.547,4 1.474,3 13.175,4
( - ) Custos e despesas variáveis (680,5) (627,5) (647,9) (636,6) (581,8) (603,4) (663,4) (609,2) (681,9) (5.732,2)
( = ) Margem de contribuição 788,4 689,4 879,8 758,4 807,2 830,5 958,8 938,2 792,5 7.443,2
Margem de contribuição (%) 53,7% 52,4% 57,6% 54,4% 58,1% 57,9% 59,1% 60,6% 53,8% 56,5%
( - ) Custos e despesas fixos (744,7) (754,8) (714,7) (775,3) (786,1) (829,1) (788,3) (741,2) (772,7) (6.906,9)
( = ) EBITDA 43,7 (65,4) 165,1 (17,0) 21,1 1,4 170,5 196,9 19,8 536,3
Resultado financeiro (23,2) (22,8) (44,6) (31,7) (19,5) (37,5) (37,9) (22,9) (30,5) (270,6)
Depreciação e IRPJ (12,4) (12,6) (12,6) (12,7) (12,7) (13,1) (13,4) (15,4) (15,1) (120,0)
( = ) Resultado líquido 8,1 (100,8) 107,9 (61,3) (11,1) (49,2) 119,3 158,6 (25,7) 145,7
"""

_TEXTO_PDF_P4 = """
Análise da DRE: Setembro contra a Média de Jun a Ago
Item Variação, R$ mil Média jun a ago Setembro
Receita líquida (60,2) R$ 1.534,5 mil R$ 1.474,3 mil
Materiais (CMV e CSP) (50,4) (R$ 276,7 mil) (R$ 327,1 mil)
Pessoal da produção 38,8 (R$ 524,2 mil) (R$ 485,3 mil)
Despesas comerciais e taxas (4,6) (R$ 359,4 mil) (R$ 364,0 mil)
Despesas operacionais (10,9) (R$ 137,5 mil) (R$ 148,4 mil)
Despesas administrativas (18,3) (R$ 79,8 mil) (R$ 98,1 mil)
Pessoal administrativo (1,7) (R$ 28,2 mil) (R$ 29,9 mil)
Tributárias 4,1 (R$ 5,8 mil) (R$ 1,7 mil)
Setembro 19,8
"""


class _FakePage:
    def __init__(self, text: str) -> None:
        self._text = text

    def extract_text(self) -> str:
        return self._text


class _FakePdfReader:
    def __init__(self, _path: str) -> None:
        self.pages = [_FakePage("capa"), _FakePage("sumario"), _FakePage(_TEXTO_PDF_P3), _FakePage(_TEXTO_PDF_P4)]


def _criar_tabelas_bi_mock(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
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
    # 06/2026..09/2026 em resultados_consolidados (08/2026 com 2 cortes para testar último corte)
    conn.executemany(
        'INSERT INTO resultados_consolidados VALUES (?, ?, ?, ?)',
        [
            ("30/06/2026", 112000.0, 2000.0, 19000.0),
            ("31/07/2026", 114000.0, 2100.0, 19500.0),
            ("15/08/2026", 55000.0, 1000.0, 9000.0),
            ("31/08/2026", 115000.0, 2200.0, 20000.0),
            ("30/09/2026", 118000.0, 2300.0, 21000.0),
        ],
    )
    # 07/2026 com JUROS_ANTECIPACAO = 1500.00 (OK), 08/2026 com 1490.00 (DIVERGENCIA R$ 10,00)
    conn.executemany(
        'INSERT INTO fluxo_caixa_consolidado VALUES (?, ?, ?)',
        [
            ("07/2026", "RECEITA_OPERACIONAL_BRUTA", 110000.0),
            ("07/2026", "DESPESAS_PESSOAL", -25000.0),
            ("07/2026", "ENCARGOS_PESSOAL", -10000.0),
            ("07/2026", "JUROS_ANTECIPACAO", -1500.00),
            ("07/2026", "EMPRESTIMOS_FINANCIAMENTOS", -5000.0),
            ("08/2026", "RECEITA_OPERACIONAL_BRUTA", 115000.0),
            ("08/2026", "DESPESAS_PESSOAL", -26000.0),
            ("08/2026", "ENCARGOS_PESSOAL", -11000.0),
            ("08/2026", "JUROS_ANTECIPACAO", -1490.00),
            ("09/2026", "RECEITA_OPERACIONAL_BRUTA", 112000.0),
            ("09/2026", "DESPESAS_PESSOAL", -24000.0),
            ("09/2026", "ENCARGOS_PESSOAL", -10000.0),
            ("09/2026", "JUROS_ANTECIPACAO", -1600.00),
        ],
    )
    conn.commit()
    conn.close()


def test_parser_xlsx_gerencial_e_oficial_e_conciliacao_zero(tmp_path: Path) -> None:
    xlsx = _criar_xlsx_sintetico(
        tmp_path / "2026" / "2026.08" / "Eficácia - 202608 - Demonstrações Contábeis Gerenciais.xlsx",
        2026,
        list(range(1, 9)),
    )
    res = parsear_xlsx_dre(xlsx)
    assert res.visoes == ["GERENCIAL", "OFICIAL"]
    assert res.meses == [f"2026-{m:02d}" for m in range(1, 9)]  # meses 09..12 zerados ignorados
    assert res.fonte_tipo == "XLSX"
    assert res.precisao == "CENTAVOS"

    # Confirma fixo_variavel e regime em GERENCIAL
    linhas_08 = [ln for ln in res.linhas if ln["ano_mes"] == "2026-08" and ln["visao"] == "GERENCIAL"]
    sal = next(ln for ln in linhas_08 if ln["codigo_conta"] == "4.02.03.002.001")
    va = next(ln for ln in linhas_08 if ln["codigo_conta"] == "4.02.03.002.022")
    taxa = next(ln for ln in linhas_08 if ln["codigo_conta"] == "4.03.04.009")
    assert sal["regime"] == "COMPETENCIA"
    assert sal["fixo_variavel"] == "FIXO"
    assert va["regime"] == "CAIXA"
    assert va["fixo_variavel"] == "FIXO"
    assert taxa["fixo_variavel"] == "VARIAVEL"
    assert taxa["valor"] == -1500.0

    # Confirma conciliação residual == 0.00 via DB temporário
    db = tmp_path / "test.db"
    garantir_schema_dre(db)
    sincronizar_dre_contabil(tmp_path, db, lock_path=tmp_path / "t.lock")
    conc_08 = carregar_conciliacao_oficial_gerencial(db, periodo="2026-08")
    assert conc_08["disponivel_oficial"] is True
    assert conc_08["residual"] == 0.0
    assert conc_08["diferenca_total"] == pytest.approx(
        conc_08["resultado_gerencial"] - conc_08["resultado_oficial"], abs=0.01
    )


def test_pdf_preliminar_2026_09_e_precedencia_xlsx_sobre_pdf(tmp_path: Path) -> None:
    dre_dir = tmp_path / "dre"
    db = tmp_path / "base.db"
    lock = tmp_path / "dre.lock"

    _criar_xlsx_sintetico(
        dre_dir / "2026" / "2026.08" / "Eficácia - 202608 - Demonstrações Contábeis Gerenciais.xlsx",
        2026,
        list(range(1, 9)),
    )
    pdf_fake = dre_dir / "2026" / "2026.09" / "Eficácia - 20261027 - Apresentação por Competência - Demonstrações Contábeis Gerenciais.pptx.pdf"
    pdf_fake.parent.mkdir(parents=True, exist_ok=True)
    pdf_fake.write_bytes(b"%PDF-1.4 mock")

    with patch("src.dre_contabil_sync.pypdf.PdfReader", _FakePdfReader):
        r1 = sincronizar_dre_contabil(dre_dir, db, lock_path=lock)

    assert len(r1["arquivos"]) == 2
    conn = sqlite3.connect(db)
    row_08 = conn.execute(
        "SELECT fonte_tipo, precisao FROM dre_contabil_mensal WHERE ano_mes='2026-08' AND visao='GERENCIAL'"
    ).fetchone()
    row_09 = conn.execute(
        "SELECT fonte_tipo, precisao, receita_liquida, cmv_csp, ebitda, resultado_liquido "
        "FROM dre_contabil_mensal WHERE ano_mes='2026-09' AND visao='GERENCIAL'"
    ).fetchone()
    conn.close()

    assert row_08 == ("XLSX", "CENTAVOS")  # PDF NUNCA sobrescreve 2026-08
    assert row_09 == ("PDF_PRELIMINAR", "MILHAR", 1474300.0, -327100.0, 19800.0, -25700.0)

    # Chega novo XLSX oficial contendo 2026-09 -> substitui automaticamente o PDF_PRELIMINAR
    _criar_xlsx_sintetico(
        dre_dir / "2026" / "2026.09" / "Eficácia - 202609 - Demonstrações Contábeis Gerenciais.xlsx",
        2026,
        list(range(1, 10)),
    )
    with patch("src.dre_contabil_sync.pypdf.PdfReader", _FakePdfReader):
        sincronizar_dre_contabil(dre_dir, db, lock_path=lock)

    conn = sqlite3.connect(db)
    row_09_xlsx = conn.execute(
        "SELECT fonte_tipo, precisao, rob FROM dre_contabil_mensal WHERE ano_mes='2026-09' AND visao='GERENCIAL'"
    ).fetchone()
    conn.close()
    assert row_09_xlsx[0] == "XLSX"
    assert row_09_xlsx[1] == "CENTAVOS"
    assert row_09_xlsx[2] is not None

    # Tentar re-importar PDF diretamente NÃO rebaixa 2026-09
    with patch("src.dre_contabil_sync.pypdf.PdfReader", _FakePdfReader):
        res_pdf = parsear_pdf_preliminar_2026_09(pdf_fake)
    from src.dre_contabil_sync import _aplicar_lote_com_precedencia
    conn = sqlite3.connect(db)
    conn.execute("BEGIN IMMEDIATE")
    grav, pul_prec, _ = _aplicar_lote_com_precedencia(conn, res_pdf.mensal, res_pdf.linhas, force=True)
    conn.commit()
    fonte_final = conn.execute(
        "SELECT fonte_tipo FROM dre_contabil_mensal WHERE ano_mes='2026-09' AND visao='GERENCIAL'"
    ).fetchone()[0]
    conn.close()
    assert grav == []
    assert ("2026-09", "GERENCIAL") in pul_prec
    assert fonte_final == "XLSX"


def test_quality_gate_fail_closed_rejeita_xlsx_quebrado_sem_gravacao_parcial(tmp_path: Path) -> None:
    dre_dir = tmp_path / "dre"
    db = tmp_path / "base.db"
    lock = tmp_path / "dre.lock"
    _criar_xlsx_sintetico(
        dre_dir / "2026" / "2026.08" / "Eficácia - 202608 - Demonstrações Contábeis Gerenciais.xlsx",
        2026,
        list(range(1, 9)),
        erro_cascata_mes=4,  # diferença de R$ 1,50 > R$ 0,05
    )

    with pytest.raises(DREDataQualityError, match="RL\\+DespVar=MC"):
        sincronizar_dre_contabil(dre_dir, db, lock_path=lock)

    conn = sqlite3.connect(db)
    qtd_m = conn.execute("SELECT COUNT(*) FROM dre_contabil_mensal").fetchone()[0]
    qtd_l = conn.execute("SELECT COUNT(*) FROM dre_contabil_linhas").fetchone()[0]
    log_row = conn.execute("SELECT status, erro FROM dre_contabil_import_log").fetchone()
    conn.close()
    assert qtd_m == 0
    assert qtd_l == 0
    assert log_row[0] == "REJEITADO"
    assert "RL+DespVar=MC" in log_row[1]


def test_metricas_resumo_arvore_conciliacao_e_cruzamentos(tmp_path: Path) -> None:
    dre_dir = tmp_path / "dre"
    db = tmp_path / "base.db"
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
    pdf_fake = dre_dir / "2026" / "2026.09" / "Eficácia - 20261027 - Apresentação por Competência - Demonstrações Contábeis Gerenciais.pptx.pdf"
    pdf_fake.parent.mkdir(parents=True, exist_ok=True)
    pdf_fake.write_bytes(b"%PDF-1.4 mock")

    _criar_tabelas_bi_mock(db)
    with patch("src.dre_contabil_sync.pypdf.PdfReader", _FakePdfReader):
        sincronizar_dre_contabil(dre_dir, db, lock_path=lock)

    # 1. Resumo mensal + YTD + YoY + badge PDF_PRELIMINAR
    resumo = carregar_dre_resumo_mensal(db, visao="GERENCIAL")
    assert len(resumo["meses"]) == 21  # 12 (2025) + 8 (2026 XLSX) + 1 (2026-09 PDF)
    m09 = next(m for m in resumo["meses"] if m["ano_mes"] == "2026-09")
    assert m09["fonte_badge"] == "Preliminar (PDF · R$ mil)"
    assert resumo["ytd_por_ano"]["2026"]["tem_preliminar"] is True
    assert resumo["ytd_por_ano"]["2026"]["meses_yoy_comuns"] == 9
    assert resumo["ytd_por_ano"]["2026"]["rl_yoy_pct"] is not None

    # 2. Árvore com % AV, % AH e filtro de regime
    arv_all = carregar_dre_arvore(db, ano_mes="2026-08", visao="GERENCIAL")
    assert arv_all["fonte_tipo"] == "XLSX"
    assert any(ln["codigo_conta"] == "4.02.03.002.001" and ln["ah_mom_pct"] is not None for ln in arv_all["linhas"])
    arv_comp = carregar_dre_arvore(db, ano_mes="2026-08", visao="GERENCIAL", filtro_regime="COMPETENCIA")
    assert all(ln["regime"] == "COMPETENCIA" for ln in arv_comp["linhas"] if ln["tipo_linha"] == "ANALITICA")
    arv_caixa = carregar_dre_arvore(db, ano_mes="2026-08", visao="GERENCIAL", filtro_regime="CAIXA")
    assert all(ln["regime"] == "CAIXA" for ln in arv_caixa["linhas"] if ln["tipo_linha"] == "ANALITICA")

    # 3. Conciliação OFICIAL <-> GERENCIAL (YTD e 2026-09 preliminar)
    conc_ytd = carregar_conciliacao_oficial_gerencial(db, periodo="2026")
    assert conc_ytd["disponivel_oficial"] is True
    assert len(conc_ytd["meses_incluidos"]) == 8
    assert conc_ytd["residual"] == 0.0
    conc_09 = carregar_conciliacao_oficial_gerencial(db, periodo="2026-09")
    assert conc_09["disponivel_oficial"] is False
    assert conc_09["ebitda_gerencial"] == 19800.0

    # 4. Cruzamento DRE x BI
    cruz = carregar_cruzamento_dre_bi(db, visao="GERENCIAL", ano=2026)
    assert cruz["cmv_padrao_fonte"] == "FCERTA"
    por_ym = {m["ano_mes"]: m for m in cruz["meses"]}
    m07, m08, m09c = por_ym["2026-07"], por_ym["2026-08"], por_ym["2026-09"]

    # CMV FCerta padrão + CSP informativo + sem alerta bloqueante
    assert m08["cmv_padrao_fonte"] == "FCERTA"
    assert m08["alerta_cmv_bloqueante"] is False
    assert m08["cmv_fcerta"] == 22200.0  # último corte 31/08/2026
    assert m08["csp_estoque_media_3m"] is not None
    assert m08["csp_estoque_ytd"] > 0

    # Pessoal em 2 visões (Folha+Encargos+Prov < Total Gente; sem duplicar linha SUBGRUPO!)
    assert m08["pessoal_folha_encargos_provisoes"] < m08["pessoal_total_gente"]
    assert m08["pessoal_total_gente"] == pytest.approx(38000.0 * (1.0 + 7 * 0.02), abs=0.02)
    assert m08["pessoal_folha_encargos_provisoes"] == pytest.approx(31000.0 * (1.0 + 7 * 0.02), abs=0.02)
    assert m08["pessoal_criterio_1a_caixa"] == 37000.0
    assert m09c["pessoal_folha_encargos_provisoes"] is None
    assert m09c["pessoal_total_gente"] == 515200.0  # 485.300 + 29.900

    # Trava de auditoria Taxa de Antecipação (4.03.04.009 vs JUROS_ANTECIPACAO)
    assert m07["status_auditoria_antecipacao"] == "OK"
    assert m07["delta_antecipacao"] == 0.0
    assert m08["status_auditoria_antecipacao"] == "DIVERGENCIA"
    assert m08["delta_antecipacao"] == 10.0
    assert m09c["status_auditoria_antecipacao"] == "PRELIMINAR"
    assert cruz["resumo_auditoria"]["antecipacao_ok"] == 1
    assert cruz["resumo_auditoria"]["antecipacao_divergencias"] == 1
    assert cruz["resumo_auditoria"]["antecipacao_preliminares"] == 1

    # EBITDA DRE vs EBITDA Caixa
    assert m08["ebitda_dre"] is not None
    assert m08["ebitda_caixa"] == 78000.0  # 115000 - 26000 - 11000 (exclui juros_antecipacao)


def test_snapshot_export_import_idempotente_e_precedencia(tmp_path: Path) -> None:
    dre_dir = tmp_path / "dre"
    db_a = tmp_path / "a.db"
    db_b = tmp_path / "b.db"
    snap = tmp_path / "dre_snap.json"
    lock = tmp_path / "dre.lock"

    _criar_xlsx_sintetico(
        dre_dir / "2026" / "2026.08" / "Eficácia - 202608 - Demonstrações Contábeis Gerenciais.xlsx",
        2026,
        [7, 8],
    )
    sincronizar_dre_contabil(dre_dir, db_a, lock_path=lock)
    exp = exportar_snapshot_dre(db_a, snap)
    assert exp["qtd_mensal"] == 4  # 2 meses x 2 visões

    imp1 = importar_snapshot_dre(snap, db_b, lock_path=lock)
    assert len(imp1["gravados"]) == 4

    # Reimportação idempotente
    imp2 = importar_snapshot_dre(snap, db_b, lock_path=lock)
    assert imp2["gravados"] == []
    assert len(imp2["pulados_identicos"]) == 4

    # Snapshot com PDF_PRELIMINAR tentando sobrescrever 2026-08 XLSX deve ser ignorado
    import json
    payload = json.loads(snap.read_text(encoding="utf-8"))
    for m in payload["mensal"]:
        if m["ano_mes"] == "2026-08":
            m["fonte_tipo"] = "PDF_PRELIMINAR"
            m["precisao"] = "MILHAR"
            m["ebitda"] = 999.0
    snap_pdf = tmp_path / "dre_snap_pdf.json"
    snap_pdf.write_text(json.dumps(payload), encoding="utf-8")

    imp3 = importar_snapshot_dre(snap_pdf, db_b, force=True, lock_path=lock)
    assert "2026-08:GERENCIAL" in imp3["pulados_precedencia"]
    conn = sqlite3.connect(db_b)
    ft, eb = conn.execute(
        "SELECT fonte_tipo, ebitda FROM dre_contabil_mensal WHERE ano_mes='2026-08' AND visao='GERENCIAL'"
    ).fetchone()
    conn.close()
    assert ft == "XLSX"
    assert eb != 999.0
