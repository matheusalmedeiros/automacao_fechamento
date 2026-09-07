"""Persistência local do layout do Hub Executivo."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

LAYOUT_PATH = Path(__file__).resolve().parents[1] / "data" / "processed" / "hub_layout.json"

DEFAULT_KPIS: List[str] = [
    "venda_total",
    "margem_bruta",
    "cmv_total",
    "venda_du",
    "du_mes",
    "caixa_saldo",
]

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
        return {
            "pinned_kpis": [str(x) for x in kpis],
            "pinned_widgets": [str(x) for x in widgets],
        }
    except Exception:
        return default_layout()


def save_layout(pinned_kpis: List[str], pinned_widgets: List[str]) -> bool:
    try:
        LAYOUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "pinned_kpis": list(pinned_kpis),
            "pinned_widgets": list(pinned_widgets),
        }
        with LAYOUT_PATH.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False
