"""Geração do e-mail executivo HTML e da planilha Excel formatada (report rápido)."""
from __future__ import annotations

import calendar
import html
import importlib.util
import io
import math
import sqlite3
import urllib.parse
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from src.config import LOJAS_OCULTAS_GRAFICOS, PATHS
from ui.caixa_metrics import totais_operacionais_mes

DEFAULT_APP_URL = "https://bi.farmaciaeficacia.com.br"
_COR_VERDE_HEADER = "2D6A4F"
_COR_VERDE_ESCURO = "1B4332"
_COR_SUBTITULO = "E8F5E9"
_COR_TOTAL_BG = "EDF2F0"
_COR_ZEBRA = "F8FAFB"
_COR_BORDA = "D9E2DE"
_COR_OK = ("C6EFCE", "006100")
_COR_ERRO_COM = ("F8CBAD", "9C0006")
_COR_ERRO_INT = ("FFE699", "7F6000")
_BORDA_FINA = Border(bottom=Side(style="thin", color=_COR_BORDA))
_BORDA_TOTAL = Border(
    top=Side(style="thin", color=_COR_VERDE_HEADER),
    bottom=Side(style="double", color=_COR_VERDE_HEADER),
)
_EXCEL_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def kaleido_disponivel() -> bool:
    """Retorna True se o pacote kaleido estiver instalado no ambiente."""
    return importlib.util.find_spec("kaleido") is not None


def _to_float(val: Any) -> float:
    if val is None:
        return 0.0
    try:
        num = float(val)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(num) or math.isinf(num):
        return 0.0
    return num


def _col_sum(df: Optional[pd.DataFrame], col: str) -> float:
    if df is None or df.empty or col not in df.columns:
        return 0.0
    return _to_float(pd.to_numeric(df[col], errors="coerce").fillna(0.0).sum())


def _du_periodo(df: Optional[pd.DataFrame]) -> float:
    if df is None or df.empty or "Qtde Dias Uteis" not in df.columns:
        return 0.0
    return _to_float(pd.to_numeric(df["Qtde Dias Uteis"], errors="coerce").max())


def _datas_periodo(df: Optional[pd.DataFrame], fallback_fim: str = "") -> tuple[str, str]:
    if df is None or df.empty:
        return ("N/A", str(fallback_fim or "N/A"))
    dt_ini = str(df["Data inicial"].iloc[0]) if "Data inicial" in df.columns and pd.notna(df["Data inicial"].iloc[0]) else "N/A"
    dt_fim = str(df["Data Fim"].iloc[0]) if "Data Fim" in df.columns and pd.notna(df["Data Fim"].iloc[0]) else str(fallback_fim or "N/A")
    return (dt_ini, dt_fim)


def fmt_num_br(val: Any, precision: int = 1) -> str:
    num = _to_float(val)
    if abs(num) < (0.5 * (10 ** (-precision))):
        num = 0.0
    return f"{num:,.{precision}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_moeda_br(val: Any, precision: int = 2) -> str:
    """Formata valor monetário em pt-BR com sinal antes de 'R$' (ex.: -R$ 1.417,00)."""
    num = _to_float(val)
    if abs(num) < (0.5 * (10 ** (-precision))):
        return f"R$ {0:.{precision}f}".replace(".", ",")
    sinal = "-" if num < 0 else ""
    corpo = f"{abs(num):,.{precision}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sinal}R$ {corpo}"


def fmt_delta_br(val: Any, precision: int = 0) -> str:
    """Formata variação monetária com sinal explícito antes de 'R$' (ex.: +R$ 12.085, -R$ 1.417)."""
    num = _to_float(val)
    if abs(num) < (0.5 * (10 ** (-precision))):
        return f"R$ {0:.{precision}f}".replace(".", ",")
    sinal = "+" if num > 0 else "-"
    corpo = f"{abs(num):,.{precision}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sinal}R$ {corpo}"


def fmt_pct_br(
    val: Any,
    *,
    ja_em_pct: bool = False,
    signed: bool = False,
    precision: int = 1,
) -> str:
    num = _to_float(val)
    pct = num if ja_em_pct else num * 100.0
    if abs(pct) < (0.5 * (10 ** (-precision))):
        pct = 0.0
        sinal = ""
    elif signed:
        sinal = "+" if pct > 0 else "-"
        pct = abs(pct)
    else:
        sinal = "-" if pct < 0 else ""
        pct = abs(pct)
    return f"{sinal}{pct:,.{precision}f}%".replace(".", ",")


def _var_pct_str(atual: float, anterior: float, precision: int = 1) -> tuple[str, float]:
    if abs(anterior) < 1e-9:
        return ("—", 0.0)
    var = (atual / anterior - 1.0) * 100.0
    return (fmt_pct_br(var, ja_em_pct=True, signed=True, precision=precision), var)


def _sanitizar_excel_str(val: Any) -> Any:
    if not isinstance(val, str):
        return val
    if val and val.startswith(_EXCEL_FORMULA_PREFIXES):
        return "'" + val
    return val


def _url_publica_segura(url: str) -> str:
    cand = (url or "").strip()
    if cand:
        parsed = urlparse(cand)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            return cand
    return DEFAULT_APP_URL


def _cor_variacao(valor: float) -> str:
    if valor > 1e-9:
        return "#007A33"
    if valor < -1e-9:
        return "#B91C1C"
    return "#4B5563"


def _mes_ano_referencia(df_mes: Optional[pd.DataFrame], periodo_selecionado: str) -> str:
    """Deriva MM/AAAA do fechamento selecionado para cruzar com fluxo_caixa_consolidado."""
    cand = ""
    if df_mes is not None and not df_mes.empty:
        if "Mês/Ano" in df_mes.columns and pd.notna(df_mes["Mês/Ano"].iloc[0]):
            cand = str(df_mes["Mês/Ano"].iloc[0]).strip()
            if len(cand) == 7 and "/" in cand:
                return cand
        if "Data Fim" in df_mes.columns and pd.notna(df_mes["Data Fim"].iloc[0]):
            cand = str(df_mes["Data Fim"].iloc[0]).strip()
    if not cand:
        cand = str(periodo_selecionado or "").strip()
    dt_p = pd.to_datetime(cand, dayfirst=True, errors="coerce")
    if pd.notna(dt_p):
        return dt_p.strftime("%m/%Y")
    return ""


def _info_parcialidade_data_fim(dt_fim_str: str) -> tuple[bool, str]:
    """Retorna (eh_parcial, 'DD/MM') se Data Fim não for o último dia do mês."""
    cand = str(dt_fim_str or "").strip()
    if not cand or cand.upper() == "N/A":
        return (False, "")
    dt_p = pd.to_datetime(cand, format="%d/%m/%Y", errors="coerce")
    if pd.isna(dt_p):
        dt_p = pd.to_datetime(cand, dayfirst=True, errors="coerce")
    if pd.isna(dt_p):
        return (False, "")
    ultimo_dia = calendar.monthrange(int(dt_p.year), int(dt_p.month))[1]
    if int(dt_p.day) < ultimo_dia:
        return (True, dt_p.strftime("%d/%m"))
    return (False, "")


def _mesclar_periodos_por_filial(df_mes: pd.DataFrame, df_anterior: pd.DataFrame) -> pd.DataFrame:
    """Mescla período atual e anterior por 'Filial de Origem' (chave única), preservando o nome mais recente."""
    at = df_mes.copy()
    ant = df_anterior.copy()
    usa_filial = "Filial de Origem" in at.columns and "Filial de Origem" in ant.columns

    if usa_filial:
        def _chave_filial(df_in: pd.DataFrame) -> pd.Series:
            nums = pd.to_numeric(df_in["Filial de Origem"], errors="coerce")
            return nums.map(lambda v: str(int(v)) if pd.notna(v) else "").where(
                nums.notna(),
                df_in["Filial de Origem"].astype(str).str.strip(),
            )

        at["_filial_key"] = _chave_filial(at)
        ant["_filial_key"] = _chave_filial(ant)
        df_comp = pd.merge(at, ant, on="_filial_key", how="outer", suffixes=("_AT", "_ANT"))

        nome_at = (
            df_comp["Nome da Loja_AT"].astype("object")
            if "Nome da Loja_AT" in df_comp.columns
            else pd.Series([None] * len(df_comp), index=df_comp.index, dtype="object")
        )
        nome_ant = (
            df_comp["Nome da Loja_ANT"].astype("object")
            if "Nome da Loja_ANT" in df_comp.columns
            else pd.Series([None] * len(df_comp), index=df_comp.index, dtype="object")
        )
        nome_at_limpo = nome_at.where(
            nome_at.notna() & (nome_at.astype(str).str.strip() != ""),
            None,
        )
        df_comp["Nome da Loja"] = nome_at_limpo.where(nome_at_limpo.notna(), nome_ant).fillna("").astype(str)

        if "Filial de Origem_AT" in df_comp.columns and "Filial de Origem_ANT" in df_comp.columns:
            fil_at = df_comp["Filial de Origem_AT"]
            fil_ant = df_comp["Filial de Origem_ANT"]
            df_comp["Filial de Origem"] = fil_at.where(fil_at.notna(), fil_ant)
        df_comp = df_comp.drop(columns=["_filial_key"])
    else:
        df_comp = pd.merge(at, ant, on="Nome da Loja", how="outer", suffixes=("_AT", "_ANT"))
        df_comp["Nome da Loja"] = df_comp["Nome da Loja"].fillna("").astype(str)

    metricas = (
        "Venda Total_AT",
        "Venda Total_ANT",
        "Margem Bruta Total_AT",
        "Margem Bruta Total_ANT",
        "Markup Total_AT",
        "Markup Total_ANT",
    )
    for col in metricas:
        if col in df_comp.columns:
            df_comp[col] = pd.to_numeric(df_comp[col], errors="coerce").fillna(0.0)
        else:
            df_comp[col] = 0.0
    return df_comp


def _carregar_fluxo_caixa_ro(
    db_path: Optional[Path] = None,
    *,
    raise_on_error: bool = False,
) -> pd.DataFrame:
    """Carrega fluxo_caixa_consolidado do SQLite em modo 100% somente leitura (?mode=ro)."""
    alvo = db_path or (Path(PATHS["PROCESSED"]) / "base_fechamentos.db")
    if not alvo.exists():
        return pd.DataFrame()
    uri = f"file:{urllib.parse.quote(alvo.resolve().as_posix(), safe='/:')}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        try:
            existe = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fluxo_caixa_consolidado'"
            ).fetchone()
            if not existe:
                return pd.DataFrame()
            df = pd.read_sql("SELECT * FROM fluxo_caixa_consolidado", conn)
        finally:
            conn.close()
        if not df.empty and "Valor (R$)" in df.columns:
            df["Valor (R$)"] = pd.to_numeric(df["Valor (R$)"], errors="coerce").fillna(0.0)
        return df
    except Exception:
        if raise_on_error:
            raise
        return pd.DataFrame()


def _nota_caixa_indisponivel_html(mes_ref: str) -> str:
    esc = lambda v: html.escape(str(v))
    suf = f" ({esc(mes_ref)})" if mes_ref else ""
    return (
        "<div style='background-color:#F9FAFB;padding:10px 14px;border-radius:6px;"
        "border-left:4px solid #9CA3AF;margin-bottom:20px;page-break-inside:avoid;'>"
        "<p style='margin:0;font-size:12px;color:#4B5563;'>"
        f"&#8505;&#65039; <i>Bloco de caixa indispon&#237;vel nesta gera&#231;&#227;o{suf}.</i>"
        "</p></div>"
    )


def _montar_bloco_caixa_html(
    mes_ref: str,
    df_caixa: Optional[pd.DataFrame],
    *,
    db_path: Optional[Path] = None,
    data_fim_ref: str = "",
    caixa_erro: str = "",
) -> str:
    """Monta bloco executivo compacto de Fluxo de Caixa (EBITDA Caixa) para o e-mail."""
    if caixa_erro:
        return _nota_caixa_indisponivel_html(mes_ref)
    if not mes_ref:
        return ""
    if df_caixa is not None:
        base_cx = df_caixa
    else:
        try:
            base_cx = _carregar_fluxo_caixa_ro(db_path, raise_on_error=True)
        except Exception:
            return _nota_caixa_indisponivel_html(mes_ref)
    if base_cx is None or base_cx.empty or "Mês/Ano" not in base_cx.columns:
        return ""
    if mes_ref not in set(base_cx["Mês/Ano"].astype(str).unique()):
        return ""

    esc = lambda v: html.escape(str(v))
    try:
        info = totais_operacionais_mes(base_cx, mes_ref)
    except Exception:
        return _nota_caixa_indisponivel_html(mes_ref)
    ebitda = info["ebitda_caixa"]
    abaixo = info["abaixo_ebitda_liquido"]
    saldo = info["saldo_liquido"]

    eh_parcial, dd_mm = _info_parcialidade_data_fim(data_fim_ref)

    alerta_ebitda_html = ""
    if ebitda < -0.01 and saldo >= 0:
        if eh_parcial:
            alerta_ebitda_html = (
                "<div style='background-color:#FFFBEB;padding:10px 12px;border-left:4px solid #D97706;"
                "border-radius:4px;margin:0 0 10px 0;'>"
                "<p style='color:#92400E;margin:0;font-size:12px;'>"
                f"<b>&#9888;&#65039; Aten&#231;&#227;o — EBITDA Caixa Negativo Mascarado (m&#234;s em andamento, parciais at&#233; {esc(dd_mm)}):</b> "
                f"No acumulado parcial at&#233; {esc(dd_mm)}, o resultado operacional de caixa ({esc(fmt_moeda_br(ebitda))}) "
                f"est&#225; negativo e foi compensado por itens abaixo do EBITDA / n&#227;o operacionais "
                f"({esc(fmt_moeda_br(abaixo))}), resultando em saldo l&#237;quido positivo ({esc(fmt_moeda_br(saldo))}). "
                "Acompanhar at&#233; o encerramento do m&#234;s.</p></div>"
            )
        else:
            alerta_ebitda_html = (
                "<div style='background-color:#FFFBEB;padding:10px 12px;border-left:4px solid #D97706;"
                "border-radius:4px;margin:0 0 10px 0;'>"
                "<p style='color:#92400E;margin:0;font-size:12px;'><b>&#9888;&#65039; Aten&#231;&#227;o — EBITDA Caixa Negativo Mascarado:</b> "
                f"O resultado operacional de caixa ({esc(fmt_moeda_br(ebitda))}) est&#225; negativo e foi compensado por itens "
                f"abaixo do EBITDA / n&#227;o operacionais ({esc(fmt_moeda_br(abaixo))}), resultando em saldo l&#237;quido "
                f"positivo ({esc(fmt_moeda_br(saldo))}).</p></div>"
            )

    det_partes = []
    if abs(info["abaixo_fin_ir"]) > 0.01:
        det_partes.append(f"Financeiras/Juros/IR: {fmt_moeda_br(info['abaixo_fin_ir'])}")
    if abs(info["emprestimos"]) > 0.01:
        det_partes.append(f"Empréstimos/Financiamentos: {fmt_moeda_br(info['emprestimos'])}")
    if abs(info["retiradas"]) > 0.01:
        det_partes.append(f"Retiradas de Sócios: {fmt_moeda_br(info['retiradas'])}")
    det_html = (
        f"<p style='margin:8px 0 0 0;font-size:11.5px;color:#4B5563;'>"
        f"<i>Detalhe abaixo do EBITDA / n&#227;o op.: {esc(' · '.join(det_partes))}.</i></p>"
        if det_partes
        else ""
    )

    cor_ebitda = "#B91C1C" if ebitda < -0.01 else "#1B4332"
    cor_saldo = "#B91C1C" if saldo < -0.01 else "#1B4332"

    linhas = [
        ("Entradas Operacionais", fmt_moeda_br(info["receitas_op"]), False, "#1F2937"),
        ("Sa&#237;das Operacionais", fmt_moeda_br(-abs(info["despesas_op"])), False, "#1F2937"),
        ("EBITDA Caixa (Operacional)", fmt_moeda_br(ebitda), True, cor_ebitda),
        ("Abaixo do EBITDA / N&#227;o Operacional", fmt_moeda_br(abaixo), False, "#374151"),
        ("Saldo L&#237;quido do M&#234;s (ex-transfer&#234;ncias)", fmt_moeda_br(saldo), True, cor_saldo),
    ]
    trs = []
    for rotulo, val_s, destaque, cor in linhas:
        if destaque:
            trs.append(
                "<tr>"
                f"<td style='padding:7px 0;border-top:1px solid #CBD5E1;border-bottom:1px solid #CBD5E1;font-size:13.5px;font-weight:bold;color:#1F2937;'>{rotulo}</td>"
                f"<td style='padding:7px 0;border-top:1px solid #CBD5E1;border-bottom:1px solid #CBD5E1;font-size:13.5px;font-weight:bold;color:{cor};text-align:right;font-variant-numeric:tabular-nums;'>{esc(val_s)}</td>"
                "</tr>"
            )
        else:
            trs.append(
                "<tr>"
                f"<td style='padding:5px 0;border-bottom:1px solid #E5E7EB;font-size:12.5px;color:{cor};'>{rotulo}</td>"
                f"<td style='padding:5px 0;border-bottom:1px solid #E5E7EB;font-size:12.5px;color:{cor};text-align:right;font-variant-numeric:tabular-nums;'>{esc(val_s)}</td>"
                "</tr>"
            )

    titulo_caixa = (
        f"&#128179; Resumo de Fluxo de Caixa — Rede ({esc(mes_ref)} — parciais at&#233; {esc(dd_mm)})"
        if eh_parcial
        else f"&#128179; Resumo de Fluxo de Caixa — Rede ({esc(mes_ref)})"
    )
    subtitulo_parcial_html = (
        "<p style='margin:0 0 8px 0;font-size:11.5px;color:#4B5563;'>"
        f"<i>Dados parciais at&#233; {esc(dd_mm)} (m&#234;s ainda em andamento).</i></p>"
        if eh_parcial
        else ""
    )

    return (
        "<div style='background-color:#F8FAFB;padding:14px 18px;border-radius:6px;border-left:5px solid #0F2942;"
        "margin-bottom:20px;page-break-inside:avoid;'>"
        f"<h3 style='margin:0 0 6px 0;font-size:15px;color:#0F2942;'>{titulo_caixa}</h3>"
        f"{subtitulo_parcial_html}"
        f"{alerta_ebitda_html}"
        f"<table style='width:100%;border-collapse:collapse;'>{''.join(trs)}</table>"
        f"{det_html}"
        "</div>"
    )


def montar_corpo_email_executivo(
    df_mes: pd.DataFrame,
    df_anterior: Optional[pd.DataFrame],
    periodo_selecionado: str,
    periodo_anterior: str,
    loja_selecionada: str,
    graficos_html: str = "",
    app_url: str = DEFAULT_APP_URL,
    df_caixa: Optional[pd.DataFrame] = None,
    db_path: Optional[Path] = None,
    caixa_erro: str = "",
) -> str:
    """Monta HTML executivo compatível com Gmail/Outlook/Mobile (baseado em tabelas)."""
    esc = lambda v: html.escape(str(v))
    dt_ini, dt_fim = _datas_periodo(df_mes, periodo_selecionado)
    du_at = _du_periodo(df_mes)
    tem_ant = df_anterior is not None and not df_anterior.empty
    dt_ini_ant, dt_fim_ant = _datas_periodo(df_anterior, periodo_anterior) if tem_ant else ("", "")
    du_ant = _du_periodo(df_anterior) if tem_ant else 0.0

    # Separa alertas comerciais de notas técnicas (ex.: Amostras)
    if df_mes is not None and not df_mes.empty and {"CHECK1", "CHECK2", "Nome da Loja"}.issubset(df_mes.columns):
        df_erros = df_mes[(df_mes["CHECK1"] == "ERRO") | (df_mes["CHECK2"] == "ERRO")].copy()
        mask_int = df_erros["Nome da Loja"].isin(LOJAS_OCULTAS_GRAFICOS)
        df_erros_com = df_erros[~mask_int]
        df_erros_int = df_erros[mask_int]
    else:
        df_erros_com = pd.DataFrame()
        df_erros_int = pd.DataFrame()

    blocos_alerta = []
    if not df_erros_com.empty:
        filiais_com = ", ".join(esc(f) for f in df_erros_com["Nome da Loja"].unique())
        blocos_alerta.append(
            "<div style='background-color:#FEF2F2;padding:12px 14px;border-left:5px solid #DC2626;"
            "border-radius:4px;margin-bottom:14px;page-break-inside:avoid;'>"
            "<p style='color:#991B1B;margin:0;font-size:13px;'><b>&#10060; ALERTA CR&#205;TICO — ERRO DE CMV:</b> "
            f"Custo superou a venda nas filiais comerciais: <b>{filiais_com}</b>.</p></div>"
        )
    else:
        blocos_alerta.append(
            "<div style='background-color:#ECFDF5;padding:10px 14px;border-left:5px solid #16A34A;"
            "border-radius:4px;margin-bottom:10px;page-break-inside:avoid;'>"
            "<p style='color:#166534;margin:0;font-size:13px;'><b>&#9989; Auditoria Comercial Limpa:</b> "
            "Nenhum erro de CMV detectado nas filiais comerciais.</p></div>"
        )

    if not df_erros_int.empty:
        detalhes_int = []
        for _, r_int in df_erros_int.iterrows():
            nome_i = esc(r_int.get("Nome da Loja", ""))
            v_i = esc(fmt_moeda_br(_to_float(r_int.get("Venda Total"))))
            c_i = esc(fmt_moeda_br(_to_float(r_int.get("CMV Requisicao Final")) + _to_float(r_int.get("CMV Revenda"))))
            detalhes_int.append(f"<b>{nome_i}</b> (venda {v_i}, CMV {c_i})")
        blocos_alerta.append(
            "<div style='background-color:#F3F4F6;padding:8px 14px;border-left:4px solid #6B7280;"
            "border-radius:4px;margin-bottom:14px;page-break-inside:avoid;'>"
            "<p style='color:#374151;margin:0;font-size:12px;'>&#8505;&#65039; <b>Nota t&#233;cnica (unidades internas):</b> "
            + ", ".join(detalhes_int)
            + " &#8212; custo acima da venda esperado para opera&#231;&#227;o n&#227;o comercial.</p></div>"
        )
    alerta_html = "\n".join(blocos_alerta)

    # Totais atuais e anteriores
    venda_at = _col_sum(df_mes, "Venda Total")
    cmv_rev_at = _col_sum(df_mes, "CMV Revenda")
    cmv_req_bruto_at = _col_sum(df_mes, "CMV Requisição")
    ded_ana_at = _col_sum(df_mes, "Deducao CMV ANA")
    cmv_req_liq_at = _col_sum(df_mes, "CMV Requisicao Final")
    cmv_total_liq_at = cmv_rev_at + cmv_req_liq_at
    margem_at = _col_sum(df_mes, "Margem Bruta Total")
    margem_pct_at = (margem_at / venda_at * 100.0) if venda_at > 0 else 0.0
    cmv_pct_at = (cmv_total_liq_at / venda_at * 100.0) if venda_at > 0 else 0.0
    vdu_at = (venda_at / du_at) if du_at > 0 else 0.0

    venda_ant = _col_sum(df_anterior, "Venda Total")
    margem_ant = _col_sum(df_anterior, "Margem Bruta Total")
    margem_pct_ant = (margem_ant / venda_ant * 100.0) if venda_ant > 0 else 0.0
    vdu_ant = (venda_ant / du_ant) if du_ant > 0 else 0.0

    # Linhas do card Resultados da Seleção (em <table>, sem float:right)
    res_rows = [
        ("Venda Total", fmt_moeda_br(venda_at), False, ""),
        (f"Venda / Dia &#218;til ({esc(fmt_num_br(du_at, 1))} DU)", fmt_moeda_br(vdu_at), False, ""),
        ("CMV Revenda", fmt_moeda_br(cmv_rev_at), False, ""),
    ]
    if abs(ded_ana_at) > 0.005:
        res_rows.append(("CMV Requisi&#231;&#227;o Bruto", fmt_moeda_br(cmv_req_bruto_at), False, "#4B5563"))
        res_rows.append(("Dedu&#231;&#227;o CMV ANA", fmt_moeda_br(-abs(ded_ana_at)), False, "#0F766E"))
    res_rows.append(("CMV Requisi&#231;&#227;o L&#237;quido", fmt_moeda_br(cmv_req_liq_at), False, ""))
    res_rows.append((
        f"CMV Total L&#237;quido ({esc(fmt_pct_br(cmv_pct_at, ja_em_pct=True))})",
        fmt_moeda_br(cmv_total_liq_at),
        False,
        "#374151",
    ))
    res_rows.append((
        f"Margem Bruta Total ({esc(fmt_pct_br(margem_pct_at, ja_em_pct=True))})",
        fmt_moeda_br(margem_at),
        True,
        "#1B4332",
    ))

    linhas_res_html = []
    for rotulo, val_str, destaque, cor in res_rows:
        if destaque:
            linhas_res_html.append(
                "<tr>"
                f"<td style='padding:10px 0 4px 0;border-top:1.5px solid #2D6A4F;font-size:15px;font-weight:bold;color:#1B4332;'>{rotulo}</td>"
                f"<td style='padding:10px 0 4px 0;border-top:1.5px solid #2D6A4F;font-size:15px;font-weight:bold;color:{cor or '#1B4332'};text-align:right;'>{esc(val_str)}</td>"
                "</tr>"
            )
        else:
            cor_txt = cor or "#1F2937"
            linhas_res_html.append(
                "<tr>"
                f"<td style='padding:5px 0;border-bottom:1px solid #E5E7EB;font-size:13px;color:{cor_txt};'>{rotulo}</td>"
                f"<td style='padding:5px 0;border-bottom:1px solid #E5E7EB;font-size:13px;color:{cor_txt};text-align:right;font-variant-numeric:tabular-nums;'>{esc(val_str)}</td>"
                "</tr>"
            )

    # Tabela Principais KPIs Comparativos
    var_vdu_str, var_vdu_num = _var_pct_str(vdu_at, vdu_ant)
    var_venda_str, var_venda_num = _var_pct_str(venda_at, venda_ant)
    var_mg_str, var_mg_num = _var_pct_str(margem_at, margem_ant)
    delta_mg_pp = margem_pct_at - margem_pct_ant
    mg_pp_str = f"{'+' if delta_mg_pp > 0 else ''}{fmt_num_br(delta_mg_pp, 1)} p.p." if tem_ant else "—"

    kpi_comp_html = ""
    if tem_ant:
        kpi_rows = [
            ("Venda / Dia &#218;til", fmt_moeda_br(vdu_at), fmt_moeda_br(vdu_ant), fmt_delta_br(vdu_at - vdu_ant, 0), var_vdu_str, var_vdu_num),
            ("Venda Total", fmt_moeda_br(venda_at), fmt_moeda_br(venda_ant), fmt_delta_br(venda_at - venda_ant, 0), var_venda_str, var_venda_num),
            ("Margem Bruta Total", fmt_moeda_br(margem_at), fmt_moeda_br(margem_ant), fmt_delta_br(margem_at - margem_ant, 0), var_mg_str, var_mg_num),
            ("% Margem Bruta", fmt_pct_br(margem_pct_at, ja_em_pct=True), fmt_pct_br(margem_pct_ant, ja_em_pct=True), mg_pp_str, "—", delta_mg_pp),
        ]
        k_trs = []
        for nome, v_a, v_b, v_d, v_p, sinal in kpi_rows:
            cor_d = _cor_variacao(sinal)
            k_trs.append(
                "<tr>"
                f"<td style='padding:6px 8px;border-bottom:1px solid #E5E7EB;font-size:12.5px;font-weight:600;color:#1F2937;'>{nome}</td>"
                f"<td style='padding:6px 8px;border-bottom:1px solid #E5E7EB;font-size:12.5px;text-align:right;'>{esc(v_a)}</td>"
                f"<td style='padding:6px 8px;border-bottom:1px solid #E5E7EB;font-size:12.5px;text-align:right;color:#6B7280;'>{esc(v_b)}</td>"
                f"<td style='padding:6px 8px;border-bottom:1px solid #E5E7EB;font-size:12.5px;text-align:right;font-weight:bold;color:{cor_d};'>{esc(v_d)}</td>"
                f"<td style='padding:6px 8px;border-bottom:1px solid #E5E7EB;font-size:12.5px;text-align:right;font-weight:bold;color:{cor_d};'>{esc(v_p)}</td>"
                "</tr>"
            )
        kpi_comp_html = (
            "<div style='margin-bottom:20px;page-break-inside:avoid;'>"
            "<h3 style='color:#1B4332;font-size:15px;margin:0 0 8px 0;border-bottom:2px solid #2D6A4F;padding-bottom:4px;'>"
            "&#128200; Comparativo de KPIs</h3>"
            "<table style='width:100%;border-collapse:collapse;'>"
            "<thead><tr style='background:#F3F4F6;'>"
            "<th style='padding:6px 8px;text-align:left;font-size:11.5px;color:#374151;'>Indicador</th>"
            "<th style='padding:6px 8px;text-align:right;font-size:11.5px;color:#374151;'>Atual</th>"
            "<th style='padding:6px 8px;text-align:right;font-size:11.5px;color:#374151;'>Anterior</th>"
            "<th style='padding:6px 8px;text-align:right;font-size:11.5px;color:#374151;'>&#916; Abs.</th>"
            "<th style='padding:6px 8px;text-align:right;font-size:11.5px;color:#374151;'>&#916; %</th>"
            "</tr></thead>"
            "<tbody>" + "".join(k_trs) + "</tbody></table></div>"
        )

    # Rankings por filial
    tabelas_html = ""
    if tem_ant and df_mes is not None and not df_mes.empty:
        df_comp = _mesclar_periodos_por_filial(df_mes, df_anterior)
        if loja_selecionada == "Toda a Rede":
            df_rank = df_comp[~df_comp["Nome da Loja"].isin(LOJAS_OCULTAS_GRAFICOS)].copy()
        else:
            df_rank = df_comp.copy()

        if loja_selecionada == "Toda a Rede" or len(df_rank) > 1:
            df_rank["Dif_Venda"] = df_rank["Venda Total_AT"] - df_rank["Venda Total_ANT"]
            df_rank["Dif_Margem"] = df_rank["Margem Bruta Total_AT"] - df_rank["Margem Bruta Total_ANT"]

            def _gerar_tabela_ranking(df_src: pd.DataFrame, col_at: str, col_ant: str, col_dif: str, titulo: str) -> str:
                trs = []
                for _, row in df_src.sort_values(col_dif, ascending=False).iterrows():
                    val_at = _to_float(row.get(col_at))
                    val_ant = _to_float(row.get(col_ant))
                    dif = _to_float(row.get(col_dif))
                    pct_s, _ = _var_pct_str(val_at, val_ant)
                    cor = _cor_variacao(dif)
                    trs.append(
                        "<tr>"
                        f"<td style='padding:5px 8px;border-bottom:1px solid #E5E7EB;font-size:12.5px;color:#1F2937;'>{esc(row['Nome da Loja'])}</td>"
                        f"<td style='padding:5px 8px;border-bottom:1px solid #E5E7EB;font-size:12.5px;text-align:right;'>{esc(fmt_moeda_br(val_at, 0))}</td>"
                        f"<td style='padding:5px 8px;border-bottom:1px solid #E5E7EB;font-size:12.5px;text-align:right;color:#6B7280;'>{esc(fmt_moeda_br(val_ant, 0))}</td>"
                        f"<td style='padding:5px 8px;border-bottom:1px solid #E5E7EB;font-size:12.5px;text-align:right;font-weight:bold;color:{cor};'>{esc(fmt_delta_br(dif, 0))}</td>"
                        f"<td style='padding:5px 8px;border-bottom:1px solid #E5E7EB;font-size:12.5px;text-align:right;color:{cor};'>{esc(pct_s)}</td>"
                        "</tr>"
                    )
                tot_at = _col_sum(df_src, col_at)
                tot_ant = _col_sum(df_src, col_ant)
                tot_dif = _col_sum(df_src, col_dif)
                tot_pct_s, _ = _var_pct_str(tot_at, tot_ant)
                cor_tot = _cor_variacao(tot_dif)
                trs.append(
                    "<tr style='background:#EDF2F0;font-weight:bold;'>"
                    "<td style='padding:6px 8px;border-top:1.5px solid #2D6A4F;font-size:12.5px;color:#1B4332;'>Total (Lojas Comerciais)</td>"
                    f"<td style='padding:6px 8px;border-top:1.5px solid #2D6A4F;font-size:12.5px;text-align:right;color:#1B4332;'>{esc(fmt_moeda_br(tot_at, 0))}</td>"
                    f"<td style='padding:6px 8px;border-top:1.5px solid #2D6A4F;font-size:12.5px;text-align:right;color:#4B5563;'>{esc(fmt_moeda_br(tot_ant, 0))}</td>"
                    f"<td style='padding:6px 8px;border-top:1.5px solid #2D6A4F;font-size:12.5px;text-align:right;color:{cor_tot};'>{esc(fmt_delta_br(tot_dif, 0))}</td>"
                    f"<td style='padding:6px 8px;border-top:1.5px solid #2D6A4F;font-size:12.5px;text-align:right;color:{cor_tot};'>{esc(tot_pct_s)}</td>"
                    "</tr>"
                )
                return (
                    "<div style='margin-bottom:18px;page-break-inside:avoid;'>"
                    f"<h4 style='color:#1B4332;font-size:14px;margin:0 0 6px 0;border-bottom:1.5px solid #2D6A4F;padding-bottom:4px;'>{titulo}</h4>"
                    "<table style='width:100%;border-collapse:collapse;'>"
                    "<thead><tr style='background:#F3F4F6;'>"
                    "<th style='padding:5px 8px;text-align:left;font-size:11.5px;color:#374151;'>Filial</th>"
                    "<th style='padding:5px 8px;text-align:right;font-size:11.5px;color:#374151;'>Atual</th>"
                    "<th style='padding:5px 8px;text-align:right;font-size:11.5px;color:#374151;'>Anterior</th>"
                    "<th style='padding:5px 8px;text-align:right;font-size:11.5px;color:#374151;'>&#916; R$</th>"
                    "<th style='padding:5px 8px;text-align:right;font-size:11.5px;color:#374151;'>&#916; %</th>"
                    "</tr></thead><tbody>" + "".join(trs) + "</tbody></table></div>"
                )

            tabelas_html += _gerar_tabela_ranking(df_rank, "Venda Total_AT", "Venda Total_ANT", "Dif_Venda", "&#128202; Ranking: Diferen&#231;a de Vendas")
            tabelas_html += _gerar_tabela_ranking(df_rank, "Margem Bruta Total_AT", "Margem Bruta Total_ANT", "Dif_Margem", "&#128176; Ranking: Diferen&#231;a de Margem")
            if loja_selecionada == "Toda a Rede":
                ocultas_txt = ", ".join(sorted(LOJAS_OCULTAS_GRAFICOS))
                tabelas_html += (
                    "<p style='font-size:11px;color:#6B7280;margin:-8px 0 18px 0;'>"
                    f"<i>Unidades internas/t&#233;cnicas ({esc(ocultas_txt)}) constam no resumo geral acima e na planilha anexa, "
                    "mas ficam ocultas nos rankings comerciais.</i></p>"
                )

    subtitulo_periodo = f"Per&#237;odo base: <b>{esc(dt_ini)} a {esc(dt_fim)}</b> ({esc(fmt_num_br(du_at, 1))} DU)"
    if tem_ant:
        subtitulo_periodo += (
            f" &nbsp;|&nbsp; Compara&#231;&#227;o: <b>{esc(dt_ini_ant)} a {esc(dt_fim_ant)}</b> "
            f"({esc(fmt_num_br(du_ant, 1))} DU)"
        )

    url_safe = _url_publica_segura(app_url)
    url_label = urlparse(url_safe).netloc or url_safe
    bloco_graficos = graficos_html.strip() if graficos_html else ""
    mes_ref = _mes_ano_referencia(df_mes, periodo_selecionado)
    bloco_caixa_html = _montar_bloco_caixa_html(
        mes_ref,
        df_caixa,
        db_path=db_path,
        data_fim_ref=dt_fim,
        caixa_erro=caixa_erro,
    )

    escopo_resumo = (
        "Resultados da Sele&#231;&#227;o (Toda a Rede &#8212; inclui unidades internas)"
        if loja_selecionada == "Toda a Rede"
        else f"Resultados da Sele&#231;&#227;o ({esc(loja_selecionada)})"
    )

    return f"""<html>
  <body style="font-family:Arial,Helvetica,sans-serif;color:#1F2937;max-width:780px;margin:0 auto;padding:12px 16px;line-height:1.45;">
    <h2 style="color:#1B4332;font-size:19px;margin:0 0 4px 0;">Resumo Operacional: {esc(loja_selecionada)}</h2>
    <p style="font-size:12.5px;color:#4B5563;margin:0 0 14px 0;">{subtitulo_periodo}</p>
    {alerta_html}
    <div style="background-color:#F8FAFB;padding:14px 18px;border-radius:6px;border-left:5px solid #2D6A4F;margin-bottom:20px;page-break-inside:avoid;">
      <h3 style="margin:0 0 8px 0;font-size:15px;color:#1B4332;">{escopo_resumo}</h3>
      <table style="width:100%;border-collapse:collapse;">{''.join(linhas_res_html)}</table>
    </div>
    {bloco_caixa_html}
    {kpi_comp_html}
    {tabelas_html}
    {bloco_graficos}
    <div style="background-color:#EDF2F0;padding:12px 14px;border-radius:6px;text-align:center;margin-top:20px;page-break-inside:avoid;">
      <p style="margin:0;font-size:12.5px;color:#1B4332;">
        Planilha executiva formatada em anexo &nbsp;|&nbsp;
        <a href="{esc(url_safe)}" style="color:#2D6A4F;font-weight:bold;text-decoration:none;">Abrir painel {esc(url_label)}</a>
      </p>
    </div>
  </body>
</html>"""


def _ajustar_larguras(ws, larguras: list[int]) -> None:
    for idx, larg in enumerate(larguras, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = larg


def _estilo_check(cell, status: str, eh_interna: bool) -> None:
    val = str(status or "").upper()
    if val == "OK":
        bg, fg = _COR_OK
    elif val == "ERRO":
        bg, fg = _COR_ERRO_INT if eh_interna else _COR_ERRO_COM
    else:
        return
    cell.fill = PatternFill("solid", fgColor=bg)
    cell.font = Font(bold=True, color=fg)
    cell.alignment = Alignment(horizontal="center", vertical="center")


def _escrever_aba_consolidado(
    wb: Workbook,
    df_mes: pd.DataFrame,
    loja_selecionada: str,
) -> None:
    ws = wb.active
    ws.title = "Consolidado"
    ws.views.sheetView[0].showGridLines = True

    dt_ini, dt_fim = _datas_periodo(df_mes)
    du = _du_periodo(df_mes)

    col_defs = [
        ("Filial de Origem", "Filial", "int", 8),
        ("Nome da Loja", "Nome da Loja", "texto", 20),
        ("Data inicial", "Data Inicial", "texto", 13),
        ("Data Fim", "Data Fim", "texto", 13),
        ("Qtde Dias Uteis", "Dias Úteis", "du", 11),
        ("Semana do ano", "Semana", "int", 9),
        ("Venda Revenda", "Venda Revenda", "moeda", 15),
        ("DESC VER", "Desconto Revenda", "moeda", 16),
        ("Venda Requisição", "Venda Requisição", "moeda", 17),
        ("DESC REQ", "Desconto Requisição", "moeda", 18),
        ("Venda Total", "Venda Total", "moeda", 16),
        ("Desconto Total", "Desconto Total", "moeda", 15),
        ("% Desconto", "% Desconto", "pct", 12),
        ("Venda/DU", "Venda/DU", "moeda", 14),
        ("CMV Revenda", "CMV Revenda", "moeda", 14),
        ("CMV Requisição", "CMV Requisição Bruto", "moeda", 18),
        ("Deducao CMV ANA", "Dedução CMV ANA", "moeda", 16),
        ("CMV Requisicao Final", "CMV Req. Líquido", "moeda", 16),
        ("Margem Bruta Total", "Margem Bruta Total", "moeda", 18),
        ("_pct_margem", "% Margem", "pct", 11),
        ("Markup Total", "Markup Total", "num2", 13),
        ("CHECK1", "CHECK1", "check", 10),
        ("CHECK2", "CHECK2", "check", 10),
    ]
    n_cols = len(col_defs)
    ultima_col = get_column_letter(n_cols)

    ws["A1"] = f"Fechamento Operacional — {loja_selecionada}"
    ws["A1"].font = Font(bold=True, size=14, color=_COR_VERDE_ESCURO)
    ws.merge_cells(f"A1:{ultima_col}1")
    ws.row_dimensions[1].height = 24

    ws["A2"] = f"Período: {dt_ini} a {dt_fim}  |  Dias Úteis: {fmt_num_br(du, 1)}"
    ws["A2"].font = Font(italic=True, size=10, color="374151")
    ws["A2"].fill = PatternFill("solid", fgColor=_COR_SUBTITULO)
    ws.merge_cells(f"A2:{ultima_col}2")
    ws.row_dimensions[2].height = 18

    header_row = 4
    for j, (_, titulo, _, _) in enumerate(col_defs, start=1):
        c = ws.cell(row=header_row, column=j, value=titulo)
        c.font = Font(bold=True, color="FFFFFF", size=10)
        c.fill = PatternFill("solid", fgColor=_COR_VERDE_HEADER)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[header_row].height = 30

    df_ord = df_mes.copy() if df_mes is not None else pd.DataFrame()
    if not df_ord.empty and "Filial de Origem" in df_ord.columns:
        df_ord["_fil_sort"] = pd.to_numeric(df_ord["Filial de Origem"], errors="coerce").fillna(9999)
        df_ord = df_ord.sort_values("_fil_sort").drop(columns=["_fil_sort"])

    data_start = header_row + 1
    row_idx = data_start
    for _, row in df_ord.iterrows():
        nome_loja = str(row.get("Nome da Loja", "") or "")
        eh_interna = nome_loja in LOJAS_OCULTAS_GRAFICOS
        zebra = PatternFill("solid", fgColor=_COR_ZEBRA) if (row_idx - data_start) % 2 == 1 else None
        venda_row = _to_float(row.get("Venda Total"))
        margem_row = _to_float(row.get("Margem Bruta Total"))

        for j, (orig, _, tipo, _) in enumerate(col_defs, start=1):
            if orig == "_pct_margem":
                if venda_row < 100.0:
                    valor = None
                else:
                    valor = margem_row / venda_row
            else:
                valor = row.get(orig)
                if tipo in ("moeda", "du", "pct", "num2"):
                    valor = _to_float(valor)
                elif tipo == "int":
                    valor = int(_to_float(valor))
                else:
                    valor = _sanitizar_excel_str(str(valor) if pd.notna(valor) else "")
            cell = ws.cell(row=row_idx, column=j, value=valor)
            cell.border = _BORDA_FINA
            if zebra and tipo != "check":
                cell.fill = zebra
            if tipo == "moeda":
                cell.number_format = '#,##0.00;[Red]-#,##0.00'
            elif tipo == "pct":
                cell.number_format = "0.0%"
            elif tipo == "du":
                cell.number_format = "0.0"
                cell.alignment = Alignment(horizontal="center")
            elif tipo == "num2":
                cell.number_format = "0.00"
            elif tipo == "int":
                cell.number_format = "0"
                cell.alignment = Alignment(horizontal="center")
            elif tipo == "check":
                _estilo_check(cell, str(valor), eh_interna)
        row_idx += 1

    data_end = row_idx - 1
    if data_end >= data_start:
        tot_r = row_idx
        ws.cell(row=tot_r, column=2, value="TOTAL").font = Font(bold=True, color=_COR_VERDE_ESCURO)
        for j, (orig, _, tipo, _) in enumerate(col_defs, start=1):
            cell = ws.cell(row=tot_r, column=j)
            cell.fill = PatternFill("solid", fgColor=_COR_TOTAL_BG)
            cell.border = _BORDA_TOTAL
            cell.font = Font(bold=True, color=_COR_VERDE_ESCURO)
            col_l = get_column_letter(j)
            if orig in (
                "Venda Revenda", "DESC VER", "Venda Requisição", "DESC REQ",
                "Venda Total", "Desconto Total", "CMV Revenda", "CMV Requisição",
                "Deducao CMV ANA", "CMV Requisicao Final", "Margem Bruta Total",
            ):
                cell.value = f"=SUM({col_l}{data_start}:{col_l}{data_end})"
                cell.number_format = '#,##0.00;[Red]-#,##0.00'
            elif orig == "Qtde Dias Uteis":
                cell.value = f"=MAX({col_l}{data_start}:{col_l}{data_end})"
                cell.number_format = "0.0"
                cell.alignment = Alignment(horizontal="center")
            elif orig == "% Desconto":
                cell.value = f"=IF((K{tot_r}+L{tot_r})=0,0,L{tot_r}/(K{tot_r}+L{tot_r}))"
                cell.number_format = "0.0%"
            elif orig == "Venda/DU":
                cell.value = f"=IF(E{tot_r}=0,0,K{tot_r}/E{tot_r})"
                cell.number_format = '#,##0.00;[Red]-#,##0.00'
            elif orig == "_pct_margem":
                cell.value = f"=IF(K{tot_r}=0,0,S{tot_r}/K{tot_r})"
                cell.number_format = "0.0%"
            elif orig == "Markup Total":
                cell.value = f"=IF((O{tot_r}+R{tot_r})=0,0,K{tot_r}/(O{tot_r}+R{tot_r}))"
                cell.number_format = "0.00"
        ws.row_dimensions[tot_r].height = 22
        ws.auto_filter.ref = f"A{header_row}:{ultima_col}{data_end}"

    ws.freeze_panes = f"C{data_start}"
    _ajustar_larguras(ws, [d[3] for d in col_defs])


def _escrever_aba_comparativo(
    wb: Workbook,
    df_mes: pd.DataFrame,
    df_anterior: pd.DataFrame,
    periodo_selecionado: str,
    periodo_anterior: str,
) -> None:
    ws = wb.create_sheet("Comparativo vs Anterior")
    dt_ini, dt_fim = _datas_periodo(df_mes, periodo_selecionado)
    dt_ini_a, dt_fim_a = _datas_periodo(df_anterior, periodo_anterior)
    du_at = _du_periodo(df_mes)
    du_ant = _du_periodo(df_anterior)

    headers = [
        ("Nome da Loja", "texto", 20),
        ("Tipo", "texto", 12),
        ("Venda Atual", "moeda", 16),
        ("Venda Anterior", "moeda", 16),
        ("Δ Venda (R$)", "delta", 15),
        ("Δ Venda (%)", "pct_delta", 12),
        ("Margem Atual", "moeda", 16),
        ("Margem Anterior", "moeda", 16),
        ("Δ Margem (R$)", "delta", 15),
        ("Δ Margem (%)", "pct_delta", 12),
        ("Markup Atual", "num2", 13),
        ("Markup Anterior", "num2", 14),
        ("Δ Markup", "delta_num2", 12),
    ]
    ultima_col = get_column_letter(len(headers))

    ws["A1"] = "Comparativo por Filial — Atual vs Período Anterior"
    ws["A1"].font = Font(bold=True, size=14, color=_COR_VERDE_ESCURO)
    ws.merge_cells(f"A1:{ultima_col}1")
    ws.row_dimensions[1].height = 24

    ws["A2"] = (
        f"Atual: {dt_ini} a {dt_fim} ({fmt_num_br(du_at, 1)} DU)  |  "
        f"Anterior: {dt_ini_a} a {dt_fim_a} ({fmt_num_br(du_ant, 1)} DU)"
    )
    ws["A2"].font = Font(italic=True, size=10, color="374151")
    ws["A2"].fill = PatternFill("solid", fgColor=_COR_SUBTITULO)
    ws.merge_cells(f"A2:{ultima_col}2")
    ws.row_dimensions[2].height = 18

    header_row = 4
    for j, (titulo, _, _) in enumerate(headers, start=1):
        c = ws.cell(row=header_row, column=j, value=titulo)
        c.font = Font(bold=True, color="FFFFFF", size=10)
        c.fill = PatternFill("solid", fgColor=_COR_VERDE_HEADER)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[header_row].height = 28

    df_comp = _mesclar_periodos_por_filial(df_mes, df_anterior)
    df_comp["_tipo"] = df_comp["Nome da Loja"].apply(lambda n: "Interna" if n in LOJAS_OCULTAS_GRAFICOS else "Comercial")
    df_comp["_dif_venda"] = df_comp["Venda Total_AT"] - df_comp["Venda Total_ANT"]
    df_comp["_ordem_tipo"] = df_comp["_tipo"].map({"Comercial": 0, "Interna": 1})
    df_comp = df_comp.sort_values(["_ordem_tipo", "_dif_venda"], ascending=[True, False])

    data_start = header_row + 1
    row_idx = data_start
    for _, row in df_comp.iterrows():
        v_at = _to_float(row.get("Venda Total_AT"))
        v_ant = _to_float(row.get("Venda Total_ANT"))
        m_at = _to_float(row.get("Margem Bruta Total_AT"))
        m_ant = _to_float(row.get("Margem Bruta Total_ANT"))
        mk_at = _to_float(row.get("Markup Total_AT"))
        mk_ant = _to_float(row.get("Markup Total_ANT"))
        tipo_loja = str(row["_tipo"])
        zebra = PatternFill("solid", fgColor=_COR_ZEBRA) if (row_idx - data_start) % 2 == 1 else None

        vals = [
            _sanitizar_excel_str(str(row.get("Nome da Loja", ""))),
            tipo_loja,
            v_at,
            v_ant,
            f"=C{row_idx}-D{row_idx}",
            f"=IF(D{row_idx}=0,0,(C{row_idx}-D{row_idx})/D{row_idx})",
            m_at,
            m_ant,
            f"=G{row_idx}-H{row_idx}",
            f'=IF(H{row_idx}<=0,"",(G{row_idx}-H{row_idx})/H{row_idx})',
            mk_at,
            mk_ant,
            f"=K{row_idx}-L{row_idx}",
        ]
        cor_dv = _cor_variacao(v_at - v_ant).replace("#", "")
        cor_dm = _cor_variacao(m_at - m_ant).replace("#", "")
        cor_dmk = _cor_variacao(mk_at - mk_ant).replace("#", "")

        for j, (val, (_, tipo_col, _)) in enumerate(zip(vals, headers), start=1):
            c = ws.cell(row=row_idx, column=j, value=val)
            c.border = _BORDA_FINA
            if zebra:
                c.fill = zebra
            if tipo_col in ("moeda", "delta"):
                c.number_format = '#,##0.00;[Red]-#,##0.00'
            elif tipo_col == "pct_delta":
                c.number_format = '+0.0%;[Red]-0.0%;0.0%'
            elif tipo_col in ("num2", "delta_num2"):
                c.number_format = "0.00"
            if j == 2:
                c.alignment = Alignment(horizontal="center")
            if j in (5, 6):
                c.font = Font(bold=(j == 5), color=cor_dv)
            elif j in (9, 10):
                c.font = Font(bold=(j == 9), color=cor_dm)
            elif j == 13:
                c.font = Font(color=cor_dmk)
        row_idx += 1

    data_end = row_idx - 1
    if data_end >= data_start:
        for rotulo, usar_sumif in (("TOTAL COMERCIAL", True), ("TOTAL GERAL", False)):
            r = row_idx
            ws.cell(row=r, column=1, value=rotulo)
            ws.cell(row=r, column=2, value="Comercial" if usar_sumif else "Rede")
            if usar_sumif:
                ws.cell(row=r, column=3, value=f'=SUMIF(B{data_start}:B{data_end},"Comercial",C{data_start}:C{data_end})')
                ws.cell(row=r, column=4, value=f'=SUMIF(B{data_start}:B{data_end},"Comercial",D{data_start}:D{data_end})')
                ws.cell(row=r, column=7, value=f'=SUMIF(B{data_start}:B{data_end},"Comercial",G{data_start}:G{data_end})')
                ws.cell(row=r, column=8, value=f'=SUMIF(B{data_start}:B{data_end},"Comercial",H{data_start}:H{data_end})')
            else:
                ws.cell(row=r, column=3, value=f"=SUM(C{data_start}:C{data_end})")
                ws.cell(row=r, column=4, value=f"=SUM(D{data_start}:D{data_end})")
                ws.cell(row=r, column=7, value=f"=SUM(G{data_start}:G{data_end})")
                ws.cell(row=r, column=8, value=f"=SUM(H{data_start}:H{data_end})")
            ws.cell(row=r, column=5, value=f"=C{r}-D{r}")
            ws.cell(row=r, column=6, value=f"=IF(D{r}=0,0,(C{r}-D{r})/D{r})")
            ws.cell(row=r, column=9, value=f"=G{r}-H{r}")
            ws.cell(row=r, column=10, value=f'=IF(H{r}<=0,"",(G{r}-H{r})/H{r})')

            for j, (_, tipo_col, _) in enumerate(headers, start=1):
                c = ws.cell(row=r, column=j)
                c.fill = PatternFill("solid", fgColor=_COR_TOTAL_BG)
                c.border = _BORDA_TOTAL
                c.font = Font(bold=True, color=_COR_VERDE_ESCURO)
                if tipo_col in ("moeda", "delta"):
                    c.number_format = '#,##0.00;[Red]-#,##0.00'
                elif tipo_col == "pct_delta":
                    c.number_format = '+0.0%;[Red]-0.0%;0.0%'
                if j == 2:
                    c.alignment = Alignment(horizontal="center")
            ws.row_dimensions[r].height = 21
            row_idx += 1

    ws.freeze_panes = f"B{data_start}"
    _ajustar_larguras(ws, [h[2] for h in headers])


def gerar_excel_fechamento_bytes(
    df_mes: pd.DataFrame,
    df_anterior: Optional[pd.DataFrame] = None,
    *,
    loja_selecionada: str = "Toda a Rede",
    periodo_selecionado: str = "",
    periodo_anterior: str = "",
) -> bytes:
    """Gera workbook .xlsx executivo formatado com fórmulas reais e aba comparativa."""
    wb = Workbook()
    buffer = io.BytesIO()
    try:
        _escrever_aba_consolidado(wb, df_mes, loja_selecionada)
        if df_anterior is not None and not df_anterior.empty:
            _escrever_aba_comparativo(wb, df_mes, df_anterior, periodo_selecionado, periodo_anterior)
        wb.save(buffer)
    finally:
        wb.close()
    return buffer.getvalue()
