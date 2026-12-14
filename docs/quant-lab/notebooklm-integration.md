# Integração NotebookLM / Gemini Notebook

## Estado em 2026-11-30

- Ferramenta upstream `jacob-bd/gemini-notebook-mcp-cli`, licença MIT. O PyPI instalou `notebooklm-mcp-cli 0.16.9`; o `pyproject.toml` da branch principal exibe 0.16.11. O pacote instalado funciona com Python 3.13 e roda isolado via `uv tool`; não altera as dependências do `.venv_tools`.
- Codex MCP configurado como `gemini-notebook-mcp` no `~/.codex/config.toml` pelo próprio `nlm setup add codex`, com backup automático upstream. `codex mcp list` confirma a entrada habilitada. Reinicie o Codex para carregar o servidor.
- A conta Google ainda não foi autenticada; nenhum notebook, fonte ou cota pôde ser lido. Não houve publicação nesta etapa. O estado local está em [`research/knowledge/notebooklm_catalog.json`](../../research/knowledge/notebooklm_catalog.json), com os cinco notebooks e onze fontes documentais curadas referenciadas por caminho, sem duplicar conteúdo.
- Os documentos locais continuam preservados até que o envio e a recuperação remota sejam confirmados.

## Continuidade em 2026-12-01

- O MCP NotebookLM está disponível nesta sessão do Codex. `server_info` reportou 55/55 ferramentas registradas e visíveis, versão 0.16.9, com atualização disponível para 0.16.10. Não atualizei automaticamente.
- A autenticação ainda está ausente (`auth_status=not_configured`; nenhum perfil salvo). `notebook_list` confirmou erro de autenticação. Portanto não foi possível verificar notebooks remotos, cotas reais ou plano da conta. A mensagem de erro do servidor menciona cookies, mas o fluxo seguro continua sendo login interativo com armazenamento protegido; não usar `NOTEBOOKLM_COOKIES`.
- Os cinco notebooks e onze fontes continuam apenas no catálogo local. Nenhuma fonte foi enviada nesta continuação.

## Segurança, API e limites conhecidos

O CLI upstream usa a sessão do navegador/cookies e declara que depende de APIs internas não documentadas, sujeitas a mudança e possivelmente desalinhadas aos termos do Google. O login deve ser feito pelo usuário em navegador; o CryptoBot não recebe senha nem grava cookies no repositório. Use `nlm login --storage protected`: no Windows, o projeto diz armazenar a credencial cifrada com chave no Windows Credential Manager. Não ative `--debug` em operações autenticadas.

O Google publicou a Gemini Notebook API e MCP oficial em Public Preview. A documentação oficial declara uso gratuito durante o preview, suporte atual a contas Google pessoais e cotas Pro de até 500 notebooks/300 fontes por notebook; as cotas observadas da conta ainda precisam ser consultadas após login. A API oficial oferece OAuth e operações de notebooks/fontes; o MCP listado atualmente não oferece a consulta conversacional usada por `ask/search`. Nenhum projeto Cloud foi escolhido, nenhuma API foi habilitada e nenhuma cobrança foi configurada. O adaptador mantém uma interface `NotebookLMProvider` para adicionar o backend oficial quando cobrir as operações necessárias.

## Uso

Abra uma nova janela PowerShell após a atualização do PATH pelo `uv tool update-shell` e autentique a conta Google AI Pro que já usa o Gemini Notebook:

```powershell
nlm login --storage protected
nlm doctor
nlm usage --json
```

Depois reinicie o Codex para ativar o MCP e valide:

```powershell
.\.venv_tools\Scripts\python.exe tools_cli.py notebooklm status
.\.venv_tools\Scripts\python.exe tools_cli.py notebooklm init
.\.venv_tools\Scripts\python.exe tools_cli.py notebooklm seed
.\.venv_tools\Scripts\python.exe tools_cli.py notebooklm search defi "Quais evidências anteriores existem sobre D02 e como distinguir migração de rentabilidade?"
.\.venv_tools\Scripts\python.exe tools_cli.py notebooklm usage
```

`init` lista os notebooks existentes e reutiliza o título exato antes de criar. `seed` publica apenas os documentos no catálogo (sem datasets ou banco bruto), inclui SHA-256 no título remoto, aguarda processamento, verifica estado/listagem e atualiza o catálogo local só após verificação. Limita cada fonte a 300 KB, usa intervalo entre novos uploads e não faz retry ilimitado. Os notebooks são privados por padrão; o código não ativa compartilhamento público.

Comandos menores:

- `.\.venv_tools\Scripts\python.exe tools_cli.py notebooklm catalog` — catálogo local, sem autenticação.
- `.\.venv_tools\Scripts\python.exe tools_cli.py notebooklm notebooks` — lista notebooks remotos.
- `.\.venv_tools\Scripts\python.exe tools_cli.py notebooklm sources <id>` — lista fontes.
- `.\.venv_tools\Scripts\python.exe tools_cli.py notebooklm add-source <notebook> --url https://... --title ...` — aceita URL HTTPS sem credenciais no query string.
- `.\.venv_tools\Scripts\python.exe tools_cli.py notebooklm add-source <notebook> --file <relatorio.md> --title ...` — apenas fontes em `docs/quant-lab/`, `research/quant_lab/reports/` ou `TRADING_TOOLS_CATALOG.md`; conteúdo com padrões de credenciais é recusado.
- `.\.venv_tools\Scripts\python.exe tools_cli.py notebooklm ask <notebook> <pergunta>` e `search` — consulta o notebook em nova conversa; preserva a resposta e referências retornadas.
- `.\.venv_tools\Scripts\python.exe tools_cli.py notebooklm publish <notebook> <relatorio.md>` / `verify-source <notebook> <source-id>` — publicação idempotente e validação de processamento.

O NotebookLM serve como memória e recuperação documental, não como banco transacional nem motor de backtest. Suas respostas não comprovam PnL. Pesquisas quantitativas continuam locais, com `tools/metrics.py`; resultados só são publicados após consolidação científica.

## Validação executada e pendente

Concluídos: versão/compatibilidade/licença verificadas; CLI e MCP instalados; PATH do usuário atualizado sem substituir entradas existentes; `nlm setup add codex` executado; Codex lista servidor habilitado; testes locais do adaptador cobrem idempotência, checagem de credenciais, catálogo, perguntas com citações e comandos CLI.

Pendentes até o login interativo: autenticação, plano/cotas reais, criação/reuso dos cinco notebooks, upload/processamento de fonte real, consulta citada e recuperação subsequente. No PowerShell, execute `& "$env:USERPROFILE\.local\bin\nlm.exe" login --storage protected` com a conta Google AI Pro desejada. Depois, reinicie o Codex para que o MCP reconheça o perfil e execute `.\.venv_tools\Scripts\python.exe tools_cli.py notebooklm status`, `init` e `seed`; preserve os arquivos locais até todos os hashes/fontes aparecerem no NotebookLM e uma pergunta recuperar conhecimento com citação. Só então descarte intermediários de pesquisa que a política temporária permite eliminar.

Referências: [upstream README e ressalvas](https://github.com/jacob-bd/gemini-notebook-mcp-cli), [licença MIT](https://github.com/jacob-bd/gemini-notebook-mcp-cli/blob/main/LICENSE), [guia CLI](https://github.com/jacob-bd/gemini-notebook-mcp-cli/blob/main/docs/CLI_GUIDE.md), [autenticação do CLI](https://github.com/jacob-bd/gemini-notebook-mcp-cli/blob/main/docs/AUTHENTICATION.md), [API Gemini Notebook](https://developers.google.com/notebook/docs), [OAuth](https://developers.google.com/notebook/docs/authentication), [MCP oficial](https://developers.google.com/notebook/docs/mcp), [cotas do preview](https://developers.google.com/notebook/docs/rate-limits).
