"""
Plano de Contas Analítico — Conciliação de Regime de Caixa (FP&A).
Fonte única do de-para Código → Conta Analítica e constantes das regras de auditoria.
"""
from typing import Dict, List

PLANO_CONTAS_ANALITICO: Dict[str, str] = {
    "10901": "10901 - NF Estoque - Materia prima",
    "10902": "10902 - NF Estoque - Embalagens",
    "10601": "10601 - NF Estoque - Produtos revenda",
    "12901": "12901 - NF 1.200 Compra Máquinas e Equipamentos",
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
    "00023": "00023 - NF Devoluções/Estornos de venda",
    "41607": "41607 - NF Marketing digital - Google",
    "41608": "41608 - NF Marketing digital - Facebook",
}

CONTAS_RECEBIMENTO: List[str] = ["10401", "10402", "10403", "10404", "10405"]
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

SEMENTE_FORNECEDORES_RECORRENTES: List[str] = [
    "Tangerino", "Conta Azul", "Microsoft", "Onedrive", "RH Pro", "Solides",
    "CBA", "Acronis", "KingHost", "Informec", "Tapo", "Amazon", "Apple",
    "Canva", "Diamix", "Edrone", "eNext", "Google", "Increazy", "Intelipost",
    "MGT", "Octadesk", "RD Station", "Reclame Aqui", "Semrush", "Yotpo",
    "Zendesk", "Fagron", "Registro.br", "Linx", "Taboola", "Cloudflare", "AWS",
]
PREFIXOS_RECORRENTES: List[str] = ["PJ ", "PROVISÃO", "PROVISAO"]

# --- Classificação Ax (auto a partir do extrato Conta Azul) ---
# Prioridade de match: TECH → MKT → 3OS
CHAVES_AX_TECH: List[str] = [
    "Tangerino",
    "Conta Azul",
    "Microsoft Onedrive",
    "Microsoft",
    "Onedrive",
    "RH Pro Solides",
    "RH Pro",
    "Solides",
    "CBA Acronis",
    "Acronis",
    "CBA",
    "KingHost",
    "Informec",
    "Tapo Link",
    "Tapo",
]

CHAVES_AX_MKT: List[str] = [
    "Amazon",
    "Apple",
    "Canva",
    "Diamix",
    "Edrone",
    "eNext",
    "Google",
    "Increazy",
    "Intelipost",
    "MGT",
    "Micheli Sichieri",
    "Octadesk",
    "Organisys Bling",
    "Organisys",
    "Bling",
    "RD Station",
    "Reclame Aqui",
    "SAMUEL MARTINS DELFIM",
    "Semrush",
    "Yotpo",
    "Zendesk Chat",
    "Zendesk Suporte",
    "Zendesk",
    "CODECODE",
    "PROVISÃO de Pagamento Facebook",
    "PROVISAO de Pagamento Facebook",
    "PJ Savio Melo",
    "PJ Ryan Carlos",
    "Prestação de Serviços - André",
    "Prestacao de Servicos - Andre",
    "Prestação de Serviços - Renato",
    "Prestacao de Servicos - Renato",
    "Fagron Tech",
    "Fagron",
    "Registro.br",
]

CHAVES_AX_3OS: List[str] = [
    "PJ Fabio Barcelos",
    "PJ Wallace Engracio",
    "Linx",
    "PROVISÃO de Pagamento Facebook - junho",
    "Nação Digital",
    "Nacao Digital",
    "Gocache",
    "Taboola",
    "PROVISÃO Pagamento de Dividendos",
    "PROVISAO Pagamento de Dividendos",
    "PJ Jessica Soares",
    "Social Media - Marina Mel",
    "All win Core",
    "VIDA FITNESS",
    "Micheli Influenciadora",
    "Flyfar",
    "Agencia Mit",
    "Kommo",
    "PROVISÃO de Pagamento Google",
    "PROVISAO de Pagamento Google",
    "Blue",
    "Secret Senses",
    "Syncwith",
    "Facebook",
    "100 Candi",
    "100candi",
    "Mulher em forma",
    "Pandavideo",
    "PJ Lucas Cota",
    "PJ Matheus Medeiros",
    "PJ Jefferson Mattos",
    "Active Campaign",
    "PJ Thiago Rocha",
    "PJ Luiza Moura",
    "PJ Flavia Emanuele",
    "Sagicapri",
    "Pónto a Ponto",
    "Ponto a Ponto",
    "DevzApp",
    "Pedbot",
    "Cloudflare",
    "Botconversas",
    "Stape",
    "linhadebeleza",
    "Knowhost",
    "Eficácia.far.br",
    "Eficacia.far.br",
    "Sqare",
    "SquareSpace",
    "Amasty",
    "Twilio",
    "TWILO",
    "PJ Elisangela",
    "Alysson Hugo",
    "Pedido Pago",
    "Fagron Tec",
    "Mobi Pharma",
    "Caixa Biel",
    "Rayssa Alves",
    "Make",
    "Polly Takao",
    "Cartão Visa",
    "Cartao Visa",
    "Sanfer Golden Circle",
    "DOMDIGITA",
    "EDUZZ",
    "Claude AI",
    "DeeVid",
    "flexirenew",
    "sleepyshot",
    "farmaciaeficacia",
    "Renato Pereira",
    "Bras Climatização",
    "Bras Climatizacao",
    "Oxigás",
    "Oxigas",
    "Ddtiza",
    "Núcleo de Segurança",
    "Nucleo de Seguranca",
    "CDL",
    "Anfarmag",
    "Concil conciliadora",
    "Concil",
    "Domine recarga",
    "Domine Informatica",
    "Cesmor",
    "Contrei",
    "Vital",
]

MARCADORES_TRANSFERENCIA: List[str] = [
    "Transferência",
    "Transferencia",
    "TRANSFERENCIA",
    "TRANSFERÊNCIA",
]


def classificar_grupo_ax(descricao: str) -> str | None:
    """
    Classifica descrição/fornecedor em AX_TECH, AX_MKT ou AX_3OS.
    Prioridade: TECH → MKT → 3OS. Retorna None se não houver match.
    """
    rotulo = rotulo_canonico_ax(descricao)
    if rotulo is None:
        return None
    # Reclassifica pelo grupo da chave canônica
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
    Retorna a chave CHAVES_AX_* que deu match (ex.: 'Conta Azul', 'Tangerino').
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
    import re

    if categoria is None or (isinstance(categoria, float) and str(categoria) == "nan"):
        return ""
    texto = str(categoria).strip()
    match = re.match(r"^(\d{5})", texto)
    if match:
        return match.group(1)
    match_alt = re.search(r"(\d{5})", texto)
    return match_alt.group(1) if match_alt else ""
