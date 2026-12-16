import os
os.environ["DATABASE_URL"] = "sqlite:///./test_odisseu_api.db"
from fastapi.testclient import TestClient
from app.main import app

c = TestClient(app)

def test_health():
    r = c.get("/health")
    corpo = r.json()
    assert corpo["sucesso"] is True
    assert corpo["dados"] == {"status": "ok"}
    assert corpo["meta"]["requisicao_id"] == r.headers["x-request-id"]
    assert corpo["meta"]["timestamp"].endswith("Z")

def test_criar_e_obter():
    r = c.post("/tarefas", json={"titulo": "Capturar andamentos", "tipo": "captura"})
    assert r.status_code == 201
    tid = r.json()["dados"]["id"]
    assert c.get(f"/tarefas/{tid}").json()["dados"]["status"] == "pendente"

def test_validacao():
    assert c.post("/tarefas", json={"titulo": "x", "tipo": "captura"}).status_code == 422

def test_listar_e_status():
    r = c.post("/tarefas", json={"titulo": "Gerar relatório", "tipo": "relatorio"})
    tid = r.json()["dados"]["id"]
    c.patch(f"/tarefas/{tid}/status", params={"status": "concluida"})
    lista = c.get("/tarefas", params={"status": "concluida"}).json()["dados"]
    assert any(t["id"] == tid for t in lista)

def test_404():
    assert c.get("/tarefas/999999").status_code == 404

def test_idempotency_key_nao_duplica():
    headers = {"Idempotency-Key": "chave-teste-m3"}
    corpo = {"titulo": "Upload de documentos", "tipo": "upload"}
    r1 = c.post("/tarefas", json=corpo, headers=headers)
    r2 = c.post("/tarefas", json=corpo, headers=headers)
    assert r1.status_code == 201
    assert r2.status_code == 200
    assert r2.json()["dados"]["id"] == r1.json()["dados"]["id"]
