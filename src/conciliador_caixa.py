"""
Motor de Conciliação de Regime de Caixa (FP&A).
Regras: transferências, imobilizado, BPV, estornos, variações e faturamento vs recebimento.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Dict, List, Optional

import pandas as pd

from src.plano_contas import (
    CONTA_BPV,
    CONTAS_ESTORNO,
    CONTAS_IMOBILIZADO,
    CONTAS_RECEBIMENTO,
    LIMIAR_VARIACAO_ABS,
    LIMIAR_VARIACAO_PCT,
    LIMITE_IMOBILIZADO,
    MARCADORES_TRANSFERENCIA,
    TOLERANCIA_ZERAMENTO,
    gerar_row_hash,
    resolver_conta_analitica,
)
from src.utils import configurar_logger

logger = configurar_logger("conciliador_caixa")


@dataclass
class ConciliacaoResultado:
    lancamentos: pd.DataFrame
    auditorias: pd.DataFrame
    conciliacao: pd.DataFrame
    mes_ano: str


def _row_hash(row: pd.Series, seq: int = 0) -> str:
    return gerar_row_hash(
        mes_ano=str(row.get("mes_ano", "")),
        origem=str(row.get("origem", "")),
        data_pagamento=str(row.get("data_pagamento", "")),
        codigo_conta=str(row.get("codigo_conta", "")),
        centro_custo=str(row.get("centro_custo", "")),
        valor=float(row.get("valor", 0) or 0.0),
        seq=seq,
        ref_id=str(row.get("ref_id", "") or ""),
    )


def _eh_transferencia(row: pd.Series) -> bool:
    texto = " ".join([
        str(row.get("categoria_bruta", "")),
        str(row.get("conta_analitica", "")),
        str(row.get("codigo_conta", "")),
    ])
    return any(m.lower() in texto.lower() for m in MARCADORES_TRANSFERENCIA)


def _auditoria(mes_ano: str, regra: str, status: str, detalhe: str, valor_ref: float = 0.0) -> dict:
    return {
        "mes_ano": mes_ano,
        "regra": regra,
        "status": status,
        "detalhe": detalhe,
        "valor_ref": round(float(valor_ref), 2),
    }


def mes_anterior(mes_ano: str) -> str:
    """Retorna MM/AAAA do mês imediatamente anterior."""
    dt = pd.to_datetime(mes_ano, format="%m/%Y")
    ant = dt - pd.DateOffset(months=1)
    return ant.strftime("%m/%Y")


def _mes_anterior(mes_ano: str) -> str:
    return mes_anterior(mes_ano)


def _preparar_lancamentos(
    df_extrato: pd.DataFrame,
    ajustes: Dict[str, pd.DataFrame],
    mes_ano: str,
) -> pd.DataFrame:
    frames: List[pd.DataFrame] = []
    if df_extrato is not None and not df_extrato.empty:
        frames.append(df_extrato.copy())
    for origem, df_ax in (ajustes or {}).items():
        if df_ax is None or df_ax.empty:
            continue
        if origem == "SALDOS_RECEBER":
            continue
        ax = df_ax.copy()
        ax["origem"] = origem
        frames.append(ax)

    if not frames:
        return pd.DataFrame(columns=[
            "mes_ano", "data_pagamento", "codigo_conta", "conta_analitica",
            "centro_custo", "valor", "origem", "flags", "row_hash",
            "categoria_bruta", "descricao",
        ])

    df = pd.concat(frames, ignore_index=True)
    if "mes_ano" not in df.columns or df["mes_ano"].isna().all():
        df["mes_ano"] = mes_ano
    else:
        df["mes_ano"] = df["mes_ano"].fillna(mes_ano)

    # Filtra ao mês de apuração quando data disponível
    df_mes = df[df["mes_ano"] == mes_ano].copy()
    if df_mes.empty:
        df_mes = df.copy()
        df_mes["mes_ano"] = mes_ano

    df_mes["codigo_conta"] = df_mes["codigo_conta"].astype(str).str.strip()
    df_mes["conta_analitica"] = df_mes["codigo_conta"].apply(resolver_conta_analitica)
    df_mes["valor"] = pd.to_numeric(df_mes["valor"], errors="coerce").fillna(0.0)
    df_mes["centro_custo"] = df_mes.get("centro_custo", pd.Series([""] * len(df_mes))).fillna("").astype(str)
    df_mes["origem"] = df_mes.get("origem", "CONTA_AZUL").fillna("CONTA_AZUL")

    if "descricao" not in df_mes.columns:
        if "categoria_bruta" in df_mes.columns:
            df_mes["descricao"] = df_mes["categoria_bruta"].astype(str)
        else:
            df_mes["descricao"] = ""
    else:
        df_mes["descricao"] = df_mes["descricao"].fillna("").astype(str)
        vazios = df_mes["descricao"].str.strip().isin(["", "nan", "None"])
        if "categoria_bruta" in df_mes.columns:
            df_mes.loc[vazios, "descricao"] = df_mes.loc[vazios, "categoria_bruta"].astype(str)

    if "data_pagamento" in df_mes.columns:
        df_mes["data_pagamento"] = pd.to_datetime(df_mes["data_pagamento"], errors="coerce").dt.strftime("%Y-%m-%d")
    else:
        df_mes["data_pagamento"] = None

    flags_list = []
    for _, row in df_mes.iterrows():
        flags = {}
        if _eh_transferencia(row):
            flags["transferencia"] = True
        if row["codigo_conta"] in CONTAS_IMOBILIZADO:
            flags["imobilizado"] = True
        if row["codigo_conta"] == CONTA_BPV:
            flags["bpv"] = True
        if row["codigo_conta"] in CONTAS_ESTORNO:
            flags["estorno"] = True
        flags_list.append(json.dumps(flags, ensure_ascii=False) if flags else None)
    df_mes["flags"] = flags_list
    contagem_base: Dict[str, int] = {}
    hashes: List[str] = []
    for _, row in df_mes.iterrows():
        base_key = _row_hash(row, seq=0)
        seq = contagem_base.get(base_key, 0)
        contagem_base[base_key] = seq + 1
        hashes.append(_row_hash(row, seq=seq))
    df_mes["row_hash"] = hashes
    return df_mes.reset_index(drop=True)


def _auditar_transferencias(df: pd.DataFrame, mes_ano: str) -> List[dict]:
    mask = df["flags"].fillna("").str.contains("transferencia", case=False, na=False)
    # Também por categoria bruta
    if "categoria_bruta" in df.columns:
        mask = mask | df.apply(_eh_transferencia, axis=1)
    subset = df[mask]
    soma = float(subset["valor"].sum()) if not subset.empty else 0.0
    if abs(soma) <= TOLERANCIA_ZERAMENTO:
        return [_auditoria(mes_ano, "TRANSFERENCIAS", "OK", "Soma de transferências internas = 0", soma)]
    return [_auditoria(
        mes_ano, "TRANSFERENCIAS", "ERRO",
        f"Soma de transferências internas = {soma:.2f} (esperado 0)", soma,
    )]


def _auditar_imobilizado(df: pd.DataFrame, mes_ano: str) -> List[dict]:
    resultados = []
    subset = df[df["codigo_conta"].isin(CONTAS_IMOBILIZADO)]
    if subset.empty:
        resultados.append(_auditoria(mes_ano, "IMOBILIZADO", "OK", "Nenhuma compra de imobilizado no período", 0.0))
        return resultados

    for _, row in subset.iterrows():
        valor_abs = abs(float(row["valor"]))
        if valor_abs > LIMITE_IMOBILIZADO:
            resultados.append(_auditoria(
                mes_ano, "IMOBILIZADO", "ALERTA",
                f"Compra imobilizado {row['codigo_conta']} = R$ {valor_abs:.2f} (> {LIMITE_IMOBILIZADO:.0f}) — validar",
                valor_abs,
            ))
        else:
            resultados.append(_auditoria(
                mes_ano, "IMOBILIZADO", "OK",
                f"Compra imobilizado {row['codigo_conta']} = R$ {valor_abs:.2f} (<= limiar)",
                valor_abs,
            ))
    return resultados


def _auditar_bpv(df: pd.DataFrame, mes_ano: str) -> List[dict]:
    subset = df[df["codigo_conta"] == CONTA_BPV]
    if subset.empty:
        return [_auditoria(mes_ano, "BPV_41497", "OK", "Nenhum lançamento em 41497", 0.0)]

    resultados = []
    houve_erro = False
    for _, row in subset.iterrows():
        valor_abs = abs(float(row["valor"]))
        if valor_abs > LIMITE_IMOBILIZADO:
            houve_erro = True
            resultados.append(_auditoria(
                mes_ano, "BPV_41497", "ERRO",
                f"41497 com R$ {valor_abs:.2f} — provável imobilizado (> {LIMITE_IMOBILIZADO:.0f})",
                valor_abs,
            ))
    if not houve_erro:
        resultados.append(_auditoria(
            mes_ano, "BPV_41497", "OK",
            f"{len(subset)} lançamento(s) em 41497 dentro do limiar",
            float(subset["valor"].abs().sum()),
        ))
    return resultados


LIMIAR_ESTORNO_ALERTA: float = 5000.0


def _auditar_estornos(df: pd.DataFrame, mes_ano: str) -> List[dict]:
    subset = df[df["codigo_conta"].isin(CONTAS_ESTORNO)]
    soma = float(subset["valor"].sum()) if not subset.empty else 0.0
    if abs(soma) <= TOLERANCIA_ZERAMENTO:
        return [_auditoria(mes_ano, "ESTORNOS", "OK", "Sintético Estorno soma ZERO", soma)]
    if abs(soma) > LIMIAR_ESTORNO_ALERTA:
        return [_auditoria(
            mes_ano, "ESTORNOS", "ALERTA",
            f"Saldo líquido de estornos = {soma:.2f} (acima do limiar de R$ {LIMIAR_ESTORNO_ALERTA:,.2f} — revisar)",
            soma,
        )]
    return [_auditoria(
        mes_ano, "ESTORNOS", "INFO",
        f"Saldo líquido de estornos = {soma:.2f} (dentro da tolerância operacional de R$ {LIMIAR_ESTORNO_ALERTA:,.2f})",
        soma,
    )]


def _auditar_variacoes(
    df_atual: pd.DataFrame,
    df_anterior: Optional[pd.DataFrame],
    mes_ano: str,
) -> List[dict]:
    if df_anterior is None or df_anterior.empty:
        return [_auditoria(mes_ano, "VARIACAO", "OK", "Sem mês anterior para comparação", 0.0)]

    atual = df_atual.groupby("codigo_conta", as_index=False)["valor"].sum()
    anterior = df_anterior.groupby("codigo_conta", as_index=False)["valor"].sum()
    merged = atual.merge(anterior, on="codigo_conta", how="outer", suffixes=("_at", "_ant")).fillna(0.0)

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
            alertas.append(_auditoria(
                mes_ano, "VARIACAO", "ALERTA",
                f"Conta {row['codigo_conta']}: Δ%={pct * 100:.1f}% ΔR$={delta:.2f}",
                delta,
            ))

    if not alertas:
        return [_auditoria(mes_ano, "VARIACAO", "OK", "Nenhuma variação acima dos limiares", 0.0)]
    return alertas


def _calcular_faturamento_vs_recebimento(
    df: pd.DataFrame,
    mes_ano: str,
    saldo_inicial_receber: float,
    valor_nf_mes: float,
    saldo_final_real: float,
) -> pd.DataFrame:
    recebimentos = float(
        df[df["codigo_conta"].isin(CONTAS_RECEBIMENTO)]["valor"].sum()
    )
    # Recebimentos no Conta Azul costumam vir positivos; usamos valor absoluto da soma
    # conforme POP: subtrair recebimentos do valor a receber total.
    recebimentos_abs = abs(recebimentos)

    valor_a_receber_total = saldo_inicial_receber + valor_nf_mes
    saldo_final_teorico = valor_a_receber_total - recebimentos_abs
    despesas_comerciais = saldo_final_teorico - saldo_final_real

    return pd.DataFrame([{
        "mes_ano": mes_ano,
        "saldo_inicial_receber": round(saldo_inicial_receber, 2),
        "valor_nf_mes": round(valor_nf_mes, 2),
        "valor_a_receber_total": round(valor_a_receber_total, 2),
        "recebimentos_104xx": round(recebimentos_abs, 2),
        "saldo_final_teorico": round(saldo_final_teorico, 2),
        "saldo_final_real": round(saldo_final_real, 2),
        "despesas_comerciais": round(despesas_comerciais, 2),
    }])


def auditar_lancamentos_persistidos(
    df_lancamentos: pd.DataFrame,
    mes_ano: str,
    df_mes_anterior: Optional[pd.DataFrame] = None,
) -> pd.DataFrame:
    """
    Executa as 5 auditorias estruturais diretamente sobre lançamentos já persistidos
    no SQLite (sem depender de .xls em data/raw/ e sem gravar em caixa_lancamentos).
    """
    if df_lancamentos is None or df_lancamentos.empty:
        return pd.DataFrame(columns=["mes_ano", "regra", "status", "detalhe", "valor_ref"])

    df = df_lancamentos.copy()
    if "mes_ano" in df.columns:
        df = df[df["mes_ano"].astype(str) == str(mes_ano)].copy()
    if df.empty:
        return pd.DataFrame(columns=["mes_ano", "regra", "status", "detalhe", "valor_ref"])

    df["codigo_conta"] = df.get("codigo_conta", "").astype(str).str.strip()
    df["valor"] = pd.to_numeric(df.get("valor", 0.0), errors="coerce").fillna(0.0)
    if "flags" not in df.columns:
        df["flags"] = None

    auditorias: List[dict] = []
    auditorias.extend(_auditar_transferencias(df, mes_ano))
    auditorias.extend(_auditar_imobilizado(df, mes_ano))
    auditorias.extend(_auditar_bpv(df, mes_ano))
    auditorias.extend(_auditar_estornos(df, mes_ano))
    auditorias.extend(_auditar_variacoes(df, df_mes_anterior, mes_ano))
    return pd.DataFrame(auditorias)


def executar_conciliacao_caixa(
    df_extrato: pd.DataFrame,
    ajustes: Dict[str, pd.DataFrame],
    mes_ano: str,
    saldo_inicial_receber: float,
    valor_nf_mes: float,
    saldo_final_real: float,
    df_mes_anterior: Optional[pd.DataFrame] = None,
) -> ConciliacaoResultado:
    """
    Executa o pipeline completo de conciliação FP&A para o mês informado.
    """
    logger.info(f"Iniciando conciliação de caixa FP&A para {mes_ano}.")

    lancamentos = _preparar_lancamentos(df_extrato, ajustes, mes_ano)

    auditorias: List[dict] = []
    auditorias.extend(_auditar_transferencias(lancamentos, mes_ano))
    auditorias.extend(_auditar_imobilizado(lancamentos, mes_ano))
    auditorias.extend(_auditar_bpv(lancamentos, mes_ano))
    auditorias.extend(_auditar_estornos(lancamentos, mes_ano))
    auditorias.extend(_auditar_variacoes(lancamentos, df_mes_anterior, mes_ano))

    conciliacao = _calcular_faturamento_vs_recebimento(
        lancamentos, mes_ano, saldo_inicial_receber, valor_nf_mes, saldo_final_real,
    )

    cols_persist = [
        "mes_ano", "data_pagamento", "codigo_conta", "conta_analitica",
        "centro_custo", "valor", "origem", "flags", "row_hash", "descricao",
    ]
    for c in cols_persist:
        if c not in lancamentos.columns:
            lancamentos[c] = None

    df_aud = pd.DataFrame(auditorias)
    logger.info(
        f"Conciliação {mes_ano}: {len(lancamentos)} lançamentos, "
        f"{len(df_aud)} auditorias, despesas_comerciais="
        f"{conciliacao['despesas_comerciais'].iloc[0]:.2f}"
    )

    return ConciliacaoResultado(
        lancamentos=lancamentos[cols_persist].copy(),
        auditorias=df_aud,
        conciliacao=conciliacao,
        mes_ano=mes_ano,
    )
