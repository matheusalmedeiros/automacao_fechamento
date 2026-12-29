"""Renderização thread-safe dos 11 gráficos da Visão Operacional em PNG (matplotlib Agg).

Usa exclusivamente a API orientada a objetos (Figure + FigureCanvasAgg) sem depender de
Chrome/Chromium ou kaleido — funciona de forma idêntica no Windows e no jailshell Linux.
"""
from __future__ import annotations

import importlib.util
import io
from typing import Any, Optional

import numpy as np
import pandas as pd
from dateutil.relativedelta import relativedelta

from src.config import LOJAS_OCULTAS_GRAFICOS
from src.report_executivo import fmt_delta_br, fmt_moeda_br, fmt_num_br, fmt_pct_br

# Paleta oficial (espelho de ui/theme.py)
_PERIOD_PREV = "#5DDCA3"
_PERIOD_CURR = "#2D6A4F"
_STATUS_UP = "#3D906B"
_STATUS_DOWN = "#B91C1C"
_LINE_COLOR = "#2D6A4F"
_AREA_FILL = "#C8E6C9"
_TEXT = "#1A2E24"
_MUTED = "#5A6F64"
_GRID = "#E2EAE6"
_FIG_SIZE = (7.2, 3.0)
_DPI = 120


def matplotlib_disponivel() -> bool:
    """Retorna True se matplotlib estiver instalado no ambiente."""
    return importlib.util.find_spec("matplotlib") is not None


def _num_col(df: pd.DataFrame, col: str) -> pd.Series:
    if col not in df.columns:
        return pd.Series(0.0, index=df.index, dtype=float)
    return pd.to_numeric(df[col], errors="coerce").fillna(0.0)


def _garantir_colunas_base(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if "CMV Total" not in out.columns:
        out["CMV Total"] = _num_col(out, "CMV Revenda") + _num_col(out, "CMV Requisicao Final")
    if "Data Fim DT" not in out.columns and "Data Fim" in out.columns:
        out["Data Fim DT"] = pd.to_datetime(out["Data Fim"], dayfirst=True, errors="coerce")
    elif "Data Fim DT" in out.columns:
        out["Data Fim DT"] = pd.to_datetime(out["Data Fim DT"], errors="coerce")
    return out


def _var_pct(atual: float, anterior: float) -> str:
    if abs(anterior) < 1e-9:
        return "+0,0%"
    return fmt_pct_br((atual / anterior - 1.0) * 100.0, ja_em_pct=True, signed=True, precision=1)


def _to_png(fig: Any) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=_DPI, facecolor="#FFFFFF", bbox_inches="tight", pad_inches=0.14)
    return buf.getvalue()


def _nova_figura(titulo: str, figsize: tuple[float, float] = _FIG_SIZE):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    fig = Figure(figsize=figsize, dpi=_DPI, facecolor="#FFFFFF")
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    ax.set_facecolor("#FFFFFF")
    # Titulo ja e exibido como texto nitido no HTML acima do card (evita duplicacao visual).
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(_GRID)
    ax.spines["bottom"].set_color(_GRID)
    ax.tick_params(colors=_MUTED, labelsize=8)
    ax.set_axisbelow(True)
    return fig, ax


def _bar_duas_barras(titulo: str, labels: list[str], valores: list[float], cores: list[str], textos: list[str]) -> bytes:
    fig, ax = _nova_figura(titulo, figsize=(7.2, 2.25))
    x = np.arange(len(labels))
    bars = ax.bar(x, valores, color=cores, width=0.34, edgecolor="none")
    vmax = max((abs(v) for v in valores), default=0.0)
    ylim = vmax * 1.28 if vmax > 0 else 1.0
    ax.set_ylim(0, ylim)
    ax.set_xlim(-0.6, 1.6)
    for bar, txt in zip(bars, textos):
        ax.text(
            bar.get_x() + bar.get_width() / 2.0,
            bar.get_height() + (ylim * 0.03),
            txt,
            ha="center",
            va="bottom",
            fontsize=8.5,
            fontweight="bold",
            color=_TEXT,
        )
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9, color=_TEXT)
    ax.set_yticks([])
    ax.grid(axis="y", color=_GRID, linestyle="--", linewidth=0.6)
    return _to_png(fig)


def _bar_agrupado(
    titulo: str,
    categorias: list[str],
    vals_ant: list[float],
    vals_at: list[float],
    nome_ant: str,
    nome_at: str,
    fmt_fn: Any,
) -> bytes:
    n = max(len(categorias), 1)
    larg_fig = max(7.2, min(9.2, 0.9 * n + 2.4))
    fig, ax = _nova_figura(titulo, figsize=(larg_fig, 3.15))
    x = np.arange(len(categorias))
    w = 0.36
    b1 = ax.bar(x - w / 2.0, vals_ant, width=w, color=_PERIOD_PREV, label=nome_ant)
    b2 = ax.bar(x + w / 2.0, vals_at, width=w, color=_PERIOD_CURR, label=nome_at)
    vmax = max(vals_ant + vals_at + [0.0])
    rot_val = 0 if len(categorias) <= 6 else 35
    ylim = vmax * (1.38 if rot_val else 1.28) if vmax > 0 else 1.0
    ax.set_ylim(0, ylim)
    rot_txt = 0 if len(categorias) <= 4 else 18
    font_lbl = 7.8 if len(categorias) <= 4 else 6.6
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                h + ylim * 0.02,
                fmt_fn(h),
                ha="center",
                va="bottom",
                fontsize=font_lbl,
                color=_TEXT,
                rotation=rot_val,
            )
    ax.set_xticks(x)
    ax.set_xticklabels(categorias, fontsize=8, color=_TEXT, rotation=rot_txt, ha="right" if rot_txt else "center")
    ax.set_yticks([])
    ax.grid(axis="y", color=_GRID, linestyle="--", linewidth=0.6)
    ax.legend(
        frameon=False,
        fontsize=8,
        loc="upper right",
        bbox_to_anchor=(1.0, 1.15),
        borderaxespad=0.0,
        ncol=2,
    )
    return _to_png(fig)


def _bar_ranking_horizontal(
    titulo: str,
    df_rank: pd.DataFrame,
    col_valor: str,
    fmt_fn: Any,
) -> bytes:
    df_p = df_rank.sort_values(col_valor, ascending=True).copy()
    labels = [str(x) for x in df_p["Nome da Loja"].tolist()]
    vals = [float(x) for x in df_p[col_valor].tolist()]
    cores = [_STATUS_DOWN if v < 0 else _STATUS_UP for v in vals]
    alt = max(2.6, 0.34 * len(labels) + 1.0)
    fig, ax = _nova_figura(titulo, figsize=(7.2, alt))
    y = np.arange(len(labels))
    bars = ax.barh(y, vals, color=cores, height=0.62)
    vmin = min(vals + [0.0])
    vmax = max(vals + [0.0])
    span = vmax - vmin
    if span <= 0:
        vmin, vmax, span = -1.0, 1.0, 2.0
    pad_l = max(abs(vmin) * 0.38, span * 0.20) if vmin < 0 else span * 0.03
    pad_r = max(abs(vmax) * 0.38, span * 0.20) if vmax > 0 else span * 0.03
    ax.set_xlim(vmin - pad_l, vmax + pad_r)
    ax.axvline(0, color="#9CA3AF", linewidth=0.8)
    for bar, v in zip(bars, vals):
        offset = span * 0.02
        if v >= 0:
            ax.text(v + offset, bar.get_y() + bar.get_height() / 2.0, fmt_fn(v), va="center", ha="left", fontsize=8, fontweight="bold", color=_TEXT)
        else:
            ax.text(v - offset, bar.get_y() + bar.get_height() / 2.0, fmt_fn(v), va="center", ha="right", fontsize=8, fontweight="bold", color=_STATUS_DOWN)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8.5, color=_TEXT)
    ax.set_xticks([])
    ax.grid(axis="x", color=_GRID, linestyle="--", linewidth=0.5)
    return _to_png(fig)


def _linha_area(titulo: str, x_labels: list[str], y_vals: list[float], fmt_fn: Any) -> bytes:
    fig, ax = _nova_figura(titulo, figsize=(7.2, 3.0))
    n = len(x_labels)
    x = np.arange(n)
    y_arr = np.array(y_vals, dtype=float)
    ax.plot(x, y_arr, color=_LINE_COLOR, linewidth=2.2, marker="o", markersize=4.8, zorder=3)
    ymin_data = float(np.nanmin(y_arr)) if n else 0.0
    ymax_data = float(np.nanmax(y_arr)) if n else 1.0
    base = 0.0 if ymin_data >= 0 else ymin_data * 1.1
    top = ymax_data * 1.28 if ymax_data > 0 else 1.0
    if top <= base:
        top = base + 1.0
    ax.fill_between(x, base, y_arr, color=_AREA_FILL, alpha=0.65, zorder=2)
    ax.set_ylim(base, top)

    # Evita sobreposição entre pontos intermediários e o último ponto da série
    passo_lbl = 1 if n <= 10 else max(2, (n + 7) // 8)
    folga_final = max(2, passo_lbl - 1)
    for idx, (xi, yi) in enumerate(zip(x, y_arr)):
        if np.isnan(yi):
            continue
        eh_extremo = idx == 0 or idx == n - 1
        eh_intermed = (idx % passo_lbl == 0) and ((n - 1 - idx) >= folga_final or n <= 10)
        if eh_extremo or eh_intermed:
            x_txt = float(xi)
            ha = "center"
            y_txt = yi + (top - base) * 0.045
            if not eh_extremo and n > 2:
                esq_maior = (not np.isnan(y_arr[idx - 1])) and y_arr[idx - 1] > yi
                dir_maior = (not np.isnan(y_arr[idx + 1])) and y_arr[idx + 1] > yi
                if esq_maior and not dir_maior:
                    x_txt = xi + 0.14
                    ha = "left"
                elif dir_maior and not esq_maior:
                    x_txt = xi - 0.14
                    ha = "right"
            ax.text(
                x_txt,
                y_txt,
                fmt_fn(yi),
                ha=ha,
                va="bottom",
                fontsize=7.3,
                fontweight="bold",
                color=_TEXT,
            )

    passo_tick = 1 if n <= 10 else max(2, (n + 9) // 10)
    folga_tick = max(2, passo_tick - 1)
    if n > 1:
        intermed_ticks = [i for i in range(0, n, passo_tick) if (n - 1 - i) >= folga_tick or n <= 10]
        tick_idxs = sorted({0, n - 1, *intermed_ticks})
    else:
        tick_idxs = [0]
    ax.set_xticks(tick_idxs)
    ax.set_xticklabels([x_labels[i] for i in tick_idxs], fontsize=7.5, color=_MUTED, rotation=22 if n > 6 else 0, ha="right" if n > 6 else "center")
    ax.set_yticks([])
    ax.grid(axis="y", color=_GRID, linestyle="--", linewidth=0.6)
    if n == 1:
        ax.set_xlim(-0.5, 0.5)
    return _to_png(fig)


def _formatar_labels_data_fim(df_vdu: pd.DataFrame) -> list[str]:
    """Formata labels do eixo X do Gráfico 1: DD/MM no mesmo ano ou DD/MM/AA ao cruzar anos."""
    if df_vdu is None or df_vdu.empty:
        return []
    cruza_anos = False
    if "Data Fim DT" in df_vdu.columns:
        anos = df_vdu["Data Fim DT"].dropna().dt.year.unique()
        cruza_anos = len(anos) > 1
    labels: list[str] = []
    for _, row in df_vdu.iterrows():
        raw = str(row.get("Data Fim", "") or "")
        dt_val = row.get("Data Fim DT")
        if cruza_anos and pd.notna(dt_val):
            labels.append(pd.Timestamp(dt_val).strftime("%d/%m/%y"))
        elif cruza_anos and len(raw) >= 10:
            labels.append(f"{raw[:5]}/{raw[8:10]}")
        else:
            labels.append(raw[:5])
    return labels


def gerar_graficos_operacionais_email(
    df_historico: Optional[pd.DataFrame],
    df_mes: pd.DataFrame,
    df_anterior: Optional[pd.DataFrame],
    periodo_selecionado: str,
    periodo_anterior: str,
    loja_selecionada: str,
) -> list[tuple[str, str, bytes]]:
    """Gera os 11 gráficos da Visão Operacional em PNG [(cid, titulo, png_bytes)]."""
    if df_mes is None or df_mes.empty or df_anterior is None or df_anterior.empty or not periodo_anterior:
        return []

    df_hist = _garantir_colunas_base(df_historico if df_historico is not None and not df_historico.empty else df_mes)
    df_at = _garantir_colunas_base(df_mes)
    df_ant = _garantir_colunas_base(df_anterior)

    df_comp = pd.merge(df_at, df_ant, on="Nome da Loja", how="outer", suffixes=("_AT", "_ANT")).fillna(0)
    if loja_selecionada == "Toda a Rede":
        df_rank = df_comp[~df_comp["Nome da Loja"].isin(LOJAS_OCULTAS_GRAFICOS)].copy()
    else:
        df_rank = df_comp.copy()
    if df_rank.empty:
        df_rank = df_comp.copy()

    du_ant = float(_num_col(df_ant, "Qtde Dias Uteis").max())
    du_at = float(_num_col(df_at, "Qtde Dias Uteis").max())
    venda_ant = float(_num_col(df_comp, "Venda Total_ANT").sum())
    venda_at = float(_num_col(df_comp, "Venda Total_AT").sum())
    desc_ant = float(_num_col(df_comp, "Desconto Total_ANT").sum())
    desc_at = float(_num_col(df_comp, "Desconto Total_AT").sum())
    margem_ant = float(_num_col(df_comp, "Margem Bruta Total_ANT").sum())
    margem_at = float(_num_col(df_comp, "Margem Bruta Total_AT").sum())
    cmv_ant = float(_num_col(df_comp, "CMV Total_ANT").sum())
    cmv_at = float(_num_col(df_comp, "CMV Total_AT").sum())

    vdu_ant = venda_ant / du_ant if du_ant > 0 else 0.0
    vdu_at = venda_at / du_at if du_at > 0 else 0.0
    p_ant = (desc_ant / (venda_ant + desc_ant) * 100.0) if (venda_ant + desc_ant) > 0 else 0.0
    p_at = (desc_at / (venda_at + desc_at) * 100.0) if (venda_at + desc_at) > 0 else 0.0
    mk_ant = venda_ant / cmv_ant if cmv_ant > 0 else 0.0
    mk_at = venda_at / cmv_at if cmv_at > 0 else 0.0

    var_vdu = _var_pct(vdu_at, vdu_ant)
    var_desc = _var_pct(p_at, p_ant)
    var_margem = _var_pct(margem_at, margem_ant)
    var_mk = _var_pct(mk_at, mk_ant)

    p_ant_lbl = str(periodo_anterior)
    p_at_lbl = str(periodo_selecionado)
    lojas = [str(x) for x in df_rank["Nome da Loja"].tolist()]

    resultados: list[tuple[str, str, bytes]] = []

    # 1. Venda/DU · 3 meses (padrão da Visão Operacional)
    df_vdu = (
        df_hist.groupby("Data Fim", as_index=False)
        .agg({"Venda Total": "sum", "Qtde Dias Uteis": "max", "Data Fim DT": "first"})
        .sort_values("Data Fim DT")
    )
    if "Data Fim DT" in df_vdu.columns and df_vdu["Data Fim DT"].notna().any():
        fim_max = df_vdu["Data Fim DT"].max()
        corte_3m = fim_max - relativedelta(months=3)
        df_3m = df_vdu[df_vdu["Data Fim DT"] >= corte_3m]
        if not df_3m.empty:
            df_vdu = df_3m
    df_vdu["Venda/DU"] = np.where(df_vdu["Qtde Dias Uteis"] > 0, df_vdu["Venda Total"] / df_vdu["Qtde Dias Uteis"], 0.0)
    t1 = f"1. Venda/DU · 3 meses · Δ {var_vdu}"
    resultados.append((
        "chart_fig1",
        t1,
        _linha_area(
            t1,
            _formatar_labels_data_fim(df_vdu),
            [float(x) for x in df_vdu["Venda/DU"].tolist()],
            lambda v: fmt_moeda_br(v, 0),
        ),
    ))

    # 2. Vendas e descontos
    t2 = "2. Vendas e descontos"
    resultados.append((
        "chart_fig2",
        t2,
        _bar_agrupado(
            t2,
            ["Venda Total", "Desconto Total"],
            [venda_ant, desc_ant],
            [venda_at, desc_at],
            p_ant_lbl,
            p_at_lbl,
            lambda v: fmt_moeda_br(v, 0),
        ),
    ))

    # 3. % Desconto
    t3 = f"3. % Desconto · Δ {var_desc}"
    resultados.append((
        "chart_fig3",
        t3,
        _bar_duas_barras(
            t3,
            [p_ant_lbl, p_at_lbl],
            [p_ant, p_at],
            [_PERIOD_PREV, _PERIOD_CURR],
            [fmt_pct_br(p_ant, ja_em_pct=True), fmt_pct_br(p_at, ja_em_pct=True)],
        ),
    ))

    # 4. % Desconto por loja
    den_ant = _num_col(df_rank, "Venda Total_ANT") + _num_col(df_rank, "Desconto Total_ANT")
    den_at = _num_col(df_rank, "Venda Total_AT") + _num_col(df_rank, "Desconto Total_AT")
    p_loja_ant = np.where(den_ant > 0, _num_col(df_rank, "Desconto Total_ANT") / den_ant * 100.0, 0.0).tolist()
    p_loja_at = np.where(den_at > 0, _num_col(df_rank, "Desconto Total_AT") / den_at * 100.0, 0.0).tolist()
    t4 = "4. % Desconto por loja"
    resultados.append((
        "chart_fig4",
        t4,
        _bar_agrupado(
            t4,
            lojas,
            p_loja_ant,
            p_loja_at,
            p_ant_lbl,
            p_at_lbl,
            lambda v: fmt_pct_br(v, ja_em_pct=True, precision=0),
        ),
    ))

    # 5. Ranking Δ vendas
    df_rank["Dif_Venda"] = _num_col(df_rank, "Venda Total_AT") - _num_col(df_rank, "Venda Total_ANT")
    t5 = "5. Ranking Δ vendas"
    resultados.append((
        "chart_fig5",
        t5,
        _bar_ranking_horizontal(t5, df_rank[["Nome da Loja", "Dif_Venda"]], "Dif_Venda", lambda v: fmt_delta_br(v, 0)),
    ))

    # 6. Margem total
    t6 = f"6. Margem total · Δ {var_margem}"
    resultados.append((
        "chart_fig6",
        t6,
        _bar_duas_barras(
            t6,
            [p_ant_lbl, p_at_lbl],
            [margem_ant, margem_at],
            [_PERIOD_PREV, _PERIOD_CURR],
            [fmt_moeda_br(margem_ant, 0), fmt_moeda_br(margem_at, 0)],
        ),
    ))

    # 7. Margem por loja
    t7 = "7. Margem por loja"
    resultados.append((
        "chart_fig7",
        t7,
        _bar_agrupado(
            t7,
            lojas,
            _num_col(df_rank, "Margem Bruta Total_ANT").tolist(),
            _num_col(df_rank, "Margem Bruta Total_AT").tolist(),
            p_ant_lbl,
            p_at_lbl,
            lambda v: fmt_moeda_br(v, 0),
        ),
    ))

    # 8. Ranking Δ margem (inclui TOTAL SELEÇÃO como na tela)
    df_rank["Dif_Margem"] = _num_col(df_rank, "Margem Bruta Total_AT") - _num_col(df_rank, "Margem Bruta Total_ANT")
    df_r8 = pd.concat(
        [
            df_rank[["Nome da Loja", "Dif_Margem"]],
            pd.DataFrame([{"Nome da Loja": "TOTAL SELEÇÃO", "Dif_Margem": float(df_rank["Dif_Margem"].sum())}]),
        ],
        ignore_index=True,
    )
    t8 = "8. Ranking Δ margem"
    resultados.append((
        "chart_fig8",
        t8,
        _bar_ranking_horizontal(t8, df_r8, "Dif_Margem", lambda v: fmt_delta_br(v, 0)),
    ))

    # 9. Markup total
    t9 = f"9. Markup total · Δ {var_mk}"
    resultados.append((
        "chart_fig9",
        t9,
        _linha_area(t9, [p_ant_lbl, p_at_lbl], [mk_ant, mk_at], lambda v: fmt_num_br(v, 2)),
    ))

    # 10. Markup por loja
    mk_loja_ant = _num_col(df_rank, "Markup Total_ANT").tolist()
    mk_loja_at = _num_col(df_rank, "Markup Total_AT").tolist()
    t10 = "10. Markup por loja"
    resultados.append((
        "chart_fig10",
        t10,
        _bar_agrupado(
            t10,
            lojas,
            mk_loja_ant,
            mk_loja_at,
            p_ant_lbl,
            p_at_lbl,
            lambda v: fmt_num_br(v, 1),
        ),
    ))

    # 11. Ranking Δ markup
    df_rank["Dif_MK"] = _num_col(df_rank, "Markup Total_AT") - _num_col(df_rank, "Markup Total_ANT")
    t11 = "11. Ranking Δ markup"
    resultados.append((
        "chart_fig11",
        t11,
        _bar_ranking_horizontal(t11, df_rank[["Nome da Loja", "Dif_MK"]], "Dif_MK", lambda v: fmt_num_br(v, 2)),
    ))

    return resultados
