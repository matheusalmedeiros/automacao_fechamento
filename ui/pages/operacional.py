"""Módulo B — Visão Operacional (BI + Matriz + Auditoria + Tutorial POP)."""
from __future__ import annotations

import html
from typing import Callable, Dict, Optional

import pandas as pd
import plotly.express as px
import streamlit as st
from dateutil.relativedelta import relativedelta

from src.config import FILIAIS_PROCESSAMENTO, NOMES_FILIAIS
from ui.components import ef_card, kpi_card, pill, section_header
from ui.export_excel import download_excel_button
from ui.raw_alerts import render_alerta_cmv_ana_raw
from ui.theme import DANGER, FOREST, SUCCESS, aplicar_tema_plotly, estilo_linha_stenix

METRICAS_VAR = [
    ("Venda Total", True),
    ("Margem Bruta Total", True),
    ("CMV Total", True),
    ("Desconto Total", True),
    ("Markup Total", False),
    ("Venda/DU", True),
]

COLS_STICKY = [
    "Nome da Loja",
    "Venda Total",
    "Margem Bruta Total",
    "CMV Total",
    "Markup Total",
    "Venda/DU",
]

METRICAS_CMV = [
    ("CMV Total", True),
    ("CMV Revenda", True),
    ("CMV Requisição", True),
    ("CMV Requisicao Final", True),
    ("Deducao CMV ANA", True),
]

COLS_CMV = [
    "Nome da Loja",
    "Filial de Origem",
    "Venda Revenda",
    "CMV Revenda",
    "Venda Requisição",
    "CMV Requisição",
    "Deducao CMV ANA",
    "CMV Requisicao Final",
    "CMV Total",
    "CHECK1",
    "CHECK2",
]

JANELAS_FIG1 = ["Dia", "Semana", "Mês", "3 meses", "6 meses", "Ano", "Todo período"]

_MESES_PT = (
    "Janeiro",
    "Fevereiro",
    "Março",
    "Abril",
    "Maio",
    "Junho",
    "Julho",
    "Agosto",
    "Setembro",
    "Outubro",
    "Novembro",
    "Dezembro",
)
# Nomes da planilha contábil (não altera NOMES_FILIAIS do restante do BI).
ALIAS_CMV_LOJA = {
    4: "Entrega",
    5: "Amostras",
    38: "Revenda",
    55: "Eldorado",
}


def _formatar_celula(coluna, valor, fmt_br: Callable):
    if pd.isna(valor):
        return "-"
    if coluna == "% Desconto":
        return f"{valor * 100:,.0f}%"
    if coluna == "Markup Total":
        return f"{valor:,.2f}".replace(".", ",")
    if coluna == "Qtde Dias Uteis":
        return f"{valor:,.1f}".replace(".", ",")
    if coluna in ["Filial de Origem", "Semana do ano"]:
        return str(int(valor))
    if isinstance(valor, (float, int)):
        if round(float(valor), 2) == 0:
            return "R$ -"
        return fmt_br(valor, precision=2)
    return valor


def _delta_pct(atual: float, anterior: float) -> str:
    if anterior == 0:
        return "—" if atual == 0 else "n/a"
    pct = (atual / anterior - 1) * 100
    sinal = "+" if pct > 0 else ""
    return f"{sinal}{pct:,.1f}%".replace(".", ",")


def _garantir_cmv_total(df: pd.DataFrame) -> pd.DataFrame:
    """Garante CMV Total = Revenda + Requisição Final sem alterar o DataFrame original."""
    if df is None or df.empty:
        return df
    if "CMV Total" in df.columns:
        return df
    out = df.copy()
    rev = out["CMV Revenda"] if "CMV Revenda" in out.columns else 0.0
    req = out["CMV Requisicao Final"] if "CMV Requisicao Final" in out.columns else 0.0
    out["CMV Total"] = rev + req
    return out


def _nome_cmv_loja(filial, nome_df: str = "") -> str:
    try:
        f = int(filial)
    except (TypeError, ValueError):
        return str(nome_df or "").strip()
    if f in ALIAS_CMV_LOJA:
        return ALIAS_CMV_LOJA[f]
    nome = str(nome_df or "").strip()
    if nome:
        return nome
    return NOMES_FILIAIS.get(f, f"Filial {f}")


def _titulo_cmv_contabilidade(df_atual: pd.DataFrame) -> str:
    """Título 'Custo Mercadorias Vendidas - {Mês} {Ano}' a partir da Data Fim."""
    dt = None
    if df_atual is not None and not df_atual.empty:
        if "Data Fim DT" in df_atual.columns:
            serie = pd.to_datetime(df_atual["Data Fim DT"], errors="coerce").dropna()
            if not serie.empty:
                dt = serie.max()
        if dt is None and "Data Fim" in df_atual.columns:
            serie = pd.to_datetime(df_atual["Data Fim"], dayfirst=True, errors="coerce").dropna()
            if not serie.empty:
                dt = serie.max()
    if dt is None or pd.isna(dt):
        return "Custo Mercadorias Vendidas"
    mes = _MESES_PT[int(dt.month) - 1]
    return f"Custo Mercadorias Vendidas - {mes} {int(dt.year)}"


def _fmt_rs_contabil(valor, fmt_br: Callable) -> str:
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return "R$ -"
    try:
        num = float(valor)
    except (TypeError, ValueError):
        return "R$ -"
    if round(num, 2) == 0:
        return "R$ -"
    return fmt_br(num, precision=2)


def _df_cmv_contabilidade(df_atual: pd.DataFrame) -> pd.DataFrame:
    """Quadro CMV no layout da planilha: LOJA, REVENDA, MANIPULADO, AJUSTE, TOTAL CMV."""
    cols = ["LOJA", "REVENDA", "MANIPULADO", "AJUSTE", "TOTAL CMV"]
    if df_atual is None or df_atual.empty:
        return pd.DataFrame(columns=cols)

    src = df_atual.copy()
    if "Filial de Origem" not in src.columns:
        src["Filial de Origem"] = pd.NA
    src["Filial de Origem"] = pd.to_numeric(src["Filial de Origem"], errors="coerce")
    for c in ("CMV Revenda", "CMV Requisição", "Deducao CMV ANA"):
        if c not in src.columns:
            src[c] = 0.0
        src[c] = pd.to_numeric(src[c], errors="coerce").fillna(0.0)
    if "Nome da Loja" not in src.columns:
        src["Nome da Loja"] = ""

    agg = (
        src.groupby("Filial de Origem", dropna=False)
        .agg(
            {
                "Nome da Loja": "first",
                "CMV Revenda": "sum",
                "CMV Requisição": "sum",
                "Deducao CMV ANA": "sum",
            }
        )
        .reset_index()
    )

    n_filiais = agg["Filial de Origem"].nunique(dropna=True)
    if n_filiais != 1:
        roster = pd.DataFrame({"Filial de Origem": list(FILIAIS_PROCESSAMENTO)})
        agg = roster.merge(agg, on="Filial de Origem", how="outer")
        agg["CMV Revenda"] = agg["CMV Revenda"].fillna(0.0)
        agg["CMV Requisição"] = agg["CMV Requisição"].fillna(0.0)
        agg["Deducao CMV ANA"] = agg["Deducao CMV ANA"].fillna(0.0)
        agg["Nome da Loja"] = agg["Nome da Loja"].fillna("")

    agg = agg.sort_values(by=["Filial de Origem"], na_position="last")
    lojas = [
        _nome_cmv_loja(row["Filial de Origem"], row.get("Nome da Loja", ""))
        for _, row in agg.iterrows()
    ]
    rev = agg["CMV Revenda"].astype(float)
    man = agg["CMV Requisição"].astype(float)
    aj = agg["Deducao CMV ANA"].astype(float)
    out = pd.DataFrame(
        {
            "LOJA": lojas,
            "REVENDA": rev.values,
            "MANIPULADO": man.values,
            "AJUSTE": aj.values,
            "TOTAL CMV": (rev + man - aj).values,
        }
    )
    total = pd.DataFrame(
        [
            {
                "LOJA": "TOTAL",
                "REVENDA": float(out["REVENDA"].sum()),
                "MANIPULADO": float(out["MANIPULADO"].sum()),
                "AJUSTE": float(out["AJUSTE"].sum()),
                "TOTAL CMV": float(out["TOTAL CMV"].sum()),
            }
        ]
    )
    return pd.concat([out, total], ignore_index=True)


def _html_quadro_cmv_contabilidade(df_cmv: pd.DataFrame, titulo: str, fmt_br: Callable) -> str:
    money_cols = ("REVENDA", "MANIPULADO", "AJUSTE", "TOTAL CMV")
    thead = "".join(f"<th>{html.escape(c)}</th>" for c in ("LOJA", *money_cols))
    rows = []
    for _, row in df_cmv.iterrows():
        is_total = str(row["LOJA"]) == "TOTAL"
        cls = ' class="ef-cmv-contab-total"' if is_total else ""
        tds = [f"<td>{html.escape(str(row['LOJA']))}</td>"]
        for c in money_cols:
            tds.append(f"<td>{html.escape(_fmt_rs_contabil(row[c], fmt_br))}</td>")
        rows.append(f"<tr{cls}>{''.join(tds)}</tr>")
    return (
        f'<div class="ef-cmv-contab">'
        f'<div class="ef-cmv-contab-title">{html.escape(titulo)}</div>'
        f"<table><thead><tr>{thead}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
        f"</div>"
    )


def _render_quadro_cmv_contabilidade(df_atual: pd.DataFrame, fmt_br: Callable, df_cmv: pd.DataFrame) -> None:
    titulo = _titulo_cmv_contabilidade(df_atual)
    with ef_card():
        if df_cmv is None or df_cmv.empty:
            st.markdown(
                f'<div class="ef-cmv-contab"><div class="ef-cmv-contab-title">'
                f"{html.escape(titulo)}</div></div>",
                unsafe_allow_html=True,
            )
            st.info("Sem dados de CMV para o período.")
            return
        st.markdown(_html_quadro_cmv_contabilidade(df_cmv, titulo, fmt_br), unsafe_allow_html=True)


def _agregar_metrica_comparativo(df: Optional[pd.DataFrame], col: str) -> float:
    """Agrega métrica respeitando razões ponderadas (Markup Total e Venda/DU)."""
    if df is None or df.empty:
        return 0.0
    if col == "Markup Total":
        venda = (
            float(pd.to_numeric(df["Venda Total"], errors="coerce").fillna(0.0).sum())
            if "Venda Total" in df.columns
            else 0.0
        )
        if "CMV Total" in df.columns:
            cmv = float(pd.to_numeric(df["CMV Total"], errors="coerce").fillna(0.0).sum())
        else:
            rev = (
                float(pd.to_numeric(df["CMV Revenda"], errors="coerce").fillna(0.0).sum())
                if "CMV Revenda" in df.columns
                else 0.0
            )
            req = (
                float(pd.to_numeric(df["CMV Requisicao Final"], errors="coerce").fillna(0.0).sum())
                if "CMV Requisicao Final" in df.columns
                else 0.0
            )
            cmv = rev + req
        return (venda / cmv) if cmv > 0 else 0.0
    if col == "Venda/DU":
        venda = (
            float(pd.to_numeric(df["Venda Total"], errors="coerce").fillna(0.0).sum())
            if "Venda Total" in df.columns
            else 0.0
        )
        du = (
            float(pd.to_numeric(df["Qtde Dias Uteis"], errors="coerce").fillna(0.0).max())
            if "Qtde Dias Uteis" in df.columns
            else 0.0
        )
        return (venda / du) if du > 0 else 0.0
    if col not in df.columns:
        return 0.0
    return float(pd.to_numeric(df[col], errors="coerce").fillna(0.0).sum())


def _matriz_comparativo_destaque(
    df_atual: pd.DataFrame,
    df_ant: pd.DataFrame,
    fmt_br: Callable,
    calcular_variacao_fn: Optional[Callable],
    metricas: Optional[list] = None,
) -> pd.DataFrame:
    """Tabela só com Δ% / diferenças-chave (topo da aba Matriz / CMV)."""
    rows = []
    for col, _ in (metricas or METRICAS_VAR):
        if col not in df_atual.columns:
            continue
        at = _agregar_metrica_comparativo(df_atual, col)
        ant = _agregar_metrica_comparativo(df_ant, col)
        if calcular_variacao_fn:
            delta = calcular_variacao_fn(at, ant)
        else:
            delta = _delta_pct(at, ant)
        rows.append(
            {
                "Métrica": col,
                "Atual": fmt_br(at, precision=2) if col != "Markup Total" else f"{at:,.2f}".replace(".", ","),
                "Anterior": fmt_br(ant, precision=2) if col != "Markup Total" else f"{ant:,.2f}".replace(".", ","),
                "Δ%": delta,
                "Δ valor": fmt_br(at - ant, precision=2) if col != "Markup Total" else f"{(at - ant):,.2f}".replace(".", ","),
            }
        )
    return pd.DataFrame(rows)


def _matriz_com_variacao(
    df_atual: pd.DataFrame,
    df_ant: pd.DataFrame,
    fmt_br: Callable,
) -> pd.DataFrame:
    cols_base = [c for c in df_atual.columns if c not in ("Data Fim DT", "CMV Total", "Mês/Ano")]
    df_show = df_atual[cols_base].copy() if cols_base else df_atual.copy()

    if df_ant is None or df_ant.empty or "Nome da Loja" not in df_atual.columns:
        for c in df_show.columns:
            if c not in ["Data inicial", "Data Fim", "Nome da Loja", "CHECK1", "CHECK2"]:
                df_show[c] = df_show.apply(lambda row, col=c: _formatar_celula(col, row[col], fmt_br), axis=1)
        return df_show

    ant = df_ant.set_index("Nome da Loja")
    for col, _ in METRICAS_VAR:
        if col not in df_atual.columns or col not in df_ant.columns:
            continue
        vars_pct = []
        for _, row in df_atual.iterrows():
            loja = row["Nome da Loja"]
            atual = float(row[col]) if pd.notna(row[col]) else 0.0
            anterior = float(ant.loc[loja, col]) if loja in ant.index and pd.notna(ant.loc[loja, col]) else 0.0
            vars_pct.append(_delta_pct(atual, anterior))
        df_show[f"Δ% {col}"] = vars_pct

    for c in list(df_show.columns):
        if c.startswith("Δ%") or c in ["Data inicial", "Data Fim", "Nome da Loja", "CHECK1", "CHECK2"]:
            continue
        df_show[c] = df_show.apply(lambda row, col=c: _formatar_celula(col, row[col], fmt_br), axis=1)
    return df_show


def _estilo_variacao(df: pd.DataFrame):
    cols_delta = [c for c in df.columns if c.startswith("Δ%") or c == "Δ%"]
    if not cols_delta:
        return df

    from ui.theme import SUCCESS, DANGER

    def _color_cell(val):
        if not isinstance(val, str) or val in ("—", "n/a", ""):
            return ""
        if val.startswith("+"):
            return f"background-color: #E8F5E9; color: {SUCCESS}; font-weight: 600"
        if val.startswith("-"):
            return f"background-color: #FEE2E2; color: {DANGER}; font-weight: 600"
        return ""

    try:
        return df.style.map(_color_cell, subset=cols_delta)
    except Exception:
        return df


def _painel_sticky_keys(df_atual: pd.DataFrame, fmt_br: Callable) -> None:
    cols = [c for c in COLS_STICKY if c in df_atual.columns]
    if not cols:
        return
    with ef_card():
        st.markdown(
            '<div class="ef-sticky-keys-title">Colunas-chave (sempre visíveis)</div>',
            unsafe_allow_html=True,
        )
        st.caption(
            "Painel fixo com as métricas principais do período atual. "
            "A matriz completa abaixo rola com todas as colunas — o Streamlit não congela colunas nativamente."
        )
        sticky = df_atual[cols].copy()
        for c in sticky.columns:
            if c == "Nome da Loja":
                continue
            sticky[c] = sticky.apply(lambda row, col=c: _formatar_celula(col, row[col], fmt_br), axis=1)
        st.dataframe(
            sticky,
            use_container_width=True,
            hide_index=True,
            height=min(280, int((len(sticky) + 1.5) * 36)),
        )


def _filtrar_janela_vdu(df: pd.DataFrame, janela: str) -> pd.DataFrame:
    if df is None or df.empty or janela == "Todo período":
        return df
    df = df.copy()
    df["Data Fim DT"] = pd.to_datetime(df["Data Fim DT"], errors="coerce")
    df = df.dropna(subset=["Data Fim DT"]).sort_values("Data Fim DT")
    if df.empty:
        return df
    last = df["Data Fim DT"].max()
    mapa = {
        "Dia": relativedelta(days=0),
        "Semana": relativedelta(days=7),
        "Mês": relativedelta(months=1),
        "3 meses": relativedelta(months=3),
        "6 meses": relativedelta(months=6),
        "Ano": relativedelta(months=12),
    }
    delta = mapa.get(janela)
    if delta is None:
        return df
    if janela == "Dia":
        return df.iloc[[-1]]
    inicio = last - delta
    return df[df["Data Fim DT"] >= inicio]


def _render_fig1(figs: Dict, fmt_br: Callable) -> pd.DataFrame:
    df_vdu = figs.get("_df_vdu")
    var_vdu = figs.get("_var_vdu", "")
    if df_vdu is None or (isinstance(df_vdu, pd.DataFrame) and df_vdu.empty):
        st.info("Sem série histórica de Venda/DU.")
        return pd.DataFrame()

    janela = st.selectbox(
        "Janela do gráfico 1 (Venda/DU)",
        JANELAS_FIG1,
        index=JANELAS_FIG1.index("3 meses"),
        key="ops_fig1_janela",
        help="Filtra os pontos relativamente ao último Data Fim da série.",
    )
    df_plot = _filtrar_janela_vdu(df_vdu, janela)
    vals = df_plot["Venda/DU"].tolist()
    posicoes = []
    for idx, val in enumerate(vals):
        prev_v = vals[idx - 1] if idx > 0 else val
        next_v = vals[idx + 1] if idx + 1 < len(vals) else val
        if idx > 0 and posicoes[-1] == "top center" and val <= prev_v:
            posicoes.append("bottom center")
        elif idx > 0 and posicoes[-1] == "bottom center" and val >= prev_v:
            posicoes.append("top center")
        elif val < prev_v and val <= next_v:
            posicoes.append("bottom center")
        else:
            posicoes.append("top center" if idx % 2 == 0 else "bottom center")
    fig1 = px.line(
        df_plot,
        x="Data Fim",
        y="Venda/DU",
        markers=True,
        text=df_plot["Venda/DU"].apply(lambda x: fmt_br(x) if pd.notna(x) else ""),
        title=f"1. Venda/DU · {janela} · Δ {var_vdu}",
        color_discrete_sequence=[FOREST],
    )
    fig1.update_traces(textposition=posicoes, cliponaxis=False)
    estilo_linha_stenix(fig1)
    y_valid = [float(v) for v in vals if pd.notna(v)]
    if y_valid:
        y_min, y_max = min(y_valid), max(y_valid)
        y_pad = max((y_max - y_min) * 0.22, abs(y_max) * 0.06, 1.0)
        fig1.update_yaxes(range=[max(0.0, y_min - y_pad), y_max + y_pad])
    fig1.update_xaxes(range=[-0.45, max(len(df_plot) - 0.55, 0.5)])
    fig1.update_layout(xaxis_title="", yaxis_title="", margin=dict(l=40, r=55, t=55, b=40))
    aplicar_tema_plotly(fig1)
    st.plotly_chart(fig1, use_container_width=True)
    return df_plot


def _render_tutorial_pop() -> None:
    with ef_card():
        st.markdown("#### Tutorial POP — Formula Certa")
        st.caption("Procedimento operacional padrão para extrair dados das planilhas do Formula Certa (aba BD).")

        st.markdown("##### Dias úteis (aba BD)")
        st.markdown(
            """
        - **Segunda a sexta:** 1,0 dia útil  
        - **Sábado:** 0,2 dias úteis  
        - **Domingo e feriados:** 0 (zero) dias úteis  
            """
        )

        st.markdown("##### Receita (aba BD)")
        st.markdown(
            """
        1. **FC → Fechamento → Resumo do Movimento**
        2. **Filtros:**
        - Emitir por Filial de Origem  
        - Filial de Origem = Todas  
        - Período: primeiro dia do mês ao último sábado (dos dois períodos)  
        - Considerar Vendas = Todas as efetuadas  
        - Considerar Data Entrada  
        3. Pegar o **total líquido** da linha de varejo e da linha de requisições  
            """
        )

        st.markdown("##### CMV (aba BD)")
        st.markdown(
            """
        1. **FC → Fechamento → CMV**
        2. **Filtros:**
        - Emitir por Filial de Origem (todas as filiais)  
        - Selecionar por Data de Entrada  
        - Preço Compra  
        - Período: acumulado desde o início do mês (segunda a domingo)  
        - Relatório: sintético geral (lançar os valores na célula)  
        - Relatório: analítico receitas (detectar erros de valores)  
        3. **Obs.:** exportar para o Excel e criar coluna diferença:  
        `= preço de compra > preço real`.  
        Se acusar verdadeiro, subtrair da célula **CMV REQUISIÇÃO** o valor do preço de compra  
        na filial correspondente ao número do protocolo.  
            """
        )


def _matriz_cmv_lojas(
    df_atual: pd.DataFrame,
    df_ant: pd.DataFrame,
    fmt_br: Callable,
) -> pd.DataFrame:
    """Matriz por loja só com colunas de CMV + Δ% vs período de comparação."""
    df_atual = _garantir_cmv_total(df_atual)
    df_ant = _garantir_cmv_total(df_ant) if df_ant is not None else df_ant
    cols = [c for c in COLS_CMV if c in df_atual.columns]
    if not cols:
        return pd.DataFrame()
    df_show = df_atual[cols].copy()
    skip_fmt = {"Nome da Loja", "CHECK1", "CHECK2"}

    if df_ant is None or df_ant.empty or "Nome da Loja" not in df_atual.columns:
        for c in df_show.columns:
            if c in skip_fmt:
                continue
            df_show[c] = df_show.apply(lambda row, col=c: _formatar_celula(col, row[col], fmt_br), axis=1)
        return df_show

    ant = df_ant.set_index("Nome da Loja")
    for col, _ in METRICAS_CMV:
        if col not in df_atual.columns:
            continue
        vars_pct = []
        for _, row in df_atual.iterrows():
            loja = row["Nome da Loja"]
            atual = float(row[col]) if pd.notna(row[col]) else 0.0
            anterior = 0.0
            if loja in ant.index and col in ant.columns and pd.notna(ant.loc[loja, col]):
                anterior = float(ant.loc[loja, col])
            vars_pct.append(_delta_pct(atual, anterior))
        df_show[f"Δ% {col}"] = vars_pct

    for c in list(df_show.columns):
        if c.startswith("Δ%") or c in skip_fmt:
            continue
        df_show[c] = df_show.apply(lambda row, col=c: _formatar_celula(col, row[col], fmt_br), axis=1)
    return df_show


def _render_aba_cmv(
    df_atual: pd.DataFrame,
    df_ant: pd.DataFrame,
    fmt_br: Callable,
    periodo_selecionado: str,
    calcular_variacao_fn: Optional[Callable],
) -> None:
    """Aba CMV: comparativo agregado + matriz por loja (Revenda, Requisição, ANA)."""
    df_at = _garantir_cmv_total(df_atual)
    df_prev = _garantir_cmv_total(df_ant) if df_ant is not None else df_ant

    with ef_card():
        st.markdown("#### Comparativo CMV (Δ%)")
        st.caption(
            "Custo das mercadorias no período: revenda, requisição, deduções ANA e total. "
            "Variação frente ao período de comparação."
        )
        df_cmp = _matriz_comparativo_destaque(
            df_at, df_prev, fmt_br, calcular_variacao_fn, metricas=METRICAS_CMV
        )
        if df_cmp.empty:
            st.info("Sem métricas de CMV para o período.")
        else:
            top = df_cmp.head(3)
            cols = st.columns(len(top))
            for idx, (_, row) in enumerate(top.iterrows()):
                with cols[idx]:
                    d = str(row["Δ%"])
                    direction = "up" if d.startswith("+") else ("down" if d.startswith("-") else "flat")
                    kpi_card(str(row["Métrica"]), str(row["Atual"]), delta=d, delta_dir=direction)
            st.dataframe(_estilo_variacao(df_cmp), use_container_width=True, hide_index=True)

    with ef_card():
        st.markdown("#### CMV por loja")
        st.caption(
            "Revenda, requisição, dedução ANA e CMV total por filial. "
            "Colunas Δ% comparam com o período anterior."
        )
        df_mostrar = _matriz_cmv_lojas(df_at, df_prev, fmt_br)
        if df_mostrar.empty:
            st.info("Sem colunas de CMV na base do período.")
        else:
            st.dataframe(
                _estilo_variacao(df_mostrar),
                use_container_width=True,
                hide_index=True,
                height=int((len(df_mostrar) + 1.5) * 36),
            )

    cols_cmv_at = [c for c in COLS_CMV if df_at is not None and c in df_at.columns]
    cols_cmv_ant = (
        [c for c in COLS_CMV if df_prev is not None and not df_prev.empty and c in df_prev.columns]
        if df_prev is not None
        else []
    )
    download_excel_button(
        "Baixar CMV (Excel)",
        {
            "Comparativo": df_cmp if not df_cmp.empty else pd.DataFrame({"mensagem": ["Sem comparativo"]}),
            "Periodo_Atual": df_at[cols_cmv_at] if cols_cmv_at else pd.DataFrame({"mensagem": ["Sem CMV"]}),
            "Periodo_Anterior": df_prev[cols_cmv_ant]
            if cols_cmv_ant
            else pd.DataFrame({"mensagem": ["Sem período anterior"]}),
        },
        file_name=f"ops_cmv_{periodo_selecionado.replace('/', '-')}.xlsx",
        key="ops_dl_cmv",
        help="Comparativo CMV, período atual e período anterior.",
    )


def render_operacional(
    df_atual: pd.DataFrame,
    df_ant: pd.DataFrame,
    figs: Dict,
    modo_auditoria: bool,
    fmt_br: Callable,
    periodo_selecionado: str = "",
    periodo_anterior: str = "",
    calcular_variacao_fn: Optional[Callable] = None,
) -> None:
    section_header(
        "Visão Operacional",
        "Gráficos BI, matriz por loja, checagens de CMV e tutorial POP Formula Certa.",
        tip="BI de competência FCERTA. Use os gráficos para tendência, a matriz para números e a auditoria para erros.",
        kicker="Business Intelligence",
    )
    render_alerta_cmv_ana_raw()

    tab_bi, tab_matriz, tab_aud, tab_pop = st.tabs(
        ["Gráficos BI", "Matriz Consolidada", "Auditoria", "Tutorial POP"]
    )

    with tab_bi:
        if not figs or not any(k.startswith("fig") for k in figs):
            st.info("Gráficos indisponíveis: escolha um período de comparação válido na barra superior.")
        else:
            with ef_card():
                df_fig1 = _render_fig1(figs, fmt_br)

            plot_keys = [f"fig{i}" for i in range(2, 12) if f"fig{i}" in figs]
            for key in plot_keys:
                aplicar_tema_plotly(figs[key])
                # Rankings horizontais precisam de mais espaço à esquerda para o nome da loja.
                if key in ("fig5", "fig8", "fig11"):
                    figs[key].update_layout(margin=dict(l=120, r=40, t=56, b=88))

            pairs = [
                ("fig2", "fig3"),
                ("fig4", "fig5"),
                ("fig6", "fig7"),
                ("fig8", "fig9"),
                ("fig10", "fig11"),
            ]
            for a, b in pairs:
                if a not in figs or b not in figs:
                    continue
                c1, c2 = st.columns(2)
                with c1:
                    with ef_card():
                        st.plotly_chart(figs[a], use_container_width=True)
                with c2:
                    with ef_card():
                        st.plotly_chart(figs[b], use_container_width=True)

            if df_fig1 is not None and not df_fig1.empty:
                download_excel_button(
                    "Baixar dados do gráfico 1 (Excel)",
                    {"Venda_DU": df_fig1.drop(columns=["Data Fim DT"], errors="ignore")},
                    file_name=f"ops_venda_du_{periodo_selecionado.replace('/', '-')}.xlsx",
                    key="ops_dl_fig1",
                )

    with tab_matriz:
        tab_matriz_geral, tab_matriz_cmv = st.tabs(["Geral", "CMV"])

        with tab_matriz_geral:
            with ef_card():
                st.markdown("#### Comparativo (Δ%)")
                st.caption("Variação agregada do período base vs comparação — destaque antes da matriz completa.")
                df_cmp = _matriz_comparativo_destaque(df_atual, df_ant, fmt_br, calcular_variacao_fn)
                if df_cmp.empty:
                    st.info("Sem métricas para comparativo.")
                else:
                    # Cards rápidos das 3 principais
                    top = df_cmp.head(3)
                    cols = st.columns(len(top))
                    for idx, (_, row) in enumerate(top.iterrows()):
                        with cols[idx]:
                            d = str(row["Δ%"])
                            direction = "up" if d.startswith("+") else ("down" if d.startswith("-") else "flat")
                            kpi_card(str(row["Métrica"]), str(row["Atual"]), delta=d, delta_dir=direction)
                    st.dataframe(_estilo_variacao(df_cmp), use_container_width=True, hide_index=True)

            _painel_sticky_keys(df_atual, fmt_br)

            with ef_card():
                st.markdown("#### Matriz bi-período completa")
                st.caption(
                    "Valores do período atual formatados por loja. "
                    "Colunas Δ% mostram a variação percentual frente ao período de comparação."
                )
                df_mostrar = _matriz_com_variacao(df_atual, df_ant, fmt_br)
                styled = _estilo_variacao(df_mostrar)
                st.dataframe(
                    styled,
                    use_container_width=True,
                    hide_index=True,
                    height=int((len(df_mostrar) + 1.5) * 36),
                )

            # Excel 4 sheets — brutos (não formatados) + quadro contábil
            df_cmv_contab = _df_cmv_contabilidade(df_atual)
            cols_at = [c for c in df_atual.columns if c != "Data Fim DT"]
            cols_ant = [c for c in df_ant.columns if c != "Data Fim DT"] if df_ant is not None and not df_ant.empty else []
            download_excel_button(
                "Baixar matriz (Excel — 4 abas)",
                {
                    "Comparativo": df_cmp if not df_cmp.empty else pd.DataFrame({"mensagem": ["Sem comparativo"]}),
                    "Periodo_Atual": df_atual[cols_at] if cols_at else df_atual,
                    "Periodo_Anterior": df_ant[cols_ant] if cols_ant else pd.DataFrame({"mensagem": ["Sem período anterior"]}),
                    "CMV_Contabilidade": df_cmv_contab,
                },
                file_name=f"ops_matriz_{periodo_selecionado.replace('/', '-')}.xlsx",
                key="ops_dl_matriz",
                help="Comparativo (Δ%), período atual, período anterior e CMV no layout da contabilidade.",
            )

            _render_quadro_cmv_contabilidade(df_atual, fmt_br, df_cmv_contab)

        with tab_matriz_cmv:
            _render_aba_cmv(
                df_atual,
                df_ant,
                fmt_br,
                periodo_selecionado,
                calcular_variacao_fn,
            )

    with tab_aud:
        with ef_card():
            df_ana = df_atual[df_atual["Deducao CMV ANA"] > 0] if "Deducao CMV ANA" in df_atual.columns else pd.DataFrame()
            col1, col2 = st.columns(2)
            with col1:
                n_err1 = len(df_atual[df_atual["CHECK1"] == "ERRO"]) if "CHECK1" in df_atual.columns else 0
                n_err2 = len(df_atual[df_atual["CHECK2"] == "ERRO"]) if "CHECK2" in df_atual.columns else 0
                st.markdown(
                    f"#### Alertas CMV "
                    f"{pill(f'CHECK1: {n_err1}')} {pill(f'CHECK2: {n_err2}')}",
                    unsafe_allow_html=True,
                )
                df_e1 = (
                    df_atual[df_atual["CHECK1"] == "ERRO"][["Nome da Loja", "Venda Revenda", "CMV Revenda"]]
                    if n_err1
                    else pd.DataFrame()
                )
                df_e2 = (
                    df_atual[df_atual["CHECK2"] == "ERRO"][["Nome da Loja", "Venda Requisição", "CMV Requisição", "CMV Requisicao Final"]]
                    if n_err2
                    else pd.DataFrame()
                )
                if n_err1:
                    st.dataframe(df_e1, hide_index=True, use_container_width=True)
                if n_err2:
                    st.dataframe(df_e2, hide_index=True, use_container_width=True)
                if n_err1 == 0 and n_err2 == 0:
                    st.success("Nenhum erro estrutural.")
            with col2:
                st.markdown("#### Deduções CMV ANA")
                if not df_ana.empty:
                    st.dataframe(df_ana[["Nome da Loja", "Deducao CMV ANA"]], hide_index=True, use_container_width=True)
                else:
                    st.success("Nenhuma anomalia aplicada.")
            if modo_auditoria:
                st.caption("Modo auditoria ativo na barra superior — priorize a matriz e esta aba para conferência linha a linha.")

        sheets_aud = {
            "CHECK1": df_e1 if n_err1 else pd.DataFrame({"mensagem": ["Sem erros CHECK1"]}),
            "CHECK2": df_e2 if n_err2 else pd.DataFrame({"mensagem": ["Sem erros CHECK2"]}),
            "Deducao_ANA": df_ana[["Nome da Loja", "Deducao CMV ANA"]]
            if not df_ana.empty
            else pd.DataFrame({"mensagem": ["Sem deduções ANA"]}),
        }
        download_excel_button(
            "Baixar auditoria (Excel)",
            sheets_aud,
            file_name=f"ops_auditoria_{periodo_selecionado.replace('/', '-')}.xlsx",
            key="ops_dl_auditoria",
        )

    with tab_pop:
        _render_tutorial_pop()
