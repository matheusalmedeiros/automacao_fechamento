"""Relatório Excel da conciliação Qive x Conta Azul, formatado para leitura direta."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Union

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from src.conciliacao_fiscal import (
    JANELA_DUPLICIDADE_QIVE_DIAS,
    PRAZO_MANIFESTACAO_DIAS,
    TOLERANCIA_CENTAVOS,
    ResultadoConciliacaoFiscal,
    brl as _brl,
)

MESES = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho",
         "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"]

COR_CABECALHO = "1F3864"
CORES_STATUS = {
    "Alta": ("F8CBAD", "9C0006"),
    "Média": ("FFE699", "7F6000"),
    "Baixa": ("DDEBF7", "1F4E78"),
    "Info": ("EDEDED", "404040"),
    "OK": ("C6EFCE", "006100"),
    "Divergência": ("F8CBAD", "9C0006"),
    "VERIFICAR": ("F8CBAD", "9C0006"),
    "ATENÇÃO": ("FFE699", "7F6000"),
    "INFO": ("EDEDED", "404040"),
}
ORDEM_PRIORIDADE = {"Alta": 0, "Média": 1, "Baixa": 2, "Info": 3, "": 4}
BORDA = Border(bottom=Side(style="thin", color="D9D9D9"))

ABA_RESUMO = "Resumo"
ABA_SEM_ETIQUETA = "1A Sem etiqueta"
ABA_NAO_MANIF = "1B Não manifestadas"
ABA_FALTA_CA = "2A Falta no Conta Azul"
ABA_FALTA_QIVE = "2B Falta no Qive"
ABA_DIVERG = "2C Divergência de valores"
ABA_DUP = "2D Duplicidades"
ABA_CONC = "Conciliados"
ABA_BASE_QIVE = "Base Qive"
ABA_BASE_CA = "Base Conta Azul"
ABA_CRITERIOS = "Critérios"


@dataclass(frozen=True)
class Col:
    origem: str
    titulo: str
    tipo: str = "texto"  # texto | moeda | data | int | pct | status | longo
    largura: Optional[float] = None


def _mes_extenso(p: pd.Period) -> str:
    return f"{MESES[p.month - 1]}/{p.year}"


def _fmt_cnpj(doc: object) -> str:
    if not isinstance(doc, str) or not doc:
        return ""
    if len(doc) == 14:
        return f"{doc[:2]}.{doc[2:5]}.{doc[5:8]}/{doc[8:12]}-{doc[12:]}"
    if len(doc) == 11:
        return f"{doc[:3]}.{doc[3:6]}.{doc[6:9]}-{doc[9:]}"
    return doc


_EXCEL_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _sanitizar_excel_str(texto: str) -> str:
    """Previne Excel Formula Injection em strings exportadas."""
    if texto and texto.startswith(_EXCEL_FORMULA_PREFIXES):
        return "'" + texto
    return texto


def _fmt_dt_meta(val: object) -> str:
    if val is None:
        return "—"
    try:
        if pd.isna(val):
            return "—"
    except (TypeError, ValueError):
        pass
    try:
        return f"{val:%d/%m/%Y}"
    except (TypeError, ValueError):
        return str(val)


def _valor_celula(v: object) -> object:
    if v is None:
        return None
    if isinstance(v, (list, tuple, set)):
        return _sanitizar_excel_str(", ".join(str(x) for x in v))
    if isinstance(v, pd.Period):
        return f"{v.month:02d}/{v.year}"
    if isinstance(v, pd.Timestamp):
        return None if pd.isna(v) else v.to_pydatetime()
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        return None if np.isnan(v) else float(v)
    if isinstance(v, (np.bool_, bool)):
        return "Sim" if v else "Não"
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(v, str):
        return _sanitizar_excel_str(v)
    return v


def _ordenar(df: pd.DataFrame, col_prioridade: Optional[str], extra: Sequence[str] = (), ascending: Sequence[bool] = ()) -> pd.DataFrame:
    if df.empty:
        return df
    df = df.copy()
    chaves, asc = [], []
    if col_prioridade and col_prioridade in df:
        df["_ord"] = df[col_prioridade].map(ORDEM_PRIORIDADE).fillna(9)
        chaves.append("_ord"); asc.append(True)
    chaves += list(extra); asc += list(ascending) or [True] * len(extra)
    return df.sort_values(chaves, ascending=asc, kind="stable").drop(columns="_ord", errors="ignore")


def _pintar(cell, chave: str) -> None:
    cores = CORES_STATUS.get(chave)
    if cores:
        cell.fill = PatternFill("solid", fgColor=cores[0])
        cell.font = Font(bold=True, color=cores[1])


def _escrever_aba(wb: Workbook, nome: str, titulo: str, explicacao: str, df: pd.DataFrame, colunas: Sequence[Col]) -> Worksheet:
    ws = wb.create_sheet(nome)
    ws.sheet_view.showGridLines = False
    ws["A1"] = titulo
    ws["A1"].font = Font(bold=True, size=14, color=COR_CABECALHO)
    ws["A2"] = explicacao
    ws["A2"].alignment = Alignment(wrap_text=True, vertical="top")
    ws["A2"].font = Font(italic=True, color="404040")
    ultima = get_column_letter(max(len(colunas), 1))
    ws.merge_cells(f"A2:{ultima}2")
    ws.row_dimensions[2].height = max(30, 15 * (1 + len(explicacao) // 160))
    ws["A3"] = "← Voltar ao Resumo"
    ws["A3"].hyperlink = f"#'{ABA_RESUMO}'!A1"
    ws["A3"].font = Font(color="0563C1", underline="single")

    linha_cab = 5
    for j, c in enumerate(colunas, start=1):
        cell = ws.cell(row=linha_cab, column=j, value=c.titulo)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=COR_CABECALHO)
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    ws.row_dimensions[linha_cab].height = 32

    if df is None or df.empty:
        ws.cell(row=linha_cab + 1, column=1, value="Nenhuma ocorrência encontrada.").font = Font(bold=True, color="006100")
    else:
        for i, registro in enumerate(df.itertuples(index=False), start=linha_cab + 1):
            dados = registro._asdict()
            for j, c in enumerate(colunas, start=1):
                valor = _valor_celula(dados.get(c.origem))
                if c.tipo == "moeda" and isinstance(valor, (int, float)):
                    valor = round(valor, 2)
                cell = ws.cell(row=i, column=j, value=valor)
                cell.border = BORDA
                if c.tipo == "moeda":
                    cell.number_format = '#,##0.00;[Red]-#,##0.00'
                elif c.tipo == "data":
                    cell.number_format = "dd/mm/yyyy"
                elif c.tipo == "pct":
                    cell.number_format = "0.0%;[Red]-0.0%"
                elif c.tipo == "int":
                    cell.number_format = "0"
                elif c.tipo == "status" and isinstance(valor, str):
                    _pintar(cell, valor)
                    cell.alignment = Alignment(horizontal="center", vertical="top")
                if c.tipo == "longo":
                    cell.alignment = Alignment(wrap_text=True, vertical="top")
        ws.auto_filter.ref = f"A{linha_cab}:{ultima}{linha_cab + len(df)}"

    for j, c in enumerate(colunas, start=1):
        padrao = {"moeda": 14, "data": 12, "int": 9, "pct": 9, "status": 12, "longo": 45}.get(c.tipo, 18)
        ws.column_dimensions[get_column_letter(j)].width = c.largura or padrao
    ws.freeze_panes = ws.cell(row=linha_cab + 1, column=1)
    return ws


# ------------------------------------------------------------------------ resumo


def _linha_resumo(ws: Worksheet, linha: int, rotulo: str, status: str, qtde: Optional[int], valor: Optional[float], acao: str, aba: Optional[str]) -> None:
    ws.cell(row=linha, column=1, value=rotulo).alignment = Alignment(wrap_text=True, vertical="center", indent=1)
    c = ws.cell(row=linha, column=2, value=status)
    _pintar(c, status)
    c.alignment = Alignment(horizontal="center", vertical="center")
    q = ws.cell(row=linha, column=3, value=qtde)
    q.alignment = Alignment(horizontal="center", vertical="center")
    q.font = Font(bold=True)
    v = ws.cell(row=linha, column=4, value=round(valor, 2) if valor is not None else None)
    v.number_format = '#,##0.00'
    v.alignment = Alignment(vertical="center")
    ws.cell(row=linha, column=5, value=acao).alignment = Alignment(wrap_text=True, vertical="center")
    if aba:
        a = ws.cell(row=linha, column=6, value=f"Ver aba → {aba}")
        a.hyperlink = f"#'{aba}'!A1"
        a.font = Font(color="0563C1", underline="single")
        a.alignment = Alignment(vertical="center")
    for col in range(1, 7):
        ws.cell(row=linha, column=col).border = BORDA
    ws.row_dimensions[linha].height = 30


def _secao(ws: Worksheet, linha: int, texto: str) -> None:
    ws.merge_cells(start_row=linha, start_column=1, end_row=linha, end_column=6)
    c = ws.cell(row=linha, column=1, value=texto)
    c.font = Font(bold=True, color="FFFFFF", size=12)
    c.fill = PatternFill("solid", fgColor=COR_CABECALHO)
    c.alignment = Alignment(vertical="center", indent=1)
    ws.row_dimensions[linha].height = 24


def _status(qtde: int, nivel: str = "VERIFICAR") -> str:
    return nivel if qtde else "OK"


def _soma(df: pd.DataFrame, col: str, mask=None) -> float:
    if df is None or df.empty or col not in df:
        return 0.0
    s = df.loc[mask, col] if mask is not None else df[col]
    return float(s.abs().sum())


def _conta(df: pd.DataFrame, col: str, valor: str) -> pd.Series:
    if df is None or df.empty or col not in df:
        return pd.Series(dtype=bool)
    return df[col] == valor


def _escrever_resumo(wb: Workbook, r: ResultadoConciliacaoFiscal, arquivos: Sequence[str]) -> None:
    ws = wb.active
    ws.title = ABA_RESUMO
    ws.sheet_view.showGridLines = False
    meta = r.metadados
    mes = _mes_extenso(r.mes_referencia)

    ws["A1"] = "Conciliação Fiscal x Financeiro — Qive x Conta Azul"
    ws["A1"].font = Font(bold=True, size=16, color=COR_CABECALHO)
    ws["A2"] = (
        f"Mês de referência do cruzamento: {mes}   |   "
        f"Qive: {_fmt_dt_meta(meta['qive_inicio'])} a {_fmt_dt_meta(meta['qive_fim'])} ({meta['qive_total']} NFs)   |   "
        f"Conta Azul: {_fmt_dt_meta(meta['ca_inicio'])} a {_fmt_dt_meta(meta['ca_fim'])} ({meta['ca_mes_total']} lançamentos)"
    )
    ws["A3"] = f"Gerado em {dt.datetime.now():%d/%m/%Y %H:%M}   |   Arquivos: " + "  +  ".join(Path(a).name for a in arquivos)
    ws["A3"].font = Font(italic=True, color="7F7F7F")

    linha = 5
    for j, t in enumerate(["Verificação", "Situação", "Qtde", "Valor (R$)", "O que fazer", "Onde ver"], start=1):
        c = ws.cell(row=linha, column=j, value=t)
        c.font = Font(bold=True, color=COR_CABECALHO)
        c.border = Border(bottom=Side(style="medium", color=COR_CABECALHO))
    linha += 1

    # 1. Status Qive
    _secao(ws, linha, f"1. STATUS NO QIVE — todas as {meta['qive_total']} NFs do arquivo"); linha += 1
    se = r.sem_etiqueta
    m_se = _conta(se, "prioridade", "Alta")
    _linha_resumo(ws, linha, "NFs sem etiqueta", _status(int(m_se.sum())), int(m_se.sum()), _soma(se, "valor", m_se),
                  "Etiquetar no Qive. NFs canceladas sem etiqueta aparecem na aba como 'Info'.", ABA_SEM_ETIQUETA); linha += 1
    nm = r.nao_manifestadas
    m_sem = _conta(nm, "situacao_manifestacao", "Sem nenhuma manifestação")
    _linha_resumo(ws, linha, "NFs sem nenhuma manifestação", _status(int(m_sem.sum())), int(m_sem.sum()), _soma(nm, "valor", m_sem),
                  "Manifestar no Qive (Confirmação, Desconhecimento ou Operação não realizada).", ABA_NAO_MANIF); linha += 1
    m_cien = nm["situacao_manifestacao"].str.startswith("Somente Ciência") if not nm.empty else pd.Series(dtype=bool)
    _linha_resumo(ws, linha, "NFs só com 'Ciência da Operação' (sem manifestação conclusiva)", _status(int(m_cien.sum()), "ATENÇÃO"),
                  int(m_cien.sum()), _soma(nm, "valor", m_cien),
                  f"Registrar a manifestação conclusiva. Prazo de referência: {PRAZO_MANIFESTACAO_DIAS} dias da emissão.", ABA_NAO_MANIF); linha += 1
    if not nm.empty:
        m_urg = m_cien & (nm["dias_restantes"] <= 30)
        _linha_resumo(ws, linha, "   ↳ dessas, com prazo vencendo em até 30 dias", _status(int(m_urg.sum())), int(m_urg.sum()),
                      _soma(nm, "valor", m_urg), "Priorizar estas manifestações.", ABA_NAO_MANIF); linha += 1
    canc = int(r.nfs["status"].str.lower().str.startswith("cancel").sum())
    _linha_resumo(ws, linha, "NFs canceladas no período (informativo)", "INFO", canc, None,
                  "Não exigem etiqueta nem manifestação; não devem ter pagamento.", ABA_BASE_QIVE); linha += 2

    # 2. Cruzamento
    _secao(ws, linha, f"2. CRUZAMENTO FINANCEIRO x FISCAL — {mes}"); linha += 1
    validas, conc_nfs = meta["qive_mes_validas"], meta["qive_mes_conciliadas"]
    pct = f" ({conc_nfs / validas:.0%})" if validas else ""
    _linha_resumo(ws, linha, f"NFs de {mes} no Qive (sem canceladas/bonificações) com pagamento no Conta Azul", "INFO",
                  conc_nfs, None, f"{conc_nfs} de {validas} NFs{pct} tiveram pagamento no mês.", ABA_CONC); linha += 1

    fc = r.falta_conta_azul
    for prio, rotulo, acao, nivel in (
        ("Alta", "Falta no Conta Azul — deveria ter pagamento no mês", "Verificar se a NF foi lançada/paga no Conta Azul.", "VERIFICAR"),
        ("Média", "Falta no Conta Azul — vencimento provável após o mês", "Conferir se está em Contas a Pagar com vencimento futuro.", "ATENÇÃO"),
    ):
        m = _conta(fc, "prioridade", prio)
        _linha_resumo(ws, linha, rotulo, _status(int(m.sum()), nivel), int(m.sum()), _soma(fc, "valor", m), acao, ABA_FALTA_CA); linha += 1

    fq = r.falta_qive
    for prio, rotulo, acao, nivel in (
        ("Alta", "Falta no Qive — NF citada / fornecedor de NF-e sem nota no Qive", "Localizar a NF (fornecedor, SEFAZ) ou corrigir nº no Conta Azul.", "VERIFICAR"),
        ("Média", "Falta no Qive — compra de mercadoria sem NF-e localizada", "Confirmar se houve NF-e e cobrar o fornecedor.", "ATENÇÃO"),
        ("Baixa", "Falta no Qive — serviços, consumo e caixinha (NFS-e/cupom)", "Normalmente fora do Qive NF-e; conferir só se necessário.", "INFO"),
        ("Info", f"Falta no Qive — NF anterior a {_fmt_dt_meta(meta['qive_inicio'])} (fora do período do relatório)", "Não verificável com este arquivo do Qive.", "INFO"),
    ):
        m = _conta(fq, "prioridade", prio)
        _linha_resumo(ws, linha, rotulo, _status(int(m.sum()), nivel), int(m.sum()), _soma(fq, "valor", m), acao, ABA_FALTA_QIVE); linha += 1

    dv = r.divergencias
    vazio = pd.Series(dtype=bool)
    m_canc = dv["nf_cancelada"].astype(bool) if not dv.empty else vazio
    if m_canc.any():
        _linha_resumo(ws, linha, "NF CANCELADA no Qive com pagamento no Conta Azul", "VERIFICAR", int(m_canc.sum()),
                      _soma(dv, "valor_pago", m_canc), "Pagamento indevido? Verificar estorno/substituição da NF.", ABA_DIVERG); linha += 1
    for prio, nivel in (("Alta", "VERIFICAR"), ("Média", "ATENÇÃO"), ("Baixa", "INFO")):
        m = (_conta(dv, "severidade", prio) & dv["div_valor"] & ~m_canc) if not dv.empty else vazio
        _linha_resumo(ws, linha, f"Divergência de valores — severidade {prio}", _status(int(m.sum()), nivel), int(m.sum()),
                      _soma(dv, "diferenca", m), "Valor = soma das diferenças. Ver causa provável na aba.", ABA_DIVERG); linha += 1
    m_num = dv["div_numero"].astype(bool) if not dv.empty else vazio
    _linha_resumo(ws, linha, "Nº da NF no Conta Azul diferente do Qive (vinculado por CNPJ + valor + data)",
                  _status(int(m_num.sum()), "ATENÇÃO"), int(m_num.sum()), _soma(dv, "valor_titulo", m_num),
                  "Corrigir o nº da NF na descrição do lançamento.", ABA_DIVERG); linha += 1

    dp = r.duplicidades
    for base, filtro, rotulo, nivel in (
        ("Qive", "Mesma chave|Mesmo emitente", "Duplicidade no Qive — mesma NF repetida", "VERIFICAR"),
        ("Qive", "Suspeita", "Duplicidade no Qive — suspeita (mesmo emitente/valor/destinatário em poucos dias)", "ATENÇÃO"),
        ("Conta Azul", "Mesma NF", "Duplicidade no Conta Azul — mesma NF/parcela paga mais de uma vez", "VERIFICAR"),
        ("Conta Azul", "idêntico", "Duplicidade no Conta Azul — lançamentos idênticos", "ATENÇÃO"),
    ):
        if dp.empty:
            qtd, val = 0, 0.0
        else:
            sub = dp[(dp["base"] == base) & dp["tipo_duplicidade"].str.contains(filtro)]
            qtd = sub["grupo"].nunique()
            val = float(sum(g["valor"].abs().iloc[1:].sum() for _, g in sub.groupby("grupo")))
        _linha_resumo(ws, linha, rotulo, _status(qtd, nivel), qtd, val,
                      "Qtde = grupos de duplicidade. Valor = cópias excedentes.", ABA_DUP); linha += 1
    linha += 1

    # 3. Cobertura
    _secao(ws, linha, "3. COBERTURA DO CRUZAMENTO (para entender os números acima)"); linha += 1
    _linha_resumo(ws, linha, f"Lançamentos do Conta Azul em {mes}", "INFO", meta["ca_mes_total"], None,
                  "Total do extrato no mês de referência.", ABA_BASE_CA); linha += 1
    _linha_resumo(ws, linha, "   ↳ que deveriam ter documento fiscal (despesas com NF/fornecedor)", "INFO", meta["ca_escopo"], None,
                  "Receitas, transferências, folha, impostos e tarifas ficam fora do cruzamento.", ABA_BASE_CA); linha += 1
    pct_ca = f" ({meta['ca_escopo_conciliados'] / meta['ca_escopo']:.0%})" if meta["ca_escopo"] else ""
    _linha_resumo(ws, linha, "   ↳ vinculados a uma NF do Qive", "OK", meta["ca_escopo_conciliados"], None,
                  f"{meta['ca_escopo_conciliados']} de {meta['ca_escopo']}{pct_ca}.", ABA_CONC); linha += 1
    _linha_resumo(ws, linha, "   ↳ pagamentos de NFs emitidas em meses anteriores", "INFO", meta["ca_nfs_mes_anterior"], None,
                  f"Parcelas pagas em {mes} de NFs de meses anteriores — conciliadas contra o Qive completo.", ABA_CONC); linha += 2

    _secao(ws, linha, "COMO LER"); linha += 1
    notas = [
        "Cores: vermelho = agir agora; amarelo = conferir; azul/cinza = informativo; verde = sem pendência.",
        "Cada aba traz a coluna 'Linha' do arquivo original para localizar o registro rapidamente (filtros já ativados).",
        "O Conta Azul não traz a chave da NF: o vínculo usa CNPJ + nº da NF escrito na descrição (confiança Alta) e, na falta, nº + nome/valor ou CNPJ + valor (confiança Média).",
        f"Diferenças de até {_brl(TOLERANCIA_CENTAVOS)} por parcela são tratadas como arredondamento e não entram em Divergências.",
        "Nas abas de 'Falta', a coluna 'Possível correspondente' aponta pendências do outro lado com o mesmo valor (pista para conferir, não vínculo).",
        "'Falta no Conta Azul' compara a data de emissão com o prazo médio de pagamento do fornecedor (histórico deste extrato) para separar o que já deveria estar pago do que vence depois do mês.",
        "Critérios completos na aba 'Critérios'.",
    ]
    for n in notas:
        ws.merge_cells(start_row=linha, start_column=1, end_row=linha, end_column=6)
        c = ws.cell(row=linha, column=1, value=f"•  {n}")
        c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[linha].height = 30
        linha += 1

    for col, w in zip("ABCDEF", (62, 13, 8, 15, 62, 30)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A6"


# ------------------------------------------------------------------------ abas


def _preparar(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    df = df.copy()
    for col in ("cnpj_emitente", "cnpj", "cnpj_destinatario"):
        if col in df:
            df[col] = df[col].map(_fmt_cnpj)
    if "valor" in df and "tipo" in df:
        df["valor_abs"] = df["valor"].abs()
    if "nfs_citadas" in df:
        df["nfs_citadas"] = df["nfs_citadas"].map(lambda l: ", ".join(str(x) for x in l))
    return df


def _criterios(wb: Workbook, r: ResultadoConciliacaoFiscal) -> None:
    ws = wb.create_sheet(ABA_CRITERIOS)
    ws.sheet_view.showGridLines = False
    ws["A1"] = "Critérios utilizados"
    ws["A1"].font = Font(bold=True, size=14, color=COR_CABECALHO)
    textos = [
        ("1A Sem etiqueta", "NF do Qive com a coluna 'Etiquetas' vazia (arquivo inteiro). Canceladas aparecem como 'Info'."),
        ("1B Não manifestadas", f"NF sem manifestação conclusiva (Confirmada / Desconhecida / Operação não realizada). 'Ciente' = só Ciência da Operação. Prazo de referência: {PRAZO_MANIFESTACAO_DIAS} dias da emissão."),
        ("Mês de referência", f"{_mes_extenso(r.mes_referencia)} — mês predominante do extrato Conta Azul. 'Falta no Conta Azul' usa apenas NFs do Qive emitidas nesse mês."),
        ("Escopo do Conta Azul", "Entram no cruzamento apenas despesas que deveriam ter documento fiscal. Ficam fora: receitas (o Qive traz só NFs de compra), transferências, saldos, folha, impostos, tarifas e similares."),
        ("Vínculo NF x lançamento", "1) CNPJ do fornecedor + nº da NF citado na descrição ('NF 123', 'NF:123', 'NF 10 e 11'); 2) nº da NF + nome do emitente ou valor compatível; 3) CNPJ + número solto na descrição; 4) CNPJ + valor da parcela (sem nº de NF) ou CNPJ + valor + data quando o nº digitado não existe no Qive."),
        ("NFs de meses anteriores", "Pagamentos do mês de NFs emitidas antes dele são vinculados ao Qive completo (90 dias), para não serem apontados falsamente como 'Falta no Qive'."),
        ("Parcelas", "Lidas da descrição ('2/3', 'Parc. 1/10'). Valor esperado = valor da NF ÷ nº de parcelas. Se as parcelas forem desiguais mas o total do parcelamento fechar com a NF, o lançamento é considerado OK."),
        ("Divergência", f"|valor do título − valor esperado| > {_brl(TOLERANCIA_CENTAVOS)}. Severidade Alta: ≥ R$ 100 ou ≥ 5%; Média: ≥ R$ 5; Baixa: abaixo disso. A causa provável testa retenções usuais (IRRF 1%/1,5%, PIS/COFINS/CSLL 4,65%, ISS, INSS 11%), juros/multa e parcelamento não indicado."),
        ("Falta no Conta Azul", "NF do mês sem nenhum lançamento vinculado. Vencimento estimado = emissão + prazo mediano do fornecedor entre emissão e 1º pagamento (ou média geral). Canceladas e CFOPs de bonificação/remessa (5910/6910 etc.) não exigem pagamento."),
        ("Falta no Qive", "Lançamento no escopo sem NF vinculada. Alta: fornecedor que emite NF-e ou NF citada (não encontrada); Média: mercadoria sem NF-e localizada; Baixa: serviços/consumo/caixinha (NFS-e, faturas, cupons); Info: NF anterior ao início do relatório Qive."),
        ("Duplicidades", f"Qive: mesma chave; mesmo emitente + nº + série; suspeita de mesmo emitente + destinatário + valor em até {JANELA_DUPLICIDADE_QIVE_DIAS} dias. Conta Azul: mesma NF e parcela paga mais de uma vez; lançamentos idênticos (data, descrição, valor, conta, categoria)."),
    ]
    for i, (t, d) in enumerate(textos, start=3):
        ws.cell(row=i, column=1, value=t).font = Font(bold=True)
        c = ws.cell(row=i, column=2, value=d)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(row=i, column=1).alignment = Alignment(vertical="top")
        ws.row_dimensions[i].height = 15 * (1 + len(d) // 110)
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 120


def gerar_relatorio_excel(r: ResultadoConciliacaoFiscal, caminho: Union[str, Path], arquivos_origem: Sequence[str] = ()) -> Path:
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    mes = _mes_extenso(r.mes_referencia)
    wb = Workbook()
    _escrever_resumo(wb, r, arquivos_origem)

    nf_cols_base = [
        Col("numero", "Nº NF", "int", 11), Col("serie", "Série", "int", 6), Col("emitente", "Emitente", "longo", 40),
        Col("cnpj_emitente", "CNPJ emitente", largura=19), Col("emissao", "Emissão", "data"), Col("valor", "Valor NF (R$)", "moeda"),
    ]

    _escrever_aba(
        wb, ABA_SEM_ETIQUETA, "1A — NFs sem etiqueta no Qive",
        "Todas as NFs do arquivo Qive sem nenhuma etiqueta. Prioridade 'Info' = NF cancelada (etiqueta dispensável).",
        _ordenar(_preparar(r.sem_etiqueta), "prioridade", ["emissao"], [False]),
        [Col("prioridade", "Prioridade", "status"), Col("linha_arquivo", "Linha no Qive", "int"), *nf_cols_base,
         Col("status", "Status SEFAZ", largura=12), Col("manifestacao", "Manifestação", largura=13),
         Col("destinatario", "Destinatário", "longo", 36), Col("observacao", "Observação", "longo", 34), Col("chave", "Chave de acesso", largura=48)],
    )
    _escrever_aba(
        wb, ABA_NAO_MANIF, "1B — NFs sem manifestação conclusiva",
        f"NFs sem manifestação ou apenas com 'Ciência da Operação'. O prazo de referência para a manifestação conclusiva é de {PRAZO_MANIFESTACAO_DIAS} dias da emissão; "
        "prioridade Alta = sem nenhuma manifestação ou prazo vencendo em até 30 dias.",
        _ordenar(_preparar(r.nao_manifestadas), "prioridade", ["dias_restantes"]),
        [Col("prioridade", "Prioridade", "status"), Col("situacao_manifestacao", "Situação", "longo", 40), Col("linha_arquivo", "Linha no Qive", "int"),
         *nf_cols_base, Col("status", "Status SEFAZ", largura=12), Col("manifestacao", "Manifestação atual", largura=13),
         Col("data_manifestacao", "Data manifestação", "data"), Col("prazo_manifestacao", "Prazo (180 dias)", "data"),
         Col("dias_restantes", "Dias restantes", "int"), Col("etiquetas", "Etiquetas", largura=20), Col("chave", "Chave de acesso", largura=48)],
    )
    _escrever_aba(
        wb, ABA_FALTA_CA, f"2A — NFs de {mes} no Qive sem lançamento no Conta Azul",
        f"NFs emitidas em {mes} sem pagamento vinculado no extrato. 'Alta' = pelo prazo usual do fornecedor já deveria ter sido paga dentro do mês; "
        "'Média' = vencimento provável após o mês (conferir Contas a Pagar); 'Info' = cancelada ou bonificação/remessa.",
        _ordenar(_preparar(r.falta_conta_azul), "prioridade", ["valor"], [False]),
        [Col("prioridade", "Prioridade", "status"), Col("situacao", "Situação", "longo", 44), Col("linha_arquivo", "Linha no Qive", "int"),
         *nf_cols_base, Col("cfop", "CFOP", largura=10), Col("etiquetas", "Etiquetas", largura=18),
         Col("prazo_tipico_dias", "Prazo típico (dias)", "int"), Col("base_prazo", "Base do prazo", largura=20),
         Col("vencimento_estimado", "Vencimento estimado", "data"), Col("fornecedor_no_ca_mes", "Fornecedor tem outros pgtos no mês?", largura=14),
         Col("manifestacao", "Manifestação", largura=12), Col("sugestao", "Possível correspondente no CA (mesmo valor)", "longo", 46),
         Col("chave", "Chave de acesso", largura=48)],
    )
    _escrever_aba(
        wb, ABA_FALTA_QIVE, f"2B — Lançamentos de {mes} no Conta Azul sem NF no Qive",
        "Despesas que deveriam ter documento fiscal e não foram vinculadas a nenhuma NF do Qive. "
        "Alta = fornecedor que emite NF-e ou NF citada e não encontrada; Média = mercadoria sem NF-e; Baixa = serviços/consumo/caixinha (NFS-e, faturas, cupons); "
        "Info = NF anterior ao início do relatório Qive.",
        _ordenar(_preparar(r.falta_qive), "prioridade", ["valor"], [True]),
        [Col("prioridade", "Prioridade", "status"), Col("situacao", "Situação", "longo", 46), Col("linha_arquivo", "Linha no Conta Azul", "int"),
         Col("data", "Data pagamento", "data"), Col("fornecedor", "Fornecedor (CA)", "longo", 32), Col("cnpj", "CNPJ (CA)", largura=19),
         Col("descricao", "Descrição", "longo", 50), Col("nfs_citadas", "NF citada", largura=12), Col("valor_abs", "Valor (R$)", "moeda"),
         Col("categoria", "Categoria", "longo", 34), Col("conta", "Conta", largura=24), Col("data_nf_estimada", "Data da NF (descrição/competência)", "data"),
         Col("motivo_escopo", "Por que deveria ter NF", "longo", 40),
         Col("sugestao", "Possível correspondente no Qive (mesmo valor)", "longo", 46)],
    )
    _escrever_aba(
        wb, ABA_DIVERG, "2C — NF e lançamento conectados, mas com valores diferentes",
        "Valor esperado = valor da NF ÷ nº de parcelas. Diferença positiva = pago a maior; negativa = pago a menor. "
        f"Diferenças de até {_brl(TOLERANCIA_CENTAVOS)} (arredondamento) não aparecem aqui.",
        _ordenar(_preparar(r.divergencias), "severidade", ["diferenca"], [True]),
        [Col("severidade", "Severidade", "status"), Col("causa_provavel", "Causa provável", "longo", 46), Col("linha_ca", "Linha no Conta Azul", "int"),
         Col("data_pagamento", "Data pagamento", "data"), Col("fornecedor_ca", "Fornecedor (CA)", "longo", 30), Col("descricao_ca", "Descrição (CA)", "longo", 46),
         Col("parcela", "Parcela", largura=8), Col("valor_titulo", "Valor título CA (R$)", "moeda"), Col("valor_pago", "Valor pago (R$)", "moeda"),
         Col("juros_multa", "Juros/multa (R$)", "moeda"), Col("desconto", "Desconto (R$)", "moeda"),
         Col("numeros_nf", "Nº NF (Qive)", largura=12), Col("emitente_nf", "Emitente (Qive)", "longo", 32), Col("emissao_nf", "Emissão NF", "data"),
         Col("status_nf", "Status NF", largura=11), Col("valor_nf", "Valor NF (R$)", "moeda"), Col("valor_esperado", "Valor esperado (R$)", "moeda"),
         Col("diferenca", "Diferença (R$)", "moeda"), Col("diferenca_pct", "Diferença %", "pct"),
         Col("criterio", "Como foi vinculado", "longo", 30), Col("confianca", "Confiança", largura=10)],
    )
    _escrever_aba(
        wb, ABA_DUP, "2D — Duplicidades nas bases originais",
        "Registros do mesmo 'Grupo' são duplicatas entre si. Qive: arquivo inteiro. Conta Azul: mês de referência. "
        "Lançamentos idênticos de tarifas/IOF (valor < R$ 20) vêm como prioridade Baixa — podem ser legítimos.",
        _ordenar(r.duplicidades, "prioridade", ["grupo"]) if not r.duplicidades.empty else r.duplicidades,
        [Col("grupo", "Grupo", largura=8), Col("prioridade", "Prioridade", "status"), Col("base", "Base", largura=11),
         Col("tipo_duplicidade", "Tipo de duplicidade", "longo", 46), Col("linha_arquivo", "Linha no arquivo", "int"),
         Col("data", "Data", "data"), Col("nome", "Emitente / Fornecedor", "longo", 34), Col("documento", "Documento", largura=20),
         Col("descricao", "Descrição / Detalhe", "longo", 50), Col("valor", "Valor (R$)", "moeda"), Col("status", "Status", largura=12)],
    )
    conc = r.conciliados.copy()
    if not conc.empty:
        conc["origem_nf"] = np.where(conc["mes_nf"] == r.mes_referencia, f"NF de {mes}", "NF de mês anterior")
    _escrever_aba(
        wb, ABA_CONC, "Conciliados — lançamentos do Conta Azul vinculados a NFs do Qive",
        "Trilha de auditoria de todos os vínculos encontrados (OK e divergentes). Inclui parcelas pagas no mês de NFs emitidas em meses anteriores.",
        _ordenar(conc, None, ["resultado", "data_pagamento"], [True, True]),
        [Col("resultado", "Resultado", "status"), Col("linha_ca", "Linha no Conta Azul", "int"), Col("data_pagamento", "Data pagamento", "data"),
         Col("fornecedor_ca", "Fornecedor (CA)", "longo", 30), Col("descricao_ca", "Descrição (CA)", "longo", 46), Col("parcela", "Parcela", largura=8),
         Col("valor_titulo", "Valor título CA (R$)", "moeda"), Col("numeros_nf", "Nº NF (Qive)", largura=12), Col("emitente_nf", "Emitente (Qive)", "longo", 32),
         Col("origem_nf", "Origem da NF", largura=18), Col("emissao_nf", "Emissão NF", "data"), Col("valor_nf", "Valor NF (R$)", "moeda"),
         Col("valor_esperado", "Valor esperado (R$)", "moeda"), Col("diferenca", "Diferença (R$)", "moeda"),
         Col("causa_provavel", "Observação", "longo", 40), Col("criterio", "Como foi vinculado", "longo", 30), Col("confianca", "Confiança", largura=10)],
    )
    base_qive = _preparar(r.nfs)
    if not base_qive.empty and "emissao" in base_qive.columns:
        base_qive = base_qive.sort_values("emissao", ascending=False)
    _escrever_aba(
        wb, ABA_BASE_QIVE, "Base Qive anotada",
        "Arquivo Qive completo com o resultado de cada verificação por NF.",
        base_qive,
        [Col("linha_arquivo", "Linha", "int"), *nf_cols_base, Col("status", "Status SEFAZ", largura=12),
         Col("etiquetas", "Etiquetas", largura=20), Col("etiquetada", "Etiquetada?", largura=10), Col("manifestacao", "Manifestação", largura=12),
         Col("situacao_manifestacao", "Situação manifestação", "longo", 34), Col("no_mes_referencia", f"Emitida em {mes}?", largura=12),
         Col("resultado_cruzamento", "Resultado do cruzamento", "longo", 46), Col("linhas_conta_azul", "Linhas no Conta Azul", largura=16),
         Col("cfop", "CFOP", largura=10), Col("destinatario", "Destinatário", "longo", 32), Col("chave", "Chave de acesso", largura=48)],
    )
    base_ca = _preparar(r.lancamentos)
    if not base_ca.empty and {"data", "linha_arquivo"}.issubset(base_ca.columns):
        base_ca = base_ca.sort_values(["data", "linha_arquivo"])
    _escrever_aba(
        wb, ABA_BASE_CA, f"Base Conta Azul anotada — {mes}",
        "Extrato completo do mês com o resultado de cada lançamento no cruzamento.",
        base_ca,
        [Col("linha_arquivo", "Linha", "int"), Col("data", "Data", "data"), Col("tipo", "Tipo", largura=9),
         Col("fornecedor", "Fornecedor/cliente", "longo", 30), Col("cnpj", "CNPJ", largura=19), Col("descricao", "Descrição", "longo", 50),
         Col("valor", "Valor (R$)", "moeda"), Col("categoria", "Categoria", "longo", 34), Col("conta", "Conta", largura=24),
         Col("situacao", "Situação CA", largura=11), Col("resultado_cruzamento", "Resultado do cruzamento", "longo", 50),
         Col("nfs_vinculadas", "NF(s) vinculada(s)", largura=14), Col("linhas_qive", "Linhas no Qive", largura=12)],
    )
    _criterios(wb, r)
    wb.save(caminho)
    return caminho
