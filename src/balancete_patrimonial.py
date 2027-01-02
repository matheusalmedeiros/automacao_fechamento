"""Ingestão, auditoria contábil e camada analítica do Balancete Patrimonial (PDF -> SQLite).

Convenção algébrica de sinais (padronizada e explícita):
- Contas do grupo ``ATIVO`` (``1*``): natureza normal devedora (``D``)
  -> ``D`` = valor positivo, ``C`` = valor negativo (ex.: depreciação acumulada redutora).
- Contas dos grupos ``PASSIVO`` (``2*``), ``PL`` (``3*``) e ``RESULTADO`` (``4*``):
  natureza normal credora (``C``) -> ``C`` = valor positivo, ``D`` = valor negativo
  (ex.: prejuízos ou contas de despesa devedoras ficam negativas; lucros/passivos/PL
  credores ficam positivos).
- ``natureza_anterior`` e ``natureza_atual`` registram literalmente ``'D'``, ``'C'`` ou
  ``None`` (quando o saldo é zero sem marcador no PDF).

Equação patrimonial validada em cada competência:
    ``pl_ajustado = pl_contabil + resultado_aberto``
    ``diff_equacao = ativo_total - (passivo_total + pl_ajustado)``
    (Tolerância máxima: ``R$ 0,02``.)

Execução CLI:
    python -m src.balancete_patrimonial --dry-run
    python -m src.balancete_patrimonial
    python -m src.balancete_patrimonial --pasta "C:\\Dev\\Financeiro\\DRE" --db data/processed/base_fechamentos.db
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sqlite3
import sys
import unicodedata
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

try:
    import pypdf  # type: ignore[import-not-found]
except ImportError:
    pypdf = None  # type: ignore[assignment]

from src.config import PATHS
from src.schema import conectar_sqlite, obter_caminho_db
from src.tesouraria_sheets_sync import DEFAULT_SYNC_LOCK_PATH, adquirir_lock_sync
from src.utils import configurar_logger

logger = configurar_logger("balancete_patrimonial")

DEFAULT_BALANCETE_DIR = Path(r"C:\Dev\Financeiro\DRE")
TOLERANCIA_EQUACAO = 0.02

# Mapeamento explícito do plano de contas Mastermaq (estável 2023–2026)
MAPA_CONTAS_PATRIMONIAIS: dict[str, tuple[str, ...]] = {
    "ativo_total": ("1",),
    "ativo_circulante": ("1.01",),
    "ativo_nao_circulante": ("1.02",),
    "disponibilidades": ("1.01.01", "1.01.02"),  # Caixa + Bancos (mov., transitórias e aplic. CP)
    "contas_receber": ("1.01.03",),  # Clientes (Manipulados e Industrializados)
    "estoques": ("1.01.04",),  # Revenda (1.01.04.002) + Insumos/MP/Embalagens (1.01.04.005)
    "creditos_tributarios": ("1.01.06", "1.01.07", "1.01.08"),
    "imobilizado": ("1.02.02",),  # Líquido de depreciação acumulada
    "passivo_total": ("2",),  # Passivo exigível (PC + PNC, exclui PL)
    "passivo_circulante": ("2.01",),
    "passivo_nao_circulante": ("2.02",),
    "obrigacoes_trabalhistas": ("2.01.01",),  # Salários, férias e 13º
    "obrigacoes_tributarias": ("2.01.02",),
    "fornecedores": ("2.01.03",),
    "emprestimos_cp": ("2.01.04",),
    "credores_diversos": ("2.01.06",),
    "fornecedores_imobilizado": ("2.01.09",),
    "emprestimos_lp": ("2.02.01",),
    "pl_contabil": ("3",),
    "resultado_aberto": ("4",),
}

DDL_BALANCETE_PATRIMONIAL = """
CREATE TABLE IF NOT EXISTS balancete_patrimonial (
    competencia TEXT NOT NULL,
    classificacao TEXT NOT NULL,
    codigo_reduzido TEXT,
    descricao TEXT NOT NULL,
    nivel INTEGER NOT NULL,
    grupo TEXT NOT NULL,
    eh_sintetica INTEGER NOT NULL,
    saldo_anterior REAL NOT NULL,
    natureza_anterior TEXT,
    debitos REAL NOT NULL,
    creditos REAL NOT NULL,
    saldo_atual REAL NOT NULL,
    natureza_atual TEXT,
    arquivo_origem TEXT NOT NULL,
    hash_arquivo TEXT NOT NULL,
    atualizado_em TEXT NOT NULL,
    PRIMARY KEY (competencia, classificacao)
)
"""

INDEX_BALANCETE_PATRIMONIAL = (
    "CREATE INDEX IF NOT EXISTS idx_balancete_comp_grupo_nivel "
    "ON balancete_patrimonial(competencia, grupo, nivel)"
)

DDL_BALANCETE_RESUMO_MENSAL = """
CREATE TABLE IF NOT EXISTS balancete_resumo_mensal (
    competencia TEXT PRIMARY KEY,
    arquivo_origem TEXT NOT NULL,
    hash_arquivo TEXT NOT NULL,
    tipo_balancete TEXT NOT NULL,
    data_emissao TEXT,
    qtd_contas INTEGER NOT NULL,
    ativo_total REAL NOT NULL,
    ativo_circulante REAL NOT NULL,
    ativo_nao_circulante REAL NOT NULL,
    passivo_total REAL NOT NULL,
    passivo_circulante REAL NOT NULL,
    passivo_nao_circulante REAL NOT NULL,
    pl_contabil REAL NOT NULL,
    resultado_aberto REAL NOT NULL,
    pl_ajustado REAL NOT NULL,
    diff_equacao REAL NOT NULL,
    status_validacao TEXT NOT NULL,
    processado_em TEXT NOT NULL
)
"""

_MESES_PT: dict[str, int] = {
    "JANEIRO": 1,
    "FEVEREIRO": 2,
    "MARCO": 3,
    "ABRIL": 4,
    "MAIO": 5,
    "JUNHO": 6,
    "JULHO": 7,
    "AGOSTO": 8,
    "SETEMBRO": 9,
    "OUTUBRO": 10,
    "NOVEMBRO": 11,
    "DEZEMBRO": 12,
}

_NUM = r"\d{1,3}(?:\.\d{3})*,\d{2}"

_RE_COMP_MES = re.compile(
    r"BALANCETE\s+ANALITICO\s+DO\s+MES\s+DE\s+([A-Z]+)\s+DE\s+(20\d{2})"
)
_RE_COMP_ACUM = re.compile(
    r"BALANCETE\s+ANALITICO\s+DO\s+MES\s+DE\s+[A-Z]+\s+A\s+([A-Z]+)\s+DE\s+(20\d{2})"
)
_RE_DATA_EMISSAO = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")
_RE_HORA_EMISSAO = re.compile(r"^(\d{2}:\d{2}:\d{2})")

# Layout A (4 colunas numéricas): COD_RED CLASSIF DESC SA [D|C] DEB CRE SF [D|C]
_RE_LAYOUT_A = re.compile(
    rf"^(\d{{5}})\s+(\d+(?:\.\d+)*)\s+(.+?)\s+"
    rf"({_NUM})\s*([DC])?\s+({_NUM})\s+({_NUM})\s+({_NUM})\s*([DC])?\s*$"
)
_RE_LAYOUT_A_HEAD = re.compile(r"^(\d{5})\s+(\d+(?:\.\d+)*)\s+(.+)$")
_RE_LAYOUT_A_NUMS = re.compile(
    rf"^({_NUM})\s*([DC])?\s+({_NUM})\s+({_NUM})\s+({_NUM})\s*([DC])?\s*$"
)

# Layout B1 (5 colunas numéricas, descrição no final após D/C colado ou espaços)
_RE_LAYOUT_B1 = re.compile(
    rf"^(\d+(?:\.\d+)*)\s+({_NUM})\s*([DC])?\s+({_NUM})\s+({_NUM})\s+"
    rf"({_NUM})\s*([DC])?\s+({_NUM})(?:\s+([DC])\s+|\s*([DC])(?=\S)|\s{{2,}})(.+)$"
)

# Layout B2 (5 colunas numéricas, descrição antes dos números, sem código reduzido)
_RE_LAYOUT_B2 = re.compile(
    rf"^(\d+(?:\.\d+)*)\s+(.+?)\s+({_NUM})\s*([DC])?\s+({_NUM})\s+({_NUM})\s+"
    rf"({_NUM})\s*([DC])?\s+({_NUM})\s*([DC])?\s*$"
)
_RE_LAYOUT_B2_HEAD = re.compile(r"^(\d+(?:\.\d+)*)\s+([A-Za-zÀ-ÿ].*)$")
_RE_LAYOUT_B2_NUMS = re.compile(
    rf"^({_NUM})\s*([DC])?\s+({_NUM})\s+({_NUM})\s+({_NUM})\s*([DC])?\s+({_NUM})\s*([DC])?\s*$"
)


def _agora_brt_iso() -> str:
    try:
        tz = ZoneInfo("America/Sao_Paulo")
    except Exception:
        tz = dt.timezone(dt.timedelta(hours=-3))
    return dt.datetime.now(tz).isoformat(timespec="seconds")


def _norm_ascii(texto: str) -> str:
    s = unicodedata.normalize("NFKD", str(texto or ""))
    s = s.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", s).strip().upper()


def _parse_num_ptbr(texto: str) -> float:
    return float(str(texto).strip().replace(".", "").replace(",", "."))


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


def _classificar_grupo(classificacao: str) -> str:
    raiz = str(classificacao or "").split(".", 1)[0]
    if raiz == "1":
        return "ATIVO"
    if raiz == "2":
        return "PASSIVO"
    if raiz == "3":
        return "PL"
    if raiz == "4":
        return "RESULTADO"
    if raiz in ("5", "6", "7", "8", "9"):
        return "COMPENSACAO"
    return "OUTROS"


def _aplicar_sinal_algebrico(valor_abs: float, natureza: str | None, grupo: str) -> float:
    """Padroniza o sinal algébrico segundo o grupo contábil e a natureza D/C."""
    v = abs(float(valor_abs))
    if v == 0.0:
        return 0.0
    nat = (natureza or "").upper().strip()
    if grupo in ("PASSIVO", "PL", "RESULTADO"):
        # Natureza normal credora (C = +, D = -)
        if nat == "D":
            return round(-v, 2)
        return round(v, 2)
    # ATIVO / COMPENSACAO / OUTROS: natureza normal devedora (D = +, C = -)
    if nat == "C":
        return round(-v, 2)
    return round(v, 2)


def _ordenar_classificacao(clf: str) -> tuple[int, ...]:
    partes = []
    for p in str(clf or "").split("."):
        try:
            partes.append(int(p))
        except ValueError:
            partes.append(0)
    return tuple(partes)


def garantir_schema_balancete(conn_or_path: sqlite3.Connection | Path | str) -> None:
    """Cria tabelas isoladas de balancete de forma idempotente (sem alterar ``_schema_version``)."""
    close_after = False
    if isinstance(conn_or_path, sqlite3.Connection):
        conn = conn_or_path
    else:
        conn = conectar_sqlite(Path(conn_or_path), readonly=False)
        close_after = True
    try:
        conn.execute(DDL_BALANCETE_PATRIMONIAL)
        conn.execute(INDEX_BALANCETE_PATRIMONIAL)
        conn.execute(DDL_BALANCETE_RESUMO_MENSAL)
        if close_after:
            conn.commit()
    finally:
        if close_after:
            conn.close()


def _extrair_metadados_cabecalho(paginas_texto: list[str]) -> tuple[str | None, str, str]:
    """Extrai ``(competencia, tipo_balancete, data_emissao_iso)`` do texto do PDF."""
    texto_p1 = paginas_texto[0] if paginas_texto else ""
    linhas_p1 = [ln.strip() for ln in texto_p1.splitlines() if ln.strip()]
    p1_norm = _norm_ascii("\n".join(linhas_p1))

    competencia: str | None = None
    tipo = "DESCONHECIDO"
    m_mes = _RE_COMP_MES.search(p1_norm)
    m_acum = _RE_COMP_ACUM.search(p1_norm)
    if m_mes and m_mes.group(1) in _MESES_PT:
        tipo = "MENSAL"
        competencia = f"{m_mes.group(2)}-{_MESES_PT[m_mes.group(1)]:02d}"
    elif m_acum and m_acum.group(1) in _MESES_PT:
        tipo = "ACUMULADO"
        competencia = f"{m_acum.group(2)}-{_MESES_PT[m_acum.group(1)]:02d}"

    data_iso = ""
    hora_iso = ""
    for ln in linhas_p1:
        md = _RE_DATA_EMISSAO.match(ln)
        if md and not data_iso:
            data_iso = f"{md.group(3)}-{md.group(2)}-{md.group(1)}"
        mh = _RE_HORA_EMISSAO.match(ln)
        if mh and not hora_iso:
            hora_iso = mh.group(1)

    emissao = f"{data_iso} {hora_iso}".strip() if data_iso else ""
    return competencia, tipo, emissao


def parsear_texto_balancete(
    paginas_texto: list[str],
    *,
    arquivo_origem: str = "",
    hash_arquivo: str = "",
) -> dict[str, Any]:
    """Parseia texto extraído de um Balancete Mastermaq (layouts A, B1 e B2) e valida partida dobrada."""
    competencia, tipo_balancete, data_emissao = _extrair_metadados_cabecalho(paginas_texto)
    contas_raw: dict[str, dict[str, Any]] = {}
    layouts_detectados: set[str] = set()
    linhas_nao_casadas: list[str] = []

    for pagina in paginas_texto:
        lines = [raw.strip() for raw in (pagina or "").splitlines() if raw.strip()]
        i = 0
        while i < len(lines):
            ln = lines[i]
            if ln.upper().startswith("RESUMO DOS GRANDES GRUPOS"):
                break

            m_a = _RE_LAYOUT_A.match(ln)
            if m_a:
                cod_red, clf, desc, sa_s, sa_n, deb_s, cre_s, sf_s, sf_n = m_a.groups()
                contas_raw[clf] = {
                    "classificacao": clf,
                    "codigo_reduzido": cod_red,
                    "descricao": desc.strip(),
                    "sa_abs": _parse_num_ptbr(sa_s),
                    "nat_ant": sa_n or None,
                    "debitos": _parse_num_ptbr(deb_s),
                    "creditos": _parse_num_ptbr(cre_s),
                    "sf_abs": _parse_num_ptbr(sf_s),
                    "nat_atu": sf_n or None,
                }
                layouts_detectados.add("A")
                i += 1
                continue

            m_b1 = _RE_LAYOUT_B1.match(ln)
            if m_b1:
                clf, sa_s, sa_n, deb_s, cre_s, _mov_s, _mov_n, sf_s, sf_n1, sf_n2, desc = m_b1.groups()
                contas_raw[clf] = {
                    "classificacao": clf,
                    "codigo_reduzido": None,
                    "descricao": desc.strip(),
                    "sa_abs": _parse_num_ptbr(sa_s),
                    "nat_ant": sa_n or None,
                    "debitos": _parse_num_ptbr(deb_s),
                    "creditos": _parse_num_ptbr(cre_s),
                    "sf_abs": _parse_num_ptbr(sf_s),
                    "nat_atu": (sf_n1 or sf_n2) or None,
                }
                layouts_detectados.add("B1")
                i += 1
                continue

            m_b2 = _RE_LAYOUT_B2.match(ln)
            if m_b2:
                clf, desc, sa_s, sa_n, deb_s, cre_s, _mov_s, _mov_n, sf_s, sf_n = m_b2.groups()
                contas_raw[clf] = {
                    "classificacao": clf,
                    "codigo_reduzido": None,
                    "descricao": desc.strip(),
                    "sa_abs": _parse_num_ptbr(sa_s),
                    "nat_ant": sa_n or None,
                    "debitos": _parse_num_ptbr(deb_s),
                    "creditos": _parse_num_ptbr(cre_s),
                    "sf_abs": _parse_num_ptbr(sf_s),
                    "nat_atu": sf_n or None,
                }
                layouts_detectados.add("B2")
                i += 1
                continue

            m_ah = _RE_LAYOUT_A_HEAD.match(ln)
            if m_ah and i + 1 < len(lines):
                cod_red, clf, desc_p1 = m_ah.groups()
                mn1 = _RE_LAYOUT_A_NUMS.match(lines[i + 1])
                if mn1:
                    sa_s, sa_n, deb_s, cre_s, sf_s, sf_n = mn1.groups()
                    contas_raw[clf] = {
                        "classificacao": clf,
                        "codigo_reduzido": cod_red,
                        "descricao": desc_p1.strip(),
                        "sa_abs": _parse_num_ptbr(sa_s),
                        "nat_ant": sa_n or None,
                        "debitos": _parse_num_ptbr(deb_s),
                        "creditos": _parse_num_ptbr(cre_s),
                        "sf_abs": _parse_num_ptbr(sf_s),
                        "nat_atu": sf_n or None,
                    }
                    layouts_detectados.add("A-wrap2")
                    i += 2
                    continue
                if i + 2 < len(lines):
                    mn2 = _RE_LAYOUT_A_NUMS.match(lines[i + 2])
                    if mn2:
                        sa_s, sa_n, deb_s, cre_s, sf_s, sf_n = mn2.groups()
                        desc_full = f"{desc_p1.strip()} {lines[i + 1].strip()}"
                        contas_raw[clf] = {
                            "classificacao": clf,
                            "codigo_reduzido": cod_red,
                            "descricao": re.sub(r"\s+", " ", desc_full),
                            "sa_abs": _parse_num_ptbr(sa_s),
                            "nat_ant": sa_n or None,
                            "debitos": _parse_num_ptbr(deb_s),
                            "creditos": _parse_num_ptbr(cre_s),
                            "sf_abs": _parse_num_ptbr(sf_s),
                            "nat_atu": sf_n or None,
                        }
                        layouts_detectados.add("A-wrap3")
                        i += 3
                        continue

            m_b2h = _RE_LAYOUT_B2_HEAD.match(ln)
            if m_b2h and i + 1 < len(lines):
                clf, desc_p1 = m_b2h.groups()
                mn1 = _RE_LAYOUT_B2_NUMS.match(lines[i + 1])
                if mn1:
                    sa_s, sa_n, deb_s, cre_s, _m1, _m2, sf_s, sf_n = mn1.groups()
                    contas_raw[clf] = {
                        "classificacao": clf,
                        "codigo_reduzido": None,
                        "descricao": desc_p1.strip(),
                        "sa_abs": _parse_num_ptbr(sa_s),
                        "nat_ant": sa_n or None,
                        "debitos": _parse_num_ptbr(deb_s),
                        "creditos": _parse_num_ptbr(cre_s),
                        "sf_abs": _parse_num_ptbr(sf_s),
                        "nat_atu": sf_n or None,
                    }
                    layouts_detectados.add("B2-wrap2")
                    i += 2
                    continue
                if i + 2 < len(lines):
                    mn2 = _RE_LAYOUT_B2_NUMS.match(lines[i + 2])
                    if mn2:
                        sa_s, sa_n, deb_s, cre_s, _m1, _m2, sf_s, sf_n = mn2.groups()
                        desc_full = f"{desc_p1.strip()} {lines[i + 1].strip()}"
                        contas_raw[clf] = {
                            "classificacao": clf,
                            "codigo_reduzido": None,
                            "descricao": re.sub(r"\s+", " ", desc_full),
                            "sa_abs": _parse_num_ptbr(sa_s),
                            "nat_ant": sa_n or None,
                            "debitos": _parse_num_ptbr(deb_s),
                            "creditos": _parse_num_ptbr(cre_s),
                            "sf_abs": _parse_num_ptbr(sf_s),
                            "nat_atu": sf_n or None,
                        }
                        layouts_detectados.add("B2-wrap3")
                        i += 3
                        continue

            if re.match(r"^\d{5}\s+\d", ln) or re.match(r"^\d+(?:\.\d+)+\s", ln):
                linhas_nao_casadas.append(ln)
            i += 1

    chaves = set(contas_raw.keys())
    prefixos_pais: set[str] = set()
    for clf in chaves:
        partes = clf.split(".")
        for k in range(1, len(partes)):
            prefixos_pais.add(".".join(partes[:k]))

    agora = _agora_brt_iso()
    contas: list[dict[str, Any]] = []
    por_clf: dict[str, dict[str, Any]] = {}
    for clf in sorted(contas_raw.keys(), key=_ordenar_classificacao):
        raw = contas_raw[clf]
        nivel = len(clf.split("."))
        grupo = _classificar_grupo(clf)
        eh_sintetica = 1 if (clf in prefixos_pais or nivel == 1) else 0
        saldo_ant = _aplicar_sinal_algebrico(raw["sa_abs"], raw["nat_ant"], grupo)
        saldo_atu = _aplicar_sinal_algebrico(raw["sf_abs"], raw["nat_atu"], grupo)
        rec = {
            "competencia": competencia or "",
            "classificacao": clf,
            "codigo_reduzido": raw["codigo_reduzido"],
            "descricao": raw["descricao"],
            "nivel": nivel,
            "grupo": grupo,
            "eh_sintetica": eh_sintetica,
            "saldo_anterior": saldo_ant,
            "natureza_anterior": raw["nat_ant"],
            "debitos": round(float(raw["debitos"]), 2),
            "creditos": round(float(raw["creditos"]), 2),
            "saldo_atual": saldo_atu,
            "natureza_atual": raw["nat_atu"],
            "arquivo_origem": arquivo_origem,
            "hash_arquivo": hash_arquivo,
            "atualizado_em": agora,
        }
        contas.append(rec)
        por_clf[clf] = rec

    def _saldo(clf: str) -> float:
        return round(float(por_clf[clf]["saldo_atual"]), 2) if clf in por_clf else 0.0

    ativo_total = _saldo("1")
    ativo_circulante = _saldo("1.01")
    ativo_nao_circulante = _saldo("1.02")
    passivo_total = _saldo("2")
    passivo_circulante = _saldo("2.01")
    passivo_nao_circulante = _saldo("2.02")
    pl_contabil = _saldo("3")
    resultado_aberto = _saldo("4")
    pl_ajustado = round(pl_contabil + resultado_aberto, 2)
    diff_equacao = round(ativo_total - (passivo_total + pl_ajustado), 2)
    status_validacao = "OK" if abs(diff_equacao) <= TOLERANCIA_EQUACAO else "DIVERGENTE"

    diagnostico_n1_n2: list[dict[str, Any]] = []
    if status_validacao != "OK":
        for rec in contas:
            if rec["nivel"] <= 2:
                diagnostico_n1_n2.append(
                    {
                        "classificacao": rec["classificacao"],
                        "descricao": rec["descricao"],
                        "saldo_atual": rec["saldo_atual"],
                        "natureza_atual": rec["natureza_atual"],
                    }
                )

    resumo = {
        "competencia": competencia or "",
        "arquivo_origem": arquivo_origem,
        "hash_arquivo": hash_arquivo,
        "tipo_balancete": tipo_balancete,
        "data_emissao": data_emissao,
        "qtd_contas": len(contas),
        "ativo_total": ativo_total,
        "ativo_circulante": ativo_circulante,
        "ativo_nao_circulante": ativo_nao_circulante,
        "passivo_total": passivo_total,
        "passivo_circulante": passivo_circulante,
        "passivo_nao_circulante": passivo_nao_circulante,
        "pl_contabil": pl_contabil,
        "resultado_aberto": resultado_aberto,
        "pl_ajustado": pl_ajustado,
        "diff_equacao": diff_equacao,
        "status_validacao": status_validacao,
        "processado_em": agora,
    }
    return {
        "competencia": competencia,
        "tipo_balancete": tipo_balancete,
        "data_emissao": data_emissao,
        "layouts_detectados": sorted(layouts_detectados),
        "linhas_nao_casadas": linhas_nao_casadas,
        "diagnostico_n1_n2": diagnostico_n1_n2,
        "resumo": resumo,
        "contas": contas,
    }


def parsear_pdf_balancete(pdf_path: Path | str, *, arquivo_origem: str | None = None) -> dict[str, Any]:
    """Lê um arquivo PDF de Balancete com ``pypdf`` e devolve contas + resumo validado."""
    if pypdf is None:
        raise RuntimeError("Biblioteca pypdf não está disponível no ambiente.")
    path = Path(pdf_path)
    digest = _sha256_arquivo(path)
    reader = pypdf.PdfReader(str(path))
    paginas = [page.extract_text() or "" for page in reader.pages]
    origem = arquivo_origem if arquivo_origem is not None else path.name
    return parsear_texto_balancete(paginas, arquivo_origem=origem, hash_arquivo=digest)


def _eh_pdf_balancete(path: Path, raiz: Path) -> bool:
    rel_parts = path.relative_to(raiz).parts
    if any(p.lower() in ("antigo", "antigos") for p in rel_parts[:-1]):
        return False
    nome_norm = _norm_ascii(path.name)
    return "BALANCETE" in nome_norm or "BALANCO" in nome_norm


def descobrir_pdfs_balancete(pasta_origem: Path | str) -> dict[str, Any]:
    """Descobre todos os PDFs de balancete ativos e seleciona o vencedor por competência."""
    raiz = Path(pasta_origem)
    if not raiz.exists():
        return {"total_pdfs_encontrados": 0, "vencedores": {}, "descartados": []}

    todos_pdfs = sorted(raiz.rglob("*.pdf"))
    candidatos_bal = [
        p for p in todos_pdfs
        if "BALANCETE" in _norm_ascii(p.name) or "BALANCO" in _norm_ascii(p.name)
    ]
    ativos = [p for p in candidatos_bal if _eh_pdf_balancete(p, raiz)]
    descartados: list[dict[str, str]] = [
        {
            "arquivo": str(p.relative_to(raiz)),
            "motivo": "Subpasta Antigo/Antigos",
        }
        for p in candidatos_bal
        if p not in ativos
    ]

    por_comp: dict[str, list[tuple[tuple[Any, ...], Path, str, str, str]]] = {}
    for p in ativos:
        rel_str = str(p.relative_to(raiz))
        if pypdf is None:
            raise RuntimeError("Biblioteca pypdf não está disponível no ambiente.")
        reader = pypdf.PdfReader(str(p))
        p1_txt = reader.pages[0].extract_text() or "" if reader.pages else ""
        comp, tipo, emissao = _extrair_metadados_cabecalho([p1_txt])
        if not comp:
            descartados.append({"arquivo": rel_str, "motivo": "Competência não identificada no cabeçalho interno"})
            continue
        folder_match = 1 if comp.replace("-", ".") in rel_str else 0
        is_mensal = 1 if tipo == "MENSAL" else 0
        data_em, hora_em = (emissao.split(" ", 1) + [""])[:2]
        chave_ordem = (folder_match, data_em, is_mensal, hora_em, p.stat().st_mtime)
        por_comp.setdefault(comp, []).append((chave_ordem, p, rel_str, tipo, emissao))

    vencedores: dict[str, dict[str, Any]] = {}
    for comp, itens in sorted(por_comp.items()):
        ordenados = sorted(itens, key=lambda x: x[0], reverse=True)
        _, path_v, rel_v, tipo_v, emissao_v = ordenados[0]
        vencedores[comp] = {
            "competencia": comp,
            "path": path_v,
            "arquivo_origem": rel_v,
            "tipo_balancete": tipo_v,
            "data_emissao": emissao_v,
        }
        for _, _p_d, rel_d, tipo_d, emissao_d in ordenados[1:]:
            descartados.append(
                {
                    "arquivo": rel_d,
                    "motivo": f"Substituído por {rel_v} na competência {comp} ({tipo_d} {emissao_d})",
                }
            )

    return {
        "total_pdfs_encontrados": len(candidatos_bal),
        "vencedores": vencedores,
        "descartados": descartados,
    }


def detectar_lacunas_competencias(competencias: list[str]) -> list[str]:
    """Lista todas as competências ``YYYY-MM`` ausentes entre o mínimo e o máximo."""
    validas = sorted({c for c in competencias if re.match(r"^\d{4}-\d{2}$", str(c))})
    if len(validas) < 2:
        return []
    ano_i, mes_i = (int(x) for x in validas[0].split("-"))
    ano_f, mes_f = (int(x) for x in validas[-1].split("-"))
    presentes = set(validas)
    lacunas: list[str] = []
    ano, mes = ano_i, mes_i
    while (ano, mes) <= (ano_f, mes_f):
        comp = f"{ano:04d}-{mes:02d}"
        if comp not in presentes:
            lacunas.append(comp)
        mes += 1
        if mes > 12:
            mes = 1
            ano += 1
    return lacunas


def sincronizar_balancetes(
    pasta_origem: Path | str | None = None,
    db_path: Path | str | None = None,
    *,
    lock_path: Path | str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Sincroniza PDFs de Balancete Patrimonial para o SQLite de forma idempotente e transacional."""
    pasta = Path(pasta_origem) if pasta_origem is not None else DEFAULT_BALANCETE_DIR
    destino_db = _resolver_db(db_path)

    if not pasta.exists():
        logger.info(f"Pasta de balancetes não encontrada ({pasta}); sincronização ignorada.")
        return {
            "status": "PASTA_AUSENTE",
            "pasta_origem": str(pasta),
            "total_pdfs": 0,
            "competencias_ingeridas": [],
            "inseridos": [],
            "atualizados": [],
            "ignorados": [],
            "divergentes": [],
            "linhas_nao_casadas": {},
            "lacunas": [],
            "descartados": [],
        }

    descoberta = descobrir_pdfs_balancete(pasta)
    vencedores = descoberta["vencedores"]
    descartados = descoberta["descartados"]
    comps_ordenadas = sorted(vencedores.keys())
    lacunas = detectar_lacunas_competencias(comps_ordenadas)

    if dry_run:
        parsed_ok: list[str] = []
        divergentes: list[dict[str, Any]] = []
        nao_casadas: dict[str, int] = {}
        for comp in comps_ordenadas:
            info = vencedores[comp]
            parsed = parsear_pdf_balancete(info["path"], arquivo_origem=info["arquivo_origem"])
            parsed_ok.append(comp)
            if parsed["linhas_nao_casadas"]:
                nao_casadas[comp] = len(parsed["linhas_nao_casadas"])
            if parsed["resumo"]["status_validacao"] != "OK":
                divergentes.append(
                    {
                        "competencia": comp,
                        "diff_equacao": parsed["resumo"]["diff_equacao"],
                        "diagnostico": parsed["diagnostico_n1_n2"],
                    }
                )
        return {
            "status": "DRY_RUN",
            "pasta_origem": str(pasta),
            "total_pdfs": descoberta["total_pdfs_encontrados"],
            "competencias_ingeridas": parsed_ok,
            "inseridos": parsed_ok,
            "atualizados": [],
            "ignorados": [],
            "divergentes": divergentes,
            "linhas_nao_casadas": nao_casadas,
            "lacunas": lacunas,
            "descartados": descartados,
        }

    lck = Path(lock_path) if lock_path is not None else DEFAULT_SYNC_LOCK_PATH
    inseridos: list[str] = []
    atualizados: list[str] = []
    ignorados: list[str] = []
    divergentes = []
    nao_casadas = {}

    with adquirir_lock_sync(lck):
        conn = conectar_sqlite(destino_db, readonly=False)
        try:
            garantir_schema_balancete(conn)
            existentes = {
                row[0]: (row[1], row[2])
                for row in conn.execute(
                    "SELECT competencia, hash_arquivo, status_validacao FROM balancete_resumo_mensal"
                ).fetchall()
            }

            conn.execute("BEGIN IMMEDIATE")
            try:
                for comp in comps_ordenadas:
                    info = vencedores[comp]
                    digest = _sha256_arquivo(info["path"])
                    prev = existentes.get(comp)
                    if prev is not None and prev[0] == digest and prev[1] == "OK":
                        ignorados.append(comp)
                        continue

                    parsed = parsear_pdf_balancete(info["path"], arquivo_origem=info["arquivo_origem"])
                    res = parsed["resumo"]
                    if not res["competencia"]:
                        res["competencia"] = comp
                    if parsed["linhas_nao_casadas"]:
                        nao_casadas[comp] = len(parsed["linhas_nao_casadas"])
                    if res["status_validacao"] != "OK":
                        divergentes.append(
                            {
                                "competencia": comp,
                                "diff_equacao": res["diff_equacao"],
                                "diagnostico": parsed["diagnostico_n1_n2"],
                            }
                        )

                    conn.execute("DELETE FROM balancete_patrimonial WHERE competencia = ?", (comp,))
                    conn.executemany(
                        """
                        INSERT INTO balancete_patrimonial (
                            competencia, classificacao, codigo_reduzido, descricao,
                            nivel, grupo, eh_sintetica,
                            saldo_anterior, natureza_anterior,
                            debitos, creditos,
                            saldo_atual, natureza_atual,
                            arquivo_origem, hash_arquivo, atualizado_em
                        ) VALUES (
                            :competencia, :classificacao, :codigo_reduzido, :descricao,
                            :nivel, :grupo, :eh_sintetica,
                            :saldo_anterior, :natureza_anterior,
                            :debitos, :creditos,
                            :saldo_atual, :natureza_atual,
                            :arquivo_origem, :hash_arquivo, :atualizado_em
                        )
                        """,
                        parsed["contas"],
                    )
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO balancete_resumo_mensal (
                            competencia, arquivo_origem, hash_arquivo, tipo_balancete,
                            data_emissao, qtd_contas,
                            ativo_total, ativo_circulante, ativo_nao_circulante,
                            passivo_total, passivo_circulante, passivo_nao_circulante,
                            pl_contabil, resultado_aberto, pl_ajustado,
                            diff_equacao, status_validacao, processado_em
                        ) VALUES (
                            :competencia, :arquivo_origem, :hash_arquivo, :tipo_balancete,
                            :data_emissao, :qtd_contas,
                            :ativo_total, :ativo_circulante, :ativo_nao_circulante,
                            :passivo_total, :passivo_circulante, :passivo_nao_circulante,
                            :pl_contabil, :resultado_aberto, :pl_ajustado,
                            :diff_equacao, :status_validacao, :processado_em
                        )
                        """,
                        res,
                    )
                    if prev is None:
                        inseridos.append(comp)
                    else:
                        atualizados.append(comp)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        finally:
            conn.close()

    status = "OK" if not divergentes else "COM_DIVERGENCIAS"
    return {
        "status": status,
        "pasta_origem": str(pasta),
        "total_pdfs": descoberta["total_pdfs_encontrados"],
        "competencias_ingeridas": comps_ordenadas,
        "inseridos": inseridos,
        "atualizados": atualizados,
        "ignorados": ignorados,
        "divergentes": divergentes,
        "linhas_nao_casadas": nao_casadas,
        "lacunas": lacunas,
        "descartados": descartados,
    }


def _div_segura(num: float | None, den: float | None, *, casas: int = 4) -> float | None:
    if num is None or den is None:
        return None
    d = float(den)
    if abs(d) < 1e-9 or d <= 0.0:
        return None
    return round(float(num) / d, casas)


def calcular_indicadores_patrimoniais(
    *,
    ativo_total: float,
    ativo_circulante: float,
    passivo_circulante: float,
    passivo_nao_circulante: float,
    pl_ajustado: float,
    disponibilidades: float,
    estoques: float,
) -> dict[str, float | None]:
    """Calcula os 7 indicadores patrimoniais clássicos com proteção contra divisão por zero."""
    ac = float(ativo_circulante)
    pc = float(passivo_circulante)
    pnc = float(passivo_nao_circulante)
    at = float(ativo_total)
    exigivel_total = pc + pnc
    return {
        "liquidez_corrente": _div_segura(ac, pc),
        "liquidez_seca": _div_segura(ac - float(estoques), pc),
        "liquidez_imediata": _div_segura(float(disponibilidades), pc),
        "ccl": round(ac - pc, 2),
        "endividamento_geral": _div_segura(exigivel_total, at),
        "composicao_endividamento": _div_segura(pc, exigivel_total),
        "solvencia": _div_segura(float(pl_ajustado), at),
    }


def _tabela_existe(conn: sqlite3.Connection, nome: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (nome,),
    ).fetchone()
    return row is not None


def carregar_resumo_balancete(db_path: Path | str | None = None) -> pd.DataFrame:
    """Lê ``balancete_resumo_mensal`` em modo somente leitura (``?mode=ro``)."""
    path = _resolver_db(db_path)
    if not path.exists():
        return pd.DataFrame()
    conn = conectar_sqlite(path, readonly=True)
    try:
        if not _tabela_existe(conn, "balancete_resumo_mensal"):
            return pd.DataFrame()
        return pd.read_sql_query(
            "SELECT * FROM balancete_resumo_mensal ORDER BY competencia ASC",
            conn,
        )
    finally:
        conn.close()


def carregar_contas_balancete(
    competencia: str,
    db_path: Path | str | None = None,
    *,
    grupo: str | None = None,
    nivel_max: int | None = None,
) -> pd.DataFrame:
    """Lê contas detalhadas de uma competência em modo somente leitura (``?mode=ro``)."""
    path = _resolver_db(db_path)
    if not path.exists():
        return pd.DataFrame()
    conn = conectar_sqlite(path, readonly=True)
    try:
        if not _tabela_existe(conn, "balancete_patrimonial"):
            return pd.DataFrame()
        filtros = ["competencia = ?"]
        params: list[Any] = [str(competencia)]
        if grupo:
            filtros.append("grupo = ?")
            params.append(str(grupo).upper())
        if nivel_max is not None:
            filtros.append("nivel <= ?")
            params.append(int(nivel_max))
        sql = (
            "SELECT * FROM balancete_patrimonial "
            f"WHERE {' AND '.join(filtros)}"
        )
        df = pd.read_sql_query(sql, conn, params=params)
        if not df.empty:
            df = df.sort_values(
                by="classificacao",
                key=lambda s: s.map(_ordenar_classificacao),
            ).reset_index(drop=True)
        return df
    finally:
        conn.close()


def carregar_serie_patrimonial(db_path: Path | str | None = None) -> pd.DataFrame:
    """Retorna série histórica consolidada (grupos, contas-chave e 7 indicadores) em ``?mode=ro``."""
    path = _resolver_db(db_path)
    if not path.exists():
        return pd.DataFrame()
    conn = conectar_sqlite(path, readonly=True)
    try:
        if not (
            _tabela_existe(conn, "balancete_resumo_mensal")
            and _tabela_existe(conn, "balancete_patrimonial")
        ):
            return pd.DataFrame()
        df_res = pd.read_sql_query(
            "SELECT * FROM balancete_resumo_mensal ORDER BY competencia ASC",
            conn,
        )
        if df_res.empty:
            return pd.DataFrame()
        clfs_necessarias = sorted(
            {c for tup in MAPA_CONTAS_PATRIMONIAIS.values() for c in tup}
        )
        placeholders = ",".join("?" for _ in clfs_necessarias)
        df_chaves = pd.read_sql_query(
            f"SELECT competencia, classificacao, saldo_atual "
            f"FROM balancete_patrimonial WHERE classificacao IN ({placeholders})",
            conn,
            params=clfs_necessarias,
        )
    finally:
        conn.close()

    saldos_por_comp: dict[str, dict[str, float]] = {}
    for comp, clf, val in df_chaves.itertuples(index=False, name=None):
        saldos_por_comp.setdefault(str(comp), {})[str(clf)] = float(val or 0.0)

    linhas: list[dict[str, Any]] = []
    for row in df_res.to_dict(orient="records"):
        comp = str(row["competencia"])
        mapa = saldos_por_comp.get(comp, {})

        def _soma(chave: str) -> float:
            return round(sum(mapa.get(c, 0.0) for c in MAPA_CONTAS_PATRIMONIAIS[chave]), 2)

        disp = _soma("disponibilidades")
        est = _soma("estoques")
        emp_cp = _soma("emprestimos_cp")
        emp_lp = _soma("emprestimos_lp")
        ind = calcular_indicadores_patrimoniais(
            ativo_total=float(row["ativo_total"]),
            ativo_circulante=float(row["ativo_circulante"]),
            passivo_circulante=float(row["passivo_circulante"]),
            passivo_nao_circulante=float(row["passivo_nao_circulante"]),
            pl_ajustado=float(row["pl_ajustado"]),
            disponibilidades=disp,
            estoques=est,
        )
        linhas.append(
            {
                "competencia": comp,
                "tipo_balancete": row["tipo_balancete"],
                "ativo_total": float(row["ativo_total"]),
                "ativo_circulante": float(row["ativo_circulante"]),
                "ativo_nao_circulante": float(row["ativo_nao_circulante"]),
                "passivo_total": float(row["passivo_total"]),
                "passivo_circulante": float(row["passivo_circulante"]),
                "passivo_nao_circulante": float(row["passivo_nao_circulante"]),
                "pl_contabil": float(row["pl_contabil"]),
                "resultado_aberto": float(row["resultado_aberto"]),
                "pl_ajustado": float(row["pl_ajustado"]),
                "diff_equacao": float(row["diff_equacao"]),
                "status_validacao": row["status_validacao"],
                "disponibilidades": disp,
                "contas_receber": _soma("contas_receber"),
                "estoques": est,
                "creditos_tributarios": _soma("creditos_tributarios"),
                "imobilizado": _soma("imobilizado"),
                "obrigacoes_trabalhistas": _soma("obrigacoes_trabalhistas"),
                "obrigacoes_tributarias": _soma("obrigacoes_tributarias"),
                "fornecedores": _soma("fornecedores"),
                "fornecedores_imobilizado": _soma("fornecedores_imobilizado"),
                "credores_diversos": _soma("credores_diversos"),
                "emprestimos_cp": emp_cp,
                "emprestimos_lp": emp_lp,
                "emprestimos_totais": round(emp_cp + emp_lp, 2),
                **ind,
            }
        )
    return pd.DataFrame(linhas)


def sanity_check_balancete_vs_dre(db_path: Path | str | None = None) -> pd.DataFrame:
    """Cruza ``resultado_aberto`` do balancete com o resultado líquido acumulado (YTD) da DRE."""
    path = _resolver_db(db_path)
    if not path.exists():
        return pd.DataFrame()
    conn = conectar_sqlite(path, readonly=True)
    try:
        if not (
            _tabela_existe(conn, "balancete_resumo_mensal")
            and _tabela_existe(conn, "dre_contabil_mensal")
        ):
            return pd.DataFrame()
        df_bal = pd.read_sql_query(
            "SELECT competencia, resultado_aberto FROM balancete_resumo_mensal ORDER BY competencia ASC",
            conn,
        )
        df_est = pd.read_sql_query(
            "SELECT competencia, saldo_atual AS estoques "
            "FROM balancete_patrimonial WHERE classificacao = '1.01.04'",
            conn,
        )
        df_dre = pd.read_sql_query(
            "SELECT ano_mes AS competencia, resultado_liquido, cmv_csp, fonte_tipo "
            "FROM dre_contabil_mensal WHERE visao = 'OFICIAL' ORDER BY ano_mes ASC",
            conn,
        )
    finally:
        conn.close()

    if df_bal.empty or df_dre.empty:
        return pd.DataFrame()

    df_dre["ano"] = df_dre["competencia"].astype(str).str.slice(0, 4)
    df_dre["resultado_dre_ytd"] = (
        pd.to_numeric(df_dre["resultado_liquido"], errors="coerce")
        .fillna(0.0)
        .groupby(df_dre["ano"])
        .cumsum()
    )
    merged = (
        df_bal.merge(df_est, on="competencia", how="left")
        .merge(
            df_dre[["competencia", "resultado_liquido", "resultado_dre_ytd", "cmv_csp", "fonte_tipo"]],
            on="competencia",
            how="inner",
        )
    )
    if merged.empty:
        return pd.DataFrame()
    merged["diff_resultado_ytd"] = (
        merged["resultado_aberto"] - merged["resultado_dre_ytd"]
    ).round(2)
    return merged.sort_values("competencia").reset_index(drop=True)


def _cli() -> int:
    parser = argparse.ArgumentParser(
        description="Sincroniza PDFs de Balancete Patrimonial para o SQLite."
    )
    parser.add_argument("--pasta", type=str, default=str(DEFAULT_BALANCETE_DIR))
    parser.add_argument("--db", type=str, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    rel = sincronizar_balancetes(
        pasta_origem=args.pasta,
        db_path=args.db,
        dry_run=bool(args.dry_run),
    )
    print(json.dumps(rel, ensure_ascii=False, indent=2, default=str))
    return 0 if rel["status"] in ("OK", "DRY_RUN", "PASTA_AUSENTE") else 1


if __name__ == "__main__":
    sys.exit(_cli())
