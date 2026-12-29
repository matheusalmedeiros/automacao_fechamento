"""
Conciliação Qive (NF-e) x Conta Azul (extrato financeiro).

Uso:
    python conciliar_qive_contaazul.py <arquivo_qive> <arquivo_conta_azul> [--mes 2026-09] [--saida relatorio.xlsx]

Os dois arquivos podem ser passados em qualquer ordem (o tipo é detectado pelas colunas).
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import warnings
from pathlib import Path

from src.conciliacao_fiscal import detectar_tipo_arquivo, executar_conciliacao_fiscal, ler_planilha
from src.relatorio_conciliacao_fiscal import gerar_relatorio_excel

PASTA_SAIDA_PADRAO = Path(__file__).resolve().parent / "data" / "processed"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Concilia NF-e do Qive com o extrato financeiro do Conta Azul.")
    parser.add_argument("arquivos", nargs=2, help="Relatório de NF-e do Qive e extrato financeiro do Conta Azul (qualquer ordem).")
    parser.add_argument("--mes", help="Mês de referência AAAA-MM (padrão: mês predominante do extrato Conta Azul).")
    parser.add_argument("--saida", help="Caminho do .xlsx de saída (padrão: data/processed/).")
    args = parser.parse_args(argv)

    warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
    bases = {}
    for caminho in args.arquivos:
        df = ler_planilha(caminho)
        tipo = detectar_tipo_arquivo(df)
        if tipo is None:
            print(f"ERRO: não reconheci o arquivo '{caminho}' como relatório Qive nem extrato Conta Azul.")
            return 1
        bases[tipo] = (caminho, df)
    if set(bases) != {"qive", "conta_azul"}:
        print("ERRO: informe um relatório do Qive e um extrato do Conta Azul.")
        return 1

    resultado = executar_conciliacao_fiscal(bases["qive"][1], bases["conta_azul"][1], mes_referencia=args.mes)
    mes = resultado.mes_referencia
    saida = Path(args.saida) if args.saida else PASTA_SAIDA_PADRAO / (
        f"Conciliacao_Qive_x_ContaAzul_{mes.year}-{mes.month:02d}_{dt.datetime.now():%Y%m%d-%H%M}.xlsx"
    )
    gerar_relatorio_excel(resultado, saida, [bases["qive"][0], bases["conta_azul"][0]])

    m = resultado.metadados
    print(f"\nConciliação {mes.month:02d}/{mes.year} concluída.")
    print(f"  Qive: {m['qive_total']} NFs | sem etiqueta: {int((resultado.sem_etiqueta['prioridade'] == 'Alta').sum())}"
          f" | sem manifestação conclusiva: {int((resultado.nao_manifestadas['prioridade'] != 'Info').sum())}")
    print(f"  NFs do mês com pagamento: {m['qive_mes_conciliadas']} de {m['qive_mes_validas']}")
    print(f"  Falta no Conta Azul: {len(resultado.falta_conta_azul)} | Falta no Qive: {len(resultado.falta_qive)}"
          f" | Divergências: {len(resultado.divergencias)}"
          f" | Grupos de duplicidade: {resultado.duplicidades['grupo'].nunique() if not resultado.duplicidades.empty else 0}")
    print(f"\nRelatório: {saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
