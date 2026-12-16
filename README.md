# odisseu-api

API de tarefas de automação jurídica (dados fictícios) — projeto de portfólio em evolução.

- **M1:** FastAPI + PostgreSQL (SQLAlchemy) + Pydantic + pytest. CRUD de tarefas com validação, filtro por status, paginação e health check.
- **M2:** fila Redis com idempotência, retry com backoff exponencial + jitter e DLQ.
- **M3:** worker consumindo a fila e atualizando o status no banco, Docker Compose (api + worker + PostgreSQL + Redis) e GitHub Actions rodando os testes.
- **M3.1 (segurança):** API key (`X-API-Key`), rate limit por IP, headers de segurança, validação por allowlist e Bandit + pip-audit no CI. Detalhes e limites em [SEGURANCA.md](SEGURANCA.md).
- **Respostas padronizadas:** envelope jurídico único para sucesso e erro, com `requisicao_id`, timestamp UTC e header `X-Request-Id` em todas as rotas da API.

## Como funciona

```
cliente --POST /tarefas (Idempotency-Key)--> API (FastAPI)
                                                | grava tarefa (pendente)
                                                v
                                           PostgreSQL
                                                ^
API --enfileira id da tarefa--> Redis --> worker (python -m app.worker)
                                             pendente -> executando -> concluida
                                             (falha: retry com backoff; apos 3 tentativas, DLQ e status falhou)
```

Chave de idempotência repetida devolve a tarefa original (HTTP 200), sem duplicar registro nem fila. Sem chave, a API gera uma e a tarefa entra na fila do mesmo jeito.

## Formato das respostas

Todas as respostas JSON das rotas da API (`/health` e `/tarefas`) usam o mesmo envelope. O header `X-Request-Id` repete o `meta.requisicao_id`, para correlacionar a resposta com os logs do servidor.

Sucesso — `dados` é um objeto, exceto em `GET /tarefas`, onde é uma lista:

```json
{
  "sucesso": true,
  "dados": {
    "id": 1,
    "titulo": "Capturar andamentos",
    "tipo": "captura",
    "status": "pendente",
    "criada_em": "2026-12-16T12:35:38Z"
  },
  "meta": {
    "requisicao_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
    "timestamp": "2026-12-16T12:35:38Z"
  }
}
```

Erro — `detalhes` só é preenchido em erro de validação, com campo, mensagem e tipo; o valor recusado não é ecoado:

```json
{
  "sucesso": false,
  "erro": {
    "codigo": "VALIDACAO",
    "mensagem": "Dados de entrada inválidos",
    "detalhes": [
      {
        "campo": "body.tipo",
        "mensagem": "Input should be 'captura', 'upload' or 'relatorio'",
        "tipo": "enum"
      }
    ]
  },
  "meta": {
    "requisicao_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
    "timestamp": "2026-12-16T12:35:38Z"
  }
}
```

| HTTP | `erro.codigo` |
|------|---------------|
| 401 | `NAO_AUTORIZADO` |
| 403 | `ACESSO_NEGADO` |
| 404 | `NAO_ENCONTRADO` |
| 405 | `METODO_NAO_PERMITIDO` |
| 422 | `VALIDACAO` |
| 429 | `LIMITE_EXCEDIDO` |
| 500 | `ERRO_INTERNO` |
| 503 | `SERVICO_INDISPONIVEL` |

Erro interno (500) sempre devolve mensagem genérica, sem stack trace nem detalhe da exceção.

## Rodar com Docker Compose (M3)

```bash
export API_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose up --build
# API em http://localhost:8000/docs (/health é público; /tarefas exige a chave)
curl -X POST http://localhost:8000/tarefas \
  -H 'Content-Type: application/json' \
  -H "X-API-Key: $API_KEY" \
  -H 'Idempotency-Key: exemplo-1' \
  -d '{"titulo": "Capturar andamentos", "tipo": "captura"}'
# repetir o mesmo curl: devolve a mesma tarefa, sem duplicar
curl -H "X-API-Key: $API_KEY" http://localhost:8000/tarefas/1   # status vira "concluida" pelo worker
# sem a chave: HTTP 401
```

A senha do PostgreSQL no Compose é só para desenvolvimento local; defina `POSTGRES_PASSWORD` no ambiente antes de subir fora da sua máquina.

## Rodar sem Docker

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
DATABASE_URL=postgresql+psycopg2://usuario:senha@localhost:5432/odisseu \
REDIS_URL=redis://localhost:6379/0 \
  .venv/bin/uvicorn app.main:app --reload
# em outro terminal, o worker:
DATABASE_URL=... REDIS_URL=... .venv/bin/python -m app.worker
```

Sem `REDIS_URL`, a fila usa fakeredis (só para testes/simulação local, sem persistência).
Sem `API_KEY`, os endpoints `/tarefas` ficam sem autenticação (modo dev, com aviso no log); com `APP_ENV=production` e sem `API_KEY`, eles respondem 503. Rate limit padrão: 120 req/min por IP (`RATE_LIMIT_MAX`/`RATE_LIMIT_WINDOW_SECONDS`).

## Testes

```bash
.venv/bin/pip install -r requirements-dev.txt && .venv/bin/pytest -q
```

Os testes usam SQLite + fakeredis, sem precisar de PostgreSQL/Redis. No GitHub, o workflow `.github/workflows/tests.yml` roda pytest, Bandit (SAST) e pip-audit a cada push/pull request.

## Roadmap
- M4: LLM para padronizar dados, com validação, fallback determinístico e avaliação.
- Deploy (Nginx + TLS): passo separado, ainda não feito.
