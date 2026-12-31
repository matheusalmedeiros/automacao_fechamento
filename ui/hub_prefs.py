"""Persistência local do layout do Hub Executivo (schema v2 — 8 KPIs em 2×4)."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List

LAYOUT_PATH = Path(__file__).resolve().parents[1] / "data" / "processed" / "hub_layout.json"

SCHEMA_VERSION: int = 2

DEFAULT_KPIS: List[str] = [
    # Linha 1 — Performance Operacional (período selecionado)
    "venda_total",
    "margem_bruta",
    "cmv_total",
    "venda_du",
    # Linha 2 — Resultado & Pulso de Caixa (visão executiva integrada)
    "ebitda_caixa",
    "tesouraria_caixa_livre",
    "tesouraria_caixa_total",
    "tesouraria_dias_negativo",
]

LEGACY_DEFAULT_KPIS: List[str] = [
    "venda_total",
    "margem_bruta",
    "cmv_total",
    "venda_du",
    "du_mes",
    "caixa_saldo",
]

LEGACY_DEFAULT_KPIS_V1_5: List[str] = [
    "venda_total",
    "margem_bruta",
    "cmv_total",
    "venda_du",
    "du_mes",
]

LEGACY_DEFAULT_KPIS_V1_6: List[str] = [
    "venda_total",
    "margem_bruta",
    "cmv_total",
    "venda_du",
    "du_mes",
    "ebitda_caixa",
]

_LEGACY_KPI_DEFAULTS = (
    LEGACY_DEFAULT_KPIS,
    LEGACY_DEFAULT_KPIS_V1_5,
    LEGACY_DEFAULT_KPIS_V1_6,
)

_KPI_ALIASES: Dict[str, str] = {
    "pct_margem": "margem_bruta_pct",
}

DEFAULT_WIDGETS: List[str] = [
    "calendario_du",
    "trend_venda",
    "ranking_delta_venda",
    "alertas_check",
]


def default_layout() -> Dict[str, List[str]]:
    return {
        "pinned_kpis": list(DEFAULT_KPIS),
        "pinned_widgets": list(DEFAULT_WIDGETS),
    }


def _normalizar_kpi_id(kpi_id: str) -> str:
    s = str(kpi_id)
    return _KPI_ALIASES.get(s, s)


def load_layout() -> Dict[str, List[str]]:
    if not LAYOUT_PATH.exists():
        return default_layout()
    try:
        with LAYOUT_PATH.open("r", encoding="utf-8") as f:
            data: Dict[str, Any] = json.load(f)
        kpis = data.get("pinned_kpis")
        widgets = data.get("pinned_widgets")
        if not isinstance(kpis, list) or not isinstance(widgets, list):
            return default_layout()

        raw_version = data.get("schema_version")
        try:
            schema_ver = int(raw_version) if raw_version is not None else 0
        except (TypeError, ValueError):
            schema_ver = 0

        kpis_str = [str(x) for x in kpis]
        widgets_str = [str(x) for x in widgets]
        if not kpis_str and not widgets_str:
            return default_layout()
        if schema_ver < SCHEMA_VERSION or kpis_str in _LEGACY_KPI_DEFAULTS:
            kpis_final = list(DEFAULT_KPIS)
        else:
            kpis_final = [_normalizar_kpi_id(x) for x in kpis_str]

        return {
            "pinned_kpis": kpis_final,
            "pinned_widgets": widgets_str if (widgets_str or kpis_final) else list(DEFAULT_WIDGETS),
        }
    except Exception:
        return default_layout()


def save_layout(pinned_kpis: List[str], pinned_widgets: List[str]) -> bool:
    if not pinned_kpis and not pinned_widgets:
        return False
    tmp_path: Path | None = None
    try:
        LAYOUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "pinned_kpis": [_normalizar_kpi_id(x) for x in pinned_kpis],
                "pinned_widgets": [str(x) for x in pinned_widgets],
            },
            ensure_ascii=False,
            indent=2,
        )
        fd, tmp_name = tempfile.mkstemp(
            dir=str(LAYOUT_PATH.parent),
            prefix=".hub_layout.",
            suffix=".tmp",
        )
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, LAYOUT_PATH)
        return True
    except Exception:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        return False
