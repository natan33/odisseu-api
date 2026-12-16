import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_odisseu_api.db")

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.seguranca import rate_limiter

c = TestClient(app)
CHAVE = "chave-de-teste-m31"


@pytest.fixture(autouse=True)
def _limpa_rate_limit():
    rate_limiter.reset()
    yield
    rate_limiter.reset()


def test_health_publico_mesmo_com_api_key(monkeypatch):
    monkeypatch.setenv("API_KEY", CHAVE)
    assert c.get("/health").status_code == 200


def test_sem_chave_401(monkeypatch):
    monkeypatch.setenv("API_KEY", CHAVE)
    r = c.get("/tarefas")
    assert r.status_code == 401
    assert r.json()["sucesso"] is False
    assert r.json()["erro"]["codigo"] == "NAO_AUTORIZADO"
    assert r.json()["meta"]["requisicao_id"] == r.headers["x-request-id"]
    r = c.post("/tarefas", json={"titulo": "Capturar andamentos", "tipo": "captura"})
    assert r.status_code == 401


def test_chave_errada_401(monkeypatch):
    monkeypatch.setenv("API_KEY", CHAVE)
    assert c.get("/tarefas", headers={"X-API-Key": "errada"}).status_code == 401


def test_chave_correta_ok(monkeypatch):
    monkeypatch.setenv("API_KEY", CHAVE)
    r = c.post(
        "/tarefas",
        json={"titulo": "Capturar andamentos", "tipo": "captura"},
        headers={"X-API-Key": CHAVE},
    )
    assert r.status_code == 201
    assert c.get("/tarefas", headers={"X-API-Key": CHAVE}).status_code == 200


def test_producao_sem_chave_fail_closed(monkeypatch):
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.setenv("APP_ENV", "production")
    r = c.get("/tarefas")
    assert r.status_code == 503
    assert r.json()["erro"]["codigo"] == "SERVICO_INDISPONIVEL"
    assert c.get("/health").status_code == 200


def test_headers_de_seguranca():
    r = c.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["content-security-policy"] == "default-src 'none'"


def test_rate_limit_429(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_MAX", "3")
    monkeypatch.setenv("RATE_LIMIT_WINDOW_SECONDS", "60")
    codigos = [c.get("/tarefas").status_code for _ in range(5)]
    assert codigos[:3] == [200, 200, 200]
    assert codigos[3] == 429
    r = c.get("/tarefas")
    assert r.status_code == 429
    assert r.json()["erro"]["codigo"] == "LIMITE_EXCEDIDO"
    assert int(r.headers["retry-after"]) >= 1
    # Healthcheck não entra no limite.
    assert c.get("/health").status_code == 200


def test_tipo_fora_da_allowlist_422():
    r = c.post("/tarefas", json={"titulo": "Algo qualquer", "tipo": "invasao"})
    assert r.status_code == 422
    assert r.json()["erro"]["codigo"] == "VALIDACAO"
    assert r.json()["erro"]["detalhes"][0]["campo"] == "body.tipo"


def test_campo_extra_recusado_422():
    # Mass assignment: cliente não seta status na criação.
    r = c.post(
        "/tarefas",
        json={"titulo": "Capturar andamentos", "tipo": "captura", "status": "concluida"},
    )
    assert r.status_code == 422


def test_titulo_so_espacos_422():
    r = c.post("/tarefas", json={"titulo": "   ", "tipo": "captura"})
    assert r.status_code == 422


def test_idempotency_key_gigante_422():
    r = c.post(
        "/tarefas",
        json={"titulo": "Capturar andamentos", "tipo": "captura"},
        headers={"Idempotency-Key": "x" * 129},
    )
    assert r.status_code == 422
