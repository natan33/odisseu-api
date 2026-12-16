"""Envelope jurídico padronizado para todas as respostas JSON da API.

Sucesso::

    {
      "sucesso": true,
      "dados": {...},
      "meta": {"requisicao_id": "<uuid>", "timestamp": "<ISO 8601 UTC>"}
    }

Erro::

    {
      "sucesso": false,
      "erro": {
        "codigo": "VALIDACAO",
        "mensagem": "...",
        "detalhes": [{"campo": "body.titulo", "mensagem": "...", "tipo": "..."}]
      },
      "meta": {"requisicao_id": "<uuid>", "timestamp": "<ISO 8601 UTC>"}
    }

O ``requisicao_id`` é gerado pelo middleware de segurança, repetido no
header ``X-Request-Id`` e serve para correlacionar resposta e logs sem
expor detalhes internos ao cliente.
"""
import logging
import uuid
from contextvars import ContextVar, Token
from datetime import datetime, timezone
from enum import Enum
from typing import Generic, Literal, TypeVar

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("odisseu.respostas")

T = TypeVar("T")

_requisicao_id_ctx: ContextVar[str | None] = ContextVar(
    "odisseu_requisicao_id", default=None
)


class CodigoErro(str, Enum):
    nao_autorizado = "NAO_AUTORIZADO"
    acesso_negado = "ACESSO_NEGADO"
    nao_encontrado = "NAO_ENCONTRADO"
    metodo_nao_permitido = "METODO_NAO_PERMITIDO"
    validacao = "VALIDACAO"
    limite_excedido = "LIMITE_EXCEDIDO"
    servico_indisponivel = "SERVICO_INDISPONIVEL"
    erro_interno = "ERRO_INTERNO"


class MetaResposta(BaseModel):
    requisicao_id: str = Field(examples=["3fa85f64-5717-4562-b3fc-2c963f66afa6"])
    timestamp: str = Field(examples=["2026-12-16T12:35:38Z"])


class RespostaSucesso(BaseModel, Generic[T]):
    sucesso: Literal[True] = True
    dados: T
    meta: MetaResposta


class DetalheErro(BaseModel):
    campo: str | None = None
    mensagem: str
    tipo: str | None = None


class ErroResposta(BaseModel):
    codigo: CodigoErro
    mensagem: str
    detalhes: list[DetalheErro] = Field(default_factory=list)


class RespostaErro(BaseModel):
    sucesso: Literal[False] = False
    erro: ErroResposta
    meta: MetaResposta


def definir_requisicao_id(requisicao_id: str) -> Token:
    return _requisicao_id_ctx.set(requisicao_id)


def restaurar_requisicao_id(token: Token) -> None:
    _requisicao_id_ctx.reset(token)


def obter_requisicao_id() -> str:
    """Id da requisição atual; gera um avulso fora do ciclo HTTP (testes)."""
    return _requisicao_id_ctx.get() or str(uuid.uuid4())


def _meta() -> MetaResposta:
    return MetaResposta(
        requisicao_id=obter_requisicao_id(),
        timestamp=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    )


def envelope_sucesso(dados: T) -> RespostaSucesso[T]:
    return RespostaSucesso(dados=dados, meta=_meta())


def envelope_erro(
    codigo: CodigoErro,
    mensagem: str,
    detalhes: list[DetalheErro] | None = None,
) -> RespostaErro:
    return RespostaErro(
        erro=ErroResposta(
            codigo=codigo,
            mensagem=mensagem,
            detalhes=detalhes or [],
        ),
        meta=_meta(),
    )


def resposta_erro(
    status_code: int,
    codigo: CodigoErro,
    mensagem: str,
    detalhes: list[DetalheErro] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        envelope_erro(codigo, mensagem, detalhes).model_dump(mode="json"),
        status_code=status_code,
        headers=headers,
    )


_CODIGO_POR_STATUS = {
    400: CodigoErro.validacao,
    401: CodigoErro.nao_autorizado,
    403: CodigoErro.acesso_negado,
    404: CodigoErro.nao_encontrado,
    405: CodigoErro.metodo_nao_permitido,
    409: CodigoErro.validacao,
    415: CodigoErro.validacao,
    422: CodigoErro.validacao,
    429: CodigoErro.limite_excedido,
    500: CodigoErro.erro_interno,
    503: CodigoErro.servico_indisponivel,
}

_MENSAGEM_PADRAO = {
    400: "Requisição inválida",
    401: "Não autorizado",
    403: "Acesso negado",
    404: "Recurso não encontrado",
    405: "Método não permitido",
    409: "Conflito com o estado atual do recurso",
    415: "Tipo de conteúdo não suportado",
    422: "Dados de entrada inválidos",
    429: "Limite de requisições excedido",
    500: "Erro interno do servidor",
    503: "Serviço indisponível",
}

# Mensagens genéricas do Starlette são substituídas pelas equivalentes
# em português; mensagens específicas da aplicação são preservadas.
_DETALHES_GENERICOS = {"Not Found", "Method Not Allowed", "Internal Server Error"}


def _codigo_e_mensagem(status_code: int, detalhe: object) -> tuple[CodigoErro, str]:
    codigo = _CODIGO_POR_STATUS.get(
        status_code,
        CodigoErro.erro_interno if status_code >= 500 else CodigoErro.validacao,
    )
    if isinstance(detalhe, str) and detalhe and detalhe not in _DETALHES_GENERICOS:
        return codigo, detalhe
    return codigo, _MENSAGEM_PADRAO.get(status_code, "Erro ao processar a requisição")


async def _handler_http(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    codigo, mensagem = _codigo_e_mensagem(exc.status_code, exc.detail)
    return resposta_erro(
        exc.status_code,
        codigo,
        mensagem,
        headers=dict(exc.headers) if exc.headers else None,
    )


async def _handler_validacao(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    # Não ecoamos "input"/"ctx" do Pydantic: o valor recusado pode conter
    # dado sensível e não precisa voltar para o cliente.
    detalhes = [
        DetalheErro(
            campo=".".join(str(parte) for parte in erro.get("loc", ())) or None,
            mensagem=str(erro.get("msg", "valor inválido")),
            tipo=str(erro.get("type")) if erro.get("type") else None,
        )
        for erro in exc.errors()
    ]
    return resposta_erro(
        422,
        CodigoErro.validacao,
        "Dados de entrada inválidos",
        detalhes,
    )


async def _handler_interno(_request: Request, exc: Exception) -> JSONResponse:
    # Stack trace vai para o log do servidor, nunca para a resposta.
    log.exception(
        "erro interno nao tratado requisicao_id=%s",
        obter_requisicao_id(),
        exc_info=exc,
    )
    return resposta_erro(
        500,
        CodigoErro.erro_interno,
        "Erro interno do servidor",
    )


def registrar_handlers(app: FastAPI) -> None:
    """Registra os handlers que convertem erros para o envelope padrão."""
    app.add_exception_handler(StarletteHTTPException, _handler_http)
    app.add_exception_handler(RequestValidationError, _handler_validacao)
    app.add_exception_handler(Exception, _handler_interno)


def respostas_erro(*status_codes: int) -> dict[int, dict]:
    """Declara o envelope de erro no OpenAPI para os status informados."""
    return {
        status: {"model": RespostaErro, "description": _MENSAGEM_PADRAO[status]}
        for status in status_codes
    }
