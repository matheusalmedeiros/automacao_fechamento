"""Conector isolado DRE Contábil/Gerencial (.xlsx + PDF preliminar 2026-09) -> SQLite.

Persiste as visões `GERENCIAL` (Fixo/Variável) e `OFICIAL` (aba `DRE`) em tabelas
isoladas com prefixo `dre_contabil_*`, sem alterar nenhuma tabela legada nem
`_schema_version`.

Regras críticas:
- Precedência rígida: `XLSX > PDF_PRELIMINAR`.
- PDF preliminar (`2026.09`) extrai EXCLUSIVAMENTE `2026-09` (`precisao='MILHAR'`).
- Data Quality Gate fail-closed: `<= R$ 0,05` para `.xlsx` e `<= R$ 200,00` para
  arredondamento de milhar (`R$ mil`, 1 casa decimal) no `PDF_PRELIMINAR`.
- Escrita transacional sob `BEGIN IMMEDIATE` + lock compartilhado (`adquirir_lock_sync`).

Execução:
    python -m src.dre_contabil_sync --dry-run
    python -m src.dre_contabil_sync
    python -m src.dre_contabil_sync --export-snapshot tmp/dre_snapshot.json
    python -m src.dre_contabil_sync --import-snapshot tmp/dre_snapshot.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import logging
import math
import re
import sqlite3
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import openpyxl

try:
    import pypdf  # type: ignore[import-not-found]
except ImportError:
    pypdf = None  # type: ignore[assignment]

from src.config import PATHS
from src.schema import conectar_sqlite, obter_caminho_db
from src.tesouraria_sheets_sync import (
    DEFAULT_SYNC_LOCK_PATH,
    DataQualityError,
    adquirir_lock_sync,
    detectar_erro_formula,
    normalizar_texto,
    sanitizar_mensagem,
)
from src.utils import configurar_logger

logger = configurar_logger("dre_contabil_sync")

DEFAULT_DRE_DIR = Path(r"C:\Dev\Financeiro\DRE")
DEFAULT_DRE_VISAO = "GERENCIAL"
VISOES_VALIDAS: tuple[str, ...] = ("GERENCIAL", "OFICIAL")
FONTE_PRECEDENCIA: dict[str, int] = {"XLSX": 2, "PDF_PRELIMINAR": 1}
CNPJ_ESPERADO = "64.397.490/0001-94"
TOLERANCIA_XLSX = 0.05
TOLERANCIA_PDF_MILHAR = 200.0
MES_PDF_PRELIMINAR_EXCLUSIVO = "2026-09"
ANOS_OBRIGATORIOS: tuple[int, ...] = (2025, 2026)
SNAPSHOT_SCHEMA_VERSION = 1

_RE_YYYYMM = re.compile(r"(20\d{2})(0[1-9]|1[0-2])")
_RE_CNPJ = re.compile(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}")
_RE_NUM_BR_MILHAR = re.compile(r"\(\s*\d{1,3}(?:\.\d{3})*,\d+\s*\)|\d{1,3}(?:\.\d{3})*,\d+")
_RE_RS_MIL_VAL = re.compile(
    r"\(\s*R\$\s*(\d{1,3}(?:\.\d{3})*,\d+)\s*mil\s*\)|R\$\s*(\d{1,3}(?:\.\d{3})*,\d+)\s*mil",
    re.IGNORECASE,
)

_EXCLUIR_XLSX_TERMOS = (
    "RESUMO",
    "AJUSTE",
    "FERIAS",
    "MODELO",
    "FORNECEDOR",
    "ESTOQUE",
    "COPIA",
)

_TOTAIS_NIVEL_0 = frozenset({
    "RECEITA OPERACIONAL BRUTA",
    "RECEITA LIQUIDA",
    "MARGEM DE CONTRIBUICAO",
    "EBITDA",
    "RESULTADO LIQUIDO MENSAL",
    "RESULTADO ACUMULADO",
})

_MACRO_GRUPOS_NIVEL_1 = frozenset({
    "TRIBUTOS SOBRE RECEITAS OPERACIONAIS",
    "CUSTO",
    "DESPESAS",
    "CUSTO E DESPESAS VARIAVEIS",
    "CUSTO E DESPESAS FIXOS",
    "RESULTADO FINANCEIRO",
    "DEPRECIACAO",
    "IRPJ - DESPESA",
    "CSLL - DESPESA",
})

_SUBGRUPOS_NIVEL_2 = frozenset({
    "RECEITA DE PRESTACAO DE SERVICOS",
    "RECEITA DE VENDAS",
    "CMV - MATERIAIS",
    "CSP - MATERIAIS",
    "CSP - PESSOAL",
    "DESPESAS OPERACIONAIS",
    "DESPESAS ADMINISTRATIVAS",
    "DESPESAS COMERCIAIS",
    "DESPESAS PESSOAL",
    "DESPESAS TRIBUTARIAS",
})

_CONCILIACAO_SUBTOTAIS = frozenset({
    "RESULTADO MENSAL",
    "DIFERENCA",
    "DIFERENCA RESIDUAL",
})

_PDF_P3_OBRIGATORIOS: tuple[tuple[str, str], ...] = (
    ("receita_liquida", "RECEITA LIQUIDA"),
    ("despesas_variaveis", "CUSTOS E DESPESAS VARIAVEIS"),
    ("margem_contribuicao", "MARGEM DE CONTRIBUICAO"),
    ("despesas_fixas", "CUSTOS E DESPESAS FIXOS"),
    ("ebitda", "EBITDA"),
    ("resultado_financeiro", "RESULTADO FINANCEIRO"),
    ("depreciacao_irpj", "DEPRECIACAO E IRPJ"),
    ("resultado_liquido", "RESULTADO LIQUIDO"),
)

_PDF_P4_ITENS: tuple[tuple[str, str, str, str], ...] = (
    ("Materiais (CMV e CSP)", "CMV_CSP", "MATERIAIS", "VARIAVEL"),
    ("Pessoal da produção", "CUSTO E DESPESAS FIXOS", "CSP - PESSOAL", "FIXO"),
    ("Despesas comerciais e taxas", "CUSTO E DESPESAS VARIAVEIS", "DESPESAS COMERCIAIS", "VARIAVEL"),
    ("Despesas operacionais", "CUSTO E DESPESAS FIXOS", "DESPESAS OPERACIONAIS", "FIXO"),
    ("Despesas administrativas", "CUSTO E DESPESAS FIXOS", "DESPESAS ADMINISTRATIVAS", "FIXO"),
    ("Pessoal administrativo", "CUSTO E DESPESAS FIXOS", "DESPESAS PESSOAL", "FIXO"),
    ("Tributárias", "CUSTO E DESPESAS FIXOS", "DESPESAS TRIBUTARIAS", "FIXO"),
)

_MENSAL_COLS: tuple[str, ...] = (
    "ano_mes",
    "visao",
    "rob",
    "deducoes",
    "receita_liquida",
    "cmv_csp",
    "lucro_bruto",
    "despesas_variaveis",
    "margem_contribuicao",
    "despesas_fixas",
    "despesas_operacionais",
    "ebitda",
    "resultado_financeiro",
    "depreciacao",
    "irpj_csll",
    "resultado_liquido",
    "fonte_tipo",
    "precisao",
    "arquivo_origem",
    "hash_origem",
    "atualizado_em",
)

_LINHA_COLS: tuple[str, ...] = (
    "ano_mes",
    "visao",
    "ordem",
    "codigo_conta",
    "descricao",
    "grupo",
    "subgrupo",
    "nivel",
    "tipo_linha",
    "regime",
    "fixo_variavel",
    "valor",
    "fonte_tipo",
    "precisao",
    "arquivo_origem",
    "hash_origem",
)


class DREDataQualityError(DataQualityError):
    """Lançada quando um arquivo DRE falha no Data Quality Gate (fail-closed)."""


@dataclass
class ParseResult:
    arquivo: str
    hash_sha256: str
    fonte_tipo: str
    precisao: str
    visoes: list[str]
    meses: list[str]
    mensal: list[dict[str, Any]] = field(default_factory=list)
    linhas: list[dict[str, Any]] = field(default_factory=list)
    resumo_gate: str = ""
    ano_ref: int | None = None


def _agora_brt_iso() -> str:
    try:
        tz = ZoneInfo("America/Sao_Paulo")
    except Exception:
        tz = dt.timezone(dt.timedelta(hours=-3))
    return dt.datetime.now(tz).isoformat(timespec="seconds")


def _nfc(texto: str) -> str:
    return unicodedata.normalize("NFC", str(texto or ""))


def _sha256_arquivo(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _resolver_db(db_path: Path | str | None) -> Path:
    if db_path is not None:
        return Path(db_path)
    return obter_caminho_db(PATHS["PROCESSED"])


def garantir_schema_dre(conn_or_path: sqlite3.Connection | Path | str) -> None:
    """Cria tabelas isoladas `dre_contabil_*` de forma idempotente (sem tocar `_schema_version`)."""
    ddl = """
    CREATE TABLE IF NOT EXISTS dre_contabil_mensal (
        ano_mes TEXT NOT NULL,
        visao TEXT NOT NULL,
        rob REAL,
        deducoes REAL,
        receita_liquida REAL,
        cmv_csp REAL,
        lucro_bruto REAL,
        despesas_variaveis REAL,
        margem_contribuicao REAL,
        despesas_fixas REAL,
        despesas_operacionais REAL,
        ebitda REAL,
        resultado_financeiro REAL,
        depreciacao REAL,
        irpj_csll REAL,
        resultado_liquido REAL,
        fonte_tipo TEXT NOT NULL,
        precisao TEXT NOT NULL,
        arquivo_origem TEXT NOT NULL,
        hash_origem TEXT NOT NULL,
        atualizado_em TEXT NOT NULL,
        PRIMARY KEY (ano_mes, visao)
    );

    CREATE TABLE IF NOT EXISTS dre_contabil_linhas (
        ano_mes TEXT NOT NULL,
        visao TEXT NOT NULL,
        ordem INTEGER NOT NULL,
        codigo_conta TEXT,
        descricao TEXT NOT NULL,
        grupo TEXT NOT NULL,
        subgrupo TEXT,
        nivel INTEGER NOT NULL,
        tipo_linha TEXT NOT NULL,
        regime TEXT NOT NULL,
        fixo_variavel TEXT NOT NULL,
        valor REAL NOT NULL,
        fonte_tipo TEXT NOT NULL,
        precisao TEXT NOT NULL,
        arquivo_origem TEXT NOT NULL,
        hash_origem TEXT NOT NULL,
        PRIMARY KEY (ano_mes, visao, ordem)
    );

    CREATE INDEX IF NOT EXISTS idx_dre_linhas_codigo
        ON dre_contabil_linhas (ano_mes, visao, codigo_conta);

    CREATE INDEX IF NOT EXISTS idx_dre_linhas_grupo
        ON dre_contabil_linhas (ano_mes, visao, grupo);

    CREATE TABLE IF NOT EXISTS dre_contabil_import_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        arquivo TEXT NOT NULL,
        hash_sha256 TEXT NOT NULL,
        fonte_tipo TEXT NOT NULL,
        visoes TEXT NOT NULL,
        meses_carregados TEXT NOT NULL,
        status TEXT NOT NULL,
        resumo_gate TEXT,
        erro TEXT,
        criado_em TEXT NOT NULL
    );
    """
    if isinstance(conn_or_path, sqlite3.Connection):
        conn_or_path.executescript(ddl)
        return
    caminho = Path(conn_or_path)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    conn = conectar_sqlite(caminho, readonly=False)
    try:
        conn.executescript(ddl)
        conn.commit()
    finally:
        conn.close()


def _parse_valor_celula_xlsx(val: Any, contexto: str) -> float:
    if val is None or val == "":
        return 0.0
    if isinstance(val, bool):
        return 0.0
    erro = detectar_erro_formula(val)
    if erro is not None:
        raise DREDataQualityError(f"Erro de fórmula ({erro}) em {contexto}.")
    if isinstance(val, (int, float)):
        fv = float(val)
        if math.isnan(fv) or math.isinf(fv):
            raise DREDataQualityError(f"Valor numérico inválido ({val!r}) em {contexto}.")
        return fv
    s = str(val).strip()
    if not s or s in ("-", "—", "–"):
        return 0.0
    s_clean = s.replace("R$", "").replace("\xa0", "").replace(" ", "")
    neg = False
    if s_clean.startswith("(") and s_clean.endswith(")"):
        neg = True
        s_clean = s_clean[1:-1]
    if "," in s_clean and "." in s_clean:
        s_clean = s_clean.replace(".", "").replace(",", ".")
    elif "," in s_clean:
        s_clean = s_clean.replace(",", ".")
    try:
        fv = float(s_clean)
    except ValueError as exc:
        raise DREDataQualityError(f"Valor não numérico ({val!r}) em {contexto}.") from exc
    if math.isnan(fv) or math.isinf(fv):
        raise DREDataQualityError(f"Valor numérico inválido ({val!r}) em {contexto}.")
    return -abs(fv) if neg else fv


def _arred2(val: float) -> float:
    r = round(float(val), 2)
    return 0.0 if abs(r) < 0.005 else r


def _normalizar_regime(raw: Any) -> str:
    norm = normalizar_texto(raw)
    if not norm:
        return "NAO_INFORMADO"
    if "COMPET" in norm:
        return "COMPETENCIA"
    if "CAIXA" in norm:
        return "CAIXA"
    if "MIST" in norm:
        return "MISTO"
    return "NAO_INFORMADO"


def _combinar_regimes(regimes: set[str]) -> str:
    validos = {r for r in regimes if r in ("COMPETENCIA", "CAIXA", "MISTO")}
    if not validos:
        return "NAO_INFORMADO"
    if len(validos) == 1:
        return next(iter(validos))
    return "MISTO"


def descobrir_arquivos_dre(base_dir: Path | str | None = None) -> dict[str, Any]:
    """Localiza o workbook `.xlsx` vencedor por ano e o PDF preliminar de `2026-09`."""
    raiz = Path(base_dir) if base_dir is not None else DEFAULT_DRE_DIR
    if not raiz.exists():
        raise FileNotFoundError(f"Diretório DRE não encontrado: {raiz}")

    candidatos_xlsx: dict[int, list[tuple[tuple[str, float, str], Path]]] = {}
    candidatos_pdf: list[tuple[tuple[int, float, str], Path]] = []

    for p in sorted(raiz.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(raiz)
        if any("ANTIGO" in normalizar_texto(_nfc(part)) for part in rel.parts[:-1]):
            continue
        nome_nfc = _nfc(p.name)
        nome_norm = normalizar_texto(nome_nfc)
        suffix = p.suffix.lower()

        if suffix == ".xlsx":
            if nome_nfc.startswith("~$") or nome_norm.startswith("CUMULATIVO"):
                continue
            if any(t in nome_norm for t in _EXCLUIR_XLSX_TERMOS):
                continue
            if "EFICACIA" not in nome_norm or "DEMONSTRACOES CONTABEIS" not in nome_norm:
                continue
            if "CUSTOMIZADAS" not in nome_norm and "GERENCIAIS" not in nome_norm:
                continue
            m = _RE_YYYYMM.search(nome_norm)
            if not m:
                continue
            yyyymm = f"{m.group(1)}{m.group(2)}"
            ano = int(m.group(1))
            candidatos_xlsx.setdefault(ano, []).append(
                ((yyyymm, p.stat().st_mtime, nome_nfc), p)
            )
        elif suffix == ".pdf":
            if "BALANCETE" in nome_norm:
                continue
            if (
                "APRESENTACAO" in nome_norm
                and "COMPETENCIA" in nome_norm
                and "DEMONSTRACOES CONTABEIS" in nome_norm
            ):
                pasta_2026_09 = 1 if any("2026.09" in _nfc(part) for part in rel.parts) else 0
                candidatos_pdf.append(((pasta_2026_09, p.stat().st_mtime, nome_nfc), p))

    xlsx_vencedores: dict[int, Path] = {}
    for ano, lista in sorted(candidatos_xlsx.items()):
        lista.sort(key=lambda item: item[0])
        xlsx_vencedores[ano] = lista[-1][1]

    pdf_preliminar: Path | None = None
    if candidatos_pdf:
        candidatos_pdf.sort(key=lambda item: item[0])
        pdf_preliminar = candidatos_pdf[-1][1]

    return {
        "xlsx_por_ano": xlsx_vencedores,
        "pdf_preliminar_2026_09": pdf_preliminar,
    }


def _selecionar_abas_xlsx(sheetnames: list[str]) -> dict[str, str]:
    mapa: dict[str, str] = {}
    if "DRE Gerencial 02" in sheetnames:
        mapa["GERENCIAL"] = "DRE Gerencial 02"
    elif "DRE Gerencial" in sheetnames:
        mapa["GERENCIAL"] = "DRE Gerencial"
    if "DRE" in sheetnames:
        mapa["OFICIAL"] = "DRE"
    return mapa


def _detectar_header_e_colunas(
    rows: list[tuple[Any, ...]],
    contexto: str,
) -> tuple[int, dict[str, int], int, list[tuple[int, str]]]:
    """Localiza linha de cabeçalho, colunas estruturais, coluna acumulada e 12 meses."""
    for idx_r, row in enumerate(rows[:12]):
        norms = [normalizar_texto(c) for c in row]
        col_codigo = next((i for i, t in enumerate(norms) if t == "CODIGO"), None)
        if col_codigo is None:
            continue
        col_desc = next((i for i, t in enumerate(norms) if "DESCRIC" in t), col_codigo + 1)
        col_regime = next(
            (i for i, t in enumerate(norms) if "CAIXA" in t and "COMPET" in t),
            None,
        )
        datas: list[tuple[int, dt.date]] = []
        for ci, val in enumerate(row):
            if isinstance(val, dt.datetime):
                datas.append((ci, val.date()))
            elif isinstance(val, dt.date):
                datas.append((ci, val))
        if len(datas) < 12:
            continue
        # Trata coluna acumulada com header YYYY-01-31 duplicado (aba DRE 2025/2026)
        if (
            len(datas) >= 13
            and (datas[0][1].year, datas[0][1].month) == (datas[1][1].year, datas[1][1].month)
        ):
            acum_col = datas[0][0]
            month_datas = datas[1:13]
        else:
            month_datas = datas[:12]
            acum_col = month_datas[0][0] - 1

        # Valida sequência de meses do mesmo ano
        meses_cols = [(ci, f"{d.year:04d}-{d.month:02d}") for ci, d in month_datas]
        cols_meta = {
            "grupo": 0,
            "codigo": col_codigo,
            "desc": col_desc,
            "regime": col_regime if col_regime is not None else -1,
        }
        return idx_r, cols_meta, acum_col, meses_cols

    raise DREDataQualityError(f"Cabeçalho padrão (Código + 12 meses) não encontrado em {contexto}.")


def _validar_cnpj_rows(rows: list[tuple[Any, ...]], contexto: str) -> None:
    encontrados: list[str] = []
    for row in rows[:6]:
        for cell in row[:8]:
            if isinstance(cell, str):
                for m in _RE_CNPJ.findall(cell):
                    encontrados.append(m)
    if encontrados and CNPJ_ESPERADO not in encontrados:
        raise DREDataQualityError(
            f"CNPJ divergente em {contexto}: encontrado {encontrados[0]}, esperado {CNPJ_ESPERADO}."
        )


def _cell_at(row: tuple[Any, ...], idx: int) -> Any:
    if idx < 0 or idx >= len(row):
        return None
    return row[idx]


def _parsear_aba_xlsx(
    rows: list[tuple[Any, ...]],
    *,
    nome_aba: str,
    visao: str,
    arquivo_nome: str,
    hash_sha256: str,
    atualizado_em: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, int]:
    contexto = f"{arquivo_nome} [{nome_aba}]"
    _validar_cnpj_rows(rows, contexto)
    header_idx, cols, acum_col, meses_cols = _detectar_header_e_colunas(rows, contexto)
    ano_ref = int(meses_cols[0][1][:4])

    # Coleta bruta de linhas após o cabeçalho
    raw_items: list[dict[str, Any]] = []
    key_rows: dict[str, dict[str, float]] = {}
    key_acum: dict[str, float] = {}
    subgrupo_mes: dict[str, dict[str, float]] = {
        ym: {"CMV - MATERIAIS": 0.0, "CSP - MATERIAIS": 0.0, "CUSTO": 0.0, "DESPESAS": 0.0, "IRPJ - DESPESA": 0.0, "CSLL - DESPESA": 0.0}
        for _, ym in meses_cols
    }
    residuais_mes: dict[str, float] = {}

    macro_atual = ""
    subgrupo_atual = ""
    fixo_var_atual = "NAO_APLICAVEL"
    em_conciliacao = False
    em_composicao_conc = False
    tem_fixo_variavel = False

    def _ler_valores(row: tuple[Any, ...], row_num: int) -> tuple[float, dict[str, float]]:
        acum_val = _parse_valor_celula_xlsx(
            _cell_at(row, acum_col), f"{contexto} r{row_num} col={acum_col}"
        )
        mvals: dict[str, float] = {}
        for ci, ym in meses_cols:
            mvals[ym] = _parse_valor_celula_xlsx(
                _cell_at(row, ci), f"{contexto} r{row_num} {ym}"
            )
        return acum_val, mvals

    for offset, row in enumerate(rows[header_idx + 1 :], start=header_idx + 2):
        c_grp_raw = _cell_at(row, cols["grupo"])
        c_cod_raw = _cell_at(row, cols["codigo"])
        c_desc_raw = _cell_at(row, cols["desc"])
        c_reg_raw = _cell_at(row, cols["regime"])

        c_grp = str(c_grp_raw).strip() if c_grp_raw is not None else ""
        c_cod = str(c_cod_raw).strip() if c_cod_raw is not None else ""
        c_desc = str(c_desc_raw).strip() if c_desc_raw is not None else ""
        grp_norm = normalizar_texto(c_grp)
        cod_norm = normalizar_texto(c_cod)

        if not c_grp and not c_cod and not c_desc:
            continue

        # Ignora linha de margem % solta logo abaixo de RESULTADO ACUMULADO
        if not c_grp and not c_cod and not c_desc:
            continue

        # Início da seção de conciliação com oficial
        if grp_norm == "CONCILIACAO COM OFICIAL":
            em_conciliacao = True
            em_composicao_conc = False
            macro_atual = "CONCILIACAO_OFICIAL"
            subgrupo_atual = ""
            fixo_var_atual = "NAO_APLICAVEL"
            continue

        if em_conciliacao:
            if grp_norm == "COMPOSICAO DA DIFERENCA":
                em_composicao_conc = True
                continue
            if cod_norm == "TOTAL" and not c_grp:
                continue
            acum_val, mvals = _ler_valores(row, offset)
            if grp_norm in _CONCILIACAO_SUBTOTAIS:
                if grp_norm == "DIFERENCA RESIDUAL":
                    residuais_mes = mvals
                raw_items.append({
                    "codigo_conta": None,
                    "descricao": c_grp,
                    "grupo": "CONCILIACAO_OFICIAL",
                    "subgrupo": None,
                    "nivel": 1,
                    "tipo_linha": "CONCILIACAO",
                    "regime": "NAO_INFORMADO",
                    "fixo_variavel": "NAO_APLICAVEL",
                    "valores": mvals,
                    "acum": acum_val,
                })
            elif em_composicao_conc or c_cod or c_desc:
                desc_item = c_desc if c_desc else c_cod
                raw_items.append({
                    "codigo_conta": c_cod or None,
                    "descricao": desc_item,
                    "grupo": "CONCILIACAO_OFICIAL",
                    "subgrupo": "COMPOSICAO_DA_DIFERENCA",
                    "nivel": 2,
                    "tipo_linha": "CONCILIACAO",
                    "regime": _normalizar_regime(c_reg_raw),
                    "fixo_variavel": "NAO_APLICAVEL",
                    "valores": mvals,
                    "acum": acum_val,
                })
            continue

        # Cabeçalho de grupo / subtotal / subgrupo na coluna A
        if c_grp:
            acum_val, mvals = _ler_valores(row, offset)

            if grp_norm == "CUSTO E DESPESAS VARIAVEIS":
                tem_fixo_variavel = True
                fixo_var_atual = "VARIAVEL"
                macro_atual = grp_norm
                subgrupo_atual = ""
            elif grp_norm == "CUSTO E DESPESAS FIXOS":
                tem_fixo_variavel = True
                fixo_var_atual = "FIXO"
                macro_atual = grp_norm
                subgrupo_atual = ""
            elif grp_norm in (
                "RECEITA OPERACIONAL BRUTA",
                "TRIBUTOS SOBRE RECEITAS OPERACIONAIS",
                "RECEITA LIQUIDA",
                "MARGEM DE CONTRIBUICAO",
                "EBITDA",
                "RESULTADO FINANCEIRO",
                "DEPRECIACAO",
                "IRPJ - DESPESA",
                "CSLL - DESPESA",
                "RESULTADO LIQUIDO MENSAL",
                "RESULTADO ACUMULADO",
                "CUSTO",
                "DESPESAS",
            ):
                fixo_var_atual = "NAO_APLICAVEL"
                macro_atual = grp_norm
                subgrupo_atual = ""
            elif grp_norm in _SUBGRUPOS_NIVEL_2:
                subgrupo_atual = grp_norm

            if grp_norm in _TOTAIS_NIVEL_0:
                nivel, tipo_linha = 0, "TOTAL"
            elif grp_norm in _MACRO_GRUPOS_NIVEL_1:
                nivel, tipo_linha = 1, "SUBTOTAL"
            elif grp_norm in _SUBGRUPOS_NIVEL_2:
                nivel, tipo_linha = 2, "SUBGRUPO"
            else:
                nivel, tipo_linha = 1, "SUBTOTAL"

            key_rows[grp_norm] = mvals
            key_acum[grp_norm] = acum_val
            if grp_norm in ("CMV - MATERIAIS", "CSP - MATERIAIS", "CUSTO", "DESPESAS", "IRPJ - DESPESA", "CSLL - DESPESA"):
                for _, ym in meses_cols:
                    subgrupo_mes[ym][grp_norm] = mvals[ym]

            raw_items.append({
                "codigo_conta": None,
                "descricao": c_grp,
                "grupo": macro_atual or grp_norm,
                "subgrupo": subgrupo_atual if nivel == 2 else None,
                "nivel": nivel,
                "tipo_linha": tipo_linha,
                "regime": _normalizar_regime(c_reg_raw),
                "fixo_variavel": fixo_var_atual if nivel == 2 or grp_norm in ("CUSTO E DESPESAS VARIAVEIS", "CUSTO E DESPESAS FIXOS") else "NAO_APLICAVEL",
                "valores": mvals,
                "acum": acum_val,
            })
            continue

        # Linha analítica
        if c_cod or c_desc:
            acum_val, mvals = _ler_valores(row, offset)
            raw_items.append({
                "codigo_conta": c_cod or None,
                "descricao": c_desc or c_cod,
                "grupo": macro_atual or "OUTROS",
                "subgrupo": subgrupo_atual or None,
                "nivel": 3,
                "tipo_linha": "ANALITICA",
                "regime": _normalizar_regime(c_reg_raw),
                "fixo_variavel": fixo_var_atual,
                "valores": mvals,
                "acum": acum_val,
            })

    # Validação de presença dos subtotais mínimos
    obrigatorios = (
        "RECEITA OPERACIONAL BRUTA",
        "TRIBUTOS SOBRE RECEITAS OPERACIONAIS",
        "RECEITA LIQUIDA",
        "EBITDA",
        "RESULTADO LIQUIDO MENSAL",
    )
    faltantes = [k for k in obrigatorios if k not in key_rows]
    if faltantes:
        raise DREDataQualityError(
            f"Subtotais obrigatórios ausentes em {contexto}: {', '.join(faltantes)}."
        )

    # Identifica meses com movimento real (pula meses futuros totalmente zerados)
    meses_ativos: list[str] = []
    for _, ym in meses_cols:
        rob_v = key_rows["RECEITA OPERACIONAL BRUTA"][ym]
        rl_v = key_rows["RECEITA LIQUIDA"][ym]
        ebitda_v = key_rows["EBITDA"][ym]
        res_v = key_rows["RESULTADO LIQUIDO MENSAL"][ym]
        alguma_analitica = any(
            it["tipo_linha"] == "ANALITICA" and abs(it["valores"][ym]) > 0.005
            for it in raw_items
        )
        if (
            abs(rob_v) > 0.005
            or abs(rl_v) > 0.005
            or abs(ebitda_v) > 0.005
            or abs(res_v) > 0.005
            or alguma_analitica
        ):
            meses_ativos.append(ym)

    if not meses_ativos:
        raise DREDataQualityError(f"Nenhum mês com dados encontrado em {contexto}.")

    # Calcula regime agregado para cabeçalhos sem tag explícita (com base nas analíticas filhas)
    regimes_por_subgrupo: dict[tuple[str, str], set[str]] = {}
    regimes_por_grupo: dict[str, set[str]] = {}
    for it in raw_items:
        if it["tipo_linha"] == "ANALITICA" and it["regime"] != "NAO_INFORMADO":
            regimes_por_grupo.setdefault(it["grupo"], set()).add(it["regime"])
            if it["subgrupo"]:
                regimes_por_subgrupo.setdefault((it["grupo"], it["subgrupo"]), set()).add(it["regime"])

    for it in raw_items:
        if it["regime"] == "NAO_INFORMADO":
            if it["tipo_linha"] == "SUBGRUPO" and it["subgrupo"]:
                it["regime"] = _combinar_regimes(
                    regimes_por_subgrupo.get((it["grupo"], it["subgrupo"]), set())
                )
            elif it["tipo_linha"] == "SUBTOTAL":
                it["regime"] = _combinar_regimes(regimes_por_grupo.get(it["grupo"], set()))

    # Data Quality Gate 1: acumulado da planilha vs soma dos 12 meses
    max_acum_err = 0.0
    for k in (
        "RECEITA OPERACIONAL BRUTA",
        "RECEITA LIQUIDA",
        "EBITDA",
        "RESULTADO LIQUIDO MENSAL",
    ):
        if k in key_rows:
            soma_meses = sum(key_rows[k][ym] for _, ym in meses_cols)
            err_ac = abs(key_acum[k] - soma_meses)
            max_acum_err = max(max_acum_err, err_ac)
            if err_ac > TOLERANCIA_XLSX:
                raise DREDataQualityError(
                    f"Gate acumulado falhou em {contexto} [{k}]: "
                    f"acum={key_acum[k]:.2f} soma={soma_meses:.2f} diff={err_ac:.4f} > {TOLERANCIA_XLSX:.2f}"
                )

    mensal_rows: list[dict[str, Any]] = []
    linhas_rows: list[dict[str, Any]] = []
    max_cascade_err = 0.0
    max_residual_err = 0.0

    for ym in meses_ativos:
        rob = _arred2(key_rows["RECEITA OPERACIONAL BRUTA"][ym])
        deducoes = _arred2(key_rows["TRIBUTOS SOBRE RECEITAS OPERACIONAIS"][ym])
        rl = _arred2(key_rows["RECEITA LIQUIDA"][ym])
        cmv_mat = _arred2(subgrupo_mes[ym]["CMV - MATERIAIS"])
        csp_mat = _arred2(subgrupo_mes[ym]["CSP - MATERIAIS"])
        cmv_csp = _arred2(cmv_mat + csp_mat)
        lucro_bruto = _arred2(rl + cmv_csp)

        desp_var: float | None = None
        mc: float | None = None
        desp_fix: float | None = None
        if tem_fixo_variavel and "MARGEM DE CONTRIBUICAO" in key_rows:
            desp_var = _arred2(key_rows["CUSTO E DESPESAS VARIAVEIS"][ym])
            mc = _arred2(key_rows["MARGEM DE CONTRIBUICAO"][ym])
            desp_fix = _arred2(key_rows["CUSTO E DESPESAS FIXOS"][ym])

        ebitda = _arred2(key_rows["EBITDA"][ym])
        desp_op = _arred2(ebitda - lucro_bruto)
        res_fin = _arred2(key_rows.get("RESULTADO FINANCEIRO", {}).get(ym, 0.0))
        depr = _arred2(key_rows.get("DEPRECIACAO", {}).get(ym, 0.0))
        irpj = _arred2(subgrupo_mes[ym]["IRPJ - DESPESA"])
        csll = _arred2(subgrupo_mes[ym]["CSLL - DESPESA"])
        irpj_csll = _arred2(irpj + csll)
        res_liq = _arred2(key_rows["RESULTADO LIQUIDO MENSAL"][ym])

        # Data Quality Gate 2: cascata matemática por mês (<= R$ 0,05)
        checks: list[tuple[str, float]] = [
            ("ROB+Deduções=RL", abs((rob + deducoes) - rl)),
            ("RL+CMV_CSP=LucroBruto", abs((rl + cmv_csp) - lucro_bruto)),
            ("EBITDA+Fin+Depr+IRPJ_CSLL=ResLiq", abs((ebitda + res_fin + depr + irpj_csll) - res_liq)),
        ]
        if desp_var is not None and mc is not None and desp_fix is not None:
            checks.append(("RL+DespVar=MC", abs((rl + desp_var) - mc)))
            checks.append(("MC+DespFix=EBITDA", abs((mc + desp_fix) - ebitda)))
        else:
            custo_tot = _arred2(subgrupo_mes[ym]["CUSTO"])
            desp_tot = _arred2(subgrupo_mes[ym]["DESPESAS"])
            checks.append(("RL+Custo+Despesas=EBITDA", abs((rl + custo_tot + desp_tot) - ebitda)))

        for eq_nome, diff in checks:
            max_cascade_err = max(max_cascade_err, diff)
            if diff > TOLERANCIA_XLSX:
                raise DREDataQualityError(
                    f"Gate cascata falhou em {contexto} {ym} ({eq_nome}): "
                    f"diff={diff:.4f} > {TOLERANCIA_XLSX:.2f}"
                )

        if ym in residuais_mes:
            r_err = abs(residuais_mes[ym])
            max_residual_err = max(max_residual_err, r_err)
            if r_err > TOLERANCIA_XLSX:
                raise DREDataQualityError(
                    f"Gate conciliação residual falhou em {contexto} {ym}: "
                    f"residual={residuais_mes[ym]:.4f} > {TOLERANCIA_XLSX:.2f}"
                )

        mensal_rows.append({
            "ano_mes": ym,
            "visao": visao,
            "rob": rob,
            "deducoes": deducoes,
            "receita_liquida": rl,
            "cmv_csp": cmv_csp,
            "lucro_bruto": lucro_bruto,
            "despesas_variaveis": desp_var,
            "margem_contribuicao": mc,
            "despesas_fixas": desp_fix,
            "despesas_operacionais": desp_op,
            "ebitda": ebitda,
            "resultado_financeiro": res_fin,
            "depreciacao": depr,
            "irpj_csll": irpj_csll,
            "resultado_liquido": res_liq,
            "fonte_tipo": "XLSX",
            "precisao": "CENTAVOS",
            "arquivo_origem": arquivo_nome,
            "hash_origem": hash_sha256,
            "atualizado_em": atualizado_em,
        })

        for ordem, it in enumerate(raw_items, start=1):
            linhas_rows.append({
                "ano_mes": ym,
                "visao": visao,
                "ordem": ordem,
                "codigo_conta": it["codigo_conta"],
                "descricao": it["descricao"],
                "grupo": it["grupo"],
                "subgrupo": it["subgrupo"],
                "nivel": it["nivel"],
                "tipo_linha": it["tipo_linha"],
                "regime": it["regime"],
                "fixo_variavel": it["fixo_variavel"],
                "valor": _arred2(it["valores"][ym]),
                "fonte_tipo": "XLSX",
                "precisao": "CENTAVOS",
                "arquivo_origem": arquivo_nome,
                "hash_origem": hash_sha256,
            })

    resumo_gate = (
        f"{visao}[{nome_aba}]: {len(meses_ativos)}m, "
        f"max_cascata={max_cascade_err:.4f}, max_acum={max_acum_err:.4f}, "
        f"max_residual={max_residual_err:.4f}, tol={TOLERANCIA_XLSX:.2f}"
    )
    return mensal_rows, linhas_rows, resumo_gate, ano_ref


def parsear_xlsx_dre(path: Path | str, *, atualizado_em: str | None = None) -> ParseResult:
    """Extrai visões `GERENCIAL` e `OFICIAL` de um workbook `.xlsx` com Quality Gate fail-closed."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Arquivo XLSX não encontrado: {p}")
    arquivo_nome = _nfc(p.name)
    hash_sha256 = _sha256_arquivo(p)
    ts_now = atualizado_em or _agora_brt_iso()

    wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
    try:
        abas = _selecionar_abas_xlsx(wb.sheetnames)
        if not abas:
            raise DREDataQualityError(
                f"Nenhuma aba DRE esperada encontrada em {arquivo_nome} (abas: {wb.sheetnames})."
            )
        mensal_all: list[dict[str, Any]] = []
        linhas_all: list[dict[str, Any]] = []
        resumos: list[str] = []
        meses_set: set[str] = set()
        ano_ref: int | None = None

        for visao in ("GERENCIAL", "OFICIAL"):
            nome_aba = abas.get(visao)
            if not nome_aba:
                continue
            ws = wb[nome_aba]
            rows = list(ws.iter_rows(values_only=True))
            m_rows, l_rows, r_gate, a_ref = _parsear_aba_xlsx(
                rows,
                nome_aba=nome_aba,
                visao=visao,
                arquivo_nome=arquivo_nome,
                hash_sha256=hash_sha256,
                atualizado_em=ts_now,
            )
            mensal_all.extend(m_rows)
            linhas_all.extend(l_rows)
            resumos.append(r_gate)
            for mr in m_rows:
                meses_set.add(mr["ano_mes"])
            if ano_ref is None:
                ano_ref = a_ref

        return ParseResult(
            arquivo=arquivo_nome,
            hash_sha256=hash_sha256,
            fonte_tipo="XLSX",
            precisao="CENTAVOS",
            visoes=[v for v in ("GERENCIAL", "OFICIAL") if v in abas],
            meses=sorted(meses_set),
            mensal=mensal_all,
            linhas=linhas_all,
            resumo_gate=" | ".join(resumos),
            ano_ref=ano_ref,
        )
    finally:
        wb.close()


def _parse_num_br_milhar(token: str) -> float:
    s = token.strip()
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1].strip()
    s = s.replace(".", "").replace(",", ".")
    v = float(s) * 1000.0
    return _arred2(-abs(v) if neg else v)


def _extrair_valores_p3_set26(texto_p3: str, contexto: str) -> dict[str, float]:
    """Extrai EXCLUSIVAMENTE a coluna `Set/26` da página 3 (DRE Mensal em R$ mil)."""
    linhas = [ln.strip() for ln in texto_p3.splitlines() if ln.strip()]
    idx_set: int | None = None
    for ln in linhas:
        ln_norm = normalizar_texto(ln)
        if "SET/26" in ln_norm and "R$" in ln_norm and "MIL" in ln_norm:
            tokens_mes = re.findall(
                r"(?:JAN|FEV|MAR|ABR|MAI|JUN|JUL|AGO|SET|OUT|NOV|DEZ)/\d{2}|ACUM\.\s*\d{4}",
                ln_norm,
            )
            if "SET/26" in tokens_mes:
                idx_set = tokens_mes.index("SET/26")
                break
    if idx_set is None:
        raise DREDataQualityError(
            f"Cabeçalho 'Set/26' (R$ mil) não encontrado na página 3 de {contexto}."
        )

    encontrados: dict[str, float] = {}
    for ln in linhas:
        ln_norm = normalizar_texto(ln)
        if "MARGEM DE CONTRIBUICAO (%)" in ln_norm or "%" in ln_norm:
            continue
        for chave, marcador in _PDF_P3_OBRIGATORIOS:
            if chave in encontrados:
                continue
            if marcador in ln_norm:
                nums = _RE_NUM_BR_MILHAR.findall(ln)
                if len(nums) > idx_set:
                    encontrados[chave] = _parse_num_br_milhar(nums[idx_set])
                break

    faltantes = [k for k, _ in _PDF_P3_OBRIGATORIOS if k not in encontrados]
    if faltantes:
        raise DREDataQualityError(
            f"Linhas obrigatórias ausentes na página 3 de {contexto}: {', '.join(faltantes)}."
        )
    return encontrados


def _extrair_itens_p4_set26(texto_p4: str) -> list[tuple[str, str, str, str, float]]:
    """Extrai breakdown opcional de Setembro (última coluna R$ ... mil) da página 4."""
    linhas = [ln.strip() for ln in texto_p4.splitlines() if ln.strip()]
    itens: list[tuple[str, str, str, str, float]] = []
    for label, grupo, subgrupo, fixo_var in _PDF_P4_ITENS:
        label_norm = normalizar_texto(label)
        for ln in linhas:
            ln_norm = normalizar_texto(ln)
            if ln_norm.startswith(label_norm):
                matches = _RE_RS_MIL_VAL.findall(ln)
                if matches:
                    neg_raw, pos_raw = matches[-1]
                    if neg_raw:
                        val = _parse_num_br_milhar(f"({neg_raw})")
                    else:
                        val = _parse_num_br_milhar(pos_raw)
                    itens.append((label, grupo, subgrupo, fixo_var, val))
                break
    return itens


def parsear_pdf_preliminar_2026_09(
    path: Path | str,
    *,
    atualizado_em: str | None = None,
) -> ParseResult:
    """Extrai EXCLUSIVAMENTE `2026-09` do PDF de apresentação (`PDF_PRELIMINAR`, `MILHAR`)."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Arquivo PDF não encontrado: {p}")
    arquivo_nome = _nfc(p.name)
    hash_sha256 = _sha256_arquivo(p)
    ts_now = atualizado_em or _agora_brt_iso()

    if pypdf is None:
        raise RuntimeError(
            "Dependência 'pypdf' não instalada neste ambiente. "
            "Processe o PDF localmente e use --export-snapshot / --import-snapshot em produção."
        )
    pypdf_logger = logging.getLogger("pypdf")
    nivel_anterior = pypdf_logger.level
    pypdf_logger.setLevel(logging.ERROR)
    try:
        reader = pypdf.PdfReader(str(p))
        if len(reader.pages) < 3:
            raise DREDataQualityError(
                f"PDF preliminar inválido ({arquivo_nome}): apenas {len(reader.pages)} página(s)."
            )
        texto_p3 = reader.pages[2].extract_text() or ""
        texto_p4 = reader.pages[3].extract_text() if len(reader.pages) >= 4 else ""
    finally:
        pypdf_logger.setLevel(nivel_anterior)

    vals = _extrair_valores_p3_set26(texto_p3, arquivo_nome)
    itens_p4 = _extrair_itens_p4_set26(texto_p4)

    rl = vals["receita_liquida"]
    desp_var = vals["despesas_variaveis"]
    mc = vals["margem_contribuicao"]
    desp_fix = vals["despesas_fixas"]
    ebitda = vals["ebitda"]
    res_fin = vals["resultado_financeiro"]
    depr_irpj = vals["depreciacao_irpj"]
    res_liq = vals["resultado_liquido"]

    # Validação de finitude e sinais básicos
    for k, v in vals.items():
        if v is None or math.isnan(v) or math.isinf(v):
            raise DREDataQualityError(f"PDF preliminar {arquivo_nome}: valor inválido em '{k}'.")
    if rl <= 0:
        raise DREDataQualityError(
            f"PDF preliminar {arquivo_nome}: receita_liquida deve ser > 0 (obtido {rl:.2f})."
        )

    # Data Quality Gate PDF (tolerância de arredondamento de milhar = R$ 200,00)
    diff_mc = abs((rl + desp_var) - mc)
    diff_ebitda = abs((mc + desp_fix) - ebitda)
    diff_res = abs((ebitda + res_fin + depr_irpj) - res_liq)

    gate_parts = [
        f"diff_mc={diff_mc:.2f}",
        f"diff_ebitda={diff_ebitda:.2f}",
        f"diff_res={diff_res:.2f}",
    ]
    for nome_eq, diff in (
        ("RL+DespVar=MC", diff_mc),
        ("MC+DespFix=EBITDA", diff_ebitda),
        ("EBITDA+Fin+DeprIRPJ=ResLiq", diff_res),
    ):
        if diff > TOLERANCIA_PDF_MILHAR:
            raise DREDataQualityError(
                f"Gate PDF preliminar falhou ({arquivo_nome} 2026-09 {nome_eq}): "
                f"diff={diff:.2f} > {TOLERANCIA_PDF_MILHAR:.2f}"
            )

    cmv_csp: float | None = None
    lucro_bruto: float | None = None
    desp_op: float | None = None
    if itens_p4:
        soma_p4 = rl + sum(v for _, _, _, _, v in itens_p4)
        diff_p4 = abs(soma_p4 - ebitda)
        gate_parts.append(f"diff_p4={diff_p4:.2f}")
        if diff_p4 > TOLERANCIA_PDF_MILHAR:
            raise DREDataQualityError(
                f"Gate PDF página 4 falhou ({arquivo_nome} 2026-09): "
                f"soma_p4={soma_p4:.2f} ebitda={ebitda:.2f} diff={diff_p4:.2f} > {TOLERANCIA_PDF_MILHAR:.2f}"
            )
        mat_vals = [v for lbl, _, sub, _, v in itens_p4 if sub == "MATERIAIS"]
        if mat_vals:
            cmv_csp = _arred2(mat_vals[0])
            lucro_bruto = _arred2(rl + cmv_csp)
            desp_op = _arred2(ebitda - lucro_bruto)

    gate_parts.append(f"tol={TOLERANCIA_PDF_MILHAR:.2f}")
    resumo_gate = f"PDF_PRELIMINAR[2026-09]: {', '.join(gate_parts)}"

    mensal = [{
        "ano_mes": MES_PDF_PRELIMINAR_EXCLUSIVO,
        "visao": "GERENCIAL",
        "rob": None,
        "deducoes": None,
        "receita_liquida": rl,
        "cmv_csp": cmv_csp,
        "lucro_bruto": lucro_bruto,
        "despesas_variaveis": desp_var,
        "margem_contribuicao": mc,
        "despesas_fixas": desp_fix,
        "despesas_operacionais": desp_op,
        "ebitda": ebitda,
        "resultado_financeiro": res_fin,
        "depreciacao": None,
        "irpj_csll": depr_irpj,
        "resultado_liquido": res_liq,
        "fonte_tipo": "PDF_PRELIMINAR",
        "precisao": "MILHAR",
        "arquivo_origem": arquivo_nome,
        "hash_origem": hash_sha256,
        "atualizado_em": ts_now,
    }]

    linhas_raw: list[tuple[str | None, str, str, str | None, int, str, str, str, float]] = [
        (None, "RECEITA LÍQUIDA", "RECEITA LIQUIDA", None, 0, "TOTAL", "COMPETENCIA", "NAO_APLICAVEL", rl),
        (None, "CUSTO E DESPESAS VARIÁVEIS", "CUSTO E DESPESAS VARIAVEIS", None, 1, "SUBTOTAL", "COMPETENCIA", "VARIAVEL", desp_var),
        (None, "MARGEM DE CONTRIBUIÇÃO", "MARGEM DE CONTRIBUICAO", None, 0, "TOTAL", "COMPETENCIA", "NAO_APLICAVEL", mc),
        (None, "CUSTO E DESPESAS FIXOS", "CUSTO E DESPESAS FIXOS", None, 1, "SUBTOTAL", "COMPETENCIA", "FIXO", desp_fix),
    ]
    for label, grupo, subgrupo, fixo_var, val in itens_p4:
        linhas_raw.append(
            (None, label, grupo, subgrupo, 2, "SUBGRUPO", "COMPETENCIA", fixo_var, val)
        )
    linhas_raw.extend([
        (None, "EBITDA", "EBITDA", None, 0, "TOTAL", "COMPETENCIA", "NAO_APLICAVEL", ebitda),
        (None, "RESULTADO FINANCEIRO", "RESULTADO FINANCEIRO", None, 1, "SUBTOTAL", "COMPETENCIA", "NAO_APLICAVEL", res_fin),
        (None, "Depreciação e IRPJ (combinado)", "IRPJ - DESPESA", None, 1, "SUBTOTAL", "COMPETENCIA", "NAO_APLICAVEL", depr_irpj),
        (None, "RESULTADO LÍQUIDO MENSAL", "RESULTADO LIQUIDO MENSAL", None, 0, "TOTAL", "COMPETENCIA", "NAO_APLICAVEL", res_liq),
    ])

    linhas: list[dict[str, Any]] = []
    for ordem, (cod, desc, grp, sub, niv, tlin, reg, fv, val) in enumerate(linhas_raw, start=1):
        linhas.append({
            "ano_mes": MES_PDF_PRELIMINAR_EXCLUSIVO,
            "visao": "GERENCIAL",
            "ordem": ordem,
            "codigo_conta": cod,
            "descricao": desc,
            "grupo": grp,
            "subgrupo": sub,
            "nivel": niv,
            "tipo_linha": tlin,
            "regime": reg,
            "fixo_variavel": fv,
            "valor": _arred2(val),
            "fonte_tipo": "PDF_PRELIMINAR",
            "precisao": "MILHAR",
            "arquivo_origem": arquivo_nome,
            "hash_origem": hash_sha256,
        })

    return ParseResult(
        arquivo=arquivo_nome,
        hash_sha256=hash_sha256,
        fonte_tipo="PDF_PRELIMINAR",
        precisao="MILHAR",
        visoes=["GERENCIAL"],
        meses=[MES_PDF_PRELIMINAR_EXCLUSIVO],
        mensal=mensal,
        linhas=linhas,
        resumo_gate=resumo_gate,
        ano_ref=2026,
    )


def _registrar_log(
    conn: sqlite3.Connection,
    *,
    arquivo: str,
    hash_sha256: str,
    fonte_tipo: str,
    visoes: list[str] | str,
    meses: list[str] | str,
    status: str,
    resumo_gate: str = "",
    erro: str = "",
    criado_em: str | None = None,
) -> None:
    v_str = visoes if isinstance(visoes, str) else ",".join(visoes)
    m_str = meses if isinstance(meses, str) else ",".join(meses)
    conn.execute(
        """
        INSERT INTO dre_contabil_import_log
            (arquivo, hash_sha256, fonte_tipo, visoes, meses_carregados, status, resumo_gate, erro, criado_em)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            arquivo,
            hash_sha256,
            fonte_tipo,
            v_str,
            m_str,
            status,
            resumo_gate or None,
            sanitizar_mensagem(erro) if erro else None,
            criado_em or _agora_brt_iso(),
        ),
    )


def _aplicar_lote_com_precedencia(
    conn: sqlite3.Connection,
    mensal_candidatos: list[dict[str, Any]],
    linhas_candidatas: list[dict[str, Any]],
    *,
    force: bool = False,
) -> tuple[list[tuple[str, str]], list[tuple[str, str]], list[tuple[str, str]]]:
    """Aplica precedência `XLSX > PDF_PRELIMINAR` dentro de uma transação já aberta."""
    linhas_por_chave: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for ln in linhas_candidatas:
        linhas_por_chave.setdefault((ln["ano_mes"], ln["visao"]), []).append(ln)

    # Deduplica em memória mantendo maior precedência (XLSX > PDF_PRELIMINAR)
    melhor_por_chave: dict[tuple[str, str], dict[str, Any]] = {}
    for m in mensal_candidatos:
        chave = (m["ano_mes"], m["visao"])
        atual = melhor_por_chave.get(chave)
        if atual is None or FONTE_PRECEDENCIA.get(m["fonte_tipo"], 0) >= FONTE_PRECEDENCIA.get(atual["fonte_tipo"], 0):
            melhor_por_chave[chave] = m

    existentes: dict[tuple[str, str], tuple[str, str]] = {}
    for am, vis, ft, ho in conn.execute(
        "SELECT ano_mes, visao, fonte_tipo, hash_origem FROM dre_contabil_mensal"
    ).fetchall():
        existentes[(str(am), str(vis))] = (str(ft), str(ho))

    gravados: list[tuple[str, str]] = []
    pulados_precedencia: list[tuple[str, str]] = []
    pulados_identicos: list[tuple[str, str]] = []

    placeholders_m = ", ".join("?" for _ in _MENSAL_COLS)
    sql_m = f"INSERT OR REPLACE INTO dre_contabil_mensal ({', '.join(_MENSAL_COLS)}) VALUES ({placeholders_m})"
    placeholders_l = ", ".join("?" for _ in _LINHA_COLS)
    sql_l = f"INSERT INTO dre_contabil_linhas ({', '.join(_LINHA_COLS)}) VALUES ({placeholders_l})"

    for chave in sorted(melhor_por_chave.keys()):
        m = melhor_por_chave[chave]
        ex = existentes.get(chave)
        if ex is not None:
            ex_fonte, ex_hash = ex
            prec_ex = FONTE_PRECEDENCIA.get(ex_fonte, 0)
            prec_novo = FONTE_PRECEDENCIA.get(m["fonte_tipo"], 0)
            if prec_novo < prec_ex:
                # Regra rígida: PDF_PRELIMINAR nunca sobrescreve XLSX
                pulados_precedencia.append(chave)
                continue
            if prec_novo == prec_ex and ex_hash == m["hash_origem"] and not force:
                pulados_identicos.append(chave)
                continue

        conn.execute(
            "DELETE FROM dre_contabil_linhas WHERE ano_mes = ? AND visao = ?",
            chave,
        )
        conn.execute(sql_m, tuple(m.get(c) for c in _MENSAL_COLS))
        for ln in linhas_por_chave.get(chave, []):
            conn.execute(sql_l, tuple(ln.get(c) for c in _LINHA_COLS))
        gravados.append(chave)

    return gravados, pulados_precedencia, pulados_identicos


def sincronizar_dre_contabil(
    base_dir: Path | str | None = None,
    db_path: Path | str | None = None,
    *,
    dry_run: bool = False,
    force: bool = False,
    lock_path: Path | str | None = None,
) -> dict[str, Any]:
    """Orquestra descoberta, parsing, Data Quality Gate e gravação transacional."""
    descoberta = descobrir_arquivos_dre(base_dir)
    xlsx_por_ano: dict[int, Path] = descoberta["xlsx_por_ano"]
    pdf_path: Path | None = descoberta["pdf_preliminar_2026_09"]
    ts_now = _agora_brt_iso()

    parsed_ok: list[ParseResult] = []
    ignorados_legado: list[dict[str, str]] = []
    rejeitados: list[dict[str, str]] = []

    target_db = _resolver_db(db_path)

    def _gravar_log_isolado(
        arquivo: str,
        hash_sha: str,
        fonte_tipo: str,
        visoes: list[str] | str,
        meses: list[str] | str,
        status: str,
        resumo_gate: str = "",
        erro: str = "",
    ) -> None:
        if dry_run:
            return
        with adquirir_lock_sync(lock_path or DEFAULT_SYNC_LOCK_PATH, timeout_segundos=5.0):
            conn_log = conectar_sqlite(target_db, readonly=False)
            try:
                garantir_schema_dre(conn_log)
                _registrar_log(
                    conn_log,
                    arquivo=arquivo,
                    hash_sha256=hash_sha,
                    fonte_tipo=fonte_tipo,
                    visoes=visoes,
                    meses=meses,
                    status=status,
                    resumo_gate=resumo_gate,
                    erro=erro,
                    criado_em=ts_now,
                )
                conn_log.commit()
            finally:
                conn_log.close()

    # 1. Parse + Gate dos workbooks .xlsx (2023..2026+)
    for ano, xp in sorted(xlsx_por_ano.items()):
        try:
            res = parsear_xlsx_dre(xp, atualizado_em=ts_now)
            parsed_ok.append(res)
        except DREDataQualityError as exc:
            h = _sha256_arquivo(xp)
            if ano in ANOS_OBRIGATORIOS or ano > max(ANOS_OBRIGATORIOS):
                rejeitados.append({"arquivo": _nfc(xp.name), "erro": str(exc)})
                _gravar_log_isolado(
                    _nfc(xp.name), h, "XLSX", "", "", "REJEITADO", erro=str(exc)
                )
                raise
            ignorados_legado.append({"arquivo": _nfc(xp.name), "erro": str(exc)})
            _gravar_log_isolado(
                _nfc(xp.name), h, "XLSX", "", "", "IGNORADO_LEGADO", erro=str(exc)
            )
            logger.warning(f"Ano bônus {ano} ignorado ({_nfc(xp.name)}): {exc}")

    # 2. Parse + Gate do PDF preliminar 2026-09 (apenas se nenhum XLSX trouxe 2026-09)
    chaves_xlsx = {(m["ano_mes"], m["visao"]) for r in parsed_ok for m in r.mensal}
    if pdf_path is not None:
        if (MES_PDF_PRELIMINAR_EXCLUSIVO, "GERENCIAL") in chaves_xlsx:
            logger.info(
                f"PDF preliminar {_nfc(pdf_path.name)} ignorado: {MES_PDF_PRELIMINAR_EXCLUSIVO} já existe em XLSX."
            )
        else:
            try:
                res_pdf = parsear_pdf_preliminar_2026_09(pdf_path, atualizado_em=ts_now)
                parsed_ok.append(res_pdf)
            except DREDataQualityError as exc:
                h = _sha256_arquivo(pdf_path)
                rejeitados.append({"arquivo": _nfc(pdf_path.name), "erro": str(exc)})
                _gravar_log_isolado(
                    _nfc(pdf_path.name),
                    h,
                    "PDF_PRELIMINAR",
                    "GERENCIAL",
                    MES_PDF_PRELIMINAR_EXCLUSIVO,
                    "REJEITADO",
                    erro=str(exc),
                )
                raise

    # Deduplica em memória garantindo XLSX > PDF_PRELIMINAR
    mensal_all = [m for r in parsed_ok for m in r.mensal]
    linhas_all = [ln for r in parsed_ok for ln in r.linhas]

    gravados: list[tuple[str, str]] = []
    pulados_prec: list[tuple[str, str]] = []
    pulados_id: list[tuple[str, str]] = []

    if not dry_run:
        target_db.parent.mkdir(parents=True, exist_ok=True)
        with adquirir_lock_sync(lock_path or DEFAULT_SYNC_LOCK_PATH, timeout_segundos=5.0):
            conn = conectar_sqlite(target_db, readonly=False)
            try:
                garantir_schema_dre(conn)
                conn.execute("BEGIN IMMEDIATE")
                gravados, pulados_prec, pulados_id = _aplicar_lote_com_precedencia(
                    conn, mensal_all, linhas_all, force=force
                )
                for r in parsed_ok:
                    status = "OK" if r.meses else "SEM_DADOS"
                    _registrar_log(
                        conn,
                        arquivo=r.arquivo,
                        hash_sha256=r.hash_sha256,
                        fonte_tipo=r.fonte_tipo,
                        visoes=r.visoes,
                        meses=r.meses,
                        status=status,
                        resumo_gate=r.resumo_gate,
                        criado_em=ts_now,
                    )
                conn.commit()
            except Exception:
                if conn.in_transaction:
                    conn.rollback()
                raise
            finally:
                conn.close()

    resumo_arquivos = [
        {
            "arquivo": r.arquivo,
            "fonte_tipo": r.fonte_tipo,
            "precisao": r.precisao,
            "visoes": r.visoes,
            "meses": r.meses,
            "qtd_mensal": len(r.mensal),
            "qtd_linhas": len(r.linhas),
            "resumo_gate": r.resumo_gate,
        }
        for r in parsed_ok
    ]

    return {
        "dry_run": dry_run,
        "executado_em": ts_now,
        "arquivos": resumo_arquivos,
        "mensal_preview": sorted(
            mensal_all, key=lambda x: (x["ano_mes"], x["visao"])
        ) if dry_run else [],
        "gravados": [f"{am}:{vis}" for am, vis in gravados],
        "pulados_precedencia": [f"{am}:{vis}" for am, vis in pulados_prec],
        "pulados_identicos": [f"{am}:{vis}" for am, vis in pulados_id],
        "ignorados_legado": ignorados_legado,
        "rejeitados": rejeitados,
        "total_mensal_lote": len(mensal_all),
        "total_linhas_lote": len(linhas_all),
    }


def exportar_snapshot_dre(db_path: Path | str | None, out_path: Path | str) -> dict[str, Any]:
    """Exporta `dre_contabil_mensal` e `dre_contabil_linhas` em `?mode=ro` para JSON versionado."""
    caminho_db = _resolver_db(db_path)
    destino = Path(out_path)
    destino.parent.mkdir(parents=True, exist_ok=True)

    conn = conectar_sqlite(caminho_db, readonly=True)
    try:
        cur_m = conn.execute(
            f"SELECT {', '.join(_MENSAL_COLS)} FROM dre_contabil_mensal ORDER BY ano_mes ASC, visao ASC"
        )
        mensal = [dict(zip(_MENSAL_COLS, r)) for r in cur_m.fetchall()]
        cur_l = conn.execute(
            f"SELECT {', '.join(_LINHA_COLS)} FROM dre_contabil_linhas ORDER BY ano_mes ASC, visao ASC, ordem ASC"
        )
        linhas = [dict(zip(_LINHA_COLS, r)) for r in cur_l.fetchall()]
    finally:
        conn.close()

    payload = {
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "exportado_em": _agora_brt_iso(),
        "mensal": mensal,
        "linhas": linhas,
    }
    destino.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "arquivo": str(destino),
        "qtd_mensal": len(mensal),
        "qtd_linhas": len(linhas),
    }


def importar_snapshot_dre(
    snapshot_path: Path | str,
    db_path: Path | str | None = None,
    *,
    force: bool = False,
    lock_path: Path | str | None = None,
) -> dict[str, Any]:
    """Importa snapshot JSON de forma idempotente, respeitando `XLSX > PDF_PRELIMINAR`."""
    origem = Path(snapshot_path)
    if not origem.exists():
        raise FileNotFoundError(f"Snapshot não encontrado: {origem}")
    raw = origem.read_text(encoding="utf-8")
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload.get("schema_version") != SNAPSHOT_SCHEMA_VERSION:
        raise DREDataQualityError(
            f"Snapshot inválido ou schema_version incompatível em {origem.name}."
        )
    mensal = payload.get("mensal")
    linhas = payload.get("linhas")
    if not isinstance(mensal, list) or not isinstance(linhas, list):
        raise DREDataQualityError("Snapshot inválido: chaves 'mensal' e 'linhas' devem ser listas.")

    target_db = _resolver_db(db_path)
    target_db.parent.mkdir(parents=True, exist_ok=True)
    snap_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    ts_now = _agora_brt_iso()

    with adquirir_lock_sync(lock_path or DEFAULT_SYNC_LOCK_PATH, timeout_segundos=5.0):
        conn = conectar_sqlite(target_db, readonly=False)
        try:
            garantir_schema_dre(conn)
            conn.execute("BEGIN IMMEDIATE")
            gravados, pulados_prec, pulados_id = _aplicar_lote_com_precedencia(
                conn, mensal, linhas, force=force
            )
            meses_imp = sorted({str(m.get("ano_mes", "")) for m in mensal if m.get("ano_mes")})
            visoes_imp = sorted({str(m.get("visao", "")) for m in mensal if m.get("visao")})
            _registrar_log(
                conn,
                arquivo=f"snapshot:{origem.name}",
                hash_sha256=snap_hash,
                fonte_tipo="SNAPSHOT",
                visoes=visoes_imp,
                meses=meses_imp,
                status="OK",
                resumo_gate=(
                    f"gravados={len(gravados)}, pulados_prec={len(pulados_prec)}, "
                    f"pulados_id={len(pulados_id)}"
                ),
                criado_em=ts_now,
            )
            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

    return {
        "arquivo": origem.name,
        "gravados": [f"{am}:{vis}" for am, vis in gravados],
        "pulados_precedencia": [f"{am}:{vis}" for am, vis in pulados_prec],
        "pulados_identicos": [f"{am}:{vis}" for am, vis in pulados_id],
    }


def _fmt_brl_cli(v: float | None) -> str:
    if v is None:
        return "—"
    sinal = "-" if v < 0 else ""
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sinal}R$ {s}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Sincroniza DRE Contábil/Gerencial (.xlsx + PDF preliminar 2026-09) -> SQLite."
    )
    parser.add_argument("--dir", default="", help=f"Pasta origem das DREs (padrão: {DEFAULT_DRE_DIR}).")
    parser.add_argument("--db", default="", help="Caminho alternativo do SQLite (padrão: base_fechamentos.db).")
    parser.add_argument("--dry-run", action="store_true", help="Executa parsing e Quality Gate sem gravar no banco.")
    parser.add_argument("--force", action="store_true", help="Força regravação mesmo com hash idêntico.")
    parser.add_argument("--export-snapshot", default="", help="Exporta tabelas dre_contabil_* para JSON.")
    parser.add_argument("--import-snapshot", default="", help="Importa snapshot JSON para o SQLite.")
    parser.add_argument("--json", action="store_true", help="Exibe saída em JSON.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    db_p = Path(args.db) if args.db else None

    try:
        if args.export_snapshot:
            res = exportar_snapshot_dre(db_p, args.export_snapshot)
            print(json.dumps(res, ensure_ascii=False, indent=2) if args.json else f"Snapshot exportado: {res}")
            return 0
        if args.import_snapshot:
            res = importar_snapshot_dre(args.import_snapshot, db_p, force=bool(args.force))
            print(json.dumps(res, ensure_ascii=False, indent=2) if args.json else f"Snapshot importado: {res}")
            return 0

        dir_p = Path(args.dir) if args.dir else DEFAULT_DRE_DIR
        res = sincronizar_dre_contabil(
            dir_p,
            db_p,
            dry_run=bool(args.dry_run),
            force=bool(args.force),
        )
    except Exception as exc:
        print(f"ERRO: {sanitizar_mensagem(exc)}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    modo = "DRY-RUN" if res["dry_run"] else "APLICADO"
    print(f"[dre_contabil_sync] {modo} OK | arquivos={len(res['arquivos'])} | mensal={res['total_mensal_lote']} | linhas={res['total_linhas_lote']}")
    for arq in res["arquivos"]:
        print(
            f"  - {arq['arquivo']} | fonte={arq['fonte_tipo']} ({arq['precisao']}) | "
            f"visoes={','.join(arq['visoes'])} | meses={arq['meses'][0]}..{arq['meses'][-1]} ({len(arq['meses'])}) | "
            f"gate={arq['resumo_gate']}"
        )
    if res["dry_run"] and res["mensal_preview"]:
        print("\nMês     | Visão     | Fonte          | ROB            | Rec. Líquida   | EBITDA         | Res. Líquido")
        print("-" * 106)
        for m in res["mensal_preview"]:
            print(
                f"{m['ano_mes']} | {m['visao']:9s} | {m['fonte_tipo']:14s} | "
                f"{_fmt_brl_cli(m['rob']):>14s} | {_fmt_brl_cli(m['receita_liquida']):>14s} | "
                f"{_fmt_brl_cli(m['ebitda']):>14s} | {_fmt_brl_cli(m['resultado_liquido']):>14s}"
            )
    else:
        print(
            f"  gravados={len(res['gravados'])} | pulados_precedencia={len(res['pulados_precedencia'])} | "
            f"pulados_identicos={len(res['pulados_identicos'])} | ignorados_legado={len(res['ignorados_legado'])}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
