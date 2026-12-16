import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_odisseu_api.db")

import fakeredis

from app.fila import DLQ, FILA, enfileirar
from app.main import SessionLocal, Tarefa
from app.worker import consumir, executar_tarefa


def _nova_tarefa() -> int:
    with SessionLocal() as s:
        t = Tarefa(titulo="Capturar andamentos", tipo="captura")
        s.add(t)
        s.commit()
        s.refresh(t)
        return t.id


def _status(tarefa_id: int) -> str:
    with SessionLocal() as s:
        return s.get(Tarefa, tarefa_id).status


def test_worker_conclui_tarefa():
    r = fakeredis.FakeRedis(decode_responses=True)
    tid = _nova_tarefa()
    assert enfileirar(r, tid, f"worker-ok-{tid}") is True
    assert consumir(r) == 1
    assert _status(tid) == "concluida"
    assert r.llen(FILA) == 0


def test_worker_falha_vai_para_dlq_e_marca_falhou():
    r = fakeredis.FakeRedis(decode_responses=True)
    tid = _nova_tarefa()
    enfileirar(r, tid, f"worker-falha-{tid}")

    def trabalho_que_falha(_tarefa):
        raise RuntimeError("boom")

    executar = lambda tarefa_id: executar_tarefa(tarefa_id, trabalho=trabalho_que_falha)
    # 1ª tentativa + 2 retries = 3 processamentos, depois DLQ
    assert consumir(r, executar=executar, dormir=lambda s: None) == 3
    assert _status(tid) == "falhou"
    assert r.llen(FILA) == 0
    assert r.llen(DLQ) == 1


def test_worker_fila_vazia():
    r = fakeredis.FakeRedis(decode_responses=True)
    assert consumir(r) == 0
