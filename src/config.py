"""
Módulo de Configuração (config.py)
Responsabilidade: Centralizar dicionários de categorização (De-Para), caminhos de diretórios
e constantes operacionais. Mantém a arquitetura limpa e evita hardcoding no projeto.
"""

import os
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv

load_dotenv()

# --- CONFIGURAÇÕES DE DIRETÓRIOS ---
BASE_DIR: Path = Path(__file__).resolve().parent.parent
PATHS: Dict[str, str] = {
    "RAW": os.path.join(BASE_DIR, "data", "raw"),
    "PROCESSED": os.path.join(BASE_DIR, "data", "processed"),
    "LOGS": os.path.join(BASE_DIR, "logs")
}

# --- REGRAS DE NEGÓCIO DO FCERTA ---
FILIAIS_VALIDAS: List[int] = [2, 4, 5, 11, 12, 13, 25, 30, 35, 37, 38, 55, 86]
DE_PARA_FILIAIS: Dict[int, int] = {14: 11}  # Filial Televendas soma-se à filial 11

NOMES_FILIAIS: Dict[int, str] = {
    2: "Brasil",
    4: "Entrega",
    5: "Amostras",
    11: "Tele Vendas",
    12: "Filial 12",
    13: "Site",
    25: "Bernardo Monteiro",
    30: "Santa Inês",
    35: "Filial 35",
    37: "Life Center",
    38: "Drogaria",
    55: "Contagem",
    86: "Curitiba",
}

# Filiais ativas na matriz de fechamento (exclui filiais administrativas/inativas)
FILIAIS_PROCESSAMENTO: List[int] = [f for f in FILIAIS_VALIDAS if f in NOMES_FILIAIS and f not in (12, 35)]

# Lojas internas/técnicas: ficam no CMV/matriz, não nos gráficos de comparação da rede
LOJAS_OCULTAS_GRAFICOS = frozenset({"Drogaria", "Amostras", "Entrega"})

# Taxa de impostos sobre venda (configurável via .env)
TAXA_IMPOSTO_VENDA: float = float(os.getenv("TAXA_IMPOSTO_VENDA", "0.1753"))

# Marca exibida no dashboard (defina no .env local; defaults genéricos para portfólio)
APP_BRAND_NAME: str = os.getenv("APP_BRAND_NAME", "Fechamento Financeiro")
APP_BRAND_SUBTITLE: str = os.getenv(
    "APP_BRAND_SUBTITLE", "Painel executivo · FCERTA + Caixa"
)
APP_BRAND_INITIALS: str = os.getenv("APP_BRAND_INITIALS", "FF")

# Transferências internas Conta Azul (excluídas dos totais de receita/despesa realizada)
CHAVES_TRANSFERENCIA: List[str] = [
    "Transferência de Entrada",
    "Transferencia de Entrada",
    "Transferência de Saída",
    "Transferencia de Saida",
    "Transferência entre Contas",
    "Transferencia entre Contas",
]

# --- DE-PARA DE CATEGORIAS CONTA AZUL PARA DRE GERENCIAL (Mapeamento Padrão Ouro) ---
MAPA_CONTA_AZUL: Dict[str, List[str]] = {
    # 1. RECEITAS
    "RECEITA_OPERACIONAL_BRUTA": ["10401", "10402", "10403", "10404", "10405"],

    # 2. GASTOS VARIÁVEIS MATERIAIS
    "CMV_MATERIAIS": ["10601"],
    "CSP_MATERIAIS": ["10901", "10902", "10903"],

    # 3. DESPESAS VARIÁVEIS
    "MARKETING_DIGITAL": ["41607", "41608", "41612", "41613", "41614", "41615", "41618", "41619"],
    "IMPOSTOS_SOBRE_VENDA": ["20402", "20407", "20409", "20410", "20412", "20413", "20604", "20605", "20608", "41047", "41806", "41811"],
    "DESPESAS_POSTAIS": ["41046", "41419"],
    "COMISSAO_SOBRE_VENDAS": ["41602"],
    "TAXA_CARTAO_CREDITO": ["41713", "41516"],
    "MARKETING_PARCEIROS": ["41603", "41605", "41621"],
    "DEVOLUCOES": ["00023", "41517"],

    # 4. GASTOS FIXOS
    "DESPESAS_PESSOAL": ["20001", "20101", "20201", "20301", "41201", "41215", "41219", "41231", "41237", "41413", "41511", "90031", "90049", "90064"],
    "ENCARGOS_PESSOAL": ["20003", "20004", "20005", "20202", "20203", "20609", "41216", "41217", "41218", "41220", "41221", "41222", "41224", "41227", "41235"],
    "SERVICOS_TERCEIROS": ["41044", "41232", "41234", "41404", "41405", "41406", "41420", "41423", "41424", "41438", "41440", "41443", "41514", "41515"],
    "ALUGUEL_AGUA_LUZ_TELEFONE": ["41401", "41402", "41403", "41502", "41503", "41504", "41505", "41506"],
    "PROVISAO_SALARIO_FGTS_INSS": ["20102", "20103"],
    "DESPESAS_TRANSPORTE": ["40934", "41045", "41236", "41408", "41409", "41411", "41412", "41428", "41429", "41617", "41622"],
    "DESPESAS_GERAIS": ["41414", "41415", "41425", "41426", "41432", "41433", "41434", "41435", "41436", "41439", "41441", "41442", "41501", "41507", "41509", "41512", "41513", "41498", "41499", "90065"],
    "COMPRA_BENS_PEQUENO_VALOR": ["41497", "12901", "13001", "13201", "13401"],
    "MARKETING_SAZONAL": ["41604"],
    "TARIFAS_BANCARIAS": ["41416", "41417"],

    # 5. EBITDA E RESULTADO LÍQUIDO (ABAIXO DO EBITDA)
    "IMPOSTOS_SOBRE_LUCRO": ["11201", "11801"],
    "RECEITA_APLICACAO_FINANCEIRA": ["40401", "40403"],
    "DESPESAS_FINANCEIRAS": ["41701", "41702", "41703", "21002", "21003", "21501"],
    "JUROS_ANTECIPACAO": ["41709"],

    # 6. MOVIMENTAÇÕES NÃO OPERACIONAIS DE CAIXA (FORA DO EBITDA)
    "EMPRESTIMOS_FINANCIAMENTOS": ["21001", "21004"],
    "RETIRADAS_SOCIOS": ["11001"],
}

MACROS_NAO_OPERACIONAIS = frozenset({
    "EMPRESTIMOS_FINANCIAMENTOS",
    "RETIRADAS_SOCIOS",
})

MACROS_ABAIXO_EBITDA = frozenset({
    "IMPOSTOS_SOBRE_LUCRO",
    "RECEITA_APLICACAO_FINANCEIRA",
    "DESPESAS_FINANCEIRAS",
    "JUROS_ANTECIPACAO",
    "EMPRESTIMOS_FINANCIAMENTOS",
    "RETIRADAS_SOCIOS",
})

CODIGO_PARA_MACRO: Dict[str, str] = {}
for _macro, _codigos in MAPA_CONTA_AZUL.items():
    for _cod in _codigos:
        _cod_limpo = str(_cod).strip()
        if _cod_limpo in CODIGO_PARA_MACRO and CODIGO_PARA_MACRO[_cod_limpo] != _macro:
            raise ValueError(
                f"Código duplicado em MAPA_CONTA_AZUL: {_cod_limpo} "
                f"({CODIGO_PARA_MACRO[_cod_limpo]} vs {_macro})"
            )
        CODIGO_PARA_MACRO[_cod_limpo] = _macro


# Categorias nativas sem código de 5 dígitos presentes em extratos do Conta Azul (match exato)
CATEGORIA_EXATA_PARA_MACRO: Dict[str, str] = {
    "fretes recebidos": "RECEITA_OPERACIONAL_BRUTA",
    "juros recebidos": "RECEITA_APLICACAO_FINANCEIRA",
}


def mapear_macro_por_categoria(categoria_bruta: object) -> str:
    """Mapeia categoria Conta Azul por código exato de 5 dígitos (ou categoria nativa exata)."""
    import re

    if categoria_bruta is None:
        return "NAO_CLASSIFICADO"
    if isinstance(categoria_bruta, float) and categoria_bruta != categoria_bruta:
        return "NAO_CLASSIFICADO"
    texto = str(categoria_bruta).strip()
    if not texto or texto.lower() == "nan":
        return "NAO_CLASSIFICADO"
    texto_cf = texto.casefold()
    if (
        any(chave.casefold() in texto_cf for chave in CHAVES_TRANSFERENCIA)
        or "transferência" in texto_cf
        or "transferencia" in texto_cf
    ):
        return "TRANSFERENCIAS"
    if texto_cf in CATEGORIA_EXATA_PARA_MACRO:
        return CATEGORIA_EXATA_PARA_MACRO[texto_cf]
    m = re.match(r"^\s*(\d{5})\b", texto) or re.search(r"\b(\d{5})\b", texto)
    if not m:
        return "OUTROS_NAO_MAPEADOS"
    return CODIGO_PARA_MACRO.get(m.group(1), "OUTROS_NAO_MAPEADOS")


# Ordem de exibição das macro-categorias no dashboard de caixa
ORDEM_MACRO_CATEGORIAS: List[str] = (
    list(MAPA_CONTA_AZUL.keys()) + ["OUTROS_NAO_MAPEADOS", "NAO_CLASSIFICADO", "TRANSFERENCIAS"]
)
