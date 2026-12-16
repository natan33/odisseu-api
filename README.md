# odisseu-api

API de tarefas de automação jurídica (dados fictícios) — projeto de portfólio em evolução.

- **M1:** FastAPI + PostgreSQL (SQLAlchemy) + Pydantic + pytest. CRUD de tarefas com validação, filtro por status, paginação e health check.
- **M2:** fila Redis com idempotência, retry com backoff exponencial + jitter e DLQ.
- **M3:** worker consumindo a fila e atualizando o status no banco, Docker Compose (api + worker + PostgreSQL + Redis) e GitHub Actions rodando os testes.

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

## Rodar com Docker Compose (M3)

```bash
docker compose up --build
# API em http://localhost:8000/docs
curl -X POST http://localhost:8000/tarefas \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: exemplo-1' \
  -d '{"titulo": "Capturar andamentos", "tipo": "captura"}'
# repetir o mesmo curl: devolve a mesma tarefa, sem duplicar
curl http://localhost:8000/tarefas/1   # status vira "concluida" pelo worker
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

## Testes

```bash
.venv/bin/pip install -r requirements-dev.txt && .venv/bin/pytest -q
```

Os testes usam SQLite + fakeredis, sem precisar de PostgreSQL/Redis. No GitHub, o workflow `.github/workflows/tests.yml` roda o pytest a cada push/pull request.

## Roadmap
- M4: LLM para padronizar dados, com validação, fallback determinístico e avaliação.
- Deploy (Nginx + TLS): passo separado, ainda não feito.
