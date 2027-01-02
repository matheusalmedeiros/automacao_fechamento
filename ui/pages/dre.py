"""Página modular: Contabilidade (DRE) — Gerencial/Oficial, Conciliação e Auditoria Cruzada."""
from __future__ import annotations

import html
import unicodedata
from typing import Any, Callable, Dict, List, Optional, Tuple

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.dre_contabil_sync import DEFAULT_DRE_VISAO, TOLERANCIA_XLSX
from ui.components import ef_card, esc_md, kpi_card
from ui.pages.balanco_patrimonial import render_balanco_patrimonial
from ui.pages.tesouraria import fmt_mes_curto, fmt_moeda_compacta, fmt_moeda_tesouraria
from ui.theme import (
    ACCENT,
    BORDER,
    CHART_LABEL_DARK,
    CHART_LABEL_LIGHT,
    CHART_LINE_DARK,
    DELTA_NEG_DARK,
    FOREST,
    MINT,
    MINT_BRIGHT,
    _theme_type,
    aplicar_tema_plotly,
)

MAX_MESES_ROTULOS_ESTATICOS = 15

JANELAS_EVOLUCAO_DRE: Tuple[str, ...] = (
    "Ano selecionado",
    "Últimos 12 meses",
    "Série completa 2023–2026",
)

METRICAS_LINHA_DRE: Tuple[str, ...] = (
    "EBITDA",
    "Resultado Líquido",
    "Margem EBITDA (%)",
)

SUBTABS_DRE: Tuple[str, ...] = (
    "Demonstrativo (DRE)",
    "Conciliação Oficial ↔ Gerencial",
    "Auditoria Cruzada (DRE × FCerta × Conta Azul)",
    "Balanço Patrimonial",
)

_REGIME_LABELS: Dict[str, Tuple[str, str]] = {
    "COMPETENCIA": ("Competência", "comp"),
    "CAIXA": ("Caixa", "caixa"),
    "MISTO": ("Misto", ""),
    "NAO_INFORMADO": ("—", ""),
}


def _norm_busca(texto: Any) -> str:
    s = str(texto or "").strip()
    nfkd = unicodedata.normalize("NFKD", s)
    sem = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return sem.lower()


def fmt_pct_dre(
    valor: float | int | None,
    *,
    com_sinal: bool = False,
    casas: int = 1,
) -> str:
    """Formata percentual no padrão BR: +2,7% / -3,1% / —."""
    if valor is None or pd.isna(valor):
        return "—"
    v = float(valor)
    neg = v < -1e-9
    abs_txt = f"{abs(v):,.{casas}f}%".replace(",", "X").replace(".", ",").replace("X", ".")
    if neg:
        return f"-{abs_txt}"
    if com_sinal and v > 1e-9:
        return f"+{abs_txt}"
    return abs_txt


def _fmt_mes_ano_label(ano_mes: str, fonte_tipo: str = "XLSX") -> str:
    mm_aaaa = f"{ano_mes[5:7]}/{ano_mes[:4]}" if len(ano_mes) == 7 else ano_mes
    return f"{mm_aaaa}*" if fonte_tipo == "PDF_PRELIMINAR" else mm_aaaa


def _fmt_mes_curto_ym(ano_mes: str, fonte_tipo: str = "XLSX") -> str:
    if len(ano_mes) != 7:
        return ano_mes
    base = fmt_mes_curto(f"{ano_mes[5:7]}/{ano_mes[:4]}")
    return f"{base}*" if fonte_tipo == "PDF_PRELIMINAR" else base


def _delta_dir_num(val: float | None) -> str:
    if val is None or pd.isna(val) or abs(float(val)) < 1e-9:
        return "flat"
    return "up" if float(val) > 0 else "down"


def filtrar_serie_janela(
    meses: List[Dict[str, Any]],
    *,
    janela: str,
    ano_sel: int,
) -> List[Dict[str, Any]]:
    """Recorta a série mensal de acordo com a janela escolhida no gráfico."""
    if not meses:
        return []
    ordenados = sorted(meses, key=lambda r: str(r.get("ano_mes") or ""))
    if janela == "Ano selecionado":
        prefixo = f"{int(ano_sel):04d}-"
        return [r for r in ordenados if str(r.get("ano_mes") or "").startswith(prefixo)]
    if janela == "Últimos 12 meses":
        return ordenados[-12:]
    return ordenados


def calcular_layout_rotulos_combo(
    y_bar: List[float],
    y_line: List[float],
    *,
    bar_headroom: float = 1.26,
    line_top_pad: float = 0.42,
    line_bottom_pad: float = 0.34,
) -> Dict[str, Any]:
    """Calcula ranges explícitos e textposition por ponto para evitar colisão barra × linha."""
    n = min(len(y_bar), len(y_line))
    max_bar = max((float(v) for v in y_bar), default=0.0)
    y_bar_hi = max_bar * bar_headroom if max_bar > 0 else 1.0
    y_bar_range = [0.0, y_bar_hi]

    y2_min = min((float(v) for v in y_line), default=0.0)
    y2_max = max((float(v) for v in y_line), default=0.0)
    span = max(abs(y2_max - y2_min), abs(y2_max) * 0.25, abs(y2_min) * 0.25, 1.0)
    y2_lo = y2_min - span * line_bottom_pad
    y2_hi = y2_max + span * line_top_pad

    # Se algum marcador da linha cair dentro da faixa do rótulo externo da barra,
    # eleva o teto de yaxis2 para deslocar o marcador abaixo do texto da barra.
    if n > 0 and y_bar_hi > 0 and y2_hi > y2_lo:
        for i in range(n):
            b_norm = float(y_bar[i]) / y_bar_hi
            l_norm = (float(y_line[i]) - y2_lo) / (y2_hi - y2_lo)
            if b_norm <= l_norm <= b_norm + 0.10:
                y2_hi += 0.18 * span
                break

    textpositions: List[str] = []
    y2_total = y2_hi - y2_lo if y2_hi > y2_lo else 1.0
    for i in range(n):
        b_norm = float(y_bar[i]) / y_bar_hi if y_bar_hi > 0 else 0.0
        l_norm = (float(y_line[i]) - y2_lo) / y2_total
        # Zona do rótulo "outside" da barra e do rótulo "top center" da linha
        bar_lbl_lo, bar_lbl_hi = b_norm - 0.01, b_norm + 0.11
        line_top_lo, line_top_hi = l_norm + 0.02, l_norm + 0.12
        colide_barra = not (line_top_hi < bar_lbl_lo or line_top_lo > bar_lbl_hi)
        perto_teto = l_norm > 0.86
        if (colide_barra or perto_teto) and l_norm > 0.16:
            textpositions.append("bottom center")
        else:
            textpositions.append("top center")

    return {
        "y_bar_range": y_bar_range,
        "y_line_range": [y2_lo, y2_hi],
        "textpositions": textpositions,
        "mostrar_rotulos": len(y_bar) <= MAX_MESES_ROTULOS_ESTATICOS,
    }


def construir_fig_evolucao_dre(
    meses: List[Dict[str, Any]],
    *,
    visao: str = DEFAULT_DRE_VISAO,
    metrica_linha: str = "EBITDA",
) -> go.Figure:
    """Barras de Receita Líquida + linha de EBITDA / Res. Líquido / Margem EBITDA (%)."""
    dark = _theme_type() == "dark"
    cor_bar = ACCENT if dark else MINT
    cor_bar_prelim = DELTA_NEG_DARK
    cor_linha = CHART_LINE_DARK if dark else FOREST
    cor_label = CHART_LABEL_DARK if dark else CHART_LABEL_LIGHT

    x_labels = [
        _fmt_mes_curto_ym(str(m.get("ano_mes") or ""), str(m.get("fonte_tipo") or "XLSX"))
        for m in meses
    ]
    rl_vals = [float(m.get("receita_liquida") or 0.0) for m in meses]
    eh_prelim = [str(m.get("fonte_tipo") or "") == "PDF_PRELIMINAR" for m in meses]

    if metrica_linha == "Resultado Líquido":
        y_line = [float(m.get("resultado_liquido") or 0.0) for m in meses]
        txt_line = [fmt_moeda_compacta(v, com_sinal=True, com_prefixo=False) for v in y_line]
        eh_pct = False
        titulo_linha = "Resultado Líquido"
    elif metrica_linha == "Margem EBITDA (%)":
        y_line = [float(m.get("margem_ebitda_pct") or 0.0) for m in meses]
        txt_line = [fmt_pct_dre(v, com_sinal=False, casas=1) for v in y_line]
        eh_pct = True
        titulo_linha = "Margem EBITDA (%)"
    else:
        y_line = [float(m.get("ebitda") or 0.0) for m in meses]
        txt_line = [fmt_moeda_compacta(v, com_sinal=True, com_prefixo=False) for v in y_line]
        eh_pct = False
        titulo_linha = "EBITDA"

    bar_colors = [cor_bar_prelim if p else cor_bar for p in eh_prelim]
    marker_symbols = ["diamond" if p else "circle" for p in eh_prelim]
    marker_sizes = [10 if p else (9 if dark else 8) for p in eh_prelim]
    marker_colors_line = [DELTA_NEG_DARK if p else cor_linha for p in eh_prelim]

    layout_rot = calcular_layout_rotulos_combo(rl_vals, y_line)
    mostrar_rotulos = bool(layout_rot["mostrar_rotulos"])
    bar_text = [fmt_moeda_compacta(v, com_prefixo=False) for v in rl_vals] if mostrar_rotulos else None
    line_mode = "lines+markers+text" if mostrar_rotulos else "lines+markers"

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="Receita Líquida",
            x=x_labels,
            y=rl_vals,
            marker=dict(color=bar_colors, line=dict(width=0)),
            text=bar_text,
            textposition="outside" if mostrar_rotulos else None,
            cliponaxis=False if mostrar_rotulos else None,
            textfont=dict(color=cor_label, size=10),
            hovertext=[
                f"{fmt_moeda_tesouraria(v)}" + (" · Preliminar PDF (R$ mil)" if p else "")
                for v, p in zip(rl_vals, eh_prelim)
            ],
            hovertemplate="Receita Líquida: %{hovertext}<extra></extra>",
            yaxis="y",
        )
    )
    fig.add_trace(
        go.Scatter(
            name=titulo_linha,
            x=x_labels,
            y=y_line,
            mode=line_mode,
            line=dict(color=cor_linha, width=3.0 if dark else 2.5),
            marker=dict(
                color=marker_colors_line,
                size=marker_sizes,
                symbol=marker_symbols,
                line=dict(width=1.5 if any(eh_prelim) else 0, color=cor_linha),
            ),
            text=txt_line if mostrar_rotulos else None,
            textposition=layout_rot["textpositions"] if mostrar_rotulos else None,
            cliponaxis=False if mostrar_rotulos else None,
            textfont=dict(color=cor_label, size=10),
            hovertext=[
                (
                    f"{fmt_pct_dre(v, casas=1)}"
                    if eh_pct
                    else f"{fmt_moeda_tesouraria(v)}"
                )
                + (" · Preliminar PDF (R$ mil)" if p else "")
                for v, p in zip(y_line, eh_prelim)
            ],
            hovertemplate=f"{titulo_linha}: %{{hovertext}}<extra></extra>",
            yaxis="y2",
        )
    )

    # Ajustar título/range ANTES e aplicar margin/eixos APÓS aplicar_tema_plotly
    tem_prelim = any(eh_prelim)
    sub_prelim = " · *Preliminar PDF (R$ mil)" if tem_prelim else ""
    fig.update_layout(
        title=dict(
            text=f"Evolução Mensal ({visao}) — Receita Líquida vs {titulo_linha}{sub_prelim}",
            font=dict(color=MINT if dark else FOREST, size=16),
        ),
        height=336,
        barmode="group",
    )
    aplicar_tema_plotly(fig)

    # Mantém hovertemplate limpo em PT-BR com marcador de preliminar
    for tr in fig.data:
        if tr.name == "Receita Líquida":
            tr.update(hovertemplate="Receita Líquida: %{hovertext}<extra></extra>")
        else:
            tr.update(hovertemplate=f"{titulo_linha}: %{{hovertext}}<extra></extra>")

    fig.update_layout(
        margin=dict(t=58, b=76, l=54, r=56),
        legend=dict(orientation="h", yanchor="top", y=-0.16, x=0, xanchor="left"),
        yaxis=dict(
            title="",
            range=layout_rot["y_bar_range"],
            showgrid=True,
        ),
        yaxis2=dict(
            title="",
            overlaying="y",
            side="right",
            range=layout_rot["y_line_range"],
            showgrid=False,
            ticksuffix="%" if eh_pct else "",
            zeroline=True,
            zerolinecolor=DELTA_NEG_DARK if dark else BORDER,
        ),
    )
    return fig


def construir_fig_cmv_vs_csp(meses_cruz: List[Dict[str, Any]]) -> go.Figure:
    """Compara CMV FCerta (padrão) vs CSP – Estoque (contábil, informativo) + média móvel 3m."""
    dark = _theme_type() == "dark"
    cor_fc = MINT if dark else FOREST
    cor_csp = ACCENT if dark else MINT
    cor_m3 = CHART_LINE_DARK if dark else ACCENT
    cor_label = CHART_LABEL_DARK if dark else CHART_LABEL_LIGHT

    x_labels = [
        _fmt_mes_curto_ym(str(m.get("ano_mes") or ""), str(m.get("fonte_tipo") or "XLSX"))
        for m in meses_cruz
    ]
    cmv_fc = [m.get("cmv_fcerta") for m in meses_cruz]
    csp_est = [m.get("csp_estoque_contabil") for m in meses_cruz]
    csp_m3 = [m.get("csp_estoque_media_3m") for m in meses_cruz]
    mostrar_rotulos = len(meses_cruz) <= MAX_MESES_ROTULOS_ESTATICOS

    fc_hover = [fmt_moeda_tesouraria(v) for v in cmv_fc]
    csp_hover = [fmt_moeda_tesouraria(v) for v in csp_est]
    m3_hover = [fmt_moeda_tesouraria(v) for v in csp_m3]

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="CMV FCerta (Padrão)",
            x=x_labels,
            y=cmv_fc,
            marker=dict(color=cor_fc, line=dict(width=0)),
            text=[fmt_moeda_compacta(v) if v is not None else "" for v in cmv_fc] if mostrar_rotulos else None,
            textposition="outside" if mostrar_rotulos else None,
            cliponaxis=False if mostrar_rotulos else None,
            textfont=dict(color=cor_label, size=10),
            hovertext=fc_hover,
            hovertemplate="CMV FCerta: %{hovertext}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            name="CSP – Estoque (Info)",
            x=x_labels,
            y=csp_est,
            marker=dict(color=cor_csp, line=dict(width=0)),
            text=[fmt_moeda_compacta(v) if v is not None else "" for v in csp_est] if mostrar_rotulos else None,
            textposition="outside" if mostrar_rotulos else None,
            cliponaxis=False if mostrar_rotulos else None,
            textfont=dict(color=cor_label, size=10),
            hovertext=csp_hover,
            hovertemplate="CSP – Estoque: %{hovertext}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            name="CSP Média Móvel 3m",
            x=x_labels,
            y=csp_m3,
            mode="lines+markers",
            line=dict(color=cor_m3, width=3.0 if dark else 2.5, dash="dash"),
            marker=dict(color=cor_m3, size=9 if dark else 8),
            hovertext=m3_hover,
            hovertemplate="CSP Média 3m: %{hovertext}<extra></extra>",
        )
    )

    fig.update_layout(
        title=dict(
            text="CMV FCerta (Padrão) vs CSP – Estoque Contábil (Informativo)",
            font=dict(color=MINT if dark else FOREST, size=16),
        ),
        height=304,
        barmode="group",
    )
    aplicar_tema_plotly(fig)
    for tr in fig.data:
        if tr.name == "CMV FCerta (Padrão)":
            tr.update(hovertemplate="CMV FCerta: %{hovertext}<extra></extra>")
        elif tr.name == "CSP – Estoque (Info)":
            tr.update(hovertemplate="CSP – Estoque: %{hovertext}<extra></extra>")
        else:
            tr.update(hovertemplate="CSP Média 3m: %{hovertext}<extra></extra>")
    vals_y = [float(v) for v in (cmv_fc + csp_est + csp_m3) if v is not None]
    y_max = max(vals_y) if vals_y else 1.0
    fig.update_layout(
        margin=dict(t=52, b=72, l=50, r=24),
        legend=dict(orientation="h", yanchor="top", y=-0.18, x=0, xanchor="left"),
        yaxis=dict(range=[0, y_max * 1.26 if y_max > 0 else 1.0]),
        font=dict(color=cor_label),
    )
    return fig


def construir_tabela_dre_html(
    linhas: List[Dict[str, Any]],
    *,
    modo_nivel: str = "Sintética",
    busca: str = "",
) -> str:
    """Gera tabela HTML hierárquica e escapada seguindo LIGHT-PLANILHA.md §7."""
    if not linhas:
        return '<div class="ef-dre-audit-sub">Nenhuma linha encontrada para os filtros selecionados.</div>'

    max_lvl = 2 if modo_nivel == "Sintética" else 3
    q = _norm_busca(busca)

    visiveis: List[Dict[str, Any]] = []
    if q:
        matches_indices = set()
        for i, ln in enumerate(linhas):
            alvo = f"{ln.get('codigo_conta') or ''} {ln.get('descricao') or ''}"
            if q in _norm_busca(alvo):
                matches_indices.add(i)
                # Inclui cabeçalho de grupo/subgrupo correspondente
                grp = ln.get("grupo")
                sub = ln.get("subgrupo")
                for j in range(i - 1, -1, -1):
                    cand = linhas[j]
                    if cand.get("tipo_linha") == "SUBGRUPO" and cand.get("grupo") == grp and cand.get("subgrupo") == sub:
                        matches_indices.add(j)
                    if cand.get("tipo_linha") in ("SUBTOTAL", "TOTAL") and cand.get("grupo") == grp:
                        matches_indices.add(j)
                        break
        visiveis = [ln for i, ln in enumerate(linhas) if i in matches_indices]
    else:
        visiveis = [ln for ln in linhas if int(ln.get("nivel") or 0) <= max_lvl]

    if not visiveis:
        return '<div class="ef-dre-audit-sub">Nenhuma conta corresponde à busca informada.</div>'

    rows_html: List[str] = []
    for ln in visiveis:
        lvl = max(0, min(3, int(ln.get("nivel") or 0)))
        cod = str(ln.get("codigo_conta") or "").strip()
        desc = str(ln.get("descricao") or "").strip()
        cod_html = f'<span class="ef-dre-cod">{html.escape(cod)}</span>' if cod else ""

        reg_key = str(ln.get("regime") or "NAO_INFORMADO").upper()
        reg_lbl, reg_cls = _REGIME_LABELS.get(reg_key, ("—", ""))
        reg_html = f'<span class="ef-dre-reg-pill {reg_cls}">{html.escape(reg_lbl)}</span>'

        valor = ln.get("valor")
        val_txt = fmt_moeda_tesouraria(valor)
        val_cls = "num"
        if valor is not None and float(valor) < -1e-9:
            val_cls += " ef-dre-neg"

        av_rl = ln.get("av_rl_pct")
        av_txt = fmt_pct_dre(av_rl, com_sinal=False, casas=1)

        ah_mom = ln.get("ah_mom_pct")
        mom_cls = "num"
        if ah_mom is not None:
            mom_cls += " ef-dre-pos" if float(ah_mom) > 0 else (" ef-dre-neg" if float(ah_mom) < 0 else "")
        mom_txt = fmt_pct_dre(ah_mom, com_sinal=True, casas=1)

        ah_yoy = ln.get("ah_yoy_pct")
        yoy_cls = "num"
        if ah_yoy is not None:
            yoy_cls += " ef-dre-pos" if float(ah_yoy) > 0 else (" ef-dre-neg" if float(ah_yoy) < 0 else "")
        yoy_txt = fmt_pct_dre(ah_yoy, com_sinal=True, casas=1)

        rows_html.append(
            f'<tr class="lvl-{lvl}">'
            f'<td>{cod_html}{html.escape(desc)}</td>'
            f'<td style="text-align:center;">{reg_html}</td>'
            f'<td class="{val_cls}">{html.escape(val_txt)}</td>'
            f'<td class="num">{html.escape(av_txt)}</td>'
            f'<td class="{mom_cls}">{html.escape(mom_txt)}</td>'
            f'<td class="{yoy_cls}">{html.escape(yoy_txt)}</td>'
            f'</tr>'
        )

    return (
        '<div class="ef-dre-table-wrap">'
        '<table class="ef-dre-table">'
        '<thead><tr>'
        '<th class="col-left">Conta</th>'
        '<th style="text-align:center;">Regime</th>'
        '<th>Valor (R$)</th>'
        '<th>% AV (RL)</th>'
        '<th>% AH MoM</th>'
        '<th>% AH YoY</th>'
        '</tr></thead>'
        f'<tbody>{"".join(rows_html)}</tbody>'
        '</table></div>'
    )


def _render_subaba_demonstrativo(
    *,
    visao: str,
    modo_recorte: str,
    ano_sel: int,
    mes_ativo: str,
    meses_do_ano: List[Dict[str, Any]],
    carregar_arvore_fn: Callable[..., Dict[str, Any]],
) -> None:
    c_mes, c_niv, c_reg, c_busca = st.columns([1.4, 1.3, 1.3, 2.2], gap="small")
    ano_mes_det = mes_ativo
    with c_mes:
        if modo_recorte == "Acumulado (YTD)" and meses_do_ano:
            opcoes_ym = [str(m["ano_mes"]) for m in reversed(meses_do_ano)]
            labels_ym = {
                str(m["ano_mes"]): _fmt_mes_ano_label(str(m["ano_mes"]), str(m.get("fonte_tipo") or "XLSX"))
                for m in meses_do_ano
            }
            ano_mes_det = st.selectbox(
                "Mês detalhado",
                options=opcoes_ym,
                format_func=lambda x: labels_ym.get(x, x),
                key="dre_det_mes_ytd",
            )
        else:
            st.caption(f"Referência: **{_fmt_mes_ano_label(mes_ativo)}**")
    with c_niv:
        modo_nivel = st.selectbox(
            "Nível",
            options=["Sintética", "Completa"],
            key="dre_det_nivel",
        )
    with c_reg:
        regime_lbl = st.selectbox(
            "Regime",
            options=["Todos", "Competência", "Caixa"],
            key="dre_det_regime",
        )
    with c_busca:
        busca = st.text_input(
            "Buscar código ou conta",
            value="",
            placeholder="Ex.: 4.03.04.009 ou Salários",
            key="dre_det_busca",
        )

    mapa_reg = {"Todos": None, "Competência": "COMPETENCIA", "Caixa": "CAIXA"}
    arvore = carregar_arvore_fn(
        ano_mes=ano_mes_det,
        visao=visao,
        filtro_regime=mapa_reg.get(regime_lbl),
    )
    if modo_recorte == "Acumulado (YTD)":
        st.caption(
            esc_md(
                f"Detalhamento analítico exibindo o mês {_fmt_mes_ano_label(ano_mes_det, str(arvore.get('fonte_tipo') or 'XLSX'))} "
                f"do ano {ano_sel} (preservando comparativos MoM e YoY)."
            )
        )
    if arvore.get("fonte_tipo") == "PDF_PRELIMINAR":
        st.markdown(
            '<span class="ef-dre-badge-prelim">Preliminar · PDF (R$ mil) — abertura resumida (sem códigos analíticos)</span>',
            unsafe_allow_html=True,
        )

    tbl_html = construir_tabela_dre_html(
        arvore.get("linhas") or [],
        modo_nivel=modo_nivel,
        busca=busca,
    )
    st.markdown(tbl_html, unsafe_allow_html=True)
    st.caption(
        esc_md(
            "Legenda: % AV calculada sobre a Receita Líquida (RL). "
            "Selo de regime reflete a classificação original da contabilidade (Competência / Caixa / Misto)."
        )
    )


def _render_bloco_conciliacao_detalhe(conc: Dict[str, Any], titulo: str) -> None:
    residual = float(conc.get("residual") or 0.0)
    ok_res = abs(residual) <= TOLERANCIA_XLSX
    badge_cls = "ef-dre-badge-ok" if ok_res else "ef-dre-badge-err"
    badge_txt = f"Residual: {fmt_moeda_tesouraria(residual)}"

    st.markdown(
        f"<div class='ef-dre-audit-banner {'is-err' if not ok_res else ''}'>"
        f"<div class='ef-dre-audit-title'>{html.escape(titulo)}"
        f"<span class='{badge_cls}'>{html.escape(badge_txt)}</span></div>"
        f"<div class='ef-dre-audit-sub'>Meses incluídos: "
        f"{html.escape(', '.join(conc.get('meses_incluidos') or []))}</div>"
        f"</div>",
        unsafe_allow_html=True,
    )

    k1, k2, k3 = st.columns(3, gap="small")
    with k1:
        kpi_card(
            "Resultado Oficial",
            fmt_moeda_tesouraria(conc.get("resultado_oficial")),
            subtitle=f"EBITDA: {fmt_moeda_tesouraria(conc.get('ebitda_oficial'))}",
            delta_dir="flat",
        )
    with k2:
        kpi_card(
            "Diferença (Gerencial − Oficial)",
            fmt_moeda_tesouraria(conc.get("diferenca_total")),
            subtitle=f"Soma ajustes: {fmt_moeda_tesouraria(conc.get('soma_composicao'))}",
            delta_dir=_delta_dir_num(conc.get("diferenca_total")),
        )
    with k3:
        kpi_card(
            "Resultado Gerencial",
            fmt_moeda_tesouraria(conc.get("resultado_gerencial")),
            subtitle=f"EBITDA: {fmt_moeda_tesouraria(conc.get('ebitda_gerencial'))}",
            delta_dir="flat",
        )

    linhas_ponte: List[Dict[str, str]] = [
        {
            "Código": "—",
            "Item da Ponte": "Resultado Líquido — OFICIAL (aba DRE)",
            "Valor (R$)": fmt_moeda_tesouraria(conc.get("resultado_oficial")),
        }
    ]
    for it in conc.get("itens_composicao") or []:
        # Sinal da diferença mostrado na direção Oficial -> Gerencial (inverte sinal do item de conciliação)
        v_raw = float(it.get("valor") or 0.0)
        linhas_ponte.append(
            {
                "Código": str(it.get("codigo_conta") or "—"),
                "Item da Ponte": f"Ajuste: {it.get('descricao') or '—'}",
                "Valor (R$)": fmt_moeda_tesouraria(-v_raw),
            }
        )
    linhas_ponte.append(
        {
            "Código": "—",
            "Item da Ponte": "Resultado Líquido — GERENCIAL",
            "Valor (R$)": fmt_moeda_tesouraria(conc.get("resultado_gerencial")),
        }
    )
    linhas_ponte.append(
        {
            "Código": "—",
            "Item da Ponte": "Residual de Conciliação",
            "Valor (R$)": fmt_moeda_tesouraria(residual),
        }
    )
    st.dataframe(pd.DataFrame(linhas_ponte), width="stretch", hide_index=True)


def _render_subaba_conciliacao(
    *,
    modo_recorte: str,
    ano_sel: int,
    mes_ativo: str,
    carregar_conciliacao_fn: Callable[..., Dict[str, Any]],
) -> None:
    periodo_alvo = str(ano_sel) if modo_recorte == "Acumulado (YTD)" else mes_ativo
    conc = carregar_conciliacao_fn(periodo=periodo_alvo)

    if conc.get("disponivel_oficial"):
        titulo = (
            f"Ponte Oficial ↔ Gerencial — YTD {ano_sel}"
            if modo_recorte == "Acumulado (YTD)"
            else f"Ponte Oficial ↔ Gerencial — {_fmt_mes_ano_label(mes_ativo)}"
        )
        _render_bloco_conciliacao_detalhe(conc, titulo)
        return

    # Ex.: 2026-09 (PDF_PRELIMINAR) existe somente na visão GERENCIAL
    st.info(
        esc_md(
            f"O período {_fmt_mes_ano_label(mes_ativo)} é preliminar (PDF gerencial em R$ mil) e não possui "
            f"balancete/aba OFICIAL correspondente. Exibindo abaixo a conciliação fechada do ano {ano_sel}."
        )
    )
    conc_ytd = carregar_conciliacao_fn(periodo=str(ano_sel))
    if conc_ytd.get("disponivel_oficial"):
        _render_bloco_conciliacao_detalhe(conc_ytd, f"Ponte Oficial ↔ Gerencial — Fechado YTD {ano_sel}")
    else:
        st.caption(esc_md("Sem dados oficiais disponíveis para conciliação neste ano."))


def _render_subaba_auditoria(
    *,
    visao: str,
    ano_sel: int,
    carregar_cruzamento_fn: Callable[..., Dict[str, Any]],
) -> None:
    cruz = carregar_cruzamento_fn(visao=visao, ano=ano_sel)
    meses = cruz.get("meses") or []
    res_aud = cruz.get("resumo_auditoria") or {}

    if not meses:
        st.info(esc_md("Sem dados de cruzamento disponíveis para o ano selecionado."))
        return

    # --- Bloco 1: Trava de Auditoria Taxa de Antecipação (4.03.04.009 x JUROS_ANTECIPACAO) ---
    n_ok = int(res_aud.get("antecipacao_ok") or 0)
    n_div = int(res_aud.get("antecipacao_divergencias") or 0)
    n_pre = int(res_aud.get("antecipacao_preliminares") or 0)
    divergentes = [m for m in meses if m.get("status_auditoria_antecipacao") == "DIVERGENCIA"]

    banner_cls = "is-err" if n_div > 0 else ("is-prelim" if n_pre > 0 and n_ok == 0 else "")
    det_div_html = ""
    if divergentes:
        partes_div = [
            f"<strong>{html.escape(str(d['ano_mes']))}</strong> "
            f"({html.escape(fmt_moeda_tesouraria(d.get('delta_antecipacao')))}: "
            f"DRE {html.escape(fmt_moeda_tesouraria(d.get('taxa_antecipacao_dre')))} "
            f"vs CA {html.escape(fmt_moeda_tesouraria(d.get('juros_antecipacao_caixa')))})"
            for d in divergentes
        ]
        det_div_html = f"<div class='ef-dre-audit-sub' style='margin-top:4px;'>Divergência(s) detectada(s): {' · '.join(partes_div)}</div>"

    st.markdown(
        f"<div class='ef-dre-audit-banner {banner_cls}'>"
        f"<div class='ef-dre-audit-title'>"
        f"Trava de Auditoria — Taxa de Antecipação (4.03.04.009 × JUROS_ANTECIPACAO)"
        f"<span class='ef-dre-badge-ok'>{n_ok} OK</span>"
        f"<span class='ef-dre-badge-err'>{n_div} DIVERGENCIA</span>"
        f"<span class='ef-dre-badge-prelim'>{n_pre} PRELIMINAR</span>"
        f"</div>"
        f"<div class='ef-dre-audit-sub'>Tolerância rígida de R$ 0,05 nos meses XLSX.</div>"
        f"{det_div_html}"
        f"</div>",
        unsafe_allow_html=True,
    )

    df_ant = pd.DataFrame(
        [
            {
                "Mês": _fmt_mes_ano_label(str(m["ano_mes"]), str(m.get("fonte_tipo") or "XLSX")),
                "DRE 4.03.04.009": fmt_moeda_tesouraria(m.get("taxa_antecipacao_dre")),
                "Conta Azul JUROS_ANTECIPACAO": fmt_moeda_tesouraria(m.get("juros_antecipacao_caixa")),
                "Diferença (DRE − CA)": fmt_moeda_tesouraria(m.get("delta_antecipacao")),
                "Status": str(m.get("status_auditoria_antecipacao") or "SEM_DADO"),
            }
            for m in meses
        ]
    )
    st.dataframe(df_ant, width="stretch", hide_index=True)

    # --- Bloco 2: CMV FCerta (padrão) vs CSP – Estoque (informativo) ---
    st.markdown('<div class="ef-dre-section-kicker">Bloco 2 · Custo de Mercadorias e Insumos</div>', unsafe_allow_html=True)
    st.caption(
        esc_md(
            "Padrão operacional e gerencial: **CMV FCerta** (`alerta_cmv_bloqueante = False`). "
            "CSP – Estoque (contábil) é exibido apenas como comparativo informativo (mensal, média móvel 3m e YTD)."
        )
    )
    with ef_card():
        fig_cmv = construir_fig_cmv_vs_csp(meses)
        st.plotly_chart(fig_cmv, width="stretch", config={"displayModeBar": False})

    df_cmv = pd.DataFrame(
        [
            {
                "Mês": _fmt_mes_ano_label(str(m["ano_mes"]), str(m.get("fonte_tipo") or "XLSX")),
                "CMV FCerta (Padrão)": fmt_moeda_tesouraria(m.get("cmv_fcerta")),
                "CSP – Estoque (Info)": fmt_moeda_tesouraria(m.get("csp_estoque_contabil")),
                "Δ Mensal (CSP − FCerta)": fmt_moeda_tesouraria(m.get("delta_cmv_mensal")),
                "CMV FCerta Média 3m": fmt_moeda_tesouraria(m.get("cmv_fcerta_media_3m")),
                "CSP Média 3m": fmt_moeda_tesouraria(m.get("csp_estoque_media_3m")),
                "CMV FCerta YTD": fmt_moeda_tesouraria(m.get("cmv_fcerta_ytd")),
                "CSP YTD": fmt_moeda_tesouraria(m.get("csp_estoque_ytd")),
            }
            for m in meses
        ]
    )
    st.dataframe(df_cmv, width="stretch", hide_index=True)

    # --- Bloco 3: Pessoal Contábil (2 visões) vs Critério 1A (Caixa) ---
    st.markdown('<div class="ef-dre-section-kicker">Bloco 3 · Pessoal Contábil vs Critério 1A (Caixa)</div>', unsafe_allow_html=True)
    ytd_ano = (cruz.get("ytd_por_ano") or {}).get(str(ano_sel)) or {}
    if ytd_ano:
        p1, p2, p3 = st.columns(3, gap="small")
        with p1:
            kpi_card(
                f"Folha+Enc.+Prov. ({ano_sel})",
                fmt_moeda_tesouraria(ytd_ano.get("pessoal_folha_encargos_provisoes")),
                subtitle="Acumulado XLSX (exclui benefícios/PJ)",
                delta_dir="flat",
            )
        with p2:
            kpi_card(
                f"Total Gente Contábil ({ano_sel})",
                fmt_moeda_tesouraria(ytd_ano.get("pessoal_total_gente")),
                subtitle="CSP Pessoal + Despesas Pessoal",
                delta_dir="flat",
            )
        with p3:
            kpi_card(
                f"Critério 1A Caixa ({ano_sel})",
                fmt_moeda_tesouraria(ytd_ano.get("pessoal_criterio_1a_caixa")),
                subtitle="DESPESAS_PESSOAL + ENCARGOS_PESSOAL",
                delta_dir="flat",
            )

    df_pess = pd.DataFrame(
        [
            {
                "Mês": _fmt_mes_ano_label(str(m["ano_mes"]), str(m.get("fonte_tipo") or "XLSX")),
                "Folha+Enc.+Prov.": fmt_moeda_tesouraria(m.get("pessoal_folha_encargos_provisoes")),
                "Total Gente (DRE)": fmt_moeda_tesouraria(m.get("pessoal_total_gente")),
                "Critério 1A (Caixa)": fmt_moeda_tesouraria(m.get("pessoal_criterio_1a_caixa")),
                "Δ Folha vs 1A": fmt_moeda_tesouraria(m.get("delta_pessoal_folha_vs_1a")),
                "Δ Total Gente vs 1A": fmt_moeda_tesouraria(m.get("delta_pessoal_total_vs_1a")),
            }
            for m in meses
        ]
    )
    st.dataframe(df_pess, width="stretch", hide_index=True)

    # --- Bloco 4: ROB x Faturamento FCerta e EBITDA DRE x EBITDA Caixa ---
    st.markdown('<div class="ef-dre-section-kicker">Bloco 4 · Receita & EBITDA (Contabilidade × Operação × Caixa)</div>', unsafe_allow_html=True)
    df_rec_eb = pd.DataFrame(
        [
            {
                "Mês": _fmt_mes_ano_label(str(m["ano_mes"]), str(m.get("fonte_tipo") or "XLSX")),
                "Fonte": "Preliminar PDF" if m.get("fonte_tipo") == "PDF_PRELIMINAR" else "XLSX",
                "ROB DRE": fmt_moeda_tesouraria(m.get("rob_dre")),
                "Faturamento FCerta": fmt_moeda_tesouraria(m.get("faturamento_fcerta")),
                "Δ ROB": fmt_moeda_tesouraria(m.get("delta_rob_fcerta")),
                "EBITDA DRE": fmt_moeda_tesouraria(m.get("ebitda_dre")),
                "EBITDA Caixa": fmt_moeda_tesouraria(m.get("ebitda_caixa")),
                "Δ EBITDA": fmt_moeda_tesouraria(m.get("delta_ebitda_dre_vs_caixa")),
            }
            for m in meses
        ]
    )
    st.dataframe(df_rec_eb, width="stretch", hide_index=True)


def render_dre(
    resumo_gerencial: Optional[Dict[str, Any]],
    resumo_oficial: Optional[Dict[str, Any]],
    carregar_arvore_fn: Callable[..., Dict[str, Any]],
    carregar_conciliacao_fn: Callable[..., Dict[str, Any]],
    carregar_cruzamento_fn: Callable[..., Dict[str, Any]],
    *,
    erro_carga: str = "",
    serie_balanco_df: Optional[pd.DataFrame] = None,
    carregar_contas_balanco_fn: Optional[Callable[..., pd.DataFrame]] = None,
) -> None:
    """Renderiza a aba completa Contabilidade (DRE) com fallback gracioso para base vazia."""
    if erro_carga:
        st.error(esc_md(f"Falha ao carregar dados de Contabilidade (DRE): {erro_carga}"))
        return

    meses_g = (resumo_gerencial or {}).get("meses") or []
    meses_o = (resumo_oficial or {}).get("meses") or []
    if not meses_g and not meses_o:
        st.markdown(
            "<div class='ef-dre-header-wrap'>"
            "<span class='ef-dre-title'>Contabilidade (DRE)</span>"
            "<span class='ef-dre-ctx-pill'>Sem base carregada</span>"
            "</div>",
            unsafe_allow_html=True,
        )
        st.info(
            esc_md(
                "As tabelas contábeis (`dre_contabil_*`) ainda não possuem registros neste ambiente. "
                "Execute `python -m src.dre_contabil_sync` localmente e sincronize o snapshot JSON para habilitar a aba."
            )
        )
        return

    # --- A. Barra superior compacta (1 linha) ---
    opcoes_visao = []
    if meses_g:
        opcoes_visao.append("GERENCIAL")
    if meses_o:
        opcoes_visao.append("OFICIAL")
    idx_visao_default = opcoes_visao.index(DEFAULT_DRE_VISAO) if DEFAULT_DRE_VISAO in opcoes_visao else 0

    c_hdr, c_vis, c_rec, c_per = st.columns([3.4, 1.35, 1.35, 1.6], gap="small")
    with c_vis:
        visao = st.selectbox(
            "Visão",
            options=opcoes_visao,
            index=idx_visao_default,
            key="dre_visao",
        )
    resumo_ativo = (resumo_gerencial if visao == "GERENCIAL" else resumo_oficial) or {}
    meses_ativos = resumo_ativo.get("meses") or []
    ytd_por_ano = resumo_ativo.get("ytd_por_ano") or {}

    with c_rec:
        modo_recorte = st.selectbox(
            "Recorte",
            options=["Mês", "Acumulado (YTD)"],
            index=0,
            key="dre_recorte",
        )

    anos_disp = sorted({int(str(m["ano_mes"])[:4]) for m in meses_ativos}, reverse=True)
    if modo_recorte == "Acumulado (YTD)":
        with c_per:
            ano_sel = int(
                st.selectbox(
                    "Ano",
                    options=anos_disp,
                    index=0,
                    key="dre_ano_sel",
                )
            )
        meses_do_ano = [m for m in meses_ativos if str(m["ano_mes"]).startswith(f"{ano_sel:04d}-")]
        mes_ativo = str(meses_do_ano[-1]["ano_mes"]) if meses_do_ano else ""
        bloco_kpi = ytd_por_ano.get(str(ano_sel)) or {}
        eh_prelim = bool(bloco_kpi.get("tem_preliminar"))
        periodo_ctx = f"YTD {ano_sel}"
        fonte_ctx = "XLSX + PDF*" if eh_prelim else "XLSX"
    else:
        opcoes_mes = [str(m["ano_mes"]) for m in reversed(meses_ativos)]
        labels_mes = {
            str(m["ano_mes"]): _fmt_mes_ano_label(str(m["ano_mes"]), str(m.get("fonte_tipo") or "XLSX"))
            for m in meses_ativos
        }
        with c_per:
            mes_ativo = str(
                st.selectbox(
                    "Período",
                    options=opcoes_mes,
                    index=0,
                    format_func=lambda x: labels_mes.get(x, x),
                    key="dre_mes_sel",
                )
            )
        ano_sel = int(mes_ativo[:4])
        meses_do_ano = [m for m in meses_ativos if str(m["ano_mes"]).startswith(f"{ano_sel:04d}-")]
        bloco_kpi = next((m for m in meses_ativos if str(m["ano_mes"]) == mes_ativo), {})
        eh_prelim = str(bloco_kpi.get("fonte_tipo") or "") == "PDF_PRELIMINAR"
        periodo_ctx = _fmt_mes_ano_label(mes_ativo)
        fonte_ctx = "PDF · R$ mil" if eh_prelim else "XLSX"

    badge_prelim_html = (
        '<span class="ef-dre-badge-prelim">Preliminar · PDF (R$ mil)</span>'
        if eh_prelim
        else ""
    )
    with c_hdr:
        ctx_txt = f"{visao} · {periodo_ctx} · {fonte_ctx}"
        st.markdown(
            f'<div class="ef-dre-header-wrap">'
            f'<span class="ef-dre-title">Contabilidade (DRE)</span>'
            f'<span class="ef-dre-ctx-pill">{html.escape(ctx_txt)}</span>'
            f'{badge_prelim_html}'
            f'</div>',
            unsafe_allow_html=True,
        )

    # --- B. Grid de 4 KPIs Executivos (1×4) ---
    rl_val = bloco_kpi.get("receita_liquida")
    rob_val = bloco_kpi.get("rob")
    mc_val = bloco_kpi.get("margem_contribuicao")
    lb_val = bloco_kpi.get("lucro_bruto")
    eb_val = bloco_kpi.get("ebitda")
    res_val = bloco_kpi.get("resultado_liquido")

    if modo_recorte == "Acumulado (YTD)":
        rl_delta = fmt_pct_dre(bloco_kpi.get("rl_yoy_pct"), com_sinal=True)
        rl_delta_txt = f"{rl_delta} YoY" if bloco_kpi.get("rl_yoy_pct") is not None else None
        rl_dir = _delta_dir_num(bloco_kpi.get("rl_yoy_pct"))
        eb_delta_txt = f"{fmt_pct_dre(bloco_kpi.get('ebitda_yoy_pct'), com_sinal=True)} YoY" if bloco_kpi.get("ebitda_yoy_pct") is not None else None
        eb_dir = _delta_dir_num(bloco_kpi.get("ebitda_yoy_pct"))
        res_delta_txt = None
        res_dir = "flat"
    else:
        rl_delta_txt = f"{fmt_pct_dre(bloco_kpi.get('rl_mom_pct'), com_sinal=True)} MoM" if bloco_kpi.get("rl_mom_pct") is not None else None
        rl_dir = _delta_dir_num(bloco_kpi.get("rl_mom_pct"))
        eb_delta_txt = f"{fmt_pct_dre(bloco_kpi.get('ebitda_mom_pct'), com_sinal=True)} MoM" if bloco_kpi.get("ebitda_mom_pct") is not None else None
        eb_dir = _delta_dir_num(bloco_kpi.get("ebitda_mom_pct"))
        res_delta_txt = f"{fmt_pct_dre(bloco_kpi.get('res_liq_mom_pct'), com_sinal=True)} MoM" if bloco_kpi.get("res_liq_mom_pct") is not None else None
        res_dir = _delta_dir_num(bloco_kpi.get("res_liq_mom_pct"))

    sub_rl = (
        f"ROB: {fmt_moeda_compacta(rob_val, com_prefixo=True)}"
        if rob_val is not None
        else "Preliminar · PDF (R$ mil)"
    )

    if visao == "GERENCIAL" and mc_val is not None:
        kpi2_label = "Margem de Contribuição"
        kpi2_val = mc_val
        kpi2_pct = (mc_val / rl_val * 100.0) if (rl_val and abs(float(rl_val)) > 1e-9) else None
    else:
        kpi2_label = "Lucro Bruto"
        kpi2_val = lb_val
        kpi2_pct = (lb_val / rl_val * 100.0) if (lb_val is not None and rl_val and abs(float(rl_val)) > 1e-9) else None

    k1, k2, k3, k4 = st.columns(4, gap="small")
    with k1:
        kpi_card(
            "Receita Líquida",
            fmt_moeda_tesouraria(rl_val),
            delta=rl_delta_txt,
            delta_dir=rl_dir,
            subtitle=sub_rl,
            tip="Receita operacional líquida de impostos sobre vendas na visão selecionada.",
        )
    with k2:
        kpi_card(
            kpi2_label,
            fmt_moeda_tesouraria(kpi2_val),
            subtitle=f"{fmt_pct_dre(kpi2_pct, casas=1)} da RL" if kpi2_pct is not None else None,
            delta_dir="flat",
            tip="Margem de Contribuição (visão Gerencial Fixo/Variável) ou Lucro Bruto após materiais.",
        )
    with k3:
        kpi_card(
            "EBITDA",
            fmt_moeda_tesouraria(eb_val),
            delta=eb_delta_txt,
            delta_dir=eb_dir,
            subtitle=f"{fmt_pct_dre(bloco_kpi.get('margem_ebitda_pct'), casas=1)} da RL",
            tip="Resultado operacional antes de financeiro, depreciação e IRPJ/CSLL.",
        )
    with k4:
        kpi_card(
            "Resultado Líquido",
            fmt_moeda_tesouraria(res_val),
            delta=res_delta_txt,
            delta_dir=res_dir,
            subtitle=f"{fmt_pct_dre(bloco_kpi.get('margem_liquida_pct'), casas=1)} da RL",
            tip="Resultado final do período após resultado financeiro, depreciação e impostos sobre lucro.",
        )

    # --- C. Gráfico de Evolução Mensal ---
    with ef_card():
        g_hdr, g_jan, g_lin = st.columns([3.0, 1.5, 1.5], gap="small")
        with g_hdr:
            st.markdown('<div class="ef-dre-card-title">Evolução Mensal</div>', unsafe_allow_html=True)
        with g_jan:
            janela = st.selectbox(
                "Janela",
                options=list(JANELAS_EVOLUCAO_DRE),
                index=0,
                label_visibility="collapsed",
                key="dre_evol_janela",
            )
        with g_lin:
            metrica_linha = st.selectbox(
                "Linha",
                options=list(METRICAS_LINHA_DRE),
                index=0,
                label_visibility="collapsed",
                key="dre_evol_metrica",
            )
        serie_plot = filtrar_serie_janela(meses_ativos, janela=janela, ano_sel=ano_sel)
        if serie_plot:
            fig_evol = construir_fig_evolucao_dre(
                serie_plot,
                visao=visao,
                metrica_linha=metrica_linha,
            )
            st.plotly_chart(fig_evol, width="stretch", config={"displayModeBar": False})
        else:
            st.caption("Sem dados suficientes para a janela selecionada.")

    # --- D. 4 Sub-abas internas persistidas em session_state (evita reset no rerun) ---
    ultima_subtab = str(st.session_state.get("_dre_subtab_ultima") or SUBTABS_DRE[0])
    if ultima_subtab not in SUBTABS_DRE:
        ultima_subtab = SUBTABS_DRE[0]
    with st.container(key="ef_dre_subtabs"):
        if hasattr(st, "segmented_control"):
            subtab_raw = st.segmented_control(
                "Sub-aba Contabilidade",
                options=list(SUBTABS_DRE),
                default=ultima_subtab,
                label_visibility="collapsed",
                key="dre_subtab_ativa",
            )
            subtab_ativa = str(subtab_raw) if subtab_raw in SUBTABS_DRE else ultima_subtab
        elif hasattr(st, "radio"):
            subtab_raw = st.radio(
                "Sub-aba Contabilidade",
                options=list(SUBTABS_DRE),
                index=SUBTABS_DRE.index(ultima_subtab),
                horizontal=True,
                label_visibility="collapsed",
                key="dre_subtab_ativa",
            )
            subtab_ativa = str(subtab_raw) if subtab_raw in SUBTABS_DRE else ultima_subtab
        else:
            subtab_ativa = ultima_subtab
    st.session_state["_dre_subtab_ultima"] = subtab_ativa

    if subtab_ativa == SUBTABS_DRE[0]:
        _render_subaba_demonstrativo(
            visao=visao,
            modo_recorte=modo_recorte,
            ano_sel=ano_sel,
            mes_ativo=mes_ativo,
            meses_do_ano=meses_do_ano,
            carregar_arvore_fn=carregar_arvore_fn,
        )
    elif subtab_ativa == SUBTABS_DRE[1]:
        _render_subaba_conciliacao(
            modo_recorte=modo_recorte,
            ano_sel=ano_sel,
            mes_ativo=mes_ativo,
            carregar_conciliacao_fn=carregar_conciliacao_fn,
        )
    elif subtab_ativa == SUBTABS_DRE[2]:
        _render_subaba_auditoria(
            visao=visao,
            ano_sel=ano_sel,
            carregar_cruzamento_fn=carregar_cruzamento_fn,
        )
    else:
        render_balanco_patrimonial(
            serie_balanco_df,
            carregar_contas_balanco_fn,
        )
