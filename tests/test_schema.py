"""Testes do módulo schema."""
import sqlite3

from src.schema import SCHEMA_VERSION, garantir_schema, obter_caminho_db, verificar_integridade


def test_schema_version_e_integridade(tmp_path):
    processed = tmp_path / "processed"
    processed.mkdir()
    caminho = obter_caminho_db(str(processed))
    garantir_schema(caminho)

    ok, msg = verificar_integridade(caminho)
    assert ok is True
    assert msg == "ok"

    conn = sqlite3.connect(caminho)
    versao = conn.execute("SELECT MAX(version) FROM _schema_version").fetchone()[0]
    cols = {r[1] for r in conn.execute("PRAGMA table_info(caixa_lancamentos)").fetchall()}
    conn.close()
    assert versao == SCHEMA_VERSION
    assert SCHEMA_VERSION >= 3
    assert "descricao" in cols
