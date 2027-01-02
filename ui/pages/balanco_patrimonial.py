"""Sub-aba: Balanço Patrimonial (integrada como 4ª aba em Contabilidade DRE) — Paleta 6 estrita."""
from __future__ import annotations

import html
import re
import unicodedata
from typing import Any, Callable, Dict, List, Optional, Tuple

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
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
    """Regra global pós-aplicar_tema_plotly: hover individual limpo sem spikelines em todos os eixos."""
    fig.update_layout(hovermode="closest")
    fig.update_xaxes(showspikes=False)
    fig.update_yaxes(showspikes=False)
    for ax_name in ("xaxis", "xaxis2", "yaxis", "yaxis2"):
        ax = getattr(fig.layout, ax_name, None)
        if ax is not None:
            ax.showspikes = False


def _segmentar_blocos_contiguos(df_exp: pd.DataFrame, col_ref: str = "ativo_total") -> Tuple[List[List[int]], List[int]]:
    """Separa índices com dado em blocos contíguos e retorna também os índices das lacunas."""
    if df_exp is None or df_exp.empty:
        return [], []
    vals = _col_com_none(df_exp, col_ref)
    segmentos: List[List[int]] = []
    lacunas: List[int] = []
    atual: List[int] = []
    for idx, v in enumerate(vals):
        if v is None:
            lacunas.append(idx)
            if atual:
                segmentos.append(atual)
                atual = []
        else:
            atual.append(idx)
    if atual:
        segmentos.append(atual)
    return segmentos, lacunas


def _ticks_eixo_x_espacados(xs: List[str], *, passo: int = 4) -> Tuple[List[int], List[str]]:
    """Seleciona ticks horizontais limpos ao longo da série preservando o último mês."""
    n = len(xs)
    if n == 0:
        return [], []
    if n <= 8:
        return list(range(n)), list(xs)
    step = max(2, int(passo))
    idxs = list(range(0, n, step))
    if (n - 1) - idxs[-1] <= 1:
        idxs[-1] = n - 1
    else:
        idxs.append(n - 1)
    return idxs, [xs[i] for i in idxs]


def _afastar_posicoes_verticais(
    ys: List[float],
    *,
    min_sep: float,
    y_min: float,
    y_max: float,
) -> List[float]:
    """Ajusta posições Y de rótulos para evitar sobreposição vertical mantendo limites."""
    n = len(ys)
    if n == 0:
        return []
    if n == 1:
        return [min(max(float(ys[0]), y_min), y_max)]
    sep = max(float(min_sep), 1e-6)
    ordem = sorted(range(n), key=lambda i: float(ys[i]))
    pos = [min(max(float(ys[i]), y_min), y_max) for i in ordem]

    # Passo para cima garantindo espaçamento mínimo
    for k in range(1, n):
        if pos[k] - pos[k - 1] < sep:
            pos[k] = pos[k - 1] + sep
    # Se ultrapassou o teto, empurra para baixo mantendo espaçamento
    if pos[-1] > y_max:
        pos[-1] = y_max
        for k in range(n - 2, -1, -1):
            if pos[k + 1] - pos[k] < sep:
                pos[k] = pos[k + 1] - sep
    # Se ficou abaixo do piso, re-clampa para cima
    if pos[0] < y_min:
        pos[0] = y_min
        for k in range(1, n):
            if pos[k] - pos[k - 1] < sep:
                pos[k] = min(y_max, pos[k - 1] + sep)

    out = [0.0] * n
    for orig_idx, novo_y in zip(ordem, pos):
        out[orig_idx] = novo_y
    return out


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
    """Efeito Tesoura: Passivo Exigível (base) + Colchão de PL (faixa verde) = Ativo Total."""
    dark = _theme_type() == "dark"
    cor_ativo = MINT_BRIGHT if dark else FOREST
    cor_passivo = DELTA_NEG_DARK if dark else DANGER
    cor_pl_txt = MINT if dark else FOREST
    cor_muted = MUTED_DARK if dark else MUTED
    cor_label = CHART_LABEL_DARK if dark else CHART_LABEL_LIGHT
    cor_card = CARD_DARK if dark else CARD
    cor_borda = BORDER_DARK if dark else BORDER
    fill_passivo = _hex_to_rgba(DANGER, 0.18 if dark else 0.13)
    fill_pl = _hex_to_rgba(MINT, 0.24 if dark else 0.34)
    fill_gap = _hex_to_rgba(cor_muted, 0.08)

    df_exp = _expandir_serie_com_lacunas(df_serie)
    if df_exp.empty:
        fig_v = go.Figure()
        aplicar_tema_plotly(fig_v)
        fig_v.update_layout(showlegend=False, height=360)
        _desativar_spikes_e_hover_unico(fig_v)
        return fig_v

    comps = [str(c) for c in df_exp["competencia"].tolist()]
    xs_lbl = [_fmt_comp_curto(c) for c in comps]
    xs_num = list(range(len(comps)))
    ativos = _col_com_none(df_exp, "ativo_total")
    passivos = _col_com_none(df_exp, "passivo_total")
    pls = _col_com_none(df_exp, "pl_ajustado")
    segmentos, lacunas = _segmentar_blocos_contiguos(df_exp, "ativo_total")

    fig = go.Figure()
    area_specs: List[Tuple[int, str, str]] = []

    # 1. Preenchimentos por segmento contíguo (não cruzam lacunas "Sem PDF")
    for seg in segmentos:
        sx = [xs_num[i] for i in seg]
        s_pa = [float(passivos[i] or 0.0) for i in seg]
        s_at = [float(ativos[i] or 0.0) for i in seg]
        # Quando PL < 0 (Ativo < Passivo), não pinta colchão verde positivo
        s_top_pl = [max(a, p) for a, p in zip(s_at, s_pa)]

        area_specs.append((len(fig.data), "tozeroy", fill_passivo))
        fig.add_trace(
            go.Scatter(
                x=sx,
                y=s_pa,
                mode="lines",
                line=dict(width=0, color="rgba(0,0,0,0)"),
                marker=dict(color="rgba(0,0,0,0)"),
                fill="tozeroy",
                fillcolor=fill_passivo,
                hoverinfo="skip",
                showlegend=False,
            )
        )
        area_specs.append((len(fig.data), "tonexty", fill_pl))
        fig.add_trace(
            go.Scatter(
                x=sx,
                y=s_top_pl,
                mode="lines",
                line=dict(width=0, color="rgba(0,0,0,0)"),
                marker=dict(color="rgba(0,0,0,0)"),
                fill="tonexty",
                fillcolor=fill_pl,
                hoverinfo="skip",
                showlegend=False,
            )
        )

    # 2. Curvas principais limpas (sem 93 pontos ruidosos)
    hv_at: List[str] = []
    hv_pa: List[str] = []
    for comp, a, p, pl in zip(comps, ativos, passivos, pls):
        lc = _fmt_comp_br(comp)
        if a is None or p is None:
            hv_at.append(f"<b>{lc}</b><br>Sem balancete (PDF pendente)")
            hv_pa.append(f"<b>{lc}</b><br>Sem balancete (PDF pendente)")
        else:
            pl_v = float(pl) if pl is not None else (a - p)
            solv_p = (pl_v / a * 100.0) if a > 1e-9 else 0.0
            extra = (
                f"<br>PL Ajustado: {fmt_moeda_tesouraria(pl_v)}"
                f"<br>Solvência (PL/Ativo): {_fmt_pct(solv_p)}"
            )
            hv_at.append(f"<b>{lc}</b><br>Ativo Total: {fmt_moeda_tesouraria(a)}<br>Passivo Exigível: {fmt_moeda_tesouraria(p)}{extra}")
            hv_pa.append(f"<b>{lc}</b><br>Passivo Exigível: {fmt_moeda_tesouraria(p)}<br>Ativo Total: {fmt_moeda_tesouraria(a)}{extra}")

    idx_line_at = len(fig.data)
    fig.add_trace(
        go.Scatter(
            name="Ativo Total",
            x=xs_num,
            y=ativos,
            mode="lines",
            connectgaps=False,
            line=dict(color=cor_ativo, width=3.0 if dark else 2.5),
            marker=dict(color=cor_ativo),
            fill="none",
            hovertext=hv_at,
            hovertemplate="%{hovertext}<extra></extra>",
            showlegend=False,
        )
    )
    idx_line_pa = len(fig.data)
    fig.add_trace(
        go.Scatter(
            name="Passivo Exigível",
            x=xs_num,
            y=passivos,
            mode="lines",
            connectgaps=False,
            line=dict(color=cor_passivo, width=2.5 if dark else 2.0),
            marker=dict(color=cor_passivo),
            fill="none",
            hovertext=hv_pa,
            hovertemplate="%{hovertext}<extra></extra>",
            showlegend=False,
        )
    )

    # 3. Marcadores discretos apenas nos marcos-chave (pico do PL + competência selecionada)
    validos = [i for i, a in enumerate(ativos) if a is not None]
    idx_pico_pl = max(validos, key=lambda i: float(pls[i] or 0.0)) if validos else None
    if idx_pico_pl is not None and float(pls[idx_pico_pl] or 0.0) <= 0.0:
        idx_pico_pl = None
    idx_sel = comps.index(competencia_sel) if (competencia_sel and competencia_sel in comps and ativos[comps.index(competencia_sel)] is not None) else (validos[-1] if validos else None)

    marcos_idx: List[int] = []
    for cand in (idx_pico_pl, idx_sel):
        if cand is not None and cand not in marcos_idx:
            marcos_idx.append(cand)
    marker_specs: List[Tuple[int, str]] = []
    if marcos_idx:
        marker_specs.append((len(fig.data), cor_ativo))
        fig.add_trace(
            go.Scatter(
                x=marcos_idx,
                y=[ativos[i] for i in marcos_idx],
                mode="markers",
                line=dict(color=cor_ativo, width=0),
                marker=dict(color=cor_ativo, size=9 if dark else 8, line=dict(color=cor_card, width=1.4)),
                fill="none",
                hoverinfo="skip",
                showlegend=False,
            )
        )
        marker_specs.append((len(fig.data), cor_passivo))
        fig.add_trace(
            go.Scatter(
                x=marcos_idx,
                y=[passivos[i] for i in marcos_idx],
                mode="markers",
                line=dict(color=cor_passivo, width=0),
                marker=dict(color=cor_passivo, size=9 if dark else 8, line=dict(color=cor_card, width=1.4)),
                fill="none",
                hoverinfo="skip",
                showlegend=False,
            )
        )

    fig.update_layout(height=368, showlegend=False)
    aplicar_tema_plotly(fig)

    # Restaura áreas, curvas puras e marcadores APÓS aplicar_tema_plotly
    # (tema injeta fill='tozeroy' + fillgradient se line.color ou marker.color for None)
    for t_idx, fill_mode, fill_c in area_specs:
        tr = fig.data[t_idx]
        tr.update(
            line=dict(width=0, color="rgba(0,0,0,0)"),
            fill=fill_mode,
            fillcolor=fill_c,
            fillgradient=None,
            hoverinfo="skip",
            hovertemplate=None,
            showlegend=False,
        )
    fig.data[idx_line_at].update(
        line=dict(color=cor_ativo, width=3.0 if dark else 2.5),
        fill="none",
        fillcolor="rgba(0,0,0,0)",
        fillgradient=None,
        hovertemplate="%{hovertext}<extra></extra>",
    )
    fig.data[idx_line_pa].update(
        line=dict(color=cor_passivo, width=2.5 if dark else 2.0),
        fill="none",
        fillcolor="rgba(0,0,0,0)",
        fillgradient=None,
        hovertemplate="%{hovertext}<extra></extra>",
    )
    for m_idx, m_cor in marker_specs:
        fig.data[m_idx].update(
            mode="markers",
            line=dict(color=m_cor, width=0),
            marker=dict(color=m_cor, size=9 if dark else 8, line=dict(color=cor_card, width=1.4)),
            fill="none",
            fillcolor="rgba(0,0,0,0)",
            fillgradient=None,
            hoverinfo="skip",
            hovertemplate=None,
            showlegend=False,
        )

    # 4. Faixas verticais "Sem PDF" nas lacunas detectadas dinamicamente
    for g_idx in lacunas:
        fig.add_vrect(
            x0=g_idx - 0.42,
            x1=g_idx + 0.42,
            fillcolor=fill_gap,
            line_width=0,
            layer="below",
        )
        fig.add_annotation(
            x=g_idx,
            y=1.01,
            xref="x",
            yref="paper",
            yanchor="bottom",
            xanchor="center",
            text="Sem PDF",
            showarrow=False,
            font=dict(color=cor_muted, size=9),
        )

    vals_at = [float(v) for v in ativos if v is not None]
    vals_pa = [float(v) for v in passivos if v is not None]
    y_max = max(vals_at + vals_pa + [1.0]) * 1.12

    # 5. Callout dinâmico do Pico do PL + watermarks discretos no maior segmento contíguo
    anc_side = "left"
    if idx_pico_pl is not None:
        a_pk = float(ativos[idx_pico_pl] or 0.0)
        p_pk = float(passivos[idx_pico_pl] or 0.0)
        pl_pk = float(pls[idx_pico_pl] or (a_pk - p_pk))
        pl_pk_pct = (pl_pk / a_pk * 100.0) if a_pk > 1e-9 else 0.0
        fig.add_annotation(
            x=idx_pico_pl,
            y=a_pk,
            xref="x",
            yref="y",
            ax=idx_pico_pl,
            ay=p_pk,
            axref="x",
            ayref="y",
            text="",
            showarrow=True,
            arrowhead=2,
            arrowside="start+end",
            arrowcolor=cor_ativo,
            arrowwidth=1.4,
        )
        anc_side = "right" if idx_pico_pl > len(comps) * 0.72 else "left"
        x_off = -0.35 if anc_side == "right" else 0.35
        fig.add_annotation(
            x=idx_pico_pl + x_off,
            y=(a_pk + p_pk) / 2.0,
            xref="x",
            yref="y",
            xanchor=anc_side,
            yanchor="middle",
            align="left" if anc_side == "left" else "right",
            text=f"<b>Pico do PL ({xs_lbl[idx_pico_pl]})</b><br>{fmt_moeda_compacta(pl_pk, com_prefixo=True)} ({_fmt_pct(pl_pk_pct, casas=0)} do Ativo)",
            showarrow=False,
            font=dict(color=cor_pl_txt, size=9.5),
            bgcolor=_hex_to_rgba(cor_card, 0.90),
            bordercolor=cor_borda,
            borderwidth=1,
            borderpad=3,
        )

    if segmentos:
        maior_seg = max(segmentos, key=len)
        if len(maior_seg) >= 5:
            mid = maior_seg[len(maior_seg) // 2]
            p_m = float(passivos[mid] or 0.0)
            x_wm_pl: Optional[int] = mid
            if idx_pico_pl is not None:
                x_pk_box = idx_pico_pl + (2.4 if anc_side == "left" else -2.4)
                if abs(mid - x_pk_box) < 5.5:
                    n_seg = len(maior_seg)
                    pos_dir = int(n_seg * 0.78)
                    if idx_pico_pl in maior_seg:
                        pos_dir = max(pos_dir, (idx_pico_pl - maior_seg[0]) + 8)
                    cand_dir = maior_seg[min(n_seg - 3, max(0, pos_dir))]
                    cand_esq = maior_seg[min(n_seg - 1, max(2, int(n_seg * 0.22)))]
                    preferido, alternativo = (
                        (cand_dir, cand_esq) if anc_side == "left" else (cand_esq, cand_dir)
                    )
                    melhor = (
                        preferido
                        if abs(preferido - x_pk_box) >= abs(alternativo - x_pk_box)
                        else alternativo
                    )
                    x_wm_pl = melhor if abs(melhor - x_pk_box) >= 4.8 else None

            if x_wm_pl is not None:
                a_wm = float(ativos[x_wm_pl] or 0.0)
                p_wm = float(passivos[x_wm_pl] or 0.0)
                if (a_wm - p_wm) > y_max * 0.10:
                    fig.add_annotation(
                        x=x_wm_pl,
                        y=(a_wm + p_wm) / 2.0,
                        xref="x",
                        yref="y",
                        text="PATRIMÔNIO LÍQUIDO (COLCHÃO)",
                        showarrow=False,
                        font=dict(color=_hex_to_rgba(cor_pl_txt, 0.60), size=9.5),
                    )
            fig.add_annotation(
                x=mid,
                y=p_m * 0.50,
                xref="x",
                yref="y",
                text="PASSIVO EXIGÍVEL (PC + PNC)",
                showarrow=False,
                font=dict(color=_hex_to_rgba(cor_passivo, 0.65), size=9.5),
            )

    # 6. Rótulos diretos na margem direita (sem legenda inferior)
    if validos:
        i_ref = idx_sel if idx_sel is not None else validos[-1]
        a_f = float(ativos[i_ref] or 0.0)
        p_f = float(passivos[i_ref] or 0.0)
        pl_f = float(pls[i_ref] if pls[i_ref] is not None else (a_f - p_f))
        pl_f_pct = (pl_f / a_f * 100.0) if a_f > 1e-9 else 0.0
        pa_f_pct = (p_f / a_f * 100.0) if a_f > 1e-9 else 0.0
        var_pk_txt = ""
        if idx_pico_pl is not None and float(pls[idx_pico_pl] or 0.0) > 1e-9 and idx_pico_pl != i_ref:
            pl_pk_v = float(pls[idx_pico_pl] or 0.0)
            var_pk = ((pl_f - pl_pk_v) / pl_pk_v) * 100.0
            var_pk_txt = f"<br>{_fmt_pct(var_pk, casas=0, com_sinal=True)} vs pico ({xs_lbl[idx_pico_pl]})"

        y_raw = [a_f, (a_f + p_f) / 2.0, p_f]
        y_adj = _afastar_posicoes_verticais(y_raw, min_sep=y_max * 0.145, y_min=y_max * 0.08, y_max=y_max * 0.94)
        fig.add_annotation(
            x=1.015,
            y=y_adj[0],
            xref="paper",
            yref="y",
            xanchor="left",
            yanchor="middle",
            text=f"<b>Ativo Total</b><br>{fmt_moeda_compacta(a_f, com_prefixo=True)}",
            showarrow=False,
            font=dict(color=cor_ativo, size=10),
            align="left",
        )
        fig.add_annotation(
            x=1.015,
            y=y_adj[1],
            xref="paper",
            yref="y",
            xanchor="left",
            yanchor="middle",
            text=f"<b>Colchão de PL</b>: {fmt_moeda_compacta(pl_f, com_prefixo=True)} ({_fmt_pct(pl_f_pct, casas=0)}){var_pk_txt}",
            showarrow=False,
            font=dict(color=cor_pl_txt if pl_f >= 0 else cor_passivo, size=9.5),
            bgcolor=_hex_to_rgba(MINT if pl_f >= 0 else DANGER, 0.18 if dark else 0.22),
            bordercolor=cor_pl_txt if pl_f >= 0 else cor_passivo,
            borderwidth=1,
            borderpad=3,
            align="left",
        )
        fig.add_annotation(
            x=1.015,
            y=y_adj[2],
            xref="paper",
            yref="y",
            xanchor="left",
            yanchor="middle",
            text=f"<b>Passivo Exigível</b><br>{fmt_moeda_compacta(p_f, com_prefixo=True)} ({_fmt_pct(pa_f_pct, casas=0)})",
            showarrow=False,
            font=dict(color=cor_passivo, size=10),
            align="left",
        )

    tv, tt = _ticks_eixo_x_espacados(xs_lbl, passo=4)
    fig.update_layout(
        margin=dict(t=30, b=34, l=72, r=204),
        showlegend=False,
        xaxis=dict(
            range=[-0.5, max(len(comps) - 0.5, 0.5)],
            tickvals=tv,
            ticktext=tt,
            tickangle=0,
            showgrid=False,
        ),
        yaxis=dict(
            title="",
            range=[0.0, y_max],
            tickprefix="R$ ",
            showgrid=True,
        ),
    )
    _desativar_spikes_e_hover_unico(fig)
    return fig


def construir_fig_liquidez_giro(
    df_serie: pd.DataFrame,
    *,
    competencia_sel: Optional[str] = None,
) -> go.Figure:
    """Painel sincronizado 2 andares: Liquidez Corrente/Seca acima + Barras de CCL abaixo."""
    dark = _theme_type() == "dark"
    cor_lc = MINT_BRIGHT if dark else FOREST
    cor_ls = MINT if dark else ACCENT
    cor_pos = MINT if dark else ACCENT
    cor_neg = DELTA_NEG_DARK if dark else DANGER
    cor_ref = MUTED_DARK if dark else MUTED
    cor_card = CARD_DARK if dark else CARD
    cor_borda = BORDER_DARK if dark else BORDER
    fill_alert = _hex_to_rgba(DANGER, 0.10 if dark else 0.06)
    fill_folga = _hex_to_rgba(MINT, 0.20 if dark else 0.28)
    fill_gap = _hex_to_rgba(cor_ref, 0.08)

    df_exp = _expandir_serie_com_lacunas(df_serie)
    if df_exp.empty:
        fig_v = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08, row_heights=[0.60, 0.40])
        aplicar_tema_plotly(fig_v)
        fig_v.update_layout(showlegend=False, height=464)
        _desativar_spikes_e_hover_unico(fig_v)
        return fig_v

    comps = [str(c) for c in df_exp["competencia"].tolist()]
    xs_lbl = [_fmt_comp_curto(c) for c in comps]
    xs_num = list(range(len(comps)))
    lcs = _col_com_none(df_exp, "liquidez_corrente")
    lss = _col_com_none(df_exp, "liquidez_seca")
    lis = _col_com_none(df_exp, "liquidez_imediata")
    ccls = _col_com_none(df_exp, "ccl")
    acs = _col_com_none(df_exp, "ativo_circulante")
    pcs = _col_com_none(df_exp, "passivo_circulante")
    segmentos, lacunas = _segmentar_blocos_contiguos(df_exp, "liquidez_corrente")

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        row_heights=[0.60, 0.40],
    )

    area_specs: List[Tuple[int, str, str]] = []
    # Sombreamento verde suave acima de 1,00× nos segmentos contíguos (row=1)
    for seg in segmentos:
        sx = [xs_num[i] for i in seg]
        s_base = [1.0] * len(seg)
        s_top = [max(float(lcs[i] or 0.0), 1.0) for i in seg]
        area_specs.append((len(fig.data), "none", "rgba(0,0,0,0)"))
        fig.add_trace(
            go.Scatter(
                x=sx,
                y=s_base,
                mode="lines",
                line=dict(width=0, color="rgba(0,0,0,0)"),
                marker=dict(color="rgba(0,0,0,0)"),
                fill="none",
                hoverinfo="skip",
                showlegend=False,
            ),
            row=1,
            col=1,
        )
        area_specs.append((len(fig.data), "tonexty", fill_folga))
        fig.add_trace(
            go.Scatter(
                x=sx,
                y=s_top,
                mode="lines",
                line=dict(width=0, color="rgba(0,0,0,0)"),
                marker=dict(color="rgba(0,0,0,0)"),
                fill="tonexty",
                fillcolor=fill_folga,
                hoverinfo="skip",
                showlegend=False,
            ),
            row=1,
            col=1,
        )

    hv_lc: List[str] = []
    hv_ls: List[str] = []
    hv_ccl: List[str] = []
    for comp, lc, ls, li, ccl, ac, pc in zip(comps, lcs, lss, lis, ccls, acs, pcs):
        lbl_c = _fmt_comp_br(comp)
        if lc is None:
            hv_lc.append(f"<b>{lbl_c}</b><br>Sem balancete (PDF pendente)")
            hv_ls.append(f"<b>{lbl_c}</b><br>Sem balancete (PDF pendente)")
            hv_ccl.append(f"<b>{lbl_c}</b><br>Sem balancete (PDF pendente)")
        else:
            extra = (
                f"<br>Liquidez Imediata: {_fmt_ratio(li)}"
                f"<br>CCL (AC − PC): {fmt_moeda_tesouraria(ccl)}"
            )
            hv_lc.append(f"<b>{lbl_c}</b><br>Liquidez Corrente: {_fmt_ratio(lc)}{extra}")
            hv_ls.append(f"<b>{lbl_c}</b><br>Liquidez Seca: {_fmt_ratio(ls)}{extra}")
            hv_ccl.append(
                f"<b>{lbl_c}</b><br>CCL (AC − PC): {fmt_moeda_tesouraria(ccl)}"
                f"<br>AC: {fmt_moeda_tesouraria(ac)} · PC: {fmt_moeda_tesouraria(pc)}"
                f"<br>LC: {_fmt_ratio(lc)} · LS: {_fmt_ratio(ls)} · LI: {_fmt_ratio(li)}"
            )

    idx_lc = len(fig.data)
    fig.add_trace(
        go.Scatter(
            name="Liquidez Corrente",
            x=xs_num,
            y=lcs,
            mode="lines",
            connectgaps=False,
            line=dict(color=cor_lc, width=3.0 if dark else 2.5),
            marker=dict(color=cor_lc),
            fill="none",
            hovertext=hv_lc,
            hovertemplate="%{hovertext}<extra></extra>",
            showlegend=False,
        ),
        row=1,
        col=1,
    )
    idx_ls = len(fig.data)
    fig.add_trace(
        go.Scatter(
            name="Liquidez Seca",
            x=xs_num,
            y=lss,
            mode="lines",
            connectgaps=False,
            line=dict(color=cor_ls, width=1.8, dash="dash"),
            marker=dict(color=cor_ls),
            fill="none",
            hovertext=hv_ls,
            hovertemplate="%{hovertext}<extra></extra>",
            showlegend=False,
        ),
        row=1,
        col=1,
    )

    validos = [i for i, v in enumerate(lcs) if v is not None]
    idx_pico_lc = max(validos, key=lambda i: float(lcs[i] or 0.0)) if validos else None
    idx_cruz: Optional[int] = None
    esteve_acima = False
    for i in validos:
        v = float(lcs[i] or 0.0)
        if v >= 1.0:
            esteve_acima = True
        elif esteve_acima and v < 1.0:
            idx_cruz = i
            break
    idx_sel = (
        comps.index(competencia_sel)
        if (competencia_sel and competencia_sel in comps and lcs[comps.index(competencia_sel)] is not None)
        else (validos[-1] if validos else None)
    )

    # Marcadores apenas nos marcos (pico, cruzamento, selecionado)
    marker_specs_lq: List[Tuple[int, str]] = []
    if idx_pico_lc is not None:
        marker_specs_lq.append((len(fig.data), cor_lc))
        fig.add_trace(
            go.Scatter(
                x=[idx_pico_lc],
                y=[lcs[idx_pico_lc]],
                mode="markers",
                line=dict(color=cor_lc, width=0),
                marker=dict(color=cor_lc, size=9 if dark else 8, line=dict(color=cor_card, width=1.4)),
                fill="none",
                hoverinfo="skip",
                showlegend=False,
            ),
            row=1,
            col=1,
        )
    if idx_cruz is not None:
        marker_specs_lq.append((len(fig.data), cor_neg))
        fig.add_trace(
            go.Scatter(
                x=[idx_cruz],
                y=[lcs[idx_cruz]],
                mode="markers",
                line=dict(color=cor_neg, width=0),
                marker=dict(color=cor_neg, size=9 if dark else 8, line=dict(color=cor_card, width=1.4)),
                fill="none",
                hoverinfo="skip",
                showlegend=False,
            ),
            row=1,
            col=1,
        )
    if idx_sel is not None:
        cor_sel_mk = cor_neg if float(lcs[idx_sel] or 0.0) < 1.0 else cor_lc
        marker_specs_lq.append((len(fig.data), cor_sel_mk))
        fig.add_trace(
            go.Scatter(
                x=[idx_sel],
                y=[lcs[idx_sel]],
                mode="markers",
                line=dict(color=cor_sel_mk, width=0),
                marker=dict(color=cor_sel_mk, size=9 if dark else 8, line=dict(color=cor_card, width=1.4)),
                fill="none",
                hoverinfo="skip",
                showlegend=False,
            ),
            row=1,
            col=1,
        )

    # Row 2 — Barras de CCL coloridas por sinal
    bar_colors = [
        (cor_pos if (v is not None and v >= 0.0) else cor_neg) if v is not None else "rgba(0,0,0,0)"
        for v in ccls
    ]
    idx_bar_ccl = len(fig.data)
    fig.add_trace(
        go.Bar(
            name="CCL (AC − PC)",
            x=xs_num,
            y=[v if v is not None else 0.0 for v in ccls],
            marker=dict(color=bar_colors, line=dict(width=0)),
            hovertext=hv_ccl,
            hovertemplate="%{hovertext}<extra></extra>",
            showlegend=False,
        ),
        row=2,
        col=1,
    )

    fig.update_layout(height=464, showlegend=False)
    aplicar_tema_plotly(fig)

    # Restaura propriedades após aplicar_tema_plotly
    # (tema injeta fill='tozeroy' + fillgradient se line.color ou marker.color for None)
    for t_idx, fill_mode, fill_c in area_specs:
        tr = fig.data[t_idx]
        tr.update(
            line=dict(width=0, color="rgba(0,0,0,0)"),
            fill=fill_mode,
            fillcolor=fill_c,
            fillgradient=None,
            hoverinfo="skip",
            hovertemplate=None,
            showlegend=False,
        )
    fig.data[idx_lc].update(
        line=dict(color=cor_lc, width=3.0 if dark else 2.5),
        fill="none",
        fillcolor="rgba(0,0,0,0)",
        fillgradient=None,
        hovertemplate="%{hovertext}<extra></extra>",
    )
    fig.data[idx_ls].update(
        line=dict(color=cor_ls, width=1.8, dash="dash"),
        fill="none",
        fillcolor="rgba(0,0,0,0)",
        fillgradient=None,
        hovertemplate="%{hovertext}<extra></extra>",
    )
    for m_idx, m_cor in marker_specs_lq:
        fig.data[m_idx].update(
            mode="markers",
            line=dict(color=m_cor, width=0),
            marker=dict(color=m_cor, size=9 if dark else 8, line=dict(color=cor_card, width=1.4)),
            fill="none",
            fillcolor="rgba(0,0,0,0)",
            fillgradient=None,
            hoverinfo="skip",
            hovertemplate=None,
            showlegend=False,
        )
    fig.data[idx_bar_ccl].update(marker=dict(color=bar_colors, line=dict(width=0)), hovertemplate="%{hovertext}<extra></extra>")

    # Faixas verticais sincronizadas nos meses de lacuna (cobrindo os 2 andares)
    for g_idx in lacunas:
        fig.add_vrect(
            x0=g_idx - 0.42,
            x1=g_idx + 0.42,
            fillcolor=fill_gap,
            line_width=0,
            layer="below",
            yref="paper",
            y0=0.0,
            y1=1.0,
        )
        fig.add_annotation(
            x=g_idx,
            y=1.01,
            xref="x",
            yref="paper",
            yanchor="bottom",
            xanchor="center",
            text="Sem PDF",
            showarrow=False,
            font=dict(color=cor_ref, size=9),
        )

    # Row 1: faixa de alerta abaixo de 1,00× + linha + anotação à esquerda
    fig.add_hrect(y0=0.0, y1=1.0, fillcolor=fill_alert, line_width=0, layer="below", row=1, col=1)
    fig.add_hline(y=1.0, line_dash="dash", line_color=cor_ref, line_width=1.4, row=1, col=1)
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
    # Row 2: linha zero + rótulo discreto superior esquerdo
    fig.add_hline(y=0.0, line_dash="solid", line_color=cor_ref, line_width=1.1, row=2, col=1)
    fig.add_annotation(
        x=0.01,
        y=0.96,
        xref="paper",
        yref="y2 domain",
        xanchor="left",
        yanchor="top",
        text="CCL = AC − PC",
        showarrow=False,
        font=dict(color=cor_ref, size=9.5),
    )

    vals_liq = [float(v) for v in (lcs + lss + [1.0]) if v is not None]
    y1_max = max(vals_liq) * 1.24 if vals_liq else 1.6
    vals_ccl = [float(v) for v in ccls if v is not None]
    ccl_min = min(vals_ccl + [0.0])
    ccl_max = max(vals_ccl + [0.0])
    ccl_span = max(ccl_max - ccl_min, 1000.0)
    y2_lo = ccl_min - ccl_span * 0.16
    y2_hi = ccl_max + ccl_span * 0.22

    if idx_pico_lc is not None:
        fig.add_annotation(
            x=idx_pico_lc,
            y=float(lcs[idx_pico_lc] or 0.0),
            xref="x",
            yref="y",
            ax=18,
            ay=-22,
            axref="pixel",
            ayref="pixel",
            showarrow=True,
            arrowhead=0,
            arrowcolor=cor_lc,
            arrowwidth=1.1,
            text=f"<b>Pico: {_fmt_ratio(lcs[idx_pico_lc])}</b> ({xs_lbl[idx_pico_lc]})",
            font=dict(color=cor_lc, size=9.5),
            bgcolor=_hex_to_rgba(cor_card, 0.90),
            bordercolor=cor_borda,
            borderwidth=1,
            borderpad=2,
        )
    if idx_cruz is not None:
        fig.add_annotation(
            x=idx_cruz,
            y=float(lcs[idx_cruz] or 0.0),
            xref="x",
            yref="y",
            ax=-46,
            ay=-34,
            axref="pixel",
            ayref="pixel",
            showarrow=True,
            arrowhead=2,
            arrowcolor=cor_neg,
            arrowwidth=1.4,
            text=f"<b>Cruzou &lt; 1,00× em {xs_lbl[idx_cruz]}</b>",
            font=dict(color=cor_neg, size=9.5),
            bgcolor=_hex_to_rgba(cor_card, 0.92),
            bordercolor=cor_neg,
            borderwidth=1,
            borderpad=2,
        )

    # Rótulos diretos na margem direita (sem legenda inferior)
    if idx_sel is not None:
        lc_v = float(lcs[idx_sel] or 0.0)
        ls_v = float(lss[idx_sel] or 0.0)
        y_l_adj = _afastar_posicoes_verticais([lc_v, ls_v], min_sep=y1_max * 0.16, y_min=y1_max * 0.08, y_max=y1_max * 0.92)
        tag_lc = " (alerta)" if lc_v < 1.0 else ""
        fig.add_annotation(
            x=1.015,
            y=y_l_adj[0],
            xref="paper",
            yref="y",
            xanchor="left",
            yanchor="middle",
            text=f"<b>Liquidez Corrente</b><br>{_fmt_ratio(lc_v)}{tag_lc}",
            showarrow=False,
            font=dict(color=cor_neg if lc_v < 1.0 else cor_lc, size=9.5),
            align="left",
        )
        fig.add_annotation(
            x=1.015,
            y=y_l_adj[1],
            xref="paper",
            yref="y",
            xanchor="left",
            yanchor="middle",
            text=f"<b>Liquidez Seca</b><br>{_fmt_ratio(ls_v)} (sem estoque)",
            showarrow=False,
            font=dict(color=cor_ls, size=9.5),
            align="left",
        )
        ccl_v = float(ccls[idx_sel] or 0.0)
        fig.add_annotation(
            x=1.015,
            y=ccl_v,
            xref="paper",
            yref="y2",
            xanchor="left",
            yanchor="middle",
            text=f"<b>CCL ({xs_lbl[idx_sel]})</b><br>{fmt_moeda_compacta(ccl_v, com_prefixo=True)}",
            showarrow=False,
            font=dict(color=cor_neg if ccl_v < 0 else cor_pos, size=9.5),
            align="left",
        )

    tv, tt = _ticks_eixo_x_espacados(xs_lbl, passo=4)
    fig.update_layout(
        margin=dict(t=28, b=34, l=72, r=180),
        showlegend=False,
        xaxis=dict(range=[-0.5, max(len(comps) - 0.5, 0.5)], showgrid=False, showticklabels=False),
        xaxis2=dict(
            range=[-0.5, max(len(comps) - 0.5, 0.5)],
            tickvals=tv,
            ticktext=tt,
            tickangle=0,
            showgrid=False,
        ),
        yaxis=dict(range=[0.0, y1_max], ticksuffix="×", showgrid=True),
        yaxis2=dict(range=[y2_lo, y2_hi], tickprefix="R$ ", showgrid=True),
    )
    _desativar_spikes_e_hover_unico(fig)
    return fig


def construir_fig_composicao_balanco(
    row: Dict[str, Any],
    *,
    competencia_label: str = "",
) -> go.Figure:
    """Balanço em 'T' vertical espelhado com rótulos laterais sem colisão e ponte de giro AC × PC."""
    dark = _theme_type() == "dark"
    cor_borda_seg = BG_DARK if dark else CARD
    cor_dark_txt = TEXT_DARK if dark else TEXT
    cor_card = CARD_DARK if dark else CARD
    cor_borda = BORDER_DARK if dark else BORDER
    cor_muted = MUTED_DARK if dark else MUTED
    cor_neg = DANGER
    cor_pl_neg_txt = DELTA_NEG_DARK if dark else DANGER
    cor_pos = MINT if dark else ACCENT

    comp_lbl = competencia_label or _fmt_comp_br(str(row.get("competencia") or ""))
    at = _float_seguro(row.get("ativo_total"))
    ac = max(0.0, _float_seguro(row.get("ativo_circulante")))
    anc = max(0.0, _float_seguro(row.get("ativo_nao_circulante")))
    pc = max(0.0, _float_seguro(row.get("passivo_circulante")))

    disp = max(0.0, _float_seguro(row.get("disponibilidades")))
    rec = max(0.0, _float_seguro(row.get("contas_receber")))
    est = max(0.0, _float_seguro(row.get("estoques")))
    cred_trib = max(0.0, _float_seguro(row.get("creditos_tributarios")))
    outros_ac = max(0.0, ac - (disp + rec + est + cred_trib))

    forn = max(0.0, _float_seguro(row.get("fornecedores")))
    obrig_tt = max(0.0, _float_seguro(row.get("obrigacoes_trabalhistas")) + _float_seguro(row.get("obrigacoes_tributarias")))
    emp_tot = max(0.0, _float_seguro(row.get("emprestimos_totais")))
    pass_tot = max(0.0, _float_seguro(row.get("passivo_total")))
    outros_pass = max(0.0, pass_tot - (forn + obrig_tt + emp_tot))
    pl_aj = _float_seguro(row.get("pl_ajustado"))
    pl_pos = max(0.0, pl_aj)

    # Ordem topo → base (liquidez no Ativo; exigibilidade no Passivo + PL)
    # Paridade semântica estrita Light ↔ Dark: mesma família de cor nos dois temas
    blocos_ativo = [
        ("Disponibilidades", "Disponib.", disp, MINT_BRIGHT if dark else MINT, BG_DARK if dark else TEXT),
        ("Clientes / Cartões", "Clientes/Cartões", rec, _hex_to_rgba(MINT, 0.65) if dark else _hex_to_rgba(ACCENT, 0.72), BG_DARK if dark else CARD),
        ("Estoques", "Estoques", est, ACCENT if dark else FOREST, TEXT_DARK if dark else CARD),
        ("Créditos Tributários", "Créd. Trib.", cred_trib, MINT_SOFT_DARK if dark else MINT_SOFT, cor_dark_txt),
        ("Outros AC", "Outros AC", outros_ac, _hex_to_rgba(cor_muted, 0.45), cor_dark_txt),
        ("Imobilizado / ANC", "Imobilizado/ANC", anc, _hex_to_rgba(MUTED_DARK, 0.45) if dark else _hex_to_rgba(MUTED, 0.58), TEXT_DARK if dark else CARD),
    ]
    blocos_pass = [
        ("Fornecedores", "Fornecedores", forn, _hex_to_rgba(DANGER, 0.88) if dark else DANGER, TEXT_DARK if dark else CARD),
        ("Obrig. Trab. & Trib.", "Obrig. Trab./Trib.", obrig_tt, _hex_to_rgba(AMBER, 0.85 if dark else 0.78), BG_DARK if dark else TEXT),
        ("Empréstimos (CP + LP)", "Empréstimos", emp_tot, _hex_to_rgba(DANGER, 0.48 if dark else 0.50), TEXT_DARK if dark else TEXT),
        ("Credores / Outros Pass.", "Credores/Outros", outros_pass, BORDER_DARK if dark else _hex_to_rgba(MUTED, 0.45), cor_dark_txt),
        ("PL Ajustado", "PL Ajustado", pl_pos, MINT if dark else ACCENT, BG_DARK if dark else CARD),
    ]

    soma_at = sum(v for _, _, v, _, _ in blocos_ativo)
    soma_pp = sum(v for _, _, v, _, _ in blocos_pass)
    total_scale = max(soma_at, soma_pp, at, 1.0)

    x_at, x_pp, bar_w = 3.6, 6.4, 1.48
    fig = go.Figure()

    lbl_specs_at: List[Tuple[float, str, str, float]] = []
    lbl_specs_pp: List[Tuple[float, str, str, float]] = []

    y_cur = total_scale
    for nome, curto, val, cor, txt_cor in blocos_ativo:
        if val <= 0.01:
            continue
        base_y = y_cur - val
        pct = (val / max(total_scale, 1e-9)) * 100.0
        txt_in = f"<b>{_fmt_pct(pct, casas=0)}</b>" if pct >= 10.0 else ""
        hv = (
            f"<b>{nome}</b> (Aplicação / Ativo)<br>"
            f"Competência: {comp_lbl}<br>"
            f"Valor: {fmt_moeda_tesouraria(val)} ({_fmt_pct(pct)} do Ativo)"
        )
        fig.add_trace(
            go.Bar(
                name=nome,
                x=[x_at],
                y=[val],
                base=[base_y],
                width=[bar_w],
                text=[txt_in],
                textposition="inside",
                insidetextanchor="middle",
                textfont=dict(color=txt_cor, size=10.5),
                marker=dict(color=cor, line=dict(color=cor_borda_seg, width=1.1)),
                hovertext=[hv],
                hovertemplate="%{hovertext}<extra></extra>",
                showlegend=False,
            )
        )
        y_mid = base_y + val / 2.0
        lbl_specs_at.append((y_mid, f"{curto} · {fmt_moeda_compacta(val, com_prefixo=True)} ({_fmt_pct(pct, casas=0)})", cor_dark_txt, base_y + val / 2.0))
        y_cur = base_y

    y_cur = total_scale
    for nome, curto, val, cor, txt_cor in blocos_pass:
        if val <= 0.01:
            continue
        base_y = y_cur - val
        pct = (val / max(total_scale, 1e-9)) * 100.0
        txt_in = f"<b>{_fmt_pct(pct, casas=0)}</b>" if pct >= 10.0 else ""
        hv = (
            f"<b>{nome}</b> (Origem / Passivo + PL)<br>"
            f"Competência: {comp_lbl}<br>"
            f"Valor: {fmt_moeda_tesouraria(val)} ({_fmt_pct(pct)} do Total)"
        )
        fig.add_trace(
            go.Bar(
                name=nome,
                x=[x_pp],
                y=[val],
                base=[base_y],
                width=[bar_w],
                text=[txt_in],
                textposition="inside",
                insidetextanchor="middle",
                textfont=dict(color=txt_cor, size=10.5),
                marker=dict(color=cor, line=dict(color=cor_borda_seg, width=1.1)),
                hovertext=[hv],
                hovertemplate="%{hovertext}<extra></extra>",
                showlegend=False,
            )
        )
        y_mid = base_y + val / 2.0
        lbl_specs_pp.append((y_mid, f"{curto} · {fmt_moeda_compacta(val, com_prefixo=True)} ({_fmt_pct(pct, casas=0)})", cor_dark_txt, y_mid))
        y_cur = base_y

    fig.update_layout(barmode="overlay", height=376, showlegend=False)
    aplicar_tema_plotly(fig)

    # Restaura cantos retos (marker_cornerradius=0) e hovertemplate PT-BR após aplicar_tema_plotly
    for tr in fig.data:
        try:
            tr.update(marker_cornerradius=0)
        except Exception:
            pass
        tr.update(hovertemplate="%{hovertext}<extra></extra>")

    # Cabeçalhos das 2 colunas
    fig.add_annotation(
        x=x_at,
        y=total_scale * 1.035,
        xref="x",
        yref="y",
        yanchor="bottom",
        text=f"<b>APLICAÇÃO (ATIVO)</b><br>{fmt_moeda_compacta(at, com_prefixo=True)} · 100%",
        showarrow=False,
        font=dict(color=MINT_BRIGHT if dark else FOREST, size=10),
        align="center",
    )
    fig.add_annotation(
        x=x_pp,
        y=total_scale * 1.035,
        xref="x",
        yref="y",
        yanchor="bottom",
        text=f"<b>ORIGEM (PASSIVO + PL)</b><br>{fmt_moeda_compacta(soma_pp, com_prefixo=True)} · 100%",
        showarrow=False,
        font=dict(color=MINT_BRIGHT if dark else FOREST, size=10),
        align="center",
    )

    # Rótulos laterais com afastamento vertical mínimo (ZERO colisão mesmo com fatias 1–2%)
    min_sep = total_scale * 0.095
    ys_at_adj = _afastar_posicoes_verticais([s[0] for s in lbl_specs_at], min_sep=min_sep, y_min=total_scale * 0.04, y_max=total_scale * 0.99)
    for (y_orig, txt_l, cor_l, _), y_lbl in zip(lbl_specs_at, ys_at_adj):
        fig.add_annotation(
            x=x_at - bar_w / 2.0,
            y=y_orig,
            xref="x",
            yref="y",
            ax=x_at - bar_w / 2.0 - 0.34,
            ay=y_lbl,
            axref="x",
            ayref="y",
            xanchor="right",
            yanchor="middle",
            text=txt_l,
            showarrow=True,
            arrowhead=0,
            arrowcolor=cor_muted,
            arrowwidth=1.0,
            font=dict(color=cor_l, size=9.5),
            align="right",
        )

    ys_pp_adj = _afastar_posicoes_verticais([s[0] for s in lbl_specs_pp], min_sep=min_sep, y_min=total_scale * 0.04, y_max=total_scale * 0.99)
    for (y_orig, txt_l, cor_l, _), y_lbl in zip(lbl_specs_pp, ys_pp_adj):
        fig.add_annotation(
            x=x_pp + bar_w / 2.0,
            y=y_orig,
            xref="x",
            yref="y",
            ax=x_pp + bar_w / 2.0 + 0.34,
            ay=y_lbl,
            axref="x",
            ayref="y",
            xanchor="left",
            yanchor="middle",
            text=txt_l,
            showarrow=True,
            arrowhead=0,
            arrowcolor=cor_muted,
            arrowwidth=1.0,
            font=dict(color=cor_l, size=9.5),
            align="left",
        )

    # Ponte central de Curto Prazo: corte AC vs corte PC
    y_ac_cut = max(0.0, total_scale - ac)
    y_pc_cut = max(0.0, total_scale - pc)
    ccl = ac - pc
    cor_ponte = cor_neg if ccl < 0 else cor_pos
    x_mid = (x_at + x_pp) / 2.0

    fig.add_shape(type="line", xref="x", yref="y", x0=x_at + bar_w / 2.0, x1=x_pp - bar_w / 2.0, y0=y_ac_cut, y1=y_ac_cut, line=dict(color=cor_pos if ccl >= 0 else cor_muted, width=1.2, dash="dash"))
    fig.add_shape(type="line", xref="x", yref="y", x0=x_at + bar_w / 2.0, x1=x_pp - bar_w / 2.0, y0=y_pc_cut, y1=y_pc_cut, line=dict(color=cor_ponte, width=1.2, dash="dash"))
    if abs(y_ac_cut - y_pc_cut) > total_scale * 0.01:
        fig.add_shape(
            type="rect",
            xref="x",
            yref="y",
            x0=x_at + bar_w / 2.0 + 0.08,
            x1=x_pp - bar_w / 2.0 - 0.08,
            y0=min(y_ac_cut, y_pc_cut),
            y1=max(y_ac_cut, y_pc_cut),
            fillcolor=_hex_to_rgba(
                DANGER if ccl < 0 else MINT,
                (0.24 if ccl < 0 else 0.14) if dark else 0.12,
            ),
            line_width=0,
            layer="below",
        )
        fig.add_annotation(
            x=x_mid,
            y=max(y_ac_cut, y_pc_cut),
            xref="x",
            yref="y",
            ax=x_mid,
            ay=min(y_ac_cut, y_pc_cut),
            axref="x",
            ayref="y",
            text="",
            showarrow=True,
            arrowhead=2,
            arrowside="start+end",
            arrowcolor=cor_ponte,
            arrowwidth=1.4,
        )

    pill_txt = (
        f"<b>Descasamento</b><br>CCL {fmt_moeda_compacta(ccl, com_prefixo=True)}"
        if ccl < 0
        else f"<b>Folga de Giro</b><br>CCL +{fmt_moeda_compacta(ccl, com_prefixo=True)}"
    )
    fig.add_annotation(
        x=x_mid,
        y=(y_ac_cut + y_pc_cut) / 2.0,
        xref="x",
        yref="y",
        text=pill_txt,
        showarrow=False,
        font=dict(color=TEXT_DARK if (dark and ccl < 0) else cor_ponte, size=9),
        bgcolor=_hex_to_rgba(DANGER, 0.24) if (dark and ccl < 0) else _hex_to_rgba(cor_card, 0.94),
        bordercolor=_hex_to_rgba(DANGER, 0.70) if (dark and ccl < 0) else cor_ponte,
        borderwidth=1,
        borderpad=3,
        align="center",
    )
    fig.add_annotation(
        x=x_mid,
        y=min(total_scale * 0.90, max(y_ac_cut, y_pc_cut) + total_scale * 0.22),
        xref="x",
        yref="y",
        text=f"AC: {fmt_moeda_compacta(ac, com_prefixo=True)}<br>vs. PC: {fmt_moeda_compacta(pc, com_prefixo=True)}",
        showarrow=False,
        font=dict(color=cor_muted, size=8.5),
        bgcolor=_hex_to_rgba(cor_card, 0.90),
        bordercolor=cor_borda,
        borderwidth=1,
        borderpad=2,
        align="center",
    )

    if pl_aj < -0.005:
        fig.add_annotation(
            x=0.5,
            y=-0.04,
            xref="paper",
            yref="paper",
            showarrow=False,
            text=f"Atenção: PL Ajustado negativo ({fmt_moeda_tesouraria(pl_aj)}) — omitido da barra empilhada.",
            font=dict(color=cor_pl_neg_txt, size=9.5),
        )

    fig.update_layout(
        margin=dict(t=42, b=24, l=10, r=10),
        showlegend=False,
        xaxis=dict(range=[0.0, 10.0], visible=False, showgrid=False),
        yaxis=dict(range=[0.0, total_scale * 1.18], visible=False, showgrid=False),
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
    expand_all: bool = False,
) -> str:
    """Scorecard Patrimonial Comparativo em accordion HTML5 (<details>/<summary>) + CSS Grid."""
    at_atu = max(_float_seguro(row_atual.get("ativo_total")), 1e-9)
    at_cmp = max(_float_seguro(row_comp.get("ativo_total")), 1e-9) if row_comp else 1e-9

    def _trab_trib(r: Optional[Dict[str, Any]]) -> float:
        if not r:
            return 0.0
        return _float_seguro(r.get("obrigacoes_trabalhistas")) + _float_seguro(r.get("obrigacoes_tributarias"))

    def _cmp_val(r: Optional[Dict[str, Any]], key: str) -> float:
        return _float_seguro(r.get(key)) if r else 0.0

    grupos: List[Tuple[str, float, float, bool, str, List[Tuple[str, float, float, bool, str]]]] = [
        (
            "Ativo Circulante",
            _float_seguro(row_atual.get("ativo_circulante")),
            _cmp_val(row_comp, "ativo_circulante"),
            False,
            "Direitos e bens realizáveis no curto prazo (até 12 meses).",
            [
                ("↳ Disponibilidades", _float_seguro(row_atual.get("disponibilidades")), _cmp_val(row_comp, "disponibilidades"), False, "Caixa + Bancos conta movimento, transitórias e aplicações financeiras de curto prazo (1.01.01 + 1.01.02)."),
                ("↳ Clientes / Cartões", _float_seguro(row_atual.get("contas_receber")), _cmp_val(row_comp, "contas_receber"), False, "Contas a receber de clientes manipulados e industrializados (1.01.03)."),
                ("↳ Estoques", _float_seguro(row_atual.get("estoques")), _cmp_val(row_comp, "estoques"), False, "Revenda, matérias-primas e embalagens (1.01.04)."),
                ("↳ Créditos Tributários", _float_seguro(row_atual.get("creditos_tributarios")), _cmp_val(row_comp, "creditos_tributarios"), False, "PIS/COFINS/ICMS/IRPJ/CSLL a recuperar ou restituir (1.01.06 + 1.01.07 + 1.01.08)."),
            ],
        ),
        (
            "Ativo Não Circulante",
            _float_seguro(row_atual.get("ativo_nao_circulante")),
            _cmp_val(row_comp, "ativo_nao_circulante"),
            False,
            "Ativos de longo prazo e imobilizado líquido de depreciação acumulada (1.02).",
            [
                ("↳ Imobilizado (Líq.)", _float_seguro(row_atual.get("imobilizado")), _cmp_val(row_comp, "imobilizado"), False, "Máquinas, móveis, equipamentos, computadores e benfeitorias menos depreciação acumulada (1.02.02)."),
            ],
        ),
        (
            "Passivo Circulante",
            _float_seguro(row_atual.get("passivo_circulante")),
            _cmp_val(row_comp, "passivo_circulante"),
            True,
            "Obrigações exigíveis no curto prazo (até 12 meses, conta 2.01).",
            [
                ("↳ Fornecedores", _float_seguro(row_atual.get("fornecedores")), _cmp_val(row_comp, "fornecedores"), True, "Saldos em aberto com fornecedores operacionais de mercadorias/insumos (2.01.03)."),
                ("↳ Obrig. Trabalhistas & Trib.", _trab_trib(row_atual), _trab_trib(row_comp), True, "Salários, férias, 13º e tributos a pagar (2.01.01 + 2.01.02)."),
                ("↳ Empréstimos CP", _float_seguro(row_atual.get("emprestimos_cp")), _cmp_val(row_comp, "emprestimos_cp"), True, "Parcelas de empréstimos e financiamentos vencíveis no curto prazo (2.01.04)."),
            ],
        ),
        (
            "Passivo Não Circulante",
            _float_seguro(row_atual.get("passivo_nao_circulante")),
            _cmp_val(row_comp, "passivo_nao_circulante"),
            True,
            "Obrigações exigíveis no longo prazo (acima de 12 meses, conta 2.02).",
            [
                ("↳ Empréstimos LP", _float_seguro(row_atual.get("emprestimos_lp")), _cmp_val(row_comp, "emprestimos_lp"), True, "Saldo devedor de empréstimos e financiamentos de longo prazo (2.02.01)."),
            ],
        ),
        (
            "Patrimônio Líquido (Ajustado)",
            _float_seguro(row_atual.get("pl_ajustado")),
            _cmp_val(row_comp, "pl_ajustado"),
            False,
            "PL Contábil + Resultado Aberto do exercício (3 + 4).",
            [
                ("↳ PL Contábil", _float_seguro(row_atual.get("pl_contabil")), _cmp_val(row_comp, "pl_contabil"), False, "Capital social integralizado e reservas de lucros registrados no grupo 3."),
                ("↳ Resultado Aberto (Exerc.)", _float_seguro(row_atual.get("resultado_aberto")), _cmp_val(row_comp, "resultado_aberto"), False, "Resultado acumulado das contas do grupo 4 ainda não encerradas no Patrimônio Líquido."),
            ],
        ),
    ]

    def _celulas_linha(
        nome: str,
        v_atu: float,
        v_cmp: float,
        inv_bom: bool,
        tip: str,
        *,
        com_caret: bool = False,
    ) -> str:
        av_atu = (v_atu / at_atu) * 100.0
        av_cmp = (v_cmp / at_cmp) * 100.0
        dif_r = v_atu - v_cmp
        d_pp = av_atu - av_cmp
        bom = dif_r < -0.005 if inv_bom else dif_r > 0.005
        ruim = dif_r > 0.005 if inv_bom else dif_r < -0.005
        dif_cls = "ef-fc-pos" if bom else ("ef-fc-neg" if ruim else "ef-fc-flat")
        tip_html = _render_tip(tip, align="left")
        caret_html = '<span class="ef-sc-caret" aria-hidden="true">▸</span>' if com_caret else ""
        return (
            f'<div class="ef-sc-cell col-left">{caret_html}<span>{html.escape(nome)}</span> {tip_html}</div>'
            f'<div class="ef-sc-cell"><div class="ef-fc-sc-main">{html.escape(fmt_moeda_tesouraria(v_cmp) if row_comp else "—")}</div>'
            f'<div class="ef-fc-sc-sub">{html.escape(_fmt_pct(av_cmp) + " AT" if row_comp else "—")}</div></div>'
            f'<div class="ef-sc-cell"><div class="ef-fc-sc-main">{html.escape(fmt_moeda_tesouraria(v_atu))}</div>'
            f'<div class="ef-fc-sc-sub">{html.escape(_fmt_pct(av_atu))} AT</div></div>'
            f'<div class="ef-sc-cell"><div class="ef-fc-sc-main {dif_cls}">{html.escape(_delta_r_fmt(dif_r) if row_comp else "—")}</div>'
            f'<div class="ef-fc-sc-sub">{html.escape(_fmt_pp(d_pp) if row_comp else "—")}</div></div>'
        )

    open_attr = " open" if expand_all else ""
    grupos_html: List[str] = []
    for g_nome, g_atu, g_cmp, g_inv, g_tip, subs in grupos:
        summary_html = (
            '<summary class="ef-sc-row is-group">'
            f"{_celulas_linha(g_nome, g_atu, g_cmp, g_inv, g_tip, com_caret=True)}"
            "</summary>"
        )
        sub_rows = [
            f'<div class="ef-sc-row is-sub">{_celulas_linha(s_nome, s_atu, s_cmp, s_inv, s_tip)}</div>'
            for s_nome, s_atu, s_cmp, s_inv, s_tip in subs
        ]
        grupos_html.append(
            f'<details class="ef-sc-group"{open_attr}>'
            f"{summary_html}"
            f'<div class="ef-sc-body">{"".join(sub_rows)}</div>'
            "</details>"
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
        '<div class="ef-fc-scorecard ef-sc-accordion">'
        '<div class="ef-sc-head">'
        '<div class="ef-sc-cell col-left">Grupo / Conta-Chave</div>'
        f'<div class="ef-sc-cell">{html.escape(label_comp or "Comp.")} {th_cmp}</div>'
        f'<div class="ef-sc-cell">{html.escape(label_atual)} {th_atu}</div>'
        f'<div class="ef-sc-cell">Δ R$ · Δ pp {th_dif}</div>'
        "</div>"
        f'{"".join(grupos_html)}'
        "</div>"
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
                '<div style="padding-top:16px;display:flex;flex-wrap:wrap;align-items:center;gap:8px;">'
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
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

            with s_col:
                tip_sc = _render_tip(
                    "Comparativo hierárquico entre as competências selecionadas com valores em R$, peso sobre o Ativo Total (% AT) e variação em R$ e pp. Clique em qualquer grupo para expandir ou recolher suas subcontas.",
                    align="left",
                    down=True,
                )
                sc_hdr_l, sc_hdr_r = st.columns([1.85, 1.0], gap="small", vertical_alignment="center")
                with sc_hdr_l:
                    st.markdown(
                        f'<div class="ef-dre-section-kicker" style="margin-top:4px;">Scorecard Patrimonial Comparativo {tip_sc}</div>',
                        unsafe_allow_html=True,
                    )
                with sc_hdr_r:
                    expand_all = bool(
                        st.toggle(
                            "Expandir subcontas",
                            value=False,
                            key="ef_bp_sc_expand_all",
                            help="Abre ou recolhe todas as subdivisões dos 5 grupos patrimoniais.",
                        )
                    )
                st.markdown(
                    construir_scorecard_balanco_html(
                        row_atual,
                        row_comp,
                        label_atual=label_atual,
                        label_comp=label_cmp,
                        expand_all=expand_all,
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
                f'<div class="ef-dre-section-kicker" style="margin-bottom:8px;">Balancete Hierárquico Auditável · {html.escape(label_atual)} {tip_det}</div>',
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
                st.markdown('<div style="height:24px;"></div>', unsafe_allow_html=True)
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
                st.dataframe(df_show, width="stretch", hide_index=True)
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
