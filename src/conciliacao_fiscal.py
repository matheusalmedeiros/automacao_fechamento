"""
Conciliação Fiscal x Financeiro: Qive (NF-e de entrada) x Conta Azul (extrato financeiro).

Verificações:
1. Status no Qive (arquivo inteiro): NFs sem etiqueta e NFs sem manifestação conclusiva.
2. Cruzamento no mês de referência (mês do extrato Conta Azul):
   falta no Conta Azul, falta no Qive, divergência de valores e duplicidades.

O Conta Azul não traz a chave da NF; o vínculo é feito, em ordem de confiança, por
CNPJ + número da NF citado na descrição, número da NF + nome/valor e CNPJ + valor.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd

PathLike = Union[str, Path]

TOLERANCIA_MIN = 0.05
TOLERANCIA_POR_PARCELA = 0.01
TOLERANCIA_CENTAVOS = 1.00
JANELA_DUPLICIDADE_QIVE_DIAS = 3
JANELA_VALOR_DIAS = 200
JANELA_SUGESTAO_REDONDO_DIAS = 10
PRAZO_PAGAMENTO_PADRAO_DIAS = 28
PRAZO_MANIFESTACAO_DIAS = 180

CFOP_SEM_PAGAMENTO = {
    "5901", "6901", "5902", "6902", "5910", "6910", "5911", "6911", "5915", "6915",
    "5916", "6916", "5920", "6920", "5921", "6921", "5949", "6949",
}

ALIQUOTAS_RETENCAO: Sequence[Tuple[float, str]] = (
    (1.0, "IRRF 1%"),
    (1.5, "IRRF 1,5%"),
    (2.0, "ISS 2%"),
    (3.0, "ISS 3%"),
    (4.65, "PIS/COFINS/CSLL 4,65%"),
    (5.0, "ISS 5%"),
    (6.15, "IRRF 1,5% + PIS/COFINS/CSLL 4,65%"),
    (11.0, "INSS 11%"),
)

MANIFESTACOES_CONCLUSIVAS = {"confirmada", "desconhecida", "nao realizada", "operacao nao realizada"}

PALAVRAS_MERCADORIA = (
    "estoque", "imob", "utensil", "material de escrit", "bens de pequeno valor",
    "vestimenta", "itens eletr", "cozinha", "epi", "embalag", "materia prima",
    "revenda", "limpeza",
)
PALAVRAS_SERVICO = (
    "servic", "energia", "aluguel", "software", "transportadora", "manutenc",
    "marketing", "telefon", "agua", "reembolso", "influenc", "curso", "analise",
    "assinatura", "estacionamento", "seguranc", "contabilidade", "juridico", "condominio",
)
PALAVRAS_CAIXA_PEQUENO = ("caixinha", "vexpenses")

STOPWORDS_NOME = {
    "ltda", "eireli", "comercio", "com", "ind", "industria", "industrial", "distribuidora",
    "distribuicao", "produtos", "importacao", "exportacao", "importadora", "exportadora",
    "servicos", "brasil", "epp", "s/a", "ltd", "comercial", "empresa", "para", "materiais",
    "material", "farmaceutica", "farmaceuticos", "quimica", "quimicos", "insumos",
}

COLUNAS_QIVE = {
    "chave": ("Chave de acesso",),
    "numero": ("Número", "Numero"),
    "serie": ("Série", "Serie"),
    "emitente": ("Nome/Razão Social Emitente",),
    "cnpj_emitente": ("CNPJ Emitente",),
    "destinatario": ("Nome/Razão Social Destinatário",),
    "cnpj_destinatario": ("CNPJ Destinatário",),
    "emissao": ("Emissão", "Emissao"),
    "valor": ("Valor",),
    "status": ("Status",),
    "manifestacao": ("Manifestação", "Manifestacao"),
    "data_manifestacao": ("Data Manifestação",),
    "etiquetas": ("Etiquetas",),
    "cfop": ("CFOP",),
}
COLUNAS_QIVE_OBRIGATORIAS = ("chave", "numero", "emitente", "cnpj_emitente", "emissao", "valor", "status")

COLUNAS_CA = {
    "data": ("Data movimento",),
    "cnpj": ("Identificador do fornecedor/cliente",),
    "fornecedor": ("Nome do fornecedor/cliente",),
    "descricao": ("Descrição", "Descricao"),
    "tipo": ("Tipo",),
    "origem": ("Origem do lançamento",),
    "conta": ("Conta bancária",),
    "forma": ("Forma de pgto/recbto",),
    "valor": ("Valor (R$)",),
    "situacao": ("Situação",),
    "valor_original": ("Valor original (R$)",),
    "juros": ("Juros (R$)",),
    "multa": ("Multa (R$)",),
    "desconto": ("Desconto (R$)",),
    "competencia": ("Data de competência",),
    "vencimento": ("Data original de vencimento",),
    "nota_fiscal": ("Nota fiscal",),
    "categoria": ("Categoria 1",),
    "centro_custo": ("Centro de Custo 1",),
}
COLUNAS_CA_OBRIGATORIAS = ("data", "descricao", "tipo", "valor")


@dataclass
class ResultadoConciliacaoFiscal:
    nfs: pd.DataFrame
    lancamentos: pd.DataFrame
    vinculos: pd.DataFrame
    sem_etiqueta: pd.DataFrame
    nao_manifestadas: pd.DataFrame
    falta_conta_azul: pd.DataFrame
    falta_qive: pd.DataFrame
    divergencias: pd.DataFrame
    duplicidades: pd.DataFrame
    conciliados: pd.DataFrame
    mes_referencia: pd.Period
    metadados: Dict[str, object] = field(default_factory=dict)


# --------------------------------------------------------------------------- texto


def _sem_acento(texto: object) -> str:
    if texto is None or (isinstance(texto, float) and np.isnan(texto)):
        return ""
    s = unicodedata.normalize("NFKD", str(texto))
    return "".join(c for c in s if not unicodedata.combining(c)).lower().strip()


def _chave_coluna(nome: object) -> str:
    return re.sub(r"[^a-z0-9]", "", _sem_acento(nome))


def _resolver_colunas(df: pd.DataFrame, mapa: Dict[str, Tuple[str, ...]], obrigatorias: Sequence[str], origem: str) -> pd.DataFrame:
    por_chave = {_chave_coluna(c): c for c in df.columns}
    out = pd.DataFrame(index=df.index)
    faltando = []
    for destino, aliases in mapa.items():
        col = next((por_chave[_chave_coluna(a)] for a in aliases if _chave_coluna(a) in por_chave), None)
        if col is None:
            if destino in obrigatorias:
                faltando.append(aliases[0])
            out[destino] = np.nan
        else:
            out[destino] = df[col]
    if faltando:
        raise ValueError(f"Arquivo {origem} sem as colunas obrigatórias: {', '.join(faltando)}")
    return out


def _so_digitos(valor: object) -> Optional[str]:
    if valor is None or (isinstance(valor, float) and np.isnan(valor)):
        return None
    if isinstance(valor, (int, np.integer)):
        s = str(int(valor))
    elif isinstance(valor, (float, np.floating)):
        s = f"{valor:.0f}"
    else:
        s = re.sub(r"\D", "", str(valor))
    if not s or set(s) == {"0"}:
        return None
    return s.zfill(14) if len(s) > 11 else s.zfill(11)


def _raiz_cnpj(doc: Optional[str]) -> Optional[str]:
    return doc[:8] if doc and len(doc) == 14 else doc


def brl(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _tokens_nome(nome: object) -> set:
    palavras = re.findall(r"[a-z0-9]+", _sem_acento(nome))
    return {p for p in palavras if len(p) >= 4 and p not in STOPWORDS_NOME and not p.isdigit()}


# --------------------------------------------------------------- extração de descrição

_RE_NF = re.compile(
    r"(?<![A-Za-z])NF(?:-?e|s)?(?![A-Za-z])\s*(?:n[º°o]\.?\s*)?[:.\-]?\s*"
    r"(\d+(?:/\d{1,2}(?!\d))?(?:\s*(?:,|;|&|\be\b|/(?=\d{3}))\s*\d+(?:/\d{1,2}(?!\d))?)*)",
    re.IGNORECASE,
)
_RE_NUMERO_SOLTO = re.compile(r"(?<![\d/.\-,])\d{3,10}(?![\d/.\-,]?\d)")
_RE_PARCELA = re.compile(r"(?<![\d/])(\d{1,2})\s*/\s*(\d{1,2})(?![\d/])")
_RE_DATA = re.compile(r"(?<!\d)(\d{2})[/\-](\d{2})[/\-](\d{4}|\d{2})(?!\d)")


def extrair_nfs_descricao(descricao: object) -> List[int]:
    """Números de NF citados após o marcador 'NF' (aceita listas: 'NF 10, 11 e 12')."""
    if not isinstance(descricao, str):
        return []
    numeros: List[int] = []
    for grupo in _RE_NF.findall(descricao):
        for num in re.findall(r"(\d+)(?:/\d{1,2}(?!\d))?", grupo):
            n = int(num)
            if 0 < n < 10**10 and n not in numeros:
                numeros.append(n)
    return numeros


def extrair_numeros_soltos(descricao: object) -> List[int]:
    """Números de 3+ dígitos fora de datas — candidatos a nº de NF quando o CNPJ é conhecido."""
    if not isinstance(descricao, str):
        return []
    sem_datas = _RE_DATA.sub(" ", descricao)
    return list(dict.fromkeys(int(m) for m in _RE_NUMERO_SOLTO.findall(sem_datas)))


def extrair_parcela(descricao: object) -> Tuple[Optional[int], Optional[int]]:
    if not isinstance(descricao, str):
        return None, None
    sem_datas = _RE_DATA.sub(" ", descricao)
    for k, n in _RE_PARCELA.findall(sem_datas):
        k, n = int(k), int(n)
        if 1 <= k <= n and 2 <= n <= 60:
            return k, n
    return None, None


def extrair_data_descricao(descricao: object) -> pd.Timestamp:
    if not isinstance(descricao, str):
        return pd.NaT
    for d, m, a in _RE_DATA.findall(descricao):
        ano = int(a) + 2000 if len(a) == 2 else int(a)
        try:
            return pd.Timestamp(year=ano, month=int(m), day=int(d))
        except ValueError:
            continue
    return pd.NaT


# ------------------------------------------------------------------------ leitura


def ler_planilha(caminho: PathLike) -> pd.DataFrame:
    caminho = Path(caminho)
    if caminho.suffix.lower() == ".csv":
        return pd.read_csv(caminho, sep=None, engine="python", encoding="utf-8-sig")
    return pd.read_excel(caminho)


def detectar_tipo_arquivo(df: pd.DataFrame) -> Optional[str]:
    chaves = {_chave_coluna(c) for c in df.columns}
    if "chavedeacesso" in chaves and "cnpjemitente" in chaves:
        return "qive"
    if "datamovimento" in chaves and "valorr" in chaves:
        return "conta_azul"
    return None


def normalizar_qive(bruto: pd.DataFrame) -> pd.DataFrame:
    df = _resolver_colunas(bruto, COLUNAS_QIVE, COLUNAS_QIVE_OBRIGATORIAS, "Qive")
    df["linha_arquivo"] = bruto.index + 2
    df["chave"] = df["chave"].astype(str).str.replace(r"\D", "", regex=True)
    df["numero"] = pd.to_numeric(df["numero"], errors="coerce").astype("Int64")
    df["serie"] = pd.to_numeric(df["serie"], errors="coerce").astype("Int64")
    df["cnpj_emitente"] = df["cnpj_emitente"].map(_so_digitos)
    df["raiz_emitente"] = df["cnpj_emitente"].map(_raiz_cnpj)
    df["cnpj_destinatario"] = df["cnpj_destinatario"].map(_so_digitos)
    df["emissao"] = pd.to_datetime(df["emissao"], errors="coerce", dayfirst=True)
    df["data_manifestacao"] = pd.to_datetime(df["data_manifestacao"], errors="coerce", dayfirst=True)
    df["valor"] = pd.to_numeric(df["valor"], errors="coerce").fillna(0.0).round(2)
    df["status"] = df["status"].fillna("").astype(str).str.strip()
    df["manifestacao"] = df["manifestacao"].fillna("").astype(str).str.strip()
    df["etiquetas"] = df["etiquetas"].fillna("").astype(str).str.strip()
    df["cfop"] = df["cfop"].fillna("").astype(str).str.replace(" ", "")
    df["cancelada"] = df["status"].map(_sem_acento).str.startswith("cancel")
    df["mes"] = df["emissao"].dt.to_period("M")
    df["sem_pagamento_esperado"] = df["cfop"].map(_cfop_sem_pagamento)
    df.insert(0, "id_nf", [f"Q{i:05d}" for i in range(1, len(df) + 1)])
    return df.reset_index(drop=True)


def _cfop_sem_pagamento(cfop: str) -> bool:
    codigos = [c for c in re.split(r"[,;/]", cfop or "") if c]
    return bool(codigos) and all(c in CFOP_SEM_PAGAMENTO for c in codigos)


def normalizar_conta_azul(bruto: pd.DataFrame) -> pd.DataFrame:
    df = _resolver_colunas(bruto, COLUNAS_CA, COLUNAS_CA_OBRIGATORIAS, "Conta Azul")
    df["linha_arquivo"] = bruto.index + 2
    for col in ("data", "competencia", "vencimento"):
        df[col] = pd.to_datetime(df[col], errors="coerce", dayfirst=True)
    for col in ("valor", "valor_original", "juros", "multa", "desconto"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["valor"] = df["valor"].fillna(0.0).round(2)
    df["valor_original"] = df["valor_original"].fillna(df["valor"]).round(2)
    for col in ("juros", "multa", "desconto"):
        df[col] = df[col].fillna(0.0).round(2)
    df["cnpj"] = df["cnpj"].map(_so_digitos)
    df["raiz"] = df["cnpj"].map(_raiz_cnpj)
    for col in ("fornecedor", "descricao", "tipo", "origem", "conta", "forma", "situacao", "categoria", "centro_custo"):
        df[col] = df[col].fillna("").astype(str).str.strip()
    df["nfs_citadas"] = df["descricao"].map(extrair_nfs_descricao)
    nf_coluna = pd.to_numeric(df["nota_fiscal"], errors="coerce")
    df["nfs_citadas"] = [
        lista if lista or pd.isna(nf) else [int(nf)] for lista, nf in zip(df["nfs_citadas"], nf_coluna)
    ]
    df["numeros_soltos"] = df["descricao"].map(extrair_numeros_soltos)
    parcelas = df["descricao"].map(extrair_parcela)
    df["parcela_k"] = parcelas.map(lambda p: p[0]).astype("Int64")
    df["parcela_n"] = parcelas.map(lambda p: p[1]).astype("Int64")
    df["data_nf_citada"] = df["descricao"].map(extrair_data_descricao)
    df.insert(0, "id_lanc", [f"C{i:05d}" for i in range(1, len(df) + 1)])
    return df.reset_index(drop=True)


# ---------------------------------------------------------------- 1. status Qive


def analisar_status_qive(nfs: pd.DataFrame, data_referencia: Optional[pd.Timestamp] = None) -> Tuple[pd.DataFrame, pd.DataFrame]:
    hoje = pd.Timestamp(data_referencia or pd.Timestamp.today()).normalize()

    sem_etiqueta = nfs[nfs["etiquetas"] == ""].copy()
    sem_etiqueta["prioridade"] = np.where(sem_etiqueta["cancelada"], "Info", "Alta")
    sem_etiqueta["observacao"] = np.where(
        sem_etiqueta["cancelada"], "NF cancelada — etiqueta dispensável", "Etiquetar no Qive"
    )

    manif = nfs["manifestacao"].map(_sem_acento)
    conclusiva = manif.isin(MANIFESTACOES_CONCLUSIVAS)
    nao_manif = nfs[~conclusiva].copy()
    m = nao_manif["manifestacao"].map(_sem_acento)
    nao_manif["situacao_manifestacao"] = np.select(
        [nao_manif["cancelada"], m == "", m.str.startswith("cien")],
        [
            "NF cancelada — manifestação não se aplica",
            "Sem nenhuma manifestação",
            "Somente Ciência da Operação (falta manifestação conclusiva)",
        ],
        default="Manifestação não conclusiva: " + nao_manif["manifestacao"],
    )
    nao_manif["prazo_manifestacao"] = nao_manif["emissao"] + pd.Timedelta(days=PRAZO_MANIFESTACAO_DIAS)
    nao_manif["dias_restantes"] = (nao_manif["prazo_manifestacao"] - hoje).dt.days
    nao_manif["prioridade"] = np.select(
        [nao_manif["cancelada"], m == "", nao_manif["dias_restantes"] <= 30],
        ["Info", "Alta", "Alta"],
        default="Média",
    )
    return sem_etiqueta, nao_manif


# -------------------------------------------------------------- 2. cruzamento


def _classificar_escopo(lanc: pd.DataFrame, raizes_qive: set, raiz_propria: Optional[str]) -> pd.DataFrame:
    escopo, motivo = [], []
    for row in lanc.itertuples(index=False):
        tipo = _sem_acento(row.tipo)
        origem = _sem_acento(row.origem)
        cat = _sem_acento(row.categoria)
        conta = _sem_acento(row.conta)
        raiz = row.raiz if row.raiz != raiz_propria else None
        cita_nf = bool(row.nfs_citadas)
        mercadoria = any(p in cat for p in PALAVRAS_MERCADORIA)
        servico = any(p in cat for p in PALAVRAS_SERVICO)
        mercadoria = mercadoria and not servico
        caixa_pequeno = any(p in conta for p in PALAVRAS_CAIXA_PEQUENO)
        cat_nf = bool(re.search(r"(?<![a-z])nf(?![a-z])", cat))

        if tipo.startswith("receita"):
            escopo.append("fora"); motivo.append("Receita — o relatório Qive traz apenas NFs de compra")
        elif "transfer" in origem or "saldo" in origem or "transfer" in cat:
            escopo.append("fora"); motivo.append("Transferência/saldo entre contas")
        elif raiz and raiz in raizes_qive:
            escopo.append("nfe"); motivo.append("Fornecedor emite NF-e no Qive")
        elif mercadoria and cita_nf:
            escopo.append("nfe"); motivo.append("Compra de mercadoria com NF citada")
        elif mercadoria and caixa_pequeno:
            escopo.append("outro_doc"); motivo.append("Compra via caixinha/cartão — normalmente cupom (NFC-e), não NF-e")
        elif mercadoria:
            escopo.append("nfe_provavel"); motivo.append("Categoria de mercadoria — NF-e provável")
        elif cita_nf and not servico:
            escopo.append("nfe_provavel"); motivo.append("NF citada na descrição")
        elif cat_nf or cita_nf:
            escopo.append("outro_doc"); motivo.append("Serviço/consumo — documento costuma ser NFS-e/fatura (fora do Qive NF-e)")
        else:
            escopo.append("fora"); motivo.append("Sem documento fiscal esperado (folha, impostos, tarifas, etc.)")
    lanc = lanc.copy()
    lanc["escopo"] = escopo
    lanc["motivo_escopo"] = motivo
    return lanc


def _tolerancia(n: int) -> float:
    return max(TOLERANCIA_MIN, TOLERANCIA_POR_PARCELA * n)


def _cruzar(nfs: pd.DataFrame, lanc: pd.DataFrame) -> pd.DataFrame:
    """Gera vínculos lançamento <-> NF (um lançamento pode pagar várias NFs e vice-versa)."""
    por_raiz_num: Dict[Tuple[str, int], List[str]] = {}
    por_num: Dict[int, List[str]] = {}
    for row in nfs.itertuples(index=False):
        if pd.isna(row.numero):
            continue
        num = int(row.numero)
        por_raiz_num.setdefault((row.raiz_emitente, num), []).append(row.id_nf)
        por_num.setdefault(num, []).append(row.id_nf)
    nf_idx = nfs.set_index("id_nf")
    tokens_emitente = {i: _tokens_nome(e) for i, e in zip(nfs["id_nf"], nfs["emitente"])}
    por_raiz = {r: g for r, g in nfs[~nfs["cancelada"]].groupby("raiz_emitente")}

    vinculos: List[dict] = []
    alvo = lanc[lanc["escopo"] != "fora"]

    def _add(id_lanc, ids_nf, criterio, confianca):
        for i in ids_nf:
            vinculos.append({"id_lanc": id_lanc, "id_nf": i, "criterio": criterio, "confianca": confianca})

    pendentes_valor = []
    for row in alvo.itertuples(index=False):
        n = int(row.parcela_n) if pd.notna(row.parcela_n) else 1
        titulo = abs(row.valor_original)
        texto_tokens = _tokens_nome(f"{row.descricao} {row.fornecedor}")
        achou = False

        for num in row.nfs_citadas:
            ids = por_raiz_num.get((row.raiz, num), []) if row.raiz else []
            if ids:
                _add(row.id_lanc, ids, "CNPJ + nº da NF na descrição", "Alta"); achou = True
                continue
            candidatos = [
                i for i in por_num.get(num, [])
                if tokens_emitente[i] & texto_tokens
                or abs(titulo - nf_idx.at[i, "valor"] / n) <= _tolerancia(n)
            ]
            if len(candidatos) == 1:
                _add(row.id_lanc, candidatos, "Nº da NF + nome do emitente/valor", "Média"); achou = True

        if not achou and row.raiz and not row.nfs_citadas:
            for num in row.numeros_soltos:
                ids = por_raiz_num.get((row.raiz, num), [])
                if ids:
                    _add(row.id_lanc, ids, "CNPJ + nº da NF no texto (sem 'NF')", "Alta"); achou = True

        if not achou and row.raiz in por_raiz:
            pendentes_valor.append(row)

    ja_vinculadas = {v["id_nf"] for v in vinculos}
    for row in pendentes_valor:
        n = int(row.parcela_n) if pd.notna(row.parcela_n) else 1
        titulo = abs(row.valor_original)
        cand = por_raiz[row.raiz]
        cand = cand[
            ((cand["valor"] / n - titulo).abs() <= _tolerancia(n))
            & (cand["emissao"] <= row.data + pd.Timedelta(days=1))
            & (cand["emissao"] >= row.data - pd.Timedelta(days=JANELA_VALOR_DIAS))
        ]
        if row.nfs_citadas:
            if pd.isna(row.data_nf_citada):
                continue
            cand = cand[(cand["emissao"].dt.normalize() - row.data_nf_citada).abs() <= pd.Timedelta(days=3)]
            criterio, conf = "CNPJ + valor + data (nº da NF no CA difere do Qive)", "Média"
        else:
            criterio, conf = "CNPJ + valor (sem nº de NF na descrição)", "Média"
        if cand.empty:
            continue
        livres = cand[~cand["id_nf"].isin(ja_vinculadas)]
        escolha = (livres if not livres.empty else cand).sort_values("emissao").iloc[-1]
        _add(row.id_lanc, [escolha["id_nf"]], criterio, conf)
        ja_vinculadas.add(escolha["id_nf"])

    return pd.DataFrame(vinculos, columns=["id_lanc", "id_nf", "criterio", "confianca"]).drop_duplicates(["id_lanc", "id_nf"])


def _causa_divergencia(dif: float, esperado: float, titulo: float, juros: float, multa: float, desconto: float, n: int) -> str:
    if esperado <= 0:
        return "Valor da NF zerado no Qive"
    pct = dif / esperado * 100
    if dif < 0:
        for aliquota, nome in ALIQUOTAS_RETENCAO:
            if abs(-pct - aliquota) <= 0.15:
                return f"Possível retenção de impostos ({nome})"
        if n == 1 and titulo > 0:
            k = esperado / titulo
            if round(k) >= 2 and abs(k - round(k)) <= 0.02:
                return f"Provável parcelamento não indicado na descrição (≈ 1/{round(k)} da NF)"
        causa = "Pagamento a menor — verificar desconto, devolução, abatimento ou erro de digitação"
    elif juros or multa:
        return "Juros/multa embutidos no título"
    else:
        causa = "Pagamento a maior — verificar frete/IPI/ST fora da NF, juros ou erro de digitação"
    if n > 1:
        causa += "; pode ser parcela com valor diferente das demais — conferir plano de boletos"
    return causa


def _severidade(dif: float, esperado: float) -> str:
    pct = abs(dif) / esperado * 100 if esperado else 100.0
    if abs(dif) >= 100 or pct >= 5:
        return "Alta"
    if abs(dif) >= 5:
        return "Média"
    return "Baixa"


def _montar_conciliados(nfs: pd.DataFrame, lanc: pd.DataFrame, vinculos: pd.DataFrame) -> pd.DataFrame:
    if vinculos.empty:
        return pd.DataFrame()
    nf_idx = nfs.set_index("id_nf")
    lanc_idx = lanc.set_index("id_lanc")
    linhas = []
    for id_lanc, grupo in vinculos.groupby("id_lanc", sort=False):
        l = lanc_idx.loc[id_lanc]
        notas = nf_idx.loc[grupo["id_nf"]]
        n = int(l["parcela_n"]) if pd.notna(l["parcela_n"]) else 1
        k = int(l["parcela_k"]) if pd.notna(l["parcela_k"]) else 1
        total_nf = float(notas["valor"].sum())
        esperado = round(total_nf / n, 2)
        titulo = abs(float(l["valor_original"]))
        dif = round(titulo - esperado, 2)
        linhas.append({
            "id_lanc": id_lanc,
            "linha_ca": l["linha_arquivo"],
            "data_pagamento": l["data"],
            "fornecedor_ca": l["fornecedor"],
            "descricao_ca": l["descricao"],
            "categoria_ca": l["categoria"],
            "parcela": f"{k}/{n}" if n > 1 else "Única",
            "parcela_k": k,
            "parcela_n": n,
            "valor_pago": abs(float(l["valor"])),
            "valor_titulo": titulo,
            "juros_multa": float(l["juros"]) + float(l["multa"]),
            "desconto": float(l["desconto"]),
            "ids_nf": ", ".join(grupo["id_nf"]),
            "numeros_nf": ", ".join(str(int(x)) for x in notas["numero"] if pd.notna(x)),
            "emitente_nf": " | ".join(dict.fromkeys(notas["emitente"])),
            "cnpj_emitente": ", ".join(dict.fromkeys(notas["cnpj_emitente"].fillna(""))),
            "emissao_nf": notas["emissao"].min(),
            "mes_nf": notas["mes"].min(),
            "status_nf": ", ".join(dict.fromkeys(notas["status"])),
            "nf_cancelada": bool(notas["cancelada"].any()),
            "valor_nf": total_nf,
            "valor_esperado": esperado,
            "diferenca": dif,
            "diferenca_pct": dif / esperado if esperado else np.nan,
            "criterio": "; ".join(dict.fromkeys(grupo["criterio"])),
            "confianca": "Média" if (grupo["confianca"] == "Média").any() else "Alta",
        })
    conc = pd.DataFrame(linhas)

    conc["div_valor"] = False
    conc["obs_valor"] = ""
    for i, r in conc.iterrows():
        n = int(r["parcela_n"])
        if abs(r["diferenca"]) <= _tolerancia(n):
            continue
        if abs(r["diferenca"]) <= TOLERANCIA_CENTAVOS:
            conc.at[i, "obs_valor"] = "Diferença de centavos (arredondamento de parcelas)"
        else:
            conc.at[i, "div_valor"] = True
            conc.at[i, "obs_valor"] = _causa_divergencia(
                r["diferenca"], r["valor_esperado"], r["valor_titulo"], r["juros_multa"], 0.0, r["desconto"], n
            )

    # Pagamento fracionado: vários lançamentos "Única" da mesma NF cuja soma fecha o valor da NF.
    unicas = conc[(conc["parcela_n"] == 1) & ~conc["ids_nf"].str.contains(",")]
    for _, g in unicas.groupby("ids_nf"):
        if len(g) > 1 and abs(g["valor_titulo"].sum() - g["valor_nf"].iloc[0]) <= _tolerancia(len(g)):
            conc.loc[g.index, "div_valor"] = False
            conc.loc[g.index, "obs_valor"] = "Pagamento fracionado (soma dos lançamentos = valor da NF)"

    # Parcelas desiguais: o saldo das parcelas não vistas precisa fechar com um dos valores observados.
    for (_, n), g in conc[conc["parcela_n"] > 1].groupby(["ids_nf", "parcela_n"]):
        if not g["div_valor"].any():
            continue
        vistas = g.drop_duplicates("parcela_k")
        m = len(vistas)
        total = float(g["valor_nf"].iloc[0])
        soma = float(vistas["valor_titulo"].sum())
        tol = max(TOLERANCIA_CENTAVOS, TOLERANCIA_POR_PARCELA * n)
        if m == n:
            fecha = abs(soma - total) <= tol
        elif m >= 2:
            resto = (total - soma) / (n - m)
            fecha = any(abs(resto - v) <= tol for v in vistas["valor_titulo"])
        else:
            fecha = False
        if fecha:
            conc.loc[g.index, "div_valor"] = False
            conc.loc[g.index, "obs_valor"] = "Parcelas com valores diferentes entre si, mas o total do parcelamento fecha com a NF"

    conc["div_numero"] = conc["criterio"].str.contains("difere do Qive", regex=False)
    causas, resultado, severidade = [], [], []
    for r in conc.itertuples(index=False):
        partes = []
        if r.nf_cancelada:
            partes.append("NF CANCELADA no Qive, mas com pagamento no Conta Azul")
        if r.obs_valor:
            partes.append(r.obs_valor)
        if r.div_numero:
            partes.append("Nº da NF digitado no Conta Azul não existe no Qive (vínculo por CNPJ + valor + data)")
        divergente = r.nf_cancelada or r.div_valor or r.div_numero
        causas.append("; ".join(partes))
        resultado.append("Divergência" if divergente else "OK")
        if r.nf_cancelada:
            severidade.append("Alta")
        elif r.div_valor:
            severidade.append(_severidade(r.diferenca, r.valor_esperado))
        elif r.div_numero:
            severidade.append("Média")
        else:
            severidade.append("")
    conc["causa_provavel"] = causas
    conc["resultado"] = resultado
    conc["severidade"] = severidade
    return conc.drop(columns=["obs_valor"])


def _prazo_tipico(conc: pd.DataFrame, nfs: pd.DataFrame) -> Tuple[Dict[str, float], float]:
    if conc.empty:
        return {}, float(PRAZO_PAGAMENTO_PADRAO_DIAS)
    base = conc[
        (conc["confianca"] == "Alta") & (conc["parcela_k"] == 1) & ~conc["ids_nf"].str.contains(",") & ~conc["nf_cancelada"]
    ].copy()
    if base.empty:
        return {}, float(PRAZO_PAGAMENTO_PADRAO_DIAS)
    raiz = nfs.set_index("id_nf")["raiz_emitente"]
    base["raiz"] = base["ids_nf"].map(raiz)
    base["prazo"] = (base["data_pagamento"] - base["emissao_nf"].dt.normalize()).dt.days
    base = base[base["prazo"] >= 0]
    if base.empty:
        return {}, float(PRAZO_PAGAMENTO_PADRAO_DIAS)
    return base.groupby("raiz")["prazo"].median().to_dict(), float(base["prazo"].median())


def _falta_conta_azul(nfs_mes: pd.DataFrame, vinculadas: set, conc: pd.DataFrame, nfs: pd.DataFrame, lanc: pd.DataFrame, fim_periodo: pd.Timestamp) -> pd.DataFrame:
    falta = nfs_mes[~nfs_mes["id_nf"].isin(vinculadas)].copy()
    if falta.empty:
        return falta
    prazos, prazo_global = _prazo_tipico(conc, nfs)
    raizes_ca = set(lanc.loc[lanc["tipo"].map(_sem_acento).str.startswith("despesa"), "raiz"].dropna())
    falta["prazo_tipico_dias"] = falta["raiz_emitente"].map(prazos).fillna(prazo_global).round(0)
    falta["base_prazo"] = np.where(falta["raiz_emitente"].isin(prazos), "Histórico do fornecedor", "Média geral")
    falta["vencimento_estimado"] = falta["emissao"].dt.normalize() + pd.to_timedelta(falta["prazo_tipico_dias"], unit="D")
    falta["fornecedor_no_ca_mes"] = np.where(falta["raiz_emitente"].isin(raizes_ca), "Sim", "Não")

    situacao, prioridade = [], []
    for r in falta.itertuples(index=False):
        if r.cancelada:
            situacao.append("NF cancelada — pagamento não esperado"); prioridade.append("Info")
        elif r.sem_pagamento_esperado:
            situacao.append(f"CFOP {r.cfop} (bonificação/remessa) — pagamento não esperado"); prioridade.append("Info")
        elif r.vencimento_estimado > fim_periodo:
            situacao.append("Vencimento provável após o mês (ou pago por cartão/caixinha) — conferir Contas a Pagar"); prioridade.append("Média")
        else:
            situacao.append("Deveria ter pagamento no mês — verificar lançamento no Conta Azul"); prioridade.append("Alta")
    falta["situacao"] = situacao
    falta["prioridade"] = prioridade
    return falta


def _falta_qive(lanc: pd.DataFrame, vinculados: set, inicio_qive: pd.Timestamp) -> pd.DataFrame:
    falta = lanc[(lanc["escopo"] != "fora") & ~lanc["id_lanc"].isin(vinculados)].copy()
    if falta.empty:
        return falta
    data_nf = falta["data_nf_citada"].where(falta["data_nf_citada"].notna(), falta["competencia"])
    falta["data_nf_estimada"] = data_nf
    prioridade, situacao = [], []
    for r, dnf in zip(falta.itertuples(index=False), data_nf):
        if r.escopo == "nfe" and pd.notna(dnf) and pd.notna(inicio_qive) and dnf < inicio_qive:
            prioridade.append("Info")
            situacao.append(
                f"NF de {dnf:%d/%m/%Y}, anterior ao início do relatório Qive ({inicio_qive:%d/%m/%Y}) — não verificável com este arquivo"
            )
        elif r.escopo == "nfe":
            prioridade.append("Alta")
            nfs = ", ".join(str(x) for x in r.nfs_citadas)
            situacao.append(f"NF {nfs} não encontrada no Qive" if nfs else "Fornecedor emite NF-e, mas nenhuma NF compatível no Qive")
        elif r.escopo == "nfe_provavel":
            prioridade.append("Média")
            situacao.append("Sem NF-e localizada — confirmar se houve nota")
        else:
            prioridade.append("Baixa")
            situacao.append(r.motivo_escopo)
    falta["prioridade"] = prioridade
    falta["situacao"] = situacao
    return falta


def _sugerir_por_valor(falta_ca: pd.DataFrame, falta_qive: pd.DataFrame, nfs: pd.DataFrame, vinculadas: set) -> None:
    """Pistas (não vínculos) entre pendências dos dois lados com valor compatível, ignorando CNPJ e nº."""
    if not falta_qive.empty:
        falta_qive["sugestao"] = ""
    if not falta_ca.empty:
        falta_ca["sugestao"] = ""
    if falta_qive.empty:
        return
    livres = nfs[~nfs["cancelada"] & ~nfs["id_nf"].isin(vinculadas)]
    por_nf: Dict[str, List[str]] = {}
    for idx, l in falta_qive.iterrows():
        n = int(l["parcela_n"]) if pd.notna(l["parcela_n"]) else 1
        titulo = abs(l["valor_original"])
        if titulo < 10:
            continue
        janela = JANELA_SUGESTAO_REDONDO_DIAS if float(titulo).is_integer() else JANELA_VALOR_DIAS
        cand = livres[
            ((livres["valor"] / n - titulo).abs() <= TOLERANCIA_POR_PARCELA * n)
            & (livres["emissao"] <= l["data"] + pd.Timedelta(days=1))
            & (livres["emissao"] >= l["data"] - pd.Timedelta(days=janela))
        ]
        if cand.empty:
            continue
        falta_qive.at[idx, "sugestao"] = "; ".join(
            f"NF {c.numero} – {c.emitente} ({c.emissao:%d/%m/%Y}, {brl(c.valor)})" for c in cand.head(2).itertuples()
        )
        for c in cand.itertuples():
            por_nf.setdefault(c.id_nf, []).append(
                f"Linha {l['linha_arquivo']} – {l['descricao'][:45]} ({l['data']:%d/%m/%Y}, {brl(titulo)})"
            )
    if not falta_ca.empty:
        falta_ca["sugestao"] = falta_ca["id_nf"].map(lambda i: "; ".join(por_nf.get(i, [])[:2]))


def _duplicidades(nfs: pd.DataFrame, lanc: pd.DataFrame, conc: pd.DataFrame) -> pd.DataFrame:
    regs: List[dict] = []
    grupo_seq = [0]

    def _novo_grupo() -> str:
        grupo_seq[0] += 1
        return f"D{grupo_seq[0]:03d}"

    def _reg_nf(g, tipo, prioridade):
        gid = _novo_grupo()
        for r in g.itertuples(index=False):
            regs.append({
                "grupo": gid, "base": "Qive", "tipo_duplicidade": tipo, "prioridade": prioridade,
                "linha_arquivo": r.linha_arquivo, "data": r.emissao, "nome": r.emitente,
                "documento": f"NF {r.numero} série {r.serie}", "descricao": f"Destinatário {r.cnpj_destinatario or ''} | Chave {r.chave}",
                "valor": r.valor, "status": r.status,
            })

    vistos: set = set()
    for _, g in nfs[nfs["chave"].str.len() > 0].groupby("chave"):
        if len(g) > 1:
            _reg_nf(g, "Mesma chave de acesso repetida", "Alta"); vistos |= set(g["id_nf"])
    for _, g in nfs.groupby(["raiz_emitente", "numero", "serie"], dropna=True):
        if len(g) > 1 and not set(g["id_nf"]) <= vistos:
            _reg_nf(g, "Mesmo emitente + nº + série", "Alta"); vistos |= set(g["id_nf"])

    ativas = nfs[~nfs["cancelada"] & nfs["emissao"].notna()].sort_values("emissao")
    for _, g in ativas.groupby(["raiz_emitente", "valor", "cnpj_destinatario"], dropna=False):
        if len(g) < 2:
            continue
        datas = g["emissao"].tolist()
        perto = [
            i for i in range(len(g))
            if (i > 0 and (datas[i] - datas[i - 1]).days <= JANELA_DUPLICIDADE_QIVE_DIAS)
            or (i < len(g) - 1 and (datas[i + 1] - datas[i]).days <= JANELA_DUPLICIDADE_QIVE_DIAS)
        ]
        sub = g.iloc[perto]
        if len(sub) > 1 and not set(sub["id_nf"]) <= vistos:
            _reg_nf(sub, f"Suspeita: mesmo emitente, destinatário e valor em até {JANELA_DUPLICIDADE_QIVE_DIAS} dias (nºs diferentes)", "Média")

    lanc_idx = lanc.set_index("id_lanc")

    def _reg_lanc(ids, tipo, prioridade):
        gid = _novo_grupo()
        for id_lanc in ids:
            l = lanc_idx.loc[id_lanc]
            regs.append({
                "grupo": gid, "base": "Conta Azul", "tipo_duplicidade": tipo, "prioridade": prioridade,
                "linha_arquivo": l["linha_arquivo"], "data": l["data"], "nome": l["fornecedor"] or "",
                "documento": ", ".join(f"NF {n}" for n in l["nfs_citadas"]), "descricao": l["descricao"],
                "valor": l["valor"], "status": l["situacao"],
            })

    lanc_dup: set = set()
    if not conc.empty:
        for (ids_nf, parcela), g in conc.groupby(["ids_nf", "parcela"]):
            if len(g) < 2:
                continue
            fracionado = parcela == "Única" and (g["causa_provavel"].str.startswith("Pagamento fracionado")).all()
            if not fracionado:
                _reg_lanc(g["id_lanc"], f"Mesma NF ({g['numeros_nf'].iloc[0]}) e parcela {parcela} paga mais de uma vez", "Alta")
                lanc_dup |= set(g["id_lanc"])

    candidatos = lanc[~lanc["origem"].map(_sem_acento).str.contains("transfer|saldo") & (lanc["valor"] != 0)]
    chave_ident = ["data", "descricao", "valor", "conta", "fornecedor", "categoria"]
    for _, g in candidatos.groupby(chave_ident, dropna=False):
        if len(g) > 1 and not set(g["id_lanc"]) <= lanc_dup:
            prioridade = "Baixa" if g["valor"].abs().max() < 20 else "Média"
            _reg_lanc(g["id_lanc"], f"Lançamento idêntico repetido {len(g)}x (mesma data, descrição, valor e conta)", prioridade)

    return pd.DataFrame(regs)


def _anotar_bases(nfs: pd.DataFrame, lanc: pd.DataFrame, vinculos: pd.DataFrame, conc: pd.DataFrame,
                  falta_ca: pd.DataFrame, falta_qive: pd.DataFrame, dup: pd.DataFrame,
                  sem_etiqueta: pd.DataFrame, nao_manif: pd.DataFrame, mes: pd.Period) -> Tuple[pd.DataFrame, pd.DataFrame]:
    nfs = nfs.copy()
    lanc = lanc.copy()
    nfs["etiquetada"] = np.where(nfs["id_nf"].isin(sem_etiqueta["id_nf"]), "Não", "Sim")
    situ_manif = nao_manif.set_index("id_nf")["situacao_manifestacao"]
    nfs["situacao_manifestacao"] = nfs["id_nf"].map(situ_manif).fillna("Manifestação conclusiva")
    nfs["no_mes_referencia"] = np.where(nfs["mes"] == mes, "Sim", "Não")

    if not vinculos.empty and not lanc.empty:
        linhas_por_nf = vinculos.merge(lanc[["id_lanc", "linha_arquivo"]], on="id_lanc").groupby("id_nf")["linha_arquivo"].apply(
            lambda s: ", ".join(str(x) for x in sorted(s))
        )
        nfs["linhas_conta_azul"] = nfs["id_nf"].map(linhas_por_nf).fillna("")
    else:
        nfs["linhas_conta_azul"] = ""
    div_nf = set()
    if not conc.empty:
        for ids in conc.loc[conc["resultado"] != "OK", "ids_nf"]:
            div_nf |= set(ids.split(", "))
    falta_ca_sit = falta_ca.set_index("id_nf")["situacao"] if not falta_ca.empty else pd.Series(dtype=str)
    dup_nf_linhas = set(dup.loc[dup["base"] == "Qive", "linha_arquivo"]) if not dup.empty else set()

    res = []
    for r in nfs.itertuples(index=False):
        partes = []
        if r.id_nf in div_nf:
            partes.append("Divergência de valor")
        elif r.linhas_conta_azul:
            partes.append("Conciliada")
        elif r.id_nf in falta_ca_sit.index:
            partes.append(f"Falta no Conta Azul — {falta_ca_sit[r.id_nf]}")
        elif r.no_mes_referencia == "Não":
            partes.append("Fora do mês de referência — sem pagamento no extrato")
        if r.linha_arquivo in dup_nf_linhas:
            partes.append("Duplicidade")
        res.append(" | ".join(partes))
    nfs["resultado_cruzamento"] = res

    if not vinculos.empty and not nfs.empty:
        ligados = vinculos.merge(nfs[["id_nf", "numero", "linha_arquivo"]], on="id_nf")
        ligados["numero"] = ligados["numero"].map(lambda x: "" if pd.isna(x) else str(int(x)))
        ligados["linha_arquivo"] = ligados["linha_arquivo"].astype(str)
        nums_por_lanc = ligados.groupby("id_lanc").agg(
            nfs_vinculadas=("numero", ", ".join), linhas_qive=("linha_arquivo", ", ".join)
        )
        lanc = lanc.merge(nums_por_lanc, left_on="id_lanc", right_index=True, how="left")
        lanc[["nfs_vinculadas", "linhas_qive"]] = lanc[["nfs_vinculadas", "linhas_qive"]].fillna("")
    else:
        lanc["nfs_vinculadas"] = ""
        lanc["linhas_qive"] = ""
    res_conc = conc.set_index("id_lanc")["resultado"] if not conc.empty else pd.Series(dtype=str)
    falta_sit = falta_qive.set_index("id_lanc")["prioridade"] if not falta_qive.empty else pd.Series(dtype=str)
    dup_lanc_linhas = set(dup.loc[dup["base"] == "Conta Azul", "linha_arquivo"]) if not dup.empty else set()
    res = []
    for r in lanc.itertuples(index=False):
        partes = []
        if r.id_lanc in res_conc.index:
            partes.append("Conciliado" if res_conc[r.id_lanc] == "OK" else "Divergência de valor")
        elif r.id_lanc in falta_sit.index:
            partes.append(f"Falta no Qive ({falta_sit[r.id_lanc]})")
        else:
            partes.append(f"Fora do escopo — {r.motivo_escopo}")
        if r.linha_arquivo in dup_lanc_linhas:
            partes.append("Duplicidade")
        res.append(" | ".join(partes))
    lanc["resultado_cruzamento"] = res
    return nfs, lanc


def executar_conciliacao_fiscal(
    qive_bruto: pd.DataFrame,
    conta_azul_bruto: pd.DataFrame,
    mes_referencia: Optional[str] = None,
    data_referencia: Optional[pd.Timestamp] = None,
) -> ResultadoConciliacaoFiscal:
    nfs = normalizar_qive(qive_bruto)
    lanc = normalizar_conta_azul(conta_azul_bruto)
    if lanc["data"].notna().sum() == 0:
        raise ValueError("Extrato Conta Azul sem datas de movimento válidas.")

    mes = pd.Period(mes_referencia, freq="M") if mes_referencia else lanc["data"].dt.to_period("M").mode().iloc[0]
    lanc_mes = lanc[lanc["data"].dt.to_period("M") == mes].copy()
    fim_periodo = mes.end_time.normalize()

    raiz_propria = nfs["cnpj_destinatario"].dropna().map(_raiz_cnpj).mode()
    raiz_propria = raiz_propria.iloc[0] if not raiz_propria.empty else None
    raizes_qive = set(nfs["raiz_emitente"].dropna())
    lanc_mes = _classificar_escopo(lanc_mes, raizes_qive, raiz_propria)

    sem_etiqueta, nao_manif = analisar_status_qive(nfs, data_referencia)

    vinculos = _cruzar(nfs, lanc_mes)
    conc = _montar_conciliados(nfs, lanc_mes, vinculos)
    nfs_mes = nfs[nfs["mes"] == mes]
    falta_ca = _falta_conta_azul(nfs_mes, set(vinculos["id_nf"]), conc, nfs, lanc_mes, fim_periodo)
    emissoes_validas = nfs["emissao"].dropna()
    inicio_qive = emissoes_validas.min().normalize() if not emissoes_validas.empty else pd.NaT
    qive_fim = emissoes_validas.max() if not emissoes_validas.empty else pd.NaT
    falta_qive = _falta_qive(lanc_mes, set(vinculos["id_lanc"]), inicio_qive)
    _sugerir_por_valor(falta_ca, falta_qive, nfs, set(vinculos["id_nf"]))
    divergencias = conc[conc["resultado"] != "OK"].copy() if not conc.empty else conc
    dup = _duplicidades(nfs, lanc_mes, conc)

    nfs_anot, lanc_anot = _anotar_bases(
        nfs, lanc_mes, vinculos, conc, falta_ca, falta_qive, dup, sem_etiqueta, nao_manif, mes
    )

    nfs_mes_validas = nfs_mes[~nfs_mes["cancelada"] & ~nfs_mes["sem_pagamento_esperado"]]
    meta = {
        "mes_referencia": mes,
        "qive_inicio": inicio_qive,
        "qive_fim": qive_fim,
        "qive_total": len(nfs),
        "qive_mes_total": len(nfs_mes),
        "qive_mes_validas": len(nfs_mes_validas),
        "qive_mes_conciliadas": int(nfs_mes_validas["id_nf"].isin(vinculos["id_nf"]).sum()),
        "ca_inicio": lanc_mes["data"].min(),
        "ca_fim": lanc_mes["data"].max(),
        "ca_total": len(lanc),
        "ca_mes_total": len(lanc_mes),
        "ca_fora_mes": len(lanc) - len(lanc_mes),
        "ca_escopo": int((lanc_mes["escopo"] != "fora").sum()),
        "ca_escopo_conciliados": int(lanc_mes.loc[lanc_mes["escopo"] != "fora", "id_lanc"].isin(vinculos["id_lanc"]).sum()),
        "ca_nfs_mes_anterior": int((conc["mes_nf"] < mes).sum()) if not conc.empty else 0,
        "data_referencia": pd.Timestamp(data_referencia or pd.Timestamp.today()),
    }
    return ResultadoConciliacaoFiscal(
        nfs=nfs_anot,
        lancamentos=lanc_anot,
        vinculos=vinculos,
        sem_etiqueta=sem_etiqueta,
        nao_manifestadas=nao_manif,
        falta_conta_azul=falta_ca,
        falta_qive=falta_qive,
        divergencias=divergencias,
        duplicidades=dup,
        conciliados=conc,
        mes_referencia=mes,
        metadados=meta,
    )
