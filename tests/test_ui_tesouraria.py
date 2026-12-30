"""Testes unitários offline da UI de Tesouraria & Gestores + Catálogo do Hub (Redesign Executivo)."""
from __future__ import annotations

import ast
import datetime as dt
from pathlib import Path
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from ui.components import esc_md
from ui.hub_catalog import CATALOG_BY_ID, HubCtx, list_kpis
from ui.hub_prefs import DEFAULT_KPIS, DEFAULT_WIDGETS
from ui.pages import tesouraria as ui_tes
from ui.sidebar import PAGINAS, PAGINA_TITULOS


def _sample_posicao() -> dict:
    return {
        "ref_date": "2026-12-29",
        "dia_ref": "2026-12-28",
        "dia_anterior": "2026-12-27",
        "ultimo_mes_saldos": "11/2026",
        "caixa_livre": 67791.69,
        "caixa_livre_delta_pct": 10.41,
        "pagbank_a_receber": 242187.66,
        "pagbank_delta_pct": 0.0,
        "a_receber_outros": 126558.71,
        "caixa_total": 436538.06,
        "caixa_total_delta_pct": 1.49,
        "dias_ate_negativo": 6,
        "proximo_dia_negativo": {"data": "2027-01-04", "valor": -47485.90},
        "status_caixa": "ATENÇÃO 7 DIAS",
        "ultimos_8_dias": [
            {
                "data": "2026-12-27",
                "recebimentos": 10000.0,
                "antecipacoes_debito": -500.0,
                "pagamentos": -4000.0,
                "resultado_dia": 5500.0,
                "saldo_livre": 61401.16,
                "pagbank_a_receber": 242187.66,
                "tipo_dia": "realizado",
            },
            {
                "data": "2026-12-28",
                "recebimentos": 55062.95,
                "antecipacoes_debito": 0.0,
                "pagamentos": -30314.53,
                "resultado_dia": 24748.42,
                "saldo_livre": 67791.69,
                "pagbank_a_receber": 242187.66,
                "tipo_dia": "realizado",
            },
        ],
        "previsao_14_dias": [
            {
                "data": "2026-12-29",  # terça (útil)
                "recebimentos": 84019.94,
                "pagamentos": -4991.23,
                "resultado_dia": 79028.71,
                "saldo_livre": 128462.51,
                "tipo_dia": "realizado",
            },
            {
                "data": "2027-01-02",  # sábado (fim de semana)
                "recebimentos": None,
                "pagamentos": None,
                "resultado_dia": None,
                "saldo_livre": 35795.36,
                "tipo_dia": "previsto",
            },
            {
                "data": "2027-01-04",  # segunda (1º negativo)
                "recebimentos": 113704.25,
                "pagamentos": -173431.70,
                "resultado_dia": -59727.45,
                "saldo_livre": -47485.90,
                "tipo_dia": "previsto",
            },
            {
                "data": "2027-01-07",  # quinta (pior vale)
                "recebimentos": 40000.0,
                "pagamentos": -200000.0,
                "resultado_dia": -160000.0,
                "saldo_livre": -207485.90,
                "tipo_dia": "previsto",
            },
        ],
        "antecipacoes_mes_corrente": {
            "mes_ano": "12/2026",
            "bruto": 208392.33,
            "liquido": 199696.50,
            "juros": 8695.83,
        },
        "antecipacoes_mes_fechado": {
            "mes_ano": "11/2026",
            "antecipacoes_pagseguro_lojas": 610836.82,
            "taxa_antecipacao_pagseguro_lojas": 13567.96,
        },
    }


def _sample_df_evolucao(n_meses: int = 30, meses_estoque_vazio: int = 6) -> pd.DataFrame:
    rows = []
    ano, mes = 2024, 6
    for i in range(n_meses):
        m_str = f"{mes:02d}/{ano:04d}"
        est = None if i < meses_estoque_vazio else (800000.0 + i * 10000.0)
        if i == n_meses - 1:
            est = 1060917.97
        rows.append(
            {
                "Mês/Ano": m_str,
                "Caixa Bancário": 30000.0 + i * 500.0,
                "A Receber Total": 300000.0 + i * 1500.0,
                "Dívidas Totais": 1576068.76 if i == n_meses - 1 else (1200000.0 + i * 10000.0),
                "Posição Líquida": -900000.0 - i * 8000.0,
                "Estoque Total": est,
                "Compras Pagas": 200000.0,
            }
        )
        mes += 1
        if mes > 12:
            mes = 1
            ano += 1
    return pd.DataFrame(rows)


def test_formatadores_compactos_mes_curto_e_badges() -> None:
    assert ui_tes.fmt_moeda_tesouraria(1234.5) == "R$ 1.234,50"
    assert ui_tes.fmt_moeda_tesouraria(-1234.0) == "-R$ 1.234,00"
    assert ui_tes.fmt_moeda_tesouraria(None) == "—"

    assert ui_tes.fmt_moeda_compacta(128462.51, com_sinal=True) == "+128k"
    assert ui_tes.fmt_moeda_compacta(35795.36, com_sinal=True) == "+36k"
    assert ui_tes.fmt_moeda_compacta(-47485.90, com_sinal=True) == "-47k"
    assert ui_tes.fmt_moeda_compacta(-207485.90, com_prefixo=True) == "-R$ 207k"
    assert ui_tes.fmt_moeda_compacta(1576068.76, com_prefixo=True) == "R$ 1,58M"
    assert ui_tes.fmt_moeda_compacta(1060917.97, com_prefixo=True) == "R$ 1,06M"

    assert ui_tes.fmt_mes_curto("11/2026") == "Nov/26"
    assert ui_tes.fmt_mes_curto("12/2025") == "Dez/25"
    assert ui_tes.fmt_data_br("2026-12-28") == "28/12/2026"
    assert ui_tes.fmt_data_curta_sem("2026-12-28") == "28/12 (seg.)"

    txt_up, dir_up = ui_tes.fmt_delta_diario(10.41)
    assert txt_up == "+10,4% vs. dia ant."
    assert dir_up == "up"
    txt_dn, dir_dn = ui_tes.fmt_delta_diario(-3.2)
    assert txt_dn == "-3,2% vs. dia ant."
    assert dir_dn == "down"

    for st_name in ("CAIXA ESTÁVEL", "ATENÇÃO 7 DIAS", "CAIXA NEGATIVO", "SEM DADO"):
        b = ui_tes.badge_status_caixa(st_name)
        assert b["label"] == st_name


def test_grafico_14_dias_somente_barras_sem_linha_redundante_e_anotacoes() -> None:
    pos = _sample_posicao()
    df_14 = ui_tes.preparar_tabela_previsao_14d(pos["previsao_14_dias"])
    fig = ui_tes.construir_grafico_previsao_14d(df_14)

    # Somente barras — ZERO trace de linha redundante!
    assert len(fig.data) == 1
    assert fig.data[0].type == "bar"

    # Rótulos compactos em cada barra
    assert list(fig.data[0].text) == ["+128k", "+36k", "-47k", "-207k"]

    # Fim de semana (sábado 02/01) tem opacidade mais suave que dia útil (terça 29/12)
    cores = list(fig.data[0].marker.color)
    assert "0.90" in cores[0]  # terça útil positiva
    assert "0.40" in cores[1]  # sábado positivo mais suave
    assert "0.92" in cores[2]  # segunda negativa

    # Até 2 anotações automáticas limpas (1º negativo + pior vale)
    ann_texts = [a.text for a in fig.layout.annotations]
    assert len(ann_texts) == 2
    assert any("1º negativo" in t and "04/01" in t for t in ann_texts)
    assert any("Vale" in t and "-R$ 207k" in t and "07/01" in t for t in ann_texts)


def test_painel_mensal_sem_coluna_fonte_com_mom_e_3_faixas_simetricas() -> None:
    bloco = {
        "mes_ano": "11/2026",
        "disponivel": True,
        "faturamento": 1442213.81,
        "cmv": 189752.71,
        "pessoal": 575410.77,
        "formulas": 8666,
        "formulas_fallback": True,
        "pedidos_qiv": 241096.0,
        "perda_estoque": None,
        "pessoas": 129.0,
        "estoque_total": 1060917.97,
        "compras_pagas": 209084.01,
        "total_dividas": 1576068.76,
        "antecipacoes_pagseguro_lojas": 610836.82,
        "taxa_antecipacao_pagseguro_lojas": 13567.96,
        "derivados": {
            "pessoal_por_formula": 66.40,
            "faturamento_por_pessoa": 11179.95,
            "prazo_estoque": 167.73,
            "prazo_pagamento": 47.69,
            "prazo_recebimento": 7.07,
            "ciclo_financeiro": 127.11,
        },
        "comparativo_mom": {
            "mes_anterior": "10/2026",
            "pessoal_pct_faturamento": 39.9,
            "faturamento_mom_pct": 5.2,
            "pessoal_mom_pct": 19.77,
            "pedidos_qiv_mom_pct": -3.1,
            "compras_pagas_mom_pct": 4.0,
            "estoque_total_mom_pct": 2.5,
            "total_dividas_mom_pct": 1.8,
            "antecipacoes_pagseguro_lojas_mom_pct": 10.0,
            "prazo_estoque_delta_dias": 3.4,
            "prazo_recebimento_delta_dias": -0.5,
            "prazo_pagamento_delta_dias": 1.2,
            "ciclo_financeiro_delta_dias": 1.7,
        },
    }

    cards = ui_tes.preparar_cards_painel_mensal(bloco)
    assert len(cards["faixa_1"]) == 4
    assert len(cards["faixa_2"]) == 4

    # Faixa 1: Faturamento MoM, Pessoal com % do fat. + MoM, Pessoal/Fórmula, Fat./Pessoa
    assert "+5,2% vs. Out/26" in (cards["faixa_1"][0]["delta"] or "")
    assert "39,9% do fat." in (cards["faixa_1"][1]["delta"] or "")
    assert "+19,8% vs. Out/26" in (cards["faixa_1"][1]["delta"] or "")
    assert "8.666 fórmulas" in (cards["faixa_1"][2]["delta"] or "")
    assert "129 pessoas" in (cards["faixa_1"][3]["delta"] or "")

    # Faixa 2: Ciclo Financeiro destacado
    ciclo_card = cards["faixa_2"][3]
    assert ciclo_card["label"] == "Ciclo Financeiro"
    assert ciclo_card["destaque"] is True
    assert "dias de capital financiado pela operação" in ciclo_card["delta"]

    # Faixa 3: ZERO coluna "Fonte" — apenas ["Indicador", "Valor"]
    df_comp = cards["compras_estoque"]
    df_fin = cards["financiamento_fechado"]
    assert list(df_comp.columns) == ["Indicador", "Valor"]
    assert list(df_fin.columns) == ["Indicador", "Valor"]
    assert "Fonte" not in df_comp.columns
    assert "Fonte" not in df_fin.columns
    # Perda de estoque omitida quando None
    assert "Perda de estoque" not in set(df_comp["Indicador"])
    # Taxa de antecipação exibe taxa efetiva %
    taxa_val = df_fin.loc[df_fin["Indicador"] == "Taxa de Antecipação", "Valor"].iloc[0]
    assert "2,22%" in taxa_val

    # Quando Perda de estoque é preenchida, aparece em Compras & Estoque
    bloco_com_perda = dict(bloco, perda_estoque=4200.0)
    df_comp2 = ui_tes.preparar_cards_painel_mensal(bloco_com_perda)["compras_estoque"]
    assert "Perda de estoque" in set(df_comp2["Indicador"])


def test_patrimonio_horizonte_estoque_limpo_4_cores_e_legenda_topo() -> None:
    df_ev = _sample_df_evolucao(n_meses=30, meses_estoque_vazio=6)

    # Recorte de horizonte: 12M, 24M, Tudo
    assert len(ui_tes.recortar_serie_horizonte(df_ev, "Últimos 12 meses")) == 12
    assert len(ui_tes.recortar_serie_horizonte(df_ev, "Últimos 24 meses")) == 24
    assert len(ui_tes.recortar_serie_horizonte(df_ev, "Todo o histórico")) == 30

    # Remoção de meses iniciais sem dado no Estoque
    df_est_limpo = ui_tes.filtrar_estoque_inicial_vazio(df_ev)
    assert len(df_est_limpo) == 24  # 30 - 6 vazios iniciais
    assert df_est_limpo.iloc[0]["Estoque Total"] > 0

    # Evolução Patrimonial: 4 cores semânticas distintas + legenda horizontal no topo (y > 1)
    fig_ev = ui_tes.construir_grafico_evolucao_patrimonial(df_ev, "Últimos 12 meses")
    assert len(fig_ev.data) == 4
    cores_traces = {tr.name: tr.line.color for tr in fig_ev.data}
    assert cores_traces == {
        "Caixa Bancário": "#16A34A",
        "A Receber Total": "#2563EB",
        "Dívidas Totais": "#DC2626",
        "Posição Líquida": "#1E293B",
    }
    assert len(set(cores_traces.values())) == 4
    assert fig_ev.layout.legend.orientation == "h"
    assert float(fig_ev.layout.legend.y) > 1.0
    assert fig_ev.layout.xaxis.tickangle == 0

    fig_ev_24 = ui_tes.construir_grafico_evolucao_patrimonial(df_ev, "Últimos 24 meses")
    assert fig_ev_24.layout.xaxis.tickangle == -35

    # Endividamento e Estoque destacam último mês no topo
    fig_end = ui_tes.construir_grafico_endividamento(df_ev, "Últimos 12 meses")
    assert len(fig_end.data[0].x) == 12
    assert fig_end.data[0].text[-1] == "R$ 1,58M"

    fig_est = ui_tes.construir_grafico_estoque(df_ev, "Todo o histórico")
    assert len(fig_est.data[0].x) == 24  # 6 meses iniciais vazios removidos!
    assert fig_est.data[0].text[-1] == "R$ 1,06M"


def test_ultimos_8d_dividas_e_recebiveis_com_percentual() -> None:
    pos = _sample_posicao()
    df_8 = ui_tes.preparar_tabela_ultimos_8d(pos["ultimos_8_dias"], pos["a_receber_outros"])
    assert df_8.loc[df_8["Indicador"] == "Caixa total", "28/12 (seg.)"].iloc[0] == "R$ 436.538,06"
    styler = ui_tes.estilizar_tabela_ultimos_8d(df_8)
    assert styler is not None

    pat = {
        "meses": ["11/2026"],
        "ultimo_mes": "11/2026",
        "serie_historica": [
            {"mes_ano": "11/2026", "caixa_bancario": 31555.57, "a_receber_total": 340001.85, "total_dividas": 500000.0, "posicao_liquida": -128442.58, "estoque_total": 1060917.97, "compras_pagas": 209084.01},
        ],
        "dividas_por_credor": {
            "11/2026": [
                {"credor": "Menor", "valor": 100000.0},
                {"credor": "Maior", "valor": 400000.0},
            ]
        },
        "recebiveis_por_adquirente": {
            "11/2026": [
                {"conta": "Pagseguro Matriz", "valor": 150000.0},
                {"conta": "Mercado Livre", "valor": 50000.0},
            ]
        },
    }
    series = ui_tes.preparar_series_patrimonio(pat, "11/2026")
    df_div = series["df_dividas_credor"]
    assert list(df_div["Credor"]) == ["Maior", "Menor"]
    assert list(df_div["%"]) == ["80,0%", "20,0%"]

    df_rec = series["df_recebiveis_adquirente"]
    assert list(df_rec["Adquirente"]) == ["PagSeguro", "Mercado Livre"]
    assert list(df_rec["%"]) == ["75,0%", "25,0%"]


def test_avaliar_frescor_sync_ok_erro_atraso_e_neutro() -> None:
    tz = ZoneInfo("America/Sao_Paulo")
    agora = dt.datetime(2026, 12, 30, 9, 0, tzinfo=tz)

    assert ui_tes.avaliar_frescor_sync(None, now=agora)["nivel"] == "neutro"
    res_ok = ui_tes.avaliar_frescor_sync(
        {"executado_em": "2026-12-30T08:00:05-03:00", "status": "OK", "mensagem": "OK"},
        now=agora,
    )
    assert res_ok["nivel"] == "ok"
    assert "30/12 às 08:00 · OK" in res_ok["texto"]

    res_atr = ui_tes.avaliar_frescor_sync(
        {"executado_em": "2026-12-29T12:00:00-03:00", "status": "OK", "mensagem": "OK"},
        now=agora,
    )
    assert res_atr["nivel"] == "atraso"

    res_err = ui_tes.avaliar_frescor_sync(
        {"executado_em": "2026-12-30T08:00:00-03:00", "status": "ERRO", "mensagem": "Erro #REF!"},
        now=agora,
    )
    assert res_err["nivel"] == "erro"


def test_render_tesouraria_estado_vazio_gracioso_e_erro() -> None:
    fake_st = MagicMock()
    with (
        patch.object(ui_tes, "st", fake_st),
        patch.object(ui_tes, "section_header"),
    ):
        ui_tes.render_tesouraria(
            {"status_caixa": "SEM DADO", "dia_ref": None},
            {"meses": []},
            None,
            lambda _m: {"disponivel": False},
        )
        fake_st.info.assert_called_once()
        msg_vazio = fake_st.info.call_args[0][0]
        assert "main.py" not in msg_vazio

        fake_st.reset_mock()
        ui_tes.render_tesouraria(
            None,
            None,
            None,
            lambda _m: {"disponivel": False},
            erro_carga="database is locked ($10)",
        )
        fake_st.error.assert_called_once()
        assert r"\$10" in fake_st.error.call_args[0][0]


def test_catalogo_hub_3_kpis_tesouraria_e_layout_padrao_preservado() -> None:
    kpi_ids = {c.id for c in list_kpis()}
    novos = {"tesouraria_caixa_livre", "tesouraria_pagbank_receber", "tesouraria_dias_negativo"}
    assert novos.issubset(kpi_ids)
    assert not (novos & set(DEFAULT_KPIS))
    assert "venda_total" in DEFAULT_KPIS
    assert "calendario_du" in DEFAULT_WIDGETS

    chaves_pag = [k for k, _, _ in PAGINAS]
    assert "tesouraria" in chaves_pag
    assert PAGINA_TITULOS["tesouraria"] == "Tesouraria & Gestores"

    ctx_ok = HubCtx(
        df_atual=pd.DataFrame(),
        df_ant=pd.DataFrame(),
        df_historico=pd.DataFrame(),
        df_caixa=pd.DataFrame(),
        periodo_selecionado="28/12/2026",
        periodo_anterior="",
        loja_selecionada="Toda a Rede",
        fmt_br=lambda v, **kw: ui_tes.fmt_moeda_tesouraria(v),
        calcular_variacao=lambda a, b: "+0,0%",
        tesouraria_posicao=_sample_posicao(),
    )
    assert CATALOG_BY_ID["tesouraria_caixa_livre"].compute(ctx_ok)["value"] == "R$ 67.791,69"
    assert CATALOG_BY_ID["tesouraria_pagbank_receber"].compute(ctx_ok)["value"] == "R$ 242.187,66"
    assert CATALOG_BY_ID["tesouraria_dias_negativo"].compute(ctx_ok)["value"] == "6 dias"

    ctx_vazio = HubCtx(
        df_atual=pd.DataFrame(),
        df_ant=pd.DataFrame(),
        df_historico=pd.DataFrame(),
        df_caixa=pd.DataFrame(),
        periodo_selecionado="",
        periodo_anterior="",
        loja_selecionada="Toda a Rede",
        fmt_br=lambda v, **kw: ui_tes.fmt_moeda_tesouraria(v),
        calcular_variacao=lambda a, b: "+0,0%",
        tesouraria_posicao=None,
    )
    for kid in novos:
        assert CATALOG_BY_ID[kid].compute(ctx_vazio)["value"] == "—"


def test_blindagem_esc_md_em_tesouraria_py() -> None:
    assert esc_md("Caixa R$ 100,00 vs -R$ 50,00") == r"Caixa R\$ 100,00 vs -R\$ 50,00"
    src_path = Path(__file__).resolve().parents[1] / "ui" / "pages" / "tesouraria.py"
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
            assert "$" not in arg0.value, f"Literal com '$' sem esc_md em st.{node.func.attr}: {arg0.value!r}"
