"""Testes unitarios do Passo 4 — migration v4 lossless, WAL concorrente, fiscal, hub_prefs e escaping HTML."""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import plotly.graph_objects as go
import pytest

from src import conciliacao_fiscal as cf
from src import relatorio_conciliacao_fiscal as rcf
from src.schema import (
    DDL_CAIXA_AUDITORIAS,
    DDL_CAIXA_CONCILIACAO,
    DDL_CAIXA_LANCAMENTOS,
    DDL_FLUXO_CAIXA,
    DDL_RESULTADOS,
    DDL_SCHEMA_VERSION,
    SCHEMA_VERSION,
    conectar_sqlite,
    garantir_schema,
    verificar_integridade,
)
from ui import hub_prefs


def _criar_db_v3_com_duplicatas(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cur.execute(DDL_SCHEMA_VERSION)
        cur.execute(DDL_RESULTADOS)
        cur.execute(DDL_FLUXO_CAIXA)
        cur.execute(DDL_CAIXA_LANCAMENTOS)
        cur.execute(DDL_CAIXA_AUDITORIAS)
        cur.execute(DDL_CAIXA_CONCILIACAO)
        # 3 linhas identicas com mesmo row_hash MD5 legado (simula as 164 duplicatas reais)
        cur.executemany(
            """
            INSERT INTO caixa_lancamentos
            (mes_ano, data_pagamento, codigo_conta, conta_analitica, centro_custo, valor, origem, flags, row_hash, descricao)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("12/2026", "2026-12-05", "41401", "Desp", "CC1", -100.0, "CA", "", "LEGACY_DUP", "Pag A"),
                ("12/2026", "2026-12-05", "41401", "Desp", "CC1", -100.0, "CA", "", "LEGACY_DUP", "Pag B"),
                ("12/2026", "2026-12-05", "41401", "Desp", "CC1", -100.0, "CA", "", "LEGACY_DUP", "Pag C"),
                ("12/2026", "2026-12-06", "41402", "Desp2", "CC1", -50.0, "CA", "", "LEGACY_UNIQ", "Pag D"),
            ],
        )
        cur.execute("INSERT INTO _schema_version (version) VALUES (3)")
        conn.commit()
    finally:
        conn.close()


def test_migration_v3_para_v4_lossless_backfill(tmp_path: Path):
    db_path = tmp_path / "base_teste.db"
    _criar_db_v3_com_duplicatas(db_path)

    garantir_schema(db_path)

    ok, msg = verificar_integridade(db_path)
    assert ok is True, msg

    conn = conectar_sqlite(db_path, readonly=True)
    try:
        cur = conn.cursor()
        assert cur.execute("SELECT MAX(version) FROM _schema_version").fetchone()[0] == SCHEMA_VERSION
        assert SCHEMA_VERSION >= 4
        assert cur.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"

        total_linhas = cur.execute("SELECT COUNT(*) FROM caixa_lancamentos").fetchone()[0]
        assert total_linhas == 4  # zero perda de linhas!

        soma_valores = cur.execute("SELECT ROUND(SUM(valor), 2) FROM caixa_lancamentos").fetchone()[0]
        assert soma_valores == -350.0

        dups = cur.execute(
            """
            SELECT COUNT(*) FROM (
                SELECT mes_ano, row_hash, COUNT(*) c
                FROM caixa_lancamentos
                GROUP BY mes_ano, row_hash
                HAVING c > 1
            )
            """
        ).fetchone()[0]
        assert dups == 0

        idx = cur.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='ux_caixa_lanc_mes_hash'"
        ).fetchone()
        assert idx is not None

        # Todas as 4 linhas agora possuem SHA-256 (24 hex chars, padrao gerar_row_hash) distintos
        hashes = [r[0] for r in cur.execute("SELECT row_hash FROM caixa_lancamentos").fetchall()]
        assert len(set(hashes)) == 4
        assert all(len(h) == 24 for h in hashes)
    finally:
        conn.close()


def test_wal_leitor_e_escritor_concorrentes(tmp_path: Path):
    db_path = tmp_path / "wal_conc.db"
    garantir_schema(db_path)

    erros: list[Exception] = []
    stop_evt = threading.Event()

    def escritor():
        try:
            conn = conectar_sqlite(db_path, readonly=False)
            try:
                for i in range(40):
                    conn.execute(
                        """
                        INSERT INTO caixa_lancamentos (mes_ano, data_pagamento, codigo_conta, valor, origem, row_hash)
                        VALUES ('12/2026', '2026-12-10', '41401', ?, 'TEST', ?)
                        """,
                        (-1.0 * (i + 1), f"hash_{i:04d}"),
                    )
                    conn.commit()
                    time.sleep(0.002)
            finally:
                conn.close()
        except Exception as exc:
            erros.append(exc)
        finally:
            stop_evt.set()

    def leitor():
        try:
            while not stop_evt.is_set():
                conn = conectar_sqlite(db_path, readonly=True)
                try:
                    conn.execute("SELECT COUNT(*) FROM caixa_lancamentos").fetchone()
                finally:
                    conn.close()
                time.sleep(0.001)
        except Exception as exc:
            erros.append(exc)

    t_w = threading.Thread(target=escritor)
    t_r = threading.Thread(target=leitor)
    t_w.start()
    t_r.start()
    t_w.join(timeout=10)
    t_r.join(timeout=10)

    assert not erros, f"Erros de concorrencia WAL: {erros}"
    conn = conectar_sqlite(db_path, readonly=True)
    try:
        assert conn.execute("SELECT COUNT(*) FROM caixa_lancamentos").fetchone()[0] == 40
    finally:
        conn.close()


def test_conciliacao_fiscal_qive_vazio_e_numero_na(tmp_path: Path):
    qive_vazio = pd.DataFrame(
        columns=[
            "Chave de acesso",
            "Número",
            "Série",
            "Nome/Razão Social Emitente",
            "CNPJ Emitente",
            "Nome/Razão Social Destinatário",
            "CNPJ Destinatário",
            "Emissão",
            "Valor",
            "Status",
            "Manifestação",
            "Data Manifestação",
            "Etiquetas",
            "CFOP",
        ]
    )
    ca_bruto = pd.DataFrame(
        [
            {
                "Data movimento": "10/12/2026",
                "Identificador do fornecedor/cliente": "12.345.678/0001-99",
                "Nome do fornecedor/cliente": "Fornecedor Teste",
                "Descrição": "=CMD('calc') NF 123",
                "Tipo": "Despesa",
                "Valor (R$)": -250.0,
            }
        ]
    )
    res = cf.executar_conciliacao_fiscal(
        qive_vazio,
        ca_bruto,
        mes_referencia="2026-12",
        data_referencia=pd.Timestamp("2026-12-28"),
    )
    assert pd.isna(res.metadados["qive_inicio"])

    # Testa _duplicidades com numero=pd.NA sem lancar TypeError
    qive_na = pd.DataFrame(
        [
            {
                "Chave de acesso": "35261200000000000000550010000000011000000010",
                "Número": pd.NA,
                "Série": 1,
                "Nome/Razão Social Emitente": "Emitente NA",
                "CNPJ Emitente": "12.345.678/0001-99",
                "Nome/Razão Social Destinatário": "Farmacia Eficacia",
                "CNPJ Destinatário": "64.397.490/0001-94",
                "Emissão": pd.NaT,
                "Valor": 100.0,
                "Status": "Autorizada",
                "Manifestação": "",
                "Data Manifestação": pd.NaT,
                "Etiquetas": "",
                "CFOP": "1102",
            }
        ]
    )
    res_na = cf.executar_conciliacao_fiscal(
        qive_na,
        ca_bruto,
        mes_referencia="2026-12",
        data_referencia=pd.Timestamp("2026-12-28"),
    )
    assert len(res_na.nfs) == 1

    out_xlsx = tmp_path / "conc_fiscal_vazio.xlsx"
    rcf.gerar_relatorio_excel(res, out_xlsx, arquivos_origem=("qive.xlsx", "ca.xlsx"))
    assert out_xlsx.exists() and out_xlsx.stat().st_size > 0


@pytest.mark.parametrize(
    "entrada,esperado",
    [
        ("=SUM(A1:A2)", "'=SUM(A1:A2)"),
        ("+1+1", "'+1+1"),
        ("-cmd|'/C calc'!A0", "'-cmd|'/C calc'!A0"),
        ("@evil", "'@evil"),
        ("\ttab", "'\ttab"),
        ("\rcr", "'\rcr"),
        ("Texto seguro", "Texto seguro"),
    ],
)
def test_relatorio_fiscal_sanitizacao_excel_formula_injection(entrada: str, esperado: str):
    assert rcf._valor_celula(entrada) == esperado


def test_relatorio_fiscal_tipos_numericos_e_nat():
    assert rcf._valor_celula(-123.45) == -123.45
    assert rcf._valor_celula(42) == 42
    assert rcf._fmt_dt_meta(pd.NaT) == "—"
    assert rcf._fmt_dt_meta(None) == "—"
    assert rcf._fmt_dt_meta(pd.Timestamp("2026-12-28")) == "28/12/2026"


def test_hub_prefs_save_layout_atomico(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    target = tmp_path / "hub_layout.json"
    monkeypatch.setattr(hub_prefs, "LAYOUT_PATH", target)

    assert hub_prefs.save_layout(["venda_total"], ["trend_venda"]) is True
    assert target.exists()
    leftovers = list(tmp_path.glob(".hub_layout.*.tmp"))
    assert leftovers == []
    assert hub_prefs.load_layout() == {
        "pinned_kpis": ["venda_total"],
        "pinned_widgets": ["trend_venda"],
    }


def test_dashboard_montar_graficos_bi_email_escapa_html():
    import dashboard

    fig_maliciosa = go.Figure()
    fig_maliciosa.update_layout(title="<script>alert('xss')</script> Vendas")
    df_dummy = pd.DataFrame({"Nome da Loja": ["Matriz"], "Venda Total": [100.0]})

    with (
        patch.object(dashboard, "construir_graficos_tela", return_value={"fig1": fig_maliciosa}),
        patch.object(dashboard, "_fig_para_png", return_value=b"\x89PNG"),
    ):
        html_bloco, imgs, n_ok = dashboard._montar_graficos_bi_email(
            df_dummy, df_dummy, df_dummy, "2026-12", "2026-11", "Toda a Rede"
        )

    assert n_ok == 1
    assert len(imgs) == 1
    assert "<script>" not in html_bloco
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in html_bloco


def test_dashboard_sincronizar_modulos_pos_deploy(monkeypatch: pytest.MonkeyPatch):
    import sys
    import types
    import dashboard

    had_sig = hasattr(sys, "_ef_code_sig")
    old_sig = getattr(sys, "_ef_code_sig", None)
    saved_modules = {
        k: v for k, v in sys.modules.items()
        if k in ("src", "ui") or k.startswith("src.") or k.startswith("ui.")
    }
    try:
        # Fora do runtime Streamlit: nao mexe em sys.modules
        monkeypatch.setattr(dashboard.st.runtime, "exists", lambda: False)
        fake_mod = types.ModuleType("src._fake_stale_mod")
        monkeypatch.setitem(sys.modules, "src._fake_stale_mod", fake_mod)
        assert dashboard._sincronizar_modulos_pos_deploy() is False
        assert "src._fake_stale_mod" in sys.modules

        # Dentro do runtime Streamlit: limpa uma vez na mudanca de assinatura, depois no-op
        monkeypatch.setattr(dashboard.st.runtime, "exists", lambda: True)
        if hasattr(sys, "_ef_code_sig"):
            delattr(sys, "_ef_code_sig")
        assert dashboard._sincronizar_modulos_pos_deploy() is True
        assert "src._fake_stale_mod" not in sys.modules
        assert dashboard._sincronizar_modulos_pos_deploy() is False
    finally:
        for k in list(sys.modules):
            if k in ("src", "ui") or k.startswith("src.") or k.startswith("ui."):
                del sys.modules[k]
        sys.modules.update(saved_modules)
        if had_sig:
            sys._ef_code_sig = old_sig  # type: ignore[attr-defined]
        elif hasattr(sys, "_ef_code_sig"):
            delattr(sys, "_ef_code_sig")


def test_sidebar_confirmacao_smtp_limpa_apos_envio_e_css_quebra(monkeypatch: pytest.MonkeyPatch):
    from contextlib import nullcontext
    from ui import filters_panel

    fake_state: dict[str, object] = {
        filters_panel.KEY_EMAIL_CONFIRM: True,
        filters_panel.KEY_EMAIL_CTX: ("Toda a Rede", "26/12/2026", "26/11/2026"),
    }
    chamadas_envio: list[dict[str, object]] = []
    avisos: list[str] = []
    sucessos: list[str] = []
    erros: list[str] = []
    reruns = {"count": 0}
    cliques = {"ef_email_confirm_yes": True}

    class _RerunSignal(Exception):
        pass

    def fake_button(_label, key=None, **_kwargs):
        return bool(cliques.get(key, False))

    def fake_rerun():
        reruns["count"] += 1
        raise _RerunSignal()

    monkeypatch.setattr(filters_panel.st, "session_state", fake_state)
    monkeypatch.setattr(filters_panel.st, "markdown", lambda *a, **k: None)
    monkeypatch.setattr(filters_panel.st, "caption", lambda *a, **k: None)
    monkeypatch.setattr(filters_panel.st, "button", fake_button)
    monkeypatch.setattr(filters_panel.st, "columns", lambda n, **_k: [nullcontext() for _ in range(n)])
    monkeypatch.setattr(filters_panel.st, "spinner", lambda *a, **k: nullcontext())
    monkeypatch.setattr(filters_panel.st, "warning", lambda m: avisos.append(str(m)))
    monkeypatch.setattr(filters_panel.st, "success", lambda m: sucessos.append(str(m)))
    monkeypatch.setattr(filters_panel.st, "error", lambda m: erros.append(str(m)))
    monkeypatch.setattr(filters_panel.st, "rerun", fake_rerun)

    df_dummy = pd.DataFrame(
        {
            "Nome da Loja": ["Brasil"],
            "Qtde Dias Uteis": [17.8],
            "Venda Total": [100.0],
            "CMV Requisicao Final": [20.0],
            "CMV Revenda": [5.0],
        }
    )
    filtros = {
        "df_atual": df_dummy,
        "df_ant": df_dummy,
        "loja_selecionada": "Toda a Rede",
        "periodo_selecionado": "26/12/2026",
        "periodo_anterior": "26/11/2026",
        "df_historico": df_dummy,
    }

    def fake_enviar(*args, **kwargs):
        chamadas_envio.append({"args": args, "kwargs": kwargs})
        return True, "Report enviado!"

    with pytest.raises(_RerunSignal):
        filters_panel.render_sidebar_resumo(
            filtros,
            lambda v, precision=2: f"{v:.{precision}f}",
            fake_enviar,
            destino_preview="matheus@farmaciaeficacia.com.br",
        )

    assert len(chamadas_envio) == 1
    assert chamadas_envio[0]["kwargs"]["confirmado"] is True
    assert fake_state[filters_panel.KEY_EMAIL_CONFIRM] is False
    assert fake_state[filters_panel.KEY_EMAIL_FEEDBACK] == ("success", "Report enviado!")
    assert reruns["count"] == 1

    # No rerun seguinte: bloco de confirmacao desaparece e feedback e exibido e consumido
    cliques.clear()
    avisos.clear()
    filters_panel.render_sidebar_resumo(
        filtros,
        lambda v, precision=2: f"{v:.{precision}f}",
        fake_enviar,
        destino_preview="matheus@farmaciaeficacia.com.br",
    )
    assert avisos == []
    assert sucessos == ["Report enviado!"]
    assert erros == []
    assert filters_panel.KEY_EMAIL_FEEDBACK not in fake_state

    # Confirma regra CSS de quebra segura na sidebar
    theme_src = (Path(__file__).resolve().parents[1] / "ui" / "theme.py").read_text(encoding="utf-8")
    assert '[data-testid="stSidebar"] [data-testid="stAlert"] code' in theme_src
    assert "overflow-wrap: anywhere" in theme_src
    assert "word-break: break-word" in theme_src
