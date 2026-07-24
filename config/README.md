# Configuração de regras de negócio (local × público)

| Arquivo | Versionado? | Uso |
|---------|-------------|-----|
| `business_rules.example.json` | Sim (GitHub) | Defaults públicos / CI / clone limpo |
| `business_rules.local.json` | **Não** (`.gitignore`) | Suas listas reais Ax / sementes no dia a dia |

## Setup no seu PC (uso diário)

Se ainda não existir o arquivo local:

```bash
copy config\business_rules.example.json config\business_rules.local.json
```

Em seguida edite `business_rules.local.json` com as chaves reais da operação.
Neste repositório de trabalho o local já foi gerado a partir das listas em uso.

O `src/plano_contas.py` carrega **sempre** o `.local.json` se existir; senão usa o `.example.json`.
Assim `python main.py` e o dashboard continuam iguais no seu ambiente.
