"""Testes de virada de ano 2026 -> 2027 e padronização de arquivos FCERTA."""
from datetime import date
from pathlib import Path
import pytest

import main as main_mod
import src.extrator as extrator_mod
import src.utils as utils_mod
from src.config import PATHS
from src.processador import reconciliar_anomalias_custo


def _escrever_trio(pasta: Path, nome_sufixo: str, faixa_ano: int, dia_mes: str, receita: str = "1.000,00") -> None:
    dia, mes = dia_mes.split(".")
    faixa = f"01/{mes}/{faixa_ano} a {dia}/{mes}/{faixa_ano}"
    yy = str(faixa_ano)[-2:]

    (pasta / f"Movimento {nome_sufixo}.TXT").write_text(
        f" 01/02/{faixa_ano} 08:00:00  PAG. 0001\n"
        "   RESUMO DO MOVIMENTO - GERAL\n"
        f" Sintetico (C) - ENTRADA: {faixa} - TODAS AS EFETUADAS\n"
        "Filial de Origem: 0002-BRASIL\n"
        "R E Q U I S I C O E S\n"
        f"      VENDA DIARIA  ====>>       1  100,00       {receita}           0,00         0,00       {receita}\n",
        encoding="latin-1",
    )
    (pasta / f"CMV {nome_sufixo}.TXT").write_text(
        f" 01/02/{faixa_ano} 08:00:00  PAG. 0001\n"
        "   CUSTO MERCADORIAS VENDIDAS\n"
        f" Sintetico - Geral(C)-(COMPRA)- {faixa}\n"
        "Filial de Origem 0002-BRASIL\n"
        "R E Q U I S I C O E S\n"
        "      T O T A I S ---->>       1  100,00         200,00\n",
        encoding="latin-1",
    )
    linhas_ana = [
        f" 01/02/{faixa_ano} 08:00:00  PAG. 0001\n",
        "   CUSTO MERCADORIAS VENDIDAS\n",
        f" Analitico - Receitas (C) - (COMPRA) - {faixa}\n",
        "Filial de Origem 0002-BRASIL\n",
        *[
            f"{dia}/{mes}/{yy} 8700{i:02d}-0  1      100,00      100,00      100,00       10,00    10,00\n"
            for i in range(60)
        ],
    ]
    (pasta / f"CMV ANA {nome_sufixo}.TXT").write_text("".join(linhas_ana), encoding="latin-1")


def test_extrai_ano_do_cabecalho_em_2027(tmp_path, monkeypatch):
    """Arquivo legado DD.MM.TXT de 2026 continua sendo 2026 mesmo com date.today() em 2027."""
    _escrever_trio(tmp_path, "07.01", 2026, "07.01", receita="1.250,00")

    class FakeDate(date):
        @classmethod
        def today(cls):
            return cls(2027, 1, 15)

    monkeypatch.setattr(utils_mod, "date", FakeDate)
    monkeypatch.setitem(PATHS, "RAW", str(tmp_path))

    assert extrator_mod.extrair_periodo_arquivo_fcerta(tmp_path / "Movimento 07.01.TXT") == "07.01.2026"
    assert main_mod.auditar_arquivos_fcerta() is True

    dados = extrator_mod.processar_extrato_erp()
    df = reconciliar_anomalias_custo(dados, ano_referencia=None)
    assert set(df["Data Fim"].unique()) == {"07/01/2026"}
    f2 = df[df["Filial de Origem"] == 2].iloc[0]
    assert f2["Venda Requisição"] == 1250.0


def test_convivencia_2026_legado_e_2027_explicito(tmp_path, monkeypatch):
    """07.01.TXT (2026) e 07.01.2027.TXT (2027) coexistem sem sobrescrita."""
    _escrever_trio(tmp_path, "07.01", 2026, "07.01", receita="1.111,00")
    _escrever_trio(tmp_path, "07.01.2027", 2027, "07.01", receita="2.222,00")
    monkeypatch.setitem(PATHS, "RAW", str(tmp_path))

    assert main_mod.auditar_arquivos_fcerta() is True
    dados = extrator_mod.processar_extrato_erp()
    df = reconciliar_anomalias_custo(dados, ano_referencia=None)

    assert set(df["Data Fim"].unique()) == {"07/01/2026", "07/01/2027"}
    v26 = df[(df["Data Fim"] == "07/01/2026") & (df["Filial de Origem"] == 2)]["Venda Requisição"].iloc[0]
    v27 = df[(df["Data Fim"] == "07/01/2027") & (df["Filial de Origem"] == 2)]["Venda Requisição"].iloc[0]
    assert v26 == 1111.0
    assert v27 == 2222.0


def test_rejeita_duplicata_legado_e_explicito(tmp_path, monkeypatch):
    """Duplicata Movimento 30.11.TXT (2026) + Movimento 30.11.2026.TXT deve falhar."""
    _escrever_trio(tmp_path, "30.11", 2026, "30.11", receita="1.000,00")
    _escrever_trio(tmp_path, "30.11.2026", 2026, "30.11", receita="1.000,00")
    monkeypatch.setitem(PATHS, "RAW", str(tmp_path))

    with pytest.raises(ValueError, match="duplicad"):
        main_mod.auditar_arquivos_fcerta()

    with pytest.raises(ValueError, match="duplicad"):
        extrator_mod.processar_extrato_erp()


def test_ignora_arquivos_teste_txt(tmp_path, monkeypatch):
    """Arquivos '*teste.TXT' são ignorados pela auditoria e pela extração."""
    _escrever_trio(tmp_path, "24.09", 2026, "24.09", receita="500,00")
    (tmp_path / "CMV 24.09 teste.TXT").write_text("lixo teste\n", encoding="latin-1")
    (tmp_path / "CMV ANA 24.09 teste.TXT").write_text("lixo teste\n", encoding="latin-1")
    monkeypatch.setitem(PATHS, "RAW", str(tmp_path))

    assert extrator_mod.classificar_arquivo_fcerta("CMV 24.09 teste.TXT") is None
    assert extrator_mod.classificar_arquivo_fcerta("CMV ANA 24.09 teste.TXT") is None
    assert main_mod.auditar_arquivos_fcerta() is True
    dados = extrator_mod.processar_extrato_erp()
    df = reconciliar_anomalias_custo(dados, ano_referencia=None)
    assert set(df["Data Fim"].unique()) == {"24/09/2026"}
