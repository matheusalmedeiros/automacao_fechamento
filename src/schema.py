"""
Schema e migrations do banco SQLite.
Responsabilidade: DDL explícito, versionamento de schema e índices.
"""
import datetime as dt
import sqlite3
from pathlib import Path
from urllib.parse import quote

from src.plano_contas import gerar_row_hash

SCHEMA_VERSION = 5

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

DDL_TESOURARIA_DIARIA = '''
CREATE TABLE IF NOT EXISTS tesouraria_diaria (
    data TEXT PRIMARY KEY,
    recebimentos REAL,
    antecipacoes_debito REAL,
    antecipacoes_credito REAL,
    antecipacoes_bruto REAL,
    pagamentos REAL,
    resultado_dia REAL,
    saldo_livre REAL,
    pagbank_a_receber REAL,
    mercado_livre_a_receber REAL,
    observacoes TEXT,
    tipo_dia TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
)
'''

DDL_SALDOS_PATRIMONIAIS = '''
CREATE TABLE IF NOT EXISTS saldos_patrimoniais_mensais (
    mes_ano TEXT NOT NULL,
    secao TEXT NOT NULL,
    conta TEXT NOT NULL,
    valor REAL,
    eh_total INTEGER NOT NULL DEFAULT 0,
    eh_pagseguro INTEGER NOT NULL DEFAULT 0,
    eh_mercado_livre INTEGER NOT NULL DEFAULT 0,
    atualizado_em TEXT NOT NULL,
    PRIMARY KEY (mes_ano, secao, conta)
)
'''

DDL_GESTORES_INPUTS = '''
CREATE TABLE IF NOT EXISTS gestores_inputs_mensais (
    mes_ano TEXT NOT NULL,
    indicador TEXT NOT NULL,
    valor REAL,
    atualizado_em_planilha TEXT,
    atualizado_por TEXT,
    sincronizado_em TEXT NOT NULL,
    PRIMARY KEY (mes_ano, indicador)
)
'''

DDL_FCERTA_FORMULAS = '''
CREATE TABLE IF NOT EXISTS fcerta_formulas_mensais (
    mes_ano TEXT PRIMARY KEY,
    qtde_formulas INTEGER NOT NULL,
    origem TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
)
'''

DDL_TESOURARIA_SYNC_LOG = '''
CREATE TABLE IF NOT EXISTS tesouraria_sync_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    executado_em TEXT NOT NULL,
    status TEXT NOT NULL,
    linhas_caixa INTEGER NOT NULL DEFAULT 0,
    linhas_saldos INTEGER NOT NULL DEFAULT 0,
    meses_saldos INTEGER NOT NULL DEFAULT 0,
    mensagem TEXT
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
    'CREATE INDEX IF NOT EXISTS idx_tesouraria_diaria_tipo ON tesouraria_diaria(tipo_dia)',
    'CREATE INDEX IF NOT EXISTS idx_saldos_patrimoniais_mes ON saldos_patrimoniais_mensais(mes_ano)',
    'CREATE INDEX IF NOT EXISTS idx_saldos_patrimoniais_secao ON saldos_patrimoniais_mensais(secao)',
    'CREATE INDEX IF NOT EXISTS idx_gestores_inputs_mes ON gestores_inputs_mensais(mes_ano)',
    'CREATE INDEX IF NOT EXISTS idx_tesouraria_sync_log_exec ON tesouraria_sync_log(executado_em)',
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


def conectar_sqlite(
    caminho_db: Path | str,
    *,
    readonly: bool = False,
    timeout: float = 15.0,
) -> sqlite3.Connection:
    """Abre conexão SQLite padronizada (WAL, busy_timeout e FK)."""
    path = Path(caminho_db)
    if readonly:
        uri = f"file:{quote(path.resolve().as_posix(), safe='/:')}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=timeout)
        conn.execute("PRAGMA busy_timeout = 15000")
        return conn
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=timeout)
    conn.execute("PRAGMA busy_timeout = 15000")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def backup_sqlite(
    caminho_db: Path | str,
    *,
    destino_dir: Path | str | None = None,
    prefixo: str = "",
    manter_ultimos: int = 10,
) -> Path | None:
    """Cria backup consistente via sqlite3.Connection.backup() e aplica rotação."""
    path = Path(caminho_db)
    if not path.exists():
        return None
    bkp_dir = Path(destino_dir) if destino_dir else (path.parent / "backups")
    bkp_dir.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    tag = f"_{prefixo}" if prefixo else ""
    destino = bkp_dir / f"{path.stem}{tag}_{ts}.db"

    src_conn = conectar_sqlite(path, readonly=True)
    try:
        dst_conn = sqlite3.connect(destino)
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()

    if manter_ultimos > 0:
        padrao = f"{path.stem}{tag}_*.db" if tag else f"{path.stem}_*.db"
        existentes = sorted(bkp_dir.glob(padrao), key=lambda p: p.stat().st_mtime, reverse=True)
        for antigo in existentes[manter_ultimos:]:
            try:
                antigo.unlink()
            except OSError:
                pass
    return destino


def _backfill_row_hash_caixa_lancamentos(conn: sqlite3.Connection) -> int:
    """Recomputa row_hash com SHA-256 + seq intragrupo (lossless, zero perda de linhas)."""
    cursor = conn.cursor()
    rows = cursor.execute(
        """
        SELECT id, mes_ano, origem, data_pagamento, codigo_conta, centro_custo, valor
        FROM caixa_lancamentos
        ORDER BY id ASC
        """
    ).fetchall()
    if not rows:
        return 0
    contagem: dict[str, int] = {}
    updates: list[tuple[str, int]] = []
    for row_id, mes_ano, origem, data_pag, cod_conta, centro_custo, valor in rows:
        base_key = gerar_row_hash(
            mes_ano=str(mes_ano or ""),
            origem=str(origem or ""),
            data_pagamento=str(data_pag or ""),
            codigo_conta=str(cod_conta or ""),
            centro_custo=str(centro_custo or ""),
            valor=float(valor or 0.0),
            seq=0,
        )
        seq = contagem.get(base_key, 0)
        contagem[base_key] = seq + 1
        novo_hash = gerar_row_hash(
            mes_ano=str(mes_ano or ""),
            origem=str(origem or ""),
            data_pagamento=str(data_pag or ""),
            codigo_conta=str(cod_conta or ""),
            centro_custo=str(centro_custo or ""),
            valor=float(valor or 0.0),
            seq=seq,
        )
        updates.append((novo_hash, int(row_id)))
    cursor.executemany("UPDATE caixa_lancamentos SET row_hash = ? WHERE id = ?", updates)
    return len(updates)


def _migrar_indices_unique_v4(conn: sqlite3.Connection) -> None:
    """Migration v4: backfill lossless de row_hash, deduplicação de legados e índices UNIQUE."""
    cursor = conn.cursor()
    # Deduplica tabelas legadas mantendo o registro mais recente (maior rowid)
    cursor.execute(
        '''
        DELETE FROM resultados_consolidados
        WHERE rowid NOT IN (
            SELECT MAX(rowid) FROM resultados_consolidados
            GROUP BY "Data Fim", "Filial de Origem"
        )
        '''
    )
    cursor.execute(
        '''
        DELETE FROM fluxo_caixa_consolidado
        WHERE rowid NOT IN (
            SELECT MAX(rowid) FROM fluxo_caixa_consolidado
            GROUP BY "Mês/Ano", "Macro_Categoria"
        )
        '''
    )
    cursor.execute(
        '''
        DELETE FROM caixa_auditorias
        WHERE rowid NOT IN (
            SELECT MAX(rowid) FROM caixa_auditorias
            GROUP BY mes_ano, regra, detalhe
        )
        '''
    )
    # Recomputa row_hash com seq intragrupo antes do índice único (evita erro em duplicatas MD5 legadas)
    _backfill_row_hash_caixa_lancamentos(conn)
    cursor.execute(
        '''
        CREATE UNIQUE INDEX IF NOT EXISTS ux_resultados_data_filial
        ON resultados_consolidados("Data Fim", "Filial de Origem")
        '''
    )
    cursor.execute(
        '''
        CREATE UNIQUE INDEX IF NOT EXISTS ux_fluxo_mes_macro
        ON fluxo_caixa_consolidado("Mês/Ano", "Macro_Categoria")
        '''
    )
    cursor.execute(
        '''
        CREATE UNIQUE INDEX IF NOT EXISTS ux_caixa_aud_mes_regra_det
        ON caixa_auditorias(mes_ano, regra, detalhe)
        '''
    )
    cursor.execute(
        '''
        CREATE UNIQUE INDEX IF NOT EXISTS ux_caixa_lanc_mes_hash
        ON caixa_lancamentos(mes_ano, row_hash)
        WHERE row_hash IS NOT NULL AND row_hash != ''
        '''
    )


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
    cursor.execute(DDL_TESOURARIA_DIARIA)
    cursor.execute(DDL_SALDOS_PATRIMONIAIS)
    cursor.execute(DDL_GESTORES_INPUTS)
    cursor.execute(DDL_FCERTA_FORMULAS)
    cursor.execute(DDL_TESOURARIA_SYNC_LOG)
    for idx_sql in INDEXES:
        cursor.execute(idx_sql)
    versao_atual = obter_versao_atual(conn)
    if versao_atual < 4:
        _migrar_indices_unique_v4(conn)
    if versao_atual < SCHEMA_VERSION:
        cursor.execute(
            "INSERT INTO _schema_version (version) VALUES (?)",
            (SCHEMA_VERSION,),
        )
    conn.commit()


def garantir_schema(caminho_db: Path) -> None:
    """Garante que o banco existe com schema atualizado."""
    caminho_db.parent.mkdir(parents=True, exist_ok=True)
    conn = conectar_sqlite(caminho_db, readonly=False)
    try:
        inicializar_schema(conn)
    finally:
        conn.close()


def verificar_integridade(caminho_db: Path) -> tuple[bool, str]:
    """Executa PRAGMA integrity_check (somente leitura) e retorna resultado."""
    if not caminho_db.exists():
        return False, "Banco de dados não encontrado."
    conn = conectar_sqlite(caminho_db, readonly=True)
    try:
        cursor = conn.cursor()
        cursor.execute("PRAGMA integrity_check")
        resultado = cursor.fetchone()[0]
        return resultado == "ok", resultado
    finally:
        conn.close()
