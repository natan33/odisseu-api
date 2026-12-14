# odisseu-api

API de tarefas de automação jurídica (dados fictícios) — projeto de portfólio em evolução.

**M1 (atual):** FastAPI + PostgreSQL (SQLAlchemy) + Pydantic + pytest. CRUD de tarefas com validação, filtro por status, paginação e health check.

## Rodar
```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
DATABASE_URL=postgresql://usuario:senha@localhost:5432/odisseu .venv/bin/uvicorn app.main:app --reload
# docs interativas em http://localhost:8000/docs
```

## Testes
```bash
.venv/bin/pip install -r requirements-dev.txt && .venv/bin/pytest -q
```

## Roadmap
- M2: Redis + worker, status do job, idempotência, retry com backoff e DLQ.
- M3: Docker Compose, GitHub Actions, deploy com Nginx e TLS.
- M4: LLM para padronizar dados, com validação, fallback determinístico e avaliação.
