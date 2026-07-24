# Automação de Fechamento Financeiro

Pipeline ETL local + dashboard executivo (Streamlit) para fechamento financeiro:
regime de **competência** (FCERTA), **caixa** (Conta Azul) e **conciliação FP&A**
com auditorias, risco e recorrências.

[![CI](https://github.com/matheusalmedeiros/automacao_fechamento/actions/workflows/ci.yml/badge.svg)](https://github.com/matheusalmedeiros/automacao_fechamento/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

## Problema

Fechamento manual com arquivos legados (TXT posicional + planilhas), risco de
períodos incompletos, omissões de despesas recorrentes e pouca visibilidade
executiva em um só lugar.

## Solução

| Camada | O que faz |
|--------|-----------|
| **Extract** | Lê FCERTA (`.TXT`) e Conta Azul (`.xls`/`.xlsx`) em lote |
| **Transform** | De-para de filiais, calendário comercial, KPIs, DRE de caixa |
| **Load** | SQLite com upsert atômico por período + schema versionado |
| **FP&A** | Auditorias, Passos A–C, Ax auto, omissões / flutuações / alto risco |
| **UI** | Dashboard Streamlit com design system próprio (`ui/theme`, `ui/components`) |

## Arquitetura

```
data/raw/                 → entradas (FCERTA + Conta Azul)
main.py                   → orquestrador ETL (CLI)
src/extrator.py           → Extract
src/processador.py        → Transform (competência + caixa)
src/conciliador_caixa.py  → motor FP&A
src/analise_risco_caixa.py→ omissões / flutuações / alto risco
src/plano_contas.py       → de-para + carrega regras Ax
src/database.py + schema  → Load (SQLite)
dashboard.py              → BI + conciliação
monitor.py                → watcher da pasta raw/
config/                   → regras locais × example (ver abaixo)
```

**Dependência unidirecional:** `ui/` → `src/` (nunca o inverso). A lógica de
negócio é testável sem Streamlit.

## Local × GitHub (uso diário preservado)

| Artefato | No seu PC | No GitHub |
|----------|-----------|-----------|
| `.env` | Credenciais + marca reais | Só `.env.example` |
| `config/business_rules.local.json` | Listas Ax / sementes reais | **Ignorado** |
| `config/business_rules.example.json` | Fallback se não houver local | Versionado (demo/CI) |
| `data/raw/`, `*.db`, logs | Dados reais | Ignorados (só `.gitkeep`) |

O `plano_contas` **sempre prefere** o `.local.json` se existir. No seu ambiente
de trabalho esse arquivo já foi gerado com as listas atuais — `python main.py`
continua igual.

```bash
# Novo clone: copie o example e edite
copy config\business_rules.example.json config\business_rules.local.json
```

Marca no dashboard (opcional no `.env`):

```env
APP_BRAND_NAME=Sua Empresa
APP_BRAND_SUBTITLE=Painel executivo · FCERTA + Caixa
APP_BRAND_INITIALS=SE
```

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # Linux/macOS
pip install -r requirements.txt
copy .env.example .env          # preencher SMTP / marca / taxa
```

### Variáveis de ambiente

| Variável | Descrição |
|----------|-----------|
| `EMAIL_REMETENTE` | Remetente Gmail (SMTP) |
| `EMAIL_SENHA` | Senha de app Gmail |
| `EMAIL_DESTINO_FIXO` | Destinatário dos relatórios |
| `TAXA_IMPOSTO_VENDA` | Margem bruta (padrão `0.1753`) |
| `ANO_REFERENCIA` | Ano opcional FCERTA |
| `APP_BRAND_*` | Nome / subtítulo / iniciais no dashboard |

> **Segurança:** nunca commite `.env`, `.db` ou extratos reais.

## Uso (dia a dia)

```bash
# Pipeline completo + dashboard
python main.py

# Só ETL
python main.py --no-dashboard

# Só FCERTA ou Conta Azul
python main.py --fcerta-only --no-dashboard
python main.py --conta-azul-only --no-dashboard

python main.py --ano 2026 --no-dashboard
python main.py --check-db

streamlit run dashboard.py
python monitor.py
```

## Deploy / servidor (diretoria)

Para hospedar com URL pública (HTTPS + auth), o time de infra deve seguir:

**[DEPLOY.md](DEPLOY.md)** — checklist completo (Python, Streamlit, proxy, pastas, `.env`).

Resumo:

- Não é Power BI: é **Streamlit** + **SQLite**
- Dashboard: `streamlit run dashboard.py` (atrás de proxy HTTPS)
- ETL: `python main.py --no-dashboard`
- Dependências: `requirements.txt`

## Destaques técnicos

- Schema SQLite versionado (`_schema_version`) + migrations idempotentes
- Upsert atômico por período / mês (`BEGIN IMMEDIATE` + rollback)
- Motor FP&A isolado da UI (auditorias, faturamento vs recebimento)
- Classificação Ax Tech / Mkt / 3os por descrição (configurável)
- Design system (tokens + componentes) em `ui/DESIGN_SYSTEM.md`
- Testes unitários com `pytest` (CI no GitHub Actions)

## Testes

```bash
pytest tests/ -v
```

## Estrutura de dados

- **FCERTA:** trios `Movimento DD.MM.TXT`, `CMV DD.MM.TXT`, `CMV ANA DD.MM.TXT`
- **Conta Azul:** `.xls`/`.xlsx` em `data/raw/`
- **Banco:** `data/processed/base_fechamentos.db`

## Licença

MIT — veja [LICENSE](LICENSE).
