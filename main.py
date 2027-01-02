"""
Orquestrador Principal (main.py)
Responsabilidade: Camada central do ETL. Coordena a auditoria pré-voo, aciona
a extração em lote (FCERTA e Conta Azul), comanda as transformações de negócio,
ordena a persistência no banco de dados SQLite e inicializa o Dashboard.
"""
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

from src.utils import configurar_logger
from src.extrator import (
    processar_extrato_erp,
    processar_lote_conta_azul,
    auditar_integridade_cmv_ana,
    classificar_arquivo_fcerta,
    extrair_periodo_arquivo_fcerta,
)
from src.processador import reconciliar_anomalias_custo, processar_fluxo_caixa_conta_azul
from src.database import salvar_no_banco_sql, salvar_caixa_conta_azul
from src.schema import backup_sqlite, obter_caminho_db, verificar_integridade
from src.config import PATHS

load_dotenv()

logger = configurar_logger("main")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Pipeline ETL de Fechamento Financeiro"
    )
    parser.add_argument(
        "--no-dashboard",
        action="store_true",
        help="Executa apenas o ETL, sem abrir o Streamlit",
    )
    parser.add_argument(
        "--fcerta-only",
        action="store_true",
        help="Processa somente o pipeline FCERTA (competência)",
    )
    parser.add_argument(
        "--conta-azul-only",
        action="store_true",
        help="Processa somente o pipeline Conta Azul (caixa)",
    )
    parser.add_argument(
        "--balancete-only",
        action="store_true",
        help="Processa somente a sincronização local dos PDFs de Balancete Patrimonial",
    )
    parser.add_argument(
        "--ano",
        type=int,
        default=None,
        help="Ano de referência para períodos FCERTA (ex: 2026)",
    )
    parser.add_argument(
        "--check-db",
        action="store_true",
        help="Executa PRAGMA integrity_check no banco e encerra",
    )
    return parser.parse_args()


def obter_ano_referencia(cli_ano: int | None) -> int | None:
    if cli_ano is not None:
        return cli_ano
    env_ano = os.getenv("ANO_REFERENCIA")
    if env_ano:
        return int(env_ano)
    return None


def auditar_arquivos_fcerta() -> bool:
    """Verifica trios completos (Movimento, CMV, CMV ANA) por período."""
    logger.info("Executando auditoria pré-voo do FCERTA na pasta raw...")
    caminho_raw = Path(PATHS["RAW"])

    if not caminho_raw.exists():
        logger.error(f"O diretório {caminho_raw} não existe.")
        return False

    por_periodo: dict[str, dict[str, str]] = {}
    duplicatas: list[str] = []
    arquivos_validos = 0

    for path in sorted(caminho_raw.iterdir()):
        if not path.is_file() or not path.name.upper().endswith(".TXT"):
            continue
        info = classificar_arquivo_fcerta(path.name)
        if info is None:
            logger.warning(f"Arquivo .TXT ignorado na auditoria FCERTA (fora do padrão): {path.name}")
            continue
        tipo, _ = info
        periodo = extrair_periodo_arquivo_fcerta(path)
        if not periodo:
            continue
        arquivos_validos += 1
        bucket = por_periodo.setdefault(periodo, {})
        if tipo in bucket:
            duplicatas.append(f"{tipo}/{periodo}: '{bucket[tipo]}' e '{path.name}'")
        else:
            bucket[tipo] = path.name

    if arquivos_validos == 0:
        logger.warning("Nenhum arquivo .TXT encontrado para o FCERTA.")
        return False

    if duplicatas:
        erro_msg = (
            "Auditoria FCERTA falhou! Arquivos duplicados para o mesmo tipo/período: "
            + "; ".join(duplicatas)
        )
        logger.critical(erro_msg)
        raise ValueError(erro_msg)

    arquivos_faltantes = []

    for p in sorted(por_periodo.keys()):
        bucket = por_periodo[p]
        if "movimento" not in bucket:
            arquivos_faltantes.append(f"Movimento {p}.TXT")
        if "cmv" not in bucket:
            arquivos_faltantes.append(f"CMV {p}.TXT")
        if "cmv_ana" not in bucket:
            arquivos_faltantes.append(f"CMV ANA {p}.TXT")

    if arquivos_faltantes:
        erro_msg = f"Auditoria FCERTA falhou! Faltam arquivos: {', '.join(arquivos_faltantes)}"
        logger.critical(erro_msg)
        raise ValueError(erro_msg)

    # CMV ANA deve ser analítico (itens com data), não o CMV sintético renomeado
    problemas_ana = [r for r in auditar_integridade_cmv_ana(caminho_raw) if not r["ok"]]
    if problemas_ana:
        detalhes = "; ".join(r["mensagem"] for r in problemas_ana)
        erro_msg = (
            "Auditoria CMV ANA falhou — arquivo(s) no formato errado. "
            f"{detalhes}"
        )
        logger.critical(erro_msg)
        raise ValueError(erro_msg)

    logger.info(f"Auditoria FCERTA concluída: Arquivos completos para {len(por_periodo)} períodos.")
    return True


def auditar_lote_conta_azul() -> bool:
    """Verifica se existem arquivos Excel do Conta Azul na pasta raw."""
    logger.info("Executando auditoria pré-voo de lote do Conta Azul...")
    caminho_raw = Path(PATHS["RAW"])

    if not caminho_raw.exists():
        return False

    arquivos_excel = list(caminho_raw.glob("*.xls")) + list(caminho_raw.glob("*.xlsx"))

    if not arquivos_excel:
        logger.warning("Nenhum arquivo do Conta Azul (.xls/.xlsx) encontrado na pasta raw.")
        return False

    logger.info(f"Auditoria Conta Azul concluída: {len(arquivos_excel)} arquivo(s) na fila de processamento.")
    return True


def executar_pipeline_fcerta(ano_referencia: int | None) -> bool:
    """Executa pipeline FCERTA completo. Retorna True se carga foi bem-sucedida."""
    if not auditar_arquivos_fcerta():
        return True

    logger.info("Iniciando Pipeline FCERTA...")
    dados_brutos_fcerta = processar_extrato_erp()

    if all(df.empty for df in dados_brutos_fcerta.values()):
        logger.error("Extração FCERTA retornou dados vazios. Pipeline abortado.")
        return False

    df_consolidado_fcerta = reconciliar_anomalias_custo(dados_brutos_fcerta, ano_referencia=ano_referencia)

    if df_consolidado_fcerta.empty:
        logger.warning("Nenhum dado consolidado do FCERTA para salvar.")
        return False

    if salvar_no_banco_sql(df_consolidado_fcerta):
        logger.info("Dados do FCERTA salvos com sucesso no banco de dados.")
        return True

    logger.error("Falha ao persistir dados do FCERTA no banco de dados.")
    return False


def executar_pipeline_conta_azul() -> bool:
    """Executa pipeline Conta Azul completo. Retorna True se carga foi bem-sucedida."""
    if not auditar_lote_conta_azul():
        return True

    logger.info("Iniciando Pipeline Conta Azul (Processamento em Lote)...")
    df_bruto_ca = processar_lote_conta_azul(PATHS["RAW"])

    if df_bruto_ca is None or df_bruto_ca.empty:
        logger.error("Extração Conta Azul retornou dados vazios.")
        return False

    df_consolidado_ca = processar_fluxo_caixa_conta_azul(df_bruto_ca)

    if df_consolidado_ca is None or df_consolidado_ca.empty:
        logger.warning("Nenhum dado consolidado do Conta Azul para salvar.")
        return False

    if salvar_caixa_conta_azul(df_consolidado_ca):
        logger.info("Dados de Caixa do Conta Azul salvos com sucesso no banco de dados.")
        return True

    logger.error("Falha ao persistir dados do Conta Azul no banco de dados.")
    return False


def executar_pipeline_balancete(pasta_origem: Path | None = None) -> bool:
    """Executa sincronização opcional de PDFs de Balancete Patrimonial (seguro se pasta ausente)."""
    from src.balancete_patrimonial import DEFAULT_BALANCETE_DIR, sincronizar_balancetes

    pasta = pasta_origem if pasta_origem is not None else DEFAULT_BALANCETE_DIR
    if not pasta.exists():
        logger.info(f"Pasta de Balancetes ausente ({pasta}); etapa ignorada com segurança.")
        return True
    rel = sincronizar_balancetes(pasta_origem=pasta)
    if rel["status"] in ("OK", "PASTA_AUSENTE"):
        logger.info(
            "Balancetes sincronizados: "
            f"{len(rel['inseridos'])} inserido(s), {len(rel['atualizados'])} atualizado(s), "
            f"{len(rel['ignorados'])} inalterado(s)."
        )
        return True
    logger.warning(
        f"Balancetes sincronizados com divergências: {len(rel['divergentes'])} competência(s)."
    )
    return False


def executar_pipeline(args: argparse.Namespace | None = None) -> int:
    """
    Orquestra ETL sequencial para FCERTA e Conta Azul.
    Retorna código de saída: 0 = sucesso, 1 = falha.
    """
    if args is None:
        args = parse_args()

    if args.check_db:
        caminho_db = obter_caminho_db(PATHS["PROCESSED"])
        ok, msg = verificar_integridade(caminho_db)
        if ok:
            logger.info(f"Integridade do banco OK: {caminho_db}")
            return 0
        logger.error(f"Falha na integridade do banco: {msg}")
        return 1

    ano_referencia = obter_ano_referencia(args.ano)
    somente_balancete = bool(getattr(args, "balancete_only", False))
    executar_fcerta = (not args.conta_azul_only) and (not somente_balancete)
    executar_ca = (not args.fcerta_only) and (not somente_balancete)
    executar_bal = somente_balancete or (not args.fcerta_only and not args.conta_azul_only)
    sucesso = True

    try:
        caminho_db = obter_caminho_db(PATHS["PROCESSED"])
        if caminho_db.exists():
            bkp = backup_sqlite(caminho_db, prefixo="etl_main", manter_ultimos=10)
            if bkp:
                logger.info(f"Backup SQLite pré-ETL criado: {bkp}")
        if executar_fcerta:
            if not executar_pipeline_fcerta(ano_referencia):
                sucesso = False

        if executar_ca:
            if not executar_pipeline_conta_azul():
                sucesso = False

        if executar_bal:
            if not executar_pipeline_balancete():
                sucesso = False

        if not args.no_dashboard and sucesso:
            logger.info("Iniciando Dashboard Executivo (Streamlit)...")
            subprocess.run([sys.executable, "-m", "streamlit", "run", "dashboard.py"])
        elif args.no_dashboard:
            logger.info("Modo headless: dashboard não será iniciado.")

    except Exception as e:
        logger.critical(f"Pipeline abortado devido a erro crítico: {e}")
        return 1

    return 0 if sucesso else 1


if __name__ == "__main__":
    sys.exit(executar_pipeline(parse_args()))
