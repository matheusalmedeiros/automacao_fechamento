"""
Bloco 4 — Análise de Variação, Risco e Monitoramento de Recorrências (FP&A Caixa).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Set

import pandas as pd

from src.conciliador_caixa import mes_anterior
from src.plano_contas import (
    JANELA_RECORRENCIA_MESES,
    LIMIAR_VARIACAO_ABS,
    LIMIAR_VARIACAO_PCT,
    LIMITE_ALTO_RISCO,
    MIN_APARICOES_RECORRENCIA,
    PREFIXOS_RECORRENTES,
    SEMENTE_CHAVES_LOWER,
    SEMENTE_FORNECEDORES_RECORRENTES,
    TOLERANCIA_ZERAMENTO,
    classificar_grupo_ax,
    resolver_chave_fornecedor,
    rotulo_canonico_ax,
)
from src.utils import configurar_logger

logger = configurar_logger("analise_risco_caixa")


@dataclass
class AnaliseRiscoResultado:
    omissoes: pd.DataFrame
    flutuacoes: pd.DataFrame
    alto_risco: pd.DataFrame
    matriz: pd.DataFrame
    mes_ano: str


def normalizar_chave_fornecedor(texto: str) -> str:
    """Normaliza texto de fornecedor/descrição para chave de agregação."""
    chave, _ = resolver_chave_fornecedor(texto)
    return chave


def _ordenar_meses(meses: List[str]) -> List[str]:
    return sorted(meses, key=lambda m: pd.to_datetime(m, format="%m/%Y", errors="coerce"))


def _meses_continuos_ano(ano: int, mes_fim: int) -> List[str]:
    """Gera MM/YYYY de 01 até mes_fim no ano informado."""
    mes_fim = max(1, min(int(mes_fim), 12))
    return [f"{m:02d}/{int(ano)}" for m in range(1, mes_fim + 1)]


def _meses_anteriores(mes_ano: str, n: int) -> List[str]:
    meses = []
    atual = mes_ano
    for _ in range(n):
        atual = mes_anterior(atual)
        meses.append(atual)
    return meses


def _preparar_historico(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=[
            "mes_ano", "descricao", "chave_fornecedor", "rotulo_fornecedor", "valor",
            "codigo_conta", "data_pagamento", "centro_custo", "origem",
        ])
    out = df.copy()
    if "descricao" not in out.columns:
        out["descricao"] = out.get("conta_analitica", pd.Series([""] * len(out))).astype(str)
    out["descricao"] = out["descricao"].fillna("").astype(str)
    resolvidos = out["descricao"].apply(resolver_chave_fornecedor)
    out["chave_fornecedor"] = resolvidos.apply(lambda t: t[0])
    out["rotulo_fornecedor"] = resolvidos.apply(lambda t: t[1])
    out["valor"] = pd.to_numeric(out["valor"], errors="coerce").fillna(0.0)
    out = out[out["chave_fornecedor"] != ""].copy()
    return out


def _eh_chave_semente(chave: str, rotulo: str = "") -> bool:
    """Verdadeiro se a chave canônica ou o rótulo pertence à semente / prefixos recorrentes."""
    chave_l = (chave or "").lower()
    if chave_l in SEMENTE_CHAVES_LOWER:
        return True
    for semente in SEMENTE_FORNECEDORES_RECORRENTES:
        if semente.lower() == chave_l or semente.lower() in chave_l:
            return True
    texto = f"{chave} {rotulo}".strip()
    texto_lower = texto.lower()
    for prefixo in PREFIXOS_RECORRENTES:
        p = prefixo.lower()
        if texto_lower.startswith(p) or f" {p}" in f" {texto_lower}":
            return True
        if texto.upper().startswith(prefixo.upper()):
            return True
    return False


def detectar_omissoes_recorrentes(df_hist: pd.DataFrame, mes_ano: str) -> pd.DataFrame:
    """
    Rastreador de despesas recorrentes: semente + dinâmicos (2 dos últimos 3 meses)
    ausentes ou zerados no mês de apuração.
    """
    df = _preparar_historico(df_hist)
    if df.empty:
        return pd.DataFrame(columns=[
            "fornecedor", "chave_fornecedor", "origem_regra",
            "meses_presentes", "valor_medio_hist", "valor_mes_atual", "status",
        ])

    agg = (
        df.groupby(["chave_fornecedor", "mes_ano"], as_index=False)
        .agg(
            valor=("valor", "sum"),
            descricao=("descricao", "first"),
            rotulo_fornecedor=("rotulo_fornecedor", "first"),
        )
    )

    meses_janela = _meses_anteriores(mes_ano, JANELA_RECORRENCIA_MESES)
    hist_janela = agg[agg["mes_ano"].isin(meses_janela)].copy()
    atual = agg[agg["mes_ano"] == mes_ano]

    # Dinâmicos: aparecem em >= MIN meses da janela com |valor| > 0
    if not hist_janela.empty:
        positivos = hist_janela[hist_janela["valor"].abs() > TOLERANCIA_ZERAMENTO]
        contagem = positivos.groupby("chave_fornecedor").agg(
            aparicoes=("mes_ano", "nunique"),
            valor_medio_hist=("valor", "mean"),
            descricao=("descricao", "first"),
            rotulo_fornecedor=("rotulo_fornecedor", "first"),
            meses_presentes=("mes_ano", lambda s: ", ".join(_ordenar_meses(s.unique().tolist()))),
        ).reset_index()
        dinamicos = contagem[contagem["aparicoes"] >= MIN_APARICOES_RECORRENCIA]
    else:
        dinamicos = pd.DataFrame(columns=[
            "chave_fornecedor", "aparicoes", "valor_medio_hist", "descricao",
            "rotulo_fornecedor", "meses_presentes",
        ])

    # Semente: chave canônica já resolvida — compara direto com o catálogo
    chaves_semente: Set[str] = set()
    rotulos_semente = {}
    for _, row in agg.iterrows():
        chave = row["chave_fornecedor"]
        rotulo = row.get("rotulo_fornecedor") or row["descricao"]
        if _eh_chave_semente(chave, rotulo):
            chaves_semente.add(chave)
            rotulos_semente[chave] = rotulo

    mapa_atual = dict(zip(atual["chave_fornecedor"], atual["valor"])) if not atual.empty else {}

    registros = []
    # Dinâmicos omitidos
    for _, row in dinamicos.iterrows():
        chave = row["chave_fornecedor"]
        valor_atual = float(mapa_atual.get(chave, 0.0))
        if abs(valor_atual) <= TOLERANCIA_ZERAMENTO:
            registros.append({
                "fornecedor": row.get("rotulo_fornecedor") or row["descricao"],
                "chave_fornecedor": chave,
                "origem_regra": "DINAMICO",
                "meses_presentes": row["meses_presentes"],
                "valor_medio_hist": round(float(row["valor_medio_hist"]), 2),
                "valor_mes_atual": round(valor_atual, 2),
                "status": "ALERTA",
            })

    # Semente omitida
    for chave in chaves_semente:
        if chave in {r["chave_fornecedor"] for r in registros}:
            continue
        valor_atual = float(mapa_atual.get(chave, 0.0))
        if abs(valor_atual) > TOLERANCIA_ZERAMENTO:
            continue
        hist_chave = hist_janela[hist_janela["chave_fornecedor"] == chave]
        if hist_chave.empty:
            # Semente vista em algum mês do histórico geral, mas não na janela —
            # ainda assim alerta se esteve em qualquer mês anterior e falta no atual
            hist_geral = agg[(agg["chave_fornecedor"] == chave) & (agg["mes_ano"] != mes_ano)]
            if hist_geral.empty:
                continue
            meses_txt = ", ".join(_ordenar_meses(hist_geral["mes_ano"].unique().tolist()))
            media = float(hist_geral["valor"].mean())
        else:
            meses_txt = ", ".join(_ordenar_meses(hist_chave["mes_ano"].unique().tolist()))
            media = float(hist_chave["valor"].mean())
        registros.append({
            "fornecedor": rotulos_semente.get(chave, chave),
            "chave_fornecedor": chave,
            "origem_regra": "SEMENTE",
            "meses_presentes": meses_txt,
            "valor_medio_hist": round(media, 2),
            "valor_mes_atual": round(valor_atual, 2),
            "status": "ALERTA",
        })

    if not registros:
        return pd.DataFrame(columns=[
            "fornecedor", "chave_fornecedor", "origem_regra",
            "meses_presentes", "valor_medio_hist", "valor_mes_atual", "status",
        ])
    return pd.DataFrame(registros).sort_values("valor_medio_hist", key=lambda s: s.abs(), ascending=False)


def detectar_flutuacoes(df_hist: pd.DataFrame, mes_ano: str) -> pd.DataFrame:
    """Flutuação mês atual vs anterior: |Δ%| > 30% E |ΔR$| > 2000."""
    df = _preparar_historico(df_hist)
    mes_ant = mes_anterior(mes_ano)
    if df.empty:
        return pd.DataFrame(columns=[
            "fornecedor", "chave_fornecedor", "codigo_conta",
            "mes_anterior", "mes_atual", "valor_ant", "valor_at",
            "delta_pct", "delta_abs", "status",
        ])

    agg = df.groupby(["chave_fornecedor", "mes_ano"], as_index=False).agg(
        valor=("valor", "sum"),
        descricao=("descricao", "first"),
        rotulo_fornecedor=("rotulo_fornecedor", "first"),
        codigo_conta=("codigo_conta", "first"),
    )
    atual = agg[agg["mes_ano"] == mes_ano][
        ["chave_fornecedor", "valor", "descricao", "rotulo_fornecedor", "codigo_conta"]
    ].rename(columns={"valor": "valor_at"})
    anterior = agg[agg["mes_ano"] == mes_ant][["chave_fornecedor", "valor"]].rename(
        columns={"valor": "valor_ant"}
    )
    if atual.empty and anterior.empty:
        return pd.DataFrame(columns=[
            "fornecedor", "chave_fornecedor", "codigo_conta",
            "mes_anterior", "mes_atual", "valor_ant", "valor_at",
            "delta_pct", "delta_abs", "status",
        ])

    merged = atual.merge(anterior, on="chave_fornecedor", how="outer").fillna({
        "valor_at": 0.0, "valor_ant": 0.0, "descricao": "",
        "rotulo_fornecedor": "", "codigo_conta": "",
    })
    if "rotulo_fornecedor" in merged.columns:
        merged["rotulo_fornecedor"] = merged["rotulo_fornecedor"].fillna(merged["chave_fornecedor"])
    if "descricao" in merged.columns:
        merged["descricao"] = merged["descricao"].fillna(merged["chave_fornecedor"])

    alertas = []
    for _, row in merged.iterrows():
        at = float(row["valor_at"])
        ant = float(row["valor_ant"])
        delta = at - ant
        if ant == 0:
            pct = 1.0 if at != 0 else 0.0
        else:
            pct = delta / abs(ant)
        if abs(pct) > LIMIAR_VARIACAO_PCT and abs(delta) > LIMIAR_VARIACAO_ABS:
            alertas.append({
                "fornecedor": row.get("rotulo_fornecedor") or row.get("descricao") or row["chave_fornecedor"],
                "chave_fornecedor": row["chave_fornecedor"],
                "codigo_conta": row.get("codigo_conta", ""),
                "mes_anterior": mes_ant,
                "mes_atual": mes_ano,
                "valor_ant": round(ant, 2),
                "valor_at": round(at, 2),
                "delta_pct": round(pct * 100, 1),
                "delta_abs": round(delta, 2),
                "status": "ALERTA",
            })

    if not alertas:
        return pd.DataFrame(columns=[
            "fornecedor", "chave_fornecedor", "codigo_conta",
            "mes_anterior", "mes_atual", "valor_ant", "valor_at",
            "delta_pct", "delta_abs", "status",
        ])
    return pd.DataFrame(alertas).sort_values("delta_abs", key=lambda s: s.abs(), ascending=False)


def detectar_alto_risco(df_hist: pd.DataFrame, mes_ano: str) -> pd.DataFrame:
    """Transações individuais do mês com |valor| >= LIMITE_ALTO_RISCO."""
    df = _preparar_historico(df_hist)
    if df.empty:
        return pd.DataFrame(columns=[
            "data_pagamento", "descricao", "codigo_conta", "centro_custo", "valor", "origem",
        ])
    mes = df[df["mes_ano"] == mes_ano].copy()
    risco = mes[mes["valor"].abs() >= LIMITE_ALTO_RISCO].copy()
    cols = ["data_pagamento", "descricao", "codigo_conta", "centro_custo", "valor", "origem"]
    for c in cols:
        if c not in risco.columns:
            risco[c] = None
    return risco[cols].sort_values("valor", key=lambda s: s.abs(), ascending=False).reset_index(drop=True)


def construir_matriz_temporal(
    df_hist: pd.DataFrame,
    ordenar_por: str = "impacto",
    ano_filtro: Optional[int] = None,
) -> pd.DataFrame:
    """
    Pivot fornecedor x meses (MM/YYYY) com coluna Saldo e linha rodapé Saldo.
    ordenar_por: 'impacto' (|Saldo| desc) ou 'alfabetica'.
    """
    df = _preparar_historico(df_hist)
    if df.empty:
        return pd.DataFrame()

    if ano_filtro is not None:
        df = df[df["mes_ano"].apply(
            lambda m: pd.to_datetime(m, format="%m/%Y", errors="coerce").year == ano_filtro
        )].copy()
        if df.empty:
            return pd.DataFrame()

    pivot = df.pivot_table(
        index="chave_fornecedor",
        columns="mes_ano",
        values="valor",
        aggfunc="sum",
        fill_value=0.0,
    )
    # Rótulo canônico (catálogo Ax/semente) ou descrição limpa; fallback = chave
    rotulos = (
        df.groupby("chave_fornecedor")["rotulo_fornecedor"]
        .agg(lambda s: s.value_counts().index[0] if len(s) else "")
    )
    pivot.index = pivot.index.map(lambda k: rotulos.get(k, k) or k)
    pivot.index.name = "Fornecedor / Descrição"

    meses_ord = _ordenar_meses([c for c in pivot.columns])
    pivot = pivot.reindex(columns=meses_ord)
    pivot["Saldo"] = pivot.sum(axis=1)

    if ordenar_por == "alfabetica":
        pivot = pivot.sort_index(key=lambda s: s.astype(str).str.lower())
    else:
        pivot = pivot.reindex(pivot["Saldo"].abs().sort_values(ascending=False).index)

    # Linha rodapé
    totais = pivot.sum(axis=0)
    totais.name = "Saldo"
    pivot = pd.concat([pivot, totais.to_frame().T])
    return pivot


def construir_matrizes_ax_comparativas(
    df_lancamentos: pd.DataFrame,
    ano_filtro: Optional[int] = None,
) -> dict:
    """
    Monta pivots fornecedor × meses para AX_TECH, AX_MKT e AX_3OS.
    - Linhas agrupadas pela chave canônica Ax (ex.: Conta Azul, Tangerino).
    - Colunas em fila contínua 01..último mês do ano com dados (gaps = 0).
    - Retorna também ``_qtd``: mesma grade com contagem de lançamentos (útil para
      detectar vários pagamentos do mesmo item no mês, ex.: competências anteriores).
    """
    vazios = {
        "AX_TECH": pd.DataFrame(),
        "AX_MKT": pd.DataFrame(),
        "AX_3OS": pd.DataFrame(),
        "_qtd": {
            "AX_TECH": pd.DataFrame(),
            "AX_MKT": pd.DataFrame(),
            "AX_3OS": pd.DataFrame(),
        },
    }
    if df_lancamentos is None or df_lancamentos.empty:
        return vazios

    df = df_lancamentos.copy()
    if "descricao" not in df.columns:
        df["descricao"] = df.get("conta_analitica", pd.Series([""] * len(df))).astype(str)
    df["valor"] = pd.to_numeric(df["valor"], errors="coerce").fillna(0.0)
    df["rotulo_ax"] = df["descricao"].apply(rotulo_canonico_ax)
    df["grupo_ax"] = df["rotulo_ax"].apply(
        lambda r: classificar_grupo_ax(r) if r else None
    )
    df = df[df["grupo_ax"].notna() & df["rotulo_ax"].notna()].copy()
    if df.empty:
        return vazios

    if ano_filtro is not None:
        df = df[df["mes_ano"].apply(
            lambda m: pd.to_datetime(m, format="%m/%Y", errors="coerce").year == ano_filtro
        )].copy()
        if df.empty:
            return vazios

    # Último mês com dados no recorte → fila 01..mes_fim
    meses_presentes = _ordenar_meses(df["mes_ano"].dropna().unique().tolist())
    if not meses_presentes:
        return vazios
    if ano_filtro is not None:
        ultimo = meses_presentes[-1]
        mes_fim = int(pd.to_datetime(ultimo, format="%m/%Y").month)
        colunas_mes = _meses_continuos_ano(int(ano_filtro), mes_fim)
    else:
        # Sem filtro de ano: do primeiro ao último mês presente, preenchendo gaps
        primeiro = pd.to_datetime(meses_presentes[0], format="%m/%Y")
        ultimo = pd.to_datetime(meses_presentes[-1], format="%m/%Y")
        colunas_mes = []
        cursor = primeiro
        while cursor <= ultimo:
            colunas_mes.append(cursor.strftime("%m/%Y"))
            cursor += pd.DateOffset(months=1)

    resultado = {
        "_qtd": {
            "AX_TECH": pd.DataFrame(),
            "AX_MKT": pd.DataFrame(),
            "AX_3OS": pd.DataFrame(),
        },
    }
    for grupo in ("AX_TECH", "AX_MKT", "AX_3OS"):
        subset = df[df["grupo_ax"] == grupo]
        if subset.empty:
            resultado[grupo] = pd.DataFrame()
            continue

        pivot = subset.pivot_table(
            index="rotulo_ax",
            columns="mes_ano",
            values="valor",
            aggfunc="sum",
            fill_value=0.0,
        )
        pivot.index.name = "Fornecedor / Descrição"
        pivot = pivot.reindex(columns=colunas_mes, fill_value=0.0)
        pivot["Saldo"] = pivot.sum(axis=1)
        ordem = pivot["Saldo"].abs().sort_values(ascending=False).index
        pivot = pivot.reindex(ordem)

        totais = pivot.sum(axis=0)
        totais.name = "Saldo"
        resultado[grupo] = pd.concat([pivot, totais.to_frame().T])

        # Contagem de lançamentos (mesma ordem de linhas da matriz de valores)
        pivot_qtd = subset.pivot_table(
            index="rotulo_ax",
            columns="mes_ano",
            values="valor",
            aggfunc="count",
            fill_value=0,
        )
        pivot_qtd.index.name = "Fornecedor / Descrição"
        pivot_qtd = pivot_qtd.reindex(columns=colunas_mes, fill_value=0)
        pivot_qtd = pivot_qtd.reindex(ordem, fill_value=0)
        pivot_qtd["Saldo"] = pivot_qtd[colunas_mes].sum(axis=1)
        # Inteiros limpos
        pivot_qtd = pivot_qtd.astype(int)
        totais_qtd = pivot_qtd.sum(axis=0).astype(int)
        totais_qtd.name = "Saldo"
        resultado["_qtd"][grupo] = pd.concat([pivot_qtd, totais_qtd.to_frame().T])

    return resultado


def segregar_lancamentos_ax(
    df_lancamentos: pd.DataFrame,
    mes_ano: Optional[str] = None,
) -> dict:
    """
    Classifica lançamentos do extrato Conta Azul em AX_TECH / AX_MKT / AX_3OS
    a partir da descrição. Retorna dict com DataFrames e Series de totais.
    """
    vazios = {
        "AX_TECH": pd.DataFrame(),
        "AX_MKT": pd.DataFrame(),
        "AX_3OS": pd.DataFrame(),
        "totais": pd.Series({"AX_TECH": 0.0, "AX_MKT": 0.0, "AX_3OS": 0.0}),
    }
    if df_lancamentos is None or df_lancamentos.empty:
        return vazios

    df = df_lancamentos.copy()
    if mes_ano:
        df = df[df["mes_ano"] == mes_ano].copy()
    if df.empty:
        return vazios

    if "descricao" not in df.columns:
        df["descricao"] = df.get("conta_analitica", pd.Series([""] * len(df))).astype(str)

    df["valor"] = pd.to_numeric(df["valor"], errors="coerce").fillna(0.0)
    df["grupo_ax"] = df["descricao"].apply(classificar_grupo_ax)
    df_ax = df[df["grupo_ax"].notna()].copy()

    resultado = {
        "AX_TECH": df_ax[df_ax["grupo_ax"] == "AX_TECH"].copy(),
        "AX_MKT": df_ax[df_ax["grupo_ax"] == "AX_MKT"].copy(),
        "AX_3OS": df_ax[df_ax["grupo_ax"] == "AX_3OS"].copy(),
    }
    totais = pd.Series({
        "AX_TECH": float(resultado["AX_TECH"]["valor"].sum()) if not resultado["AX_TECH"].empty else 0.0,
        "AX_MKT": float(resultado["AX_MKT"]["valor"].sum()) if not resultado["AX_MKT"].empty else 0.0,
        "AX_3OS": float(resultado["AX_3OS"]["valor"].sum()) if not resultado["AX_3OS"].empty else 0.0,
    })
    resultado["totais"] = totais

    # Agregado por descrição para visão tabular limpa
    for grupo in ("AX_TECH", "AX_MKT", "AX_3OS"):
        gdf = resultado[grupo]
        if gdf.empty:
            continue
        cols_keep = [c for c in ["data_pagamento", "descricao", "codigo_conta", "centro_custo", "valor", "origem"] if c in gdf.columns]
        resultado[grupo] = (
            gdf[cols_keep]
            .sort_values("valor", key=lambda s: s.abs(), ascending=False)
            .reset_index(drop=True)
        )

    logger.info(
        f"Ax auto {mes_ano or 'todos'}: "
        f"Tech={len(resultado['AX_TECH'])} Mkt={len(resultado['AX_MKT'])} "
        f"3os={len(resultado['AX_3OS'])}"
    )
    return resultado


def executar_analise_risco_caixa(
    df_historico: pd.DataFrame,
    mes_ano: str,
    ordenar_matriz: str = "impacto",
    ano_filtro: Optional[int] = None,
) -> AnaliseRiscoResultado:
    """Executa as 4 regras do Bloco 4 sobre o histórico de lançamentos."""
    logger.info(f"Bloco 4 — análise de risco/recorrências para {mes_ano}.")
    omissoes = detectar_omissoes_recorrentes(df_historico, mes_ano)
    flutuacoes = detectar_flutuacoes(df_historico, mes_ano)
    alto_risco = detectar_alto_risco(df_historico, mes_ano)
    matriz = construir_matriz_temporal(df_historico, ordenar_por=ordenar_matriz, ano_filtro=ano_filtro)
    logger.info(
        f"Bloco 4 {mes_ano}: {len(omissoes)} omissões, "
        f"{len(flutuacoes)} flutuações, {len(alto_risco)} alto risco, "
        f"matriz {matriz.shape}."
    )
    return AnaliseRiscoResultado(
        omissoes=omissoes,
        flutuacoes=flutuacoes,
        alto_risco=alto_risco,
        matriz=matriz,
        mes_ano=mes_ano,
    )
