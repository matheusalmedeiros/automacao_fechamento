"""Testes unitários do módulo src/report_executivo.py e integração no dashboard."""
from __future__ import annotations

import io
from unittest.mock import patch

import openpyxl
import pandas as pd
import plotly.graph_objects as go

from src.report_executivo import (
    fmt_delta_br,
    fmt_moeda_br,
    gerar_excel_fechamento_bytes,
    montar_corpo_email_executivo,
)


def _df_exemplo_atual() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Data inicial": "01/12/2026",
                "Data Fim": "26/12/2026",
                "Qtde Dias Uteis": 17.8,
                "Filial de Origem": 2,
                "Nome da Loja": "Brasil",
                "Semana do ano": 52,
                "Venda Revenda": 4000.0,
                "DESC VER": 100.0,
                "Venda Requisição": 48000.0,
                "DESC REQ": 7000.0,
                "CMV Revenda": 400.0,
                "CMV Requisição": 5500.0,
                "Deducao CMV ANA": 0.0,
                "CMV Requisicao Final": 5500.0,
                "Venda Total": 52000.0,
                "Desconto Total": 7100.0,
                "Venda/DU": 2921.35,
                "% Desconto": 0.1201,
                "Margem Bruta Total": 36984.4,
                "Markup Total": 8.81,
                "CHECK1": "OK",
                "CHECK2": "OK",
            },
            {
                "Data inicial": "01/12/2026",
                "Data Fim": "26/12/2026",
                "Qtde Dias Uteis": 17.8,
                "Filial de Origem": 13,
                "Nome da Loja": "Site",
                "Semana do ano": 52,
                "Venda Revenda": 0.0,
                "DESC VER": 0.0,
                "Venda Requisição": 390000.0,
                "DESC REQ": 61000.0,
                "CMV Revenda": 0.0,
                "CMV Requisição": 43000.0,
                "Deducao CMV ANA": 19145.53,
                "CMV Requisicao Final": 23854.47,
                "Venda Total": 390000.0,
                "Desconto Total": 61000.0,
                "Venda/DU": 21910.11,
                "% Desconto": 0.1353,
                "Margem Bruta Total": 297778.53,
                "Markup Total": 16.35,
                "CHECK1": "OK",
                "CHECK2": "OK",
            },
            {
                "Data inicial": "01/12/2026",
                "Data Fim": "26/12/2026",
                "Qtde Dias Uteis": 17.8,
                "Filial de Origem": 5,
                "Nome da Loja": "Amostras",
                "Semana do ano": 52,
                "Venda Revenda": 0.0,
                "DESC VER": 0.0,
                "Venda Requisição": 0.57,
                "DESC REQ": 5700.43,
                "CMV Revenda": 0.0,
                "CMV Requisição": 886.5,
                "Deducao CMV ANA": 0.0,
                "CMV Requisicao Final": 886.5,
                "Venda Total": 0.57,
                "Desconto Total": 5700.43,
                "Venda/DU": 0.03,
                "% Desconto": 1.0,
                "Margem Bruta Total": -886.03,
                "Markup Total": 0.0,
                "CHECK1": "OK",
                "CHECK2": "ERRO",
            },
        ]
    )


def _df_exemplo_anterior() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Data inicial": "01/11/2026",
                "Data Fim": "26/11/2026",
                "Qtde Dias Uteis": 17.0,
                "Filial de Origem": 2,
                "Nome da Loja": "Brasil",
                "Venda Total": 55000.0,
                "Margem Bruta Total": 39000.0,
                "Markup Total": 8.9,
            },
            {
                "Data inicial": "01/11/2026",
                "Data Fim": "26/11/2026",
                "Qtde Dias Uteis": 17.0,
                "Filial de Origem": 13,
                "Nome da Loja": "Site",
                "Venda Total": 350000.0,
                "Margem Bruta Total": 260000.0,
                "Markup Total": 15.0,
            },
            {
                "Data inicial": "01/11/2026",
                "Data Fim": "26/11/2026",
                "Qtde Dias Uteis": 17.0,
                "Filial de Origem": 5,
                "Nome da Loja": "Amostras",
                "Venda Total": 0.0,
                "Margem Bruta Total": -700.0,
                "Markup Total": 0.0,
            },
        ]
    )


def test_formatadores_monetarios_sinal_antes_rs():
    assert fmt_moeda_br(-1417.0, 2) == "-R$ 1.417,00"
    assert fmt_moeda_br(-0.001, 2) == "R$ 0,00"
    assert fmt_moeda_br(1200155.9, 2) == "R$ 1.200.155,90"
    assert fmt_delta_br(-1417.0, 0) == "-R$ 1.417"
    assert fmt_delta_br(12085.0, 0) == "+R$ 12.085"
    assert fmt_delta_br(0.0, 0) == "R$ 0"


def test_email_separa_alerta_amostras_e_exibe_contexto_completo():
    html_out = montar_corpo_email_executivo(
        _df_exemplo_atual(),
        _df_exemplo_anterior(),
        "26/12/2026",
        "26/11/2026",
        "Toda a Rede",
        graficos_html="",
        app_url="https://bi.farmaciaeficacia.com.br",
    )
    assert "ALERTA CR&#205;TICO" not in html_out
    assert "Auditoria Comercial Limpa" in html_out
    assert "Nota t&#233;cnica (unidades internas)" in html_out
    assert "Amostras" in html_out
    assert "01/11/2026 a 26/11/2026" in html_out
    assert "17,8 DU" in html_out
    assert "17,0 DU" in html_out
    assert "Dedu&#231;&#227;o CMV ANA" in html_out
    assert "-R$ 19.145,53" in html_out
    assert "-R$ 3.000" in html_out
    assert "R$ -" not in html_out
    assert "float: right" not in html_out
    assert "Novo M&#243;dulo" not in html_out
    assert "Novo Módulo" not in html_out
    assert 'href="https://bi.farmaciaeficacia.com.br"' in html_out
    assert "Gr&#225;ficos BI" not in html_out
    assert "Gráficos BI" not in html_out
    assert "Total (Lojas Comerciais)" in html_out


def test_email_alerta_comercial_e_escaping_xss():
    df_at = _df_exemplo_atual()
    df_at.loc[df_at["Nome da Loja"] == "Brasil", "CHECK2"] = "ERRO"
    df_at.loc[df_at["Nome da Loja"] == "Brasil", "Nome da Loja"] = "<script>alert(1)</script>"
    html_out = montar_corpo_email_executivo(
        df_at,
        _df_exemplo_anterior(),
        "26/12/2026",
        "26/11/2026",
        "Toda a Rede",
    )
    assert "ALERTA CR&#205;TICO" in html_out
    assert "<script>" not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out


def test_excel_fechamento_formatacao_formulas_e_comparativo():
    df_at = _df_exemplo_atual()
    df_ant = _df_exemplo_anterior()
    # Inclui Drogaria com venda relevante (> R$ 100) para validar que % Margem e preservado
    drog_row = df_at.iloc[0].copy()
    drog_row["Filial de Origem"] = 38
    drog_row["Nome da Loja"] = "Drogaria"
    drog_row["Venda Total"] = 13903.51
    drog_row["Margem Bruta Total"] = 9693.94
    df_at = pd.concat([df_at, pd.DataFrame([drog_row])], ignore_index=True)

    df_at.loc[df_at["Nome da Loja"] == "Brasil", "Nome da Loja"] = "=CMD('calc')"
    df_ant.loc[df_ant["Nome da Loja"] == "Brasil", "Nome da Loja"] = "=CMD('calc')"
    raw_bytes = gerar_excel_fechamento_bytes(
        df_at,
        df_ant,
        loja_selecionada="Toda a Rede",
        periodo_selecionado="26/12/2026",
        periodo_anterior="26/11/2026",
    )
    wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=False)
    try:
        assert wb.sheetnames == ["Consolidado", "Comparativo vs Anterior"]
        ws = wb["Consolidado"]
        assert ws.cell(row=4, column=2).value == "Nome da Loja"
        assert ws.freeze_panes == "C5"
        assert ws.cell(row=5, column=2).value == "'=CMD('calc')"  # Formula Injection bloqueada
        assert ws.cell(row=5, column=11).number_format == '#,##0.00;[Red]-#,##0.00'
        assert ws.cell(row=5, column=13).number_format == "0.0%"
        # Amostras (CDFIL 5) fica na linha 6 com CHECK2=ERRO em ambar (FFE699) e % Margem vazio
        assert ws.cell(row=6, column=2).value == "Amostras"
        assert ws.cell(row=6, column=20).value is None
        assert ws.cell(row=6, column=23).fill.fgColor.rgb.endswith("FFE699")
        # Drogaria (CDFIL 38) fica na linha 8 e mantem % Margem calculado (~69.7%)
        assert ws.cell(row=8, column=2).value == "Drogaria"
        assert round(float(ws.cell(row=8, column=20).value), 3) == 0.697
        # Linha TOTAL na linha 9 com formula real
        assert ws.cell(row=9, column=2).value == "TOTAL"
        assert str(ws.cell(row=9, column=11).value).startswith("=SUM(")

        ws_c = wb["Comparativo vs Anterior"]
        assert ws_c.freeze_panes == "B5"
        assert ws_c.cell(row=8, column=1).value == "Amostras"
        assert str(ws_c.cell(row=8, column=10).value) == '=IF(H8<=0,"",(G8-H8)/H8)'
        assert ws_c.cell(row=9, column=1).value == "TOTAL COMERCIAL"
        assert str(ws_c.cell(row=9, column=3).value).startswith("=SUMIF(")
        assert ws_c.cell(row=10, column=1).value == "TOTAL GERAL"
        assert str(ws_c.cell(row=10, column=3).value).startswith("=SUM(")
    finally:
        wb.close()


def test_gerar_11_graficos_operacionais_matplotlib_png():
    from src.graficos_email import gerar_graficos_operacionais_email

    df_at = _df_exemplo_atual()
    df_ant = _df_exemplo_anterior()
    graficos = gerar_graficos_operacionais_email(
        df_at, df_at, df_ant, "26/12/2026", "26/11/2026", "Toda a Rede"
    )
    assert len(graficos) == 11
    cids = [c for c, _, _ in graficos]
    assert cids == [f"chart_fig{i}" for i in range(1, 12)]
    for _, titulo, png in graficos:
        assert titulo
        assert png.startswith(b"\x89PNG")
        assert len(png) > 2000


def test_montar_graficos_bi_email_fallback_matplotlib():
    import dashboard

    df_at = _df_exemplo_atual()
    df_ant = _df_exemplo_anterior()
    with (
        patch.object(dashboard, "construir_graficos_tela", return_value={"fig1": go.Figure()}),
        patch.object(dashboard, "_fig_para_png", side_effect=ValueError("kaleido missing")),
    ):
        bloco, imgs, n_ok = dashboard._montar_graficos_bi_email(
            df_at, df_at, df_ant, "26/12/2026", "26/11/2026", "Toda a Rede"
        )
    assert n_ok == 11
    assert len(imgs) == 11
    assert "Gráficos BI" in bloco
    assert "page-break-after:avoid;" in bloco
    for i in range(1, 12):
        assert f"cid:chart_fig{i}@bi.farmaciaeficacia.com.br" in bloco


def test_montar_graficos_bi_email_sem_nenhum_motor_omite_bloco():
    import dashboard

    df_at = _df_exemplo_atual()
    df_ant = _df_exemplo_anterior()
    with (
        patch.object(dashboard, "construir_graficos_tela", return_value={"fig1": go.Figure()}),
        patch.object(dashboard, "_fig_para_png", side_effect=ValueError("kaleido missing")),
        patch.object(dashboard, "matplotlib_disponivel", return_value=False),
    ):
        bloco, imgs, n_ok = dashboard._montar_graficos_bi_email(
            df_at, df_at, df_ant, "26/12/2026", "26/11/2026", "Toda a Rede"
        )
    assert bloco == ""
    assert imgs == []
    assert n_ok == 0
