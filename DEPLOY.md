# Deploy — Automação de Fechamento Financeiro (Streamlit)

Documento para o time de infraestrutura / integrações preparar o ambiente em nuvem.

## O que é

Aplicação **Python** para fechamento financeiro (ETL + dashboard executivo).

| **Streamlit** (app web) |
| **SQLite** local no projeto |
| Pipeline que lê TXT/XLS e serve UI na URL |

**Repositório:** https://github.com/matheusalmedeiros/automacao_fechamento

## Componentes

| Componente | Comando | Quem usa |
|------------|---------|----------|
| **Dashboard** (URL pública HTTPS) | `streamlit run dashboard.py` | Diretoria / Sávio |
| **Pipeline ETL** | `python main.py --no-dashboard` | Matheus (atualiza a base) |
| **Monitor** (opcional) | `python monitor.py` | Dispara ETL ao detectar arquivos em `data/raw/` |

## Requisitos do servidor

- **Python 3.11+** (3.12 ok)
- Conta/usuário **isolado** (SSH) para o Matheus — venv próprio
- Pasta persistente do projeto: código + `data/` + `logs/` + `.env`
- **Reverse proxy HTTPS** (Nginx/Caddy/etc.) → Streamlit em `127.0.0.1:8501`
- Domínio sugerido: `bi.farmaciaeficacia.com.br` (ou padrão da empresa)
- **Auth** (login/senha) na frente do app — Streamlit ou proxy
- Porta pública: só **443** (HTTPS); **não** expor 8501 na internet

## Dependências (`requirements.txt`)

Runtime (produção):

```text
pandas>=2.0,<3
numpy>=1.24
openpyxl>=3.1
xlrd>=2.0
streamlit>=1.32
plotly>=5.18
python-dotenv>=1.0
python-dateutil>=2.8
holidays>=0.40
watchdog>=4.0
scipy>=1.11
Pillow>=10.0
```

Instalação:

```bash
pip install -r requirements.txt
```

(`pytest` está no arquivo completo do repo só para CI/dev — não é necessário no servidor da diretoria.)

## Instalação (resumo)

```bash
git clone https://github.com/matheusalmedeiros/automacao_fechamento.git
cd automacao_fechamento

python3.11 -m venv .venv
source .venv/bin/activate          # Linux
# .venv\Scripts\activate           # Windows Server

pip install -r requirements.txt

cp .env.example .env
# Preencher EMAIL_* / APP_BRAND_* / TAXA_IMPOSTO_VENDA (Matheus)

cp config/business_rules.example.json config/business_rules.local.json
# Matheus envia o business_rules.local.json operacional à parte (não vai no Git)

mkdir -p data/raw data/processed logs
```

## Subir o dashboard (produção)

```bash
source .venv/bin/activate
streamlit run dashboard.py \
  --server.address 127.0.0.1 \
  --server.port 8501 \
  --server.headless true \
  --server.runOnSave false \
  --server.fileWatcherType none \
  --browser.gatherUsageStats false
```

- Preferir `127.0.0.1` se o proxy estiver no mesmo host (mais seguro).
- Usar `0.0.0.0` só se o proxy/balanceador precisar alcançar outra interface.
- **Em produção**, mantenha `runOnSave = false` e `fileWatcherType = "none"` (no `.streamlit/config.toml` do servidor ou via flags acima) para evitar polling contínuo de disco e CPU ociosa.
- Manter o processo com **systemd** (ou equivalente).

Proxy HTTPS (443) → `http://127.0.0.1:8501`.

### Exemplo mínimo Nginx (com blindagem anti-tradução primária)

```nginx
server {
    listen 443 ssl;
    server_name bi.farmaciaeficacia.com.br;

    # ssl_certificate / ...;
    # ssl_certificate_key / ...;

    add_header Content-Language "pt-BR" always;

    location / {
        proxy_pass http://127.0.0.1:8501;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Accept-Encoding "";
        proxy_read_timeout 86400;

        # Blindagem anti-tradução na camada proxy (evita patch manual em index.html do Streamlit após updates)
        sub_filter_once on;
        sub_filter '<html' '<html lang="pt-BR" translate="no" class="notranslate"';
        sub_filter '</head>' '<meta name="google" content="notranslate"><meta http-equiv="Content-Language" content="pt-BR"></head>';
    }
}
```
> *Nota:* a blindagem no Nginx é a camada primária recomendada; o JS em `ui/theme.py` atua apenas como reforço complementar no navegador.

## Dados / persistência (importante)

| Caminho | Conteúdo | Backup? |
|---------|----------|---------|
| `data/raw/` | Entradas FCERTA (`.TXT`) e Conta Azul (`.xls`/`.xlsx`) | Sim |
| `data/processed/base_fechamentos.db` | SQLite gerado pelo ETL | Sim |
| `logs/` | Logs rotativos | Opcional |
| `.env` | Secrets SMTP / marca | Sim (seguro) |
| `config/business_rules.local.json` | Listas Ax operacionais | Sim (não versionar no Git) |

Essas pastas/arquivos **não** devem ser apagados em restart do container/serviço.

## Variáveis de ambiente (`.env`)

| Variável | Uso |
|----------|-----|
| `EMAIL_REMETENTE` | SMTP remetente |
| `EMAIL_SENHA` | Senha de app |
| `EMAIL_DESTINO_FIXO` | Destinatário dos reports |
| `TAXA_IMPOSTO_VENDA` | Padrão `0.1753` |
| `ANO_REFERENCIA` | Opcional (FCERTA) |
| `APP_BRAND_NAME` / `APP_BRAND_SUBTITLE` / `APP_BRAND_INITIALS` | Marca no dashboard |

Template: `.env.example` no repositório.

## Fluxo operacional esperado

1. SSH coloca arquivos em `data/raw/` (ou cópia agendada).
2. Roda `python main.py --no-dashboard` (ou `monitor.py`).
3. Diretoria acessa a **URL HTTPS**, autentica e usa o dashboard.

## Contatos / papéis

| Acesso |
|--------|
| SSH/CLI, ETL, atualização de arquivos e regras |
| URL do dashboard (HTTPS + login) |
| Conta no servidor, Python/venv, domínio, HTTPS, auth |

## Checklist rápido (infra)

- [ ] Python 3.11+ + venv isolado
- [ ] `pip install -r requirements.txt`
- [ ] Pastas `data/raw`, `data/processed`, `logs` persistentes
- [ ] `.env` e `business_rules.local.json` no servidor (fora do Git)
- [ ] Streamlit em `127.0.0.1:8501` via systemd
- [ ] Domínio + HTTPS (443) + proxy
- [ ] Auth (login/senha)
- [ ] SSH liberado para o Matheus

## Atualização mensal da Contabilidade (DRE)

Quando um novo `.xlsx` mensal/anual for salvo em `C:\Dev\Financeiro\DRE` (ou retificado), atualize o BI em 2 etapas:

1. **Validação e carga local (PowerShell):**
   ```powershell
   .\.venv\Scripts\python.exe -B -m src.dre_contabil_sync --dry-run
   .\.venv\Scripts\python.exe -B -m src.dre_contabil_sync
   ```
   O Data Quality Gate bloqueia automaticamente qualquer planilha com erro acima de `R$ 0,05` (sem gravação parcial).

2. **Sincronização segura para produção via snapshot JSON (sob lock `tmp/fcerta_etl.lock`):**
   ```powershell
   # Local (exportar fora do versionamento)
   .\.venv\Scripts\python.exe -B -m src.dre_contabil_sync --export-snapshot "$env:TEMP\dre_snapshot.json"
   ```
   Envie `dre_snapshot.json` para `tmp/dre_snapshot.json` no servidor (WinSCP/SCP) e execute no servidor:
   ```bash
   cd /home/bifarmaciaeficac/app/automacao_fechamento
   /home/bifarmaciaeficac/app/venv/bin/python -B -m src.dre_contabil_sync --import-snapshot tmp/dre_snapshot.json
   rm -f tmp/dre_snapshot.json
   /home/bifarmaciaeficac/app/venv/bin/python -B main.py --check-db
   touch tmp/restart.txt dashboard.py
   ```
   Remova também o arquivo temporário local após confirmar `ok` no servidor. A importação respeita a precedência `XLSX > PDF_PRELIMINAR`: assim que `2026-09` chegar em `.xlsx`, o registro preliminar do PDF é substituído automaticamente.
