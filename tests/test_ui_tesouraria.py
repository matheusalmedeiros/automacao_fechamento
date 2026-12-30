"""Testes unitários offline da UI de Tesouraria & Gestores + Catálogo do Hub (Fase 2)."""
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
                "data": "2026-12-28",
                "recebimentos": 55062.95,
                "pagamentos": -30314.53,
                "resultado_dia": 24748.42,
                "saldo_livre": 67791.69,
                "tipo_dia": "realizado",
            },
            {
                "data": "2027-01-04",
                "recebimentos": 113704.25,
                "pagamentos": -173431.70,
                "resultado_dia": -59727.45,
                "saldo_livre": -47485.90,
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


def test_formatadores_e_badges_status() -> None:
    assert ui_tes.fmt_moeda_tesouraria(1234.5) == "R$ 1.234,50"
    assert ui_tes.fmt_moeda_tesouraria(-1234.0) == "-R$ 1.234,00"
    assert ui_tes.fmt_moeda_tesouraria(None) == "—"

    assert ui_tes.fmt_data_br("2026-12-28") == "28/12/2026"
    assert ui_tes.fmt_data_curta_sem("2026-12-28") == "28/12 (seg.)"

    txt_up, dir_up = ui_tes.fmt_delta_diario(10.41)
    assert txt_up == "+10,4% vs. dia ant."
    assert dir_up == "up"
    txt_dn, dir_dn = ui_tes.fmt_delta_diario(-3.2)
    assert txt_dn == "-3,2% vs. dia ant."
    assert dir_dn == "down"
    assert ui_tes.fmt_delta_diario(None) == (None, "flat")

    for st_name in ("CAIXA ESTÁVEL", "ATENÇÃO 7 DIAS", "CAIXA NEGATIVO", "SEM DADO"):
        b = ui_tes.badge_status_caixa(st_name)
        assert b["label"] == st_name
        assert b["bg"].startswith("#") and b["fg"].startswith("#")


def test_avaliar_frescor_sync_ok_erro_atraso_e_neutro() -> None:
    tz = ZoneInfo("America/Sao_Paulo")
    agora = dt.datetime(2026, 12, 30, 9, 0, tzinfo=tz)

    # Sem registro
    res_none = ui_tes.avaliar_frescor_sync(None, now=agora)
    assert res_none["nivel"] == "neutro"

    # OK recente (1h atrás)
    res_ok = ui_tes.avaliar_frescor_sync(
        {"executado_em": "2026-12-30T08:00:05-03:00", "status": "OK", "mensagem": "OK"},
        now=agora,
    )
    assert res_ok["nivel"] == "ok"
    assert "30/12 às 08:00 · OK" in res_ok["texto"]

    # Atrasado (> 14h)
    res_atr = ui_tes.avaliar_frescor_sync(
        {"executado_em": "2026-12-29T12:00:00-03:00", "status": "OK", "mensagem": "OK"},
        now=agora,
    )
    assert res_atr["nivel"] == "atraso"
    assert res_atr["horas_atraso"] == pytest.approx(21.0)

    # Erro
    res_err = ui_tes.avaliar_frescor_sync(
        {"executado_em": "2026-12-30T08:00:00-03:00", "status": "ERRO", "mensagem": "Erro #REF!"},
        now=agora,
    )
    assert res_err["nivel"] == "erro"
    assert "ERRO" in res_err["texto"]
    assert "#REF!" in res_err["detalhe"]


def test_preparacao_dados_3_subabas() -> None:
    pos = _sample_posicao()

    # Sub-aba 1: 14 dias, 8 dias e antecipações do mês corrente
    df_14 = ui_tes.preparar_tabela_previsao_14d(pos["previsao_14_dias"])
    assert len(df_14) == 2
    assert df_14.iloc[1]["Caixa livre"] == "-R$ 47.485,90"
    assert df_14.iloc[1]["saldo_livre_num"] == pytest.approx(-47485.90)

    df_8 = ui_tes.preparar_tabela_ultimos_8d(pos["ultimos_8_dias"], pos["a_receber_outros"])
    assert list(df_8["Indicador"]) == [
        "Recebimentos",
        "Antecipações debitadas",
        "Pagamentos",
        "Resultado do dia",
        "Caixa livre",
        "A receber PagBank",
        "A receber outros",
        "Caixa total",
    ]
    assert "28/12 (seg.)" in df_8.columns
    assert df_8.loc[df_8["Indicador"] == "Caixa total", "28/12 (seg.)"].iloc[0] == "R$ 436.538,06"
    assert df_8.loc[df_8["Indicador"] == "Pagamentos", "28/12 (seg.)"].iloc[0] == "-R$ 30.314,53"

    ant = ui_tes.montar_resumo_antecipacoes_corrente(pos["antecipacoes_mes_corrente"])
    assert ant["mes_ano"] == "12/2026"
    assert "aba Caixa" in ant["rotulo_escopo"]
    assert ant["bruto_fmt"] == "R$ 208.392,33"
    assert ant["juros_fmt"] == "R$ 8.695,83"
    assert ant["taxa_efetiva_pct"] == pytest.approx(4.17)

    # Sub-aba 2: 5 blocos mensais (origem FCerta vs Fallback)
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
    }
    blocos = ui_tes.preparar_blocos_mensais(bloco)
    assert set(blocos.keys()) == {
        "Compras",
        "Despesas & Produção",
        "Prazos & Ciclo Financeiro",
        "Financiamento (Mês Fechado)",
        "Produtividade",
    }
    desp_rows = {r["Indicador"]: r for r in blocos["Despesas & Produção"]}
    assert desp_rows["Fórmulas"]["Fonte"] == "Fallback planilha"
    assert desp_rows["Pessoal (Salários + Encargos)"]["Valor"] == "R$ 575.410,77"

    bloco_fc = dict(bloco, formulas_fallback=False, formulas=8447)
    blocos_fc = ui_tes.preparar_blocos_mensais(bloco_fc)
    assert {r["Indicador"]: r for r in blocos_fc["Despesas & Produção"]}["Fórmulas"]["Fonte"] == "FCerta (NRRQU)"

    # Sub-aba 3: Patrimônio & Dívidas + adquirentes
    pat = {
        "meses": ["12/2022", "11/2026"],
        "ultimo_mes": "11/2026",
        "serie_historica": [
            {"mes_ano": "12/2022", "caixa_bancario": 50000.0, "a_receber_total": 200000.0, "total_dividas": 500000.0, "posicao_liquida": -250000.0, "estoque_total": 400000.0, "compras_pagas": 150000.0},
            {"mes_ano": "11/2026", "caixa_bancario": 31555.57, "a_receber_total": 340001.85, "total_dividas": 1576068.76, "posicao_liquida": -1204511.34, "estoque_total": 1060917.97, "compras_pagas": 209084.01},
        ],
        "dividas_por_credor": {
            "11/2026": [
                {"credor": "BDMG - Capital de giro", "valor": 227675.66},
                {"credor": "Dívida RAIA 17/12/26", "valor": 200000.0},
            ]
        },
        "recebiveis_por_adquirente": {
            "11/2026": [
                {"conta": "Pagseguro Matriz - a receber", "valor": 71404.44},
                {"conta": "Pagseguro LC - a receber", "valor": 43916.04},
                {"conta": "Mercado Livre - a receber", "valor": 37414.84},
                {"conta": "Pagar.me - a receber", "valor": 54922.27},
                {"conta": "Open PIX - 0003 - saldo", "valor": 1170.11},
            ]
        },
    }
    series = ui_tes.preparar_series_patrimonio(pat, "11/2026")
    assert len(series["df_evolucao"]) == 2
    assert len(series["df_dividas_credor"]) == 2
    adq_map = dict(zip(series["df_recebiveis_adquirente"]["Adquirente"], series["df_recebiveis_adquirente"]["Valor_num"]))
    assert adq_map["PagSeguro"] == pytest.approx(115320.48)
    assert adq_map["Mercado Livre"] == pytest.approx(37414.84)
    assert adq_map["Pagar.me"] == pytest.approx(54922.27)
    assert adq_map["Open PIX"] == pytest.approx(1170.11)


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
        assert "tesouraria_sheets_sync" in msg_vazio

        fake_st.reset_mock()
        ui_tes.render_tesouraria(
            None,
            None,
            None,
            lambda _m: {"disponivel": False},
            erro_carga="database is locked ($10)",
        )
        fake_st.error.assert_called_once()
        msg_err = fake_st.error.call_args[0][0]
        assert r"\$10" in msg_err


def test_catalogo_hub_3_kpis_tesouraria_e_layout_padrao_preservado() -> None:
    kpi_ids = {c.id for c in list_kpis()}
    novos = {"tesouraria_caixa_livre", "tesouraria_pagbank_receber", "tesouraria_dias_negativo"}
    assert novos.issubset(kpi_ids)

    # Layout padrão existente NÃO foi alterado
    assert not (novos & set(DEFAULT_KPIS))
    assert "venda_total" in DEFAULT_KPIS
    assert "calendario_du" in DEFAULT_WIDGETS

    # Sidebar registra a aba de 1º nível mantendo as 5 anteriores
    chaves_pag = [k for k, _, _ in PAGINAS]
    assert "tesouraria" in chaves_pag
    assert PAGINA_TITULOS["tesouraria"] == "Tesouraria & Gestores"
    for legado in ("hub", "operacional", "caixa", "fpna", "forecast"):
        assert legado in chaves_pag

    # Cálculo com dados preenchidos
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
    r_cl = CATALOG_BY_ID["tesouraria_caixa_livre"].compute(ctx_ok)
    assert r_cl["value"] == "R$ 67.791,69"
    assert r_cl["dir"] == "up"

    r_pb = CATALOG_BY_ID["tesouraria_pagbank_receber"].compute(ctx_ok)
    assert r_pb["value"] == "R$ 242.187,66"

    r_dn = CATALOG_BY_ID["tesouraria_dias_negativo"].compute(ctx_ok)
    assert r_dn["value"] == "6 dias"
    assert "04/01/2027" in (r_dn["delta"] or "")
    assert "-R$ 47.485,90" in (r_dn["delta"] or "")
    assert r_dn["dir"] == "down"

    # Fallback gracioso quando tesouraria_posicao é None ou vazia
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
        r = CATALOG_BY_ID[kid].compute(ctx_vazio)
        assert r["value"] == "—"
        assert r["delta"] is None


def test_blindagem_esc_md_em_tesouraria_py() -> None:
    assert esc_md("Caixa R$ 100,00 vs -R$ 50,00") == r"Caixa R\$ 100,00 vs -R\$ 50,00"
    assert esc_md(r"Já escapado R\$ 10,00") == r"Já escapado R\$ 10,00"

    # Garante que nenhuma chamada st.caption/st.warning/st.error/st.markdown em tesouraria.py
    # passe string literal com '$' fora de esc_md() (exceto blocos HTML unsafe_allow_html=True)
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
