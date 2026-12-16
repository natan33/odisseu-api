"""M3: worker que consome a fila Redis e atualiza o status no banco.

Fluxo: pendente -> executando -> concluida (ou falhou, com retry/DLQ
decididos por app.fila.processar_um). O "trabalho" em si é simulado
(dados fictícios): registra log e conclui. Um trabalho real entra pelo
parâmetro ``trabalho`` de executar_tarefa, sem mudar o loop.
"""
import logging
import time

from app import fila as fila_mod
from app.main import SessionLocal, Status, Tarefa

log = logging.getLogger("odisseu.worker")


def _trabalho_simulado(tarefa: Tarefa) -> None:
    log.info("executando tarefa %s (%s): %s", tarefa.id, tarefa.tipo, tarefa.titulo)


def executar_tarefa(tarefa_id: int, session_factory=SessionLocal, trabalho=None) -> None:
    """Marca executando, roda o trabalho e marca concluida/falhou.

    Em caso de erro, marca falhou e relança a exceção para a fila
    aplicar retry com backoff ou mandar para a DLQ.
    """
    trabalho = trabalho or _trabalho_simulado
    with session_factory() as s:
        tarefa = s.get(Tarefa, tarefa_id)
        if tarefa is None:
            raise LookupError(f"tarefa {tarefa_id} não encontrada")
        tarefa.status = Status.executando.value
        s.commit()
        try:
            trabalho(tarefa)
        except Exception:
            tarefa.status = Status.falhou.value
            s.commit()
            raise
        tarefa.status = Status.concluida.value
        s.commit()
        log.info("tarefa %s concluida", tarefa_id)


def consumir(r, executar=None, max_itens: int | None = None, dormir=time.sleep) -> int:
    """Consome até a fila esvaziar (ou max_itens). Retorna quantos itens processou.

    Retries voltam para a fila e são consumidos na mesma chamada.
    """
    executar = executar or executar_tarefa
    processados = 0
    while max_itens is None or processados < max_itens:
        resultado = fila_mod.processar_um(r, executar, dormir=dormir)
        if resultado == "vazio":
            break
        processados += 1
        log.info("item processado: %s", resultado)
    return processados


def loop(r=None, executar=None, intervalo_vazio: float = 1.0, dormir=time.sleep) -> None:
    """Loop infinito do worker (serviço `worker` do Docker Compose)."""
    r = r if r is not None else fila_mod.cliente()
    executar = executar or executar_tarefa
    log.info("worker iniciado, aguardando tarefas")
    while True:
        resultado = fila_mod.processar_um(r, executar, dormir=dormir)
        if resultado == "vazio":
            dormir(intervalo_vazio)
        else:
            log.info("item processado: %s", resultado)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    try:
        loop()
    except KeyboardInterrupt:
        log.info("worker encerrado")


if __name__ == "__main__":
    main()
