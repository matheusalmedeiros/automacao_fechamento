"""
Plano de Contas Analítico — Conciliação de Regime de Caixa (FP&A).
Fonte única do de-para Código → Conta Analítica e constantes das regras de auditoria.

Listas Ax / sementes de recorrência vêm de config/business_rules.local.json
(se existir) ou de config/business_rules.example.json (público / CI).
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Dict, List, Tuple

PLANO_CONTAS_ANALITICO: Dict[str, str] = {
    "10901": "10901 - NF Estoque - Materia prima",
    "10902": "10902 - NF Estoque - Embalagens",
    "10903": "10903 - Material de Laboratório / Vidrarias",
    "10601": "10601 - NF Estoque - Produtos revenda",
    "12901": "12901 - NF 1.200 Compra Máquinas e Equipamentos",
    "13201": "13201 - Computadores e Periféricos",
    "10401": "10401 - Recebimento Clientes - Manipulação",
    "10404": "10404 - Recebimento Clientes - Manipulação e industrializado",
    "10405": "10405 - Recebimento Clientes - Não identificados",
    "10403": "10403 - Recebimento Clientes - Outros",
    "10402": "10402 - Recebimento Clientes - Industrializado",
    "41234": "41234 - NF - CSP - Terceiros PJ (Áreas Técnicas)",
    "11001": "11001 - Retiradas (Dividendos) - Adiantamento Sócios",
    "20410": "20410 - ISS",
    "20001": "20001 - Salários a pagar",
    "41713": "41713 - Taxa de cartão",
    "20003": "20003 - INSS",
    "41413": "41413 - Honorários dos Sócios",
    "11201": "11201 - IRPJ",
    "41709": "41709 - Taxa antecipação de recebíveis",
    "11801": "11801 - CSLL",
    "41701": "41701 - Juros sobre empréstimos passivos",
    "41517": "41517 - Despesa Estorno de pagamento (Saída)",
    "41426": "41426 - NF Reembolso",
    "20005": "20005 - FGTS a pagar",
    "20004": "20004 - IRRF sobre salários a pagar",
    "41615": "41615 - NF Marketing digital - Afiliados",
    "41219": "41219 - CSP - Rescisões",
    "20402": "20402 - ICMS",
    "41497": "41497 - Bens de pequeno valor",
    "41404": "41404 - Contabilidade",
    "20101": "20101 - Férias a pagar",
    "40401": "40401 - Rendimento de aplicações financeiras",
    "20604": "20604 - CSRF a pagar",
    "41806": "41806 - IOF",
    "20605": "20605 - IRRF serviços tomados",
    "20413": "20413 - TFS - Taxa de Fiscalização Sanitária",
    "41499": "41499 - Outras Despesas Operacionais",
    "20608": "20608 - ISS Retido a Pagar",
    "41702": "41702 - Juros e multas tributos em atraso",
    "41416": "41416 - Taxas Bancárias e Financeiras",
    "40934": "40934 - Seguro de motoboy",
    "41215": "41215 - CSP - Bonificação - Folha",
    "41220": "41220 - CSP - Seguro de vida",
    "41222": "41222 - CSP - Vale alimentação",
    "41235": "41235 - Cesta Básica",
    "41602": "41602 - Prêmio",
    "20301": "20301 - Pró-labore a pagar",
    "41224": "41224 - CSP - Vale transporte",
    "41044": "41044 - Serviços de tecnologia",
    "41405": "41405 - Jurídico",
    "41406": "41406 - Consultorias",
    "41414": "41414 - NF Manutenção de equipamentos",
    "41434": "41434 - Manutenção - Impressora",
    "41504": "41504 - Segurança",
    "41514": "41514 - Domínio internet",
    "41515": "41515 - Drive em nuvem",
    "41516": "41516 - Conciliadora Cartões",
    "41603": "41603 - NF Agência de marketing",
    "41401": "41401 - Água e esgoto",
    "41402": "41402 - NF Energia",
    "41403": "41403 - Telefone",
    "41502": "41502 - NF Aluguel",
    "41503": "41503 - Condomínio",
    "41506": "41506 - Internet",
    "41501": "41501 - Certificado digital",
    "41505": "41505 - Seguros",
    "41604": "41604 - NF Marketing",
    "20201": "20201 - Salário a pagar 13°",
    "20202": "20202 - INSS 13° a pagar",
    "20203": "20203 - FGTS 13° a pagar",
    "20609": "20609 - INSS Retido a Pagar",
    "21001": "21001 - Empréstimos / Financiamentos (Entrada)",
    "21004": "21004 - Empréstimos / Financiamentos (Amortização)",
    "41217": "41217 - Medicina e Segurança do Trabalho",
    "41227": "41227 - Seguro de Estagiários",
    "41231": "41231 - Cursos e Treinamentos",
    "41236": "41236 - Seguro Motoqueiros",
    "41417": "41417 - Tarifa Bancária PIX",
    "41423": "41423 - Associação / União Magistral",
    "41433": "41433 - Manutenção Predial / Instalações",
    "41438": "41438 - Serviços Técnicos / Análises (Limnos)",
    "41439": "41439 - Anuidade CRF Empresarial",
    "41441": "41441 - Taxa Polícia Federal (CLF / Antidrogas)",
    "41443": "41443 - Plataforma Digital / Assinaturas",
    "41511": "41511 - Confraternizações",
    "90031": "90031 - Férias (Rescisão/Provisão)",
    "90049": "90049 - Rescisões Trabalhistas",
    "00023": "00023 - NF Devoluções/Estornos de venda",
    "41607": "41607 - NF Marketing digital - Google",
    "41608": "41608 - NF Marketing digital - Facebook",
    "13001": "13001 - NF Imob. Compra Móveis e Utensílios",
    "13401": "13401 - NF Imob. Benfeitorias em bens de terceiros",
    "20407": "20407 - PIS",
    "20409": "20409 - Cofins",
    "20412": "20412 - TFLF - Taxa de Fiscalização de Localização e Funcionamento",
    "21002": "21002 - BDMG - Amortização Empréstimo 348369 - CP",
    "21003": "21003 - Amortização Empréstimo BB",
    "21501": "21501 - BDMG - Amortização Empréstimo 35338422",
    "40403": "40403 - IRRF sobre Receitas Financeiras",
    "41045": "41045 - NF Frete Total Express",
    "41046": "41046 - NF Frete Mandae",
    "41047": "41047 - ICMS - Diferencial de Alíquotas",
    "41201": "41201 - CSP - Adiantamento de Salários",
    "41216": "41216 - CSP - Contribuição Sindical",
    "41218": "41218 - CSP - Plano de saúde",
    "41221": "41221 - CSP - Uniformes",
    "41232": "41232 - NF Fagron Tec - CSP - Software para produção",
    "41237": "41237 - CSP - Rescisões - FGTS",
    "41408": "41408 - Deslocamento",
    "41409": "41409 - Viagens",
    "41411": "41411 - Estacionamento",
    "41412": "41412 - Combustível",
    "41415": "41415 - Manutenção de equipamentos (Exceto Laboratório)",
    "41419": "41419 - NF Frete Correios",
    "41420": "41420 - Assessoria em TI",
    "41424": "41424 - Análise Laboratório",
    "41425": "41425 - Itens Elétricos",
    "41428": "41428 - NF Transportadora (Compra de insumos e revenda)",
    "41429": "41429 - Aluguel de moto",
    "41432": "41432 - NF Manutenção de equipamentos de laboratório",
    "41435": "41435 - Dedetizadora",
    "41436": "41436 - Oxigás",
    "41440": "41440 - NF Freelancer (Áreas Técnicas)",
    "41442": "41442 - Vestimenta de Laboratório",
    "41498": "41498 - Despesas não dedutíveis",
    "41507": "41507 - Assinaturas",
    "41509": "41509 - Cozinha - Limpeza",
    "41512": "41512 - Material de escritório",
    "41513": "41513 - Gráfica (Exceto para Publicidade ou Marketing)",
    "41605": "41605 - NF Marketing com profissionais de saúde",
    "41612": "41612 - NF Marketing digital - Blue",
    "41613": "41613 - NF Marketing digital - Serviços",
    "41614": "41614 - NF Marketing digital - Influenciadores",
    "41617": "41617 - NF Expresso (motoboys)",
    "41618": "41618 - NF Marketing Digital - Fixo",
    "41619": "41619 - NF Marketing Digital - Variável",
    "41621": "41621 - Marketing (Sem NF)",
    "41622": "41622 - Software Logística",
    "41703": "41703 - Juros outros",
    "41811": "41811 - Outros impostos, taxas e emolumentos",
    "90064": "90064 - DSP - Salários",
    "90065": "90065 - DSP - Ajuda de Custo",
}


def gerar_row_hash(
    mes_ano: str,
    origem: str,
    data_pagamento: str,
    codigo_conta: str,
    centro_custo: str,
    valor: float,
    *,
    seq: int = 0,
    ref_id: str = "",
) -> str:
    """Hash determinístico SHA-256 (24 hex chars) padronizado para Excel e API."""
    val_num = round(float(valor or 0.0), 2)
    if abs(val_num) < 0.005:
        val_num = 0.0
    payload = "|".join([
        str(mes_ano or "").strip(),
        str(origem or "").strip(),
        str(data_pagamento or "").strip()[:10],
        str(codigo_conta or "").strip(),
        str(centro_custo or "").strip(),
        f"{val_num:.2f}",
        str(ref_id or "").strip(),
        str(int(seq)),
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]

CONTAS_RECEBIMENTO: List[str] = ["10401", "10402", "10403", "10404", "10405"]
# Recebimento de clientes de manipulação e de revenda (exclui outros e não identificados)
CONTAS_RECEBIMENTO_MANIPULACAO_REVENDA: List[str] = ["10401", "10402", "10404"]
CONTAS_ESTORNO: List[str] = ["41517", "00023"]
CONTAS_IMOBILIZADO: List[str] = ["12901"]
CONTA_BPV: str = "41497"

LIMITE_IMOBILIZADO: float = 1200.0
LIMIAR_VARIACAO_PCT: float = 0.30
LIMIAR_VARIACAO_ABS: float = 2000.0
LIMITE_ALTO_RISCO: float = 7500.0
TOLERANCIA_ZERAMENTO: float = 0.01

JANELA_RECORRENCIA_MESES: int = 3
MIN_APARICOES_RECORRENCIA: int = 2

_CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
_LOCAL_RULES = _CONFIG_DIR / "business_rules.local.json"
_EXAMPLE_RULES = _CONFIG_DIR / "business_rules.example.json"


def _carregar_regras_negocio() -> dict:
    """Preferência: local (uso diário) → example (GitHub / CI)."""
    caminho = _LOCAL_RULES if _LOCAL_RULES.exists() else _EXAMPLE_RULES
    if not caminho.exists():
        return {
            "semente_fornecedores_recorrentes": [],
            "prefixos_recorrentes": ["PJ ", "PROVISÃO", "PROVISAO"],
            "chaves_ax_tech": [],
            "chaves_ax_mkt": [],
            "chaves_ax_3os": [],
        }
    with caminho.open(encoding="utf-8") as f:
        return json.load(f)


_regras = _carregar_regras_negocio()

SEMENTE_FORNECEDORES_RECORRENTES: List[str] = list(
    _regras.get("semente_fornecedores_recorrentes") or []
)
PREFIXOS_RECORRENTES: List[str] = list(
    _regras.get("prefixos_recorrentes") or ["PJ ", "PROVISÃO", "PROVISAO"]
)
CHAVES_AX_TECH: List[str] = list(_regras.get("chaves_ax_tech") or [])
CHAVES_AX_MKT: List[str] = list(_regras.get("chaves_ax_mkt") or [])
CHAVES_AX_3OS: List[str] = list(_regras.get("chaves_ax_3os") or [])

MARCADORES_TRANSFERENCIA: List[str] = [
    "Transferência",
    "Transferencia",
    "TRANSFERENCIA",
    "TRANSFERÊNCIA",
]

# Catálogo único (semente + Ax) para agrupar fornecedores no Bloco 4.
# Ordem: mais longos primeiro, para "PROVISÃO de Pagamento Google" ganhar de "Google".
_CATALOGO_FORNECEDORES_RAW: List[str] = []
_vistos_catalogo: set = set()
for _nome in (
    SEMENTE_FORNECEDORES_RECORRENTES
    + CHAVES_AX_TECH
    + CHAVES_AX_MKT
    + CHAVES_AX_3OS
):
    _chave = str(_nome).strip()
    if not _chave:
        continue
    _lower = _chave.lower()
    if _lower in _vistos_catalogo:
        continue
    _vistos_catalogo.add(_lower)
    _CATALOGO_FORNECEDORES_RAW.append(_chave)

CATALOGO_FORNECEDORES: List[Tuple[str, str]] = sorted(
    [(n.lower(), n) for n in _CATALOGO_FORNECEDORES_RAW],
    key=lambda t: len(t[0]),
    reverse=True,
)
SEMENTE_CHAVES_LOWER: set = {s.lower() for s in SEMENTE_FORNECEDORES_RECORRENTES if s}

_MESES_PT = (
    r"janeiro|fevereiro|mar[cç]o|abril|maio|junho|julho|agosto|"
    r"setembro|outubro|novembro|dezembro|"
    r"jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez"
)
# Remove trechos de competência embutidos na descrição (evita fragmentar o mesmo fornecedor).
_RE_DATA_DESCRICAO = re.compile(
    rf"(?:"
    rf"\bref\.?\s*(?:a\s+)?(?:{_MESES_PT})(?:\s*/\s*\d{{2,4}})?"
    rf"|\breferente\s+(?:a\s+)?(?:{_MESES_PT})(?:\s*/\s*\d{{2,4}})?"
    rf"|\b(?:{_MESES_PT})\s*/\s*\d{{2,4}}"
    rf"|\b\d{{1,2}}\s*/\s*\d{{2,4}}"
    rf")",
    re.IGNORECASE,
)
_RE_ESPACOS = re.compile(r"\s+")
_RE_SEPARADORES_SOLOS = re.compile(r"[\-_/|]+")


def limpar_datas_descricao(texto: str) -> str:
    """Remove referências a mês/ano da descrição antes de normalizar a chave."""
    if not texto:
        return ""
    s = _RE_DATA_DESCRICAO.sub(" ", str(texto))
    s = _RE_SEPARADORES_SOLOS.sub(" ", s)
    s = _RE_ESPACOS.sub(" ", s).strip(" -_/|")
    return s


def resolver_chave_fornecedor(descricao: str) -> Tuple[str, str]:
    """
    Resolve chave de agrupamento + rótulo de exibição para o Bloco 4.

    1) Match no catálogo (semente + Ax) → chave/rótulo canônicos.
    2) Senão, limpa datas embutidas e normaliza o texto restante.
    """
    if descricao is None or (isinstance(descricao, float) and str(descricao) == "nan"):
        return "", ""
    bruto = str(descricao).strip()
    if not bruto:
        return "", ""

    texto = _RE_ESPACOS.sub(" ", bruto).strip().lower()
    for chave_lower, rotulo in CATALOGO_FORNECEDORES:
        if chave_lower in texto:
            return chave_lower, rotulo

    limpo = limpar_datas_descricao(bruto)
    chave = _RE_ESPACOS.sub(" ", limpo).strip().lower()
    if not chave:
        chave = texto
    rotulo = limpo.strip() if limpo.strip() else bruto.strip()
    return chave, rotulo


def classificar_grupo_ax(descricao: str) -> str | None:
    """
    Classifica descrição/fornecedor em AX_TECH, AX_MKT ou AX_3OS.
    Prioridade: TECH → MKT → 3OS. Retorna None se não houver match.
    """
    rotulo = rotulo_canonico_ax(descricao)
    if rotulo is None:
        return None
    texto = rotulo.lower()
    for chave in CHAVES_AX_TECH:
        if chave.lower() == texto:
            return "AX_TECH"
    for chave in CHAVES_AX_MKT:
        if chave.lower() == texto:
            return "AX_MKT"
    for chave in CHAVES_AX_3OS:
        if chave.lower() == texto:
            return "AX_3OS"
    return None


def rotulo_canonico_ax(descricao: str) -> str | None:
    """
    Retorna a chave CHAVES_AX_* que deu match.
    Prioridade TECH → MKT → 3OS (primeira chave que contains).
    """
    if descricao is None or (isinstance(descricao, float) and str(descricao) == "nan"):
        return None
    texto = str(descricao).strip().lower()
    if not texto:
        return None
    for chave in CHAVES_AX_TECH:
        if chave.lower() in texto:
            return chave
    for chave in CHAVES_AX_MKT:
        if chave.lower() in texto:
            return chave
    for chave in CHAVES_AX_3OS:
        if chave.lower() in texto:
            return chave
    return None


def resolver_conta_analitica(codigo: str) -> str:
    """Retorna o rótulo analítico do código ou fallback com o próprio código."""
    codigo_limpo = str(codigo).strip()
    return PLANO_CONTAS_ANALITICO.get(
        codigo_limpo,
        f"{codigo_limpo} - NAO_MAPEADO",
    )


def extrair_codigo_conta(categoria: str) -> str:
    """Extrai o código numérico (5 dígitos) do início da string de categoria."""
    if categoria is None or (isinstance(categoria, float) and str(categoria) == "nan"):
        return ""
    texto = str(categoria).strip()
    match = re.match(r"^(\d{5})", texto)
    if match:
        return match.group(1)
    match_alt = re.search(r"(\d{5})", texto)
    return match_alt.group(1) if match_alt else ""
