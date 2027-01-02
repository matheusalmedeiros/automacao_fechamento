"""Sub-aba: Balanço Patrimonial (integrada como 4ª aba em Contabilidade DRE) — Paleta 6 estrita."""
from __future__ import annotations

import html
import re
import unicodedata
from typing import Any, Callable, Dict, List, Optional, Tuple

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.balancete_patrimonial import (
    MAPA_CONTAS_PATRIMONIAIS,
    TOLERANCIA_EQUACAO,
    detectar_lacunas_competencias,
)
from ui.components import ef_card, esc_md
from ui.export_excel import download_excel_button
from ui.pages.tesouraria import fmt_mes_curto, fmt_moeda_compacta, fmt_moeda_tesouraria
from ui.theme import (
    ACCENT,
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

LENTE_EVOLUCAO = "Evolução Patrimonial"
LENTE_LIQUIDEZ = "Liquidez & Giro"
LENTE_COMPOSICAO = "Composição do Balanço"
LENTES_BALANCO: Tuple[str, ...] = (
    LENTE_EVOLUCAO,
    LENTE_LIQUIDEZ,
    LENTE_COMPOSICAO,
)

_TIPS_LENTES_BALANCO: Dict[str, str] = {
    LENTE_EVOLUCAO: (
        "Mostra a trajetória mensal de Ativo Total, Passivo Exigível (PC + PNC) e Patrimônio Líquido Ajustado. "
        "Meses de lacuna ficam interrompidos (sem linha enganosa)."
    ),
    LENTE_LIQUIDEZ: (
        "Acompanha a capacidade de pagamento de curto prazo (Liquidez Corrente e Liquidez Seca) frente à linha "
        "de equilíbrio de 1,00×, com Imediata e CCL no hover."
    ),
    LENTE_COMPOSICAO: (
        "Compara em 100% onde os recursos estão alocados (Ativo) versus como a operação é financiada "
        "(Passivo Exigível + Patrimônio Líquido Ajustado) na competência selecionada."
    ),
}

_GRUPOS_FILTRO: Dict[str, Optional[str]] = {
    "Todos": None,
    "Ativo": "ATIVO",
    "Passivo": "PASSIVO",
    "PL": "PL",
    "Resultado": "RESULTADO",
}

_VISAO_SINTETICA = "Sintéticas N1–N3"
_VISAO_ANALITICA = "Todas as Contas / Analíticas"
_LIMITE_LINHAS_HTML_BALANCETE = 120


def _hex_to_rgba(hex_color: str, alpha: float) -> str:
    """Converte token #RRGGBB da Paleta 6 em rgba(...) sem hex literal."""
    h = str(hex_color).lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha:.2f})"


def _render_tip(texto: str, *, align: str = "center", down: bool = False) -> str:
    """Renderiza ícone '?' acessível com tooltip HTML escapado e proteção anti-corte."""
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


def _desativar_spikes_e_hover_unico(fig: go.Figure) -> None:
    """Regra global pós-aplicar_tema_plotly: hover individual limpo sem spikelines."""
    fig.update_layout(hovermode="closest")
    fig.update_xaxes(showspikes=False)
    fig.update_yaxes(showspikes=False)


def _norm_busca(texto: Any) -> str:
    s = unicodedata.normalize("NFKD", str(texto or "").strip())
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower()


def _fmt_comp_br(comp: str) -> str:
    c = str(comp or "")
    if re.match(r"^\d{4}-\d{2}$", c):
        return f"{c[5:7]}/{c[:4]}"
    return c


def _fmt_comp_curto(comp: str) -> str:
    c = str(comp or "")
    if re.match(r"^\d{4}-\d{2}$", c):
        return fmt_mes_curto(f"{c[5:7]}/{c[:4]}")
    return c


def _fmt_pct(valor: float | int | None, *, casas: int = 1, com_sinal: bool = False) -> str:
    if valor is None or pd.isna(valor):
        return "—"
    v = float(valor)
    neg = v < -1e-9
    txt = f"{abs(v):,.{casas}f}%".replace(",", "X").replace(".", ",").replace("X", ".")
    if neg:
        return f"-{txt}"
    if com_sinal and v > 1e-9:
        return f"+{txt}"
    return txt


def _fmt_pp(valor: float | int | None, *, casas: int = 1) -> str:
    if valor is None or pd.isna(valor):
        return "—"
    v = float(valor)
    neg = v < -1e-9
    txt = f"{abs(v):,.{casas}f} pp".replace(",", "X").replace(".", ",").replace("X", ".")
    if neg:
        return f"-{txt}"
    if v > 1e-9:
        return f"+{txt}"
    return txt


def _fmt_ratio(valor: float | int | None, *, casas: int = 2) -> str:
    if valor is None or pd.isna(valor):
        return "—"
    v = float(valor)
    neg = v < -1e-9
    txt = f"{abs(v):,.{casas}f}×".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"-{txt}" if neg else txt


def _delta_r_fmt(val: float) -> str:
    v = float(val)
    if v > 0.005:
        return f"+{fmt_moeda_tesouraria(v)}"
    return fmt_moeda_tesouraria(v)


def _float_seguro(val: Any) -> float:
    if val is None or pd.isna(val):
        return 0.0
    return float(val)


def _opt_float(val: Any) -> Optional[float]:
    if val is None or pd.isna(val):
        return None
    return float(val)


def _expandir_serie_com_lacunas(df_serie: pd.DataFrame) -> pd.DataFrame:
    """Insere linhas vazias (None/NaN) nas competências faltantes para não ligar lacunas."""
    if df_serie is None or df_serie.empty:
        return pd.DataFrame()
    df = df_serie.copy().sort_values("competencia").reset_index(drop=True)
    comps = [str(c) for c in df["competencia"].tolist() if re.match(r"^\d{4}-\d{2}$", str(c))]
    if len(comps) < 2:
        return df
    ano_i, mes_i = (int(x) for x in comps[0].split("-"))
    ano_f, mes_f = (int(x) for x in comps[-1].split("-"))
    eixo: List[str] = []
    ano, mes = ano_i, mes_i
    while (ano, mes) <= (ano_f, mes_f):
        eixo.append(f"{ano:04d}-{mes:02d}")
        mes += 1
        if mes > 12:
            mes = 1
            ano += 1
    df_eixo = pd.DataFrame({"competencia": eixo})
    return df_eixo.merge(df, on="competencia", how="left")


def _col_com_none(df: pd.DataFrame, col: str) -> List[Optional[float]]:
    if col not in df.columns:
        return [None] * len(df)
    return [None if (v is None or pd.isna(v)) else float(v) for v in df[col].tolist()]


def construir_fig_evolucao_patrimonial(
    df_serie: pd.DataFrame,
    *,
    competencia_sel: Optional[str] = None,
) -> go.Figure:
    """Série histórica mensal: Ativo Total, Passivo Exigível e PL Ajustado (lacunas = None)."""
    dark = _theme_type() == "dark"
    cor_ativo = MINT_BRIGHT if dark else FOREST
    cor_passivo = DELTA_NEG_DARK if dark else DANGER
    cor_pl = MINT if dark else ACCENT
    cor_vmark = MUTED_DARK if dark else MUTED
    cor_label = CHART_LABEL_DARK if dark else CHART_LABEL_LIGHT

    df_exp = _expandir_serie_com_lacunas(df_serie)
    xs = [_fmt_comp_curto(str(c)) for c in df_exp["competencia"].tolist()] if not df_exp.empty else []
    ativos = _col_com_none(df_exp, "ativo_total")
    passivos = _col_com_none(df_exp, "passivo_total")
    pls = _col_com_none(df_exp, "pl_ajustado")

    def _hv(nome: str, vals: List[Optional[float]]) -> List[str]:
        out: List[str] = []
        for comp, v in zip(df_exp["competencia"].tolist(), vals):
            if v is None:
                out.append(f"<b>{_fmt_comp_br(str(comp))}</b><br>{nome}: sem balancete")
            else:
                out.append(f"<b>{_fmt_comp_br(str(comp))}</b><br>{nome}: {fmt_moeda_tesouraria(v)}")
        return out

    fig = go.Figure()
    for nome, vals, cor in (
        ("Ativo Total", ativos, cor_ativo),
        ("Passivo Exigível (PC + PNC)", passivos, cor_passivo),
        ("PL Ajustado", pls, cor_pl),
    ):
        fig.add_trace(
            go.Scatter(
                name=nome,
                x=xs,
                y=vals,
                mode="lines+markers",
                connectgaps=False,
                line=dict(color=cor, width=2.4),
                marker=dict(color=cor, size=6),
                hovertext=_hv(nome, vals),
                hovertemplate="%{hovertext}<extra></extra>",
            )
        )

    fig.update_layout(height=360)
    aplicar_tema_plotly(fig)
    for tr in fig.data:
        tr.update(hovertemplate="%{hovertext}<extra></extra>")

    if competencia_sel and not df_exp.empty:
        lbl_sel = _fmt_comp_curto(competencia_sel)
        if lbl_sel in xs:
            idx = xs.index(lbl_sel)
            fig.add_shape(
                type="line",
                xref="x",
                yref="paper",
                x0=idx,
                x1=idx,
                y0=0.0,
                y1=1.0,
                line=dict(color=cor_vmark, width=1.4, dash="dash"),
            )
            fig.add_annotation(
                x=idx,
                y=1.02,
                xref="x",
                yref="paper",
                yanchor="bottom",
                xanchor="center",
                text=f"<b>{lbl_sel}</b>",
                showarrow=False,
                font=dict(color=cor_label, size=10),
            )

    fig.update_layout(
        margin=dict(t=36, b=72, l=72, r=18),
        legend=dict(orientation="h", yanchor="top", y=-0.18, x=0, xanchor="left"),
        yaxis=dict(title="", tickprefix="R$ ", showgrid=True),
        xaxis=dict(showgrid=False, tickangle=-35 if len(xs) > 14 else 0),
    )
    _desativar_spikes_e_hover_unico(fig)
    return fig


def construir_fig_liquidez_giro(
    df_serie: pd.DataFrame,
    *,
    competencia_sel: Optional[str] = None,
) -> go.Figure:
    """Evolução de Liquidez Corrente e Seca com linha de equilíbrio 1,00× e CCL no hover."""
    dark = _theme_type() == "dark"
    cor_lc = MINT if dark else FOREST
    cor_ls = DELTA_NEG_DARK if dark else ACCENT
    cor_ref = MUTED_DARK if dark else MUTED
    cor_label = CHART_LABEL_DARK if dark else CHART_LABEL_LIGHT

    df_exp = _expandir_serie_com_lacunas(df_serie)
    xs = [_fmt_comp_curto(str(c)) for c in df_exp["competencia"].tolist()] if not df_exp.empty else []
    lcs = _col_com_none(df_exp, "liquidez_corrente")
    lss = _col_com_none(df_exp, "liquidez_seca")
    lis = _col_com_none(df_exp, "liquidez_imediata")
    ccls = _col_com_none(df_exp, "ccl")

    hv_lc: List[str] = []
    hv_ls: List[str] = []
    for comp, lc, ls, li, ccl in zip(df_exp["competencia"].tolist(), lcs, lss, lis, ccls):
        lbl_c = _fmt_comp_br(str(comp))
        if lc is None:
            hv_lc.append(f"<b>{lbl_c}</b><br>Liquidez Corrente: sem balancete")
            hv_ls.append(f"<b>{lbl_c}</b><br>Liquidez Seca: sem balancete")
        else:
            extra = (
                f"<br>Liquidez Imediata: {_fmt_ratio(li)}"
                f"<br>CCL (AC − PC): {fmt_moeda_tesouraria(ccl)}"
            )
            hv_lc.append(f"<b>{lbl_c}</b><br>Liquidez Corrente: {_fmt_ratio(lc)}{extra}")
            hv_ls.append(f"<b>{lbl_c}</b><br>Liquidez Seca: {_fmt_ratio(ls)}{extra}")

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            name="Liquidez Corrente (AC/PC)",
            x=xs,
            y=lcs,
            mode="lines+markers",
            connectgaps=False,
            line=dict(color=cor_lc, width=2.4),
            marker=dict(color=cor_lc, size=6),
            hovertext=hv_lc,
            hovertemplate="%{hovertext}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            name="Liquidez Seca ((AC − Est.)/PC)",
            x=xs,
            y=lss,
            mode="lines+markers",
            connectgaps=False,
            line=dict(color=cor_ls, width=2.2),
            marker=dict(color=cor_ls, size=6),
            hovertext=hv_ls,
            hovertemplate="%{hovertext}<extra></extra>",
        )
    )

    fig.update_layout(height=360)
    aplicar_tema_plotly(fig)
    for tr in fig.data:
        tr.update(hovertemplate="%{hovertext}<extra></extra>")

    # Faixa suave de alerta abaixo de 1,00× + linha horizontal de equilíbrio de curto prazo
    fig.add_hrect(
        y0=0.0,
        y1=1.0,
        fillcolor=_hex_to_rgba(DANGER, 0.10 if dark else 0.06),
        line_width=0,
        layer="below",
    )
    fig.add_hline(y=1.0, line_dash="dash", line_color=cor_ref, line_width=1.4)
    fig.add_annotation(
        x=0.01,
        y=1.0,
        xref="paper",
        yref="y",
        xanchor="left",
        yanchor="bottom",
        text="Equilíbrio CP (1,00×)",
        showarrow=False,
        font=dict(color=cor_ref, size=10),
    )

    if competencia_sel and not df_exp.empty:
        lbl_sel = _fmt_comp_curto(competencia_sel)
        if lbl_sel in xs:
            idx = xs.index(lbl_sel)
            fig.add_shape(
                type="line",
                xref="x",
                yref="paper",
                x0=idx,
                x1=idx,
                y0=0.0,
                y1=1.0,
                line=dict(color=cor_ref, width=1.4, dash="dot"),
            )
            fig.add_annotation(
                x=idx,
                y=1.02,
                xref="x",
                yref="paper",
                yanchor="bottom",
                xanchor="center",
                text=f"<b>{lbl_sel}</b>",
                showarrow=False,
                font=dict(color=cor_label, size=10),
            )

    vals_validos = [v for v in (lcs + lss + [1.0]) if v is not None]
    y_max = max(vals_validos) if vals_validos else 1.5
    fig.update_layout(
        margin=dict(t=36, b=72, l=54, r=18),
        legend=dict(orientation="h", yanchor="top", y=-0.18, x=0, xanchor="left"),
        yaxis=dict(range=[0.0, y_max * 1.18], ticksuffix="×", showgrid=True),
        xaxis=dict(showgrid=False, tickangle=-35 if len(xs) > 14 else 0),
    )
    _desativar_spikes_e_hover_unico(fig)
    return fig


def construir_fig_composicao_balanco(
    row: Dict[str, Any],
    *,
    competencia_label: str = "",
) -> go.Figure:
    """Barras horizontais empilhadas (100%): Estrutura do Ativo vs Origem dos Recursos."""
    dark = _theme_type() == "dark"
    cor_card_txt = BG_DARK if dark else CARD
    cor_dark_txt = TEXT_DARK if dark else TEXT

    at = _float_seguro(row.get("ativo_total"))
    ac = _float_seguro(row.get("ativo_circulante"))
    anc = _float_seguro(row.get("ativo_nao_circulante"))
    disp = max(0.0, _float_seguro(row.get("disponibilidades")))
    rec = max(0.0, _float_seguro(row.get("contas_receber")))
    est = max(0.0, _float_seguro(row.get("estoques")))
    cred_trib = max(0.0, _float_seguro(row.get("creditos_tributarios")))
    outros_ac = max(0.0, ac - (disp + rec + est + cred_trib))
    anc_val = max(0.0, anc)

    forn = max(0.0, _float_seguro(row.get("fornecedores")))
    obrig_tt = max(0.0, _float_seguro(row.get("obrigacoes_trabalhistas")) + _float_seguro(row.get("obrigacoes_tributarias")))
    emp_tot = max(0.0, _float_seguro(row.get("emprestimos_totais")))
    pass_tot = max(0.0, _float_seguro(row.get("passivo_total")))
    outros_pass = max(0.0, pass_tot - (forn + obrig_tt + emp_tot))
    pl_aj = _float_seguro(row.get("pl_ajustado"))
    pl_pos = max(0.0, pl_aj)

    denom_at = max(disp + rec + est + cred_trib + outros_ac + anc_val, at, 1e-9)
    denom_pp = max(forn + obrig_tt + emp_tot + outros_pass + pl_pos, pass_tot + pl_pos, 1e-9)

    segmentos = [
        # Lado Ativo (ordem esquerda → direita)
        ("Disponibilidades", "Disponib.", "Estrutura do Ativo", disp, denom_at, MINT_BRIGHT if dark else MINT, cor_dark_txt),
        ("Clientes / Cartões", "Clientes/Cartões", "Estrutura do Ativo", rec, denom_at, _hex_to_rgba(MINT, 0.65) if dark else _hex_to_rgba(ACCENT, 0.72), BG_DARK if dark else CARD),
        ("Estoques", "Estoques", "Estrutura do Ativo", est, denom_at, ACCENT if dark else FOREST, CARD),
        ("Créditos Tributários", "Créd. Trib.", "Estrutura do Ativo", cred_trib, denom_at, _hex_to_rgba(MINT, 0.40), cor_dark_txt),
        ("Outros AC", "Outros AC", "Estrutura do Ativo", outros_ac, denom_at, _hex_to_rgba(MUTED_DARK if dark else MUTED, 0.45), cor_dark_txt),
        ("Imobilizado / ANC", "Imobilizado/ANC", "Estrutura do Ativo", anc_val, denom_at, BORDER_DARK if dark else _hex_to_rgba(FOREST, 0.52), CARD),
        # Lado Passivo + PL (ordem esquerda → direita; PL Ajustado distinto de Estoques)
        ("Fornecedores", "Fornecedores", "Origem (Passivo + PL)", forn, denom_pp, DELTA_NEG_DARK if dark else _hex_to_rgba(DANGER, 0.85), BG_DARK if dark else CARD),
        ("Obrig. Trab. & Trib.", "Obrig. Trab./Trib.", "Origem (Passivo + PL)", obrig_tt, denom_pp, _hex_to_rgba(DELTA_NEG_DARK, 0.65), cor_dark_txt),
        ("Empréstimos (CP + LP)", "Empréstimos", "Origem (Passivo + PL)", emp_tot, denom_pp, _hex_to_rgba(DANGER if not dark else DELTA_NEG_DARK, 0.48), cor_dark_txt),
        ("Credores / Outros Pass.", "Credores/Outros", "Origem (Passivo + PL)", outros_pass, denom_pp, _hex_to_rgba(MUTED_DARK if dark else MUTED, 0.52), cor_dark_txt),
        ("PL Ajustado", "PL Ajustado", "Origem (Passivo + PL)", pl_pos, denom_pp, MINT_BRIGHT if dark else ACCENT, BG_DARK if dark else CARD),
    ]

    fig = go.Figure()
    for nome, nome_curto, barra, valor, denom, cor, txt_cor in segmentos:
        pct = (valor / denom) * 100.0
        pct_at = (valor / max(at, 1e-9)) * 100.0
        if pct <= 0.01:
            continue
        if pct >= 10.0:
            lbl_seg = f"{nome_curto}<br>{_fmt_pct(pct, casas=0)}"
        elif pct >= 6.0:
            lbl_seg = f"{_fmt_pct(pct, casas=0)}"
        else:
            lbl_seg = ""
        hv = (
            f"<b>{nome}</b> ({barra})<br>"
            f"Competência: {competencia_label or _fmt_comp_br(str(row.get('competencia') or ''))}<br>"
            f"Valor: {fmt_moeda_tesouraria(valor)} ({_fmt_pct(pct_at)} do Ativo)"
        )
        x_arr = [pct, 0.0] if barra == "Estrutura do Ativo" else [0.0, pct]
        t_arr = [lbl_seg, ""] if barra == "Estrutura do Ativo" else ["", lbl_seg]
        hv_arr = [hv, ""] if barra == "Estrutura do Ativo" else ["", hv]
        fig.add_trace(
            go.Bar(
                name=nome,
                orientation="h",
                y=["Estrutura do Ativo", "Origem (Passivo + PL)"],
                x=x_arr,
                text=t_arr,
                textposition="inside",
                insidetextanchor="middle",
                textfont=dict(color=txt_cor, size=10),
                marker=dict(color=cor, line=dict(color=CARD_DARK if dark else CARD, width=0.8)),
                hovertext=hv_arr,
                hovertemplate="%{hovertext}<extra></extra>",
            )
        )

    fig.update_layout(barmode="stack", height=360)
    aplicar_tema_plotly(fig)
    for tr in fig.data:
        tr.update(hovertemplate="%{hovertext}<extra></extra>")

    if pl_aj < -0.005:
        fig.add_annotation(
            x=0.5,
            y=1.06,
            xref="paper",
            yref="paper",
            showarrow=False,
            text=f"Atenção: PL Ajustado negativo ({fmt_moeda_tesouraria(pl_aj)}) — omitido da barra empilhada.",
            font=dict(color=DELTA_NEG_DARK if dark else DANGER, size=10),
        )

    fig.update_layout(
        margin=dict(t=32, b=104, l=140, r=20),
        legend=dict(
            orientation="h",
            traceorder="normal",
            yanchor="top",
            y=-0.20,
            x=0,
            xanchor="left",
            font=dict(size=10),
        ),
        xaxis=dict(range=[0.0, 100.0], ticksuffix="%", showgrid=True),
        yaxis=dict(showgrid=False),
    )
    _desativar_spikes_e_hover_unico(fig)
    return fig


def _pill_delta_html(atual: float, comp: float, label_comp: str, *, inverter_bom: bool = False) -> str:
    dif = atual - comp
    pct = ((dif / abs(comp)) * 100.0) if abs(comp) > 1e-9 else None
    if abs(dif) < 0.005:
        return f'<span class="ef-fc-pill">Estável vs {html.escape(label_comp)}</span>'
    bom = dif < 0 if inverter_bom else dif > 0
    cls = "is-pos" if bom else "is-neg"
    pct_s = f" ({_fmt_pct(pct, com_sinal=True)})" if pct is not None else ""
    return f'<span class="ef-fc-pill {cls}">{html.escape(_delta_r_fmt(dif))}{html.escape(pct_s)} vs {html.escape(label_comp)}</span>'


def construir_hero_balanco_html(
    row_atual: Dict[str, Any],
    row_comp: Optional[Dict[str, Any]],
    *,
    label_comp: str = "",
) -> List[str]:
    """Camada 1 — 4 cards .ef-fc-hero com tooltips .ef-tip (down=True; align='right' no 4º)."""
    at = _float_seguro(row_atual.get("ativo_total"))
    ac = _float_seguro(row_atual.get("ativo_circulante"))
    anc = _float_seguro(row_atual.get("ativo_nao_circulante"))
    ac_pct = (ac / at * 100.0) if at > 1e-9 else 0.0

    lc = _opt_float(row_atual.get("liquidez_corrente"))
    ls = _opt_float(row_atual.get("liquidez_seca"))
    li = _opt_float(row_atual.get("liquidez_imediata"))

    ccl = _float_seguro(row_atual.get("ccl"))
    disp = _float_seguro(row_atual.get("disponibilidades"))
    est = _float_seguro(row_atual.get("estoques"))
    est_pct_ac = (est / ac * 100.0) if ac > 1e-9 else 0.0

    pl_aj = _float_seguro(row_atual.get("pl_ajustado"))
    res_ab = _float_seguro(row_atual.get("resultado_aberto"))
    endiv = _opt_float(row_atual.get("endividamento_geral"))
    solv = _opt_float(row_atual.get("solvencia"))

    tem_cmp = row_comp is not None
    at_pill = _pill_delta_html(at, _float_seguro(row_comp.get("ativo_total")), label_comp) if tem_cmp else ""
    ccl_pill = _pill_delta_html(ccl, _float_seguro(row_comp.get("ccl")), label_comp) if tem_cmp else ""
    pl_pill = _pill_delta_html(pl_aj, _float_seguro(row_comp.get("pl_ajustado")), label_comp) if tem_cmp else ""

    if lc is not None and lc >= 1.0:
        lc_pill = '<span class="ef-fc-pill is-pos">Folga de Liquidez</span>'
    elif lc is not None:
        lc_pill = '<span class="ef-fc-pill is-warn">Abaixo de 1,00×</span>'
    else:
        lc_pill = '<span class="ef-fc-pill">Sem PC</span>'

    res_ab_note = (
        f" · Res. aberto: {fmt_moeda_compacta(res_ab, com_prefixo=True)}"
        if abs(res_ab) >= 0.01
        else ""
    )

    tip1 = _render_tip(
        "Soma de todos os bens e direitos (Ativo Circulante + Ativo Não Circulante). Deve igualar exatamente Passivo Exigível + PL Ajustado.",
        align="left",
        down=True,
    )
    tip2 = _render_tip(
        "Ativo Circulante dividido pelo Passivo Circulante. Acima de 1,00× indica folga de curto prazo; Seca exclui Estoques e Imediata considera apenas Caixa + Bancos.",
        down=True,
    )
    tip3 = _render_tip(
        "Capital Circulante Líquido (AC − PC). Negativo indica que parte das obrigações de curto prazo excede os ativos realizáveis no curto prazo.",
        down=True,
    )
    tip4 = _render_tip(
        "PL Contábil somado ao Resultado ainda aberto do exercício (quando não encerrado em dezembro). Mede a parcela dos ativos financiada por capital próprio.",
        align="right",
        down=True,
    )

    return [
        (
            '<div class="ef-fc-hero">'
            f'<div class="ef-fc-hero-top"><span class="ef-fc-hero-label">Ativo Total {tip1}</span></div>'
            f'<div class="ef-fc-hero-val">{html.escape(fmt_moeda_tesouraria(at))}</div>'
            f'<div class="ef-fc-hero-sub">AC: {html.escape(fmt_moeda_compacta(ac, com_prefixo=True))} ({html.escape(_fmt_pct(ac_pct))}) · ANC: {html.escape(fmt_moeda_compacta(anc, com_prefixo=True))}</div>'
            f'<div>{at_pill}</div>'
            "</div>"
        ),
        (
            '<div class="ef-fc-hero">'
            f'<div class="ef-fc-hero-top"><span class="ef-fc-hero-label">Liquidez Corrente {tip2}</span></div>'
            f'<div class="ef-fc-hero-val">{html.escape(_fmt_ratio(lc))}</div>'
            f'<div class="ef-fc-hero-sub">Seca: {html.escape(_fmt_ratio(ls))} · Imediata: {html.escape(_fmt_ratio(li))}</div>'
            f'<div>{lc_pill}</div>'
            "</div>"
        ),
        (
            '<div class="ef-fc-hero">'
            f'<div class="ef-fc-hero-top"><span class="ef-fc-hero-label">Capital de Giro (CCL) {tip3}</span></div>'
            f'<div class="ef-fc-hero-val">{html.escape(fmt_moeda_tesouraria(ccl))}</div>'
            f'<div class="ef-fc-hero-sub">Disponib.: {html.escape(fmt_moeda_compacta(disp, com_prefixo=True))} · Estoques: {html.escape(fmt_moeda_compacta(est, com_prefixo=True))} ({html.escape(_fmt_pct(est_pct_ac))} do AC)</div>'
            f'<div>{ccl_pill}</div>'
            "</div>"
        ),
        (
            '<div class="ef-fc-hero">'
            f'<div class="ef-fc-hero-top"><span class="ef-fc-hero-label">Patrimônio Líquido (Ajustado) {tip4}</span></div>'
            f'<div class="ef-fc-hero-val">{html.escape(fmt_moeda_tesouraria(pl_aj))}</div>'
            f'<div class="ef-fc-hero-sub">Endivid.: {html.escape(_fmt_pct(endiv * 100.0 if endiv is not None else None))} · Solvência: {html.escape(_fmt_pct(solv * 100.0 if solv is not None else None))}{html.escape(res_ab_note)}</div>'
            f'<div>{pl_pill}</div>'
            "</div>"
        ),
    ]


def construir_scorecard_balanco_html(
    row_atual: Dict[str, Any],
    row_comp: Optional[Dict[str, Any]],
    *,
    label_atual: str,
    label_comp: str,
) -> str:
    """Scorecard Patrimonial Comparativo (.ef-fc-scorecard) com hierarquia, Δ R$/Δ pp e rodapé."""
    at_atu = max(_float_seguro(row_atual.get("ativo_total")), 1e-9)
    at_cmp = max(_float_seguro(row_comp.get("ativo_total")), 1e-9) if row_comp else 1e-9

    def _trab_trib(r: Optional[Dict[str, Any]]) -> float:
        if not r:
            return 0.0
        return _float_seguro(r.get("obrigacoes_trabalhistas")) + _float_seguro(r.get("obrigacoes_tributarias"))

    itens: List[Tuple[str, float, float, bool, bool, str]] = [
        ("Ativo Circulante", _float_seguro(row_atual.get("ativo_circulante")), _float_seguro(row_comp.get("ativo_circulante")) if row_comp else 0.0, True, False, "Direitos e bens realizáveis no curto prazo (até 12 meses)."),
        ("↳ Disponibilidades", _float_seguro(row_atual.get("disponibilidades")), _float_seguro(row_comp.get("disponibilidades")) if row_comp else 0.0, False, False, "Caixa + Bancos conta movimento, transitórias e aplicações financeiras de curto prazo (1.01.01 + 1.01.02)."),
        ("↳ Clientes / Cartões", _float_seguro(row_atual.get("contas_receber")), _float_seguro(row_comp.get("contas_receber")) if row_comp else 0.0, False, False, "Contas a receber de clientes manipulados e industrializados (1.01.03)."),
        ("↳ Estoques", _float_seguro(row_atual.get("estoques")), _float_seguro(row_comp.get("estoques")) if row_comp else 0.0, False, False, "Revenda, matérias-primas e embalagens (1.01.04)."),
        ("↳ Créditos Tributários", _float_seguro(row_atual.get("creditos_tributarios")), _float_seguro(row_comp.get("creditos_tributarios")) if row_comp else 0.0, False, False, "PIS/COFINS/ICMS/IRPJ/CSLL a recuperar ou restituir (1.01.06 + 1.01.07 + 1.01.08)."),
        ("Ativo Não Circulante", _float_seguro(row_atual.get("ativo_nao_circulante")), _float_seguro(row_comp.get("ativo_nao_circulante")) if row_comp else 0.0, True, False, "Ativos de longo prazo e imobilizado líquido de depreciação acumulada (1.02)."),
        ("↳ Imobilizado (líq.)", _float_seguro(row_atual.get("imobilizado")), _float_seguro(row_comp.get("imobilizado")) if row_comp else 0.0, False, False, "Máquinas, móveis, equipamentos, computadores e benfeitorias menos depreciação acumulada (1.02.02)."),
        ("Passivo Circulante", _float_seguro(row_atual.get("passivo_circulante")), _float_seguro(row_comp.get("passivo_circulante")) if row_comp else 0.0, True, True, "Obrigações exigíveis no curto prazo (até 12 meses, conta 2.01)."),
        ("↳ Fornecedores", _float_seguro(row_atual.get("fornecedores")), _float_seguro(row_comp.get("fornecedores")) if row_comp else 0.0, False, True, "Saldos em aberto com fornecedores operacionais de mercadorias/insumos (2.01.03)."),
        ("↳ Obrig. Trabalhistas & Trib.", _trab_trib(row_atual), _trab_trib(row_comp), False, True, "Salários, férias, 13º e tributos a pagar (2.01.01 + 2.01.02)."),
        ("↳ Empréstimos CP", _float_seguro(row_atual.get("emprestimos_cp")), _float_seguro(row_comp.get("emprestimos_cp")) if row_comp else 0.0, False, True, "Parcelas de empréstimos e financiamentos vencíveis no curto prazo (2.01.04)."),
        ("Passivo Não Circulante", _float_seguro(row_atual.get("passivo_nao_circulante")), _float_seguro(row_comp.get("passivo_nao_circulante")) if row_comp else 0.0, True, True, "Obrigações exigíveis no longo prazo (acima de 12 meses, conta 2.02)."),
        ("↳ Empréstimos LP", _float_seguro(row_atual.get("emprestimos_lp")), _float_seguro(row_comp.get("emprestimos_lp")) if row_comp else 0.0, False, True, "Saldo devedor de empréstimos e financiamentos de longo prazo (2.02.01)."),
        ("Patrimônio Líquido (Ajustado)", _float_seguro(row_atual.get("pl_ajustado")), _float_seguro(row_comp.get("pl_ajustado")) if row_comp else 0.0, True, False, "PL Contábil + Resultado Aberto do exercício (3 + 4)."),
    ]
    res_atu = _float_seguro(row_atual.get("resultado_aberto"))
    res_cmp = _float_seguro(row_comp.get("resultado_aberto")) if row_comp else 0.0
    if abs(res_atu) >= 0.01 or abs(res_cmp) >= 0.01:
        itens.append(("↳ PL Contábil", _float_seguro(row_atual.get("pl_contabil")), _float_seguro(row_comp.get("pl_contabil")) if row_comp else 0.0, False, False, "Capital social integralizado e reservas de lucros registrados no grupo 3."))
        itens.append(("↳ Resultado Aberto (Exerc.)", res_atu, res_cmp, False, False, "Resultado acumulado das contas do grupo 4 ainda não encerradas no Patrimônio Líquido."))

    rows_html: List[str] = []
    for nome, v_atu, v_cmp, eh_grp, inv_bom, tip in itens:
        tr_cls = ' class="is-highlight"' if eh_grp else ""
        pad_style = ' style="padding-left:20px;font-weight:500;"' if nome.startswith("↳") else ""
        av_atu = (v_atu / at_atu) * 100.0
        av_cmp = (v_cmp / at_cmp) * 100.0
        dif_r = v_atu - v_cmp
        d_pp = av_atu - av_cmp
        bom = dif_r < -0.005 if inv_bom else dif_r > 0.005
        ruim = dif_r > 0.005 if inv_bom else dif_r < -0.005
        dif_cls = "ef-fc-pos" if bom else ("ef-fc-neg" if ruim else "ef-fc-flat")
        tip_html = _render_tip(tip, align="left")
        rows_html.append(
            f"<tr{tr_cls}>"
            f'<td class="col-left"{pad_style}>{html.escape(nome)} {tip_html}</td>'
            f'<td><div class="ef-fc-sc-main">{html.escape(fmt_moeda_tesouraria(v_cmp) if row_comp else "—")}</div>'
            f'<div class="ef-fc-sc-sub">{html.escape(_fmt_pct(av_cmp) + " AT" if row_comp else "—")}</div></td>'
            f'<td><div class="ef-fc-sc-main">{html.escape(fmt_moeda_tesouraria(v_atu))}</div>'
            f'<div class="ef-fc-sc-sub">{html.escape(_fmt_pct(av_atu))} AT</div></td>'
            f'<td><div class="ef-fc-sc-main {dif_cls}">{html.escape(_delta_r_fmt(dif_r) if row_comp else "—")}</div>'
            f'<div class="ef-fc-sc-sub">{html.escape(_fmt_pp(d_pp) if row_comp else "—")}</div></td>'
            "</tr>"
        )

    th_cmp = _render_tip(f"Saldo patrimonial e peso sobre o Ativo Total na competência comparativa ({label_comp}).", down=True)
    th_atu = _render_tip(f"Saldo patrimonial e peso sobre o Ativo Total na competência selecionada ({label_atual}).", down=True)
    th_dif = _render_tip("Variação em reais (Δ R$) e em pontos percentuais do Ativo Total (Δ pp). Para passivos, redução é destacada em verde.", align="right", down=True)

    lc = _opt_float(row_atual.get("liquidez_corrente"))
    ls = _opt_float(row_atual.get("liquidez_seca"))
    endiv = _opt_float(row_atual.get("endividamento_geral"))
    comp_cp = _opt_float(row_atual.get("composicao_endividamento"))

    t_lc = _render_tip("Liquidez Corrente = AC / PC.", align="left")
    t_ls = _render_tip("Liquidez Seca = (AC − Estoques) / PC.")
    t_eg = _render_tip("Endividamento Geral = (PC + PNC) / Ativo Total.")
    t_cp = _render_tip("Composição do Endividamento = PC / (PC + PNC) — fatia de curto prazo da dívida.", align="right")

    return (
        '<div class="ef-fc-scorecard-wrap">'
        '<table class="ef-fc-scorecard">'
        "<thead><tr>"
        '<th class="col-left">Grupo / Conta-Chave</th>'
        f"<th>{html.escape(label_comp or 'Comp.')} {th_cmp}</th>"
        f"<th>{html.escape(label_atual)} {th_atu}</th>"
        f"<th>Δ R$ · Δ pp {th_dif}</th>"
        "</tr></thead>"
        f'<tbody>{"".join(rows_html)}</tbody>'
        "</table>"
        '<div class="ef-fc-scorecard-foot">'
        f'<span>LC: <strong>{html.escape(_fmt_ratio(lc))}</strong> {t_lc}</span>'
        f'<span>LS: <strong>{html.escape(_fmt_ratio(ls))}</strong> {t_ls}</span>'
        f'<span>Endiv. Geral: <strong>{html.escape(_fmt_pct(endiv * 100.0 if endiv is not None else None))}</strong> {t_eg}</span>'
        f'<span>CP/Exigível: <strong>{html.escape(_fmt_pct(comp_cp * 100.0 if comp_cp is not None else None))}</strong> {t_cp}</span>'
        "</div>"
        "</div>"
    )


def construir_tabela_balancete_html(
    df_contas: pd.DataFrame,
    *,
    ativo_total: float,
) -> str:
    """Tabela hierárquica auditável do Balancete no padrão .ef-dre-table."""
    if df_contas is None or df_contas.empty:
        return '<div class="ef-dre-audit-sub">Nenhuma conta encontrada para os filtros selecionados.</div>'

    at_den = max(abs(float(ativo_total)), 1e-9)
    rows_html: List[str] = []
    for rec in df_contas.to_dict(orient="records"):
        lvl = max(0, min(3, int(rec.get("nivel") or 1) - 1))
        clf = str(rec.get("classificacao") or "")
        desc = str(rec.get("descricao") or "")
        sa = _float_seguro(rec.get("saldo_anterior"))
        deb = _float_seguro(rec.get("debitos"))
        cre = _float_seguro(rec.get("creditos"))
        sf = _float_seguro(rec.get("saldo_atual"))
        pct_at = (sf / at_den) * 100.0
        sa_cls = "num ef-dre-neg" if sa < -0.005 else "num"
        sf_cls = "num ef-dre-neg" if sf < -0.005 else "num"
        rows_html.append(
            f'<tr class="lvl-{lvl}">'
            f'<td><span class="ef-dre-cod">{html.escape(clf)}</span></td>'
            f"<td>{html.escape(desc)}</td>"
            f'<td class="{sa_cls}">{html.escape(fmt_moeda_tesouraria(sa))}</td>'
            f'<td class="num">{html.escape(fmt_moeda_tesouraria(deb))}</td>'
            f'<td class="num">{html.escape(fmt_moeda_tesouraria(cre))}</td>'
            f'<td class="{sf_cls}">{html.escape(fmt_moeda_tesouraria(sf))}</td>'
            f'<td class="num">{html.escape(_fmt_pct(pct_at))}</td>'
            "</tr>"
        )

    th_sa = _render_tip("Saldo de abertura do mês com sinal algébrico padronizado (Ativo D+, Passivo/PL/Resultado C+).", down=True)
    th_deb = _render_tip("Total de lançamentos a débito no período.", down=True)
    th_cre = _render_tip("Total de lançamentos a crédito no período.", down=True)
    th_sf = _render_tip("Saldo de fechamento do mês com sinal algébrico padronizado.", align="right", down=True)
    th_pct = _render_tip("Representatividade do saldo atual em relação ao Ativo Total da competência.", align="right", down=True)

    return (
        '<div class="ef-dre-table-wrap">'
        '<table class="ef-dre-table">'
        "<thead><tr>"
        '<th class="col-left">Classificação</th>'
        '<th class="col-left">Descrição</th>'
        f"<th>Saldo Anterior {th_sa}</th>"
        f"<th>Débitos {th_deb}</th>"
        f"<th>Créditos {th_cre}</th>"
        f"<th>Saldo Atual {th_sf}</th>"
        f"<th>% Ativo {th_pct}</th>"
        "</tr></thead>"
        f'<tbody>{"".join(rows_html)}</tbody>'
        "</table></div>"
    )


def montar_planilhas_excel_balanco(
    row_atual: Dict[str, Any],
    row_comp: Optional[Dict[str, Any]],
    df_contas: pd.DataFrame,
    *,
    label_atual: str,
    label_comp: str,
) -> Dict[str, pd.DataFrame]:
    """Prepara as 2 abas PT-BR para exportação .xlsx do Balanço Patrimonial."""
    linhas_res: List[Dict[str, Any]] = []
    campos_res = [
        ("Ativo Total", "ativo_total"),
        ("Ativo Circulante", "ativo_circulante"),
        ("Disponibilidades", "disponibilidades"),
        ("Clientes / Cartões", "contas_receber"),
        ("Estoques", "estoques"),
        ("Créditos Tributários", "creditos_tributarios"),
        ("Ativo Não Circulante", "ativo_nao_circulante"),
        ("Imobilizado (líq.)", "imobilizado"),
        ("Passivo Exigível (PC + PNC)", "passivo_total"),
        ("Passivo Circulante", "passivo_circulante"),
        ("Fornecedores", "fornecedores"),
        ("Obrigações Trabalhistas", "obrigacoes_trabalhistas"),
        ("Obrigações Tributárias", "obrigacoes_tributarias"),
        ("Empréstimos CP", "emprestimos_cp"),
        ("Passivo Não Circulante", "passivo_nao_circulante"),
        ("Empréstimos LP", "emprestimos_lp"),
        ("PL Contábil", "pl_contabil"),
        ("Resultado Aberto", "resultado_aberto"),
        ("PL Ajustado", "pl_ajustado"),
        ("Diff Equação Patrimonial", "diff_equacao"),
        ("Capital de Giro (CCL)", "ccl"),
        ("Liquidez Corrente (x)", "liquidez_corrente"),
        ("Liquidez Seca (x)", "liquidez_seca"),
        ("Liquidez Imediata (x)", "liquidez_imediata"),
        ("Endividamento Geral", "endividamento_geral"),
        ("Composição Endividamento (CP/Exigível)", "composicao_endividamento"),
        ("Solvência (PL Ajust./Ativo)", "solvencia"),
    ]
    for rotulo, chave in campos_res:
        v_atu = _opt_float(row_atual.get(chave))
        v_cmp = _opt_float(row_comp.get(chave)) if row_comp else None
        dif = round(v_atu - v_cmp, 4) if (v_atu is not None and v_cmp is not None) else None
        linhas_res.append(
            {
                "Indicador": rotulo,
                label_comp or "Comparativo": v_cmp,
                label_atual: v_atu,
                "Diferença": dif,
            }
        )
    df_resumo = pd.DataFrame(linhas_res)

    if df_contas is not None and not df_contas.empty:
        at_den = max(abs(_float_seguro(row_atual.get("ativo_total"))), 1e-9)
        df_bal = df_contas[
            [
                "classificacao",
                "codigo_reduzido",
                "descricao",
                "nivel",
                "grupo",
                "saldo_anterior",
                "natureza_anterior",
                "debitos",
                "creditos",
                "saldo_atual",
                "natureza_atual",
            ]
        ].copy()
        df_bal["pct_ativo"] = (pd.to_numeric(df_bal["saldo_atual"], errors="coerce").fillna(0.0) / at_den * 100.0).round(2)
        df_bal.columns = [
            "Classificação",
            "Cód. Reduzido",
            "Descrição",
            "Nível",
            "Grupo",
            "Saldo Anterior (R$)",
            "Nat. Ant.",
            "Débitos (R$)",
            "Créditos (R$)",
            "Saldo Atual (R$)",
            "Nat. Atual",
            "% Ativo",
        ]
    else:
        df_bal = pd.DataFrame()

    return {
        "Resumo & Indicadores": df_resumo,
        "Balancete Completo": df_bal,
    }


def render_balanco_patrimonial(
    serie_df: Optional[pd.DataFrame],
    carregar_contas_fn: Optional[Callable[..., pd.DataFrame]] = None,
) -> None:
    """Renderiza a 4ª sub-aba Balanço Patrimonial com empty-state gracioso."""
    if serie_df is None or serie_df.empty:
        st.info(
            esc_md(
                "As tabelas de balancete patrimonial (`balancete_patrimonial` / `balancete_resumo_mensal`) "
                "ainda não possuem registros neste ambiente. Execute a sincronização local (`python -m src.balancete_patrimonial`) "
                "e importe as tabelas para habilitar esta sub-aba."
            )
        )
        return

    def _render_conteudo_balanco() -> None:
        df_ord = serie_df.copy().sort_values("competencia").reset_index(drop=True)
        comps_asc = [str(c) for c in df_ord["competencia"].tolist()]
        comps_desc = list(reversed(comps_asc))
        labels_comp = {c: _fmt_comp_br(c) for c in comps_asc}

        # --- A. Barra Superior de Controles & Status de Base ---
        c_sel, c_cmp, c_status = st.columns([1.2, 1.2, 2.8], gap="small")
        with c_sel:
            comp_sel = str(
                st.selectbox(
                    "Competência",
                    options=comps_desc,
                    index=0,
                    format_func=lambda x: labels_comp.get(x, x),
                    help="Selecione o mês de referência do Balancete Patrimonial (padrão: competência mais recente ingerida).",
                    key="bal_comp_sel",
                )
            )
        idx_sel = comps_asc.index(comp_sel) if comp_sel in comps_asc else len(comps_asc) - 1
        comp_cmp_default = comps_asc[idx_sel - 1] if idx_sel > 0 else comp_sel
        opcoes_cmp = [c for c in comps_desc if c != comp_sel] or [comp_sel]
        idx_cmp_def = opcoes_cmp.index(comp_cmp_default) if comp_cmp_default in opcoes_cmp else 0
        with c_cmp:
            comp_cmp = str(
                st.selectbox(
                    "Comparar com",
                    options=opcoes_cmp,
                    index=idx_cmp_def,
                    format_func=lambda x: labels_comp.get(x, x),
                    help="Escolha a competência de comparação (padrão: mês imediatamente anterior disponível; também permite comparar contra 05/2023 ou YoY).",
                    key="bal_comp_cmp",
                )
            )

        row_atual = df_ord.loc[df_ord["competencia"] == comp_sel].iloc[0].to_dict()
        row_comp_df = df_ord.loc[df_ord["competencia"] == comp_cmp]
        row_comp = row_comp_df.iloc[0].to_dict() if not row_comp_df.empty else None
        label_atual = _fmt_comp_br(comp_sel)
        label_cmp = _fmt_comp_br(comp_cmp)

        diff_eq = _float_seguro(row_atual.get("diff_equacao"))
        eq_ok = abs(diff_eq) <= TOLERANCIA_EQUACAO
        badge_eq_cls = "ef-dre-badge-ok" if eq_ok else "ef-dre-badge-err"
        badge_eq_txt = (
            f"Equação Patrimonial: OK (Diff {fmt_moeda_tesouraria(diff_eq)})"
            if eq_ok
            else f"Equação Patrimonial: DIVERGENTE ({fmt_moeda_tesouraria(diff_eq)})"
        )
        lacunas = detectar_lacunas_competencias(comps_asc)
        lacunas_html = (
            f'<div class="ef-dre-audit-sub">Lacunas pendentes de PDF: {html.escape(", ".join(_fmt_comp_br(c) for c in lacunas))}</div>'
            if lacunas
            else ""
        )
        janela_txt = f"{_fmt_comp_br(comps_asc[0])}–{_fmt_comp_br(comps_asc[-1])} · {len(comps_asc)} meses"
        with c_status:
            st.markdown(
                '<div style="padding-top:18px;display:flex;flex-wrap:wrap;align-items:center;gap:8px;">'
                f'<span class="ef-dre-ctx-pill">{html.escape(janela_txt)}</span>'
                f'<span class="{badge_eq_cls}">{html.escape(badge_eq_txt)}</span>'
                "</div>"
                f"{lacunas_html}",
                unsafe_allow_html=True,
            )

        # --- B. Camada 1 — Hero 1×4 ---
        hero_cards = construir_hero_balanco_html(row_atual, row_comp, label_comp=label_cmp)
        h_cols = st.columns(4, gap="small")
        for col, c_html in zip(h_cols, hero_cards):
            with col:
                st.markdown(c_html, unsafe_allow_html=True)

        # --- C. Camada 2 — Painel Assimétrico (1.15 : 1) ---
        with ef_card():
            g_col, s_col = st.columns([1.15, 1.0], gap="medium")
            with g_col:
                help_lente = (
                    "Alterne entre a evolução histórica do balanço, os índices de liquidez "
                    "e a composição percentual de Ativo vs Passivo + PL."
                )
                if hasattr(st, "segmented_control"):
                    lente_raw = st.segmented_control(
                        "Lente do Balanço",
                        options=list(LENTES_BALANCO),
                        default=LENTE_EVOLUCAO,
                        label_visibility="collapsed",
                        help=help_lente,
                        key="bal_lente_ativa",
                    )
                    lente = str(lente_raw) if lente_raw in LENTES_BALANCO else LENTE_EVOLUCAO
                else:
                    lente_raw = st.selectbox(
                        "Lente do Balanço",
                        options=list(LENTES_BALANCO),
                        index=0,
                        label_visibility="collapsed",
                        help=help_lente,
                        key="bal_lente_ativa",
                    )
                    lente = str(lente_raw) if lente_raw in LENTES_BALANCO else LENTE_EVOLUCAO

                tip_lente = _render_tip(_TIPS_LENTES_BALANCO[lente], align="left", down=True)
                st.markdown(
                    f'<div class="ef-dre-section-kicker" style="margin-top:4px;">{html.escape(lente)} {tip_lente}</div>',
                    unsafe_allow_html=True,
                )
                if lente == LENTE_LIQUIDEZ:
                    fig = construir_fig_liquidez_giro(df_ord, competencia_sel=comp_sel)
                elif lente == LENTE_COMPOSICAO:
                    fig = construir_fig_composicao_balanco(row_atual, competencia_label=label_atual)
                else:
                    fig = construir_fig_evolucao_patrimonial(df_ord, competencia_sel=comp_sel)
                st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})

            with s_col:
                tip_sc = _render_tip(
                    "Comparativo hierárquico entre as competências selecionadas com valores em R$, peso sobre o Ativo Total (% AT) e variação em R$ e pp.",
                    align="left",
                    down=True,
                )
                st.markdown(
                    f'<div class="ef-dre-section-kicker" style="margin-top:4px;">Scorecard Patrimonial Comparativo {tip_sc}</div>',
                    unsafe_allow_html=True,
                )
                st.markdown(
                    construir_scorecard_balanco_html(
                        row_atual,
                        row_comp,
                        label_atual=label_atual,
                        label_comp=label_cmp,
                    ),
                    unsafe_allow_html=True,
                )

        # --- D. Camada 3 — Balancete Hierárquico Auditável & Exportação Excel ---
        with ef_card():
            tip_det = _render_tip(
                "Consulta auditável das contas do Balancete Analítico ingerido do PDF oficial da contabilidade, com saldo anterior, movimentação e saldo final.",
                align="left",
                down=True,
            )
            st.markdown(
                f'<div class="ef-dre-section-kicker" style="margin-bottom:6px;">Balancete Hierárquico Auditável · {html.escape(label_atual)} {tip_det}</div>',
                unsafe_allow_html=True,
            )
            f_grp, f_vis, f_bsc, f_exp = st.columns([1.2, 1.5, 2.0, 1.3], gap="small")
            with f_grp:
                grp_lbl = st.selectbox(
                    "Grupo",
                    options=list(_GRUPOS_FILTRO.keys()),
                    index=0,
                    help="Filtra o balancete por grande grupo contábil (Ativo, Passivo, PL ou Resultado).",
                    key="bal_det_grupo",
                )
            with f_vis:
                vis_lbl = st.selectbox(
                    "Visão",
                    options=[_VISAO_SINTETICA, _VISAO_ANALITICA],
                    index=0,
                    help="Sintéticas N1–N3 mostra a árvore resumida executiva; Todas as Contas exibe também as contas analíticas folha.",
                    key="bal_det_visao",
                )
            with f_bsc:
                busca = st.text_input(
                    "Buscar código ou descrição",
                    value="",
                    placeholder="Ex.: 1.01.04 ou Estoque",
                    help="Filtra instantaneamente por código de classificação (ex.: 2.01.03) ou trecho da descrição da conta.",
                    key="bal_det_busca",
                )

            df_full = (
                carregar_contas_fn(comp_sel, grupo=None, nivel_max=None)
                if carregar_contas_fn is not None
                else pd.DataFrame()
            )
            df_filtrado = df_full.copy() if df_full is not None and not df_full.empty else pd.DataFrame()
            grupo_cod = _GRUPOS_FILTRO.get(grp_lbl)
            if not df_filtrado.empty and grupo_cod:
                df_filtrado = df_filtrado[df_filtrado["grupo"] == grupo_cod]
            if not df_filtrado.empty and vis_lbl == _VISAO_SINTETICA:
                df_filtrado = df_filtrado[pd.to_numeric(df_filtrado["nivel"], errors="coerce") <= 3]
            q = _norm_busca(busca)
            if not df_filtrado.empty and q:
                mask = df_filtrado.apply(
                    lambda r: q in _norm_busca(f"{r.get('classificacao', '')} {r.get('descricao', '')}"),
                    axis=1,
                )
                df_filtrado = df_filtrado[mask]

            planilhas_xlsx = montar_planilhas_excel_balanco(
                row_atual,
                row_comp,
                df_full if df_full is not None else pd.DataFrame(),
                label_atual=label_atual,
                label_comp=label_cmp,
            )
            with f_exp:
                st.markdown('<div style="height:26px;"></div>', unsafe_allow_html=True)
                download_excel_button(
                    "Exportar Excel (.xlsx)",
                    planilhas_xlsx,
                    file_name=f"balanco_patrimonial_{comp_sel}.xlsx",
                    key=f"bal_dl_xlsx_{comp_sel}",
                    help="Baixa planilha Excel em PT-BR com 2 abas: Resumo & Indicadores e Balancete Completo da competência selecionada.",
                )

            if df_filtrado.empty:
                st.caption(esc_md("Nenhuma conta encontrada para os filtros selecionados."))
            elif vis_lbl == _VISAO_ANALITICA and len(df_filtrado) > _LIMITE_LINHAS_HTML_BALANCETE:
                at_den = max(abs(_float_seguro(row_atual.get("ativo_total"))), 1e-9)
                df_show = pd.DataFrame(
                    [
                        {
                            "Classificação": str(r.get("classificacao") or ""),
                            "Descrição": str(r.get("descricao") or ""),
                            "Saldo Anterior": fmt_moeda_tesouraria(r.get("saldo_anterior")),
                            "Débitos": fmt_moeda_tesouraria(r.get("debitos")),
                            "Créditos": fmt_moeda_tesouraria(r.get("creditos")),
                            "Saldo Atual": fmt_moeda_tesouraria(r.get("saldo_atual")),
                            "% Ativo": _fmt_pct((_float_seguro(r.get("saldo_atual")) / at_den) * 100.0),
                        }
                        for r in df_filtrado.to_dict(orient="records")
                    ]
                )
                st.dataframe(df_show, use_container_width=True, hide_index=True)
            else:
                st.markdown(
                    construir_tabela_balancete_html(
                        df_filtrado,
                        ativo_total=_float_seguro(row_atual.get("ativo_total")),
                    ),
                    unsafe_allow_html=True,
                )
            st.caption(
                esc_md(
                    f"Exibindo {len(df_filtrado)} conta(s) · Convenção algébrica: Ativo D+ (redutoras negativas); "
                    "Passivo, PL e Resultado C+ (despesas/prejuízos negativos)."
                )
            )

    frag = getattr(st, "fragment", None)
    if callable(frag):
        frag(_render_conteudo_balanco)()
    else:
        _render_conteudo_balanco()
