"""Baseline do Forecast DRE a partir do Fluxo de Caixa (Conta Azul)."""
from __future__ import annotations

import calendar
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import pandas as pd
from dateutil.relativedelta import relativedelta

from src.config import PATHS
from src.plano_contas import CONTAS_RECEBIMENTO_MANIPULACAO_REVENDA
from src.schema import conectar_sqlite, obter_caminho_db
from src.tesouraria_sheets_sync import normalizar_texto
from src.utils import apurar_calendario_comercial

EXCLUDE_MACROS = ("_TOTAL_ENTRADAS", "_TOTAL_SAIDAS", "TRANSFERENCIAS")

# (Macro_Categoria, rótulo DRE) — ordem da planilha Forecast
LINHAS_VARIAVEIS: List[Tuple[str, str]] = [
    ("CMV_MATERIAIS", "CMV - Materiais"),
    ("CSP_MATERIAIS", "CSP - Materiais"),
    ("MARKETING_DIGITAL", "Marketing Digital"),
    ("IMPOSTOS_SOBRE_VENDA", "Impostos sobre Venda PIS, Cofins, ISS e ICMS"),
    ("DESPESAS_POSTAIS", "Despesas Postais"),
    ("COMISSAO_SOBRE_VENDAS", "Comissão sobre Vendas"),
    ("TAXA_CARTAO_CREDITO", "Taxa de Cartão de Crédito"),
    ("MARKETING_PARCEIROS", "Marketing Parceiros"),
    ("DEVOLUCOES", "Devoluções"),
]

LINHAS_FIXAS: List[Tuple[str, str]] = [
    ("DESPESAS_PESSOAL", "Despesas de Pessoal"),
    ("ENCARGOS_PESSOAL", "Encargos de Pessoal"),
    ("SERVICOS_TERCEIROS", "Serviços de Terceiros"),
    ("ALUGUEL_AGUA_LUZ_TELEFONE", "Aluguel / Água / Luz / Telefone"),
    ("PROVISAO_SALARIO_FGTS_INSS", "Provisão - Salário, FGTS e INSS Sobre 13º"),
    ("DESPESAS_TRANSPORTE", "Despesas de Transporte"),
    ("DESPESAS_GERAIS", "Despesas Gerais"),
    ("COMPRA_BENS_PEQUENO_VALOR", "Compra de Bens de Pequeno Valor"),
    ("MARKETING_SAZONAL", "Marketing Sazonal - Publicidade"),
    ("TARIFAS_BANCARIAS", "Tarifas Bancárias e Financeiras"),
]

# % variáveis sobre ROB — fallbacks quando não há caixa no trimestre
DEFAULT_PCT_VARIAVEIS: Dict[str, float] = {
    "MARKETING_DIGITAL": 2.0,
    "IMPOSTOS_SOBRE_VENDA": 8.5,
    "DESPESAS_POSTAIS": 1.0,
    "COMISSAO_SOBRE_VENDAS": 3.0,
    "TAXA_CARTAO_CREDITO": 2.5,
    "MARKETING_PARCEIROS": 1.0,
    "DEVOLUCOES": 0.5,
}

# Categorias usadas no ajuste run-rate (totais do trimestre, não média)
CAT_CSP_MANI = "CSP_MATERIAIS"
CAT_CMV_IND = "CMV_MATERIAIS"
CAT_ROB = "RECEITA_OPERACIONAL_BRUTA"
CAT_IR_CSLL = "IMPOSTOS_SOBRE_LUCRO"
CAT_REC_FIN = "RECEITA_APLICACAO_FINANCEIRA"
CAT_DESP_FIN = "DESPESAS_FINANCEIRAS"
CAT_JUROS = "JUROS_ANTECIPACAO"
CAT_EMPRESTIMOS = "EMPRESTIMOS_FINANCIAMENTOS"
CAT_RETIRADAS = "RETIRADAS_SOCIOS"
MACROS_NAO_OPERACIONAIS_FC = (CAT_EMPRESTIMOS, CAT_RETIRADAS)


def meses_ultimo_trimestre(dt_base: Union[date, pd.Timestamp]) -> List[str]:
    """Retorna os 3 meses imediatamente anteriores a dt_base no formato mm/aaaa."""
    base = pd.Timestamp(dt_base).to_pydatetime()
    return [(base - relativedelta(months=i)).strftime("%m/%Y") for i in range(1, 4)]


def baseline_trimestre_caixa(
    df_caixa: pd.DataFrame,
    dt_base: Union[date, pd.Timestamp],
) -> Dict[str, float]:
    """
    Soma Valor (R$) por Macro_Categoria nos 3 meses anteriores a dt_base.

    Exclui transferências e totais auxiliares. Ausência de dados → dict vazio.
    """
    if df_caixa is None or df_caixa.empty or dt_base is None:
        return {}

    meses = meses_ultimo_trimestre(dt_base)
    df = df_caixa[df_caixa["Mês/Ano"].isin(meses)].copy()
    if df.empty:
        return {}

    df = df[~df["Macro_Categoria"].isin(EXCLUDE_MACROS)]
    if df.empty:
        return {}

    agrupado = df.groupby("Macro_Categoria", as_index=False)["Valor (R$)"].sum()
    return {str(r["Macro_Categoria"]): float(r["Valor (R$)"]) for _, r in agrupado.iterrows()}


def media_mensal_trimestre(baseline: Dict[str, float], categoria: str) -> float:
    """Média mensal (= total do trimestre / 3) para uma categoria."""
    return float(baseline.get(categoria, 0.0)) / 3.0


def pct_sobre_rob(
    baseline: Dict[str, float],
    categoria: str,
    default_pct: float,
    *,
    somente_despesa: bool = False,
) -> float:
    """
    Percentual da categoria sobre ROB do trimestre (em %, ex.: 2.5 para 2,5%).

    Usa default se ROB ≈ 0. Quando ``somente_despesa=True``, saldo líquido >= 0
    (ex.: DEVOLUCOES líquida positiva) retorna 0.0 em vez de inflar gasto variável.
    """
    rob = float(baseline.get(CAT_ROB, 0.0))
    if abs(rob) < 1e-9:
        return float(default_pct)
    valor = float(baseline.get(categoria, 0.0))
    if somente_despesa and valor >= 0.0:
        return 0.0
    return abs(valor / rob) * 100.0


def _preparar_historico(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    if "Data Fim DT" in out.columns:
        out["Data Fim DT"] = pd.to_datetime(out["Data Fim DT"], errors="coerce")
    elif "Data Fim" in out.columns:
        out["Data Fim DT"] = pd.to_datetime(out["Data Fim"], dayfirst=True, errors="coerce")
    else:
        return pd.DataFrame()
    out = out.dropna(subset=["Data Fim DT"])
    if out.empty:
        return out
    if "Mês/Ano" not in out.columns:
        out["Mês/Ano"] = out["Data Fim DT"].dt.strftime("%m/%Y")
    if "Nome da Loja" not in out.columns:
        if "Filial de Origem" in out.columns:
            out["Nome da Loja"] = out["Filial de Origem"].astype(str)
        else:
            out["Nome da Loja"] = out.groupby("Mês/Ano").cumcount().astype(str)
    return out


def _eh_ultimo_dia_mes(dt: Union[date, pd.Timestamp]) -> bool:
    marca = pd.Timestamp(dt)
    return int(marca.day) == calendar.monthrange(int(marca.year), int(marca.month))[1]


def meses_fechados_fcerta(df: pd.DataFrame) -> List[str]:
    """Meses cujo fechamento mais recente cai no último dia do calendário."""
    base = _preparar_historico(df)
    if base.empty:
        return []
    ultimo = base.groupby("Mês/Ano")["Data Fim DT"].max()
    pares = [
        (pd.Timestamp(dt), str(mes))
        for mes, dt in ultimo.items()
        if _eh_ultimo_dia_mes(dt)
    ]
    pares.sort(key=lambda item: item[0])
    return [mes for _, mes in pares]


def trimestre_fechado(meses: List[str], n: int = 3) -> List[str]:
    """Os n meses mais recentes, em ordem cronológica."""
    ordenados = sorted(
        {str(m) for m in meses if m},
        key=lambda m: pd.to_datetime(m, format="%m/%Y", errors="coerce"),
    )
    return ordenados[-n:]


def meses_caixa_trimestre_fechado(
    meses_cmv_fechados: List[str],
    meses_caixa_disponiveis: List[str],
    *,
    data_referencia: Union[date, pd.Timestamp, None] = None,
) -> List[str]:
    """
    Alinha os meses de recebimento de caixa ao mesmo trimestre fechado do CMV.

    - Se houver meses fechados no FCERTA, usa exatamente a interseção com os meses de caixa
      (mantendo ordem cronológica), evitando misturar mês aberto (ex.: 12/2026) no card.
    - Caso contrário, exclui meses >= mês corrente (data_referencia) antes de pegar os 3 últimos.
    """
    disp_set = {str(m) for m in meses_caixa_disponiveis if m}
    if not disp_set:
        return []
    if meses_cmv_fechados:
        alinhados = [str(m) for m in meses_cmv_fechados if str(m) in disp_set]
        return alinhados
    ref = pd.Timestamp(data_referencia) if data_referencia is not None else pd.Timestamp(date.today())
    ref_ym = (int(ref.year), int(ref.month))
    fechados = []
    for m in disp_set:
        dt_m = pd.to_datetime(m, format="%m/%Y", errors="coerce")
        if pd.notna(dt_m) and (int(dt_m.year), int(dt_m.month)) < ref_ym:
            fechados.append(m)
    return trimestre_fechado(fechados)


def totais_cmv_trimestre_fechado(df: pd.DataFrame) -> Dict[str, object]:
    """
    CMV de manipulação e de revenda no último trimestre fechado.

    Um mês entra só quando existe fechamento no último dia do calendário.
    Cortes parciais (ex.: dia 05) ficam de fora. Usa o snapshot desse dia.
    """
    vazio: Dict[str, object] = {"meses": [], "cmv_manipulacao": 0.0, "cmv_revenda": 0.0}
    base = _preparar_historico(df)
    if base.empty:
        return vazio
    meses = trimestre_fechado(meses_fechados_fcerta(base))
    if not meses:
        return vazio
    idx = base.groupby(["Nome da Loja", "Mês/Ano"])["Data Fim DT"].idxmax()
    snap = base.loc[idx]
    snap = snap[snap["Mês/Ano"].astype(str).isin(meses)]
    snap = snap[snap["Data Fim DT"].map(_eh_ultimo_dia_mes)]

    def _soma(col: str) -> float:
        if col not in snap.columns or snap.empty:
            return 0.0
        return float(pd.to_numeric(snap[col], errors="coerce").fillna(0).sum())

    return {
        "meses": meses,
        "cmv_manipulacao": _soma("CMV Requisicao Final"),
        "cmv_revenda": _soma("CMV Revenda"),
    }


def recebimento_manipulacao_revenda(df_lanc: pd.DataFrame, meses: List[str]) -> float:
    """Soma 10401 + 10402 + 10404 nos meses informados."""
    if df_lanc is None or df_lanc.empty or not meses:
        return 0.0
    if "codigo_conta" not in df_lanc.columns or "valor" not in df_lanc.columns or "mes_ano" not in df_lanc.columns:
        return 0.0
    codigo = (
        df_lanc["codigo_conta"]
        .astype(str)
        .str.replace(r"\.0$", "", regex=True)
        .str.extract(r"(\d{5})", expand=False)
    )
    mask = df_lanc["mes_ano"].astype(str).isin(set(meses)) & codigo.isin(CONTAS_RECEBIMENTO_MANIPULACAO_REVENDA)
    return float(pd.to_numeric(df_lanc.loc[mask, "valor"], errors="coerce").fillna(0).sum())


def dias_uteis_mes_cheio(dt_base: Union[date, pd.Timestamp]) -> float:
    """Dias úteis comerciais ponderados do mês cheio de dt_base."""
    base = pd.Timestamp(dt_base).to_pydatetime().date()
    primeiro = date(base.year, base.month, 1)
    ultimo = date(base.year, base.month, calendar.monthrange(base.year, base.month)[1])
    return float(apurar_calendario_comercial(primeiro, ultimo))


# ==============================================================================
# Baseline DRE Gerencial (Competência), Projeção Lucro Real e Ponto de Equilíbrio
# ==============================================================================

DEFAULT_ALIQUOTA_IR_CSLL_LUCRO_REAL = 34.0
DEFAULT_META_MARGEM_LIQUIDA = 7.4

GRUPOS_VARIAVEIS_DRE_FORECAST: List[Tuple[str, str]] = [
    ("MARKETING_DIGITAL", "Marketing Digital"),
    ("COMISSAO_PREMIOS", "Comissões / Prêmios"),
    ("TAXA_CARTAO", "Taxa Adm. Cartões"),
    ("MARKETING_PARCEIROS", "Marketing Parceiros / Prof. Saúde"),
    ("FRETE_POSTAIS", "Frete / Despesas Postais"),
    ("DEVOLUCOES", "Devoluções"),
    ("OUTROS_VARIAVEIS", "Outros Variáveis"),
]

GRUPOS_FIXOS_DRE_FORECAST: List[Tuple[str, str]] = [
    ("CSP - PESSOAL", "CSP - Pessoal (Folha, Encargos e Provisões)"),
    ("DESPESAS OPERACIONAIS", "Despesas Operacionais Fixas"),
    ("DESPESAS ADMINISTRATIVAS", "Despesas Administrativas"),
    ("DESPESAS COMERCIAIS", "Despesas Comerciais Fixas"),
    ("DESPESAS PESSOAL", "Despesas Pessoal (ADM)"),
    ("DESPESAS TRIBUTARIAS", "Despesas Tributárias / Gerais"),
]

_COD_MKT_DIGITAL = frozenset({
    "4.03.03.004", "4.03.03.006", "4.03.03.007", "4.03.03.012",
    "4.03.03.013", "4.03.03.019", "4.03.03.021",
})
_COD_COMISSAO = frozenset({"4.03.03.002"})
_COD_TAXA_CARTAO = frozenset({"4.03.04.008", "4.03.04.013"})
_COD_MKT_PARCEIROS = frozenset({"4.03.03.005"})
_COD_FRETE_POSTAIS = frozenset({"4.03.03.017", "4.03.01.045", "4.03.01.046", "4.03.03.022"})
_FIXOS_SUBGRUPOS_SET = frozenset(k for k, _ in GRUPOS_FIXOS_DRE_FORECAST)


def _r2(val: float) -> float:
    r = round(float(val), 2)
    return 0.0 if abs(r) < 0.005 else r


def _classificar_variavel_dre(codigo: str, descricao: str) -> str:
    cod = str(codigo or "").strip()
    if cod in _COD_MKT_DIGITAL:
        return "MARKETING_DIGITAL"
    if cod in _COD_COMISSAO:
        return "COMISSAO_PREMIOS"
    if cod in _COD_TAXA_CARTAO:
        return "TAXA_CARTAO"
    if cod in _COD_MKT_PARCEIROS:
        return "MARKETING_PARCEIROS"
    if cod in _COD_FRETE_POSTAIS:
        return "FRETE_POSTAIS"
    d = normalizar_texto(descricao)
    if "DEVOLUC" in d:
        return "DEVOLUCOES"
    if any(t in d for t in ("MARKETING DIGITAL", "MIDIA", "GOOGLE", "FACEBOOK", "INFLUENCIADOR", "BANNER")):
        return "MARKETING_DIGITAL"
    if any(t in d for t in ("PREMIO", "COMISS")):
        return "COMISSAO_PREMIOS"
    if any(t in d for t in ("CARTAO", "CARTOES")):
        return "TAXA_CARTAO"
    if any(t in d for t in ("PARCEIRO", "PROFISSIONAIS DA SAUDE")):
        return "MARKETING_PARCEIROS"
    if any(t in d for t in ("FRETE", "POSTA", "CORREIO", "EXPRESSO", "MOTOBOY", "LOGIST")):
        return "FRETE_POSTAIS"
    return "OUTROS_VARIAVEIS"


def _tabela_existe_ro(conn: sqlite3.Connection, nome: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (nome,),
        ).fetchone()
        is not None
    )


def _carregar_fcerta_meses_ro(
    conn: sqlite3.Connection,
    meses_ym: List[str],
) -> Dict[str, Dict[str, float]]:
    if not meses_ym or not _tabela_existe_ro(conn, "resultados_consolidados"):
        return {}
    datas = [
        str(r[0])
        for r in conn.execute(
            'SELECT DISTINCT "Data Fim" FROM resultados_consolidados WHERE "Data Fim" IS NOT NULL'
        ).fetchall()
        if r[0]
    ]

    def _parse_br(d_br: str) -> Tuple[int, int, int]:
        p = d_br.split("/")
        return (int(p[2]), int(p[1]), int(p[0])) if len(p) == 3 else (0, 0, 0)

    alvo_set = set(meses_ym)
    ultimo_corte: Dict[str, str] = {}
    for d_br in datas:
        y, m, _ = _parse_br(d_br)
        if y <= 0:
            continue
        ym = f"{y:04d}-{m:02d}"
        if ym not in alvo_set:
            continue
        if ym not in ultimo_corte or _parse_br(d_br) > _parse_br(ultimo_corte[ym]):
            ultimo_corte[ym] = d_br

    out: Dict[str, Dict[str, float]] = {}
    for ym, data_corte in ultimo_corte.items():
        row = conn.execute(
            """
            SELECT
                ROUND(SUM("Venda Total"), 2),
                ROUND(SUM("CMV Requisicao Final"), 2),
                ROUND(SUM("CMV Revenda"), 2)
            FROM resultados_consolidados
            WHERE "Data Fim" = ?
            """,
            (data_corte,),
        ).fetchone()
        if row and any(x is not None for x in row):
            out[ym] = {
                "faturamento": float(row[0] or 0.0),
                "cmv_req": float(row[1] or 0.0),
                "cmv_rev": float(row[2] or 0.0),
            }
    return out


def baseline_trimestre_dre_gerencial(
    db_path: Path | str | None = None,
    *,
    visao: str = "GERENCIAL",
    n_meses: int = 3,
) -> Dict[str, Any]:
    """Carrega médias reais dos últimos `n_meses` fechados `fonte_tipo='XLSX'` (100% ?mode=ro).

    Ignora `PDF_PRELIMINAR` para preservar precisão de centavos nas alíquotas-base e cruza
    fator `ROB / FCerta` e `CSP / CMV FCerta` estritamente sobre os mesmos meses.
    """
    caminho = Path(db_path) if db_path is not None else obter_caminho_db(PATHS["PROCESSED"])
    vazio: Dict[str, Any] = {"disponivel": False, "motivo": "Base DRE indisponível.", "meses": []}
    if not caminho.exists():
        return vazio

    k_req = max(1, int(n_meses))
    conn = conectar_sqlite(caminho, readonly=True)
    try:
        if not _tabela_existe_ro(conn, "dre_contabil_mensal") or not _tabela_existe_ro(conn, "dre_contabil_linhas"):
            return {**vazio, "motivo": "Tabelas dre_contabil_* não encontradas."}

        rows_m = conn.execute(
            """
            SELECT ano_mes, rob, deducoes, receita_liquida, cmv_csp,
                   despesas_variaveis, margem_contribuicao, despesas_fixas,
                   ebitda, resultado_financeiro, depreciacao, irpj_csll,
                   resultado_liquido
            FROM dre_contabil_mensal
            WHERE visao = ? AND fonte_tipo = 'XLSX' AND despesas_variaveis IS NOT NULL
            ORDER BY ano_mes DESC
            LIMIT ?
            """,
            (visao, k_req),
        ).fetchall()
        if not rows_m:
            return {**vazio, "motivo": "Nenhum mês XLSX com estrutura Fixo/Variável encontrado."}

        rows_m = list(reversed(rows_m))
        meses_ym = [str(r[0]) for r in rows_m]
        ph = ", ".join("?" for _ in meses_ym)

        linhas_analiticas = conn.execute(
            f"""
            SELECT ano_mes, codigo_conta, descricao, grupo, subgrupo, fixo_variavel, valor
            FROM dre_contabil_linhas
            WHERE visao = ? AND tipo_linha = 'ANALITICA' AND ano_mes IN ({ph})
            UNION ALL
            SELECT s.ano_mes, s.codigo_conta, s.descricao, s.grupo, s.subgrupo, s.fixo_variavel, s.valor
            FROM dre_contabil_linhas s
            WHERE s.visao = ? AND s.tipo_linha = 'SUBGRUPO' AND ABS(s.valor) > 0.005
              AND s.ano_mes IN ({ph})
              AND NOT EXISTS (
                  SELECT 1 FROM dre_contabil_linhas a
                  WHERE a.visao = s.visao AND a.ano_mes = s.ano_mes
                    AND a.tipo_linha = 'ANALITICA'
                    AND COALESCE(a.grupo, '') = COALESCE(s.grupo, '')
                    AND COALESCE(a.subgrupo, '') = COALESCE(s.subgrupo, '')
              )
            """,
            (visao, *meses_ym, visao, *meses_ym),
        ).fetchall()

        fcerta_map = _carregar_fcerta_meses_ro(conn, meses_ym)
    finally:
        conn.close()

    k = float(len(rows_m))
    rob_tri = sum(float(r[1] or 0.0) for r in rows_m)
    ded_tri = sum(float(r[2] or 0.0) for r in rows_m)
    rl_tri = sum(float(r[3] or 0.0) for r in rows_m)
    cmv_csp_tri = sum(float(r[4] or 0.0) for r in rows_m)
    dvar_tri = sum(float(r[5] or 0.0) for r in rows_m)
    mc_tri = sum(float(r[6] or 0.0) for r in rows_m)
    dfix_tri = sum(float(r[7] or 0.0) for r in rows_m)
    ebitda_tri = sum(float(r[8] or 0.0) for r in rows_m)
    res_fin_tri = sum(float(r[9] or 0.0) for r in rows_m)
    depr_tri = sum(float(r[10] or 0.0) for r in rows_m)
    ir_tri = sum(float(r[11] or 0.0) for r in rows_m)
    res_liq_tri = sum(float(r[12] or 0.0) for r in rows_m)

    # Abertura exclusivamente de linhas ANALITICA (zero dupla contagem com SUBGRUPO)
    var_ex_mat_tri: Dict[str, float] = {k_g: 0.0 for k_g, _ in GRUPOS_VARIAVEIS_DRE_FORECAST}
    fixos_tri: Dict[str, float] = {k_f: 0.0 for k_f, _ in GRUPOS_FIXOS_DRE_FORECAST}
    csp_mat_by_ym: Dict[str, float] = {ym: 0.0 for ym in meses_ym}
    cmv_ind_by_ym: Dict[str, float] = {ym: 0.0 for ym in meses_ym}
    rec_fin_tri = 0.0
    juros_ant_tri = 0.0
    desp_fin_tri = 0.0

    for _ym, cod, desc, grp, sub, fv, val in linhas_analiticas:
        ym_str = str(_ym or "").strip()
        c_str = str(cod or "").strip()
        g_str = str(grp or "").strip()
        s_str = str(sub or "").strip()
        v = float(val or 0.0)

        if fv == "VARIAVEL" and s_str == "CSP - MATERIAIS":
            csp_mat_by_ym[ym_str] = csp_mat_by_ym.get(ym_str, 0.0) + v
        elif fv == "VARIAVEL" and s_str == "CMV - MATERIAIS":
            cmv_ind_by_ym[ym_str] = cmv_ind_by_ym.get(ym_str, 0.0) + v
        elif fv == "VARIAVEL" and s_str not in ("CMV - MATERIAIS", "CSP - MATERIAIS"):
            bucket = _classificar_variavel_dre(c_str, str(desc or ""))
            var_ex_mat_tri[bucket] += v
        elif fv == "FIXO":
            f_bucket = s_str if s_str in _FIXOS_SUBGRUPOS_SET else "DESPESAS TRIBUTARIAS"
            fixos_tri[f_bucket] += v
        elif g_str == "RESULTADO FINANCEIRO":
            if c_str.startswith("4.01.05"):
                rec_fin_tri += v
            elif c_str == "4.03.04.009":
                juros_ant_tri += v
            else:
                desp_fin_tri += v

    csp_mat_tri = sum(csp_mat_by_ym.values())
    cmv_ind_tri = sum(cmv_ind_by_ym.values())

    # Fatores FCerta estritamente sobre os mesmos meses
    meses_com_fc = [ym for ym in meses_ym if ym in fcerta_map and fcerta_map[ym]["faturamento"] > 0]
    meses_com_fc_set = set(meses_com_fc)
    fat_fc_tri = sum(fcerta_map[ym]["faturamento"] for ym in meses_com_fc)
    cmv_req_fc_tri = sum(fcerta_map[ym]["cmv_req"] for ym in meses_com_fc)
    cmv_rev_fc_tri = sum(fcerta_map[ym]["cmv_rev"] for ym in meses_com_fc)
    cmv_tot_fc_tri = cmv_req_fc_tri + cmv_rev_fc_tri

    if meses_com_fc and fat_fc_tri > 0:
        rob_com_fc = sum(float(r[1] or 0.0) for r in rows_m if str(r[0]) in meses_com_fc_set)
        csp_mat_com_fc = sum(csp_mat_by_ym.get(ym, 0.0) for ym in meses_com_fc)
        cmv_ind_com_fc = sum(cmv_ind_by_ym.get(ym, 0.0) for ym in meses_com_fc)
        fator_rob_fcerta = round(rob_com_fc / fat_fc_tri, 6)
        cmv_req_fc_media = _r2(cmv_req_fc_tri / len(meses_com_fc))
        cmv_rev_fc_media = _r2(cmv_rev_fc_tri / len(meses_com_fc))
        cmv_tot_fc_media = _r2(cmv_tot_fc_tri / len(meses_com_fc))
        fat_fc_media = _r2(fat_fc_tri / len(meses_com_fc))
        diff_pct_recebimento: Optional[float] = round(((rob_com_fc / fat_fc_tri) - 1.0) * 100.0, 2)
        diff_pct_cmv_manipulacao: Optional[float] = (
            round(((abs(csp_mat_com_fc) / cmv_req_fc_tri) - 1.0) * 100.0, 2)
            if cmv_req_fc_tri > 0
            else None
        )
        diff_pct_cmv_revenda: Optional[float] = (
            round(((abs(cmv_ind_com_fc) / cmv_rev_fc_tri) - 1.0) * 100.0, 2)
            if cmv_rev_fc_tri > 0
            else None
        )
    else:
        fator_rob_fcerta = 1.0
        cmv_req_fc_media = 0.0
        cmv_rev_fc_media = 0.0
        cmv_tot_fc_media = 0.0
        fat_fc_media = 0.0
        diff_pct_recebimento = None
        diff_pct_cmv_manipulacao = None
        diff_pct_cmv_revenda = None

    cmv_csp_com_fc = (
        abs(sum(float(r[4] or 0.0) for r in rows_m if str(r[0]) in meses_com_fc_set))
        if meses_com_fc
        else abs(cmv_csp_tri)
    )
    fator_csp_cmv_fcerta = round(cmv_csp_com_fc / cmv_tot_fc_tri, 6) if cmv_tot_fc_tri > 0 else 1.0

    rob_media = _r2(rob_tri / k)
    pct_ded_rob = round((abs(ded_tri) / rob_tri) * 100.0, 4) if rob_tri > 0 else 0.0
    var_ex_mat_medias = {kg: _r2(val / k) for kg, val in var_ex_mat_tri.items()}
    pct_var_ex_mat_rob = {
        kg: round(((-val) / rob_tri) * 100.0, 4) if rob_tri > 0 else 0.0
        for kg, val in var_ex_mat_tri.items()
    }
    pct_var_ex_mat_total_rob = (
        round(((-sum(var_ex_mat_tri.values())) / rob_tri) * 100.0, 4) if rob_tri > 0 else 0.0
    )
    pct_cmv_fcerta_rob = (
        round((cmv_tot_fc_media / rob_media) * 100.0, 4) if rob_media > 0 and cmv_tot_fc_media > 0 else 0.0
    )
    pct_juros_ant_rob = round(((-juros_ant_tri) / rob_tri) * 100.0, 4) if rob_tri > 0 else 0.0
    fixos_medias = {kf: _r2(val / k) for kf, val in fixos_tri.items()}
    fixos_abs_medias = {kf: _r2(abs(val / k)) for kf, val in fixos_tri.items()}

    meses_mm_aaaa = [f"{ym[5:7]}/{ym[:4]}" for ym in meses_ym]
    periodo_label = f"{meses_mm_aaaa[0]}–{meses_mm_aaaa[-1]}" if len(meses_mm_aaaa) > 1 else meses_mm_aaaa[0]

    return {
        "disponivel": True,
        "visao": visao,
        "meses": meses_ym,
        "meses_mm_aaaa": meses_mm_aaaa,
        "periodo_label": periodo_label,
        "qtd_meses": len(rows_m),
        "rob_media": rob_media,
        "deducoes_media": _r2(ded_tri / k),
        "rl_media": _r2(rl_tri / k),
        "cmv_csp_contabil_media": _r2(cmv_csp_tri / k),
        "var_ex_mat_medias": var_ex_mat_medias,
        "var_ex_mat_total_media": _r2(sum(var_ex_mat_tri.values()) / k),
        "despesas_variaveis_total_media": _r2(dvar_tri / k),
        "mc_media": _r2(mc_tri / k),
        "mc_pct_rob_3m": round((mc_tri / rob_tri) * 100.0, 2) if rob_tri > 0 else 0.0,
        "mc_pct_rl_3m": round((mc_tri / rl_tri) * 100.0, 2) if rl_tri > 0 else 0.0,
        "fixos_medias": fixos_medias,
        "fixos_abs_medias": fixos_abs_medias,
        "despesas_fixas_total_media": _r2(dfix_tri / k),
        "ebitda_media": _r2(ebitda_tri / k),
        "depreciacao_media": _r2(depr_tri / k),
        "receitas_financeiras_media": _r2(rec_fin_tri / k),
        "despesas_financeiras_media": _r2(desp_fin_tri / k),
        "juros_antecipacao_media": _r2(juros_ant_tri / k),
        "resultado_financeiro_media": _r2(res_fin_tri / k),
        "irpj_csll_media": _r2(ir_tri / k),
        "resultado_liquido_media": _r2(res_liq_tri / k),
        "pct_deducoes_rob": pct_ded_rob,
        "pct_variaveis_ex_mat_rob": pct_var_ex_mat_rob,
        "pct_variaveis_ex_mat_total_rob": pct_var_ex_mat_total_rob,
        "pct_juros_antecipacao_rob": pct_juros_ant_rob,
        "faturamento_fcerta_tri": _r2(fat_fc_tri),
        "faturamento_fcerta_media": fat_fc_media,
        "cmv_req_fcerta_media": cmv_req_fc_media,
        "cmv_rev_fcerta_media": cmv_rev_fc_media,
        "cmv_total_fcerta_media": cmv_tot_fc_media,
        "pct_cmv_fcerta_rob": pct_cmv_fcerta_rob,
        "fator_rob_fcerta": fator_rob_fcerta,
        "fator_csp_cmv_fcerta": fator_csp_cmv_fcerta,
        # 3 parâmetros explícitos do último trimestre (DRE Gerencial × FCerta nos mesmos meses)
        "recebimento_total_trimestre": _r2(rob_tri),
        "recebimento_total_media": rob_media,
        "fc_recebimento_total_trimestre": _r2(fat_fc_tri),
        "diff_pct_recebimento": diff_pct_recebimento,
        "csp_manipulacao_trimestre": _r2(abs(csp_mat_tri)),
        "csp_manipulacao_media": _r2(abs(csp_mat_tri) / k),
        "cmv_manipulacao_fc_trimestre": _r2(cmv_req_fc_tri),
        "diff_pct_cmv_manipulacao": diff_pct_cmv_manipulacao,
        "cmv_industrializado_trimestre": _r2(abs(cmv_ind_tri)),
        "cmv_industrializado_media": _r2(abs(cmv_ind_tri) / k),
        "cmv_revenda_fc_trimestre": _r2(cmv_rev_fc_tri),
        "diff_pct_cmv_revenda": diff_pct_cmv_revenda,
        "qtd_meses_fc": len(meses_com_fc),
    }


def _var_pct_seguro(atual: float, base: float) -> Optional[float]:
    if abs(base) < 1e-9:
        return None
    return round(((atual - base) / abs(base)) * 100.0, 2)


def _av_pct_seguro(val: float, rob: float) -> float:
    if abs(rob) < 1e-9:
        return 0.0
    return round((val / rob) * 100.0, 2)


def projetar_dre_forecast(
    *,
    baseline: Dict[str, Any],
    faturamento_atual: float,
    cmv_req_atual: float,
    cmv_rev_atual: float,
    du_decorridos: float,
    du_mes_total: float,
    aplicar_fator_rob_fcerta: bool = True,
    ajuste_receita_r: float = 0.0,
    ajuste_fixo_r: float = 0.0,
    ajustar_cmv_pelo_csp: bool = False,
    aliquota_ir_csll_pct: float = DEFAULT_ALIQUOTA_IR_CSLL_LUCRO_REAL,
    modo_ir: str = "LUCRO_REAL",
    meta_margem_liquida_pct: float = DEFAULT_META_MARGEM_LIQUIDA,
    pct_deducoes_override: Optional[float] = None,
    pct_var_ex_mat_override: Optional[Dict[str, float]] = None,
    fixos_abs_override: Optional[Dict[str, float]] = None,
    depreciacao_abs_override: Optional[float] = None,
    receitas_fin_override: Optional[float] = None,
    despesas_fin_abs_override: Optional[float] = None,
    pct_juros_ant_override: Optional[float] = None,
) -> Dict[str, Any]:
    """Projeta DRE mensal completa calibrada com DRE Gerencial, CMV FCerta e Lucro Real."""
    du_dec = float(du_decorridos)
    du_tot = max(float(du_mes_total), 0.1)
    fator_du = (du_tot / du_dec) if du_dec > 0 else 0.0

    fator_rob = float(baseline.get("fator_rob_fcerta") or 1.0) if aplicar_fator_rob_fcerta else 1.0
    rob_fc = _r2((float(faturamento_atual) * fator_du * fator_rob) + float(ajuste_receita_r))

    pct_ded = float(
        baseline.get("pct_deducoes_rob", 0.0) if pct_deducoes_override is None else pct_deducoes_override
    )
    deducoes_fc = _r2(-(rob_fc * (pct_ded / 100.0)))
    rl_fc = _r2(rob_fc + deducoes_fc)

    # CMV FCerta é o padrão operacional; toggle opcional aplica fator CSP/CMV
    fator_cmv = float(baseline.get("fator_csp_cmv_fcerta") or 1.0) if ajustar_cmv_pelo_csp else 1.0
    cmv_req_fc = _r2(-(float(cmv_req_atual) * fator_du * fator_cmv))
    cmv_rev_fc = _r2(-(float(cmv_rev_atual) * fator_du * fator_cmv))
    cmv_total_fc = _r2(cmv_req_fc + cmv_rev_fc)

    # Variáveis ex-materiais (% sobre ROB)
    pct_vars_base = baseline.get("pct_variaveis_ex_mat_rob") or {}
    vars_fc: Dict[str, float] = {}
    for kg, _lbl in GRUPOS_VARIAVEIS_DRE_FORECAST:
        if pct_var_ex_mat_override is not None and kg in pct_var_ex_mat_override:
            p_var = float(pct_var_ex_mat_override[kg])
        else:
            p_var = float(pct_vars_base.get(kg, 0.0))
        vars_fc[kg] = _r2(-(rob_fc * (p_var / 100.0)))

    var_ex_mat_total_fc = _r2(sum(vars_fc.values()))
    gasto_variavel_total_fc = _r2(cmv_total_fc + var_ex_mat_total_fc)
    mc_fc = _r2(rl_fc + gasto_variavel_total_fc)

    # Fixos reais (ajuste explícito separado)
    fixos_base_abs = baseline.get("fixos_abs_medias") or {}
    fixos_fc: Dict[str, float] = {}
    for kf, _lbl in GRUPOS_FIXOS_DRE_FORECAST:
        v_abs = (
            abs(float(fixos_abs_override[kf]))
            if (fixos_abs_override is not None and kf in fixos_abs_override)
            else abs(float(fixos_base_abs.get(kf, 0.0)))
        )
        fixos_fc[kf] = _r2(-v_abs)
    aj_fixo_signed = _r2(-float(ajuste_fixo_r)) if abs(float(ajuste_fixo_r)) > 1e-9 else 0.0
    gasto_fixo_total_fc = _r2(sum(fixos_fc.values()) + aj_fixo_signed)

    ebitda_fc = _r2(mc_fc + gasto_fixo_total_fc)

    depr_abs = (
        abs(float(depreciacao_abs_override))
        if depreciacao_abs_override is not None
        else abs(float(baseline.get("depreciacao_media") or 0.0))
    )
    depreciacao_fc = _r2(-depr_abs)

    rec_fin_fc = _r2(
        float(receitas_fin_override)
        if receitas_fin_override is not None
        else float(baseline.get("receitas_financeiras_media") or 0.0)
    )
    desp_fin_abs = (
        abs(float(despesas_fin_abs_override))
        if despesas_fin_abs_override is not None
        else abs(float(baseline.get("despesas_financeiras_media") or 0.0))
    )
    desp_fin_fc = _r2(-desp_fin_abs)

    pct_juros = float(
        baseline.get("pct_juros_antecipacao_rob", 0.0)
        if pct_juros_ant_override is None
        else pct_juros_ant_override
    )
    juros_ant_fc = _r2(-(rob_fc * (pct_juros / 100.0)))
    res_fin_fc = _r2(rec_fin_fc + desp_fin_fc + juros_ant_fc)

    lair_fc = _r2(ebitda_fc + depreciacao_fc + res_fin_fc)
    aliq = max(0.0, float(aliquota_ir_csll_pct))
    if modo_ir == "LUCRO_REAL":
        ir_csll_fc = _r2(-(max(0.0, lair_fc) * (aliq / 100.0)))
    else:
        ir_csll_fc = _r2(-(max(0.0, rob_fc) * (aliq / 100.0)))

    lucro_liquido_fc = _r2(lair_fc + ir_csll_fc)

    mc_pct_rob = _av_pct_seguro(mc_fc, rob_fc)
    mc_pct_rl = _av_pct_seguro(mc_fc, rl_fc)
    ebitda_pct_rob = _av_pct_seguro(ebitda_fc, rob_fc)
    ebitda_pct_rl = _av_pct_seguro(ebitda_fc, rl_fc)
    ml_rob_pct = _av_pct_seguro(lucro_liquido_fc, rob_fc)
    ml_rl_pct = _av_pct_seguro(lucro_liquido_fc, rl_fc)

    markup_fc = round(rob_fc / abs(cmv_total_fc), 2) if abs(cmv_total_fc) > 1e-9 else 0.0
    rob_3m = float(baseline.get("rob_media") or 0.0)
    cmv_3m_abs = (
        abs(float(baseline.get("cmv_csp_contabil_media") or 0.0))
        if ajustar_cmv_pelo_csp
        else abs(float(baseline.get("cmv_total_fcerta_media") or 0.0))
    )
    markup_3m = round(rob_3m / cmv_3m_abs, 2) if cmv_3m_abs > 1e-9 else 0.0
    meta_atingida_pct = (
        round((ml_rob_pct / float(meta_margem_liquida_pct)) * 100.0, 1)
        if float(meta_margem_liquida_pct) > 1e-9
        else 0.0
    )

    # Monta demonstrativo hierárquico comparando Média Real 3M x Forecast Mês Atual
    ded_3m = float(baseline.get("deducoes_media") or 0.0)
    rl_3m = float(baseline.get("rl_media") or 0.0)
    cmv_3m_val = (
        float(baseline.get("cmv_csp_contabil_media") or 0.0)
        if ajustar_cmv_pelo_csp
        else -abs(float(baseline.get("cmv_total_fcerta_media") or 0.0))
    )
    vars_3m_map = baseline.get("var_ex_mat_medias") or {}
    gvar_3m = float(baseline.get("despesas_variaveis_total_media") or 0.0) if ajustar_cmv_pelo_csp else _r2(cmv_3m_val + sum(float(vars_3m_map.get(kg, 0.0)) for kg, _ in GRUPOS_VARIAVEIS_DRE_FORECAST))
    mc_3m = float(baseline.get("mc_media") or 0.0) if ajustar_cmv_pelo_csp else _r2(rl_3m + gvar_3m)
    fixos_3m_map = baseline.get("fixos_medias") or {}
    gfix_3m = float(baseline.get("despesas_fixas_total_media") or 0.0)
    ebitda_3m = float(baseline.get("ebitda_media") or 0.0) if ajustar_cmv_pelo_csp else _r2(mc_3m + gfix_3m)
    depr_3m = float(baseline.get("depreciacao_media") or 0.0)
    rfin_3m = float(baseline.get("receitas_financeiras_media") or 0.0)
    dfin_3m = float(baseline.get("despesas_financeiras_media") or 0.0)
    jant_3m = float(baseline.get("juros_antecipacao_media") or 0.0)
    res_fin_3m = float(baseline.get("resultado_financeiro_media") or 0.0)
    lair_3m = _r2(ebitda_3m + depr_3m + res_fin_3m)
    ir_3m = float(baseline.get("irpj_csll_media") or 0.0)
    ll_3m = _r2(lair_3m + ir_3m) if not ajustar_cmv_pelo_csp else float(baseline.get("resultado_liquido_media") or 0.0)

    def _ln(conta: str, nivel: int, tipo: str, m3: float, fc: float) -> Dict[str, Any]:
        return {
            "conta": conta,
            "nivel": nivel,
            "tipo_linha": tipo,
            "media_3m": _r2(m3),
            "av_3m_pct": _av_pct_seguro(m3, rob_3m),
            "forecast": _r2(fc),
            "av_fc_pct": _av_pct_seguro(fc, rob_fc),
            "diferenca": _r2(fc - m3),
            "var_pct": _var_pct_seguro(fc, m3),
        }

    linhas_tabela: List[Dict[str, Any]] = [
        _ln("Receita Operacional Bruta (ROB)", 0, "TOTAL", rob_3m, rob_fc),
        _ln("Deduções / Impostos sobre Venda", 1, "SUBTOTAL", ded_3m, deducoes_fc),
        _ln("Receita Líquida", 0, "TOTAL", rl_3m, rl_fc),
        _ln("Custos e Despesas Variáveis", 1, "SUBTOTAL", gvar_3m, gasto_variavel_total_fc),
        _ln(
            "CMV / CSP — Materiais (CSP Contábil)" if ajustar_cmv_pelo_csp else "CMV — Materiais (FCerta padrão)",
            2,
            "SUBGRUPO",
            cmv_3m_val,
            cmv_total_fc,
        ),
    ]
    for kg, label in GRUPOS_VARIAVEIS_DRE_FORECAST:
        m3_v = float(vars_3m_map.get(kg, 0.0))
        fc_v = float(vars_fc.get(kg, 0.0))
        if abs(m3_v) > 0.005 or abs(fc_v) > 0.005:
            linhas_tabela.append(_ln(label, 3, "ANALITICA", m3_v, fc_v))
    linhas_tabela.append(_ln("Margem de Contribuição", 0, "TOTAL", mc_3m, mc_fc))
    linhas_tabela.append(_ln("Custos e Despesas Fixos", 1, "SUBTOTAL", gfix_3m, gasto_fixo_total_fc))
    for kf, label in GRUPOS_FIXOS_DRE_FORECAST:
        linhas_tabela.append(_ln(label, 3, "ANALITICA", float(fixos_3m_map.get(kf, 0.0)), float(fixos_fc.get(kf, 0.0))))
    if abs(aj_fixo_signed) > 0.005:
        linhas_tabela.append(_ln("Ajuste Explícito de Cenário (Fixo)", 3, "ANALITICA", 0.0, aj_fixo_signed))
    linhas_tabela.extend([
        _ln("EBITDA", 0, "TOTAL", ebitda_3m, ebitda_fc),
        _ln("Depreciação / Amortização", 1, "SUBTOTAL", depr_3m, depreciacao_fc),
        _ln("Receitas Financeiras (líq. PIS/COFINS)", 3, "ANALITICA", rfin_3m, rec_fin_fc),
        _ln("Despesas Financeiras (Empréstimos / Outras)", 3, "ANALITICA", dfin_3m, desp_fin_fc),
        _ln("Juros de Antecipação de Recebíveis", 3, "ANALITICA", jant_3m, juros_ant_fc),
        _ln("Resultado Financeiro Líquido", 1, "SUBTOTAL", res_fin_3m, res_fin_fc),
        _ln("Lucro Antes do IRPJ/CSLL (LAIR)", 1, "SUBTOTAL", lair_3m, lair_fc),
        _ln(f"IRPJ / CSLL ({'Lucro Real ' + f'{aliq:.1f}%'.replace('.', ',') if modo_ir == 'LUCRO_REAL' else '% ROB'})", 1, "SUBTOTAL", ir_3m, ir_csll_fc),
        _ln("Lucro Líquido", 0, "TOTAL", ll_3m, lucro_liquido_fc),
    ])

    gasto_variavel_com_ded_fc = _r2(deducoes_fc + gasto_variavel_total_fc)
    gasto_variavel_com_ded_3m = _r2(ded_3m + gvar_3m)
    pos_ebitda_fc = _r2(depreciacao_fc + res_fin_fc + ir_csll_fc)
    pos_ebitda_3m = _r2(depr_3m + res_fin_3m + ir_3m)

    av_3m = {
        "gasto_variavel": _av_pct_seguro(gasto_variavel_com_ded_3m, rob_3m),
        "margem_contribuicao": _av_pct_seguro(mc_3m, rob_3m),
        "gasto_fixo": _av_pct_seguro(gfix_3m, rob_3m),
        "ebitda": _av_pct_seguro(ebitda_3m, rob_3m),
        "lucro_liquido": _av_pct_seguro(ll_3m, rob_3m),
    }
    av_fc = {
        "gasto_variavel": _av_pct_seguro(gasto_variavel_com_ded_fc, rob_fc),
        "margem_contribuicao": mc_pct_rob,
        "gasto_fixo": _av_pct_seguro(gasto_fixo_total_fc, rob_fc),
        "ebitda": ebitda_pct_rob,
        "lucro_liquido": ml_rob_pct,
    }
    delta_pp = {
        k_pp: round(av_fc[k_pp] - av_3m[k_pp], 2)
        for k_pp in ("gasto_variavel", "margem_contribuicao", "gasto_fixo", "ebitda", "lucro_liquido")
    }
    meta_ll_valor = _r2(rob_fc * (float(meta_margem_liquida_pct) / 100.0))
    gap_meta_ll_valor = _r2(meta_ll_valor - lucro_liquido_fc)

    return {
        "rob_fc": rob_fc,
        "rob_3m": _r2(rob_3m),
        "deducoes_fc": deducoes_fc,
        "rl_fc": rl_fc,
        "cmv_req_fc": cmv_req_fc,
        "cmv_rev_fc": cmv_rev_fc,
        "cmv_total_fc": cmv_total_fc,
        "variaveis_ex_mat_fc": vars_fc,
        "gasto_variavel_total_fc": gasto_variavel_total_fc,
        "gasto_variavel_com_deducoes_fc": gasto_variavel_com_ded_fc,
        "gasto_variavel_com_deducoes_3m": gasto_variavel_com_ded_3m,
        "mc_fc": mc_fc,
        "mc_3m": _r2(mc_3m),
        "mc_pct_rob": mc_pct_rob,
        "mc_pct_rl": mc_pct_rl,
        "fixos_fc": fixos_fc,
        "gasto_fixo_total_fc": gasto_fixo_total_fc,
        "gasto_fixo_total_3m": _r2(gfix_3m),
        "ebitda_fc": ebitda_fc,
        "ebitda_3m": _r2(ebitda_3m),
        "ebitda_pct_rob": ebitda_pct_rob,
        "ebitda_pct_rl": ebitda_pct_rl,
        "depreciacao_fc": depreciacao_fc,
        "receitas_fin_fc": rec_fin_fc,
        "despesas_fin_fc": desp_fin_fc,
        "juros_antecipacao_fc": juros_ant_fc,
        "resultado_financeiro_fc": res_fin_fc,
        "pos_ebitda_fc": pos_ebitda_fc,
        "pos_ebitda_3m": pos_ebitda_3m,
        "lair_fc": lair_fc,
        "ir_csll_fc": ir_csll_fc,
        "lucro_liquido_fc": lucro_liquido_fc,
        "ll_3m": _r2(ll_3m),
        "margem_liquida_rob_pct": ml_rob_pct,
        "margem_liquida_rl_pct": ml_rl_pct,
        "markup_geral_fc": markup_fc,
        "markup_geral_atual": markup_fc,
        "markup_geral_3m": markup_3m,
        "meta_margem_liquida_pct": float(meta_margem_liquida_pct),
        "meta_ll_valor": meta_ll_valor,
        "gap_meta_ll_valor": gap_meta_ll_valor,
        "meta_atingida_pct": meta_atingida_pct,
        "av_3m": av_3m,
        "av_fc": av_fc,
        "delta_pp": delta_pp,
        "cmv_fonte": "CSP_CONTABIL" if ajustar_cmv_pelo_csp else "FCERTA",
        "linhas_tabela": linhas_tabela,
    }


def calcular_ponto_equilibrio(
    *,
    mc_pct_rob: float,
    gasto_fixo: float,
    depreciacao: float,
    resultado_financeiro_liquido: float,
    aliquota_ir_csll_pct: float = DEFAULT_ALIQUOTA_IR_CSLL_LUCRO_REAL,
    dias_uteis_mes: float = 21.8,
    receita_projetada: float = 0.0,
    meta_custom_pct: float = DEFAULT_META_MARGEM_LIQUIDA,
    metas_padrao: Tuple[float, ...] = (5.0, 10.0, 15.0),
) -> Dict[str, Any]:
    """Calcula PE Operacional (EBITDA=0), PE Contábil (LL=0) e metas com gross-up Lucro Real."""
    mc_frac = float(mc_pct_rob) / 100.0
    du = max(float(dias_uteis_mes), 0.1)
    fixo_abs = abs(float(gasto_fixo))
    depr_abs = abs(float(depreciacao))
    # resultado_financeiro_liquido negativo = despesa financeira líquida -> aumenta a carga fixa pós-EBITDA
    carga_pos_ebitda = depr_abs - float(resultado_financeiro_liquido)
    base_contabil = max(0.0, fixo_abs + carga_pos_ebitda)
    rec_proj = float(receita_projetada)

    if mc_frac <= 1e-9:
        return {
            "viavel": False,
            "pe_ebitda_mes": None,
            "pe_ebitda_du": None,
            "pe_lucro_mes": None,
            "pe_lucro_du": None,
            "folga_ebitda_r": None,
            "margem_seguranca_ebitda_pct": None,
            "folga_lucro_r": None,
            "margem_seguranca_lucro_pct": None,
            "status_ritmo": "INVIAVEL",
            "degraus": [],
        }

    pe_ebitda_mes = _r2(fixo_abs / mc_frac)
    pe_ebitda_du = _r2(pe_ebitda_mes / du)
    pe_lucro_mes = _r2(base_contabil / mc_frac)
    pe_lucro_du = _r2(pe_lucro_mes / du)

    folga_eb = _r2(rec_proj - pe_ebitda_mes)
    ms_eb_pct = round((folga_eb / rec_proj) * 100.0, 2) if rec_proj > 1e-9 else None
    folga_ll = _r2(rec_proj - pe_lucro_mes)
    ms_ll_pct = round((folga_ll / rec_proj) * 100.0, 2) if rec_proj > 1e-9 else None

    if folga_ll >= 0:
        status_ritmo = "ACIMA_PE_LUCRO"
    elif folga_eb >= 0:
        status_ritmo = "ENTRE_PE_EBITDA_E_LUCRO"
    else:
        status_ritmo = "ABAIXO_PE_EBITDA"

    ir_frac = min(max(float(aliquota_ir_csll_pct) / 100.0, 0.0), 0.99)
    degraus: List[Dict[str, Any]] = [
        {
            "codigo": "PE_EBITDA",
            "cenario": "PE EBITDA = 0",
            "meta_pct": 0.0,
            "viavel": True,
            "receita_necessaria": pe_ebitda_mes,
            "receita_du": pe_ebitda_du,
            "delta_vs_forecast_r": _r2(pe_ebitda_mes - rec_proj),
            "delta_vs_forecast_pct": _var_pct_seguro(pe_ebitda_mes, rec_proj),
            "lucro_liquido_alvo": _r2(-carga_pos_ebitda),
        },
        {
            "codigo": "PE_LUCRO",
            "cenario": "PE Lucro Líq. = 0",
            "meta_pct": 0.0,
            "viavel": True,
            "receita_necessaria": pe_lucro_mes,
            "receita_du": pe_lucro_du,
            "delta_vs_forecast_r": _r2(pe_lucro_mes - rec_proj),
            "delta_vs_forecast_pct": _var_pct_seguro(pe_lucro_mes, rec_proj),
            "lucro_liquido_alvo": 0.0,
        },
    ]

    metas_ordenadas = sorted({round(float(m), 2) for m in (*metas_padrao, meta_custom_pct) if float(m) > 0})
    meta_custom_r = round(float(meta_custom_pct), 2)
    for m_pct in metas_ordenadas:
        label_m = f"{m_pct:.1f}%".replace(".", ",")
        eh_custom = abs(m_pct - meta_custom_r) < 1e-6
        nome = f"Meta {label_m} (alvo)" if eh_custom else f"Meta {label_m}"
        meta_lair_frac = (m_pct / 100.0) / (1.0 - ir_frac)
        denom = mc_frac - meta_lair_frac
        if denom <= 1e-9:
            degraus.append({
                "codigo": f"META_{m_pct:.1f}",
                "cenario": nome,
                "meta_pct": m_pct,
                "viavel": False,
                "receita_necessaria": None,
                "receita_du": None,
                "delta_vs_forecast_r": None,
                "delta_vs_forecast_pct": None,
                "lucro_liquido_alvo": None,
            })
            continue
        rec_nec = _r2(base_contabil / denom)
        degraus.append({
            "codigo": f"META_{m_pct:.1f}",
            "cenario": nome,
            "meta_pct": m_pct,
            "viavel": True,
            "receita_necessaria": rec_nec,
            "receita_du": _r2(rec_nec / du),
            "delta_vs_forecast_r": _r2(rec_nec - rec_proj),
            "delta_vs_forecast_pct": _var_pct_seguro(rec_nec, rec_proj),
            "lucro_liquido_alvo": _r2(rec_nec * (m_pct / 100.0)),
        })

    return {
        "viavel": True,
        "pe_ebitda_mes": pe_ebitda_mes,
        "pe_ebitda_du": pe_ebitda_du,
        "pe_lucro_mes": pe_lucro_mes,
        "pe_lucro_du": pe_lucro_du,
        "folga_ebitda_r": folga_eb,
        "margem_seguranca_ebitda_pct": ms_eb_pct,
        "folga_lucro_r": folga_ll,
        "margem_seguranca_lucro_pct": ms_ll_pct,
        "status_ritmo": status_ritmo,
        "degraus": degraus,
    }
