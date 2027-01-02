"""
Módulo de Banco de Dados (Load).
Responsabilidade: Camada 'Load' do ETL. Persiste os DataFrames transformados
no banco SQLite, garantindo integridade e prevenindo duplicação de períodos.
"""
import sqlite3
import pandas as pd
from pathlib import Path

from src.config import PATHS
from src.schema import conectar_sqlite, garantir_schema, obter_caminho_db
from src.utils import configurar_logger

logger = configurar_logger("database")

COLUNAS_RESULTADOS = [
    "Data inicial", "Data Fim", "Qtde Dias Uteis", "Filial de Origem", "Nome da Loja",
    "Venda Revenda", "Venda Requisição", "DESC VER", "DESC REQ",
    "CMV Revenda", "CMV Requisição", "Deducao CMV ANA", "CMV Requisicao Final",
    "Venda Total", "Desconto Total", "Venda/DU", "% Desconto",
    "Margem Bruta Total", "Markup Total", "CHECK1", "CHECK2", "Semana do ano",
]


def _obter_db() -> Path:
    caminho = obter_caminho_db(PATHS["PROCESSED"])
    garantir_schema(caminho)
    return caminho


def _obter_db_ro() -> Path | None:
    caminho = obter_caminho_db(PATHS["PROCESSED"])
    return caminho if caminho.exists() else None


def garantir_tabelas_balancete(caminho_db: Path | str | None = None) -> Path:
    """Cria tabelas isoladas de balancete (CREATE TABLE IF NOT EXISTS) sem tocar _schema_version."""
    from src.balancete_patrimonial import garantir_schema_balancete

    caminho = Path(caminho_db) if caminho_db is not None else obter_caminho_db(PATHS["PROCESSED"])
    garantir_schema_balancete(caminho)
    return caminho


def salvar_no_banco_sql(df: pd.DataFrame) -> bool:
    """
    Salva os dados processados de competência (FCERTA) na tabela 'resultados_consolidados'.
    Substitui registros do mesmo período de forma atômica.
    """
    if df is None or df.empty:
        logger.warning("DataFrame FCERTA vazio. Operação de carga abortada.")
        return False

    logger.info("Persistindo matriz FCERTA consolidada no banco de dados SQLite.")
    caminho_db = _obter_db()

    colunas_faltantes = set(COLUNAS_RESULTADOS) - set(df.columns)
    if colunas_faltantes:
        logger.error(f"Colunas ausentes no DataFrame FCERTA: {colunas_faltantes}")
        return False

    df_carga = df[COLUNAS_RESULTADOS].copy()
    periodos_atuais = df_carga["Data Fim"].unique().tolist()

    try:
        conn = conectar_sqlite(caminho_db, readonly=False)
        try:
            cursor = conn.cursor()
            cursor.execute("BEGIN IMMEDIATE")
            try:
                for periodo in periodos_atuais:
                    cursor.execute(
                        'DELETE FROM resultados_consolidados WHERE "Data Fim" = ?',
                        (periodo,),
                    )
                df_carga.to_sql(
                    "resultados_consolidados",
                    conn,
                    if_exists="append",
                    index=False,
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        finally:
            conn.close()

        logger.info(f"Carga FCERTA salva com sucesso. Histórico atualizado para: {periodos_atuais}")
        return True

    except Exception as e:
        logger.exception(f"Falha crítica de I/O no SQLite (FCERTA): {e}")
        return False


def salvar_caixa_conta_azul(df: pd.DataFrame) -> bool:
    """
    Salva os dados consolidados do Conta Azul na tabela 'fluxo_caixa_consolidado'.
    Garante a substituição atômica por Mês/Ano.
    """
    if df is None or df.empty:
        logger.warning("DataFrame Conta Azul vazio. Operação de carga abortada.")
        return False

    logger.info("Persistindo agregação do Conta Azul no banco de dados SQLite.")
    caminho_db = _obter_db()
    meses_atuais = df["Mês/Ano"].unique().tolist()

    try:
        conn = conectar_sqlite(caminho_db, readonly=False)
        try:
            cursor = conn.cursor()
            cursor.execute("BEGIN IMMEDIATE")
            try:
                for mes in meses_atuais:
                    cursor.execute(
                        'DELETE FROM fluxo_caixa_consolidado WHERE "Mês/Ano" = ?',
                        (mes,),
                    )
                df.to_sql(
                    "fluxo_caixa_consolidado",
                    conn,
                    if_exists="append",
                    index=False,
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        finally:
            conn.close()

        logger.info(f"Carga do Conta Azul salva com sucesso para os meses: {meses_atuais}")
        return True

    except Exception as e:
        logger.exception(f"Falha crítica de I/O no SQLite (Conta Azul): {e}")
        return False


COLUNAS_LANCAMENTOS = [
    "mes_ano", "data_pagamento", "codigo_conta", "conta_analitica",
    "centro_custo", "valor", "origem", "flags", "row_hash", "descricao",
]

COLUNAS_AUDITORIAS = ["mes_ano", "regra", "status", "detalhe", "valor_ref"]

COLUNAS_CONCILIACAO = [
    "mes_ano", "saldo_inicial_receber", "valor_nf_mes", "valor_a_receber_total",
    "recebimentos_104xx", "saldo_final_teorico", "saldo_final_real", "despesas_comerciais",
]


TABELAS_UPSERT_ALLOWLIST = frozenset({
    "caixa_lancamentos",
    "caixa_auditorias",
    "caixa_conciliacao_faturamento",
})


class ProtecaoApiError(RuntimeError):
    """Lançada quando uma gravação não-API tenta sobrescrever mês protegido por CONTA_AZUL_API."""


def _eh_carga_exclusiva_api(df: pd.DataFrame) -> bool:
    if df is None or df.empty or "origem" not in df.columns:
        return False
    origens = df["origem"].astype(str).str.strip().str.upper()
    return bool(len(origens) > 0 and (origens == "CONTA_AZUL_API").all())


def _upsert_por_mes_ano(
    tabela: str,
    df: pd.DataFrame,
    colunas: list[str],
    *,
    permitir_sobrescrever_api: bool = False,
) -> bool:
    if tabela not in TABELAS_UPSERT_ALLOWLIST:
        raise ValueError(f"Tabela nao permitida em _upsert_por_mes_ano: {tabela}")
    if df is None or df.empty:
        logger.warning(f"DataFrame vazio para {tabela}. Carga abortada.")
        return False

    faltantes = set(colunas) - set(df.columns)
    if faltantes:
        logger.error(f"Colunas ausentes em {tabela}: {faltantes}")
        return False

    caminho_db = _obter_db()
    df_carga = df[colunas].copy()
    meses = df_carga["mes_ano"].unique().tolist()
    validar_protecao_api = (
        tabela == "caixa_lancamentos"
        and not permitir_sobrescrever_api
        and not _eh_carga_exclusiva_api(df_carga)
    )

    try:
        conn = conectar_sqlite(caminho_db, readonly=False)
        try:
            cursor = conn.cursor()
            cursor.execute("BEGIN IMMEDIATE")
            try:
                if validar_protecao_api:
                    for mes in meses:
                        row_api = cursor.execute(
                            "SELECT 1 FROM caixa_lancamentos "
                            "WHERE mes_ano = ? AND UPPER(origem) = 'CONTA_AZUL_API' LIMIT 1",
                            (mes,),
                        ).fetchone()
                        if row_api is not None:
                            raise ProtecaoApiError(
                                f"Mês {mes} protegido (origem CONTA_AZUL_API). "
                                "Sobrescrita bloqueada dentro da transação."
                            )
                for mes in meses:
                    cursor.execute(f"DELETE FROM {tabela} WHERE mes_ano = ?", (mes,))
                df_carga.to_sql(tabela, conn, if_exists="append", index=False)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        finally:
            conn.close()
        logger.info(f"Carga {tabela} salva para: {meses}")
        return True
    except ProtecaoApiError:
        raise
    except Exception as e:
        logger.exception(f"Falha de I/O em {tabela}: {e}")
        return False


def salvar_lancamentos_caixa(
    df: pd.DataFrame,
    *,
    permitir_sobrescrever_api: bool = False,
) -> bool:
    """Persiste lançamentos analíticos de caixa (extrato + ajustes) por mes_ano."""
    return _upsert_por_mes_ano(
        "caixa_lancamentos",
        df,
        COLUNAS_LANCAMENTOS,
        permitir_sobrescrever_api=permitir_sobrescrever_api,
    )


def salvar_auditorias_caixa(df: pd.DataFrame) -> bool:
    """Persiste resultados das regras de auditoria FP&A por mes_ano."""
    return _upsert_por_mes_ano("caixa_auditorias", df, COLUNAS_AUDITORIAS)


def salvar_conciliacao_faturamento(df: pd.DataFrame) -> bool:
    """Persiste o resultado dos Passos A–C (faturamento vs recebimento)."""
    return _upsert_por_mes_ano("caixa_conciliacao_faturamento", df, COLUNAS_CONCILIACAO)


def carregar_lancamentos_caixa(
    mes_ano: str | None = None,
    *,
    raise_on_error: bool = False,
) -> pd.DataFrame:
    caminho_db = _obter_db_ro()
    if caminho_db is None:
        return pd.DataFrame()
    conn = conectar_sqlite(caminho_db, readonly=True)
    try:
        if mes_ano:
            return pd.read_sql(
                "SELECT * FROM caixa_lancamentos WHERE mes_ano = ?",
                conn,
                params=(mes_ano,),
            )
        return pd.read_sql("SELECT * FROM caixa_lancamentos", conn)
    except Exception:
        if raise_on_error:
            raise
        return pd.DataFrame()
    finally:
        conn.close()


def carregar_auditorias_caixa(mes_ano: str | None = None) -> pd.DataFrame:
    caminho_db = _obter_db_ro()
    if caminho_db is None:
        return pd.DataFrame()
    conn = conectar_sqlite(caminho_db, readonly=True)
    try:
        if mes_ano:
            return pd.read_sql(
                "SELECT * FROM caixa_auditorias WHERE mes_ano = ?",
                conn,
                params=(mes_ano,),
            )
        return pd.read_sql("SELECT * FROM caixa_auditorias", conn)
    except Exception:
        return pd.DataFrame()
    finally:
        conn.close()


def carregar_conciliacao_faturamento(mes_ano: str | None = None) -> pd.DataFrame:
    caminho_db = _obter_db_ro()
    if caminho_db is None:
        return pd.DataFrame()
    conn = conectar_sqlite(caminho_db, readonly=True)
    try:
        if mes_ano:
            return pd.read_sql(
                "SELECT * FROM caixa_conciliacao_faturamento WHERE mes_ano = ?",
                conn,
                params=(mes_ano,),
            )
        return pd.read_sql("SELECT * FROM caixa_conciliacao_faturamento", conn)
    except Exception:
        return pd.DataFrame()
    finally:
        conn.close()


def listar_meses_caixa() -> list[str]:
    """Lista meses (MM/AAAA) com lançamentos de caixa, mais recentes primeiro."""
    caminho_db = _obter_db_ro()
    if caminho_db is None:
        return []
    conn = conectar_sqlite(caminho_db, readonly=True)
    try:
        df = pd.read_sql(
            "SELECT DISTINCT mes_ano FROM caixa_lancamentos WHERE mes_ano IS NOT NULL",
            conn,
        )
    except Exception:
        return []
    finally:
        conn.close()
    if df.empty:
        return []
    meses = df["mes_ano"].dropna().astype(str).unique().tolist()
    return sorted(
        meses,
        key=lambda m: pd.to_datetime(m, format="%m/%Y", errors="coerce"),
        reverse=True,
    )


def salvar_formulas_mensais(
    registros: list[dict] | pd.DataFrame,
    *,
    caminho_db: Path | str | None = None,
) -> bool:
    """Persiste contagem mensal de fórmulas (COUNT(DISTINCT NRRQU)) de forma atômica."""
    if isinstance(registros, pd.DataFrame):
        itens = registros.to_dict(orient="records")
    else:
        itens = list(registros or [])
    if not itens:
        logger.warning("Lista vazia para fcerta_formulas_mensais. Carga abortada.")
        return False

    db_path = Path(caminho_db) if caminho_db is not None else _obter_db()
    garantir_schema(db_path)

    agora = pd.Timestamp.now(tz="America/Sao_Paulo").isoformat(timespec="seconds")
    payload: list[tuple[str, int, str, str]] = []
    for item in itens:
        mes_ano = str(item.get("mes_ano") or "").strip()
        if not mes_ano:
            continue
        qtde = int(item.get("qtde_formulas") or 0)
        origem = str(item.get("origem") or "FCERTA_FC12100").strip()
        atualizado_em = str(item.get("atualizado_em") or agora).strip()
        payload.append((mes_ano, qtde, origem, atualizado_em))

    if not payload:
        return False

    try:
        conn = conectar_sqlite(db_path, readonly=False)
        try:
            cursor = conn.cursor()
            cursor.execute("BEGIN IMMEDIATE")
            try:
                cursor.executemany(
                    """
                    INSERT INTO fcerta_formulas_mensais (
                        mes_ano, qtde_formulas, origem, atualizado_em
                    ) VALUES (?, ?, ?, ?)
                    ON CONFLICT(mes_ano) DO UPDATE SET
                        qtde_formulas = excluded.qtde_formulas,
                        origem = excluded.origem,
                        atualizado_em = excluded.atualizado_em
                    """,
                    payload,
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
        finally:
            conn.close()
        logger.info(f"Fórmulas mensais persistidas para {len(payload)} mês(es).")
        return True
    except Exception as e:
        logger.exception(f"Falha de I/O em fcerta_formulas_mensais: {e}")
        return False


def carregar_formulas_mensais(
    mes_ano: str | None = None,
    *,
    caminho_db: Path | str | None = None,
) -> pd.DataFrame:
    """Lê fcerta_formulas_mensais em modo somente leitura."""
    db_path = Path(caminho_db) if caminho_db is not None else _obter_db_ro()
    if db_path is None or not db_path.exists():
        return pd.DataFrame()
    conn = conectar_sqlite(db_path, readonly=True)
    try:
        if mes_ano:
            return pd.read_sql(
                "SELECT * FROM fcerta_formulas_mensais WHERE mes_ano = ?",
                conn,
                params=(mes_ano,),
            )
        return pd.read_sql("SELECT * FROM fcerta_formulas_mensais", conn)
    except Exception:
        return pd.DataFrame()
    finally:
        conn.close()
