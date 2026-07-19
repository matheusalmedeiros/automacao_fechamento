import streamlit as st
import pandas as pd
import sqlite3
from pathlib import Path
import io
import os
import plotly.express as px
import plotly.graph_objects as go
from dateutil.relativedelta import relativedelta
from scipy.stats import linregress
from dotenv import load_dotenv

import smtplib
from email.message import EmailMessage

from src.config import ORDEM_MACRO_CATEGORIAS, PATHS
from src.extrator import (
    extrair_lote_extratos_caixa_fpna,
    filtrar_lote_por_mes,
    localizar_extratos_conta_azul,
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
from src.plano_contas import LIMITE_ALTO_RISCO

# Carrega as senhas do arquivo .env
load_dotenv()

st.set_page_config(page_title="Fechamento Eficácia", layout="wide", page_icon="💊")
DB_PATH = Path(__file__).resolve().parent / "data" / "processed" / "base_fechamentos.db"

def carregar_dados():
    if not DB_PATH.exists(): return pd.DataFrame()
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql("SELECT * FROM resultados_consolidados", conn)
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

def carregar_dados_caixa():
    if not DB_PATH.exists():
        return pd.DataFrame()
    conn = sqlite3.connect(DB_PATH)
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
    return df.sort_values(['Mês/Ano', '_ordem']).drop(columns=['_ordem'])


def _status_icon(status: str) -> str:
    return {"OK": "✅", "ALERTA": "⚠️", "ERRO": "❌"}.get(status, "•")


def _estilizar_matriz_risco(matriz: pd.DataFrame, omissoes: pd.DataFrame, flutuacoes: pd.DataFrame, mes_ano: str):
    """Aplica destaque visual: omissões em amarelo; flutuações no mês atual em vermelho claro."""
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
            return ["font-weight: bold; background-color: #e8eef5"] * len(row)
        if nome in chaves_omissao:
            return ["background-color: #fff3cd"] * len(row)
        return [""] * len(row)

    styler = styler.apply(_highlight_row, axis=1)

    if mes_ano in matriz.columns and chaves_flut:
        def _apply_mes(col):
            if col.name != mes_ano:
                return [""] * len(col)
            return [
                "background-color: #f8d7da" if str(idx).lower() in chaves_flut else ""
                for idx in col.index
            ]

        styler = styler.apply(_apply_mes, axis=0)

    return styler


def render_bloco4_analise_risco(mes_exibir: str):
    """Bloco 4: omissões, flutuações AND, alto risco e matriz pivot."""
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
    c2.metric("Flutuações (AND)", len(resultado.flutuacoes))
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
        st.success("Nenhuma flutuação acima dos limiares AND.")

    if not resultado.alto_risco.empty:
        st.error(f"Radar de alto risco — transações ≥ {fmt_br(LIMITE_ALTO_RISCO, precision=0)}")
        st.dataframe(resultado.alto_risco, use_container_width=True, hide_index=True)
    else:
        st.success("Nenhuma transação individual acima do limiar de alto risco.")

    st.markdown("##### Matriz temporal (Pivot — saídas por fornecedor/mês)")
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

    styler = matriz.style.format(_fmt_moeda_ax_contabil)

    def _highlight_row(row):
        if str(row.name) == "Saldo":
            return ["font-weight: bold; background-color: #d9ead3"] * len(row)
        return [""] * len(row)

    styler = styler.apply(_highlight_row, axis=1)

    if mes_destaque in matriz.columns:
        def _highlight_mes(col):
            if col.name != mes_destaque:
                return [""] * len(col)
            return [
                "background-color: #c6efce; font-weight: bold"
                if str(idx) != "Saldo"
                else "background-color: #a9d08e; font-weight: bold"
                for idx in col.index
            ]

        styler = styler.apply(_highlight_mes, axis=0)

    return styler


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
        f"Coluna destacada = mês de apuração **{mes_exibir}**."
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
            st.caption(
                f"{titulo} — {mes_exibir}: {_fmt_moeda_ax_contabil(total_atual)} "
                f"| {mes_ant}: {_fmt_moeda_ax_contabil(total_ant)} "
                f"| Δ: {_fmt_moeda_ax_contabil(delta)}"
            )
            styler = _estilizar_matriz_ax(matriz, mes_exibir)
            st.dataframe(
                styler,
                use_container_width=True,
                height=min(520, 80 + 28 * len(matriz)),
            )

    grupos["_matrizes"] = matrizes_ax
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
        c1, c2, c3 = st.columns(3)
        saldo_inicial = c1.number_input("Saldo Inicial a Receber (R$)", value=0.0, step=100.0, key="fpna_saldo_ini")
        valor_nf = c2.number_input("Valor NF Mês PF+PT (R$)", value=0.0, step=100.0, key="fpna_nf")
        saldo_final_manual = c3.number_input("Saldo Final Real (R$)", value=0.0, step=100.0, key="fpna_saldo_fim")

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
        st.markdown("##### Faturamento vs Recebimento (Passos A–C)")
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
        "Download pacote de auditoria (Excel)",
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
def construir_graficos_tela(df_historico, df_atual, df_anterior, periodo_selecionado, periodo_anterior, loja_selecionada):
    figs = {}
    if not periodo_anterior or df_anterior.empty: return figs
    
    df_comp = pd.merge(df_atual, df_anterior, on='Nome da Loja', how='outer', suffixes=('_AT', '_ANT')).fillna(0)
    
    if loja_selecionada == "Toda a Rede": df_comp_charts = df_comp[df_comp['Nome da Loja'] != 'Drogaria'].copy()
    else: df_comp_charts = df_comp.copy()
    
    vdu_ant = df_comp['Venda Total_ANT'].sum() / df_anterior['Qtde Dias Uteis'].max() if df_anterior['Qtde Dias Uteis'].max() > 0 else 0
    vdu_at = df_comp['Venda Total_AT'].sum() / df_atual['Qtde Dias Uteis'].max() if df_atual['Qtde Dias Uteis'].max() > 0 else 0
    var_vdu = calcular_variacao(vdu_at, vdu_ant)
    
    venda_ant, desc_ant = df_comp['Venda Total_ANT'].sum(), df_comp['Desconto Total_ANT'].sum()
    p_ant = (desc_ant / (venda_ant + desc_ant)) * 100 if (venda_ant + desc_ant) > 0 else 0
    venda_at, desc_at = df_comp['Venda Total_AT'].sum(), df_comp['Desconto Total_AT'].sum()
    p_at = (desc_at / (venda_at + desc_at)) * 100 if (venda_at + desc_at) > 0 else 0
    var_desc = calcular_variacao(p_at, p_ant)
    
    margem_ant, margem_at = df_comp['Margem Bruta Total_ANT'].sum(), df_comp['Margem Bruta Total_AT'].sum()
    var_margem = calcular_variacao(margem_at, margem_ant)
    
    cmv_ant, cmv_at = df_comp['CMV Total_ANT'].sum(), df_comp['CMV Total_AT'].sum()
    mk_ant = venda_ant / cmv_ant if cmv_ant > 0 else 0
    mk_at = venda_at / cmv_at if cmv_at > 0 else 0
    var_mk = calcular_variacao(mk_at, mk_ant)

    df_grp_vdu = df_historico.groupby('Data Fim').agg({'Venda Total':'sum', 'Qtde Dias Uteis':'max', 'Data Fim DT':'first'}).reset_index().sort_values('Data Fim DT')
    df_grp_vdu['Venda/DU'] = df_grp_vdu['Venda Total'] / df_grp_vdu['Qtde Dias Uteis']
    fig1 = px.line(df_grp_vdu, x='Data Fim', y='Venda/DU', markers=True, text=df_grp_vdu['Venda/DU'].apply(lambda x: fmt_br(x)), title=f"1. Venda/Dia Útil da Seleção (Variação Atual: {var_vdu})")
    fig1.update_traces(textposition='top center', line_color='#1f77b4', cliponaxis=False)
    fig1.update_layout(xaxis_title="", yaxis_title="", margin=dict(t=50, b=20, r=40))
    figs['fig1'] = fig1

    df_c2 = pd.DataFrame({'Métrica': ['Venda Total', 'Venda Total', 'Desconto Total', 'Desconto Total'], 'Período': [periodo_anterior, periodo_selecionado, periodo_anterior, periodo_selecionado], 'Valor': [df_comp['Venda Total_ANT'].sum(), df_comp['Venda Total_AT'].sum(), df_comp['Desconto Total_ANT'].sum(), df_comp['Desconto Total_AT'].sum()]})
    fig2 = px.bar(df_c2, x='Métrica', y='Valor', color='Período', barmode='group', text=df_c2['Valor'].apply(lambda x: fmt_br(x)), title="2. Vendas e Descontos Acumulados")
    fig2.update_traces(textposition='outside', cliponaxis=False); fig2.update_layout(xaxis_title="", yaxis_title="", margin=dict(t=50, r=40))
    figs['fig2'] = fig2

    df_c3 = pd.DataFrame({'Período': [periodo_anterior, periodo_selecionado], '%': [p_ant, p_at]})
    fig3 = px.bar(df_c3, x='Período', y='%', color='Período', text=df_c3['%'].apply(lambda x: fmt_br(x, "", 1) + "%"), title=f"3. % Desconto Concedido - Variação de {var_desc}")
    fig3.update_traces(textposition='outside', cliponaxis=False); fig3.update_layout(showlegend=False, xaxis_title="", yaxis_title="", margin=dict(t=50, r=40))
    figs['fig3'] = fig3

    df_comp_charts['% Desc_ANT'] = (df_comp_charts['Desconto Total_ANT'] / (df_comp_charts['Venda Total_ANT'] + df_comp_charts['Desconto Total_ANT'])) * 100
    df_comp_charts['% Desc_AT'] = (df_comp_charts['Desconto Total_AT'] / (df_comp_charts['Venda Total_AT'] + df_comp_charts['Desconto Total_AT'])) * 100
    df_c4 = pd.melt(df_comp_charts, id_vars=['Nome da Loja'], value_vars=['% Desc_ANT', '% Desc_AT'], var_name='Período', value_name='%').fillna(0)
    df_c4['Período'] = df_c4['Período'].map({'% Desc_ANT': periodo_anterior, '% Desc_AT': periodo_selecionado})
    fig4 = px.bar(df_c4, x='Nome da Loja', y='%', color='Período', barmode='group', text=df_c4['%'].apply(lambda x: fmt_br(x, "", 0) + "%"), title="4. % Desconto por Loja")
    fig4.update_traces(textposition='outside', cliponaxis=False); fig4.update_layout(xaxis_title="", yaxis_title="", margin=dict(t=50, r=40))
    figs['fig4'] = fig4

    df_comp_charts['Dif_Venda'] = df_comp_charts['Venda Total_AT'] - df_comp_charts['Venda Total_ANT']
    df_c5 = df_comp_charts.sort_values('Dif_Venda')
    df_c5['Status'] = df_c5['Dif_Venda'].apply(lambda x: 'Queda' if x < 0 else 'Crescimento')
    fig5 = px.bar(df_c5, y='Nome da Loja', x='Dif_Venda', orientation='h', color='Status', color_discrete_map={'Queda':'#EF553B', 'Crescimento':'#00CC96'}, text=df_c5['Dif_Venda'].apply(lambda x: fmt_br(x)), title="5. Ranking Diferença de Vendas")
    fig5.update_traces(textposition='outside', cliponaxis=False); fig5 = proteger_eixo_x(fig5, df_c5['Dif_Venda'])
    fig5.update_layout(xaxis_title="", yaxis_title="", margin=dict(l=20, r=120, t=50, b=20))
    figs['fig5'] = fig5

    df_c6 = pd.DataFrame({'Período': [periodo_anterior, periodo_selecionado], 'Margem': [margem_ant, margem_at]})
    fig6 = px.bar(df_c6, x='Período', y='Margem', color='Período', text=df_c6['Margem'].apply(lambda x: fmt_br(x)), title=f"6. Margem Total da Seleção - Variação de {var_margem}")
    fig6.update_traces(textposition='outside', cliponaxis=False); fig6.update_layout(showlegend=False, xaxis_title="", yaxis_title="", margin=dict(t=50, r=40))
    figs['fig6'] = fig6

    df_c7 = pd.melt(df_comp_charts, id_vars=['Nome da Loja'], value_vars=['Margem Bruta Total_ANT', 'Margem Bruta Total_AT'], var_name='Período', value_name='Margem').fillna(0)
    df_c7['Período'] = df_c7['Período'].map({'Margem Bruta Total_ANT': periodo_anterior, 'Margem Bruta Total_AT': periodo_selecionado})
    fig7 = px.bar(df_c7, x='Nome da Loja', y='Margem', color='Período', barmode='group', text=df_c7['Margem'].apply(lambda x: fmt_br(x)), title="7. Margem por Loja (Comparativo)")
    fig7.update_traces(textposition='outside', cliponaxis=False); fig7.update_layout(xaxis_title="", yaxis_title="", margin=dict(t=50, r=40))
    figs['fig7'] = fig7

    df_comp_charts['Dif_Margem'] = df_comp_charts['Margem Bruta Total_AT'] - df_comp_charts['Margem Bruta Total_ANT']
    df_c8 = df_comp_charts.sort_values('Dif_Margem')
    total_dif = df_c8['Dif_Margem'].sum()
    df_c8 = pd.concat([df_c8, pd.DataFrame([{'Nome da Loja': 'TOTAL SELEÇÃO', 'Dif_Margem': total_dif}])], ignore_index=True)
    df_c8['Status'] = df_c8['Dif_Margem'].apply(lambda x: 'Queda' if x < 0 else 'Crescimento')
    fig8 = px.bar(df_c8, y='Nome da Loja', x='Dif_Margem', orientation='h', color='Status', color_discrete_map={'Queda':'#EF553B', 'Crescimento':'#00CC96'}, text=df_c8['Dif_Margem'].apply(lambda x: fmt_br(x)), title="8. Ranking Diferenças de Margem")
    fig8.update_traces(textposition='outside', cliponaxis=False); fig8 = proteger_eixo_x(fig8, df_c8['Dif_Margem'])
    fig8.update_layout(xaxis_title="", yaxis_title="", margin=dict(l=20, r=120, t=50, b=20))
    figs['fig8'] = fig8

    df_c9 = pd.DataFrame({'Período': [periodo_anterior, periodo_selecionado], 'Markup': [mk_ant, mk_at]})
    fig9 = px.line(df_c9, x='Período', y='Markup', markers=True, text=df_c9['Markup'].apply(lambda x: fmt_br(x, "", 2)), title=f"9. Markup Total da Seleção - Variação de {var_mk}")
    fig9.update_traces(textposition='top center', line_color='#AB63FA', cliponaxis=False); fig9.update_layout(xaxis_title="", yaxis_title="", margin=dict(t=50, r=40))
    figs['fig9'] = fig9

    df_c10 = pd.melt(df_comp_charts, id_vars=['Nome da Loja'], value_vars=['Markup Total_ANT', 'Markup Total_AT'], var_name='Período', value_name='Markup').fillna(0)
    df_c10['Período'] = df_c10['Período'].map({'Markup Total_ANT': periodo_anterior, 'Markup Total_AT': periodo_selecionado})
    fig10 = px.bar(df_c10, x='Nome da Loja', y='Markup', color='Período', barmode='group', text=df_c10['Markup'].apply(lambda x: fmt_br(x, "", 1)), title="10. Markup por Loja")
    fig10.update_traces(textposition='outside', cliponaxis=False); fig10.update_layout(xaxis_title="", yaxis_title="", margin=dict(t=50, r=40))
    figs['fig10'] = fig10

    df_comp_charts['Dif_MK'] = df_comp_charts['Markup Total_AT'] - df_comp_charts['Markup Total_ANT']
    df_c11 = df_comp_charts.sort_values('Dif_MK')
    df_c11['Status'] = df_c11['Dif_MK'].apply(lambda x: 'Queda' if x < 0 else 'Crescimento')
    fig11 = px.bar(df_c11, y='Nome da Loja', x='Dif_MK', orientation='h', color='Status', color_discrete_map={'Queda':'#EF553B', 'Crescimento':'#00CC96'}, text=df_c11['Dif_MK'].apply(lambda x: fmt_br(x, "", 2)), title="11. Ranking Diferença de Markup")
    fig11.update_traces(textposition='outside', cliponaxis=False); fig11 = proteger_eixo_x(fig11, df_c11['Dif_MK'])
    fig11.update_layout(xaxis_title="", yaxis_title="", margin=dict(l=20, r=120, t=50, b=20))
    figs['fig11'] = fig11

    return figs


# --- O MOTOR DE E-MAIL (HTML PURO) ---
def enviar_email_executivo_html(df_mes, df_anterior, periodo_selecionado, periodo_anterior, loja_selecionada):
    remetente = os.getenv("EMAIL_REMETENTE")
    senha = os.getenv("EMAIL_SENHA")
    destino = os.getenv("EMAIL_DESTINO_FIXO")
    
    if not remetente or not senha or not destino: return False, "Credenciais ausentes no .env!"
        
    try:
        dt_inicial = df_mes['Data inicial'].iloc[0] if not df_mes.empty else "N/A"
        dt_final = df_mes['Data Fim'].iloc[0] if not df_mes.empty else periodo_selecionado
        
        df_erros = df_mes[(df_mes['CHECK1'] == 'ERRO') | (df_mes['CHECK2'] == 'ERRO')]
        if not df_erros.empty:
            filiais = ", ".join(df_erros['Nome da Loja'].unique())
            alerta_erros_html = f"<div style='background-color: #ffe6e6; padding: 15px; border-left: 6px solid #ff4d4d; margin-bottom: 20px;'><h3 style='color: #cc0000; margin-top: 0;'>❌ ALERTA CRÍTICO: ERRO DE CMV</h3><p style='color: #cc0000; margin-bottom: 0;'><b>Custo da Mercadoria superou a Venda</b> nas filiais: <b>{filiais}</b>.</p></div>"
        else:
            alerta_erros_html = "<div style='background-color: #e6ffe6; padding: 10px; border-left: 5px solid #00cc66; margin-bottom: 20px;'><p style='color: #009933; margin: 0;'><b>✅ Auditoria Limpa:</b> Nenhum erro detectado.</p></div>"

        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
            df_mes.drop(columns=['Data Fim DT', 'CMV Total', 'Mês/Ano'], errors='ignore').to_excel(writer, index=False, sheet_name='Consolidado')
        anexo_excel = buffer.getvalue()
        
        df_comp = pd.merge(df_mes, df_anterior, on='Nome da Loja', how='outer', suffixes=('_AT', '_ANT')).fillna(0)
        if loja_selecionada == "Toda a Rede": df_comp_charts = df_comp[df_comp['Nome da Loja'] != 'Drogaria'].copy()
        else: df_comp_charts = df_comp.copy()
        
        venda = fmt_br(df_mes['Venda Total'].sum(), precision=2)
        cmv_rev = fmt_br(df_mes['CMV Revenda'].sum(), precision=2)
        cmv_req = fmt_br(df_mes['CMV Requisicao Final'].sum(), precision=2)
        margem = fmt_br(df_mes['Margem Bruta Total'].sum(), precision=2)
        
        vdu_ant = df_comp['Venda Total_ANT'].sum() / df_anterior['Qtde Dias Uteis'].max() if not df_anterior.empty and df_anterior['Qtde Dias Uteis'].max() > 0 else 0
        vdu_at = df_comp['Venda Total_AT'].sum() / df_mes['Qtde Dias Uteis'].max() if df_mes['Qtde Dias Uteis'].max() > 0 else 0
        var_vdu = calcular_variacao(vdu_at, vdu_ant)
        
        margem_ant, margem_at = df_comp['Margem Bruta Total_ANT'].sum(), df_comp['Margem Bruta Total_AT'].sum()
        var_margem = calcular_variacao(margem_at, margem_ant)
        
        tabelas_html = ""
        if loja_selecionada == "Toda a Rede" or len(df_comp_charts) > 1:
            df_comp_charts['Dif_Venda'] = df_comp_charts['Venda Total_AT'] - df_comp_charts['Venda Total_ANT']
            df_comp_charts['Dif_Margem'] = df_comp_charts['Margem Bruta Total_AT'] - df_comp_charts['Margem Bruta Total_ANT']
            
            def gerar_tabela(df, col, titulo):
                html = f"<h4 style='color: #2c3e50; border-bottom: 1px solid #ccc; padding-bottom: 5px; margin-top: 30px;'>{titulo}</h4><table style='width: 100%; border-collapse: collapse; margin-bottom: 20px;'>"
                for _, row in df[['Nome da Loja', col]].sort_values(col, ascending=False).iterrows():
                    val = row[col]
                    cor = "#009933" if val >= 0 else "#cc0000"
                    html += f"<tr><td style='padding: 8px; border-bottom: 1px solid #eee;'>{row['Nome da Loja']}</td><td style='padding: 8px; text-align: right; color: {cor}; font-weight: bold;'>{'+' if val>=0 else ''}{fmt_br(val)}</td></tr>"
                return html + "</table>"

            tabelas_html += gerar_tabela(df_comp_charts, 'Dif_Venda', "📊 Ranking: Diferença de Vendas")
            tabelas_html += gerar_tabela(df_comp_charts, 'Dif_Margem', "💰 Ranking: Diferença de Margem")
        
        msg = EmailMessage()
        msg['Subject'] = f'📊 Fechamento Executivo [{loja_selecionada}] - {dt_inicial} a {dt_final}'
        msg['From'] = remetente
        msg['To'] = destino
        
        corpo_html = f"""
        <html>
            <body style="font-family: Arial, sans-serif; color: #333; max-width: 800px; margin: auto; line-height: 1.6;">
                <h2 style="color: #2c3e50;">Resumo Operacional: {loja_selecionada}</h2>
                <p>Análise validada desde <b>{dt_inicial}</b> até <b>{dt_final}</b>.</p>
                {alerta_erros_html}
                <div style="background-color: #f8f9fa; padding: 20px; border-radius: 8px; border-left: 6px solid #1f77b4; margin-bottom: 30px;">
                    <h3 style="margin-top: 0; color: #2c3e50;">Resultados da Seleção</h3>
                    <p><b>Venda Total:</b> <span style="float: right;">{venda}</span></p>
                    <p><b>CMV Revenda:</b> <span style="float: right;">{cmv_rev}</span></p>
                    <p><b>CMV Requisição Líquido:</b> <span style="float: right;">{cmv_req}</span></p>
                    <hr style="border-top: 1px solid #ccc;">
                    <p style="font-size: 16px;"><b>Margem Bruta Total:</b> <span style="float: right;">{margem}</span></p>
                </div>
                <h3 style="color: #2c3e50;">📈 Principais KPIs</h3>
                <p><b>Venda/Dia Útil:</b> <span style="color: {'#009933' if '+' in var_vdu else '#cc0000'}; font-weight: bold;">{var_vdu}</span> vs Período Anterior.</p>
                <p><b>Margem Global:</b> <span style="color: {'#009933' if '+' in var_margem else '#cc0000'}; font-weight: bold;">{var_margem}</span> vs Período Anterior.</p>
                {tabelas_html}
                <div style="background-color: #eef2f5; padding: 15px; border-radius: 8px; text-align: center; margin-top: 40px;">
                    <p style="margin: 0; font-size: 14px; color: #555;"><b>Acesse o painel web para ver o Novo Módulo DRE (Forecast de Run-Rate).</b></p>
                </div>
            </body>
        </html>
        """
        msg.add_alternative(corpo_html, subtype='html')
        msg.add_attachment(anexo_excel, maintype='application', subtype='vnd.openxmlformats-officedocument.spreadsheetml.sheet', filename=f'Fechamento_{dt_final.replace("/", "-")}.xlsx')
        
        with smtplib.SMTP_SSL('smtp.gmail.com', 465) as smtp:
            smtp.login(remetente, senha)
            smtp.send_message(msg)
            
        return True, "Report Enviado sem imagens pesadas, 10x mais rápido!"
    except Exception as e:
        return False, f"Falha no e-mail: {str(e)}"


# === EXECUÇÃO DA INTERFACE PRINCIPAL ===
st.title("📊 Painel Executivo - Farmácia Eficácia")

df_geral = carregar_dados()

if df_geral.empty:
    st.warning("⚠️ Dados FCERTA ausentes. Execute o 'main.py' para popular a matriz de competência.")
    st.markdown("---")
    render_aba_conciliacao_fpna()
else:
    with st.sidebar:
        st.header("⚙️ Configurações")
        
        # Filtro de Unidade
        lojas_unicas = sorted(df_geral['Nome da Loja'].unique().tolist())
        loja_selecionada = st.selectbox("🏬 Filtrar por Unidade:", ["Toda a Rede"] + lojas_unicas)
        
        if loja_selecionada != "Toda a Rede": df_historico = df_geral[df_geral['Nome da Loja'] == loja_selecionada].copy()
        else: df_historico = df_geral.copy()
            
        periodos_cronologicos = df_historico['Data Fim'].drop_duplicates().tolist()
        opcoes_periodos = periodos_cronologicos[::-1]
        
        st.markdown("---")
        periodo_selecionado = st.selectbox("Selecione o Período Base (Atual):", opcoes_periodos)
        
        try:
            dt_base = pd.to_datetime(periodo_selecionado, format="%d/%m/%Y")
            str_alvo = (dt_base - relativedelta(months=1)).strftime("%d/%m/%Y")
            idx_sugerido = opcoes_periodos.index(str_alvo) if str_alvo in opcoes_periodos else (opcoes_periodos.index(periodo_selecionado) + 1 if len(opcoes_periodos) > 1 else 0)
        except:
            idx_sugerido = 1 if len(opcoes_periodos) > 1 else 0
            
        idx_sugerido = min(idx_sugerido, len(opcoes_periodos) - 1)
        periodo_anterior = st.selectbox("Selecione o Período de Comparação:", opcoes_periodos, index=idx_sugerido)
        
        modo_auditoria = st.toggle("🔎 Ativar Modo Auditoria (Tabelas)")
        
        st.markdown("---")
        st.markdown(f"### 📌 Resumo Fixo ({loja_selecionada})")
        df_atual = df_historico[df_historico['Data Fim'] == periodo_selecionado].copy()
        
        st.metric("Venda Total", fmt_br(df_atual['Venda Total'].sum(), precision=2))
        st.metric("CMV Revenda", fmt_br(df_atual['CMV Revenda'].sum(), precision=2))
        st.metric("CMV Requisição (Líquido)", fmt_br(df_atual['CMV Requisicao Final'].sum(), precision=2))
        st.markdown("---")
        
        df_ant = df_historico[df_historico['Data Fim'] == periodo_anterior].copy() if periodo_anterior else pd.DataFrame()
        
        if st.button("📧 Enviar Report Rápido (Tabelas)", use_container_width=True):
            if not periodo_anterior: st.error("Período inválido.")
            else:
                with st.spinner("Gerando E-mail Data-Driven..."):
                    sucesso, msg = enviar_email_executivo_html(df_atual, df_ant, periodo_selecionado, periodo_anterior, loja_selecionada)
                    if sucesso: st.success(msg)
                    else: st.error(msg)

    dicionario_de_graficos_tela = construir_graficos_tela(df_historico, df_atual, df_ant, periodo_selecionado, periodo_anterior, loja_selecionada)

    aba_matriz, aba_auditoria, aba_evolutivo, aba_caixa, aba_fpna, aba_forecast = st.tabs([
        "📋 Matriz Consolidada",
        "🚨 Auditoria e Alertas",
        "📈 Inteligência de Negócios (BI)",
        "💰 Fluxo de Caixa (Conta Azul)",
        "🏦 Conciliação Caixa (FP&A)",
        "🔮 Forecasting e DRE Projetada"
    ])

    with aba_matriz:
        df_tela = df_atual.copy()
        def formatar_celula(coluna, valor):
            if pd.isna(valor): return "-"
            if coluna == '% Desconto': return f"{valor * 100:,.0f}%"
            elif coluna == 'Markup Total': return f"{valor:,.2f}".replace('.', ',')
            elif coluna == 'Qtde Dias Uteis': return f"{valor:,.1f}".replace('.', ',')
            elif coluna in ['Filial de Origem', 'Semana do ano']: return str(int(valor))
            elif isinstance(valor, float) or isinstance(valor, int):
                if round(float(valor), 2) == 0: return "R$ -"
                return fmt_br(valor, precision=2)
            return valor
            
        df_mostrar = df_tela.drop(columns=['Data Fim DT', 'CMV Total', 'Mês/Ano'], errors='ignore')
        for c in df_mostrar.columns:
            if c not in ['Data inicial', 'Data Fim', 'Nome da Loja', 'CHECK1', 'CHECK2']:
                df_mostrar[c] = df_mostrar.apply(lambda row: formatar_celula(c, row[c]), axis=1)
        st.dataframe(df_mostrar, use_container_width=True, hide_index=True, height=int((len(df_mostrar) + 1.5) * 36))

    with aba_auditoria:
        df_ana = df_atual[df_atual['Deducao CMV ANA'] > 0]
        col1, col2 = st.columns(2)
        with col1:
            st.error("❌ ALERTA CRÍTICO: CMV Maior que a Venda")
            if not df_atual[df_atual['CHECK1'] == 'ERRO'].empty: st.dataframe(df_atual[df_atual['CHECK1'] == 'ERRO'][['Nome da Loja', 'Venda Revenda', 'CMV Revenda']], hide_index=True)
            if not df_atual[df_atual['CHECK2'] == 'ERRO'].empty: st.dataframe(df_atual[df_atual['CHECK2'] == 'ERRO'][['Nome da Loja', 'Venda Requisição', 'CMV Requisição']], hide_index=True)
            if df_atual[df_atual['CHECK1'] == 'ERRO'].empty and df_atual[df_atual['CHECK2'] == 'ERRO'].empty: st.success("Nenhum erro estrutural.")
        with col2:
            st.warning("⚠️ Deduções Aplicadas (CMV ANA)")
            if not df_ana.empty: st.dataframe(df_ana[['Nome da Loja', 'Deducao CMV ANA']], hide_index=True)
            else: st.success("Nenhuma anomalia aplicada.")

    with aba_evolutivo:
        if not dicionario_de_graficos_tela:
            st.info("Gráficos bloqueados. Selecione um período comparativo.")
        else:
            st.plotly_chart(dicionario_de_graficos_tela['fig1'], use_container_width=True)
            st.markdown("---")
            c_2, c_3 = st.columns(2)
            c_2.plotly_chart(dicionario_de_graficos_tela['fig2'], use_container_width=True)
            c_3.plotly_chart(dicionario_de_graficos_tela['fig3'], use_container_width=True)
            st.markdown("---")
            c_4, c_5 = st.columns(2)
            c_4.plotly_chart(dicionario_de_graficos_tela['fig4'], use_container_width=True)
            c_5.plotly_chart(dicionario_de_graficos_tela['fig5'], use_container_width=True)
            st.markdown("---")
            c_6, c_7 = st.columns(2)
            c_6.plotly_chart(dicionario_de_graficos_tela['fig6'], use_container_width=True)
            c_7.plotly_chart(dicionario_de_graficos_tela['fig7'], use_container_width=True)
            st.markdown("---")
            c_8, c_9 = st.columns(2)
            c_8.plotly_chart(dicionario_de_graficos_tela['fig8'], use_container_width=True)
            c_9.plotly_chart(dicionario_de_graficos_tela['fig9'], use_container_width=True)
            st.markdown("---")
            c_10, c_11 = st.columns(2)
            c_10.plotly_chart(dicionario_de_graficos_tela['fig10'], use_container_width=True)
            c_11.plotly_chart(dicionario_de_graficos_tela['fig11'], use_container_width=True)

    with aba_caixa:
        df_caixa = carregar_dados_caixa()
        if df_caixa.empty:
            st.info("Nenhum dado de caixa encontrado. Execute o pipeline Conta Azul via main.py.")
        else:
            meses_caixa = sorted(df_caixa['Mês/Ano'].unique(), key=lambda m: pd.to_datetime(m, format='%m/%Y'))
            mes_caixa = st.selectbox("Mês/Ano (Regime de Caixa):", meses_caixa, key="mes_caixa")
            df_mes_caixa = df_caixa[df_caixa['Mês/Ano'] == mes_caixa].copy()

            # Cards: totais realizados linha a linha (ex-transferências), com fallback legado
            row_ent = df_mes_caixa[df_mes_caixa['Macro_Categoria'] == '_TOTAL_ENTRADAS']
            row_sai = df_mes_caixa[df_mes_caixa['Macro_Categoria'] == '_TOTAL_SAIDAS']
            df_dre = df_mes_caixa[
                ~df_mes_caixa['Macro_Categoria'].isin(['_TOTAL_ENTRADAS', '_TOTAL_SAIDAS', 'TRANSFERENCIAS'])
            ].copy()
            if not row_ent.empty:
                receitas = float(row_ent['Valor (R$)'].iloc[0])
            else:
                receitas = float(df_dre.loc[df_dre['Valor (R$)'] > 0, 'Valor (R$)'].sum())
            if not row_sai.empty:
                despesas = abs(float(row_sai['Valor (R$)'].iloc[0]))
            else:
                despesas = abs(float(df_dre.loc[df_dre['Valor (R$)'] < 0, 'Valor (R$)'].sum()))
            saldo = receitas - despesas

            transf = df_mes_caixa[df_mes_caixa['Macro_Categoria'] == 'TRANSFERENCIAS']
            net_transf = float(transf['Valor (R$)'].sum()) if not transf.empty else 0.0

            c1, c2, c3 = st.columns(3)
            c1.metric("Receita realizada", fmt_br(receitas, prefix="R$", precision=2))
            c2.metric("Despesas realizadas", fmt_br(despesas, prefix="R$", precision=2))
            c3.metric("Saldo do Mês (ex-transf.)", fmt_br(saldo, prefix="R$", precision=2))
            if not transf.empty:
                st.caption(
                    f"Transferências internas excluídas dos totais "
                    f"(líquido no mês: {fmt_br(net_transf, prefix='R$', precision=2)})."
                )

            fig_caixa = px.bar(
                df_dre,
                x='Macro_Categoria',
                y='Valor (R$)',
                color='Valor (R$)',
                color_continuous_scale=['#EF553B', '#636EFA', '#00CC96'],
                text=df_dre['Valor (R$)'].apply(lambda x: fmt_br(x, prefix="R$", precision=2)),
                title=f"DRE de Caixa — {mes_caixa}",
            )
            fig_caixa.update_layout(xaxis_tickangle=-45, coloraxis_showscale=False)
            st.plotly_chart(fig_caixa, use_container_width=True)

            df_listagem = df_dre[['Macro_Categoria', 'Valor (R$)']].copy()
            df_listagem['Valor'] = df_listagem['Valor (R$)'].apply(
                lambda x: fmt_br(x, prefix="R$", precision=2)
            )
            st.dataframe(
                df_listagem[['Macro_Categoria', 'Valor']],
                use_container_width=True,
                hide_index=True,
            )

    with aba_fpna:
        render_aba_conciliacao_fpna()

    # === ABA FORECASTING E DRE PROJETADA ===
    with aba_forecast:
        st.info("💡 Aqui o sistema separa a Estatística Pura (Meses Cheios Históricos) da Modelagem Financeira Avançada (DRE de Run-Rate com preenchimento de variáveis).")
        
        # 1. ESTATÍSTICA DE MESES CHEIOS
        st.subheader("1. Análise Estatística (Histórico Oficial)")
        omitir_ultimo = st.toggle("✂️ Omitir Último Mês da Análise (Usar se o mês atual estiver incompleto)")
        
        idx_max = df_historico.groupby(['Nome da Loja', 'Mês/Ano'])['Data Fim DT'].idxmax()
        df_meses_cheios = df_historico.loc[idx_max].copy()
        
        df_agrupado_mes = df_meses_cheios.groupby('Mês/Ano').agg({
            'Venda Total': 'sum', 'Margem Bruta Total': 'sum', 'Data Fim DT': 'max'
        }).reset_index().sort_values('Data Fim DT')
        
        if omitir_ultimo and len(df_agrupado_mes) > 1: df_agrupado_mes = df_agrupado_mes.iloc[:-1]
        df_agrupado_mes['Mês_Exibicao'] = df_agrupado_mes['Data Fim DT'].dt.strftime('%m/%Y')
        
        if len(df_agrupado_mes) < 2:
            st.warning("É necessário histórico de pelo menos 2 meses.")
        else:
            fig_meses = go.Figure()
            fig_meses.add_trace(go.Bar(x=df_agrupado_mes['Mês_Exibicao'], y=df_agrupado_mes['Venda Total'], name='Venda Total', text=df_agrupado_mes['Venda Total'].apply(lambda x: fmt_br(x)), textposition='auto', marker_color='#1f77b4'))
            fig_meses.add_trace(go.Bar(x=df_agrupado_mes['Mês_Exibicao'], y=df_agrupado_mes['Margem Bruta Total'], name='Margem Bruta', text=df_agrupado_mes['Margem Bruta Total'].apply(lambda x: fmt_br(x)), textposition='auto', marker_color='#00CC96'))
            fig_meses.update_layout(barmode='group', xaxis_title="Mês Oficial", yaxis_title="Reais (R$)")
            st.plotly_chart(fig_meses, use_container_width=True)
            
            if len(df_agrupado_mes) >= 3:
                y_vendas = df_agrupado_mes['Venda Total'].tolist()
                x_num = list(range(len(y_vendas)))
                slope, intercept, _, _, _ = linregress(x_num, y_vendas)
                
                x_futuro, y_futuro_reg = [], []
                ultima_data = df_agrupado_mes['Data Fim DT'].iloc[-1]
                for i in range(1, 3):
                    x_futuro.append((ultima_data + relativedelta(months=i)).strftime('%m/%Y'))
                    y_futuro_reg.append(intercept + slope * (len(y_vendas) - 1 + i))
                
                x_completo = df_agrupado_mes['Mês_Exibicao'].tolist() + x_futuro
                y_tendencia = [intercept + slope * i for i in x_num] + y_futuro_reg
                
                fig_forecast = go.Figure()
                fig_forecast.add_trace(go.Scatter(x=df_agrupado_mes['Mês_Exibicao'], y=y_vendas, mode='lines+markers+text', name='Realizado', line=dict(color='#1f77b4', width=3), text=[fmt_br(v) for v in y_vendas], textposition='top center'))
                fig_forecast.add_trace(go.Scatter(x=x_completo, y=y_tendencia, mode='lines', name='Regressão Linear', line=dict(color='#FF8C00', width=2, dash='dash')))
                fig_forecast.add_trace(go.Scatter(x=x_futuro, y=y_futuro_reg, mode='markers+text', name='Projeção', marker=dict(color='#FF8C00', size=12), text=[fmt_br(v) for v in y_futuro_reg], textposition='bottom center'))
                st.plotly_chart(fig_forecast, use_container_width=True)

        st.markdown("---")
        
        # 2. DRE GERENCIAL DE RUN-RATE (DRIVER BASED)
        st.subheader("2. Simulador DRE Projetada (Run-Rate)")
        st.caption(f"Aplicando ritmo atual ({periodo_selecionado}) e quebras do Último Trimestre.")
        
        # Lógica para encontrar os 3 meses do Último Trimestre
        mes_atual_str = dt_base.strftime('%m/%Y')
        ultimos_3_meses = [(dt_base - relativedelta(months=i)).strftime('%m/%Y') for i in range(1, 4)]
        df_trimestre = df_meses_cheios[df_meses_cheios['Mês/Ano'].isin(ultimos_3_meses)]
        
        # Extração dos Dados Básicos (Atuais e do Trimestre)
        dias_uteis_periodo = df_atual['Qtde Dias Uteis'].max()
        faturamento_atual = (df_atual['Venda Revenda'].sum() + df_atual['Venda Requisição'].sum()) - (df_atual['DESC VER'].sum() + df_atual['DESC REQ'].sum())
        cmv_req_atual = df_atual['CMV Requisicao Final'].sum()
        cmv_rev_atual = df_atual['CMV Revenda'].sum()
        
        fat_trimestre = (df_trimestre['Venda Revenda'].sum() + df_trimestre['Venda Requisição'].sum()) - (df_trimestre['DESC VER'].sum() + df_trimestre['DESC REQ'].sum())
        cmv_req_trimestre = df_trimestre['CMV Requisicao Final'].sum()
        cmv_rev_trimestre = df_trimestre['CMV Revenda'].sum()
        
        # Painel de Inputs Manuais (Porque os dados ainda não existem na base)
        with st.expander("⚙️ Preencher Variáveis Faltantes (Trimestre e DRE)", expanded=True):
            col1, col2, col3 = st.columns(3)
            with col1:
                st.markdown("**Variáveis do Trimestre**")
                csp_mani_tri = st.number_input("CSP Manipulação Último Tri (R$):", value=0.0)
                cmv_ind_tri = st.number_input("CMV Industrializado Último Tri (R$):", value=0.0)
                rec_total_tri = st.number_input("Recebimento Total Último Tri (R$):", value=0.0)
                dias_uteis_mes = st.number_input("Dias Úteis Totais deste Mês:", value=22, min_value=1)
            with col2:
                st.markdown("**% Despesas Variáveis (ROB)**")
                p_mkt_dig = st.number_input("% Marketing Digital:", value=2.0) / 100
                p_imp = st.number_input("% Impostos (PIS/COFINS/ISS/ICMS):", value=8.5) / 100
                p_postais = st.number_input("% Despesas Postais:", value=1.0) / 100
                p_comissao = st.number_input("% Comissão Vendas:", value=3.0) / 100
                p_cartao = st.number_input("% Taxa Cartão:", value=2.5) / 100
                p_mkt_parc = st.number_input("% Mkt Parceiros:", value=1.0) / 100
                p_dev = st.number_input("% Devoluções:", value=0.5) / 100
            with col3:
                st.markdown("**Despesas Fixas e Outros**")
                fixo_pessoal = st.number_input("Pessoal + Encargos + Terceiros (R$):", value=0.0)
                fixo_infra = st.number_input("Aluguel/Luz/Gerais/Transporte (R$):", value=0.0)
                fixo_outros = st.number_input("Mkt Sazonal/Bens/Tarifas (R$):", value=0.0)
                depreciacao = st.number_input("Depreciação (R$):", value=0.0)
                p_ir_csll = st.number_input("% IR e CSLL:", value=4.0) / 100
                rec_fin = st.number_input("Receita Financeira (R$):", value=0.0)
                desp_fin = st.number_input("Despesas Financeiras (R$):", value=0.0)
                p_juros_ant = st.number_input("% Juros Antecipação:", value=1.5) / 100

        if st.button("🚀 Calcular Forecast (DRE)", type="primary"):
            if dias_uteis_periodo == 0: st.error("Erro: Período Atual tem 0 Dias Úteis mapeados.")
            else:
                # O MOTOR DO FORECAST (RUN-RATE)
                fc_cmv_req = (cmv_req_atual / dias_uteis_periodo) * dias_uteis_mes
                fc_cmv_rev = (cmv_rev_atual / dias_uteis_periodo) * dias_uteis_mes
                fc_recebimento = (faturamento_atual / dias_uteis_periodo) * dias_uteis_mes
                
                dif_cmv_req = (csp_mani_tri / cmv_req_trimestre) - 1 if cmv_req_trimestre > 0 else 0
                dif_cmv_rev = (cmv_ind_tri / cmv_rev_trimestre) - 1 if cmv_rev_trimestre > 0 else 0
                dif_recebimento = (rec_total_tri / fat_trimestre) - 1 if fat_trimestre > 0 else 0
                
                # Montagem da DRE (Custos e Despesas são Negativos para a soma final bater)
                rob = (1 + dif_recebimento) * fc_recebimento
                cmv_mat = - (1 + dif_cmv_rev) * fc_cmv_rev
                csp_mat = - (1 + dif_cmv_req) * fc_cmv_req
                
                mkt_dig = - (rob * p_mkt_dig)
                impostos = - (rob * p_imp)
                postais = - (rob * p_postais)
                comissao = - (rob * p_comissao)
                cartao = - (rob * p_cartao)
                mkt_parc = - (rob * p_mkt_parc)
                dev = - (rob * p_dev)
                
                gasto_variavel = cmv_mat + csp_mat + mkt_dig + impostos + postais + comissao + cartao + mkt_parc + dev
                margem_contrib = rob + gasto_variavel
                
                gasto_fixo = - (fixo_pessoal + fixo_infra + fixo_outros)
                ebitda = margem_contrib + gasto_fixo
                
                ir_csll = - (rob * p_ir_csll)
                juros_ant = - (rob * p_juros_ant)
                
                lucro_liquido = ebitda - depreciacao + ir_csll + rec_fin - desp_fin + juros_ant
                markup = rob / abs(cmv_mat + csp_mat) if (cmv_mat + csp_mat) != 0 else 0
                
                # Montagem da Tabela Visual da DRE
                linhas_dre = [
                    {"Conta": "Receita Operacional Bruta (ROB)", "Valor": rob, "Dif % (Trimestre)": f"{dif_recebimento*100:.1f}%"},
                    {"Conta": "(-) CMV Materiais", "Valor": cmv_mat, "Dif % (Trimestre)": f"{dif_cmv_rev*100:.1f}%"},
                    {"Conta": "(-) CSP Materiais", "Valor": csp_mat, "Dif % (Trimestre)": f"{dif_cmv_req*100:.1f}%"},
                    {"Conta": "(-) Mkt Digital", "Valor": mkt_dig, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Impostos s/ Venda", "Valor": impostos, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Despesas Postais", "Valor": postais, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Comissão", "Valor": comissao, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Taxa de Cartão", "Valor": cartao, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Mkt Parceiros", "Valor": mkt_parc, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Devoluções", "Valor": dev, "Dif % (Trimestre)": "-"},
                    {"Conta": "(=) Gasto Variável Total", "Valor": gasto_variavel, "Dif % (Trimestre)": "-"},
                    {"Conta": "(=) MARGEM DE CONTRIBUIÇÃO", "Valor": margem_contrib, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Gasto Fixo Total", "Valor": gasto_fixo, "Dif % (Trimestre)": "-"},
                    {"Conta": "(=) EBITDA", "Valor": ebitda, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Depreciação", "Valor": -depreciacao, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) IR e CSLL", "Valor": ir_csll, "Dif % (Trimestre)": "-"},
                    {"Conta": "(+) Receita Financeira", "Valor": rec_fin, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Despesas Financeiras", "Valor": -desp_fin, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Juros Antecipação", "Valor": juros_ant, "Dif % (Trimestre)": "-"},
                    {"Conta": "(=) LUCRO LÍQUIDO", "Valor": lucro_liquido, "Dif % (Trimestre)": "-"},
                    {"Conta": "📊 MARKUP GERAL (Multiplicador)", "Valor": markup, "Dif % (Trimestre)": "-"}
                ]
                
                df_dre = pd.DataFrame(linhas_dre)
                
                # Formatando a tabela
                def estilizador_dre(val):
                    if isinstance(val, float):
                        if val == markup: return f"{val:.2f}x"
                        return fmt_br(val)
                    return val
                
                df_dre['Valor Projetado'] = df_dre['Valor'].apply(estilizador_dre)
                st.markdown("### 📄 Demonstração de Resultado (Projeção)")
                st.dataframe(df_dre[['Conta', 'Valor Projetado', 'Dif % (Trimestre)']], use_container_width=True, hide_index=True)