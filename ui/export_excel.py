"""Helper único para download de Excel no dashboard (BytesIO + botão)."""
from __future__ import annotations

import io
from typing import Dict, Mapping, Optional, Union

import pandas as pd
import streamlit as st

SheetValue = Union[pd.DataFrame, Mapping]


def excel_bytes(sheets: Dict[str, SheetValue]) -> bytes:
    """Gera bytes .xlsx a partir de um dict nome_aba -> DataFrame (ou vazio)."""
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        wrote = 0
        for name, payload in sheets.items():
            safe = (name or "Sheet")[:31]
            if isinstance(payload, pd.DataFrame):
                df = payload
            else:
                df = pd.DataFrame(payload)
            if df is None:
                continue
            if df.empty:
                pd.DataFrame({"mensagem": ["Sem dados nesta aba."]}).to_excel(
                    writer, index=False, sheet_name=safe
                )
            else:
                df.to_excel(writer, index=False, sheet_name=safe)
            wrote += 1
        if wrote == 0:
            pd.DataFrame({"mensagem": ["Sem dados para exportar."]}).to_excel(
                writer, index=False, sheet_name="Resumo"
            )
    return buffer.getvalue()


def download_excel_button(
    label: str,
    sheets: Dict[str, SheetValue],
    file_name: str,
    key: str,
    *,
    help: Optional[str] = None,
) -> None:
    st.download_button(
        label,
        data=excel_bytes(sheets),
        file_name=file_name,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key=key,
        help=help,
    )
