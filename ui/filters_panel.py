"""Topbar de filtros globais + resumo lateral (sempre expandido)."""
from __future__ import annotations

import html
import re
from typing import Any, Callable, Dict, List

import pandas as pd
import streamlit as st
from dateutil.relativedelta import relativedelta

from src.utils import apurar_calendario_comercial
from ui.components import side_kpi

# Chaves dos widgets (podem ser apagadas se a topbar não renderizar num frame)
KEY_LOJA = "ef_filtro_loja"
KEY_PER = "ef_filtro_periodo"
KEY_ANT = "ef_filtro_periodo_ant"
KEY_EMAIL_CONFIRM = "ef_email_confirm_pending"
KEY_EMAIL_CTX = "ef_email_confirm_ctx"
KEY_EMAIL_FEEDBACK = "ef_email_feedback"

# Espelhos persistentes (não ligados a widget — sobrevivem se a topbar falhar um frame)
PERSIST_LOJA = "ef_persist_loja"
PERSIST_PER = "ef_persist_periodo"
PERSIST_ANT = "ef_persist_periodo_ant"

# Ref. em memória para on_change da loja (não serializar DF no session_state).
_DF_GERAL_REF: pd.DataFrame | None = None


def render_filter_chip(
    loja: str,
    periodo: str,
    periodo_ant: str = "",
    pagina_label: str = "",
) -> None:
    parts = [loja, periodo]
    if periodo_ant:
        parts.append(f"vs {periodo_ant}")
    chip = " · ".join(html.escape(p) for p in parts if p)
    page = f'<span class="ef-filter-chip-page">{html.escape(pagina_label)}</span>' if pagina_label else ""
    st.markdown(
        f'<div class="ef-topbar-mark"></div>'
        f'<div class="ef-filter-chip">{page}<span class="ef-filter-chip-meta">{chip}</span></div>',
        unsafe_allow_html=True,
    )


def render_context_bar(
    pagina_label: str,
    loja: str,
    periodo: str,
    periodo_ant: str = "",
) -> None:
    parts = [loja, periodo]
    if periodo_ant:
        parts.append(f"vs {periodo_ant}")
    meta = " · ".join(html.escape(p) for p in parts if p)
    st.markdown(
        f"""
<div class="ef-context-bar">
  <span class="ef-context-page">{html.escape(pagina_label)}</span>
  <span class="ef-context-meta">{meta}</span>
</div>
        """,
        unsafe_allow_html=True,
    )


def _norm(val: Any) -> str:
    return str(val).strip() if val is not None else ""


def _periodos_loja(df_geral: pd.DataFrame, loja: str) -> List[str]:
    loja_n = _norm(loja)
    if loja_n and loja_n != "Toda a Rede":
        df_h = df_geral[df_geral["Nome da Loja"].astype(str).str.strip() == loja_n]
    else:
        df_h = df_geral
    periodos = df_h["Data Fim"].drop_duplicates().tolist()
    seen: List[str] = []
    for p in periodos[::-1]:
        s = _norm(p)
        if s and s not in seen:
            seen.append(s)
    return seen


def _du_por_periodo_loja(df_geral: pd.DataFrame, loja: str) -> Dict[str, float]:
    """Mapa Data Fim (DD/MM/AAAA) -> Qtde Dias Uteis (max) para a loja selecionada."""
    if df_geral is None or df_geral.empty or "Qtde Dias Uteis" not in df_geral.columns:
        return {}
    loja_n = _norm(loja)
    if loja_n and loja_n != "Toda a Rede":
        df_h = df_geral[df_geral["Nome da Loja"].astype(str).str.strip() == loja_n]
    else:
        df_h = df_geral
    if df_h.empty:
        return {}
    grp = df_h.groupby(df_h["Data Fim"].map(_norm))["Qtde Dias Uteis"].max()
    return {str(k): float(v) for k, v in grp.items() if k and pd.notna(v)}


def _sugerir_periodo_ant(
    opcoes: List[str],
    periodo: str,
    du_por_periodo: Dict[str, float] | None = None,
) -> str:
    """
    Sugere o período de comparação ideal (mês imediatamente anterior):
    1) Data exata dt_base - 1 mês (se existir).
    2) No mês imediatamente anterior, o corte mais próximo em Qtde Dias Uteis (ou dia do mês).
    3) Em último caso, o corte mais próximo do mês anterior disponível (nunca outro corte do mesmo mês,
       salvo se não existir nenhum período em meses anteriores).
    """
    if not opcoes:
        return ""
    try:
        dt_base = pd.to_datetime(periodo, format="%d/%m/%Y")
        dt_alvo = dt_base - relativedelta(months=1)
        str_alvo = dt_alvo.strftime("%d/%m/%Y")
        if str_alvo in opcoes:
            return str_alvo

        base_ym = (int(dt_base.year), int(dt_base.month))
        alvo_ym = (int(dt_alvo.year), int(dt_alvo.month))
        du_map = du_por_periodo or {}
        du_base = float(du_map.get(periodo, 0.0) or 0.0)

        candidatos_mes_alvo: List[tuple[str, pd.Timestamp]] = []
        candidatos_anteriores: List[tuple[str, pd.Timestamp]] = []
        for op in opcoes:
            dt_op = pd.to_datetime(op, format="%d/%m/%Y", errors="coerce")
            if pd.isna(dt_op):
                continue
            ym = (int(dt_op.year), int(dt_op.month))
            if ym == alvo_ym:
                candidatos_mes_alvo.append((op, dt_op))
            elif ym < base_ym:
                candidatos_anteriores.append((op, dt_op))

        def _melhor_corte(cands: List[tuple[str, pd.Timestamp]]) -> str:
            if du_base > 0:
                com_du = [(op, dt_op, float(du_map.get(op, 0.0) or 0.0)) for op, dt_op in cands]
                if any(du_c > 0 for _, _, du_c in com_du):
                    return min(
                        com_du,
                        key=lambda t: (
                            abs(t[2] - du_base) if t[2] > 0 else 1e9,
                            abs(int(t[1].day) - int(dt_base.day)),
                        ),
                    )[0]
            return min(cands, key=lambda t: abs(int(t[1].day) - int(dt_base.day)))[0]

        if candidatos_mes_alvo:
            return _melhor_corte(candidatos_mes_alvo)

        if candidatos_anteriores:
            ultimo_ym_ant = max((int(dt_op.year), int(dt_op.month)) for _, dt_op in candidatos_anteriores)
            do_mes_recente = [
                (op, dt_op)
                for op, dt_op in candidatos_anteriores
                if (int(dt_op.year), int(dt_op.month)) == ultimo_ym_ant
            ]
            return _melhor_corte(do_mes_recente)

        if periodo in opcoes:
            idx = opcoes.index(periodo)
            return opcoes[min(idx + 1, len(opcoes) - 1)]
    except Exception:
        pass
    return opcoes[1] if len(opcoes) > 1 else opcoes[0]


def _write_mirrors(loja: str, per: str, ant: str) -> None:
    st.session_state[PERSIST_LOJA] = _norm(loja)
    st.session_state[PERSIST_PER] = _norm(per)
    st.session_state[PERSIST_ANT] = _norm(ant)


def _hydrate_widget_from_persist(widget_key: str, persist_key: str, fallback: str, opcoes: List[str]) -> None:
    """Só inicializa a chave do widget se ela não existir (não sobrescreve a cada rerun)."""
    if widget_key in st.session_state:
        val = _norm(st.session_state[widget_key])
        if opcoes and val not in opcoes:
            # Valor órfão: tenta espelho, senão fallback
            esp = _norm(st.session_state.get(persist_key, ""))
            st.session_state[widget_key] = esp if esp in opcoes else fallback
        return

    esp = _norm(st.session_state.get(persist_key, ""))
    if esp and (not opcoes or esp in opcoes):
        st.session_state[widget_key] = esp
    else:
        st.session_state[widget_key] = fallback


def _on_loja_change() -> None:
    """Só ao mudar unidade: ajusta períodos se o valor atual sumiu da lista."""
    global _DF_GERAL_REF
    df = _DF_GERAL_REF
    if df is None or getattr(df, "empty", True):
        return
    loja = _norm(st.session_state.get(KEY_LOJA, "Toda a Rede"))
    opcoes = _periodos_loja(df, loja)
    if not opcoes:
        _write_mirrors(loja, _norm(st.session_state.get(KEY_PER, "")), _norm(st.session_state.get(KEY_ANT, "")))
        return

    per = _norm(st.session_state.get(KEY_PER))
    if per not in opcoes:
        st.session_state[KEY_PER] = opcoes[0]
        per = opcoes[0]

    ant = _norm(st.session_state.get(KEY_ANT))
    if ant not in opcoes:
        du_map = _du_por_periodo_loja(df, loja)
        st.session_state[KEY_ANT] = _sugerir_periodo_ant(opcoes, per, du_map)
        ant = _norm(st.session_state[KEY_ANT])

    _write_mirrors(loja, per, ant)


def _on_periodo_change() -> None:
    _write_mirrors(
        _norm(st.session_state.get(KEY_LOJA, "Toda a Rede")),
        _norm(st.session_state.get(KEY_PER, "")),
        _norm(st.session_state.get(KEY_ANT, "")),
    )


def _montar_filtros_dict(
    df_geral: pd.DataFrame,
    loja_selecionada: str,
    periodo_selecionado: str,
    periodo_anterior: str,
) -> Dict[str, Any]:
    loja_s = _norm(loja_selecionada)
    per_s = _norm(periodo_selecionado)
    ant_s = _norm(periodo_anterior)

    if loja_s != "Toda a Rede":
        df_historico = df_geral[
            df_geral["Nome da Loja"].astype(str).str.strip() == loja_s
        ].copy()
    else:
        df_historico = df_geral.copy()

    try:
        dt_base = pd.to_datetime(per_s, format="%d/%m/%Y")
    except Exception:
        dt_base = pd.to_datetime(per_s, dayfirst=True, errors="coerce")

    df_atual = df_historico[df_historico["Data Fim"].map(_norm) == per_s].copy()
    df_ant = (
        df_historico[df_historico["Data Fim"].map(_norm) == ant_s].copy()
        if ant_s
        else pd.DataFrame()
    )

    return {
        "loja_selecionada": loja_s,
        "periodo_selecionado": per_s,
        "periodo_anterior": ant_s,
        "dt_base": dt_base,
        "df_historico": df_historico,
        "df_atual": df_atual,
        "df_ant": df_ant,
    }


def resolver_contexto_filtros(df_geral: pd.DataFrame) -> Dict[str, Any]:
    """Lê o contexto global ativo (loja / período base / comparação) sem renderizar widgets."""
    lojas_unicas = sorted(_norm(x) for x in df_geral["Nome da Loja"].unique().tolist())
    opcoes_loja = ["Toda a Rede"] + lojas_unicas
    default_loja = "Toda a Rede" if "Toda a Rede" in opcoes_loja else (opcoes_loja[0] if opcoes_loja else "")

    loja = _norm(st.session_state.get(KEY_LOJA) or st.session_state.get(PERSIST_LOJA) or default_loja)
    if loja not in opcoes_loja:
        loja = default_loja

    opcoes_periodos = _periodos_loja(df_geral, loja)
    du_map = _du_por_periodo_loja(df_geral, loja)
    default_per = opcoes_periodos[0] if opcoes_periodos else ""
    default_ant = _sugerir_periodo_ant(opcoes_periodos, default_per, du_map) if opcoes_periodos else ""

    per = _norm(st.session_state.get(KEY_PER) or st.session_state.get(PERSIST_PER) or default_per)
    if opcoes_periodos and per not in opcoes_periodos:
        per = default_per

    ant = _norm(st.session_state.get(KEY_ANT) or st.session_state.get(PERSIST_ANT) or default_ant)
    if opcoes_periodos and ant not in opcoes_periodos:
        ant = default_ant

    return _montar_filtros_dict(df_geral, loja, per, ant)


def render_filtros_seletores_compactos(df_geral: pd.DataFrame) -> Dict[str, Any]:
    """Renderiza os seletores globais verticalmente (para uso dentro de popover no Hub)."""
    global _DF_GERAL_REF
    _DF_GERAL_REF = df_geral

    lojas_unicas = sorted(_norm(x) for x in df_geral["Nome da Loja"].unique().tolist())
    opcoes_loja = ["Toda a Rede"] + lojas_unicas
    default_loja = "Toda a Rede" if "Toda a Rede" in opcoes_loja else (opcoes_loja[0] if opcoes_loja else "")

    _hydrate_widget_from_persist(KEY_LOJA, PERSIST_LOJA, default_loja, opcoes_loja)
    loja_selecionada = st.selectbox(
        "Unidade",
        opcoes_loja,
        key=KEY_LOJA,
        on_change=_on_loja_change,
    )

    opcoes_periodos = _periodos_loja(df_geral, loja_selecionada)
    du_map = _du_por_periodo_loja(df_geral, loja_selecionada)
    default_per = opcoes_periodos[0] if opcoes_periodos else ""
    default_ant = _sugerir_periodo_ant(opcoes_periodos, default_per, du_map) if opcoes_periodos else ""

    _hydrate_widget_from_persist(KEY_PER, PERSIST_PER, default_per, opcoes_periodos)
    _hydrate_widget_from_persist(KEY_ANT, PERSIST_ANT, default_ant, opcoes_periodos)

    periodo_selecionado = st.selectbox(
        "Período base",
        opcoes_periodos,
        key=KEY_PER,
        on_change=_on_periodo_change,
    )
    periodo_anterior = st.selectbox(
        "Período comparação",
        opcoes_periodos,
        key=KEY_ANT,
        on_change=_on_periodo_change,
    )

    _write_mirrors(loja_selecionada, periodo_selecionado, periodo_anterior)
    return _montar_filtros_dict(df_geral, loja_selecionada, periodo_selecionado, periodo_anterior)


def construir_barra_filtros_compacta_html(
    pagina_label: str,
    loja: str,
    periodo: str,
    periodo_ant: str = "",
) -> str:
    """HTML em 1 linha com título + 3 chips legíveis (Unidade / Base / Comp.)."""
    title_html = (
        f'<span class="ef-filter-compact-title">{html.escape(pagina_label)}</span>'
        if pagina_label
        else ""
    )
    loja_s = html.escape(loja or "—")
    per_s = html.escape(periodo or "—")
    ant_s = html.escape(periodo_ant or "—")
    return (
        '<div class="ef-filter-bar-compact-mark"></div>'
        '<div class="ef-filter-compact-left">'
        f"{title_html}"
        f'<span class="ef-filter-ctx-chip is-primary"><span class="ef-filter-ctx-lbl">Unidade:</span> <span class="ef-filter-ctx-val">{loja_s}</span></span>'
        f'<span class="ef-filter-ctx-chip"><span class="ef-filter-ctx-lbl">Base:</span> <span class="ef-filter-ctx-val">{per_s}</span></span>'
        f'<span class="ef-filter-ctx-chip"><span class="ef-filter-ctx-lbl">Comp.:</span> <span class="ef-filter-ctx-val">{ant_s}</span></span>'
        "</div>"
    )


def _popover_filtros_destaque(label: str, *, key: str):
    """Popover CTA destacado para os filtros globais com fallbacks seguros."""
    pop_fn = getattr(st, "popover", None)
    if callable(pop_fn):
        try:
            return pop_fn(
                label,
                type="primary",
                width="stretch",
                key=key,
                help="Alterar unidade, período base e período de comparação.",
            )
        except TypeError:
            try:
                return pop_fn(label, width="stretch")
            except TypeError:
                try:
                    return pop_fn(label)
                except Exception:
                    pass
    return st.expander(label, expanded=False)


def _render_compact_header_columns():
    try:
        return st.columns([6.0, 1.35], gap="small", vertical_alignment="center")
    except TypeError:
        return st.columns([6.0, 1.35], gap="small")


def render_topbar_filters(
    df_geral: pd.DataFrame,
    pagina_label: str = "",
    exibir_topbar: bool = True,
    *,
    compacto: bool = False,
    pagina_key: str = "",
) -> Dict[str, Any]:
    """
    Barra superior fixa no main: loja | período | comparação | auditoria | chip.
    Valores espelhados em ef_persist_* para sobreviver a frames sem topbar.
    Quando ``exibir_topbar=False`` (abas de Caixa/FP&A), oculta os filtros FCERTA
    preservando o estado salvo nos espelhos e exibe uma barra de contexto da Rede.
    Quando ``compacto=True`` (Visão Operacional / Forecast), renderiza em 1 linha
    com chips de contexto e botão ``⚙ Filtros`` destacado (st.popover).
    """
    global _DF_GERAL_REF
    _DF_GERAL_REF = df_geral

    lojas_unicas = sorted(_norm(x) for x in df_geral["Nome da Loja"].unique().tolist())
    opcoes_loja = ["Toda a Rede"] + lojas_unicas
    default_loja = "Toda a Rede" if "Toda a Rede" in opcoes_loja else (opcoes_loja[0] if opcoes_loja else "")

    if not exibir_topbar:
        loja_selecionada = _norm(st.session_state.get(PERSIST_LOJA, default_loja))
        if loja_selecionada not in opcoes_loja:
            loja_selecionada = default_loja
        opcoes_periodos = _periodos_loja(df_geral, loja_selecionada)
        du_map = _du_por_periodo_loja(df_geral, loja_selecionada)
        default_per = opcoes_periodos[0] if opcoes_periodos else ""
        default_ant = _sugerir_periodo_ant(opcoes_periodos, default_per, du_map) if opcoes_periodos else ""
        periodo_selecionado = _norm(st.session_state.get(PERSIST_PER, default_per))
        if opcoes_periodos and periodo_selecionado not in opcoes_periodos:
            periodo_selecionado = default_per
        periodo_anterior = _norm(st.session_state.get(PERSIST_ANT, default_ant))
        if opcoes_periodos and periodo_anterior not in opcoes_periodos:
            periodo_anterior = default_ant
        render_context_bar(pagina_label, "Rede Consolidada (Conta Azul)", "Regime de Caixa")
    elif compacto:
        ctx_prev = resolver_contexto_filtros(df_geral)
        c_info, c_pop = _render_compact_header_columns()
        with c_info:
            st.markdown(
                construir_barra_filtros_compacta_html(
                    pagina_label,
                    ctx_prev["loja_selecionada"],
                    ctx_prev["periodo_selecionado"],
                    ctx_prev["periodo_anterior"],
                ),
                unsafe_allow_html=True,
            )
        safe_key = re.sub(r"[^a-z0-9_]+", "_", (pagina_key or pagina_label or "page").lower()).strip("_") or "page"
        with c_pop:
            with _popover_filtros_destaque("⚙ Filtros", key=f"ef_filtros_popover_{safe_key}"):
                filtros_res = render_filtros_seletores_compactos(df_geral)
        return filtros_res
    else:
        _hydrate_widget_from_persist(KEY_LOJA, PERSIST_LOJA, default_loja, opcoes_loja)

        c_loja, c_per, c_ant, c_chip = st.columns([1.8, 1.5, 1.5, 2.0], gap="small")

        with c_loja:
            loja_selecionada = st.selectbox(
                "Unidade",
                opcoes_loja,
                key=KEY_LOJA,
                on_change=_on_loja_change,
            )

        opcoes_periodos = _periodos_loja(df_geral, loja_selecionada)
        du_map = _du_por_periodo_loja(df_geral, loja_selecionada)
        default_per = opcoes_periodos[0] if opcoes_periodos else ""
        default_ant = _sugerir_periodo_ant(opcoes_periodos, default_per, du_map) if opcoes_periodos else ""

        _hydrate_widget_from_persist(KEY_PER, PERSIST_PER, default_per, opcoes_periodos)
        _hydrate_widget_from_persist(KEY_ANT, PERSIST_ANT, default_ant, opcoes_periodos)

        with c_per:
            periodo_selecionado = st.selectbox(
                "Período base",
                opcoes_periodos,
                key=KEY_PER,
                on_change=_on_periodo_change,
            )

        with c_ant:
            periodo_anterior = st.selectbox(
                "Período comparação",
                opcoes_periodos,
                key=KEY_ANT,
                on_change=_on_periodo_change,
            )

        with c_chip:
            render_filter_chip(
                _norm(loja_selecionada),
                _norm(periodo_selecionado),
                _norm(periodo_anterior),
                pagina_label=pagina_label,
            )

    # Sempre espelha após render (sobrevive se o próximo frame abortar antes da topbar)
    _write_mirrors(loja_selecionada, periodo_selecionado, periodo_anterior)
    return _montar_filtros_dict(df_geral, loja_selecionada, periodo_selecionado, periodo_anterior)


def _fmt_du_periodo(df: pd.DataFrame) -> str | None:
    """DU ponderados do recorte do período (ex.: 01/09 → 07/09), não o mês cheio."""
    if df is None or df.empty:
        return None
    if "Qtde Dias Uteis" in df.columns:
        valor = float(df["Qtde Dias Uteis"].max() or 0)
        if valor > 0:
            return f"{valor:.1f}".replace(".", ",")
    if "Data inicial" in df.columns and "Data Fim" in df.columns:
        d0 = pd.to_datetime(df["Data inicial"].iloc[0], dayfirst=True, errors="coerce")
        d1 = pd.to_datetime(df["Data Fim"].iloc[0], dayfirst=True, errors="coerce")
        if pd.notna(d0) and pd.notna(d1):
            du = float(apurar_calendario_comercial(d0.date(), d1.date()))
            if du > 0:
                return f"{du:.1f}".replace(".", ",")
    return None


def _render_kpis(df: pd.DataFrame, fmt_br: Callable) -> None:
    """KPIs do resumo: DU do período + Venda Total, CMV Requisição, CMV Revenda."""
    du_txt = _fmt_du_periodo(df)
    if du_txt:
        side_kpi("Dias úteis", du_txt)
    side_kpi("Venda Total", fmt_br(df["Venda Total"].sum(), precision=2))
    side_kpi("CMV Requisição", fmt_br(df["CMV Requisicao Final"].sum(), precision=2))
    side_kpi("CMV Revenda", fmt_br(df["CMV Revenda"].sum(), precision=2))


def render_sidebar_resumo(
    filtros: Dict[str, Any],
    fmt_br: Callable,
    enviar_email_fn: Callable,
    destino_preview: str = "",
    pagina_atual: str = "operacional",
) -> None:
    """Resumo lateral sempre visível (sem expander). Envio SMTP restrito à Visão Operacional."""
    df_atual = filtros["df_atual"]
    df_ant = filtros["df_ant"]
    loja = filtros["loja_selecionada"]
    periodo = filtros["periodo_selecionado"]
    periodo_ant = filtros["periodo_anterior"]

    st.markdown('<div class="ef-nav-label">Resumo</div>', unsafe_allow_html=True)
    st.markdown(
        f'<div style="font-size:12px;color:var(--ef-muted);margin-bottom:8px;">'
        f"{html.escape(str(loja))}<br/>{html.escape(str(periodo))}</div>",
        unsafe_allow_html=True,
    )
    if df_atual is None or df_atual.empty:
        st.caption("Sem dados no período base.")
    else:
        _render_kpis(df_atual, fmt_br)

    st.markdown('<div class="ef-nav-label">Comparação</div>', unsafe_allow_html=True)
    st.markdown(
        f'<div style="font-size:12px;color:var(--ef-muted);margin-bottom:8px;">'
        f"{html.escape(str(periodo_ant or '—'))}</div>",
        unsafe_allow_html=True,
    )
    if df_ant is not None and not df_ant.empty:
        _render_kpis(df_ant, fmt_br)
    else:
        st.caption("Sem dados no período de comparação.")

    if pagina_atual != "operacional":
        st.caption("Envio de Report Operacional (E-mail) disponível na aba Visão Operacional.")
        return

    ctx_atual = (str(loja), str(periodo), str(periodo_ant))
    if st.session_state.get(KEY_EMAIL_CTX) != ctx_atual:
        st.session_state[KEY_EMAIL_CONFIRM] = False
        st.session_state[KEY_EMAIL_CTX] = ctx_atual
        st.session_state.pop(KEY_EMAIL_FEEDBACK, None)

    if st.button(
        "Enviar Report Operacional (E-mail)",
        width="stretch",
        type="primary",
        key="ef_email_report",
        help="Envia por e-mail o fechamento operacional FCERTA + bloco executivo de Caixa (EBITDA).",
    ):
        st.session_state.pop(KEY_EMAIL_FEEDBACK, None)
        if not periodo_ant:
            st.error("Período de comparação inválido.")
            st.session_state[KEY_EMAIL_CONFIRM] = False
        else:
            st.session_state[KEY_EMAIL_CONFIRM] = True
            st.session_state[KEY_EMAIL_CTX] = ctx_atual

    if st.session_state.get(KEY_EMAIL_CONFIRM):
        dest_txt = destino_preview.strip() if destino_preview else "configurado no .env"
        st.warning(
            f"Confirmar envio de e-mail SMTP?\n\n"
            f"- **Para:** `{dest_txt}`\n"
            f"- **Unidade:** {loja}\n"
            f"- **Período:** {periodo} vs {periodo_ant}"
        )
        c_ok, c_cancel = st.columns(2, gap="small")
        with c_ok:
            confirmar_click = st.button(
                "Confirmar envio",
                width="stretch",
                type="primary",
                key="ef_email_confirm_yes",
            )
        with c_cancel:
            cancelar_click = st.button(
                "Cancelar",
                width="stretch",
                key="ef_email_confirm_no",
            )
        if cancelar_click:
            st.session_state[KEY_EMAIL_CONFIRM] = False
            st.session_state.pop(KEY_EMAIL_FEEDBACK, None)
            st.rerun()
        elif confirmar_click:
            st.session_state[KEY_EMAIL_CONFIRM] = False
            with st.spinner("Gerando e-mail..."):
                sucesso, msg = enviar_email_fn(
                    df_atual,
                    df_ant,
                    periodo,
                    periodo_ant,
                    loja,
                    df_historico=filtros.get("df_historico"),
                    confirmado=True,
                )
            st.session_state[KEY_EMAIL_FEEDBACK] = ("success" if sucesso else "error", msg)
            st.rerun()

    feedback = st.session_state.pop(KEY_EMAIL_FEEDBACK, None)
    if feedback:
        nivel, fb_msg = feedback
        if nivel == "success":
            st.success(fb_msg)
        else:
            st.error(fb_msg)


def render_sidebar_filters(
    df_geral: pd.DataFrame,
    fmt_br: Callable,
    enviar_email_fn: Callable,
) -> Dict[str, Any]:
    """Compat: delega para topbar (não usar na sidebar). Preferir render_topbar_filters."""
    filtros = render_topbar_filters(df_geral)
    render_sidebar_resumo(filtros, fmt_br, enviar_email_fn)
    return filtros
