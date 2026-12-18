# Reescrita autorizada do historico — 2026-12-18

O operador autorizou explicitamente a reescrita apos a auditoria de higiene.
O historico local foi reescrito com `git-filter-repo` 2.47.0, primeiro em um
mirror isolado e depois no repositorio de trabalho. A arvore da revisao atual
permaneceu identica antes/depois da transformacao.

## O que foi removido

- Os 14 caminhos privados/brutos identificados na auditoria, em todas as revisoes.
- Caminhos pessoais e endereco concreto da VM nos blobs e mensagens.
- Tres placeholders de credenciais do onboarding historico, substituidos por
  valores vazios.
- Identidades de autor, committer e tagger, normalizadas para CryptoBot e email
  generico noreply; trailers de coautoria tambem foram anonimizados.

Branches locais, referencias de acompanhamento e tags foram remapeadas; os
checkpoints Git agora apontam para versoes igualmente sanitizadas. Os bundles
originais ficam fora do repositorio, em diretorios restritos da conta, para
recuperacao. Esses backups conservam informacoes antigas e nao devem ser enviados
ao GitHub nem anexados a relatorios. Sao a excecao deliberada de recuperacao;
nao sao datasets de pesquisa mantidos para reutilizacao.
Arquivos `.bundle` tambem sao ignorados e bloqueados pelo scanner, inclusive
se adicionados a forca, para evitar a reintroducao do historico original.

## Verificacoes e falhas da abordagem anterior

O scanner anterior de historico examinava somente conteudo de blobs. Isso podia
deixar passar um arquivo privado sem conteudo reconhecivel e mensagens de
commit. Agora tambem verifica caminhos historicos excluidos e metadados. Um
quinto teste de integracao cria e apaga um arquivo privado e confirma que o
historico continua sendo bloqueado. A CI passa a buscar o historico completo
e executar essa auditoria, alem de examinar a arvore atual.

Na VM existe um stash com linhagem adicional. Seu historico exige transformacao
independente, com backup do bundle, indice e diff pendente. A aplicacao troca
referencias via transacao Git e preserva os bytes do indice e os arquivos de
execucao; reflogs antigos sao expirados e objetos inacessiveis sao coletados.
O reflog do stash atual e recriado com mensagem e identidade genericas para que
ele continue acessivel por `git stash list`, alem de permanecer recuperavel no
bundle externo.

O GitHub deve receber somente a substituicao de `main`, protegida por lease do
hash remoto observado. Isso evita sobrescrever um commit remoto concorrente;
nao se utiliza push irrestrito de todas as referencias.

## Checklist de entrega

| Criterio | Sim ou nao |
| --- | --- |
| Autorizacao explicita para reescrever recebida? | Sim |
| Bundles originais externos criados e verificados? | Sim |
| Backup local protegido por ACL e backup remoto por diretorio privado? | Sim |
| Transformacao ensaiada antes da aplicacao local? | Sim |
| Arvore atual preservada pela reescrita? | Sim |
| Historico local sem achados nas regras implementadas? | Sim: 1.149 blobs auditados apos a transformacao |
| Autores e committers de todas as referencias locais anonimizados? | Sim |
| Cinco testes de seguranca aprovados? | Sim |
| Historico e stash da VM sanitizados sem perder o indice? | Sim: 1.090 blobs auditados, indice preservado byte a byte e stash acessivel |
| GitHub atualizado com lease e conferido por clone novo? | Sim: HEAD exato, identidades anonimizadas, fsck e 1.152 blobs sem achados |
| Arvore final limpa e documentos sincronizados? | Sim: conferido novamente apos o commit final |
| Todas as copias externas e caches comprovadamente apagados? | Nao |
| Ausencia absoluta de todo tipo de segredo comprovada? | Nao |

## Limites

Reescrever referencias nao apaga clones de terceiros, forks, caches do provedor,
referencias internas de pull requests ou os bundles de recuperacao. Objetos
antigos ainda podem estar acessiveis por hash no provedor. Nao foi solicitada
remocao de caches ao suporte. Se uma credencial real for descoberta, ela precisa
ser revogada mesmo depois da reescrita. A deteccao continua baseada em padroes.
Protecao de push e exigencia administrativa de CI no GitHub permanecem sem
configuracao nesta tarefa.
