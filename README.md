# Automação de Fechamento Financeiro — Farmácia Eficácia

Pipeline ETL local para fechamento financeiro, com dashboard executivo Streamlit.

## Arquitetura

```
data/raw/                 → FCERTA (.TXT) e Conta Azul (.xls/.xlsx)
main.py                   → Orquestrador ETL
src/extrator.py           → Extract (FCERTA + Conta Azul FP&A)
src/processador.py        → Transform competência / agregação DRE caixa
src/conciliador_caixa.py  → Motor FP&A (auditorias + faturamento vs recebimento)
src/plano_contas.py       → De-para analítico Conta Azul
src/parsers_ajustes.py    → Parsers dos uploads Ax
src/database.py           → Load (SQLite)
dashboard.py              → BI + aba Conciliação Caixa (FP&A)
monitor.py                → Watcher automático da pasta raw/
```

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -r requirements.txt
copy .env.example .env        # Preencher credenciais SMTP
```

### Variáveis de ambiente (`.env`)

| Variável | Descrição |
|----------|-----------|
| `EMAIL_REMETENTE` | E-mail remetente Gmail |
| `EMAIL_SENHA` | Senha de app Gmail |
| `EMAIL_DESTINO_FIXO` | Destinatário dos relatórios |
| `TAXA_IMPOSTO_VENDA` | Taxa para margem bruta (padrão: `0.1753`) |
| `ANO_REFERENCIA` | Ano opcional para períodos FCERTA |

> **Segurança:** Nunca commite o arquivo `.env`. Se credenciais foram expostas, rotacione a senha de app imediatamente.

## Uso

```bash
# Pipeline completo + dashboard
python main.py

# Apenas ETL (sem abrir Streamlit)
python main.py --no-dashboard

# Somente FCERTA ou Conta Azul
python main.py --fcerta-only --no-dashboard
python main.py --conta-azul-only --no-dashboard

# Ano de referência explícito
python main.py --ano 2026 --no-dashboard

# Verificar integridade do banco SQLite
python main.py --check-db

# Dashboard isolado
streamlit run dashboard.py

# Monitor automático (dispara ETL ao detectar novos arquivos)
python monitor.py
```

## Estrutura de dados

- **FCERTA:** Trios `Movimento DD.MM.TXT`, `CMV DD.MM.TXT`, `CMV ANA DD.MM.TXT`
- **Conta Azul:** Planilhas `.xls`/`.xlsx` na pasta `data/raw/` (colunas L=Valor, Y=Categoria, AA=Centro de Custo; data de pagamento/recebimento)
- **Banco:** `data/processed/base_fechamentos.db`
  - `resultados_consolidados` — regime de competência
  - `fluxo_caixa_consolidado` — DRE macro de caixa
  - `caixa_lancamentos` / `caixa_auditorias` / `caixa_conciliacao_faturamento` — conciliação FP&A

## Conciliação de Regime de Caixa (FP&A)

Na aba **Conciliação Caixa (FP&A)** do dashboard:

1. Coloque o extrato Conta Azul em `data/raw/`.
2. Informe Mês/Ano, Saldo Inicial a Receber, Valor NF (PF+PT) e Saldo Final Real.
3. Uploads opcionais: Ax Estornos, Salários e Planilha de Saldos.
4. Clique em **Executar Conciliação**.

**Ax Tech / Ax Mkt / Ax 3os** não exigem mais upload: são classificados automaticamente pela descrição do lançamento no extrato Conta Azul (prioridade TECH → MKT → 3OS). O painel **Despesas Ax (auto)** exibe totais e tabelas por grupo; o Excel de auditoria inclui as abas `Ax_Tech`, `Ax_Mkt` e `Ax_3os` quando houver linhas.

Regras automáticas: transferências (=0), imobilizado (>R$ 1.200), BPV 41497, estornos (=0), variações (**>30% e >R$ 2.000**) e Passos A–C de faturamento vs recebimento.

### Bloco 4 — Variação, Risco e Recorrências

Na mesma aba FP&A, após a conciliação:

- **Omissões recorrentes:** lista semente (Tangerino, Conta Azul, AWS, prefixos `PJ ` / `PROVISÃO`, etc.) + detecção dinâmica (apareceu em ≥2 dos últimos 3 meses e falta no mês atual).
- **Flutuações:** fornecedor com `|Δ%| > 30%` **e** `|ΔR$| > R$ 2.000` vs mês anterior.
- **Alto risco:** transações individuais com `|valor| ≥ R$ 7.500`.
- **Matriz temporal:** pivot Fornecedor × Meses + coluna/linha `Saldo`, com destaque visual de omissões e flutuações.

Módulo: `src/analise_risco_caixa.py`. Requer coluna `descricao` nos lançamentos (schema v3).

## Testes

```bash
pytest tests/ -v
```

## Logs

Logs rotativos em `logs/automacao.log` (5 MB × 3 backups).

## Módulo legado

`src/notificador.py` (Outlook COM) está deprecado. Use o envio SMTP integrado ao dashboard.
