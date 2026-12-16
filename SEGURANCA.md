# Segurança — odisseu-api

Documento honesto do que existe e do que **não** existe. Projeto de
portfólio single-tenant, dados fictícios. Referência: OWASP API
Security Top 10 (2023).

## O que foi aplicado (M3.1)

- **Autenticação por API key** (`app/seguranca.py`): header
  `X-API-Key` exigido em todos os endpoints `/tarefas` (leitura e
  escrita); `/health` é público e só devolve `dados: {"status": "ok"}`
  no envelope padrão.
  Comparação em tempo constante com `hmac.compare_digest`. A chave vem
  da variável de ambiente `API_KEY`, nunca do código.
  - Sem `API_KEY`: modo desenvolvimento, sem autenticação, com aviso
    no log. **Não exponha assim.**
  - `APP_ENV=production` sem `API_KEY`: endpoints protegidos respondem
    503 (fail closed) em vez de abrir sem autenticação.
- **Rate limiting por IP**: janela fixa em memória, padrão 120
  requisições/minuto (`RATE_LIMIT_MAX`, `RATE_LIMIT_WINDOW_SECONDS`),
  resposta 429 com `Retry-After`. `/health` fora do limite para o
  healthcheck do Docker não ser bloqueado.
- **Headers de segurança** em toda resposta:
  `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: no-referrer`, `Cache-Control: no-store` e, nas
  rotas da API, `Content-Security-Policy: default-src 'none'`.
- **Validação por allowlist**: `tipo` é enum fechado
  (`captura|upload|relatorio`), campos extras são recusados
  (`extra="forbid"`, anti mass assignment), tamanhos limitados em
  título e no header `Idempotency-Key`, paginação com teto de 100.
- **Envelope de resposta e erros sem vazamento** (`app/respostas.py`):
  sucesso e erro seguem o mesmo formato (`sucesso`, `dados`/`erro`,
  `meta`), com `requisicao_id` gerado no servidor, repetido no header
  `X-Request-Id` para correlação com logs. Erro de validação informa
  campo/mensagem/tipo, mas **não ecoa o valor recusado**; erro interno
  (500) devolve só mensagem genérica — stack trace e detalhe da
  exceção ficam no log do servidor.
- **SQL Injection**: consultas via SQLAlchemy com parâmetros ligados;
  nenhuma SQL montada com string do cliente.
- **Idempotência**: chave repetida devolve a tarefa original sem
  duplicar registro nem execução.
- **Container**: imagem `python:3.12-slim`, usuário não-root
  (`appuser`), segredos por variável de ambiente.
- **DevSecOps no CI** (`.github/workflows/tests.yml`): pytest +
  Bandit (SAST) + pip-audit (dependências), versões fixadas nos
  `requirements*.txt`. O jitter do retry usa `secrets` (CSPRNG), não
  `random` — achado B311 do Bandit, corrigido.

## Mapeamento OWASP API Security Top 10

| # | Risco | Estado aqui |
|---|-------|-------------|
| API1 | Broken Object Level Authorization (BOLA/IDOR) | **Parcial.** Não há dono por tarefa nem usuários: quem tem a chave lê qualquer tarefa pelo id. Aceitável só porque é single-tenant; multi-tenant exige checar dono em cada objeto. |
| API2 | Broken Authentication | **Parcial.** API key com comparação em tempo constante + rate limit contra força bruta. Falta: JWT/OAuth 2.0, expiração/rotação de chave, revogação por cliente. |
| API3 | Broken Object Property Level Authorization | **Coberto no escopo.** Response model é allowlist de campos; `extra="forbid"` impede mass assignment (ex.: setar `status` na criação). |
| API4 | Unrestricted Resource Consumption | **Parcial.** Rate limit, paginação com teto, limites de tamanho de campo/header. Falta: limite de tamanho do corpo no proxy, timeouts de requisição, rate limit compartilhado (Redis) entre réplicas. |
| API5 | Broken Function Level Authorization | **Não coberto.** Uma única chave acessa tudo, inclusive `PATCH /status`. Falta RBAC (ex.: chave só-leitura vs. admin). |
| API6 | Unrestricted Access to Sensitive Business Flows | **Parcial.** Idempotência + rate limit reduzem abuso de criação em massa. Sem captcha/fila de aprovação — desnecessário no escopo atual. |
| API7 | SSRF | **Não aplicável hoje.** A API não busca URLs fornecidas pelo cliente. Se um dia buscar, exige allowlist de destinos. |
| API8 | Security Misconfiguration | **Parcial.** Headers, não-root, segredos por env, CORS não habilitado (padrão nega cross-origin). Falta: TLS/HTTPS (deploy), desligar `/docs` em produção, senha forte do PostgreSQL fora do dev local. |
| API9 | Improper Inventory Management | **Parcial.** Rotas documentadas no README/OpenAPI. Falta versionamento de API (`/v1`) e inventário de ambientes. |
| API10 | Unsafe Consumption of APIs | **Não aplicável hoje.** Não consome APIs de terceiros; PostgreSQL/Redis são internos à rede do Compose. |

## O que falta (próximos passos, nesta ordem)

1. **Deploy com TLS** (Nginx + HTTPS) e `APP_ENV=production` +
   `API_KEY` forte gerada com gerador criptográfico; desligar `/docs`
   em produção.
2. **Autenticação de verdade** se houver mais de um cliente: JWT com
   refresh token ou OAuth 2.0/OIDC, senhas com Argon2id/bcrypt se
   houver cadastro de usuários (hoje não há senhas de usuário).
3. **RBAC + dono por objeto** (API1/API5): papéis e checagem de
   propriedade em cada leitura/escrita.
4. **Rate limit no Redis** (compartilhado entre réplicas) e limite de
   corpo/timeout no Nginx.
5. **Logs de auditoria estruturados** (quem fez o quê, quando) e
   monitoramento de 401/429; hoje há `requisicao_id` para correlação,
   log do worker e aviso de modo dev, mas ainda não trilha de auditoria.
6. **Backup** do PostgreSQL e teste de restauração.
7. **DAST** (ex.: OWASP ZAP) contra o ambiente de deploy; hoje o CI
   tem SAST (Bandit) e auditoria de dependências (pip-audit).

## Como operar com segurança

```bash
export API_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export APP_ENV=production
docker compose up --build
curl -H "X-API-Key: $API_KEY" http://localhost:8000/tarefas
```

Nunca commite a chave, nunca a coloque em URL (vai para log) e troque-a
se vazar — hoje a rotação é manual: gerar nova, atualizar o ambiente e
reiniciar a API.
