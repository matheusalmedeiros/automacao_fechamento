"""Testes unitários do Patch Final de Blindagem (Red Team — Bloco A: ADV-04, 07, 08, 09, 10, 11, 12)."""
from __future__ import annotations

import io
import sqlite3
import sys
import threading
import types
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

import dashboard
from src.database import (
    ProtecaoApiError,
    carregar_lancamentos_caixa,
    salvar_lancamentos_caixa,
)
from src.report_executivo import (
    gerar_excel_fechamento_bytes,
    montar_corpo_email_executivo,
)
from src.schema import garantir_schema, obter_caminho_db


@pytest.fixture
def db_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    processed = tmp_path / "processed"
    processed.mkdir()
    monkeypatch.setitem(
        __import__("src.config", fromlist=["PATHS"]).PATHS,
        "PROCESSED",
        str(processed),
    )
    caminho = obter_caminho_db(str(processed))
    garantir_schema(caminho)
    return caminho


# --- [ADV-04] Passos A-C: chaves por mês, pré-preenchimento e validação MM/AAAA ---

def test_adv04_chaves_por_mes_defaults_e_validacao_passos_ac():
    assert dashboard.validar_mes_ano_fpna("01/2026") is True
    assert dashboard.validar_mes_ano_fpna("12/2027") is True
    for invalido in ("", "13/2026", "00/2026", "1/2026", "2026-12", "12/26", "ab/2026"):
        assert dashboard.validar_mes_ano_fpna(invalido) is False

    # Chaves isoladas por mês evitam contaminação ao trocar o selectbox
    k_out = dashboard.chaves_widgets_passos_ac("10/2026")
    k_nov = dashboard.chaves_widgets_passos_ac("11/2026")
    assert set(k_out.values()).isdisjoint(set(k_nov.values()))
    assert k_out["saldo_inicial_receber"] == "fpna_saldo_ini_10/2026"
    assert k_nov["valor_nf_mes"] == "fpna_nf_11/2026"
    assert k_nov["saldo_final_real"] == "fpna_saldo_fim_11/2026"

    # Pré-preenchimento a partir de df_conc sem zerar campos existentes
    df_conc = pd.DataFrame([{
        "mes_ano": "10/2026",
        "saldo_inicial_receber": 12500.50,
        "valor_nf_mes": 98000.00,
        "saldo_final_real": 15300.25,
    }])
    defs = dashboard.defaults_passos_ac_mes(df_conc)
    assert defs == {
        "saldo_inicial_receber": 12500.50,
        "valor_nf_mes": 98000.00,
        "saldo_final_real": 15300.25,
    }
    assert dashboard.defaults_passos_ac_mes(pd.DataFrame()) == {
        "saldo_inicial_receber": 0.0,
        "valor_nf_mes": 0.0,
        "saldo_final_real": 0.0,
    }

    # Bloqueia salvar quando mes_ano diverge de mes_exibir ou tem formato inválido
    ok, msg = dashboard.pode_salvar_passos_ac("11/2026", "11/2026")
    assert ok is True and msg == ""
    ok_div, msg_div = dashboard.pode_salvar_passos_ac("12/2026", "11/2026")
    assert ok_div is False and "diverge" in msg_div.lower()
    ok_inv, msg_inv = dashboard.pode_salvar_passos_ac("99/2026", "99/2026")
    assert ok_inv is False and "inválido" in msg_inv.lower()


# --- [ADV-07] Proteção CONTA_AZUL_API fail-closed e transacional (anti-TOCTOU) ---

def test_adv07_protecao_api_fail_closed_e_transacional(db_tmp: Path, monkeypatch: pytest.MonkeyPatch):
    df_api = pd.DataFrame([{
        "mes_ano": "11/2026",
        "data_pagamento": "2026-11-15",
        "codigo_conta": "10401",
        "conta_analitica": "10401 - Recebimento",
        "centro_custo": "",
        "valor": 5000.0,
        "origem": "CONTA_AZUL_API",
        "flags": None,
        "row_hash": "hash_api_1",
        "descricao": "Receita API",
    }])
    assert salvar_lancamentos_caixa(df_api) is True

    # Atualização vinda da própria API continua permitida
    df_api2 = df_api.copy()
    df_api2["valor"] = 5100.0
    assert salvar_lancamentos_caixa(df_api2) is True

    # Gravação legada (.xls) sem confirmação deve falhar dentro do BEGIN IMMEDIATE preservando API
    df_legado = pd.DataFrame([{
        "mes_ano": "11/2026",
        "data_pagamento": "2026-11-15",
        "codigo_conta": "10401",
        "conta_analitica": "10401 - Recebimento",
        "centro_custo": "",
        "valor": 1.0,
        "origem": "CONTA_AZUL",
        "flags": None,
        "row_hash": "hash_legado_1",
        "descricao": "Extrato XLS antigo",
    }])
    with pytest.raises(ProtecaoApiError, match="11/2026"):
        salvar_lancamentos_caixa(df_legado)

    # Registros da API permanecem intactos (rollback confirmado)
    salvo = carregar_lancamentos_caixa("11/2026", raise_on_error=True)
    assert len(salvo) == 1
    assert salvo.iloc[0]["origem"] == "CONTA_AZUL_API"
    assert float(salvo.iloc[0]["valor"]) == 5100.0

    # Com confirmação explícita, sobrescrita é permitida
    assert salvar_lancamentos_caixa(df_legado, permitir_sobrescrever_api=True) is True
    salvo_pos = carregar_lancamentos_caixa("11/2026", raise_on_error=True)
    assert salvo_pos.iloc[0]["origem"] == "CONTA_AZUL"

    # Fail-closed na consulta: raise_on_error=True propaga falha transitória
    import src.database as db_mod

    def _boom(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(db_mod.pd, "read_sql", _boom)
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        carregar_lancamentos_caixa(raise_on_error=True)


# --- [ADV-08] Hot-reload com lock global persistente e guarda de estabilidade mtime ---

def test_adv08_hot_reload_lock_global_e_estabilidade_mtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / "src").mkdir()
    arq = tmp_path / "src" / "dummy_mod.py"
    arq.write_text("X = 1\n", encoding="utf-8")

    fake_runtime = types.SimpleNamespace(exists=lambda: True)
    monkeypatch.setattr(dashboard.st, "runtime", fake_runtime)
    monkeypatch.delattr(sys, "_ef_code_sig", raising=False)

    # Preserva snapshot real de sys.modules (src/ui) para não contaminar outros testes da suíte
    orig_mods = {
        k: v
        for k, v in sys.modules.items()
        if k in ("src", "ui") or k.startswith("src.") or k.startswith("ui.")
    }
    try:
        sys.modules["src.dummy_mod"] = types.ModuleType("src.dummy_mod")

        # Lock global persiste em sys
        lock1 = dashboard._obter_lock_hot_reload()
        lock2 = dashboard._obter_lock_hot_reload()
        assert lock1 is lock2
        assert isinstance(lock1, type(threading.Lock()))

        # Primeira chamada registra assinatura inicial
        dashboard._sincronizar_modulos_pos_deploy(base_dir=tmp_path, estabilidade_seg=2.0)
        assert hasattr(sys, "_ef_code_sig")

        # Simula alteração de arquivo recém-gravado (<2s): não deve invalidar sys.modules
        sys.modules["src.dummy_mod"] = types.ModuleType("src.dummy_mod")
        arq.write_text("X = 2222\n", encoding="utf-8")
        mtime_ns = arq.stat().st_mtime_ns
        assert dashboard._sincronizar_modulos_pos_deploy(
            base_dir=tmp_path,
            estabilidade_seg=2.0,
            now_ns=mtime_ns + 500_000_000,  # 0.5s depois (< 2s)
        ) is False
        assert "src.dummy_mod" in sys.modules

        # Após 2.5s estável: invalida com segurança e registra nova assinatura
        assert dashboard._sincronizar_modulos_pos_deploy(
            base_dir=tmp_path,
            estabilidade_seg=2.0,
            now_ns=mtime_ns + 2_500_000_000,  # 2.5s depois (>= 2s)
        ) is True
        assert "src.dummy_mod" not in sys.modules

        # Segunda chamada com mesma assinatura não faz nada
        assert dashboard._sincronizar_modulos_pos_deploy(
            base_dir=tmp_path,
            estabilidade_seg=2.0,
            now_ns=mtime_ns + 5_000_000_000,
        ) is False
    finally:
        sys.modules.pop("src.dummy_mod", None)
        sys.modules.update(orig_mods)


# --- [ADV-10] Cache SQLite: max_entries=4 e sem cachear exceções transitórias ---

def test_adv10_cache_sqlite_propaga_erro_transitorio_e_limita_entradas(
    db_tmp: Path, monkeypatch: pytest.MonkeyPatch
):
    conn = sqlite3.connect(db_tmp)
    try:
        conn.execute(
            'INSERT INTO fluxo_caixa_consolidado ("Mês/Ano", "Macro_Categoria", "Valor (R$)") '
            "VALUES ('12/2026', 'RECEITA_OPERACIONAL_BRUTA', 12345.0)"
        )
        conn.commit()
    finally:
        conn.close()

    monkeypatch.setattr(dashboard, "DB_PATH", db_tmp)
    dashboard._carregar_dados_caixa_cached.clear()
    dashboard._carregar_dados_cached.clear()

    # Confirma max_entries=4 configurado no código-fonte dos decoradores
    dash_src = Path(dashboard.__file__).read_text(encoding="utf-8")
    assert dash_src.count("@st.cache_data(show_spinner=False, max_entries=4)") >= 2

    # Simula erro transitório na primeira leitura: deve propagar e NÃO cachear DataFrame vazio
    chamadas = {"n": 0}
    orig_read_sql = dashboard.pd.read_sql

    def _flaky_read_sql(*args, **kwargs):
        chamadas["n"] += 1
        if chamadas["n"] == 1:
            raise sqlite3.OperationalError("database is locked")
        return orig_read_sql(*args, **kwargs)

    monkeypatch.setattr(dashboard.pd, "read_sql", _flaky_read_sql)

    with pytest.raises(sqlite3.OperationalError, match="locked"):
        dashboard.carregar_dados_caixa()

    # Segunda leitura (com a mesma cache_key!) recupera os dados reais
    df_ok = dashboard.carregar_dados_caixa()
    assert len(df_ok) == 1
    assert float(df_ok.iloc[0]["Valor (R$)"]) == 12345.0


# --- [ADV-09] Merge por Filial de Origem (evita produto cartesiano e preserva nome novo) ---

def test_adv09_merge_por_filial_sem_duplicacao_e_com_renomeacao():
    df_at = pd.DataFrame([
        {
            "Data inicial": "01/12/2026",
            "Data Fim": "31/12/2026",
            "Qtde Dias Uteis": 21.0,
            "Filial de Origem": 1,
            "Nome da Loja": "CENTRO",
            "Venda Total": 100.0,
            "Margem Bruta Total": 40.0,
            "Markup Total": 2.0,
            "CMV Revenda": 0.0,
            "CMV Requisição": 60.0,
            "Deducao CMV ANA": 0.0,
            "CMV Requisicao Final": 60.0,
            "CHECK1": "OK",
            "CHECK2": "OK",
        },
        {
            "Data inicial": "01/12/2026",
            "Data Fim": "31/12/2026",
            "Qtde Dias Uteis": 21.0,
            "Filial de Origem": 7,
            "Nome da Loja": "CENTRO",
            "Venda Total": 50.0,
            "Margem Bruta Total": 20.0,
            "Markup Total": 2.0,
            "CMV Revenda": 0.0,
            "CMV Requisição": 30.0,
            "Deducao CMV ANA": 0.0,
            "CMV Requisicao Final": 30.0,
            "CHECK1": "OK",
            "CHECK2": "OK",
        },
        {
            "Data inicial": "01/12/2026",
            "Data Fim": "31/12/2026",
            "Qtde Dias Uteis": 21.0,
            "Filial de Origem": 9,
            "Nome da Loja": "Savassi Nova",
            "Venda Total": 200.0,
            "Margem Bruta Total": 100.0,
            "Markup Total": 3.0,
            "CMV Revenda": 0.0,
            "CMV Requisição": 100.0,
            "Deducao CMV ANA": 0.0,
            "CMV Requisicao Final": 100.0,
            "CHECK1": "OK",
            "CHECK2": "OK",
        },
    ])
    df_ant = pd.DataFrame([
        {"Data inicial": "01/11/2026", "Data Fim": "30/11/2026", "Qtde Dias Uteis": 20.0, "Filial de Origem": 1, "Nome da Loja": "CENTRO", "Venda Total": 90.0, "Margem Bruta Total": 30.0, "Markup Total": 1.8},
        {"Data inicial": "01/11/2026", "Data Fim": "30/11/2026", "Qtde Dias Uteis": 20.0, "Filial de Origem": 7, "Nome da Loja": "CENTRO", "Venda Total": 45.0, "Margem Bruta Total": 15.0, "Markup Total": 1.8},
        {"Data inicial": "01/11/2026", "Data Fim": "30/11/2026", "Qtde Dias Uteis": 20.0, "Filial de Origem": 9, "Nome da Loja": "Savassi Antiga", "Venda Total": 180.0, "Margem Bruta Total": 80.0, "Markup Total": 2.5},
    ])

    raw = gerar_excel_fechamento_bytes(
        df_at, df_ant, loja_selecionada="Toda a Rede", periodo_selecionado="31/12/2026", periodo_anterior="30/11/2026"
    )
    wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=False)
    try:
        ws_c = wb["Comparativo vs Anterior"]
        # Apenas 3 linhas de dados (linhas 5, 6, 7), e NÃO 5 linhas por produto cartesiano/renomeação
        nomes = [ws_c.cell(row=r, column=1).value for r in (5, 6, 7)]
        assert sorted(nomes) == ["CENTRO", "CENTRO", "Savassi Nova"]
        assert "Savassi Antiga" not in nomes
        assert sum(float(ws_c.cell(row=r, column=3).value) for r in (5, 6, 7)) == 350.0
        assert sum(float(ws_c.cell(row=r, column=4).value) for r in (5, 6, 7)) == 315.0
        # [ADV-11] Linhas de total na 8 e 9 usam IF(H<=0,"",...)
        assert ws_c.cell(row=8, column=1).value == "TOTAL COMERCIAL"
        assert ws_c.cell(row=8, column=10).value == '=IF(H8<=0,"",(G8-H8)/H8)'
        assert ws_c.cell(row=9, column=1).value == "TOTAL GERAL"
        assert ws_c.cell(row=9, column=10).value == '=IF(H9<=0,"",(G9-H9)/H9)'
    finally:
        wb.close()

    # HTML também preserva total exato (R$ 350 e R$ 315) e nome novo
    html_out = montar_corpo_email_executivo(
        df_at, df_ant, "31/12/2026", "30/11/2026", "Toda a Rede", df_caixa=pd.DataFrame()
    )
    assert "Savassi Nova" in html_out
    assert "Savassi Antiga" not in html_out
    assert "R$ 350" in html_out
    assert "R$ 315" in html_out


# --- [ADV-12] Aviso de mês parcial e falha visível no bloco EBITDA Caixa ---

def test_adv12_bloco_caixa_parcial_fechado_e_erro_visivel(tmp_path: Path):
    df_caixa = pd.DataFrame([
        {"Mês/Ano": "12/2026", "Macro_Categoria": "RECEITA_OPERACIONAL_BRUTA", "Valor (R$)": 100000.0},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "DESPESAS_PESSOAL", "Valor (R$)": -150000.0},
        {"Mês/Ano": "12/2026", "Macro_Categoria": "EMPRESTIMOS_FINANCIAMENTOS", "Valor (R$)": 80000.0},
    ])
    df_parcial = pd.DataFrame([{
        "Data inicial": "01/12/2026",
        "Data Fim": "15/12/2026",
        "Qtde Dias Uteis": 11.0,
        "Filial de Origem": 2,
        "Nome da Loja": "Brasil",
        "Venda Total": 50000.0,
        "CMV Revenda": 1000.0,
        "CMV Requisição": 4000.0,
        "Deducao CMV ANA": 0.0,
        "CMV Requisicao Final": 4000.0,
        "Margem Bruta Total": 45000.0,
        "CHECK1": "OK",
        "CHECK2": "OK",
    }])
    html_parcial = montar_corpo_email_executivo(
        df_parcial, None, "15/12/2026", "", "Toda a Rede", df_caixa=df_caixa
    )
    assert "parciais at&#233; 15/12" in html_parcial
    assert "m&#234;s em andamento" in html_parcial
    assert "EBITDA Caixa Negativo Mascarado" in html_parcial

    # Mês fechado (31/12/2026) não exibe rótulo de parcial
    df_fechado = df_parcial.copy()
    df_fechado["Data Fim"] = "31/12/2026"
    html_fechado = montar_corpo_email_executivo(
        df_fechado, None, "31/12/2026", "", "Toda a Rede", df_caixa=df_caixa
    )
    assert "parciais at&#233;" not in html_fechado
    assert "EBITDA Caixa Negativo Mascarado" in html_fechado

    # Falha inesperada de leitura no SQLite renderiza nota discreta visível
    db_corrompido = tmp_path / "corrompido.db"
    db_corrompido.write_bytes(b"NOT_A_VALID_SQLITE_FILE")
    html_erro = montar_corpo_email_executivo(
        df_fechado, None, "31/12/2026", "", "Toda a Rede", df_caixa=None, db_path=db_corrompido
    )
    assert "Bloco de caixa indispon&#237;vel nesta gera&#231;&#227;o" in html_erro
