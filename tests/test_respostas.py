import os
import uuid
from datetime import datetime

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_odisseu_api.db")

import pytest
from fastapi.testclient import TestClient

from app import fila as fila_mod
from app.main import app
from app.seguranca import rate_limiter

c = TestClient(app)


@pytest.fixture(autouse=True)
def _ambiente_limpo(monkeypatch):
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    rate_limiter.reset()
    yield
    rate_limiter.reset()


def _assert_meta(r):
    meta = r.json()["meta"]
    assert uuid.UUID(meta["requisicao_id"])
    assert meta["requisicao_id"] == r.headers["x-request-id"]
    assert datetime.fromisoformat(meta["timestamp"].replace("Z", "+00:00")).tzinfo


def test_sucesso_tem_envelope_completo():
    r = c.post(
        "/tarefas",
        json={"titulo": "Conferir envelope", "tipo": "captura"},
        headers={"Idempotency-Key": "envelope-sucesso"},
    )
    assert r.status_code in (200, 201)
    corpo = r.json()
    assert set(corpo) == {"sucesso", "dados", "meta"}
    assert corpo["sucesso"] is True
    assert corpo["dados"]["titulo"] == "Conferir envelope"
    _assert_meta(r)


def test_lista_tem_envelope_com_dados_em_lista():
    r = c.get("/tarefas")
    assert r.status_code == 200
    assert r.json()["sucesso"] is True
    assert isinstance(r.json()["dados"], list)
    _assert_meta(r)


def test_404_tarefa_tem_envelope_de_erro():
    r = c.get("/tarefas/999999")
    assert r.status_code == 404
    corpo = r.json()
    assert set(corpo) == {"sucesso", "erro", "meta"}
    assert corpo["sucesso"] is False
    assert corpo["erro"] == {
        "codigo": "NAO_ENCONTRADO",
        "mensagem": "tarefa não encontrada",
        "detalhes": [],
    }
    _assert_meta(r)


def test_rota_inexistente_e_metodo_tambem_padronizados():
    r = c.get("/rota-que-nao-existe")
    assert r.status_code == 404
    assert r.json()["erro"]["codigo"] == "NAO_ENCONTRADO"
    assert r.json()["erro"]["mensagem"] == "Recurso não encontrado"
    _assert_meta(r)

    r = c.delete("/health")
    assert r.status_code == 405
    assert r.json()["erro"]["codigo"] == "METODO_NAO_PERMITIDO"
    _assert_meta(r)


def test_validacao_nao_ecoa_valor_recusado():
    segredo = "valor-que-nao-pode-voltar"
    r = c.post(
        "/tarefas",
        json={
            "titulo": "Capturar andamentos",
            "tipo": "captura",
            "campo_extra": segredo,
        },
    )
    assert r.status_code == 422
    corpo = r.json()
    assert corpo["erro"]["codigo"] == "VALIDACAO"
    assert corpo["erro"]["detalhes"][0]["campo"] == "body.campo_extra"
    assert segredo not in r.text
    _assert_meta(r)


def test_erro_interno_500_generico_sem_stack(monkeypatch):
    def explode(*_args, **_kwargs):
        raise RuntimeError("detalhe interno secreto")

    monkeypatch.setattr(fila_mod, "enfileirar", explode)
    r = c.post(
        "/tarefas",
        json={"titulo": "Forcar erro interno", "tipo": "upload"},
        headers={"Idempotency-Key": "envelope-erro-500"},
    )
    assert r.status_code == 500
    corpo = r.json()
    assert corpo["sucesso"] is False
    assert corpo["erro"] == {
        "codigo": "ERRO_INTERNO",
        "mensagem": "Erro interno do servidor",
        "detalhes": [],
    }
    assert "detalhe interno secreto" not in r.text
    assert "Traceback" not in r.text
    _assert_meta(r)
