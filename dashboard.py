import streamlit as st
import pandas as pd
import html
import importlib
import sqlite3
import sys
from pathlib import Path
import io
import os
import plotly.express as px
from dateutil.relativedelta import relativedelta
from dotenv import load_dotenv

import smtplib
from email.message import EmailMessage


def _sincronizar_modulos_pos_deploy() -> bool:
    """Invalida sys.modules de src/ui uma unica vez quando arquivos mudam em disco (hot-deploy sob runOnSave)."""
    runtime = getattr(st, "runtime", None)
    if runtime is None or not getattr(runtime, "exists", lambda: False)():
        return False
    base_dir = Path(__file__).resolve().parent
    assinatura: list[tuple[str, int, int]] = []
    for sub in ("src", "ui"):
        pasta = base_dir / sub
        if not pasta.exists():
            continue
        for py in sorted(pasta.rglob("*.py")):
            try:
                st_info = py.stat()
            except OSError:
                continue
            assinatura.append((py.relative_to(base_dir).as_posix(), st_info.st_mtime_ns, st_info.st_size))
    sig_tuple = tuple(assinatura)
    if getattr(sys, "_ef_code_sig", None) == sig_tuple:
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
from src.conciliador_caixa import executar_conciliacao_caixa, mes_anterior
from src.analise_risco_caixa import (
    executar_analise_risco_caixa,
    segregar_lancamentos_ax,
    construir_matrizes_ax_comparativas,
)
from src.database import (
    salvar_lancamentos_caixa,
    salvar_auditorias_caixa,
    salvar_conciliacao_faturamento,
    carregar_lancamentos_caixa,
    carregar_auditorias_caixa,
    carregar_conciliacao_faturamento,
    listar_meses_caixa,
)
from src.schema import backup_sqlite, conectar_sqlite
from src.plano_contas import LIMITE_ALTO_RISCO
from ui.theme import (
    inject_styles,
    aplicar_tema_plotly,
    mapa_cores_periodo,
    mapa_cores_status,
    estilo_linha_stenix,
)
from ui.sidebar import PAGINA_TITULOS, maybe_scroll_to_top, render_sidebar_nav
from ui.filters_panel import render_context_bar, render_sidebar_resumo, render_topbar_filters
from ui.pages.hub import render_hub
from ui.pages.operacional import render_operacional
from ui.pages.caixa import render_caixa
from ui.pages.fpna import render_fpna
from ui.pages.forecast import render_forecast
from ui.components import tooltip_label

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


@st.cache_data(show_spinner=False)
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


@st.cache_data(show_spinner=False)
def _carregar_dados_caixa_cached(cache_key: tuple[int, int, int, int]) -> pd.DataFrame:
    if cache_key == (0, 0, 0, 0) or not DB_PATH.exists():
        return pd.DataFrame()
    conn = conectar_sqlite(DB_PATH, readonly=True)
    try:
        df = pd.read_sql("SELECT * FROM fluxo_caixa_consolidado", conn)
    except Exception:
        return pd.DataFrame()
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


def _status_icon(status: str) -> str:
    return {"OK": "✅", "ALERTA": "⚠️", "ERRO": "❌"}.get(status, "•")


def _estilizar_matriz_risco(matriz: pd.DataFrame, omissoes: pd.DataFrame, flutuacoes: pd.DataFrame, mes_ano: str):
    """Aplica destaque visual: omissões em amarelo; flutuações no mês atual em vermelho claro."""
    # Pastéis + texto escuro: legível no Light e no Dark (células nativas do Streamlit).
    bg_saldo, bg_omissao, bg_flut, fg = "#e8eef5", "#fff3cd", "#f8d7da", "#1F2937"

    chaves_omissao = set()
    if omissoes is not None and not omissoes.empty and "fornecedor" in omissoes.columns:
        chaves_omissao = set(omissoes["fornecedor"].astype(str).str.lower())
    chaves_flut = set()
    if flutuacoes is not None and not flutuacoes.empty and "fornecedor" in flutuacoes.columns:
        chaves_flut = set(flutuacoes["fornecedor"].astype(str).str.lower())

    def _fmt_moeda(v):
        if pd.isna(v):
            return ""
        return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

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
        "Cruza o mês de apuração com o histórico: omissões de recorrentes, "
        "flutuações (>30% e >R$ 2.000), alto risco e matriz temporal."
    )

    df_hist = carregar_lancamentos_caixa()
    if df_hist.empty:
        st.info("Sem lançamentos históricos. Execute a conciliação para popular o Bloco 4.")
        return None

    col_ord, col_ano = st.columns(2)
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

    c1, c2, c3 = st.columns(3)
    c1.metric("Omissões recorrentes", len(resultado.omissoes))
    c2.metric("Flutuações (critérios combinados)", len(resultado.flutuacoes))
    c3.metric(f"Alto risco (≥ {fmt_br(LIMITE_ALTO_RISCO, precision=0)})", len(resultado.alto_risco))

    if not resultado.omissoes.empty:
        st.error("Omissões de despesas recorrentes detectadas")
        st.dataframe(resultado.omissoes, use_container_width=True, hide_index=True)
    else:
        st.success("Nenhuma omissão de recorrente no mês de apuração.")

    if not resultado.flutuacoes.empty:
        st.warning("Flutuações críticas (|Δ%| > 30% e |ΔR$| > R$ 2.000)")
        st.dataframe(resultado.flutuacoes, use_container_width=True, hide_index=True)
    else:
        st.success("Nenhuma flutuação acima dos limiares combinados.")

    if not resultado.alto_risco.empty:
        st.error(f"Radar de alto risco — transações ≥ {fmt_br(LIMITE_ALTO_RISCO, precision=0)}")
        st.dataframe(resultado.alto_risco, use_container_width=True, hide_index=True)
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
            st.dataframe(styler, use_container_width=True, height=min(600, 80 + 28 * len(resultado.matriz)))
        except Exception:
            st.dataframe(resultado.matriz, use_container_width=True)

    return resultado


def _fmt_moeda_ax_contabil(v):
    """Formato estilo planilha: R$ (1.234) negativo / R$ 1.234 positivo."""
    if pd.isna(v):
        return ""
    try:
        num = float(v)
    except (TypeError, ValueError):
        return ""
    abs_fmt = f"{abs(num):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if num < 0:
        return f"R$ ({abs_fmt})"
    if num == 0:
        return "R$ 0,00"
    return f"R$ {abs_fmt}"


def _estilizar_matriz_ax(matriz: pd.DataFrame, mes_destaque: str):
    """Formata R$ contábil e destaca a coluna do mês de apuração + linha Saldo."""
    if matriz is None or matriz.empty:
        return matriz

    bg_saldo, bg_mes, bg_mes_saldo, fg = "#d9ead3", "#c6efce", "#a9d08e", "#1F2937"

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

    bg_saldo, bg_mes, bg_multi, fg = "#e8eef5", "#c6efce", "#fff3cd", "#1F2937"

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

    c1, c2, c3 = st.columns(3)
    c1.metric("Ax Tech", fmt_br(totais["AX_TECH"], prefix="R$", precision=2))
    c2.metric("Ax Mkt", fmt_br(totais["AX_MKT"], prefix="R$", precision=2))
    c3.metric("Ax 3os", fmt_br(totais["AX_3OS"], prefix="R$", precision=2))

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
                    f"{len(df_g)} lançamento(s) em {mes_exibir} — "
                    f"subtotal {fmt_br(df_g['valor'].sum(), prefix='R$', precision=2)}"
                )
                st.dataframe(df_g, use_container_width=True, hide_index=True)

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

            # Subtotal mês atual vs anterior (linha Saldo)
            total_atual = float(matriz.loc["Saldo", mes_exibir]) if mes_exibir in matriz.columns else 0.0
            total_ant = float(matriz.loc["Saldo", mes_ant]) if mes_ant in matriz.columns else 0.0
            delta = total_atual - total_ant

            matriz_q = matrizes_qtd.get(chave, pd.DataFrame())
            qtd_atual = (
                int(matriz_q.loc["Saldo", mes_exibir])
                if (not matriz_q.empty and mes_exibir in matriz_q.columns)
                else 0
            )
            qtd_ant = (
                int(matriz_q.loc["Saldo", mes_ant])
                if (not matriz_q.empty and mes_ant in matriz_q.columns)
                else 0
            )
            st.caption(
                f"{titulo} — {mes_exibir}: {_fmt_moeda_ax_contabil(total_atual)} ({qtd_atual} lanç.) "
                f"| {mes_ant}: {_fmt_moeda_ax_contabil(total_ant)} ({qtd_ant} lanç.) "
                f"| Δ: {_fmt_moeda_ax_contabil(delta)}"
            )
            styler = _estilizar_matriz_ax(matriz, mes_exibir)
            st.dataframe(
                styler,
                use_container_width=True,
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
                    use_container_width=True,
                    height=min(420, 80 + 28 * len(matriz_q)),
                )

    grupos["_matrizes"] = matrizes_ax
    grupos["_matrizes_qtd"] = matrizes_qtd
    return grupos


def render_aba_conciliacao_fpna():
    """Aba de Conciliação de Regime de Caixa (FP&A)."""
    st.subheader("Conciliação de Regime de Caixa (FP&A)")
    st.caption(
        "Extrato Conta Azul em data/raw/. Ax Tech/Mkt/3os são classificados automaticamente por descrição. "
        "Uploads opcionais: Estornos, Salários e Planilha de Saldos."
    )

    extratos = localizar_extratos_conta_azul(PATHS["RAW"])
    if not extratos:
        st.warning("Nenhum extrato Conta Azul (.xls/.xlsx) encontrado em data/raw/.")
    else:
        nomes = ", ".join(f"**{p.name}**" for p in extratos)
        st.info(f"{len(extratos)} extrato(s) em data/raw/: {nomes}")

    meses_persistidos = listar_meses_caixa()
    for mes_arq in meses_apuracao_extratos(PATHS["RAW"]):
        if mes_arq not in meses_persistidos:
            meses_persistidos.append(mes_arq)
    meses_persistidos = sorted(
        meses_persistidos,
        key=lambda m: pd.to_datetime(m, format="%m/%Y", errors="coerce"),
        reverse=True,
    )
    opcao_novo = "Novo mês…"
    opcoes_mes = ([opcao_novo] + meses_persistidos) if meses_persistidos else [opcao_novo]
    default_idx = 1 if meses_persistidos else 0
    if st.session_state.get("fpna_ultimo_mes") in meses_persistidos:
        default_idx = opcoes_mes.index(st.session_state["fpna_ultimo_mes"])

    col_mes, col_params = st.columns([1, 2])
    with col_mes:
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
            st.caption(f"Visualizando / reprocessando: **{mes_ano}**")

    with col_params:
        st.markdown(
            '<div class="ef-help-capsule">'
            "<b>Como preencher:</b> informe os valores em reais com duas casas decimais. "
            "Não é preciso apagar o zero — clique no campo e digite o novo valor. "
            "<b>Saldo inicial</b> = a receber no começo do mês; "
            "<b>NF do mês</b> = faturamento PF+PT; "
            "<b>Saldo final</b> = a receber real no fim (ou use a planilha de saldos abaixo). "
            "Esses campos alimentam os Passos A–C da conciliação."
            "</div>",
            unsafe_allow_html=True,
        )
        for _k in ("fpna_saldo_ini", "fpna_nf", "fpna_saldo_fim"):
            if _k not in st.session_state:
                st.session_state[_k] = 0.0
        c1, c2, c3 = st.columns(3)
        saldo_inicial = c1.number_input(
            "Saldo inicial a receber (R$)",
            min_value=0.0,
            step=100.0,
            format="%.2f",
            key="fpna_saldo_ini",
            help="Valor a receber no início do mês de apuração.",
        )
        valor_nf = c2.number_input(
            "Valor da NF do mês PF+PT (R$)",
            min_value=0.0,
            step=100.0,
            format="%.2f",
            key="fpna_nf",
            help="Faturamento do mês (pessoa física + pessoa jurídica/tributada).",
        )
        saldo_final_manual = c3.number_input(
            "Saldo final real a receber (R$)",
            min_value=0.0,
            step=100.0,
            format="%.2f",
            key="fpna_saldo_fim",
            help="Saldo a receber ao fim do mês. Se enviar a planilha de saldos, ela prevalece.",
        )

    st.markdown("#### Uploads auxiliares (opcionais)")
    uploads = {}
    cols_up = st.columns(2)
    for i, (rotulo, origem) in enumerate(TIPOS_UPLOAD_UI.items()):
        with cols_up[i % 2]:
            uploads[origem] = st.file_uploader(rotulo, type=["xls", "xlsx"], key=f"fpna_{origem}")

    upload_saldos = st.file_uploader("Planilha Saldos a Receber", type=["xls", "xlsx"], key="fpna_saldos")

    saldo_final_real = saldo_final_manual
    if upload_saldos is not None:
        try:
            saldo_final_real = parse_saldo_receber(upload_saldos)
            st.success(f"Saldo Final Real extraído da planilha: {fmt_br(saldo_final_real, precision=2)}")
        except Exception as e:
            st.error(f"Falha ao ler planilha de saldos: {e}")

    if st.button("Executar Conciliação", type="primary", key="fpna_executar"):
        if not extratos:
            st.error("Coloque o extrato Conta Azul em data/raw/ antes de executar.")
            return

        with st.spinner("Processando conciliação FP&A (todos os extratos)..."):
            try:
                df_lote = extrair_lote_extratos_caixa_fpna(PATHS["RAW"])
                if df_lote is None or df_lote.empty:
                    st.error("Falha ao extrair os extratos Conta Azul (layout L/Y/AA).")
                    return

                ajustes = {}
                for origem, arquivo in uploads.items():
                    if arquivo is not None:
                        ajustes[origem] = parse_ajuste_ax(arquivo, origem)

                meses_lote = sorted(
                    df_lote["mes_ano"].dropna().unique().tolist(),
                    key=lambda m: pd.to_datetime(m, format="%m/%Y", errors="coerce"),
                )
                if mes_ano not in meses_lote:
                    st.warning(
                        f"Mês {mes_ano} não encontrado nos extratos. "
                        f"Meses detectados: {', '.join(meses_lote)}. "
                        "Será gravado o histórico dos meses disponíveis; "
                        "a conciliação completa (A–C) usa o mês selecionado se houver linhas."
                    )

                meses_ok = []
                if DB_PATH.exists():
                    backup_sqlite(DB_PATH, prefixo="fpna", manter_ultimos=10)
                # Processa em ordem cronológica para VARIACAO ter mês anterior
                for m in meses_lote:
                    df_mes_lote = filtrar_lote_por_mes(df_lote, m)
                    if df_mes_lote.empty:
                        continue
                    mes_ant = mes_anterior(m)
                    df_ant = carregar_lancamentos_caixa(mes_ant)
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
                    ok_lanc = salvar_lancamentos_caixa(resultado.lancamentos)
                    ok_aud = salvar_auditorias_caixa(resultado.auditorias)
                    if eh_selecionado:
                        ok_conc = salvar_conciliacao_faturamento(resultado.conciliacao)
                        if not (ok_lanc and ok_aud and ok_conc):
                            st.error(f"Falha parcial ao salvar conciliação completa de {m}.")
                            return
                    elif not (ok_lanc and ok_aud):
                        st.error(f"Falha parcial ao sincronizar histórico de {m}.")
                        return
                    meses_ok.append(m)

                # Se o mês selecionado não estava no lote, tenta conciliar mesmo assim (vazio/ajustes)
                if mes_ano not in meses_ok:
                    df_mes_sel = filtrar_lote_por_mes(df_lote, mes_ano)
                    mes_ant = mes_anterior(mes_ano)
                    df_ant = carregar_lancamentos_caixa(mes_ant)
                    resultado = executar_conciliacao_caixa(
                        df_extrato=df_mes_sel if not df_mes_sel.empty else df_lote.iloc[0:0],
                        ajustes=ajustes,
                        mes_ano=mes_ano,
                        saldo_inicial_receber=saldo_inicial,
                        valor_nf_mes=valor_nf,
                        saldo_final_real=saldo_final_real,
                        df_mes_anterior=df_ant if not df_ant.empty else None,
                    )
                    ok1 = salvar_lancamentos_caixa(resultado.lancamentos)
                    ok2 = salvar_auditorias_caixa(resultado.auditorias)
                    ok3 = salvar_conciliacao_faturamento(resultado.conciliacao)
                    if not (ok1 and ok2 and ok3):
                        st.error("Conciliação calculada, mas houve falha parcial ao salvar no banco.")
                        return
                    meses_ok.append(mes_ano)

                st.session_state["fpna_ultimo_mes"] = mes_ano
                st.success(
                    f"Conciliação completa: **{mes_ano}**. "
                    f"Histórico sincronizado ({len(extratos)} arquivo(s)): {', '.join(meses_ok)}."
                )
            except Exception as e:
                st.exception(e)
                return

    # Mês exibido: selectbox (persistido) ou último executado / digitado
    if escolha_mes != opcao_novo:
        mes_exibir = escolha_mes
    else:
        mes_exibir = st.session_state.get("fpna_ultimo_mes", mes_ano)

    df_aud = carregar_auditorias_caixa(mes_exibir)
    df_conc = carregar_conciliacao_faturamento(mes_exibir)
    df_lanc = carregar_lancamentos_caixa(mes_exibir)

    st.markdown(f"#### Resultados — {mes_exibir}")

    if df_aud.empty and df_conc.empty:
        st.info("Execute a conciliação para ver auditorias estruturais e Passos A–C.")

    if not df_aud.empty:
        # Status agregado por regra (pior status vence)
        ordem = {"ERRO": 0, "ALERTA": 1, "OK": 2}
        resumo = (
            df_aud.assign(_prio=df_aud["status"].map(ordem))
            .sort_values("_prio")
            .groupby("regra", as_index=False)
            .first()
        )
        cards = st.columns(len(resumo) if len(resumo) <= 5 else 5)
        for i, row in resumo.iterrows():
            with cards[i % len(cards)]:
                st.metric(
                    f"{_status_icon(row['status'])} {row['regra']}",
                    row["status"],
                    delta=fmt_br(row["valor_ref"], precision=2) if row["valor_ref"] else None,
                    delta_color="off",
                )

        st.markdown("##### Detalhe das auditorias")
        st.dataframe(df_aud[["regra", "status", "detalhe", "valor_ref"]], use_container_width=True, hide_index=True)

        df_var = df_aud[df_aud["regra"] == "VARIACAO"]
        if not df_var.empty and (df_var["status"] == "ALERTA").any():
            st.markdown("##### Variações acima do limiar")
            st.dataframe(df_var[df_var["status"] == "ALERTA"], use_container_width=True, hide_index=True)

    if not df_conc.empty:
        row = df_conc.iloc[0]
        st.markdown(
            "##### Faturamento vs Recebimento (Passos A–C) "
            + tooltip_label(
                "",
                "Conciliação faturamento × recebimento do mês. "
                "A = valor a receber total; B = saldo final teórico; C = despesas comerciais.",
            ),
            unsafe_allow_html=True,
        )
        a, b, c = st.columns(3)
        a.metric("A — Valor a Receber Total", fmt_br(row["valor_a_receber_total"], precision=2))
        b.metric("B — Saldo Final Teórico", fmt_br(row["saldo_final_teorico"], precision=2))
        c.metric("C — Despesas Comerciais", fmt_br(row["despesas_comerciais"], precision=2))
        st.dataframe(df_conc, use_container_width=True, hide_index=True)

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
        df_conc_cmp = carregar_conciliacao_faturamento(mes_cmp)
        df_aud_cmp = carregar_auditorias_caixa(mes_cmp)

        if not df_conc.empty and not df_conc_cmp.empty:
            r_atual = df_conc.iloc[0]
            r_ant = df_conc_cmp.iloc[0]
            st.caption(f"Passos A–C: **{mes_exibir}** vs **{mes_cmp}**")
            ca, cb, cc = st.columns(3)
            for col_ui, campo, rotulo in [
                (ca, "valor_a_receber_total", "A — Valor a Receber"),
                (cb, "saldo_final_teorico", "B — Saldo Teórico"),
                (cc, "despesas_comerciais", "C — Despesas Comerciais"),
            ]:
                atual = float(r_atual[campo])
                anterior = float(r_ant[campo])
                col_ui.metric(
                    rotulo,
                    fmt_br(atual, precision=2),
                    delta=fmt_br(atual - anterior, precision=2),
                )
        elif df_conc.empty:
            st.info(f"Sem Passos A–C para {mes_exibir}.")
        else:
            st.info(f"Sem Passos A–C para {mes_cmp} — execute a conciliação desse mês para comparar.")

        if not df_aud.empty or not df_aud_cmp.empty:
            st.markdown("##### Auditorias lado a lado")
            ordem_st = {"ERRO": 0, "ALERTA": 1, "OK": 2}

            def _resumo_status(df_a: pd.DataFrame) -> pd.DataFrame:
                if df_a.empty:
                    return pd.DataFrame(columns=["regra", "status"])
                return (
                    df_a.assign(_prio=df_a["status"].map(ordem_st))
                    .sort_values("_prio")
                    .groupby("regra", as_index=False)
                    .first()[["regra", "status"]]
                )

            ra = _resumo_status(df_aud).rename(columns={"status": f"status_{mes_exibir}"})
            rb = _resumo_status(df_aud_cmp).rename(columns={"status": f"status_{mes_cmp}"})
            merge = ra.merge(rb, on="regra", how="outer").fillna("—")
            st.dataframe(merge, use_container_width=True, hide_index=True)
    else:
        st.caption("Persista ao menos dois meses de conciliação para habilitar a comparação.")

    st.markdown(
        tooltip_label(
            "Ax automático",
            "Despesas Ax Tech, Marketing e Terceiros já separadas do extrato. "
            "A classificação usa palavras-chave na descrição — sem upload dessas planilhas.",
        ),
        unsafe_allow_html=True,
    )
    grupos_ax = render_painel_ax_auto(df_lanc, mes_exibir)

    resultado_b4 = render_bloco4_analise_risco(mes_exibir)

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
    v = f"{val:,.{precision}f}".replace(',', 'X').replace('.', ',').replace('X', '.')
    return f"{prefix}{v}"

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
    fig9.update_layout(xaxis_title="", yaxis_title="")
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
    Retorna (html_bloco, lista[(cid, png_bytes)], n_ok).
    """
    if df_historico is None or getattr(df_historico, "empty", True):
        return (
            "<p style='color:#666;'><i>Gráficos BI indisponíveis: histórico ausente.</i></p>",
            [],
            0,
        )
    if not periodo_anterior or df_anterior is None or getattr(df_anterior, "empty", True):
        return (
            "<p style='color:#666;'><i>Gráficos BI exigem um período de comparação válido na barra superior.</i></p>",
            [],
            0,
        )

    figs = construir_graficos_tela(
        df_historico, df_mes, df_anterior, periodo_selecionado, periodo_anterior, loja_selecionada
    )
    if not figs:
        return (
            "<p style='color:#666;'><i>Não foi possível montar os gráficos BI para esta seleção.</i></p>",
            [],
            0,
        )

    blocos = ['<h3 style="color: #2c3e50; margin-top: 36px;">Gráficos BI</h3>']
    imagens = []
    n_ok = 0
    for i in range(1, 12):
        key = f"fig{i}"
        fig = figs.get(key)
        if fig is None:
            blocos.append(f"<p style='color:#666;'><i>Gráfico {i} indisponível.</i></p>")
            continue
        cid = f"chart_fig{i}"
        try:
            png = _fig_para_png(fig)
            imagens.append((cid, png))
            titulo = getattr(getattr(fig.layout, "title", None), "text", None) or f"Gráfico {i}"
            titulo_safe = html.escape(str(titulo))
            blocos.append(
                f"<p style='margin:18px 0 6px 0;font-weight:600;color:#2c3e50;'>{titulo_safe}</p>"
                f"<img src='cid:{cid}' alt='Gráfico {i}' "
                f"style='width:100%;max-width:900px;height:auto;margin:0 0 16px 0;border:1px solid #e5e7eb;border-radius:8px;' />"
            )
            n_ok += 1
        except Exception:
            blocos.append(f"<p style='color:#666;'><i>Gráfico {i} indisponível (falha ao exportar).</i></p>")

    return "\n".join(blocos), imagens, n_ok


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
        esc = lambda v: html.escape(str(v))

        df_erros = df_mes[(df_mes["CHECK1"] == "ERRO") | (df_mes["CHECK2"] == "ERRO")]
        if not df_erros.empty:
            filiais = ", ".join(esc(f) for f in df_erros["Nome da Loja"].unique())
            alerta_erros_html = (
                "<div style='background-color: #ffe6e6; padding: 15px; border-left: 6px solid #ff4d4d; margin-bottom: 20px;'>"
                "<h3 style='color: #cc0000; margin-top: 0;'>❌ ALERTA CRÍTICO: ERRO DE CMV</h3>"
                f"<p style='color: #cc0000; margin-bottom: 0;'><b>Custo da Mercadoria superou a Venda</b> nas filiais: <b>{filiais}</b>.</p>"
                "</div>"
            )
        else:
            alerta_erros_html = (
                "<div style='background-color: #e6ffe6; padding: 10px; border-left: 5px solid #00cc66; margin-bottom: 20px;'>"
                "<p style='color: #009933; margin: 0;'><b>✅ Auditoria Limpa:</b> Nenhum erro detectado.</p>"
                "</div>"
            )

        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            df_mes.drop(columns=["Data Fim DT", "CMV Total", "Mês/Ano"], errors="ignore").to_excel(
                writer, index=False, sheet_name="Consolidado"
            )
        anexo_excel = buffer.getvalue()

        df_comp = pd.merge(df_mes, df_anterior, on="Nome da Loja", how="outer", suffixes=("_AT", "_ANT")).fillna(0)
        if loja_selecionada == "Toda a Rede":
            df_comp_charts = df_comp[~df_comp["Nome da Loja"].isin(LOJAS_OCULTAS_GRAFICOS)].copy()
        else:
            df_comp_charts = df_comp.copy()

        venda = fmt_br(df_mes["Venda Total"].sum(), precision=2)
        cmv_rev = fmt_br(df_mes["CMV Revenda"].sum(), precision=2)
        cmv_req = fmt_br(df_mes["CMV Requisicao Final"].sum(), precision=2)
        margem = fmt_br(df_mes["Margem Bruta Total"].sum(), precision=2)

        vdu_ant = (
            df_comp["Venda Total_ANT"].sum() / df_anterior["Qtde Dias Uteis"].max()
            if not df_anterior.empty and df_anterior["Qtde Dias Uteis"].max() > 0
            else 0
        )
        vdu_at = (
            df_comp["Venda Total_AT"].sum() / df_mes["Qtde Dias Uteis"].max()
            if df_mes["Qtde Dias Uteis"].max() > 0
            else 0
        )
        var_vdu = calcular_variacao(vdu_at, vdu_ant)

        margem_ant, margem_at = df_comp["Margem Bruta Total_ANT"].sum(), df_comp["Margem Bruta Total_AT"].sum()
        var_margem = calcular_variacao(margem_at, margem_ant)

        tabelas_html = ""
        if loja_selecionada == "Toda a Rede" or len(df_comp_charts) > 1:
            df_comp_charts["Dif_Venda"] = df_comp_charts["Venda Total_AT"] - df_comp_charts["Venda Total_ANT"]
            df_comp_charts["Dif_Margem"] = (
                df_comp_charts["Margem Bruta Total_AT"] - df_comp_charts["Margem Bruta Total_ANT"]
            )

            def gerar_tabela(df, col, titulo):
                html_tbl = (
                    f"<h4 style='color: #2c3e50; border-bottom: 1px solid #ccc; padding-bottom: 5px; margin-top: 30px;'>"
                    f"{esc(titulo)}</h4>"
                    "<table style='width: 100%; border-collapse: collapse; margin-bottom: 20px;'>"
                )
                for _, row in df[["Nome da Loja", col]].sort_values(col, ascending=False).iterrows():
                    val = row[col]
                    cor = "#009933" if val >= 0 else "#cc0000"
                    html_tbl += (
                        f"<tr><td style='padding: 8px; border-bottom: 1px solid #eee;'>{esc(row['Nome da Loja'])}</td>"
                        f"<td style='padding: 8px; text-align: right; color: {cor}; font-weight: bold;'>"
                        f"{'+' if val >= 0 else ''}{esc(fmt_br(val))}</td></tr>"
                    )
                return html_tbl + "</table>"

            tabelas_html += gerar_tabela(df_comp_charts, "Dif_Venda", "📊 Ranking: Diferença de Vendas")
            tabelas_html += gerar_tabela(df_comp_charts, "Dif_Margem", "💰 Ranking: Diferença de Margem")

        graficos_html, imagens_png, n_charts = _montar_graficos_bi_email(
            df_historico,
            df_mes,
            df_anterior,
            periodo_selecionado,
            periodo_anterior,
            loja_selecionada,
        )

        msg = EmailMessage()
        msg["Subject"] = f"📊 Fechamento Executivo [{loja_selecionada}] - {dt_inicial} a {dt_final}"
        msg["From"] = remetente
        msg["To"] = destino

        corpo_html = f"""
        <html>
            <body style="font-family: Arial, sans-serif; color: #333; max-width: 900px; margin: auto; line-height: 1.6;">
                <h2 style="color: #2c3e50;">Resumo Operacional: {esc(loja_selecionada)}</h2>
                <p>Análise validada desde <b>{esc(dt_inicial)}</b> até <b>{esc(dt_final)}</b>.</p>
                {alerta_erros_html}
                <div style="background-color: #f8f9fa; padding: 20px; border-radius: 8px; border-left: 6px solid #2D6A4F; margin-bottom: 30px;">
                    <h3 style="margin-top: 0; color: #2c3e50;">Resultados da Seleção</h3>
                    <p><b>Venda Total:</b> <span style="float: right;">{esc(venda)}</span></p>
                    <p><b>CMV Revenda:</b> <span style="float: right;">{esc(cmv_rev)}</span></p>
                    <p><b>CMV Requisição Líquido:</b> <span style="float: right;">{esc(cmv_req)}</span></p>
                    <hr style="border-top: 1px solid #ccc;">
                    <p style="font-size: 16px;"><b>Margem Bruta Total:</b> <span style="float: right;">{esc(margem)}</span></p>
                </div>
                <h3 style="color: #2c3e50;">📈 Principais KPIs</h3>
                <p><b>Venda/Dia Útil:</b> <span style="color: {'#009933' if '+' in var_vdu else '#cc0000'}; font-weight: bold;">{esc(var_vdu)}</span> vs Período Anterior.</p>
                <p><b>Margem Global:</b> <span style="color: {'#009933' if '+' in var_margem else '#cc0000'}; font-weight: bold;">{esc(var_margem)}</span> vs Período Anterior.</p>
                {tabelas_html}
                {graficos_html}
                <div style="background-color: #eef2f5; padding: 15px; border-radius: 8px; text-align: center; margin-top: 40px;">
                    <p style="margin: 0; font-size: 14px; color: #555;"><b>Acesse o painel web para ver o Novo Módulo DRE (Forecast de Run-Rate).</b></p>
                </div>
            </body>
        </html>
        """
        msg.add_alternative(corpo_html, subtype="html")
        html_part = msg.get_payload()[-1]
        for cid, png in imagens_png:
            html_part.add_related(png, maintype="image", subtype="png", cid=cid)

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
            return True, f"Report enviado (Excel + HTML + {n_charts} gráficos BI)!"
        return True, "Report enviado (Excel + HTML). Gráficos BI não incluídos nesta seleção."
    except Exception as e:
        return False, f"Falha no e-mail: {str(e)}"


# === EXECUÇÃO DA INTERFACE PRINCIPAL ===
df_geral = carregar_dados()
df_caixa_global = carregar_dados_caixa()

with st.sidebar:
    pagina = render_sidebar_nav()
    st.markdown("---")

# Sobe ao topo logo após a troca de aba (antes do conteúdo pesado)
maybe_scroll_to_top(pagina)

pagina_label = PAGINA_TITULOS.get(pagina, pagina)

if df_geral.empty:
    st.warning("Dados FCERTA ausentes. Execute o `main.py` para popular a matriz de competência.")
    render_context_bar(pagina_label, "—", "—")
    if pagina in ("fpna", "caixa"):
        if pagina == "caixa":
            render_caixa(df_caixa_global, fmt_br)
        else:
            render_fpna(render_aba_conciliacao_fpna)
    else:
        st.info("Com a base FCERTA vazia, use **Conciliação FP&A** ou **Fluxo de Caixa** no menu.")
        render_fpna(render_aba_conciliacao_fpna)
else:
    filtros = render_topbar_filters(df_geral, pagina_label=pagina_label)

    with st.sidebar:
        render_sidebar_resumo(
            filtros,
            fmt_br,
            enviar_email_executivo_html,
            destino_preview=os.getenv("EMAIL_DESTINO_FIXO") or "",
        )

    loja_selecionada = filtros["loja_selecionada"]
    periodo_selecionado = filtros["periodo_selecionado"]
    periodo_anterior = filtros["periodo_anterior"]
    dt_base = filtros["dt_base"]
    df_historico = filtros["df_historico"]
    df_atual = filtros["df_atual"]
    df_ant = filtros["df_ant"]
    modo_auditoria = filtros["modo_auditoria"]

    if pagina == "hub":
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
        )
    elif pagina == "operacional":
        figs = construir_graficos_tela(
            df_historico, df_atual, df_ant, periodo_selecionado, periodo_anterior, loja_selecionada
        )
        render_operacional(
            df_atual,
            df_ant,
            figs,
            modo_auditoria,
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
        )

