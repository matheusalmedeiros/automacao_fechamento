"""Testes unitários offline da camada de Tesouraria & Gestores (Fase 1).

100% offline/mockados em bancos SQLite temporários (`tmp_path`):
- Nunca acessa Google Sheets, Firebird ou base_fechamentos.db real.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import requests

from src.database import carregar_formulas_mensais, salvar_formulas_mensais
from src.schema import SCHEMA_VERSION, conectar_sqlite, garantir_schema, verificar_integridade
from src.tesouraria_metrics import (
    calcular_a_receber_outros,
    carregar_bloco_mensal,
    carregar_patrimonio_e_dividas,
    carregar_posicao_diaria,
    carregar_previsao_caixa_livre,
)
from src import tesouraria_sheets_sync as sync_mod
from src.tesouraria_sheets_sync import (
    DataQualityError,
    SyncLockOcupadoError,
    adquirir_lock_sync,
    avaliar_cooldown_sync_manual,
    executar_sync_sob_demanda,
    extrair_antecipacoes_bruto,
    parse_saldos_values,
    sanitizar_mensagem,
    sincronizar_tesouraria,
    verificar_credenciais_tesouraria,
)

_EXCEL_EPOCH = dt.date(1899, 12, 30)


def _serial(d: dt.date) -> int:
    return (d - _EXCEL_EPOCH).days


def _montar_linha_caixa(
    d: dt.date,
    *,
    saldo_ini: float | None = 100000.0,
    receb: float | None = 50000.0,
    ant_deb: float | None = 0.0,
    ant_cred: float | None = 0.0,
    entradas: float | None = None,
    pagamentos: float | None = -40000.0,
    saldo_livre: float | None = 110000.0,
    pagbank: float | None = 200000.0,
    ml: float | None = None,
    obs: str = "",
) -> list[object]:
    if entradas is None and receb is not None:
        entradas = round((receb or 0.0) + (ant_cred or 0.0) + (ant_deb or 0.0), 2)
    caixa_tot = (
        round((saldo_livre or 0.0) + (pagbank or 0.0) + (ml or 0.0), 2)
        if pagbank is not None
        else None
    )
    return [
        "",              # A (0)
        _serial(d),      # B (1) Data
        saldo_ini,       # C (2)
        "",              # D (3)
        receb,           # E (4)
        ant_deb,         # F (5)
        ant_cred,        # G (6)
        entradas,        # H (7)
        "",              # I (8)
        pagamentos,      # J (9)
        "",              # K (10)
        saldo_livre,     # L (11)
        "",              # M (12)
        pagbank,         # N (13)
        ml,              # O (14)
        caixa_tot,       # P (15)
        "",              # Q (16)
        obs,             # R (17)
        "",              # S (18)
    ]


def _fixture_planilha_real_28_12() -> dict[str, list[list[object]]]:
    """Simula a planilha real de 28/12/2026 com 40+ dias, 11/2026 fechado e previsão 04/01/2027.

    Paridade-alvo em 28/12/2026 (avaliado em ref_date=29/12/2026):
    - Caixa Livre:         R$  89.979,35
    - A Receber PagBank:   R$ 220.000,00
    - A Receber Outros:    R$ 126.558,71 (inclui Mercado Livre = R$ 31.558,71)
    - Caixa Total:         R$ 436.538,06
    - Próximo Negativo:    04/01/2027 (-R$ 47.485,90) -> Dias até o Negativo = 6
    """
    caixa_rows: list[list[object]] = [
        ["Dia", "Data", "Saldo Inicial", "", "Receita", "Déb Ant", "Créd Ant", "Entradas", "", "Saídas", "", "Saldo Final", "", "PagBank", "ML", "Caixa Total", "", "Obs"],
    ]

    # 30 dias históricos antes de 27/12/2026 (27/11/2026 .. 26/12/2026)
    base_d = dt.date(2026, 11, 27)
    for i in range(30):
        d = base_d + dt.timedelta(days=i)
        obs = ""
        ant_cred = 0.0
        if d == dt.date(2026, 12, 10):
            ant_cred = 97500.0
            obs = "11/12 à 20/12 - Total: R$ 100.000,00 - DU R$ 12.500,00"
        elif d == dt.date(2026, 12, 18):
            ant_cred = 48600.0
            obs = "19/12 à 28/12 - Total: R$ 30.000,00 - DU R$ 5.000,00 | Extra Total: R$ 20.000,00"
        caixa_rows.append(
            _montar_linha_caixa(
                d,
                saldo_ini=80000.0,
                receb=45000.0,
                ant_cred=ant_cred,
                pagamentos=-42000.0,
                saldo_livre=83000.0 + i * 100.0,
                pagbank=210000.0,
                obs=obs,
            )
        )

    # Linha de TOTAL mensal intermediária (deve ser ignorada pelo parser)
    caixa_rows.append(["TOTAL NOVEMBRO", "", "", "", 999999.0, 0.0, 0.0, 999999.0, "", -999999.0, "", 0.0])

    # 27/12/2026 (dia anterior ao dia_ref)
    caixa_rows.append(
        _montar_linha_caixa(
            dt.date(2026, 12, 27),
            saldo_ini=85000.0,
            receb=35000.0,
            pagamentos=-38000.0,
            saldo_livre=82000.00,
            pagbank=215000.00,
        )
    )
    # 28/12/2026 (dia_ref realizado: 89.979,35 + 220.000,00 + 126.558,71 = 436.538,06)
    caixa_rows.append(
        _montar_linha_caixa(
            dt.date(2026, 12, 28),
            saldo_ini=82000.00,
            receb=62979.35,
            pagamentos=-55000.00,
            saldo_livre=89979.35,
            pagbank=220000.00,
            ml=31558.71,
        )
    )

    # Previsão futura a partir de 29/12/2026 (PagBank vazio, saldo positivo até 03/01 e negativo em 04/01/2027)
    previsoes = [
        (dt.date(2026, 12, 29), 40000.0, -50000.0, 79979.35),
        (dt.date(2026, 12, 30), 38000.0, -55000.0, 62979.35),
        (dt.date(2026, 12, 31), 20000.0, -35000.0, 47979.35),
        (dt.date(2027, 1, 1), 0.0, 0.0, 47979.35),
        (dt.date(2027, 1, 2), 15000.0, -25000.0, 37979.35),
        (dt.date(2027, 1, 3), 0.0, -10000.0, 27979.35),
        (dt.date(2027, 1, 4), 24534.75, -100000.0, -47485.90),
        (dt.date(2027, 1, 5), 55000.0, -40000.0, -32485.90),
        (dt.date(2027, 1, 6), 60000.0, -20000.0, 7514.10),
        (dt.date(2027, 1, 7), 45000.0, -25000.0, 27514.10),
        (dt.date(2027, 1, 8), 45000.0, -25000.0, 47514.10),
        (dt.date(2027, 1, 9), 45000.0, -25000.0, 67514.10),
        (dt.date(2027, 1, 10), 0.0, 0.0, 67514.10),
        (dt.date(2027, 1, 11), 50000.0, -30000.0, 87514.10),
    ]
    for d_prev, rec_p, pag_p, sl_p in previsoes:
        caixa_rows.append(
            _montar_linha_caixa(
                d_prev,
                receb=rec_p,
                pagamentos=pag_p,
                saldo_livre=sl_p,
                pagbank=None,
                ml=None,
            )
        )

    # Saldos: histórico 12/2022, 10/2026, 11/2026 + coluna futura vazia 12/2026 (deve ser ignorada)
    saldos_rows: list[list[object]] = [
        ["Conta", _serial(dt.date(2022, 12, 31)), _serial(dt.date(2026, 10, 31)), _serial(dt.date(2026, 11, 30)), _serial(dt.date(2026, 12, 31))],
        ["CAIXA LIVRE"],
        ["Banco do Brasil", 50000.0, 60000.0, 72000.0, 0.0],
        ["Caixa Econômica", 20000.0, 25000.0, 30000.0, 0.0],
        ["Total Conta Corrente e Aplicação", 70000.0, 85000.0, 102000.0, 0.0],
        [""],
        ["CAIXA A RECEBER"],
        ["PagSeguro Lojas", 180000.0, 200000.0, 230000.0, 0.0],
        ["PagSeguro Web", 30000.0, 40000.0, 50000.0, 0.0],
        ["Mercado Livre", 15000.0, 28000.0, 31558.71, 0.0],
        ["Rede / Getnet", 45000.0, 60000.0, 70000.0, 0.0],
        ["Payt / Outros", 10000.0, 20000.0, 25000.0, 0.0],
        ["Total A receber", 280000.0, 348000.0, 406558.71, 0.0],
        [""],
        ["DÍVIDAS"],
        ["BDMG Contrato 348369", 120000.0, 90000.0, 85000.0, 0.0],
        ["Banco do Brasil GIRO", 80000.0, 50000.0, 45000.0, 0.0],
        ["Total Dívidas", 200000.0, 140000.0, 130000.0, 0.0],
        [""],
        ["RESUMO"],
        ["Total Geral", 350000.0, 433000.0, 508558.71, 0.0],
        ["Saldo", 150000.0, 293000.0, 378558.71, 0.0],
        [""],
        ["INFORMAÇÕES ADICIONAIS"],
        ["ESTOQUE TOTAL", 300000.0, 410000.0, 420000.0, 0.0],
        ["COMPRAS PAGAS", 190000.0, 240000.0, 260000.0, 0.0],
        ["Antecipações Pagseguro - Lojas", 50000.0, 80000.0, 120000.0, 0.0],
        ["Taxa Antecipação Pagseguro - Lojas (-)", -1100.0, -1750.0, -2450.0, 0.0],
    ]

    alimentar_rows: list[list[object]] = [
        ["Indicador", "Valor"],
        ["Pedidos - QIV", 250000.0],
        ["Perda de estoque", 4200.0],
        ["Pessoal", 585430.75],        # Ignorado no banco (Fonte Única = Conta Azul)
        ["Fórmulas", 8666],            # Salvo apenas como fallback
        ["Faturamento", 1442213.81],   # Ignorado no banco (Fonte Única = FCerta)
        ["Pessoas", 95],
        ["CMV do mês", 189752.71],     # Ignorado no banco (Fonte Única = FCerta)
        ["Fornecedores a pagar", 180000.0],
        ["Contas a receber", ""],      # Vazio -> testa fallback para Saldos!
        ["Atualizado em", _serial(dt.date(2026, 12, 5))],
        ["Atualizado por", "Matheus Medeiros"],
    ]

    return {
        "caixa": caixa_rows,
        "saldos": saldos_rows,
        "alimentar_gestores": alimentar_rows,
    }


def _popular_tabelas_bi_11_2026(db_path: Path) -> None:
    """Popula tabelas já auditadas (resultados_consolidados + fluxo_caixa_consolidado) para 11/2026."""
    garantir_schema(db_path)
    conn = conectar_sqlite(db_path, readonly=False)
    try:
        conn.execute(
            """
            INSERT INTO resultados_consolidados (
                "Data inicial", "Data Fim", "Qtde Dias Uteis", "Filial de Origem",
                "Nome da Loja", "Venda Revenda", "Venda Requisição", "DESC VER", "DESC REQ",
                "CMV Revenda", "CMV Requisição", "Deducao CMV ANA", "CMV Requisicao Final",
                "Venda Total", "Desconto Total", "Venda/DU", "% Desconto",
                "Margem Bruta Total", "Markup Total", "CHECK1", "CHECK2", "Semana do ano"
            ) VALUES
            ('01/11/2026', '30/11/2026', 21.0, 2, 'Brasil', 5000.0, 937211.75, 0, 0, 5381.98, 444547.13, 262641.22, 181905.91, 1442211.75, 0, 68676.75, 0, 1000000.0, 7.7, 'OK', 'OK', 49),
            ('01/11/2026', '30/11/2026', 21.0, 5, 'Amostras', 0.0, 225.57, 0, 0, 0.0, 2520.25, 0.0, 2520.25, 225.57, 0, 10.74, 0, -2300.0, 0.09, 'OK', 'ERRO', 49)
            """
        )
        conn.execute(
            """
            INSERT INTO fluxo_caixa_consolidado ("Mês/Ano", "Macro_Categoria", "Valor (R$)") VALUES
            ('11/2026', 'DESPESAS_PESSOAL', -357718.53),
            ('11/2026', 'ENCARGOS_PESSOAL', -217692.24),
            ('11/2026', 'SERVICOS_TERCEIROS', -73291.59)
            """
        )
        conn.commit()
    finally:
        conn.close()


def test_schema_novas_tabelas_idempotente_e_integro(tmp_path: Path) -> None:
    db_path = tmp_path / "base_fechamentos.db"
    garantir_schema(db_path)
    garantir_schema(db_path)  # idempotente

    ok, msg = verificar_integridade(db_path)
    assert ok is True
    assert msg == "ok"

    conn = sqlite3.connect(db_path)
    try:
        tabelas = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        versao = conn.execute("SELECT MAX(version) FROM _schema_version").fetchone()[0]
    finally:
        conn.close()

    assert versao == SCHEMA_VERSION
    for t in (
        "tesouraria_diaria",
        "saldos_patrimoniais_mensais",
        "gestores_inputs_mensais",
        "fcerta_formulas_mensais",
        "tesouraria_sync_log",
        "resultados_consolidados",
        "fluxo_caixa_consolidado",
    ):
        assert t in tabelas


def test_paridade_completa_28_12_e_separacao_antecipacoes(tmp_path: Path) -> None:
    db_path = tmp_path / "base_fechamentos.db"
    _popular_tabelas_bi_11_2026(db_path)
    lote = _fixture_planilha_real_28_12()

    # 1. Dry-run não grava nada
    res_dry = sincronizar_tesouraria(
        db_path=db_path,
        dry_run=True,
        ref_date=dt.date(2026, 12, 29),
        lote_bruto=lote,
    )
    assert res_dry["ok"] is True
    assert res_dry["dry_run"] is True
    conn_ro = conectar_sqlite(db_path, readonly=True)
    try:
        assert conn_ro.execute("SELECT COUNT(*) FROM tesouraria_diaria").fetchone()[0] == 0
        assert conn_ro.execute("SELECT COUNT(*) FROM tesouraria_sync_log").fetchone()[0] == 0
    finally:
        conn_ro.close()

    # 2. Sync real grava atomicamente
    res = sincronizar_tesouraria(
        db_path=db_path,
        dry_run=False,
        ref_date=dt.date(2026, 12, 29),
        lote_bruto=lote,
    )
    assert res["ok"] is True
    assert res["meses_saldos"] == 3  # 12/2022, 10/2026, 11/2026 (12/2026 zerada descartada)
    assert res["ultimo_mes_saldos"] == "11/2026"

    # Tabelas auditadas intactas
    conn_ro = conectar_sqlite(db_path, readonly=True)
    try:
        assert conn_ro.execute("SELECT COUNT(*) FROM resultados_consolidados").fetchone()[0] == 2
        assert conn_ro.execute("SELECT COUNT(*) FROM fluxo_caixa_consolidado").fetchone()[0] == 3
        log_row = conn_ro.execute(
            "SELECT status, linhas_caixa, meses_saldos FROM tesouraria_sync_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert log_row[0] == "OK"
        assert log_row[1] == res["linhas_caixa"]
        assert log_row[2] == 3
    finally:
        conn_ro.close()

    # 3. Posição diária de 28/12/2026 (avaliada em ref_date=29/12/2026)
    pos = carregar_posicao_diaria(db_path, ref_date=dt.date(2026, 12, 29))
    assert pos["dia_ref"] == "2026-12-28"
    assert pos["dia_anterior"] == "2026-12-27"
    assert pos["caixa_livre"] == pytest.approx(89979.35)
    assert pos["pagbank_a_receber"] == pytest.approx(220000.00)
    # A Receber Outros = 406.558,71 - (230.000 + 50.000) = 126.558,71 (ML de 31.558,71 mantido!)
    assert pos["a_receber_outros"] == pytest.approx(126558.71)
    assert pos["a_receber_outros_detalhe"]["mercado_livre"] == pytest.approx(31558.71)
    assert pos["caixa_total"] == pytest.approx(436538.06)
    assert pos["caixa_livre_delta_pct"] == pytest.approx(9.73)
    assert pos["pagbank_delta_pct"] == pytest.approx(2.33)
    assert pos["dias_ate_negativo"] == 6
    assert pos["proximo_dia_negativo"] == {"data": "2027-01-04", "valor": -47485.90}
    assert pos["status_caixa"] == "ATENÇÃO 7 DIAS"

    # 4. Séries de curto prazo
    assert len(pos["ultimos_8_dias"]) == 8
    assert pos["ultimos_8_dias"][-1]["data"] == "2026-12-28"
    assert len(pos["previsao_14_dias"]) == 14
    assert pos["previsao_14_dias"][0]["data"] == "2026-12-28"
    assert pos["previsao_14_dias"][-1]["data"] == "2027-01-10"

    # 5. Separação estrita de antecipações (12/2026 Caixa vs 11/2026 Saldos)
    ant_corr = pos["antecipacoes_mes_corrente"]
    assert ant_corr["mes_ano"] == "12/2026"
    assert ant_corr["bruto"] == pytest.approx(150000.00)   # 100k + 30k + 20k
    assert ant_corr["liquido"] == pytest.approx(146100.00) # 97.5k + 48.6k
    assert ant_corr["juros"] == pytest.approx(3900.00)

    ant_fech = pos["antecipacoes_mes_fechado"]
    assert ant_fech["mes_ano"] == "11/2026"
    assert ant_fech["antecipacoes_pagseguro_lojas"] == pytest.approx(120000.00)
    assert ant_fech["taxa_antecipacao_pagseguro_lojas"] == pytest.approx(-2450.00)


def test_bloco_mensal_fonte_unica_pessoal_1a_e_fallback_formulas(tmp_path: Path) -> None:
    db_path = tmp_path / "base_fechamentos.db"
    _popular_tabelas_bi_11_2026(db_path)
    sincronizar_tesouraria(
        db_path=db_path,
        dry_run=False,
        ref_date=dt.date(2026, 12, 29),
        lote_bruto=_fixture_planilha_real_28_12(),
    )

    # Sem fcerta_formulas_mensais -> usa fallback sinalizado de gestores_inputs_mensais (8.666)
    bloco_fb = carregar_bloco_mensal(db_path, mes_ano="11/2026")
    assert bloco_fb["faturamento"] == pytest.approx(1442437.32)
    assert bloco_fb["cmv"] == pytest.approx(189808.14)
    # Pessoal = DESPESAS_PESSOAL (357.718,53) + ENCARGOS_PESSOAL (217.692,24) = 575.410,77
    assert bloco_fb["pessoal"] == pytest.approx(575410.77)
    assert bloco_fb["formulas"] == 8666
    assert bloco_fb["formulas_fallback"] is True
    assert bloco_fb["contas_a_receber"] == pytest.approx(406558.71)  # fallback para Saldos
    assert "fallback" in bloco_fb["contas_a_receber_origem"]

    # Gravando fcerta_formulas_mensais -> passa a prevalecer sobre o fallback
    ok_f = salvar_formulas_mensais(
        [{"mes_ano": "11/2026", "qtde_formulas": 8447, "origem": "FCERTA_FC12100"}],
        caminho_db=db_path,
    )
    assert ok_f is True
    df_f = carregar_formulas_mensais("11/2026", caminho_db=db_path)
    assert int(df_f.iloc[0]["qtde_formulas"]) == 8447

    bloco = carregar_bloco_mensal(db_path, mes_ano="11/2026")
    assert bloco["formulas"] == 8447
    assert bloco["formulas_fallback"] is False
    assert bloco["formulas_origem"] == "FCERTA_FC12100"

    deriv = bloco["derivados"]
    assert deriv["pessoal_por_formula"] == pytest.approx(round(575410.77 / 8447, 2))
    assert deriv["faturamento_por_pessoa"] == pytest.approx(round(1442437.32 / 95, 2))
    assert deriv["prazo_estoque"] == pytest.approx(round((420000.0 / 189808.14) * 30, 2))
    assert deriv["prazo_pagamento"] == pytest.approx(round((180000.0 / 250000.0) * 30, 2))
    assert deriv["prazo_recebimento"] == pytest.approx(round((406558.71 / 1442437.32) * 30, 2))
    assert deriv["ciclo_financeiro"] == pytest.approx(
        round(deriv["prazo_estoque"] + deriv["prazo_recebimento"] - deriv["prazo_pagamento"], 2)
    )


def test_data_quality_gate_rejeita_ref_erro_e_preserva_base_anterior(tmp_path: Path) -> None:
    db_path = tmp_path / "base_fechamentos.db"
    lote_bom = _fixture_planilha_real_28_12()
    sincronizar_tesouraria(
        db_path=db_path,
        dry_run=False,
        ref_date=dt.date(2026, 12, 29),
        lote_bruto=lote_bom,
    )

    conn_ro = conectar_sqlite(db_path, readonly=True)
    try:
        linhas_antes = conn_ro.execute("SELECT COUNT(*) FROM tesouraria_diaria").fetchone()[0]
    finally:
        conn_ro.close()

    # Injeta #REF! em uma célula da aba Caixa -> deve falhar fail-closed
    lote_corrompido = _fixture_planilha_real_28_12()
    lote_corrompido["caixa"][5][11] = "#REF!"

    with pytest.raises(DataQualityError, match="#REF!"):
        sincronizar_tesouraria(
            db_path=db_path,
            dry_run=False,
            ref_date=dt.date(2026, 12, 29),
            lote_bruto=lote_corrompido,
        )

    conn_ro = conectar_sqlite(db_path, readonly=True)
    try:
        linhas_depois = conn_ro.execute("SELECT COUNT(*) FROM tesouraria_diaria").fetchone()[0]
        ultimo_log = conn_ro.execute(
            "SELECT status, mensagem FROM tesouraria_sync_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
    finally:
        conn_ro.close()

    assert linhas_depois == linhas_antes
    assert ultimo_log[0] == "ERRO"
    assert "#REF!" in ultimo_log[1]


def test_data_quality_gate_rejeita_piso_minimo_e_regressao_historica(tmp_path: Path) -> None:
    db_path = tmp_path / "base_fechamentos.db"
    lote_bom = _fixture_planilha_real_28_12()

    # Piso mínimo < 30 dias
    lote_curto = _fixture_planilha_real_28_12()
    lote_curto["caixa"] = lote_curto["caixa"][:10]
    with pytest.raises(DataQualityError, match="piso mínimo"):
        sincronizar_tesouraria(
            db_path=db_path,
            dry_run=True,
            ref_date=dt.date(2026, 12, 29),
            lote_bruto=lote_curto,
        )

    # Grava lote bom (com 12/2022, 10/2026, 11/2026)
    sincronizar_tesouraria(
        db_path=db_path,
        dry_run=False,
        ref_date=dt.date(2026, 12, 29),
        lote_bruto=lote_bom,
    )

    # Remove coluna 12/2022 de Saldos -> regressão histórica bloqueada
    lote_regredido = _fixture_planilha_real_28_12()
    lote_regredido["saldos"] = [
        [row[0]] + row[2:] if len(row) > 2 else row
        for row in lote_regredido["saldos"]
    ]
    with pytest.raises(DataQualityError, match="Regressão histórica"):
        sincronizar_tesouraria(
            db_path=db_path,
            dry_run=False,
            ref_date=dt.date(2026, 12, 29),
            lote_bruto=lote_regredido,
        )


def test_saldos_absorve_linha_nova_e_dividas_abertas_por_credor(tmp_path: Path) -> None:
    db_path = tmp_path / "base_fechamentos.db"
    lote = _fixture_planilha_real_28_12()

    # Insere novo credor na seção DÍVIDAS e nova conta em CAIXA LIVRE (deslocando linhas!)
    lote["saldos"].insert(3, ["Santander PJ (Novo)", 0.0, 5000.0, 12500.0, 0.0])
    idx_div = next(i for i, r in enumerate(lote["saldos"]) if r and r[0] == "DÍVIDAS")
    lote["saldos"].insert(idx_div + 2, ["Sicoob Financiamento Novo", 0.0, 0.0, 32000.0, 0.0])

    regs, meses, erros = parse_saldos_values(lote["saldos"])
    assert erros == []
    assert meses == ["12/2022", "10/2026", "11/2026"]

    sincronizar_tesouraria(
        db_path=db_path,
        dry_run=False,
        ref_date=dt.date(2026, 12, 29),
        lote_bruto=lote,
    )
    pat = carregar_patrimonio_e_dividas(db_path)
    assert pat["meses"] == ["12/2022", "10/2026", "11/2026"]
    credores_11 = {d["credor"]: d["valor"] for d in pat["dividas_ultimo_mes"]}
    assert credores_11["Sicoob Financiamento Novo"] == pytest.approx(32000.0)
    assert credores_11["BDMG Contrato 348369"] == pytest.approx(85000.0)
    assert credores_11["Banco do Brasil GIRO"] == pytest.approx(45000.0)


def test_status_caixa_negativo_estavel_sem_dado_e_regex_antecipacao(tmp_path: Path) -> None:
    # Regex com variações de espaços e múltiplos blocos
    assert extrair_antecipacoes_bruto("01/12 à 10/12 - Total: R$ 45.320,50 - DU R$ 4.000,00") == pytest.approx(45320.50)
    assert extrair_antecipacoes_bruto("Total:R$ 1.200,00 + total : R$ 800,50") == pytest.approx(2000.50)
    assert extrair_antecipacoes_bruto(None) == 0.0

    # Sanitização nunca expõe bearer tokens
    assert "[REDACTED]" in sanitizar_mensagem("Erro Authorization: Bearer ya29.abcXYZ123")

    # Banco inexistente -> SEM DADO
    assert carregar_posicao_diaria(tmp_path / "nao_existe.db")["status_caixa"] == "SEM DADO"

    # Caixa já negativo hoje -> CAIXA NEGATIVO (dias_ate_negativo = 0)
    db_neg = tmp_path / "neg.db"
    lote_neg = _fixture_planilha_real_28_12()
    for row in lote_neg["caixa"]:
        if len(row) > 1 and row[1] == _serial(dt.date(2026, 12, 28)):
            row[11] = -1500.00
    sincronizar_tesouraria(
        db_path=db_neg,
        dry_run=False,
        ref_date=dt.date(2026, 12, 29),
        lote_bruto=lote_neg,
    )
    pos_neg = carregar_posicao_diaria(db_neg, ref_date=dt.date(2026, 12, 29))
    assert pos_neg["status_caixa"] == "CAIXA NEGATIVO"
    assert pos_neg["dias_ate_negativo"] == 0

    # Sem dias negativos -> CAIXA ESTÁVEL
    db_ok = tmp_path / "ok.db"
    lote_ok = _fixture_planilha_real_28_12()
    for row in lote_ok["caixa"]:
        if len(row) > 11 and isinstance(row[11], (int, float)) and row[11] < 0:
            row[11] = 25000.0
    sincronizar_tesouraria(
        db_path=db_ok,
        dry_run=False,
        ref_date=dt.date(2026, 12, 29),
        lote_bruto=lote_ok,
    )
    pos_ok = carregar_posicao_diaria(db_ok, ref_date=dt.date(2026, 12, 29))
    assert pos_ok["status_caixa"] == "CAIXA ESTÁVEL"
    assert pos_ok["dias_ate_negativo"] is None
    assert pos_ok["proximo_dia_negativo"] is None


def test_calcular_a_receber_outros_fallback_sem_linha_total() -> None:
    res = calcular_a_receber_outros([
        {"conta": "PagSeguro Lojas", "valor": 100000.0, "eh_total": 0, "eh_pagseguro": 1, "eh_mercado_livre": 0},
        {"conta": "Mercado Livre", "valor": 31558.71, "eh_total": 0, "eh_pagseguro": 0, "eh_mercado_livre": 1},
        {"conta": "Rede", "valor": 95000.0, "eh_total": 0, "eh_pagseguro": 0, "eh_mercado_livre": 0},
    ])
    assert res["total_a_receber"] == pytest.approx(226558.71)
    assert res["soma_pagseguro"] == pytest.approx(100000.0)
    assert res["a_receber_outros"] == pytest.approx(126558.71)


def test_saldos_banner_dividas_com_serial_data_e_resumo_com_prefixo(tmp_path: Path) -> None:
    """Reproduz o layout real da aba Saldos (banner DÍVIDAS com data serial e '(=) Saldo')."""
    saldos_real = [
        ["Conta", _serial(dt.date(2026, 11, 30)), _serial(dt.date(2026, 12, 31))],
        ["CAIXA LIVRE"],
        ["Total Conta Corrente e Aplicação", 31555.57, 0.0],
        ["CAIXA A RECEBER"],
        ["Pagseguro Matriz - a receber", 213443.14, 0.0],
        ["Mercado Livre - a receber", 38884.14, 0.0],
        ["Pagar.me - a receber", 87674.57, 0.0],
        ["Total A receber", 340001.85, 0.0],
        # Banner real com data serial nas colunas de mês (inclusive 12/2026 futuro!)
        ["DÍVIDAS Deduzir Amortação e NÃO deduzir juros", _serial(dt.date(2026, 11, 30)), _serial(dt.date(2026, 12, 31))],
        ["BDMG - Capital de giro", 227675.66, 0.0],
        ["Total Dívidas", 1576068.76, 0.0],
        ["RESUMO"],
        ["(=) Total Geral", 371557.42, 0.0],
        ["(=) Saldo", -1204511.34, 0.0],
    ]
    regs, meses, erros = parse_saldos_values(saldos_real)
    assert erros == []
    # 12/2026 (só tinha o serial no banner de DÍVIDAS) deve ser ignorado!
    assert meses == ["11/2026"]

    rec = [r for r in regs if r["secao"] == "CAIXA_A_RECEBER"]
    div = [r for r in regs if r["secao"] == "DIVIDAS"]
    resumo = [r for r in regs if r["secao"] == "RESUMO"]

    assert calcular_a_receber_outros(rec)["a_receber_outros"] == pytest.approx(126558.71)
    assert any(r["conta"] == "BDMG - Capital de giro" for r in div)
    assert not any("DEDUZIR" in r["conta"].upper() for r in div)
    assert any(r["conta"] == "(=) Saldo" and r["eh_total"] == 1 for r in resumo)


def test_bloco_mensal_calcula_variacao_mom_11_vs_10_2026(tmp_path: Path) -> None:
    db_path = tmp_path / "base_fechamentos.db"
    _popular_tabelas_bi_11_2026(db_path)
    sincronizar_tesouraria(
        db_path=db_path,
        dry_run=False,
        ref_date=dt.date(2026, 12, 29),
        lote_bruto=_fixture_planilha_real_28_12(),
    )

    # Insere 10/2026 em resultados_consolidados e fluxo_caixa_consolidado para validar MoM real
    conn = conectar_sqlite(db_path, readonly=False)
    try:
        conn.execute(
            """
            INSERT INTO resultados_consolidados (
                "Data inicial", "Data Fim", "Qtde Dias Uteis", "Filial de Origem",
                "Nome da Loja", "Venda Revenda", "Venda Requisição", "DESC VER", "DESC REQ",
                "CMV Revenda", "CMV Requisição", "Deducao CMV ANA", "CMV Requisicao Final",
                "Venda Total", "Desconto Total", "Venda/DU", "% Desconto",
                "Margem Bruta Total", "Markup Total", "CHECK1", "CHECK2", "Semana do ano"
            ) VALUES
            ('01/10/2026', '31/10/2026', 22.0, 2, 'Brasil', 5000.0, 1300000.0, 0, 0, 5000.0, 180000.0, 0.0, 180000.0, 1305000.0, 0, 59318.18, 0, 900000.0, 7.0, 'OK', 'OK', 44)
            """
        )
        conn.execute(
            """
            INSERT INTO fluxo_caixa_consolidado ("Mês/Ano", "Macro_Categoria", "Valor (R$)") VALUES
            ('10/2026', 'DESPESAS_PESSOAL', -261392.13),
            ('10/2026', 'ENCARGOS_PESSOAL', -219056.53)
            """
        )
        conn.commit()
    finally:
        conn.close()

    bloco = carregar_bloco_mensal(db_path, mes_ano="11/2026")
    mom = bloco["comparativo_mom"]
    assert mom["mes_anterior"] == "10/2026"
    assert mom["faturamento_mom_pct"] == pytest.approx(round(((1442437.32 - 1305000.0) / 1305000.0) * 100.0, 2))
    assert mom["pessoal_mom_pct"] == pytest.approx(round(((575410.77 - 480448.66) / 480448.66) * 100.0, 2))
    assert mom["pessoal_pct_faturamento"] == pytest.approx(round((575410.77 / 1442437.32) * 100.0, 2))
    assert mom["estoque_total_mom_pct"] == pytest.approx(round(((420000.0 - 410000.0) / 410000.0) * 100.0, 2))
    assert mom["total_dividas_mom_pct"] == pytest.approx(round(((130000.0 - 140000.0) / 140000.0) * 100.0, 2))


def test_previsao_parametrizada_7_14_30_dias_e_parcial(tmp_path: Path) -> None:
    db_cheio = tmp_path / "cheio.db"
    lote_cheio = _fixture_planilha_real_28_12()
    # Estende de 12/01/2027 até 02/02/2027 -> mais de 30 dias a partir de 28/12/2026
    for i in range(1, 23):
        d_ext = dt.date(2027, 1, 11) + dt.timedelta(days=i)
        lote_cheio["caixa"].append(
            _montar_linha_caixa(
                d_ext,
                receb=30000.0,
                pagamentos=-20000.0,
                saldo_livre=90000.0 + i * 1000.0,
                pagbank=None,
                ml=None,
            )
        )
    sincronizar_tesouraria(
        db_path=db_cheio,
        dry_run=False,
        ref_date=dt.date(2026, 12, 29),
        lote_bruto=lote_cheio,
    )

    for dias in (7, 14, 30):
        res = carregar_previsao_caixa_livre(db_cheio, dias=dias, ref_date=dt.date(2026, 12, 29))
        assert res["dia_ref"] == "2026-12-28"
        assert res["dias_solicitados"] == dias
        assert res["dias_disponiveis"] == dias
        assert res["parcial"] is False
        assert len(res["registros"]) == dias

    with pytest.raises(ValueError, match="Horizonte inválido"):
        carregar_previsao_caixa_livre(db_cheio, dias=10, ref_date=dt.date(2026, 12, 29))

    # Cenário parcial: planilha com 21 dias disponíveis ao pedir 30 dias
    db_parcial = tmp_path / "parcial.db"
    lote_parcial = _fixture_planilha_real_28_12()
    # _fixture tem 28/12..11/01 (15 dias) -> adiciona mais 6 dias (12/01..17/01) = 21 dias
    for i in range(1, 7):
        d_ext = dt.date(2027, 1, 11) + dt.timedelta(days=i)
        lote_parcial["caixa"].append(
            _montar_linha_caixa(
                d_ext,
                receb=20000.0,
                pagamentos=-15000.0,
                saldo_livre=50000.0 + i * 500.0,
                pagbank=None,
                ml=None,
            )
        )
    sincronizar_tesouraria(
        db_path=db_parcial,
        dry_run=False,
        ref_date=dt.date(2026, 12, 29),
        lote_bruto=lote_parcial,
    )

    res_p = carregar_previsao_caixa_livre(db_parcial, dias=30, ref_date=dt.date(2026, 12, 29))
    assert res_p["dias_solicitados"] == 30
    assert res_p["dias_disponiveis"] == 21
    assert res_p["parcial"] is True
    assert len(res_p["registros"]) == 21

    # retrocompatibilidade em carregar_posicao_diaria
    pos = carregar_posicao_diaria(db_parcial, ref_date=dt.date(2026, 12, 29))
    assert len(pos["previsao_14_dias"]) == 14
    assert len(pos["previsao_30_dias"]) == 21


def test_sync_sob_demanda_guardas_credenciais_cooldown_lock_e_erros(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "sync_manual.db"
    lock_path = tmp_path / "fcerta_etl.lock"
    sa_file = tmp_path / "sa.json"
    sa_file.write_text("{}", encoding="utf-8")

    # 1. Ambiente sem variáveis de credenciais -> NAO_CONFIGURADO sem exceção
    monkeypatch.delenv("TESOURARIA_SHEETS_ID", raising=False)
    monkeypatch.delenv("TESOURARIA_GCP_SA_PATH", raising=False)
    cred_vazio = verificar_credenciais_tesouraria()
    assert cred_vazio["configurado"] is False
    res_nc = executar_sync_sob_demanda(db_path=db_path, lock_path=lock_path)
    assert res_nc["ok"] is False
    assert res_nc["codigo"] == "NAO_CONFIGURADO"

    # Arquivo SA inexistente -> NAO_CONFIGURADO sem vazar caminho completo
    monkeypatch.setenv("TESOURARIA_SHEETS_ID", "sheet-teste")
    monkeypatch.setenv("TESOURARIA_GCP_SA_PATH", str(tmp_path / "nao_existe_sa.json"))
    cred_arq = verificar_credenciais_tesouraria()
    assert cred_arq["configurado"] is False
    assert str(tmp_path) not in cred_arq["motivo"]

    # 2. Cooldown de 60s via ultimo_clique_ts e via ultimo_sync_log
    agora = dt.datetime(2026, 12, 31, 9, 0, 30, tzinfo=dt.timezone(dt.timedelta(hours=-3)))
    cd_clique = avaliar_cooldown_sync_manual(
        None,
        agora - dt.timedelta(seconds=20),
        now=agora,
        cooldown_segundos=60,
    )
    assert cd_clique["em_cooldown"] is True
    assert cd_clique["restantes"] == 40

    cd_log = avaliar_cooldown_sync_manual(
        {"executado_em": (agora - dt.timedelta(seconds=15)).isoformat(timespec="seconds")},
        None,
        now=agora,
        cooldown_segundos=60,
    )
    assert cd_log["em_cooldown"] is True
    assert cd_log["restantes"] == 45

    res_cd = executar_sync_sob_demanda(
        db_path=db_path,
        lock_path=lock_path,
        ultimo_clique_ts=agora - dt.timedelta(seconds=10),
        now=agora,
        lote_bruto=_fixture_planilha_real_28_12(),
    )
    assert res_cd["ok"] is False
    assert res_cd["codigo"] == "COOLDOWN"
    assert res_cd["restantes"] == 50

    cd_liberado = avaliar_cooldown_sync_manual(
        {"executado_em": (agora - dt.timedelta(seconds=61)).isoformat(timespec="seconds")},
        None,
        now=agora,
        cooldown_segundos=60,
    )
    assert cd_liberado["em_cooldown"] is False

    # 3. Lock POSIX ocupado (fcntl mockado no Windows) -> LOCK_OCUPADO sem chamar sync
    def _flock_ocupado(_fd: int, _op: int) -> None:
        raise BlockingIOError(11, "Resource temporarily unavailable")

    fake_fcntl = SimpleNamespace(LOCK_EX=2, LOCK_NB=4, LOCK_UN=8, flock=_flock_ocupado)
    with patch.object(sync_mod, "_FCNTL", fake_fcntl):
        with pytest.raises(SyncLockOcupadoError):
            with adquirir_lock_sync(lock_path=lock_path, timeout_segundos=0.0):
                pass
        with patch.object(sync_mod, "sincronizar_tesouraria") as mock_sync:
            res_lock = executar_sync_sob_demanda(
                db_path=db_path,
                lock_path=lock_path,
                lock_timeout=0.0,
                lote_bruto=_fixture_planilha_real_28_12(),
            )
            assert res_lock["ok"] is False
            assert res_lock["codigo"] == "LOCK_OCUPADO"
            mock_sync.assert_not_called()

    # 4. Sucesso com lote_bruto
    res_ok = executar_sync_sob_demanda(
        db_path=db_path,
        lock_path=lock_path,
        lock_timeout=0.1,
        now=agora,
        lote_bruto=_fixture_planilha_real_28_12(),
    )
    assert res_ok["ok"] is True
    assert res_ok["codigo"] == "OK"
    assert "Planilha atualizada em" in res_ok["mensagem"]

    # 5. Quality Gate rejeita #REF! e preserva base anterior
    lote_ref = _fixture_planilha_real_28_12()
    lote_ref["caixa"][5][11] = "#REF!"
    res_qg = executar_sync_sob_demanda(
        db_path=db_path,
        lock_path=lock_path,
        lock_timeout=0.1,
        ultimo_sync_log={"executado_em": (agora - dt.timedelta(seconds=120)).isoformat(timespec="seconds")},
        now=agora,
        lote_bruto=lote_ref,
    )
    assert res_qg["ok"] is False
    assert res_qg["codigo"] == "QUALITY_GATE"
    assert "#REF!" in res_qg["mensagem"]
    assert "Traceback" not in res_qg["mensagem"]

    # 6. Erro de API sanitizado (sem Bearer token nem caminho local)
    monkeypatch.setenv("TESOURARIA_SHEETS_ID", "sheet-teste")
    monkeypatch.setenv("TESOURARIA_GCP_SA_PATH", str(sa_file))
    with patch.object(
        sync_mod,
        "sincronizar_tesouraria",
        side_effect=RuntimeError("Falha Bearer ya29.SECRET em /home/bifarmaciaeficac/segredo.json"),
    ):
        res_api = executar_sync_sob_demanda(
            db_path=db_path,
            lock_path=lock_path,
            lock_timeout=0.1,
            now=agora,
        )
    assert res_api["ok"] is False
    assert res_api["codigo"] == "ERRO_API"
    assert "ya29.SECRET" not in res_api["mensagem"]
    assert "/home/bifarmaciaeficac" not in res_api["mensagem"]

    with patch.object(
        sync_mod,
        "sincronizar_tesouraria",
        side_effect=requests.ConnectionError("boom"),
    ):
        res_req = executar_sync_sob_demanda(
            db_path=db_path,
            lock_path=lock_path,
            lock_timeout=0.1,
            now=agora,
        )
    assert res_req["ok"] is False
    assert res_req["codigo"] == "ERRO_API"
    assert "Google Sheets" in res_req["mensagem"]
