# Auditoria de higiene e seguranca — 2026-12-18

Atualizacao: a pendencia de reescrita foi posteriormente autorizada e tratada.
Consulte [a auditoria da reescrita](security-history-rewrite-20261218.md) para
o resultado atual; os numeros abaixo registram a primeira verificacao.

## Defeitos verificados e correcoes

1. Caminhos de perfis pessoais em documentos, resultados e gerador de relatorios:
   anonimizados; links produzidos pelo gerador da fase 2 agora sao relativos.
2. Endereco concreto da infraestrutura em instrucoes: substituido pelo alias SSH.
3. Consentimento local de ferramenta versionado: retirado do indice, preservado localmente.
4. Briefings temporarios de agentes com caminhos pessoais: retirados do indice.
5. Quatro CSVs de trades brutos versionados em `output/`: retirados do indice;
   metricas consolidadas preservadas. Reproduzir exige nova aquisicao/processamento.
6. Exclusoes insuficientes para chaves, bancos, credenciais, backups e estado local:
   regras adicionadas ao `.gitignore`.
7. Ausencia de bloqueio de conteudo sensivel no commit: scanner offline e hook
   adicionados. O hook examina os blobs exatos do indice, inclusive arquivos
   forcados com `git add -f`, e nao imprime valores encontrados.
8. Ausencia de verificacao na CI: workflow para scanner e testes adicionado.
9. Historico conserva dados removidos: auditoria de todos os blobs alcancaveis
   encontrou 215 alertas (205 caminhos pessoais, 7 enderecos da VM e 3 exemplos
   de credenciais ficticias), em 1.150 blobs. Os tres exemplos foram revisados
   como placeholders em `docs/onboarding.md`, agora substituidos por campos
   vazios e nomes de variaveis alinhados ao `.env.example`. Nenhum segredo real detectado pelas regras implementadas.
10. Onboarding usava nomes incorretos para as tres credenciais da KuCoin:
    alinhados ao `.env.example`, com valores vazios.

## Autocorrecao durante a verificacao

O scanner inicialmente acusou sua propria expressao de caminhos pessoais;
o padrao foi corrigido sem excluir o proprio scanner da verificacao. Tres
placeholders do onboarding foram revisados e substituidos por campos vazios.
A VM conservava quatro documentos/resultados nos caminhos anteriores ao
arquivamento; suas 16 ocorrencias adicionais foram anonimizadas com backup.
A primeira copia para Linux transportou CRLF da arvore Windows; o diff remoto
reprovou. A sincronizacao final usa os bytes normalizados do indice Git.

## Critica da abordagem

`.gitignore` nao protege arquivos rastreados, nao detecta segredos inseridos em
codigo e nao limpa historico. Um commit de limpeza tambem nao revoga credenciais.
Hooks locais podem ser ignorados, e CI executa depois do envio: habilitar protecao
de push e exigir a verificacao de CI no servidor continua sendo necessario para
uma barreira administrada. Este trabalho nao altera configuracoes do GitHub nem
faz push. O workflow sera executado quando enviado ao servidor.

O scanner e uma defesa por padroes, nao prova ausencia de qualquer segredo ou
informacao pessoal. Nao cobre todas as linguagens, formatos, ofuscacoes, dados
pessoais sem padrao reconhecivel, objetos inalcançaveis, copias externas ou
metadados pessoais de commits. Emails em exemplos de terceiros foram revisados
como exemplos de avaliacao; nao sao identificadores do operador.

O checkpoint Git conserva o estado anterior para rollback e, portanto, tambem
as informacoes antigas. Reescrever commits/tags e coordenar a limpeza de copias
remotas exige aprovacao especifica; nao e seguro declarar o historico limpo.
Se uma credencial real for identificada, revogar/rotacionar antes da expurgacao.

## Operacao das verificacoes

O scanner requer Python 3.9+ e Git. Na raiz, execute o arquivo
`scripts/security_scan.py` com o interpretador disponivel. A opcao `--staged`
verifica o indice; `--history` verifica blobs historicos e retorna erro se houver
achados. Os testes usam `unittest` e nao dependem da stack de trading.

O hook usa `core.hooksPath=.githooks`. Configuracao local nao acompanha clones;
cada clone precisa habilita-la. A CI cobre essa lacuna na revisao, mas nao bloqueia
o primeiro envio de um segredo. Nunca registrar valores sensiveis em relatorios.

## Checklist objetiva (sim/nao)

| Criterio | Resultado |
| --- | --- |
| Checkpoint criado antes das alteracoes? | Sim: tag `security-checkpoint-20261218` |
| Arvore rastreada sem achados nas regras do scanner? | Sim |
| Indice exato sem achados? | Sim |
| Ignorados continuam bloqueados mesmo quando forcados no indice? | Sim: teste de integracao |
| Exemplos seguros aceitos e amostras sinteticas bloqueadas? | Sim: 4 testes aprovados |
| JSON alterado e Python alterado passam validacao estatica? | Sim: 16 JSONs e 3 arquivos Python |
| Diff sem erros de whitespace? | Sim |
| Hook instalado e executavel no Git? | Sim: core.hooksPath e modo 100755 |
| Workflow de CI adicionado? | Sim |
| Historico inteiro livre de informacao pessoal detectada? | Nao: 212 ocorrencias historicas; mais 3 alertas de placeholders revisados |
| Ausencia absoluta de credenciais/informacao pessoal comprovada? | Nao: limite de qualquer deteccao por padroes |
| Protecao de push e obrigatoriedade de CI verificadas no GitHub? | Nao: configuracao remota fora desta alteracao local |
| Alteracoes sincronizadas e validadas na VM? | Sim: hashes, scanner de arvore/indice, 4 testes e diff aprovados |
| Ha servicos afetados que exigem reinicio? | Nao: alteracoes de higiene/documentacao/ferramentas; dashboard ja estava inativo |
| Commit criado e arvore de trabalho limpa? | Sim: conferido apos o commit na entrega |
