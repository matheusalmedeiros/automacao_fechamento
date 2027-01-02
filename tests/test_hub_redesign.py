"""Testes unitários offline do Redesign Executivo do Hub Executivo."""
from __future__ import annotations

import ast
import json
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

import dashboard
from src.utils import feriados_comerciais, peso_comercial_dia
from ui import filters_panel, hub_calendar, hub_catalog, hub_prefs
from ui.pages import hub as hub_page

RAIZ = Path(__file__).resolve().parent.parent


def _df_atual_sample() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Data inicial": "01/12/2026",
                "Data Fim": "26/12/2026",
                "Data Fim DT": pd.Timestamp("2026-12-26"),
                "Mês/Ano": "12/2026",
                "Qtde Dias Uteis": 17.8,
                "Filial de Origem": 2,
                "Nome da Loja": "Brasil",
                "Venda Total": 1_000_000.0,
                "Margem Bruta Total": 620_000.0,
                "CMV Total": 150_000.0,
                "Desconto Total": 50_000.0,
                "Venda Revenda": 200_000.0,
                "Venda Requisição": 800_000.0,
                "CHECK1": "OK",
                "CHECK2": "OK",
            },
            {
                "Data inicial": "01/12/2026",
                "Data Fim": "26/12/2026",
                "Data Fim DT": pd.Timestamp("2026-12-26"),
                "Mês/Ano": "12/2026",
                "Qtde Dias Uteis": 17.8,
                "Filial de Origem": 5,
                "Nome da Loja": "Amostras",
                "Venda Total": 500.0,
                "Margem Bruta Total": 0.0,
                "CMV Total": 600.0,
                "Desconto Total": 0.0,
                "Venda Revenda": 0.0,
                "Venda Requisição": 500.0,
                "CHECK1": "OK",
                "CHECK2": "ERRO",
            },
        ]
    )


def _df_ant_sample() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Data inicial": "01/11/2026",
                "Data Fim": "26/11/2026",
                "Data Fim DT": pd.Timestamp("2026-11-26"),
                "Mês/Ano": "11/2026",
                "Qtde Dias Uteis": 17.6,
                "Filial de Origem": 2,
                "Nome da Loja": "Brasil",
                "Venda Total": 950_000.0,
                "Margem Bruta Total": 590_000.0,
                "CMV Total": 160_000.0,
                "Desconto Total": 45_000.0,
                "Venda Revenda": 190_000.0,
                "Venda Requisição": 760_000.0,
                "CHECK1": "OK",
                "CHECK2": "OK",
            },
        ]
    )


def _df_historico_sample() -> pd.DataFrame:
    return pd.concat(
        [
            pd.DataFrame(
                [
                    {
                        "Data inicial": "01/10/2026",
                        "Data Fim": "31/10/2026",
                        "Data Fim DT": pd.Timestamp("2026-10-31"),
                        "Mês/Ano": "10/2026",
                        "Qtde Dias Uteis": 21.8,
                        "Filial de Origem": 2,
                        "Nome da Loja": "Brasil",
                        "Venda Total": 1_450_000.0,
                        "Margem Bruta Total": 890_000.0,
                        "CMV Total": 210_000.0,
                        "CHECK1": "OK",
                        "CHECK2": "OK",
                    },
                    {
                        "Data inicial": "01/11/2026",
                        "Data Fim": "30/11/2026",
                        "Data Fim DT": pd.Timestamp("2026-11-30"),
                        "Mês/Ano": "11/2026",
                        "Qtde Dias Uteis": 19.8,
                        "Filial de Origem": 2,
                        "Nome da Loja": "Brasil",
                        "Venda Total": 1_590_000.0,
                        "Margem Bruta Total": 980_000.0,
                        "CMV Total": 225_000.0,
                        "CHECK1": "OK",
                        "CHECK2": "OK",
                    },
                ]
            ),
            _df_ant_sample(),
            _df_atual_sample(),
        ],
        ignore_index=True,
    )


def _df_caixa_sample() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"Mês/Ano": "11/2026", "Macro_Categoria": "RECEITA_OPERACIONAL_BRUTA", "Valor (R$)": 1_400_000.0},
            {"Mês/Ano": "11/2026", "Macro_Categoria": "DESPESAS_PESSOAL", "Valor (R$)": -400_000.0},
            {"Mês/Ano": "11/2026", "Macro_Categoria": "ENCARGOS_PESSOAL", "Valor (R$)": -100_000.0},
            {"Mês/Ano": "11/2026", "Macro_Categoria": "SERVICOS_TERCEIROS", "Valor (R$)": -700_000.0},
            {"Mês/Ano": "12/2026", "Macro_Categoria": "RECEITA_OPERACIONAL_BRUTA", "Valor (R$)": 1_200_000.0},
            {"Mês/Ano": "12/2026", "Macro_Categoria": "DESPESAS_PESSOAL", "Valor (R$)": -450_000.0},
            {"Mês/Ano": "12/2026", "Macro_Categoria": "ENCARGOS_PESSOAL", "Valor (R$)": -150_000.0},
            {"Mês/Ano": "12/2026", "Macro_Categoria": "SERVICOS_TERCEIROS", "Valor (R$)": -500_000.0},
        ]
    )


def _tes_posicao_sample() -> dict:
    return {
        "dia_ref": "2026-12-28",
        "caixa_livre": 67791.69,
        "caixa_livre_delta_pct": 10.4,
        "pagbank_a_receber": 242187.66,
        "pagbank_delta_pct": 0.0,
        "a_receber_outros": 126558.71,
        "caixa_total": 436538.06,
        "caixa_total_delta_pct": 1.5,
        "dias_ate_negativo": 6,
        "proximo_dia_negativo": {"data": "2027-01-04", "valor": -47485.90},
    }


def _tes_bloco_sample() -> dict:
    return {
        "mes_ano": "11/2026",
        "disponivel": True,
        "pessoal": 575410.77,
        "total_dividas": 1576068.76,
        "derivados": {"ciclo_financeiro": 127.11},
        "comparativo_mom": {
            "mes_anterior": "10/2026",
            "pessoal_pct_faturamento": 39.9,
            "pessoal_mom_pct": 5.2,
            "total_dividas_mom_pct": -2.4,
            "ciclo_financeiro_delta_dias": -3.1,
        },
    }


# --- 1. DEFAULT_KPIS (8 itens em 2×4) + catálogo expandido ---

def test_default_kpis_2x4_e_novos_kpis_do_catalogo() -> None:
    assert hub_prefs.SCHEMA_VERSION == 2
    assert hub_prefs.DEFAULT_KPIS == [
        "venda_total",
        "margem_bruta",
        "cmv_total",
        "venda_du",
        "ebitda_caixa",
        "tesouraria_caixa_livre",
        "tesouraria_caixa_total",
        "tesouraria_dias_negativo",
    ]
    assert len(hub_prefs.DEFAULT_KPIS) == 8

    obrigatorios = {
        "ebitda_caixa",
        "tesouraria_caixa_total",
        "tesouraria_pagbank_receber",
        "projecao_venda_mes",
        "margem_bruta_pct",
        "cmv_pct",
        "pessoal_pct_fat",
        "tesouraria_dividas_totais",
        "tesouraria_ciclo_financeiro",
    }
    ids_visiveis = {c.id for c in hub_catalog.list_kpis()}
    assert obrigatorios.issubset(ids_visiveis)
    # Alias legado preservado sem duplicar na lista visível
    assert hub_catalog.CATALOG_BY_ID["pct_margem"] is hub_catalog.CATALOG_BY_ID["margem_bruta_pct"]

    ctx = hub_catalog.HubCtx(
        df_atual=_df_atual_sample(),
        df_ant=_df_ant_sample(),
        df_historico=_df_historico_sample(),
        df_caixa=_df_caixa_sample(),
        periodo_selecionado="26/12/2026",
        periodo_anterior="26/11/2026",
        loja_selecionada="Toda a Rede",
        fmt_br=dashboard.fmt_br,
        calcular_variacao=dashboard.calcular_variacao,
        tesouraria_posicao=_tes_posicao_sample(),
        tesouraria_bloco_mensal=_tes_bloco_sample(),
    )

    margem = hub_catalog.CATALOG_BY_ID["margem_bruta"].compute(ctx)
    assert "62,0%" in (margem["subtitle"] or "")

    cmv = hub_catalog.CATALOG_BY_ID["cmv_total"].compute(ctx)
    assert "15,1%" in (cmv["subtitle"] or "")

    vdu = hub_catalog.CATALOG_BY_ID["venda_du"].compute(ctx)
    assert "Projeção mês:" in (vdu["subtitle"] or "")

    ebitda = hub_catalog.CATALOG_BY_ID["ebitda_caixa"].compute(ctx)
    assert ebitda["value"] == "R$ 100.000,00"
    assert "Dez/26 (parcial)" in (ebitda["subtitle"] or "")
    assert "8,3% da rec." in (ebitda["subtitle"] or "")
    assert "vs. Nov/26" in (ebitda["delta"] or "")

    # Mês fechado (30/11/2026) NÃO exibe "(parcial)" no subtítulo do EBITDA Caixa
    df_nov_fechado = _df_historico_sample()
    df_nov_fechado = df_nov_fechado[df_nov_fechado["Data Fim"] == "30/11/2026"].copy()
    ctx_fechado = hub_catalog.HubCtx(
        df_atual=df_nov_fechado,
        df_ant=pd.DataFrame(),
        df_historico=df_nov_fechado,
        df_caixa=_df_caixa_sample(),
        periodo_selecionado="30/11/2026",
        periodo_anterior="",
        loja_selecionada="Toda a Rede",
        fmt_br=dashboard.fmt_br,
        calcular_variacao=dashboard.calcular_variacao,
    )
    ebitda_fechado = hub_catalog.CATALOG_BY_ID["ebitda_caixa"].compute(ctx_fechado)
    assert "Nov/26" in (ebitda_fechado["subtitle"] or "")
    assert "(parcial)" not in (ebitda_fechado["subtitle"] or "")

    cx_tot = hub_catalog.CATALOG_BY_ID["tesouraria_caixa_total"].compute(ctx)
    assert cx_tot["value"] == "R$ 436.538,06"
    assert "Livre + PagBank + Outros" in (cx_tot["subtitle"] or "")

    pagb = hub_catalog.CATALOG_BY_ID["tesouraria_pagbank_receber"].compute(ctx)
    assert "Recebíveis PagBank · Ref. 28/12/2026" == pagb["subtitle"]
    assert "213d" not in (pagb["subtitle"] or "")

    proj = hub_catalog.CATALOG_BY_ID["projecao_venda_mes"].compute(ctx)
    assert proj["value"].startswith("R$ ")
    assert "/DU ×" in (proj["subtitle"] or "")

    pessoal = hub_catalog.CATALOG_BY_ID["pessoal_pct_fat"].compute(ctx)
    assert pessoal["value"] == "39,9%"
    assert "vs. Out/26" in (pessoal["delta"] or "")

    div = hub_catalog.CATALOG_BY_ID["tesouraria_dividas_totais"].compute(ctx)
    assert div["value"] == "R$ 1.576.068,76"
    assert div["dir"] == "up"  # redução de dívida é favorável

    ciclo = hub_catalog.CATALOG_BY_ID["tesouraria_ciclo_financeiro"].compute(ctx)
    assert ciclo["value"] == "127,1 dias"
    assert ciclo["dir"] == "up"  # redução de ciclo é favorável

    # Fallback gracioso sem dados de tesouraria / caixa
    ctx_vazio = hub_catalog.HubCtx(
        df_atual=pd.DataFrame(),
        df_ant=pd.DataFrame(),
        df_historico=pd.DataFrame(),
        df_caixa=pd.DataFrame(),
        periodo_selecionado="",
        periodo_anterior="",
        loja_selecionada="Toda a Rede",
        fmt_br=dashboard.fmt_br,
        calcular_variacao=dashboard.calcular_variacao,
    )
    for kid in (
        "ebitda_caixa",
        "tesouraria_caixa_livre",
        "tesouraria_caixa_total",
        "tesouraria_dias_negativo",
        "projecao_venda_mes",
        "cmv_pct",
        "pessoal_pct_fat",
        "tesouraria_dividas_totais",
        "tesouraria_ciclo_financeiro",
    ):
        assert hub_catalog.CATALOG_BY_ID[kid].compute(ctx_vazio)["value"] == "—"

    # Fallback EBITDA Caixa usa último mês disponível quando mês base não tem caixa
    ctx_fb_caixa = hub_catalog.HubCtx(
        df_atual=pd.DataFrame([{"Mês/Ano": "01/2027", "Venda Total": 100.0}]),
        df_ant=pd.DataFrame(),
        df_historico=pd.DataFrame(),
        df_caixa=_df_caixa_sample(),
        periodo_selecionado="09/01/2027",
        periodo_anterior="",
        loja_selecionada="Toda a Rede",
        fmt_br=dashboard.fmt_br,
        calcular_variacao=dashboard.calcular_variacao,
    )
    eb_fb = hub_catalog.CATALOG_BY_ID["ebitda_caixa"].compute(ctx_fb_caixa)
    assert eb_fb["value"] == "R$ 100.000,00"
    assert "Dez/26" in (eb_fb["subtitle"] or "")


# --- 2. Migração hub_layout.json legado -> schema_version 2 ---

def test_migracao_hub_layout_legado_para_v2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "hub_layout.json"
    monkeypatch.setattr(hub_prefs, "LAYOUT_PATH", target)

    # Sem schema_version (mesmo com lista customizada antiga) -> migra para padrão v2
    target.write_text(
        json.dumps({"pinned_kpis": ["venda_total", "du_mes"], "pinned_widgets": ["calendario_du"]}),
        encoding="utf-8",
    )
    assert hub_prefs.load_layout() == {
        "pinned_kpis": hub_prefs.DEFAULT_KPIS,
        "pinned_widgets": ["calendario_du"],
    }

    # Lista legada de 5 ou 6 itens mesmo com schema_version=2 -> migra para padrão v2
    for legado in (
        hub_prefs.LEGACY_DEFAULT_KPIS,
        hub_prefs.LEGACY_DEFAULT_KPIS_V1_5,
        hub_prefs.LEGACY_DEFAULT_KPIS_V1_6,
    ):
        target.write_text(
            json.dumps(
                {
                    "schema_version": 2,
                    "pinned_kpis": list(legado),
                    "pinned_widgets": list(hub_prefs.DEFAULT_WIDGETS),
                }
            ),
            encoding="utf-8",
        )
        assert hub_prefs.load_layout()["pinned_kpis"] == hub_prefs.DEFAULT_KPIS

    # Customização na v2 (com alias pct_margem) é preservada e normalizada
    assert hub_prefs.save_layout(["venda_total", "pct_margem", "cmv_pct"], ["trend_venda"]) is True
    raw = json.loads(target.read_text(encoding="utf-8"))
    assert raw["schema_version"] == 2
    assert raw["pinned_kpis"] == ["venda_total", "margem_bruta_pct", "cmv_pct"]
    assert hub_prefs.load_layout() == {
        "pinned_kpis": ["venda_total", "margem_bruta_pct", "cmv_pct"],
        "pinned_widgets": ["trend_venda"],
    }

    # Proteção contra layout vazio: save_layout recusa []+[] e load_layout recupera padrão executivo
    assert hub_prefs.save_layout([], []) is False
    target.write_text(
        json.dumps({"schema_version": 2, "pinned_kpis": [], "pinned_widgets": []}),
        encoding="utf-8",
    )
    assert hub_prefs.load_layout() == hub_prefs.default_layout()


# --- 3. Calendário Comercial Navegável ---

def test_calendario_navegacao_feriados_2027_passado_e_futuro() -> None:
    # Virada de ano exata
    assert hub_calendar.deslocar_mes(2026, 12, 1) == (2027, 1)
    assert hub_calendar.deslocar_mes(2027, 1, -1) == (2026, 12)
    assert hub_calendar.deslocar_mes(2026, 1, 14) == (2027, 3)

    opcoes = hub_calendar.gerar_opcoes_meses_calendario((2026, 12))
    assert (2024, 1) in opcoes
    assert (2027, 12) in opcoes
    assert (2025, 12) in opcoes

    # Sincronização independente do filtro global
    state: dict = {}
    assert hub_calendar.sincronizar_estado_calendario(state, "26/12/2026", (2026, 12)) == (2026, 12)
    state[hub_calendar.STATE_CAL_YM] = (2027, 1)
    # Mesmo período base -> preserva mês navegado
    assert hub_calendar.sincronizar_estado_calendario(state, "26/12/2026", (2026, 12)) == (2027, 1)
    # Mudou período base global -> ressincroniza
    assert hub_calendar.sincronizar_estado_calendario(state, "30/11/2026", (2026, 11)) == (2026, 11)

    # Feriados de 2027 + Carnaval informativo mantendo peso 1,0
    ev_dez26 = hub_calendar.listar_eventos_mes(2026, 12)
    assert "08/12 Imaculada Conceição" in ev_dez26["texto_rodape"]
    assert "25/12 Natal" in ev_dez26["texto_rodape"]

    ev_jan27 = hub_calendar.listar_eventos_mes(2027, 1)
    assert "01/01 Confraternização Universal" in ev_jan27["texto_rodape"]

    ev_fev27 = hub_calendar.listar_eventos_mes(2027, 2)
    assert "Sem feriados cadastrados" in ev_fev27["texto_rodape"]
    assert "08/02–09/02 Carnaval" in ev_fev27["texto_rodape"]
    fer27 = feriados_comerciais([2027])
    assert peso_comercial_dia(date(2027, 2, 8), fer27) == 1.0
    assert peso_comercial_dia(date(2027, 2, 9), fer27) == 1.0
    assert date(2027, 5, 27) in fer27  # Corpus Christi 2027

    # Resumos contextuais: passado (11/2026), atual (12/2026), futuro (01/2027)
    df_hist = _df_historico_sample()
    res_atual = hub_calendar.resumir_mes_calendario(
        2026, 12, (2026, 12),
        d0_base=date(2026, 12, 1), d1_base=date(2026, 12, 26),
        du_decorridos_base=17.8, vdu_atual=56200.0, df_historico=df_hist,
    )
    assert res_atual["modo"] == "atual"
    assert res_atual["progresso_pct"] > 70.0
    assert res_atual["projecao_mes"] == pytest.approx(56200.0 * res_atual["du_mes"], rel=1e-3)

    res_pass = hub_calendar.resumir_mes_calendario(
        2026, 11, (2026, 12),
        d0_base=date(2026, 12, 1), d1_base=date(2026, 12, 26),
        du_decorridos_base=17.8, vdu_atual=56200.0, df_historico=df_hist,
    )
    assert res_pass["modo"] == "passado"
    assert res_pass["fechamento"] is not None
    assert res_pass["fechamento"]["venda"] == pytest.approx(1_590_000.0)
    assert res_pass["fechamento"]["venda_du"] == pytest.approx(1_590_000.0 / 19.8, rel=1e-3)

    res_fut = hub_calendar.resumir_mes_calendario(
        2027, 1, (2026, 12),
        d0_base=date(2026, 12, 1), d1_base=date(2026, 12, 26),
        du_decorridos_base=17.8, vdu_atual=56200.0, df_historico=df_hist,
    )
    assert res_fut["modo"] == "futuro"
    assert "vs 12/2026" in res_fut["delta_du_txt"] or "Igual a 12/2026" in res_fut["delta_du_txt"]
    assert res_fut["estimativa_ref"] == pytest.approx(56200.0 * res_fut["du_mes"], rel=1e-3)


# --- 4. Grade sem card órfão + Polimento dos blocos inferiores ---

def test_distribuir_grid_kpis_sem_card_orfao() -> None:
    assert hub_page.distribuir_grid_kpis([]) == (0, [])
    for n in (1, 2):
        n_cols, rows = hub_page.distribuir_grid_kpis([f"k{i}" for i in range(n)])
        assert n_cols == 2 and len(rows) == 1
    for n in (3, 5, 6, 9):
        n_cols, rows = hub_page.distribuir_grid_kpis([f"k{i}" for i in range(n)])
        assert n_cols == 3
        assert sum(len(r) for r in rows) == n
    for n in (4, 7, 8, 10, 11, 12):
        n_cols, rows = hub_page.distribuir_grid_kpis([f"k{i}" for i in range(n)])
        assert n_cols == 4
        assert sum(len(r) for r in rows) == n


def test_polimento_tendencia_ranking_e_integridade() -> None:
    df_agg = pd.DataFrame(
        [
            {"Data Fim DT": pd.Timestamp("2026-09-30"), "Mês": "09/2026", "Venda Total": 1_450_000.0},
            {"Data Fim DT": pd.Timestamp("2026-10-31"), "Mês": "10/2026", "Venda Total": 1_510_000.0},
            {"Data Fim DT": pd.Timestamp("2026-11-30"), "Mês": "11/2026", "Venda Total": 1_590_000.0},
        ]
    )
    fig_t = hub_catalog.construir_grafico_tendencia_hub(df_agg, "Venda Total", kind="line", fmt_br=dashboard.fmt_br)
    assert float(fig_t.layout.yaxis.range[0]) > 1_000_000.0  # não força zero
    assert "R$ 1,45M" in str(fig_t.data[0].text[0])
    assert "<b>R$ 1,59M</b>" == str(fig_t.data[0].text[-1])
    assert list(fig_t.data[0].marker.size)[-1] == 12

    df_rank = pd.DataFrame(
        [
            {"Nome da Loja": "Brasil", "Delta": -49_581.0},
            {"Nome da Loja": "Curitiba", "Delta": 12_085.0},
        ]
    )
    fig_r = hub_catalog.construir_grafico_ranking_hub(df_rank, "Venda Total", fmt_br=dashboard.fmt_br)
    assert float(fig_r.layout.xaxis.range[0]) < -49_581.0 * 1.3
    assert float(fig_r.layout.xaxis.range[1]) > 49_581.0 * 0.4
    assert int(fig_r.layout.margin.l) >= 130
    assert int(fig_r.layout.margin.r) >= 95

    info_err = hub_catalog.resumir_integridade_checks(_df_atual_sample())
    assert info_err["todos_ok"] is False
    assert info_err["eh_tecnico"] is True
    assert "1/2 unidades OK · 1 alerta técnico (Amostras)" in info_err["resumo"]

    df_ok = _df_atual_sample().copy()
    df_ok["CHECK2"] = "OK"
    info_ok = hub_catalog.resumir_integridade_checks(df_ok)
    assert info_ok["todos_ok"] is True
    assert "2/2 unidades OK" in info_ok["resumo"]


def test_tendencia_eixo_y_sem_rotulos_repetidos_e_preserva_percentual_markup() -> None:
    # Série monetária estreita (1,33M a 1,59M) — não pode repetir 1M/2M
    df_venda = pd.DataFrame(
        [
            {"Data Fim DT": pd.Timestamp("2026-08-31"), "Mês": "08/2026", "Venda Total": 1_330_000.0},
            {"Data Fim DT": pd.Timestamp("2026-09-30"), "Mês": "09/2026", "Venda Total": 1_410_000.0},
            {"Data Fim DT": pd.Timestamp("2026-10-31"), "Mês": "10/2026", "Venda Total": 1_480_000.0},
            {"Data Fim DT": pd.Timestamp("2026-11-30"), "Mês": "11/2026", "Venda Total": 1_590_000.0},
        ]
    )
    fig_v = hub_catalog.construir_grafico_tendencia_hub(df_venda, "Venda Total", kind="line", fmt_br=dashboard.fmt_br)
    tt_v = list(fig_v.layout.yaxis.ticktext)
    assert len(tt_v) >= 3
    assert len(set(tt_v)) == len(tt_v), f"Rótulos Y repetidos: {tt_v}"
    assert all(lbl.startswith("R$ ") and "," in lbl and lbl.endswith("M") for lbl in tt_v)
    assert not any(lbl in ("1M", "2M", "R$ 1M", "R$ 2M") for lbl in tt_v)

    # Percentual: termina com %, sem R$, sem duplicatas
    tv_p, tt_p = hub_catalog._calcular_ticks_eixo_y(31.2, 34.8, "Margem (%)")
    assert len(tv_p) == len(tt_p) >= 3
    assert len(set(tt_p)) == len(tt_p)
    assert all(lbl.endswith("%") and "R$" not in lbl for lbl in tt_p)

    # Markup: sem R$, sem %, sem duplicatas
    tv_m, tt_m = hub_catalog._calcular_ticks_eixo_y(2.15, 2.55, "Markup Total")
    assert len(tv_m) == len(tt_m) >= 3
    assert len(set(tt_m)) == len(tt_m)
    assert all("R$" not in lbl and "%" not in lbl for lbl in tt_m)


# --- 5. Cabeçalho compacto no Hub + modal categorizado Personalizar Hub ---

def test_render_hub_header_bar_popover_e_fallback_expander() -> None:
    df_g = pd.concat([_df_ant_sample(), _df_atual_sample()], ignore_index=True)

    # Com st.popover disponível + botão ⚙ Personalizar Hub
    fake_st = MagicMock()
    fake_st.session_state = {
        "hub_pinned_kpis": list(hub_prefs.DEFAULT_KPIS),
        "hub_pinned_widgets": list(hub_prefs.DEFAULT_WIDGETS),
    }
    fake_st.columns.side_effect = lambda spec, **kw: [MagicMock() for _ in spec]
    pop_ctx = MagicMock()
    pop_ctx.__enter__ = MagicMock(return_value=pop_ctx)
    pop_ctx.__exit__ = MagicMock(return_value=False)
    fake_st.popover.return_value = pop_ctx
    fake_st.selectbox.side_effect = lambda label, options, **kw: options[0]
    fake_st.button.return_value = False

    with (
        patch.object(hub_page, "st", fake_st),
        patch.object(filters_panel, "st", fake_st),
    ):
        filtros = hub_page.render_hub_header_bar(df_g)

    pop_labels = [c[0][0] for c in fake_st.popover.call_args_list]
    btn_labels = [c[0][0] for c in fake_st.button.call_args_list if c[0]]
    assert "⚙ Filtros" in pop_labels
    assert "⚙ Personalizar Hub" in btn_labels
    assert filtros["loja_selecionada"] == "Toda a Rede"
    assert filtros["periodo_selecionado"] == "26/12/2026"
    assert fake_st.session_state[filters_panel.PERSIST_LOJA] == "Toda a Rede"
    assert fake_st.session_state[filters_panel.PERSIST_PER] == "26/12/2026"

    # Fallback para st.expander quando st.popover não existe
    fake_st_no_pop = MagicMock(spec=["expander"])
    exp_ctx = MagicMock()
    fake_st_no_pop.expander.return_value = exp_ctx
    with patch.object(hub_page, "st", fake_st_no_pop):
        hub_page._popover_or_expander("⚙ Filtros")
    fake_st_no_pop.expander.assert_called_once_with("⚙ Filtros", expanded=False)


def test_personalizar_hub_categorizado_salvar_restaurar_e_protecao_vazio(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "hub_layout.json"
    monkeypatch.setattr(hub_prefs, "LAYOUT_PATH", target)

    # 3 categorias + 4 widgets principais definidos
    assert [cat for cat, _ in hub_page.HUB_KPI_CATEGORIAS] == [
        "Operação",
        "Resultado & Caixa",
        "Tesouraria & Patrimônio",
    ]
    assert [wid for wid, _ in hub_page.HUB_WIDGET_OPCOES] == [
        "calendario_du",
        "trend_venda",
        "ranking_delta_venda",
        "alertas_check",
    ]

    # _ensure_layout_state recupera padrão se session_state zerar ambos
    state_vazio = {"hub_pinned_kpis": [], "hub_pinned_widgets": []}
    fake_st = MagicMock()
    fake_st.session_state = state_vazio
    with patch.object(hub_page, "st", fake_st):
        hub_page._ensure_layout_state()
    assert state_vazio["hub_pinned_kpis"] == hub_prefs.DEFAULT_KPIS
    assert state_vazio["hub_pinned_widgets"] == hub_prefs.DEFAULT_WIDGETS

    # Modal com tudo desmarcado -> Salvar layout fica desabilitado e exibe aviso
    fake_st_vazio = MagicMock()
    fake_st_vazio.session_state = {
        "hub_pinned_kpis": list(hub_prefs.DEFAULT_KPIS),
        "hub_pinned_widgets": list(hub_prefs.DEFAULT_WIDGETS),
    }
    fake_st_vazio.columns.side_effect = lambda spec, **kw: [
        MagicMock() for _ in range(len(spec) if isinstance(spec, (list, tuple)) else int(spec))
    ]
    exp_ctx = MagicMock()
    exp_ctx.__enter__ = MagicMock(return_value=exp_ctx)
    exp_ctx.__exit__ = MagicMock(return_value=False)
    fake_st_vazio.expander.return_value = exp_ctx
    fake_st_vazio.checkbox.return_value = False
    fake_st_vazio.button.return_value = False

    with patch.object(hub_page, "st", fake_st_vazio):
        hub_page._render_personalizar_body(nonce=1)

    fake_st_vazio.warning.assert_called_once()
    save_calls = [c for c in fake_st_vazio.button.call_args_list if c[0] and c[0][0] == "Salvar layout"]
    assert save_calls and save_calls[0].kwargs.get("disabled") is True
    # Estado anterior NÃO foi zerado ao abrir o modal!
    assert fake_st_vazio.session_state["hub_pinned_kpis"] == hub_prefs.DEFAULT_KPIS

    # Salvar customização e depois restaurar padrão
    state_ok: dict = {}
    fake_st_ok = MagicMock()
    fake_st_ok.session_state = state_ok
    with patch.object(hub_page, "st", fake_st_ok):
        assert hub_page.aplicar_salvar_layout([], []) is False
        assert hub_page.aplicar_salvar_layout(["venda_total", "ebitda_caixa"], ["calendario_du"]) is True
        assert state_ok["hub_pinned_kpis"] == ["venda_total", "ebitda_caixa"]
        assert hub_prefs.load_layout() == {
            "pinned_kpis": ["venda_total", "ebitda_caixa"],
            "pinned_widgets": ["calendario_du"],
        }
        hub_page.aplicar_restaurar_padrao()
        assert state_ok["hub_pinned_kpis"] == hub_prefs.DEFAULT_KPIS
        assert state_ok["hub_pinned_widgets"] == hub_prefs.DEFAULT_WIDGETS
        assert hub_prefs.load_layout() == hub_prefs.default_layout()


# --- 6. Paleta consistente (útil / sábado / domingo / feriado) + Renderização end-to-end ---

def test_paleta_classes_calendario_atual_e_futuro_sem_lavar_feriado() -> None:
    d0, d1 = date(2026, 12, 1), date(2026, 12, 26)

    # 12/2026 (mês atual): útil decorrido, útil restante, sábado, domingo e feriado 25/12
    c_util_done, lbl_ud = hub_calendar.classificar_celula_calendario(
        date(2026, 12, 15), modo="atual", d0_base=d0, d1_base=d1, peso=1.0, eh_feriado=False
    )
    assert "day-work" in c_util_done and "state-done" in c_util_done and lbl_ud == "1,0"

    c_util_fut, lbl_uf = hub_calendar.classificar_celula_calendario(
        date(2026, 12, 29), modo="atual", d0_base=d0, d1_base=d1, peso=1.0, eh_feriado=False
    )
    assert "day-work" in c_util_fut and "state-future" in c_util_fut and lbl_uf == "1,0"

    c_sab, lbl_sab = hub_calendar.classificar_celula_calendario(
        date(2026, 12, 19), modo="atual", d0_base=d0, d1_base=d1, peso=0.2, eh_feriado=False
    )
    assert "day-saturday" in c_sab and lbl_sab == "0,2"

    c_dom, lbl_dom = hub_calendar.classificar_celula_calendario(
        date(2026, 12, 20), modo="atual", d0_base=d0, d1_base=d1, peso=0.0, eh_feriado=False
    )
    assert "day-sunday" in c_dom and lbl_dom == "0,0"

    c_natal, lbl_nat = hub_calendar.classificar_celula_calendario(
        date(2026, 12, 25), modo="atual", d0_base=d0, d1_base=d1, peso=0.0, eh_feriado=True
    )
    assert "day-holiday" in c_natal and lbl_nat == "Feriado"

    # 01/2027 (mês futuro): 01/01/2027 DEVE ter day-holiday destacado, sábado/domingo/útil distintos
    c_jan1, lbl_jan1 = hub_calendar.classificar_celula_calendario(
        date(2027, 1, 1), modo="futuro", d0_base=d0, d1_base=d1, peso=0.0, eh_feriado=True
    )
    assert "day-holiday" in c_jan1 and lbl_jan1 == "Feriado"

    c_jan2_sab, _ = hub_calendar.classificar_celula_calendario(
        date(2027, 1, 2), modo="futuro", d0_base=d0, d1_base=d1, peso=0.2, eh_feriado=False
    )
    assert "day-saturday" in c_jan2_sab and "state-future" in c_jan2_sab

    c_jan3_dom, _ = hub_calendar.classificar_celula_calendario(
        date(2027, 1, 3), modo="futuro", d0_base=d0, d1_base=d1, peso=0.0, eh_feriado=False
    )
    assert "day-sunday" in c_jan3_dom

    c_jan4_util, _ = hub_calendar.classificar_celula_calendario(
        date(2027, 1, 4), modo="futuro", d0_base=d0, d1_base=d1, peso=1.0, eh_feriado=False
    )
    assert "day-work" in c_jan4_util and "state-future" in c_jan4_util

    # 02/2027 (Carnaval): útil com borda pontilhada facultativa (peso 1,0)
    c_carn, lbl_carn = hub_calendar.classificar_celula_calendario(
        date(2027, 2, 9), modo="futuro", d0_base=d0, d1_base=d1, peso=1.0, eh_feriado=False, eh_facultativo=True
    )
    assert "day-work" in c_carn and "day-facultativo" in c_carn and lbl_carn == "1,0"


@pytest.mark.parametrize(
    ("ym_alvo", "esperado_pill", "esperado_trecho"),
    [
        ((2026, 11), "Passado", "Venda real"),
        ((2026, 12), "Mês base", "DU decorridos"),
        ((2027, 1), "Futuro", "Confraternização Universal"),
        ((2027, 2), "Futuro", "Carnaval"),
    ],
)
def test_render_calendario_comercial_meses_passado_atual_e_futuro(
    ym_alvo: tuple[int, int],
    esperado_pill: str,
    esperado_trecho: str,
) -> None:
    ctx = hub_catalog.HubCtx(
        df_atual=_df_atual_sample(),
        df_ant=_df_ant_sample(),
        df_historico=_df_historico_sample(),
        df_caixa=_df_caixa_sample(),
        periodo_selecionado="26/12/2026",
        periodo_anterior="26/11/2026",
        loja_selecionada="Toda a Rede",
        fmt_br=dashboard.fmt_br,
        calcular_variacao=dashboard.calcular_variacao,
        tesouraria_posicao=_tes_posicao_sample(),
        tesouraria_bloco_mensal=_tes_bloco_sample(),
    )

    fake_st = MagicMock()
    fake_st.session_state = {
        hub_calendar.STATE_CAL_YM: ym_alvo,
        hub_calendar.STATE_CAL_SELECT: ym_alvo,
        hub_calendar.STATE_CAL_BASE_REF: "26/12/2026",
    }
    fake_st.columns.side_effect = lambda spec, **kw: [
        MagicMock() for _ in range(len(spec) if isinstance(spec, (list, tuple)) else int(spec))
    ]
    fake_st.button.return_value = False
    fake_st.selectbox.return_value = ym_alvo

    with patch.object(hub_calendar, "st", fake_st):
        hub_calendar.render_calendario_comercial(ctx)

    # Toolbar usa container horizontal nativo e controles compactos sem help= nas setas
    nav_containers = [
        c for c in fake_st.container.call_args_list
        if c.kwargs.get("key") == "hub_cal_nav_bar"
    ]
    assert len(nav_containers) == 1
    assert nav_containers[0].kwargs.get("horizontal") is True
    assert nav_containers[0].kwargs.get("vertical_alignment") == "center"

    for call in fake_st.button.call_args_list:
        btn_key = call.kwargs.get("key")
        if btn_key in ("hub_cal_prev", "hub_cal_next"):
            assert "help" not in call.kwargs
            assert call.kwargs.get("width") == "content"
            assert "use_container_width" not in call.kwargs
        elif btn_key == "hub_cal_reset":
            assert call.kwargs.get("width") == "content"
            assert call.kwargs.get("icon") == ":material/today:"

    sel_calls = [
        c for c in fake_st.selectbox.call_args_list
        if c.kwargs.get("key") == hub_calendar.STATE_CAL_SELECT
    ]
    assert len(sel_calls) == 1
    assert sel_calls[0].kwargs.get("width") == 148

    htmls = [str(c[0][0]) for c in fake_st.markdown.call_args_list if c[0]]
    junto = "\n".join(htmls)
    assert "ef-cal-grid" in junto
    assert "ef-cal-day" in junto
    assert "day-work" in junto
    assert "day-saturday" in junto
    assert "day-sunday" in junto
    assert "ef-cal-swatch" in junto
    assert esperado_pill in junto
    assert esperado_trecho in junto
    if ym_alvo in ((2026, 12), (2027, 1)):
        assert "day-holiday" in junto
        assert ">Feriado<" in junto
        assert 'class="ef-cal-holiday-dot"' not in junto


def test_render_hub_completo_sem_excecoes() -> None:
    fake_st = MagicMock()
    fake_st.session_state = {
        "hub_pinned_kpis": list(hub_prefs.DEFAULT_KPIS),
        "hub_pinned_widgets": list(hub_prefs.DEFAULT_WIDGETS),
    }
    fake_st.columns.side_effect = lambda spec, **kw: [
        MagicMock() for _ in range(len(spec) if isinstance(spec, (list, tuple)) else int(spec))
    ]
    fake_st.button.return_value = False
    fake_st.selectbox.side_effect = lambda label, options, **kw: options[0]
    fake_st.toggle.return_value = True
    exp_ctx = MagicMock()
    exp_ctx.__enter__ = MagicMock(return_value=exp_ctx)
    exp_ctx.__exit__ = MagicMock(return_value=False)
    fake_st.expander.return_value = exp_ctx
    fake_st.container.return_value = exp_ctx

    with (
        patch.object(hub_page, "st", fake_st),
        patch.object(hub_catalog, "st", fake_st),
        patch.object(hub_calendar, "st", fake_st),
        patch("ui.components.st", fake_st),
    ):
        hub_page.render_hub(
            _df_atual_sample(),
            _df_ant_sample(),
            _df_historico_sample(),
            _df_caixa_sample(),
            "26/12/2026",
            "26/11/2026",
            "Toda a Rede",
            dashboard.fmt_br,
            dashboard.calcular_variacao,
            tesouraria_posicao=_tes_posicao_sample(),
            tesouraria_bloco_mensal=_tes_bloco_sample(),
            header_ja_renderizado=True,
        )

    assert fake_st.plotly_chart.call_count >= 2
    assert any("ef-cal-grid" in str(c[0][0]) for c in fake_st.markdown.call_args_list if c[0])


# --- 7. Auditoria AST de esc_md nos arquivos do Hub ---

@pytest.mark.parametrize(
    "rel_path",
    ["ui/pages/hub.py", "ui/hub_catalog.py", "ui/hub_calendar.py"],
)
def test_blindagem_esc_md_arquivos_hub(rel_path: str) -> None:
    src_path = RAIZ / rel_path
    tree = ast.parse(src_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not (isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)):
            continue
        if node.func.value.id != "st" or node.func.attr not in {"markdown", "caption", "warning", "error", "info"}:
            continue
        if any(kw.arg == "unsafe_allow_html" for kw in node.keywords):
            continue
        if not node.args:
            continue
        arg0 = node.args[0]
        if isinstance(arg0, ast.Call) and isinstance(arg0.func, ast.Name) and arg0.func.id == "esc_md":
            continue
        if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
            assert "$" not in arg0.value, f"Literal com '$' sem esc_md em {rel_path} st.{node.func.attr}: {arg0.value!r}"


def test_kpis_opcionais_dre_no_catalogo_sem_alterar_default() -> None:
    """Garante os 3 KPIs opcionais DRE (GERENCIAL) no catálogo preservando DEFAULT_KPIS=8."""
    assert len(hub_prefs.DEFAULT_KPIS) == 8
    ids_opcional = ("dre_ebitda_ytd", "dre_resultado_liquido_ytd", "dre_ebitda_ultimo_mes")
    for kid in ids_opcional:
        assert kid in hub_catalog.CATALOG_BY_ID
        assert kid not in hub_prefs.DEFAULT_KPIS

    # Fallback vazio sem levantar erro
    ctx_vazio = hub_catalog.HubCtx(
        df_atual=_df_atual_sample(),
        df_ant=_df_ant_sample(),
        df_historico=_df_historico_sample(),
        df_caixa=_df_caixa_sample(),
        periodo_selecionado="26/12/2026",
        periodo_anterior="26/11/2026",
        loja_selecionada="Toda a Rede",
        fmt_br=dashboard.fmt_br,
        calcular_variacao=dashboard.calcular_variacao,
        dre_resumo=None,
    )
    for kid in ids_opcional:
        res = hub_catalog.CATALOG_BY_ID[kid].compute(ctx_vazio)
        assert res["value"] == "—"

    # Com dados DRE mockados
    ctx_dre = hub_catalog.HubCtx(
        df_atual=_df_atual_sample(),
        df_ant=_df_ant_sample(),
        df_historico=_df_historico_sample(),
        df_caixa=_df_caixa_sample(),
        periodo_selecionado="26/12/2026",
        periodo_anterior="26/11/2026",
        loja_selecionada="Toda a Rede",
        fmt_br=dashboard.fmt_br,
        calcular_variacao=dashboard.calcular_variacao,
        dre_resumo={
            "meses": [
                {
                    "ano_mes": "2026-09",
                    "mes_ano": "09/2026",
                    "fonte_tipo": "PDF_PRELIMINAR",
                    "ebitda": 19800.0,
                    "margem_ebitda_pct": 1.3,
                    "ebitda_mom_pct": -85.6,
                }
            ],
            "ytd_por_ano": {
                "2026": {
                    "ano": 2026,
                    "tem_preliminar": True,
                    "ebitda": 586940.17,
                    "margem_ebitda_pct": 4.45,
                    "ebitda_yoy_pct": 29.62,
                    "resultado_liquido": 196444.63,
                    "margem_liquida_pct": 1.49,
                }
            },
        },
    )
    r_eb_ytd = hub_catalog.CATALOG_BY_ID["dre_ebitda_ytd"].compute(ctx_dre)
    r_rl_ytd = hub_catalog.CATALOG_BY_ID["dre_resultado_liquido_ytd"].compute(ctx_dre)
    r_eb_ult = hub_catalog.CATALOG_BY_ID["dre_ebitda_ultimo_mes"].compute(ctx_dre)
    assert "586.940,17" in r_eb_ytd["value"]
    assert "PDF*" in r_eb_ytd["subtitle"]
    assert "196.444,63" in r_rl_ytd["value"]
    assert "19.800,00" in r_eb_ult["value"]
    assert "PDF" in r_eb_ult["subtitle"]
