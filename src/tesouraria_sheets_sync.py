"""Conector somente-leitura Google Sheets -> SQLite (Tesouraria & Gestores).

Consome as abas `Caixa!A:S`, `Saldos!A1:ZZ120` e `Alimentar Gestores!A1:D25`
via Google Sheets API v4 REST (`values:batchGet`, `UNFORMATTED_VALUE`,
`SERIAL_NUMBER`) usando `google-auth` + `requests` (sem `google-api-python-client`).

Execução:
    python -m src.tesouraria_sheets_sync --dry-run
    python -m src.tesouraria_sheets_sync
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import sqlite3
import sys
import unicodedata
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

from src.config import PATHS
from src.schema import conectar_sqlite, garantir_schema, obter_caminho_db
from src.utils import configurar_logger

logger = configurar_logger("tesouraria_sheets_sync")

SHEETS_READONLY_SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
SHEETS_API_BASE = "https://sheets.googleapis.com/v4/spreadsheets"

RANGE_CAIXA = "Caixa!A:S"
RANGE_SALDOS = "Saldos!A1:ZZ120"
RANGE_ALIMENTAR = "Alimentar Gestores!A1:D25"
DEFAULT_MIN_DIAS_CAIXA = 30

FORMULA_ERROR_TOKENS = frozenset({
    "#REF!",
    "#N/A",
    "#VALUE!",
    "#ERROR!",
    "#DIV/0!",
    "#NAME?",
    "#NUM!",
    "#NULL!",
})

_EXCEL_EPOCH = dt.date(1899, 12, 30)
_RE_ANTECIPACAO_TOTAL = re.compile(
    r"Total\s*:\s*R\$\s*([\d\.\,]+)",
    re.IGNORECASE,
)
_RE_DATA_BR = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2,4})$")
_RE_DATA_ISO = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})")
_RE_MES_ANO_NUM = re.compile(r"^(\d{1,2})/(\d{4})$")
_RE_MES_ANO_PT = re.compile(r"^([a-zç]{3,9})[/\-\s]+(\d{2,4})$", re.IGNORECASE)

_MESES_PT_MAP: dict[str, int] = {
    "jan": 1, "janeiro": 1,
    "fev": 2, "fevereiro": 2,
    "mar": 3, "marco": 3,
    "abr": 4, "abril": 4,
    "mai": 5, "maio": 5,
    "jun": 6, "junho": 6,
    "jul": 7, "julho": 7,
    "ago": 8, "agosto": 8,
    "set": 9, "setembro": 9,
    "out": 10, "outubro": 10,
    "nov": 11, "novembro": 11,
    "dez": 12, "dezembro": 12,
}

# Índices 0-based da aba Caixa!A:S
_IDX_CAIXA_A = 0
_IDX_CAIXA_DATA = 1         # B
_IDX_CAIXA_SALDO_INI = 2    # C
_IDX_CAIXA_RECEB = 4        # E
_IDX_CAIXA_ANT_DEB = 5      # F
_IDX_CAIXA_ANT_CRED = 6     # G
_IDX_CAIXA_ENTRADAS = 7     # H
_IDX_CAIXA_PAGAMENTOS = 9   # J
_IDX_CAIXA_SALDO_LIVRE = 11 # L
_IDX_CAIXA_PAGBANK = 13     # N
_IDX_CAIXA_ML = 14          # O
_IDX_CAIXA_TOTAL = 15       # P
_IDX_CAIXA_OBS = 17         # R

_CAIXA_NUMERIC_COLS = (
    (_IDX_CAIXA_SALDO_INI, "C"),
    (_IDX_CAIXA_RECEB, "E"),
    (_IDX_CAIXA_ANT_DEB, "F"),
    (_IDX_CAIXA_ANT_CRED, "G"),
    (_IDX_CAIXA_ENTRADAS, "H"),
    (_IDX_CAIXA_PAGAMENTOS, "J"),
    (_IDX_CAIXA_SALDO_LIVRE, "L"),
    (_IDX_CAIXA_PAGBANK, "N"),
    (_IDX_CAIXA_ML, "O"),
    (_IDX_CAIXA_TOTAL, "P"),
)

# Apenas inputs externos + Fórmulas como fallback (Faturamento, CMV e Pessoal vêm do BI)
_INDICADORES_ALIMENTAR_PERMITIDOS = frozenset({
    "Pedidos - QIV",
    "Perda de estoque",
    "Pessoas",
    "Fornecedores a pagar",
    "Contas a receber",
    "Fórmulas",
})

_RE_REDACT = re.compile(
    r"(Bearer\s+[A-Za-z0-9\-._~+/]+=*|private_key[^\n]*|-----BEGIN [A-Z ]+-----[\s\S]*?-----END [A-Z ]+-----)",
    re.IGNORECASE,
)


class DataQualityError(RuntimeError):
    """Lançada quando o lote da planilha falha no Data Quality Gate (fail-closed)."""


def _agora_brt() -> dt.datetime:
    try:
        tz = ZoneInfo("America/Sao_Paulo")
    except Exception:
        tz = dt.timezone(dt.timedelta(hours=-3))
    return dt.datetime.now(tz)


def _hoje_brt() -> dt.date:
    return _agora_brt().date()


def sanitizar_mensagem(texto: object) -> str:
    """Remove qualquer token, chave ou trecho sensível antes de logar/persistir."""
    raw = str(texto or "").strip()
    redacted = _RE_REDACT.sub("[REDACTED]", raw)
    return redacted[:1000]


def normalizar_texto(texto: object) -> str:
    """Remove acentos, colapsa espaços e converte para maiúsculas."""
    s = str(texto or "").strip()
    nfkd = unicodedata.normalize("NFKD", s)
    sem_acento = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", sem_acento).upper().strip()


def detectar_erro_formula(val: Any) -> str | None:
    """Retorna o token de erro se a célula contiver erro de fórmula do Google Sheets."""
    if not isinstance(val, str):
        return None
    s = val.strip().upper()
    if s in FORMULA_ERROR_TOKENS:
        return s
    return None


def parse_sheet_date(val: Any) -> dt.date | None:
    """Converte serial number do Google Sheets/Excel ou string de data em datetime.date."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, dt.datetime):
        return val.date()
    if isinstance(val, dt.date):
        return val
    if isinstance(val, (int, float)):
        if math.isnan(val) or math.isinf(val):
            return None
        iv = int(math.floor(val))
        if 30000 <= iv <= 80000:
            return _EXCEL_EPOCH + dt.timedelta(days=iv)
        return None
    s = str(val).strip()
    if not s or detectar_erro_formula(s):
        return None
    m_br = _RE_DATA_BR.match(s[:10].strip())
    if m_br:
        dia, mes, ano = int(m_br.group(1)), int(m_br.group(2)), int(m_br.group(3))
        if ano < 100:
            ano += 2000
        try:
            return dt.date(ano, mes, dia)
        except ValueError:
            return None
    m_iso = _RE_DATA_ISO.match(s)
    if m_iso:
        try:
            return dt.date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            return None
    return None


def parse_mes_ano_header(val: Any, *, min_ano_mes: tuple[int, int] = (2022, 12)) -> str | None:
    """Converte célula de cabeçalho da aba Saldos em 'MM/AAAA' (a partir de 12/2022)."""
    d = parse_sheet_date(val)
    if d is not None:
        if (d.year, d.month) >= min_ano_mes:
            return f"{d.month:02d}/{d.year:04d}"
        return None
    if not isinstance(val, str):
        return None
    s = val.strip()
    if not s or detectar_erro_formula(s):
        return None
    m_num = _RE_MES_ANO_NUM.match(s)
    if m_num:
        mes, ano = int(m_num.group(1)), int(m_num.group(2))
        if 1 <= mes <= 12 and (ano, mes) >= min_ano_mes:
            return f"{mes:02d}/{ano:04d}"
        return None
    norm = normalizar_texto(s).lower()
    m_pt = _RE_MES_ANO_PT.match(norm)
    if m_pt:
        mes = _MESES_PT_MAP.get(m_pt.group(1))
        ano = int(m_pt.group(2))
        if ano < 100:
            ano += 2000
        if mes and (ano, mes) >= min_ano_mes:
            return f"{mes:02d}/{ano:04d}"
    return None


def parse_numero_sheet(val: Any) -> float | None:
    """Converte número bruto (UNFORMATTED_VALUE) ou string BRL/numérica em float arredondado."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        if math.isnan(val) or math.isinf(val):
            return None
        v = round(float(val), 2)
        return 0.0 if abs(v) < 0.005 else v
    s = str(val).strip()
    if not s or s in ("-", "—", "–") or detectar_erro_formula(s):
        return None
    s = s.replace("R$", "").replace("\xa0", "").replace(" ", "")
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1].strip()
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    v = round(-abs(v) if neg else v, 2)
    return 0.0 if abs(v) < 0.005 else v


def extrair_antecipacoes_bruto(observacoes: Any) -> float:
    """Extrai e soma ocorrências de 'Total: R$ X' da coluna R (Observações)."""
    if observacoes is None:
        return 0.0
    texto = str(observacoes)
    matches = _RE_ANTECIPACAO_TOTAL.findall(texto)
    if not matches:
        return 0.0
    soma = 0.0
    for raw_num in matches:
        num = parse_numero_sheet(raw_num)
        if num is not None:
            soma += abs(num)
    return round(soma, 2)


def _cell(row: list[Any], idx: int) -> Any:
    return row[idx] if idx < len(row) else None


def resolver_dia_referencia_registros(
    registros: list[dict[str, Any]],
    ref_date: dt.date,
) -> dt.date | None:
    """Determina o dia de referência realizado <= ref_date (ou ref_date - 1 se hoje não alimentado)."""
    ate_ref: list[tuple[dt.date, dict[str, Any]]] = []
    for r in registros:
        d = parse_sheet_date(r.get("data"))
        if d is not None and d <= ref_date:
            ate_ref.append((d, r))
    if not ate_ref:
        return None

    com_pagbank = [
        d for d, r in ate_ref
        if r.get("pagbank_a_receber") is not None
        and (
            r.get("recebimentos") is not None
            or r.get("pagamentos") is not None
            or r.get("saldo_livre") is not None
        )
    ]
    com_movimento = [
        d for d, r in ate_ref
        if r.get("recebimentos") is not None or r.get("pagamentos") is not None
    ]

    if ref_date in com_pagbank:
        return ref_date
    if com_pagbank:
        ultimo_pb = max(com_pagbank)
        if ultimo_pb >= ref_date - dt.timedelta(days=5):
            return ultimo_pb
    if com_movimento:
        return max(com_movimento)
    com_saldo = [d for d, r in ate_ref if r.get("saldo_livre") is not None]
    return max(com_saldo) if com_saldo else None


def parse_caixa_values(
    values: list[list[Any]],
    *,
    ref_date: dt.date | None = None,
    atualizado_em: str | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Converte linhas de Caixa!A:S em registros de tesouraria_diaria + erros de fórmula."""
    hoje = ref_date or _hoje_brt()
    ts_now = atualizado_em or _agora_brt().isoformat(timespec="seconds")
    erros: list[str] = []
    por_data: dict[str, dict[str, Any]] = {}

    for row_idx, row in enumerate(values or [], start=1):
        if not isinstance(row, list) or not row:
            continue
        col_a_norm = normalizar_texto(_cell(row, _IDX_CAIXA_A))
        col_b_raw = _cell(row, _IDX_CAIXA_DATA)
        col_b_norm = normalizar_texto(col_b_raw)

        if "TOTAL" in col_a_norm or "TOTAL" in col_b_norm:
            continue

        err_b = detectar_erro_formula(col_b_raw)
        if err_b:
            erros.append(f"Caixa!B{row_idx}: erro de fórmula {err_b}")
            continue

        d_row = parse_sheet_date(col_b_raw)
        if d_row is None:
            continue

        for col_idx, col_letter in _CAIXA_NUMERIC_COLS:
            err_tok = detectar_erro_formula(_cell(row, col_idx))
            if err_tok:
                erros.append(f"Caixa!{col_letter}{row_idx} ({d_row.isoformat()}): erro de fórmula {err_tok}")

        saldo_ini = parse_numero_sheet(_cell(row, _IDX_CAIXA_SALDO_INI))
        receb = parse_numero_sheet(_cell(row, _IDX_CAIXA_RECEB))
        ant_deb = parse_numero_sheet(_cell(row, _IDX_CAIXA_ANT_DEB))
        ant_cred = parse_numero_sheet(_cell(row, _IDX_CAIXA_ANT_CRED))
        entradas_h = parse_numero_sheet(_cell(row, _IDX_CAIXA_ENTRADAS))
        pagamentos = parse_numero_sheet(_cell(row, _IDX_CAIXA_PAGAMENTOS))
        saldo_livre = parse_numero_sheet(_cell(row, _IDX_CAIXA_SALDO_LIVRE))
        pagbank = parse_numero_sheet(_cell(row, _IDX_CAIXA_PAGBANK))
        ml = parse_numero_sheet(_cell(row, _IDX_CAIXA_ML))
        obs_raw = _cell(row, _IDX_CAIXA_OBS)
        obs = str(obs_raw).strip() if obs_raw is not None and str(obs_raw).strip() else None
        ant_bruto = extrair_antecipacoes_bruto(obs)

        # Ignora linhas de datas completamente vazias no final da planilha
        if all(
            v is None
            for v in (receb, ant_deb, ant_cred, entradas_h, pagamentos, saldo_livre, pagbank, ml)
        ) and ant_bruto == 0.0:
            continue

        if entradas_h is not None and pagamentos is not None:
            resultado_dia: float | None = round(entradas_h + pagamentos, 2)
        elif receb is not None or pagamentos is not None or ant_cred is not None or ant_deb is not None:
            resultado_dia = round(
                (receb or 0.0) + (ant_cred or 0.0) + (ant_deb or 0.0) + (pagamentos or 0.0),
                2,
            )
        elif saldo_livre is not None and saldo_ini is not None:
            resultado_dia = round(saldo_livre - saldo_ini, 2)
        else:
            resultado_dia = None

        por_data[d_row.isoformat()] = {
            "data": d_row.isoformat(),
            "recebimentos": receb,
            "antecipacoes_debito": ant_deb,
            "antecipacoes_credito": ant_cred,
            "antecipacoes_bruto": ant_bruto,
            "pagamentos": pagamentos,
            "resultado_dia": resultado_dia,
            "saldo_livre": saldo_livre,
            "pagbank_a_receber": pagbank,
            "mercado_livre_a_receber": ml,
            "observacoes": obs,
            "tipo_dia": "realizado" if d_row <= hoje else "previsto",
            "atualizado_em": ts_now,
        }

    registros = [por_data[k] for k in sorted(por_data)]
    dia_ref = resolver_dia_referencia_registros(registros, hoje)
    limite_realizado = dia_ref if dia_ref is not None else hoje
    for r in registros:
        d = dt.date.fromisoformat(r["data"])
        r["tipo_dia"] = "realizado" if d <= limite_realizado else "previsto"
    return registros, erros


def _detectar_secao_saldos(label_norm: str) -> str | None:
    """Identifica cabeçalhos de seção da aba Saldos de forma dinâmica."""
    if not label_norm:
        return None
    if label_norm in (
        "CAIXA LIVRE",
        "CONTA CORRENTE",
        "CONTA CORRENTE E APLICACAO",
        "CONTAS CORRENTES",
        "DISPONIVEL",
        "DISPONIBILIDADES",
        "BANCOS",
    ) or label_norm.startswith("CAIXA LIVRE"):
        return "CAIXA_LIVRE"
    if label_norm in (
        "CAIXA A RECEBER",
        "A RECEBER",
        "CONTAS A RECEBER",
        "PLATAFORMAS A RECEBER",
        "RECEBIVEIS",
    ) or label_norm.startswith("CAIXA A RECEBER"):
        return "CAIXA_A_RECEBER"
    if label_norm in (
        "DIVIDAS",
        "DIVIDA",
        "DIVIDAS E EMPRESTIMOS",
        "EMPRESTIMOS E FINANCIAMENTOS",
        "EMPRESTIMOS",
        "PASSIVOS",
    ) or label_norm.startswith("DIVIDAS"):
        return "DIVIDAS"
    if label_norm in (
        "RESUMO",
        "RESUMO GERAL",
        "RESUMO PATRIMONIAL",
        "POSICAO LIQUIDA",
    ) or label_norm.startswith("RESUMO"):
        return "RESUMO"
    if label_norm in (
        "INFORMACOES ADICIONAIS",
        "INFORMACAO ADICIONAL",
        "ADICIONAIS",
        "DADOS ADICIONAIS",
        "OUTRAS INFORMACOES",
    ) or label_norm.startswith("INFORMACOES ADICIONAIS"):
        return "ADICIONAIS"
    return None


def _secao_implicita_por_conta(label_norm: str, secao_atual: str) -> str:
    """Fallback de transição quando a planilha não exibe banner intermediário."""
    if label_norm.startswith((
        "ESTOQUE TOTAL",
        "COMPRAS PAGAS",
        "ANTECIPACOES PAGSEGURO",
        "TAXA ANTECIPACAO PAGSEGURO",
    )):
        return "ADICIONAIS"
    if secao_atual == "DIVIDAS" and label_norm in ("TOTAL GERAL", "SALDO", "SALDO LIQUIDO"):
        return "RESUMO"
    return secao_atual


def _eh_linha_total_saldos(label_norm: str, secao: str) -> int:
    if label_norm.startswith("TOTAL") or label_norm.startswith("SUBTOTAL"):
        return 1
    if secao == "RESUMO" and label_norm in ("SALDO", "SALDO LIQUIDO", "POSICAO LIQUIDA"):
        return 1
    return 0


def parse_saldos_values(
    values: list[list[Any]],
    *,
    atualizado_em: str | None = None,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Converte Saldos!A1:ZZ120 dinamicamente em saldos_patrimoniais_mensais.

    Retorna (registros, meses_ordenados, erros_formula).
    """
    ts_now = atualizado_em or _agora_brt().isoformat(timespec="seconds")
    erros: list[str] = []
    if not values:
        return [], [], erros

    header_row_idx = -1
    col_to_mes: dict[int, str] = {}
    for idx, row in enumerate(values[:10]):
        if not isinstance(row, list):
            continue
        encontrados: dict[int, str] = {}
        for c_idx in range(1, len(row)):
            raw_h = row[c_idx]
            err_h = detectar_erro_formula(raw_h)
            if err_h:
                erros.append(f"Saldos!R{idx + 1}C{c_idx + 1}: erro de fórmula no cabeçalho {err_h}")
                continue
            mes_ano = parse_mes_ano_header(raw_h)
            if mes_ano:
                encontrados[c_idx] = mes_ano
        if len(encontrados) >= 1:
            header_row_idx = idx
            col_to_mes = encontrados
            break

    if header_row_idx < 0 or not col_to_mes:
        return [], [], erros

    # Pré-varredura para descartar colunas de meses futuros ainda vazias / zeradas
    colunas_ativas: dict[int, str] = {}
    for c_idx, mes_ano in col_to_mes.items():
        tem_valor = False
        for r_idx in range(header_row_idx + 1, len(values)):
            row = values[r_idx]
            if not isinstance(row, list) or c_idx >= len(row):
                continue
            raw_v = row[c_idx]
            if detectar_erro_formula(raw_v):
                tem_valor = True
                break
            num = parse_numero_sheet(raw_v)
            if num is not None and abs(num) > 0.005:
                tem_valor = True
                break
        if tem_valor:
            colunas_ativas[c_idx] = mes_ano

    if not colunas_ativas:
        return [], [], erros

    secao_atual = "CAIXA_LIVRE"
    contas_vistas_secao: dict[str, dict[str, int]] = {}
    registros_map: dict[tuple[str, str, str], dict[str, Any]] = {}

    for r_idx in range(header_row_idx + 1, len(values)):
        row = values[r_idx]
        if not isinstance(row, list) or not row:
            continue
        conta_raw = str(_cell(row, 0) or "").strip()
        if not conta_raw:
            continue
        label_norm = normalizar_texto(conta_raw)

        # Verifica se é linha de cabeçalho de seção (sem valores numéricos relevantes nas colunas ativas)
        nova_secao = _detectar_secao_saldos(label_norm)
        valores_linha: dict[int, Any] = {
            c_idx: _cell(row, c_idx) for c_idx in colunas_ativas
        }
        tem_num_linha = any(
            parse_numero_sheet(v) is not None or detectar_erro_formula(v) is not None
            for v in valores_linha.values()
        )
        if nova_secao is not None and not tem_num_linha:
            secao_atual = nova_secao
            continue
        if nova_secao is not None and label_norm in (
            "CAIXA LIVRE",
            "CAIXA A RECEBER",
            "DIVIDAS",
            "RESUMO",
            "INFORMACOES ADICIONAIS",
        ):
            secao_atual = nova_secao
            continue

        secao_linha = _secao_implicita_por_conta(label_norm, secao_atual)
        if secao_linha != secao_atual:
            secao_atual = secao_linha

        # Se a linha não tem nenhum dado nem erro em nenhuma coluna ativa, ignora subtítulos decorativos
        if not tem_num_linha:
            continue

        # Evita colisão de PK se houver duas linhas idênticas na mesma seção
        visto_map = contas_vistas_secao.setdefault(secao_atual, {})
        ocorrencia = visto_map.get(conta_raw, 0) + 1
        visto_map[conta_raw] = ocorrencia
        conta_unica = conta_raw if ocorrencia == 1 else f"{conta_raw} ({ocorrencia})"

        eh_total = _eh_linha_total_saldos(label_norm, secao_atual)
        eh_pagseguro = 1 if ("PAGSEGURO" in label_norm or "PAGBANK" in label_norm) else 0
        eh_ml = 1 if (
            "MERCADO LIVRE" in label_norm
            or "MERCADOLIVRE" in label_norm
            or "MERCADO PAGO" in label_norm
        ) else 0

        for c_idx, mes_ano in colunas_ativas.items():
            raw_v = valores_linha.get(c_idx)
            err_tok = detectar_erro_formula(raw_v)
            if err_tok:
                erros.append(
                    f"Saldos!R{r_idx + 1}C{c_idx + 1} ({mes_ano} / {conta_raw}): erro de fórmula {err_tok}"
                )
                continue
            num = parse_numero_sheet(raw_v)
            if num is None:
                continue
            registros_map[(mes_ano, secao_atual, conta_unica)] = {
                "mes_ano": mes_ano,
                "secao": secao_atual,
                "conta": conta_unica,
                "valor": num,
                "eh_total": eh_total,
                "eh_pagseguro": eh_pagseguro,
                "eh_mercado_livre": eh_ml,
                "atualizado_em": ts_now,
            }

    meses_ord = sorted(
        set(colunas_ativas.values()),
        key=lambda m: (int(m.split("/")[1]), int(m.split("/")[0])),
    )
    registros = list(registros_map.values())
    return registros, meses_ord, erros


def _canonizar_indicador_alimentar(label_norm: str) -> str | None:
    if not label_norm:
        return None
    if "PEDIDOS" in label_norm and ("QIV" in label_norm or label_norm == "PEDIDOS"):
        return "Pedidos - QIV"
    if "PERDA" in label_norm and "ESTOQUE" in label_norm:
        return "Perda de estoque"
    if label_norm in ("PESSOAS", "QTDE PESSOAS", "QUANTIDADE DE PESSOAS", "COLABORADORES"):
        return "Pessoas"
    if "FORNECEDOR" in label_norm:
        return "Fornecedores a pagar"
    if "CONTAS A RECEBER" in label_norm:
        return "Contas a receber"
    if label_norm in ("FORMULAS", "QTDE FORMULAS", "QUANTIDADE DE FORMULAS"):
        return "Fórmulas"
    return None


def parse_alimentar_gestores_values(
    values: list[list[Any]],
    *,
    mes_ano_ref: str,
    sincronizado_em: str | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Converte Alimentar Gestores!A1:D25 em gestores_inputs_mensais + erros de fórmula."""
    ts_now = sincronizado_em or _agora_brt().isoformat(timespec="seconds")
    erros: list[str] = []
    atualizado_em_planilha: str | None = None
    atualizado_por: str | None = None
    brutos: dict[str, float | None] = {}

    for r_idx, row in enumerate(values or [], start=1):
        if not isinstance(row, list) or not row:
            continue
        label_norm = normalizar_texto(_cell(row, 0))
        val_b = _cell(row, 1)

        if label_norm.startswith("ATUALIZADO EM"):
            err_t = detectar_erro_formula(val_b)
            if err_t:
                erros.append(f"Alimentar Gestores!B{r_idx}: erro de fórmula {err_t}")
                continue
            d_att = parse_sheet_date(val_b)
            atualizado_em_planilha = (
                d_att.isoformat()
                if d_att is not None
                else (str(val_b).strip() if val_b not in (None, "") else None)
            )
            continue

        if label_norm.startswith("ATUALIZADO POR"):
            atualizado_por = str(val_b).strip() if val_b not in (None, "") else None
            continue

        indicador = _canonizar_indicador_alimentar(label_norm)
        if indicador is None or indicador not in _INDICADORES_ALIMENTAR_PERMITIDOS:
            continue

        err_t = detectar_erro_formula(val_b)
        if err_t:
            erros.append(
                f"Alimentar Gestores!B{r_idx} ({indicador}): erro de fórmula {err_t}"
            )
            continue

        brutos[indicador] = parse_numero_sheet(val_b)

    registros = [
        {
            "mes_ano": mes_ano_ref,
            "indicador": ind,
            "valor": val,
            "atualizado_em_planilha": atualizado_em_planilha,
            "atualizado_por": atualizado_por,
            "sincronizado_em": ts_now,
        }
        for ind, val in brutos.items()
    ]
    return registros, erros


def _obter_meses_saldos_existentes(db_path: Path) -> set[str]:
    if not db_path.exists():
        return set()
    conn = conectar_sqlite(db_path, readonly=True)
    try:
        cur = conn.cursor()
        exists = cur.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='saldos_patrimoniais_mensais'"
        ).fetchone()
        if not exists:
            return set()
        return {
            str(r[0])
            for r in cur.execute("SELECT DISTINCT mes_ano FROM saldos_patrimoniais_mensais").fetchall()
            if r[0]
        }
    finally:
        conn.close()


def validar_lote_tesouraria(
    caixa_rows: list[dict[str, Any]],
    saldos_rows: list[dict[str, Any]],
    meses_saldos_novos: list[str],
    erros_formula: list[str],
    *,
    meses_saldos_existentes: set[str] | None = None,
    min_dias_caixa: int = DEFAULT_MIN_DIAS_CAIXA,
) -> None:
    """Data Quality Gate fail-closed: levanta DataQualityError se qualquer trava falhar."""
    if erros_formula:
        amostra = "; ".join(erros_formula[:5])
        extra = f" (+{len(erros_formula) - 5} erro(s))" if len(erros_formula) > 5 else ""
        raise DataQualityError(
            f"Erro(s) de fórmula detectado(s) na planilha: {amostra}{extra}"
        )

    if len(caixa_rows) < min_dias_caixa:
        raise DataQualityError(
            f"Aba Caixa abaixo do piso mínimo de dias válidos: "
            f"{len(caixa_rows)} < {min_dias_caixa}."
        )

    if not meses_saldos_novos or not saldos_rows:
        raise DataQualityError("Aba Saldos não retornou nenhum mês histórico válido.")

    existentes = set(meses_saldos_existentes or set())
    novos_set = set(meses_saldos_novos)
    perdidos = sorted(
        existentes - novos_set,
        key=lambda m: (int(m.split("/")[1]), int(m.split("/")[0])),
    )
    if perdidos:
        raise DataQualityError(
            "Regressão histórica em saldos_patrimoniais_mensais: "
            f"mês(es) ausente(s) no novo lote: {', '.join(perdidos[:10])}"
        )


def _obter_access_token(sa_path: Path) -> str:
    """Obtém access token OAuth2 somente-leitura via Service Account (google-auth)."""
    if not sa_path.exists() or not sa_path.is_file():
        raise FileNotFoundError("Arquivo de credencial Service Account não encontrado.")
    from google.auth.transport.requests import Request as GoogleAuthRequest
    from google.oauth2 import service_account

    creds = service_account.Credentials.from_service_account_file(
        str(sa_path),
        scopes=[SHEETS_READONLY_SCOPE],
    )
    creds.refresh(GoogleAuthRequest())
    if not creds.token:
        raise RuntimeError("Falha ao obter token OAuth2 da Service Account.")
    return str(creds.token)


def buscar_lote_google_sheets(
    spreadsheet_id: str,
    sa_path: Path,
    *,
    timeout: int = 30,
) -> dict[str, list[list[Any]]]:
    """Busca Caixa, Saldos e Alimentar Gestores em 1 chamada REST values:batchGet."""
    token = _obter_access_token(sa_path)
    url = f"{SHEETS_API_BASE}/{spreadsheet_id}/values:batchGet"
    params = [
        ("ranges", RANGE_CAIXA),
        ("ranges", RANGE_SALDOS),
        ("ranges", RANGE_ALIMENTAR),
        ("valueRenderOption", "UNFORMATTED_VALUE"),
        ("dateTimeRenderOption", "SERIAL_NUMBER"),
    ]
    resp = requests.get(
        url,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        params=params,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"Google Sheets API retornou HTTP {resp.status_code}: "
            f"{sanitizar_mensagem(resp.text[:300])}"
        )
    data = resp.json()
    value_ranges = data.get("valueRanges") or []
    if len(value_ranges) < 3:
        raise RuntimeError(
            f"Resposta incompleta do values:batchGet: {len(value_ranges)} range(s)."
        )
    return {
        "caixa": value_ranges[0].get("values") or [],
        "saldos": value_ranges[1].get("values") or [],
        "alimentar_gestores": value_ranges[2].get("values") or [],
    }


def _registrar_sync_log(
    db_path: Path,
    *,
    executado_em: str,
    status: str,
    linhas_caixa: int,
    linhas_saldos: int,
    meses_saldos: int,
    mensagem: str,
) -> None:
    garantir_schema(db_path)
    conn = conectar_sqlite(db_path, readonly=False)
    try:
        cur = conn.cursor()
        cur.execute("BEGIN IMMEDIATE")
        try:
            cur.execute(
                """
                INSERT INTO tesouraria_sync_log (
                    executado_em, status, linhas_caixa, linhas_saldos, meses_saldos, mensagem
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    executado_em,
                    status,
                    int(linhas_caixa),
                    int(linhas_saldos),
                    int(meses_saldos),
                    sanitizar_mensagem(mensagem),
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
    finally:
        conn.close()


def persistir_lote_tesouraria(
    db_path: Path,
    *,
    caixa_rows: list[dict[str, Any]],
    saldos_rows: list[dict[str, Any]],
    gestores_rows: list[dict[str, Any]],
    meses_saldos: list[str],
    executado_em: str,
    mensagem: str = "Sync concluído com sucesso.",
) -> None:
    """Persiste atomicamente as 3 tabelas de tesouraria + log e executa wal_checkpoint(PASSIVE)."""
    garantir_schema(db_path)
    conn = conectar_sqlite(db_path, readonly=False)
    try:
        cur = conn.cursor()
        cur.execute("BEGIN IMMEDIATE")
        try:
            cur.execute("DELETE FROM tesouraria_diaria")
            cur.executemany(
                """
                INSERT INTO tesouraria_diaria (
                    data, recebimentos, antecipacoes_debito, antecipacoes_credito,
                    antecipacoes_bruto, pagamentos, resultado_dia, saldo_livre,
                    pagbank_a_receber, mercado_livre_a_receber, observacoes,
                    tipo_dia, atualizado_em
                ) VALUES (
                    :data, :recebimentos, :antecipacoes_debito, :antecipacoes_credito,
                    :antecipacoes_bruto, :pagamentos, :resultado_dia, :saldo_livre,
                    :pagbank_a_receber, :mercado_livre_a_receber, :observacoes,
                    :tipo_dia, :atualizado_em
                )
                """,
                caixa_rows,
            )

            cur.execute("DELETE FROM saldos_patrimoniais_mensais")
            cur.executemany(
                """
                INSERT INTO saldos_patrimoniais_mensais (
                    mes_ano, secao, conta, valor, eh_total,
                    eh_pagseguro, eh_mercado_livre, atualizado_em
                ) VALUES (
                    :mes_ano, :secao, :conta, :valor, :eh_total,
                    :eh_pagseguro, :eh_mercado_livre, :atualizado_em
                )
                """,
                saldos_rows,
            )

            if gestores_rows:
                cur.executemany(
                    """
                    INSERT INTO gestores_inputs_mensais (
                        mes_ano, indicador, valor, atualizado_em_planilha,
                        atualizado_por, sincronizado_em
                    ) VALUES (
                        :mes_ano, :indicador, :valor, :atualizado_em_planilha,
                        :atualizado_por, :sincronizado_em
                    )
                    ON CONFLICT(mes_ano, indicador) DO UPDATE SET
                        valor = excluded.valor,
                        atualizado_em_planilha = excluded.atualizado_em_planilha,
                        atualizado_por = excluded.atualizado_por,
                        sincronizado_em = excluded.sincronizado_em
                    """,
                    gestores_rows,
                )

            cur.execute(
                """
                INSERT INTO tesouraria_sync_log (
                    executado_em, status, linhas_caixa, linhas_saldos, meses_saldos, mensagem
                ) VALUES (?, 'OK', ?, ?, ?, ?)
                """,
                (
                    executado_em,
                    len(caixa_rows),
                    len(saldos_rows),
                    len(meses_saldos),
                    sanitizar_mensagem(mensagem),
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
    finally:
        conn.close()


def sincronizar_tesouraria(
    *,
    db_path: Path | None = None,
    spreadsheet_id: str | None = None,
    sa_path: Path | str | None = None,
    dry_run: bool = False,
    ref_date: dt.date | None = None,
    min_dias_caixa: int = DEFAULT_MIN_DIAS_CAIXA,
    lote_bruto: dict[str, list[list[Any]]] | None = None,
) -> dict[str, Any]:
    """Orquestra busca (ou lote injetado), parsing, Data Quality Gate e carga atômica."""
    executado_em = _agora_brt().isoformat(timespec="seconds")
    hoje = ref_date or _hoje_brt()
    target_db = Path(db_path) if db_path is not None else obter_caminho_db(PATHS["PROCESSED"])

    try:
        if lote_bruto is None:
            sheet_id = (spreadsheet_id or os.getenv("TESOURARIA_SHEETS_ID") or "").strip()
            sa_raw = str(sa_path or os.getenv("TESOURARIA_GCP_SA_PATH") or "").strip()
            if not sheet_id:
                raise RuntimeError("Variável TESOURARIA_SHEETS_ID não configurada.")
            if not sa_raw:
                raise RuntimeError("Variável TESOURARIA_GCP_SA_PATH não configurada.")
            lote_bruto = buscar_lote_google_sheets(sheet_id, Path(sa_raw))

        caixa_rows, erros_caixa = parse_caixa_values(
            lote_bruto.get("caixa") or [],
            ref_date=hoje,
            atualizado_em=executado_em,
        )
        saldos_rows, meses_saldos, erros_saldos = parse_saldos_values(
            lote_bruto.get("saldos") or [],
            atualizado_em=executado_em,
        )
        ultimo_mes_saldos = meses_saldos[-1] if meses_saldos else hoje.strftime("%m/%Y")
        gestores_rows, erros_gestores = parse_alimentar_gestores_values(
            lote_bruto.get("alimentar_gestores") or [],
            mes_ano_ref=ultimo_mes_saldos,
            sincronizado_em=executado_em,
        )

        erros_todos = erros_caixa + erros_saldos + erros_gestores
        meses_existentes = _obter_meses_saldos_existentes(target_db)
        validar_lote_tesouraria(
            caixa_rows,
            saldos_rows,
            meses_saldos,
            erros_todos,
            meses_saldos_existentes=meses_existentes,
            min_dias_caixa=min_dias_caixa,
        )

        resumo = {
            "ok": True,
            "dry_run": bool(dry_run),
            "executado_em": executado_em,
            "db_path": str(target_db),
            "linhas_caixa": len(caixa_rows),
            "linhas_saldos": len(saldos_rows),
            "meses_saldos": len(meses_saldos),
            "primeiro_mes_saldos": meses_saldos[0] if meses_saldos else None,
            "ultimo_mes_saldos": ultimo_mes_saldos,
            "linhas_gestores_inputs": len(gestores_rows),
            "primeira_data_caixa": caixa_rows[0]["data"] if caixa_rows else None,
            "ultima_data_caixa": caixa_rows[-1]["data"] if caixa_rows else None,
        }

        if not dry_run:
            persistir_lote_tesouraria(
                target_db,
                caixa_rows=caixa_rows,
                saldos_rows=saldos_rows,
                gestores_rows=gestores_rows,
                meses_saldos=meses_saldos,
                executado_em=executado_em,
                mensagem=(
                    f"OK: {len(caixa_rows)} dias em Caixa, "
                    f"{len(saldos_rows)} itens em Saldos ({len(meses_saldos)} meses, até {ultimo_mes_saldos}), "
                    f"{len(gestores_rows)} inputs em Alimentar Gestores."
                ),
            )
            logger.info(
                f"Sync tesouraria concluído: caixa={len(caixa_rows)}, "
                f"saldos={len(saldos_rows)} ({len(meses_saldos)} meses)."
            )
        else:
            logger.info(
                f"Dry-run tesouraria OK: caixa={len(caixa_rows)}, "
                f"saldos={len(saldos_rows)} ({len(meses_saldos)} meses)."
            )
        return resumo

    except Exception as exc:
        msg_segura = sanitizar_mensagem(exc)
        logger.error(f"Falha no sync de tesouraria: {msg_segura}")
        if not dry_run:
            try:
                _registrar_sync_log(
                    target_db,
                    executado_em=executado_em,
                    status="ERRO",
                    linhas_caixa=0,
                    linhas_saldos=0,
                    meses_saldos=0,
                    mensagem=msg_segura,
                )
            except Exception as log_exc:
                logger.error(f"Falha ao gravar tesouraria_sync_log: {sanitizar_mensagem(log_exc)}")
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Sincroniza Google Sheets (Caixa, Saldos, Alimentar Gestores) -> SQLite."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Valida leitura, parsing e Data Quality Gate sem gravar no SQLite.",
    )
    parser.add_argument(
        "--db",
        default="",
        help="Caminho alternativo do arquivo SQLite (padrão: base_fechamentos.db).",
    )
    parser.add_argument(
        "--ref-date",
        default="",
        help="Data de referência YYYY-MM-DD (padrão: hoje em America/Sao_Paulo).",
    )
    parser.add_argument(
        "--min-dias-caixa",
        type=int,
        default=DEFAULT_MIN_DIAS_CAIXA,
        help=f"Piso mínimo de dias válidos na aba Caixa (padrão: {DEFAULT_MIN_DIAS_CAIXA}).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Exibe resumo em formato JSON.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = build_parser().parse_args(argv)
    ref_d = dt.date.fromisoformat(args.ref_date) if args.ref_date else None
    db_p = Path(args.db) if args.db else None
    try:
        resumo = sincronizar_tesouraria(
            db_path=db_p,
            dry_run=bool(args.dry_run),
            ref_date=ref_d,
            min_dias_caixa=int(args.min_dias_caixa),
        )
    except Exception as exc:
        print(f"ERRO: {sanitizar_mensagem(exc)}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(resumo, ensure_ascii=False, indent=2))
    else:
        modo = "DRY-RUN" if resumo["dry_run"] else "APLICADO"
        print(
            f"[tesouraria_sheets_sync] {modo} OK | "
            f"caixa={resumo['linhas_caixa']} dias ({resumo['primeira_data_caixa']}..{resumo['ultima_data_caixa']}) | "
            f"saldos={resumo['linhas_saldos']} linhas ({resumo['meses_saldos']} meses: "
            f"{resumo['primeiro_mes_saldos']}..{resumo['ultimo_mes_saldos']}) | "
            f"gestores_inputs={resumo['linhas_gestores_inputs']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
