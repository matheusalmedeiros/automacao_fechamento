"""Calendário Comercial Interativo do Hub Executivo (meses anteriores, atual e futuros)."""
from __future__ import annotations

import calendar
import html as html_mod
from datetime import date, timedelta
from typing import Any, Dict, List, MutableMapping, Optional, Tuple

import pandas as pd
import streamlit as st

from src.forecast_baseline import _eh_ultimo_dia_mes, dias_uteis_mes_cheio
from src.utils import (
    _data_pascoa,
    apurar_calendario_comercial,
    feriados_comerciais,
    nome_feriado_comercial,
    peso_comercial_dia,
)
from ui.components import esc_md, tooltip_icon, tooltip_label
from ui.pages.tesouraria import fmt_moeda_compacta

_MESES_CURTOS = (
    "", "Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
    "Jul", "Ago", "Set", "Out", "Nov", "Dez",
)

STATE_CAL_YM = "hub_cal_ym"
STATE_CAL_SELECT = "hub_cal_select"
STATE_CAL_BASE_REF = "hub_cal_base_ref"


def deslocar_mes(year: int, month: int, delta: int) -> Tuple[int, int]:
    """Desloca (ano, mês) por ``delta`` meses, tratando virada de ano."""
    total = (int(year) * 12 + (int(month) - 1)) + int(delta)
    return (total // 12, (total % 12) + 1)


def formatar_mes_ano_curto(ym: Tuple[int, int]) -> str:
    """Formata (ano, mês) como 'Dez/2026', 'Jan/2027'."""
    y, m = int(ym[0]), int(ym[1])
    if 1 <= m <= 12:
        return f"{_MESES_CURTOS[m]}/{y:04d}"
    return f"{m:02d}/{y:04d}"


def formatar_mes_ano_num(ym: Tuple[int, int]) -> str:
    return f"{int(ym[1]):02d}/{int(ym[0]):04d}"


def gerar_opcoes_meses_calendario(
    base_ym: Tuple[int, int],
    *,
    min_ym: Tuple[int, int] = (2024, 1),
    max_ym: Tuple[int, int] = (2027, 12),
    margem_meses: int = 12,
) -> List[Tuple[int, int]]:
    """Lista ordenada cobrindo ao menos 01/2024–12/2027 e ±12 meses do período base."""
    inicio = min(min_ym, deslocar_mes(base_ym[0], base_ym[1], -margem_meses))
    fim = max(max_ym, deslocar_mes(base_ym[0], base_ym[1], margem_meses))
    out: List[Tuple[int, int]] = []
    cur = inicio
    while cur <= fim:
        out.append(cur)
        cur = deslocar_mes(cur[0], cur[1], 1)
    return out


def sincronizar_estado_calendario(
    state: MutableMapping[str, Any],
    periodo_base: str,
    base_ym: Tuple[int, int],
) -> Tuple[int, int]:
    """
    Mantém ``hub_cal_ym`` independente do filtro global enquanto o usuário navega.
    Ressincroniza automaticamente apenas quando o ``Período base`` global muda.
    """
    ref_salva = state.get(STATE_CAL_BASE_REF)
    if STATE_CAL_YM not in state or ref_salva != periodo_base:
        state[STATE_CAL_YM] = base_ym
        state[STATE_CAL_SELECT] = base_ym
        state[STATE_CAL_BASE_REF] = periodo_base
        return base_ym
    ym = state.get(STATE_CAL_YM)
    if not (isinstance(ym, tuple) and len(ym) == 2):
        state[STATE_CAL_YM] = base_ym
        state[STATE_CAL_SELECT] = base_ym
        return base_ym
    return (int(ym[0]), int(ym[1]))


def _encurtar_nome_feriado(nome: str) -> str:
    txt = str(nome or "").strip()
    if "—" in txt:
        txt = txt.split("—", 1)[1].strip()
    if ";" in txt:
        txt = txt.split(";", 1)[-1].strip()
    return txt


def listar_eventos_mes(year: int, month: int) -> Dict[str, Any]:
    """
    Lista feriados comerciais (peso 0,0) e pontos facultativos informativos (Carnaval, peso 1,0).
    Não altera a regra oficial de DU em ``src/utils.py``.
    """
    ultimo_dia = calendar.monthrange(year, month)[1]
    fer_set = feriados_comerciais([year])
    feriados: List[Dict[str, Any]] = []
    for day in range(1, ultimo_dia + 1):
        d = date(year, month, day)
        if d in fer_set:
            nome_completo = nome_feriado_comercial(d) or "Feriado"
            feriados.append(
                {
                    "data": d,
                    "data_curta": d.strftime("%d/%m"),
                    "nome": nome_completo,
                    "nome_curto": _encurtar_nome_feriado(nome_completo),
                }
            )

    pascoa = _data_pascoa(year)
    carnaval_datas = {
        pascoa - timedelta(days=48): "Carnaval (Seg. — ponto facultativo, dia útil 1,0)",
        pascoa - timedelta(days=47): "Carnaval (Ter. — ponto facultativo, dia útil 1,0)",
    }
    pontos_facultativos: List[Dict[str, Any]] = []
    fac_map: Dict[date, str] = {}
    for d_c, desc_c in sorted(carnaval_datas.items()):
        if d_c.year == year and d_c.month == month and d_c not in fer_set:
            fac_map[d_c] = desc_c
            pontos_facultativos.append(
                {"data": d_c, "data_curta": d_c.strftime("%d/%m"), "nome": desc_c}
            )

    partes_rodape: List[str] = []
    if feriados:
        itens_f = " · ".join(f"{f['data_curta']} {f['nome_curto']}" for f in feriados)
        partes_rodape.append(f"Feriados: {itens_f}")
    else:
        partes_rodape.append("Sem feriados cadastrados")

    if len(pontos_facultativos) == 2:
        d_ini = pontos_facultativos[0]["data_curta"]
        d_fim = pontos_facultativos[1]["data_curta"]
        partes_rodape.append(
            f"Ponto facultativo: {d_ini}–{d_fim} Carnaval (dia útil comercial, peso 1,0)"
        )
    elif len(pontos_facultativos) == 1:
        partes_rodape.append(
            f"Ponto facultativo: {pontos_facultativos[0]['data_curta']} Carnaval (útil, peso 1,0)"
        )

    return {
        "feriados": feriados,
        "pontos_facultativos": pontos_facultativos,
        "facultativos_map": fac_map,
        "texto_rodape": " · ".join(partes_rodape),
    }


def buscar_fechamento_mes_historico(
    df_historico: pd.DataFrame,
    year: int,
    month: int,
) -> Optional[Dict[str, Any]]:
    """Busca o fechamento mais recente do mês solicitado em ``df_historico`` (unidade já filtrada)."""
    if df_historico is None or df_historico.empty:
        return None
    mes_str = f"{int(month):02d}/{int(year):04d}"
    df = df_historico.copy()
    if "Mês/Ano" not in df.columns:
        if "Data Fim DT" in df.columns:
            df["Mês/Ano"] = pd.to_datetime(df["Data Fim DT"], errors="coerce").dt.strftime("%m/%Y")
        elif "Data Fim" in df.columns:
            df["Mês/Ano"] = pd.to_datetime(df["Data Fim"], dayfirst=True, errors="coerce").dt.strftime("%m/%Y")
        else:
            return None

    df_mes = df[df["Mês/Ano"].astype(str) == mes_str].copy()
    if df_mes.empty:
        return None

    if "Data Fim DT" in df_mes.columns:
        df_mes["_dt"] = pd.to_datetime(df_mes["Data Fim DT"], errors="coerce")
    elif "Data Fim" in df_mes.columns:
        df_mes["_dt"] = pd.to_datetime(df_mes["Data Fim"], dayfirst=True, errors="coerce")
    else:
        return None

    df_mes = df_mes.dropna(subset=["_dt"])
    if df_mes.empty:
        return None

    if "Nome da Loja" in df_mes.columns:
        idx = df_mes.groupby("Nome da Loja")["_dt"].idxmax()
        snap = df_mes.loc[idx]
    else:
        dt_max = df_mes["_dt"].max()
        snap = df_mes[df_mes["_dt"] == dt_max]

    venda = float(pd.to_numeric(snap.get("Venda Total", 0.0), errors="coerce").fillna(0.0).sum())
    du = 0.0
    if "Qtde Dias Uteis" in snap.columns:
        du = float(pd.to_numeric(snap["Qtde Dias Uteis"], errors="coerce").fillna(0.0).max() or 0.0)
    dt_max_val = snap["_dt"].max()
    if du <= 0:
        du = apurar_calendario_comercial(date(year, month, 1), dt_max_val.date())

    vdu = venda / du if du > 0 else 0.0
    return {
        "mes_ano": mes_str,
        "venda": round(venda, 2),
        "du": round(du, 2),
        "venda_du": round(vdu, 2),
        "data_fim": dt_max_val.date(),
        "fechado": bool(_eh_ultimo_dia_mes(dt_max_val)),
    }


def _fmt_du(valor: float) -> str:
    return f"{valor:.1f}".replace(".", ",")


def _fmt_delta_du(delta: float, mes_base_str: str) -> str:
    if abs(delta) < 0.05:
        return f"Igual a {mes_base_str} (0,0 DU)"
    sinal = "+" if delta > 0 else "-"
    return f"{sinal}{_fmt_du(abs(delta))} DU vs {mes_base_str}"


def resumir_mes_calendario(
    year: int,
    month: int,
    base_ym: Tuple[int, int],
    *,
    d0_base: date,
    d1_base: date,
    du_decorridos_base: float,
    vdu_atual: float,
    df_historico: Optional[pd.DataFrame] = None,
) -> Dict[str, Any]:
    """Calcula toda a inteligência contextual do mês exibido no calendário."""
    ym = (int(year), int(month))
    du_mes = float(dias_uteis_mes_cheio(date(year, month, 1)))
    du_mes_base = float(dias_uteis_mes_cheio(date(base_ym[0], base_ym[1], 1)))
    delta_du = round(du_mes - du_mes_base, 1)
    mes_base_str = formatar_mes_ano_num(base_ym)
    eventos = listar_eventos_mes(year, month)

    if ym == base_ym:
        modo = "atual"
        progresso_pct = min(100.0, (du_decorridos_base / du_mes * 100.0)) if du_mes > 0 else 0.0
        projecao_mes = vdu_atual * du_mes if vdu_atual > 0 else 0.0
        return {
            "modo": modo,
            "ym": ym,
            "mes_ano": formatar_mes_ano_num(ym),
            "du_mes": du_mes,
            "du_mes_base": du_mes_base,
            "delta_du": delta_du,
            "delta_du_txt": _fmt_delta_du(delta_du, mes_base_str),
            "du_decorridos": du_decorridos_base,
            "progresso_pct": round(progresso_pct, 1),
            "vdu_atual": vdu_atual,
            "projecao_mes": round(projecao_mes, 2),
            "d0_base": d0_base,
            "d1_base": d1_base,
            "fechamento": None,
            "estimativa_ref": round(projecao_mes, 2),
            "eventos": eventos,
        }

    if ym < base_ym:
        fech = buscar_fechamento_mes_historico(df_historico, year, month) if df_historico is not None else None
        return {
            "modo": "passado",
            "ym": ym,
            "mes_ano": formatar_mes_ano_num(ym),
            "du_mes": du_mes,
            "du_mes_base": du_mes_base,
            "delta_du": delta_du,
            "delta_du_txt": _fmt_delta_du(delta_du, mes_base_str),
            "du_decorridos": du_mes,
            "progresso_pct": 100.0,
            "vdu_atual": vdu_atual,
            "projecao_mes": None,
            "d0_base": d0_base,
            "d1_base": d1_base,
            "fechamento": fech,
            "estimativa_ref": None,
            "eventos": eventos,
        }

    estimativa_ref = vdu_atual * du_mes if vdu_atual > 0 else 0.0
    return {
        "modo": "futuro",
        "ym": ym,
        "mes_ano": formatar_mes_ano_num(ym),
        "du_mes": du_mes,
        "du_mes_base": du_mes_base,
        "delta_du": delta_du,
        "delta_du_txt": _fmt_delta_du(delta_du, mes_base_str),
        "du_decorridos": 0.0,
        "progresso_pct": 0.0,
        "vdu_atual": vdu_atual,
        "projecao_mes": None,
        "d0_base": d0_base,
        "d1_base": d1_base,
        "fechamento": None,
        "estimativa_ref": round(estimativa_ref, 2),
        "eventos": eventos,
    }


def _ir_para_mes(ym: Tuple[int, int], opcoes: List[Tuple[int, int]]) -> None:
    if ym in opcoes:
        st.session_state[STATE_CAL_YM] = ym
        st.session_state[STATE_CAL_SELECT] = ym


def _ao_selecionar_mes() -> None:
    val = st.session_state.get(STATE_CAL_SELECT)
    if isinstance(val, tuple) and len(val) == 2:
        st.session_state[STATE_CAL_YM] = (int(val[0]), int(val[1]))


def classificar_celula_calendario(
    cur: date,
    *,
    modo: str,
    d0_base: date,
    d1_base: date,
    peso: float,
    eh_feriado: bool,
    eh_facultativo: bool = False,
) -> Tuple[str, str]:
    """
    Classifica uma célula do calendário em (classes_css, rotulo_peso) com paleta consistente:
    - Feriado (0,0): day-holiday (sempre destacado em passado, atual e futuro)
    - Domingo (0,0): day-sunday
    - Sábado (0,2): day-saturday + state-done / state-future
    - Dia útil (1,0): day-work + state-done / state-future (+ day-facultativo para Carnaval)
    """
    if modo == "passado":
        decorrido = True
    elif modo == "atual":
        decorrido = d0_base <= cur <= d1_base
    else:
        decorrido = False

    state_cls = "state-done" if decorrido else "state-future"

    if eh_feriado:
        return f"ef-cal-cell day-holiday {state_cls}", "Feriado"
    if cur.weekday() == 6:
        return f"ef-cal-cell day-sunday {state_cls}", "0,0"
    if cur.weekday() == 5:
        return f"ef-cal-cell day-saturday {state_cls}", "0,2"

    cls = f"ef-cal-cell day-work {state_cls}"
    if eh_facultativo:
        cls += " day-facultativo"
    return cls, f"{peso:.1f}".replace(".", ",")


def _nav_button(
    *,
    key: str,
    material_icon: str,
    fallback_label: str,
    disabled: bool,
    on_click,
    args: tuple,
) -> None:
    """Botão compacto quadrado de seta usando ícone nativo Material sem tooltip (help=None)."""
    try:
        st.button(
            "",
            icon=material_icon,
            key=key,
            disabled=disabled,
            on_click=on_click,
            args=args,
            width="content",
        )
    except TypeError:
        st.button(
            fallback_label,
            key=key,
            disabled=disabled,
            on_click=on_click,
            args=args,
        )


def _nav_reset_button(*, on_click, args: tuple) -> None:
    """Botão compacto 'Mês base' ajustado ao conteúdo com ícone discreto."""
    try:
        st.button(
            "Mês base",
            icon=":material/today:",
            key="hub_cal_reset",
            on_click=on_click,
            args=args,
            width="content",
        )
    except TypeError:
        st.button(
            "↺ Mês base",
            key="hub_cal_reset",
            on_click=on_click,
            args=args,
        )


def _nav_selectbox(opcoes: List[Tuple[int, int]]) -> None:
    """Seletor compacto Mês/Ano proporcional ao rótulo (ex.: 'Jan/2027')."""
    try:
        st.selectbox(
            "Mês / Ano",
            options=opcoes,
            format_func=formatar_mes_ano_curto,
            key=STATE_CAL_SELECT,
            label_visibility="collapsed",
            width=148,
            on_change=_ao_selecionar_mes,
        )
    except TypeError:
        st.selectbox(
            "Mês / Ano",
            options=opcoes,
            format_func=formatar_mes_ano_curto,
            key=STATE_CAL_SELECT,
            label_visibility="collapsed",
            on_change=_ao_selecionar_mes,
        )


def _abrir_toolbar_nav():
    """Container horizontal nativo do Streamlit 1.62+ (com fallback seguro)."""
    try:
        return st.container(
            horizontal=True,
            vertical_alignment="center",
            gap="xsmall",
            key="hub_cal_nav_bar",
        )
    except TypeError:
        return st.container()


def render_calendario_comercial(ctx: Any) -> None:
    """Renderiza o Calendário Comercial navegável (meses passados, atual e futuros)."""
    df = ctx.df_atual
    if df is None or df.empty or "Data inicial" not in df.columns:
        st.markdown("#### Calendário comercial")
        st.info("Sem datas para montar o calendário comercial.")
        return

    dt_ini = pd.to_datetime(df["Data inicial"].iloc[0], dayfirst=True, errors="coerce")
    dt_fim = pd.to_datetime(df["Data Fim"].iloc[0], dayfirst=True, errors="coerce")
    if pd.isna(dt_ini) or pd.isna(dt_fim):
        st.markdown("#### Calendário comercial")
        st.info("Datas do período inválidas.")
        return

    d0_base, d1_base = dt_ini.date(), dt_fim.date()
    base_ym = (d1_base.year, d1_base.month)
    periodo_ref = str(getattr(ctx, "periodo_selecionado", "") or d1_base.strftime("%d/%m/%Y"))

    du_base = float(df["Qtde Dias Uteis"].max() or 0.0) if "Qtde Dias Uteis" in df.columns else 0.0
    if du_base <= 0:
        du_base = apurar_calendario_comercial(d0_base, d1_base)
    venda_base = float(df["Venda Total"].sum()) if "Venda Total" in df.columns else 0.0
    vdu_atual = venda_base / du_base if du_base > 0 else 0.0

    opcoes = gerar_opcoes_meses_calendario(base_ym)
    ym_atual = sincronizar_estado_calendario(st.session_state, periodo_ref, base_ym)
    if ym_atual not in opcoes:
        ym_atual = base_ym
        st.session_state[STATE_CAL_YM] = base_ym
        st.session_state[STATE_CAL_SELECT] = base_ym

    resumo = resumir_mes_calendario(
        ym_atual[0],
        ym_atual[1],
        base_ym,
        d0_base=d0_base,
        d1_base=d1_base,
        du_decorridos_base=du_base,
        vdu_atual=vdu_atual,
        df_historico=getattr(ctx, "df_historico", None),
    )

    modo = resumo["modo"]
    badge_map = {
        "atual": ("Mês base", "ef-cal-mode-pill"),
        "passado": ("Passado", "ef-cal-mode-pill past"),
        "futuro": ("Futuro", "ef-cal-mode-pill future"),
    }
    badge_txt, badge_cls = badge_map[modo]
    st.markdown(
        f"<div class='ef-cal-header-row'>"
        f"<span class='ef-cal-title'>Calendário comercial</span>"
        f"<span class='{badge_cls}'>{html_mod.escape(badge_txt)}</span>"
        f"</div>",
        unsafe_allow_html=True,
    )

    # Toolbar compacta e agrupada (sem esticar em monitores largos e sem help= nas setas)
    fora_do_base = ym_atual != base_ym
    prev_ym = deslocar_mes(ym_atual[0], ym_atual[1], -1)
    next_ym = deslocar_mes(ym_atual[0], ym_atual[1], 1)

    if st.session_state.get(STATE_CAL_SELECT) != ym_atual:
        st.session_state[STATE_CAL_SELECT] = ym_atual

    with _abrir_toolbar_nav():
        _nav_button(
            key="hub_cal_prev",
            material_icon=":material/chevron_left:",
            fallback_label="←",
            disabled=(prev_ym not in opcoes),
            on_click=_ir_para_mes,
            args=(prev_ym, opcoes),
        )
        _nav_selectbox(opcoes)
        _nav_button(
            key="hub_cal_next",
            material_icon=":material/chevron_right:",
            fallback_label="→",
            disabled=(next_ym not in opcoes),
            on_click=_ir_para_mes,
            args=(next_ym, opcoes),
        )
        if fora_do_base:
            _nav_reset_button(
                on_click=_ir_para_mes,
                args=(base_ym, opcoes),
            )

    du_mes_txt = _fmt_du(resumo["du_mes"])
    tip_du_mes = (
        f"Total de dias úteis comerciais de {resumo['mes_ano']} (1º ao último dia). "
        "Seg–sex 1,0; sáb 0,2; domingo/feriado 0,0. Carnaval permanece útil (1,0)."
    )
    st.markdown(
        f"<div class='ef-cal-du-badge'>"
        f"<span class='ef-cal-du-label'>DU mês {resumo['mes_ano']} {tooltip_icon(tip_du_mes)}</span>"
        f"<span class='ef-cal-du-value'>{du_mes_txt}</span>"
        f"</div>",
        unsafe_allow_html=True,
    )

    if modo == "atual":
        pct_prog = resumo["progresso_pct"]
        pct_txt = f"{pct_prog:.1f}".replace(".", ",")
        du_dec_txt = _fmt_du(resumo["du_decorridos"])
        proj_txt = fmt_moeda_compacta(resumo["projecao_mes"], com_prefixo=True)
        vdu_txt = ctx.fmt_br(resumo["vdu_atual"], precision=2)
        st.markdown(
            f"<div class='ef-cal-progress-wrap'>"
            f"<div class='ef-cal-progress-meta'>"
            f"<span>DU decorridos: <b>{du_dec_txt} / {du_mes_txt}</b></span>"
            f"<span><b>{pct_txt}%</b></span>"
            f"</div>"
            f"<div class='ef-cal-progress-track'>"
            f"<div class='ef-cal-progress-fill' style='width:{min(100.0, max(0.0, pct_prog)):.1f}%'></div>"
            f"</div>"
            f"</div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            f"<div class='ef-cal-meta'>"
            f"<b>Período:</b> {d0_base.strftime('%d/%m')} → {d1_base.strftime('%d/%m/%Y')} · "
            f"{tooltip_label('Venda/DU', 'Venda Total ÷ DU ponderados do período.')}: <b>{html_mod.escape(vdu_txt)}</b> · "
            f"<b>Projeção mês:</b> {html_mod.escape(proj_txt)}"
            f"</div>",
            unsafe_allow_html=True,
        )
    elif modo == "passado":
        fech = resumo["fechamento"]
        delta_txt = html_mod.escape(resumo["delta_du_txt"])
        if fech:
            venda_r = html_mod.escape(ctx.fmt_br(fech["venda"], precision=2))
            vdu_r = html_mod.escape(ctx.fmt_br(fech["venda_du"], precision=2))
            tag_corte = "" if fech["fechado"] else f" (até {fech['data_fim'].strftime('%d/%m')})"
            st.markdown(
                f"<div class='ef-cal-meta'>"
                f"<b>Venda real{html_mod.escape(tag_corte)}:</b> {venda_r} · "
                f"<b>Venda/DU real:</b> {vdu_r} · "
                f"<span>{delta_txt}</span>"
                f"</div>",
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                f"<div class='ef-cal-meta'>"
                f"Sem fechamento registrado para {html_mod.escape(resumo['mes_ano'])} nesta unidade · "
                f"<span>{delta_txt}</span>"
                f"</div>",
                unsafe_allow_html=True,
            )
    else:
        est_txt = html_mod.escape(ctx.fmt_br(resumo["estimativa_ref"], precision=0)) if resumo["estimativa_ref"] else "—"
        st.markdown(
            f"<div class='ef-cal-meta'>"
            f"<b>Comparação:</b> {html_mod.escape(resumo['delta_du_txt'])} · "
            f"<b>Ref. ritmo atual:</b> {est_txt}"
            f"</div>",
            unsafe_allow_html=True,
        )
        st.caption(esc_md("Estimativa de referência: Venda/DU do mês base × DU deste mês (não é forecast oficial)."))

    year, month = ym_atual
    feriados = feriados_comerciais([year])
    facultativos_map = resumo["eventos"]["facultativos_map"]
    weeks = calendar.monthcalendar(year, month)
    headers = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
    cells = [f'<div class="ef-cal-cell header">{h}</div>' for h in headers]

    for week in weeks:
        for i, day in enumerate(week):
            if day == 0:
                cells.append('<div class="ef-cal-cell empty"></div>')
                continue
            cur = date(year, month, day)
            peso = peso_comercial_dia(cur, feriados)
            nome_fer = nome_feriado_comercial(cur)
            eh_feriado = nome_fer is not None
            nome_fac = facultativos_map.get(cur)

            cls, peso_txt = classificar_celula_calendario(
                cur,
                modo=modo,
                d0_base=d0_base,
                d1_base=d1_base,
                peso=peso,
                eh_feriado=eh_feriado,
                eh_facultativo=bool(nome_fac),
            )

            title_attr = ""
            dot = ""
            if eh_feriado:
                safe_nome = html_mod.escape(nome_fer, quote=True)
                title_attr = f' title="{safe_nome}" data-feriado="{safe_nome}"'
                dot = '<span class="ef-cal-holiday-dot" aria-hidden="true"></span>'
            elif nome_fac:
                safe_fac = html_mod.escape(nome_fac, quote=True)
                title_attr = f' title="{safe_fac}" data-feriado="{safe_fac}"'
                dot = '<span class="ef-cal-holiday-dot facultativo" aria-hidden="true"></span>'

            cells.append(
                f'<div class="{cls}"{title_attr}>'
                f"{dot}"
                f'<span class="ef-cal-day">{day}</span>'
                f'<span class="ef-cal-peso">{peso_txt}</span>'
                f"</div>"
            )

    st.markdown(f'<div class="ef-cal-grid">{"".join(cells)}</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="ef-cal-legend">'
        '<span class="ef-cal-leg-item"><span class="ef-cal-swatch work"></span>Útil 1,0</span>'
        '<span class="ef-cal-leg-item"><span class="ef-cal-swatch sat"></span>Sábado 0,2</span>'
        '<span class="ef-cal-leg-item"><span class="ef-cal-swatch sun"></span>Domingo 0,0</span>'
        '<span class="ef-cal-leg-item"><span class="ef-cal-swatch hol"></span>Feriado</span>'
        "</div>",
        unsafe_allow_html=True,
    )
    st.markdown(
        f"<div class='ef-cal-footer'>{html_mod.escape(resumo['eventos']['texto_rodape'])}</div>",
        unsafe_allow_html=True,
    )
