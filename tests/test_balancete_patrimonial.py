"""Testes offline do backend de ingestão, auditoria e camada analítica do Balancete Patrimonial."""

from __future__ import annotations

import ast
import builtins
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from src.balancete_patrimonial import (
    calcular_indicadores_patrimoniais,
    carregar_contas_balancete,
    carregar_resumo_balancete,
    carregar_serie_patrimonial,
    detectar_lacunas_competencias,
    garantir_schema_balancete,
    parsear_texto_balancete,
    sanity_check_balancete_vs_dre,
    sincronizar_balancetes,
)
from src.database import garantir_tabelas_balancete
from src.schema import SCHEMA_VERSION, garantir_schema

RAIZ = Path(__file__).resolve().parent.parent


class _FakePage:
    def __init__(self, text: str) -> None:
        self._text = text

    def extract_text(self) -> str:
        return self._text


class _FakeReader:
    """Mock determinístico de pypdf.PdfReader lendo texto a partir do conteúdo do arquivo."""

    def __init__(self, path: str) -> None:
        txt = Path(path).read_text(encoding="utf-8")
        self.pages = [_FakePage(p) for p in txt.split("\f")]


def _texto_layout_a_aberto() -> str:
    return "\n".join(
        [
            "60000 1 ATIVO 1.000,00 D 500,00 200,00 1.300,00 D",
            "60001 1.01 ATIVO CIRCULANTE 800,00 D 500,00 200,00 1.100,00 D",
            "60002 1.01.01 CAIXA 100,00 D 50,00 20,00 130,00 D",
            "10101 1.01.01.001 Caixa Geral 100,00 D 50,00 20,00 130,00 D",
            "90021 1.01.02 BANCOS 200,00 D 150,00 100,00 250,00 D",
            "00024 1.01.03 CONTAS A RECEBER 100,00 D 300,00 80,00 320,00 D",
            "00135 1.01.04 ESTOQUE 400,00 D 0,00 0,00 400,00 D",
            "90166 1.02 ATIVO NÃO CIRCULANTE",
            "LÍQUIDO",
            "200,00 D 0,00 0,00 200,00 D",
            "90200 1.02.02 IMOBILIZADO 300,00 D 0,00 0,00 300,00 D",
            "90201 1.02.02.099 Depreciação Acumulada",
            "100,00 C 0,00 0,00 100,00 C",
            "70000 2 PASSIVO 600,00 C 100,00 300,00 800,00 C",
            "70001 2.01 PASSIVO CIRCULANTE 400,00 C 100,00 300,00 600,00 C",
            "70010 2.01.03 FORNECEDORES 300,00 C 50,00 150,00 400,00 C",
            "70020 2.01.04 EMPRÉSTIMOS E FINANCIAMENTOS 100,00 C 50,00 150,00 200,00 C",
            "70100 2.02 PASSIVO NÃO CIRCULANTE 200,00 C 0,00 0,00 200,00 C",
            "70101 2.02.01 EMPRÉSTIMOS E FINANCIAMENTOS - LP 200,00 C 0,00 0,00 200,00 C",
            "80000 3 PATRIMÔNIO LÍQUIDO 450,00 C 0,00 0,00 450,00 C",
            "90000 4 RESULTADO 50,00 D 100,00 200,00 50,00 C",
            "RESUMO DOS GRANDES GRUPOS",
            "ATIVO 1.000,00 D 500,00 200,00 D1.300,001",
            "BALANCETE ANALÍTICO DO MÊS DE JANEIRO DE 2026",
            "08/03/2026",
            "19:16:59",
        ]
    )


def _texto_layout_b1_prejuizo() -> str:
    return "\n".join(
        [
            "1 1.000,00 D 0,00 0,00 0,00 C 1.000,00 DATIVO",
            "1.01 1.000,00 D 0,00 0,00 0,00 C 1.000,00 DATIVO CIRCULANTE",
            "1.01.01 200,00 D 0,00 0,00 0,00 C 200,00 DCAIXA",
            "1.01.02 0,00   0,00 0,00 0,00 C 0,00   BANCOS ZERADOS",
            "2 700,00 C 0,00 0,00 0,00 C 700,00 CPASSIVO",
            "2.01 700,00 C 0,00 0,00 0,00 C 700,00 CPASSIVO CIRCULANTE",
            "3 400,00 C 0,00 0,00 0,00 C 400,00 CPATRIMÔNIO LÍQUIDO",
            "4 100,00 D 0,00 0,00 0,00 C 100,00 DRESULTADO",
            "BALANCETE ANALÍTICO DO MÊS DE JUNHO DE 2023",
            "19/12/2023",
            "15:12:35",
        ]
    )


def _texto_layout_b2_fechado() -> str:
    return "\n".join(
        [
            "1 ATIVO 1.000,00 D 0,00 0,00 0,00 C 1.000,00 D",
            "1.01 ATIVO CIRCULANTE 1.000,00 D 0,00 0,00 0,00 C 1.000,00 D",
            "2 PASSIVO 600,00 C 0,00 0,00 0,00 C 600,00 C",
            "2.01 PASSIVO CIRCULANTE 600,00 C 0,00 0,00 0,00 C 600,00 C",
            "3 PATRIMÔNIO LÍQUIDO 400,00 C 0,00 0,00 0,00 C 400,00 C",
            "4 RESULTADO 0,00 0,00 0,00 0,00 C 0,00",
            "BALANCETE ANALÍTICO DO MÊS DE DEZEMBRO DE 2024",
            "21/01/2025",
            "20:31:38",
        ]
    )


def test_parsear_texto_tres_layouts_sinais_e_divergencia() -> None:
    # Layout A (mês aberto com lucro + wrap 2 e 3 linhas + redutora C no Ativo)
    pa = parsear_texto_balancete([_texto_layout_a_aberto()], arquivo_origem="a.pdf", hash_arquivo="h1")
    assert pa["competencia"] == "2026-01"
    assert pa["tipo_balancete"] == "MENSAL"
    assert pa["linhas_nao_casadas"] == []
    assert set(pa["layouts_detectados"]) == {"A", "A-wrap2", "A-wrap3"}
    res_a = pa["resumo"]
    assert res_a["ativo_total"] == pytest.approx(1300.0)
    assert res_a["passivo_total"] == pytest.approx(800.0)
    assert res_a["pl_contabil"] == pytest.approx(450.0)
    assert res_a["resultado_aberto"] == pytest.approx(50.0)
    assert res_a["pl_ajustado"] == pytest.approx(500.0)
    assert res_a["diff_equacao"] == 0.0
    assert res_a["status_validacao"] == "OK"

    por_clf = {c["classificacao"]: c for c in pa["contas"]}
    # Conta redutora C dentro do ATIVO fica negativa
    assert por_clf["1.02.02.099"]["saldo_atual"] == pytest.approx(-100.0)
    assert por_clf["1.02.02.099"]["natureza_atual"] == "C"
    assert por_clf["1.02"]["descricao"] == "ATIVO NÃO CIRCULANTE LÍQUIDO"
    assert por_clf["1"]["eh_sintetica"] == 1
    assert por_clf["1.01.01.001"]["eh_sintetica"] == 0

    # Layout B1 (prejuízo devedor em RESULTADO + conta zerada sem D/C)
    pb1 = parsear_texto_balancete([_texto_layout_b1_prejuizo()])
    assert pb1["competencia"] == "2023-06"
    assert pb1["layouts_detectados"] == ["B1"]
    assert pb1["resumo"]["resultado_aberto"] == pytest.approx(-100.0)
    assert pb1["resumo"]["pl_ajustado"] == pytest.approx(300.0)
    assert pb1["resumo"]["diff_equacao"] == 0.0
    assert pb1["resumo"]["status_validacao"] == "OK"
    por_clf_b1 = {c["classificacao"]: c for c in pb1["contas"]}
    assert por_clf_b1["1.01.02"]["saldo_atual"] == 0.0
    assert por_clf_b1["1.01.02"]["natureza_atual"] is None
    assert por_clf_b1["1.01.02"]["descricao"] == "BANCOS ZERADOS"

    # Layout B2 (mês fechado com RESULTADO zerado)
    pb2 = parsear_texto_balancete([_texto_layout_b2_fechado()])
    assert pb2["competencia"] == "2024-12"
    assert pb2["layouts_detectados"] == ["B2"]
    assert pb2["resumo"]["resultado_aberto"] == 0.0
    assert pb2["resumo"]["pl_ajustado"] == pytest.approx(400.0)
    assert pb2["resumo"]["status_validacao"] == "OK"

    # Divergência da equação patrimonial sinaliza DIVERGENTE + diagnóstico N1/N2
    txt_div = _texto_layout_b2_fechado().replace(
        "1 ATIVO 1.000,00 D 0,00 0,00 0,00 C 1.000,00 D",
        "1 ATIVO 1.000,00 D 0,00 0,00 0,00 C 1.050,00 D",
    )
    pdv = parsear_texto_balancete([txt_div])
    assert pdv["resumo"]["status_validacao"] == "DIVERGENTE"
    assert pdv["resumo"]["diff_equacao"] == pytest.approx(50.0)
    assert any(d["classificacao"] == "1" for d in pdv["diagnostico_n1_n2"])


def test_indicadores_patrimoniais_e_divisao_zero() -> None:
    ind = calcular_indicadores_patrimoniais(
        ativo_total=1300.0,
        ativo_circulante=1100.0,
        passivo_circulante=600.0,
        passivo_nao_circulante=200.0,
        pl_ajustado=500.0,
        disponibilidades=380.0,
        estoques=400.0,
    )
    assert ind["liquidez_corrente"] == pytest.approx(1100.0 / 600.0, abs=1e-4)
    assert ind["liquidez_seca"] == pytest.approx(700.0 / 600.0, abs=1e-4)
    assert ind["liquidez_imediata"] == pytest.approx(380.0 / 600.0, abs=1e-4)
    assert ind["ccl"] == pytest.approx(500.0)
    assert ind["endividamento_geral"] == pytest.approx(800.0 / 1300.0, abs=1e-4)
    assert ind["composicao_endividamento"] == pytest.approx(600.0 / 800.0, abs=1e-4)
    assert ind["solvencia"] == pytest.approx(500.0 / 1300.0, abs=1e-4)

    ind_zero = calcular_indicadores_patrimoniais(
        ativo_total=0.0,
        ativo_circulante=100.0,
        passivo_circulante=0.0,
        passivo_nao_circulante=0.0,
        pl_ajustado=100.0,
        disponibilidades=50.0,
        estoques=20.0,
    )
    assert ind_zero["liquidez_corrente"] is None
    assert ind_zero["liquidez_seca"] is None
    assert ind_zero["liquidez_imediata"] is None
    assert ind_zero["ccl"] == pytest.approx(100.0)
    assert ind_zero["endividamento_geral"] is None
    assert ind_zero["composicao_endividamento"] is None
    assert ind_zero["solvencia"] is None


def test_detectar_lacunas_competencias() -> None:
    assert detectar_lacunas_competencias(["2024-10", "2024-12", "2025-01"]) == ["2024-11"]
    assert detectar_lacunas_competencias(["2025-10", "2025-12", "2026-01"]) == ["2025-11"]
    assert detectar_lacunas_competencias(["2026-01"]) == []
    assert detectar_lacunas_competencias([]) == []


def test_sincronizacao_idempotente_retificacao_pasta_ausente_e_leitura(
    tmp_path: Path,
) -> None:
    db = tmp_path / "balancete_test.db"
    lock = tmp_path / "balancete_test.lock"
    garantir_schema(db)
    garantir_tabelas_balancete(db)

    # Pasta ausente retorna graciosamente
    r_aus = sincronizar_balancetes(tmp_path / "nao_existe", db, lock_path=lock)
    assert r_aus["status"] == "PASTA_AUSENTE"

    # Cria estrutura com 2 competências + 1 arquivo em Antigo (deve ser ignorado)
    pasta = tmp_path / "dre"
    (pasta / "2026.01").mkdir(parents=True)
    (pasta / "2024.12").mkdir(parents=True)
    (pasta / "2024.12" / "Antigo").mkdir(parents=True)
    p_2026 = pasta / "2026.01" / "Eficácia - 202601 - Balancete.pdf"
    p_2024 = pasta / "2024.12" / "Eficácia - 202412 - Balancete.pdf"
    p_ant = pasta / "2024.12" / "Antigo" / "Eficácia - 202412 - Balancete - Velho.pdf"
    p_2026.write_text(_texto_layout_a_aberto(), encoding="utf-8")
    p_2024.write_text(_texto_layout_b2_fechado(), encoding="utf-8")
    p_ant.write_text(_texto_layout_b2_fechado(), encoding="utf-8")

    with patch("src.balancete_patrimonial.pypdf.PdfReader", _FakeReader):
        r1 = sincronizar_balancetes(pasta, db, lock_path=lock)
        assert r1["status"] == "OK"
        assert r1["inseridos"] == ["2024-12", "2026-01"]
        assert r1["atualizados"] == []
        assert r1["ignorados"] == []
        assert len(r1["lacunas"]) == 12  # 2025-01..2025-12

        conn = sqlite3.connect(db)
        qtd_1 = conn.execute("SELECT COUNT(*) FROM balancete_patrimonial").fetchone()[0]
        versao = conn.execute("SELECT MAX(version) FROM _schema_version").fetchone()[0]
        conn.close()
        assert versao == SCHEMA_VERSION

        # 2ª execução idêntica -> tudo ignorado, exatamente mesmo número de linhas
        r2 = sincronizar_balancetes(pasta, db, lock_path=lock)
        assert r2["status"] == "OK"
        assert r2["inseridos"] == []
        assert r2["atualizados"] == []
        assert r2["ignorados"] == ["2024-12", "2026-01"]
        conn = sqlite3.connect(db)
        qtd_2 = conn.execute("SELECT COUNT(*) FROM balancete_patrimonial").fetchone()[0]
        conn.close()
        assert qtd_2 == qtd_1

        # Retificação de 2026-01 (novo hash) -> substitui apenas 2026-01 sem duplicar
        txt_ret = _texto_layout_a_aberto().replace("08/03/2026", "09/03/2026")
        p_2026.write_text(txt_ret, encoding="utf-8")
        r3 = sincronizar_balancetes(pasta, db, lock_path=lock)
        assert r3["status"] == "OK"
        assert r3["atualizados"] == ["2026-01"]
        assert r3["ignorados"] == ["2024-12"]
        conn = sqlite3.connect(db)
        qtd_3 = conn.execute("SELECT COUNT(*) FROM balancete_patrimonial").fetchone()[0]
        emissao_nova = conn.execute(
            "SELECT data_emissao FROM balancete_resumo_mensal WHERE competencia='2026-01'"
        ).fetchone()[0]
        conn.close()
        assert qtd_3 == qtd_1
        assert emissao_nova.startswith("2026-03-09")

    # Camada analítica somente leitura (?mode=ro)
    df_res = carregar_resumo_balancete(db)
    assert list(df_res["competencia"]) == ["2024-12", "2026-01"]
    df_ser = carregar_serie_patrimonial(db)
    row_26 = df_ser.loc[df_ser["competencia"] == "2026-01"].iloc[0]
    assert row_26["disponibilidades"] == pytest.approx(380.0)
    assert row_26["estoques"] == pytest.approx(400.0)
    assert row_26["emprestimos_totais"] == pytest.approx(400.0)
    assert row_26["liquidez_corrente"] == pytest.approx(1100.0 / 600.0, abs=1e-4)
    assert row_26["ccl"] == pytest.approx(500.0)

    df_ct = carregar_contas_balancete("2026-01", db, grupo="ATIVO", nivel_max=2)
    assert set(df_ct["grupo"]) == {"ATIVO"}
    assert int(df_ct["nivel"].max()) <= 2

    # Sanity-check vs DRE quando dre_contabil_mensal existe
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE dre_contabil_mensal (ano_mes TEXT, visao TEXT, resultado_liquido REAL, cmv_csp REAL, fonte_tipo TEXT)"
    )
    conn.execute(
        "INSERT INTO dre_contabil_mensal VALUES ('2026-01', 'OFICIAL', 50.0, -200.0, 'XLSX')"
    )
    conn.commit()
    conn.close()
    df_sc = sanity_check_balancete_vs_dre(db)
    assert len(df_sc) == 1
    assert df_sc.iloc[0]["diff_resultado_ytd"] == pytest.approx(0.0)


def test_ast_sem_nomes_indefinidos_fase3a() -> None:
    builtin_names = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__package__"}
    for arq in (
        RAIZ / "src" / "balancete_patrimonial.py",
        RAIZ / "src" / "database.py",
        RAIZ / "main.py",
    ):
        tree = ast.parse(arq.read_text(encoding="utf-8"), filename=str(arq))
        definidos = set(builtin_names)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                definidos.add(node.name)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for a in (
                        list(node.args.posonlyargs)
                        + list(node.args.args)
                        + list(node.args.kwonlyargs)
                    ):
                        definidos.add(a.arg)
                    if node.args.vararg:
                        definidos.add(node.args.vararg.arg)
                    if node.args.kwarg:
                        definidos.add(node.args.kwarg.arg)
            elif isinstance(node, ast.Import):
                for al in node.names:
                    definidos.add(al.asname or al.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                for al in node.names:
                    definidos.add(al.asname or al.name)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                definidos.add(node.id)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                definidos.add(node.name)
            elif isinstance(node, ast.comprehension):
                if isinstance(node.target, ast.Name):
                    definidos.add(node.target.id)
                elif isinstance(node.target, (ast.Tuple, ast.List)):
                    for el in node.target.elts:
                        if isinstance(el, ast.Name):
                            definidos.add(el.id)
            elif isinstance(node, ast.Lambda):
                for a in (
                    list(node.args.posonlyargs)
                    + list(node.args.args)
                    + list(node.args.kwonlyargs)
                ):
                    definidos.add(a.arg)

        indefinidos = {
            node.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in definidos
        }
        assert not indefinidos, f"Possíveis NameErrors em {arq.name}: {sorted(indefinidos)}"
