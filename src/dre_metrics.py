"""Camada Read-Only de métricas, conciliação e cruzamentos da DRE Contábil/Gerencial.

Funções puras somente leitura (`?mode=ro`), sem dependência de `streamlit`.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from src.config import MACROS_ABAIXO_EBITDA, MACROS_NAO_OPERACIONAIS, PATHS
from src.dre_contabil_sync import DEFAULT_DRE_VISAO, TOLERANCIA_XLSX
from src.schema import conectar_sqlite, obter_caminho_db
from src.tesouraria_sheets_sync import normalizar_texto

CODIGOS_PESSOAL_FOLHA_ENCARGOS_PROV = frozenset({
    "4.02.03.002.001",  # CSP - Salários
    "4.02.03.002.003",  # CSP - Salários - INSS patronal
    "4.02.03.002.004",  # CSP - Salários - IRRF
    "4.02.03.002.005",  # CSP - Salários - FGTS
    "4.02.03.002.006",  # CSP - Férias
    "4.02.03.002.007",  # CSP - Férias - INSS
    "4.02.03.002.043",  # CSP - Férias - IRRF
    "4.02.03.002.008",  # CSP - Férias - FGTS
    "4.02.03.002.009",  # CSP - 13º salário
    "4.02.03.002.010",  # CSP - 13º Salário - INSS
    "4.02.03.002.044",  # CSP - 13º Salário - IRRF
    "4.02.03.002.011",  # CSP - 13º Salário - FGTS
    "4.03.07.001",      # DSP - Salários
    "4.03.07.006",      # DSP - Férias
})

CODIGO_SOFTWARE_PRODUCAO = "4.02.03.002.032"
CODIGO_TAXA_ANTECIPACAO = "4.03.04.009"
CODIGOS_CMV_CSP_ESTOQUE = frozenset({
    "4.02.02.001.001",  # CMV - Estoque
    "4.02.03.001.001",  # CSP - Estoque
})

_EXCLUDE_MACROS_CAIXA = frozenset({"_TOTAL_ENTRADAS", "_TOTAL_SAIDAS", "TRANSFERENCIAS"})


def _resolver_db(db_path: Path | str | None) -> Path:
    if db_path is not None:
        return Path(db_path)
    return obter_caminho_db(PATHS["PROCESSED"])


def _tabela_existe(conn: sqlite3.Connection, nome: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (nome,),
    ).fetchone()
    return row is not None


def _normalizar_ano_mes(periodo: str) -> str:
    s = str(periodo or "").strip()
    if len(s) == 7 and s[4] == "-" and s[:4].isdigit() and s[5:7].isdigit():
        return s
    if len(s) == 7 and s[2] == "/" and s[:2].isdigit() and s[3:7].isdigit():
        return f"{s[3:7]}-{s[:2]}"
    raise ValueError(f"Período inválido: {periodo!r} (use 'YYYY-MM' ou 'MM/YYYY').")


def _ano_mes_para_mm_aaaa(ano_mes: str) -> str:
    return f"{ano_mes[5:7]}/{ano_mes[:4]}"


def _mes_anterior_ym(ano_mes: str) -> str:
    ano, mes = int(ano_mes[:4]), int(ano_mes[5:7])
    if mes == 1:
        return f"{ano - 1:04d}-12"
    return f"{ano:04d}-{mes - 1:02d}"


def _mes_yoy_ym(ano_mes: str) -> str:
    ano, mes = int(ano_mes[:4]), int(ano_mes[5:7])
    return f"{ano - 1:04d}-{mes:02d}"


def _pct(num: float | None, den: float | None) -> float | None:
    if num is None or den is None or abs(den) < 1e-9:
        return None
    return round((num / den) * 100.0, 2)


def _var_pct(atual: float | None, anterior: float | None) -> float | None:
    if atual is None or anterior is None or abs(anterior) < 1e-9:
        return None
    return round(((atual - anterior) / abs(anterior)) * 100.0, 2)


def _badge_fonte(fonte_tipo: str) -> str:
    if fonte_tipo == "PDF_PRELIMINAR":
        return "Preliminar (PDF · R$ mil)"
    return "Oficial XLSX"


def _round2_opt(val: float | None) -> float | None:
    if val is None:
        return None
    r = round(float(val), 2)
    return 0.0 if abs(r) < 0.005 else r


def _somar_opt(valores: list[float | None]) -> float | None:
    validos = [v for v in valores if v is not None]
    if not validos:
        return None
    return _round2_opt(sum(validos))


def carregar_dre_resumo_mensal(
    db_path: Path | str | None = None,
    *,
    visao: str = DEFAULT_DRE_VISAO,
    ano: int | None = None,
) -> dict[str, Any]:
    """Retorna série mensal, margens, variações MoM/YoY e resumo YTD por ano."""
    caminho = _resolver_db(db_path)
    if not caminho.exists():
        return {"visao": visao, "meses": [], "ytd_por_ano": {}}

    conn = conectar_sqlite(caminho, readonly=True)
    try:
        if not _tabela_existe(conn, "dre_contabil_mensal"):
            return {"visao": visao, "meses": [], "ytd_por_ano": {}}
        cur = conn.execute(
            """
            SELECT ano_mes, visao, rob, deducoes, receita_liquida, cmv_csp,
                   lucro_bruto, despesas_variaveis, margem_contribuicao,
                   despesas_fixas, despesas_operacionais, ebitda,
                   resultado_financeiro, depreciacao, irpj_csll,
                   resultado_liquido, fonte_tipo, precisao,
                   arquivo_origem, hash_origem, atualizado_em
            FROM dre_contabil_mensal
            WHERE visao = ?
            ORDER BY ano_mes ASC
            """,
            (visao,),
        )
        cols = [d[0] for d in cur.description]
        todos = [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        conn.close()

    por_ym = {r["ano_mes"]: r for r in todos}
    filtrados = (
        [r for r in todos if r["ano_mes"].startswith(f"{int(ano):04d}-")]
        if ano is not None
        else todos
    )

    meses_out: list[dict[str, Any]] = []
    for r in filtrados:
        ym = r["ano_mes"]
        mom = por_ym.get(_mes_anterior_ym(ym))
        yoy = por_ym.get(_mes_yoy_ym(ym))
        rl = r["receita_liquida"]
        rob = r["rob"]

        item = dict(r)
        item["mes_ano"] = _ano_mes_para_mm_aaaa(ym)
        item["fonte_badge"] = _badge_fonte(r["fonte_tipo"])
        item["margem_bruta_pct"] = _pct(r["lucro_bruto"], rl)
        item["margem_contribuicao_pct"] = _pct(r["margem_contribuicao"], rl)
        item["margem_ebitda_pct"] = _pct(r["ebitda"], rl)
        item["margem_liquida_pct"] = _pct(r["resultado_liquido"], rl)
        item["margem_ebitda_rob_pct"] = _pct(r["ebitda"], rob)
        item["rl_mom_pct"] = _var_pct(rl, mom["receita_liquida"]) if mom else None
        item["ebitda_mom_pct"] = _var_pct(r["ebitda"], mom["ebitda"]) if mom else None
        item["res_liq_mom_pct"] = _var_pct(r["resultado_liquido"], mom["resultado_liquido"]) if mom else None
        item["rl_yoy_pct"] = _var_pct(rl, yoy["receita_liquida"]) if yoy else None
        item["ebitda_yoy_pct"] = _var_pct(r["ebitda"], yoy["ebitda"]) if yoy else None
        item["res_liq_yoy_pct"] = _var_pct(r["resultado_liquido"], yoy["resultado_liquido"]) if yoy else None
        meses_out.append(item)

    # Agrupamento YTD por ano + comparativo YoY nos mesmos meses em comum
    por_ano: dict[int, list[dict[str, Any]]] = {}
    for r in todos:
        a = int(r["ano_mes"][:4])
        por_ano.setdefault(a, []).append(r)

    ytd_por_ano: dict[str, dict[str, Any]] = {}
    for a, lista in sorted(por_ano.items()):
        if ano is not None and a != int(ano):
            continue
        meses_num = [x["ano_mes"][5:7] for x in lista]
        lista_ant = por_ano.get(a - 1, [])
        mapa_ant = {x["ano_mes"][5:7]: x for x in lista_ant}
        meses_comuns = [mm for mm in meses_num if mm in mapa_ant]

        rl_ytd = _somar_opt([x["receita_liquida"] for x in lista])
        ebitda_ytd = _somar_opt([x["ebitda"] for x in lista])
        res_ytd = _somar_opt([x["resultado_liquido"] for x in lista])
        tem_prelim = any(x["fonte_tipo"] == "PDF_PRELIMINAR" for x in lista)

        rl_yoy_pct = None
        ebitda_yoy_pct = None
        if meses_comuns:
            rl_cur_c = _somar_opt([x["receita_liquida"] for x in lista if x["ano_mes"][5:7] in meses_comuns])
            rl_ant_c = _somar_opt([mapa_ant[mm]["receita_liquida"] for mm in meses_comuns])
            eb_cur_c = _somar_opt([x["ebitda"] for x in lista if x["ano_mes"][5:7] in meses_comuns])
            eb_ant_c = _somar_opt([mapa_ant[mm]["ebitda"] for mm in meses_comuns])
            rl_yoy_pct = _var_pct(rl_cur_c, rl_ant_c)
            ebitda_yoy_pct = _var_pct(eb_cur_c, eb_ant_c)

        ytd_por_ano[str(a)] = {
            "ano": a,
            "qtd_meses": len(lista),
            "mes_inicial": lista[0]["ano_mes"],
            "mes_final": lista[-1]["ano_mes"],
            "tem_preliminar": tem_prelim,
            "rob": _somar_opt([x["rob"] for x in lista]),
            "deducoes": _somar_opt([x["deducoes"] for x in lista]),
            "receita_liquida": rl_ytd,
            "cmv_csp": _somar_opt([x["cmv_csp"] for x in lista]),
            "lucro_bruto": _somar_opt([x["lucro_bruto"] for x in lista]),
            "despesas_variaveis": _somar_opt([x["despesas_variaveis"] for x in lista]),
            "margem_contribuicao": _somar_opt([x["margem_contribuicao"] for x in lista]),
            "despesas_fixas": _somar_opt([x["despesas_fixas"] for x in lista]),
            "ebitda": ebitda_ytd,
            "resultado_financeiro": _somar_opt([x["resultado_financeiro"] for x in lista]),
            "depreciacao": _somar_opt([x["depreciacao"] for x in lista]),
            "irpj_csll": _somar_opt([x["irpj_csll"] for x in lista]),
            "resultado_liquido": res_ytd,
            "margem_ebitda_pct": _pct(ebitda_ytd, rl_ytd),
            "margem_liquida_pct": _pct(res_ytd, rl_ytd),
            "meses_yoy_comuns": len(meses_comuns),
            "rl_yoy_pct": rl_yoy_pct,
            "ebitda_yoy_pct": ebitda_yoy_pct,
        }

    return {"visao": visao, "meses": meses_out, "ytd_por_ano": ytd_por_ano}


def _chave_linha_comparacao(row: dict[str, Any]) -> tuple[str, str, str]:
    cod = str(row.get("codigo_conta") or "").strip()
    grp = str(row.get("grupo") or "").strip()
    if cod:
        return (grp, "COD", cod)
    return (grp, "DESC", normalizar_texto(row.get("descricao")))


def carregar_dre_arvore(
    db_path: Path | str | None = None,
    *,
    ano_mes: str,
    visao: str = DEFAULT_DRE_VISAO,
    filtro_regime: str | None = None,
    incluir_conciliacao: bool = False,
) -> dict[str, Any]:
    """Retorna árvore da DRE para um mês com `% AV` (ROB/RL) e `% AH` (MoM/YoY)."""
    ym = _normalizar_ano_mes(ano_mes)
    caminho = _resolver_db(db_path)
    vazio = {
        "ano_mes": ym,
        "mes_ano": _ano_mes_para_mm_aaaa(ym),
        "visao": visao,
        "filtro_regime": filtro_regime,
        "fonte_tipo": None,
        "precisao": None,
        "fonte_badge": None,
        "rob": None,
        "receita_liquida": None,
        "linhas": [],
    }
    if not caminho.exists():
        return vazio

    ym_mom = _mes_anterior_ym(ym)
    ym_yoy = _mes_yoy_ym(ym)

    conn = conectar_sqlite(caminho, readonly=True)
    try:
        if not _tabela_existe(conn, "dre_contabil_mensal"):
            return vazio
        res_m = conn.execute(
            """
            SELECT rob, receita_liquida, fonte_tipo, precisao
            FROM dre_contabil_mensal
            WHERE ano_mes = ? AND visao = ?
            """,
            (ym, visao),
        ).fetchone()
        if not res_m:
            return vazio
        rob, rl, fonte_tipo, precisao = res_m

        cur = conn.execute(
            """
            SELECT ano_mes, ordem, codigo_conta, descricao, grupo, subgrupo,
                   nivel, tipo_linha, regime, fixo_variavel, valor
            FROM dre_contabil_linhas
            WHERE ano_mes IN (?, ?, ?) AND visao = ?
            ORDER BY ano_mes ASC, ordem ASC
            """,
            (ym, ym_mom, ym_yoy, visao),
        )
        cols = [d[0] for d in cur.description]
        all_rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        conn.close()

    rows_cur = [r for r in all_rows if r["ano_mes"] == ym]
    if not incluir_conciliacao:
        rows_cur = [r for r in rows_cur if r["grupo"] != "CONCILIACAO_OFICIAL"]

    mapa_mom = {_chave_linha_comparacao(r): r["valor"] for r in all_rows if r["ano_mes"] == ym_mom}
    mapa_yoy = {_chave_linha_comparacao(r): r["valor"] for r in all_rows if r["ano_mes"] == ym_yoy}

    reg_norm = normalizar_texto(filtro_regime) if filtro_regime else ""
    if reg_norm and reg_norm != "TODOS":
        filtradas = [
            r for r in rows_cur
            if r["tipo_linha"] != "ANALITICA" or r["regime"] == reg_norm
        ]
        # Remove subgrupos vazios após filtro de regime quando houver analíticas originalmente
        subgrupos_originais = {
            (r["grupo"], r["subgrupo"])
            for r in rows_cur
            if r["tipo_linha"] == "ANALITICA" and r["subgrupo"]
        }
        subgrupos_restantes = {
            (r["grupo"], r["subgrupo"])
            for r in filtradas
            if r["tipo_linha"] == "ANALITICA" and r["subgrupo"]
        }
        rows_cur = [
            r for r in filtradas
            if r["tipo_linha"] != "SUBGRUPO"
            or (r["grupo"], r["subgrupo"]) not in subgrupos_originais
            or (r["grupo"], r["subgrupo"]) in subgrupos_restantes
        ]

    linhas_out: list[dict[str, Any]] = []
    for r in rows_cur:
        chave = _chave_linha_comparacao(r)
        v_cur = r["valor"]
        v_mom = mapa_mom.get(chave)
        v_yoy = mapa_yoy.get(chave)
        linhas_out.append({
            "ordem": r["ordem"],
            "codigo_conta": r["codigo_conta"],
            "descricao": r["descricao"],
            "grupo": r["grupo"],
            "subgrupo": r["subgrupo"],
            "nivel": r["nivel"],
            "tipo_linha": r["tipo_linha"],
            "regime": r["regime"],
            "fixo_variavel": r["fixo_variavel"],
            "valor": v_cur,
            "av_rob_pct": _pct(v_cur, rob),
            "av_rl_pct": _pct(v_cur, rl),
            "valor_mom": v_mom,
            "ah_mom_pct": _var_pct(v_cur, v_mom),
            "valor_yoy": v_yoy,
            "ah_yoy_pct": _var_pct(v_cur, v_yoy),
        })

    return {
        "ano_mes": ym,
        "mes_ano": _ano_mes_para_mm_aaaa(ym),
        "visao": visao,
        "filtro_regime": reg_norm or None,
        "fonte_tipo": fonte_tipo,
        "precisao": precisao,
        "fonte_badge": _badge_fonte(fonte_tipo),
        "rob": rob,
        "receita_liquida": rl,
        "linhas": linhas_out,
    }


def carregar_conciliacao_oficial_gerencial(
    db_path: Path | str | None = None,
    *,
    periodo: str = "YTD",
) -> dict[str, Any]:
    """Constrói ponte completa `OFICIAL ↔ GERENCIAL` para um mês (`YYYY-MM`/`MM/YYYY`) ou ano/YTD."""
    caminho = _resolver_db(db_path)
    p_str = str(periodo or "YTD").strip().upper()

    vazio: dict[str, Any] = {
        "periodo": p_str,
        "disponivel_oficial": False,
        "meses_incluidos": [],
        "rob_oficial": None,
        "rob_gerencial": None,
        "rl_oficial": None,
        "rl_gerencial": None,
        "ebitda_oficial": None,
        "ebitda_gerencial": None,
        "resultado_oficial": None,
        "resultado_gerencial": None,
        "diferenca_total": None,
        "itens_composicao": [],
        "soma_composicao": None,
        "residual": None,
    }
    if not caminho.exists():
        return vazio

    conn = conectar_sqlite(caminho, readonly=True)
    try:
        if not _tabela_existe(conn, "dre_contabil_mensal"):
            return vazio

        # Resolve lista de meses do período solicitado
        if p_str == "YTD":
            row_max = conn.execute(
                "SELECT MAX(ano_mes) FROM dre_contabil_mensal WHERE visao='OFICIAL'"
            ).fetchone()
            if not row_max or not row_max[0]:
                return vazio
            ano_alvo = str(row_max[0])[:4]
            meses_alvo = [
                str(r[0])
                for r in conn.execute(
                    "SELECT DISTINCT ano_mes FROM dre_contabil_mensal WHERE ano_mes LIKE ? ORDER BY ano_mes ASC",
                    (f"{ano_alvo}-%",),
                ).fetchall()
            ]
        elif len(p_str) == 4 and p_str.isdigit():
            meses_alvo = [
                str(r[0])
                for r in conn.execute(
                    "SELECT DISTINCT ano_mes FROM dre_contabil_mensal WHERE ano_mes LIKE ? ORDER BY ano_mes ASC",
                    (f"{p_str}-%",),
                ).fetchall()
            ]
        else:
            meses_alvo = [_normalizar_ano_mes(p_str)]

        if not meses_alvo:
            return vazio

        placeholders = ", ".join("?" for _ in meses_alvo)
        cur_m = conn.execute(
            f"""
            SELECT ano_mes, visao, rob, receita_liquida, ebitda, resultado_liquido, fonte_tipo
            FROM dre_contabil_mensal
            WHERE ano_mes IN ({placeholders})
            """,
            meses_alvo,
        )
        rows_m = cur_m.fetchall()

        oficiais = {str(r[0]): r for r in rows_m if r[1] == "OFICIAL"}
        gerenciais = {str(r[0]): r for r in rows_m if r[1] == "GERENCIAL"}
        meses_comuns = sorted(set(oficiais.keys()) & set(gerenciais.keys()))

        if not meses_comuns:
            ger_only = [gerenciais[m] for m in meses_alvo if m in gerenciais]
            return {
                **vazio,
                "meses_incluidos": [m for m in meses_alvo if m in gerenciais],
                "rl_gerencial": _somar_opt([r[3] for r in ger_only]),
                "ebitda_gerencial": _somar_opt([r[4] for r in ger_only]),
                "resultado_gerencial": _somar_opt([r[5] for r in ger_only]),
            }

        ph_c = ", ".join("?" for _ in meses_comuns)
        cur_c = conn.execute(
            f"""
            SELECT codigo_conta, descricao, nivel, valor
            FROM dre_contabil_linhas
            WHERE visao = 'GERENCIAL' AND grupo = 'CONCILIACAO_OFICIAL' AND ano_mes IN ({ph_c})
            ORDER BY ordem ASC
            """,
            meses_comuns,
        )
        rows_c = cur_c.fetchall()
    finally:
        conn.close()

    rob_of = _somar_opt([oficiais[m][2] for m in meses_comuns])
    rl_of = _somar_opt([oficiais[m][3] for m in meses_comuns])
    eb_of = _somar_opt([oficiais[m][4] for m in meses_comuns])
    res_of = _somar_opt([oficiais[m][5] for m in meses_comuns])

    rob_ge = _somar_opt([gerenciais[m][2] for m in meses_comuns])
    rl_ge = _somar_opt([gerenciais[m][3] for m in meses_comuns])
    eb_ge = _somar_opt([gerenciais[m][4] for m in meses_comuns])
    res_ge = _somar_opt([gerenciais[m][5] for m in meses_comuns])

    dif_total = _round2_opt((res_ge or 0.0) - (res_of or 0.0))

    comp_map: dict[tuple[str, str], dict[str, Any]] = {}
    residual_linhas = 0.0
    tem_residual = False
    for cod, desc, nivel, valor in rows_c:
        d_norm = normalizar_texto(desc)
        if d_norm == "DIFERENCA RESIDUAL":
            residual_linhas += float(valor or 0.0)
            tem_residual = True
            continue
        if int(nivel) == 2:
            chave = (str(cod or ""), str(desc or ""))
            if chave not in comp_map:
                comp_map[chave] = {
                    "codigo_conta": cod or None,
                    "descricao": desc,
                    "valor": 0.0,
                }
            comp_map[chave]["valor"] = _round2_opt(comp_map[chave]["valor"] + float(valor or 0.0)) or 0.0

    itens_comp = list(comp_map.values())
    soma_comp = _round2_opt(sum(it["valor"] for it in itens_comp))
    residual = _round2_opt(residual_linhas) if tem_residual else _round2_opt((dif_total or 0.0) + (soma_comp or 0.0))

    return {
        "periodo": p_str,
        "disponivel_oficial": True,
        "meses_incluidos": meses_comuns,
        "rob_oficial": rob_of,
        "rob_gerencial": rob_ge,
        "rl_oficial": rl_of,
        "rl_gerencial": rl_ge,
        "ebitda_oficial": eb_of,
        "ebitda_gerencial": eb_ge,
        "resultado_oficial": res_of,
        "resultado_gerencial": res_ge,
        "diferenca_total": dif_total,
        "itens_composicao": itens_comp,
        "soma_composicao": soma_comp,
        "residual": residual,
    }


def _carregar_fcerta_por_mes(conn: sqlite3.Connection) -> dict[str, dict[str, float]]:
    if not _tabela_existe(conn, "resultados_consolidados"):
        return {}
    datas = [
        str(r[0])
        for r in conn.execute(
            'SELECT DISTINCT "Data Fim" FROM resultados_consolidados WHERE "Data Fim" IS NOT NULL'
        ).fetchall()
        if r[0]
    ]
    if not datas:
        return {}

    def _parse_br(d_br: str) -> tuple[int, int, int]:
        p = d_br.split("/")
        return (int(p[2]), int(p[1]), int(p[0])) if len(p) == 3 else (0, 0, 0)

    # Seleciona o último corte Data Fim de cada mês
    ultimo_corte: dict[str, str] = {}
    for d_br in datas:
        y, m, _ = _parse_br(d_br)
        if y <= 0:
            continue
        ym = f"{y:04d}-{m:02d}"
        if ym not in ultimo_corte or _parse_br(d_br) > _parse_br(ultimo_corte[ym]):
            ultimo_corte[ym] = d_br

    out: dict[str, dict[str, float]] = {}
    for ym, data_corte in ultimo_corte.items():
        row = conn.execute(
            """
            SELECT
                ROUND(SUM("Venda Total"), 2),
                ROUND(SUM("CMV Revenda" + "CMV Requisicao Final"), 2)
            FROM resultados_consolidados
            WHERE "Data Fim" = ?
            """,
            (data_corte,),
        ).fetchone()
        if row and (row[0] is not None or row[1] is not None):
            out[ym] = {
                "faturamento_fcerta": _round2_opt(float(row[0] or 0.0)) or 0.0,
                "cmv_fcerta": _round2_opt(float(row[1] or 0.0)) or 0.0,
            }
    return out


def _carregar_caixa_por_mes(conn: sqlite3.Connection) -> dict[str, dict[str, float]]:
    if not _tabela_existe(conn, "fluxo_caixa_consolidado"):
        return {}
    rows = conn.execute(
        'SELECT "Mês/Ano", Macro_Categoria, "Valor (R$)" FROM fluxo_caixa_consolidado'
    ).fetchall()
    por_ym: dict[str, dict[str, float]] = {}
    for mes_ano, macro, valor in rows:
        if not mes_ano or not macro:
            continue
        try:
            ym = _normalizar_ano_mes(str(mes_ano))
        except ValueError:
            continue
        por_ym.setdefault(ym, {})[str(macro)] = float(valor or 0.0)

    out: dict[str, dict[str, float]] = {}
    for ym, macros in por_ym.items():
        pessoal_1a = abs(macros.get("DESPESAS_PESSOAL", 0.0)) + abs(macros.get("ENCARGOS_PESSOAL", 0.0))
        juros_ant = abs(macros.get("JUROS_ANTECIPACAO", 0.0)) if "JUROS_ANTECIPACAO" in macros else None

        rec_op = 0.0
        desp_op = 0.0
        for m, v in macros.items():
            if m in _EXCLUDE_MACROS_CAIXA or m in MACROS_ABAIXO_EBITDA or m in MACROS_NAO_OPERACIONAIS:
                continue
            if v > 0:
                rec_op += v
            elif v < 0:
                desp_op += abs(v)
        ebitda_caixa = _round2_opt(rec_op - desp_op) or 0.0

        out[ym] = {
            "pessoal_1a": _round2_opt(pessoal_1a) or 0.0,
            "juros_antecipacao": _round2_opt(juros_ant),
            "ebitda_caixa": ebitda_caixa,
        }
    return out


def _eh_linha_folha_encargos_prov(cod: str, desc: str) -> bool:
    if cod:
        return cod in CODIGOS_PESSOAL_FOLHA_ENCARGOS_PROV
    d_norm = normalizar_texto(desc)
    return any(t in d_norm for t in ("SALARIO", "INSS", "IRRF", "FGTS", "FERIAS", "13"))


def carregar_cruzamento_dre_bi(
    db_path: Path | str | None = None,
    *,
    visao: str = DEFAULT_DRE_VISAO,
    ano: int | None = None,
) -> dict[str, Any]:
    """Cruza DRE contábil/gerencial com FCerta (`resultados_consolidados`) e Conta Azul (`fluxo_caixa_consolidado`).

    Regras de negócio:
    - `CMV FCerta` é o padrão operacional/gerencial (`cmv_padrao_fonte='FCERTA'`, `alerta_cmv_bloqueante=False`).
    - `CSP – Estoque` (contábil) é informativo: mensal + média móvel 3m + YTD.
    - Pessoal contábil entregue em 2 visões: `pessoal_folha_encargos_provisoes` e `pessoal_total_gente`.
    - Auditoria automática de `Taxa de Antecipação (4.03.04.009)` vs `JUROS_ANTECIPACAO`:
      `OK` (<= R$ 0,05 em XLSX), `DIVERGENCIA` (> R$ 0,05), `PRELIMINAR` (PDF), `SEM_DADO`.
    """
    caminho = _resolver_db(db_path)
    vazio = {
        "visao": visao,
        "cmv_padrao_fonte": "FCERTA",
        "meses": [],
        "ytd_por_ano": {},
        "resumo_auditoria": {
            "antecipacao_ok": 0,
            "antecipacao_divergencias": 0,
            "antecipacao_preliminares": 0,
            "antecipacao_sem_dado": 0,
        },
    }
    if not caminho.exists():
        return vazio

    conn = conectar_sqlite(caminho, readonly=True)
    try:
        if not _tabela_existe(conn, "dre_contabil_mensal"):
            return vazio
        dre_rows = conn.execute(
            """
            SELECT ano_mes, rob, receita_liquida, cmv_csp, ebitda, resultado_liquido,
                   fonte_tipo, precisao
            FROM dre_contabil_mensal
            WHERE visao = ?
            ORDER BY ano_mes ASC
            """,
            (visao,),
        ).fetchall()
        if not dre_rows:
            return vazio

        linhas_rows = conn.execute(
            """
            SELECT ano_mes, codigo_conta, descricao, grupo, subgrupo, tipo_linha, valor
            FROM dre_contabil_linhas
            WHERE visao = ?
            """,
            (visao,),
        ).fetchall()

        fcerta_map = _carregar_fcerta_por_mes(conn)
        caixa_map = _carregar_caixa_por_mes(conn)
    finally:
        conn.close()

    # Agrega contas analíticas / subgrupos necessários por ano_mes (preservando estornos com sinal)
    det_por_ym: dict[str, dict[str, float]] = {}
    for ym, cod, desc, grp, sub, tlin, valor in linhas_rows:
        d = det_por_ym.setdefault(
            str(ym),
            {
                "csp_estoque": 0.0,
                "tem_csp_estoque": 0.0,
                "pessoal_folha": 0.0,
                "tem_pessoal_folha": 0.0,
                "pessoal_total_analitico": 0.0,
                "tem_pessoal_analitico": 0.0,
                "pessoal_total_subgrupo": 0.0,
                "tem_pessoal_subgrupo": 0.0,
                "pessoal_software": 0.0,
                "taxa_antecipacao": 0.0,
                "tem_taxa_antecipacao": 0.0,
            },
        )
        c_str = str(cod or "").strip()
        sub_str = str(sub or "").strip()
        despesa = -float(valor or 0.0)  # despesas são negativas na DRE; estornos positivos abatem

        if tlin == "ANALITICA":
            if c_str in CODIGOS_CMV_CSP_ESTOQUE:
                d["csp_estoque"] += despesa
                d["tem_csp_estoque"] = 1.0
            if sub_str in ("CSP - PESSOAL", "DESPESAS PESSOAL"):
                d["pessoal_total_analitico"] += despesa
                d["tem_pessoal_analitico"] = 1.0
                if c_str == CODIGO_SOFTWARE_PRODUCAO:
                    d["pessoal_software"] += despesa
                if _eh_linha_folha_encargos_prov(c_str, str(desc or "")):
                    d["pessoal_folha"] += despesa
                    d["tem_pessoal_folha"] = 1.0
            if c_str == CODIGO_TAXA_ANTECIPACAO:
                d["taxa_antecipacao"] += despesa
                d["tem_taxa_antecipacao"] = 1.0
        elif tlin == "SUBGRUPO" and sub_str in ("CSP - PESSOAL", "DESPESAS PESSOAL"):
            # Fallback para PDF_PRELIMINAR (sem linhas ANALITICA; nunca soma junto com analíticas)
            d["pessoal_total_subgrupo"] += despesa
            d["tem_pessoal_subgrupo"] = 1.0

    meses_base: list[dict[str, Any]] = []
    hist_cmv_fcerta: list[float] = []
    hist_csp_est: list[float] = []
    acum_cmv_fcerta_ano: dict[str, float] = {}
    acum_csp_est_ano: dict[str, float] = {}

    auditoria = {
        "antecipacao_ok": 0,
        "antecipacao_divergencias": 0,
        "antecipacao_preliminares": 0,
        "antecipacao_sem_dado": 0,
    }

    for ym, rob, rl, cmv_csp, ebitda_dre, res_liq, fonte_tipo, precisao in dre_rows:
        ym_s = str(ym)
        ano_s = ym_s[:4]
        det = det_por_ym.get(ym_s, {})
        fc = fcerta_map.get(ym_s, {})
        cx = caixa_map.get(ym_s, {})

        fat_fc = fc.get("faturamento_fcerta")
        cmv_fc = fc.get("cmv_fcerta")
        csp_est = (
            _round2_opt(det["csp_estoque"])
            if det.get("tem_csp_estoque")
            else (_round2_opt(abs(cmv_csp)) if cmv_csp is not None else None)
        )

        # Médias móveis 3m e acumulado YTD (apenas meses com dado)
        if cmv_fc is not None:
            hist_cmv_fcerta.append(cmv_fc)
            acum_cmv_fcerta_ano[ano_s] = _round2_opt(acum_cmv_fcerta_ano.get(ano_s, 0.0) + cmv_fc) or 0.0
        if csp_est is not None:
            hist_csp_est.append(csp_est)
            acum_csp_est_ano[ano_s] = _round2_opt(acum_csp_est_ano.get(ano_s, 0.0) + csp_est) or 0.0

        cmv_fc_m3 = _round2_opt(sum(hist_cmv_fcerta[-3:]) / len(hist_cmv_fcerta[-3:])) if hist_cmv_fcerta else None
        csp_est_m3 = _round2_opt(sum(hist_csp_est[-3:]) / len(hist_csp_est[-3:])) if hist_csp_est else None

        pess_1a = cx.get("pessoal_1a")
        pess_folha = _round2_opt(det["pessoal_folha"]) if det.get("tem_pessoal_folha") else None
        if det.get("tem_pessoal_analitico"):
            pess_total = _round2_opt(det["pessoal_total_analitico"])
        elif det.get("tem_pessoal_subgrupo"):
            pess_total = _round2_opt(det["pessoal_total_subgrupo"])
        else:
            pess_total = None
        pess_soft = _round2_opt(det["pessoal_software"]) if det.get("pessoal_software") else 0.0

        taxa_ant = _round2_opt(det["taxa_antecipacao"]) if det.get("tem_taxa_antecipacao") else None
        juros_ant = cx.get("juros_antecipacao")
        delta_ant: float | None = None
        if fonte_tipo == "PDF_PRELIMINAR":
            status_ant = "PRELIMINAR"
            auditoria["antecipacao_preliminares"] += 1
        elif taxa_ant is None or juros_ant is None:
            status_ant = "SEM_DADO"
            auditoria["antecipacao_sem_dado"] += 1
        else:
            delta_ant = _round2_opt(taxa_ant - juros_ant)
            if delta_ant is not None and abs(delta_ant) <= TOLERANCIA_XLSX:
                status_ant = "OK"
                auditoria["antecipacao_ok"] += 1
            else:
                status_ant = "DIVERGENCIA"
                auditoria["antecipacao_divergencias"] += 1

        ebitda_cx = cx.get("ebitda_caixa")
        delta_eb = _round2_opt(ebitda_dre - ebitda_cx) if (ebitda_dre is not None and ebitda_cx is not None) else None

        item = {
            "ano_mes": ym_s,
            "mes_ano": _ano_mes_para_mm_aaaa(ym_s),
            "fonte_tipo": fonte_tipo,
            "precisao": precisao,
            "fonte_badge": _badge_fonte(fonte_tipo),
            # 1. Receita
            "rob_dre": rob,
            "receita_liquida_dre": rl,
            "faturamento_fcerta": fat_fc,
            "delta_rob_fcerta": _round2_opt(rob - fat_fc) if (rob is not None and fat_fc is not None) else None,
            "delta_rob_fcerta_pct": _var_pct(rob, fat_fc) if (rob is not None and fat_fc is not None) else None,
            # 2. CMV (FCerta é o padrão; CSP é informativo)
            "cmv_padrao_fonte": "FCERTA",
            "cmv_fcerta": cmv_fc,
            "csp_estoque_contabil": csp_est,
            "delta_cmv_mensal": _round2_opt(csp_est - cmv_fc) if (csp_est is not None and cmv_fc is not None) else None,
            "cmv_fcerta_media_3m": cmv_fc_m3,
            "csp_estoque_media_3m": csp_est_m3,
            "cmv_fcerta_ytd": acum_cmv_fcerta_ano.get(ano_s),
            "csp_estoque_ytd": acum_csp_est_ano.get(ano_s),
            "alerta_cmv_bloqueante": False,
            # 3. Pessoal (2 visões contábeis vs Critério 1A)
            "pessoal_criterio_1a_caixa": pess_1a,
            "pessoal_folha_encargos_provisoes": pess_folha,
            "delta_pessoal_folha_vs_1a": _round2_opt(pess_folha - pess_1a) if (pess_folha is not None and pess_1a is not None) else None,
            "pessoal_total_gente": pess_total,
            "pessoal_software_producao": pess_soft,
            "delta_pessoal_total_vs_1a": _round2_opt(pess_total - pess_1a) if (pess_total is not None and pess_1a is not None) else None,
            # 4. Trava de auditoria: Taxa Antecipação 4.03.04.009 vs JUROS_ANTECIPACAO
            "taxa_antecipacao_dre": taxa_ant,
            "juros_antecipacao_caixa": juros_ant,
            "delta_antecipacao": delta_ant,
            "status_auditoria_antecipacao": status_ant,
            # 5. EBITDA
            "ebitda_dre": ebitda_dre,
            "ebitda_caixa": ebitda_cx,
            "delta_ebitda_dre_vs_caixa": delta_eb,
            "resultado_liquido_dre": res_liq,
        }
        if ano is None or ano_s == f"{int(ano):04d}":
            meses_base.append(item)

    # Resumo YTD por ano
    ytd_por_ano: dict[str, dict[str, Any]] = {}
    for item in meses_base:
        a = item["ano_mes"][:4]
        y = ytd_por_ano.setdefault(
            a,
            {
                "ano": int(a),
                "qtd_meses": 0,
                "rob_dre": 0.0,
                "faturamento_fcerta": 0.0,
                "cmv_fcerta": 0.0,
                "csp_estoque_contabil": 0.0,
                "pessoal_criterio_1a_caixa": 0.0,
                "pessoal_folha_encargos_provisoes": 0.0,
                "pessoal_total_gente": 0.0,
                "taxa_antecipacao_dre": 0.0,
                "juros_antecipacao_caixa": 0.0,
                "ebitda_dre": 0.0,
                "ebitda_caixa": 0.0,
            },
        )
        y["qtd_meses"] += 1
        for k in (
            "rob_dre",
            "faturamento_fcerta",
            "cmv_fcerta",
            "csp_estoque_contabil",
            "pessoal_criterio_1a_caixa",
            "pessoal_folha_encargos_provisoes",
            "pessoal_total_gente",
            "taxa_antecipacao_dre",
            "juros_antecipacao_caixa",
            "ebitda_dre",
            "ebitda_caixa",
        ):
            if item[k] is not None:
                y[k] = _round2_opt(y[k] + float(item[k])) or 0.0

    # Recalcula auditoria quando filtrado por ano
    if ano is not None:
        auditoria = {
            "antecipacao_ok": sum(1 for x in meses_base if x["status_auditoria_antecipacao"] == "OK"),
            "antecipacao_divergencias": sum(1 for x in meses_base if x["status_auditoria_antecipacao"] == "DIVERGENCIA"),
            "antecipacao_preliminares": sum(1 for x in meses_base if x["status_auditoria_antecipacao"] == "PRELIMINAR"),
            "antecipacao_sem_dado": sum(1 for x in meses_base if x["status_auditoria_antecipacao"] == "SEM_DADO"),
        }

    return {
        "visao": visao,
        "cmv_padrao_fonte": "FCERTA",
        "meses": meses_base,
        "ytd_por_ano": ytd_por_ano,
        "resumo_auditoria": auditoria,
    }
