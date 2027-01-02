"""Tema visual SaaS (Stravix-inspired) para o dashboard Farmácia Eficácia."""
from __future__ import annotations

import re

import streamlit as st

# Paleta 6 — linha floresta + fill da sidebar (#C8E6C9)
# 2D6A4F → 3D906B → 5DDCA3 → 7DFFB3 → C8E6C9
FOREST = "#2D6A4F"
ACCENT = "#3D906B"
MINT = "#5DDCA3"
MINT_BRIGHT = "#7DFFB3"
MINT_SOFT = "#C8E6C9"  # Material Green 100

BG = "#F8FAFB"
SIDEBAR_BG = MINT_SOFT
CARD = "#FFFFFF"
TEXT = "#1A2E24"
MUTED = "#5A6F64"
BORDER = "#D5E5DA"
DANGER = "#B91C1C"
SUCCESS = ACCENT

# Paleta dark (espelho do design system; usada via CSS [data-theme="dark"])
BG_DARK = "#0B1210"
SIDEBAR_BG_DARK = "#14201A"
CARD_DARK = "#2A3D34"
TEXT_DARK = "#E8EEEA"
MUTED_DARK = "#9CA3AF"
BORDER_DARK = "#4E6B5C"
MINT_SOFT_DARK = "#1B2E24"

PLOTLY_COLORS = [FOREST, ACCENT, MINT, MINT_BRIGHT, MINT_SOFT]
# Comparação de períodos
PERIOD_PREV = MINT
PERIOD_CURR = FOREST
# Rankings Δ
STATUS_DOWN = DANGER
STATUS_UP = ACCENT
# Linha: verde-floresta. Preenchimento light = sidebar (#C8E6C9).
CHART_LINE = FOREST
CHART_FILL = "rgba(200, 230, 201, 0.72)"  # sidebar MINT_SOFT
CHART_FILL_DARK = "rgba(125, 255, 179, 0.14)"
CHART_LINE_DARK = MINT_BRIGHT  # linha/pontos mais vivos no dark
CHART_LABEL_LIGHT = TEXT  # labels no light — texto escuro
CHART_LABEL_DARK = "#FFFFFF"
AMBER = "#F0B429"  # âmbar oficial (alerta, meta alvo, pendente, gasto fixo)
DELTA_NEG_DARK = AMBER  # alias retrocompatível para Δ negativo no dark
DELTA_POS_DARK = MINT_BRIGHT
_PLOTLY_DEFAULT_BLUE = (
    "#636efa",
    "#1f77b4",
    "#4c78a8",
    "#00b4d8",
    "#0ea5e9",
    "#3b82f6",
    "#2563eb",
    "rgb(99,110,250)",
    "rgb(31,119,180)",
)

# Escala 8-pt (meio passo 4px só para hairlines)
SPACE_0 = 4
SPACE_1 = 8
SPACE_2 = 16
SPACE_3 = 24
SPACE_4 = 32
RADIUS_SM = 8
RADIUS_MD = 12
RADIUS_LG = 16
TEXT_XS = 12
TEXT_SM = 14
TEXT_MD = 16
TEXT_LG = 24


def mapa_cores_periodo(periodo_anterior, periodo_selecionado) -> dict:
    """Hex explícitos para comparação de períodos (UI + export Kaleido)."""
    return {periodo_anterior: PERIOD_PREV, periodo_selecionado: PERIOD_CURR}


def mapa_cores_status() -> dict:
    """Queda / Crescimento nos rankings horizontais."""
    return {"Queda": STATUS_DOWN, "Crescimento": STATUS_UP}


def _cor_linha_tema(color: str | None = None) -> tuple[str, str]:
    """(linha, fill) — light: floresta; dark: mint vivo. Sempre ramifica no tema atual."""
    dark = _theme_type() == "dark"
    linha = color or (CHART_LINE_DARK if dark else CHART_LINE)
    fill = CHART_FILL_DARK if dark else CHART_FILL
    return linha, fill


def _eh_azul_plotly_padrao(valor) -> bool:
    if valor is None or valor == "":
        return True
    s = str(valor).lower().replace(" ", "")
    return any(azul in s for azul in _PLOTLY_DEFAULT_BLUE)


def _kwargs_area_scatter(linha: str, fill: str, dark: bool) -> dict:
    """Área do gráfico de linha: degradê vertical (topo semi-transparente → fundo 0)."""
    kw: dict = dict(
        line=dict(color=linha, width=3 if dark else 2.5),
        marker=dict(size=9 if dark else 8, color=linha, line=dict(width=0)),
        fill="tozeroy",
    )
    if dark:
        kw["fillcolor"] = "rgba(125, 255, 179, 0.08)"
        kw["fillgradient"] = dict(
            type="vertical",
            colorscale=[
                [0.0, "rgba(125, 255, 179, 0)"],
                [1.0, "rgba(125, 255, 179, 0.34)"],
            ],
        )
    else:
        # Light: fill em verde-folha quente (sem ciano/mint). Linha permanece FOREST.
        kw["fillcolor"] = "rgba(0,170,50,0)"
        kw["fillgradient"] = dict(
            type="vertical",
            colorscale=[
                [0.0, "rgba(0,170,50,0)"],
                [1.0, "rgba(0,170,50,0.15)"],
            ],
        )
    return kw


_RE_DELTA_TITULO = re.compile(r"(Δ\s*)([+\-]?\d[\d.]*,?\d*\s*%)")


def _titulo_delta_dark(txt: str) -> str:
    """No dark, pinta o Δ% do título: negativo âmbar, positivo verde vivo."""
    if not txt or "<span" in txt:
        return txt

    def _pintar(m: re.Match) -> str:
        prefixo, valor = m.group(1), m.group(2)
        cor = DELTA_NEG_DARK if valor.strip().startswith("-") else DELTA_POS_DARK
        return f'{prefixo}<span style="color:{cor}">{valor}</span>'

    return _RE_DELTA_TITULO.sub(_pintar, txt)


def estilo_linha_stenix(fig, color: str | None = None) -> None:
    """Linha + área suave no estilo da paleta."""
    if fig is None:
        return
    dark = _theme_type() == "dark"
    c, fill = _cor_linha_tema(color)
    kw = _kwargs_area_scatter(c, fill, dark)
    try:
        fig.update_traces(**kw, selector=dict(type="scatter"))
    except Exception:
        kw.pop("fillgradient", None)
        kw["fillcolor"] = CHART_FILL if not dark else CHART_FILL_DARK
        fig.update_traces(**kw, selector=dict(type="scatter"))


def _luminance_hex(color: str) -> float | None:
    s = (color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        return None
    try:
        r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        return None
    return 0.299 * r + 0.587 * g + 0.114 * b


def hex_to_rgba(hex_color: str, alpha: float) -> str:
    """Converte token #RRGGBB da Paleta 6 em rgba(...) sem hex literal."""
    h = str(hex_color).strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha:.2f})"


THEME_BRIDGE_KEY = "ef_theme_bridge"
THEME_STATE_KEY = "ef_synced_theme"
_THEME_BRIDGE_COMPONENT = None

_THEME_BRIDGE_CSS = """
:host {
  display: block !important;
  height: 0 !important;
  min-height: 0 !important;
  margin: 0 !important;
  padding: 0 !important;
  overflow: hidden !important;
  pointer-events: none !important;
}
"""

_THEME_BRIDGE_JS = """
export default function(component) {
  const { data, setStateValue } = component;
  const rendered = (data && (data.rendered === "dark" || data.rendered === "light"))
    ? data.rendered
    : "light";
  const doc = document;

  // Atualiza referência passivamente em reruns normais (zero evento, zero loop)
  window.__efBridgeRef = {
    rendered: rendered,
    setStateValue: setStateValue,
  };

  function getThemeKey() {
    const pathname = (window.location && window.location.pathname) ? window.location.pathname : "/";
    return "stActiveTheme-" + pathname + "-v2";
  }

  function lockNoTranslate() {
    try {
      const html = doc.documentElement;
      if (html) {
        if (html.getAttribute("lang") !== "pt-BR") html.setAttribute("lang", "pt-BR");
        if (html.getAttribute("translate") !== "no") html.setAttribute("translate", "no");
        if (html.classList && !html.classList.contains("notranslate")) html.classList.add("notranslate");
      }
      const body = doc.body;
      if (body) {
        if (body.getAttribute("translate") !== "no") body.setAttribute("translate", "no");
        if (body.classList && !body.classList.contains("notranslate")) body.classList.add("notranslate");
      }
    } catch (_eT) {}
  }

  function lumFromColor(c) {
    if (!c) return null;
    const s = String(c).trim().toLowerCase();
    if (!s || s === "transparent" || s === "rgba(0, 0, 0, 0)") return null;
    let r, g, b;
    if (s.charAt(0) === "#") {
      let h = s.slice(1);
      if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
      if (h.length !== 6) return null;
      r = parseInt(h.slice(0, 2), 16);
      g = parseInt(h.slice(2, 4), 16);
      b = parseInt(h.slice(4, 6), 16);
    } else {
      const m = s.match(/(\\d+)[\\s,]+(\\d+)[\\s,]+(\\d+)(?:[\\s,/]+([\\d.]+))?/);
      if (!m) return null;
      if (m[4] !== undefined && parseFloat(m[4]) === 0) return null;
      r = +m[1];
      g = +m[2];
      b = +m[3];
    }
    if (isNaN(r) || isNaN(g) || isNaN(b)) return null;
    return 0.299 * r + 0.587 * g + 0.114 * b;
  }

  function systemTheme() {
    try {
      return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    } catch (_eS) {
      return "light";
    }
  }

  function parseThemeValue(raw) {
    if (raw == null) return null;
    let val = raw;
    if (typeof raw === "string") {
      try { val = JSON.parse(raw); } catch (_eP) { val = raw; }
    }
    if (val && typeof val === "object") {
      val = val.name || val.base || val.theme || val.displayName || "";
    }
    const s = String(val).trim().toLowerCase();
    if (s === "system" || s === "auto" || s.indexOf("system") !== -1) return systemTheme();
    if (s === "dark" || s.indexOf("dark") !== -1) return "dark";
    if (s === "light" || s.indexOf("light") !== -1) return "light";
    return null;
  }

  function fromDomLuminance() {
    try {
      const selectors = ['[data-testid="stAppViewContainer"]', ".stApp", "body"];
      for (let i = 0; i < selectors.length; i++) {
        const el = selectors[i] === "body" ? doc.body : doc.querySelector(selectors[i]);
        if (!el) continue;
        const cs = window.getComputedStyle(el);
        const token = (cs.getPropertyValue("--background-color") || "").trim();
        const lumToken = lumFromColor(token);
        if (lumToken != null) return lumToken < 140 ? "dark" : "light";
        const lumBg = lumFromColor(cs.backgroundColor || "");
        if (lumBg != null) return lumBg < 140 ? "dark" : "light";
      }
    } catch (_eD) {}
    return null;
  }

  function resolveEffectiveTheme(explicitRaw) {
    const ref = window.__efBridgeRef || { rendered: rendered };
    if (explicitRaw !== undefined) {
      const parsedExplicit = parseThemeValue(explicitRaw);
      if (parsedExplicit) return parsedExplicit;
    }
    try {
      const storedRaw = window.localStorage.getItem(getThemeKey());
      const parsedStored = parseThemeValue(storedRaw);
      if (parsedStored) return parsedStored;
    } catch (_eL) {}
    return fromDomLuminance() || ref.rendered || "light";
  }

  function applyDom(mode) {
    if (mode !== "dark" && mode !== "light") mode = "light";
    try {
      if (doc.documentElement.getAttribute("data-ef-theme") !== mode) {
        doc.documentElement.setAttribute("data-ef-theme", mode);
      }
      const cookieVal = "ef_theme=" + mode;
      if ((doc.cookie || "").indexOf(cookieVal) === -1) {
        const isHttps = Boolean(window.location && window.location.protocol === "https:");
        doc.cookie = cookieVal + "; path=/; SameSite=Lax; max-age=31536000" + (isHttps ? "; Secure" : "");
      }
    } catch (_eA) {}
  }

  function scheduleNotify(explicitRaw) {
    if (window.__efThemeRafId) {
      try { window.cancelAnimationFrame(window.__efThemeRafId); } catch (_eCf) {}
      window.__efThemeRafId = null;
    }
    const run = () => {
      window.__efThemeRafId = null;
      const nextTheme = resolveEffectiveTheme(explicitRaw);
      applyDom(nextTheme);
      const ref = window.__efBridgeRef;
      if (!ref) return;
      if (nextTheme !== ref.rendered && nextTheme !== window.__efLastSentTheme) {
        window.__efLastSentTheme = nextTheme;
        if (typeof ref.setStateValue === "function") {
          ref.setStateValue("theme", nextTheme);
        }
      }
    };
    if (typeof window.requestAnimationFrame === "function") {
      window.__efThemeRafId = window.requestAnimationFrame(run);
    } else {
      run();
    }
  }

  lockNoTranslate();
  applyDom(resolveEffectiveTheme());

  // Instala gatilhos 1 única vez por aba (100% orientado a evento, sem polling)
  if (!window.__efThemeHookInstalled) {
    window.__efThemeHookInstalled = true;
    try {
      const origSetItem = Storage.prototype.setItem;
      Storage.prototype.setItem = function(key, value) {
        const result = origSetItem.apply(this, arguments);
        try {
          if (this === window.localStorage && String(key) === getThemeKey()) {
            scheduleNotify(value);
          }
        } catch (_eHk) {}
        return result;
      };
    } catch (_eS1) {}

    try {
      window.addEventListener("storage", (ev) => {
        if (ev && ev.key === getThemeKey()) {
          scheduleNotify(ev.newValue);
        }
      });
    } catch (_eS2) {}

    try {
      const mq = window.matchMedia("(prefers-color-scheme: dark)");
      const onMqChange = () => scheduleNotify();
      if (mq && mq.addEventListener) mq.addEventListener("change", onMqChange);
      else if (mq && mq.addListener) mq.addListener(onMqChange);
    } catch (_eS3) {}
  }

  // Sincronização única na 1ª abertura da aba caso já esteja em Dark Mode
  if (!window.__efInitialThemeSynced) {
    window.__efInitialThemeSynced = true;
    const initialTheme = resolveEffectiveTheme();
    applyDom(initialTheme);
    if (initialTheme !== rendered && initialTheme !== window.__efLastSentTheme) {
      window.__efLastSentTheme = initialTheme;
      if (typeof setStateValue === "function") {
        setStateValue("theme", initialTheme);
      }
    }
  }

  return () => {
    if (window.__efThemeRafId) {
      try { window.cancelAnimationFrame(window.__efThemeRafId); } catch (_eCl) {}
      window.__efThemeRafId = null;
    }
  };
}
"""


def _normalizar_tema(valor) -> str | None:
    """Aceita apenas 'light' ou 'dark' (str, dict ou BidiComponentResult)."""
    if valor is None:
        return None
    if isinstance(valor, str):
        v = valor.strip().lower()
        return v if v in {"light", "dark"} else None
    if isinstance(valor, dict):
        if "theme" in valor:
            return _normalizar_tema(valor.get("theme"))
        return None
    if hasattr(valor, "theme"):
        return _normalizar_tema(getattr(valor, "theme", None))
    return None


def _sync_theme_from_bridge() -> None:
    """Propaga valor válido do bridge st.components.v2 para st.session_state[THEME_STATE_KEY]."""
    try:
        raw = st.session_state.get(THEME_BRIDGE_KEY)
        tema = _normalizar_tema(raw)
        if tema is not None:
            st.session_state[THEME_STATE_KEY] = tema
    except Exception:
        pass


def _get_theme_bridge():
    """Retorna singleton do componente st.components.v2 (lazy) ou None se indisponível."""
    global _THEME_BRIDGE_COMPONENT
    if _THEME_BRIDGE_COMPONENT is not None:
        return _THEME_BRIDGE_COMPONENT
    try:
        comp_mod = getattr(st, "components", None)
        v2 = getattr(comp_mod, "v2", None) if comp_mod is not None else None
        factory = getattr(v2, "component", None) if v2 is not None else None
        if callable(factory):
            _THEME_BRIDGE_COMPONENT = factory(
                "ef_theme_bridge",
                html="",
                css=_THEME_BRIDGE_CSS,
                js=_THEME_BRIDGE_JS,
            )
            return _THEME_BRIDGE_COMPONENT
    except Exception:
        return None
    return None


def _theme_type() -> str:
    """'light' | 'dark': prioriza tema sincronizado pelo bridge; fallback para st.context.theme."""
    try:
        ss = getattr(st, "session_state", None)
        if ss is not None:
            for k in (THEME_STATE_KEY, THEME_BRIDGE_KEY):
                tema = _normalizar_tema(ss.get(k))
                if tema is not None:
                    return tema
    except Exception:
        pass
    try:
        theme = getattr(st.context, "theme", None)
        bg = getattr(theme, "backgroundColor", None) if theme is not None else None
        if bg is None and isinstance(theme, dict):
            bg = theme.get("backgroundColor")
        lum = _luminance_hex(str(bg or ""))
        if lum is not None:
            return "dark" if lum < 140 else "light"
        t = getattr(theme, "type", None) if theme is not None else None
        if t is None and isinstance(theme, dict):
            t = theme.get("type")
        if str(t).lower() in {"dark", "light"}:
            return str(t).lower()
    except Exception:
        pass
    return "light"


def inject_styles() -> None:
    _sync_theme_from_bridge()
    # Light em :root; dark via html[data-ef-theme="dark"] (bridge st.components.v2 sincroniza sem F5).
    _css = f"""
<style>
  :root {{
    --ef-bg: {BG};
    --ef-sidebar: {SIDEBAR_BG};
    --ef-card: {CARD};
    --ef-forest: {FOREST};
    --ef-mint: {MINT};
    --ef-mint-bright: {MINT_BRIGHT};
    --ef-mint-soft: {MINT_SOFT};
    --ef-accent: {ACCENT};
    --ef-text: {TEXT};
    --ef-muted: {MUTED};
    --ef-border: {BORDER};
    --ef-amber: {AMBER};
    --ef-danger: {DANGER};
    --ef-label: {FOREST};
    --ef-weekend: {MINT_SOFT};
    --ef-space-0: {SPACE_0}px;
    --ef-space-1: {SPACE_1}px;
    --ef-space-2: {SPACE_2}px;
    --ef-space-3: {SPACE_3}px;
    --ef-space-4: {SPACE_4}px;
    --ef-radius-sm: {RADIUS_SM}px;
    --ef-radius-md: {RADIUS_MD}px;
    --ef-radius-lg: {RADIUS_LG}px;
    --ef-radius-pill: 999px;
    --ef-text-xs: {TEXT_XS}px;
    --ef-text-sm: {TEXT_SM}px;
    --ef-text-md: {TEXT_MD}px;
    --ef-text-lg: {TEXT_LG}px;
  }}
  html[data-ef-theme="dark"] {{
    --ef-bg: {BG_DARK};
    --ef-sidebar: {SIDEBAR_BG_DARK};
    --ef-card: {CARD_DARK};
    --ef-mint-soft: {MINT_SOFT_DARK};
    --ef-text: {TEXT_DARK};
    --ef-muted: {MUTED_DARK};
    --ef-border: {BORDER_DARK};
    --ef-label: {MINT};
    --ef-weekend: {MINT_SOFT_DARK};
    color-scheme: dark;
  }}
  html[data-ef-theme="dark"] .ef-kpi {{
    background: {CARD_DARK} !important;
    border: 1px solid {BORDER_DARK} !important;
    box-shadow: 0 0 0 1px rgba(93, 220, 163, 0.18), 0 8px 20px rgba(0, 0, 0, 0.35);
  }}
  html[data-ef-theme="dark"] .ef-kpi .ef-kpi-value {{
    color: {MINT} !important;
    -webkit-text-fill-color: {MINT} !important;
  }}
  html[data-ef-theme="dark"] .ef-kpi .ef-kpi-label {{
    color: {MUTED_DARK} !important;
  }}
  html[data-ef-theme="dark"] .ef-side-kpi {{
    background: {CARD_DARK} !important;
    border: 1px solid {BORDER_DARK} !important;
  }}
  html[data-ef-theme="dark"] [data-testid="stSidebar"] .ef-side-kpi,
  html[data-ef-theme="dark"] [data-testid="stSidebar"] .ef-side-kpi * {{
    -webkit-text-fill-color: {MINT} !important;
    color: {MINT} !important;
  }}
  html[data-ef-theme="dark"] [data-testid="stSidebar"] .ef-side-kpi-label,
  html[data-ef-theme="dark"] [data-testid="stSidebar"] .ef-side-kpi-label * {{
    color: {MUTED_DARK} !important;
    -webkit-text-fill-color: {MUTED_DARK} !important;
  }}
  html[data-ef-theme="dark"] .ef-card,
  html[data-ef-theme="dark"] div[data-testid="stVerticalBlockBorderWrapper"]:has(.ef-card-mark) {{
    background: {SIDEBAR_BG_DARK} !important;
    border: 1px solid rgba(78, 107, 92, 0.45) !important;
  }}
  html[data-ef-theme="dark"] [data-testid="stSidebar"] .stButton > button[kind="secondary"],
  html[data-ef-theme="dark"] [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"] {{
    background: rgba(232, 238, 234, 0.08) !important;
    color: {TEXT_DARK} !important;
    -webkit-text-fill-color: {TEXT_DARK} !important;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.22) !important;
    border-radius: var(--ef-radius-md) !important;
  }}
  html[data-ef-theme="dark"] [data-testid="stSidebar"] .stButton > button[kind="secondary"] *,
  html[data-ef-theme="dark"] [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"] *,
  html[data-ef-theme="dark"] [data-testid="stSidebar"] .stButton > button[kind="secondary"] svg,
  html[data-ef-theme="dark"] [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"] svg {{
    color: {TEXT_DARK} !important;
    -webkit-text-fill-color: {TEXT_DARK} !important;
    fill: {TEXT_DARK} !important;
    stroke: {TEXT_DARK} !important;
  }}
  html[data-ef-theme="dark"] [data-testid="stSidebar"] .stButton > button[kind="secondary"]:hover,
  html[data-ef-theme="dark"] [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"]:hover {{
    background: rgba(232, 238, 234, 0.12) !important;
    color: {MINT} !important;
    -webkit-text-fill-color: {MINT} !important;
  }}
  html[data-ef-theme="dark"] [data-testid="stSidebar"] .stButton > button[kind="secondary"]:hover *,
  html[data-ef-theme="dark"] [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"]:hover * {{
    color: {MINT} !important;
    -webkit-text-fill-color: {MINT} !important;
    fill: {MINT} !important;
    stroke: {MINT} !important;
  }}

  html, body, [class*="css"] {{
    font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif;
  }}

  /* Light: fundo + sidebar mint (paleta clássica). Dark: via data-ef-theme. */
  html:not([data-ef-theme="dark"]) .stApp {{
    background: {BG} !important;
    color: {TEXT};
  }}
  html:not([data-ef-theme="dark"]) {{
    --ef-sidebar: {SIDEBAR_BG};
    --ef-mint-soft: {MINT_SOFT};
    --ef-bg: {BG};
    --ef-card: {CARD};
    --ef-text: {TEXT};
    --ef-muted: {MUTED};
    --ef-border: {BORDER};
    --ef-amber: {AMBER};
    --ef-danger: {DANGER};
    --ef-label: {FOREST};
  }}
  /* Títulos e valores no light: verde floresta (não slate azul) */
  html:not([data-ef-theme="dark"]) section.main h1,
  html:not([data-ef-theme="dark"]) section.main h2,
  html:not([data-ef-theme="dark"]) section.main h3,
  html:not([data-ef-theme="dark"]) section.main h4,
  html:not([data-ef-theme="dark"]) section.main h5 {{
    color: {FOREST} !important;
  }}
  html:not([data-ef-theme="dark"]) [data-testid="stSidebar"] .stButton > button[kind="secondary"],
  html:not([data-ef-theme="dark"]) [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"] {{
    color: {TEXT} !important;
    -webkit-text-fill-color: {TEXT} !important;
  }}
  html:not([data-ef-theme="dark"]) [data-testid="stSidebar"] .stButton > button[kind="secondary"] *,
  html:not([data-ef-theme="dark"]) [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"] *,
  html:not([data-ef-theme="dark"]) [data-testid="stSidebar"] .stButton > button[kind="secondary"] svg,
  html:not([data-ef-theme="dark"]) [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"] svg {{
    color: {TEXT} !important;
    -webkit-text-fill-color: {TEXT} !important;
    fill: {TEXT} !important;
    stroke: {TEXT} !important;
  }}
  html:not([data-ef-theme="dark"]) [data-testid="stMetricValue"],
  html:not([data-ef-theme="dark"]) [data-testid="stMetricLabel"] {{
    color: {FOREST} !important;
  }}
  html:not([data-ef-theme="dark"]) [data-testid="stMetricLabel"] {{
    color: {MUTED} !important;
  }}

  /* —— Sidebar (Stravix) —— */
  [data-testid="stSidebar"] {{
    background: var(--ef-sidebar) !important;
    border-right: 1px solid var(--ef-border);
  }}
  html:not([data-ef-theme="dark"]) [data-testid="stSidebar"],
  html:not([data-ef-theme="dark"]) [data-testid="stSidebar"] > div:first-child,
  html:not([data-ef-theme="dark"]) [data-testid="stSidebarContent"],
  html:not([data-ef-theme="dark"]) section[data-testid="stSidebar"] {{
    background: {SIDEBAR_BG} !important;
    background-color: {SIDEBAR_BG} !important;
  }}
  [data-testid="stSidebar"] > div:first-child {{
    background: var(--ef-sidebar) !important;
    padding-top: var(--ef-space-0) !important;
  }}
  [data-testid="stSidebarHeader"] {{
    padding-top: var(--ef-space-0) !important;
    padding-bottom: 0 !important;
    min-height: var(--ef-space-4) !important;
  }}
  [data-testid="stSidebarCollapseButton"] {{
    margin-top: 0 !important;
  }}
  /* Texto da sidebar — NÃO aplicar dentro de botões nem KPIs customizados */
  [data-testid="stSidebar"] label,
  [data-testid="stSidebar"] .stCaption,
  [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
  [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] span {{
    color: {TEXT} !important;
  }}
  [data-testid="stSidebar"] .ef-side-kpi p,
  [data-testid="stSidebar"] .ef-side-kpi span,
  [data-testid="stSidebar"] .ef-nav-label,
  [data-testid="stSidebar"] .ef-brand-sub {{
    color: inherit !important;
  }}
  [data-testid="stSidebar"] .stButton [data-testid="stMarkdownContainer"] p,
  [data-testid="stSidebar"] .stButton [data-testid="stMarkdownContainer"] span {{
    color: inherit !important;
  }}
  [data-testid="stSidebar"] h1,
  [data-testid="stSidebar"] h2,
  [data-testid="stSidebar"] h3 {{
    color: var(--ef-label) !important;
  }}

  /* Inputs na sidebar */
  [data-testid="stSidebar"] [data-baseweb="select"] > div,
  [data-testid="stSidebar"] [data-baseweb="input"] > div,
  [data-testid="stSidebar"] input,
  [data-testid="stSidebar"] .stSelectbox div[data-baseweb="select"] > div {{
    background: var(--ef-card) !important;
    color: var(--ef-text) !important;
    border-color: var(--ef-border) !important;
    border-radius: var(--ef-radius-md) !important;
  }}
  [data-testid="stSidebar"] [data-baseweb="select"] * {{
    color: var(--ef-text) !important;
  }}

  /* Nav: secondary = inativo, primary = ativo / CTA — retângulo com cantos arredondados */
  [data-testid="stSidebar"] .stButton {{
    margin-bottom: var(--ef-space-1);
  }}
  [data-testid="stSidebar"] .stButton > button {{
    width: 100%;
    border-radius: var(--ef-radius-md) !important;
    padding: var(--ef-space-1) var(--ef-space-2) !important;
    font-weight: 600 !important;
    font-size: var(--ef-text-sm) !important;
    justify-content: flex-start !important;
    align-items: center !important;
    display: inline-flex !important;
    text-align: left !important;
    line-height: 1.25 !important;
    min-height: 40px !important;
    box-shadow: none !important;
    transition: background 0.15s ease, color 0.15s ease;
  }}
  [data-testid="stSidebar"] .stButton [data-testid="stMarkdownContainer"] {{
    display: flex !important;
    align-items: center !important;
    margin: 0 !important;
    line-height: 1.25 !important;
  }}
  [data-testid="stSidebar"] .stButton [data-testid="stMarkdownContainer"] p {{
    margin: 0 !important;
    line-height: 1.25 !important;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="secondary"],
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"] {{
    background: rgba(45, 106, 79, 0.06) !important;
    border: 1px solid transparent !important;
    color: {TEXT} !important;
    -webkit-text-fill-color: {TEXT} !important;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.06) !important;
    border-radius: var(--ef-radius-md) !important;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="secondary"] *,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"] *,
  [data-testid="stSidebar"] .stButton > button[kind="secondary"] svg,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"] svg {{
    color: {TEXT} !important;
    -webkit-text-fill-color: {TEXT} !important;
    fill: {TEXT} !important;
    stroke: {TEXT} !important;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="secondary"]:hover,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"]:hover {{
    background: rgba(45, 106, 79, 0.09) !important;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="secondary"]:hover *,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-secondary"]:hover * {{
    color: {TEXT} !important;
    -webkit-text-fill-color: {TEXT} !important;
    fill: {TEXT} !important;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="primary"],
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-primary"] {{
    background: var(--ef-forest) !important;
    border: 1px solid var(--ef-forest) !important;
    color: #ffffff !important;
    border-radius: var(--ef-radius-md) !important;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="primary"] *,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-primary"] *,
  [data-testid="stSidebar"] .stButton > button[kind="primary"] p,
  [data-testid="stSidebar"] .stButton > button[kind="primary"] span,
  [data-testid="stSidebar"] .stButton > button[kind="primary"] div,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-primary"] p,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-primary"] span,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-primary"] div {{
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="primary"]:hover,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-primary"]:hover {{
    background: {ACCENT} !important;
    border-color: {ACCENT} !important;
    color: #ffffff !important;
  }}
  [data-testid="stSidebar"] .stButton > button[kind="primary"]:hover *,
  [data-testid="stSidebar"] .stButton > button[data-testid="baseButton-primary"]:hover * {{
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
  }}

  /* Brand */
  .ef-brand {{
    display: flex;
    align-items: center;
    gap: var(--ef-space-2);
    padding: 0 var(--ef-space-1) var(--ef-space-2) var(--ef-space-1);
    margin: 0;
  }}
  .ef-brand-mark {{
    width: 32px;
    height: 32px;
    border-radius: var(--ef-radius-sm);
    background: var(--ef-forest);
    color: #fff;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 800;
    font-size: var(--ef-text-sm);
    letter-spacing: -0.02em;
    flex-shrink: 0;
  }}
  .ef-brand-text {{
    line-height: 1.25;
  }}
  .ef-brand-name {{
    font-size: var(--ef-text-md);
    font-weight: 700;
    color: var(--ef-label);
  }}
  .ef-brand-sub {{
    font-size: var(--ef-text-xs);
    color: var(--ef-muted);
    margin-top: var(--ef-space-0);
  }}

  .ef-nav-label {{
    font-size: var(--ef-text-xs);
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--ef-muted);
    padding: var(--ef-space-0) var(--ef-space-1) var(--ef-space-1);
  }}

  .ef-filter-chip {{
    display: flex;
    flex-direction: column;
    flex-wrap: nowrap;
    align-items: flex-start;
    justify-content: center;
    gap: var(--ef-space-0);
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    padding: var(--ef-space-1) var(--ef-space-2);
    margin: 0 !important;
    font-size: var(--ef-text-xs);
    min-height: 56px;
    box-sizing: border-box;
    line-height: 1.25;
  }}
  .ef-filter-chip-page {{
    font-weight: 700;
    color: var(--ef-label);
    font-size: var(--ef-text-sm);
    line-height: 1.25;
  }}
  .ef-filter-chip-meta {{
    color: var(--ef-muted);
    font-size: var(--ef-text-xs);
    line-height: 1.25;
  }}

  .ef-context-bar {{
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: var(--ef-space-1) var(--ef-space-2);
    margin: 0 0 var(--ef-space-2) 0;
    padding: var(--ef-space-1) var(--ef-space-2);
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
  }}
  .ef-context-page {{
    font-weight: 700;
    color: var(--ef-label);
    font-size: var(--ef-text-sm);
  }}
  .ef-context-meta {{
    color: var(--ef-muted);
    font-size: var(--ef-text-sm);
  }}

  /* Topbar: centraliza chip/toggle com os selects (label + input) */
  [data-testid="stHorizontalBlock"]:has(.ef-topbar-mark) {{
    align-items: center !important;
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-lg);
    padding: var(--ef-space-2);
    margin: 0 0 var(--ef-space-2) 0;
    box-shadow: 0 1px 0 rgba(45, 106, 79, 0.06);
    gap: var(--ef-space-2) !important;
  }}
  .ef-topbar-mark {{
    display: none !important;
  }}
  [data-testid="stHorizontalBlock"]:has(.ef-topbar-mark) [data-testid="stWidgetLabel"] p {{
    font-size: var(--ef-text-xs) !important;
    color: var(--ef-muted) !important;
    font-weight: 600 !important;
  }}
  [data-testid="stHorizontalBlock"]:has(.ef-topbar-mark) [data-testid="stMarkdownContainer"],
  [data-testid="stHorizontalBlock"]:has(.ef-topbar-mark) [data-testid="stMarkdownContainer"] p {{
    margin: 0 !important;
    padding: 0 !important;
  }}
  [data-testid="stHorizontalBlock"]:has(.ef-topbar-mark) .ef-filter-chip {{
    margin: 0 !important;
    background: var(--ef-mint-soft);
    border-color: transparent;
    width: 100%;
  }}
  /* Selects da topbar — contraste no dark */
  [data-testid="stHorizontalBlock"]:has(.ef-topbar-mark) [data-baseweb="select"] > div {{
    background: var(--ef-card) !important;
    color: var(--ef-text) !important;
    border-color: var(--ef-border) !important;
  }}
  [data-testid="stHorizontalBlock"]:has(.ef-topbar-mark) [data-baseweb="select"] * {{
    color: var(--ef-text) !important;
  }}

  /* Barra compacta de filtros em 1 linha (Visão Operacional & Simulador / Forecast) */
  .ef-filter-bar-compact-mark {{
    display: none !important;
  }}
  [data-testid="stHorizontalBlock"]:has(.ef-filter-bar-compact-mark) {{
    align-items: center !important;
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-lg);
    padding: var(--ef-space-1) var(--ef-space-2);
    margin: 0 0 var(--ef-space-2) 0;
    box-shadow: 0 1px 0 rgba(45, 106, 79, 0.06);
    gap: var(--ef-space-1) !important;
  }}
  html[data-ef-theme="dark"] [data-testid="stHorizontalBlock"]:has(.ef-filter-bar-compact-mark) {{
    background: {SIDEBAR_BG_DARK};
    border-color: rgba(78, 107, 92, 0.45);
  }}
  [data-testid="stHorizontalBlock"]:has(.ef-filter-bar-compact-mark) [data-testid="stMarkdownContainer"],
  [data-testid="stHorizontalBlock"]:has(.ef-filter-bar-compact-mark) [data-testid="stMarkdownContainer"] p {{
    margin: 0 !important;
    padding: 0 !important;
  }}
  .ef-filter-compact-left {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--ef-space-1);
    line-height: 1.25;
  }}
  .ef-filter-compact-title {{
    font-size: var(--ef-text-md);
    font-weight: 700;
    color: var(--ef-label);
    letter-spacing: -0.01em;
    margin-right: var(--ef-space-0);
    white-space: nowrap;
  }}
  .ef-filter-ctx-chip {{
    display: inline-flex;
    align-items: center;
    gap: var(--ef-space-0);
    padding: var(--ef-space-0) var(--ef-space-1);
    border-radius: var(--ef-radius-pill);
    background: var(--ef-bg);
    border: 1px solid var(--ef-border);
    color: var(--ef-text);
    font-size: var(--ef-text-xs);
    white-space: nowrap;
    line-height: 1.3;
  }}
  .ef-filter-ctx-chip.is-primary {{
    background: var(--ef-mint-soft);
    border-color: var(--ef-border);
    color: {FOREST};
  }}
  .ef-filter-ctx-lbl {{
    color: var(--ef-muted);
    font-weight: 600;
  }}
  .ef-filter-ctx-val {{
    color: var(--ef-text);
    font-weight: 700;
  }}
  .ef-filter-ctx-chip.is-primary .ef-filter-ctx-val {{
    color: {FOREST};
  }}
  html[data-ef-theme="dark"] .ef-filter-ctx-chip {{
    background: {CARD_DARK};
    border-color: {BORDER_DARK};
    color: {TEXT_DARK};
  }}
  html[data-ef-theme="dark"] .ef-filter-ctx-chip.is-primary {{
    background: {MINT_SOFT_DARK};
    border-color: rgba(93, 220, 163, 0.35);
    color: {MINT};
  }}
  html[data-ef-theme="dark"] .ef-filter-ctx-chip.is-primary .ef-filter-ctx-val {{
    color: {MINT};
  }}
  html[data-ef-theme="dark"] .ef-filter-ctx-lbl {{
    color: {MUTED_DARK};
  }}
  html[data-ef-theme="dark"] .ef-filter-ctx-val {{
    color: {TEXT_DARK};
  }}
  /* Destaque exclusivo do CTA ⚙ Filtros na barra compacta (sem alterar o Hub) */
  [data-testid="stHorizontalBlock"]:has(.ef-filter-bar-compact-mark) [data-testid="stPopover"] button {{
    background: {FOREST} !important;
    border: 1px solid {FOREST} !important;
    color: {CARD} !important;
    -webkit-text-fill-color: {CARD} !important;
    font-weight: 700 !important;
    border-radius: var(--ef-radius-md) !important;
    min-height: 40px !important;
    box-shadow: 0 6px 18px rgba(26, 51, 46, 0.05) !important;
    transition: background 0.15s ease, border-color 0.15s ease, color 0.15s ease;
  }}
  [data-testid="stHorizontalBlock"]:has(.ef-filter-bar-compact-mark) [data-testid="stPopover"] button *,
  [data-testid="stHorizontalBlock"]:has(.ef-filter-bar-compact-mark) [data-testid="stPopover"] button svg {{
    color: {CARD} !important;
    -webkit-text-fill-color: {CARD} !important;
    fill: {CARD} !important;
    stroke: {CARD} !important;
  }}
  [data-testid="stHorizontalBlock"]:has(.ef-filter-bar-compact-mark) [data-testid="stPopover"] button:hover {{
    background: {ACCENT} !important;
    border-color: {ACCENT} !important;
  }}
  html[data-ef-theme="dark"] [data-testid="stHorizontalBlock"]:has(.ef-filter-bar-compact-mark) [data-testid="stPopover"] button {{
    background: {MINT} !important;
    border-color: {MINT} !important;
    color: {BG_DARK} !important;
    -webkit-text-fill-color: {BG_DARK} !important;
    font-weight: 700 !important;
    border-radius: var(--ef-radius-md) !important;
    min-height: 40px !important;
  }}
  html[data-ef-theme="dark"] [data-testid="stHorizontalBlock"]:has(.ef-filter-bar-compact-mark) [data-testid="stPopover"] button *,
  html[data-ef-theme="dark"] [data-testid="stHorizontalBlock"]:has(.ef-filter-bar-compact-mark) [data-testid="stPopover"] button svg {{
    color: {BG_DARK} !important;
    -webkit-text-fill-color: {BG_DARK} !important;
    fill: {BG_DARK} !important;
    stroke: {BG_DARK} !important;
  }}
  html[data-ef-theme="dark"] [data-testid="stHorizontalBlock"]:has(.ef-filter-bar-compact-mark) [data-testid="stPopover"] button:hover {{
    background: {MINT_BRIGHT} !important;
    border-color: {MINT_BRIGHT} !important;
  }}

  .ef-sticky-keys {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    padding: var(--ef-space-2);
    margin-bottom: var(--ef-space-2);
  }}
  .ef-sticky-keys-title {{
    font-size: var(--ef-text-xs);
    font-weight: 700;
    color: var(--ef-label);
    margin-bottom: var(--ef-space-1);
    letter-spacing: 0.02em;
    text-transform: uppercase;
  }}

  .ef-help-capsule {{
    background: var(--ef-mint-soft);
    border: 1px solid {MINT};
    border-radius: var(--ef-radius-md);
    padding: var(--ef-space-2);
    margin: 0 0 var(--ef-space-2) 0;
    color: var(--ef-text);
    font-size: var(--ef-text-sm);
    line-height: 1.45;
  }}
  .ef-check-ok {{
    background: {MINT_SOFT};
    border: 1px solid {FOREST};
    border-radius: var(--ef-radius-md);
    padding: var(--ef-space-2);
    color: {FOREST};
    font-size: var(--ef-text-sm);
    font-weight: 600;
    line-height: 1.45;
  }}
  html[data-ef-theme="dark"] .ef-check-ok {{
    background: {CARD_DARK};
    border-color: {ACCENT};
    color: {TEXT_DARK};
  }}

  [data-testid="stSidebar"] details {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    padding: var(--ef-space-0) var(--ef-space-1);
    margin-bottom: var(--ef-space-1);
  }}
  [data-testid="stSidebar"] details summary {{
    color: var(--ef-label) !important;
    font-weight: 600;
  }}

  .ef-side-kpi {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    padding: var(--ef-space-2);
    margin-bottom: var(--ef-space-1);
  }}
  .ef-side-kpi-label {{
    font-size: var(--ef-text-xs);
    color: {MUTED} !important;
    font-weight: 600;
    margin-bottom: var(--ef-space-0);
  }}
  .ef-side-kpi-value {{
    font-size: var(--ef-text-md);
    font-weight: 700;
    color: {FOREST} !important;
    -webkit-text-fill-color: {FOREST} !important;
  }}
  /* Streamlit às vezes pinta spans/p do markdown com slate azul — força verde */
  [data-testid="stSidebar"] .ef-side-kpi,
  [data-testid="stSidebar"] .ef-side-kpi * {{
    color: {FOREST} !important;
    -webkit-text-fill-color: {FOREST} !important;
  }}
  [data-testid="stSidebar"] .ef-side-kpi-label,
  [data-testid="stSidebar"] .ef-side-kpi-label * {{
    color: {MUTED} !important;
    -webkit-text-fill-color: {MUTED} !important;
  }}
  [data-testid="stSidebar"] [data-testid="stAlert"],
  [data-testid="stSidebar"] [data-testid="stAlert"] p,
  [data-testid="stSidebar"] [data-testid="stAlert"] li,
  [data-testid="stSidebar"] [data-testid="stAlert"] code {{
    overflow-wrap: anywhere !important;
    word-break: break-word !important;
    white-space: normal !important;
    max-width: 100% !important;
  }}

  .ef-card {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    box-shadow: 0 8px 24px rgba(26, 51, 46, 0.06);
    padding: var(--ef-space-3);
    margin-bottom: var(--ef-space-2);
  }}
  /* Marker invisível — chrome no container/bloco pai (evita faixa vazia) */
  .ef-card-mark {{
    display: none !important;
    height: 0 !important;
    margin: 0 !important;
    padding: 0 !important;
  }}
  /* Esconde shells vazios do padrão antigo open/close markdown */
  [data-testid="stMarkdownContainer"]:has(> div.ef-card:only-child:empty),
  [data-testid="stElementContainer"]:has(> div [class="ef-card"]:only-child:empty),
  [data-testid="stElementContainer"]:has(> div > div.ef-card:only-child:empty) {{
    display: none !important;
    height: 0 !important;
    min-height: 0 !important;
    margin: 0 !important;
    padding: 0 !important;
    border: none !important;
  }}
  div.ef-card:empty {{
    display: none !important;
  }}
  /* Quadro CMV contabilidade — herda tokens light/dark (sem iframe) */
  .ef-cmv-contab {{
    overflow-x: auto;
  }}
  .ef-cmv-contab-title {{
    font-size: var(--ef-text-md);
    font-weight: 700;
    color: var(--ef-label);
    margin: 0 0 var(--ef-space-2) 0;
    letter-spacing: -0.01em;
  }}
  .ef-cmv-contab table {{
    width: 100%;
    border-collapse: collapse;
    color: var(--ef-text);
    background: transparent;
    font-size: var(--ef-text-sm);
  }}
  .ef-cmv-contab th,
  .ef-cmv-contab td {{
    border-bottom: 1px solid var(--ef-border);
    padding: var(--ef-space-1) var(--ef-space-2);
    background: transparent;
  }}
  .ef-cmv-contab th {{
    text-align: right;
    color: var(--ef-muted);
    font-weight: 600;
    font-size: var(--ef-text-xs);
    letter-spacing: 0.04em;
    text-transform: uppercase;
  }}
  .ef-cmv-contab th:first-child,
  .ef-cmv-contab td:first-child {{
    text-align: left;
  }}
  .ef-cmv-contab td:not(:first-child) {{
    text-align: right;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }}
  .ef-cmv-contab tr.ef-cmv-contab-total td {{
    font-weight: 700;
    border-top: 2px solid var(--ef-border);
    border-bottom: none;
    color: var(--ef-label);
  }}
  html[data-ef-theme="dark"] .ef-cmv-contab table {{
    background: {SIDEBAR_BG_DARK};
    color: {TEXT_DARK};
  }}
  html[data-ef-theme="dark"] .ef-cmv-contab thead th {{
    background: {MINT_SOFT_DARK};
    color: {TEXT_DARK};
    border-bottom-color: rgba(78, 107, 92, 0.45);
  }}
  html[data-ef-theme="dark"] .ef-cmv-contab tbody td {{
    border-bottom-color: rgba(78, 107, 92, 0.30);
  }}
  html[data-ef-theme="dark"] .ef-cmv-contab tbody tr:nth-child(odd) td {{
    background: {SIDEBAR_BG_DARK};
  }}
  html[data-ef-theme="dark"] .ef-cmv-contab tbody tr:nth-child(even) td {{
    background: {MINT_SOFT_DARK};
  }}
  html[data-ef-theme="dark"] .ef-cmv-contab tbody tr:hover td {{
    background: rgba(93, 220, 163, 0.08);
  }}
  html[data-ef-theme="dark"] .ef-cmv-contab tbody tr.ef-cmv-contab-total td {{
    background: {CARD_DARK};
    color: {MINT};
    border-top: 2px solid rgba(78, 107, 92, 0.45);
  }}
  div[data-testid="stVerticalBlockBorderWrapper"]:has(.ef-card-mark) {{
    background: var(--ef-card) !important;
    border: 1px solid var(--ef-border) !important;
    border-radius: var(--ef-radius-md) !important;
    box-shadow: 0 8px 24px rgba(26, 51, 46, 0.06);
    padding: var(--ef-space-3) !important;
    margin-bottom: var(--ef-space-2) !important;
  }}
  /* 8px entre linhas (e colunas) de KPI */
  [data-testid="stHorizontalBlock"]:has(.ef-kpi) {{
    margin-bottom: var(--ef-space-1) !important;
    gap: var(--ef-space-1) !important;
  }}

  .ef-kpi {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    box-shadow: 0 6px 18px rgba(26, 51, 46, 0.05);
    padding: var(--ef-space-2);
    height: 100%;
    min-height: 112px;
    margin-bottom: 0;
  }}
  .ef-kpi .ef-kpi-value {{
    color: {FOREST} !important;
    -webkit-text-fill-color: {FOREST} !important;
    font-size: var(--ef-text-lg);
    font-weight: 700;
    line-height: 1.25;
  }}
  .ef-kpi .ef-kpi-value.compact {{
    font-size: var(--ef-text-md);
    line-height: 1.3;
  }}
  .ef-kpi .ef-kpi-sub {{
    color: var(--ef-muted);
    font-size: var(--ef-text-xs);
    line-height: 1.3;
    margin-top: var(--ef-space-0);
  }}
  .ef-kpi .ef-kpi-label {{
    color: {MUTED} !important;
    font-size: var(--ef-text-sm);
    font-weight: 600;
    letter-spacing: 0.01em;
    margin-bottom: var(--ef-space-1);
    display: flex;
    align-items: center;
    gap: var(--ef-space-1);
  }}
  .ef-kpi .ef-kpi-delta {{
    margin-top: var(--ef-space-1);
    font-size: var(--ef-text-xs);
    font-weight: 600;
  }}
  .ef-kpi .ef-kpi-delta.up {{ color: {SUCCESS}; }}
  .ef-kpi .ef-kpi-delta.down {{ color: {DANGER}; }}
  .ef-kpi .ef-kpi-delta.flat {{ color: var(--ef-muted); }}
  html[data-ef-theme="dark"] .ef-kpi .ef-kpi-delta.up {{ color: {MINT_BRIGHT}; }}
  html[data-ef-theme="dark"] .ef-kpi .ef-kpi-delta.down {{ color: {AMBER}; }}
  .ef-kpi.ef-kpi-destaque {{
    border: 1.5px solid {FOREST};
    background: rgba(45, 106, 79, 0.06);
  }}
  .ef-kpi.ef-kpi-destaque .ef-kpi-label {{
    font-weight: 700;
    color: {FOREST} !important;
  }}
  html[data-ef-theme="dark"] .ef-kpi.ef-kpi-destaque {{
    border: 1.5px solid {MINT} !important;
    background: {CARD_DARK} !important;
  }}
  html[data-ef-theme="dark"] .ef-kpi.ef-kpi-destaque .ef-kpi-label {{
    color: {MINT} !important;
  }}
  html[data-ef-theme="dark"] .ef-kpi.ef-kpi-destaque .ef-kpi-value {{
    color: {MINT_BRIGHT} !important;
    -webkit-text-fill-color: {MINT_BRIGHT} !important;
  }}

  .ef-section-title {{
    font-size: var(--ef-text-lg);
    font-weight: 700;
    color: var(--ef-label);
    margin: 0 0 var(--ef-space-0) 0;
    letter-spacing: -0.01em;
  }}
  .ef-section-sub {{
    color: var(--ef-muted);
    font-size: var(--ef-text-sm);
    margin-bottom: var(--ef-space-2);
  }}
  .ef-hub-meta {{
    color: var(--ef-muted);
    font-size: var(--ef-text-xs);
    margin: 0 0 var(--ef-space-2) 0;
    letter-spacing: 0.01em;
  }}
  .ef-hub-meta b {{
    color: var(--ef-text);
    font-weight: 600;
  }}
  /* Barra executiva compacta exclusiva do Hub Executivo */
  .ef-hub-header-mark {{
    display: none !important;
  }}
  [data-testid="stHorizontalBlock"]:has(.ef-hub-header-mark) {{
    align-items: center !important;
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    padding: var(--ef-space-1) var(--ef-space-2);
    margin: 0 0 var(--ef-space-2) 0;
    box-shadow: 0 6px 18px rgba(26, 51, 46, 0.05);
    gap: var(--ef-space-1) !important;
  }}
  [data-testid="stHorizontalBlock"]:has(.ef-hub-header-mark) [data-testid="stMarkdownContainer"],
  [data-testid="stHorizontalBlock"]:has(.ef-hub-header-mark) [data-testid="stMarkdownContainer"] p {{
    margin: 0 !important;
    padding: 0 !important;
  }}
  .ef-hub-title-wrap {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--ef-space-1);
    line-height: 1.2;
  }}
  .ef-hub-title {{
    font-size: var(--ef-text-md);
    font-weight: 700;
    color: var(--ef-label);
    letter-spacing: -0.01em;
    margin: 0;
  }}
  .ef-hub-ctx-pill {{
    display: inline-flex;
    align-items: center;
    padding: var(--ef-space-0) var(--ef-space-1);
    border-radius: var(--ef-radius-pill);
    background: var(--ef-mint-soft);
    border: 1px solid var(--ef-border);
    color: var(--ef-text);
    font-size: var(--ef-text-xs);
    font-weight: 600;
    white-space: nowrap;
  }}
  html[data-ef-theme="dark"] .ef-hub-ctx-pill {{
    background: rgba(93, 220, 163, 0.14);
    border-color: {BORDER_DARK};
    color: {TEXT_DARK};
  }}
  .ef-hub-integrity-ok {{
    background: var(--ef-mint-soft);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    padding: var(--ef-space-1) var(--ef-space-2);
    color: var(--ef-label);
    font-size: var(--ef-text-xs);
    font-weight: 600;
    margin-top: var(--ef-space-1);
    margin-bottom: var(--ef-space-1);
  }}
  html[data-ef-theme="dark"] .ef-hub-integrity-ok {{
    background: {CARD_DARK};
    border-color: {ACCENT};
    color: {TEXT_DARK};
  }}
  .ef-page-kicker {{
    font-size: var(--ef-text-xs);
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--ef-muted);
    margin-bottom: var(--ef-space-1);
  }}

  .ef-tip {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 16px;
    height: 16px;
    border-radius: var(--ef-radius-pill);
    background: {FOREST};
    color: #fff;
    -webkit-text-fill-color: #fff;
    font-size: var(--ef-text-xs);
    font-weight: 700;
    cursor: help;
    position: relative;
    z-index: 2;
  }}
  html[data-ef-theme="dark"] .ef-tip {{
    background: {ACCENT};
    color: #fff;
    -webkit-text-fill-color: #fff;
  }}
  .ef-tip[data-tip]:hover::after {{
    content: attr(data-tip);
    position: absolute;
    left: 50%;
    bottom: calc(100% + 8px);
    transform: translateX(-50%);
    background: {FOREST};
    color: {CARD};
    padding: var(--ef-space-1) var(--ef-space-2);
    border-radius: var(--ef-radius-sm);
    font-size: var(--ef-text-xs);
    font-weight: 600;
    width: max-content;
    max-width: 296px;
    z-index: 10000;
    white-space: normal;
    line-height: 1.35;
    box-shadow: 0 8px 20px rgba(0,0,0,0.18);
  }}
  html[data-ef-theme="dark"] .ef-tip[data-tip]:hover::after {{
    background: {CARD_DARK};
    color: {TEXT_DARK};
    border: 1px solid {BORDER_DARK};
    box-shadow: 0 8px 24px rgba(0,0,0,0.55);
  }}

  /* Tooltip rico reutilizável (? com foco por teclado e anti-corte) — Paleta 6 */
  .ef-tip:not([data-tip]) {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: auto;
    height: auto;
    border-radius: 0;
    background: transparent;
    border: none;
    color: inherit;
    -webkit-text-fill-color: currentColor;
    position: relative;
    vertical-align: middle;
    margin-left: 4px;
    z-index: 3;
    cursor: default;
  }}
  html[data-ef-theme="dark"] .ef-tip:not([data-tip]) {{
    background: transparent;
    color: inherit;
    -webkit-text-fill-color: currentColor;
  }}
  .ef-tip:not([data-tip]):hover,
  .ef-tip:not([data-tip]):focus-within {{
    z-index: 9999;
  }}
  .ef-tip-btn {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 15px;
    height: 15px;
    border-radius: var(--ef-radius-pill);
    border: 1px solid var(--ef-border);
    background: transparent;
    color: var(--ef-muted);
    -webkit-text-fill-color: var(--ef-muted);
    font-size: var(--ef-text-xs);
    font-weight: 700;
    line-height: 1;
    cursor: help;
    outline: none;
    transition: color 0.15s ease, border-color 0.15s ease, background-color 0.15s ease;
  }}
  .ef-tip-btn:hover,
  .ef-tip-btn:focus-visible {{
    border-color: {FOREST};
    color: {FOREST};
    -webkit-text-fill-color: {FOREST};
    background: var(--ef-mint-soft);
  }}
  html[data-ef-theme="dark"] .ef-tip-btn:hover,
  html[data-ef-theme="dark"] .ef-tip-btn:focus-visible {{
    border-color: {MINT};
    color: {MINT};
    -webkit-text-fill-color: {MINT};
    background: rgba(93, 220, 163, 0.14);
  }}
  .ef-tip-box {{
    visibility: hidden;
    opacity: 0;
    pointer-events: none;
    position: absolute;
    left: 50%;
    bottom: calc(100% + 8px);
    transform: translateX(-50%);
    width: max-content;
    max-width: 265px;
    white-space: normal;
    line-height: 1.4;
    font-size: var(--ef-text-xs);
    font-weight: 400;
    text-transform: none;
    letter-spacing: normal;
    text-align: left;
    padding: var(--ef-space-1);
    border-radius: var(--ef-radius-sm);
    background: {FOREST};
    color: {CARD};
    -webkit-text-fill-color: {CARD};
    border: 1px solid {ACCENT};
    box-shadow: 0 8px 20px rgba(26, 51, 46, 0.22);
    z-index: 9999;
    transition: opacity 0.12s ease;
  }}
  html[data-ef-theme="dark"] .ef-tip-box {{
    background: {CARD_DARK};
    color: {TEXT_DARK};
    -webkit-text-fill-color: {TEXT_DARK};
    border-color: {MINT};
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.55);
  }}
  .ef-tip:hover > .ef-tip-box,
  .ef-tip:focus-within > .ef-tip-box {{
    visibility: visible;
    opacity: 1;
  }}
  .ef-tip.is-left > .ef-tip-box {{
    left: 0;
    right: auto;
    transform: none;
  }}
  .ef-tip.is-right > .ef-tip-box {{
    left: auto;
    right: 0;
    transform: none;
  }}
  .ef-tip.is-down > .ef-tip-box {{
    bottom: auto;
    top: calc(100% + 8px);
  }}

  .ef-pill {{
    display: inline-block;
    padding: var(--ef-space-0) var(--ef-space-1);
    border-radius: var(--ef-radius-pill);
    background: var(--ef-mint-soft);
    color: var(--ef-accent);
    font-size: var(--ef-text-xs);
    font-weight: 600;
  }}
  html[data-ef-theme="dark"] .ef-pill {{
    background: {MINT_SOFT_DARK};
    color: {MINT};
  }}

  .ef-cal-grid {{
    display: grid;
    grid-template-columns: repeat(7, 1fr);
    gap: var(--ef-space-0);
  }}
  .ef-cal-cell {{
    border-radius: var(--ef-radius-sm);
    padding: var(--ef-space-0);
    text-align: center;
    font-size: var(--ef-text-xs);
    min-height: 48px;
    box-sizing: border-box;
    border: 1px solid transparent;
    transition: transform 0.1s ease;
  }}
  .ef-cal-cell.empty {{
    background: transparent;
    border: 1px dashed var(--ef-border);
    opacity: 0.35;
    min-height: 48px;
  }}
  .ef-cal-cell.header {{
    background: transparent;
    border: none;
    font-weight: 700;
    color: var(--ef-muted);
    min-height: auto;
    padding: 0 0 var(--ef-space-0) 0;
  }}
  .ef-cal-cell .ef-cal-day {{
    display: block;
    font-weight: 700;
    font-size: var(--ef-text-sm);
    line-height: 1.2;
  }}
  .ef-cal-cell .ef-cal-peso {{
    display: block;
    margin-top: var(--ef-space-0);
    font-size: var(--ef-text-xs);
    font-weight: 600;
    line-height: 1.1;
  }}

  /* 1. Dia útil (Seg-Sex, 1,0) — Paleta 6 oficial */
  .ef-cal-cell.day-work.state-done {{
    background: {FOREST};
    border-color: {FOREST};
    color: #FFFFFF;
  }}
  .ef-cal-cell.day-work.state-done .ef-cal-peso {{
    color: rgba(255, 255, 255, 0.92);
  }}
  .ef-cal-cell.day-work.state-future {{
    background: {MINT_SOFT};
    border-color: {ACCENT};
    color: {TEXT};
  }}
  .ef-cal-cell.day-work.state-future .ef-cal-day {{
    color: {FOREST};
  }}
  .ef-cal-cell.day-work.state-future .ef-cal-peso {{
    color: {TEXT};
  }}

  /* 2. Sábado (0,2) — subtom verde suave da Paleta 6 (sem azul) */
  .ef-cal-cell.day-saturday.state-done {{
    background: rgba(200, 230, 201, 0.55);
    border-color: {BORDER};
    color: {FOREST};
  }}
  .ef-cal-cell.day-saturday.state-done .ef-cal-peso {{
    color: {MUTED};
  }}
  .ef-cal-cell.day-saturday.state-future {{
    background: rgba(200, 230, 201, 0.42);
    border-color: {BORDER};
    color: {MUTED};
  }}

  /* 3. Domingo (0,0) — subtom verde-neve mais discreto da Paleta 6 */
  .ef-cal-cell.day-sunday {{
    background: {BG};
    border-color: {BORDER};
    color: {MUTED};
  }}
  .ef-cal-cell.day-sunday .ef-cal-peso {{
    opacity: 0.85;
  }}

  /* 4. Feriado (0,0) — AMBER oficial da Paleta 6 em TODOS os meses (igual Gasto Fixo do Sankey) */
  .ef-cal-cell.day-holiday {{
    position: relative;
    background: {AMBER} !important;
    border: 2px solid {AMBER} !important;
    color: {TEXT} !important;
    font-weight: 700;
  }}
  .ef-cal-cell.day-holiday .ef-cal-day,
  .ef-cal-cell.day-holiday .ef-cal-peso {{
    color: {TEXT} !important;
    font-weight: 700;
    opacity: 1;
  }}
  .ef-cal-cell.day-holiday .ef-cal-peso {{
    font-size: var(--ef-text-xs);
    letter-spacing: 0.01em;
  }}

  /* Ponto facultativo (Carnaval peso 1,0): AMBER translúcido com contraste seguro no Light */
  .ef-cal-cell.day-facultativo {{
    position: relative;
    border: 1px solid {AMBER} !important;
    background: rgba(240, 180, 41, 0.20);
    color: {TEXT};
  }}
  html[data-ef-theme="dark"] .ef-cal-cell.day-facultativo {{
    border: 1px solid {AMBER} !important;
    background: rgba(240, 180, 41, 0.16);
    color: {AMBER};
  }}
  .ef-cal-holiday-dot {{
    position: absolute;
    top: 4px;
    right: 4px;
    width: 8px;
    height: 8px;
    border-radius: var(--ef-radius-pill);
    background: {AMBER};
  }}
  .ef-cal-holiday-dot.facultativo {{
    background: {AMBER};
  }}

  /* Dark mode para os 4 tipos de dia — tokens oficiais Dark */
  html[data-ef-theme="dark"] .ef-cal-cell.header {{
    color: {MUTED_DARK};
  }}
  html[data-ef-theme="dark"] .ef-cal-cell.empty {{
    border-color: {BORDER_DARK};
    opacity: 0.65;
  }}
  html[data-ef-theme="dark"] .ef-cal-cell.day-work.state-done {{
    background: {ACCENT};
    border-color: {MINT};
    color: #FFFFFF;
  }}
  html[data-ef-theme="dark"] .ef-cal-cell.day-work.state-future {{
    background: {FOREST};
    border-color: {ACCENT};
    color: {TEXT_DARK};
  }}
  html[data-ef-theme="dark"] .ef-cal-cell.day-work.state-future .ef-cal-day {{
    color: {TEXT_DARK};
  }}
  html[data-ef-theme="dark"] .ef-cal-cell.day-work.state-future .ef-cal-peso {{
    color: {MINT_BRIGHT};
  }}
  html[data-ef-theme="dark"] .ef-cal-cell.day-saturday.state-done,
  html[data-ef-theme="dark"] .ef-cal-cell.day-saturday.state-future {{
    background: {MINT_SOFT_DARK};
    border-color: {BORDER_DARK};
    color: {TEXT_DARK};
  }}
  html[data-ef-theme="dark"] .ef-cal-cell.day-saturday .ef-cal-peso {{
    color: {MUTED_DARK};
  }}
  html[data-ef-theme="dark"] .ef-cal-cell.day-sunday {{
    background: {SIDEBAR_BG_DARK};
    border-color: rgba(78, 107, 92, 0.55);
    color: {MUTED_DARK};
  }}
  html[data-ef-theme="dark"] .ef-cal-cell.day-holiday {{
    background: {AMBER} !important;
    border-color: {AMBER} !important;
    color: {BG_DARK} !important;
  }}
  html[data-ef-theme="dark"] .ef-cal-cell.day-holiday .ef-cal-day,
  html[data-ef-theme="dark"] .ef-cal-cell.day-holiday .ef-cal-peso {{
    color: {BG_DARK} !important;
  }}

  .ef-cal-cell[data-feriado]:hover::after {{
    content: attr(data-feriado);
    position: absolute;
    left: 50%;
    bottom: calc(100% + 8px);
    transform: translateX(-50%);
    background: {FOREST};
    color: #fff;
    padding: var(--ef-space-1);
    border-radius: var(--ef-radius-sm);
    font-size: var(--ef-text-xs);
    font-weight: 600;
    width: max-content;
    max-width: 210px;
    z-index: 20;
    line-height: 1.25;
    box-shadow: 0 8px 16px rgba(0,0,0,0.18);
    pointer-events: none;
  }}
  .ef-cal-legend {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--ef-space-1) var(--ef-space-2);
    margin-top: var(--ef-space-1);
    font-size: var(--ef-text-xs);
    color: var(--ef-muted);
    font-weight: 600;
  }}
  .ef-cal-leg-item {{
    display: inline-flex;
    align-items: center;
    gap: var(--ef-space-0);
  }}
  .ef-cal-swatch {{
    display: inline-block;
    width: 8px;
    height: 8px;
    border-radius: var(--ef-radius-pill);
    flex-shrink: 0;
  }}
  .ef-cal-swatch.work {{
    background: {FOREST};
    border: 1px solid {FOREST};
  }}
  .ef-cal-swatch.sat {{
    background: rgba(200, 230, 201, 0.55);
    border: 1px solid {BORDER};
  }}
  .ef-cal-swatch.sun {{
    background: {BG};
    border: 1px solid {BORDER};
  }}
  .ef-cal-swatch.hol {{
    background: {AMBER};
    border: 1px solid {AMBER};
  }}
  html[data-ef-theme="dark"] .ef-cal-swatch.work {{
    background: {ACCENT};
    border-color: {MINT};
  }}
  html[data-ef-theme="dark"] .ef-cal-swatch.sat {{
    background: {MINT_SOFT_DARK};
    border-color: {BORDER_DARK};
  }}
  html[data-ef-theme="dark"] .ef-cal-swatch.sun {{
    background: {SIDEBAR_BG_DARK};
    border-color: rgba(78, 107, 92, 0.55);
  }}
  html[data-ef-theme="dark"] .ef-cal-swatch.hol {{
    background: {AMBER};
    border-color: {AMBER};
  }}
  .ef-cal-meta {{
    margin: var(--ef-space-0) 0 var(--ef-space-1) 0;
    font-size: var(--ef-text-sm);
    color: var(--ef-text);
  }}
  .ef-cal-du-badge {{
    display: inline-flex;
    align-items: baseline;
    gap: var(--ef-space-1);
    margin: var(--ef-space-0) 0 var(--ef-space-1) 0;
    padding: var(--ef-space-0) var(--ef-space-1);
    background: var(--ef-mint-soft);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-pill);
    max-width: 100%;
  }}
  .ef-cal-du-label {{
    color: var(--ef-muted);
    font-size: var(--ef-text-xs);
    font-weight: 600;
    letter-spacing: 0.01em;
    display: inline-flex;
    align-items: center;
    gap: var(--ef-space-0);
  }}
  .ef-cal-du-value {{
    color: var(--ef-forest);
    font-size: var(--ef-text-sm);
    font-weight: 700;
    line-height: 1.2;
  }}
  .ef-cal-hint {{
    margin-bottom: var(--ef-space-1);
    color: var(--ef-muted);
    font-size: var(--ef-text-sm);
  }}
  .ef-cal-header-row {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--ef-space-1);
    margin-bottom: var(--ef-space-1);
  }}
  /* Toolbar de navegação do Calendário — escopo estrito via .st-key-hub_cal_* */
  .st-key-hub_cal_nav_bar {{
    margin: 0 0 var(--ef-space-1) 0 !important;
  }}
  .st-key-hub_cal_prev button,
  .st-key-hub_cal_next button {{
    width: 40px !important;
    min-width: 40px !important;
    height: 40px !important;
    min-height: 40px !important;
    padding: 0 !important;
    gap: 0 !important;
    display: inline-flex !important;
    align-items: center !important;
    justify-content: center !important;
    border-radius: var(--ef-radius-sm) !important;
    background: var(--ef-card) !important;
    border: 1px solid var(--ef-border) !important;
    color: var(--ef-forest) !important;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.06) !important;
    transition: background 0.15s ease, border-color 0.15s ease, color 0.15s ease;
  }}
  .st-key-hub_cal_prev button [data-testid="stMarkdownContainer"],
  .st-key-hub_cal_next button [data-testid="stMarkdownContainer"] {{
    display: none !important;
  }}
  .st-key-hub_cal_prev button:hover:not(:disabled),
  .st-key-hub_cal_next button:hover:not(:disabled) {{
    background: rgba(45, 106, 79, 0.09) !important;
    border-color: var(--ef-accent) !important;
    color: var(--ef-forest) !important;
  }}
  .st-key-hub_cal_prev button:active:not(:disabled),
  .st-key-hub_cal_next button:active:not(:disabled) {{
    background: var(--ef-mint-soft) !important;
    border-color: var(--ef-forest) !important;
  }}
  .st-key-hub_cal_prev button:disabled,
  .st-key-hub_cal_next button:disabled {{
    background: var(--ef-bg) !important;
    border-color: var(--ef-border) !important;
    color: var(--ef-muted) !important;
    opacity: 0.45 !important;
    box-shadow: none !important;
  }}
  .st-key-hub_cal_select [data-baseweb="select"] > div {{
    min-height: 40px !important;
    height: 40px !important;
    border-radius: var(--ef-radius-md) !important;
    background: var(--ef-card) !important;
    border-color: var(--ef-border) !important;
    color: var(--ef-text) !important;
    font-size: var(--ef-text-sm) !important;
    font-weight: 600 !important;
  }}
  .st-key-hub_cal_reset button {{
    height: 40px !important;
    min-height: 40px !important;
    padding: 0 var(--ef-space-2) !important;
    white-space: nowrap !important;
    border-radius: var(--ef-radius-sm) !important;
    background: var(--ef-mint-soft) !important;
    border: 1px solid var(--ef-border) !important;
    color: var(--ef-forest) !important;
    font-size: var(--ef-text-xs) !important;
    font-weight: 600 !important;
    box-shadow: none !important;
    transition: background 0.15s ease, border-color 0.15s ease, color 0.15s ease;
  }}
  .st-key-hub_cal_reset button:hover:not(:disabled) {{
    background: rgba(45, 106, 79, 0.12) !important;
    border-color: var(--ef-forest) !important;
    color: var(--ef-forest) !important;
  }}
  .st-key-hub_cal_reset button:active:not(:disabled) {{
    background: var(--ef-forest) !important;
    border-color: var(--ef-forest) !important;
    color: #FFFFFF !important;
  }}
  html[data-ef-theme="dark"] .st-key-hub_cal_prev button,
  html[data-ef-theme="dark"] .st-key-hub_cal_next button {{
    background: var(--ef-card) !important;
    border-color: var(--ef-border) !important;
    color: var(--ef-mint) !important;
    box-shadow: none !important;
  }}
  html[data-ef-theme="dark"] .st-key-hub_cal_prev button:hover:not(:disabled),
  html[data-ef-theme="dark"] .st-key-hub_cal_next button:hover:not(:disabled) {{
    background: var(--ef-mint-soft) !important;
    border-color: var(--ef-mint) !important;
    color: var(--ef-mint-bright) !important;
  }}
  html[data-ef-theme="dark"] .st-key-hub_cal_prev button:active:not(:disabled),
  html[data-ef-theme="dark"] .st-key-hub_cal_next button:active:not(:disabled) {{
    background: var(--ef-forest) !important;
    border-color: var(--ef-mint) !important;
    color: #FFFFFF !important;
  }}
  html[data-ef-theme="dark"] .st-key-hub_cal_prev button:disabled,
  html[data-ef-theme="dark"] .st-key-hub_cal_next button:disabled {{
    background: var(--ef-sidebar) !important;
    border-color: var(--ef-border) !important;
    color: var(--ef-muted) !important;
    opacity: 0.40 !important;
  }}
  html[data-ef-theme="dark"] .st-key-hub_cal_select [data-baseweb="select"] > div {{
    background: var(--ef-card) !important;
    border-color: var(--ef-border) !important;
    color: var(--ef-text) !important;
  }}
  html[data-ef-theme="dark"] .st-key-hub_cal_select [data-baseweb="select"] * {{
    color: var(--ef-text) !important;
  }}
  html[data-ef-theme="dark"] .st-key-hub_cal_reset button {{
    background: var(--ef-mint-soft) !important;
    border-color: var(--ef-border) !important;
    color: var(--ef-mint) !important;
  }}
  html[data-ef-theme="dark"] .st-key-hub_cal_reset button:hover:not(:disabled) {{
    background: var(--ef-forest) !important;
    border-color: var(--ef-mint) !important;
    color: #FFFFFF !important;
  }}
  .ef-cal-title {{
    font-size: var(--ef-text-md);
    font-weight: 700;
    color: var(--ef-label);
    margin: 0;
  }}
  .ef-cal-mode-pill {{
    display: inline-flex;
    align-items: center;
    padding: var(--ef-space-0) var(--ef-space-1);
    border-radius: var(--ef-radius-pill);
    font-size: var(--ef-text-xs);
    font-weight: 700;
    letter-spacing: 0.02em;
    background: var(--ef-mint-soft);
    color: var(--ef-forest);
    border: 1px solid var(--ef-border);
  }}
  .ef-cal-mode-pill.past {{
    background: var(--ef-bg);
    color: var(--ef-muted);
  }}
  .ef-cal-mode-pill.future {{
    background: {MINT_SOFT};
    color: {FOREST};
    border-color: {ACCENT};
  }}
  html[data-ef-theme="dark"] .ef-cal-mode-pill {{
    background: rgba(93, 220, 163, 0.16);
    color: {MINT};
    border-color: {BORDER_DARK};
  }}
  html[data-ef-theme="dark"] .ef-cal-mode-pill.past {{
    background: rgba(156, 163, 175, 0.14);
    color: {MUTED_DARK};
  }}
  .ef-cal-progress-wrap {{
    margin: var(--ef-space-0) 0 var(--ef-space-1) 0;
  }}
  .ef-cal-progress-meta {{
    display: flex;
    justify-content: space-between;
    font-size: var(--ef-text-xs);
    color: var(--ef-muted);
    font-weight: 600;
    margin-bottom: var(--ef-space-0);
  }}
  .ef-cal-progress-track {{
    width: 100%;
    height: 8px;
    border-radius: var(--ef-radius-pill);
    background: var(--ef-mint-soft);
    overflow: hidden;
    border: 1px solid var(--ef-border);
  }}
  .ef-cal-progress-fill {{
    height: 100%;
    border-radius: var(--ef-radius-pill);
    background: var(--ef-accent);
  }}
  .ef-cal-footer {{
    margin-top: var(--ef-space-1);
    padding-top: var(--ef-space-1);
    border-top: 1px solid var(--ef-border);
    font-size: var(--ef-text-xs);
    color: var(--ef-muted);
    line-height: 1.4;
  }}
  .ef-cal-footer strong {{
    color: var(--ef-text);
  }}
  .ef-hub-rank-sub {{
    color: var(--ef-muted);
    font-size: var(--ef-text-xs);
    margin: 0 0 var(--ef-space-1) 0;
  }}
  .ef-dlg-cat-title {{
    font-size: var(--ef-text-xs);
    font-weight: 700;
    color: var(--ef-label);
    letter-spacing: 0.02em;
    text-transform: uppercase;
    margin: 0 0 var(--ef-space-1) 0;
    padding-bottom: var(--ef-space-0);
    border-bottom: 1px solid var(--ef-border);
  }}
  .ef-dlg-summary {{
    font-size: var(--ef-text-xs);
    font-weight: 600;
    color: var(--ef-muted);
    padding: var(--ef-space-1) 0;
  }}

  /* ===== Contabilidade (DRE) — escopo estrito .ef-dre-* (Paleta 6 oficial) ===== */
  .ef-dre-header-wrap {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--ef-space-1);
    min-height: 40px;
  }}
  .ef-dre-title {{
    font-size: var(--ef-text-lg);
    font-weight: 700;
    color: var(--ef-label);
    line-height: 1.2;
    letter-spacing: -0.01em;
  }}
  .ef-dre-ctx-pill {{
    display: inline-flex;
    align-items: center;
    padding: var(--ef-space-0) var(--ef-space-1);
    border-radius: var(--ef-radius-pill);
    background: var(--ef-mint-soft);
    border: 1px solid var(--ef-border);
    color: var(--ef-forest);
    font-size: var(--ef-text-xs);
    font-weight: 600;
    white-space: nowrap;
  }}
  html[data-ef-theme="dark"] .ef-dre-ctx-pill {{
    color: var(--ef-mint);
    background: var(--ef-mint-soft);
    border-color: var(--ef-border);
  }}
  .ef-dre-badge-prelim,
  .ef-dre-badge-ok,
  .ef-dre-badge-err,
  .ef-dre-badge-muted {{
    display: inline-flex;
    align-items: center;
    padding: var(--ef-space-0) var(--ef-space-1);
    border-radius: var(--ef-radius-pill);
    font-size: var(--ef-text-xs);
    font-weight: 700;
    white-space: nowrap;
    line-height: 1.25;
  }}
  .ef-dre-badge-prelim {{
    background: rgba(240, 180, 41, 0.16);
    border: 1px solid {DELTA_NEG_DARK};
    color: var(--ef-text);
  }}
  html[data-ef-theme="dark"] .ef-dre-badge-prelim {{
    background: rgba(240, 180, 41, 0.15);
    border-color: rgba(240, 180, 41, 0.42);
    color: {AMBER};
  }}
  .ef-dre-badge-ok {{
    background: var(--ef-mint-soft);
    border: 1px solid {FOREST};
    color: {FOREST};
  }}
  html[data-ef-theme="dark"] .ef-dre-badge-ok {{
    background: rgba(93, 220, 163, 0.14);
    border-color: rgba(93, 220, 163, 0.35);
    color: {MINT};
  }}
  .ef-dre-badge-err {{
    background: rgba(185, 28, 28, 0.10);
    border: 1px solid {DANGER};
    color: {DANGER};
  }}
  html[data-ef-theme="dark"] .ef-dre-badge-err {{
    background: rgba(185, 28, 28, 0.22);
    border-color: rgba(185, 28, 28, 0.50);
    color: {TEXT_DARK};
  }}
  .ef-dre-badge-muted {{
    background: var(--ef-bg);
    border: 1px solid var(--ef-border);
    color: var(--ef-muted);
  }}
  .ef-dre-audit-banner {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-left: 4px solid {FOREST};
    border-radius: var(--ef-radius-md);
    padding: var(--ef-space-2);
    margin: var(--ef-space-1) 0 var(--ef-space-2) 0;
    color: var(--ef-text);
    font-size: var(--ef-text-sm);
    box-shadow: 0 6px 18px rgba(26, 51, 46, 0.05);
  }}
  .ef-dre-audit-banner.is-err {{
    border-left-color: {DANGER};
  }}
  .ef-dre-audit-banner.is-prelim {{
    border-left-color: {DELTA_NEG_DARK};
  }}
  html[data-ef-theme="dark"] .ef-dre-audit-banner {{
    border-left-color: {MINT};
  }}
  html[data-ef-theme="dark"] .ef-dre-audit-banner.is-err {{
    border-left-color: {DELTA_NEG_DARK};
  }}
  .ef-dre-audit-title {{
    font-weight: 700;
    color: var(--ef-label);
    margin-bottom: 4px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }}
  .ef-dre-audit-sub {{
    color: var(--ef-muted);
    font-size: var(--ef-text-xs);
    line-height: 1.45;
  }}
  .ef-dre-audit-sub strong {{
    color: var(--ef-text);
  }}
  .ef-dre-table-wrap {{
    width: 100%;
    overflow-x: auto;
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    background: var(--ef-card);
    box-shadow: 0 6px 18px rgba(26, 51, 46, 0.05);
  }}
  html[data-ef-theme="dark"] .ef-dre-table-wrap {{
    background: {SIDEBAR_BG_DARK};
    border-color: rgba(78, 107, 92, 0.45);
  }}
  table.ef-dre-table {{
    width: 100%;
    border-collapse: collapse;
    font-size: var(--ef-text-sm);
    color: var(--ef-text);
    background: var(--ef-card);
  }}
  html[data-ef-theme="dark"] table.ef-dre-table {{
    background: {SIDEBAR_BG_DARK};
  }}
  table.ef-dre-table thead th {{
    position: sticky;
    top: 0;
    z-index: 1;
    background: var(--ef-mint-soft);
    color: {FOREST};
    font-weight: 700;
    font-size: var(--ef-text-xs);
    text-align: right;
    padding: var(--ef-space-1);
    border-bottom: 1px solid var(--ef-border);
    white-space: nowrap;
  }}
  table.ef-dre-table thead th:first-child,
  table.ef-dre-table thead th.col-left {{
    text-align: left;
  }}
  html[data-ef-theme="dark"] table.ef-dre-table thead th {{
    background: {MINT_SOFT_DARK};
    color: {MINT};
    border-bottom-color: rgba(78, 107, 92, 0.45);
  }}
  table.ef-dre-table tbody td {{
    padding: var(--ef-space-1);
    border-bottom: 1px solid var(--ef-border);
    vertical-align: middle;
  }}
  html[data-ef-theme="dark"] table.ef-dre-table tbody td {{
    border-bottom-color: rgba(78, 107, 92, 0.30);
  }}
  html[data-ef-theme="dark"] table.ef-dre-table tbody tr:nth-child(odd) td {{
    background: {SIDEBAR_BG_DARK};
  }}
  html[data-ef-theme="dark"] table.ef-dre-table tbody tr:nth-child(even) td {{
    background: {MINT_SOFT_DARK};
  }}
  table.ef-dre-table tbody td.num {{
    text-align: right;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }}
  table.ef-dre-table tbody tr.lvl-0 td {{
    font-weight: 700;
    background: rgba(200, 230, 201, 0.35);
    color: {FOREST};
    border-top: 1px solid var(--ef-border);
  }}
  html[data-ef-theme="dark"] table.ef-dre-table tbody tr.lvl-0 td {{
    background: rgba(93, 220, 163, 0.12);
    color: {MINT};
    border-top-color: rgba(78, 107, 92, 0.45);
  }}
  table.ef-dre-table tbody tr.lvl-1 td {{
    font-weight: 600;
    background: var(--ef-bg);
  }}
  html[data-ef-theme="dark"] table.ef-dre-table tbody tr.lvl-1 td {{
    background: {CARD_DARK};
    color: {TEXT_DARK};
  }}
  table.ef-dre-table tbody tr.lvl-2 td:first-child {{
    padding-left: var(--ef-space-3);
    font-weight: 600;
  }}
  table.ef-dre-table tbody tr.lvl-3 td:first-child {{
    padding-left: var(--ef-space-4);
    color: var(--ef-text);
  }}
  table.ef-dre-table tbody tr.lvl-3:hover td {{
    background: rgba(200, 230, 201, 0.18);
  }}
  html[data-ef-theme="dark"] table.ef-dre-table tbody tr:hover td {{
    background: rgba(93, 220, 163, 0.08);
  }}
  .ef-dre-cod {{
    color: var(--ef-muted);
    font-size: var(--ef-text-xs);
    margin-right: var(--ef-space-1);
    font-variant-numeric: tabular-nums;
  }}
  .ef-dre-neg {{
    color: {DANGER};
  }}
  .ef-dre-pos {{
    color: {ACCENT};
  }}
  html[data-ef-theme="dark"] .ef-dre-neg {{
    color: {DELTA_NEG_DARK};
  }}
  html[data-ef-theme="dark"] .ef-dre-pos {{
    color: {MINT_BRIGHT};
  }}
  .ef-dre-reg-pill {{
    display: inline-block;
    padding: 0 var(--ef-space-1);
    border-radius: var(--ef-radius-pill);
    font-size: var(--ef-text-xs);
    font-weight: 600;
    border: 1px solid var(--ef-border);
    background: var(--ef-bg);
    color: var(--ef-muted);
    white-space: nowrap;
  }}
  .ef-dre-reg-pill.comp {{
    background: var(--ef-mint-soft);
    color: {FOREST};
  }}
  html[data-ef-theme="dark"] .ef-dre-reg-pill.comp {{
    background: rgba(93, 220, 163, 0.14);
    color: {MINT};
  }}
  .ef-dre-reg-pill.caixa {{
    background: rgba(240, 180, 41, 0.14);
    border-color: {DELTA_NEG_DARK};
    color: var(--ef-text);
  }}
  html[data-ef-theme="dark"] .ef-dre-reg-pill.caixa {{
    background: rgba(240, 180, 41, 0.15);
    border-color: rgba(240, 180, 41, 0.42);
    color: {AMBER};
  }}
  .ef-dre-section-kicker {{
    font-size: var(--ef-text-xs);
    font-weight: 700;
    color: var(--ef-muted);
    text-transform: uppercase;
    letter-spacing: 0.03em;
    margin: var(--ef-space-2) 0 var(--ef-space-0) 0;
  }}
  .ef-dre-card-title {{
    font-size: var(--ef-text-md);
    font-weight: 700;
    color: var(--ef-label);
    margin: 0 0 var(--ef-space-0) 0;
  }}

  /* Barra persistente de sub-abas de Contabilidade (DRE) — estilo abas sublinhadas Paleta 6 */
  .st-key-ef_dre_subtabs {{
    margin: var(--ef-space-1) 0 var(--ef-space-2) 0;
  }}
  .st-key-ef_dre_subtabs [data-testid="stButtonGroup"] > div {{
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    border-bottom: 1px solid var(--ef-border);
    padding-bottom: 0;
  }}
  .st-key-ef_dre_subtabs [data-testid="stButtonGroup"] button {{
    background: transparent !important;
    border: none !important;
    border-bottom: 2.5px solid transparent !important;
    border-radius: 0 !important;
    color: var(--ef-muted) !important;
    box-shadow: none !important;
    padding: var(--ef-space-1) var(--ef-space-2) !important;
    font-size: var(--ef-text-sm) !important;
    font-weight: 600 !important;
    transition: color 0.15s ease, border-color 0.15s ease;
  }}
  .st-key-ef_dre_subtabs [data-testid="stButtonGroup"] button:hover {{
    color: {FOREST} !important;
    border-bottom-color: var(--ef-border) !important;
    background: rgba(45, 106, 79, 0.04) !important;
  }}
  html[data-ef-theme="dark"] .st-key-ef_dre_subtabs [data-testid="stButtonGroup"] button:hover {{
    color: {MINT} !important;
    background: rgba(93, 220, 163, 0.06) !important;
  }}
  .st-key-ef_dre_subtabs [data-testid="stButtonGroup"] button[aria-pressed="true"],
  .st-key-ef_dre_subtabs [data-testid="stButtonGroup"] button[aria-checked="true"],
  .st-key-ef_dre_subtabs [data-testid="stButtonGroup"] button[kind="segmented_controlActive"] {{
    color: {FOREST} !important;
    border-bottom: 2.5px solid {FOREST} !important;
    font-weight: 700 !important;
    background: transparent !important;
  }}
  html[data-ef-theme="dark"] .st-key-ef_dre_subtabs [data-testid="stButtonGroup"] button[aria-pressed="true"],
  html[data-ef-theme="dark"] .st-key-ef_dre_subtabs [data-testid="stButtonGroup"] button[aria-checked="true"],
  html[data-ef-theme="dark"] .st-key-ef_dre_subtabs [data-testid="stButtonGroup"] button[kind="segmented_controlActive"] {{
    color: {MINT} !important;
    border-bottom-color: {MINT} !important;
    background: transparent !important;
  }}

  /* Cockpit Executivo FP&A — Forecast (.ef-fc-*) — Paleta 6 estrita */
  .ef-fc-hero {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    box-shadow: 0 6px 18px rgba(26, 51, 46, 0.05);
    padding: var(--ef-space-2);
    min-height: 144px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    gap: var(--ef-space-1);
    overflow: visible;
  }}
  html[data-ef-theme="dark"] .ef-fc-hero {{
    box-shadow: 0 0 0 1px rgba(93, 220, 163, 0.18), 0 8px 20px rgba(0, 0, 0, 0.35);
  }}
  .ef-fc-hero-top {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--ef-space-1);
  }}
  .ef-fc-hero-label {{
    font-size: var(--ef-text-sm);
    font-weight: 600;
    color: var(--ef-muted);
    line-height: 1.25;
  }}
  .ef-fc-hero-val {{
    font-size: var(--ef-text-lg);
    font-weight: 700;
    color: var(--ef-label);
    line-height: 1.25;
    font-variant-numeric: tabular-nums;
  }}
  .ef-fc-hero-row {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--ef-space-1);
    font-size: var(--ef-text-xs);
    font-variant-numeric: tabular-nums;
  }}
  .ef-fc-hero-sub {{
    font-size: var(--ef-text-xs);
    color: var(--ef-muted);
    line-height: 1.35;
    font-variant-numeric: tabular-nums;
  }}
  .ef-fc-pill {{
    display: inline-block;
    padding: var(--ef-space-0) var(--ef-space-1);
    border-radius: var(--ef-radius-pill);
    font-size: var(--ef-text-xs);
    font-weight: 700;
    background: var(--ef-mint-soft);
    color: {FOREST};
    border: 1px solid var(--ef-border);
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }}
  html[data-ef-theme="dark"] .ef-fc-pill {{
    background: rgba(93, 220, 163, 0.16);
    color: {MINT};
    border-color: var(--ef-border);
  }}
  .ef-fc-pill.is-pos {{
    background: rgba(61, 144, 107, 0.14);
    border-color: {ACCENT};
    color: {FOREST};
  }}
  html[data-ef-theme="dark"] .ef-fc-pill.is-pos {{
    background: rgba(93, 220, 163, 0.14);
    border-color: rgba(93, 220, 163, 0.35);
    color: {MINT};
  }}
  .ef-fc-pill.is-warn {{
    background: rgba(240, 180, 41, 0.16);
    border-color: {AMBER};
    color: var(--ef-text);
  }}
  html[data-ef-theme="dark"] .ef-fc-pill.is-warn {{
    background: rgba(240, 180, 41, 0.15);
    border-color: rgba(240, 180, 41, 0.42);
    color: {AMBER};
  }}
  .ef-fc-pill.is-neg {{
    background: rgba(185, 28, 28, 0.10);
    border-color: {DANGER};
    color: {DANGER};
  }}
  html[data-ef-theme="dark"] .ef-fc-pill.is-neg {{
    background: rgba(185, 28, 28, 0.22);
    border-color: rgba(185, 28, 28, 0.50);
    color: {TEXT_DARK};
  }}
  .ef-fc-pos {{
    color: {ACCENT};
    font-weight: 700;
  }}
  html[data-ef-theme="dark"] .ef-fc-pos {{
    color: {MINT_BRIGHT};
  }}
  .ef-fc-neg {{
    color: {DANGER};
    font-weight: 700;
  }}
  html[data-ef-theme="dark"] .ef-fc-neg {{
    color: {DELTA_NEG_DARK};
  }}
  .ef-fc-flat {{
    color: var(--ef-muted);
    font-weight: 600;
  }}
  .ef-fc-warn {{
    color: {DANGER};
    font-weight: 700;
  }}
  html[data-ef-theme="dark"] .ef-fc-warn {{
    color: {AMBER};
  }}
  table.ef-fc-scorecard tbody tr.is-highlight .ef-fc-warn {{
    color: {DANGER};
  }}
  html[data-ef-theme="dark"] table.ef-fc-scorecard tbody tr.is-highlight .ef-fc-warn {{
    color: {AMBER};
  }}
  .ef-fc-hero.is-compact {{
    min-height: 112px;
    padding: var(--ef-space-2);
    gap: var(--ef-space-0);
  }}
  .ef-fc-hero.is-compact .ef-fc-hero-val {{
    font-size: var(--ef-text-md);
    line-height: 1.25;
  }}
  .ef-fc-prog-head {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: var(--ef-text-xs);
    font-weight: 700;
    color: var(--ef-text);
    margin-bottom: 4px;
    font-variant-numeric: tabular-nums;
  }}
  .ef-fc-prog-track {{
    width: 100%;
    height: 8px;
    border-radius: var(--ef-radius-pill);
    background: var(--ef-bg);
    border: 1px solid var(--ef-border);
    overflow: hidden;
  }}
  .ef-fc-prog-fill {{
    height: 100%;
    border-radius: var(--ef-radius-pill);
  }}
  .ef-fc-prog-fill.is-ok {{
    background: {ACCENT};
  }}
  html[data-ef-theme="dark"] .ef-fc-prog-fill.is-ok {{
    background: {MINT_BRIGHT};
  }}
  .ef-fc-prog-fill.is-warn {{
    background: {DELTA_NEG_DARK};
  }}
  .ef-fc-prog-fill.is-low {{
    background: {DANGER};
  }}
  html[data-ef-theme="dark"] .ef-fc-prog-fill.is-low {{
    background: {DELTA_NEG_DARK};
  }}

  .ef-fc-scorecard-wrap {{
    width: 100%;
    overflow-x: auto;
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    background: var(--ef-card);
    box-shadow: 0 6px 18px rgba(26, 51, 46, 0.05);
  }}
  html[data-ef-theme="dark"] .ef-fc-scorecard-wrap {{
    background: {SIDEBAR_BG_DARK};
    border-color: rgba(78, 107, 92, 0.45);
  }}
  @media (min-width: 900px) {{
    .ef-fc-scorecard-wrap {{
      overflow: visible;
    }}
  }}
  table.ef-fc-scorecard {{
    width: 100%;
    border-collapse: collapse;
    font-size: var(--ef-text-sm);
    font-variant-numeric: tabular-nums;
    background: var(--ef-card);
  }}
  html[data-ef-theme="dark"] table.ef-fc-scorecard {{
    background: {SIDEBAR_BG_DARK};
  }}
  table.ef-fc-scorecard thead th {{
    background: var(--ef-bg);
    color: var(--ef-label);
    font-weight: 700;
    font-size: var(--ef-text-xs);
    padding: var(--ef-space-1);
    border-bottom: 1px solid var(--ef-border);
    text-align: right;
    white-space: nowrap;
  }}
  html[data-ef-theme="dark"] table.ef-fc-scorecard thead th {{
    background: {MINT_SOFT_DARK};
    color: {MINT};
    border-bottom-color: rgba(78, 107, 92, 0.45);
  }}
  table.ef-fc-scorecard thead th.col-left {{
    text-align: left;
  }}
  table.ef-fc-scorecard tbody td {{
    padding: var(--ef-space-1);
    border-bottom: 1px solid var(--ef-border);
    text-align: right;
    vertical-align: middle;
    color: var(--ef-text);
  }}
  html[data-ef-theme="dark"] table.ef-fc-scorecard tbody td {{
    border-bottom-color: rgba(78, 107, 92, 0.30);
  }}
  html[data-ef-theme="dark"] table.ef-fc-scorecard tbody tr:nth-child(odd) td {{
    background: {SIDEBAR_BG_DARK};
  }}
  html[data-ef-theme="dark"] table.ef-fc-scorecard tbody tr:nth-child(even) td {{
    background: {MINT_SOFT_DARK};
  }}
  html[data-ef-theme="dark"] table.ef-fc-scorecard tbody tr:hover td {{
    background: rgba(93, 220, 163, 0.08);
  }}
  table.ef-fc-scorecard tbody td.col-left {{
    text-align: left;
    font-weight: 600;
    white-space: nowrap;
  }}
  table.ef-fc-scorecard tbody tr.is-group td {{
    background: {BG};
    color: {TEXT};
    font-weight: 700;
  }}
  table.ef-fc-scorecard tbody tr.is-group td.col-left {{
    color: {FOREST};
    font-weight: 700;
  }}
  html[data-ef-theme="dark"] table.ef-fc-scorecard tbody tr.is-group td {{
    background: {CARD_DARK};
    color: {TEXT_DARK};
    font-weight: 700;
  }}
  html[data-ef-theme="dark"] table.ef-fc-scorecard tbody tr.is-group td.col-left {{
    color: {TEXT_DARK};
  }}
  table.ef-fc-scorecard tbody tr.is-highlight td {{
    background: rgba(240, 180, 41, 0.14);
    color: {TEXT};
  }}
  table.ef-fc-scorecard tbody tr.is-highlight td:first-child {{
    border-left: 3px solid {AMBER};
  }}
  table.ef-fc-scorecard tbody tr.is-highlight td.col-left {{
    font-weight: 700;
    color: {FOREST};
  }}
  html[data-ef-theme="dark"] table.ef-fc-scorecard tbody tr.is-highlight td {{
    background: rgba(240, 180, 41, 0.12);
    color: {TEXT_DARK};
  }}
  html[data-ef-theme="dark"] table.ef-fc-scorecard tbody tr.is-highlight td:first-child {{
    border-left: 3px solid {AMBER};
  }}
  html[data-ef-theme="dark"] table.ef-fc-scorecard tbody tr.is-highlight td.col-left,
  html[data-ef-theme="dark"] table.ef-fc-scorecard tbody tr.is-highlight .ef-fc-sc-main {{
    color: {AMBER};
  }}
  html[data-ef-theme="dark"] table.ef-fc-scorecard tbody tr.is-highlight .ef-fc-pos {{
    color: {MINT};
  }}
  table.ef-fc-scorecard tbody tr:last-child td {{
    border-bottom: none;
  }}
  .ef-fc-sc-main {{
    font-weight: 700;
    line-height: 1.25;
    white-space: nowrap;
  }}
  .ef-fc-sc-sub {{
    font-size: var(--ef-text-xs);
    color: var(--ef-muted);
    line-height: 1.2;
    white-space: nowrap;
  }}
  .ef-fc-scorecard-foot {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--ef-space-1);
    padding: var(--ef-space-1) var(--ef-space-2);
    background: var(--ef-bg);
    border-top: 1px solid var(--ef-border);
    font-size: 12px;
    color: var(--ef-text);
    font-variant-numeric: tabular-nums;
  }}
  html[data-ef-theme="dark"] .ef-fc-scorecard-foot {{
    background: {MINT_SOFT_DARK};
    border-top-color: rgba(78, 107, 92, 0.45);
  }}
  .ef-fc-scorecard-foot {{
    border-radius: 0 0 var(--ef-radius-md) var(--ef-radius-md);
  }}
  .ef-sc-accordion {{
    width: 100%;
    min-width: 470px;
    font-size: var(--ef-text-sm);
    font-variant-numeric: tabular-nums;
    background: var(--ef-card);
    overflow: visible;
  }}
  html[data-ef-theme="dark"] .ef-sc-accordion {{
    background: {SIDEBAR_BG_DARK};
  }}
  .ef-sc-head,
  .ef-sc-row {{
    display: grid;
    grid-template-columns: minmax(175px, 1.55fr) repeat(3, minmax(96px, 1fr));
    align-items: center;
    overflow: visible;
  }}
  .ef-sc-head {{
    background: var(--ef-bg);
    color: var(--ef-label);
    font-weight: 700;
    font-size: var(--ef-text-xs);
    border-bottom: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md) var(--ef-radius-md) 0 0;
  }}
  html[data-ef-theme="dark"] .ef-sc-head {{
    background: {MINT_SOFT_DARK};
    color: {MINT};
    border-bottom-color: rgba(78, 107, 92, 0.45);
  }}
  .ef-sc-head .ef-sc-cell {{
    padding: var(--ef-space-1);
    text-align: right;
    white-space: nowrap;
    overflow: visible;
  }}
  .ef-sc-head .ef-sc-cell.col-left {{
    text-align: left;
  }}
  details.ef-sc-group {{
    margin: 0;
    padding: 0;
    overflow: visible;
  }}
  details.ef-sc-group > summary.ef-sc-row {{
    list-style: none;
    cursor: pointer;
    user-select: none;
  }}
  details.ef-sc-group > summary.ef-sc-row::-webkit-details-marker {{
    display: none;
  }}
  details.ef-sc-group > summary.ef-sc-row::marker {{
    content: "";
    display: none;
  }}
  details.ef-sc-group > summary.ef-sc-row:focus {{
    outline: none;
  }}
  details.ef-sc-group > summary.ef-sc-row:focus-visible {{
    outline: 2px solid var(--ef-accent);
    outline-offset: -2px;
  }}
  html[data-ef-theme="dark"] details.ef-sc-group > summary.ef-sc-row:focus-visible {{
    outline-color: var(--ef-mint);
  }}
  .ef-sc-row .ef-sc-cell {{
    padding: var(--ef-space-1);
    text-align: right;
    vertical-align: middle;
    color: var(--ef-text);
    overflow: visible;
  }}
  .ef-sc-row .ef-sc-cell.col-left {{
    text-align: left;
    font-weight: 600;
    white-space: nowrap;
    display: flex;
    align-items: center;
    gap: 4px;
  }}
  .ef-sc-row.is-group {{
    background: {BG};
    color: {TEXT};
    font-weight: 700;
    border-bottom: 1px solid var(--ef-border);
    transition: background-color 0.14s ease;
  }}
  .ef-sc-row.is-group .ef-sc-cell.col-left {{
    color: {FOREST};
    font-weight: 700;
  }}
  .ef-sc-row.is-group:hover {{
    background: rgba(45, 106, 79, 0.06);
  }}
  html[data-ef-theme="dark"] .ef-sc-row.is-group {{
    background: {CARD_DARK};
    color: {TEXT_DARK};
    font-weight: 700;
    border-bottom-color: rgba(78, 107, 92, 0.30);
  }}
  html[data-ef-theme="dark"] .ef-sc-row.is-group .ef-sc-cell.col-left {{
    color: {TEXT_DARK};
  }}
  html[data-ef-theme="dark"] .ef-sc-row.is-group:hover {{
    background: rgba(93, 220, 163, 0.08);
  }}
  .ef-sc-caret {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 16px;
    font-size: var(--ef-text-xs);
    color: var(--ef-muted);
    transition: transform 0.16s ease, color 0.16s ease;
    flex-shrink: 0;
  }}
  details.ef-sc-group[open] > summary.ef-sc-row .ef-sc-caret {{
    transform: rotate(90deg);
    color: {FOREST};
  }}
  html[data-ef-theme="dark"] details.ef-sc-group[open] > summary.ef-sc-row .ef-sc-caret {{
    color: {MINT};
  }}
  .ef-sc-body {{
    overflow: visible;
  }}
  .ef-sc-row.is-sub {{
    background: var(--ef-card);
    border-bottom: 1px solid var(--ef-border);
    transition: background-color 0.14s ease;
  }}
  .ef-sc-row.is-sub .ef-sc-cell.col-left {{
    padding-left: var(--ef-space-3);
    font-weight: 600;
  }}
  .ef-sc-row.is-sub:hover {{
    background: rgba(45, 106, 79, 0.04);
  }}
  html[data-ef-theme="dark"] .ef-sc-row.is-sub {{
    border-bottom-color: rgba(78, 107, 92, 0.30);
  }}
  html[data-ef-theme="dark"] .ef-sc-row.is-sub:nth-child(odd) {{
    background: {SIDEBAR_BG_DARK};
  }}
  html[data-ef-theme="dark"] .ef-sc-row.is-sub:nth-child(even) {{
    background: {MINT_SOFT_DARK};
  }}
  html[data-ef-theme="dark"] .ef-sc-row.is-sub:hover {{
    background: rgba(93, 220, 163, 0.08);
  }}
  details.ef-sc-group:last-of-type:not([open]) > summary.ef-sc-row,
  details.ef-sc-group:last-of-type .ef-sc-body > .ef-sc-row.is-sub:last-child {{
    border-bottom: none;
  }}
  .ef-fc-cal3m-card {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    box-shadow: 0 6px 18px rgba(26, 51, 46, 0.05);
    padding: var(--ef-space-2);
    display: flex;
    flex-direction: column;
    gap: var(--ef-space-1);
    height: 100%;
    overflow: visible;
  }}
  html[data-ef-theme="dark"] .ef-fc-cal3m-card {{
    box-shadow: 0 0 0 1px rgba(93, 220, 163, 0.18), 0 8px 20px rgba(0, 0, 0, 0.35);
  }}
  .ef-fc-cal3m-top {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--ef-space-1);
    font-size: var(--ef-text-xs);
    font-weight: 700;
    color: var(--ef-muted);
  }}
  .ef-fc-cal3m-val {{
    font-size: var(--ef-text-lg);
    font-weight: 700;
    color: var(--ef-label);
    line-height: 1.25;
    font-variant-numeric: tabular-nums;
  }}
  .ef-fc-cal3m-meta {{
    display: flex;
    flex-wrap: wrap;
    gap: var(--ef-space-0) var(--ef-space-1);
    font-size: var(--ef-text-xs);
    color: var(--ef-muted);
    font-variant-numeric: tabular-nums;
  }}
  .ef-fc-cal3m-meta strong {{
    color: var(--ef-text);
    font-weight: 600;
  }}
  .ef-fc-cal3m-diff {{
    display: inline-block;
    padding: var(--ef-space-0) var(--ef-space-1);
    border-radius: var(--ef-radius-pill);
    font-size: var(--ef-text-xs);
    font-weight: 700;
    background: var(--ef-mint-soft);
    color: {FOREST};
    border: 1px solid var(--ef-border);
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }}
  html[data-ef-theme="dark"] .ef-fc-cal3m-diff {{
    background: rgba(93, 220, 163, 0.16);
    color: {MINT};
  }}
  .ef-fc-cal3m-diff.is-alert {{
    background: rgba(240, 180, 41, 0.16);
    border-color: {DELTA_NEG_DARK};
    color: var(--ef-text);
  }}
  html[data-ef-theme="dark"] .ef-fc-cal3m-diff.is-alert {{
    background: rgba(240, 180, 41, 0.2);
    border-color: {DELTA_NEG_DARK};
    color: {DELTA_NEG_DARK};
  }}

  /* Plotly: labels da série seguem o tema visível (não o JSON cacheado) */
  html:not([data-ef-theme="dark"]) .js-plotly-plot .scatterlayer .textpoint text,
  html:not([data-ef-theme="dark"]) .js-plotly-plot .scatterlayer text {{
    fill: {CHART_LABEL_LIGHT} !important;
    color: {CHART_LABEL_LIGHT} !important;
  }}
  html[data-ef-theme="dark"] .js-plotly-plot .scatterlayer .textpoint text,
  html[data-ef-theme="dark"] .js-plotly-plot .scatterlayer text {{
    fill: {CHART_LABEL_DARK} !important;
    color: {CHART_LABEL_DARK} !important;
  }}

  /* Dataframes / matrizes — não herdar texto claro sobre fundo pastel do Styler */
  [data-testid="stDataFrame"] {{
    border-radius: var(--ef-radius-md);
    overflow: hidden;
  }}
  [data-testid="stDataFrame"] [role="gridcell"],
  [data-testid="stDataFrame"] td,
  [data-testid="stDataFrame"] th {{
    color: inherit;
  }}
  section.main div[data-testid="stMetric"] {{
    background: var(--ef-card);
    border: 1px solid var(--ef-border);
    border-radius: var(--ef-radius-md);
    padding: var(--ef-space-2);
    box-shadow: 0 6px 18px rgba(26, 51, 46, 0.05);
  }}
  [data-testid="stMetricDelta"]:empty,
  [data-testid="stMetricDelta"] svg {{
    display: none !important;
  }}
  div[data-testid="stMetricDelta"]:has(> div:empty) {{
    display: none !important;
  }}

  .stButton > button[kind="primary"],
  .stButton > button[data-testid="baseButton-primary"] {{
    background: {ACCENT} !important;
    border-color: {ACCENT} !important;
    color: #fff !important;
    border-radius: var(--ef-radius-sm) !important;
  }}

  /* Header transparente; NÃO esconder stToolbar — nele fica stExpandSidebarButton */
  header[data-testid="stHeader"] {{
    background: transparent !important;
  }}
  div[data-testid="stDecoration"],
  div[data-testid="stStatusWidget"],
  div[data-testid="stAppDeployButton"],
  div[data-testid="stToolbar"] [data-testid="stToolbarActions"] {{
    display: none !important;
  }}
  /* Botão nativo para reabrir a sidebar (Streamlit 1.58+) */
  [data-testid="stExpandSidebarButton"] {{
    display: flex !important;
    visibility: visible !important;
    opacity: 1 !important;
    z-index: 1000000 !important;
  }}
  [data-testid="stExpandSidebarButton"] button,
  button[data-testid="stExpandSidebarButton"] {{
    background: var(--ef-card) !important;
    border: 1px solid var(--ef-border) !important;
    border-radius: var(--ef-radius-sm) !important;
    box-shadow: 0 2px 8px rgba(45, 106, 79, 0.14) !important;
    color: var(--ef-label) !important;
    width: 40px !important;
    height: 40px !important;
  }}
  .stApp [data-testid="stMainBlockContainer"],
  .stApp .main .block-container {{
    padding-top: var(--ef-space-2) !important;
  }}

  .st-key-ef_theme_bridge,
  .st-key-ef_scroll_top {{
    height: 0 !important;
    min-height: 0 !important;
    margin: 0 !important;
    padding: 0 !important;
    overflow: hidden !important;
    position: absolute !important;
    pointer-events: none !important;
  }}

  @media (max-width: 768px) {{
    .ef-kpi .ef-kpi-value {{ font-size: var(--ef-text-md); }}
    .ef-card {{ padding: var(--ef-space-2); }}
    div[data-testid="stVerticalBlockBorderWrapper"]:has(.ef-card-mark) {{ padding: var(--ef-space-2) !important; }}
    .ef-brand-name {{ font-size: var(--ef-text-sm); }}
  }}
</style>
"""
    # Injeção única de CSS global (evita duplicidade no DOM).
    st.markdown(_css, unsafe_allow_html=True)
    # Bridge cliente -> servidor via st.components.v2 (soft rerun sem reload nem aviso de depreciação).
    _rendered = _theme_type()
    bridge = _get_theme_bridge()
    if callable(bridge):
        try:
            res = bridge(
                key=THEME_BRIDGE_KEY,
                data={"rendered": _rendered},
                height=0,
                on_theme_change=_sync_theme_from_bridge,
            )
            synced = _normalizar_tema(res)
            if synced is not None:
                st.session_state[THEME_STATE_KEY] = synced
        except Exception:
            pass


def _fig_is_horizontal(fig) -> bool:
    try:
        for tr in fig.data:
            if getattr(tr, "orientation", None) == "h":
                return True
    except Exception:
        pass
    return False


def _trace_has_text(tr) -> bool:
    text = getattr(tr, "text", None)
    if text is None:
        return False
    try:
        if hasattr(text, "__len__") and not isinstance(text, (str, bytes)):
            return len(text) > 0
    except Exception:
        pass
    return bool(text)


def _aplicar_hover_plotly(fig, theme: str | None = None) -> None:
    """Hover unificado + tooltips limpos (prioriza text/fmt_br; evita SI tipo 1.44M)."""
    dark = (theme == "dark") if theme in ("light", "dark") else (_theme_type() == "dark")
    horizontal = _fig_is_horizontal(fig)
    hovermode = "y unified" if horizontal else "x unified"

    fig.update_layout(
        hovermode=hovermode,
        hoverdistance=100,
        spikedistance=100,
        hoverlabel=dict(
            bgcolor=CARD_DARK if dark else CARD,
            bordercolor=BORDER_DARK if dark else BORDER,
            font=dict(
                color=TEXT_DARK if dark else TEXT,
                family="Segoe UI, Helvetica Neue, Arial, sans-serif",
                size=12,
            ),
            align="left",
        ),
    )

    spike = dict(
        showspikes=True,
        spikemode="across",
        spikesnap="cursor",
        spikethickness=1,
        spikecolor=BORDER_DARK if dark else BORDER,
        spikedash="dot",
    )
    if horizontal:
        fig.update_yaxes(**spike)
        fig.update_xaxes(showspikes=False)
    else:
        fig.update_xaxes(**spike)
        fig.update_yaxes(showspikes=False)

    for tr in fig.data:
        tr_type = getattr(tr, "type", "") or ""
        is_h = getattr(tr, "orientation", None) == "h"
        has_text = _trace_has_text(tr)
        name = getattr(tr, "name", None) or ""

        if is_h:
            if has_text:
                tmpl = (
                    f"<b>%{{y}}</b><br>{name}: %{{text}}<extra></extra>"
                    if name
                    else "<b>%{y}</b><br>%{text}<extra></extra>"
                )
            else:
                tmpl = (
                    f"<b>%{{y}}</b><br>{name}: %{{x:,.2f}}<extra></extra>"
                    if name
                    else "<b>%{y}</b><br>%{x:,.2f}<extra></extra>"
                )
        else:
            if has_text:
                # No modo x unified o cabeçalho já traz o X; só série + valor formatado.
                tmpl = f"{name}: %{{text}}<extra></extra>" if name else "%{text}<extra></extra>"
            else:
                tmpl = (
                    f"{name}: %{{y:,.2f}}<extra></extra>"
                    if name
                    else "%{y:,.2f}<extra></extra>"
                )

        try:
            tr.update(hovertemplate=tmpl)
        except Exception:
            pass

        if tr_type in ("scatter", "scattergl"):
            try:
                mk = getattr(tr, "marker", None)
                size = getattr(mk, "size", None) if mk is not None else None
                if size is None or (isinstance(size, (int, float)) and size < 8):
                    tr.update(marker=dict(size=8))
            except Exception:
                pass


def aplicar_tema_plotly(fig) -> None:
    """Tema Plotly Stenix: verdes monocrômicos, barras arredondadas, hover limpo."""
    if fig is None:
        return
    dark = _theme_type() == "dark"
    # Fundo transparente: acompanha o card (evita gráfico preto no Light quando type atrasa).
    paper = "rgba(0,0,0,0)"
    text = TEXT_DARK if dark else TEXT
    grid = "rgba(78, 107, 92, 0.30)" if dark else BORDER
    border = BORDER_DARK if dark else BORDER
    # Light: sempre a escala verde clássica (não herdar paleta azul do Streamlit).
    linha, fill = _cor_linha_tema()
    colorway = (
        [MINT, ACCENT, FOREST, MINT_BRIGHT, MINT_SOFT_DARK]
        if dark
        else [FOREST, ACCENT, MINT, MINT_BRIGHT, MINT_SOFT]
    )
    _layout_kw = dict(
        paper_bgcolor=paper,
        plot_bgcolor=paper,
        font=dict(color=text, family="Segoe UI, Helvetica Neue, Arial, sans-serif", size=12),
        legend=dict(
            bgcolor="rgba(255,255,255,0)",
            orientation="h",
            yanchor="top",
            y=-0.18,
            x=0,
            xanchor="left",
        ),
        margin=dict(t=56, b=88, l=40, r=24),
        colorway=colorway,
    )
    # Só posiciona título se já houver texto — senão Plotly/JS mostra "undefined".
    _title_obj = getattr(getattr(fig, "layout", None), "title", None)
    _title_txt = getattr(_title_obj, "text", None) if _title_obj is not None else None
    if _title_txt:
        titulo = _titulo_delta_dark(_title_txt) if dark else _title_txt
        _layout_kw["title"] = dict(text=titulo, y=0.98, yanchor="top")
    fig.update_layout(**_layout_kw)
    # Grid leve só no Y (visual Stenix)
    fig.update_xaxes(gridcolor=grid, zerolinecolor=border, showgrid=False)
    fig.update_yaxes(
        gridcolor=grid,
        zerolinecolor=border,
        showgrid=True,
        griddash="solid",
        gridwidth=1 if dark else 1,
    )
    fig.update_traces(
        marker_line_width=0,
        textfont=dict(
            color=CHART_LABEL_DARK if dark else CHART_LABEL_LIGHT,
            size=13 if dark else 11,
        ),
        selector=dict(type="scatter"),
    )
    label_color = CHART_LABEL_DARK if dark else CHART_LABEL_LIGHT
    label_size = 13 if dark else 11
    line_color = CHART_LINE_DARK if dark else CHART_LINE
    # colorway no layout NÃO recolore traces já criados (Plotly fica no azul padrão).
    for tr in fig.data:
        if (getattr(tr, "type", "") or "") not in ("scatter", "scattergl"):
            continue
        line = getattr(tr, "line", None)
        line_c = getattr(line, "color", None) if line is not None else None
        mk = getattr(tr, "marker", None)
        mk_c = getattr(mk, "color", None) if mk is not None else None
        fillmode = (getattr(tr, "fill", None) or "").lower()
        if _eh_azul_plotly_padrao(line_c) or _eh_azul_plotly_padrao(mk_c):
            try:
                tr.update(**_kwargs_area_scatter(linha, fill, dark))
            except Exception:
                try:
                    tr.update(
                        line=dict(color=linha, width=2.5),
                        marker=dict(size=8, color=linha, line=dict(width=0)),
                        fill="tozeroy",
                        fillcolor=fill,
                    )
                except Exception:
                    pass
        if fillmode in ("tozeroy", "tonexty", "tozerox"):
            try:
                tr.update(
                    line=dict(color=line_color, width=3 if dark else 2.5),
                    marker=dict(size=9 if dark else 8, color=line_color, line=dict(width=0)),
                    textfont=dict(color=label_color, size=label_size),
                )
            except Exception:
                pass
    try:
        fig.update_traces(marker_cornerradius=8, selector=dict(type="bar"))
    except Exception:
        pass
    _aplicar_hover_plotly(fig, theme="dark" if dark else "light")
