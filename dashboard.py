import streamlit as st
import pandas as pd
import html
import importlib
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path
import io
import os
import plotly.express as px
from dateutil.relativedelta import relativedelta
from dotenv import load_dotenv

import smtplib
from email.message import EmailMessage

_HOT_RELOAD_ESTABILIDADE_SEG = 2.0


def _obter_lock_hot_reload() -> threading.Lock:
    """Retorna lock persistente em sys para serializar hot-reload entre sessões Streamlit."""
    return sys.__dict__.setdefault("_ef_reload_lock", threading.Lock())


def _sincronizar_modulos_pos_deploy(
    *,
    estabilidade_seg: float = _HOT_RELOAD_ESTABILIDADE_SEG,
    now_ns: int | None = None,
    base_dir: Path | None = None,
) -> bool:
    """Invalida sys.modules de src/ui sob lock global quando arquivos estabilizam em disco."""
    runtime = getattr(st, "runtime", None)
    if runtime is None or not getattr(runtime, "exists", lambda: False)():
        return False
    raiz = base_dir if base_dir is not None else Path(__file__).resolve().parent
    assinatura: list[tuple[str, int, int]] = []
    max_mtime_ns = 0
    for sub in ("src", "ui"):
        pasta = raiz / sub
        if not pasta.exists():
            continue
        for py in sorted(pasta.rglob("*.py")):
            try:
                st_info = py.stat()
            except OSError:
                continue
            if st_info.st_mtime_ns > max_mtime_ns:
                max_mtime_ns = st_info.st_mtime_ns
            assinatura.append((py.relative_to(raiz).as_posix(), st_info.st_mtime_ns, st_info.st_size))
    sig_tuple = tuple(assinatura)

    with _obter_lock_hot_reload():
        sig_anterior = getattr(sys, "_ef_code_sig", None)
        if sig_anterior == sig_tuple:
            return False
        if sig_anterior is not None and estabilidade_seg > 0 and max_mtime_ns > 0:
            agora_ns = now_ns if now_ns is not None else time.time_ns()
            if (agora_ns - max_mtime_ns) < int(estabilidade_seg * 1_000_000_000):
                return False
        importlib.invalidate_caches()
        removidos = 0
        for nome in list(sys.modules):
            if nome in ("src", "ui") or nome.startswith("src.") or nome.startswith("ui."):
                del sys.modules[nome]
                removidos += 1
        sys._ef_code_sig = sig_tuple  # type: ignore[attr-defined]
        return removidos > 0


_MODULOS_RECARREGADOS = _sincronizar_modulos_pos_deploy()

from src.config import APP_BRAND_NAME, LOJAS_OCULTAS_GRAFICOS, ORDEM_MACRO_CATEGORIAS, PATHS
from src.extrator import (
    extrair_lote_extratos_caixa_fpna,
    filtrar_lote_por_mes,
    localizar_extratos_conta_azul,
    meses_apuracao_extratos,
)
from src.parsers_ajustes import TIPOS_UPLOAD_UI, parse_ajuste_ax, parse_saldo_receber
from src.conciliador_caixa import (
    _calcular_faturamento_vs_recebimento,
    auditar_lancamentos_persistidos,
    executar_conciliacao_caixa,
    mes_anterior,
)
from src.analise_risco_caixa import (
    executar_analise_risco_caixa,
    segregar_lancamentos_ax,
    construir_matrizes_ax_comparativas,
)
from src.database import (
    ProtecaoApiError,
    salvar_lancamentos_caixa,
    salvar_auditorias_caixa,
    salvar_conciliacao_faturamento,
    carregar_lancamentos_caixa,
    carregar_auditorias_caixa,
    carregar_conciliacao_faturamento,
    listar_meses_caixa,
)
from src.schema import backup_sqlite, conectar_sqlite
from src.tesouraria_metrics import (
    carregar_bloco_mensal,
    carregar_patrimonio_e_dividas,
    carregar_posicao_diaria,
    carregar_previsao_caixa_livre,
    carregar_ultimo_sync_tesouraria,
)
from src.tesouraria_sheets_sync import executar_sync_sob_demanda
from src.balancete_patrimonial import (
    carregar_contas_balancete,
    carregar_serie_patrimonial,
)
from src.dre_metrics import (
    carregar_conciliacao_oficial_gerencial,
    carregar_cruzamento_dre_bi,
    carregar_dre_arvore,
    carregar_dre_resumo_mensal,
)
from src.forecast_baseline import baseline_trimestre_dre_gerencial
from src.plano_contas import LIMITE_ALTO_RISCO
from src.report_executivo import (
    gerar_excel_fechamento_bytes,
    kaleido_disponivel,
    montar_corpo_email_executivo,
)
from src.graficos_email import gerar_graficos_operacionais_email, matplotlib_disponivel
from ui.theme import (
    ACCENT,
    AMBER,
    BORDER,
    CARD_DARK,
    DANGER,
    FOREST,
    MINT,
    MINT_SOFT,
    MINT_SOFT_DARK,
    TEXT,
    TEXT_DARK,
    _theme_type,
    inject_styles,
    aplicar_tema_plotly,
    mapa_cores_periodo,
    mapa_cores_status,
    estilo_linha_stenix,
    hex_to_rgba,
)
from ui.sidebar import PAGINA_TITULOS, maybe_scroll_to_top, render_sidebar_nav
from ui.filters_panel import render_context_bar, render_sidebar_resumo, render_topbar_filters
from ui.pages.hub import render_hub, render_hub_header_bar
from ui.pages.operacional import render_operacional
from ui.pages.caixa import render_caixa
from ui.pages.fpna import render_fpna
from ui.pages.forecast import render_forecast
from ui.pages.tesouraria import render_tesouraria
from ui.pages.dre import render_dre
from ui.components import _esc_md, tooltip_label

# Carrega as senhas do arquivo .env
load_dotenv()

st.set_page_config(page_title=APP_BRAND_NAME, layout="wide", page_icon="💊")
if _MODULOS_RECARREGADOS:
    st.cache_data.clear()
inject_styles()
DB_PATH = Path(__file__).resolve().parent / "data" / "processed" / "base_fechamentos.db"

def _sqlite_cache_key(db_path: Path) -> tuple[int, int, int, int]:
    """Chave de cache invalidada imediatamente quando o .db ou .db-wal mudam."""
    if not db_path.exists():
        return (0, 0, 0, 0)
    st_db = db_path.stat()
    wal_path = Path(f"{db_path}-wal")
    if wal_path.exists():
        st_wal = wal_path.stat()
        return (st_db.st_mtime_ns, st_db.st_size, st_wal.st_mtime_ns, st_wal.st_size)
    return (st_db.st_mtime_ns, st_db.st_size, 0, 0)


@st.cache_data(show_spinner=False, max_entries=4)
def _carregar_dados_cached(cache_key: tuple[int, int, int, int]) -> pd.DataFrame:
    if cache_key == (0, 0, 0, 0) or not DB_PATH.exists():
        return pd.DataFrame()
    conn = conectar_sqlite(DB_PATH, readonly=True)
    try:
        df = pd.read_sql("SELECT * FROM resultados_consolidados", conn)
    finally:
        conn.close()

    colunas_texto = ['Data inicial', 'Data Fim', 'Filial de Origem', 'Nome da Loja', 'CHECK1', 'CHECK2']
    for col in df.columns:
        if col not in colunas_texto:
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0.0)

    df['Data Fim DT'] = pd.to_datetime(df['Data Fim'], format='%d/%m/%Y', errors='coerce')
    df = df.sort_values(by=['Data Fim DT', 'Filial de Origem'])
    df['CMV Total'] = df['CMV Revenda'] + df['CMV Requisicao Final']
    df['Mês/Ano'] = df['Data Fim DT'].dt.strftime('%m/%Y')
    return df


def carregar_dados():
    return _carregar_dados_cached(_sqlite_cache_key(DB_PATH)).copy()


@st.cache_data(show_spinner=False, max_entries=4)
def _carregar_dados_caixa_cached(cache_key: tuple[int, int, int, int]) -> pd.DataFrame:
    if cache_key == (0, 0, 0, 0) or not DB_PATH.exists():
        return pd.DataFrame()
    conn = conectar_sqlite(DB_PATH, readonly=True)
    try:
        existe = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fluxo_caixa_consolidado'"
        ).fetchone()
        if not existe:
            return pd.DataFrame()
        df = pd.read_sql("SELECT * FROM fluxo_caixa_consolidado", conn)
    finally:
        conn.close()
    if df.empty:
        return df
    df['Valor (R$)'] = pd.to_numeric(df['Valor (R$)'], errors='coerce').fillna(0.0)
    df['_ordem'] = df['Macro_Categoria'].apply(
        lambda c: ORDEM_MACRO_CATEGORIAS.index(c) if c in ORDEM_MACRO_CATEGORIAS else 999
    )
    df['_mes_dt'] = pd.to_datetime(df['Mês/Ano'], format='%m/%Y', errors='coerce')
    return df.sort_values(['_mes_dt', '_ordem']).drop(columns=['_mes_dt', '_ordem'])


def carregar_dados_caixa():
    return _carregar_dados_caixa_cached(_sqlite_cache_key(DB_PATH)).copy()


@st.cache_data(show_spinner=False, max_entries=4)
def _carregar_tesouraria_posicao_cached(cache_key: tuple[int, int, int, int]) -> dict:
    if cache_key == (0, 0, 0, 0) or not DB_PATH.exists():
        return carregar_posicao_diaria(DB_PATH)
    return carregar_posicao_diaria(DB_PATH)


def carregar_tesouraria_posicao() -> dict:
    return dict(_carregar_tesouraria_posicao_cached(_sqlite_cache_key(DB_PATH)))


@st.cache_data(show_spinner=False, max_entries=4)
def _carregar_tesouraria_patrimonio_cached(cache_key: tuple[int, int, int, int]) -> dict:
    if cache_key == (0, 0, 0, 0) or not DB_PATH.exists():
        return carregar_patrimonio_e_dividas(DB_PATH)
    return carregar_patrimonio_e_dividas(DB_PATH)


def carregar_tesouraria_patrimonio() -> dict:
    return dict(_carregar_tesouraria_patrimonio_cached(_sqlite_cache_key(DB_PATH)))


@st.cache_data(show_spinner=False, max_entries=4)
def _carregar_tesouraria_bloco_mensal_cached(
    cache_key: tuple[int, int, int, int],
    mes_ano: str | None,
) -> dict:
    if cache_key == (0, 0, 0, 0) or not DB_PATH.exists():
        return carregar_bloco_mensal(DB_PATH, mes_ano=mes_ano)
    return carregar_bloco_mensal(DB_PATH, mes_ano=mes_ano)


def carregar_tesouraria_bloco_mensal(mes_ano: str | None = None) -> dict:
    return dict(_carregar_tesouraria_bloco_mensal_cached(_sqlite_cache_key(DB_PATH), mes_ano))


@st.cache_data(show_spinner=False, max_entries=4)
def _carregar_tesouraria_sync_log_cached(cache_key: tuple[int, int, int, int]) -> dict | None:
    if cache_key == (0, 0, 0, 0) or not DB_PATH.exists():
        return None
    return carregar_ultimo_sync_tesouraria(DB_PATH)


def carregar_tesouraria_sync_log() -> dict | None:
    res = _carregar_tesouraria_sync_log_cached(_sqlite_cache_key(DB_PATH))
    return dict(res) if isinstance(res, dict) else None


@st.cache_data(show_spinner=False, max_entries=4)
def _carregar_tesouraria_previsao_cached(
    cache_key: tuple[int, int, int, int],
    dias: int,
) -> dict:
    return carregar_previsao_caixa_livre(DB_PATH, dias=dias)


def carregar_tesouraria_previsao(dias: int = 14) -> dict:
    return dict(_carregar_tesouraria_previsao_cached(_sqlite_cache_key(DB_PATH), int(dias)))


def limpar_cache_tesouraria() -> None:
    _carregar_tesouraria_posicao_cached.clear()
    _carregar_tesouraria_patrimonio_cached.clear()
    _carregar_tesouraria_bloco_mensal_cached.clear()
    _carregar_tesouraria_sync_log_cached.clear()
    _carregar_tesouraria_previsao_cached.clear()


def executar_sync_tesouraria_manual(
    ultimo_sync_log: dict | None = None,
    ultimo_clique_ts=None,
) -> dict:
    return executar_sync_sob_demanda(
        db_path=DB_PATH,
        ultimo_sync_log=ultimo_sync_log,
        ultimo_clique_ts=ultimo_clique_ts,
    )


@st.cache_data(show_spinner=False, max_entries=4)
def _carregar_dre_resumo_cached(
    cache_key: tuple[int, int, int, int],
    visao: str,
) -> dict:
    return carregar_dre_resumo_mensal(DB_PATH, visao=visao)


def carregar_dre_resumo(visao: str = "GERENCIAL") -> dict:
    return dict(_carregar_dre_resumo_cached(_sqlite_cache_key(DB_PATH), visao))


@st.cache_data(show_spinner=False, max_entries=4)
def _carregar_dre_arvore_cached(
    cache_key: tuple[int, int, int, int],
    ano_mes: str,
    visao: str,
    filtro_regime: str | None,
) -> dict:
    return carregar_dre_arvore(
        DB_PATH, ano_mes=ano_mes, visao=visao, filtro_regime=filtro_regime
    )


def carregar_dre_arvore_ui(
    ano_mes: str,
    visao: str = "GERENCIAL",
    filtro_regime: str | None = None,
) -> dict:
    return dict(
        _carregar_dre_arvore_cached(
            _sqlite_cache_key(DB_PATH), ano_mes, visao, filtro_regime
        )
    )


@st.cache_data(show_spinner=False, max_entries=4)
def _carregar_dre_conciliacao_cached(
    cache_key: tuple[int, int, int, int],
    periodo: str,
) -> dict:
    return carregar_conciliacao_oficial_gerencial(DB_PATH, periodo=periodo)


def carregar_dre_conciliacao_ui(periodo: str = "YTD") -> dict:
    return dict(_carregar_dre_conciliacao_cached(_sqlite_cache_key(DB_PATH), periodo))


@st.cache_data(show_spinner=False, max_entries=4)
def _carregar_dre_cruzamento_cached(
    cache_key: tuple[int, int, int, int],
    visao: str,
    ano: int | None,
) -> dict:
    return carregar_cruzamento_dre_bi(DB_PATH, visao=visao, ano=ano)


def carregar_dre_cruzamento_ui(
    visao: str = "GERENCIAL",
    ano: int | None = None,
) -> dict:
    return dict(_carregar_dre_cruzamento_cached(_sqlite_cache_key(DB_PATH), visao, ano))


@st.cache_data(show_spinner=False, max_entries=4)
def _carregar_serie_balanco_cached(cache_key: tuple[int, int, int, int]) -> pd.DataFrame:
    return carregar_serie_patrimonial(DB_PATH)


def carregar_serie_balanco_ui() -> pd.DataFrame:
    return _carregar_serie_balanco_cached(_sqlite_cache_key(DB_PATH)).copy()


@st.cache_data(show_spinner=False, max_entries=4)
def _carregar_contas_balanco_cached(
    cache_key: tuple[int, int, int, int],
    competencia: str,
    grupo: str | None,
    nivel_max: int | None,
) -> pd.DataFrame:
    return carregar_contas_balancete(
        competencia,
        DB_PATH,
        grupo=grupo,
        nivel_max=nivel_max,
    )


def carregar_contas_balanco_ui(
    competencia: str,
    *,
    grupo: str | None = None,
    nivel_max: int | None = None,
) -> pd.DataFrame:
    return _carregar_contas_balanco_cached(
        _sqlite_cache_key(DB_PATH), competencia, grupo, nivel_max
    ).copy()


@st.cache_data(show_spinner=False, max_entries=4)
def _carregar_baseline_dre_forecast_cached(cache_key: tuple[int, int, int, int]) -> dict:
    return baseline_trimestre_dre_gerencial(DB_PATH, visao="GERENCIAL", n_meses=3)


def carregar_baseline_dre_forecast() -> dict:
    return dict(_carregar_baseline_dre_forecast_cached(_sqlite_cache_key(DB_PATH)))


def _status_icon(status: str) -> str:
    return {"OK": "✅", "INFO": "ℹ️", "ALERTA": "⚠️", "ERRO": "❌"}.get(status, "•")


def _estilizar_matriz_risco(matriz: pd.DataFrame, omissoes: pd.DataFrame, flutuacoes: pd.DataFrame, mes_ano: str):
    """Aplica destaque visual: omissões em amarelo; flutuações no mês atual em vermelho claro."""
    # Tokens da Paleta 6 + AMBER: legível no Light e no Dark.
    dark = _theme_type() == "dark"
    if dark:
        bg_saldo = CARD_DARK
        bg_omissao = hex_to_rgba(AMBER, 0.18)
        bg_flut = hex_to_rgba(DANGER, 0.24)
        fg = TEXT_DARK
    else:
        bg_saldo = MINT_SOFT
        bg_omissao = hex_to_rgba(AMBER, 0.20)
        bg_flut = hex_to_rgba(DANGER, 0.14)
        fg = TEXT

    chaves_omissao = set()
    if omissoes is not None and not omissoes.empty and "fornecedor" in omissoes.columns:
        chaves_omissao = set(omissoes["fornecedor"].astype(str).str.lower())
    chaves_flut = set()
    if flutuacoes is not None and not flutuacoes.empty and "fornecedor" in flutuacoes.columns:
        chaves_flut = set(flutuacoes["fornecedor"].astype(str).str.lower())

    def _fmt_moeda(v):
        if pd.isna(v):
            return ""
        return fmt_br(v, prefix="R$ ", precision=2)

    styler = matriz.style.format(_fmt_moeda)

    def _highlight_row(row):
        nome = str(row.name).lower() if row.name is not None else ""
        if nome == "saldo":
            return [f"font-weight: bold; background-color: {bg_saldo}; color: {fg}"] * len(row)
        if nome in chaves_omissao:
            return [f"background-color: {bg_omissao}; color: {fg}"] * len(row)
        return [""] * len(row)

    styler = styler.apply(_highlight_row, axis=1)

    if mes_ano in matriz.columns and chaves_flut:
        def _apply_mes(col):
            if col.name != mes_ano:
                return [""] * len(col)
            return [
                f"background-color: {bg_flut}; color: {fg}" if str(idx).lower() in chaves_flut else ""
                for idx in col.index
            ]

        styler = styler.apply(_apply_mes, axis=0)

    return styler


def render_bloco4_analise_risco(mes_exibir: str):
    """Bloco 4: omissões, flutuações (critérios combinados), alto risco e matriz."""
    st.markdown("---")
    st.markdown("### Bloco 4 — Variação, Risco e Recorrências")
    st.caption(
        _esc_md(
            "Cruza o mês de apuração com o histórico: omissões de recorrentes, "
            "flutuações (>30% e >R$ 2.000), alto risco e matriz temporal."
        )
    )

    df_hist = carregar_lancamentos_caixa()
    if df_hist.empty:
        st.info("Sem lançamentos históricos. Execute a conciliação para popular o Bloco 4.")
        return None

    col_ord, col_ano = st.columns(2, gap="small")
    with col_ord:
        ordem = st.radio(
            "Ordenação da matriz",
            ["Impacto financeiro", "Alfabética"],
            horizontal=True,
            key="fpna_ordem_matriz",
        )
    with col_ano:
        anos = sorted({
            int(pd.to_datetime(m, format="%m/%Y").year)
            for m in df_hist["mes_ano"].dropna().unique()
        })
        filtro_ano = st.selectbox(
            "Filtrar ano na matriz (opcional)",
            ["Todos"] + [str(a) for a in anos],
            key="fpna_ano_matriz",
        )

    ordenar = "alfabetica" if ordem == "Alfabética" else "impacto"
    ano_filtro = None if filtro_ano == "Todos" else int(filtro_ano)

    resultado = executar_analise_risco_caixa(
        df_hist, mes_exibir, ordenar_matriz=ordenar, ano_filtro=ano_filtro,
    )

    c1, c2, c3 = st.columns(3, gap="small")
    c1.metric("Omissões recorrentes", len(resultado.omissoes))
    c2.metric("Flutuações (critérios combinados)", len(resultado.flutuacoes))
    c3.metric(f"Alto risco (≥ {fmt_br(LIMITE_ALTO_RISCO, precision=0)})", len(resultado.alto_risco))

    if not resultado.omissoes.empty:
        st.error("Omissões de despesas recorrentes detectadas")
        st.dataframe(resultado.omissoes, width="stretch", hide_index=True)
    else:
        st.success("Nenhuma omissão de recorrente no mês de apuração.")

    if not resultado.flutuacoes.empty:
        st.warning(r"Flutuações críticas (|Δ%| > 30% e |ΔR\$| > R\$ 2.000)")
        st.dataframe(resultado.flutuacoes, width="stretch", hide_index=True)
    else:
        st.success("Nenhuma flutuação acima dos limiares combinados.")

    if not resultado.alto_risco.empty:
        st.error(_esc_md(f"Radar de alto risco — transações ≥ {fmt_br(LIMITE_ALTO_RISCO, precision=0)}"))
        st.dataframe(resultado.alto_risco, width="stretch", hide_index=True)
    else:
        st.success("Nenhuma transação individual acima do limiar de alto risco.")

    st.markdown("##### Matriz temporal (saídas por fornecedor/mês)")
    if resultado.matriz.empty:
        st.info("Matriz vazia para o filtro selecionado.")
    else:
        try:
            styler = _estilizar_matriz_risco(
                resultado.matriz, resultado.omissoes, resultado.flutuacoes, mes_exibir,
            )
            st.dataframe(styler, width="stretch", height=min(600, 80 + 28 * len(resultado.matriz)))
        except Exception:
            st.dataframe(resultado.matriz, width="stretch")

    return resultado


def _fmt_moeda_ax_contabil(v):
    """Formato monetário unificado do BI: -R$ 1.234,00 / R$ 1.234,00."""
    if pd.isna(v):
        return ""
    try:
        num = float(v)
    except (TypeError, ValueError):
        return ""
    return fmt_br(num, prefix="R$ ", precision=2)


def _estilizar_matriz_ax(matriz: pd.DataFrame, mes_destaque: str):
    """Formata R$ contábil e destaca a coluna do mês de apuração + linha Saldo."""
    if matriz is None or matriz.empty:
        return matriz

    dark = _theme_type() == "dark"
    if dark:
        bg_saldo = CARD_DARK
        bg_mes = MINT_SOFT_DARK
        bg_mes_saldo = hex_to_rgba(MINT, 0.22)
        fg = TEXT_DARK
    else:
        bg_saldo = MINT_SOFT
        bg_mes = hex_to_rgba(MINT, 0.28)
        bg_mes_saldo = hex_to_rgba(ACCENT, 0.26)
        fg = TEXT

    styler = matriz.style.format(_fmt_moeda_ax_contabil)

    def _highlight_row(row):
        if str(row.name) == "Saldo":
            return [f"font-weight: bold; background-color: {bg_saldo}; color: {fg}"] * len(row)
        return [""] * len(row)

    styler = styler.apply(_highlight_row, axis=1)

    if mes_destaque in matriz.columns:
        def _highlight_mes(col):
            if col.name != mes_destaque:
                return [""] * len(col)
            return [
                f"background-color: {bg_mes}; font-weight: bold; color: {fg}"
                if str(idx) != "Saldo"
                else f"background-color: {bg_mes_saldo}; font-weight: bold; color: {fg}"
                for idx in col.index
            ]

        styler = styler.apply(_highlight_mes, axis=0)

    return styler


def _estilizar_matriz_ax_qtd(matriz: pd.DataFrame, mes_destaque: str):
    """Formata contagens e destaca qtd ≥ 2 (possível cobertura de competências anteriores)."""
    if matriz is None or matriz.empty:
        return matriz

    dark = _theme_type() == "dark"
    if dark:
        bg_saldo = CARD_DARK
        bg_mes = MINT_SOFT_DARK
        bg_multi = hex_to_rgba(AMBER, 0.20)
        fg = TEXT_DARK
    else:
        bg_saldo = MINT_SOFT
        bg_mes = hex_to_rgba(MINT, 0.25)
        bg_multi = hex_to_rgba(AMBER, 0.22)
        fg = TEXT

    styler = matriz.style.format(lambda v: "" if pd.isna(v) else f"{int(v)}")

    def _highlight_row(row):
        if str(row.name) == "Saldo":
            return [f"font-weight: bold; background-color: {bg_saldo}; color: {fg}"] * len(row)
        styles = []
        for col_name, val in row.items():
            try:
                n = int(val)
            except (TypeError, ValueError):
                n = 0
            # Fundo claro + texto escuro só onde há highlight; demais células
            # ficam com estilo vazio para o tema Streamlit (dark/light) controlar a cor.
            if col_name == "Saldo":
                styles.append(f"font-weight: bold; background-color: {bg_saldo}; color: {fg}")
            elif n >= 2:
                styles.append(f"background-color: {bg_multi}; font-weight: bold; color: {fg}")
            elif col_name == mes_destaque:
                styles.append(f"background-color: {bg_mes}; color: {fg}")
            else:
                styles.append("")
        return styles

    return styler.apply(_highlight_row, axis=1)


def _resumo_ax_mes_comparativo(
    base: pd.DataFrame,
    matriz: pd.DataFrame,
    matriz_q: pd.DataFrame,
    chave: str,
    mes_exibir: str,
    mes_ant: str,
) -> tuple[float, float, int, int]:
    """
    Calcula (total_atual, total_ant, qtd_atual, qtd_ant) para Ax Tech/Mkt/3os.
    Se mes_ant estiver fora do ano filtrado na matriz (ex.: 01/2027 vs 12/2026),
    consulta o histórico completo ``base`` sem zerar o mês anterior.
    """
    total_atual = float(matriz.loc["Saldo", mes_exibir]) if (not matriz.empty and mes_exibir in matriz.columns) else 0.0
    qtd_atual = (
        int(matriz_q.loc["Saldo", mes_exibir])
        if (not matriz_q.empty and mes_exibir in matriz_q.columns)
        else 0
    )
    if not matriz.empty and mes_ant in matriz.columns:
        total_ant = float(matriz.loc["Saldo", mes_ant])
        qtd_ant = (
            int(matriz_q.loc["Saldo", mes_ant])
            if (not matriz_q.empty and mes_ant in matriz_q.columns)
            else 0
        )
        return total_atual, total_ant, qtd_atual, qtd_ant

    # Fallback cross-year (ex.: 01/2027 comparando com 12/2026 fora de ano_filtro=2027)
    grupos_ant = segregar_lancamentos_ax(base, mes_ano=mes_ant)
    df_ant_g = grupos_ant.get(chave, pd.DataFrame())
    total_ant = float(grupos_ant["totais"].get(chave, 0.0)) if "totais" in grupos_ant else 0.0
    qtd_ant = int(len(df_ant_g)) if df_ant_g is not None and not df_ant_g.empty else 0
    return total_atual, total_ant, qtd_atual, qtd_ant


def render_painel_ax_auto(df_lanc: pd.DataFrame, mes_exibir: str):
    """Painel visível Ax Tech / Mkt / 3os classificados automaticamente do extrato."""
    st.markdown("---")
    st.markdown("### Despesas Ax (auto — do extrato Conta Azul)")
    st.caption(
        "Ax Tech, Ax Mkt e Ax 3os são extraídos automaticamente pela descrição do lançamento. "
        "Não é necessário upload dessas planilhas auxiliares."
    )

    if df_lanc is None or df_lanc.empty:
        st.info("Sem lançamentos. Execute a conciliação para popular o extrato.")
        return None

    # Preferir histórico completo para classificação; filtrar mês nos totais
    df_hist = carregar_lancamentos_caixa()
    base = df_hist if not df_hist.empty else df_lanc
    grupos = segregar_lancamentos_ax(base, mes_ano=mes_exibir)
    totais = grupos["totais"]

    c1, c2, c3 = st.columns(3, gap="small")
    c1.metric("Ax Tech", fmt_br(totais["AX_TECH"], prefix="R$ ", precision=2))
    c2.metric("Ax Mkt", fmt_br(totais["AX_MKT"], prefix="R$ ", precision=2))
    c3.metric("Ax 3os", fmt_br(totais["AX_3OS"], prefix="R$ ", precision=2))

    tab_tech, tab_mkt, tab_3os = st.tabs(["Ax Tech", "Ax Mkt", "Ax 3os"])
    rotulos = {
        "AX_TECH": (tab_tech, "Ax Tech"),
        "AX_MKT": (tab_mkt, "Ax Mkt"),
        "AX_3OS": (tab_3os, "Ax 3os"),
    }
    for chave, (tab, titulo) in rotulos.items():
        with tab:
            df_g = grupos[chave]
            if df_g.empty:
                st.success(f"Nenhum lançamento classificado como {titulo} em {mes_exibir}.")
            else:
                st.caption(
                    _esc_md(
                        f"{len(df_g)} lançamento(s) em {mes_exibir} — "
                        f"subtotal {fmt_br(df_g['valor'].sum(), prefix='R$ ', precision=2)}"
                    )
                )
                st.dataframe(df_g, width="stretch", hide_index=True)

    # --- Comparativo mês a mês (estilo planilha Ax) ---
    st.markdown("#### Comparativo Ax — mês a mês")
    st.caption(
        "Pivot por fornecedor/categoria × meses (Saldo na linha e na coluna). "
        f"Coluna destacada = mês de apuração **{mes_exibir}**. "
        "A grade de **qtd. lançamentos** mostra quantas vezes o item entrou no mês "
        "(amarelo = 2+ no período — possível cobertura de competências anteriores)."
    )

    anos_disp = sorted({
        int(pd.to_datetime(m, format="%m/%Y").year)
        for m in base["mes_ano"].dropna().unique()
    }) if "mes_ano" in base.columns and not base.empty else []
    try:
        ano_default = int(pd.to_datetime(mes_exibir, format="%m/%Y").year)
    except Exception:
        ano_default = anos_disp[-1] if anos_disp else pd.Timestamp.today().year
    opcoes_ano = anos_disp if anos_disp else [ano_default]
    idx_ano = opcoes_ano.index(ano_default) if ano_default in opcoes_ano else len(opcoes_ano) - 1
    ano_filtro = st.selectbox(
        "Ano do comparativo Ax",
        opcoes_ano,
        index=idx_ano,
        key="fpna_ano_matriz_ax",
    )

    matrizes_ax = construir_matrizes_ax_comparativas(base, ano_filtro=int(ano_filtro))
    matrizes_qtd = matrizes_ax.get("_qtd") or {}
    mes_ant = mes_anterior(mes_exibir)

    tab_c_tech, tab_c_mkt, tab_c_3os = st.tabs([
        "Comparativo Tech", "Comparativo Mkt", "Comparativo 3os",
    ])
    mapa_cmp = {
        "AX_TECH": (tab_c_tech, "Ax Tech"),
        "AX_MKT": (tab_c_mkt, "Ax Mkt"),
        "AX_3OS": (tab_c_3os, "Ax 3os"),
    }
    for chave, (tab, titulo) in mapa_cmp.items():
        with tab:
            matriz = matrizes_ax.get(chave, pd.DataFrame())
            if matriz is None or matriz.empty:
                st.info(f"Sem histórico {titulo} para {ano_filtro}.")
                continue

            matriz_q = matrizes_qtd.get(chave, pd.DataFrame())
            total_atual, total_ant, qtd_atual, qtd_ant = _resumo_ax_mes_comparativo(
                base, matriz, matriz_q, chave, mes_exibir, mes_ant
            )
            delta = total_atual - total_ant
            st.caption(
                _esc_md(
                    f"{titulo} — {mes_exibir}: {_fmt_moeda_ax_contabil(total_atual)} ({qtd_atual} lanç.) "
                    f"| {mes_ant}: {_fmt_moeda_ax_contabil(total_ant)} ({qtd_ant} lanç.) "
                    f"| Δ: {_fmt_moeda_ax_contabil(delta)}"
                )
            )
            styler = _estilizar_matriz_ax(matriz, mes_exibir)
            st.dataframe(
                styler,
                width="stretch",
                height=min(520, 80 + 28 * len(matriz)),
            )

            if not matriz_q.empty:
                st.markdown("##### Qtd. lançamentos por fornecedor / mês")
                st.caption(
                    "Celulas em amarelo = 2 ou mais lançamentos do mesmo item no mês "
                    "(ex.: Google jan + Google fev pagos no mesmo mês)."
                )
                styler_q = _estilizar_matriz_ax_qtd(matriz_q, mes_exibir)
                st.dataframe(
                    styler_q,
                    width="stretch",
                    height=min(420, 80 + 28 * len(matriz_q)),
                )

    grupos["_matrizes"] = matrizes_ax
    grupos["_matrizes_qtd"] = matrizes_qtd
    return grupos


def resumo_cobertura_sqlite_caixa(meses_persistidos: list[str]) -> str:
    """Texto limpo da cobertura real de meses em caixa_lancamentos no SQLite."""
    if not meses_persistidos:
        return "Nenhum mês de caixa sincronizado no banco SQLite."
    ordenados = sorted(
        {str(m) for m in meses_persistidos if m},
        key=lambda m: pd.to_datetime(m, format="%m/%Y", errors="coerce"),
    )
    if len(ordenados) == 1:
        return f"Base consolidada no banco: **1 mês** ({ordenados[0]})."
    return f"Base consolidada no banco: **{len(ordenados)} meses** ({ordenados[0]} a {ordenados[-1]})."


def meses_protegidos_api(df_lancamentos: pd.DataFrame, meses_lote: list[str]) -> list[str]:
    """Retorna os meses de ``meses_lote`` que já possuem registros de origem CONTA_AZUL_API."""
    if df_lancamentos is None or df_lancamentos.empty or not meses_lote:
        return []
    if "origem" not in df_lancamentos.columns or "mes_ano" not in df_lancamentos.columns:
        return []
    mask_api = df_lancamentos["origem"].astype(str).str.upper() == "CONTA_AZUL_API"
    meses_api_set = set(df_lancamentos.loc[mask_api, "mes_ano"].astype(str).unique().tolist())
    return [m for m in meses_lote if m in meses_api_set]


def filtrar_meses_legado_permitidos(
    meses_lote: list[str],
    meses_api: list[str],
    permitir_sobrescrever_api: bool = False,
) -> tuple[list[str], list[str]]:
    """
    Separa (permitidos, bloqueados) para importação manual legada (.xls).
    Sem confirmação explícita, meses sincronizados via CONTA_AZUL_API são bloqueados.
    """
    if permitir_sobrescrever_api:
        return list(meses_lote), []
    api_set = set(meses_api)
    permitidos = [m for m in meses_lote if m not in api_set]
    bloqueados = [m for m in meses_lote if m in api_set]
    return permitidos, bloqueados


_RE_MES_ANO_FPNA = re.compile(r"^(0[1-9]|1[0-2])/\d{4}$")


def validar_mes_ano_fpna(mes_ano: str) -> bool:
    """Valida formato estrito MM/AAAA com mês entre 01 e 12."""
    return bool(_RE_MES_ANO_FPNA.fullmatch(str(mes_ano or "").strip()))


def chaves_widgets_passos_ac(mes_ano: str) -> dict[str, str]:
    """Gera chaves de session_state isoladas por mês para os inputs dos Passos A–C."""
    suf = str(mes_ano or "").strip()
    return {
        "saldo_inicial_receber": f"fpna_saldo_ini_{suf}",
        "valor_nf_mes": f"fpna_nf_{suf}",
        "saldo_final_real": f"fpna_saldo_fim_{suf}",
    }


def defaults_passos_ac_mes(df_conc: pd.DataFrame | None) -> dict[str, float]:
    """Extrai os valores salvos em df_conc para pré-preencher os Passos A–C do mês."""
    campos = ("saldo_inicial_receber", "valor_nf_mes", "saldo_final_real")
    if df_conc is None or df_conc.empty:
        return {c: 0.0 for c in campos}
    row = df_conc.iloc[0]
    out: dict[str, float] = {}
    for c in campos:
        raw = pd.to_numeric(row.get(c, 0.0), errors="coerce")
        val = 0.0 if pd.isna(raw) else float(raw)
        out[c] = max(0.0, val)
    return out


def pode_salvar_passos_ac(mes_ano: str, mes_exibir: str) -> tuple[bool, str]:
    """Valida formato MM/AAAA e alinhamento entre mês alvo e mês exibido antes de salvar."""
    alvo = str(mes_ano or "").strip()
    exib = str(mes_exibir or "").strip()
    if not validar_mes_ano_fpna(alvo):
        return False, f"Mês/Ano inválido ({alvo!r}). Informe no formato MM/AAAA (mês 01 a 12)."
    if alvo != exib:
        return (
            False,
            f"O mês alvo ({alvo}) diverge do mês exibido ({exib}). "
            "Selecione ou sincronize o mês exibido antes de salvar os Passos A–C.",
        )
    return True, ""


def _passos_ac_preenchidos(row: pd.Series) -> bool:
    """Retorna True se ao menos um dos 3 inputs manuais de Passos A–C foi preenchido."""
    return any(
        abs(float(row.get(c, 0.0) or 0.0)) > 0.005
        for c in ("saldo_inicial_receber", "valor_nf_mes", "saldo_final_real")
    )


_META_AUDITORIAS_ESTRUTURAIS: dict[str, tuple[str, str]] = {
    "BPV_41497": (
        "BPV · 41497",
        "Confere lançamentos na conta 41497 (Boletos/Pagamentos a Verificar) pendentes de classificação.",
    ),
    "BPV": (
        "BPV · 41497",
        "Confere lançamentos na conta 41497 (Boletos/Pagamentos a Verificar) pendentes de classificação.",
    ),
    "ESTORNOS": (
        "Estornos",
        "Valida se o grupo sintético de estornos fecha em zero no mês (entradas e saídas compensadas).",
    ),
    "IMOBILIZADO": (
        "Imobilizado",
        "Sinaliza compras de ativo imobilizado registradas no fluxo de caixa para correta segregação fora do EBITDA.",
    ),
    "TRANSFERENCIAS": (
        "Transferências",
        "Verifica se as transferências internas entre contas bancárias se anulam (soma líquida igual a zero).",
    ),
    "VARIACAO": (
        "Variação",
        "Detecta variações relevantes por conta frente ao mês anterior acima dos limiares de auditoria.",
    ),
}


def _pill_status_auditoria_cls(status: str) -> str:
    st_u = str(status or "").strip().upper()
    if st_u == "OK":
        return "ef-fc-pill is-pos"
    if st_u == "ALERTA":
        return "ef-fc-pill is-warn"
    if st_u == "ERRO":
        return "ef-fc-pill is-neg"
    return "ef-dre-badge-muted"


def _render_tip_fpna(texto: str, *, align: str = "center", down: bool = True) -> str:
    esc = html.escape(str(texto or ""), quote=True)
    classes = ["ef-tip"]
    if align == "left":
        classes.append("is-left")
    elif align == "right":
        classes.append("is-right")
    if down:
        classes.append("is-down")
    return (
        f'<span class="{" ".join(classes)}" tabindex="0">'
        f'<span class="ef-tip-btn" role="img" aria-label="{esc}">?</span>'
        f'<span class="ef-tip-box" role="tooltip">{esc}</span>'
        "</span>"
    )


def construir_cards_auditorias_estruturais_html(df_aud: pd.DataFrame) -> list[str]:
    """Cards executivos (.ef-fc-hero.is-compact) para as 5 auditorias estruturais FP&A."""
    if df_aud is None or df_aud.empty:
        return []
    ordem = {"ERRO": 0, "ALERTA": 1, "INFO": 2, "OK": 3}
    resumo = (
        df_aud.assign(_prio=df_aud["status"].map(ordem).fillna(9))
        .sort_values(["_prio", "regra"])
        .groupby("regra", as_index=False)
        .first()
        .head(5)
        .reset_index(drop=True)
    )
    total = len(resumo)
    cards_html: list[str] = []
    for idx, row in resumo.iterrows():
        regra_raw = str(row.get("regra") or "").strip().upper()
        status_raw = str(row.get("status") or "").strip().upper() or "INFO"
        titulo, tip = _META_AUDITORIAS_ESTRUTURAIS.get(
            regra_raw,
            (regra_raw.replace("_", " ").title(), "Regra automática de auditoria estrutural sobre o fluxo de caixa."),
        )
        val_raw = row.get("valor_ref")
        val_num = 0.0 if (val_raw is None or pd.isna(val_raw)) else float(val_raw)
        if status_raw == "OK" and abs(val_num) < 0.005:
            val_txt = "Sem divergência"
        else:
            val_txt = fmt_br(val_num, prefix="R$ ", precision=2)
        pill_cls = _pill_status_auditoria_cls(status_raw)
        align = "left" if idx == 0 else ("right" if idx == total - 1 else "center")
        tip_html = _render_tip_fpna(tip, align=align, down=True)
        cards_html.append(
            '<div class="ef-fc-hero is-compact">'
            f'<div class="ef-fc-hero-label">{html.escape(titulo)} {tip_html}</div>'
            f'<div class="ef-fc-hero-val">{html.escape(val_txt)}</div>'
            f'<div><span class="{pill_cls}">{html.escape(status_raw)}</span></div>'
            "</div>"
        )
    return cards_html


def construir_tabela_auditorias_estruturais_html(df_aud: pd.DataFrame) -> str:
    """Tabela HTML executiva (.ef-fc-scorecard) com cabeçalhos e valores PT-BR."""
    if df_aud is None or df_aud.empty:
        return ""
    ordem = {"ERRO": 0, "ALERTA": 1, "INFO": 2, "OK": 3}
    df_ord = df_aud.assign(_prio=df_aud["status"].map(ordem).fillna(9)).sort_values(["_prio", "regra"])
    rows_html: list[str] = []
    for _, row in df_ord.iterrows():
        regra_raw = str(row.get("regra") or "").strip().upper()
        status_raw = str(row.get("status") or "").strip().upper() or "INFO"
        titulo, _ = _META_AUDITORIAS_ESTRUTURAIS.get(
            regra_raw,
            (regra_raw.replace("_", " ").title(), ""),
        )
        detalhe = str(row.get("detalhe") or "—")
        val_raw = row.get("valor_ref")
        val_num = 0.0 if (val_raw is None or pd.isna(val_raw)) else float(val_raw)
        val_fmt = fmt_br(val_num, prefix="R$ ", precision=2)
        tr_cls = ' class="is-highlight"' if status_raw in ("ALERTA", "ERRO") else ""
        pill_cls = _pill_status_auditoria_cls(status_raw)
        val_cls = "ef-fc-warn" if status_raw == "ALERTA" else ("ef-fc-neg" if status_raw == "ERRO" else "")
        cls_attr = f" {val_cls}" if val_cls else ""
        rows_html.append(
            f"<tr{tr_cls}>"
            f'<td class="col-left">{html.escape(titulo)}</td>'
            f'<td style="text-align:center;"><span class="{pill_cls}">{html.escape(status_raw)}</span></td>'
            f'<td class="col-left">{html.escape(detalhe)}</td>'
            f'<td style="text-align:right;"><span class="ef-fc-sc-main{cls_attr}">{html.escape(val_fmt)}</span></td>'
            "</tr>"
        )
    return (
        '<div class="ef-fc-scorecard-wrap">'
        '<table class="ef-fc-scorecard">'
        "<thead><tr>"
        '<th class="col-left">Regra</th>'
        '<th style="text-align:center;">Status</th>'
        '<th class="col-left">Detalhe da Auditoria</th>'
        '<th style="text-align:right;">Valor de Referência</th>'
        "</tr></thead>"
        f'<tbody>{"".join(rows_html)}</tbody>'
        "</table>"
        "</div>"
    )


def render_aba_conciliacao_fpna():
    """Aba de Conciliação de Regime de Caixa (FP&A) — 3 sub-abas limpas sobre SQLite."""
    st.subheader("Conciliação de Regime de Caixa (FP&A)")
    st.caption(
        "Auditoria estrutural, riscos (Bloco 4), despesas Ax (Tech/Mkt/3os) e Passos A–C "
        "sobre a base consolidada no SQLite (sem depender de .xls em data/raw/)."
    )

    meses_persistidos = listar_meses_caixa()
    if not meses_persistidos:
        st.warning("Nenhum lançamento de caixa encontrado no banco SQLite.")
    else:
        st.info(resumo_cobertura_sqlite_caixa(meses_persistidos))

    opcao_novo = "Novo mês…"
    opcoes_mes = ([opcao_novo] + meses_persistidos) if meses_persistidos else [opcao_novo]
    default_idx = 1 if meses_persistidos else 0
    if st.session_state.get("fpna_ultimo_mes") in meses_persistidos:
        default_idx = opcoes_mes.index(st.session_state["fpna_ultimo_mes"])

    escolha_mes = st.selectbox(
        "Mês/Ano de apuração",
        opcoes_mes,
        index=min(default_idx, len(opcoes_mes) - 1),
        key="fpna_mes_select",
    )
    if escolha_mes == opcao_novo:
        mes_ano = st.text_input(
            "Informe o novo mês (MM/AAAA)",
            value=pd.Timestamp.today().strftime("%m/%Y"),
            key="fpna_mes_novo",
        )
    else:
        mes_ano = escolha_mes
        st.caption(f"Visualizando / auditando: **{mes_ano}**")

    mes_exibir = escolha_mes if escolha_mes != opcao_novo else st.session_state.get("fpna_ultimo_mes", mes_ano)

    df_lanc = carregar_lancamentos_caixa(mes_exibir)
    df_ant_mem = carregar_lancamentos_caixa(mes_anterior(mes_exibir)) if mes_exibir else pd.DataFrame()
    df_aud = auditar_lancamentos_persistidos(
        df_lanc, mes_exibir, df_mes_anterior=df_ant_mem if not df_ant_mem.empty else None
    )
    df_conc = carregar_conciliacao_faturamento(mes_exibir)

    tab_aud_risco, tab_ax, tab_manual = st.tabs(
        ["Auditoria & Riscos", "Despesas Ax", "Conciliação Manual A–C"]
    )

    grupos_ax = None
    resultado_b4 = None

    with tab_aud_risco:
        st.markdown(f"#### Auditorias Estruturais — {mes_exibir}")
        st.caption("Calculadas automaticamente em leitura sobre `caixa_lancamentos` no SQLite (cobertura completa dos meses sincronizados).")

        if df_aud.empty:
            st.info("Nenhum lançamento encontrado no banco para este mês.")
        else:
            cards_html = construir_cards_auditorias_estruturais_html(df_aud)
            if cards_html:
                cards_cols = st.columns(len(cards_html), gap="small")
                for col, c_html in zip(cards_cols, cards_html):
                    with col:
                        st.markdown(c_html, unsafe_allow_html=True)

            st.markdown("##### Detalhe das auditorias")
            st.markdown(construir_tabela_auditorias_estruturais_html(df_aud), unsafe_allow_html=True)

            df_var = df_aud[df_aud["regra"] == "VARIACAO"]
            if not df_var.empty and (df_var["status"] == "ALERTA").any():
                st.markdown("##### Variações acima do limiar")
                st.dataframe(df_var[df_var["status"] == "ALERTA"], width="stretch", hide_index=True)

        # --- Comparação com mês anterior ---
        st.markdown("---")
        st.markdown("#### Comparar com mês anterior")
        opcoes_cmp = [m for m in meses_persistidos if m != mes_exibir]
        mes_ant_default = mes_anterior(mes_exibir)
        if opcoes_cmp:
            idx_cmp = opcoes_cmp.index(mes_ant_default) if mes_ant_default in opcoes_cmp else 0
            mes_cmp = st.selectbox(
                "Comparar com",
                opcoes_cmp,
                index=idx_cmp,
                key="fpna_mes_comparar",
            )
            df_lanc_cmp = carregar_lancamentos_caixa(mes_cmp)
            df_ant_cmp = carregar_lancamentos_caixa(mes_anterior(mes_cmp))
            df_aud_cmp = auditar_lancamentos_persistidos(
                df_lanc_cmp, mes_cmp, df_mes_anterior=df_ant_cmp if not df_ant_cmp.empty else None
            )

            if not df_aud.empty or not df_aud_cmp.empty:
                st.markdown("##### Auditorias lado a lado")
                ordem_st = {"ERRO": 0, "ALERTA": 1, "INFO": 2, "OK": 3}

                def _resumo_status(df_a: pd.DataFrame) -> pd.DataFrame:
                    if df_a.empty:
                        return pd.DataFrame(columns=["regra", "status"])
                    return (
                        df_a.assign(_prio=df_a["status"].map(ordem_st).fillna(9))
                        .sort_values("_prio")
                        .groupby("regra", as_index=False)
                        .first()[["regra", "status"]]
                    )

                ra = _resumo_status(df_aud).rename(columns={"status": f"status_{mes_exibir}"})
                rb = _resumo_status(df_aud_cmp).rename(columns={"status": f"status_{mes_cmp}"})
                merge = ra.merge(rb, on="regra", how="outer").fillna("—")
                st.dataframe(merge, width="stretch", hide_index=True)
        else:
            st.caption("Sincronize ao menos dois meses de caixa para habilitar a comparação.")

        resultado_b4 = render_bloco4_analise_risco(mes_exibir)

    with tab_ax:
        grupos_ax = render_painel_ax_auto(df_lanc, mes_exibir)

    with tab_manual:
        st.markdown(f"#### Conciliação Manual de Recebíveis (Passos A–C) — {mes_exibir}")
        st.markdown(
            '<div class="ef-help-capsule">'
            "<b>Como preencher (Passos A–C):</b> informe os valores em reais com duas casas decimais. "
            "<b>Saldo inicial</b> = a receber no começo do mês; "
            "<b>NF do mês</b> = faturamento PF+PT; "
            "<b>Saldo final</b> = a receber real no fim (ou use a planilha de saldos abaixo). "
            "A conciliação usa os lançamentos já sincronizados no SQLite, sem sobrescrever `caixa_lancamentos`."
            "</div>",
            unsafe_allow_html=True,
        )
        mes_ano_limpo = str(mes_ano or "").strip()
        mes_exibir_limpo = str(mes_exibir or "").strip()
        chaves_ac = chaves_widgets_passos_ac(mes_ano_limpo)
        df_conc_defaults = (
            df_conc
            if mes_ano_limpo == mes_exibir_limpo
            else (
                carregar_conciliacao_faturamento(mes_ano_limpo)
                if validar_mes_ano_fpna(mes_ano_limpo)
                else pd.DataFrame()
            )
        )
        defaults_ac = defaults_passos_ac_mes(df_conc_defaults)
        for campo_ac, chave_widget in chaves_ac.items():
            if chave_widget not in st.session_state:
                st.session_state[chave_widget] = defaults_ac[campo_ac]
        c1, c2, c3 = st.columns(3, gap="small")
        saldo_inicial = c1.number_input(
            "Saldo inicial a receber (R$)",
            min_value=0.0,
            step=100.0,
            format="%.2f",
            key=chaves_ac["saldo_inicial_receber"],
            help="Valor a receber no início do mês de apuração.",
        )
        valor_nf = c2.number_input(
            "Valor da NF do mês PF+PT (R$)",
            min_value=0.0,
            step=100.0,
            format="%.2f",
            key=chaves_ac["valor_nf_mes"],
            help="Faturamento do mês (pessoa física + pessoa jurídica/tributada).",
        )
        saldo_final_manual = c3.number_input(
            "Saldo final real a receber (R$)",
            min_value=0.0,
            step=100.0,
            format="%.2f",
            key=chaves_ac["saldo_final_real"],
            help="Saldo a receber ao fim do mês. Se enviar a planilha de saldos, ela prevalece.",
        )

        upload_saldos = st.file_uploader("Planilha Saldos a Receber (opcional)", type=["xls", "xlsx"], key="fpna_saldos")
        saldo_final_real = saldo_final_manual
        if upload_saldos is not None:
            try:
                saldo_final_real = parse_saldo_receber(upload_saldos)
                st.success(_esc_md(f"Saldo Final Real extraído da planilha: {fmt_br(saldo_final_real, precision=2)}"))
            except Exception as e:
                st.error(f"Falha ao ler planilha de saldos: {e}")

        salvar_ac_ok, motivo_bloqueio_ac = pode_salvar_passos_ac(mes_ano_limpo, mes_exibir_limpo)
        if not salvar_ac_ok:
            st.warning(motivo_bloqueio_ac)

        if st.button(
            "Salvar Auditoria e Passos A–C (Base SQLite)",
            type="primary",
            key="fpna_executar",
            disabled=not salvar_ac_ok,
        ):
            if not salvar_ac_ok:
                st.error(motivo_bloqueio_ac)
            else:
                df_lanc_db = carregar_lancamentos_caixa(mes_ano_limpo)
                if df_lanc_db.empty:
                    st.error(f"Nenhum lançamento persistido no banco para {mes_ano_limpo}. Sincronize o mês via Conta Azul API antes.")
                elif saldo_inicial == 0.0 and valor_nf == 0.0 and saldo_final_real == 0.0:
                    st.warning("Preencha ao menos um dos campos (Saldo inicial, NF do mês ou Saldo final) antes de salvar os Passos A–C.")
                else:
                    with st.spinner(f"Salvando Passos A–C de {mes_ano_limpo} a partir do SQLite..."):
                        try:
                            if DB_PATH.exists():
                                backup_sqlite(DB_PATH, prefixo="fpna", manter_ultimos=10)
                            df_ant_db = carregar_lancamentos_caixa(mes_anterior(mes_ano_limpo))
                            df_aud_calc = auditar_lancamentos_persistidos(
                                df_lanc_db, mes_ano_limpo, df_mes_anterior=df_ant_db if not df_ant_db.empty else None
                            )
                            df_conc_calc = _calcular_faturamento_vs_recebimento(
                                df_lanc_db, mes_ano_limpo, saldo_inicial, valor_nf, saldo_final_real
                            )
                            ok_aud = salvar_auditorias_caixa(df_aud_calc)
                            ok_conc = salvar_conciliacao_faturamento(df_conc_calc)
                            if not (ok_aud and ok_conc):
                                st.error(f"Falha parcial ao salvar auditoria/Passos A–C de {mes_ano_limpo}.")
                            else:
                                st.session_state["fpna_ultimo_mes"] = mes_ano_limpo
                                df_conc = df_conc_calc
                                st.success(
                                    f"Auditoria e Passos A–C salvos para **{mes_ano_limpo}** diretamente da base SQLite "
                                    "(sem alterar `caixa_lancamentos`)."
                                )
                        except Exception as e:
                            st.exception(e)

        if not df_conc.empty:
            row = df_conc.iloc[0]
            if not _passos_ac_preenchidos(row):
                st.info(
                    _esc_md(
                        f"Passos A–C de **{mes_exibir}** ainda não foram preenchidos "
                        "(Saldo inicial, NF do mês e Saldo final = R$ 0,00). "
                        "Informe os valores acima para calcular Despesas Comerciais sem distorção."
                    )
                )
            else:
                st.markdown(
                    "##### Faturamento vs Recebimento (Passos A–C) "
                    + tooltip_label(
                        "",
                        "Conciliação faturamento × recebimento do mês. "
                        "A = valor a receber total; B = saldo final teórico; C = despesas comerciais.",
                    ),
                    unsafe_allow_html=True,
                )
                a, b, c = st.columns(3, gap="small")
                a.metric("A — Valor a Receber Total", fmt_br(row["valor_a_receber_total"], precision=2))
                b.metric("B — Saldo Final Teórico", fmt_br(row["saldo_final_teorico"], precision=2))
                c.metric("C — Despesas Comerciais", fmt_br(row["despesas_comerciais"], precision=2))
                st.dataframe(df_conc, width="stretch", hide_index=True)
        else:
            st.info(f"Passos A–C ainda não calculados para **{mes_exibir}** — preencha os campos acima se precisar conciliar recebíveis.")

        with st.expander("Importação manual legada (.xls em data/raw/)", expanded=False):
            st.caption(
                "Uso restrito a reprocessamento de extratos .xls antigos em `data/raw/`. "
                "Meses já sincronizados via `CONTA_AZUL_API` são protegidos contra sobrescrita por padrão."
            )
            extratos = localizar_extratos_conta_azul(PATHS["RAW"])
            if not extratos:
                st.info("Nenhum extrato legado (.xls/.xlsx) encontrado em `data/raw/`.")
            else:
                nomes = ", ".join(f"**{p.name}**" for p in extratos)
                st.caption(f"{len(extratos)} extrato(s) legado(s) em `data/raw/`: {nomes}")

            uploads = {}
            cols_up = st.columns(2, gap="small")
            for i, (rotulo, origem) in enumerate(TIPOS_UPLOAD_UI.items()):
                with cols_up[i % 2]:
                    uploads[origem] = st.file_uploader(rotulo, type=["xls", "xlsx"], key=f"fpna_{origem}")

            confirmar_api = st.checkbox(
                "Confirmar sobrescrita de meses já sincronizados via CONTA_AZUL_API (risco de perda de paridade)",
                value=False,
                key="fpna_confirmar_sobrescrita_api",
            )
            if st.button("Importar extratos legados (.xls)", key="fpna_importar_legado"):
                if not extratos:
                    st.error("Coloque o extrato Conta Azul em data/raw/ antes de importar.")
                else:
                    with st.spinner("Processando extratos legados (.xls) com trava de proteção API..."):
                        try:
                            df_lote = extrair_lote_extratos_caixa_fpna(PATHS["RAW"])
                            if df_lote is None or df_lote.empty:
                                st.error("Falha ao extrair os extratos Conta Azul (layout L/Y/AA).")
                            else:
                                ajustes = {}
                                for origem, arquivo in uploads.items():
                                    if arquivo is not None:
                                        ajustes[origem] = parse_ajuste_ax(arquivo, origem)

                                meses_lote = sorted(
                                    df_lote["mes_ano"].dropna().unique().tolist(),
                                    key=lambda m: pd.to_datetime(m, format="%m/%Y", errors="coerce"),
                                )
                                try:
                                    df_all_db = carregar_lancamentos_caixa(raise_on_error=True)
                                except Exception as err_api:
                                    st.error(
                                        "Falha ao verificar proteção `CONTA_AZUL_API` no banco. "
                                        f"Importação legada bloqueada por segurança (fail-closed): {err_api}"
                                    )
                                    df_all_db = None
                                if df_all_db is None:
                                    permitidos, bloqueados = [], []
                                else:
                                    protegidos = meses_protegidos_api(df_all_db, meses_lote)
                                    permitidos, bloqueados = filtrar_meses_legado_permitidos(
                                        meses_lote, protegidos, permitir_sobrescrever_api=confirmar_api
                                    )
                                if bloqueados:
                                    st.warning(
                                        "Meses protegidos (origem `CONTA_AZUL_API`) preservados e pulados: "
                                        + ", ".join(bloqueados)
                                        + ". Marque a confirmação explícita acima se desejar sobrescrevê-los."
                                    )
                                if df_all_db is not None and not permitidos:
                                    st.info("Nenhum mês legado permitido para importação (todos protegidos pela API).")
                                elif permitidos:
                                    if DB_PATH.exists():
                                        backup_sqlite(DB_PATH, prefixo="fpna_legado", manter_ultimos=10)
                                    meses_ok = []
                                    for m in permitidos:
                                        df_mes_lote = filtrar_lote_por_mes(df_lote, m)
                                        if df_mes_lote.empty:
                                            continue
                                        df_ant = carregar_lancamentos_caixa(mes_anterior(m))
                                        eh_selecionado = m == mes_ano
                                        resultado = executar_conciliacao_caixa(
                                            df_extrato=df_mes_lote,
                                            ajustes=ajustes if eh_selecionado else {},
                                            mes_ano=m,
                                            saldo_inicial_receber=saldo_inicial if eh_selecionado else 0.0,
                                            valor_nf_mes=valor_nf if eh_selecionado else 0.0,
                                            saldo_final_real=saldo_final_real if eh_selecionado else 0.0,
                                            df_mes_anterior=df_ant if not df_ant.empty else None,
                                        )
                                        try:
                                            ok_lanc = salvar_lancamentos_caixa(
                                                resultado.lancamentos,
                                                permitir_sobrescrever_api=confirmar_api,
                                            )
                                        except ProtecaoApiError as err_prot:
                                            st.error(f"Importação legada abortada (proteção transacional API): {err_prot}")
                                            break
                                        ok_aud = salvar_auditorias_caixa(resultado.auditorias)
                                        if eh_selecionado:
                                            ok_conc = salvar_conciliacao_faturamento(resultado.conciliacao)
                                            if not (ok_lanc and ok_aud and ok_conc):
                                                st.error(f"Falha parcial ao salvar importação legada de {m}.")
                                                break
                                        elif not (ok_lanc and ok_aud):
                                            st.error(f"Falha parcial ao importar histórico legado de {m}.")
                                            break
                                        meses_ok.append(m)
                                    if meses_ok:
                                        st.success(f"Importação legada concluída para: {', '.join(meses_ok)}.")
                        except Exception as e:
                            st.exception(e)

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        sheets_escritas = 0
        if not df_lanc.empty:
            df_lanc.to_excel(writer, index=False, sheet_name="Lancamentos")
            sheets_escritas += 1
        if not df_aud.empty:
            df_aud.to_excel(writer, index=False, sheet_name="Auditorias")
            sheets_escritas += 1
        if not df_conc.empty:
            df_conc.to_excel(writer, index=False, sheet_name="Conciliacao")
            sheets_escritas += 1
        if grupos_ax is not None:
            mapa_abas = {"AX_TECH": "Ax_Tech", "AX_MKT": "Ax_Mkt", "AX_3OS": "Ax_3os"}
            for chave, nome_aba in mapa_abas.items():
                gdf = grupos_ax.get(chave)
                if gdf is not None and not gdf.empty:
                    gdf.to_excel(writer, index=False, sheet_name=nome_aba)
                    sheets_escritas += 1
            matrizes = grupos_ax.get("_matrizes") or {}
            mapa_matriz = {
                "AX_TECH": "Ax_Tech_Matriz",
                "AX_MKT": "Ax_Mkt_Matriz",
                "AX_3OS": "Ax_3os_Matriz",
            }
            for chave, nome_aba in mapa_matriz.items():
                mdf = matrizes.get(chave)
                if mdf is not None and not mdf.empty:
                    mdf.to_excel(writer, sheet_name=nome_aba)
                    sheets_escritas += 1
            matrizes_qtd = grupos_ax.get("_matrizes_qtd") or matrizes.get("_qtd") or {}
            mapa_qtd = {
                "AX_TECH": "Ax_Tech_Qtd",
                "AX_MKT": "Ax_Mkt_Qtd",
                "AX_3OS": "Ax_3os_Qtd",
            }
            for chave, nome_aba in mapa_qtd.items():
                qdf = matrizes_qtd.get(chave)
                if qdf is not None and not qdf.empty:
                    qdf.to_excel(writer, sheet_name=nome_aba)
                    sheets_escritas += 1
        if resultado_b4 is not None:
            if not resultado_b4.omissoes.empty:
                resultado_b4.omissoes.to_excel(writer, index=False, sheet_name="Omicoes")
                sheets_escritas += 1
            if not resultado_b4.flutuacoes.empty:
                resultado_b4.flutuacoes.to_excel(writer, index=False, sheet_name="Flutuacoes")
                sheets_escritas += 1
            if not resultado_b4.alto_risco.empty:
                resultado_b4.alto_risco.to_excel(writer, index=False, sheet_name="AltoRisco")
                sheets_escritas += 1
            if not resultado_b4.matriz.empty:
                resultado_b4.matriz.to_excel(writer, sheet_name="Matriz")
                sheets_escritas += 1
        if sheets_escritas == 0:
            pd.DataFrame([{
                "mes_ano": mes_exibir,
                "mensagem": "Sem dados para exportar neste período.",
            }]).to_excel(writer, index=False, sheet_name="Resumo")
    st.download_button(
        "Baixar pacote de auditoria (Excel)",
        data=buffer.getvalue(),
        file_name=f"conciliacao_caixa_{mes_exibir.replace('/', '-')}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key="fpna_download",
    )


def fmt_br(val, prefix="R$ ", precision=0):
    if pd.isna(val) or val is None: return ""
    num = float(val)
    neg = num < -1e-9
    v = f"{abs(num):,.{precision}f}".replace(',', 'X').replace('.', ',').replace('X', '.')
    return f"-{prefix}{v}" if neg else f"{prefix}{v}"

def calcular_variacao(atual, anterior):
    if anterior == 0 or pd.isna(anterior): return "+0,0%"
    var = (atual / anterior - 1) * 100
    sinal = "+" if var > 0 else ""
    return f"{sinal}{var:,.1f}%".replace('.', ',')

def proteger_eixo_x(fig, df_coluna):
    min_v, max_v = df_coluna.min(), df_coluna.max()
    limite_inf = min_v * 1.45 if min_v < 0 else 0
    limite_sup = max_v * 1.45 if max_v > 0 else 0
    if limite_inf == 0 and limite_sup == 0: limite_sup = 1
    fig.update_xaxes(range=[limite_inf, limite_sup])
    return fig

# --- MOTOR DE GRÁFICOS WEB ---
def construir_serie_vdu(df_historico):
    """Série Venda/DU por Data Fim (para fig1 + filtro de janela na UI)."""
    if df_historico is None or df_historico.empty:
        return pd.DataFrame(columns=["Data Fim", "Venda Total", "Qtde Dias Uteis", "Data Fim DT", "Venda/DU"])
    df_grp_vdu = (
        df_historico.groupby("Data Fim")
        .agg({"Venda Total": "sum", "Qtde Dias Uteis": "max", "Data Fim DT": "first"})
        .reset_index()
        .sort_values("Data Fim DT")
    )
    df_grp_vdu["Venda/DU"] = df_grp_vdu["Venda Total"] / df_grp_vdu["Qtde Dias Uteis"].replace(0, pd.NA)
    return df_grp_vdu


def construir_graficos_tela(df_historico, df_atual, df_anterior, periodo_selecionado, periodo_anterior, loja_selecionada):
    figs = {}
    if not periodo_anterior or df_anterior.empty:
        return figs

    df_comp = pd.merge(df_atual, df_anterior, on="Nome da Loja", how="outer", suffixes=("_AT", "_ANT")).fillna(0)

    if loja_selecionada == "Toda a Rede":
        df_comp_charts = df_comp[~df_comp["Nome da Loja"].isin(LOJAS_OCULTAS_GRAFICOS)].copy()
    else:
        df_comp_charts = df_comp.copy()

    vdu_ant = (
        df_comp["Venda Total_ANT"].sum() / df_anterior["Qtde Dias Uteis"].max()
        if df_anterior["Qtde Dias Uteis"].max() > 0
        else 0
    )
    vdu_at = (
        df_comp["Venda Total_AT"].sum() / df_atual["Qtde Dias Uteis"].max()
        if df_atual["Qtde Dias Uteis"].max() > 0
        else 0
    )
    var_vdu = calcular_variacao(vdu_at, vdu_ant)

    venda_ant, desc_ant = df_comp["Venda Total_ANT"].sum(), df_comp["Desconto Total_ANT"].sum()
    p_ant = (desc_ant / (venda_ant + desc_ant)) * 100 if (venda_ant + desc_ant) > 0 else 0
    venda_at, desc_at = df_comp["Venda Total_AT"].sum(), df_comp["Desconto Total_AT"].sum()
    p_at = (desc_at / (venda_at + desc_at)) * 100 if (venda_at + desc_at) > 0 else 0
    var_desc = calcular_variacao(p_at, p_ant)

    margem_ant, margem_at = df_comp["Margem Bruta Total_ANT"].sum(), df_comp["Margem Bruta Total_AT"].sum()
    var_margem = calcular_variacao(margem_at, margem_ant)

    cmv_ant, cmv_at = df_comp["CMV Total_ANT"].sum(), df_comp["CMV Total_AT"].sum()
    mk_ant = venda_ant / cmv_ant if cmv_ant > 0 else 0
    mk_at = venda_at / cmv_at if cmv_at > 0 else 0
    var_mk = calcular_variacao(mk_at, mk_ant)

    # fig1 é montado na UI com filtro de janela; mantemos placeholder + série em construir_serie_vdu
    df_grp_vdu = construir_serie_vdu(df_historico)
    fig1 = px.line(
        df_grp_vdu,
        x="Data Fim",
        y="Venda/DU",
        markers=True,
        text=df_grp_vdu["Venda/DU"].apply(lambda x: fmt_br(x)),
        title=f"1. Venda/DU · Δ {var_vdu}",
    )
    fig1.update_traces(textposition="top center", cliponaxis=False)
    estilo_linha_stenix(fig1)
    fig1.update_layout(xaxis_title="", yaxis_title="")
    figs["fig1"] = fig1
    figs["_df_vdu"] = df_grp_vdu
    figs["_var_vdu"] = var_vdu

    cores_periodo = mapa_cores_periodo(periodo_anterior, periodo_selecionado)
    cores_status = mapa_cores_status()

    df_c2 = pd.DataFrame(
        {
            "Métrica": ["Venda Total", "Venda Total", "Desconto Total", "Desconto Total"],
            "Período": [periodo_anterior, periodo_selecionado, periodo_anterior, periodo_selecionado],
            "Valor": [
                df_comp["Venda Total_ANT"].sum(),
                df_comp["Venda Total_AT"].sum(),
                df_comp["Desconto Total_ANT"].sum(),
                df_comp["Desconto Total_AT"].sum(),
            ],
        }
    )
    fig2 = px.bar(
        df_c2, x="Métrica", y="Valor", color="Período", barmode="group",
        color_discrete_map=cores_periodo,
        text=df_c2["Valor"].apply(lambda x: fmt_br(x)), title="2. Vendas e descontos",
    )
    fig2.update_traces(textposition="outside", cliponaxis=False)
    fig2.update_layout(xaxis_title="", yaxis_title="")
    figs["fig2"] = fig2

    df_c3 = pd.DataFrame({"Período": [periodo_anterior, periodo_selecionado], "%": [p_ant, p_at]})
    fig3 = px.bar(
        df_c3, x="Período", y="%", color="Período",
        color_discrete_map=cores_periodo,
        text=df_c3["%"].apply(lambda x: fmt_br(x, "", 1) + "%"),
        title=f"3. % Desconto · Δ {var_desc}",
    )
    fig3.update_traces(textposition="outside", cliponaxis=False)
    fig3.update_layout(showlegend=False, xaxis_title="", yaxis_title="")
    figs["fig3"] = fig3

    df_comp_charts["% Desc_ANT"] = (
        df_comp_charts["Desconto Total_ANT"]
        / (df_comp_charts["Venda Total_ANT"] + df_comp_charts["Desconto Total_ANT"])
    ) * 100
    df_comp_charts["% Desc_AT"] = (
        df_comp_charts["Desconto Total_AT"]
        / (df_comp_charts["Venda Total_AT"] + df_comp_charts["Desconto Total_AT"])
    ) * 100
    df_c4 = pd.melt(
        df_comp_charts, id_vars=["Nome da Loja"], value_vars=["% Desc_ANT", "% Desc_AT"],
        var_name="Período", value_name="%",
    ).fillna(0)
    df_c4["Período"] = df_c4["Período"].map({"% Desc_ANT": periodo_anterior, "% Desc_AT": periodo_selecionado})
    fig4 = px.bar(
        df_c4, x="Nome da Loja", y="%", color="Período", barmode="group",
        color_discrete_map=cores_periodo,
        text=df_c4["%"].apply(lambda x: fmt_br(x, "", 0) + "%"), title="4. % Desconto por loja",
    )
    fig4.update_traces(textposition="outside", cliponaxis=False)
    fig4.update_layout(xaxis_title="", yaxis_title="")
    figs["fig4"] = fig4

    df_comp_charts["Dif_Venda"] = df_comp_charts["Venda Total_AT"] - df_comp_charts["Venda Total_ANT"]
    df_c5 = df_comp_charts.sort_values("Dif_Venda")
    df_c5["Status"] = df_c5["Dif_Venda"].apply(lambda x: "Queda" if x < 0 else "Crescimento")
    fig5 = px.bar(
        df_c5, y="Nome da Loja", x="Dif_Venda", orientation="h", color="Status",
        color_discrete_map=cores_status,
        text=df_c5["Dif_Venda"].apply(lambda x: fmt_br(x)), title="5. Ranking Δ vendas",
    )
    fig5.update_traces(textposition="outside", cliponaxis=False)
    fig5 = proteger_eixo_x(fig5, df_c5["Dif_Venda"])
    fig5.update_layout(xaxis_title="", yaxis_title="", margin=dict(l=20, r=120, t=56, b=88))
    figs["fig5"] = fig5

    df_c6 = pd.DataFrame({"Período": [periodo_anterior, periodo_selecionado], "Margem": [margem_ant, margem_at]})
    fig6 = px.bar(
        df_c6, x="Período", y="Margem", color="Período",
        color_discrete_map=cores_periodo,
        text=df_c6["Margem"].apply(lambda x: fmt_br(x)),
        title=f"6. Margem total · Δ {var_margem}",
    )
    fig6.update_traces(textposition="outside", cliponaxis=False)
    fig6.update_layout(showlegend=False, xaxis_title="", yaxis_title="")
    figs["fig6"] = fig6

    df_c7 = pd.melt(
        df_comp_charts, id_vars=["Nome da Loja"],
        value_vars=["Margem Bruta Total_ANT", "Margem Bruta Total_AT"],
        var_name="Período", value_name="Margem",
    ).fillna(0)
    df_c7["Período"] = df_c7["Período"].map(
        {"Margem Bruta Total_ANT": periodo_anterior, "Margem Bruta Total_AT": periodo_selecionado}
    )
    fig7 = px.bar(
        df_c7, x="Nome da Loja", y="Margem", color="Período", barmode="group",
        color_discrete_map=cores_periodo,
        text=df_c7["Margem"].apply(lambda x: fmt_br(x)), title="7. Margem por loja",
    )
    fig7.update_traces(textposition="outside", cliponaxis=False)
    fig7.update_layout(xaxis_title="", yaxis_title="")
    figs["fig7"] = fig7

    df_comp_charts["Dif_Margem"] = df_comp_charts["Margem Bruta Total_AT"] - df_comp_charts["Margem Bruta Total_ANT"]
    df_c8 = df_comp_charts.sort_values("Dif_Margem")
    total_dif = df_c8["Dif_Margem"].sum()
    df_c8 = pd.concat(
        [df_c8, pd.DataFrame([{"Nome da Loja": "TOTAL SELEÇÃO", "Dif_Margem": total_dif}])],
        ignore_index=True,
    )
    df_c8["Status"] = df_c8["Dif_Margem"].apply(lambda x: "Queda" if x < 0 else "Crescimento")
    fig8 = px.bar(
        df_c8, y="Nome da Loja", x="Dif_Margem", orientation="h", color="Status",
        color_discrete_map=cores_status,
        text=df_c8["Dif_Margem"].apply(lambda x: fmt_br(x)), title="8. Ranking Δ margem",
    )
    fig8.update_traces(textposition="outside", cliponaxis=False)
    fig8 = proteger_eixo_x(fig8, df_c8["Dif_Margem"])
    fig8.update_layout(xaxis_title="", yaxis_title="", margin=dict(l=20, r=120, t=56, b=88))
    figs["fig8"] = fig8

    df_c9 = pd.DataFrame({"Período": [periodo_anterior, periodo_selecionado], "Markup": [mk_ant, mk_at]})
    fig9 = px.line(
        df_c9, x="Período", y="Markup", markers=True,
        text=df_c9["Markup"].apply(lambda x: fmt_br(x, "", 2)),
        title=f"9. Markup total · Δ {var_mk}",
    )
    fig9.update_traces(textposition="top center", cliponaxis=False)
    estilo_linha_stenix(fig9)
    mk_max = max(float(mk_ant or 0.0), float(mk_at or 0.0), 1.0)
    fig9.update_xaxes(range=[-0.28, 1.28])
    fig9.update_yaxes(range=[0.0, mk_max * 1.22])
    fig9.update_layout(xaxis_title="", yaxis_title="", margin=dict(l=48, r=48, t=56, b=40))
    figs["fig9"] = fig9

    df_c10 = pd.melt(
        df_comp_charts, id_vars=["Nome da Loja"],
        value_vars=["Markup Total_ANT", "Markup Total_AT"],
        var_name="Período", value_name="Markup",
    ).fillna(0)
    df_c10["Período"] = df_c10["Período"].map(
        {"Markup Total_ANT": periodo_anterior, "Markup Total_AT": periodo_selecionado}
    )
    fig10 = px.bar(
        df_c10, x="Nome da Loja", y="Markup", color="Período", barmode="group",
        color_discrete_map=cores_periodo,
        text=df_c10["Markup"].apply(lambda x: fmt_br(x, "", 1)), title="10. Markup por loja",
    )
    fig10.update_traces(textposition="outside", cliponaxis=False)
    fig10.update_layout(xaxis_title="", yaxis_title="")
    figs["fig10"] = fig10

    df_comp_charts["Dif_MK"] = df_comp_charts["Markup Total_AT"] - df_comp_charts["Markup Total_ANT"]
    df_c11 = df_comp_charts.sort_values("Dif_MK")
    df_c11["Status"] = df_c11["Dif_MK"].apply(lambda x: "Queda" if x < 0 else "Crescimento")
    fig11 = px.bar(
        df_c11, y="Nome da Loja", x="Dif_MK", orientation="h", color="Status",
        color_discrete_map=cores_status,
        text=df_c11["Dif_MK"].apply(lambda x: fmt_br(x, "", 2)), title="11. Ranking Δ markup",
    )
    fig11.update_traces(textposition="outside", cliponaxis=False)
    fig11 = proteger_eixo_x(fig11, df_c11["Dif_MK"])
    fig11.update_layout(xaxis_title="", yaxis_title="", margin=dict(l=20, r=120, t=56, b=88))
    figs["fig11"] = fig11

    return figs


# --- O MOTOR DE E-MAIL (HTML PURO) ---
def _fig_para_png(fig, width=1000, height=520) -> bytes:
    """Exporta figura Plotly para PNG (Kaleido)."""
    aplicar_tema_plotly(fig)
    return fig.to_image(format="png", width=width, height=height, scale=2, engine="kaleido")


def _montar_graficos_bi_email(df_historico, df_mes, df_anterior, periodo_selecionado, periodo_anterior, loja_selecionada):
    """
    Gera PNGs dos figs 1–11 + trecho HTML com cid.
    Omite o bloco inteiro quando nenhum gráfico pode ser exportado (sem spam de erros).
    Retorna (html_bloco, lista[(cid, png_bytes)], n_ok).
    """
    if df_historico is None or getattr(df_historico, "empty", True):
        return ("", [], 0)
    if not periodo_anterior or df_anterior is None or getattr(df_anterior, "empty", True):
        return ("", [], 0)

    figs = construir_graficos_tela(
        df_historico, df_mes, df_anterior, periodo_selecionado, periodo_anterior, loja_selecionada
    )
    if not figs:
        return ("", [], 0)

    itens_html = []
    imagens = []
    n_ok = 0
    for i in range(1, 12):
        fig = figs.get(f"fig{i}")
        if fig is None:
            continue
        cid_ref = f"chart_fig{i}@bi.farmaciaeficacia.com.br"
        try:
            png = _fig_para_png(fig)
            imagens.append((cid_ref, png))
            titulo = getattr(getattr(fig.layout, "title", None), "text", None) or f"Gráfico {i}"
            titulo_safe = html.escape(str(titulo))
            itens_html.append(
                f"<div style='page-break-inside:avoid;margin-bottom:16px;'>"
                f"<p style='margin:8px 0 4px 0;font-weight:600;color:{FOREST};font-size:14px;'>{titulo_safe}</p>"
                f"<img src='cid:{cid_ref}' alt='Gráfico {i}' "
                f"style='width:100%;max-width:760px;height:auto;border:1px solid {BORDER};border-radius:8px;' />"
                f"</div>"
            )
            n_ok += 1
        except Exception as exc:
            if n_ok == 0 and (not kaleido_disponivel() or "kaleido" in str(exc).lower()):
                break
            continue

    if n_ok == 0 and matplotlib_disponivel():
        for cid, titulo, png in gerar_graficos_operacionais_email(
            df_historico,
            df_mes,
            df_anterior,
            periodo_selecionado,
            periodo_anterior,
            loja_selecionada,
        ):
            cid_ref = f"{cid}@bi.farmaciaeficacia.com.br"
            imagens.append((cid_ref, png))
            titulo_safe = html.escape(str(titulo))
            itens_html.append(
                f"<div style='page-break-inside:avoid;margin-bottom:16px;'>"
                f"<p style='margin:8px 0 4px 0;font-weight:600;color:{FOREST};font-size:14px;'>{titulo_safe}</p>"
                f"<img src='cid:{cid_ref}' alt='{titulo_safe}' "
                f"style='width:100%;max-width:760px;height:auto;border:1px solid {BORDER};border-radius:8px;' />"
                f"</div>"
            )
            n_ok += 1

    if n_ok == 0:
        return ("", [], 0)

    cabecalho = (
        f'<h3 style="color:{FOREST};font-size:16px;margin:24px 0 8px 0;'
        f'border-bottom:2px solid {FOREST};padding-bottom:4px;page-break-after:avoid;">Gráficos BI</h3>'
    )
    primeiro_bloco = f"<div style='page-break-inside:avoid;'>\n{cabecalho}\n{itens_html[0]}\n</div>"
    html_bloco = "\n".join([primeiro_bloco, *itens_html[1:]])
    return html_bloco, imagens, n_ok


def enviar_email_executivo_html(
    df_mes,
    df_anterior,
    periodo_selecionado,
    periodo_anterior,
    loja_selecionada,
    df_historico=None,
    confirmado: bool = False,
):
    if not confirmado:
        return False, "Envio bloqueado: confirme o disparo na barra lateral antes de enviar."

    remetente = os.getenv("EMAIL_REMETENTE")
    senha = os.getenv("EMAIL_SENHA")
    destino = os.getenv("EMAIL_DESTINO_FIXO")

    if not remetente or not senha or not destino:
        return False, "Credenciais ausentes no .env!"

    try:
        dt_inicial = df_mes["Data inicial"].iloc[0] if not df_mes.empty else "N/A"
        dt_final = df_mes["Data Fim"].iloc[0] if not df_mes.empty else periodo_selecionado

        anexo_excel = gerar_excel_fechamento_bytes(
            df_mes,
            df_anterior,
            loja_selecionada=str(loja_selecionada),
            periodo_selecionado=str(periodo_selecionado),
            periodo_anterior=str(periodo_anterior or ""),
        )

        graficos_html, imagens_png, n_charts = _montar_graficos_bi_email(
            df_historico,
            df_mes,
            df_anterior,
            periodo_selecionado,
            periodo_anterior,
            loja_selecionada,
        )

        try:
            df_caixa_email = carregar_dados_caixa()
            caixa_erro_email = ""
        except Exception as err_cx_email:
            df_caixa_email = None
            caixa_erro_email = str(err_cx_email)

        corpo_html = montar_corpo_email_executivo(
            df_mes,
            df_anterior,
            str(periodo_selecionado),
            str(periodo_anterior or ""),
            str(loja_selecionada),
            graficos_html=graficos_html,
            app_url=os.getenv("APP_PUBLIC_URL", "https://bi.farmaciaeficacia.com.br"),
            df_caixa=df_caixa_email,
            caixa_erro=caixa_erro_email,
        )

        msg = EmailMessage()
        msg["Subject"] = f"📊 Fechamento Executivo [{loja_selecionada}] - {dt_inicial} a {dt_final}"
        msg["From"] = remetente
        msg["To"] = destino

        msg.add_alternative(corpo_html, subtype="html")
        html_part = msg.get_payload()[-1]
        for cid_ref, png in imagens_png:
            fname = f"{cid_ref.split('@')[0]}.png"
            cid_hdr = cid_ref if cid_ref.startswith("<") else f"<{cid_ref}>"
            html_part.add_related(
                png,
                maintype="image",
                subtype="png",
                cid=cid_hdr,
                filename=fname,
                disposition="inline",
            )

        msg.add_attachment(
            anexo_excel,
            maintype="application",
            subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=f'Fechamento_{str(dt_final).replace("/", "-")}.xlsx',
        )

        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
            smtp.login(remetente, senha)
            smtp.send_message(msg)

        if n_charts:
            return True, f"Report enviado (Excel formatado + HTML + {n_charts} gráficos BI)!"
        return True, "Report enviado (Excel formatado + HTML). Gráficos BI omitidos (nenhum motor de imagem disponível)."
    except Exception as e:
        return False, f"Falha no e-mail: {str(e)}"


# === EXECUÇÃO DA INTERFACE PRINCIPAL ===
try:
    df_geral = carregar_dados()
except Exception as err_dados:
    st.error(f"Falha temporária ao carregar base operacional (SQLite): {err_dados}")
    df_geral = pd.DataFrame()

try:
    df_caixa_global = carregar_dados_caixa()
except Exception as err_caixa:
    st.warning(f"Falha temporária ao carregar Fluxo de Caixa (SQLite): {err_caixa}")
    df_caixa_global = pd.DataFrame()

with st.sidebar:
    pagina = render_sidebar_nav()
    st.markdown("---")

# Sobe ao topo logo após a troca de aba (antes do conteúdo pesado)
maybe_scroll_to_top(pagina)

pagina_label = PAGINA_TITULOS.get(pagina, pagina)

if df_geral.empty:
    st.warning("Sem dados operacionais (FCERTA) sincronizados no banco. Verifique o status do sync automático.")
    render_context_bar(pagina_label, "—", "—")
    if pagina == "tesouraria":
        try:
            render_tesouraria(
                carregar_tesouraria_posicao(),
                carregar_tesouraria_patrimonio(),
                carregar_tesouraria_sync_log(),
                carregar_tesouraria_bloco_mensal,
                carregar_previsao_fn=carregar_tesouraria_previsao,
                executar_sync_fn=executar_sync_tesouraria_manual,
                limpar_cache_fn=limpar_cache_tesouraria,
            )
        except Exception as err_tes:
            render_tesouraria(None, None, None, carregar_tesouraria_bloco_mensal, erro_carga=str(err_tes))
    elif pagina == "dre":
        try:
            try:
                _serie_bal = carregar_serie_balanco_ui()
            except Exception:
                _serie_bal = pd.DataFrame()
            render_dre(
                carregar_dre_resumo("GERENCIAL"),
                carregar_dre_resumo("OFICIAL"),
                carregar_dre_arvore_ui,
                carregar_dre_conciliacao_ui,
                carregar_dre_cruzamento_ui,
                serie_balanco_df=_serie_bal,
                carregar_contas_balanco_fn=carregar_contas_balanco_ui,
            )
        except Exception as err_dre:
            render_dre(
                None,
                None,
                carregar_dre_arvore_ui,
                carregar_dre_conciliacao_ui,
                carregar_dre_cruzamento_ui,
                erro_carga=str(err_dre),
            )
    elif pagina in ("fpna", "caixa"):
        if pagina == "caixa":
            render_caixa(df_caixa_global, fmt_br)
        else:
            render_fpna(render_aba_conciliacao_fpna)
    else:
        st.info("Com a base FCERTA vazia, use **Tesouraria & Gestores**, **Conciliação FP&A** ou **Fluxo de Caixa** no menu.")
        render_fpna(render_aba_conciliacao_fpna)
else:
    if pagina == "hub":
        filtros = render_hub_header_bar(df_geral)
    else:
        filtros = render_topbar_filters(
            df_geral,
            pagina_label=pagina_label,
            exibir_topbar=(pagina not in ("caixa", "fpna", "tesouraria", "dre")),
            compacto=(pagina in ("operacional", "forecast")),
            pagina_key=pagina,
        )

    with st.sidebar:
        render_sidebar_resumo(
            filtros,
            fmt_br,
            enviar_email_executivo_html,
            destino_preview=os.getenv("EMAIL_DESTINO_FIXO") or "",
            pagina_atual=pagina,
        )

    loja_selecionada = filtros["loja_selecionada"]
    periodo_selecionado = filtros["periodo_selecionado"]
    periodo_anterior = filtros["periodo_anterior"]
    dt_base = filtros["dt_base"]
    df_historico = filtros["df_historico"]
    df_atual = filtros["df_atual"]
    df_ant = filtros["df_ant"]

    if pagina == "hub":
        try:
            tes_pos_hub = carregar_tesouraria_posicao()
        except Exception:
            tes_pos_hub = None
        try:
            tes_bloco_hub = carregar_tesouraria_bloco_mensal()
        except Exception:
            tes_bloco_hub = None
        try:
            tes_pat_hub = carregar_tesouraria_patrimonio()
        except Exception:
            tes_pat_hub = None
        try:
            dre_resumo_hub = carregar_dre_resumo("GERENCIAL")
        except Exception:
            dre_resumo_hub = None
        render_hub(
            df_atual,
            df_ant,
            df_historico,
            df_caixa_global,
            periodo_selecionado,
            periodo_anterior,
            loja_selecionada,
            fmt_br,
            calcular_variacao,
            tesouraria_posicao=tes_pos_hub,
            tesouraria_bloco_mensal=tes_bloco_hub,
            tesouraria_patrimonio=tes_pat_hub,
            dre_resumo=dre_resumo_hub,
            header_ja_renderizado=True,
        )
    elif pagina == "tesouraria":
        try:
            render_tesouraria(
                carregar_tesouraria_posicao(),
                carregar_tesouraria_patrimonio(),
                carregar_tesouraria_sync_log(),
                carregar_tesouraria_bloco_mensal,
                carregar_previsao_fn=carregar_tesouraria_previsao,
                executar_sync_fn=executar_sync_tesouraria_manual,
                limpar_cache_fn=limpar_cache_tesouraria,
            )
        except Exception as err_tes:
            render_tesouraria(None, None, None, carregar_tesouraria_bloco_mensal, erro_carga=str(err_tes))
    elif pagina == "dre":
        try:
            try:
                _serie_bal = carregar_serie_balanco_ui()
            except Exception:
                _serie_bal = pd.DataFrame()
            render_dre(
                carregar_dre_resumo("GERENCIAL"),
                carregar_dre_resumo("OFICIAL"),
                carregar_dre_arvore_ui,
                carregar_dre_conciliacao_ui,
                carregar_dre_cruzamento_ui,
                serie_balanco_df=_serie_bal,
                carregar_contas_balanco_fn=carregar_contas_balanco_ui,
            )
        except Exception as err_dre:
            render_dre(
                None,
                None,
                carregar_dre_arvore_ui,
                carregar_dre_conciliacao_ui,
                carregar_dre_cruzamento_ui,
                erro_carga=str(err_dre),
            )
    elif pagina == "operacional":
        figs = construir_graficos_tela(
            df_historico, df_atual, df_ant, periodo_selecionado, periodo_anterior, loja_selecionada
        )
        render_operacional(
            df_atual,
            df_ant,
            figs,
            fmt_br,
            periodo_selecionado=periodo_selecionado,
            periodo_anterior=periodo_anterior,
            calcular_variacao_fn=calcular_variacao,
        )
    elif pagina == "caixa":
        render_caixa(df_caixa_global, fmt_br, calcular_variacao_fn=calcular_variacao)
    elif pagina == "fpna":
        render_fpna(render_aba_conciliacao_fpna)
    elif pagina == "forecast":
        try:
            baseline_dre_fc = carregar_baseline_dre_forecast()
        except Exception:
            baseline_dre_fc = None
        render_forecast(
            df_historico,
            df_atual,
            periodo_selecionado,
            dt_base,
            fmt_br,
            df_ant=df_ant,
            periodo_anterior=periodo_anterior,
            df_caixa=df_caixa_global,
            calcular_variacao_fn=calcular_variacao,
            loja_selecionada=loja_selecionada,
            baseline_dre=baseline_dre_fc,
        )

