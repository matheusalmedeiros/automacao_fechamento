"""Testes de totais realizados Conta Azul (ex-transferências)."""
import pandas as pd

from src.processador import processar_fluxo_caixa_conta_azul


def test_totais_excluem_transferencias_e_respeitam_mes():
    df = pd.DataFrame([
        {
            "Data_Caixa_Real": pd.Timestamp("2026-06-01"),
            "Macro_Categoria": "RECEITA_OPERACIONAL_BRUTA",
            "Valor (R$)": 1_000_000.0,
            "Categoria 1": "10404",
        },
        {
            "Data_Caixa_Real": pd.Timestamp("2026-06-02"),
            "Macro_Categoria": "RECEITA_OPERACIONAL_BRUTA",
            "Valor (R$)": 617_491.35,
            "Categoria 1": "10405",
        },
        {
            "Data_Caixa_Real": pd.Timestamp("2026-06-03"),
            "Macro_Categoria": "TRANSFERENCIAS",
            "Valor (R$)": 811_000.0,
            "Categoria 1": "Transferência de Entrada",
        },
        {
            "Data_Caixa_Real": pd.Timestamp("2026-06-03"),
            "Macro_Categoria": "TRANSFERENCIAS",
            "Valor (R$)": -811_000.0,
            "Categoria 1": "Transferência de Saída",
        },
        {
            "Data_Caixa_Real": pd.Timestamp("2026-06-10"),
            "Macro_Categoria": "MARKETING_DIGITAL",
            "Valor (R$)": -200_000.0,
            "Categoria 1": "41607",
        },
        {
            "Data_Caixa_Real": pd.Timestamp("2026-06-15"),
            "Macro_Categoria": "DESPESAS_PESSOAL",
            "Valor (R$)": -500_000.0,
            "Categoria 1": "41201",
        },
        # Linha mal datada no passado (não deve entrar em junho se Data_Caixa_Real estiver correta)
        {
            "Data_Caixa_Real": pd.Timestamp("2026-01-06"),
            "Macro_Categoria": "RECEITA_OPERACIONAL_BRUTA",
            "Valor (R$)": 50_000.0,
            "Categoria 1": "10404",
        },
    ])

    out = processar_fluxo_caixa_conta_azul(df)
    assert out is not None
    jun = out[out["Mês/Ano"] == "06/2026"]

    entradas = float(jun.loc[jun["Macro_Categoria"] == "_TOTAL_ENTRADAS", "Valor (R$)"].iloc[0])
    saidas = float(jun.loc[jun["Macro_Categoria"] == "_TOTAL_SAIDAS", "Valor (R$)"].iloc[0])

    assert abs(entradas - 1_617_491.35) < 0.01
    assert abs(saidas - (-700_000.0)) < 0.01

    # Transferências permanecem no consolidado para auditoria, mas fora dos totais
    assert "TRANSFERENCIAS" in jun["Macro_Categoria"].values
    net_transf = float(jun.loc[jun["Macro_Categoria"] == "TRANSFERENCIAS", "Valor (R$)"].sum())
    assert abs(net_transf) < 0.01
