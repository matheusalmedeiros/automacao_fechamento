"""Motor de Cálculo Unificado — Tesouraria & Gestores (100% somente leitura).

Consolida KPIs diários de caixa, previsão 14 dias, antecipações separadas por mês,
bloco mensal em fonte única (FCerta + Conta Azul + inputs externos) e histórico
patrimonial / dívidas por credor a partir do SQLite (`?mode=ro`).
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from src.config import PATHS
from src.schema import conectar_sqlite, obter_caminho_db
from src.tesouraria_sheets_sync import (
    normalizar_texto,
    resolver_dia_referencia_registros,
)

MACROS_PESSOAL = ("DESPESAS_PESSOAL", "ENCARGOS_PESSOAL")
HORIZONTES_PREVISAO_DIAS: tuple[int, ...] = (7, 14, 30)
HORIZONTE_PREVISAO_PADRAO: int = 14


def _validar_horizonte_previsao(dias: int) -> int:
    d_int = int(dias)
    if d_int not in HORIZONTES_PREVISAO_DIAS:
        raise ValueError(
            f"Horizonte inválido: {dias}. Valores aceitos: {HORIZONTES_PREVISAO_DIAS}."
        )
    return d_int


def filtrar_previsao_horizonte(
    registros: list[dict[str, Any]],
    dia_ref: dt.date | str | None,
    *,
    dias: int = HORIZONTE_PREVISAO_PADRAO,
) -> dict[str, Any]:
    """Recorta registros de tesouraria_diaria para o horizonte (7, 14 ou 30 dias) a partir de dia_ref."""
    d_solicitados = _validar_horizonte_previsao(dias)
    if dia_ref is None or not registros:
        return {
            "dia_ref": None,
            "dias_solicitados": d_solicitados,
            "dias_disponiveis": 0,
            "parcial": False,
            "registros": [],
        }

    d_ref = (
        dia_ref
        if isinstance(dia_ref, dt.date)
        else dt.date.fromisoformat(str(dia_ref)[:10])
    )
    fim_prev = d_ref + dt.timedelta(days=d_solicitados - 1)
    serie = sorted(
        [
            r for r in registros
            if r.get("data") and d_ref <= dt.date.fromisoformat(str(r["data"])[:10]) <= fim_prev
        ],
        key=lambda r: str(r["data"]),
    )
    return {
        "dia_ref": d_ref.isoformat(),
        "dias_solicitados": d_solicitados,
        "dias_disponiveis": len(serie),
        "parcial": 0 < len(serie) < d_solicitados,
        "registros": serie,
    }


def carregar_previsao_caixa_livre(
    db_path: Path | str | None = None,
    *,
    dias: int = HORIZONTE_PREVISAO_PADRAO,
    ref_date: dt.date | None = None,
) -> dict[str, Any]:
    """Carrega a projeção diária de Caixa Livre para 7, 14 ou 30 dias em modo somente leitura."""
    d_solicitados = _validar_horizonte_previsao(dias)
    caminho = _resolver_db(db_path)
    hoje = ref_date or _hoje_brt()
    vazio = {
        "dia_ref": None,
        "dias_solicitados": d_solicitados,
        "dias_disponiveis": 0,
        "parcial": False,
        "registros": [],
    }
    if not caminho.exists():
        return vazio

    conn = conectar_sqlite(caminho, readonly=True)
    try:
        if not _tabela_existe(conn, "tesouraria_diaria"):
            return vazio
        cur = conn.execute(
            """
            SELECT data, recebimentos, antecipacoes_debito, antecipacoes_credito,
                   antecipacoes_bruto, pagamentos, resultado_dia, saldo_livre,
                   pagbank_a_receber, mercado_livre_a_receber, observacoes,
                   tipo_dia, atualizado_em
            FROM tesouraria_diaria
            ORDER BY data ASC
            """
        )
        cols = [d[0] for d in cur.description]
        registros = [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        conn.close()

    if not registros:
        return vazio
    dia_ref = resolver_dia_referencia_registros(registros, hoje)
    return filtrar_previsao_horizonte(registros, dia_ref, dias=d_solicitados)


def _hoje_brt() -> dt.date:
    try:
        tz = ZoneInfo("America/Sao_Paulo")
    except Exception:
        tz = dt.timezone(dt.timedelta(hours=-3))
    return dt.datetime.now(tz).date()


def _resolver_db(db_path: Path | str | None) -> Path:
    if db_path is not None:
        return Path(db_path)
    return obter_caminho_db(PATHS["PROCESSED"])


def _chave_mes_ano(mes_ano: str) -> tuple[int, int]:
    partes = str(mes_ano or "").strip().split("/")
    if len(partes) == 2 and partes[0].isdigit() and partes[1].isdigit():
        return (int(partes[1]), int(partes[0]))
    return (0, 0)


def mes_anterior_mm_aaaa(mes_ano: str | None) -> str | None:
    """Retorna o mês imediatamente anterior em 'MM/AAAA' (ex.: '01/2026' -> '12/2025')."""
    if not mes_ano:
        return None
    ano, mes = _chave_mes_ano(mes_ano)
    if ano <= 0 or not (1 <= mes <= 12):
        return None
    if mes == 1:
        return f"12/{ano - 1:04d}"
    return f"{mes - 1:02d}/{ano:04d}"


def _tabela_existe(conn: sqlite3.Connection, nome: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (nome,),
    ).fetchone()
    return row is not None


def _delta_pct(atual: float | None, anterior: float | None) -> float | None:
    if atual is None or anterior is None or abs(anterior) < 1e-9:
        return None
    return round(((atual - anterior) / abs(anterior)) * 100.0, 2)


def _safe_div(num: float | None, den: float | None, *, fator: float = 1.0) -> float | None:
    if num is None or den is None or abs(den) < 1e-9 or den <= 0:
        return None
    return round((num / den) * fator, 2)


def calcular_a_receber_outros(itens_receber: list[dict[str, Any]]) -> dict[str, float | None]:
    """Calcula A Receber Outros = Total A Receber - Soma PagSeguro (mantendo ML somado)."""
    if not itens_receber:
        return {
            "total_a_receber": None,
            "soma_pagseguro": None,
            "mercado_livre": None,
            "a_receber_outros": None,
        }

    totais = [
        float(it["valor"])
        for it in itens_receber
        if int(it.get("eh_total") or 0) == 1 and it.get("valor") is not None
    ]
    detalhes = [
        it for it in itens_receber
        if int(it.get("eh_total") or 0) == 0 and it.get("valor") is not None
    ]

    if totais:
        total_a_receber = round(totais[-1], 2)
    elif detalhes:
        total_a_receber = round(sum(float(it["valor"]) for it in detalhes), 2)
    else:
        total_a_receber = 0.0

    soma_pagseguro = round(
        sum(
            float(it["valor"])
            for it in detalhes
            if int(it.get("eh_pagseguro") or 0) == 1
        ),
        2,
    )
    mercado_livre = round(
        sum(
            float(it["valor"])
            for it in detalhes
            if int(it.get("eh_mercado_livre") or 0) == 1
        ),
        2,
    )
    a_receber_outros = round(total_a_receber - soma_pagseguro, 2)
    return {
        "total_a_receber": total_a_receber,
        "soma_pagseguro": soma_pagseguro,
        "mercado_livre": mercado_livre,
        "a_receber_outros": a_receber_outros,
    }


def _carregar_ultimo_mes_saldos(conn: sqlite3.Connection) -> str | None:
    if not _tabela_existe(conn, "saldos_patrimoniais_mensais"):
        return None
    meses = [
        str(r[0])
        for r in conn.execute(
            "SELECT DISTINCT mes_ano FROM saldos_patrimoniais_mensais WHERE mes_ano IS NOT NULL"
        ).fetchall()
    ]
    if not meses:
        return None
    meses.sort(key=_chave_mes_ano)
    return meses[-1]


def _carregar_saldos_do_mes(conn: sqlite3.Connection, mes_ano: str) -> list[dict[str, Any]]:
    if not mes_ano or not _tabela_existe(conn, "saldos_patrimoniais_mensais"):
        return []
    cur = conn.execute(
        """
        SELECT mes_ano, secao, conta, valor, eh_total, eh_pagseguro, eh_mercado_livre
        FROM saldos_patrimoniais_mensais
        WHERE mes_ano = ?
        """,
        (mes_ano,),
    )
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _encontrar_valor_conta(
    itens: list[dict[str, Any]],
    *,
    secao: str | None = None,
    termos_obrigatorios: tuple[str, ...],
    excluir_termos: tuple[str, ...] = (),
    eh_total: int | None = None,
) -> float | None:
    for it in itens:
        if secao is not None and it.get("secao") != secao:
            continue
        if eh_total is not None and int(it.get("eh_total") or 0) != eh_total:
            continue
        if it.get("valor") is None:
            continue
        norm = normalizar_texto(it.get("conta"))
        if all(t in norm for t in termos_obrigatorios) and not any(
            ex in norm for ex in excluir_termos
        ):
            return round(float(it["valor"]), 2)
    return None


def carregar_posicao_diaria(
    db_path: Path | str | None = None,
    *,
    ref_date: dt.date | None = None,
) -> dict[str, Any]:
    """Calcula os 5 KPIs diários, últimos 8 dias, previsão 14 dias e antecipações separadas."""
    caminho = _resolver_db(db_path)
    hoje = ref_date or _hoje_brt()

    vazio: dict[str, Any] = {
        "ref_date": hoje.isoformat(),
        "dia_ref": None,
        "dia_anterior": None,
        "ultimo_mes_saldos": None,
        "caixa_livre": None,
        "caixa_livre_delta_pct": None,
        "pagbank_a_receber": None,
        "pagbank_delta_pct": None,
        "a_receber_outros": None,
        "a_receber_outros_detalhe": calcular_a_receber_outros([]),
        "caixa_total": None,
        "caixa_total_delta_pct": None,
        "dias_ate_negativo": None,
        "proximo_dia_negativo": None,
        "status_caixa": "SEM DADO",
        "ultimos_8_dias": [],
        "previsao_14_dias": [],
        "previsao_30_dias": [],
        "antecipacoes_mes_corrente": {
            "mes_ano": hoje.strftime("%m/%Y"),
            "bruto": 0.0,
            "liquido": 0.0,
            "juros": 0.0,
        },
        "antecipacoes_mes_fechado": {
            "mes_ano": None,
            "antecipacoes_pagseguro_lojas": None,
            "taxa_antecipacao_pagseguro_lojas": None,
        },
    }

    if not caminho.exists():
        return vazio

    conn = conectar_sqlite(caminho, readonly=True)
    try:
        if not _tabela_existe(conn, "tesouraria_diaria"):
            return vazio

        cur = conn.execute(
            """
            SELECT data, recebimentos, antecipacoes_debito, antecipacoes_credito,
                   antecipacoes_bruto, pagamentos, resultado_dia, saldo_livre,
                   pagbank_a_receber, mercado_livre_a_receber, observacoes,
                   tipo_dia, atualizado_em
            FROM tesouraria_diaria
            ORDER BY data ASC
            """
        )
        cols = [d[0] for d in cur.description]
        registros = [dict(zip(cols, r)) for r in cur.fetchall()]
        if not registros:
            return vazio

        ultimo_mes_saldos = _carregar_ultimo_mes_saldos(conn)
        saldos_ultimo_mes = _carregar_saldos_do_mes(conn, ultimo_mes_saldos) if ultimo_mes_saldos else []
    finally:
        conn.close()

    dia_ref = resolver_dia_referencia_registros(registros, hoje)
    if dia_ref is None:
        return vazio

    por_data = {r["data"]: r for r in registros}
    datas_ord = [r["data"] for r in registros]
    dia_ref_iso = dia_ref.isoformat()
    row_ref = por_data[dia_ref_iso]
    idx_ref = datas_ord.index(dia_ref_iso)
    row_ant = por_data[datas_ord[idx_ref - 1]] if idx_ref > 0 else None

    itens_receber = [
        it for it in saldos_ultimo_mes if it.get("secao") == "CAIXA_A_RECEBER"
    ]
    outros_info = calcular_a_receber_outros(itens_receber)
    a_receber_outros = outros_info["a_receber_outros"]

    caixa_livre = (
        round(float(row_ref["saldo_livre"]), 2)
        if row_ref.get("saldo_livre") is not None
        else None
    )
    caixa_livre_ant = (
        round(float(row_ant["saldo_livre"]), 2)
        if row_ant and row_ant.get("saldo_livre") is not None
        else None
    )

    pagbank = (
        round(float(row_ref["pagbank_a_receber"]), 2)
        if row_ref.get("pagbank_a_receber") is not None
        else None
    )
    pagbank_ant = (
        round(float(row_ant["pagbank_a_receber"]), 2)
        if row_ant and row_ant.get("pagbank_a_receber") is not None
        else None
    )

    if caixa_livre is not None or pagbank is not None or a_receber_outros is not None:
        caixa_total = round(
            (caixa_livre or 0.0) + (pagbank or 0.0) + (a_receber_outros or 0.0),
            2,
        )
    else:
        caixa_total = None

    if row_ant is not None and (
        caixa_livre_ant is not None or pagbank_ant is not None or a_receber_outros is not None
    ):
        caixa_total_ant: float | None = round(
            (caixa_livre_ant or 0.0) + (pagbank_ant or 0.0) + (a_receber_outros or 0.0),
            2,
        )
    else:
        caixa_total_ant = None

    # Próximo dia negativo & StatusCaixa
    proximo_neg: dict[str, Any] | None = None
    dias_ate_neg: int | None = None

    if caixa_livre is not None and caixa_livre < 0:
        proximo_neg = {"data": dia_ref_iso, "valor": caixa_livre}
        dias_ate_neg = 0
    else:
        for r in registros:
            d_r = dt.date.fromisoformat(r["data"])
            if d_r < hoje:
                continue
            sl = r.get("saldo_livre")
            if sl is not None and float(sl) < 0:
                proximo_neg = {"data": r["data"], "valor": round(float(sl), 2)}
                dias_ate_neg = max(0, (d_r - hoje).days)
                break

    if caixa_livre is None:
        status_caixa = "SEM DADO"
    elif dias_ate_neg == 0:
        status_caixa = "CAIXA NEGATIVO"
    elif dias_ate_neg is not None and dias_ate_neg <= 7:
        status_caixa = "ATENÇÃO 7 DIAS"
    else:
        status_caixa = "CAIXA ESTÁVEL"

    # Tabelas de curto prazo
    ultimos_8 = registros[max(0, idx_ref - 7) : idx_ref + 1]
    previsao_14 = filtrar_previsao_horizonte(registros, dia_ref, dias=14)["registros"]
    previsao_30 = filtrar_previsao_horizonte(registros, dia_ref, dias=30)["registros"]

    # Antecipações Mês Corrente (somente da aba Caixa, mês de dia_ref — sem mistura!)
    prefixo_mes_corrente = dia_ref.strftime("%Y-%m")
    rows_mes_corrente = [r for r in registros if str(r["data"]).startswith(prefixo_mes_corrente)]
    ant_bruto = round(sum(float(r.get("antecipacoes_bruto") or 0.0) for r in rows_mes_corrente), 2)
    ant_liq = round(sum(float(r.get("antecipacoes_credito") or 0.0) for r in rows_mes_corrente), 2)
    ant_juros = round(ant_bruto - ant_liq, 2)

    # Antecipações Mês Fechado (somente da aba Saldos, último mês fechado — sem mistura!)
    ant_saldos_lojas = _encontrar_valor_conta(
        saldos_ultimo_mes,
        termos_obrigatorios=("ANTECIPAC", "PAGSEGURO"),
        excluir_termos=("TAXA",),
    )
    taxa_saldos_lojas = _encontrar_valor_conta(
        saldos_ultimo_mes,
        termos_obrigatorios=("TAXA", "ANTECIPAC"),
    )

    return {
        "ref_date": hoje.isoformat(),
        "dia_ref": dia_ref_iso,
        "dia_anterior": row_ant["data"] if row_ant else None,
        "ultimo_mes_saldos": ultimo_mes_saldos,
        "caixa_livre": caixa_livre,
        "caixa_livre_delta_pct": _delta_pct(caixa_livre, caixa_livre_ant),
        "pagbank_a_receber": pagbank,
        "pagbank_delta_pct": _delta_pct(pagbank, pagbank_ant),
        "a_receber_outros": a_receber_outros,
        "a_receber_outros_detalhe": outros_info,
        "caixa_total": caixa_total,
        "caixa_total_delta_pct": _delta_pct(caixa_total, caixa_total_ant),
        "dias_ate_negativo": dias_ate_neg,
        "proximo_dia_negativo": proximo_neg,
        "status_caixa": status_caixa,
        "ultimos_8_dias": ultimos_8,
        "previsao_14_dias": previsao_14,
        "previsao_30_dias": previsao_30,
        "antecipacoes_mes_corrente": {
            "mes_ano": dia_ref.strftime("%m/%Y"),
            "bruto": ant_bruto,
            "liquido": ant_liq,
            "juros": ant_juros,
        },
        "antecipacoes_mes_fechado": {
            "mes_ano": ultimo_mes_saldos,
            "antecipacoes_pagseguro_lojas": ant_saldos_lojas,
            "taxa_antecipacao_pagseguro_lojas": taxa_saldos_lojas,
        },
    }


def _carregar_faturamento_e_cmv_mes(
    conn: sqlite3.Connection,
    mes_ano: str,
) -> tuple[str | None, float | None, float | None]:
    """Lê Faturamento e CMV (Toda a Rede, líquido de CMV ANA) do último corte do mês."""
    if not _tabela_existe(conn, "resultados_consolidados"):
        return None, None, None
    datas = [
        str(r[0])
        for r in conn.execute(
            'SELECT DISTINCT "Data Fim" FROM resultados_consolidados WHERE "Data Fim" LIKE ?',
            (f"%/{mes_ano}",),
        ).fetchall()
        if r[0]
    ]
    if not datas:
        return None, None, None

    def _sort_data_br(d_br: str) -> tuple[int, int, int]:
        p = d_br.split("/")
        return (int(p[2]), int(p[1]), int(p[0])) if len(p) == 3 else (0, 0, 0)

    data_corte = sorted(datas, key=_sort_data_br)[-1]
    row = conn.execute(
        """
        SELECT
            ROUND(SUM("Venda Total"), 2) AS faturamento,
            ROUND(SUM("CMV Revenda" + "CMV Requisicao Final"), 2) AS cmv
        FROM resultados_consolidados
        WHERE "Data Fim" = ?
        """,
        (data_corte,),
    ).fetchone()
    if not row or (row[0] is None and row[1] is None):
        return data_corte, None, None
    fat = round(float(row[0] or 0.0), 2)
    cmv = round(float(row[1] or 0.0), 2)
    return data_corte, fat, cmv


def _carregar_pessoal_mes(
    conn: sqlite3.Connection,
    mes_ano: str,
) -> dict[str, float | None]:
    """Calcula Pessoal = DESPESAS_PESSOAL + ENCARGOS_PESSOAL (critério 1A, sem alterar config.py)."""
    if not _tabela_existe(conn, "fluxo_caixa_consolidado"):
        return {"total": None, "despesas_pessoal": None, "encargos_pessoal": None}
    rows = conn.execute(
        """
        SELECT Macro_Categoria, "Valor (R$)"
        FROM fluxo_caixa_consolidado
        WHERE "Mês/Ano" = ? AND Macro_Categoria IN ('DESPESAS_PESSOAL', 'ENCARGOS_PESSOAL')
        """,
        (mes_ano,),
    ).fetchall()
    if not rows:
        return {"total": None, "despesas_pessoal": None, "encargos_pessoal": None}
    mapa = {str(m): round(abs(float(v or 0.0)), 2) for m, v in rows}
    dp = mapa.get("DESPESAS_PESSOAL", 0.0)
    ep = mapa.get("ENCARGOS_PESSOAL", 0.0)
    return {
        "total": round(dp + ep, 2),
        "despesas_pessoal": dp,
        "encargos_pessoal": ep,
    }


def carregar_bloco_mensal(
    db_path: Path | str | None = None,
    *,
    mes_ano: str | None = None,
    incluir_mom: bool = True,
) -> dict[str, Any]:
    """Consolida Bloco Mensal em fonte única (FCerta + Conta Azul + Saldos + Gestores inputs)."""
    caminho = _resolver_db(db_path)
    if not caminho.exists():
        return {"mes_ano": mes_ano, "disponivel": False}

    conn = conectar_sqlite(caminho, readonly=True)
    try:
        mes_alvo = mes_ano or _carregar_ultimo_mes_saldos(conn)
        if not mes_alvo and _tabela_existe(conn, "resultados_consolidados"):
            datas = [
                str(r[0])
                for r in conn.execute(
                    'SELECT DISTINCT "Data Fim" FROM resultados_consolidados'
                ).fetchall()
                if r[0] and len(str(r[0]).split("/")) == 3
            ]
            if datas:
                meses_res = sorted(
                    {f"{d.split('/')[1]}/{d.split('/')[2]}" for d in datas},
                    key=_chave_mes_ano,
                )
                mes_alvo = meses_res[-1]

        if not mes_alvo:
            return {"mes_ano": None, "disponivel": False}

        data_corte, faturamento, cmv = _carregar_faturamento_e_cmv_mes(conn, mes_alvo)
        pessoal_info = _carregar_pessoal_mes(conn, mes_alvo)
        pessoal = pessoal_info["total"]

        # Fórmulas: fonte primária fcerta_formulas_mensais; fallback explícito gestores_inputs_mensais
        formulas_val: int | None = None
        formulas_origem = "indisponivel"
        formulas_fallback = False

        if _tabela_existe(conn, "fcerta_formulas_mensais"):
            row_f = conn.execute(
                "SELECT qtde_formulas, origem FROM fcerta_formulas_mensais WHERE mes_ano = ?",
                (mes_alvo,),
            ).fetchone()
            if row_f and row_f[0] is not None:
                formulas_val = int(row_f[0])
                formulas_origem = str(row_f[1] or "fcerta_formulas_mensais")
                formulas_fallback = False

        inputs_map: dict[str, float | None] = {}
        meta_planilha: dict[str, str | None] = {
            "atualizado_em_planilha": None,
            "atualizado_por": None,
        }
        if _tabela_existe(conn, "gestores_inputs_mensais"):
            rows_in = conn.execute(
                """
                SELECT indicador, valor, atualizado_em_planilha, atualizado_por
                FROM gestores_inputs_mensais
                WHERE mes_ano = ?
                """,
                (mes_alvo,),
            ).fetchall()
            for ind, val, att_em, att_por in rows_in:
                inputs_map[str(ind)] = round(float(val), 2) if val is not None else None
                if att_em and not meta_planilha["atualizado_em_planilha"]:
                    meta_planilha["atualizado_em_planilha"] = str(att_em)
                if att_por and not meta_planilha["atualizado_por"]:
                    meta_planilha["atualizado_por"] = str(att_por)

        if formulas_val is None and inputs_map.get("Fórmulas") is not None:
            formulas_val = int(round(float(inputs_map["Fórmulas"])))
            formulas_origem = "gestores_inputs_mensais (fallback)"
            formulas_fallback = True

        saldos_mes = _carregar_saldos_do_mes(conn, mes_alvo)
    finally:
        conn.close()

    estoque_total = _encontrar_valor_conta(
        saldos_mes,
        termos_obrigatorios=("ESTOQUE",),
    )
    compras_pagas = _encontrar_valor_conta(
        saldos_mes,
        termos_obrigatorios=("COMPRAS", "PAGAS"),
    )
    itens_dividas = [it for it in saldos_mes if it.get("secao") == "DIVIDAS"]
    total_dividas = _encontrar_valor_conta(
        itens_dividas,
        termos_obrigatorios=("TOTAL",),
        eh_total=1,
    )
    if total_dividas is None and itens_dividas:
        total_dividas = round(
            sum(float(it["valor"] or 0.0) for it in itens_dividas if int(it["eh_total"] or 0) == 0),
            2,
        )
    antecipacoes_pagseguro_lojas = _encontrar_valor_conta(
        saldos_mes,
        termos_obrigatorios=("ANTECIPAC", "PAGSEGURO"),
        excluir_termos=("TAXA",),
    )
    taxa_antecipacao_pagseguro_lojas = _encontrar_valor_conta(
        saldos_mes,
        termos_obrigatorios=("TAXA", "ANTECIPAC"),
    )
    itens_receber = [it for it in saldos_mes if it.get("secao") == "CAIXA_A_RECEBER"]
    total_a_receber_saldos = calcular_a_receber_outros(itens_receber)["total_a_receber"]

    pedidos_qiv = inputs_map.get("Pedidos - QIV")
    perda_estoque = inputs_map.get("Perda de estoque")
    pessoas = inputs_map.get("Pessoas")
    fornecedores_a_pagar = inputs_map.get("Fornecedores a pagar")

    contas_a_receber_input = inputs_map.get("Contas a receber")
    if contas_a_receber_input is not None:
        contas_a_receber = contas_a_receber_input
        contas_a_receber_origem = "gestores_inputs_mensais"
    elif total_a_receber_saldos is not None:
        contas_a_receber = total_a_receber_saldos
        contas_a_receber_origem = "saldos_patrimoniais_mensais (fallback)"
    else:
        contas_a_receber = None
        contas_a_receber_origem = "indisponivel"

    # Derivados
    pessoal_por_formula = _safe_div(
        pessoal,
        float(formulas_val) if formulas_val is not None else None,
    )
    faturamento_por_pessoa = _safe_div(faturamento, pessoas)
    prazo_estoque = _safe_div(estoque_total, cmv, fator=30.0)
    prazo_pagamento = _safe_div(fornecedores_a_pagar, pedidos_qiv, fator=30.0)
    prazo_recebimento = _safe_div(contas_a_receber, faturamento, fator=30.0)

    if (
        prazo_estoque is not None
        and prazo_recebimento is not None
        and prazo_pagamento is not None
    ):
        ciclo_financeiro: float | None = round(
            prazo_estoque + prazo_recebimento - prazo_pagamento,
            2,
        )
    else:
        ciclo_financeiro = None

    pessoal_pct_faturamento = (
        round((pessoal / faturamento) * 100.0, 2)
        if (pessoal is not None and faturamento is not None and faturamento > 0)
        else None
    )

    comparativo_mom: dict[str, Any] = {
        "mes_anterior": None,
        "pessoal_pct_faturamento": pessoal_pct_faturamento,
        "faturamento_mom_pct": None,
        "cmv_mom_pct": None,
        "pessoal_mom_pct": None,
        "pessoal_por_formula_mom_pct": None,
        "faturamento_por_pessoa_mom_pct": None,
        "pedidos_qiv_mom_pct": None,
        "compras_pagas_mom_pct": None,
        "estoque_total_mom_pct": None,
        "perda_estoque_mom_pct": None,
        "total_dividas_mom_pct": None,
        "antecipacoes_pagseguro_lojas_mom_pct": None,
        "taxa_antecipacao_pagseguro_lojas_mom_pct": None,
        "prazo_estoque_delta_dias": None,
        "prazo_pagamento_delta_dias": None,
        "prazo_recebimento_delta_dias": None,
        "ciclo_financeiro_delta_dias": None,
    }

    if incluir_mom:
        mes_ant = mes_anterior_mm_aaaa(mes_alvo)
        if mes_ant:
            bloco_ant = carregar_bloco_mensal(caminho, mes_ano=mes_ant, incluir_mom=False)
            if bloco_ant.get("disponivel"):
                ant_deriv = bloco_ant.get("derivados") or {}

                def _diff_dias(a: float | None, b: float | None) -> float | None:
                    if a is None or b is None:
                        return None
                    return round(float(a) - float(b), 1)

                comparativo_mom.update(
                    {
                        "mes_anterior": mes_ant,
                        "faturamento_mom_pct": _delta_pct(faturamento, bloco_ant.get("faturamento")),
                        "cmv_mom_pct": _delta_pct(cmv, bloco_ant.get("cmv")),
                        "pessoal_mom_pct": _delta_pct(pessoal, bloco_ant.get("pessoal")),
                        "pessoal_por_formula_mom_pct": _delta_pct(
                            pessoal_por_formula, ant_deriv.get("pessoal_por_formula")
                        ),
                        "faturamento_por_pessoa_mom_pct": _delta_pct(
                            faturamento_por_pessoa, ant_deriv.get("faturamento_por_pessoa")
                        ),
                        "pedidos_qiv_mom_pct": _delta_pct(pedidos_qiv, bloco_ant.get("pedidos_qiv")),
                        "compras_pagas_mom_pct": _delta_pct(compras_pagas, bloco_ant.get("compras_pagas")),
                        "estoque_total_mom_pct": _delta_pct(estoque_total, bloco_ant.get("estoque_total")),
                        "perda_estoque_mom_pct": _delta_pct(perda_estoque, bloco_ant.get("perda_estoque")),
                        "total_dividas_mom_pct": _delta_pct(total_dividas, bloco_ant.get("total_dividas")),
                        "antecipacoes_pagseguro_lojas_mom_pct": _delta_pct(
                            antecipacoes_pagseguro_lojas,
                            bloco_ant.get("antecipacoes_pagseguro_lojas"),
                        ),
                        "taxa_antecipacao_pagseguro_lojas_mom_pct": _delta_pct(
                            taxa_antecipacao_pagseguro_lojas,
                            bloco_ant.get("taxa_antecipacao_pagseguro_lojas"),
                        ),
                        "prazo_estoque_delta_dias": _diff_dias(
                            prazo_estoque, ant_deriv.get("prazo_estoque")
                        ),
                        "prazo_pagamento_delta_dias": _diff_dias(
                            prazo_pagamento, ant_deriv.get("prazo_pagamento")
                        ),
                        "prazo_recebimento_delta_dias": _diff_dias(
                            prazo_recebimento, ant_deriv.get("prazo_recebimento")
                        ),
                        "ciclo_financeiro_delta_dias": _diff_dias(
                            ciclo_financeiro, ant_deriv.get("ciclo_financeiro")
                        ),
                    }
                )

    return {
        "mes_ano": mes_alvo,
        "disponivel": True,
        "data_corte_fcerta": data_corte,
        "faturamento": faturamento,
        "cmv": cmv,
        "pessoal": pessoal,
        "pessoal_detalhe": pessoal_info,
        "formulas": formulas_val,
        "formulas_origem": formulas_origem,
        "formulas_fallback": formulas_fallback,
        "pedidos_qiv": pedidos_qiv,
        "perda_estoque": perda_estoque,
        "pessoas": pessoas,
        "fornecedores_a_pagar": fornecedores_a_pagar,
        "contas_a_receber": contas_a_receber,
        "contas_a_receber_origem": contas_a_receber_origem,
        "estoque_total": estoque_total,
        "compras_pagas": compras_pagas,
        "total_dividas": total_dividas,
        "antecipacoes_pagseguro_lojas": antecipacoes_pagseguro_lojas,
        "taxa_antecipacao_pagseguro_lojas": taxa_antecipacao_pagseguro_lojas,
        "derivados": {
            "pessoal_por_formula": pessoal_por_formula,
            "faturamento_por_pessoa": faturamento_por_pessoa,
            "prazo_estoque": prazo_estoque,
            "prazo_pagamento": prazo_pagamento,
            "prazo_recebimento": prazo_recebimento,
            "ciclo_financeiro": ciclo_financeiro,
        },
        "comparativo_mom": comparativo_mom,
        "metadados_planilha": meta_planilha,
    }


def carregar_patrimonio_e_dividas(
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Consolida série histórica patrimonial (12/2022 → atual) e dívidas abertas por credor."""
    caminho = _resolver_db(db_path)
    vazio = {
        "meses": [],
        "ultimo_mes": None,
        "serie_historica": [],
        "recebiveis_por_adquirente": {},
        "dividas_por_credor": {},
        "dividas_ultimo_mes": [],
        "recebiveis_ultimo_mes": [],
    }
    if not caminho.exists():
        return vazio

    conn = conectar_sqlite(caminho, readonly=True)
    try:
        if not _tabela_existe(conn, "saldos_patrimoniais_mensais"):
            return vazio
        cur = conn.execute(
            """
            SELECT mes_ano, secao, conta, valor, eh_total, eh_pagseguro, eh_mercado_livre
            FROM saldos_patrimoniais_mensais
            """
        )
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        conn.close()

    if not rows:
        return vazio

    por_mes: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        por_mes.setdefault(str(r["mes_ano"]), []).append(r)

    meses_ord = sorted(por_mes.keys(), key=_chave_mes_ano)
    serie_historica: list[dict[str, Any]] = []
    recebiveis_por_adquirente: dict[str, list[dict[str, Any]]] = {}
    dividas_por_credor: dict[str, list[dict[str, Any]]] = {}

    for m in meses_ord:
        itens = por_mes[m]
        itens_livre = [it for it in itens if it.get("secao") == "CAIXA_LIVRE"]
        itens_receber = [it for it in itens if it.get("secao") == "CAIXA_A_RECEBER"]
        itens_dividas = [it for it in itens if it.get("secao") == "DIVIDAS"]

        caixa_bancario = _encontrar_valor_conta(
            itens_livre,
            termos_obrigatorios=("TOTAL",),
            eh_total=1,
        )
        if caixa_bancario is None and itens_livre:
            caixa_bancario = round(
                sum(float(it["valor"] or 0.0) for it in itens_livre if int(it["eh_total"] or 0) == 0),
                2,
            )

        rec_info = calcular_a_receber_outros(itens_receber)

        total_dividas = _encontrar_valor_conta(
            itens_dividas,
            termos_obrigatorios=("TOTAL",),
            eh_total=1,
        )
        if total_dividas is None and itens_dividas:
            total_dividas = round(
                sum(float(it["valor"] or 0.0) for it in itens_dividas if int(it["eh_total"] or 0) == 0),
                2,
            )

        posicao_liquida = _encontrar_valor_conta(
            itens,
            secao="RESUMO",
            termos_obrigatorios=("SALDO",),
        )
        if posicao_liquida is None and caixa_bancario is not None:
            posicao_liquida = round(
                (caixa_bancario or 0.0)
                + (rec_info["total_a_receber"] or 0.0)
                - abs(total_dividas or 0.0),
                2,
            )

        estoque_total = _encontrar_valor_conta(itens, termos_obrigatorios=("ESTOQUE",))
        compras_pagas = _encontrar_valor_conta(itens, termos_obrigatorios=("COMPRAS", "PAGAS"))

        serie_historica.append(
            {
                "mes_ano": m,
                "caixa_bancario": caixa_bancario,
                "a_receber_total": rec_info["total_a_receber"],
                "a_receber_pagseguro": rec_info["soma_pagseguro"],
                "a_receber_outros": rec_info["a_receber_outros"],
                "estoque_total": estoque_total,
                "compras_pagas": compras_pagas,
                "total_dividas": total_dividas,
                "posicao_liquida": posicao_liquida,
            }
        )

        rec_det = sorted(
            [
                {
                    "conta": it["conta"],
                    "valor": round(float(it["valor"]), 2),
                    "eh_pagseguro": bool(it["eh_pagseguro"]),
                    "eh_mercado_livre": bool(it["eh_mercado_livre"]),
                }
                for it in itens_receber
                if int(it.get("eh_total") or 0) == 0 and it.get("valor") is not None
            ],
            key=lambda x: -abs(x["valor"]),
        )
        recebiveis_por_adquirente[m] = rec_det

        div_det = sorted(
            [
                {
                    "credor": it["conta"],
                    "valor": round(float(it["valor"]), 2),
                }
                for it in itens_dividas
                if int(it.get("eh_total") or 0) == 0
                and it.get("valor") is not None
                and abs(float(it["valor"])) > 0.005
            ],
            key=lambda x: -abs(x["valor"]),
        )
        dividas_por_credor[m] = div_det

    ultimo = meses_ord[-1]
    return {
        "meses": meses_ord,
        "ultimo_mes": ultimo,
        "serie_historica": serie_historica,
        "recebiveis_por_adquirente": recebiveis_por_adquirente,
        "dividas_por_credor": dividas_por_credor,
        "dividas_ultimo_mes": dividas_por_credor.get(ultimo, []),
        "recebiveis_ultimo_mes": recebiveis_por_adquirente.get(ultimo, []),
    }


def carregar_ultimo_sync_tesouraria(
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Lê o registro mais recente de tesouraria_sync_log em modo somente leitura."""
    caminho = _resolver_db(db_path)
    if not caminho.exists():
        return None
    conn = conectar_sqlite(caminho, readonly=True)
    try:
        if not _tabela_existe(conn, "tesouraria_sync_log"):
            return None
        row = conn.execute(
            """
            SELECT id, executado_em, status, linhas_caixa, linhas_saldos, meses_saldos, mensagem
            FROM tesouraria_sync_log
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return {
        "id": int(row[0]),
        "executado_em": str(row[1] or ""),
        "status": str(row[2] or ""),
        "linhas_caixa": int(row[3] or 0),
        "linhas_saldos": int(row[4] or 0),
        "meses_saldos": int(row[5] or 0),
        "mensagem": str(row[6] or ""),
    }
