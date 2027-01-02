"""Módulo C — Simulador / Forecast DRE calibrado com DRE Gerencial, Lucro Real e Ponto de Equilíbrio."""
from __future__ import annotations

import html
import math
from typing import Any, Callable, Dict, List, Optional, Tuple

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from dateutil.relativedelta import relativedelta
from scipy.stats import linregress

from src.database import carregar_lancamentos_caixa, listar_meses_caixa
from src.forecast_baseline import (
    CAT_CMV_IND,
    CAT_CSP_MANI,
    CAT_DESP_FIN,
    CAT_EMPRESTIMOS,
    CAT_IR_CSLL,
    CAT_JUROS,
    CAT_REC_FIN,
    CAT_RETIRADAS,
    CAT_ROB,
    DEFAULT_ALIQUOTA_IR_CSLL_LUCRO_REAL,
    DEFAULT_META_MARGEM_LIQUIDA,
    DEFAULT_PCT_VARIAVEIS,
    GRUPOS_FIXOS_DRE_FORECAST,
    GRUPOS_VARIAVEIS_DRE_FORECAST,
    LINHAS_FIXAS,
    LINHAS_VARIAVEIS,
    _eh_ultimo_dia_mes,
    baseline_trimestre_caixa,
    calcular_ponto_equilibrio,
    dias_uteis_mes_cheio,
    media_mensal_trimestre,
    meses_caixa_trimestre_fechado,
    pct_sobre_rob,
    projetar_dre_forecast,
    recebimento_manipulacao_revenda,
    totais_cmv_trimestre_fechado,
)
from ui.components import _esc_md, ef_card, kpi_card, section_header, tooltip_label
from ui.export_excel import download_excel_button
from ui.pages.tesouraria import fmt_moeda_compacta, fmt_moeda_tesouraria
from ui.theme import (
    ACCENT,
    AMBER,
    BG_DARK,
    BORDER,
    BORDER_DARK,
    CARD,
    CARD_DARK,
    CHART_LABEL_DARK,
    CHART_LABEL_LIGHT,
    DANGER,
    DELTA_NEG_DARK,
    FOREST,
    MINT,
    MINT_BRIGHT,
    MINT_SOFT,
    MINT_SOFT_DARK,
    MUTED,
    MUTED_DARK,
    TEXT,
    TEXT_DARK,
    _theme_type,
    aplicar_tema_plotly,
)

LENTE_SANKEY = "Fluxo (Sankey)"
LENTE_REGUA = "Régua de Degraus"
LENTE_SENSIBILIDADE = "Sensibilidade"
LENTE_PONTE = "Ponte do Lucro"
LENTES_COCKPIT_FORECAST: Tuple[str, ...] = (
    LENTE_SANKEY,
    LENTE_REGUA,
    LENTE_SENSIBILIDADE,
    LENTE_PONTE,
)


def _hex_to_rgba(hex_color: str, alpha: float) -> str:
    """Converte token #RRGGBB da Paleta 6 em rgba(...) sem hex literal."""
    h = str(hex_color).lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha:.2f})"


def _render_tip(texto: str, *, align: str = "center", down: bool = False) -> str:
    """Renderiza ícone '?' acessível com tooltip HTML escapado e anti-corte."""
    safe = html.escape(str(texto), quote=True)
    classes = ["ef-tip"]
    if align == "left":
        classes.append("is-left")
    elif align == "right":
        classes.append("is-right")
    if down:
        classes.append("is-down")
    cls = " ".join(classes)
    return (
        f'<span class="{cls}">'
        f'<span class="ef-tip-btn" tabindex="0" aria-label="{safe}">?</span>'
        f'<span class="ef-tip-box" role="tooltip">{safe}</span>'
        "</span>"
    )


_TIPS_LENTES_COCKPIT: Dict[str, str] = {
    LENTE_SANKEY: "Mostra para onde vai cada real da Receita Operacional Bruta até virar Lucro Líquido ou sair em custos, despesas e impostos.",
    LENTE_REGUA: "Posiciona o Forecast atual entre os pontos de equilíbrio (EBITDA e Lucro) e as metas de margem líquida configuradas.",
    LENTE_SENSIBILIDADE: "Simula como o Lucro Líquido varia quando a ROB sobe ou cai, já considerando a mudança de alíquota efetiva do Lucro Real.",
    LENTE_PONTE: "Decompõe o que explica a diferença entre o Lucro Líquido da Média 3M e o Lucro Líquido projetado neste mês.",
}

_TIPS_SCORECARD_LINHAS: Dict[str, str] = {
    "Receita Operacional Bruta": "Faturamento bruto total antes de deduções e impostos sobre venda, base de 100% da Análise Vertical (AV).",
    "Gasto Variável": "Soma de deduções/impostos sobre venda, CMV/CSP e despesas que oscilam conforme o volume vendido (comissão, cartões, frete, marketing variável).",
    "Margem de Contribuição": "Valor que sobra da receita após os gastos variáveis para pagar os custos fixos e gerar resultado operacional.",
    "Gasto Fixo": "Custos e despesas estruturais que pouco mudam com a venda do mês (pessoal fixo, aluguel, energia, administrativo e serviços contínuos).",
    "EBITDA": "Geração operacional de resultado antes de depreciação, resultado financeiro e impostos sobre o lucro (IRPJ/CSLL).",
    "Lucro Líquido": "Resultado final estimado após descontar depreciação, resultado financeiro líquido e IRPJ/CSLL.",
}

_TIPS_LINHAS_DRE_FORECAST: Dict[str, str] = {
    "Receita Operacional Bruta (ROB)": "Receita bruta projetada antes de impostos e devoluções sobre venda; base de 100% da análise vertical.",
    "Deduções / Impostos sobre Venda": "Tributos incidentes diretamente sobre o faturamento bruto (ex.: PIS, COFINS, ICMS e ISS).",
    "Receita Líquida": "Receita Operacional Bruta menos deduções e impostos diretos sobre venda.",
    "Custos e Despesas Variáveis": "Total de materiais (CMV/CSP) somado às despesas variáveis que acompanham o volume de vendas.",
    "CMV / CSP — Materiais": "Custo das mercadorias vendidas e insumos usados na manipulação. Por padrão usa o FCerta; pode alternar para o fator CSP Contábil no Simulador.",
    "CMV — Materiais": "Custo das mercadorias vendidas e insumos usados na manipulação. Por padrão usa o FCerta; pode alternar para o fator CSP Contábil no Simulador.",
    "Margem de Contribuição": "Receita Líquida menos custos e despesas variáveis — quanto sobra para cobrir os custos fixos.",
    "Custos e Despesas Fixos": "Soma das despesas estruturais mensais da operação, incluindo folha, provisões, administrativo e serviços fixos.",
    "EBITDA": "Lucro antes de juros, impostos sobre lucro, depreciação e amortização — mede o desempenho operacional puro.",
    "Depreciação / Amortização": "Desgaste contábil mensal de equipamentos, móveis e benfeitorias (não representa saída imediata de caixa).",
    "Resultado Financeiro Líquido": "Receitas financeiras líquidas menos despesas financeiras e juros de antecipação de recebíveis.",
    "Lucro Antes do IRPJ/CSLL (LAIR)": "EBITDA menos depreciação mais resultado financeiro líquido; base de cálculo do IRPJ/CSLL no Lucro Real.",
    "IRPJ / CSLL": "Impostos sobre o lucro projetados (no Lucro Real, incidem apenas quando o LAIR é positivo).",
    "Lucro Líquido": "Resultado final da DRE projetada após todos os custos, despesas, depreciação, financeiro e impostos sobre lucro.",
}

_TIPS_VAR_DRE_SIM: Dict[str, str] = {
    "MARKETING_DIGITAL": "Percentual da ROB destinado a mídia paga, tráfego digital, redes sociais e influenciadores.",
    "COMISSAO_PREMIOS": "Percentual da ROB gasto com comissões e prêmios variáveis vinculados às vendas.",
    "TAXA_CARTAO": "Percentual da ROB retido em taxas administrativas de cartões de débito, crédito e maquininhas.",
    "MARKETING_PARCEIROS": "Percentual da ROB voltado a parcerias e relacionamento com profissionais da saúde.",
    "FRETE_POSTAIS": "Percentual da ROB gasto com entregas, motoboys, correios e despesas postais de pedidos.",
    "DEVOLUCOES": "Percentual da ROB referente a cancelamentos, trocas ou devoluções de vendas.",
    "OUTROS_VARIAVEIS": "Demais despesas variáveis residuais medidas como percentual da ROB na DRE Gerencial.",
}

_TIPS_FIX_DRE_SIM: Dict[str, str] = {
    "CSP - PESSOAL": "Folha operacional de manipulação/produção com encargos e provisões mensais de férias e 13º salário.",
    "DESPESAS OPERACIONAIS": "Gastos fixos de funcionamento das lojas e laboratório (aluguel, energia, água, telefonia, limpeza e manutenção).",
    "DESPESAS ADMINISTRATIVAS": "Despesas fixas de retaguarda, sistemas, contabilidade, jurídico e suporte administrativo.",
    "DESPESAS COMERCIAIS": "Despesas comerciais fixas que não oscilam diretamente com cada venda realizada.",
    "DESPESAS PESSOAL": "Folha administrativa e comercial fixa com encargos e provisões mensais.",
    "DESPESAS TRIBUTARIAS": "Taxas, alvarás, tributos fixos e demais despesas gerais não vinculadas ao faturamento.",
}

_TIPS_VAR_CAIXA_SIM: Dict[str, str] = {
    "MARKETING_DIGITAL": "Percentual da ROB pago em anúncios e ações digitais no regime de caixa (Conta Azul).",
    "IMPOSTOS_SOBRE_VENDA": "Percentual da ROB estimado para pagamentos de PIS, COFINS, ISS e ICMS no caixa.",
    "DESPESAS_POSTAIS": "Percentual da ROB pago em fretes, correios e envios no caixa.",
    "COMISSAO_SOBRE_VENDAS": "Percentual da ROB pago em comissões variáveis de vendas.",
    "TAXA_CARTAO_CREDITO": "Percentual da ROB pago em taxas de operadoras de cartão.",
    "MARKETING_PARCEIROS": "Percentual da ROB pago a parceiros e prescritores.",
    "DEVOLUCOES": "Percentual da ROB devolvido a clientes (reembolsos/estornos) no caixa.",
}

_TIPS_FIX_CAIXA_SIM: Dict[str, str] = {
    "DESPESAS_PESSOAL": "Média mensal paga em salários e folha fixa no Conta Azul.",
    "ENCARGOS_PESSOAL": "Média mensal paga em INSS, FGTS e encargos trabalhistas.",
    "SERVICOS_TERCEIROS": "Média mensal paga a prestadores de serviços fixos (TI, contabilidade, consultorias).",
    "ALUGUEL_AGUA_LUZ_TELEFONE": "Média mensal paga em ocupação e utilidades das unidades.",
    "PROVISAO_SALARIO_FGTS_INSS": "Reserva mensal estimada para 13º salário e encargos correlatos.",
    "DESPESAS_TRANSPORTE": "Média mensal paga em combustível, deslocamento e transporte fixo.",
    "DESPESAS_GERAIS": "Média mensal paga em materiais de consumo e despesas gerais de escritório/loja.",
    "COMPRA_BENS_PEQUENO_VALOR": "Média mensal paga em utensílios e bens de pequeno valor.",
    "MARKETING_SAZONAL": "Média mensal paga em campanhas institucionais ou sazonais fixas.",
    "TARIFAS_BANCARIAS": "Média mensal paga em mensalidades, tarifas de conta e manutenção bancária.",
}


def _tip_linha_dre(conta: str) -> str:
    if conta in _TIPS_LINHAS_DRE_FORECAST:
        return _TIPS_LINHAS_DRE_FORECAST[conta]
    for prefixo, msg in _TIPS_LINHAS_DRE_FORECAST.items():
        if conta.startswith(prefixo):
            return msg
    return ""

TIP_ROB = (
    "Receita operacional bruta projetada para o mês cheio. "
    "Ritmo FCerta por dia útil multiplicado pelos DU totais do mês, "
    "com ajuste opcional pelo fator histórico ROB / FCerta dos mesmos 3 meses."
)
TIP_PAINEL = (
    "Por padrão usa a DRE Gerencial (Competência, últimos 3 meses XLSX fechados) "
    "com CMV FCerta, Depreciação real, Provisões e IRPJ/CSLL no Lucro Real (34% sobre LAIR positivo). "
    "O modo Fluxo de Caixa (Conta Azul) continua disponível a 1 clique."
)

FONTE_DRE = "DRE Gerencial (Competência)"
FONTE_CAIXA = "Fluxo de Caixa (Conta Azul)"

SUBTOTAIS = {
    "Receita Operacional Bruta",
    "Gasto variável",
    "Margem de contribuição",
    "Gasto fixo",
    "EBITDA",
    "Lucro Líquido",
}


def _delta_dir(delta_str: str) -> str:
    if delta_str.startswith("+"):
        return "up"
    if delta_str.startswith("-"):
        return "down"
    return "flat"


def _safe_sum(df: Optional[pd.DataFrame], col: str) -> float:
    if df is None or df.empty or col not in df.columns:
        return 0.0
    return float(pd.to_numeric(df[col], errors="coerce").fillna(0).sum())


def _safe_max(df: Optional[pd.DataFrame], col: str) -> float:
    if df is None or df.empty or col not in df.columns:
        return 0.0
    series = pd.to_numeric(df[col], errors="coerce").dropna()
    return float(series.max()) if not series.empty else 0.0


def _faturamento(df: Optional[pd.DataFrame]) -> float:
    if df is None or df.empty:
        return 0.0
    return (
        _safe_sum(df, "Venda Revenda")
        + _safe_sum(df, "Venda Requisição")
        - _safe_sum(df, "DESC VER")
        - _safe_sum(df, "DESC REQ")
    )


def _pct_fmt(val: float | None, *, casas: int = 1, com_sinal: bool = False) -> str:
    if val is None or pd.isna(val):
        return "—"
    v = float(val)
    neg = v < -1e-9
    txt = f"{abs(v):,.{casas}f}%".replace(",", "X").replace(".", ",").replace("X", ".")
    if neg:
        return f"-{txt}"
    if com_sinal and v > 1e-9:
        return f"+{txt}"
    return txt


def _fmt_du(val: float | None, casas: int = 1) -> str:
    if val is None or pd.isna(val):
        return "—"
    return f"{float(val):.{casas}f}".replace(".", ",")


def _fmt_pp(val: float | None, *, casas: int = 1, com_sinal: bool = True) -> str:
    if val is None or pd.isna(val):
        return "—"
    v = float(val)
    neg = v < -1e-9
    txt = f"{abs(v):,.{casas}f} pp".replace(",", "X").replace(".", ",").replace("X", ".")
    if neg:
        return f"-{txt}"
    if com_sinal and v > 1e-9:
        return f"+{txt}"
    return txt


def _fmt_markup(val: float | None) -> str:
    if val is None or pd.isna(val):
        return "—"
    return f"{float(val):.2f}×".replace(".", ",")


def _delta_r_fmt(val: float) -> str:
    v = float(val)
    if v > 0.005:
        return f"+{fmt_moeda_tesouraria(v)}"
    return fmt_moeda_tesouraria(v)


def _rotulo_meses(meses: List[str]) -> str:
    if not meses:
        return "nenhum mês fechado"
    if len(meses) == 1:
        return meses[0]
    return ", ".join(meses[:-1]) + " e " + meses[-1]


def simulador_dre_permitido(loja_selecionada: str) -> bool:
    """Simulador DRE usa base consolidada (Rede) e só pode rodar para Toda a Rede."""
    loja = str(loja_selecionada or "").strip()
    return not loja or loja == "Toda a Rede"


def ultimo_mes_forecast_parcial(df_agrupado_mes: pd.DataFrame) -> bool:
    """Retorna True se o último mês da série de meses oficiais ainda está em andamento."""
    if df_agrupado_mes is None or df_agrupado_mes.empty or "Data Fim DT" not in df_agrupado_mes.columns:
        return False
    dt_last = pd.to_datetime(df_agrupado_mes["Data Fim DT"].iloc[-1], errors="coerce")
    if pd.isna(dt_last):
        return False
    return not _eh_ultimo_dia_mes(dt_last)


def calcular_defaults_financeiros_baseline(baseline: Dict[str, float]) -> Dict[str, float]:
    """Extrai defaults do baseline Conta Azul preservando o sinal real (sem distorção por abs())."""
    rec_fin_default = media_mensal_trimestre(baseline, CAT_REC_FIN)
    desp_fin_media = media_mensal_trimestre(baseline, CAT_DESP_FIN)
    desp_fin_default = abs(desp_fin_media) if desp_fin_media < 0 else 0.0
    p_juros_default = pct_sobre_rob(baseline, CAT_JUROS, 1.5, somente_despesa=True)
    p_ir_default = pct_sobre_rob(baseline, CAT_IR_CSLL, 4.0, somente_despesa=True) if CAT_IR_CSLL in baseline else 4.0
    return {
        "rec_fin": rec_fin_default,
        "desp_fin": desp_fin_default,
        "p_juros": p_juros_default,
        "p_ir": p_ir_default,
    }


def _render_comparativo(
    df_ant: Optional[pd.DataFrame],
    df_atual: pd.DataFrame,
    periodo_anterior: str,
    periodo_selecionado: str,
    fmt_br: Callable,
    calcular_variacao_fn: Optional[Callable],
) -> None:
    """Bloco Comparativo: Dias Úteis, Faturamento, CMV Req/Rev — anterior vs atual."""
    with ef_card():
        tip_comp = _render_tip(
            "Compara o período base com o período de comparação usando os mesmos totais do Resumo (Dias Úteis, Venda Total e CMV), mostrando variação em R$ e %.",
            align="left",
        )
        st.markdown(
            f'<h3 style="margin:0 0 4px 0;color:var(--ef-label);font-size:16px;font-weight:700;">'
            f'Comparativo (período base × comparação) {tip_comp}</h3>',
            unsafe_allow_html=True,
        )
        st.caption(
            f"Mesmos números do Resumo da sidebar + Dias Úteis. "
            f"**Atual:** {periodo_selecionado or '—'} · **Anterior:** {periodo_anterior or '—'}."
        )

        du_atual = _safe_max(df_atual, "Qtde Dias Uteis")
        fat_atual = _safe_sum(df_atual, "Venda Total")
        cmv_req_atual = _safe_sum(df_atual, "CMV Requisicao Final")
        cmv_rev_atual = _safe_sum(df_atual, "CMV Revenda")

        tem_ant = df_ant is not None and not df_ant.empty
        du_ant = _safe_max(df_ant, "Qtde Dias Uteis") if tem_ant else None
        fat_ant = _safe_sum(df_ant, "Venda Total") if tem_ant else None
        cmv_req_ant = _safe_sum(df_ant, "CMV Requisicao Final") if tem_ant else None
        cmv_rev_ant = _safe_sum(df_ant, "CMV Revenda") if tem_ant else None

        def _kpi(label: str, atual: float, ant: Optional[float], tip: str, is_du: bool = False) -> None:
            valor = f"{atual:.2f}".replace(".", ",") if is_du else fmt_br(atual, precision=2)
            if tem_ant and ant is not None and calcular_variacao_fn:
                delta = calcular_variacao_fn(atual, ant)
                kpi_card(label, valor, tip=tip, delta=delta, delta_dir=_delta_dir(delta))
            else:
                kpi_card(label, valor, tip=tip)

        c1, c2, c3, c4 = st.columns(4, gap="small")
        with c1:
            _kpi(
                "Dias Úteis",
                du_atual,
                du_ant,
                "Dias úteis comerciais do período (ponderados).",
                is_du=True,
            )
        with c2:
            _kpi("Faturamento / Venda Total", fat_atual, fat_ant, "Venda Total do período (Resumo).")
        with c3:
            _kpi("CMV Requisição", cmv_req_atual, cmv_req_ant, "CMV Requisição Final do período.")
        with c4:
            _kpi("CMV Revenda", cmv_rev_atual, cmv_rev_ant, "CMV Revenda do período.")

        if tem_ant:
            cap_ant = (
                f"Anterior — DU: {du_ant:.2f}".replace(".", ",")
                + f" · Fat: {fmt_br(fat_ant, precision=2)}"
                + f" · CMV Req: {fmt_br(cmv_req_ant, precision=2)}"
                + f" · CMV Rev: {fmt_br(cmv_rev_ant, precision=2)}"
            )
            st.caption(_esc_md(cap_ant))


def _render_trimestre_fechado(df_historico: pd.DataFrame, loja: str, fmt_br: Callable) -> None:
    """CMV e recebimento do último trimestre, só com meses já encerrados."""
    totais = totais_cmv_trimestre_fechado(df_historico)
    meses_cmv = list(totais["meses"])
    try:
        meses_caixa = meses_caixa_trimestre_fechado(meses_cmv, listar_meses_caixa())
        lancamentos = carregar_lancamentos_caixa()
    except Exception:
        meses_caixa = []
        lancamentos = pd.DataFrame()
    recebimento = recebimento_manipulacao_revenda(lancamentos, meses_caixa)

    with ef_card():
        tip_tri = _render_tip(
            "Usa apenas meses encerrados completos (último dia do mês), evitando que cortes parciais distorçam o CMV e os recebimentos do trimestre.",
            align="left",
        )
        st.markdown(
            f'<h3 style="margin:0 0 4px 0;color:var(--ef-label);font-size:16px;font-weight:700;">'
            f'Último trimestre fechado {tip_tri}</h3>',
            unsafe_allow_html=True,
        )
        recorte = ""
        if loja and loja != "Toda a Rede":
            recorte = f" CMV no recorte **{loja}**."
        st.caption(
            "Cortes parciais, como o dia 05, ficam de fora. "
            f"CMV: {_rotulo_meses(meses_cmv)} (fechamento no último dia do mês). "
            f"Recebimento de caixa: {_rotulo_meses(meses_caixa)} (extrato já conciliado, contas 10401, 10402 e 10404)."
            + recorte
        )
        c1, c2, c3 = st.columns(3, gap="small")
        with c1:
            kpi_card(
                "CMV Manipulação",
                fmt_br(float(totais["cmv_manipulacao"]), precision=2),
                tip="Soma do CMV de requisição no fechamento de cada mês encerrado do trimestre.",
            )
        with c2:
            kpi_card(
                "CMV Revenda",
                fmt_br(float(totais["cmv_revenda"]), precision=2),
                tip="Soma do CMV de revenda no fechamento de cada mês encerrado do trimestre.",
            )
        with c3:
            kpi_card(
                "Recebimento Total",
                fmt_br(recebimento, precision=2),
                tip="Recebimento de clientes no Conta Azul: manipulação (10401), revenda (10402) e os dois juntos (10404). Só meses com extrato conciliado.",
            )


def construir_tabela_forecast_html(linhas: List[Dict[str, Any]]) -> str:
    """Tabela hierárquica no padrão .ef-dre-table (LIGHT-PLANILHA.md §7)."""
    if not linhas:
        return '<div class="ef-dre-audit-sub">Sem linhas projetadas para exibir.</div>'

    rows_html: List[str] = []
    for ln in linhas:
        lvl = max(0, min(3, int(ln.get("nivel") or 0)))
        conta = str(ln.get("conta") or "")
        m3 = float(ln.get("media_3m") or 0.0)
        av3 = float(ln.get("av_3m_pct") or 0.0)
        fc = float(ln.get("forecast") or 0.0)
        avf = float(ln.get("av_fc_pct") or 0.0)
        dif = float(ln.get("diferenca") or 0.0)
        varp = ln.get("var_pct")

        m3_cls = "num ef-dre-neg" if m3 < -1e-9 else "num"
        fc_cls = "num ef-dre-neg" if fc < -1e-9 else "num"
        dif_cls = "num ef-dre-pos" if dif > 1e-9 else ("num ef-dre-neg" if dif < -1e-9 else "num")
        var_cls = (
            "num ef-dre-pos"
            if (varp is not None and float(varp) > 0.05)
            else ("num ef-dre-neg" if (varp is not None and float(varp) < -0.05) else "num")
        )
        tip_ln = _tip_linha_dre(conta)
        tip_ln_html = f" {_render_tip(tip_ln, align='left')}" if tip_ln else ""
        rows_html.append(
            f'<tr class="lvl-{lvl}">'
            f'<td>{html.escape(conta)}{tip_ln_html}</td>'
            f'<td class="{m3_cls}">{html.escape(fmt_moeda_tesouraria(m3))}</td>'
            f'<td class="num">{html.escape(_pct_fmt(av3, casas=1))}</td>'
            f'<td class="{fc_cls}">{html.escape(fmt_moeda_tesouraria(fc))}</td>'
            f'<td class="num">{html.escape(_pct_fmt(avf, casas=1))}</td>'
            f'<td class="{dif_cls}">{html.escape(fmt_moeda_tesouraria(dif))}</td>'
            f'<td class="{var_cls}">{html.escape(_pct_fmt(varp, casas=1, com_sinal=True))}</td>'
            f'</tr>'
        )

    th_m3 = _render_tip("Média mensal realizada nos últimos 3 meses XLSX fechados.", down=True)
    th_av3 = _render_tip("Análise Vertical (3M): peso de cada conta sobre a Receita Operacional Bruta média.", down=True)
    th_fc = _render_tip("Valor projetado para o mês cheio atual com base no ritmo de DU e premissas ativas.", down=True)
    th_avf = _render_tip("Análise Vertical (Forecast): peso de cada conta sobre a ROB projetada do mês.", down=True)
    th_dif = _render_tip("Diferença em reais entre o Forecast do mês atual e a Média Real 3M.", align="right", down=True)
    th_var = _render_tip("Variação percentual do Forecast em relação à Média Real 3M.", align="right", down=True)
    return (
        '<div class="ef-dre-table-wrap">'
        '<table class="ef-dre-table">'
        '<thead><tr>'
        '<th class="col-left">Conta / Grupo</th>'
        f'<th>Média Real 3M {th_m3}</th>'
        f'<th>% AV (3M) {th_av3}</th>'
        f'<th>Forecast Mês Atual {th_fc}</th>'
        f'<th>% AV (Atual) {th_avf}</th>'
        f'<th>Diferença (R$) {th_dif}</th>'
        f'<th>Var. % {th_var}</th>'
        '</tr></thead>'
        f'<tbody>{"".join(rows_html)}</tbody>'
        '</table></div>'
    )


def construir_fig_escada_pe(
    pe_info: Dict[str, Any],
    *,
    receita_projetada: float,
    dias_uteis_mes: float = 21.8,
    meta_pct: float = DEFAULT_META_MARGEM_LIQUIDA,
) -> go.Figure:
    """Escada horizontal de degraus vs. linha de corte vertical do Forecast Atual (Paleta 6)."""
    dark = _theme_type() == "dark"
    cor_label = CHART_LABEL_DARK if dark else CHART_LABEL_LIGHT
    cor_muted = MUTED_DARK if dark else MUTED
    cor_linha_fc = MINT_BRIGHT if dark else FOREST
    cor_sup = MINT if dark else FOREST
    cor_alvo_ok = MINT if dark else FOREST
    cor_alvo_pend = DELTA_NEG_DARK
    cor_pend_fill = _hex_to_rgba(MINT, 0.22 if dark else 0.34)
    cor_pend_borda = MINT if dark else ACCENT
    cor_inside_txt = BG_DARK if dark else CARD
    cor_out_alvo = TEXT_DARK if dark else TEXT
    cor_out_normal = MUTED_DARK if dark else MUTED
    cor_card = CARD_DARK if dark else CARD
    cor_borda = BORDER_DARK if dark else BORDER

    rob_fc = float(receita_projetada)
    du_seg = max(float(dias_uteis_mes), 0.1)
    degraus_validos = [
        d for d in (pe_info.get("degraus") or [])
        if d.get("viavel") and d.get("receita_necessaria") is not None
    ]

    if not degraus_validos:
        fig_v = go.Figure()
        fig_v.add_annotation(
            text="Sem degraus viáveis na margem de contribuição atual.",
            xref="paper",
            yref="paper",
            x=0.5,
            y=0.5,
            showarrow=False,
            font=dict(color=cor_label, size=12),
        )
        fig_v.update_layout(height=320, xaxis=dict(visible=False), yaxis=dict(visible=False))
        aplicar_tema_plotly(fig_v)
        fig_v.update_layout(margin=dict(t=32, b=24, l=16, r=16))
        _desativar_spikes_e_hover_unico(fig_v)
        return fig_v

    max_x = max([float(d["receita_necessaria"]) for d in degraus_validos] + [rob_fc, 1.0])
    labels: List[str] = []
    valores: List[float] = []
    cores: List[str] = []
    bordas_cor: List[str] = []
    bordas_larg: List[float] = []
    textos: List[str] = []
    posicoes: List[str] = []
    out_colors: List[str] = []
    hovers: List[str] = []

    for d in degraus_validos:
        rec = float(d["receita_necessaria"])
        du_v = float(d.get("receita_du") or (rec / du_seg))
        ll_alvo = float(d.get("lucro_liquido_alvo") or 0.0)
        m_p = float(d.get("meta_pct") or 0.0)
        eh_alvo = m_p > 0 and abs(m_p - float(meta_pct)) < 1e-4
        superado = rob_fc >= rec
        gap = rec - rob_fc

        lbl_raw = str(d["cenario"]).replace(" (alvo)", " (alvo)")
        labels.append(lbl_raw)
        valores.append(rec)

        if superado:
            cores.append(cor_alvo_ok if eh_alvo else cor_sup)
            bordas_cor.append(cor_alvo_ok if eh_alvo else cor_sup)
            bordas_larg.append(0.0)
            sit_txt = f"Superado (+{fmt_moeda_tesouraria(abs(gap))})"
        elif eh_alvo:
            cores.append(cor_alvo_pend)
            bordas_cor.append(cor_alvo_pend)
            bordas_larg.append(0.0)
            sit_txt = f"Faltam +{fmt_moeda_tesouraria(gap)}"
        else:
            cores.append(cor_pend_fill)
            bordas_cor.append(cor_pend_borda)
            bordas_larg.append(1.2)
            sit_txt = f"Faltam +{fmt_moeda_tesouraria(gap)}"

        textos.append(f"{fmt_moeda_compacta(rec, com_prefixo=True)} · {fmt_moeda_compacta(du_v, com_prefixo=True)}/DU")
        # Regra estrita: inside APENAS quando termina estritamente à esquerda da linha do Forecast
        posicoes.append("inside" if (rec < rob_fc and rec >= max_x * 0.25) else "outside")
        out_colors.append(cor_out_alvo if eh_alvo else cor_out_normal)

        hovers.append(
            f"<b>{lbl_raw}</b><br>"
            f"ROB Necessária: {fmt_moeda_tesouraria(rec)}<br>"
            f"Ritmo: {fmt_moeda_tesouraria(du_v)}/DU<br>"
            f"Situação: {sit_txt}<br>"
            f"Lucro Líq. Alvo: {fmt_moeda_tesouraria(ll_alvo)}"
        )

    fig = go.Figure(
        go.Bar(
            name="Degraus",
            x=valores,
            y=labels,
            orientation="h",
            marker=dict(color=cores, line=dict(color=bordas_cor, width=bordas_larg)),
            text=textos,
            textposition=posicoes,
            insidetextanchor="end",
            cliponaxis=False,
            insidetextfont=dict(color=cor_inside_txt, size=11),
            outsidetextfont=dict(color=out_colors, size=11),
            hovertext=hovers,
            hovertemplate="%{hovertext}<extra></extra>",
        )
    )
    fig.update_layout(
        height=max(320, 48 * len(labels) + 96),
        showlegend=False,
    )
    aplicar_tema_plotly(fig)
    for tr in fig.data:
        tr.update(
            marker=dict(color=cores, line=dict(color=bordas_cor, width=bordas_larg)),
            hovertemplate="%{hovertext}<extra></extra>",
        )

    # Linha vertical tracejada do Forecast Atual + tag no topo
    fig.add_shape(
        type="line",
        xref="x",
        yref="paper",
        x0=rob_fc,
        x1=rob_fc,
        y0=0.0,
        y1=0.98,
        line=dict(color=cor_linha_fc, width=2.2, dash="dash"),
    )
    fig.add_annotation(
        x=rob_fc,
        y=1.02,
        xref="x",
        yref="paper",
        yanchor="bottom",
        xanchor="center",
        showarrow=False,
        text=f"<b>Forecast Atual · {fmt_moeda_compacta(rob_fc, com_prefixo=True)}</b> ({fmt_moeda_compacta(rob_fc / du_seg, com_prefixo=True)}/DU)",
        font=dict(color=cor_linha_fc, size=10),
        bgcolor=_hex_to_rgba(cor_card, 0.94),
        bordercolor=cor_borda,
        borderwidth=1,
        borderpad=3,
    )

    x_hi = max_x * 1.36
    passo = 500_000.0 if x_hi > 1_800_000.0 else 250_000.0
    t_vals: List[float] = []
    tv = 0.0
    while tv <= x_hi:
        t_vals.append(tv)
        tv += passo

    fig.update_layout(
        margin=dict(t=56, b=36, l=132, r=24),
        xaxis=dict(
            range=[0.0, x_hi],
            tickvals=t_vals,
            ticktext=[_fmt_eixo_compacto(v) for v in t_vals],
            showgrid=True,
            zeroline=False,
        ),
        yaxis=dict(showgrid=False, tickfont=dict(color=cor_label, size=11)),
    )
    _desativar_spikes_e_hover_unico(fig)
    return fig


def construir_fig_ponto_equilibrio(
    pe_info: Dict[str, Any],
    *,
    receita_projetada: float,
) -> go.Figure:
    """Wrapper compatível delegando para construir_fig_escada_pe."""
    return construir_fig_escada_pe(pe_info, receita_projetada=receita_projetada)


def _estilo_dre(df: pd.DataFrame):
    """Negrito nas linhas de subtotal da DRE (modo legado Fluxo de Caixa)."""

    def _row_style(row):
        if row["Conta"] in SUBTOTAIS:
            return ["font-weight: 700"] * len(row)
        return [""] * len(row)

    return df.style.apply(_row_style, axis=1)


def _montar_linhas_dre(
    *,
    rob_tri: float,
    rob_fc: float,
    cmv_mat_tri: float,
    cmv_mat_fc: float,
    csp_mat_tri: float,
    csp_mat_fc: float,
    vars_tri: Dict[str, float],
    vars_fc: Dict[str, float],
    fixos_tri: Dict[str, float],
    fixos_fc: Dict[str, float],
    depreciacao: float,
    ir_csll_fc: float,
    ir_csll_tri: float,
    rec_fin: float,
    desp_fin: float,
    juros_fc: float,
    juros_tri: float,
) -> List[Dict[str, Any]]:
    """Monta linhas da DRE no formato legado (modo Fluxo de Caixa)."""

    def _row(conta: str, tri: float, fc: float) -> Dict[str, Any]:
        pct_rob = (fc / rob_fc) if abs(rob_fc) > 1e-9 else 0.0
        return {
            "Conta": conta,
            "Trimestre (R$)": tri,
            "Forecast (R$)": fc,
            "Diferença (R$)": fc - tri,
            "% ROB (Forecast)": pct_rob,
        }

    gasto_var_tri = cmv_mat_tri + csp_mat_tri + sum(vars_tri.values())
    gasto_var_fc = cmv_mat_fc + csp_mat_fc + sum(vars_fc.values())
    margem_tri = rob_tri + gasto_var_tri
    margem_fc = rob_fc + gasto_var_fc
    gasto_fixo_tri = sum(fixos_tri.values())
    gasto_fixo_fc = sum(fixos_fc.values())
    ebitda_tri = margem_tri + gasto_fixo_tri
    ebitda_fc = margem_fc + gasto_fixo_fc
    lucro_tri = ebitda_tri - depreciacao + ir_csll_tri + rec_fin - desp_fin + juros_tri
    lucro_fc = ebitda_fc - depreciacao + ir_csll_fc + rec_fin - desp_fin + juros_fc

    linhas: List[Dict[str, Any]] = []
    linhas.append(_row("Receita Operacional Bruta", rob_tri, rob_fc))
    linhas.append(_row("Gasto variável", gasto_var_tri, gasto_var_fc))
    linhas.append(_row("CMV - Materiais", cmv_mat_tri, cmv_mat_fc))
    linhas.append(_row("CSP - Materiais", csp_mat_tri, csp_mat_fc))
    for cat, label in LINHAS_VARIAVEIS:
        if cat in ("CMV_MATERIAIS", "CSP_MATERIAIS"):
            continue
        linhas.append(_row(label, vars_tri.get(cat, 0.0), vars_fc.get(cat, 0.0)))
    linhas.append(_row("Margem de contribuição", margem_tri, margem_fc))
    linhas.append(_row("Gasto fixo", gasto_fixo_tri, gasto_fixo_fc))
    for cat, label in LINHAS_FIXAS:
        linhas.append(_row(label, fixos_tri.get(cat, 0.0), fixos_fc.get(cat, 0.0)))
    linhas.append(_row("EBITDA", ebitda_tri, ebitda_fc))
    linhas.append(_row("Depreciação", -depreciacao, -depreciacao))
    linhas.append(_row("Impostos sobre Lucro IR e CSLL", ir_csll_tri, ir_csll_fc))
    linhas.append(_row("Receita de Aplicação Financeira", rec_fin, rec_fin))
    linhas.append(_row("Despesas Financeiras", -desp_fin, -desp_fin))
    linhas.append(_row("Juros de Antecipação de Recebíveis", juros_tri, juros_fc))
    linhas.append(_row("Lucro Líquido", lucro_tri, lucro_fc))

    return linhas


def construir_cards_pe_html(
    pe: Dict[str, Any],
    *,
    rob_fc: float,
    du_mes: float,
    meta_pct: float = DEFAULT_META_MARGEM_LIQUIDA,
) -> List[str]:
    """Faixa 1×4 de mini-cards do Ponto de Equilíbrio & Metas no padrão .ef-fc-hero."""
    du_seg = max(float(du_mes), 0.1)

    def _pill_folga_ou_deficit(alvo_rec: Optional[float]) -> Tuple[str, str]:
        if alvo_rec is None or alvo_rec <= 0:
            return "—", ""
        dif = float(rob_fc) - float(alvo_rec)
        pct = (dif / float(rob_fc) * 100.0) if abs(rob_fc) > 1e-9 else 0.0
        if dif >= -0.005:
            return f"Folga {_pct_fmt(pct, com_sinal=True)} (+{fmt_moeda_compacta(abs(dif), com_prefixo=True)})", "is-pos"
        return f"Déficit {_pct_fmt(pct, com_sinal=True)} ({fmt_moeda_compacta(dif, com_prefixo=True)})", "is-neg"

    pe_eb = pe.get("pe_ebitda_mes")
    pe_eb_du = pe.get("pe_ebitda_du")
    eb_txt, eb_cls = _pill_folga_ou_deficit(pe_eb)

    pe_ll = pe.get("pe_lucro_mes")
    pe_ll_du = pe.get("pe_lucro_du")
    ll_txt, ll_cls = _pill_folga_ou_deficit(pe_ll)

    status = str(pe.get("status_ritmo") or "")
    if status == "ACIMA_PE_LUCRO":
        st_txt, st_cls = "Acima do PE Lucro", "is-pos"
    elif status == "ENTRE_PE_EBITDA_E_LUCRO":
        st_txt, st_cls = "Entre PE EBITDA e PE Lucro", "is-warn"
    else:
        st_txt, st_cls = "Abaixo do PE EBITDA", "is-neg"

    degrau_alvo = None
    for d in (pe.get("degraus") or []):
        if abs(float(d.get("meta_pct") or 0.0) - float(meta_pct)) < 1e-4:
            degrau_alvo = d
            break

    if degrau_alvo is not None and degrau_alvo.get("viavel") and degrau_alvo.get("receita_necessaria") is not None:
        m_rec = float(degrau_alvo["receita_necessaria"])
        m_du = float(degrau_alvo.get("receita_du") or (m_rec / du_seg))
        m_val_txt = fmt_moeda_tesouraria(m_rec)
        m_sub_txt = f"Ritmo alvo: {fmt_moeda_tesouraria(m_du)}/DU"
        gap_m = m_rec - float(rob_fc)
        if gap_m > 0.005:
            m_pill_txt = f"Faltam +{fmt_moeda_compacta(gap_m, com_prefixo=True)} (+{fmt_moeda_compacta(gap_m / du_seg, com_prefixo=True)}/DU)"
            m_pill_cls = "is-warn"
        else:
            m_pill_txt = f"Meta superada (+{fmt_moeda_compacta(abs(gap_m), com_prefixo=True)})"
            m_pill_cls = "is-pos"
    else:
        m_val_txt = "Inatingível"
        m_sub_txt = "Margem insuf. p/ meta atual"
        m_pill_txt = "Ajustar margem ou meta"
        m_pill_cls = "is-neg"

    def _mini_card(lbl: str, val: str, sub: str, pill_txt: str, pill_cls: str, tip: str, align: str = "center") -> str:
        tip_html = _render_tip(tip, align=align, down=True)
        return (
            '<div class="ef-fc-hero is-compact">'
            f'<div class="ef-fc-hero-label">{html.escape(lbl)} {tip_html}</div>'
            f'<div class="ef-fc-hero-val">{html.escape(val)}</div>'
            f'<div class="ef-fc-hero-sub">{html.escape(sub)}</div>'
            f'<div><span class="ef-fc-pill {pill_cls}">{html.escape(pill_txt)}</span></div>'
            "</div>"
        )

    return [
        _mini_card(
            "PE EBITDA = 0",
            fmt_moeda_tesouraria(pe_eb) if pe_eb is not None else "—",
            f"Ritmo mínimo: {fmt_moeda_tesouraria(pe_eb_du)}/DU" if pe_eb_du is not None else "—",
            eb_txt,
            eb_cls,
            "Faturamento bruto mínimo para cobrir custos fixos e gerar EBITDA zero (antes de depreciação, financeiro e IR).",
            align="left",
        ),
        _mini_card(
            "PE Lucro Líq. = 0",
            fmt_moeda_tesouraria(pe_ll) if pe_ll is not None else "—",
            f"Ritmo mínimo: {fmt_moeda_tesouraria(pe_ll_du)}/DU" if pe_ll_du is not None else "—",
            ll_txt,
            ll_cls,
            "Faturamento bruto mínimo para empatar o Lucro Líquido em zero, cobrindo fixos, depreciação e resultado financeiro.",
        ),
        _mini_card(
            "Ritmo Atual (Forecast)",
            fmt_moeda_tesouraria(rob_fc),
            f"Ritmo atual: {fmt_moeda_tesouraria(rob_fc / du_seg)}/DU",
            st_txt,
            st_cls,
            "Receita bruta projetada para o mês cheio no ritmo atual de dias úteis e sua posição frente aos pontos de equilíbrio.",
        ),
        _mini_card(
            f"Meta Alvo ({_pct_fmt(meta_pct)} Margem Líq.)",
            m_val_txt,
            m_sub_txt,
            m_pill_txt,
            m_pill_cls,
            "Receita bruta necessária para alcançar a meta de margem líquida configurada no Simulador, já com o gross-up de impostos.",
            align="right",
        ),
    ]


def construir_tabela_pe_html(
    pe_info: Dict[str, Any],
    *,
    receita_projetada: float,
    dias_uteis_mes: float,
    meta_pct: float = DEFAULT_META_MARGEM_LIQUIDA,
    mc_pct_rob: float = 0.0,
    aliquota_ir_pct: float = DEFAULT_ALIQUOTA_IR_CSLL_LUCRO_REAL,
    modo_ir: str = "LUCRO_REAL",
) -> str:
    """Tabela HTML dos degraus de equilíbrio no padrão .ef-fc-scorecard (sem st.dataframe)."""
    rob_fc = float(receita_projetada)
    du_seg = max(float(dias_uteis_mes), 0.1)
    rows_html: List[str] = []

    for d in (pe_info.get("degraus") or []):
        m_p = float(d.get("meta_pct") or 0.0)
        eh_alvo = m_p > 0 and abs(m_p - float(meta_pct)) < 1e-4
        tr_cls = ' class="is-highlight"' if eh_alvo else ""
        nome = str(d.get("cenario") or "")
        sub_nome = '<div class="ef-fc-sc-sub">Objetivo configurado no Simulador</div>' if eh_alvo else ""

        if not d.get("viavel") or d.get("receita_necessaria") is None:
            rows_html.append(
                f"<tr{tr_cls}>"
                f'<td class="col-left">{html.escape(nome)}{sub_nome}</td>'
                '<td><div class="ef-fc-sc-main ef-fc-neg">Inatingível</div><div class="ef-fc-sc-sub">MC% insuf.</div></td>'
                '<td><div class="ef-fc-sc-main ef-fc-flat">—</div><div class="ef-fc-sc-sub">Ajustar meta</div></td>'
                '<td><div class="ef-fc-sc-main ef-fc-flat">—</div></td>'
                "</tr>"
            )
            continue

        rec = float(d["receita_necessaria"])
        du_v = float(d.get("receita_du") or (rec / du_seg))
        ll_alvo = float(d.get("lucro_liquido_alvo") or 0.0)
        gap = rec - rob_fc
        gap_pct = (abs(gap) / max(rob_fc, 1e-9) * 100.0) if rob_fc > 1e-9 else 0.0
        gap_du = abs(gap) / du_seg

        if gap <= 0.005:
            sit_main = f"Superado (+{fmt_moeda_compacta(abs(gap), com_prefixo=True)})"
            sit_sub = f"Folga +{_pct_fmt(gap_pct)} · +{fmt_moeda_compacta(gap_du, com_prefixo=True)}/DU"
            sit_cls = "ef-fc-pos"
        else:
            sit_main = f"Faltam +{fmt_moeda_compacta(gap, com_prefixo=True)}"
            sit_sub = f"+{_pct_fmt(gap_pct)} · +{fmt_moeda_compacta(gap_du, com_prefixo=True)}/DU"
            sit_cls = "ef-fc-warn" if eh_alvo else "ef-fc-neg"

        ll_cls = "ef-fc-neg" if ll_alvo < -0.005 else ("ef-fc-pos" if ll_alvo > 0.005 else "ef-fc-flat")
        rows_html.append(
            f"<tr{tr_cls}>"
            f'<td class="col-left">{html.escape(nome)}{sub_nome}</td>'
            f'<td><div class="ef-fc-sc-main">{html.escape(fmt_moeda_tesouraria(rec))}</div>'
            f'<div class="ef-fc-sc-sub">{html.escape(fmt_moeda_tesouraria(du_v))}/DU</div></td>'
            f'<td><div class="ef-fc-sc-main {sit_cls}">{html.escape(sit_main)}</div>'
            f'<div class="ef-fc-sc-sub">{html.escape(sit_sub)}</div></td>'
            f'<td><div class="ef-fc-sc-main {ll_cls}">{html.escape(fmt_moeda_tesouraria(ll_alvo))}</div></td>'
            "</tr>"
        )

    ir_frac = min(max(float(aliquota_ir_pct) / 100.0, 0.0), 0.99)
    mc_frac = float(mc_pct_rob) / 100.0
    if modo_ir == "LUCRO_REAL":
        ganho_100k = 100_000.0 * mc_frac * (1.0 - ir_frac)
        regra_txt = (
            f"Lucro Real {_pct_fmt(aliquota_ir_pct, casas=0)}: Meta LAIR % = Meta LL % ÷ (1 − "
            f"{f'{ir_frac:.2f}'.replace('.', ',')}) · Alavancagem acima do PE: "
            f"+{_fmt_k_1casa(ganho_100k)} de LL a cada +R$ 100k de ROB"
        )
    else:
        ganho_100k = 100_000.0 * (mc_frac - ir_frac)
        regra_txt = (
            f"Fluxo de Caixa (IR/CSLL {_pct_fmt(aliquota_ir_pct)} sobre ROB) · "
            f"Alavancagem acima do PE: +{_fmt_k_1casa(ganho_100k)} de LL a cada +R$ 100k de ROB"
        )

    th_rob_du = _render_tip("Receita bruta mensal necessária e o ritmo equivalente por dia útil para atingir cada cenário.", down=True)
    th_sit = _render_tip("Compara a receita de cada cenário com o Forecast atual, mostrando folga ou quanto falta em R$, % e R$/DU.", down=True)
    th_ll_alvo = _render_tip("Lucro líquido mensal gerado exatamente no faturamento daquele degrau (zero nos pontos de equilíbrio).", align="right", down=True)
    return (
        '<div class="ef-fc-scorecard-wrap">'
        '<table class="ef-fc-scorecard">'
        "<thead><tr>"
        '<th class="col-left">Cenário</th>'
        f"<th>ROB Necessária · /DU {th_rob_du}</th>"
        f"<th>Situação / Gap vs. Forecast {th_sit}</th>"
        f"<th>Lucro Líq. Alvo {th_ll_alvo}</th>"
        "</tr></thead>"
        f'<tbody>{"".join(rows_html)}</tbody>'
        "</table>"
        f'<div class="ef-fc-scorecard-foot"><span>{html.escape(regra_txt)}</span></div>'
        "</div>"
    )


def _render_bloco_ponto_equilibrio(
    pe: Dict[str, Any],
    rob_fc: float,
    du_mes: float,
    *,
    meta_pct: float = DEFAULT_META_MARGEM_LIQUIDA,
    mc_pct_rob: float = 0.0,
    aliquota_ir_pct: float = DEFAULT_ALIQUOTA_IR_CSLL_LUCRO_REAL,
    modo_ir: str = "LUCRO_REAL",
) -> None:
    if not pe.get("viavel"):
        st.warning(_esc_md("Margem de Contribuição <= 0%: não é possível calcular o Ponto de Equilíbrio."))
        return

    # Linha 1 — Faixa 1×4 de mini-cards no padrão do Cockpit
    cards = construir_cards_pe_html(pe, rob_fc=rob_fc, du_mes=du_mes, meta_pct=meta_pct)
    cols_c = st.columns(4, gap="small")
    for col, c_html in zip(cols_c, cards):
        with col:
            st.markdown(c_html, unsafe_allow_html=True)

    # Linha 2 — Painel lado a lado (1.08 : 1): Escada vs Forecast + Tabela HTML
    g_col, t_col = st.columns([1.08, 1.0], gap="medium")
    with g_col:
        tip_escada = _render_tip(
            "Linha tracejada marca o Forecast atual. Verde sólido indica degraus já superados; âmbar destaca a Meta Alvo; verde claro mostra metas superiores pendentes.",
            align="left",
            down=True,
        )
        st.markdown(
            f'<div class="ef-dre-section-kicker" style="margin-top:8px;">Escada de Cenários vs. Forecast Atual {tip_escada}</div>'
            '<div class="ef-fc-hero-sub" style="margin-bottom:0;">Degraus de faturamento mensal comparados à linha de corte do Forecast.</div>',
            unsafe_allow_html=True,
        )
        fig_pe = construir_fig_escada_pe(
            pe,
            receita_projetada=rob_fc,
            dias_uteis_mes=du_mes,
            meta_pct=meta_pct,
        )
        st.plotly_chart(fig_pe, width="stretch", config={"displayModeBar": False})
    with t_col:
        tip_tab_pe = _render_tip(
            "Detalha a receita mensal, o ritmo por dia útil, a diferença frente ao Forecast e o lucro líquido esperado em cada cenário.",
            align="left",
            down=True,
        )
        st.markdown(
            f'<div class="ef-dre-section-kicker" style="margin-top:8px;">Detalhamento dos Degraus &amp; Gap Acionável {tip_tab_pe}</div>'
            '<div class="ef-fc-hero-sub" style="margin-bottom:8px;">Quanto falta ou sobra frente a cada patamar de equilíbrio e meta.</div>',
            unsafe_allow_html=True,
        )
        st.markdown(
            construir_tabela_pe_html(
                pe,
                receita_projetada=rob_fc,
                dias_uteis_mes=du_mes,
                meta_pct=meta_pct,
                mc_pct_rob=mc_pct_rob,
                aliquota_ir_pct=aliquota_ir_pct,
                modo_ir=modo_ir,
            ),
            unsafe_allow_html=True,
        )


def construir_hero_cockpit_html(proj: Dict[str, Any], dias_uteis_mes: float) -> List[str]:
    """Gera os 4 cards HTML do Hero 1×4 (Camada 1 do Cockpit Executivo de FP&A)."""
    du = max(float(dias_uteis_mes), 0.1)
    rob_fc = float(proj.get("rob_fc") or 0.0)
    rob_3m = float(proj.get("rob_3m") or 0.0)
    rob_diff_pct = ((rob_fc - rob_3m) / abs(rob_3m) * 100.0) if abs(rob_3m) > 1e-9 else None
    rob_pill_cls = "is-pos" if (rob_diff_pct is not None and rob_diff_pct > 0.05) else ("is-neg" if (rob_diff_pct is not None and rob_diff_pct < -0.05) else "")
    rob_pill_txt = f"{_pct_fmt(rob_diff_pct, com_sinal=True)} vs 3M" if rob_diff_pct is not None else "Sem base 3M"

    gvar_com_ded = float(proj.get("gasto_variavel_com_deducoes_fc") or 0.0)
    mc_fc = float(proj.get("mc_fc") or 0.0)
    mc_pct = float(proj.get("mc_pct_rob") or 0.0)
    av_fc = proj.get("av_fc") or {}
    gvar_pct = float(av_fc.get("gasto_variavel") or 0.0)
    markup_atual = float(proj.get("markup_geral_atual", proj.get("markup_geral_fc", 0.0)) or 0.0)
    markup_3m = float(proj.get("markup_geral_3m") or 0.0)

    ebitda_fc = float(proj.get("ebitda_fc") or 0.0)
    ebitda_3m = float(proj.get("ebitda_3m") or 0.0)
    ebitda_pct = float(proj.get("ebitda_pct_rob") or 0.0)
    gfix_fc = float(proj.get("gasto_fixo_total_fc") or 0.0)
    gfix_pct = float(av_fc.get("gasto_fixo") or 0.0)
    eb_diff_r = ebitda_fc - ebitda_3m
    delta_pp_map = proj.get("delta_pp") or {}
    eb_dpp = float(delta_pp_map.get("ebitda") or 0.0)
    eb_cls = "ef-fc-pos" if eb_diff_r > 0.005 else ("ef-fc-neg" if eb_diff_r < -0.005 else "ef-fc-flat")

    ll_fc = float(proj.get("lucro_liquido_fc") or 0.0)
    ml_pct = float(proj.get("margem_liquida_rob_pct") or 0.0)
    meta_pct = float(proj.get("meta_margem_liquida_pct") or DEFAULT_META_MARGEM_LIQUIDA)
    meta_ating = float(proj.get("meta_atingida_pct") or 0.0)
    gap_meta = float(proj.get("gap_meta_ll_valor") or 0.0)
    prog_w = max(0.0, min(100.0, meta_ating))
    if meta_ating >= 100.0:
        prog_cls = "is-ok"
    elif meta_ating >= 70.0:
        prog_cls = "is-warn"
    else:
        prog_cls = "is-low"
    if gap_meta > 0.005:
        gap_txt = f"Faltam {fmt_moeda_tesouraria(gap_meta)} para a meta"
    elif gap_meta < -0.005:
        gap_txt = f"Meta superada em +{_delta_r_fmt(abs(gap_meta)).lstrip('+')}"
    else:
        gap_txt = "Meta atingida no alvo"

    tip_h_rob = _render_tip(
        "Receita Operacional Bruta projetada para o mês cheio via Venda Total FCerta × ritmo de dias úteis × fator histórico ROB/FCerta dos últimos 3 meses.",
        align="left",
        down=True,
    )
    tip_h_mc = _render_tip(
        "Sobra da receita após deduções, CMV/CSP e demais despesas variáveis — é o valor disponível para pagar custos fixos e gerar lucro.",
        down=True,
    )
    tip_h_mkp = _render_tip(
        "Markup Geral = ROB dividida pelo custo de materiais (CMV/CSP) na mesma base operacional. Quanto maior, maior a margem bruta embutida na venda.",
        down=True,
    )
    tip_h_eb = _render_tip(
        "Geração operacional de caixa estimada antes de depreciação, resultado financeiro e impostos sobre o lucro (IRPJ/CSLL).",
        down=True,
    )
    tip_h_ll = _render_tip(
        "Resultado líquido final após depreciação, resultado financeiro e IRPJ/CSLL no Lucro Real (34% sobre LAIR positivo), mais o progresso até a meta.",
        align="right",
        down=True,
    )
    c1 = (
        '<div class="ef-fc-hero">'
        '<div class="ef-fc-hero-top">'
        f'<span class="ef-fc-hero-label">Receita Operacional Bruta {tip_h_rob}</span>'
        f'<span class="ef-fc-pill {rob_pill_cls}">{html.escape(rob_pill_txt)}</span>'
        '</div>'
        f'<div class="ef-fc-hero-val">{html.escape(fmt_moeda_tesouraria(rob_fc))}</div>'
        '<div class="ef-fc-hero-sub">'
        f'Ritmo: <strong>{html.escape(fmt_moeda_tesouraria(rob_fc / du))}/DU</strong> · '
        f'{html.escape(_fmt_du(du))} DU no mês'
        '</div>'
        '</div>'
    )
    c2 = (
        '<div class="ef-fc-hero">'
        '<div class="ef-fc-hero-top">'
        f'<span class="ef-fc-hero-label">Margem de Contribuição {tip_h_mc}</span>'
        f'<span class="ef-fc-pill">{html.escape(_pct_fmt(mc_pct))} da ROB</span>'
        '</div>'
        f'<div class="ef-fc-hero-val">{html.escape(fmt_moeda_tesouraria(mc_fc))}</div>'
        '<div class="ef-fc-hero-sub">'
        f'Gasto Variável: {html.escape(fmt_moeda_compacta(gvar_com_ded, com_prefixo=True))} ({html.escape(_pct_fmt(gvar_pct))})'
        '</div>'
        '<div class="ef-fc-hero-row">'
        f'<span class="ef-fc-pill">Markup Geral: {html.escape(_fmt_markup(markup_atual))} (3M: {html.escape(_fmt_markup(markup_3m))}){tip_h_mkp}</span>'
        '</div>'
        '</div>'
    )
    c3 = (
        '<div class="ef-fc-hero">'
        '<div class="ef-fc-hero-top">'
        f'<span class="ef-fc-hero-label">EBITDA Projetado {tip_h_eb}</span>'
        f'<span class="ef-fc-pill">{html.escape(_pct_fmt(ebitda_pct))} da ROB</span>'
        '</div>'
        f'<div class="ef-fc-hero-val">{html.escape(fmt_moeda_tesouraria(ebitda_fc))}</div>'
        '<div class="ef-fc-hero-sub">'
        f'Gasto Fixo: {html.escape(fmt_moeda_compacta(gfix_fc, com_prefixo=True))} ({html.escape(_pct_fmt(gfix_pct))})'
        '</div>'
        '<div class="ef-fc-hero-row">'
        f'<span class="{eb_cls}">{html.escape(_delta_r_fmt(eb_diff_r))} · {html.escape(_fmt_pp(eb_dpp))} vs 3M</span>'
        '</div>'
        '</div>'
    )
    c4 = (
        '<div class="ef-fc-hero">'
        '<div class="ef-fc-hero-top">'
        f'<span class="ef-fc-hero-label">Lucro Líquido &amp; Meta {tip_h_ll}</span>'
        f'<span class="ef-fc-pill">{html.escape(_pct_fmt(ml_pct))} da ROB</span>'
        '</div>'
        f'<div class="ef-fc-hero-val">{html.escape(fmt_moeda_tesouraria(ll_fc))}</div>'
        '<div>'
        '<div class="ef-fc-prog-head">'
        f'<span>{html.escape(_pct_fmt(meta_ating))} da Meta ({html.escape(_pct_fmt(meta_pct))})</span>'
        '</div>'
        '<div class="ef-fc-prog-track">'
        f'<div class="ef-fc-prog-fill {prog_cls}" style="width:{prog_w:.1f}%;"></div>'
        '</div>'
        '</div>'
        f'<div class="ef-fc-hero-sub">{html.escape(gap_txt)}</div>'
        '</div>'
    )
    return [c1, c2, c3, c4]


def _desativar_spikes_e_hover_unico(fig: go.Figure) -> None:
    """Regra global pós-aplicar_tema_plotly: hover individual limpo sem spikelines."""
    fig.update_layout(hovermode="closest")
    fig.update_xaxes(showspikes=False)
    fig.update_yaxes(showspikes=False)


def _fmt_eixo_compacto(val: float) -> str:
    """Rótulo PT-BR curto para ticks de eixo (ex.: R$ 1,10M ou R$ -150k)."""
    v = float(val)
    sinal = "-" if v < -0.5 else ""
    av = abs(v)
    if av >= 1_000_000.0:
        return f"R$ {sinal}{av / 1_000_000.0:.2f}M".replace(".", ",")
    if av >= 1_000.0:
        return f"R$ {sinal}{av / 1_000.0:.0f}k".replace(".", ",")
    return f"R$ {sinal}{av:.0f}"


def _fmt_k_1casa(val: float) -> str:
    """Formata em milhar com 1 casa decimal PT-BR (ex.: 40,8k)."""
    v = abs(float(val)) / 1_000.0
    sinal = "-" if float(val) < -0.5 else ""
    return f"{sinal}R$ {v:.1f}k".replace(".", ",")


def construir_fig_sankey_forecast(proj: Dict[str, Any]) -> go.Figure:
    """Opção 1 (Padrão): Fluxo contínuo horizontal ROB → Lucro Líquido (go.Sankey, Paleta 6)."""
    dark = _theme_type() == "dark"
    cor_rob = MINT if dark else FOREST
    cor_mc = MINT_BRIGHT if dark else ACCENT
    cor_gv = _hex_to_rgba(DANGER, 0.78) if dark else DANGER
    cor_gf = AMBER
    cor_pos_eb = AMBER
    cor_alerta = AMBER if dark else DANGER
    cor_label = CHART_LABEL_DARK if dark else CHART_LABEL_LIGHT
    cor_ribbon_pos = _hex_to_rgba(MINT, 0.36 if dark else 0.42)
    cor_ribbon_gv = _hex_to_rgba(DANGER, 0.35 if dark else 0.22)
    cor_ribbon_gf = _hex_to_rgba(AMBER, 0.32 if dark else 0.28)
    cor_ribbon_peb = _hex_to_rgba(AMBER, 0.28 if dark else 0.26)

    rob = float(proj.get("rob_fc") or 0.0)
    if rob <= 0.01:
        fig_vazia = go.Figure()
        fig_vazia.add_annotation(
            text="Sem receita projetada para exibir o fluxo.",
            xref="paper",
            yref="paper",
            x=0.5,
            y=0.5,
            showarrow=False,
            font=dict(color=cor_label, size=13),
        )
        fig_vazia.update_layout(height=368, xaxis=dict(visible=False), yaxis=dict(visible=False))
        aplicar_tema_plotly(fig_vazia)
        fig_vazia.update_layout(margin=dict(t=24, b=24, l=12, r=12))
        _desativar_spikes_e_hover_unico(fig_vazia)
        return fig_vazia

    gv_abs = abs(float(proj.get("gasto_variavel_com_deducoes_fc") or 0.0))
    mc = float(proj.get("mc_fc") or 0.0)
    gf_abs = abs(float(proj.get("gasto_fixo_total_fc") or 0.0))
    ebitda = float(proj.get("ebitda_fc") or 0.0)
    pos_eb = float(proj.get("pos_ebitda_fc") or 0.0)
    ll = float(proj.get("lucro_liquido_fc") or 0.0)

    node_colors: List[str] = []
    node_hovers: List[str] = []
    node_x: List[float] = []
    node_y: List[float] = []
    sources: List[int] = []
    targets: List[int] = []
    values: List[float] = []
    link_colors: List[str] = []
    link_hovers: List[str] = []
    ann_specs: List[Dict[str, Any]] = []

    def _txt_pct(val: float) -> str:
        pct = (abs(val) / rob * 100.0) if rob > 1e-9 else 0.0
        return _pct_fmt(pct)

    def _add_node(
        nome: str,
        val: float,
        cor: str,
        x: float,
        y: float,
        desc: str,
        *,
        pos_lbl: str = "right",
        y_ann_override: Optional[float] = None,
    ) -> int:
        idx = len(node_colors)
        node_colors.append(cor)
        pct = (val / rob * 100.0) if rob > 1e-9 else 0.0
        node_hovers.append(f"<b>{desc}</b><br>{fmt_moeda_tesouraria(val)} ({_pct_fmt(pct)} da ROB)")
        node_x.append(x)
        node_y.append(y)
        val_txt = f"{fmt_moeda_compacta(abs(val), com_prefixo=True)} ({_txt_pct(val)})"
        if pos_lbl == "left":
            ann_txt = f"<b>{nome}</b><br>{fmt_moeda_compacta(val, com_prefixo=True)}<br>({_txt_pct(val)})"
            ann_specs.append(dict(x=-0.02, y=0.52, xanchor="right", yanchor="middle", align="right", text=ann_txt, cor=cor))
        elif pos_lbl == "top":
            ann_txt = f"<b>{nome}</b><br>{val_txt}"
            ann_specs.append(dict(x=x, y=1.03 if y_ann_override is None else y_ann_override, xanchor="center", yanchor="bottom", align="center", text=ann_txt, cor=cor))
        else:
            ann_txt = f"<b>{nome}</b><br>{val_txt}"
            ann_specs.append(dict(x=min(x + 0.032, 1.018), y=(1.0 - y) if y_ann_override is None else y_ann_override, xanchor="left", yanchor="middle", align="left", text=ann_txt, cor=cor))
        return idx

    def _add_link(s: int, t: int, val: float, ribbon_rgba: str, desc: str) -> None:
        if val <= 0.01:
            return
        pct = (val / rob * 100.0) if rob > 1e-9 else 0.0
        sources.append(s)
        targets.append(t)
        values.append(round(float(val), 2))
        link_colors.append(ribbon_rgba)
        link_hovers.append(f"{desc}: {fmt_moeda_tesouraria(val)} ({_pct_fmt(pct)} da ROB)")

    # Nível 0 — ROB
    n_rob = _add_node("ROB", rob, cor_rob, 0.01, 0.48, "Receita Operacional Bruta", pos_lbl="left")

    # Edge case: MC <= 0
    if mc <= 0.01:
        n_gv = _add_node("Gasto Variável", -gv_abs, cor_gv, 0.62, 0.48, "Gasto Variável (incl. Deduções)", pos_lbl="right")
        _add_link(n_rob, n_gv, rob, cor_ribbon_gv, "ROB → Gasto Variável")
        if abs(mc) > 0.01:
            n_def_mc = _add_node("Déficit Margem", mc, cor_alerta, 0.01, 0.88, "Déficit de Margem de Contribuição", pos_lbl="right", y_ann_override=0.06)
            _add_link(n_def_mc, n_gv, abs(mc), cor_ribbon_peb, "Déficit de Margem → Gasto Variável")
    else:
        frac_mc = max(0.22, min(0.76, mc / rob))
        y_mc = max(0.18, min(0.42, frac_mc * 0.50))
        y_gv = max(0.68, min(0.88, y_mc + frac_mc * 0.52 + 0.16))
        n_mc = _add_node("Margem Contrib.", mc, cor_mc, 0.34, y_mc, "Margem de Contribuição", pos_lbl="top", y_ann_override=1.03)
        n_gv = _add_node("Gasto Variável", -gv_abs, cor_gv, 0.34, y_gv, "Gasto Variável (incl. Deduções)", pos_lbl="right", y_ann_override=max(0.08, 1.0 - y_gv))
        _add_link(n_rob, n_mc, mc, cor_ribbon_pos, "ROB → Margem de Contribuição")
        _add_link(n_rob, n_gv, gv_abs, cor_ribbon_gv, "ROB → Gasto Variável")

        if ebitda <= 0.01:
            n_gf = _add_node("Gasto Fixo", -gf_abs, cor_gf, 0.68, 0.48, "Custos e Despesas Fixos", pos_lbl="right", y_ann_override=0.52)
            _add_link(n_mc, n_gf, mc, cor_ribbon_gf, "Margem Contrib. → Gasto Fixo")
            if abs(ebitda) > 0.01:
                n_def_op = _add_node(
                    "Déficit Operacional",
                    ebitda,
                    cor_alerta,
                    0.34,
                    0.96,
                    "Déficit Operacional (EBITDA negativo)",
                    pos_lbl="right",
                    y_ann_override=0.04,
                )
                _add_link(n_def_op, n_gf, abs(ebitda), cor_ribbon_peb, "Déficit Operacional → Gasto Fixo")
            if pos_eb < -0.01:
                n_prej_pos = _add_node(
                    "Prejuízo Pós-EBITDA",
                    pos_eb,
                    cor_alerta,
                    0.68,
                    0.88,
                    "Prejuízo após EBITDA (Depr./Fin./IR)",
                    pos_lbl="top",
                    y_ann_override=0.18,
                )
                n_pos = _add_node("Depr./Fin./IR", pos_eb, cor_pos_eb, 0.99, 0.88, "Depr. / Res. Fin. / IRPJ-CSLL", pos_lbl="right", y_ann_override=0.12)
                _add_link(n_prej_pos, n_pos, abs(pos_eb), cor_ribbon_peb, "Pós-EBITDA → Depr./Fin./IR")
        else:
            n_eb = _add_node("EBITDA", ebitda, cor_rob, 0.68, 0.08, "EBITDA Projetado", pos_lbl="top", y_ann_override=1.03)
            n_gf = _add_node("Gasto Fixo", -gf_abs, cor_gf, 0.68, 0.56, "Custos e Despesas Fixos", pos_lbl="right", y_ann_override=0.44)
            _add_link(n_mc, n_eb, ebitda, cor_ribbon_pos, "Margem Contrib. → EBITDA")
            _add_link(n_mc, n_gf, gf_abs, cor_ribbon_gf, "Margem Contrib. → Gasto Fixo")

            if ll > 0.01 and pos_eb <= 0.01:
                n_ll = _add_node("Lucro Líquido", ll, cor_mc, 0.99, 0.06, "Lucro Líquido Projetado", pos_lbl="right", y_ann_override=0.92)
                _add_link(n_eb, n_ll, ll, cor_ribbon_pos, "EBITDA → Lucro Líquido")
                if abs(pos_eb) > 0.01:
                    n_pos = _add_node("Depr./Fin./IR", pos_eb, cor_pos_eb, 0.99, 0.25, "Depr. / Res. Fin. / IRPJ-CSLL", pos_lbl="right", y_ann_override=0.73)
                    _add_link(n_eb, n_pos, abs(pos_eb), cor_ribbon_peb, "EBITDA → Depr./Fin./IR")
            elif ll > 0.01 and pos_eb > 0.01:
                n_rf = _add_node("Res. Fin. Líq. (+)", pos_eb, cor_mc, 0.68, 0.28, "Resultado Financeiro Líquido Positivo", pos_lbl="right", y_ann_override=0.72)
                n_ll = _add_node("Lucro Líquido", ll, cor_mc, 0.99, 0.12, "Lucro Líquido Projetado", pos_lbl="right", y_ann_override=0.88)
                _add_link(n_eb, n_ll, ebitda, cor_ribbon_pos, "EBITDA → Lucro Líquido")
                _add_link(n_rf, n_ll, pos_eb, cor_ribbon_pos, "Res. Fin. Líq. (+) → Lucro Líquido")
            else:
                n_pos = _add_node("Depr./Fin./IR", pos_eb, cor_pos_eb, 0.99, 0.16, "Depr. / Res. Fin. / IRPJ-CSLL", pos_lbl="right", y_ann_override=0.84)
                _add_link(n_eb, n_pos, ebitda, cor_ribbon_peb, "EBITDA → Depr./Fin./IR")
                if abs(ll) > 0.01:
                    n_prej = _add_node("Prejuízo Líquido", ll, cor_alerta, 0.68, 0.30, "Prejuízo Líquido Projetado", pos_lbl="right", y_ann_override=0.69)
                    _add_link(n_prej, n_pos, abs(ll), cor_ribbon_peb, "Prejuízo Líquido → Depr./Fin./IR")

    fig = go.Figure(
        go.Sankey(
            arrangement="snap",
            valueformat=",.2f",
            node=dict(
                pad=28,
                thickness=18,
                line=dict(width=0),
                label=[""] * len(node_colors),
                color=node_colors,
                x=node_x,
                y=node_y,
                customdata=node_hovers,
                hovertemplate="%{customdata}<extra></extra>",
            ),
            link=dict(
                source=sources,
                target=targets,
                value=values,
                color=link_colors,
                customdata=link_hovers,
                hovertemplate="%{customdata}<extra></extra>",
            ),
            textfont=dict(
                color=cor_label,
                size=11,
                family="Segoe UI, Helvetica Neue, Arial, sans-serif",
            ),
        )
    )
    fig.update_layout(height=368)
    aplicar_tema_plotly(fig)
    fig.update_layout(
        margin=dict(t=52, b=18, l=112, r=146),
        font=dict(color=cor_label, size=11, family="Segoe UI, Helvetica Neue, Arial, sans-serif"),
    )
    fig.data[0].update(
        node=dict(
            label=[""] * len(node_colors),
            line=dict(width=0),
            hovertemplate="%{customdata}<extra></extra>",
        ),
        link=dict(hovertemplate="%{customdata}<extra></extra>"),
    )

    def _cor_texto_ann(cor_no: str) -> str:
        if cor_no == cor_gv:
            return TEXT_DARK if dark else DANGER
        if cor_no == AMBER:
            return AMBER if dark else TEXT
        return cor_no

    for spec in ann_specs:
        fig.add_annotation(
            x=spec["x"],
            y=spec["y"],
            xref="paper",
            yref="paper",
            xanchor=spec["xanchor"],
            yanchor=spec["yanchor"],
            align=spec["align"],
            text=spec["text"],
            showarrow=False,
            font=dict(color=_cor_texto_ann(spec["cor"]), size=11),
        )
    _desativar_spikes_e_hover_unico(fig)
    return fig


def construir_fig_regua_degraus(
    proj: Dict[str, Any],
    pe: Dict[str, Any],
    *,
    dias_uteis_mes: float = 21.8,
) -> go.Figure:
    """Opção 2: Régua de Degraus / Termômetro horizontal com 4 zonas Bar interativas."""
    dark = _theme_type() == "dark"
    cor_label = CHART_LABEL_DARK if dark else CHART_LABEL_LIGHT
    cor_muted = MUTED_DARK if dark else MUTED
    cor_barra = MINT if dark else FOREST
    cor_meta = MINT_BRIGHT if dark else ACCENT
    cor_alerta = DELTA_NEG_DARK
    cor_prej = DELTA_NEG_DARK if dark else DANGER
    cor_borda = BORDER_DARK if dark else BORDER
    cor_card = CARD_DARK if dark else CARD

    rob_fc = max(0.0, float(proj.get("rob_fc") or 0.0))
    meta_pct = float(proj.get("meta_margem_liquida_pct") or DEFAULT_META_MARGEM_LIQUIDA)
    pe_eb = pe.get("pe_ebitda_mes")
    pe_ll = pe.get("pe_lucro_mes")
    ms_ll = pe.get("margem_seguranca_lucro_pct")

    degraus_map = [d for d in (pe.get("degraus") or []) if d.get("viavel") and d.get("receita_necessaria") is not None]
    meta_alvo_rec = None
    meta_10_rec = None
    for d in degraus_map:
        m_p = float(d.get("meta_pct") or 0.0)
        if abs(m_p - meta_pct) < 1e-4:
            meta_alvo_rec = float(d["receita_necessaria"])
        elif abs(m_p - 10.0) < 1e-4 and abs(meta_pct - 10.0) > 1e-3:
            meta_10_rec = float(d["receita_necessaria"])

    marcos_vals = [float(v) for v in (rob_fc, pe_eb, pe_ll, meta_alvo_rec, meta_10_rec) if v is not None and float(v) > 0]
    if marcos_vals:
        min_m = min(marcos_vals)
        max_m = max(marcos_vals)
        x_min = max(0.0, math.floor((min_m * 0.80) / 100_000.0) * 100_000.0) if min_m > 500_000.0 else 0.0
        x_max = max_m * 1.06
    else:
        x_min, x_max = 0.0, 100.0

    z1 = min(max(float(pe_eb) if pe_eb is not None else x_min + (x_max - x_min) * 0.30, x_min), x_max)
    z2 = min(max(float(pe_ll) if pe_ll is not None else z1, z1), x_max)
    z3 = min(max(float(meta_alvo_rec) if meta_alvo_rec is not None else max(z2, x_min + (x_max - x_min) * 0.72), z2), x_max)
    meta_lbl = _pct_fmt(meta_pct)

    zonas = [
        (
            "Prejuízo Operacional",
            x_min,
            z1,
            _hex_to_rgba(DANGER if not dark else DELTA_NEG_DARK, 0.22 if not dark else 0.24),
            f"<b>Zona de Prejuízo Operacional</b><br>ROB abaixo de {fmt_moeda_tesouraria(z1)}<br>EBITDA e Lucro Líquido negativos",
            cor_prej,
        ),
        (
            "Alerta (EBITDA+ / LL−)",
            z1,
            z2,
            _hex_to_rgba(DELTA_NEG_DARK, 0.28),
            f"<b>Zona de Alerta</b><br>De {fmt_moeda_tesouraria(z1)} até {fmt_moeda_tesouraria(z2)}<br>EBITDA positivo, mas Lucro Líquido negativo",
            cor_alerta,
        ),
        (
            "Lucro Positivo (abaixo da meta)",
            z2,
            z3,
            _hex_to_rgba(MINT, 0.22 if not dark else 0.16),
            f"<b>Lucro Positivo (abaixo da meta)</b><br>De {fmt_moeda_tesouraria(z2)} até {fmt_moeda_tesouraria(z3)}<br>Operação lucrativa, ainda abaixo da meta de {meta_lbl}",
            cor_barra,
        ),
        (
            "Acima da Meta",
            z3,
            x_max,
            _hex_to_rgba(ACCENT if not dark else MINT_BRIGHT, 0.30 if not dark else 0.24),
            f"<b>Acima da Meta ({meta_lbl})</b><br>ROB acima de {fmt_moeda_tesouraria(z3)}<br>Meta de margem líquida superada",
            cor_meta,
        ),
    ]

    fig = go.Figure()
    for nome_z, x0, x1, fill_rgba, hv_z, _cz in zonas:
        larg = max(0.0, x1 - x0)
        fig.add_trace(
            go.Bar(
                name=nome_z,
                orientation="h",
                y=["ROB"],
                base=[x0],
                x=[larg],
                width=[0.52],
                showlegend=False,
                marker=dict(color=fill_rgba, line=dict(width=0)),
                hovertext=[hv_z],
                hovertemplate="%{hovertext}<extra></extra>",
            )
        )

    # Barra central sólida do Forecast Atual
    du_seg = max(float(dias_uteis_mes), 0.1)
    hv_fc = (
        f"<b>Forecast Atual</b><br>"
        f"ROB Projetada: {fmt_moeda_tesouraria(rob_fc)}<br>"
        f"Ritmo: {fmt_moeda_tesouraria(rob_fc / du_seg)}/DU<br>"
        f"Margem de Segurança (LL): {_pct_fmt(ms_ll, com_sinal=True)}"
    )
    fig.add_trace(
        go.Bar(
            name="Forecast Atual",
            orientation="h",
            y=["ROB"],
            base=[x_min],
            x=[max(0.0, rob_fc - x_min)],
            width=[0.22],
            showlegend=False,
            marker=dict(color=cor_barra, line=dict(width=0)),
            hovertext=[hv_fc],
            hovertemplate="%{hovertext}<extra></extra>",
        )
    )

    # Marcos interativos + linhas guia
    marcos_info: List[Tuple[float, str, str, bool, str]] = []
    if pe_eb is not None:
        marcos_info.append((float(pe_eb), f"PE EBITDA<br>{fmt_moeda_compacta(pe_eb, com_prefixo=True)}", cor_muted, False, "top"))
    if pe_ll is not None:
        marcos_info.append((float(pe_ll), f"PE Lucro<br>{fmt_moeda_compacta(pe_ll, com_prefixo=True)}", cor_alerta, False, "bottom"))
    marcos_info.append((rob_fc, f"Forecast Atual<br>{fmt_moeda_compacta(rob_fc, com_prefixo=True)}", cor_barra, True, "top"))
    if meta_alvo_rec is not None:
        marcos_info.append((meta_alvo_rec, f"Meta {meta_lbl}<br>{fmt_moeda_compacta(meta_alvo_rec, com_prefixo=True)}", cor_meta, True, "top"))
    if meta_10_rec is not None:
        marcos_info.append((meta_10_rec, f"Meta 10%<br>{fmt_moeda_compacta(meta_10_rec, com_prefixo=True)}", cor_muted, False, "top"))

    fig.add_trace(
        go.Scatter(
            name="Marcos",
            x=[m[0] for m in marcos_info],
            y=["ROB"] * len(marcos_info),
            mode="markers",
            showlegend=False,
            marker=dict(
                size=9,
                color=[m[2] for m in marcos_info],
                line=dict(color=cor_card, width=1.5),
            ),
            hovertext=[
                f"<b>{m[1].split('<br>')[0]}</b><br>{fmt_moeda_tesouraria(m[0])} ({fmt_moeda_tesouraria(m[0] / du_seg)}/DU)"
                for m in marcos_info
            ],
            hovertemplate="%{hovertext}<extra></extra>",
        )
    )

    fig.update_layout(barmode="overlay", height=368, showlegend=False)
    aplicar_tema_plotly(fig)
    # Remove canto arredondado nas barras de zona para encostarem perfeitamente sem vão
    for tr in fig.data:
        if getattr(tr, "type", "") == "bar":
            try:
                tr.update(marker_cornerradius=0)
            except Exception:
                pass
        tr.update(hovertemplate="%{hovertext}<extra></extra>")

    # Linhas verticais restritas exatamente à faixa das zonas (width=0.52 -> y in [-0.26, 0.26])
    span_x = max(x_max - x_min, 1.0)
    top_marcos = sorted([m for m in marcos_info if m[4] == "top"], key=lambda m: m[0])
    bottom_marcos = [m for m in marcos_info if m[4] == "bottom"]
    ult_x_top = -1e18
    top_step = 0

    for val, lbl, cor_m, eh_dest, _lado in top_marcos:
        fig.add_shape(
            type="line",
            xref="x",
            yref="y",
            x0=val,
            x1=val,
            y0=-0.26,
            y1=0.26,
            line=dict(color=cor_m, width=2.8 if eh_dest else 1.8, dash="solid" if eh_dest else "dash"),
        )
        if (val - ult_x_top) < span_x * 0.14:
            top_step = 1 - top_step
        else:
            top_step = 0
        ult_x_top = val
        ay_px = -48 if top_step == 1 else -32
        fig.add_annotation(
            x=val,
            y=0.26,
            xref="x",
            yref="y",
            ax=0,
            ay=ay_px,
            axref="pixel",
            ayref="pixel",
            yanchor="bottom",
            text=f"<b>{lbl}</b>" if eh_dest else lbl,
            showarrow=True,
            arrowhead=0,
            arrowcolor=cor_m,
            arrowwidth=1.2,
            font=dict(color=cor_m if eh_dest else cor_label, size=10),
            align="center",
        )

    for val, lbl, cor_m, eh_dest, _lado in bottom_marcos:
        fig.add_shape(
            type="line",
            xref="x",
            yref="y",
            x0=val,
            x1=val,
            y0=-0.26,
            y1=0.26,
            line=dict(color=cor_m, width=2.8 if eh_dest else 1.8, dash="solid" if eh_dest else "dash"),
        )
        fig.add_annotation(
            x=val,
            y=-0.26,
            xref="x",
            yref="y",
            ax=0,
            ay=38,
            axref="pixel",
            ayref="pixel",
            yanchor="top",
            text=f"<b>{lbl}</b>" if eh_dest else lbl,
            showarrow=True,
            arrowhead=0,
            arrowcolor=cor_m,
            arrowwidth=1.2,
            font=dict(color=cor_m, size=10),
            align="center",
        )

    # Nomes discretos das zonas visíveis abaixo da barra
    for nome_z, x0, x1, _fr, _hvz, cor_z in zonas:
        if (x1 - x0) / span_x >= 0.14:
            curto = nome_z.replace("Prejuízo Operacional", "Prejuízo Operacional")
            fig.add_annotation(
                x=(x0 + x1) / 2.0,
                y=-0.32,
                xref="x",
                yref="y",
                yanchor="top",
                text=curto,
                showarrow=False,
                font=dict(color=cor_z if "Prejuízo" in nome_z else cor_muted, size=10),
            )

    # Seta/pill de gap entre Forecast Atual e Meta Alvo
    if meta_alvo_rec is not None and abs(meta_alvo_rec - rob_fc) > span_x * 0.03:
        gap = meta_alvo_rec - rob_fc
        meio_x = (rob_fc + meta_alvo_rec) / 2.0
        gap_txt = (
            f"+{fmt_moeda_compacta(gap, com_prefixo=True)} p/ meta"
            if gap > 0
            else f"Meta +{fmt_moeda_compacta(abs(gap), com_prefixo=True)}"
        )
        gap_cor = cor_meta if gap <= 0 else cor_barra
        fig.add_annotation(
            x=meta_alvo_rec,
            y=0.0,
            xref="x",
            yref="y",
            ax=rob_fc,
            ay=0.0,
            axref="x",
            ayref="y",
            text="",
            showarrow=True,
            arrowhead=2,
            arrowside="start+end",
            arrowcolor=gap_cor,
            arrowwidth=2.0,
        )
        fig.add_annotation(
            x=meio_x,
            y=0.14,
            xref="x",
            yref="y",
            text=f"<b>{gap_txt}</b>",
            showarrow=False,
            font=dict(color=gap_cor, size=10),
            bgcolor=_hex_to_rgba(cor_card, 0.94),
            bordercolor=cor_borda,
            borderwidth=1,
            borderpad=3,
        )

    # Ticks limpos PT-BR (passo de 100k quando janela <= 1,5M)
    passo = 100_000.0 if span_x <= 1_400_000.0 else 200_000.0
    t0 = math.ceil(x_min / passo) * passo
    t_vals: List[float] = []
    tv = t0
    while tv <= x_max:
        t_vals.append(tv)
        tv += passo

    fig.update_layout(
        margin=dict(t=58, b=52, l=18, r=18),
        xaxis=dict(
            range=[x_min, x_max],
            tickvals=t_vals,
            ticktext=[_fmt_eixo_compacto(v) for v in t_vals],
            showgrid=False,
            zeroline=False,
        ),
        yaxis=dict(visible=False, range=[-0.64, 0.56]),
    )
    _desativar_spikes_e_hover_unico(fig)
    return fig


def construir_fig_sensibilidade_lucro(
    proj: Dict[str, Any],
    pe: Dict[str, Any],
    *,
    aliquota_ir_pct: float = DEFAULT_ALIQUOTA_IR_CSLL_LUCRO_REAL,
    modo_ir: str = "LUCRO_REAL",
) -> go.Figure:
    """Opção 3: Curva de sensibilidade ROB × Lucro Líquido com zonas vermelha/verde separadas."""
    dark = _theme_type() == "dark"
    cor_linha = MINT_BRIGHT if dark else FOREST
    cor_lucro = MINT if dark else ACCENT
    cor_prej = DELTA_NEG_DARK if dark else DANGER
    cor_label = CHART_LABEL_DARK if dark else CHART_LABEL_LIGHT
    cor_muted = MUTED_DARK if dark else MUTED
    cor_borda = BORDER_DARK if dark else BORDER
    cor_card = CARD_DARK if dark else CARD
    fill_prej = _hex_to_rgba(DANGER, 0.24 if dark else 0.18)
    fill_lucro = _hex_to_rgba(MINT, 0.22 if dark else 0.30)

    mc_frac = float(proj.get("mc_pct_rob") or 0.0) / 100.0
    fixo_abs = abs(float(proj.get("gasto_fixo_total_fc") or 0.0))
    depr_abs = abs(float(proj.get("depreciacao_fc") or 0.0))
    res_fin = float(proj.get("resultado_financeiro_fc") or 0.0)
    base_contabil = max(0.0, fixo_abs + depr_abs - res_fin)
    ir_frac = min(max(float(aliquota_ir_pct) / 100.0, 0.0), 0.99)
    rob_fc = float(proj.get("rob_fc") or 0.0)
    meta_pct = float(proj.get("meta_margem_liquida_pct") or DEFAULT_META_MARGEM_LIQUIDA)

    def _ll_para_rob(r: float) -> float:
        lair = r * mc_frac - base_contabil
        ir = max(0.0, lair) * ir_frac if modo_ir == "LUCRO_REAL" else max(0.0, r) * ir_frac
        return lair - ir

    pe_ll = pe.get("pe_lucro_mes")
    if pe_ll is None and mc_frac > 1e-9:
        pe_ll = base_contabil / mc_frac
    meta_alvo_rec = None
    for d in (pe.get("degraus") or []):
        if d.get("viavel") and abs(float(d.get("meta_pct") or 0.0) - meta_pct) < 1e-4:
            meta_alvo_rec = float(d["receita_necessaria"])
            break

    marcos_low = [float(v) for v in (pe_ll, rob_fc) if v is not None and float(v) > 0]
    marcos_high = [float(v) for v in (meta_alvo_rec, rob_fc, pe_ll) if v is not None and float(v) > 0]
    x_min = max(0.0, (min(marcos_low) * 0.82) if marcos_low else 0.0)
    x_max = (max(marcos_high) * 1.14) if marcos_high else 1_500_000.0

    xs_set = {x_min + (x_max - x_min) * i / 36.0 for i in range(37)}
    for anchor in (pe_ll, rob_fc, meta_alvo_rec):
        if anchor is not None and x_min <= float(anchor) <= x_max:
            xs_set.add(float(anchor))
    xs = sorted(xs_set)
    ys = [_ll_para_rob(x) for x in xs]

    if pe_ll is not None and x_min <= float(pe_ll) <= x_max:
        pe_x = float(pe_ll)
        xs_neg = [x for x in xs if x <= pe_x]
        ys_neg = [_ll_para_rob(x) for x in xs_neg]
        xs_pos = [x for x in xs if x >= pe_x]
        ys_pos = [_ll_para_rob(x) for x in xs_pos]
    else:
        xs_neg = [x for x, y in zip(xs, ys) if y <= 0]
        ys_neg = [y for y in ys if y <= 0]
        xs_pos = [x for x, y in zip(xs, ys) if y >= 0]
        ys_pos = [y for y in ys if y >= 0]

    fig = go.Figure()
    # Trace 0: Zona de Prejuízo (vermelho suave — hover desativado)
    fig.add_trace(
        go.Scatter(
            name="Zona de Prejuízo",
            x=xs_neg,
            y=ys_neg,
            mode="lines",
            line=dict(color=DANGER, width=0),
            fill="tozeroy",
            fillcolor=fill_prej,
            hoverinfo="skip",
            showlegend=False,
        )
    )
    # Trace 1: Zona de Lucro (mint suave — hover desativado)
    fig.add_trace(
        go.Scatter(
            name="Zona de Lucro",
            x=xs_pos,
            y=ys_pos,
            mode="lines",
            line=dict(color=MINT, width=0),
            fill="tozeroy",
            fillcolor=fill_lucro,
            hoverinfo="skip",
            showlegend=False,
        )
    )
    # Trace 2: Curva principal com hover limpo PT-BR
    fig.add_trace(
        go.Scatter(
            name="Lucro Líquido",
            x=xs,
            y=ys,
            mode="lines",
            showlegend=False,
            line=dict(color=cor_linha, width=3.0),
            hovertext=[
                f"<b>ROB:</b> {fmt_moeda_tesouraria(x)}<br><b>Lucro Líquido:</b> {fmt_moeda_tesouraria(y)} ({_pct_fmt((y / x * 100.0) if x > 1e-9 else 0.0)})"
                for x, y in zip(xs, ys)
            ],
            hovertemplate="%{hovertext}<extra></extra>",
        )
    )

    pontos_cfg: List[Tuple[float, float, str, str, str, Tuple[float, float]]] = []
    if pe_ll is not None and x_min <= float(pe_ll) <= x_max:
        px_pe = float(pe_ll)
        pontos_cfg.append((px_pe, _ll_para_rob(px_pe), f"<b>PE Lucro = 0</b><br>{fmt_moeda_compacta(px_pe, com_prefixo=True)}", DELTA_NEG_DARK, "PE Lucro = 0", (-56, -42)))
    y_fc = _ll_para_rob(rob_fc)
    pontos_cfg.append((rob_fc, y_fc, f"<b>Forecast Atual</b><br>{fmt_moeda_compacta(rob_fc, com_prefixo=True)} → {fmt_moeda_compacta(y_fc, com_prefixo=True)}", cor_linha, "Forecast Atual", (-18, -48)))
    if meta_alvo_rec is not None and x_min <= meta_alvo_rec <= x_max:
        y_m = _ll_para_rob(meta_alvo_rec)
        pontos_cfg.append((meta_alvo_rec, y_m, f"<b>Meta {_pct_fmt(meta_pct)}</b><br>{fmt_moeda_compacta(meta_alvo_rec, com_prefixo=True)} → {fmt_moeda_compacta(y_m, com_prefixo=True)}", cor_lucro, f"Meta {_pct_fmt(meta_pct)}", (0, -48)))

    for px, py, _box_txt, pcor, pnome, _offs in pontos_cfg:
        ml_p = (py / px * 100.0) if px > 1e-9 else 0.0
        fig.add_trace(
            go.Scatter(
                name=pnome,
                x=[px],
                y=[py],
                mode="markers",
                showlegend=False,
                marker=dict(color=pcor, size=10, line=dict(color=cor_card, width=2.0)),
                hovertext=[f"<b>{pnome}</b><br>ROB: {fmt_moeda_tesouraria(px)}<br>Lucro Líquido: {fmt_moeda_tesouraria(py)} ({_pct_fmt(ml_p)})"],
                hovertemplate="%{hovertext}<extra></extra>",
            )
        )

    ganho_100k = 100_000.0 * (mc_frac * (1.0 - ir_frac) if modo_ir == "LUCRO_REAL" else (mc_frac - ir_frac))
    fig.update_layout(height=368, showlegend=False)
    aplicar_tema_plotly(fig)

    # CRÍTICO: após aplicar_tema_plotly, remove fillgradient e fixa cores corretas das áreas
    fig.data[0].update(
        line=dict(color=DANGER, width=0),
        fill="tozeroy",
        fillcolor=fill_prej,
        fillgradient=None,
        hoverinfo="skip",
        hovertemplate=None,
        showlegend=False,
    )
    fig.data[1].update(
        line=dict(color=MINT, width=0),
        fill="tozeroy",
        fillcolor=fill_lucro,
        fillgradient=None,
        hoverinfo="skip",
        hovertemplate=None,
        showlegend=False,
    )
    fig.data[2].update(
        line=dict(color=cor_linha, width=3.0),
        fill=None,
        hovertemplate="%{hovertext}<extra></extra>",
    )
    for tr in fig.data[3:]:
        tr.update(hovertemplate="%{hovertext}<extra></extra>")

    fig.add_hline(y=0.0, line_dash="dash", line_color=cor_muted, line_width=1.4)

    # Caixas de anotação com seta nos 3 marcos (como na referência)
    for px, py, box_txt, pcor, _pnome, (ax_off, ay_off) in pontos_cfg:
        fig.add_annotation(
            x=px,
            y=py,
            xref="x",
            yref="y",
            ax=ax_off,
            ay=ay_off,
            axref="pixel",
            ayref="pixel",
            showarrow=True,
            arrowhead=2,
            arrowsize=1.0,
            arrowwidth=1.6,
            arrowcolor=pcor,
            text=box_txt,
            align="center",
            font=dict(color=pcor if pcor == DELTA_NEG_DARK else cor_label, size=10),
            bgcolor=_hex_to_rgba(cor_card, 0.94),
            bordercolor=cor_borda,
            borderwidth=1,
            borderpad=4,
        )

    # Rótulo discreto dentro da área vermelha à esquerda
    if xs_neg and ys_neg:
        y_prej_lbl = min(ys_neg) * 0.25 if min(ys_neg) < -1000.0 else -1000.0
        fig.add_annotation(
            x=x_min + (xs_neg[-1] - x_min) * 0.36,
            y=y_prej_lbl,
            xref="x",
            yref="y",
            text="Zona de Prejuízo",
            showarrow=False,
            font=dict(color=cor_prej, size=10),
        )

    # Card dinâmico na área verde à direita
    fig.add_annotation(
        x=0.96,
        y=0.52,
        xref="paper",
        yref="paper",
        xanchor="right",
        yanchor="middle",
        align="center",
        showarrow=False,
        text=(
            f"Cada +R$ 100k<br>"
            f"vira <b>+{_fmt_k_1casa(ganho_100k)}</b><br>"
            f"de Lucro Líq."
        ),
        font=dict(color=cor_label, size=10),
        bgcolor=_hex_to_rgba(cor_card, 0.92),
        bordercolor=cor_borda,
        borderwidth=1,
        borderpad=5,
    )

    y_min = min(ys)
    y_max = max(ys)
    span_y = max(y_max - y_min, 1000.0)
    span_x = max(x_max - x_min, 1.0)
    passo_x = 100_000.0 if span_x <= 1_400_000.0 else 200_000.0
    tx = math.ceil(x_min / passo_x) * passo_x
    t_vals_x: List[float] = []
    while tx <= x_max:
        t_vals_x.append(tx)
        tx += passo_x
    passo_y = 50_000.0 if span_y <= 500_000.0 else 100_000.0
    y_low = y_min - span_y * 0.14
    y_high = y_max + span_y * 0.24
    ty = math.ceil(y_low / passo_y) * passo_y
    t_vals_y: List[float] = []
    while ty <= y_high:
        t_vals_y.append(ty)
        ty += passo_y

    fig.update_layout(
        margin=dict(t=24, b=46, l=72, r=18),
        xaxis=dict(
            title="Faturamento Mensal (ROB)",
            range=[x_min, x_max],
            tickvals=t_vals_x,
            ticktext=[_fmt_eixo_compacto(v) for v in t_vals_x],
        ),
        yaxis=dict(
            title="",
            range=[y_low, y_high],
            tickvals=t_vals_y,
            ticktext=[_fmt_eixo_compacto(v) for v in t_vals_y],
        ),
    )
    _desativar_spikes_e_hover_unico(fig)
    return fig


def construir_fig_ponte_lucro(proj: Dict[str, Any]) -> go.Figure:
    """Opção 4: Ponte de Variação do Lucro (Média 3M → Forecast) com hover 3-números PT-BR."""
    dark = _theme_type() == "dark"
    cor_total = MINT if dark else FOREST
    cor_inc = MINT_BRIGHT if dark else ACCENT
    cor_dec = DELTA_NEG_DARK if dark else DANGER
    cor_conn = BORDER_DARK if dark else BORDER
    cor_label = CHART_LABEL_DARK if dark else CHART_LABEL_LIGHT

    ll_3m = float(proj.get("ll_3m") or 0.0)
    ll_fc = float(proj.get("lucro_liquido_fc") or 0.0)
    rob_3m = float(proj.get("rob_3m") or 0.0)
    rob_fc = float(proj.get("rob_fc") or 0.0)
    gv_3m = float(proj.get("gasto_variavel_com_deducoes_3m") or 0.0)
    gv_fc = float(proj.get("gasto_variavel_com_deducoes_fc") or 0.0)
    gf_3m = float(proj.get("gasto_fixo_total_3m") or 0.0)
    gf_fc = float(proj.get("gasto_fixo_total_fc") or 0.0)
    pos_3m = float(proj.get("pos_ebitda_3m") or 0.0)
    pos_fc = float(proj.get("pos_ebitda_fc") or 0.0)

    d_rob = rob_fc - rob_3m
    d_gv = gv_fc - gv_3m
    d_gf = gf_fc - gf_3m
    d_pos = pos_fc - pos_3m

    xs = [
        "Lucro 3M<br>(Média)",
        "Δ Receita",
        "Δ Gasto<br>Variável",
        "Δ Gasto<br>Fixo",
        "Δ Depr./Fin.<br>& IR",
        "Lucro<br>Forecast",
    ]
    ys = [ll_3m, d_rob, d_gv, d_gf, d_pos, 0.0]
    measures = ["absolute", "relative", "relative", "relative", "relative", "total"]
    display_vals = [ll_3m, d_rob, d_gv, d_gf, d_pos, ll_fc]

    texts: List[str] = []
    for i, v in enumerate(display_vals):
        if i == 3 and abs(d_gf) < 0.01:
            texts.append("Estável<br>(R$ 0)")
        elif i not in (0, 5) and v > 0.005:
            texts.append(f"+{fmt_moeda_compacta(v, com_prefixo=True)}")
        else:
            texts.append(fmt_moeda_compacta(v, com_prefixo=True))

    def _hv_delta(titulo: str, m3_v: float, fc_v: float, d_v: float, nota_estavel: str = "") -> str:
        if abs(d_v) < 0.01 and nota_estavel:
            return (
                f"<b>{titulo}</b><br>"
                f"Média 3M: {fmt_moeda_tesouraria(m3_v)}<br>"
                f"Forecast Atual: {fmt_moeda_tesouraria(fc_v)}<br>"
                f"Impacto no Lucro: {nota_estavel}"
            )
        return (
            f"<b>{titulo}</b><br>"
            f"Média 3M: {fmt_moeda_tesouraria(m3_v)}<br>"
            f"Forecast Atual: {fmt_moeda_tesouraria(fc_v)}<br>"
            f"Impacto no Lucro (Δ R$): {_delta_r_fmt(d_v)}"
        )

    hovers = [
        f"<b>Lucro Líquido 3M (Média)</b><br>Média 3M: {fmt_moeda_tesouraria(ll_3m)}<br>Forecast Atual: {fmt_moeda_tesouraria(ll_fc)}<br>Δ Total: {_delta_r_fmt(ll_fc - ll_3m)}",
        _hv_delta("Δ Receita (ROB)", rob_3m, rob_fc, d_rob),
        _hv_delta("Δ Gasto Variável (incl. Deduções)", gv_3m, gv_fc, d_gv),
        _hv_delta("Δ Gasto Fixo", gf_3m, gf_fc, d_gf, nota_estavel="R$ 0,00 · Sem ajuste no Simulador"),
        _hv_delta("Δ Depr./Fin. & IRPJ/CSLL", pos_3m, pos_fc, d_pos),
        f"<b>Lucro Líquido Forecast</b><br>Média 3M: {fmt_moeda_tesouraria(ll_3m)}<br>Forecast Atual: {fmt_moeda_tesouraria(ll_fc)}<br>Δ Total: {_delta_r_fmt(ll_fc - ll_3m)}",
    ]

    fig = go.Figure(
        go.Waterfall(
            name="Ponte do Lucro",
            orientation="v",
            measure=measures,
            x=xs,
            y=ys,
            text=texts,
            textposition="outside",
            cliponaxis=False,
            textfont=dict(color=cor_label, size=11),
            hovertext=hovers,
            hovertemplate="%{hovertext}<extra></extra>",
            connector=dict(line=dict(color=cor_conn, width=1.2, dash="dot")),
            totals=dict(marker=dict(color=cor_total, line=dict(width=0))),
            increasing=dict(marker=dict(color=cor_inc, line=dict(width=0))),
            decreasing=dict(marker=dict(color=cor_dec, line=dict(width=0))),
        )
    )
    fig.update_layout(height=368, showlegend=False)
    aplicar_tema_plotly(fig)
    for tr in fig.data:
        tr.update(hovertemplate="%{hovertext}<extra></extra>")

    r1 = ll_3m + d_rob
    r2 = r1 + d_gv
    r3 = r2 + d_gf
    r4 = r3 + d_pos
    todos = [0.0, ll_3m, r1, r2, r3, r4, ll_fc]
    y_min, y_max = min(todos), max(todos)
    span = max(y_max - y_min, abs(ll_3m), 1000.0)
    y_low = y_min - span * 0.22
    y_high = y_max + span * 0.26
    fig.add_hline(y=0.0, line_dash="solid", line_color=cor_conn, line_width=1.2)
    fig.update_layout(
        margin=dict(t=40, b=52, l=64, r=18),
        yaxis=dict(range=[y_low, y_high], showgrid=True),
        xaxis=dict(showgrid=False),
    )
    _desativar_spikes_e_hover_unico(fig)
    return fig


def _render_painel_lentes_forecast(
    proj: Dict[str, Any],
    pe: Dict[str, Any],
    *,
    dias_uteis_mes: float,
    aliquota_ir_pct: float,
    modo_ir: str = "LUCRO_REAL",
    key_prefix: str = "fc_dre",
) -> None:
    """Cabeçalho compacto com st.segmented_control + renderização da lente ativa."""
    subtitulos = {
        LENTE_SANKEY: ("Fluxo do Faturamento (ROB → Lucro Líquido)", "Para onde vai cada real da receita projetada."),
        LENTE_REGUA: ("Régua de Degraus & Metas", "Posição atual frente ao PE e às metas de lucro."),
        LENTE_SENSIBILIDADE: ("Sensibilidade do Lucro (Alavancagem)", "Impacto no lucro líquido ao variar o faturamento."),
        LENTE_PONTE: ("Ponte de Variação do Lucro (3M → Forecast)", "O que explicou a diferença do lucro frente à média 3M."),
    }
    help_lente = (
        "Escolha como visualizar o resultado projetado: Fluxo (Sankey), Régua de Degraus, "
        "Sensibilidade do Lucro ou Ponte de Variação (3M → Forecast)."
    )
    key_sel = f"{key_prefix}_lente_ativa"
    if hasattr(st, "segmented_control"):
        sel_raw = st.segmented_control(
            "Visão do painel",
            options=list(LENTES_COCKPIT_FORECAST),
            default=LENTE_SANKEY,
            label_visibility="collapsed",
            help=help_lente,
            key=key_sel,
        )
        lente = str(sel_raw) if sel_raw in LENTES_COCKPIT_FORECAST else LENTE_SANKEY
    else:
        sel_raw = st.selectbox(
            "Visão do painel",
            options=list(LENTES_COCKPIT_FORECAST),
            index=0,
            label_visibility="collapsed",
            help=help_lente,
            key=key_sel,
        )
        lente = str(sel_raw) if sel_raw in LENTES_COCKPIT_FORECAST else LENTE_SANKEY

    titulo, sub = subtitulos[lente]
    tip_lente = _render_tip(_TIPS_LENTES_COCKPIT[lente], align="left", down=True)
    st.markdown(
        f'<div class="ef-dre-section-kicker" style="margin-top:0;">{html.escape(titulo)} {tip_lente}</div>'
        f'<div class="ef-fc-hero-sub" style="margin-bottom:4px;">{html.escape(sub)}</div>',
        unsafe_allow_html=True,
    )

    if lente == LENTE_REGUA:
        fig = construir_fig_regua_degraus(proj, pe, dias_uteis_mes=dias_uteis_mes)
    elif lente == LENTE_SENSIBILIDADE:
        fig = construir_fig_sensibilidade_lucro(proj, pe, aliquota_ir_pct=aliquota_ir_pct, modo_ir=modo_ir)
    elif lente == LENTE_PONTE:
        fig = construir_fig_ponte_lucro(proj)
    else:
        fig = construir_fig_sankey_forecast(proj)

    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def construir_scorecard_forecast_html(proj: Dict[str, Any]) -> str:
    """Scorecard executivo de exatamente 6 linhas (sem linha duplicada de %) + rodapé."""
    av_3m = proj.get("av_3m") or {}
    av_fc = proj.get("av_fc") or {}
    delta_pp = proj.get("delta_pp") or {}

    linhas_sc = [
        ("Receita Operacional Bruta", float(proj.get("rob_3m") or 0.0), 100.0, float(proj.get("rob_fc") or 0.0), 100.0, None, False),
        (
            "Gasto Variável",
            float(proj.get("gasto_variavel_com_deducoes_3m") or 0.0),
            float(av_3m.get("gasto_variavel") or 0.0),
            float(proj.get("gasto_variavel_com_deducoes_fc") or 0.0),
            float(av_fc.get("gasto_variavel") or 0.0),
            float(delta_pp.get("gasto_variavel") or 0.0),
            False,
        ),
        (
            "Margem de Contribuição",
            float(proj.get("mc_3m") or 0.0),
            float(av_3m.get("margem_contribuicao") or 0.0),
            float(proj.get("mc_fc") or 0.0),
            float(av_fc.get("margem_contribuicao") or 0.0),
            float(delta_pp.get("margem_contribuicao") or 0.0),
            False,
        ),
        (
            "Gasto Fixo",
            float(proj.get("gasto_fixo_total_3m") or 0.0),
            float(av_3m.get("gasto_fixo") or 0.0),
            float(proj.get("gasto_fixo_total_fc") or 0.0),
            float(av_fc.get("gasto_fixo") or 0.0),
            float(delta_pp.get("gasto_fixo") or 0.0),
            False,
        ),
        (
            "EBITDA",
            float(proj.get("ebitda_3m") or 0.0),
            float(av_3m.get("ebitda") or 0.0),
            float(proj.get("ebitda_fc") or 0.0),
            float(av_fc.get("ebitda") or 0.0),
            float(delta_pp.get("ebitda") or 0.0),
            True,
        ),
        (
            "Lucro Líquido",
            float(proj.get("ll_3m") or 0.0),
            float(av_3m.get("lucro_liquido") or 0.0),
            float(proj.get("lucro_liquido_fc") or 0.0),
            float(av_fc.get("lucro_liquido") or 0.0),
            float(delta_pp.get("lucro_liquido") or 0.0),
            True,
        ),
    ]

    rows_html: List[str] = []
    for nome, m3, av3, fc, avf, dpp, hl in linhas_sc:
        tr_cls = ' class="is-highlight"' if hl else ""
        dif_r = fc - m3
        # Para ROB/MC/EBITDA/LL positivo = favorável; para gastos (negativos), menos negativo = positivo
        dif_cls = "ef-fc-pos" if dif_r > 0.005 else ("ef-fc-neg" if dif_r < -0.005 else "ef-fc-flat")
        if dpp is None:
            rob_pct_d = ((fc - m3) / abs(m3) * 100.0) if abs(m3) > 1e-9 else None
            sub_delta = f"{_pct_fmt(rob_pct_d, com_sinal=True)}" if rob_pct_d is not None else "—"
        else:
            sub_delta = _fmt_pp(dpp, com_sinal=True)
        tip_sc_ln = _render_tip(_TIPS_SCORECARD_LINHAS.get(nome, nome), align="left")
        rows_html.append(
            f"<tr{tr_cls}>"
            f'<td class="col-left">{html.escape(nome)} {tip_sc_ln}</td>'
            f'<td><div class="ef-fc-sc-main">{html.escape(fmt_moeda_tesouraria(m3))}</div>'
            f'<div class="ef-fc-sc-sub">{html.escape(_pct_fmt(av3))} ROB</div></td>'
            f'<td><div class="ef-fc-sc-main">{html.escape(fmt_moeda_tesouraria(fc))}</div>'
            f'<div class="ef-fc-sc-sub">{html.escape(_pct_fmt(avf))} ROB</div></td>'
            f'<td><div class="ef-fc-sc-main {dif_cls}">{html.escape(_delta_r_fmt(dif_r))}</div>'
            f'<div class="ef-fc-sc-sub">{html.escape(sub_delta)}</div></td>'
            "</tr>"
        )

    meta_pct = float(proj.get("meta_margem_liquida_pct") or DEFAULT_META_MARGEM_LIQUIDA)
    meta_ating = float(proj.get("meta_atingida_pct") or 0.0)
    markup_at = float(proj.get("markup_geral_atual", proj.get("markup_geral_fc", 0.0)) or 0.0)
    markup_3m = float(proj.get("markup_geral_3m") or 0.0)
    at_cls = "is-pos" if meta_ating >= 100.0 else ("is-warn" if meta_ating >= 70.0 else "is-neg")

    th_sc_m3 = _render_tip("Média mensal dos últimos 3 meses XLSX fechados com o peso sobre a ROB.", down=True)
    th_sc_fc = _render_tip("Projeção para o mês cheio atual com base no ritmo de DU e premissas ativas.", down=True)
    th_sc_d = _render_tip("Variação em reais (Δ R$) e em pontos percentuais da ROB (Δ pp) frente à Média 3M.", align="right", down=True)
    tip_ft_meta = _render_tip("Objetivo de margem líquida sobre a ROB configurado no Simulador.", align="left")
    tip_ft_at = _render_tip("Percentual da meta de margem líquida já alcançado pelo Forecast atual.")
    tip_ft_mkp = _render_tip("ROB dividida pelo custo de materiais (CMV/CSP) na mesma base operacional.", align="right")

    return (
        '<div class="ef-fc-scorecard-wrap">'
        '<table class="ef-fc-scorecard">'
        "<thead><tr>"
        '<th class="col-left">Indicador</th>'
        f"<th>Média 3M {th_sc_m3}</th>"
        f"<th>Forecast {th_sc_fc}</th>"
        f"<th>Δ R$ · Δ pp {th_sc_d}</th>"
        "</tr></thead>"
        f'<tbody>{"".join(rows_html)}</tbody>'
        "</table>"
        '<div class="ef-fc-scorecard-foot">'
        f'<span>Meta Margem Líq.: <strong>{html.escape(_pct_fmt(meta_pct, casas=2))}</strong> {tip_ft_meta}</span>'
        f'<span class="ef-fc-pill {at_cls}">Atingimento: {html.escape(_pct_fmt(meta_ating))} {tip_ft_at}</span>'
        f'<span>Markup Geral: <strong>{html.escape(_fmt_markup(markup_at))}</strong> vs {html.escape(_fmt_markup(markup_3m))} (3M) {tip_ft_mkp}</span>'
        "</div>"
        "</div>"
    )


def construir_calibracao_3m_html(baseline_dre: Dict[str, Any]) -> List[str]:
    """Gera os 3 cards horizontais da Camada 3: Calibração do Último Trimestre (DRE × FCerta)."""

    def _card(titulo: str, dre_3m: float, media: float, fc_lbl: str, fc_3m: float, diff_pct: Optional[float], tip: str, align: str = "center") -> str:
        alerta = diff_pct is not None and abs(float(diff_pct)) >= 15.0
        diff_cls = "ef-fc-cal3m-diff is-alert" if alerta else "ef-fc-cal3m-diff"
        diff_txt = f"Δ {_pct_fmt(diff_pct, com_sinal=True)}" if diff_pct is not None else "Sem par FC"
        tip_html = _render_tip(tip, align=align)
        return (
            '<div class="ef-fc-cal3m-card">'
            '<div class="ef-fc-cal3m-top">'
            f"<span>{html.escape(titulo)} {tip_html}</span>"
            f'<span class="{diff_cls}">{html.escape(diff_txt)}</span>'
            "</div>"
            f'<div class="ef-fc-cal3m-val">{html.escape(fmt_moeda_tesouraria(dre_3m))}</div>'
            '<div class="ef-fc-cal3m-meta">'
            f"<span>Média/mês: <strong>{html.escape(fmt_moeda_tesouraria(media))}</strong></span>"
            f"<span>{html.escape(fc_lbl)}: <strong>{html.escape(fmt_moeda_tesouraria(fc_3m))}</strong></span>"
            "</div>"
            "</div>"
        )

    return [
        _card(
            "Recebimento Total (Últ. Trimestre)",
            float(baseline_dre.get("recebimento_total_trimestre") or baseline_dre.get("rob_media", 0.0) * 3.0),
            float(baseline_dre.get("recebimento_total_media") or baseline_dre.get("rob_media", 0.0)),
            "FCerta 3M",
            float(baseline_dre.get("fc_recebimento_total_trimestre") or baseline_dre.get("faturamento_fcerta_tri", 0.0)),
            baseline_dre.get("diff_pct_recebimento"),
            "Soma da ROB nos 3 meses XLSX fechados da DRE Gerencial comparada à Venda Total do FCerta nos mesmos 3 meses.",
            align="left",
        ),
        _card(
            "CSP Manipulação (Últ. Trimestre)",
            float(baseline_dre.get("csp_manipulacao_trimestre") or 0.0),
            float(baseline_dre.get("csp_manipulacao_media") or 0.0),
            "CMV Manip. FC 3M",
            float(baseline_dre.get("cmv_manipulacao_fc_trimestre") or 0.0),
            baseline_dre.get("diff_pct_cmv_manipulacao"),
            "Soma de CSP – Materiais/Manipulação na contabilidade (3 meses XLSX) frente ao CMV Requisição apurado no FCerta.",
        ),
        _card(
            "CMV Industrializado (Últ. Trimestre)",
            float(baseline_dre.get("cmv_industrializado_trimestre") or 0.0),
            float(baseline_dre.get("cmv_industrializado_media") or 0.0),
            "CMV Revenda FC 3M",
            float(baseline_dre.get("cmv_revenda_fc_trimestre") or 0.0),
            baseline_dre.get("diff_pct_cmv_revenda"),
            "Soma de CMV – Industrializados/Revenda na contabilidade (3 meses XLSX) frente ao CMV Revenda do FCerta.",
            align="right",
        ),
    ]


def _ler_estado_simulador_dre(
    baseline_dre: Dict[str, Any],
    du_mes_default: float,
    pk: str,
) -> Dict[str, Any]:
    """Lê premissas ativas do session_state (ou defaults exatos) para manter Camadas 1–3 reativas."""
    ss = st.session_state
    base_vars_pct = baseline_dre.get("pct_variaveis_ex_mat_rob") or {}
    base_fix_abs = baseline_dre.get("fixos_abs_medias") or {}
    return {
        "dias_uteis_mes": float(ss.get(f"fcdre_du_{pk}", du_mes_default)),
        "aplicar_fator_rob": bool(ss.get(f"fcdre_frob_{pk}", True)),
        "ajustar_cmv_csp": bool(ss.get(f"fcdre_fcmv_{pk}", False)),
        "ajuste_receita_r": float(ss.get(f"fcdre_ajrec_{pk}", 0.0)),
        "ajuste_fixo_r": float(ss.get(f"fcdre_ajfix_{pk}", 0.0)),
        "pct_ded_ov": float(ss.get(f"fcdre_ded_{pk}", round(float(baseline_dre["pct_deducoes_rob"]), 4))),
        "pct_vars_ov": {
            kg: float(ss.get(f"fcdre_var_{kg}_{pk}", round(float(base_vars_pct.get(kg, 0.0)), 4)))
            for kg, _ in GRUPOS_VARIAVEIS_DRE_FORECAST
        },
        "fixos_ov": {
            kf: float(ss.get(f"fcdre_fix_{kf}_{pk}", round(float(base_fix_abs.get(kf, 0.0)), 2)))
            for kf, _ in GRUPOS_FIXOS_DRE_FORECAST
        },
        "depr_ov": float(ss.get(f"fcdre_dep_{pk}", round(abs(float(baseline_dre["depreciacao_media"])), 2))),
        "rfin_ov": float(ss.get(f"fcdre_rfin_{pk}", round(float(baseline_dre["receitas_financeiras_media"]), 2))),
        "dfin_ov": float(ss.get(f"fcdre_dfin_{pk}", round(abs(float(baseline_dre["despesas_financeiras_media"])), 2))),
        "pjant_ov": float(ss.get(f"fcdre_jant_{pk}", round(float(baseline_dre["pct_juros_antecipacao_rob"]), 4))),
        "aliquota_ir": float(ss.get(f"fcdre_ir_{pk}", float(DEFAULT_ALIQUOTA_IR_CSLL_LUCRO_REAL))),
        "meta_pct": float(ss.get(f"fcdre_meta_{pk}", float(DEFAULT_META_MARGEM_LIQUIDA))),
    }


def _render_cockpit_dre_gerencial(
    *,
    baseline_dre: Dict[str, Any],
    faturamento_atual: float,
    cmv_req_atual: float,
    cmv_rev_atual: float,
    dias_uteis_periodo: float,
    du_mes_default: float,
    periodo_selecionado: str,
    pk: str,
    df_ant: Optional[pd.DataFrame],
    df_atual: pd.DataFrame,
    periodo_anterior: str,
    fmt_br: Callable,
    calcular_variacao_fn: Optional[Callable],
) -> None:
    if dias_uteis_periodo <= 0:
        st.error("Erro: Período Atual tem 0 Dias Úteis mapeados.")
        return

    cfg = _ler_estado_simulador_dre(baseline_dre, du_mes_default, pk)
    dias_uteis_mes = cfg["dias_uteis_mes"]

    proj = projetar_dre_forecast(
        baseline=baseline_dre,
        faturamento_atual=faturamento_atual,
        cmv_req_atual=cmv_req_atual,
        cmv_rev_atual=cmv_rev_atual,
        du_decorridos=dias_uteis_periodo,
        du_mes_total=dias_uteis_mes,
        aplicar_fator_rob_fcerta=cfg["aplicar_fator_rob"],
        ajuste_receita_r=cfg["ajuste_receita_r"],
        ajuste_fixo_r=cfg["ajuste_fixo_r"],
        ajustar_cmv_pelo_csp=cfg["ajustar_cmv_csp"],
        aliquota_ir_csll_pct=cfg["aliquota_ir"],
        modo_ir="LUCRO_REAL",
        meta_margem_liquida_pct=cfg["meta_pct"],
        pct_deducoes_override=cfg["pct_ded_ov"],
        pct_var_ex_mat_override=cfg["pct_vars_ov"],
        fixos_abs_override=cfg["fixos_ov"],
        depreciacao_abs_override=cfg["depr_ov"],
        receitas_fin_override=cfg["rfin_ov"],
        despesas_fin_abs_override=cfg["dfin_ov"],
        pct_juros_ant_override=cfg["pjant_ov"],
    )
    pe = calcular_ponto_equilibrio(
        mc_pct_rob=proj["mc_pct_rob"],
        gasto_fixo=proj["gasto_fixo_total_fc"],
        depreciacao=proj["depreciacao_fc"],
        resultado_financeiro_liquido=proj["resultado_financeiro_fc"],
        aliquota_ir_csll_pct=cfg["aliquota_ir"],
        dias_uteis_mes=dias_uteis_mes,
        receita_projetada=proj["rob_fc"],
        meta_custom_pct=cfg["meta_pct"],
    )

    cmv_tag = "CSP Contábil" if cfg["ajustar_cmv_csp"] else "CMV FCerta"
    ctx_pill = (
        f"Baseline: DRE Gerencial XLSX {baseline_dre['periodo_label']} · "
        f"{cmv_tag} · Lucro Real {_fmt_du(cfg['aliquota_ir'])}% · {_fmt_du(dias_uteis_mes)} DU"
    )
    st.markdown(
        f'<span class="ef-dre-ctx-pill" style="margin-bottom:8px;">{html.escape(ctx_pill)}</span>',
        unsafe_allow_html=True,
    )

    # Camada 1 — Hero 1×4
    hero_cards = construir_hero_cockpit_html(proj, dias_uteis_mes)
    h_cols = st.columns(4, gap="small")
    for col, card_html in zip(h_cols, hero_cards):
        with col:
            st.markdown(card_html, unsafe_allow_html=True)

    # Camada 2 — Painel Central 1.25 : 1 (4 lentes selecionáveis + Scorecard 6 linhas)
    with ef_card():
        w_col, s_col = st.columns([1.25, 1.0], gap="medium")
        with w_col:
            _render_painel_lentes_forecast(
                proj,
                pe,
                dias_uteis_mes=dias_uteis_mes,
                aliquota_ir_pct=cfg["aliquota_ir"],
                modo_ir="LUCRO_REAL",
                key_prefix=f"fc_dre_{pk}",
            )
        with s_col:
            tip_sc_k = _render_tip(
                "Resumo executivo em 6 linhas comparando a média mensal dos últimos 3 meses XLSX fechados com o Forecast do mês atual.",
                align="left",
                down=True,
            )
            st.markdown(
                f'<div class="ef-dre-section-kicker" style="margin-top:4px;">Scorecard Comparativo (Média 3M × Forecast) {tip_sc_k}</div>',
                unsafe_allow_html=True,
            )
            st.markdown(construir_scorecard_forecast_html(proj), unsafe_allow_html=True)

    # Camada 3 — Faixa 1×3: Calibração do Último Trimestre (sempre visível)
    tip_cal_k = _render_tip(
        "Concilia os 3 parâmetros-chave do último trimestre XLSX fechado entre a Contabilidade (DRE) e o sistema operacional (FCerta).",
        align="left",
    )
    st.markdown(
        f'<div class="ef-dre-section-kicker">Calibração do Último Trimestre ({html.escape(baseline_dre["periodo_label"])} · DRE × FCerta) {tip_cal_k}</div>',
        unsafe_allow_html=True,
    )
    cal_cards = construir_calibracao_3m_html(baseline_dre)
    c_cols = st.columns(3, gap="small")
    for col, card_html in zip(c_cols, cal_cards):
        with col:
            st.markdown(card_html, unsafe_allow_html=True)
    st.caption(
        _esc_md(
            f"Ritmo do mês ({periodo_selecionado}): {_fmt_du(dias_uteis_periodo)} / {_fmt_du(dias_uteis_mes)} DU · "
            f"Padrão operacional: {cmv_tag} · "
            f"Toggle para fator CSP Contábil disponível na aba Simulador & Exportação Excel."
        )
    )

    # Camada 4 — Sub-abas de profundidade
    tab_pe, tab_dre, tab_sim = st.tabs(
        [
            "Ponto de Equilíbrio & Metas",
            "DRE Completa (Contas Analíticas)",
            "Simulador & Exportação Excel",
        ]
    )
    with tab_pe:
        with ef_card():
            _render_bloco_ponto_equilibrio(
                pe,
                proj["rob_fc"],
                dias_uteis_mes,
                meta_pct=cfg["meta_pct"],
                mc_pct_rob=proj["mc_pct_rob"],
                aliquota_ir_pct=cfg["aliquota_ir"],
                modo_ir="LUCRO_REAL",
            )

    with tab_dre:
        with ef_card():
            tip_dre_k = _render_tip(
                "Demonstrativo completo de resultado projetado por conta/grupo, comparando a Média Real 3M com o Forecast do mês atual em R$, % AV e variação.",
                align="left",
                down=True,
            )
            st.markdown(
                f'<div class="ef-dre-section-kicker" style="margin-bottom:8px;">DRE Completa Projetada (Contas Analíticas) {tip_dre_k}</div>',
                unsafe_allow_html=True,
            )
            st.markdown(construir_tabela_forecast_html(proj["linhas_tabela"]), unsafe_allow_html=True)
            st.caption(
                _esc_md(
                    f"Período base: {periodo_selecionado} ({_fmt_du(dias_uteis_periodo)} DU decorridos / "
                    f"{_fmt_du(dias_uteis_mes)} DU no mês). "
                    f"CMV: {cmv_tag} · Tributação: Lucro Real ({_fmt_du(cfg['aliquota_ir'])}% sobre LAIR positivo)."
                )
            )

    with tab_sim:
        with ef_card():
            st.caption(
                _esc_md(
                    f"Base calibrada automaticamente pelos últimos {baseline_dre['qtd_meses']} meses XLSX fechados "
                    f"({baseline_dre['periodo_label']}). Qualquer ajuste abaixo atualiza imediatamente o Hero, a Ponte e o Scorecard."
                )
            )
            with st.expander("Simular cenários / Ajustar premissas", expanded=False):
                c1, c2, c3 = st.columns(3, gap="small")
                with c1:
                    st.markdown("**Receita, CMV & Calendário**")
                    st.number_input(
                        "Dias Úteis Totais do Mês:",
                        value=float(du_mes_default),
                        min_value=1.0,
                        help="Quantidade total de dias úteis comerciais ponderados do mês cheio (calendário comercial). Define a projeção do ritmo atual.",
                        key=f"fcdre_du_{pk}",
                    )
                    st.checkbox(
                        f"Aplicar fator histórico ROB / FCerta ({baseline_dre['fator_rob_fcerta']:.4f})".replace(".", ","),
                        value=True,
                        help="Ajusta a Venda Total do FCerta para a escala de Receita Operacional Bruta contábil usando a relação real dos mesmos 3 meses fechados.",
                        key=f"fcdre_frob_{pk}",
                    )
                    st.checkbox(
                        f"Ajustar CMV pelo fator CSP Contábil ({baseline_dre['fator_csp_cmv_fcerta']:.4f})".replace(".", ","),
                        value=False,
                        help="Desmarcado por padrão: usa CMV FCerta puro como padrão operacional.",
                        key=f"fcdre_fcmv_{pk}",
                    )
                    st.number_input(
                        "Ajuste pontual de Receita / Cenário (R$):",
                        value=0.0,
                        step=10000.0,
                        help="Valor somado ou subtraído diretamente na ROB projetada para testar cenários otimista ou conservador.",
                        key=f"fcdre_ajrec_{pk}",
                    )
                    st.number_input(
                        "Ajuste explícito de Gasto Fixo (R$):",
                        value=0.0,
                        step=5000.0,
                        help="Positivo aumenta o gasto fixo; negativo simula redução de custo.",
                        key=f"fcdre_ajfix_{pk}",
                    )
                with c2:
                    st.markdown("**Alíquotas Variáveis (% ROB)**")
                    st.number_input(
                        "% Deduções / Impostos s/ Venda:",
                        value=float(round(baseline_dre["pct_deducoes_rob"], 4)),
                        min_value=0.0,
                        help="Percentual da ROB consumido por tributos diretos sobre venda (PIS, COFINS, ICMS, ISS).",
                        key=f"fcdre_ded_{pk}",
                    )
                    base_vars_pct = baseline_dre.get("pct_variaveis_ex_mat_rob") or {}
                    for kg, label in GRUPOS_VARIAVEIS_DRE_FORECAST:
                        st.number_input(
                            f"% {label}:",
                            value=float(round(base_vars_pct.get(kg, 0.0), 4)),
                            min_value=0.0,
                            help=_TIPS_VAR_DRE_SIM.get(kg, f"Percentual da ROB alocado em {label}."),
                            key=f"fcdre_var_{kg}_{pk}",
                        )
                with c3:
                    st.markdown("**Fixos, Lucro Real & Meta**")
                    base_fix_abs = baseline_dre.get("fixos_abs_medias") or {}
                    for kf, label in GRUPOS_FIXOS_DRE_FORECAST:
                        st.number_input(
                            f"{label} (R$):",
                            value=float(round(base_fix_abs.get(kf, 0.0), 2)),
                            min_value=0.0,
                            help=_TIPS_FIX_DRE_SIM.get(kf, f"Valor mensal estimado para {label}."),
                            key=f"fcdre_fix_{kf}_{pk}",
                        )
                    st.number_input(
                        "Depreciação / Amortização (R$):",
                        value=float(round(abs(baseline_dre["depreciacao_media"]), 2)),
                        min_value=0.0,
                        help="Despesa contábil mensal de desgaste do ativo imobilizado (reduz o LAIR, mas não sai do caixa).",
                        key=f"fcdre_dep_{pk}",
                    )
                    st.number_input(
                        "Receitas Financeiras líq. (R$):",
                        value=float(round(baseline_dre["receitas_financeiras_media"], 2)),
                        help="Rendimentos mensais de aplicações financeiras líquidos de tributos diretos.",
                        key=f"fcdre_rfin_{pk}",
                    )
                    st.number_input(
                        "Despesas Financeiras / Emprést. (R$):",
                        value=float(round(abs(baseline_dre["despesas_financeiras_media"]), 2)),
                        min_value=0.0,
                        help="Juros de empréstimos, tarifas e encargos financeiros fixos estimados para o mês.",
                        key=f"fcdre_dfin_{pk}",
                    )
                    st.number_input(
                        "% Juros Antecipação (ROB):",
                        value=float(round(baseline_dre["pct_juros_antecipacao_rob"], 4)),
                        min_value=0.0,
                        help="Percentual da ROB gasto com taxas de antecipação de recebíveis de cartão.",
                        key=f"fcdre_jant_{pk}",
                    )
                    st.number_input(
                        "Alíquota IRPJ/CSLL Lucro Real (%):",
                        value=float(DEFAULT_ALIQUOTA_IR_CSLL_LUCRO_REAL),
                        min_value=0.0,
                        max_value=99.0,
                        help="Alíquota combinada aplicada sobre o LAIR positivo (padrão Lucro Real: 34%). Quando há prejuízo, o imposto projetado é R$ 0.",
                        key=f"fcdre_ir_{pk}",
                    )
                    st.number_input(
                        "Meta de Margem Líquida (%):",
                        value=float(DEFAULT_META_MARGEM_LIQUIDA),
                        min_value=0.1,
                        help="Percentual-alvo de Lucro Líquido sobre a ROB. Atualiza a barra de progresso do Hero, a Régua de Degraus e a aba de Ponto de Equilíbrio.",
                        key=f"fcdre_meta_{pk}",
                    )

            df_dre_exp = pd.DataFrame(proj["linhas_tabela"])
            df_pe_exp = pd.DataFrame(pe.get("degraus") or [])
            df_params_exp = pd.DataFrame([
                {"Parametro": "Fonte Baseline", "Valor": f"DRE Gerencial XLSX {baseline_dre['periodo_label']}"},
                {"Parametro": "Periodo", "Valor": periodo_selecionado},
                {"Parametro": "Dias Uteis Decorridos", "Valor": dias_uteis_periodo},
                {"Parametro": "Dias Uteis Mes Cheio", "Valor": dias_uteis_mes},
                {"Parametro": "Fator ROB/FCerta", "Valor": baseline_dre["fator_rob_fcerta"] if cfg["aplicar_fator_rob"] else 1.0},
                {"Parametro": "CMV Fonte", "Valor": proj["cmv_fonte"]},
                {"Parametro": "Recebimento Total 3M (DRE)", "Valor": baseline_dre.get("recebimento_total_trimestre")},
                {"Parametro": "CSP Manipulacao 3M (DRE)", "Valor": baseline_dre.get("csp_manipulacao_trimestre")},
                {"Parametro": "CMV Industrializado 3M (DRE)", "Valor": baseline_dre.get("cmv_industrializado_trimestre")},
                {"Parametro": "Ajuste Receita (R$)", "Valor": cfg["ajuste_receita_r"]},
                {"Parametro": "Ajuste Fixo (R$)", "Valor": cfg["ajuste_fixo_r"]},
                {"Parametro": "Aliquota IR/CSLL Lucro Real (%)", "Valor": cfg["aliquota_ir"]},
                {"Parametro": "Meta Margem Liquida (%)", "Valor": cfg["meta_pct"]},
                {"Parametro": "PE EBITDA (R$/mes)", "Valor": pe.get("pe_ebitda_mes")},
                {"Parametro": "PE Lucro (R$/mes)", "Valor": pe.get("pe_lucro_mes")},
                {"Parametro": "Margem de Seguranca LL (%)", "Valor": pe.get("margem_seguranca_lucro_pct")},
            ])
            download_excel_button(
                "Baixar Forecast DRE + Ponto de Equilíbrio (Excel)",
                {
                    "Forecast_DRE": df_dre_exp,
                    "Ponto_Equilibrio": df_pe_exp,
                    "Parametros": df_params_exp,
                },
                file_name=f"forecast_dre_{pk}.xlsx",
                key=f"forecast_dl_dre_{pk}",
                help="Exporta uma planilha Excel com 3 abas (Forecast_DRE, Ponto_Equilibrio e Parametros) refletindo as premissas ativas do simulador.",
            )

        _render_comparativo(
            df_ant,
            df_atual,
            periodo_anterior or "",
            periodo_selecionado,
            fmt_br,
            calcular_variacao_fn,
        )


def _render_simulador_fluxo_caixa(
    *,
    df_caixa: Optional[pd.DataFrame],
    df_meses_cheios: pd.DataFrame,
    dt_base: Any,
    faturamento_atual: float,
    cmv_req_atual: float,
    cmv_rev_atual: float,
    dias_uteis_periodo: float,
    du_mes_default: float,
    periodo_selecionado: str,
    fmt_br: Callable,
    pk: str,
) -> None:
    """Modo secundário Fluxo de Caixa (Conta Azul) — preservado para comparação."""
    baseline = baseline_trimestre_caixa(df_caixa if df_caixa is not None else pd.DataFrame(), dt_base)
    tem_caixa = bool(baseline)
    if tem_caixa:
        st.success("Baseline Conta Azul (Caixa) carregado para o último trimestre.")
    else:
        st.warning("Sem dado de Caixa sincronizado para o trimestre — informe as premissas manualmente.")

    ultimos_3_meses = [(dt_base - relativedelta(months=i)).strftime("%m/%Y") for i in range(1, 4)]
    df_trimestre = df_meses_cheios[df_meses_cheios["Mês/Ano"].isin(ultimos_3_meses)]
    fat_trimestre = _faturamento(df_trimestre)
    cmv_req_trimestre = _safe_sum(df_trimestre, "CMV Requisicao Final")
    cmv_rev_trimestre = _safe_sum(df_trimestre, "CMV Revenda")

    csp_default = abs(float(baseline.get(CAT_CSP_MANI, 0.0)))
    cmv_ind_default = abs(float(baseline.get(CAT_CMV_IND, 0.0)))
    rec_default = abs(float(baseline.get(CAT_ROB, 0.0)))
    fin_defs = calcular_defaults_financeiros_baseline(baseline)
    emprestimos_media = media_mensal_trimestre(baseline, CAT_EMPRESTIMOS)
    retiradas_media = media_mensal_trimestre(baseline, CAT_RETIRADAS)

    with st.expander("Simular cenários / Ajustar premissas (Caixa)", expanded=False):
        col1, col2, col3 = st.columns(3, gap="small")
        with col1:
            st.markdown("**Variáveis do Trimestre**")
            csp_mani_tri = st.number_input(
                "CSP Manipulação Último Tri (R$):",
                value=float(csp_default),
                help="Total pago de insumos de manipulação no Conta Azul nos 3 meses anteriores fechados.",
                key=f"fc_csp_{pk}",
            )
            cmv_ind_tri = st.number_input(
                "CMV Industrializado Último Tri (R$):",
                value=float(cmv_ind_default),
                help="Total pago de produtos de revenda/industrializados no Conta Azul nos 3 meses anteriores fechados.",
                key=f"fc_cmv_ind_{pk}",
            )
            rec_total_tri = st.number_input(
                "Recebimento Total Último Tri (R$):",
                value=float(rec_default),
                help="Total de recebimentos operacionais de clientes registrados no Conta Azul nos 3 meses anteriores fechados.",
                key=f"fc_rec_{pk}",
            )
            dias_uteis_mes = st.number_input(
                "Dias Úteis Totais deste Mês:",
                value=float(du_mes_default),
                min_value=1.0,
                help="Total de dias úteis comerciais ponderados do mês cheio para extrapolar o ritmo atual de caixa.",
                key=f"fc_du_{pk}",
            )
        with col2:
            st.markdown("**% Despesas Variáveis (ROB)**")
            pct_inputs: Dict[str, float] = {}
            for cat, label in LINHAS_VARIAVEIS:
                if cat in ("CMV_MATERIAIS", "CSP_MATERIAIS"):
                    continue
                default_pct = pct_sobre_rob(baseline, cat, DEFAULT_PCT_VARIAVEIS.get(cat, 0.0), somente_despesa=True)
                pct_inputs[cat] = st.number_input(
                    f"% {label}:",
                    value=float(round(default_pct, 4)),
                    help=_TIPS_VAR_CAIXA_SIM.get(cat, f"Percentual da ROB pago em {label}."),
                    key=f"fc_pct_{cat}_{pk}",
                ) / 100.0
        with col3:
            st.markdown("**Despesas Fixas (média mensal)**")
            fixos_inputs: Dict[str, float] = {}
            for cat, label in LINHAS_FIXAS:
                fixos_inputs[cat] = st.number_input(
                    f"{label} (R$):",
                    value=float(round(abs(media_mensal_trimestre(baseline, cat)), 2)),
                    help=_TIPS_FIX_CAIXA_SIM.get(cat, f"Média mensal paga em {label}."),
                    key=f"fc_fix_{cat}_{pk}",
                )
            st.markdown("**Outros (manuais)**")
            depreciacao = st.number_input(
                "Depreciação (R$):",
                value=0.0,
                help="No regime de caixa costuma ficar em R$ 0,00; ajuste apenas se quiser deduzir desgaste contábil estimado.",
                key=f"fc_dep_{pk}",
            )
            p_ir_csll = st.number_input(
                "% IR e CSLL:",
                value=float(round(fin_defs["p_ir"], 4)),
                help="Percentual sobre a ROB reservado para pagamentos de IRPJ e CSLL no regime de caixa.",
                key=f"fc_ir_{pk}",
            ) / 100.0
            rec_fin = st.number_input(
                "Receita Financeira (R$):",
                value=float(round(fin_defs["rec_fin"], 2)),
                help="Média mensal de rendimentos financeiros recebidos no Conta Azul.",
                key=f"fc_rfin_{pk}",
            )
            desp_fin = st.number_input(
                "Despesas Financeiras (R$):",
                value=float(round(fin_defs["desp_fin"], 2)),
                help="Média mensal de juros e despesas financeiras pagas no Conta Azul.",
                key=f"fc_dfin_{pk}",
            )
            p_juros_ant = st.number_input(
                "% Juros Antecipação:",
                value=float(round(fin_defs["p_juros"], 4)),
                help="Percentual da ROB pago em juros de antecipação de recebíveis no caixa.",
                key=f"fc_juros_{pk}",
            ) / 100.0
            meta_pct = st.number_input(
                "Meta de Margem Líquida (%):",
                value=float(DEFAULT_META_MARGEM_LIQUIDA),
                min_value=0.01,
                help="Percentual-alvo de margem líquida de caixa sobre a ROB.",
                key=f"fc_meta_{pk}",
            ) / 100.0

    if dias_uteis_periodo == 0:
        st.error("Erro: Período Atual tem 0 Dias Úteis mapeados.")
        return

    fc_cmv_req = (cmv_req_atual / dias_uteis_periodo) * dias_uteis_mes
    fc_cmv_rev = (cmv_rev_atual / dias_uteis_periodo) * dias_uteis_mes
    fc_recebimento = (faturamento_atual / dias_uteis_periodo) * dias_uteis_mes
    dif_cmv_req = (csp_mani_tri / cmv_req_trimestre) - 1 if cmv_req_trimestre > 0 else 0.0
    dif_cmv_rev = (cmv_ind_tri / cmv_rev_trimestre) - 1 if cmv_rev_trimestre > 0 else 0.0
    dif_recebimento = (rec_total_tri / fat_trimestre) - 1 if fat_trimestre > 0 else 0.0

    rob_fc = (1 + dif_recebimento) * fc_recebimento
    cmv_mat_fc = -(1 + dif_cmv_rev) * fc_cmv_rev
    csp_mat_fc = -(1 + dif_cmv_req) * fc_cmv_req
    rob_tri = abs(media_mensal_trimestre(baseline, CAT_ROB)) if tem_caixa else fat_trimestre / 3.0
    cmv_mat_tri = media_mensal_trimestre(baseline, CAT_CMV_IND) if tem_caixa else -(cmv_rev_trimestre / 3.0)
    csp_mat_tri = media_mensal_trimestre(baseline, CAT_CSP_MANI) if tem_caixa else -(cmv_req_trimestre / 3.0)
    if cmv_mat_tri > 0:
        cmv_mat_tri = -cmv_mat_tri
    if csp_mat_tri > 0:
        csp_mat_tri = -csp_mat_tri

    vars_fc: Dict[str, float] = {}
    vars_tri: Dict[str, float] = {}
    for cat, _label in LINHAS_VARIAVEIS:
        if cat in ("CMV_MATERIAIS", "CSP_MATERIAIS"):
            continue
        p = pct_inputs.get(cat, 0.0)
        vars_fc[cat] = -(rob_fc * p)
        v = media_mensal_trimestre(baseline, cat) if tem_caixa else 0.0
        vars_tri[cat] = v if (tem_caixa and abs(v) > 1e-9) else -(rob_tri * p)

    fixos_fc = {cat: -abs(val) for cat, val in fixos_inputs.items()}
    ir_csll_fc = -(rob_fc * p_ir_csll)
    ir_csll_tri = -(rob_tri * p_ir_csll) if rob_tri else ir_csll_fc
    juros_fc = -(rob_fc * p_juros_ant)
    juros_tri = media_mensal_trimestre(baseline, CAT_JUROS) if (tem_caixa and CAT_JUROS in baseline) else -(rob_tri * p_juros_ant)
    if juros_tri > 0:
        juros_tri = -juros_tri

    linhas_dre = _montar_linhas_dre(
        rob_tri=rob_tri, rob_fc=rob_fc,
        cmv_mat_tri=cmv_mat_tri, cmv_mat_fc=cmv_mat_fc,
        csp_mat_tri=csp_mat_tri, csp_mat_fc=csp_mat_fc,
        vars_tri=vars_tri, vars_fc=vars_fc,
        fixos_tri=dict(fixos_fc), fixos_fc=fixos_fc,
        depreciacao=depreciacao,
        ir_csll_fc=ir_csll_fc, ir_csll_tri=ir_csll_tri,
        rec_fin=rec_fin, desp_fin=desp_fin,
        juros_fc=juros_fc, juros_tri=juros_tri,
    )
    df_dre = pd.DataFrame(linhas_dre)
    lucro_fc = float(df_dre.loc[df_dre["Conta"] == "Lucro Líquido", "Forecast (R$)"].iloc[0])
    margem_liq = (lucro_fc / rob_fc) if abs(rob_fc) > 1e-9 else 0.0
    meta_atingida = (margem_liq / meta_pct) if meta_pct > 0 else 0.0
    denom_mat_fc = cmv_mat_fc + csp_mat_fc
    markup_fc = rob_fc / abs(denom_mat_fc) if denom_mat_fc != 0 else 0.0
    markup_tri = rob_tri / abs(cmv_mat_tri + csp_mat_tri) if (cmv_mat_tri + csp_mat_tri) != 0 else 0.0

    tip_dre_cx = _render_tip(
        "DRE projetada no regime de caixa (entradas e saídas efetivamente pagas/recebidas no Conta Azul, sem provisões contábeis automáticas).",
        align="left",
    )
    st.markdown(
        f'<h3 style="margin:8px 0 8px 0;color:var(--ef-label);font-size:16px;font-weight:700;">'
        f'Demonstração de Resultado (Projeção · Fluxo de Caixa) {tip_dre_cx}</h3>',
        unsafe_allow_html=True,
    )
    k1, k2, k3 = st.columns(3, gap="small")
    with k1:
        kpi_card("Markup Geral (Trimestre)", f"{markup_tri:.2f}x", tip="ROB ÷ |CMV+CSP| no trimestre.")
    with k2:
        kpi_card("Markup Geral (Forecast)", f"{markup_fc:.2f}x", tip="ROB ÷ |CMV+CSP| no forecast.")
    with k3:
        kpi_card(
            "% da Meta Atingida",
            _pct_fmt(meta_atingida * 100.0),
            tip="Margem líquida projetada em regime de caixa dividida pela meta de margem líquida configurada.",
            delta=f"Meta {_pct_fmt(meta_pct * 100.0)}",
            delta_dir="up" if meta_atingida >= 1 else ("down" if meta_atingida < 0.8 else "flat"),
        )

    df_show = df_dre.copy()
    for col in ("Trimestre (R$)", "Forecast (R$)", "Diferença (R$)"):
        df_show[col] = df_show[col].apply(lambda x: fmt_br(x, precision=2))
    df_show["% ROB (Forecast)"] = df_show["% ROB (Forecast)"].apply(lambda x: _pct_fmt(x * 100.0, casas=2))

    # Alimenta as 4 lentes visuais também no modo Fluxo de Caixa
    def _val_caixa(conta: str, col: str) -> float:
        m = df_dre.loc[df_dre["Conta"] == conta, col]
        return float(m.iloc[0]) if not m.empty else 0.0

    gv_cx_fc = _val_caixa("Gasto variável", "Forecast (R$)")
    gv_cx_tri = _val_caixa("Gasto variável", "Trimestre (R$)")
    mc_cx_fc = _val_caixa("Margem de contribuição", "Forecast (R$)")
    mc_cx_tri = _val_caixa("Margem de contribuição", "Trimestre (R$)")
    gf_cx_fc = _val_caixa("Gasto fixo", "Forecast (R$)")
    gf_cx_tri = _val_caixa("Gasto fixo", "Trimestre (R$)")
    eb_cx_fc = _val_caixa("EBITDA", "Forecast (R$)")
    eb_cx_tri = _val_caixa("EBITDA", "Trimestre (R$)")
    ll_cx_tri = _val_caixa("Lucro Líquido", "Trimestre (R$)")
    mc_pct_cx = (mc_cx_fc / rob_fc * 100.0) if abs(rob_fc) > 1e-9 else 0.0
    res_fin_cx = rec_fin - desp_fin + juros_fc
    proj_cx = {
        "rob_fc": rob_fc,
        "rob_3m": rob_tri,
        "gasto_variavel_com_deducoes_fc": gv_cx_fc,
        "gasto_variavel_com_deducoes_3m": gv_cx_tri,
        "mc_fc": mc_cx_fc,
        "mc_3m": mc_cx_tri,
        "mc_pct_rob": mc_pct_cx,
        "gasto_fixo_total_fc": gf_cx_fc,
        "gasto_fixo_total_3m": gf_cx_tri,
        "ebitda_fc": eb_cx_fc,
        "ebitda_3m": eb_cx_tri,
        "depreciacao_fc": -abs(depreciacao),
        "resultado_financeiro_fc": res_fin_cx,
        "pos_ebitda_fc": lucro_fc - eb_cx_fc,
        "pos_ebitda_3m": ll_cx_tri - eb_cx_tri,
        "lucro_liquido_fc": lucro_fc,
        "ll_3m": ll_cx_tri,
        "meta_margem_liquida_pct": meta_pct * 100.0,
    }
    pe_cx = calcular_ponto_equilibrio(
        mc_pct_rob=mc_pct_cx,
        gasto_fixo=gf_cx_fc,
        depreciacao=-abs(depreciacao),
        resultado_financeiro_liquido=res_fin_cx,
        aliquota_ir_csll_pct=p_ir_csll * 100.0,
        dias_uteis_mes=dias_uteis_mes,
        receita_projetada=rob_fc,
        meta_custom_pct=meta_pct * 100.0,
    )
    _render_painel_lentes_forecast(
        proj_cx,
        pe_cx,
        dias_uteis_mes=dias_uteis_mes,
        aliquota_ir_pct=p_ir_csll * 100.0,
        modo_ir="CAIXA",
        key_prefix=f"fc_caixa_{pk}",
    )

    with st.expander("Ponto de Equilíbrio & Metas (Fluxo de Caixa)", expanded=False):
        _render_bloco_ponto_equilibrio(
            pe_cx,
            rob_fc,
            dias_uteis_mes,
            meta_pct=meta_pct * 100.0,
            mc_pct_rob=mc_pct_cx,
            aliquota_ir_pct=p_ir_csll * 100.0,
            modo_ir="CAIXA",
        )

    st.dataframe(_estilo_dre(df_show[["Conta", "Trimestre (R$)", "Forecast (R$)", "Diferença (R$)", "% ROB (Forecast)"]]), width="stretch", hide_index=True)

    if abs(emprestimos_media) > 0.01 or abs(retiradas_media) > 0.01:
        cap_nao_op = f"Itens não operacionais de caixa (média mensal): Empréstimos {fmt_br(emprestimos_media, prefix='R$ ', precision=2)} · Retiradas {fmt_br(retiradas_media, prefix='R$ ', precision=2)}."
        st.caption(_esc_md(cap_nao_op))

    download_excel_button(
        "Baixar DRE projetada (Excel)",
        {"DRE_Projetada": df_dre},
        file_name=f"forecast_caixa_{pk}.xlsx",
        key=f"forecast_dl_caixa_{pk}",
        help="Exporta a tabela da DRE projetada em regime de caixa (Conta Azul) para Excel.",
    )


def construir_fig_tendencia_estatistica_forecast(df_agrupado_mes: pd.DataFrame) -> go.Figure:
    """Tendência linear OLS e projeção (+2 meses) com fill exclusivo no Realizado pós-tema."""
    dark = _theme_type() == "dark"
    y_vendas = [float(v) for v in df_agrupado_mes["Venda Total"].tolist()]
    x_num = list(range(len(y_vendas)))
    slope, intercept, _, _, _ = linregress(x_num, y_vendas)

    x_futuro: List[str] = []
    y_futuro_reg: List[float] = []
    ultima_data = df_agrupado_mes["Data Fim DT"].iloc[-1]
    for i in range(1, 3):
        x_futuro.append((ultima_data + relativedelta(months=i)).strftime("%m/%Y"))
        y_futuro_reg.append(float(intercept + slope * (len(y_vendas) - 1 + i)))

    x_real = df_agrupado_mes["Mês_Exibicao"].tolist()
    x_completo = x_real + x_futuro
    y_tend_real = [float(intercept + slope * i) for i in x_num]
    y_tendencia = y_tend_real + y_futuro_reg

    # Posiciona rótulo do Realizado longe da linha de regressão para evitar colisão
    pos_real = [
        "top center" if y_vendas[i] >= y_tend_real[i] else "bottom center"
        for i in range(len(y_vendas))
    ]
    pos_proj = ["top center", "bottom center"][: len(y_futuro_reg)]

    fig_forecast = go.Figure()
    fig_forecast.add_trace(
        go.Scatter(
            x=x_real,
            y=y_vendas,
            mode="lines+markers+text",
            name="Realizado",
            line=dict(color=MINT_BRIGHT if dark else FOREST, width=3.0 if dark else 2.5),
            marker=dict(color=MINT_BRIGHT if dark else FOREST, size=9 if dark else 8),
            text=[fmt_moeda_compacta(v, com_prefixo=True) for v in y_vendas],
            textposition=pos_real,
            cliponaxis=False,
        )
    )
    fig_forecast.add_trace(
        go.Scatter(
            x=x_completo,
            y=y_tendencia,
            mode="lines",
            name="Regressão Linear",
            line=dict(color=BORDER_DARK if dark else MUTED, width=1.8, dash="dash"),
        )
    )
    fig_forecast.add_trace(
        go.Scatter(
            x=x_futuro,
            y=y_futuro_reg,
            mode="lines+markers+text",
            name="Projeção",
            line=dict(color=AMBER, width=2.2, dash="dot"),
            marker=dict(
                color=AMBER,
                size=9,
                line=dict(color=BG_DARK if dark else CARD, width=1.5),
            ),
            text=[fmt_moeda_compacta(v, com_prefixo=True) for v in y_futuro_reg],
            textposition=pos_proj,
            cliponaxis=False,
        )
    )

    aplicar_tema_plotly(fig_forecast)

    # CRÍTICO: após aplicar_tema_plotly, restringe preenchimento suave SOMENTE ao trace Realizado
    cor_real = MINT_BRIGHT if dark else FOREST
    for tr in fig_forecast.data:
        nome = str(getattr(tr, "name", "") or "")
        if nome == "Realizado":
            tr.update(
                fill="tozeroy",
                fillgradient=None,
                fillcolor=_hex_to_rgba(MINT if dark else ACCENT, 0.14),
                line=dict(color=cor_real, width=3.0 if dark else 2.5),
                marker=dict(color=cor_real, size=9 if dark else 8),
                textfont=dict(color=CHART_LABEL_DARK if dark else CHART_LABEL_LIGHT, size=10.5),
            )
        elif nome == "Regressão Linear":
            tr.update(
                fill="none",
                fillgradient=None,
                fillcolor="rgba(0,0,0,0)",
                mode="lines",
                line=dict(color=BORDER_DARK if dark else MUTED, width=1.8, dash="dash"),
            )
        elif nome == "Projeção":
            tr.update(
                fill="none",
                fillgradient=None,
                fillcolor="rgba(0,0,0,0)",
                mode="lines+markers+text",
                line=dict(color=AMBER, width=2.2, dash="dot"),
                marker=dict(
                    color=AMBER,
                    size=9,
                    line=dict(color=BG_DARK if dark else CARD, width=1.5),
                ),
                textfont=dict(color=AMBER if dark else TEXT, size=10.5),
            )

    x0_proj = len(y_vendas) - 0.5
    x1_proj = len(x_completo) - 0.4
    fig_forecast.add_vrect(
        x0=x0_proj,
        x1=x1_proj,
        fillcolor=_hex_to_rgba(AMBER, 0.10 if dark else 0.08),
        line_width=0,
        layer="below",
    )
    fig_forecast.add_annotation(
        x=(x0_proj + x1_proj) / 2.0,
        y=1.02,
        xref="x",
        yref="paper",
        showarrow=False,
        text="Projeção (+2m)",
        font=dict(size=10, color=AMBER if dark else TEXT),
        align="center",
    )

    todos_y = [float(v) for v in (y_vendas + y_tendencia) if pd.notna(v)]
    if todos_y:
        y_min, y_max = min(todos_y), max(todos_y)
        y_pad = max((y_max - y_min) * 0.28, abs(y_max) * 0.08, 1.0)
        fig_forecast.update_yaxes(range=[max(0.0, y_min - y_pad), y_max + y_pad], tickprefix="R$ ")
    else:
        fig_forecast.update_yaxes(tickprefix="R$ ")
    fig_forecast.update_xaxes(range=[-0.65, len(x_completo) - 0.35])
    fig_forecast.update_layout(margin=dict(l=72, r=72, t=54, b=56))
    _desativar_spikes_e_hover_unico(fig_forecast)
    return fig_forecast


def render_forecast(
    df_historico: pd.DataFrame,
    df_atual: pd.DataFrame,
    periodo_selecionado: str,
    dt_base: Any,
    fmt_br: Callable,
    df_ant: Optional[pd.DataFrame] = None,
    periodo_anterior: str = "",
    df_caixa: Optional[pd.DataFrame] = None,
    calcular_variacao_fn: Optional[Callable] = None,
    loja_selecionada: str = "",
    baseline_dre: Optional[Dict[str, Any]] = None,
) -> None:
    tem_dre = bool(baseline_dre and baseline_dre.get("disponivel"))
    h_top, f_top = st.columns([3.3, 1.7], gap="small")
    with h_top:
        section_header(
            "Forecast DRE & Ponto de Equilíbrio",
            "Cockpit executivo de FP&A calibrado pela DRE Gerencial (Competência), CMV FCerta e Lucro Real.",
            tip=TIP_PAINEL,
            kicker="Projeção",
        )
    opcoes_fonte = [FONTE_DRE, FONTE_CAIXA] if tem_dre else [FONTE_CAIXA]
    with f_top:
        st.markdown('<div style="height:16px;"></div>', unsafe_allow_html=True)
        fonte_sel = st.selectbox(
            "Baseline",
            options=opcoes_fonte,
            index=0,
            label_visibility="collapsed",
            help="Escolha a base de cálculo: DRE Gerencial (regime de competência contábil, com depreciação, provisões e Lucro Real 34%) ou Fluxo de Caixa (regime de caixa do Conta Azul).",
            key="fc_fonte_baseline",
        )

    # Prepara meses cheios para estatística e fallback do modo Caixa
    idx_max = df_historico.groupby(["Nome da Loja", "Mês/Ano"])["Data Fim DT"].idxmax()
    df_meses_cheios = df_historico.loc[idx_max].copy()

    if not simulador_dre_permitido(loja_selecionada):
        with ef_card():
            st.warning(
                f"O Simulador DRE usa base consolidada de **Toda a Rede**. "
                f"Com a unidade filtrada em **{loja_selecionada}**, o cálculo foi bloqueado. "
                "Selecione **Toda a Rede** no filtro **Unidade** para simular."
            )
        _render_comparativo(
            df_ant,
            df_atual,
            periodo_anterior or "",
            periodo_selecionado,
            fmt_br,
            calcular_variacao_fn,
        )
        _render_trimestre_fechado(df_historico, loja_selecionada, fmt_br)
    else:
        pk = str(periodo_selecionado).replace("/", "-")
        dias_uteis_periodo = _safe_max(df_atual, "Qtde Dias Uteis")
        faturamento_atual = _faturamento(df_atual)
        cmv_req_atual = _safe_sum(df_atual, "CMV Requisicao Final")
        cmv_rev_atual = _safe_sum(df_atual, "CMV Revenda")
        du_mes_default = dias_uteis_mes_cheio(dt_base) or 22.0

        if fonte_sel == FONTE_DRE and tem_dre:
            venda_total_atual = _safe_sum(df_atual, "Venda Total") or faturamento_atual
            _render_cockpit_dre_gerencial(
                baseline_dre=baseline_dre or {},
                faturamento_atual=venda_total_atual,
                cmv_req_atual=cmv_req_atual,
                cmv_rev_atual=cmv_rev_atual,
                dias_uteis_periodo=dias_uteis_periodo,
                du_mes_default=du_mes_default,
                periodo_selecionado=periodo_selecionado,
                pk=pk,
                df_ant=df_ant,
                df_atual=df_atual,
                periodo_anterior=periodo_anterior or "",
                fmt_br=fmt_br,
                calcular_variacao_fn=calcular_variacao_fn,
            )
        else:
            _render_comparativo(
                df_ant,
                df_atual,
                periodo_anterior or "",
                periodo_selecionado,
                fmt_br,
                calcular_variacao_fn,
            )
            _render_trimestre_fechado(df_historico, loja_selecionada, fmt_br)
            with ef_card():
                tip_sim_cx = _render_tip(
                    "Alternativa em regime de caixa baseada no Conta Azul: útil para comparar desembolsos e recebimentos reais com a visão contábil.",
                    align="left",
                )
                st.markdown(
                    f'<h3 style="margin:0 0 4px 0;color:var(--ef-label);font-size:16px;font-weight:700;">'
                    f'Simulador DRE Projetada · Fluxo de Caixa {tip_sim_cx}</h3>',
                    unsafe_allow_html=True,
                )
                if not tem_dre:
                    st.caption(_esc_md("Base DRE Gerencial (XLSX) indisponível neste ambiente — exibindo fallback Fluxo de Caixa."))
                _render_simulador_fluxo_caixa(
                    df_caixa=df_caixa,
                    df_meses_cheios=df_meses_cheios,
                    dt_base=dt_base,
                    faturamento_atual=faturamento_atual,
                    cmv_req_atual=cmv_req_atual,
                    cmv_rev_atual=cmv_rev_atual,
                    dias_uteis_periodo=dias_uteis_periodo,
                    du_mes_default=du_mes_default,
                    periodo_selecionado=periodo_selecionado,
                    fmt_br=fmt_br,
                    pk=pk,
                )

    # --- Análise Estatística (Histórico Oficial FCerta) ---
    with ef_card():
        tip_est = _render_tip(
            "Analisa o histórico mensal oficial fechado no FCerta para acompanhar a evolução de vendas, margem bruta e tendência linear estatística.",
            align="left",
        )
        st.markdown(
            f'<h3 style="margin:0 0 8px 0;color:var(--ef-label);font-size:16px;font-weight:700;">'
            f'2. Análise Estatística (Histórico Oficial FCerta) {tip_est}</h3>',
            unsafe_allow_html=True,
        )

        df_agrupado_mes = (
            df_meses_cheios.groupby("Mês/Ano")
            .agg({"Venda Total": "sum", "Margem Bruta Total": "sum", "Data Fim DT": "max"})
            .reset_index()
            .sort_values("Data Fim DT")
        )

        eh_parcial = len(df_agrupado_mes) > 1 and ultimo_mes_forecast_parcial(df_agrupado_mes)
        if "fc_omitir_ultimo" not in st.session_state:
            st.session_state["fc_omitir_ultimo"] = eh_parcial

        omitir_ultimo = st.toggle(
            "Omitir último mês da análise (usar se o mês atual estiver incompleto)",
            help="Quando ativado, exclui o último mês parcial da série para evitar viés de queda artificial na linha de tendência e na projeção.",
            key="fc_omitir_ultimo",
        )
        if eh_parcial and omitir_ultimo:
            st.caption("Último mês parcial detectado automaticamente e omitido da curva e regressão.")

        if omitir_ultimo and len(df_agrupado_mes) > 1:
            df_agrupado_mes = df_agrupado_mes.iloc[:-1]
        df_agrupado_mes["Mês_Exibicao"] = df_agrupado_mes["Data Fim DT"].dt.strftime("%m/%Y")

        if len(df_agrupado_mes) < 2:
            st.warning("É necessário histórico de pelo menos 2 meses.")
            return

        tip_g1 = _render_tip(
            "Série mensal oficial do FCerta comparando faturamento bruto (Venda Total) e Margem Bruta em cada mês fechado.",
            align="left",
        )
        st.markdown(
            f'<div class="ef-dre-section-kicker" style="margin:8px 0 0 0;">Histórico Mensal: Venda Total × Margem Bruta {tip_g1}</div>',
            unsafe_allow_html=True,
        )
        dark = _theme_type() == "dark"
        fig_meses = go.Figure()
        fig_meses.add_trace(
            go.Bar(
                x=df_agrupado_mes["Mês_Exibicao"],
                y=df_agrupado_mes["Venda Total"],
                name="Venda Total",
                text=df_agrupado_mes["Venda Total"].apply(lambda x: fmt_moeda_compacta(x, com_prefixo=True)),
                textposition="outside",
                cliponaxis=False,
                marker_color=ACCENT,
            )
        )
        fig_meses.add_trace(
            go.Bar(
                x=df_agrupado_mes["Mês_Exibicao"],
                y=df_agrupado_mes["Margem Bruta Total"],
                name="Margem Bruta",
                text=df_agrupado_mes["Margem Bruta Total"].apply(lambda x: fmt_moeda_compacta(x, com_prefixo=True)),
                textposition="outside",
                cliponaxis=False,
                marker_color=MINT,
            )
        )
        fig_meses.update_layout(barmode="group", xaxis_title="Mês Oficial", yaxis_title="Reais (R$)")
        aplicar_tema_plotly(fig_meses)
        y_max_b = max(float(df_agrupado_mes["Venda Total"].max()), 1.0)
        fig_meses.update_layout(margin=dict(t=48, b=72, l=54, r=24), yaxis=dict(range=[0, y_max_b * 1.24]))
        st.plotly_chart(fig_meses, width="stretch")

        if len(df_agrupado_mes) >= 3:
            tip_g2 = _render_tip(
                "Regressão linear simples (OLS) sobre os meses oficiais com projeção estatística para +2 meses. Diferente do Simulador de DRE, não considera dias úteis nem premissas manuais.",
                align="left",
            )
            st.markdown(
                f'<div class="ef-dre-section-kicker" style="margin:8px 0 0 0;">Tendência Linear &amp; Projeção Estatística (+2 meses) {tip_g2}</div>',
                unsafe_allow_html=True,
            )
            fig_forecast = construir_fig_tendencia_estatistica_forecast(df_agrupado_mes)
            st.plotly_chart(fig_forecast, width="stretch")
