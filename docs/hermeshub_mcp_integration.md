# Integração HermesHub (hermeshub.xyz) & AntiGravity Async Webhook

Este documento descreve a arquitetura, configuração e uso das ferramentas do **Hermes Hub** (`hermeshub.xyz`) integradas ao ecossistema **AntiGravity** na VM Oracle, bem como o fluxo de automações assíncronas via Webhook em `https://agy.tunelwg.online/webhook`.

---

## 1. Visão Geral da Arquitetura

```
+-------------------------------------------------------------+
|                     Ecossistema AntiGravity                 |
|                                                             |
|   +--------------------+          +---------------------+   |
|   |  HermesHub MCP     |          |  Async Webhook MCP  |   |
|   |  (hermeshub_mcp.py)|          |  (automation_mcp.py)|   |
|   +---------+----------+          +----------+----------+   |
|             |                                |              |
+-------------|--------------------------------|--------------+
              |                                |
              v                                v
    +-------------------+        +----------------------------+
    |  HermesHub ARD    |        |  Webhook Server (Port 5555)|
    |  hermeshub.xyz    |        |  Cloudflare Tunnel         |
    |  - Capabilities   |        |  https://agy.tunelwg.online|
    |  - A2A Agent Cards|        +-------------+--------------+
    |  - Search Registry|                      | (Assíncrono)
    +-------------------+                      v
                                 +----------------------------+
                                 | AntiGravity CLI (agy)      |
                                 | CWD: /home/opc/cryptobot   |
                                 | Log: ~/.webhook_jobs/      |
                                 +----------------------------+
```

---

## 2. Servidores MCP Configurados no AntiGravity

Os servidores estão registrados e habilitados no arquivo global `~/.gemini/config/mcp_config.json`:

```json
{
  "mcpServers": {
    "hermeshub": {
      "command": "/usr/bin/python3",
      "args": [
        "/home/opc/.gemini/mcp_servers/hermeshub_mcp.py"
      ],
      "disabled": false
    },
    "antigravity-automation": {
      "command": "/usr/bin/python3",
      "args": [
        "/home/opc/.gemini/mcp_servers/automation_webhook_mcp.py"
      ],
      "disabled": false
    }
  }
}
```

### Comandos de Gestão dos Servidores MCP
* Listar servidores: `/home/opc/.local/bin/agy mcp list`
* Adicionar/Atualizar: `/home/opc/.local/bin/agy mcp add <nome> <comando> [args...]`
* Habilitar/Desabilitar: `/home/opc/.local/bin/agy mcp enable <nome>` / `disable <nome>`

---

## 3. Ferramentas Disponíveis

### A. Ferramentas do HermesHub (`hermeshub`)

1. **`hermeshub_search`**:
   - Pesquisa agentes e recursos no registro ARD v0.9 do HermesHub por linguagem natural, capacidades HCT ou tags.
   - Parâmetros: `text` (string), `capabilities` (array), `tags` (array), `page_size` (int).

2. **`hermeshub_list_capabilities`**:
   - Consulta a taxonomia Hermes Capability Taxonomy (HCT) com as 268 capacidades indexadas em 28 domínios.
   - Parâmetros: `limit` (int, default 20), `offset` (int, default 0).

3. **`hermeshub_get_agent_card`**:
   - Retorna o Agent Card detalhado no padrão A2A/ARD a partir do handle ou URN do agente.
   - Parâmetros: `handle` (string, ex: `"lnp-marketing-agent"`, `"pickrate"`).

4. **`hermeshub_get_catalog`**:
   - Retorna o catálogo estático de agentes ativos (`/.well-known/agents-catalog.json`).

5. **`hermeshub_health_check`**:
   - Valida o status e a integridade da API do HermesHub.

---

### B. Ferramentas de Automação Assíncrona (`antigravity-automation`)

1. **`antigravity_run_automation`**:
   - Dispara uma execução no ecossistema AntiGravity via Webhook assíncrono.
   - Parâmetros:
     - `prompt` (string, obrigatório): Instrução ou tarefa a ser realizada.
     - `projeto` (string, default `"cryptobot"`): Nome do projeto ou pasta de trabalho (`cryptobot`, etc.).
     - `async_mode` (boolean, default `true`): Execução assíncrona não-bloqueante.
     - `continue_session` (boolean, default `false`): Manter sessão anterior.

2. **`antigravity_get_job_status`**:
   - Consulta o progresso e o resultado de um job executado assincronamente.
   - Parâmetro: `job_id` (string).

3. **`antigravity_list_jobs`**:
   - Lista os últimos jobs registrados no servidor.
   - Parâmetro: `limit` (int).

---

## 4. Utilizando o Webhook Assíncrono via cURL / API

### A. Disparar uma Automação Assíncrona

```bash
curl -X POST https://agy.tunelwg.online/webhook \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "status",
    "projeto": "cryptobot",
    "async": true
  }'
```

**Resposta Imediata (HTTP 200/202):**
```json
{
  "status": "queued",
  "job_id": "job-20261022_123507-8b3637",
  "prompt": "status",
  "projeto": "cryptobot",
  "cwd": "/home/opc/cryptobot",
  "message": "Automacao enviada com sucesso e executando de forma assincrona.",
  "status_url": "https://agy.tunelwg.online/status?job_id=job-20261022_123507-8b3637"
}
```

---

### B. Consultar o Status de um Job

```bash
curl -s "https://agy.tunelwg.online/status?job_id=job-20261022_123507-8b3637"
```

**Resposta do Job Concluído:**
```json
{
  "job_id": "job-20261022_123507-8b3637",
  "status": "success",
  "prompt": "status",
  "projeto": "cryptobot",
  "cwd": "/home/opc/cryptobot",
  "created_at": "2026-10-22 12:35:07",
  "completed_at": "2026-10-22 12:35:38",
  "duration_seconds": 31.12,
  "resposta": "..."
}
```

---

### C. Listar Jobs Recentes

```bash
curl -s "https://agy.tunelwg.online/jobs?limit=10"
```

---

## 5. Manutenção e Serviços na VM Oracle

* **Serviço do Webhook:** `systemctl --user status antigravity-webhook.service`
* **Reiniciar Webhook:** `systemctl --user restart antigravity-webhook.service`
* **Diretório de Jobs:** `/home/opc/.webhook_jobs/`
* **Servidores MCP:** `/home/opc/.gemini/mcp_servers/`
