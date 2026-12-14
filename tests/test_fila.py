import fakeredis
from app.fila import DLQ, FILA, enfileirar, processar_um

def novo():
    return fakeredis.FakeRedis(decode_responses=True)

def test_idempotencia():
    r = novo()
    assert enfileirar(r, 1, "chave-1") is True
    assert enfileirar(r, 1, "chave-1") is False
    assert r.llen(FILA) == 1

def test_sucesso():
    r = novo(); enfileirar(r, 2, "k2")
    vistos = []
    assert processar_um(r, vistos.append) == "ok"
    assert vistos == [2]

def test_retry_depois_dlq():
    r = novo(); enfileirar(r, 3, "k3")
    def falha(_):
        raise RuntimeError("boom")
    assert processar_um(r, falha, dormir=lambda s: None) == "retry"
    assert processar_um(r, falha, dormir=lambda s: None) == "retry"
    assert processar_um(r, falha, dormir=lambda s: None) == "dlq"
    assert r.llen(DLQ) == 1 and r.llen(FILA) == 0

def test_vazio():
    assert processar_um(novo(), lambda _: None) == "vazio"
