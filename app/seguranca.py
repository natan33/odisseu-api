"""M3.1: segurança da API — API key, rate limiting e headers.

Proporcional a um projeto de portfólio single-tenant (ver SEGURANCA.md):
- Autenticação por API key no header ``X-API-Key``, comparada em tempo
  constante (``hmac.compare_digest``). A chave vem da variável de
  ambiente ``API_KEY`` — nunca do código.
- Sem ``API_KEY`` a API roda em modo desenvolvimento (sem autenticação)
  e avisa no log. Com ``APP_ENV=production`` e sem ``API_KEY``, os
  endpoints protegidos respondem 503 (fail closed) em vez de abrir.
- Rate limiting por IP, janela fixa, em memória: simples e testável,
  mas por processo — com várias réplicas, o limite vale por réplica.
  A evolução natural é contar no Redis (já usado pela fila).
- Headers de segurança em todas as respostas.

O que isto NÃO é: não há usuários, JWT/OAuth nem RBAC. Uma única chave
dá acesso total aos endpoints de tarefas. Ver SEGURANCA.md.
"""
import hmac
import logging
import os
import threading
import time
import uuid

from fastapi import Header, HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware

from app.respostas import (
    CodigoErro,
    definir_requisicao_id,
    resposta_erro,
    restaurar_requisicao_id,
)

log = logging.getLogger("odisseu.seguranca")

_aviso_dev_emitido = False


def _api_key_configurada() -> str:
    return os.environ.get("API_KEY", "").strip()


def exigir_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """Dependência FastAPI: exige X-API-Key válida nos endpoints de tarefas."""
    global _aviso_dev_emitido
    esperada = _api_key_configurada()
    if not esperada:
        if os.environ.get("APP_ENV", "").strip().lower() == "production":
            # Fail closed: produção sem chave configurada não abre a API.
            raise HTTPException(503, "API_KEY não configurada no servidor")
        if not _aviso_dev_emitido:
            log.warning("API_KEY não definida: endpoints sem autenticação (modo dev)")
            _aviso_dev_emitido = True
        return
    if not x_api_key or not hmac.compare_digest(
        x_api_key.encode("utf-8"), esperada.encode("utf-8")
    ):
        raise HTTPException(
            401,
            "X-API-Key ausente ou inválida",
            headers={"WWW-Authenticate": "ApiKey"},
        )


class RateLimiter:
    """Janela fixa por IP, em memória, seguro para threads.

    Limites lidos do ambiente a cada requisição (facilita teste e ajuste
    sem redeploy): RATE_LIMIT_MAX (padrão 120) por
    RATE_LIMIT_WINDOW_SECONDS (padrão 60). RATE_LIMIT_MAX=0 desliga.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._contagens: dict[str, tuple[float, int]] = {}

    def reset(self) -> None:
        with self._lock:
            self._contagens.clear()

    def permitir(self, ip: str, agora: float | None = None) -> tuple[bool, int]:
        """Retorna (permitido, retry_after_segundos)."""
        maximo = int(os.environ.get("RATE_LIMIT_MAX", "120"))
        if maximo <= 0:
            return True, 0
        janela = float(os.environ.get("RATE_LIMIT_WINDOW_SECONDS", "60"))
        agora = time.monotonic() if agora is None else agora
        with self._lock:
            inicio, contagem = self._contagens.get(ip, (agora, 0))
            if agora - inicio >= janela:
                inicio, contagem = agora, 0
            contagem += 1
            self._contagens[ip] = (inicio, contagem)
            if contagem > maximo:
                return False, max(1, int(janela - (agora - inicio)) + 1)
            return True, 0


rate_limiter = RateLimiter()

# /health fica fora do rate limit: healthcheck do Docker/Compose não
# pode ser bloqueado. Ele não expõe dados (só {"status": "ok"}).
_ROTAS_SEM_RATE_LIMIT = {"/health"}


class SegurancaMiddleware(BaseHTTPMiddleware):
    """Request-id, rate limit por IP e headers de segurança.

    Também é a última barreira contra erro não tratado: qualquer exceção
    que escape dos handlers vira o envelope 500 padrão, sem stack trace
    na resposta (o traceback completo fica só no log do servidor).
    """

    async def dispatch(self, request: Request, call_next):
        # Id novo por requisição, gerado no servidor: não reaproveitamos
        # X-Request-Id do cliente para evitar colisão/log injection.
        requisicao_id = str(uuid.uuid4())
        token = definir_requisicao_id(requisicao_id)
        request.state.requisicao_id = requisicao_id
        try:
            if request.url.path not in _ROTAS_SEM_RATE_LIMIT:
                ip = request.client.host if request.client else "desconhecido"
                permitido, retry_after = rate_limiter.permitir(ip)
                if not permitido:
                    resposta = resposta_erro(
                        429,
                        CodigoErro.limite_excedido,
                        "Limite de requisições excedido",
                        headers={"Retry-After": str(retry_after)},
                    )
                    return self._com_headers(resposta, request.url.path, requisicao_id)
            try:
                resposta = await call_next(request)
            except Exception:
                log.exception(
                    "erro interno nao tratado requisicao_id=%s", requisicao_id
                )
                resposta = resposta_erro(
                    500,
                    CodigoErro.erro_interno,
                    "Erro interno do servidor",
                )
            return self._com_headers(resposta, request.url.path, requisicao_id)
        finally:
            restaurar_requisicao_id(token)

    @staticmethod
    def _com_headers(resposta, path: str, requisicao_id: str):
        resposta.headers["X-Request-Id"] = requisicao_id
        resposta.headers["X-Content-Type-Options"] = "nosniff"
        resposta.headers["X-Frame-Options"] = "DENY"
        resposta.headers["Referrer-Policy"] = "no-referrer"
        resposta.headers["Cache-Control"] = "no-store"
        # CSP restritiva nas respostas da API. Fora dela (/docs, /openapi.json)
        # o Swagger UI precisa carregar scripts/estilos, então não aplicamos.
        if path == "/health" or path.startswith("/tarefas"):
            resposta.headers["Content-Security-Policy"] = "default-src 'none'"
        return resposta
