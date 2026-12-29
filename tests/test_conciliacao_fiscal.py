"""Testes da conciliação Qive (NF-e) x Conta Azul (extrato financeiro)."""
import openpyxl
import pandas as pd

from src.conciliacao_fiscal import (
    detectar_tipo_arquivo,
    executar_conciliacao_fiscal,
    extrair_data_descricao,
    extrair_nfs_descricao,
    extrair_parcela,
)
from src.relatorio_conciliacao_fiscal import gerar_relatorio_excel

PROPRIA = "64.397.490/0001-94"
FORN_A = ("11.111.111/0001-11", 11111111000111, "ALFA QUIMICA LTDA")
FORN_B = ("22.222.222/0001-22", 22222222000122, "BETA EMBALAGENS LTDA")
FORN_C = ("33.333.333/0001-33", 33333333000133, "GAMA INSUMOS LTDA")


def _nf(numero, forn, emissao, valor, status="Autorizada", manif="Confirmada", etiqueta="MATÉRIA-PRIMA", cfop="6102", serie=1, chave=None):
    return {
        "Chave de acesso": chave or f"{forn[1]}{numero:09d}{serie:03d}",
        "Número": numero,
        "Série": serie,
        "Nome/Razão Social Emitente": forn[2],
        "CNPJ Emitente": forn[0],
        "Nome/Razão Social Destinatário": "EMPRESA PROPRIA SA",
        "CNPJ Destinatário": PROPRIA,
        "Emissão": pd.Timestamp(emissao),
        "Tipo": "Saída",
        "Valor": valor,
        "Status": status,
        "Manifestação": manif,
        "Data Manifestação": pd.NaT,
        "Etiquetas": etiqueta,
        "CFOP": cfop,
    }


def _lanc(data, descricao, valor, forn=None, categoria="10901 - NF Estoque - Materia prima", tipo="Despesa",
          origem="Lançamento Financeiro", conta="Banco X"):
    return {
        "Data movimento": data,
        "Identificador do fornecedor/cliente": float(forn[1]) if forn else float("nan"),
        "Nome do fornecedor/cliente": forn[2] if forn else None,
        "Descrição": descricao,
        "Tipo": tipo,
        "Origem do lançamento": origem,
        "Conta bancária": conta,
        "Forma de pgto/recbto": "Boleto bancário",
        "Valor (R$)": valor,
        "Situação": "Conciliado",
        "Valor original (R$)": valor,
        "Juros (R$)": 0,
        "Multa (R$)": 0,
        "Desconto (R$)": 0,
        "Data de competência": data,
        "Data original de vencimento": data,
        "Nota fiscal": float("nan"),
        "Categoria 1": categoria,
        "Centro de Custo 1": "ADM",
    }


def _bases():
    qive = pd.DataFrame([
        _nf(1001, FORN_A, "2026-09-02", 1000.00),
        _nf(1002, FORN_A, "2026-09-25", 500.00, manif="Ciente", etiqueta=None),
        _nf(1003, FORN_A, "2026-09-01", 640.00),
        _nf(2001, FORN_B, "2026-08-10", 3000.00),
        _nf(3001, FORN_C, "2026-08-05", 900.00),
        _nf(3002, FORN_C, "2026-09-03", 200.00, status="Cancelada", manif=None, etiqueta=None),
        _nf(3003, FORN_C, "2026-09-04", 50.00, cfop="5910"),
        _nf(4001, FORN_B, "2026-08-01", 1543.40 + 2 * 1500.00),
        _nf(5001, FORN_C, "2026-09-10", 77.70),
        _nf(5002, FORN_C, "2026-09-11", 77.70),
    ])
    ca = pd.DataFrame([
        _lanc("30/09/2026", "Alfa materia prima NF 1001 02/09/2026", -1000.00, FORN_A),
        _lanc("10/09/2026", "1/3 - Beta embalagem NF 2001 - 10/08/2026 1/3", -1100.00, FORN_B),
        _lanc("06/09/2026", "1/3 - Beta NF 4001 01/08/2026 1/3", -1543.40, FORN_B),
        _lanc("16/09/2026", "2/3 - Beta NF 4001 01/08/2026 2/3", -1500.00, FORN_B),
        _lanc("08/09/2026", "Gama insumos NF 3002 03/09/2026", -200.00, FORN_C),
        _lanc("09/09/2026", "Alfa materia prima NF 9999 01/09/2026", -321.00, FORN_A),
        _lanc("12/09/2026", "Gama insumos NF 3001 05/08/2026", -900.00, FORN_C),
        _lanc("12/09/2026", "Gama insumos NF 3001 05/08/2026", -900.00, FORN_C),
        _lanc("15/09/2026", "Recebimento - Pix loja", 250.00, tipo="Receita", categoria="10404 - Recebimento Clientes"),
        _lanc("15/09/2026", "Tarifa - pix enviado", -8.50, categoria="41416 - Taxas Bancárias"),
        _lanc("15/09/2026", "Tarifa - pix enviado", -8.50, categoria="41416 - Taxas Bancárias"),
        _lanc("20/09/2026", "Energia sala 1", -150.00, categoria="41402 - NF Energia"),
        _lanc("31/08/2026", "Lançamento de agosto", -10.00),
    ])
    return qive, ca


def _rodar():
    qive, ca = _bases()
    return executar_conciliacao_fiscal(qive, ca, data_referencia=pd.Timestamp("2026-10-15"))


def test_extrair_nfs_descricao_variantes():
    assert extrair_nfs_descricao("4/4 - Capsugel - matéria prima NF 162178 - 03/06/2026 4/4") == [162178]
    assert extrair_nfs_descricao("Capsugel - matéria prima NF165158 - 08/07/2026") == [165158]
    assert extrair_nfs_descricao("BRENNTAG NF: 359429 29/07/2026") == [359429]
    assert extrair_nfs_descricao("Materiais Cicero - NF 000003317 e 000004104") == [3317, 4104]
    assert extrair_nfs_descricao("Extimbel recarga extintor NF 467/1 24-08-26") == [467]
    assert extrair_nfs_descricao("Compra de café - NFC 000024130") == []
    assert extrair_nfs_descricao("Caixas cartonadas - (Acompanhar NF)") == []


def test_extrair_parcela_ignora_datas():
    assert extrair_parcela("3/5 - Vepakum - embalagem NF 503987 - 03/07/2026 3/5") == (3, 5)
    assert extrair_parcela("Bras Climatização - Ar Cond. BR - Parc. 1/10") == (1, 10)
    assert extrair_parcela("Labsynth materia prima NF 1055187 03/08/2026") == (None, None)
    assert extrair_parcela("Extimbel NF 467/1 24-08-26") == (None, None)


def test_extrair_data_descricao():
    assert extrair_data_descricao("Aqia NF 718731 26-06-26 3/3") == pd.Timestamp("2026-06-26")
    assert pd.isna(extrair_data_descricao("sem data"))


def test_detectar_tipo_arquivo():
    qive, ca = _bases()
    assert detectar_tipo_arquivo(qive) == "qive"
    assert detectar_tipo_arquivo(ca) == "conta_azul"


def test_status_qive():
    r = _rodar()
    sem_etq = r.sem_etiqueta.set_index("numero")
    assert set(sem_etq.index) == {1002, 3002}
    assert sem_etq.loc[3002, "prioridade"] == "Info"
    nm = r.nao_manifestadas.set_index("numero")
    assert nm.loc[1002, "situacao_manifestacao"].startswith("Somente Ciência")
    assert nm.loc[3002, "prioridade"] == "Info"


def test_mes_referencia_e_escopo():
    r = _rodar()
    assert str(r.mes_referencia) == "2026-09"
    assert len(r.lancamentos) == 12
    escopo = r.lancamentos.set_index("descricao")["escopo"]
    assert escopo["Recebimento - Pix loja"] == "fora"
    assert escopo["Tarifa - pix enviado"].eq("fora").all()
    assert escopo["Energia sala 1"] == "outro_doc"


def test_conciliacao_exata_e_nf_de_mes_anterior():
    r = _rodar()
    conc = r.conciliados.set_index("descricao_ca")
    assert conc.loc["Alfa materia prima NF 1001 02/09/2026", "resultado"] == "OK"
    assert conc.loc["Alfa materia prima NF 1001 02/09/2026", "confianca"] == "Alta"
    assert str(conc.loc["1/3 - Beta embalagem NF 2001 - 10/08/2026 1/3", "mes_nf"]) == "2026-08"


def test_divergencia_de_parcela():
    r = _rodar()
    div = r.divergencias.set_index("descricao_ca")
    linha = div.loc["1/3 - Beta embalagem NF 2001 - 10/08/2026 1/3"]
    assert linha["valor_esperado"] == 1000.00
    assert linha["diferenca"] == 100.00
    assert linha["severidade"] == "Alta"


def test_parcelas_desiguais_que_fecham_nao_divergem():
    r = _rodar()
    conc = r.conciliados[r.conciliados["numeros_nf"] == "4001"]
    assert len(conc) == 2
    assert (conc["resultado"] == "OK").all()


def test_nf_cancelada_paga_vira_divergencia_alta():
    r = _rodar()
    div = r.divergencias[r.divergencias["numeros_nf"] == "3002"]
    assert len(div) == 1
    assert div.iloc[0]["severidade"] == "Alta"
    assert "CANCELADA" in div.iloc[0]["causa_provavel"]


def test_falta_conta_azul():
    r = _rodar()
    falta = r.falta_conta_azul.set_index("numero")
    assert 1001 not in falta.index
    assert 3002 not in falta.index
    assert falta.loc[1002, "prioridade"] == "Média"
    assert falta.loc[1002, "prazo_tipico_dias"] == 28
    assert falta.loc[3003, "prioridade"] == "Info"
    assert falta.loc[1003, "prioridade"] == "Alta"


def test_falta_qive():
    r = _rodar()
    falta = r.falta_qive.set_index("descricao")
    assert falta.loc["Alfa materia prima NF 9999 01/09/2026", "prioridade"] == "Alta"
    assert falta.loc["Energia sala 1", "prioridade"] == "Baixa"
    assert "Recebimento - Pix loja" not in falta.index


def test_duplicidades():
    r = _rodar()
    dup = r.duplicidades
    ca_nf = dup[(dup["base"] == "Conta Azul") & dup["tipo_duplicidade"].str.contains("Mesma NF")]
    assert len(ca_nf) == 2 and ca_nf["prioridade"].eq("Alta").all()
    tarifas = dup[dup["descricao"] == "Tarifa - pix enviado"]
    assert len(tarifas) == 2 and tarifas["prioridade"].eq("Baixa").all()
    suspeita = dup[(dup["base"] == "Qive") & dup["tipo_duplicidade"].str.startswith("Suspeita")]
    assert len(suspeita) == 2


def test_relatorio_excel(tmp_path):
    r = _rodar()
    destino = gerar_relatorio_excel(r, tmp_path / "rel.xlsx", ["qive.xlsx", "ca.xls"])
    wb = openpyxl.load_workbook(destino)
    assert wb.sheetnames[0] == "Resumo"
    for aba in ("1A Sem etiqueta", "1B Não manifestadas", "2A Falta no Conta Azul", "2B Falta no Qive",
                "2C Divergência de valores", "2D Duplicidades", "Conciliados", "Base Qive", "Base Conta Azul", "Critérios"):
        assert aba in wb.sheetnames
    assert wb["2C Divergência de valores"].max_row >= 6
