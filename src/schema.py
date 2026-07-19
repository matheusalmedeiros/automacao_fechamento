"""
Schema e migrations do banco SQLite.
Responsabilidade: DDL explícito, versionamento de schema e índices.
"""
import sqlite3
from pathlib import Path

SCHEMA_VERSION = 3

DDL_RESULTADOS = '''
CREATE TABLE IF NOT EXISTS resultados_consolidados (
    "Data inicial" TEXT NOT NULL,
    "Data Fim" TEXT NOT NULL,
    "Qtde Dias Uteis" REAL NOT NULL,
    "Filial de Origem" INTEGER NOT NULL,
    "Nome da Loja" TEXT,
    "Venda Revenda" REAL DEFAULT 0,
    "Venda Requisição" REAL DEFAULT 0,
    "DESC VER" REAL DEFAULT 0,
    "DESC REQ" REAL DEFAULT 0,
    "CMV Revenda" REAL DEFAULT 0,
    "CMV Requisição" REAL DEFAULT 0,
    "Deducao CMV ANA" REAL DEFAULT 0,
    "CMV Requisicao Final" REAL DEFAULT 0,
    "Venda Total" REAL DEFAULT 0,
    "Desconto Total" REAL DEFAULT 0,
    "Venda/DU" REAL DEFAULT 0,
    "% Desconto" REAL DEFAULT 0,
    "Margem Bruta Total" REAL DEFAULT 0,
    "Markup Total" REAL DEFAULT 0,
    "CHECK1" TEXT,
    "CHECK2" TEXT,
    "Semana do ano" INTEGER,
    UNIQUE("Data Fim", "Filial de Origem")
)
'''

DDL_FLUXO_CAIXA = '''
CREATE TABLE IF NOT EXISTS fluxo_caixa_consolidado (
    "Mês/Ano" TEXT NOT NULL,
    "Macro_Categoria" TEXT NOT NULL,
    "Valor (R$)" REAL NOT NULL DEFAULT 0,
    UNIQUE("Mês/Ano", "Macro_Categoria")
)
'''

DDL_CAIXA_LANCAMENTOS = '''
CREATE TABLE IF NOT EXISTS caixa_lancamentos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mes_ano TEXT NOT NULL,
    data_pagamento TEXT,
    codigo_conta TEXT,
    conta_analitica TEXT,
    centro_custo TEXT,
    valor REAL NOT NULL DEFAULT 0,
    origem TEXT NOT NULL,
    flags TEXT,
    row_hash TEXT,
    descricao TEXT
)
'''

DDL_CAIXA_AUDITORIAS = '''
CREATE TABLE IF NOT EXISTS caixa_auditorias (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mes_ano TEXT NOT NULL,
    regra TEXT NOT NULL,
    status TEXT NOT NULL,
    detalhe TEXT,
    valor_ref REAL DEFAULT 0,
    UNIQUE(mes_ano, regra, detalhe)
)
'''

DDL_CAIXA_CONCILIACAO = '''
CREATE TABLE IF NOT EXISTS caixa_conciliacao_faturamento (
    mes_ano TEXT PRIMARY KEY,
    saldo_inicial_receber REAL NOT NULL DEFAULT 0,
    valor_nf_mes REAL NOT NULL DEFAULT 0,
    valor_a_receber_total REAL NOT NULL DEFAULT 0,
    recebimentos_104xx REAL NOT NULL DEFAULT 0,
    saldo_final_teorico REAL NOT NULL DEFAULT 0,
    saldo_final_real REAL NOT NULL DEFAULT 0,
    despesas_comerciais REAL NOT NULL DEFAULT 0
)
'''

DDL_SCHEMA_VERSION = '''
CREATE TABLE IF NOT EXISTS _schema_version (
    version INTEGER NOT NULL,
    applied_at TEXT NOT NULL DEFAULT (datetime('now'))
)
'''

INDEXES = [
    'CREATE INDEX IF NOT EXISTS idx_resultados_data_fim ON resultados_consolidados("Data Fim")',
    'CREATE INDEX IF NOT EXISTS idx_fluxo_mes_ano ON fluxo_caixa_consolidado("Mês/Ano")',
    'CREATE INDEX IF NOT EXISTS idx_caixa_lanc_mes ON caixa_lancamentos(mes_ano)',
    'CREATE INDEX IF NOT EXISTS idx_caixa_lanc_conta ON caixa_lancamentos(codigo_conta)',
    'CREATE INDEX IF NOT EXISTS idx_caixa_lanc_desc ON caixa_lancamentos(descricao)',
    'CREATE INDEX IF NOT EXISTS idx_caixa_aud_mes ON caixa_auditorias(mes_ano)',
]


def _garantir_coluna_descricao(conn: sqlite3.Connection) -> None:
    """Migration idempotente: adiciona descricao se a tabela já existia sem a coluna."""
    cursor = conn.cursor()
    cursor.execute("PRAGMA table_info(caixa_lancamentos)")
    colunas = {row[1] for row in cursor.fetchall()}
    if colunas and "descricao" not in colunas:
        cursor.execute("ALTER TABLE caixa_lancamentos ADD COLUMN descricao TEXT")


def obter_caminho_db(processed_dir: str) -> Path:
    return Path(processed_dir) / "base_fechamentos.db"


def obter_versao_atual(conn: sqlite3.Connection) -> int:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='_schema_version'"
    )
    if not cursor.fetchone():
        return 0
    cursor.execute("SELECT MAX(version) FROM _schema_version")
    row = cursor.fetchone()
    return row[0] if row and row[0] is not None else 0


def inicializar_schema(conn: sqlite3.Connection) -> None:
    """Cria tabelas, índices e registra versão do schema."""
    cursor = conn.cursor()
    cursor.execute(DDL_SCHEMA_VERSION)
    cursor.execute(DDL_RESULTADOS)
    cursor.execute(DDL_FLUXO_CAIXA)
    cursor.execute(DDL_CAIXA_LANCAMENTOS)
    _garantir_coluna_descricao(conn)
    cursor.execute(DDL_CAIXA_AUDITORIAS)
    cursor.execute(DDL_CAIXA_CONCILIACAO)
    for idx_sql in INDEXES:
        cursor.execute(idx_sql)
    versao_atual = obter_versao_atual(conn)
    if versao_atual < SCHEMA_VERSION:
        cursor.execute(
            "INSERT INTO _schema_version (version) VALUES (?)",
            (SCHEMA_VERSION,),
        )
    conn.commit()


def garantir_schema(caminho_db: Path) -> None:
    """Garante que o banco existe com schema atualizado."""
    caminho_db.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(caminho_db) as conn:
        inicializar_schema(conn)


def verificar_integridade(caminho_db: Path) -> tuple[bool, str]:
    """Executa PRAGMA integrity_check e retorna resultado."""
    if not caminho_db.exists():
        return False, "Banco de dados não encontrado."
    with sqlite3.connect(caminho_db) as conn:
        cursor = conn.cursor()
        cursor.execute("PRAGMA integrity_check")
        resultado = cursor.fetchone()[0]
        return resultado == "ok", resultado
