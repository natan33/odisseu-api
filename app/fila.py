"""M2: fila com Redis — idempotência, retry com backoff+jitter e DLQ.

Desenho: a API enfileira o id da tarefa; o worker consome, marca status e
executa. Chave de idempotência no Redis evita execução duplicada. Falha
reagenda com backoff exponencial + jitter até MAX_TENTATIVAS; depois vai
para a DLQ (lista separada) para investigação, sem travar a fila principal.
"""
import json
import os
import secrets
import time

import redis

FILA = "odisseu:fila"
DLQ = "odisseu:dlq"
MAX_TENTATIVAS = 3


def cliente():
    url = os.environ.get("REDIS_URL")
    if url:
        return redis.Redis.from_url(url, decode_responses=True)
    import fakeredis
    return fakeredis.FakeRedis(decode_responses=True)


def tarefa_da_chave(r, chave_idempotencia: str) -> int | None:
    """Id da tarefa já registrada para a chave, ou None."""
    valor = r.get(f"odisseu:idem:{chave_idempotencia}")
    return int(valor) if valor is not None else None


def enfileirar(r, tarefa_id: int, chave_idempotencia: str) -> bool:
    """True se enfileirou; False se a chave já existia (duplicado)."""
    if not r.set(f"odisseu:idem:{chave_idempotencia}", tarefa_id, nx=True, ex=86400):
        return False
    r.rpush(FILA, json.dumps({"tarefa_id": tarefa_id, "tentativa": 1}))
    return True


def backoff(tentativa: int) -> float:
    # Jitter com secrets (CSPRNG): random.* é previsível (Bandit B311).
    return min(2 ** tentativa, 30) + secrets.randbelow(1000) / 1000


def processar_um(r, executar, dormir=time.sleep) -> str:
    """Consome um item. Retorna: vazio|ok|retry|dlq."""
    bruto = r.lpop(FILA)
    if bruto is None:
        return "vazio"
    item = json.loads(bruto)
    try:
        executar(item["tarefa_id"])
        return "ok"
    except Exception as exc:  # noqa: BLE001 - worker registra e decide
        if item["tentativa"] >= MAX_TENTATIVAS:
            r.rpush(DLQ, json.dumps({**item, "erro": str(exc)}))
            return "dlq"
        dormir(backoff(item["tentativa"]))
        r.rpush(FILA, json.dumps({"tarefa_id": item["tarefa_id"],
                                   "tentativa": item["tentativa"] + 1}))
        return "retry"
