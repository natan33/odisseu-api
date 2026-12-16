"""odisseu-api M1: FastAPI + SQLAlchemy + Pydantic + pytest.

API de tarefas de automação jurídica (dados fictícios): CRUD com validação,
paginação e health check. PostgreSQL via DATABASE_URL; SQLite nos testes.
"""
import os
import uuid
from datetime import datetime, timezone
from enum import Enum

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from app import fila as fila_mod
from app.seguranca import SegurancaMiddleware, exigir_api_key
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, String, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./odisseu_api.db")
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


class Status(str, Enum):
    pendente = "pendente"
    executando = "executando"
    concluida = "concluida"
    falhou = "falhou"


class Tarefa(Base):
    __tablename__ = "tarefas"
    id: Mapped[int] = mapped_column(primary_key=True)
    titulo: Mapped[str] = mapped_column(String(200), index=True)
    tipo: Mapped[str] = mapped_column(String(50), index=True)
    status: Mapped[str] = mapped_column(String(20), default=Status.pendente.value, index=True)
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


Base.metadata.create_all(engine)


class TarefaIn(BaseModel):
    titulo: str = Field(min_length=3, max_length=200)
    tipo: str = Field(min_length=2, max_length=50, examples=["captura", "upload", "relatorio"])


class TarefaOut(BaseModel):
    id: int
    titulo: str
    tipo: str
    status: Status
    criada_em: datetime
    model_config = {"from_attributes": True}


app = FastAPI(title="odisseu-api", version="0.1.0", description="API de tarefas de automação (M1+M2+M3)")
# M3.1: rate limit por IP + headers de segurança (ver app/seguranca.py).
app.add_middleware(SegurancaMiddleware)


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


@app.get("/health")
def health():
    return {"status": "ok"}


_redis = fila_mod.cliente()


@app.post("/tarefas", response_model=TarefaOut, status_code=201,
          dependencies=[Depends(exigir_api_key)])
def criar(payload: TarefaIn, resposta: Response, s: Session = Depends(db),
          idempotency_key: str | None = Header(default=None)):
    # Chave repetida devolve a tarefa original, sem duplicar registro/fila.
    if idempotency_key:
        existente_id = fila_mod.tarefa_da_chave(_redis, idempotency_key)
        if existente_id is not None and (existente := s.get(Tarefa, existente_id)):
            resposta.status_code = 200
            return existente
    t = Tarefa(titulo=payload.titulo, tipo=payload.tipo)
    s.add(t); s.commit(); s.refresh(t)
    # Sem chave do cliente, gera uma: toda tarefa entra na fila do worker.
    fila_mod.enfileirar(_redis, t.id, idempotency_key or uuid.uuid4().hex)
    return t


@app.get("/tarefas", response_model=list[TarefaOut],
         dependencies=[Depends(exigir_api_key)])
def listar(status: Status | None = None, limite: int = Query(20, ge=1, le=100),
           deslocamento: int = Query(0, ge=0), s: Session = Depends(db)):
    q = select(Tarefa).order_by(Tarefa.id.desc()).limit(limite).offset(deslocamento)
    if status:
        q = q.where(Tarefa.status == status.value)
    return list(s.scalars(q))


@app.get("/tarefas/{tarefa_id}", response_model=TarefaOut,
         dependencies=[Depends(exigir_api_key)])
def obter(tarefa_id: int, s: Session = Depends(db)):
    t = s.get(Tarefa, tarefa_id)
    if not t:
        raise HTTPException(404, "tarefa não encontrada")
    return t


@app.patch("/tarefas/{tarefa_id}/status", response_model=TarefaOut,
           dependencies=[Depends(exigir_api_key)])
def mudar_status(tarefa_id: int, status: Status, s: Session = Depends(db)):
    t = s.get(Tarefa, tarefa_id)
    if not t:
        raise HTTPException(404, "tarefa não encontrada")
    t.status = status.value; s.commit(); s.refresh(t)
    return t
