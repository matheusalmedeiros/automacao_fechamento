"""Testes unitarios das correcoes do Passo 3 (Onda 1B + Onda 2) — BI & SQLite WAL."""
from __future__ import annotations

import sqlite3
import warnings
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from src.config import (
    CODIGO_PARA_MACRO,
    MACROS_ABAIXO_EBITDA,
    MACROS_NAO_OPERACIONAIS,
    mapear_macro_por_categoria,
)
from src.database import _upsert_por_mes_ano, carregar_lancamentos_caixa, listar_meses_caixa
from src.extrator import _RE_MES_EXTRATO
from src.plano_contas import PLANO_CONTAS_ANALITICO, gerar_row_hash
from src.processador import processar_fluxo_caixa_conta_azul, reconciliar_anomalias_custo
from src.schema import (
    SCHEMA_VERSION,
    backup_sqlite,
    conectar_sqlite,
    garantir_schema,
    verificar_integridade,
)
from src.utils import _data_pascoa, feriados_comerciais, nome_feriado_comercial, peso_comercial_dia
from ui.caixa_metrics import grupo_macro, totais_operacionais_mes


def test_mapa_conta_azul_aprovado_e_exato():
    assert mapear_macro_por_categoria("10401 - Recebimento Manipulacao") == "RECEITA_OPERACIONAL_BRUTA"
    assert mapear_macro_por_categoria("10402 - Recebimento Industrializado") == "RECEITA_OPERACIONAL_BRUTA"
    assert mapear_macro_por_categoria("10403 - Recebimento Outros") == "RECEITA_OPERACIONAL_BRUTA"
    assert mapear_macro_por_categoria("21001 - Emprestimos") == "EMPRESTIMOS_FINANCIAMENTOS"
    assert mapear_macro_por_categoria("21004 - Emprestimo Andre Gabriel") == "EMPRESTIMOS_FINANCIAMENTOS"
    assert mapear_macro_por_categoria("11001 - Retiradas Socios") == "RETIRADAS_SOCIOS"
    assert mapear_macro_por_categoria("11201 - IRPJ") == "IMPOSTOS_SOBRE_LUCRO"
    assert mapear_macro_por_categoria("11801 - CSLL") == "IMPOSTOS_SOBRE_LUCRO"
    assert mapear_macro_por_categoria("41441 - Policia Federal CLF") == "DESPESAS_GERAIS"
    assert mapear_macro_por_categoria("41511 - Confraternizacoes") == "DESPESAS_PESSOAL"
    assert mapear_macro_por_categoria("13201 - Computadores") == "COMPRA_BENS_PEQUENO_VALOR"
    assert mapear_macro_por_categoria("41423 - Uniao Magistral") == "SERVICOS_TERCEIROS"
    assert mapear_macro_por_categoria("41045 - NF Frete Total Express") == "DESPESAS_TRANSPORTE"
    assert mapear_macro_por_categoria("Fretes recebidos") == "RECEITA_OPERACIONAL_BRUTA"
    assert mapear_macro_por_categoria("Juros recebidos") == "RECEITA_APLICACAO_FINANCEIRA"
    assert mapear_macro_por_categoria("Fretes recebidos extra") == "OUTROS_NAO_MAPEADOS"
    assert "41045" in PLANO_CONTAS_ANALITICO
    assert "NF Frete Total Express" in PLANO_CONTAS_ANALITICO["41045"]
    # Os 51 codigos oficiais de caixa_lancamentos + 41045 devem estar cobertos no plano analitico
    codigos_bloco_a = [
        "13001", "13401", "20407", "20409", "20412", "21002", "21003", "21501",
        "40403", "41045", "41046", "41047", "41201", "41216", "41218", "41221",
        "41232", "41237", "41408", "41409", "41411", "41412", "41415", "41419",
        "41420", "41424", "41425", "41428", "41429", "41432", "41435", "41436",
        "41440", "41442", "41498", "41507", "41509", "41512", "41513", "41605",
        "41612", "41613", "41614", "41617", "41618", "41619", "41621", "41622",
        "41703", "41811", "90064", "90065",
    ]
    for cod in codigos_bloco_a:
        assert cod in PLANO_CONTAS_ANALITICO, f"Faltando em PLANO_CONTAS_ANALITICO: {cod}"
        assert cod in CODIGO_PARA_MACRO, f"Faltando em CODIGO_PARA_MACRO: {cod}"
    # Sem match por substring solta
    assert mapear_macro_por_categoria("NF 91040100 - Fornecedor") == "OUTROS_NAO_MAPEADOS"
    assert mapear_macro_por_categoria("Transferência entre Contas") == "TRANSFERENCIAS"
    assert mapear_macro_por_categoria(None) == "NAO_CLASSIFICADO"
    # Todos os codigos do plano analitico mapeados
    faltantes = set(PLANO_CONTAS_ANALITICO.keys()) - set(CODIGO_PARA_MACRO.keys())
    assert not faltantes, f"Codigos sem macro: {sorted(faltantes)}"
    assert "EMPRESTIMOS_FINANCIAMENTOS" in MACROS_NAO_OPERACIONAIS
    assert "RETIRADAS_SOCIOS" in MACROS_NAO_OPERACIONAIS
    assert "IMPOSTOS_SOBRE_LUCRO" in MACROS_ABAIXO_EBITDA


def test_gerar_row_hash_deterministico_e_seq():
    h0 = gerar_row_hash("12/2026", "CONTA_AZUL", "2026-12-10", "41404", "ADM", -100.0, seq=0)
    h1 = gerar_row_hash("12/2026", "CONTA_AZUL", "2026-12-10", "41404", "ADM", -100.0, seq=1)
    h_neg0 = gerar_row_hash("12/2026", "CONTA_AZUL", "2026-12-10", "41404", "ADM", -0.0, seq=0)
    h_pos0 = gerar_row_hash("12/2026", "CONTA_AZUL", "2026-12-10", "41404", "ADM", 0.0, seq=0)
    assert len(h0) == 24
    assert h0 != h1
    assert h_neg0 == h_pos0


def test_totais_operacionais_caixa_separa_nao_op():
    df = pd.DataFrame([
        {"Mês/Ano": "12/2026", "Macro_Categoria": "RECEITA_OPERACIONAL_BRUTA", "Valor (R$)": 1000.0},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "DESPESAS_PESSOAL", "Valor (R$)": -400.0},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "EMPRESTIMOS_FINANCIAMENTOS", "Valor (R$)": 350.0},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "RETIRADAS_SOCIOS", "Valor (R$)": -100.0},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "IMPOSTOS_SOBRE_LUCRO", "Valor (R$)": -50.0},
    ])
    info = totais_operacionais_mes(df, "12/2026")
    assert info["receitas_op"] == 1000.0
    assert info["despesas_op"] == 400.0
    assert info["ebitda_caixa"] == 600.0
    assert info["saldo_op"] == 600.0
    assert info["abaixo_fin_ir"] == -50.0
    assert info["nao_op_entradas"] == 350.0
    assert info["nao_op_saidas"] == 100.0
    assert info["nao_op_liquido"] == 250.0
    assert info["abaixo_ebitda_liquido"] == 200.0
    assert info["saldo_liquido"] == 800.0
    assert info["ir_csll"] == -50.0
    assert grupo_macro("EMPRESTIMOS_FINANCIAMENTOS") == "Não operacional"
    assert grupo_macro("IMPOSTOS_SOBRE_LUCRO") == "Abaixo do EBITDA"
    assert grupo_macro("DESPESAS_PESSOAL") == "Operacional"


def test_cenario_dezembro_2026_ebitda_negativo_vs_emprestimo_positivo():
    """Garante que EBITDA negativo não é mascarado por entrada de empréstimo."""
    df = pd.DataFrame([
        {"Mês/Ano": "12/2026", "Macro_Categoria": "RECEITA_OPERACIONAL_BRUTA", "Valor (R$)": 1081376.47},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "DESPESAS_PESSOAL", "Valor (R$)": -1261655.07},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "DESPESAS_FINANCEIRAS", "Valor (R$)": -38071.64},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "JUROS_ANTECIPACAO", "Valor (R$)": -9736.44},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "RECEITA_APLICACAO_FINANCEIRA", "Valor (R$)": -601.84},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "EMPRESTIMOS_FINANCIAMENTOS", "Valor (R$)": 335331.84},
    ])
    info = totais_operacionais_mes(df, "12/2026")
    assert info["ebitda_caixa"] == -180278.60
    assert info["abaixo_fin_ir"] == -48409.92
    assert info["emprestimos"] == 335331.84
    assert info["abaixo_ebitda_liquido"] == 286921.92
    assert info["saldo_liquido"] == 106643.32


def test_escaping_cifrao_markdown_dashboard_e_forecast():
    raiz = Path(__file__).resolve().parent.parent
    dash_src = (raiz / "dashboard.py").read_text(encoding="utf-8")
    fc_src = (raiz / "ui" / "pages" / "forecast.py").read_text(encoding="utf-8")
    assert r"Flutuações críticas (|Δ%| > 30% e |ΔR\$| > R\$ 2.000)" in dash_src
    assert "_esc_md(" in dash_src
    assert "_esc_md(cap_ant)" in fc_src
    assert "_esc_md(cap_nao_op)" in fc_src


def test_processador_check2_usa_cmv_final_e_semana_data_fim():
    dados = {
        "movimento": pd.DataFrame([
            {"Periodo": "28.12.2026", "Filial": 2, "Secao": "REQUISICAO", "Desconto": 0.0, "Receita": 100.0},
        ]),
        "cmv": pd.DataFrame([
            # CMV bruto (120) > venda (100), mas apos deducao ANA (50) => CMV final = 70 <= 100 => OK
            {"Periodo": "28.12.2026", "Filial": 2, "Secao": "REQUISICAO", "Valor_Compra": 120.0},
        ]),
        "cmv_ana": pd.DataFrame([
            {"Periodo": "28.12.2026", "Filial": 2, "Preco_Real": 10.0, "Preco_Compra": 50.0},
        ]),
    }
    df = reconciliar_anomalias_custo(dados, ano_referencia=2026)
    row = df[df["Filial de Origem"] == 2].iloc[0]
    assert row["CMV Requisicao Final"] == 70.0
    assert row["CHECK2"] == "OK"
    assert int(row["Semana do ano"]) == pd.Timestamp("2026-12-28").isocalendar().week


def test_processar_fluxo_caixa_arredonda_e_remove_menos_zero():
    df_in = pd.DataFrame([
        {"Data_Caixa_Real": "10/12/2026", "Macro_Categoria": "DEVOLUCOES", "Valor (R$)": 1.004},
        {"Data_Caixa_Real": "10/12/2026", "Macro_Categoria": "DEVOLUCOES", "Valor (R$)": -1.004},
        {"Data_Caixa_Real": "11/12/2026", "Macro_Categoria": "RECEITA_OPERACIONAL_BRUTA", "Valor (R$)": 10.126},
    ])
    out = processar_fluxo_caixa_conta_azul(df_in)
    assert out is not None
    dev = float(out.loc[out["Macro_Categoria"] == "DEVOLUCOES", "Valor (R$)"].iloc[0])
    assert dev == 0.0
    assert str(dev) != "-0.0"
    ent = float(out.loc[out["Macro_Categoria"] == "_TOTAL_ENTRADAS", "Valor (R$)"].iloc[0])
    assert ent == 11.13


def test_regex_mes_extrato_valida_01_a_12():
    assert _RE_MES_EXTRATO.search("extrato_financeiro 08-26.xls") is not None
    assert _RE_MES_EXTRATO.search("extrato_financeiro 12-26.xls") is not None
    assert _RE_MES_EXTRATO.search("extrato_financeiro 00-26.xls") is None
    assert _RE_MES_EXTRATO.search("extrato_financeiro 13-26.xls") is None
    assert _RE_MES_EXTRATO.search("extrato_financeiro 99-26.xls") is None


def test_feriados_corpus_christi_sem_warnings():
    assert _data_pascoa(2026) == date(2026, 4, 5)
    assert _data_pascoa(2027) == date(2027, 3, 28)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        fer = feriados_comerciais([2026, 2027])
        assert date(2026, 6, 4) in fer  # Corpus Christi 2026
        assert date(2027, 5, 27) in fer  # Corpus Christi 2027
        assert peso_comercial_dia(date(2026, 6, 4), fer) == 0.0
        assert nome_feriado_comercial(date(2026, 6, 4)) == "Corpus Christi"
        # Carnaval permanece dia util comercial (1.0)
        assert peso_comercial_dia(date(2026, 2, 17), fer) == 1.0
    holiday_warns = [w for w in caught if "holidays" in str(w.filename).lower() or "state" in str(w.message).lower()]
    assert not holiday_warns


def test_sqlite_migration_v4_wal_backup_e_readonly(tmp_path: Path):
    db = tmp_path / "base_teste.db"
    # Cria estado legado v3 com duplicatas em caixa_lancamentos
    raw = sqlite3.connect(db)
    raw.execute("CREATE TABLE _schema_version (version INTEGER NOT NULL, applied_at TEXT NOT NULL DEFAULT (datetime('now')))")
    raw.execute("INSERT INTO _schema_version (version) VALUES (3)")
    raw.execute(
        """CREATE TABLE resultados_consolidados (
            "Data inicial" TEXT NOT NULL, "Data Fim" TEXT NOT NULL, "Qtde Dias Uteis" REAL NOT NULL,
            "Filial de Origem" INTEGER NOT NULL, "Nome da Loja" TEXT
        )"""
    )
    raw.execute(
        'INSERT INTO resultados_consolidados VALUES ("01/12/2026", "26/12/2026", 18.0, 2, "Brasil")'
    )
    raw.execute(
        'INSERT INTO resultados_consolidados VALUES ("01/12/2026", "26/12/2026", 18.0, 2, "Brasil")'
    )
    raw.execute(
        """CREATE TABLE fluxo_caixa_consolidado (
            "Mês/Ano" TEXT NOT NULL, "Macro_Categoria" TEXT NOT NULL, "Valor (R$)" REAL NOT NULL DEFAULT 0
        )"""
    )
    raw.execute(
        """CREATE TABLE caixa_lancamentos (
            id INTEGER PRIMARY KEY AUTOINCREMENT, mes_ano TEXT NOT NULL, data_pagamento TEXT,
            codigo_conta TEXT, conta_analitica TEXT, centro_custo TEXT, valor REAL NOT NULL DEFAULT 0,
            origem TEXT NOT NULL, flags TEXT, row_hash TEXT, descricao TEXT
        )"""
    )
    raw.execute(
        'INSERT INTO caixa_lancamentos (mes_ano, valor, origem, row_hash) VALUES ("12/2026", -10.0, "CA", "abc123")'
    )
    raw.commit()
    raw.close()

    garantir_schema(db)
    ok, msg = verificar_integridade(db)
    assert ok and msg == "ok"
    assert SCHEMA_VERSION >= 4

    conn_ro = conectar_sqlite(db, readonly=True)
    try:
        cnt = conn_ro.execute("SELECT COUNT(*) FROM resultados_consolidados").fetchone()[0]
        assert cnt == 1
        versao = conn_ro.execute("SELECT MAX(version) FROM _schema_version").fetchone()[0]
        assert versao == SCHEMA_VERSION
        with pytest.raises(sqlite3.OperationalError):
            conn_ro.execute('INSERT INTO _schema_version (version) VALUES (99)')
    finally:
        conn_ro.close()

    # Backup com rotacao (N=2)
    bkp_dir = tmp_path / "bkps"
    for _ in range(4):
        p = backup_sqlite(db, destino_dir=bkp_dir, prefixo="t", manter_ultimos=2)
        assert p is not None and p.exists()
    assert len(list(bkp_dir.glob("*.db"))) == 2

    # Allowlist de tabelas em _upsert_por_mes_ano
    with pytest.raises(ValueError):
        _upsert_por_mes_ano("resultados_consolidados", pd.DataFrame(), ["mes_ano"])


def test_leituras_nao_criam_banco_inexistente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import src.database as db_mod
    monkeypatch.setitem(db_mod.PATHS, "PROCESSED", str(tmp_path / "vazio"))
    assert carregar_lancamentos_caixa().empty
    assert listar_meses_caixa() == []
    assert not (tmp_path / "vazio" / "base_fechamentos.db").exists()
