"""Página modular: Tesouraria & Gestores (Posição Diária, Curto Prazo, Mensal e Patrimônio)."""
from __future__ import annotations

import datetime as dt
import html
from typing import Any, Callable, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ui.components import ef_card, esc_md, kpi_card, section_header
from ui.theme import ACCENT, DANGER, FOREST, MINT, MUTED, aplicar_tema_plotly

_DIAS_SEMANA_PT = ("seg.", "ter.", "qua.", "qui.", "sex.", "sáb.", "dom.")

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


def fmt_delta_diario(delta_pct: float | None, *, sufixo: str = " vs. dia ant.") -> Tuple[Optional[str], str]:
    if delta_pct is None or pd.isna(delta_pct):
        return None, "flat"
    val = float(delta_pct)
    sinal = "+" if val > 0 else ""
    texto = f"{sinal}{val:,.1f}%".replace(".", ",") + sufixo
    direcao = "up" if val > 0.001 else ("down" if val < -0.001 else "flat")
    return texto, direcao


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
                "Recebimentos": fmt_moeda_tesouraria(r.get("recebimentos")),
                "Pagamentos": fmt_moeda_tesouraria(r.get("pagamentos")),
                "Resultado do dia": fmt_moeda_tesouraria(r.get("resultado_dia")),
                "Caixa livre": fmt_moeda_tesouraria(sl),
                "saldo_livre_num": float(sl) if sl is not None else None,
            }
        )
    return pd.DataFrame(linhas)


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


def calcular_taxa_efetiva_antecipacao(bruto: float | None, juros: float | None) -> float | None:
    if bruto is None or juros is None or abs(bruto) < 1e-9 or bruto <= 0:
        return None
    return round((float(juros) / float(bruto)) * 100.0, 2)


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


def preparar_blocos_mensais(bloco: Dict[str, Any]) -> Dict[str, List[Dict[str, str]]]:
    """Organiza os 5 blocos gerenciais do Painel Mensal & Prazos."""
    deriv = bloco.get("derivados") or {}
    formulas_selo = (
        "Fallback planilha"
        if bloco.get("formulas_fallback")
        else ("FCerta (NRRQU)" if bloco.get("formulas") is not None else "Indisponível")
    )

    return {
        "Compras": [
            {"Indicador": "Pedidos - QIV", "Valor": fmt_moeda_tesouraria(bloco.get("pedidos_qiv")), "Fonte": "Alimentar Gestores"},
            {"Indicador": "Pagamentos (Compras Pagas)", "Valor": fmt_moeda_tesouraria(bloco.get("compras_pagas")), "Fonte": "Saldos"},
            {"Indicador": "Estoque Total", "Valor": fmt_moeda_tesouraria(bloco.get("estoque_total")), "Fonte": "Saldos"},
            {"Indicador": "Perda de estoque", "Valor": fmt_moeda_tesouraria(bloco.get("perda_estoque")), "Fonte": "Alimentar Gestores"},
        ],
        "Despesas & Produção": [
            {"Indicador": "Pessoal (Salários + Encargos)", "Valor": fmt_moeda_tesouraria(bloco.get("pessoal")), "Fonte": "Conta Azul (1A)"},
            {"Indicador": "Fórmulas", "Valor": fmt_num_br(bloco.get("formulas"), precision=0), "Fonte": formulas_selo},
            {"Indicador": "Pessoal por fórmula", "Valor": fmt_moeda_tesouraria(deriv.get("pessoal_por_formula")), "Fonte": "Derivado"},
        ],
        "Prazos & Ciclo Financeiro": [
            {"Indicador": "Prazo de Estoque (PME)", "Valor": fmt_num_br(deriv.get("prazo_estoque"), precision=1, sufixo=" dias"), "Fonte": "Estoque / CMV × 30"},
            {"Indicador": "Prazo de Pagamento (PMP)", "Valor": fmt_num_br(deriv.get("prazo_pagamento"), precision=1, sufixo=" dias"), "Fonte": "Fornecedores / Pedidos × 30"},
            {"Indicador": "Prazo de Recebimento (PMR)", "Valor": fmt_num_br(deriv.get("prazo_recebimento"), precision=1, sufixo=" dias"), "Fonte": "A Receber / Faturamento × 30"},
            {"Indicador": "Ciclo Financeiro", "Valor": fmt_num_br(deriv.get("ciclo_financeiro"), precision=1, sufixo=" dias"), "Fonte": "PME + PMR − PMP"},
        ],
        "Financiamento (Mês Fechado)": [
            {"Indicador": "Dívidas Totais", "Valor": fmt_moeda_tesouraria(bloco.get("total_dividas")), "Fonte": "Saldos"},
            {"Indicador": "Antecipações PagSeguro Lojas", "Valor": fmt_moeda_tesouraria(bloco.get("antecipacoes_pagseguro_lojas")), "Fonte": "Saldos"},
            {"Indicador": "Taxa de Antecipação", "Valor": fmt_moeda_tesouraria(bloco.get("taxa_antecipacao_pagseguro_lojas")), "Fonte": "Saldos"},
        ],
        "Produtividade": [
            {"Indicador": "Faturamento (Toda a Rede)", "Valor": fmt_moeda_tesouraria(bloco.get("faturamento")), "Fonte": "FCerta"},
            {"Indicador": "CMV (Líquido ANA)", "Valor": fmt_moeda_tesouraria(bloco.get("cmv")), "Fonte": "FCerta"},
            {"Indicador": "Pessoas", "Valor": fmt_num_br(bloco.get("pessoas"), precision=0), "Fonte": "Alimentar Gestores"},
            {"Indicador": "Faturamento por pessoa", "Valor": fmt_moeda_tesouraria(deriv.get("faturamento_por_pessoa")), "Fonte": "Derivado"},
        ],
    }


def classificar_adquirente(conta: str) -> str:
    low = str(conta or "").strip().lower()
    for nome, termos in _ADQUIRENTES_REGRAS:
        if any(t in low for t in termos):
            return nome
    return "Outros"


def preparar_series_patrimonio(
    patrimonio: Optional[Dict[str, Any]],
    mes_selecionado: Optional[str] = None,
) -> Dict[str, Any]:
    """Prepara DataFrames de evolução mensal, dívidas por credor e recebíveis por adquirente."""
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
    div_mes = dividas_map.get(mes_ref, []) if mes_ref else []
    df_div = pd.DataFrame(
        [
            {
                "Credor": d.get("credor"),
                "Valor_num": float(d.get("valor") or 0.0),
                "Saldo em aberto": fmt_moeda_tesouraria(d.get("valor")),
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

    df_rec = pd.DataFrame(
        [
            {
                "Adquirente": k,
                "Valor_num": v,
                "A Receber": fmt_moeda_tesouraria(v),
            }
            for k, v in sorted(agrupado.items(), key=lambda kv: -abs(kv[1]))
        ]
    )

    return {
        "mes_ref": mes_ref,
        "df_evolucao": df_evol,
        "df_dividas_credor": df_div,
        "df_recebiveis_adquirente": df_rec,
    }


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
        if df_14.empty:
            st.info("Sem série de previsão de 14 dias disponível.")
        else:
            cores = [
                DANGER if (v is not None and v < 0) else ACCENT
                for v in df_14["saldo_livre_num"]
            ]
            hover_vals = [fmt_moeda_tesouraria(v) for v in df_14["saldo_livre_num"]]

            fig = go.Figure()
            fig.add_trace(
                go.Bar(
                    x=df_14["Data"],
                    y=df_14["saldo_livre_num"],
                    name="Caixa Livre",
                    marker_color=cores,
                    customdata=hover_vals,
                    hovertemplate="<b>%{x}</b><br>Caixa livre: %{customdata}<extra></extra>",
                )
            )
            fig.add_trace(
                go.Scatter(
                    x=df_14["Data"],
                    y=df_14["saldo_livre_num"],
                    mode="lines+markers",
                    name="Tendência",
                    line=dict(color=FOREST, width=2.2),
                    marker=dict(size=7, color=cores),
                    customdata=hover_vals,
                    hovertemplate="<b>%{x}</b><br>Caixa livre: %{customdata}<extra></extra>",
                )
            )
            fig.add_hline(
                y=0,
                line_dash="dash",
                line_color=DANGER,
                line_width=1.5,
                annotation_text="R$ 0",
                annotation_position="top left",
            )
            fig.update_layout(
                height=340,
                showlegend=False,
                yaxis_title="Saldo Livre (R$)",
                xaxis_title="",
                bargap=0.32,
            )
            aplicar_tema_plotly(fig)
            st.plotly_chart(fig, use_container_width=True)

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
            st.dataframe(df_8, use_container_width=True, hide_index=True)

    ant = montar_resumo_antecipacoes_corrente(posicao.get("antecipacoes_mes_corrente"))
    with ef_card():
        st.markdown(f"#### Antecipações do Mês Corrente ({ant['mes_ano']})")
        st.caption(
            esc_md(
                f"Escopo exclusivo: **{ant['rotulo_escopo']}** — não mistura com os totais "
                "do mês fechado (aba Saldos)."
            )
        )
        c1, c2, c3, c4 = st.columns(4, gap="small")
        with c1:
            kpi_card("Antecipações Bruto", ant["bruto_fmt"], tip="Soma de 'Total: R$ ...' na coluna R (Observações) no mês corrente.")
        with c2:
            kpi_card("Antecipações Líquido", ant["liquido_fmt"], tip="Soma de Crédito de Antecipação (coluna G) no mês corrente.")
        with c3:
            kpi_card("Juros das Antecipações", ant["juros_fmt"], tip="Diferença Bruto − Líquido no mês em andamento.")
        with c4:
            kpi_card("Taxa Efetiva (%)", ant["taxa_fmt"], tip="Juros / Bruto × 100 no mês corrente.")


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

    blocos = preparar_blocos_mensais(bloco)

    col_esq, col_dir = st.columns(2, gap="medium")
    with col_esq:
        with ef_card():
            st.markdown("#### Compras")
            st.dataframe(pd.DataFrame(blocos["Compras"]), use_container_width=True, hide_index=True)

        with ef_card():
            st.markdown("#### Prazos & Ciclo Financeiro")
            st.dataframe(pd.DataFrame(blocos["Prazos & Ciclo Financeiro"]), use_container_width=True, hide_index=True)

        with ef_card():
            st.markdown("#### Produtividade")
            st.dataframe(pd.DataFrame(blocos["Produtividade"]), use_container_width=True, hide_index=True)

    with col_dir:
        with ef_card():
            st.markdown("#### Despesas & Produção")
            st.dataframe(pd.DataFrame(blocos["Despesas & Produção"]), use_container_width=True, hide_index=True)

        with ef_card():
            st.markdown(f"#### Financiamento (Mês Fechado · {mes_sel})")
            st.dataframe(pd.DataFrame(blocos["Financiamento (Mês Fechado)"]), use_container_width=True, hide_index=True)

    meta = bloco.get("metadados_planilha") or {}
    att_info = ""
    if meta.get("atualizado_em_planilha"):
        att_info = f" · Inputs manuais atualizados em {fmt_data_br(meta['atualizado_em_planilha'])}"
        if meta.get("atualizado_por"):
            att_info += f" ({meta['atualizado_por']})"

    st.caption(
        esc_md(
            "Fonte única por bloco: **FCerta** (`resultados_consolidados`: Faturamento e CMV Toda a Rede; "
            "`fcerta_formulas_mensais`: Fórmulas com fallback sinalizado), "
            "**Conta Azul** (`fluxo_caixa_consolidado`: Pessoal = DESPESAS_PESSOAL + ENCARGOS_PESSOAL), "
            "**Saldos** (Estoque, Compras Pagas, Dívidas e Antecipações do mês fechado) e "
            "**Alimentar Gestores** (apenas 4 inputs manuais: Pedidos - QIV, Perda de estoque, "
            f"Pessoas e Fornecedores a pagar){att_info}."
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

    idx_default = meses.index(mes_padrao) if mes_padrao in meses else len(meses) - 1
    mes_pat = st.selectbox(
        "Mês fechado para detalhamento de dívidas e recebíveis:",
        options=meses,
        index=idx_default,
        key="tesouraria_mes_patrimonio",
    )

    dados = preparar_series_patrimonio(patrimonio, mes_pat)
    df_ev = dados["df_evolucao"]
    df_div = dados["df_dividas_credor"]
    df_rec = dados["df_recebiveis_adquirente"]

    with ef_card():
        st.markdown(f"#### Evolução Patrimonial Mensal ({meses[0]} → {meses[-1]})")
        fig_ev = go.Figure()
        series_cfg = [
            ("Caixa Bancário", FOREST, "solid"),
            ("A Receber Total", ACCENT, "solid"),
            ("Dívidas Totais", DANGER, "dash"),
            ("Posição Líquida", MINT, "solid"),
        ]
        for col, cor, dash in series_cfg:
            if col not in df_ev.columns:
                continue
            vals = df_ev[col]
            hover = [fmt_moeda_tesouraria(v) for v in vals]
            fig_ev.add_trace(
                go.Scatter(
                    x=df_ev["Mês/Ano"],
                    y=vals,
                    mode="lines+markers",
                    name=col,
                    line=dict(color=cor, width=2.4, dash=dash),
                    marker=dict(size=5),
                    customdata=hover,
                    hovertemplate=f"<b>%{{x}}</b><br>{col}: %{{customdata}}<extra></extra>",
                )
            )
        fig_ev.add_hline(y=0, line_dash="dot", line_color=MUTED, line_width=1.0)
        fig_ev.update_layout(height=360, yaxis_title="R$", xaxis_title="", hovermode="x unified")
        aplicar_tema_plotly(fig_ev)
        st.plotly_chart(fig_ev, use_container_width=True)

    c_div, c_rec = st.columns(2, gap="medium")
    with c_div:
        with ef_card():
            st.markdown(f"#### Dívidas em Aberto por Credor ({mes_pat})")
            if df_div.empty:
                st.info(f"Sem dívidas em aberto registradas em {mes_pat}.")
            else:
                df_div_ord = df_div.sort_values("Valor_num", ascending=True)
                fig_div = go.Figure(
                    go.Bar(
                        x=df_div_ord["Valor_num"],
                        y=df_div_ord["Credor"],
                        orientation="h",
                        marker_color=DANGER,
                        customdata=df_div_ord["Saldo em aberto"],
                        hovertemplate="<b>%{y}</b><br>%{customdata}<extra></extra>",
                    )
                )
                fig_div.update_layout(
                    height=max(240, 42 * len(df_div_ord) + 60),
                    xaxis_title="R$",
                    yaxis_title="",
                    showlegend=False,
                )
                aplicar_tema_plotly(fig_div)
                st.plotly_chart(fig_div, use_container_width=True)
                st.dataframe(df_div[["Credor", "Saldo em aberto"]], use_container_width=True, hide_index=True)

    with c_rec:
        with ef_card():
            st.markdown(f"#### Composição de A Receber por Adquirente ({mes_pat})")
            if df_rec.empty:
                st.info(f"Sem recebíveis detalhados registrados em {mes_pat}.")
            else:
                df_rec_ord = df_rec.sort_values("Valor_num", ascending=True)
                fig_rec = go.Figure(
                    go.Bar(
                        x=df_rec_ord["Valor_num"],
                        y=df_rec_ord["Adquirente"],
                        orientation="h",
                        marker_color=ACCENT,
                        customdata=df_rec_ord["A Receber"],
                        hovertemplate="<b>%{y}</b><br>%{customdata}<extra></extra>",
                    )
                )
                fig_rec.update_layout(
                    height=max(240, 42 * len(df_rec_ord) + 60),
                    xaxis_title="R$",
                    yaxis_title="",
                    showlegend=False,
                )
                aplicar_tema_plotly(fig_rec)
                st.plotly_chart(fig_rec, use_container_width=True)
                st.dataframe(df_rec[["Adquirente", "A Receber"]], use_container_width=True, hide_index=True)

    c_endiv, c_est = st.columns(2, gap="medium")
    with c_endiv:
        with ef_card():
            st.markdown("#### Evolução Mensal do Endividamento")
            vals_d = df_ev["Dívidas Totais"]
            fig_endiv = go.Figure(
                go.Bar(
                    x=df_ev["Mês/Ano"],
                    y=vals_d,
                    marker_color=DANGER,
                    customdata=[fmt_moeda_tesouraria(v) for v in vals_d],
                    hovertemplate="<b>%{x}</b><br>Dívidas: %{customdata}<extra></extra>",
                )
            )
            fig_endiv.update_layout(height=280, yaxis_title="R$", xaxis_title="", showlegend=False)
            aplicar_tema_plotly(fig_endiv)
            st.plotly_chart(fig_endiv, use_container_width=True)

    with c_est:
        with ef_card():
            st.markdown("#### Evolução Mensal do Estoque")
            vals_e = df_ev["Estoque Total"]
            fig_est = go.Figure(
                go.Scatter(
                    x=df_ev["Mês/Ano"],
                    y=vals_e,
                    mode="lines+markers",
                    line=dict(color=FOREST, width=2.4),
                    marker=dict(size=5, color=FOREST),
                    customdata=[fmt_moeda_tesouraria(v) for v in vals_e],
                    hovertemplate="<b>%{x}</b><br>Estoque: %{customdata}<extra></extra>",
                )
            )
            fig_est.update_layout(height=280, yaxis_title="R$", xaxis_title="", showlegend=False)
            aplicar_tema_plotly(fig_est)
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
