"""Página modular: Tesouraria & Gestores — Redesign Executivo (regra dos 5 segundos)."""
from __future__ import annotations

import datetime as dt
import html
from typing import Any, Callable, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ui.components import ef_card, esc_md, kpi_card, section_header
from ui.theme import ACCENT, DANGER, FOREST, MUTED, aplicar_tema_plotly

_DIAS_SEMANA_PT = ("seg.", "ter.", "qua.", "qui.", "sex.", "sáb.", "dom.")
_MESES_CURTOS_PT = (
    "", "Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
    "Jul", "Ago", "Set", "Out", "Nov", "Dez",
)

HORIZONTES_PATRIMONIO: Tuple[str, ...] = (
    "Últimos 12 meses",
    "Últimos 24 meses",
    "Todo o histórico",
)

CORES_PATRIMONIO: Dict[str, str] = {
    "Caixa Bancário": "#16A34A",
    "A Receber Total": "#2563EB",
    "Dívidas Totais": "#DC2626",
    "Posição Líquida": "#1E293B",
}

_STATUS_BADGE_MAP: Dict[str, Dict[str, str]] = {
    "CAIXA ESTÁVEL": {
        "label": "CAIXA ESTÁVEL",
        "bg": "#DCFCE7",
        "fg": "#166534",
        "border": "#86EFAC",
    },
    "ATENÇÃO 7 DIAS": {
        "label": "ATENÇÃO 7 DIAS",
        "bg": "#FEF3C7",
        "fg": "#92400E",
        "border": "#FCD34D",
    },
    "CAIXA NEGATIVO": {
        "label": "CAIXA NEGATIVO",
        "bg": "#FEE2E2",
        "fg": "#991B1B",
        "border": "#FCA5A5",
    },
    "SEM DADO": {
        "label": "SEM DADO",
        "bg": "#F3F4F6",
        "fg": "#374151",
        "border": "#D1D5DB",
    },
}

_ADQUIRENTES_REGRAS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("PagSeguro", ("pagseguro", "pagbank")),
    ("Pagar.me", ("pagar.me", "pagarme")),
    ("Mercado Livre", ("mercado livre", "mercadolivre", "mercado pago")),
    ("Pedido Pago", ("pedido pago",)),
    ("Payt", ("payt",)),
    ("Open PIX", ("open pix", "openpix")),
    ("Hotmart", ("hotmart",)),
)

SYNC_ATRASO_HORAS = 14.0
_LINHAS_DESTAQUE_8D = frozenset({"Resultado do dia", "Caixa livre", "Caixa total"})


def _agora_brt() -> dt.datetime:
    try:
        tz = ZoneInfo("America/Sao_Paulo")
    except Exception:
        tz = dt.timezone(dt.timedelta(hours=-3))
    return dt.datetime.now(tz)


def fmt_moeda_tesouraria(valor: float | int | None, *, precision: int = 2) -> str:
    """Formatação monetária unificada do BI: -R$ 1.234,00 / R$ 1.234,00 / —."""
    if valor is None or pd.isna(valor):
        return "—"
    num = float(valor)
    neg = num < -1e-9
    texto = f"{abs(num):,.{precision}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"-R$ {texto}" if neg else f"R$ {texto}"


def fmt_moeda_compacta(
    valor: float | int | None,
    *,
    com_sinal: bool = False,
    com_prefixo: bool = False,
) -> str:
    """Formatação compacta para rótulos de gráfico: +128k, -47k, R$ 1,58M, -R$ 207k."""
    if valor is None or pd.isna(valor):
        return ""
    num = float(valor)
    abs_v = abs(num)
    neg = num < -1e-9
    if abs_v >= 1_000_000:
        corpo = f"{abs_v / 1_000_000:.2f}".replace(".", ",") + "M"
    elif abs_v >= 1_000:
        corpo = f"{round(abs_v / 1_000):d}k"
    else:
        corpo = f"{round(abs_v):d}"

    pref = "R$ " if com_prefixo else ""
    if neg:
        return f"-{pref}{corpo}"
    if com_sinal and abs_v >= 0.5:
        return f"+{pref}{corpo}"
    return f"{pref}{corpo}"


def fmt_num_br(valor: float | int | None, *, precision: int = 0, sufixo: str = "") -> str:
    if valor is None or pd.isna(valor):
        return "—"
    num = float(valor)
    texto = f"{num:,.{precision}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{texto}{sufixo}"


def fmt_data_br(data_iso: str | None) -> str:
    if not data_iso:
        return "—"
    try:
        d = dt.date.fromisoformat(str(data_iso)[:10])
        return d.strftime("%d/%m/%Y")
    except ValueError:
        return str(data_iso)


def fmt_data_curta_sem(data_iso: str | None) -> str:
    if not data_iso:
        return "—"
    try:
        d = dt.date.fromisoformat(str(data_iso)[:10])
        return f"{d.strftime('%d/%m')} ({_DIAS_SEMANA_PT[d.weekday()]})"
    except ValueError:
        return str(data_iso)


def fmt_mes_curto(mes_ano: str | None) -> str:
    """Converte '11/2026' -> 'Nov/26' para eixos limpos."""
    s = str(mes_ano or "").strip()
    partes = s.split("/")
    if len(partes) == 2 and partes[0].isdigit() and partes[1].isdigit():
        mes = int(partes[0])
        ano = int(partes[1])
        if 1 <= mes <= 12:
            return f"{_MESES_CURTOS_PT[mes]}/{ano % 100:02d}"
    return s


def fmt_delta_diario(delta_pct: float | None, *, sufixo: str = " vs. dia ant.") -> Tuple[Optional[str], str]:
    if delta_pct is None or pd.isna(delta_pct):
        return None, "flat"
    val = float(delta_pct)
    sinal = "+" if val > 0 else ""
    texto = f"{sinal}{val:,.1f}%".replace(".", ",") + sufixo
    direcao = "up" if val > 0.001 else ("down" if val < -0.001 else "flat")
    return texto, direcao


def _fmt_delta_mom_curto(delta_pct: float | None) -> str:
    if delta_pct is None or pd.isna(delta_pct):
        return ""
    val = float(delta_pct)
    sinal = "+" if val > 0 else ""
    return f" ({sinal}{val:,.1f}% MoM)".replace(".", ",")


def _fmt_delta_dias(delta_dias: float | None, mes_ant: str | None) -> Tuple[Optional[str], str]:
    if delta_dias is None or pd.isna(delta_dias):
        return None, "flat"
    val = float(delta_dias)
    sinal = "+" if val > 0 else ""
    ref = f" vs. {fmt_mes_curto(mes_ant)}" if mes_ant else " MoM"
    txt = f"{sinal}{val:,.1f}d".replace(".", ",") + ref
    return txt, "flat"


def badge_status_caixa(status: str | None) -> Dict[str, str]:
    chave = str(status or "SEM DADO").strip().upper()
    return dict(_STATUS_BADGE_MAP.get(chave, _STATUS_BADGE_MAP["SEM DADO"]))


def avaliar_frescor_sync(
    sync_log: Optional[Dict[str, Any]],
    *,
    now: Optional[dt.datetime] = None,
    limite_horas: float = SYNC_ATRASO_HORAS,
) -> Dict[str, Any]:
    """Avalia o selo de frescor a partir do último registro de tesouraria_sync_log."""
    if not sync_log or not sync_log.get("executado_em"):
        return {
            "nivel": "neutro",
            "texto": "Último sync: sem registro",
            "horas_atraso": None,
            "detalhe": "",
        }

    raw_ts = str(sync_log.get("executado_em") or "").strip()
    status = str(sync_log.get("status") or "").strip().upper()
    msg = str(sync_log.get("mensagem") or "").strip()

    ts_dt: Optional[dt.datetime] = None
    try:
        ts_dt = dt.datetime.fromisoformat(raw_ts)
    except ValueError:
        ts_dt = None

    agora = now or _agora_brt()
    if ts_dt is not None:
        if ts_dt.tzinfo is None and agora.tzinfo is not None:
            ts_dt = ts_dt.replace(tzinfo=agora.tzinfo)
        elif ts_dt.tzinfo is not None and agora.tzinfo is None:
            agora = agora.replace(tzinfo=ts_dt.tzinfo)
        quando = ts_dt.strftime("%d/%m às %H:%M")
        horas = max(0.0, (agora - ts_dt).total_seconds() / 3600.0)
    else:
        quando = raw_ts[:16]
        horas = None

    if status != "OK":
        return {
            "nivel": "erro",
            "texto": f"Último sync: {quando} · ERRO",
            "horas_atraso": round(horas, 1) if horas is not None else None,
            "detalhe": msg[:180],
        }

    if horas is not None and horas > limite_horas:
        return {
            "nivel": "atraso",
            "texto": f"Último sync: {quando} · Atrasado ({horas:.0f}h)",
            "horas_atraso": round(horas, 1),
            "detalhe": f"Mais de {int(limite_horas)}h sem atualização automática.",
        }

    return {
        "nivel": "ok",
        "texto": f"Último sync: {quando} · OK",
        "horas_atraso": round(horas, 1) if horas is not None else None,
        "detalhe": "",
    }


def _eh_fim_de_semana(data_iso: str) -> bool:
    try:
        return dt.date.fromisoformat(str(data_iso)[:10]).weekday() >= 5
    except ValueError:
        return False


def preparar_tabela_previsao_14d(previsao_14: List[Dict[str, Any]]) -> pd.DataFrame:
    """Monta DataFrame numérico e formatado para gráfico e tabela de previsão 14 dias."""
    linhas = []
    for r in previsao_14 or []:
        d_iso = str(r.get("data") or "")
        sl = r.get("saldo_livre")
        linhas.append(
            {
                "data_iso": d_iso,
                "Data": fmt_data_curta_sem(d_iso),
                "Tipo": "Realizado" if str(r.get("tipo_dia") or "") == "realizado" else "Previsto",
                "eh_fds": _eh_fim_de_semana(d_iso),
                "Recebimentos": fmt_moeda_tesouraria(r.get("recebimentos")),
                "Pagamentos": fmt_moeda_tesouraria(r.get("pagamentos")),
                "Resultado do dia": fmt_moeda_tesouraria(r.get("resultado_dia")),
                "Caixa livre": fmt_moeda_tesouraria(sl),
                "saldo_livre_num": float(sl) if sl is not None else None,
            }
        )
    return pd.DataFrame(linhas)


def construir_grafico_previsao_14d(df_14: pd.DataFrame) -> go.Figure:
    """Gráfico executivo somente-barras (14 dias) com rótulos compactos, fds suave e até 2 anotações."""
    fig = go.Figure()
    if df_14 is None or df_14.empty:
        return fig

    vals = [float(v) if v is not None and not pd.isna(v) else 0.0 for v in df_14["saldo_livre_num"]]
    datas_x = list(df_14["Data"])
    datas_iso = list(df_14["data_iso"])
    fds_flags = list(df_14["eh_fds"]) if "eh_fds" in df_14.columns else [_eh_fim_de_semana(d) for d in datas_iso]

    cores: List[str] = []
    for v, fds in zip(vals, fds_flags):
        if v < 0:
            cores.append("rgba(220, 38, 38, 0.45)" if fds else "rgba(220, 38, 38, 0.92)")
        else:
            cores.append("rgba(22, 163, 74, 0.40)" if fds else "rgba(22, 163, 74, 0.90)")

    textos_barra = [fmt_moeda_compacta(v, com_sinal=True) for v in vals]
    hover_vals = [fmt_moeda_tesouraria(v) for v in vals]
    tipos_dia = ["Fim de semana" if f else "Dia útil" for f in fds_flags]

    fig.add_trace(
        go.Bar(
            x=datas_x,
            y=vals,
            name="Caixa Livre",
            marker=dict(color=cores, line=dict(width=0)),
            text=textos_barra,
            textposition="outside",
            cliponaxis=False,
            textfont=dict(size=11),
            customdata=list(zip(hover_vals, tipos_dia)),
            hovertemplate="<b>%{x}</b> (%{customdata[1]})<br>Caixa livre: %{customdata[0]}<extra></extra>",
        )
    )

    fig.add_hline(
        y=0,
        line_dash="dash",
        line_color="#DC2626",
        line_width=1.4,
    )

    max_v = max(vals) if vals else 0.0
    min_v = min(vals) if vals else 0.0
    span = max(max_v - min_v, abs(max_v), abs(min_v), 10000.0)
    y_top = (max_v + span * 0.28) if max_v > 0 else span * 0.22
    y_bot = (min_v - span * 0.34) if min_v < 0 else -span * 0.12

    aplicar_tema_plotly(fig)
    fig.update_layout(
        height=370,
        showlegend=False,
        yaxis=dict(
            title="Saldo Livre (R$)",
            range=[y_bot, y_top],
            automargin=True,
        ),
        xaxis=dict(title="", automargin=True, tickangle=-25),
        bargap=0.28,
        margin=dict(t=58, b=54, l=56, r=24),
    )

    # Até 2 anotações automáticas limpas (1º negativo + pior vale), posicionadas na base sem sobrepor rótulos
    neg_indices = [i for i, v in enumerate(vals) if v < 0]
    if neg_indices:
        idx_primeiro = neg_indices[0]
        idx_vale = min(neg_indices, key=lambda i: vals[i])

        def _dd_mm(iso: str) -> str:
            try:
                return dt.date.fromisoformat(iso[:10]).strftime("%d/%m")
            except ValueError:
                return iso

        if idx_primeiro == idx_vale:
            fig.add_annotation(
                x=datas_x[idx_vale],
                y=vals[idx_vale],
                text=f"1º negativo / Vale: {fmt_moeda_compacta(vals[idx_vale], com_prefixo=True)} ({_dd_mm(datas_iso[idx_vale])})",
                showarrow=True,
                arrowhead=2,
                arrowsize=0.8,
                arrowcolor="#DC2626",
                ax=0,
                ay=34,
                font=dict(size=11, color="#991B1B"),
                bgcolor="#FEE2E2",
                bordercolor="#FCA5A5",
                borderwidth=1,
                borderpad=3,
            )
        else:
            fig.add_annotation(
                x=datas_x[idx_primeiro],
                y=0,
                text=f"1º negativo: {_dd_mm(datas_iso[idx_primeiro])} ({fmt_moeda_compacta(vals[idx_primeiro], com_prefixo=True)})",
                showarrow=True,
                arrowhead=2,
                arrowsize=0.8,
                arrowcolor="#B45309",
                ax=-18,
                ay=-36,
                font=dict(size=11, color="#92400E"),
                bgcolor="#FEF3C7",
                bordercolor="#FCD34D",
                borderwidth=1,
                borderpad=3,
            )
            fig.add_annotation(
                x=datas_x[idx_vale],
                y=vals[idx_vale],
                text=f"Vale: {fmt_moeda_compacta(vals[idx_vale], com_prefixo=True)} ({_dd_mm(datas_iso[idx_vale])})",
                showarrow=True,
                arrowhead=2,
                arrowsize=0.8,
                arrowcolor="#DC2626",
                ax=0,
                ay=34,
                font=dict(size=11, color="#991B1B"),
                bgcolor="#FEE2E2",
                bordercolor="#FCA5A5",
                borderwidth=1,
                borderpad=3,
            )

    return fig


def preparar_tabela_ultimos_8d(
    ultimos_8: List[Dict[str, Any]],
    a_receber_outros: float | None,
) -> pd.DataFrame:
    """Monta tabela executiva (linhas = 8 indicadores, colunas = DD/MM (dia sem.))."""
    if not ultimos_8:
        return pd.DataFrame()

    indicadores = [
        "Recebimentos",
        "Antecipações debitadas",
        "Pagamentos",
        "Resultado do dia",
        "Caixa livre",
        "A receber PagBank",
        "A receber outros",
        "Caixa total",
    ]
    dados: Dict[str, List[str]] = {"Indicador": indicadores}
    for r in ultimos_8:
        col_nome = fmt_data_curta_sem(r.get("data"))
        sl = r.get("saldo_livre")
        pb = r.get("pagbank_a_receber")
        outros = a_receber_outros
        if sl is not None or pb is not None or outros is not None:
            caixa_tot: float | None = round(
                float(sl or 0.0) + float(pb or 0.0) + float(outros or 0.0),
                2,
            )
        else:
            caixa_tot = None

        dados[col_nome] = [
            fmt_moeda_tesouraria(r.get("recebimentos")),
            fmt_moeda_tesouraria(r.get("antecipacoes_debito")),
            fmt_moeda_tesouraria(r.get("pagamentos")),
            fmt_moeda_tesouraria(r.get("resultado_dia")),
            fmt_moeda_tesouraria(sl),
            fmt_moeda_tesouraria(pb),
            fmt_moeda_tesouraria(outros),
            fmt_moeda_tesouraria(caixa_tot),
        ]
    return pd.DataFrame(dados)


def estilizar_tabela_ultimos_8d(df_8: pd.DataFrame):
    """Destaca sutilmente Resultado do dia, Caixa livre e Caixa total (legível em light/dark)."""
    if df_8 is None or df_8.empty:
        return df_8

    def _row_style(row: pd.Series) -> List[str]:
        ind = str(row.get("Indicador") or "")
        if ind == "Caixa total":
            return ["font-weight: 700; background-color: #E2F2E8; color: #1A2E24"] * len(row)
        if ind in _LINHAS_DESTAQUE_8D:
            return ["font-weight: 600; background-color: #F0F6F3; color: #1A2E24"] * len(row)
        return [""] * len(row)

    return df_8.style.apply(_row_style, axis=1)


def calcular_taxa_efetiva_antecipacao(bruto: float | None, juros: float | None) -> float | None:
    if bruto is None or juros is None or abs(bruto) < 1e-9 or bruto <= 0:
        return None
    return round((abs(float(juros)) / float(bruto)) * 100.0, 2)


def montar_resumo_antecipacoes_corrente(ant_corr: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    info = ant_corr or {}
    bruto = float(info.get("bruto") or 0.0)
    liquido = float(info.get("liquido") or 0.0)
    juros = float(info.get("juros") or round(bruto - liquido, 2))
    taxa = calcular_taxa_efetiva_antecipacao(bruto, juros)
    return {
        "mes_ano": str(info.get("mes_ano") or "—"),
        "rotulo_escopo": "Mês em andamento (aba Caixa)",
        "bruto": bruto,
        "liquido": liquido,
        "juros": juros,
        "taxa_efetiva_pct": taxa,
        "bruto_fmt": fmt_moeda_tesouraria(bruto),
        "liquido_fmt": fmt_moeda_tesouraria(liquido),
        "juros_fmt": fmt_moeda_tesouraria(juros),
        "taxa_fmt": fmt_num_br(taxa, precision=2, sufixo="%") if taxa is not None else "—",
    }


def preparar_cards_painel_mensal(bloco: Dict[str, Any]) -> Dict[str, Any]:
    """Prepara as 3 faixas simétricas do Painel Mensal & Prazos (ZERO coluna 'Fonte')."""
    deriv = bloco.get("derivados") or {}
    mom = bloco.get("comparativo_mom") or {}
    mes_ant = mom.get("mes_anterior")
    sufixo_mom = f" vs. {fmt_mes_curto(mes_ant)}" if mes_ant else " MoM"

    # Faixa 1 — 4 KPIs principais da operação
    fat_delta, fat_dir = fmt_delta_diario(mom.get("faturamento_mom_pct"), sufixo=sufixo_mom)

    pessoal_pct = mom.get("pessoal_pct_faturamento")
    pessoal_mom_txt, pessoal_dir = fmt_delta_diario(mom.get("pessoal_mom_pct"), sufixo=sufixo_mom)
    pessoal_sub_partes = []
    if pessoal_pct is not None:
        pessoal_sub_partes.append(f"{fmt_num_br(pessoal_pct, precision=1, sufixo='%')} do fat.")
    if pessoal_mom_txt:
        pessoal_sub_partes.append(pessoal_mom_txt)
    pessoal_sub = " · ".join(pessoal_sub_partes) if pessoal_sub_partes else None

    formulas_val = bloco.get("formulas")
    formulas_tag = "planilha" if bloco.get("formulas_fallback") else "FCerta"
    ppf_sub = (
        f"{fmt_num_br(formulas_val, precision=0)} fórmulas ({formulas_tag})"
        if formulas_val is not None
        else "Sem quantidade de fórmulas"
    )

    pessoas_val = bloco.get("pessoas")
    fpp_sub = (
        f"{fmt_num_br(pessoas_val, precision=0)} pessoas"
        if pessoas_val is not None
        else "Sem headcount registrado"
    )

    faixa_1 = [
        {
            "label": "Faturamento",
            "value": fmt_moeda_tesouraria(bloco.get("faturamento")),
            "delta": fat_delta,
            "delta_dir": fat_dir,
            "tip": "Faturamento mensal Toda a Rede (resultados_consolidados · FCerta).",
        },
        {
            "label": "Pessoal",
            "value": fmt_moeda_tesouraria(bloco.get("pessoal")),
            "delta": pessoal_sub,
            "delta_dir": pessoal_dir,
            "tip": "DESPESAS_PESSOAL + ENCARGOS_PESSOAL em regime de caixa (Conta Azul · critério 1A).",
        },
        {
            "label": "Pessoal por Fórmula",
            "value": fmt_moeda_tesouraria(deriv.get("pessoal_por_formula")),
            "delta": ppf_sub,
            "delta_dir": "flat",
            "tip": "Pessoal / Fórmulas. Origem das fórmulas: fcerta_formulas_mensais (NRRQU) com fallback em Alimentar Gestores.",
        },
        {
            "label": "Faturamento por Pessoa",
            "value": fmt_moeda_tesouraria(deriv.get("faturamento_por_pessoa")),
            "delta": fpp_sub,
            "delta_dir": "flat",
            "tip": "Faturamento Toda a Rede / Pessoas (Alimentar Gestores).",
        },
    ]

    # Faixa 2 — Ciclo Financeiro integrado (4 colunas)
    d_pme, _ = _fmt_delta_dias(mom.get("prazo_estoque_delta_dias"), mes_ant)
    d_pmr, _ = _fmt_delta_dias(mom.get("prazo_recebimento_delta_dias"), mes_ant)
    d_pmp, _ = _fmt_delta_dias(mom.get("prazo_pagamento_delta_dias"), mes_ant)

    faixa_2 = [
        {
            "label": "Prazo de Estoque (PME)",
            "value": fmt_num_br(deriv.get("prazo_estoque"), precision=1, sufixo=" dias"),
            "delta": d_pme,
            "tip": "Estoque Total (Saldos) / CMV líquido ANA (FCerta) × 30.",
            "destaque": False,
        },
        {
            "label": "Prazo de Recebimento (PMR)",
            "value": fmt_num_br(deriv.get("prazo_recebimento"), precision=1, sufixo=" dias"),
            "delta": d_pmr,
            "tip": "Contas a Receber (Alimentar Gestores ou fallback Saldos) / Faturamento × 30.",
            "destaque": False,
        },
        {
            "label": "Prazo de Pagamento (PMP)",
            "value": fmt_num_br(deriv.get("prazo_pagamento"), precision=1, sufixo=" dias"),
            "delta": d_pmp,
            "tip": "Fornecedores a pagar / Pedidos - QIV × 30.",
            "destaque": False,
        },
        {
            "label": "Ciclo Financeiro",
            "value": fmt_num_br(deriv.get("ciclo_financeiro"), precision=1, sufixo=" dias"),
            "delta": "dias de capital financiado pela operação",
            "tip": "PME + PMR − PMP: indica quantos dias de capital de giro a operação financia.",
            "destaque": True,
        },
    ]

    # Faixa 3 — 2 cards simétricos (2 colunas limpas: Indicador | Valor)
    compras_linhas = [
        {
            "Indicador": "Pedidos - QIV",
            "Valor": fmt_moeda_tesouraria(bloco.get("pedidos_qiv"))
            + _fmt_delta_mom_curto(mom.get("pedidos_qiv_mom_pct")),
        },
        {
            "Indicador": "Compras Pagas",
            "Valor": fmt_moeda_tesouraria(bloco.get("compras_pagas"))
            + _fmt_delta_mom_curto(mom.get("compras_pagas_mom_pct")),
        },
        {
            "Indicador": "Estoque Total",
            "Valor": fmt_moeda_tesouraria(bloco.get("estoque_total"))
            + _fmt_delta_mom_curto(mom.get("estoque_total_mom_pct")),
        },
    ]
    if bloco.get("perda_estoque") is not None:
        compras_linhas.append(
            {
                "Indicador": "Perda de estoque",
                "Valor": fmt_moeda_tesouraria(bloco.get("perda_estoque"))
                + _fmt_delta_mom_curto(mom.get("perda_estoque_mom_pct")),
            }
        )

    ant_lojas = bloco.get("antecipacoes_pagseguro_lojas")
    taxa_lojas = bloco.get("taxa_antecipacao_pagseguro_lojas")
    taxa_eff_fechado = calcular_taxa_efetiva_antecipacao(ant_lojas, taxa_lojas)
    taxa_lojas_txt = fmt_moeda_tesouraria(taxa_lojas)
    if taxa_eff_fechado is not None:
        taxa_lojas_txt += f" ({fmt_num_br(taxa_eff_fechado, precision=2, sufixo='%')})"

    financiamento_linhas = [
        {
            "Indicador": "Dívidas Totais",
            "Valor": fmt_moeda_tesouraria(bloco.get("total_dividas"))
            + _fmt_delta_mom_curto(mom.get("total_dividas_mom_pct")),
        },
        {
            "Indicador": "Antecipações PagSeguro Lojas",
            "Valor": fmt_moeda_tesouraria(ant_lojas)
            + _fmt_delta_mom_curto(mom.get("antecipacoes_pagseguro_lojas_mom_pct")),
        },
        {
            "Indicador": "Taxa de Antecipação",
            "Valor": taxa_lojas_txt,
        },
    ]

    return {
        "faixa_1": faixa_1,
        "faixa_2": faixa_2,
        "compras_estoque": pd.DataFrame(compras_linhas),
        "financiamento_fechado": pd.DataFrame(financiamento_linhas),
    }


def classificar_adquirente(conta: str) -> str:
    low = str(conta or "").strip().lower()
    for nome, termos in _ADQUIRENTES_REGRAS:
        if any(t in low for t in termos):
            return nome
    return "Outros"


def recortar_serie_horizonte(df_evol: pd.DataFrame, horizonte: str) -> pd.DataFrame:
    """Recorta a série mensal para 12M, 24M ou Todo o histórico e gera rótulo Mmm/AA."""
    if df_evol is None or df_evol.empty:
        return pd.DataFrame()
    df = df_evol.copy()
    if horizonte == "Últimos 12 meses":
        df = df.tail(12).copy()
    elif horizonte == "Últimos 24 meses":
        df = df.tail(24).copy()
    df["Mes_Label"] = df["Mês/Ano"].apply(fmt_mes_curto)
    return df.reset_index(drop=True)


def filtrar_estoque_inicial_vazio(df_evol: pd.DataFrame) -> pd.DataFrame:
    """Remove meses iniciais sem dado de Estoque (None ou <= 0), evitando vazio à esquerda."""
    if df_evol is None or df_evol.empty or "Estoque Total" not in df_evol.columns:
        return pd.DataFrame()
    serie = pd.to_numeric(df_evol["Estoque Total"], errors="coerce")
    validos = serie.notna() & (serie > 0.005)
    if not validos.any():
        return pd.DataFrame(columns=df_evol.columns)
    primeiro_idx = int(validos.idxmax())
    return df_evol.loc[primeiro_idx:].reset_index(drop=True)


def preparar_series_patrimonio(
    patrimonio: Optional[Dict[str, Any]],
    mes_selecionado: Optional[str] = None,
) -> Dict[str, Any]:
    """Prepara DataFrames de evolução mensal, dívidas por credor (+ %) e recebíveis (+ %)."""
    pat = patrimonio or {}
    serie = pat.get("serie_historica") or []
    mes_ref = mes_selecionado or pat.get("ultimo_mes")

    df_evol = pd.DataFrame(
        [
            {
                "Mês/Ano": s.get("mes_ano"),
                "Caixa Bancário": s.get("caixa_bancario"),
                "A Receber Total": s.get("a_receber_total"),
                "Dívidas Totais": s.get("total_dividas"),
                "Posição Líquida": s.get("posicao_liquida"),
                "Estoque Total": s.get("estoque_total"),
                "Compras Pagas": s.get("compras_pagas"),
            }
            for s in serie
        ]
    )

    dividas_map = pat.get("dividas_por_credor") or {}
    div_mes = sorted(
        dividas_map.get(mes_ref, []) if mes_ref else [],
        key=lambda d: -abs(float(d.get("valor") or 0.0)),
    )
    tot_div = sum(abs(float(d.get("valor") or 0.0)) for d in div_mes)
    df_div = pd.DataFrame(
        [
            {
                "Credor": d.get("credor"),
                "Valor_num": float(d.get("valor") or 0.0),
                "Saldo em aberto": fmt_moeda_tesouraria(d.get("valor")),
                "%": fmt_num_br(
                    (abs(float(d.get("valor") or 0.0)) / tot_div) * 100.0 if tot_div > 0 else 0.0,
                    precision=1,
                    sufixo="%",
                ),
            }
            for d in div_mes
        ]
    )

    rec_map = pat.get("recebiveis_por_adquirente") or {}
    rec_mes = rec_map.get(mes_ref, []) if mes_ref else []
    agrupado: Dict[str, float] = {}
    for item in rec_mes:
        val = float(item.get("valor") or 0.0)
        if abs(val) < 0.005:
            continue
        adq = classificar_adquirente(str(item.get("conta") or ""))
        agrupado[adq] = round(agrupado.get(adq, 0.0) + val, 2)

    rec_ord = sorted(agrupado.items(), key=lambda kv: -abs(kv[1]))
    tot_rec = sum(abs(v) for _, v in rec_ord)
    df_rec = pd.DataFrame(
        [
            {
                "Adquirente": k,
                "Valor_num": v,
                "A Receber": fmt_moeda_tesouraria(v),
                "%": fmt_num_br((abs(v) / tot_rec) * 100.0 if tot_rec > 0 else 0.0, precision=1, sufixo="%"),
            }
            for k, v in rec_ord
        ]
    )

    return {
        "mes_ref": mes_ref,
        "df_evolucao": df_evol,
        "df_dividas_credor": df_div,
        "df_recebiveis_adquirente": df_rec,
    }


def construir_grafico_evolucao_patrimonial(
    df_evol: pd.DataFrame,
    horizonte: str = "Últimos 12 meses",
) -> go.Figure:
    """Evolução Patrimonial Mensal com 4 cores semânticas distintas e legenda horizontal no topo."""
    fig = go.Figure()
    df_cut = recortar_serie_horizonte(df_evol, horizonte)
    if df_cut.empty:
        return fig

    # Aplica tema base ANTES de adicionar os traces para preservar integralmente as 4 cores semânticas
    aplicar_tema_plotly(fig)

    series_cfg = [
        ("Caixa Bancário", CORES_PATRIMONIO["Caixa Bancário"], "solid", 2.3),
        ("A Receber Total", CORES_PATRIMONIO["A Receber Total"], "solid", 2.3),
        ("Dívidas Totais", CORES_PATRIMONIO["Dívidas Totais"], "dash", 2.3),
        ("Posição Líquida", CORES_PATRIMONIO["Posição Líquida"], "solid", 3.0),
    ]
    for col, cor, dash, width in series_cfg:
        if col not in df_cut.columns:
            continue
        vals = df_cut[col]
        hover = [fmt_moeda_tesouraria(v) for v in vals]
        fig.add_trace(
            go.Scatter(
                x=df_cut["Mes_Label"],
                y=vals,
                mode="lines+markers",
                name=col,
                line=dict(color=cor, width=width, dash=dash),
                marker=dict(size=6 if width < 3 else 7, color=cor),
                customdata=hover,
                hovertemplate=f"<b>%{{x}}</b><br>{col}: %{{customdata}}<extra></extra>",
            )
        )

    tick_angle = 0 if horizonte == "Últimos 12 meses" else -35
    fig.add_hline(y=0, line_dash="dot", line_color=MUTED, line_width=1.0)
    fig.update_layout(
        height=390,
        hovermode="x unified",
        yaxis=dict(title="R$", automargin=True),
        xaxis=dict(title="", tickangle=tick_angle, automargin=True),
        legend=dict(
            orientation="h",
            y=1.12,
            yanchor="bottom",
            x=0.5,
            xanchor="center",
            bgcolor="rgba(0,0,0,0)",
        ),
        margin=dict(t=76, b=52 if tick_angle == 0 else 72, l=56, r=24),
    )
    return fig


def construir_grafico_endividamento(
    df_evol: pd.DataFrame,
    horizonte: str = "Últimos 12 meses",
) -> go.Figure:
    """Evolução Mensal do Endividamento respeitando horizonte e destacando último mês no topo."""
    fig = go.Figure()
    df_cut = recortar_serie_horizonte(df_evol, horizonte)
    if df_cut.empty or "Dívidas Totais" not in df_cut.columns:
        return fig

    vals = [float(v) if v is not None and not pd.isna(v) else 0.0 for v in df_cut["Dívidas Totais"]]
    textos = [""] * len(vals)
    if vals:
        textos[-1] = fmt_moeda_compacta(vals[-1], com_prefixo=True)

    aplicar_tema_plotly(fig)
    fig.add_trace(
        go.Bar(
            x=df_cut["Mes_Label"],
            y=vals,
            marker=dict(color=CORES_PATRIMONIO["Dívidas Totais"]),
            text=textos,
            textposition="outside",
            cliponaxis=False,
            textfont=dict(size=12, color=CORES_PATRIMONIO["Dívidas Totais"]),
            customdata=[fmt_moeda_tesouraria(v) for v in vals],
            hovertemplate="<b>%{x}</b><br>Dívidas: %{customdata}<extra></extra>",
        )
    )
    max_v = max(vals) if vals else 0.0
    tick_angle = 0 if horizonte == "Últimos 12 meses" else -35
    fig.update_layout(
        height=300,
        showlegend=False,
        yaxis=dict(
            title="R$",
            range=[0, max_v * 1.22 if max_v > 0 else 1],
            automargin=True,
        ),
        xaxis=dict(title="", tickangle=tick_angle, automargin=True),
        margin=dict(t=46, b=46 if tick_angle == 0 else 68, l=56, r=24),
    )
    return fig


def construir_grafico_estoque(
    df_evol: pd.DataFrame,
    horizonte: str = "Últimos 12 meses",
) -> go.Figure:
    """Evolução Mensal do Estoque filtrando meses iniciais vazios e destacando último ponto."""
    fig = go.Figure()
    df_cut = recortar_serie_horizonte(df_evol, horizonte)
    df_limpo = filtrar_estoque_inicial_vazio(df_cut)
    if df_limpo.empty:
        return fig

    vals = [float(v) if v is not None and not pd.isna(v) else 0.0 for v in df_limpo["Estoque Total"]]
    textos = [""] * len(vals)
    if vals:
        textos[-1] = fmt_moeda_compacta(vals[-1], com_prefixo=True)

    aplicar_tema_plotly(fig)
    fig.add_trace(
        go.Scatter(
            x=df_limpo["Mes_Label"],
            y=vals,
            mode="lines+markers+text",
            line=dict(color=FOREST, width=2.5),
            marker=dict(size=6, color=FOREST),
            text=textos,
            textposition="top center",
            cliponaxis=False,
            textfont=dict(size=12, color=FOREST),
            customdata=[fmt_moeda_tesouraria(v) for v in vals],
            hovertemplate="<b>%{x}</b><br>Estoque: %{customdata}<extra></extra>",
        )
    )
    max_v = max(vals) if vals else 0.0
    min_v = min(vals) if vals else 0.0
    tick_angle = 0 if horizonte == "Últimos 12 meses" else -35
    fig.update_layout(
        height=300,
        showlegend=False,
        yaxis=dict(
            title="R$",
            range=[max(0.0, min_v * 0.85), max_v * 1.22 if max_v > 0 else 1],
            automargin=True,
        ),
        xaxis=dict(title="", tickangle=tick_angle, automargin=True),
        margin=dict(t=46, b=46 if tick_angle == 0 else 68, l=56, r=24),
    )
    return fig


def _render_cabecalho_status(
    posicao: Dict[str, Any],
    sync_log: Optional[Dict[str, Any]],
) -> None:
    badge = badge_status_caixa(posicao.get("status_caixa"))
    frescor = avaliar_frescor_sync(sync_log)
    dia_ref_br = fmt_data_br(posicao.get("dia_ref"))

    frescor_cores = {
        "ok": ("#ECFDF5", "#065F46", "#A7F3D0"),
        "atraso": ("#FEF3C7", "#92400E", "#FCD34D"),
        "erro": ("#FEE2E2", "#991B1B", "#FCA5A5"),
        "neutro": ("#F3F4F6", "#4B5563", "#D1D5DB"),
    }
    f_bg, f_fg, f_bd = frescor_cores.get(frescor["nivel"], frescor_cores["neutro"])

    st.markdown(
        f"""
<div style="display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin:4px 0 14px 0;">
  <span style="display:inline-flex;align-items:center;padding:4px 12px;border-radius:999px;
        font-size:12px;font-weight:700;letter-spacing:0.04em;
        background:{badge['bg']};color:{badge['fg']};border:1px solid {badge['border']};">
    {html.escape(badge['label'])}
  </span>
  <span style="font-size:13px;font-weight:600;color:var(--ef-text, #1A2E24);">
    Posição de {html.escape(dia_ref_br)}
  </span>
  <span style="display:inline-flex;align-items:center;padding:3px 10px;border-radius:999px;
        font-size:12px;font-weight:500;background:{f_bg};color:{f_fg};border:1px solid {f_bd};">
    {html.escape(frescor['texto'])}
  </span>
</div>
        """,
        unsafe_allow_html=True,
    )

    if frescor["nivel"] == "erro" and frescor.get("detalhe"):
        st.warning(esc_md(f"Última tentativa de sync retornou erro: {frescor['detalhe']}"))
    elif frescor["nivel"] == "atraso" and frescor.get("detalhe"):
        st.warning(esc_md(f"Selo de frescor em atenção: {frescor['detalhe']}"))


def _render_faixa_5_kpis(posicao: Dict[str, Any]) -> None:
    d_cl, dir_cl = fmt_delta_diario(posicao.get("caixa_livre_delta_pct"))
    d_pb, dir_pb = fmt_delta_diario(posicao.get("pagbank_delta_pct"))
    d_ct, dir_ct = fmt_delta_diario(posicao.get("caixa_total_delta_pct"))

    dias_neg = posicao.get("dias_ate_negativo")
    prox_neg = posicao.get("proximo_dia_negativo")
    outros_val = fmt_moeda_tesouraria(posicao.get("a_receber_outros"))
    mes_saldos = posicao.get("ultimo_mes_saldos") or "último mês"

    if dias_neg is None:
        dias_txt = "Sem previsão negativa"
        dias_delta = "Horizonte positivo"
        dias_dir = "up"
    elif int(dias_neg) == 0:
        dias_txt = "Hoje (0 dias)"
        dias_delta = "Saldo livre negativo"
        dias_dir = "down"
    else:
        dias_txt = f"{int(dias_neg)} dias"
        dias_dir = "down" if int(dias_neg) <= 7 else "flat"
        dias_delta = "Atenção (≤ 7 dias)" if int(dias_neg) <= 7 else "Horizonte > 7 dias"

    if prox_neg:
        prox_txt = fmt_data_br(prox_neg.get("data"))
        prox_delta = fmt_moeda_tesouraria(prox_neg.get("valor"))
        prox_dir = "down"
    else:
        prox_txt = "—"
        prox_delta = "Sem saldo negativo previsto"
        prox_dir = "flat"

    c1, c2, c3, c4, c5 = st.columns(5, gap="small")
    with c1:
        kpi_card(
            "Caixa Livre",
            fmt_moeda_tesouraria(posicao.get("caixa_livre")),
            delta=d_cl,
            delta_dir=dir_cl,
            tip="Saldo final livre consolidado (BB + CEF + Caixinha) na data de referência.",
        )
    with c2:
        kpi_card(
            "A Receber PagBank",
            fmt_moeda_tesouraria(posicao.get("pagbank_a_receber")),
            delta=d_pb,
            delta_dir=dir_pb,
            tip="Previsto líquido PagBank (Agenda PagSeguro Lojas — 213 dias) na data de referência.",
        )
    with c3:
        kpi_card(
            "Caixa Total",
            fmt_moeda_tesouraria(posicao.get("caixa_total")),
            delta=d_ct,
            delta_dir=dir_ct,
            tip=(
                f"Caixa Livre + PagBank + Outros (inclui Mercado Livre). "
                f"Outros ({mes_saldos}): {outros_val}."
            ),
        )
    with c4:
        kpi_card(
            "Dias até o Negativo",
            dias_txt,
            delta=dias_delta,
            delta_dir=dias_dir,
            tip="Dias corridos até o primeiro dia previsto com Saldo Livre abaixo de R$ 0,00.",
        )
    with c5:
        kpi_card(
            "Próximo Dia Negativo",
            prox_txt,
            delta=prox_delta,
            delta_dir=prox_dir,
            tip="Primeira data com saldo livre negativo previsto e respectivo valor.",
        )

    st.caption(
        esc_md(
            f"Caixa Total = Caixa Livre + PagBank + Outros (inclui Mercado Livre; "
            f"Outros em {mes_saldos}: {outros_val})."
        )
    )


def _render_subaba_curto_prazo(posicao: Dict[str, Any]) -> None:
    df_14 = preparar_tabela_previsao_14d(posicao.get("previsao_14_dias") or [])

    with ef_card():
        st.markdown("#### Previsão de Caixa Livre · 14 dias")
        st.caption("Barras mais suaves indicam fins de semana sem movimentação bancária.")
        if df_14.empty:
            st.info("Sem série de previsão de 14 dias disponível.")
        else:
            fig = construir_grafico_previsao_14d(df_14)
            st.plotly_chart(fig, use_container_width=True)

            with st.expander("Ver detalhamento diário da projeção (14 dias)", expanded=False):
                st.dataframe(
                    df_14[["Data", "Tipo", "Recebimentos", "Pagamentos", "Resultado do dia", "Caixa livre"]],
                    use_container_width=True,
                    hide_index=True,
                )

    with ef_card():
        st.markdown("#### Caixa dos últimos 8 dias")
        df_8 = preparar_tabela_ultimos_8d(
            posicao.get("ultimos_8_dias") or [],
            posicao.get("a_receber_outros"),
        )
        if df_8.empty:
            st.info("Sem histórico recente dos últimos 8 dias.")
        else:
            try:
                st.dataframe(estilizar_tabela_ultimos_8d(df_8), use_container_width=True, hide_index=True)
            except Exception:
                st.dataframe(df_8, use_container_width=True, hide_index=True)

    ant = montar_resumo_antecipacoes_corrente(posicao.get("antecipacoes_mes_corrente"))
    with ef_card():
        st.markdown(f"#### Antecipações · Mês Corrente ({ant['mes_ano']})")
        st.caption(
            esc_md(
                f"Escopo exclusivo: **{ant['rotulo_escopo']}** — separado dos totais do mês fechado (Saldos)."
            )
        )
        c1, c2, c3, c4 = st.columns(4, gap="small")
        with c1:
            kpi_card("Bruto", ant["bruto_fmt"], tip="Soma de 'Total: R$ ...' na coluna R (Observações) no mês corrente.")
        with c2:
            kpi_card("Líquido", ant["liquido_fmt"], tip="Soma de Crédito de Antecipação (coluna G) no mês corrente.")
        with c3:
            kpi_card("Juros", ant["juros_fmt"], tip="Diferença Bruto − Líquido no mês em andamento.")
        with c4:
            kpi_card("Taxa efetiva (%)", ant["taxa_fmt"], tip="Juros / Bruto × 100 no mês corrente.")


def _render_subaba_mensal(
    meses_disponiveis: List[str],
    carregar_bloco_fn: Callable[[Optional[str]], Dict[str, Any]],
) -> Optional[str]:
    if not meses_disponiveis:
        st.info("Nenhum mês fechado encontrado em `saldos_patrimoniais_mensais`.")
        return None

    mes_sel = st.selectbox(
        "Mês fechado de referência:",
        options=meses_disponiveis,
        index=len(meses_disponiveis) - 1,
        key="tesouraria_mes_fechado",
    )

    bloco = carregar_bloco_fn(mes_sel)
    if not bloco or not bloco.get("disponivel"):
        st.info(f"Sem indicadores consolidados disponíveis para {mes_sel}.")
        return mes_sel

    cards = preparar_cards_painel_mensal(bloco)

    # Faixa 1 — 4 KPIs principais da operação
    cols_f1 = st.columns(4, gap="small")
    for col, item in zip(cols_f1, cards["faixa_1"]):
        with col:
            kpi_card(
                item["label"],
                item["value"],
                delta=item.get("delta"),
                delta_dir=item.get("delta_dir", "flat"),
                tip=item.get("tip", ""),
            )

    # Faixa 2 — Ciclo Financeiro integrado (4 colunas simétricas)
    with ef_card():
        st.markdown("#### Ciclo Financeiro")
        cols_f2 = st.columns(4, gap="small")
        for col, item in zip(cols_f2, cards["faixa_2"]):
            with col:
                if item.get("destaque"):
                    st.markdown(
                        f"""
<div class="ef-kpi" style="border:1.5px solid #2D6A4F;background:rgba(45,106,79,0.06);">
  <div class="ef-kpi-label" style="font-weight:700;color:#2D6A4F;">{html.escape(item['label'])}</div>
  <div class="ef-kpi-value" style="color:#1A2E24;">{html.escape(item['value'])}</div>
  <div class="ef-kpi-delta flat">{html.escape(str(item.get('delta') or ''))}</div>
</div>
                        """,
                        unsafe_allow_html=True,
                    )
                else:
                    kpi_card(
                        item["label"],
                        item["value"],
                        delta=item.get("delta"),
                        delta_dir="flat",
                        tip=item.get("tip", ""),
                    )

    # Faixa 3 — 2 cards simétricos lado a lado (Indicador | Valor)
    c_esq, c_dir = st.columns(2, gap="medium")
    with c_esq:
        with ef_card():
            st.markdown("#### Compras & Estoque")
            st.dataframe(cards["compras_estoque"], use_container_width=True, hide_index=True)
    with c_dir:
        with ef_card():
            st.markdown(f"#### Financiamento · Mês Fechado ({mes_sel})")
            st.dataframe(cards["financiamento_fechado"], use_container_width=True, hide_index=True)

    meta = bloco.get("metadados_planilha") or {}
    att_info = ""
    if meta.get("atualizado_em_planilha"):
        att_info = f" (atualizado em {fmt_data_br(meta['atualizado_em_planilha'])}"
        if meta.get("atualizado_por"):
            att_info += f" por {meta['atualizado_por']}"
        att_info += ")"

    origem_f = "Alimentar Gestores (fallback)" if bloco.get("formulas_fallback") else "FCerta (COUNT(DISTINCT NRRQU) em FC12100)"
    with st.expander("Fontes e metodologia", expanded=False):
        st.markdown(
            esc_md(
                f"- **Faturamento e CMV:** `resultados_consolidados` (FCerta · Toda a Rede, CMV líquido da dedução ANA; CMV em {mes_sel}: {fmt_moeda_tesouraria(bloco.get('cmv'))}).\n"
                "- **Pessoal:** `fluxo_caixa_consolidado` (Conta Azul · critério 1A = `DESPESAS_PESSOAL + ENCARGOS_PESSOAL`, regime de caixa).\n"
                f"- **Fórmulas:** origem atual `{origem_f}`.\n"
                "- **Patrimônio e Financiamento:** aba `Saldos` (`saldos_patrimoniais_mensais`: Estoque Total, Compras Pagas, Dívidas Totais, Antecipações e Taxa PagSeguro Lojas).\n"
                f"- **Inputs manuais:** aba `Alimentar Gestores` (Pedidos - QIV, Perda de estoque, Pessoas e Fornecedores a pagar){att_info}.\n"
                "- **Fórmulas de prazo:** `PME = Estoque / CMV × 30` · `PMR = A Receber / Faturamento × 30` · `PMP = Fornecedores / Pedidos QIV × 30` · `Ciclo Financeiro = PME + PMR − PMP`."
            )
        )
    return mes_sel


def _render_subaba_patrimonio(
    patrimonio: Dict[str, Any],
    mes_padrao: Optional[str],
) -> None:
    meses = patrimonio.get("meses") or []
    if not meses:
        st.info("Sem histórico patrimonial disponível em `saldos_patrimoniais_mensais`.")
        return

    c_hor, c_mes = st.columns([1.6, 1.0], gap="medium")
    with c_hor:
        horizonte = st.radio(
            "Horizonte histórico:",
            options=list(HORIZONTES_PATRIMONIO),
            index=0,
            horizontal=True,
            key="tesouraria_horizonte_patrimonio",
        )
    with c_mes:
        idx_default = meses.index(mes_padrao) if mes_padrao in meses else len(meses) - 1
        mes_pat = st.selectbox(
            "Mês fechado (detalhamento):",
            options=meses,
            index=idx_default,
            key="tesouraria_mes_patrimonio",
        )

    dados = preparar_series_patrimonio(patrimonio, mes_pat)
    df_ev = dados["df_evolucao"]
    df_div = dados["df_dividas_credor"]
    df_rec = dados["df_recebiveis_adquirente"]

    with ef_card():
        st.markdown(f"#### Evolução Patrimonial Mensal · {horizonte}")
        fig_ev = construir_grafico_evolucao_patrimonial(df_ev, horizonte)
        st.plotly_chart(fig_ev, use_container_width=True)

    c_div, c_rec = st.columns(2, gap="medium")
    with c_div:
        with ef_card():
            st.markdown(f"#### Dívidas em Aberto por Credor ({mes_pat})")
            if df_div.empty:
                st.info(f"Sem dívidas em aberto registradas em {mes_pat}.")
            else:
                df_div_ord = df_div.sort_values("Valor_num", ascending=True)
                fig_div = go.Figure()
                aplicar_tema_plotly(fig_div)
                fig_div.add_trace(
                    go.Bar(
                        x=df_div_ord["Valor_num"],
                        y=df_div_ord["Credor"],
                        orientation="h",
                        marker=dict(color=CORES_PATRIMONIO["Dívidas Totais"]),
                        text=[f"{v} ({p})" for v, p in zip(df_div_ord["Saldo em aberto"], df_div_ord["%"])],
                        textposition="outside",
                        cliponaxis=False,
                        customdata=list(zip(df_div_ord["Saldo em aberto"], df_div_ord["%"])),
                        hovertemplate="<b>%{y}</b><br>%{customdata[0]} (%{customdata[1]})<extra></extra>",
                    )
                )
                max_d = float(df_div_ord["Valor_num"].max() or 0.0)
                fig_div.update_layout(
                    height=max(250, 42 * len(df_div_ord) + 60),
                    xaxis=dict(title="R$", range=[0, max_d * 1.42 if max_d > 0 else 1], automargin=True),
                    yaxis=dict(title="", automargin=True),
                    showlegend=False,
                    margin=dict(t=24, b=40, l=12, r=36),
                )
                st.plotly_chart(fig_div, use_container_width=True)
                st.dataframe(df_div[["Credor", "Saldo em aberto", "%"]], use_container_width=True, hide_index=True)

    with c_rec:
        with ef_card():
            st.markdown(f"#### Composição de A Receber ({mes_pat})")
            if df_rec.empty:
                st.info(f"Sem recebíveis detalhados registrados em {mes_pat}.")
            else:
                df_rec_ord = df_rec.sort_values("Valor_num", ascending=True)
                fig_rec = go.Figure()
                aplicar_tema_plotly(fig_rec)
                fig_rec.add_trace(
                    go.Bar(
                        x=df_rec_ord["Valor_num"],
                        y=df_rec_ord["Adquirente"],
                        orientation="h",
                        marker=dict(color=CORES_PATRIMONIO["A Receber Total"]),
                        text=[f"{v} ({p})" for v, p in zip(df_rec_ord["A Receber"], df_rec_ord["%"])],
                        textposition="outside",
                        cliponaxis=False,
                        customdata=list(zip(df_rec_ord["A Receber"], df_rec_ord["%"])),
                        hovertemplate="<b>%{y}</b><br>%{customdata[0]} (%{customdata[1]})<extra></extra>",
                    )
                )
                max_r = float(df_rec_ord["Valor_num"].max() or 0.0)
                fig_rec.update_layout(
                    height=max(250, 42 * len(df_rec_ord) + 60),
                    xaxis=dict(title="R$", range=[0, max_r * 1.42 if max_r > 0 else 1], automargin=True),
                    yaxis=dict(title="", automargin=True),
                    showlegend=False,
                    margin=dict(t=24, b=40, l=12, r=36),
                )
                st.plotly_chart(fig_rec, use_container_width=True)
                st.dataframe(df_rec[["Adquirente", "A Receber", "%"]], use_container_width=True, hide_index=True)

    c_endiv, c_est = st.columns(2, gap="medium")
    with c_endiv:
        with ef_card():
            st.markdown(f"#### Evolução Mensal do Endividamento · {horizonte}")
            st.plotly_chart(construir_grafico_endividamento(df_ev, horizonte), use_container_width=True)

    with c_est:
        with ef_card():
            st.markdown(f"#### Evolução Mensal do Estoque · {horizonte}")
            fig_est = construir_grafico_estoque(df_ev, horizonte)
            if not fig_est.data:
                st.info("Sem histórico de estoque disponível no horizonte selecionado.")
            else:
                st.plotly_chart(fig_est, use_container_width=True)


def render_tesouraria(
    posicao: Optional[Dict[str, Any]],
    patrimonio: Optional[Dict[str, Any]],
    sync_log: Optional[Dict[str, Any]],
    carregar_bloco_fn: Callable[[Optional[str]], Dict[str, Any]],
    *,
    erro_carga: str = "",
) -> None:
    """Renderiza a aba de 1º nível Tesouraria & Gestores."""
    section_header(
        "Tesouraria & Gestores",
        "Posição diária de caixa, previsão de 14 dias, indicadores mensais em fonte única e evolução patrimonial.",
        tip="Sincronizado automaticamente 3x/dia da planilha de Tesouraria + bases oficiais FCerta e Conta Azul.",
        kicker="Tesouraria",
    )

    if erro_carga:
        st.error(esc_md(f"Falha temporária ao carregar dados de Tesouraria (SQLite): {erro_carga}"))
        return

    pos = posicao or {}
    pat = patrimonio or {}
    meses_saldos = pat.get("meses") or []

    if not pos.get("dia_ref") and not meses_saldos:
        _render_cabecalho_status({"status_caixa": "SEM DADO", "dia_ref": None}, sync_log)
        st.info(
            "Os dados de Tesouraria & Gestores ainda não foram sincronizados neste banco. "
            "Assim que o sync automático de Tesouraria (3x/dia) ou `python -m src.tesouraria_sheets_sync` "
            "executar, a posição diária, previsão de 14 dias e histórico patrimonial aparecerão aqui."
        )
        return

    _render_cabecalho_status(pos, sync_log)
    _render_faixa_5_kpis(pos)

    tab_cp, tab_mensal, tab_pat = st.tabs([
        "Curto Prazo (8d & 14d)",
        "Painel Mensal & Prazos",
        "Patrimônio & Dívidas (Histórico)",
    ])

    with tab_cp:
        if not pos.get("dia_ref"):
            st.info("Ainda não há registros diários sincronizados em `tesouraria_diaria`.")
        else:
            _render_subaba_curto_prazo(pos)

    mes_escolhido: Optional[str] = meses_saldos[-1] if meses_saldos else None
    with tab_mensal:
        mes_escolhido = _render_subaba_mensal(meses_saldos, carregar_bloco_fn)

    with tab_pat:
        _render_subaba_patrimonio(pat, mes_escolhido)
