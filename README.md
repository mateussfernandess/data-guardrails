# 🛡️ data-guardrails

> Biblioteca + CLI em Python que acusa os dois problemas de dados que mais passam despercebidos em pipelines analíticos:
>
> 1. **Joins que multiplicam linhas** (fan-out): o lado "um" do join tem chave repetida e o total infla silenciosamente.
> 2. **Tabelas que pararam de carregar**: última carga atrasada (*freshness*) ou queda brusca de linhas (*volume*).

Funciona sobre **DataFrames pandas** e sobre **SQL via DuckDB** (tabelas, views ou queries), lê a suíte de checks de um **YAML**, gera relatório em **console, JSON e Markdown** e sai com **exit code ≠ 0** quando algo quebra — pronto para CI.

---

## 🤔 Por que isso importa

- Um `LEFT JOIN` contra uma "dimensão" que na verdade tem histórico (SCD2 sem filtro de vigência) faz `SUM(valor)` crescer 8%, e ninguém percebe até a reunião de fechamento.
- Uma tabela de origem para de receber carga numa sexta-feira; os dashboards continuam "funcionando", só que com dados de cinco dias atrás.
- Uma carga parcial chega com 15% das linhas; o job não falha, só fica errado.

Esses três cenários estão reproduzidos no banco sintético de demonstração deste repositório.

---

## 🏗️ Arquitetura

```mermaid
flowchart LR
    subgraph Entrada
        Y[checks.yml]
        DB[(DuckDB<br/>tabelas / views / queries)]
        DF[pandas DataFrame]
    end

    subgraph data_guardrails
        CLI[cli.py<br/>run / demo-db] --> R[runner.py<br/>carrega YAML, executa a suíte]
        R --> J[checks_join<br/>check_join]
        R --> L[checks_load<br/>check_freshness / check_volume]
        J & L --> SQL[_sql.py<br/>DataFrame, tabela ou query → relação DuckDB]
        J & L --> CR[CheckResult<br/>pass · warn · fail · error]
        CR --> REP[report.py]
    end

    Y --> CLI
    DB --> SQL
    DF --> SQL
    REP --> C[Console]
    REP --> JS[JSON]
    REP --> MD[Markdown / GitHub Step Summary]
    CR --> EX{exit code<br/>0 = ok · 1 = falha · 2 = erro de uso}
    EX --> CI[GitHub Actions / qualquer CI]
```

Todo o cálculo roda dentro do DuckDB (contagens, `GROUP BY` de chaves, `LEFT JOIN` de verificação), então os checks escalam para tabelas grandes sem trazer os dados para a memória do Python.

---

## 🔎 Os checks

### 1. `join` — cardinalidade / fan-out

| Parâmetro | Descrição |
|---|---|
| `left`, `right` | DataFrame, nome de tabela (`schema.tabela`) ou query (`select ...`) |
| `on` (ou `keys`) | coluna ou lista de colunas da chave |
| `expected` | `many_to_one` (padrão), `one_to_many`, `one_to_one`, `many_to_many` |
| `max_fan_out` | opcional: razão máxima `linhas_após_LEFT_JOIN / linhas_left` |
| `max_unmatched_ratio` | opcional: fração máxima de linhas da esquerda sem par |

Falha se o lado que deveria ser "um" tem chave repetida. O resultado informa quantas chaves se repetem, a multiplicidade máxima, **quantas linhas o LEFT JOIN geraria** e uma amostra das chaves culpadas. Chaves nulas são contadas à parte (não casam no join).

### 2. `freshness` — a carga está atrasada?

| Parâmetro | Descrição |
|---|---|
| `table`, `ts_col` | tabela/query e coluna de timestamp (ex.: `loaded_at`) |
| `max_lag` | atraso máximo aceito: `30m`, `24h`, `2d`, `1d12h` ou segundos |

Compara `MAX(ts_col)` com o relógio atual. Tabela vazia também falha. Colunas com fuso horário são convertidas para UTC.

### 3. `volume` — o número de linhas despencou?

| Parâmetro | Padrão | Descrição |
|---|---|---|
| `period` | `day` | `day` ou `hour` |
| `lookback` | `14` | quantos períodos anteriores formam o histórico |
| `z_threshold` | `3.0` | falha se o z-score do período avaliado for `< -z` |
| `min_ratio` | `0.5` | falha se o volume for menor que essa fração da média |
| `direction` | `drop` | `both` também acusa picos |

Avalia o **último período fechado** (ontem, para `day`). Períodos sem nenhuma linha entram como **zero**, então uma tabela que parou de carregar também dispara este check.

Todo check aceita `name` e `severity: error | warn` (`warn` não derruba o exit code, a não ser com `--fail-on-warn`). Valores fora dessas listas (ex.: `severity: warning`, `direction: up`) viram resultado `ERROR` com a mensagem do problema, em vez de serem tratados em silêncio como `error`/`drop`.

---

## 🚀 Como rodar (passo a passo)

> Pré-requisitos: Python 3.10+ e git.

```bash
# 1. Clonar
git clone https://github.com/mateussfernandess/data-guardrails.git
cd data-guardrails

# 2. Criar e ativar o ambiente virtual
python -m venv .venv
# Windows (PowerShell):  .venv\Scripts\Activate.ps1
# Linux/macOS:           source .venv/bin/activate

# 3. Instalar o pacote (modo editável) + pytest
pip install -e ".[dev]"

# 4. Rodar os testes
pytest -q

# 5. Gerar o banco DuckDB sintético (cenários bons e quebrados)
data-guardrails demo-db -o examples/demo.duckdb

# 6. Rodar a suíte saudável (exit code 0)
data-guardrails run examples/checks_ok.yml

# 7. Rodar a suíte quebrada, salvando relatórios (exit code 1)
data-guardrails run examples/checks_broken.yml --json reports/broken.json --md reports/broken.md
```

Saída do passo 7:

```text
[FAIL] pedidos x historico de clientes: lado direito deveria ser único, mas 40 chave(s) se repetem (até 2 linhas por chave). LEFT JOIN geraria 32,854 linhas a partir de 30,468 (1.078x).
[FAIL] pedidos x itens (assumido 1:1): lado direito deveria ser único, mas 22,879 chave(s) se repetem (até 4 linhas por chave). LEFT JOIN geraria 76,251 linhas a partir de 30,468 (2.503x).
[FAIL] pagamentos atualizados: última carga em 2026-06-25 00:57, atraso 5 days, 8:02:10 (acima do limite 1 day, 0:00:00)
[WARN] volume diário de pagamentos: 0 linhas em 2026-06-29 00:00 vs média 709 — volume 0% da média (mínimo 50%)
[FAIL] volume diário de eventos (carga parcial): 770 linhas em 2026-06-29 00:00 vs média 4,982 — z-score -27.26 < -3; volume 15% da média (mínimo 50%)

5 checks: 0 pass, 1 warn, 4 fail, 0 error
```

| Exit code | Significado |
|---|---|
| `0` | todos os checks passaram (ou só `warn`) |
| `1` | algum check `fail`/`error` (ou `warn` com `--fail-on-warn`) |
| `2` | erro de uso (config inexistente/inválida) |

### Exemplo de suíte YAML

```yaml
database: warehouse.duckdb      # relativo ao arquivo YAML
# now: "2026-06-30T09:00:00"    # opcional: fixa o relógio (demos/testes)

checks:
  - name: pedidos x clientes
    type: join
    left: orders
    right: customers
    on: customer_id
    expected: many_to_one
    max_unmatched_ratio: 0.0

  - name: pedidos atualizados
    type: freshness
    table: orders
    ts_col: loaded_at
    max_lag: 2h

  - name: volume diário de eventos
    type: volume
    table: "select event_ts from web_events where event_type <> 'bot'"
    ts_col: event_ts
    lookback: 14
    z_threshold: 3
    min_ratio: 0.5
    severity: warn
```

> Dica: como o DuckDB lê Parquet/CSV diretamente, `table` pode ser `select * from read_parquet('dados/*.parquet')`.

### Uso como biblioteca (pandas)

```python
import pandas as pd
from data_guardrails import check_join, check_freshness, check_volume

orders = pd.DataFrame({"order_id": [1, 2, 3], "customer_id": [10, 10, 20]})
customers = pd.DataFrame({"customer_id": [10, 10, 20]})   # ops, cliente 10 duplicado

r = check_join(orders, customers, on="customer_id", expected="many_to_one")
print(r.status)                              # Status.FAIL
print(r.details["rows_after_left_join"])     # 5 (eram 3)
print(r.details["right"]["examples"])        # [{'customer_id': 10, 'rows': 2}]

# com os seus próprios DataFrames:
check_freshness(orders_df, "loaded_at", max_lag="6h")
check_volume(events_df, "event_ts", period="day", lookback=14, z_threshold=3)
```

Também aceita uma conexão DuckDB: `check_join("orders", "customers", on="customer_id", con=duckdb.connect("warehouse.duckdb"))`.

---

## ⚙️ CI com GitHub Actions

- [`ci/github-actions-ci.yml`](ci/github-actions-ci.yml): workflow de CI deste repositório — para ativar, copie para `.github/workflows/ci.yml` (`mkdir -p .github/workflows && cp ci/github-actions-ci.yml .github/workflows/ci.yml`). Ele roda os testes (Python 3.11 e 3.13), gera o banco sintético, exige que a suíte saudável passe e que a quebrada **falhe com exit 1**, publica o relatório Markdown no *Step Summary* e o JSON como artefato.
- [`examples/github-action-usage.yml`](examples/github-action-usage.yml): modelo para usar o data-guardrails como etapa agendada no pipeline de outro projeto.

---

## 🧪 Dados de demonstração

`data-guardrails demo-db` gera um banco **100% sintético** (numpy, seed fixa, relógio de referência `2026-06-30 09:00`):

| Tabela | Cenário |
|---|---|
| `customers` | dimensão com chave única ✅ |
| `customers_history` | mesma dimensão com 40 clientes versionados (SCD2) ❌ fan-out |
| `orders` | ~30 mil pedidos em 31 dias, carga contínua ✅ |
| `order_items` | 1 a 4 itens por pedido (1:N legítimo; vira ❌ se assumido 1:1) |
| `payments` | parou de carregar há 5 dias ❌ freshness/volume |
| `web_events` | ~5 mil eventos/dia, estável ✅ |
| `web_events_partial` | ontem só chegaram ~15% das linhas ❌ volume |

---

## 📁 Estrutura de pastas

```text
data-guardrails/
├── ci/github-actions-ci.yml       # workflow de CI (copiar p/ .github/workflows/)
├── examples/
│   ├── checks_ok.yml              # suíte que deve passar
│   ├── checks_broken.yml          # suíte que deve falhar
│   └── github-action-usage.yml    # modelo de workflow para outros projetos
├── src/data_guardrails/
│   ├── __init__.py                # API pública
│   ├── _sql.py                    # DataFrame/tabela/query → relação DuckDB
│   ├── checks_join.py             # check_join (fan-out / cardinalidade)
│   ├── checks_load.py             # check_freshness, check_volume, evaluate_volume
│   ├── result.py                  # CheckResult + Status
│   ├── runner.py                  # carrega YAML e executa a suíte
│   ├── report.py                  # console, JSON, Markdown
│   ├── demo.py                    # gerador do banco sintético
│   └── cli.py                     # data-guardrails run | demo-db
├── tests/                         # pytest (31 testes)
├── pyproject.toml
├── LICENSE
└── README.md
```

---

## 🗺️ Próximos passos

- [ ] Checks extras: unicidade de chave primária, taxa de nulos, *referential integrity* entre tabelas.
- [ ] Sazonalidade no volume (comparar com o mesmo dia da semana / mediana + MAD, mais robusta a outliers).
- [ ] Conectores além do DuckDB (Postgres, BigQuery, Snowflake) via SQLAlchemy ou extensões do DuckDB.
- [ ] Histórico de execuções persistido para acompanhar tendência dos checks.
- [ ] Integração com dbt (`manifest.json`) para gerar checks de join automaticamente a partir dos modelos.
- [ ] Publicação no PyPI e uma GitHub Action reutilizável (`uses: .../data-guardrails@v1`).

---

## 📄 Licença

[MIT](LICENSE) © 2026 Mateus Fernandes
