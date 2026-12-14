# AF-EGM — Engenharia de Agentes com Isolamento Cognitivo (Elephant–Goldfish)

> **Status:** APROVADO PARA INCORPORAÇÃO AO PLANO, NÃO IMPLEMENTADO/VERIFICADO NESTE DOCUMENTO  
> **Destino canônico sugerido:** `docs/requirements/egm.md` no repositório AgentFlow  
> **Escopo:** funcionalidade nativa e opcionalmente configurável, sem dependência de instalação do plugin EGM

## 1. Objetivo e atribuição

Incorporar ao AgentFlow uma metodologia de engenharia de software orientada por especificações persistentes, planejamento contextual, revisão cognitivamente independente, transferências estruturadas de contexto, validação baseada em evidências, revisões proporcionais ao risco e economia mensurável de contexto e tokens.

**Referências originais:**
- Repositório: https://github.com/google/elephant-goldfish-model
- Documentação: https://github.com/google/elephant-goldfish-model/blob/main/docs/index.md
- Arquitetura: https://github.com/google/elephant-goldfish-model/blob/main/docs/designs/architecture.md
- Protocolo de revisão: https://github.com/google/elephant-goldfish-model/blob/main/docs/designs/review.md
- Guia de uso: https://github.com/google/elephant-goldfish-model/blob/main/docs/getting_started.md

**Distinção de proveniência:** O EGM original utiliza Elephant para explorar problemas e elaborar especificações com conhecimento do projeto, e Goldfish para revisar artefatos com contexto inicial novo, independentemente da conversa de elaboração. As etapas formais de revisão de especificações, artefatos persistidos e decisões humanas fazem parte de sua implementação publicada. O uso do Goldfish para revisão de código integrada ao Git, níveis adaptativos de risco, execução autônoma e integrações ACR/ASE/ACP/ASD/CCG descritos neste documento são **adaptações nativas do AgentFlow**, não alegações de funcionalidades originais do EGM. O repositório é de código aberto sob a organização `google`, mas declara não ser produto Google oficialmente suportado.

## 2. Princípios inegociáveis

- Reutilizar orquestrador, WorkerPool, SubagentDispatcher, Code Review Engine, revisores adversariais, APL, ACR, ASE, CCG, ACP, ASD, Git-Aware Review, SharedContextRegistry, LiveEventBus, SQLite e checkpoints existentes; inventariar antes de alterar.
- Isolamento cognitivo é **isolamento de sessão e conteúdo**, não sandbox de sistema operacional. Não introduzir autenticação própria para CLI ou MCP stdio locais.
- Contexto de revisão deve ser montado por filtragem positiva na infraestrutura, não por um pedido textual para o modelo “ignorar” conteúdo indevido.
- Independência deve ser verificável: sessão nova, sem histórico do autor, sem reutilização de sessão/estado/memória contaminada. Se um provedor não permitir garantir isso, não rotular sua saída como revisão Goldfish independente; relatar capacidade indisponível e aplicar política proporcional ao risco.
- O mesmo código-fonte, requisitos, evidências e CCG podem ser consultados por ambos os papéis. O que não deve passar são interpretações não verificadas, autoavaliações, raciocínios intermediários ou histórico conversacional do autor.
- As decisões arquiteturais aprovadas pelo usuário continuam sob seu controle; revisões automatizadas não instituem novas homologações burocráticas. Apenas autorização externa indispensável ou riscos que não possam ser resolvidos com segurança exigem intervenção.
- Não criar novo plano mestre paralelo. Persistir requisitos em `docs/requirements/` e atualizar o registro canônico existente.

## 3. Diagnóstico AF-EGM-01

Auditar objetivamente as implementações e testes existentes e classificar cada item como `IMPLEMENTED`, `PARTIAL`, `MISSING` ou `CONFLICTING`, com arquivo/componente/teste como evidência:

1. inicialização do planejador e do executor; 2. seleção e montagem de contexto do worker; 3. instanciação de revisores e isolamento efetivo de sessões; 4. reutilização de IDs/sessões; 5. vazamento de histórico e autoavaliações; 6. artefatos e handoffs; 7. baseline/diffs staged, unstaged e arquivos novos; 8. resultados e findings persistidos; 9. controle ACR/APL de ferramentas; 10. ASE e memória; 11. reconstituição pós-interrupção; 12. tratamento de sessões opacas do provedor.

A matriz de aderência orienta o reaproveitamento. Inventário não é homologação e não deve interromper a implementação.

## 4. Papéis cognitivos

| Papel | Entradas | Responsabilidade | Restrições |
|---|---|---|---|
| Elephant (planejamento) | Requisitos, ADRs, histórico pertinente, CCG, documentação, riscos, decisões anteriores | Investigar, comparar alternativas, localizar reutilização, especificar, decompor e estabelecer critérios objetivos | Contexto recuperado seletivamente, não despejar todo o histórico |
| Executor (worker existente) | Especificação independente, aceites, referências, limites APL/ACR | Implementar, testar, registrar diffs, evidências e resultados | Não depender da conversa Elephant/usuário |
| Goldfish (revisor independente) | Artefato alvo, requisitos, código, baseline/diff, testes, evidências objetivas, ferramentas de leitura | Descobrir falhas e pressupostos sem viés do autor; emitir findings fundamentados | Sessão nova; não herdar conversas, conclusões preliminares, autoavaliações nem memórias específicas da autoria |
| Orquestrador | Estado global e políticas operacionais | Selecionar papéis, distribuir, persistir, reconciliar e limitar ciclos de correção | Nunca despejar globalmente seu próprio histórico na sessão Goldfish |

Os papéis reutilizam agentes e modelos compatíveis. Não criar um segundo motor de agentes ou um novo dispatcher.

## 5. AF-EGM-02 — Context Isolation Policy

Definir política versionada e aplicada no ponto efetivo de montagem do contexto. Compor um **allowlist** de artefatos verificáveis por papel e um **denylist** de classes sensíveis ao viés.

**Permitido ao Goldfish:** requisitos aprovados, critérios de aceitação, contratos públicos, ADRs formalizadas e suas justificativas quando relevantes, árvore/código do projeto, diffs Git da alteração (staged/unstaged/untracked pertinentes), resultados reproduzíveis de testes, saídas de ferramentas verificadas, análise de impacto CCG e evidências com proveniência.

**Não injetar na primeira revisão:** histórico do Elephant/Executor/Orquestrador, raciocínio interno de outros agentes, opiniões e vereditos não demonstrados, autodeclarações de qualidade do executor, findings prévios, memória especializada contaminada pela discussão da tarefa, resumos derivados desse material e caches compartilhados não filtrados.

Inspecionar a contaminação indireta por SharedContextRegistry, ASE memory, ACP/ASD, contexto recuperado do CCG, ferramentas, caches e retomada de sessões. O CCG deve fornecer fatos e referências, não interpretações do autor. Nas revisões focadas de correção, fornecer os findings relevantes como objetos verificáveis.

## 6. AF-EGM-03 — Context Handoff

Contrato interno versionado, compatível com ACP/ASD e com fallback íntegro, contendo:

- `task_id`, `run_id`, papel destinatário, identificador/versão da política de isolamento;
- objetivo, escopo, requisitos e aceites, restrições, referências a contratos/ADRs;
- referências a arquivos/símbolos CCG, geração do índice e proveniência;
- baseline Git, worktree/estado de alterações, evidências e digests;
- orçamento de contexto, capacidades selecionadas/permitidas, esquema e versão;
- indicadores de atualidade e estado de disponibilidade de fontes.

O handoff deve ser autossuficiente sem a conversa anterior, porém econômico: preferir referências verificáveis e recuperação sob demanda. Identificadores de APL são metadados, nunca substituem a autorização no ponto de execução.

## 7. AF-EGM-04/05 — Revisores de código e de especificações

**Revisão de especificações:** avaliar compreensão independente, consistência/contradições, riscos e duplicação, compatibilidade com arquitetura e código, dependências, verificabilidade dos critérios e prontidão. Selecionar um ou mais especialistas conforme risco; não exigir sempre a pipeline completa de cinco estágios do plugin original.

**Revisão de código:** evoluir Code Review Engine/Git-Aware Review para verificar comportamento, segurança, integridade de dados, regressões, contratos, arquitetura, testes, tratamento de falhas e duplicação. Evidência primária: código, diff verdadeiro, arquivos novos, testes executados, requisitos e CCG. Afirmação do executor não vale por prova.

**Finding tipado:** ID, categoria, severidade, confiança (separada da severidade), localização, evidência, descrição, impacto, recomendação e condição objetiva de resolução. Deduplicar sem ocultar divergências; preservar decisões e evidências.

A primeira análise de cada Goldfish deve ser independente; consolidação de múltiplos findings ocorre depois. Em revisões focadas, permitir o acesso aos findings que precisam ser verificados.

## 8. AF-EGM-06 — Política adaptativa de risco

- **Nível 0:** formatação, alterações textuais triviais; verificações básicas, sem revisor independente obrigatório.
- **Nível 1:** mudanças locais de baixo risco; testes pertinentes e revisão simplificada quando justificada.
- **Nível 2:** mudanças funcionais; especificação estruturada, testes e revisão Goldfish independente.
- **Nível 3:** migração, persistência, concorrência, segurança, autorização, contratos públicos, mudanças arquiteturais; análise contextual aprofundada, revisão prévia da especificação, impacto CCG quando disponível, revisão independente especializada e cenários críticos.

Utilizar superfície de impacto, complexidade, dados, dependências, reversibilidade, criticidade e probabilidade de regressão. Escalonar dinamicamente com base em evidências. Findings meramente estilísticos não bloqueiam entrega; riscos realmente críticos não podem ser silenciados por uma configuração de conveniência.

## 9. AF-EGM-07 — Ciclo autônomo e recuperável

`Elephant → Especificação persistida → Revisão prévia conforme risco → Executor → Testes → Goldfish independente → Findings → Correção pelo executor → Revisão focalizada → Conclusão por aceites`.

- Limitar iterações, detetar ausência de progresso, agrupar achados, distinguir risco residual de erro corrigível.
- Persistir estado, handoffs, sessões, findings e evidências no mecanismo existente de SQLite/checkpoint.
- Não transmitir histórico de execução na retomada de revisão Goldfish; sessão do revisor pode continuar apenas sua própria revisão se o provedor garantir isolamento.
- Se não houver revisor genuinamente independente, registrar `INDEPENDENT_REVIEW_UNAVAILABLE`, sem forjar cumprimento do requisito. Continuar tarefas que não dependam desse requisito e escalonar apenas quando o risco exigir.
- Preservar alterações Git do usuário; nenhum commit/push/merge automático.

## 10. AF-EGM-08/09 — Integrações

- **CCG:** Elephant consulta símbolos/dependências/impacto para planejar; Goldfish consulta o mesmo grafo com sua própria investigação e sem histórico do autor; validar frescor da geração e incluir mudanças não commitadas. Fallback convencional quando desabilitado.
- **ACR/APL:** atribuir capacidades mínimas por papel. Elephant lê e investiga; executor edita e testa; Goldfish deve preferencialmente operar em modo de leitura/inspeção, com operações controladas revalidadas pelo APL. Não prometer isolamento de CLIs que não exponham restrição verificável.
- **ASE:** perfis reutilizáveis `Elephant Architect/Frontend/Backend` e `Goldfish Security/Architecture/Performance/UI-UX/Testing/Database`, composição sem duplicar mecanismo de agentes; memória com evidências e filtros antiviés.
- **ACP/ASD:** mensagens tipadas, referências semânticas, orçamentos e recuperação sob demanda. Compactação não deve retirar fatos necessários para revisão independente.
- **Git Review:** usar baseline e diffs existentes, sem apagar staged/unstaged/untracked.

## 11. AF-EGM-10/11 — Observabilidade e métricas

Integrar ao LiveEventBus estados e eventos de planejamento, execução, review, correção, sessão, política de isolamento, classe de risco, volume de contexto, findings, evidências, decisões e duração. Omitir conteúdos sensíveis ou conversas privadas.

Medir, quando existirem dados: tokens por tarefa/papel, bytes transferidos, latência por etapa, findings válidos e duplicados, falsos positivos, defeitos antes/depois da implementação, regressões, ciclos e resolução. Diferenciar medições reais de estimativas, comparar fluxos equivalentes com/sem EGM quando possível. Não prometer economia de tokens sem benchmark.

## 12. Configuração

Adicionar parâmetros opcionais ao mecanismo de configuração existente: ativação EGM, classificação adaptativa, revisão de especificações, revisão de código, máximo de revisores, máximo de ciclos, orçamento de tokens, política de isolamento, especialização, critérios de conclusão, indisponibilidade de componentes. Sem segundo sistema de configuração, autenticação ou provedor imposto.

## 13. AF-EGM-12 — Testes e demonstração vertical

Cobertura mínima:

1. sessão Goldfish nova e ID distinto; 2. nenhum vazamento de histórico, inclusive via cache/memória/handoff/recuperação; 3. ferramenta não autorizada negada no ponto de utilização; 4. acesso correto a código, diffs e evidências; 5. handoff independente; 6. risco e escalonamento; 7. revisão de especificação; 8. revisão de código; 9. severidade/confiança; 10. deduplicação de findings; 11. correção e revisão focalizada; 12. limite de ciclos; 13. reinicialização/checkpoint; 14. Git uncommitted; 15. ausência de CCG/ACP/ASD; 16. regressões e compatibilidade com os revisores atuais.

**Teste de vazamento obrigatório:** inserir marcador sintético no histórico privado de Elephant/Executor e confirmar ausência em *todos* os materiais entregues ao Goldfish — prompts, handoff, ferramentas, memória, cache e estado restaurado. Se o provedor impossibilitar essa verificação, registrar a limitação e não alegar isolamento comprovado.

**Primeira entrega vertical:** projeto controlado → contexto Elephant → especificação persistida → executor independente → alteração em arquivo → testes → Goldfish com sessão nova e contexto filtrado → finding real → correção → revisão focalizada → validação final. Demonstrar conclusões por evidências e não por texto do agente.

## 14. Marcos e dependências

| ID | Marco | Observação |
|---|---|---|
| AF-EGM-01 | Inventário e matriz de aderência | Inspeção objetiva, sem gate |
| AF-EGM-02 | Isolamento cognitivo | Pré-requisito para afirmar review independente |
| AF-EGM-03 | Handoff estruturado | Reutilizar ACP quando operacional |
| AF-EGM-04 | Revisores adversariais | Reutilizar Code Review Engine |
| AF-EGM-05 | Revisão de especificações | Primeiro uso de Goldfish de design |
| AF-EGM-06 | Risco adaptativo | Configuração proporcional |
| AF-EGM-07 | Orquestração e correção | Ciclos finitos, persistentes |
| AF-EGM-08 | CCG, ACR e ASE | Integrações progressivas |
| AF-EGM-09 | ACP e ASD | Integrações progressivas |
| AF-EGM-10 | Observabilidade/recuperação | Reutilizar infraestrutura existente |
| AF-EGM-11 | Métricas e otimização | Somente ganhos medidos |
| AF-EGM-12 | Integração e documentação | Primeira entrega vertical e regressão |

**Sequenciamento:** Registrar AF-EGM na fonte canônica e backlog agora; não interromper a atual incorporação AF-CCG-08. Implementar base de isolamento/handoff e uma fatia vertical em paralelo apenas quando as dependências reais permitirem. Marcar critérios concluídos somente com evidência verificável.

## 15. Persistência e continuidade

- Reconciliar com `docs/requirements/index.md`, `docs/requirements/`, `docs/implementation-plan.md`, `docs/autonomous-platform-progress.md`, `AGENTS.md`, ADRs e backlog existente.
- Uma fonte canônica para cada requisito; história e checkpoints permanecem separados. Registrar fontes oficiais vs. decisões específicas do AgentFlow.
- Não recriar documentação, infraestrutura ou revisores existentes. Não integrar Orqen. Não modificar o checkout original do CCG.
- Preservar configurações globais, SQLite operacional, alterações Git e checkpoints. Nunca executar commit, push ou merge sem autorização.
- Seguir autonomamente com testes e entregas verticais, sem homologações formais ou pedidos repetidos de aprovação.

**Princípio:** Memória para compreender. Independência para questionar. Evidências para decidir. Autonomia para executar.
