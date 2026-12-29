"""
Módulo Processador (Transform).
Responsabilidade: Aplicar de-para de filiais, apurar calendário, realizar
deduções de custo (CMV ANA), calcular KPIs operacionais e consolidar o fluxo do Conta Azul.
"""
import pandas as pd
from datetime import date
from typing import Dict, Optional

from src.config import (
    DE_PARA_FILIAIS,
    FILIAIS_PROCESSAMENTO,
    NOMES_FILIAIS,
    TAXA_IMPOSTO_VENDA,
)
from src.utils import configurar_logger, apurar_calendario_comercial, inferir_ano_periodo

logger = configurar_logger("processador")


def reconciliar_anomalias_custo(
    dados_extracao: Dict[str, pd.DataFrame],
    ano_referencia: Optional[int] = None,
) -> pd.DataFrame:
    """
    Processa as movimentações diárias FCERTA, calcula impostos/CMV,
    consolida deduções CMV ANA e aplica De-Para de filiais.
    """
    logger.info("Iniciando processamento e cálculos de KPIs financeiros (FCERTA).")
    try:
        df_mov = dados_extracao.get("movimento", pd.DataFrame())
        df_cmv = dados_extracao.get("cmv", pd.DataFrame())
        df_ana = dados_extracao.get("cmv_ana", pd.DataFrame())

        de_para = DE_PARA_FILIAIS
        filiais_alvo = FILIAIS_PROCESSAMENTO

        for df in [df_mov, df_cmv, df_ana]:
            if not df.empty and "Filial" in df.columns:
                df["Filial"] = df["Filial"].replace(de_para)

        periodos_encontrados = set()
        if not df_mov.empty:
            periodos_encontrados.update(df_mov["Periodo"].unique())
        if not df_cmv.empty:
            periodos_encontrados.update(df_cmv["Periodo"].unique())

        lista_dataframes_finais = []

        for periodo in periodos_encontrados:
            partes = str(periodo).split(".")
            if len(partes) == 3:
                dia, mes, ano = int(partes[0]), int(partes[1]), int(partes[2])
            else:
                dia, mes = int(partes[0]), int(partes[1])
                ano = inferir_ano_periodo(mes, dia, ano_referencia)
            dt_inicio = date(ano, mes, 1)
            dt_fim = date(ano, mes, dia)

            dias_uteis = apurar_calendario_comercial(dt_inicio, dt_fim)

            df_base = pd.DataFrame({
                "Data inicial": [dt_inicio.strftime("%d/%m/%Y")] * len(filiais_alvo),
                "Data Fim": [dt_fim.strftime("%d/%m/%Y")] * len(filiais_alvo),
                "Qtde Dias Uteis": [dias_uteis] * len(filiais_alvo),
                "Filial de Origem": filiais_alvo,
            })

            m_p = df_mov[df_mov["Periodo"] == periodo] if not df_mov.empty else pd.DataFrame()
            c_p = df_cmv[df_cmv["Periodo"] == periodo] if not df_cmv.empty else pd.DataFrame()
            a_p = df_ana[df_ana["Periodo"] == periodo] if not df_ana.empty else pd.DataFrame()

            df_final = df_base.copy()

            if not m_p.empty:
                agg = m_p.groupby(["Filial", "Secao"]).sum(numeric_only=True).reset_index()
                var = agg[agg["Secao"] == "VAREJO"].rename(
                    columns={"Filial": "Filial de Origem", "Receita": "Venda Revenda", "Desconto": "DESC VER"}
                )
                req = agg[agg["Secao"] == "REQUISICAO"].rename(
                    columns={"Filial": "Filial de Origem", "Receita": "Venda Requisição", "Desconto": "DESC REQ"}
                )
                df_final = pd.merge(df_final, var[["Filial de Origem", "Venda Revenda", "DESC VER"]], on="Filial de Origem", how="left")
                df_final = pd.merge(df_final, req[["Filial de Origem", "Venda Requisição", "DESC REQ"]], on="Filial de Origem", how="left")

            if not c_p.empty:
                agg_c = c_p.groupby(["Filial", "Secao"])["Valor_Compra"].sum(numeric_only=True).reset_index()
                cmv_v = agg_c[agg_c["Secao"] == "VAREJO"].rename(
                    columns={"Filial": "Filial de Origem", "Valor_Compra": "CMV Revenda"}
                )
                cmv_r = agg_c[agg_c["Secao"] == "REQUISICAO"].rename(
                    columns={"Filial": "Filial de Origem", "Valor_Compra": "CMV Requisição"}
                )
                df_final = pd.merge(df_final, cmv_v[["Filial de Origem", "CMV Revenda"]], on="Filial de Origem", how="left")
                df_final = pd.merge(df_final, cmv_r[["Filial de Origem", "CMV Requisição"]], on="Filial de Origem", how="left")

            valor_deducao = pd.DataFrame(columns=["Filial de Origem", "Deducao CMV ANA"])
            if not a_p.empty:
                a_p_filtro = a_p[a_p["Preco_Compra"] > a_p["Preco_Real"]]
                valor_deducao = a_p_filtro.groupby("Filial")["Preco_Compra"].sum().reset_index()
                valor_deducao.rename(
                    columns={"Filial": "Filial de Origem", "Preco_Compra": "Deducao CMV ANA"},
                    inplace=True,
                )

            df_final = pd.merge(df_final, valor_deducao, on="Filial de Origem", how="left")

            cols_esp = [
                "Venda Revenda", "Venda Requisição", "DESC VER", "DESC REQ",
                "CMV Revenda", "CMV Requisição", "Deducao CMV ANA",
            ]
            for c in cols_esp:
                if c not in df_final.columns:
                    df_final[c] = 0.0
                else:
                    df_final[c] = pd.to_numeric(df_final[c], errors="coerce").fillna(0.0)

            df_final["CMV Requisicao Final"] = df_final["CMV Requisição"] - df_final["Deducao CMV ANA"]
            df_final["Nome da Loja"] = df_final["Filial de Origem"].map(NOMES_FILIAIS)
            df_final["Semana do ano"] = pd.to_datetime(
                df_final["Data Fim"], format="%d/%m/%Y"
            ).dt.isocalendar().week.astype(int)

            df_final["Venda Total"] = df_final["Venda Revenda"] + df_final["Venda Requisição"]
            df_final["Desconto Total"] = df_final["DESC VER"] + df_final["DESC REQ"]
            df_final["Venda/DU"] = df_final.apply(
                lambda row: row["Venda Total"] / row["Qtde Dias Uteis"] if row["Qtde Dias Uteis"] > 0 else 0.0,
                axis=1,
            )
            df_final["% Desconto"] = df_final.apply(
                lambda row: row["Desconto Total"] / (row["Venda Total"] + row["Desconto Total"])
                if (row["Venda Total"] + row["Desconto Total"]) > 0 else 0.0,
                axis=1,
            )

            df_final["Margem Bruta Total"] = (
                df_final["Venda Total"] * (1 - TAXA_IMPOSTO_VENDA)
                - (df_final["CMV Revenda"] + df_final["CMV Requisicao Final"])
            )
            df_final["Markup Total"] = df_final.apply(
                lambda row: row["Venda Total"] / (row["CMV Revenda"] + row["CMV Requisicao Final"])
                if (row["CMV Revenda"] + row["CMV Requisicao Final"]) > 0 else 0.0,
                axis=1,
            )

            df_final["CHECK1"] = df_final.apply(
                lambda r: "ERRO" if r["CMV Revenda"] > r["Venda Revenda"] else "OK", axis=1
            )
            df_final["CHECK2"] = df_final.apply(
                lambda r: "ERRO" if r["CMV Requisicao Final"] > r["Venda Requisição"] else "OK", axis=1
            )

            colunas_numericas = df_final.select_dtypes(include=["float64", "float32"]).columns
            df_final[colunas_numericas] = df_final[colunas_numericas].round(2)

            lista_dataframes_finais.append(df_final)

        df_consolidado = pd.concat(lista_dataframes_finais, ignore_index=True) if lista_dataframes_finais else pd.DataFrame()
        logger.info("Processamento FCERTA finalizado com sucesso.")
        return df_consolidado

    except Exception as e:
        logger.error(f"Falha na transformacao/calculos do FCERTA: {e}")
        raise


def processar_fluxo_caixa_conta_azul(df_conta_azul: pd.DataFrame) -> Optional[pd.DataFrame]:
    """
    Agrega dados do Conta Azul por Mês/Ano e Macro-Categoria (Regime de Caixa).
    Inclui macros sintéticas _TOTAL_ENTRADAS / _TOTAL_SAIDAS (ex-transferências)
    para os cards de receita/despesa realizada no dashboard.
    """
    try:
        if df_conta_azul is None or df_conta_azul.empty:
            logger.warning("DataFrame do Conta Azul está vazio. Pulando consolidação.")
            return None

        logger.info("Consolidando dados em lote do Conta Azul por Mês/Ano e Categoria.")
        df = df_conta_azul.copy()

        if "Data_Caixa_Real" not in df.columns:
            logger.error("Coluna 'Data_Caixa_Real' ausente. Extrator falhou na padronização.")
            return None

        df["Mês/Ano"] = pd.to_datetime(df["Data_Caixa_Real"], errors="coerce", dayfirst=True).dt.strftime("%m/%Y")
        df = df.dropna(subset=["Mês/Ano"])

        df_agrupado = df.groupby(["Mês/Ano", "Macro_Categoria"], as_index=False)["Valor (R$)"].sum()
        df_agrupado["Valor (R$)"] = df_agrupado["Valor (R$)"].round(2).apply(
            lambda v: 0.0 if abs(float(v)) < 0.005 else float(v)
        )

        # Totais realizados (linha a linha), excluindo transferências internas
        totais = []
        for mes, g in df.groupby("Mês/Ano"):
            g_op = g[g["Macro_Categoria"] != "TRANSFERENCIAS"]
            entradas = round(float(g_op.loc[g_op["Valor (R$)"] > 0, "Valor (R$)"].sum()), 2)
            saidas = round(float(g_op.loc[g_op["Valor (R$)"] < 0, "Valor (R$)"].sum()), 2)
            entradas = 0.0 if abs(entradas) < 0.005 else entradas
            saidas = 0.0 if abs(saidas) < 0.005 else saidas
            totais.append({"Mês/Ano": mes, "Macro_Categoria": "_TOTAL_ENTRADAS", "Valor (R$)": entradas})
            totais.append({"Mês/Ano": mes, "Macro_Categoria": "_TOTAL_SAIDAS", "Valor (R$)": saidas})

        if totais:
            df_agrupado = pd.concat([df_agrupado, pd.DataFrame(totais)], ignore_index=True)

        meses_processados = df_agrupado["Mês/Ano"].unique().tolist()
        logger.info(f"Consolidação concluída. Lote gerou dados para os meses: {meses_processados}")

        return df_agrupado

    except Exception as e:
        logger.exception(f"Falha ao processar agregações do Conta Azul: {str(e)}")
        return None
