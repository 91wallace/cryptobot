---
name: ui-icon-standards
description: Padroniza o uso de icones de interface (Lucide e Iconify) na geracao de codigo frontend. Use sempre que o usuario pedir para criar ou editar componentes de UI, paginas web, dashboards, telas mobile ou layouts em React, React Native, Next.js, Electron, HTML ou Tailwind CSS.
---

# UI Icon Standards

Garante o uso consistente de icones de interface em projetos web, desktop e mobile, evitando nomes de icones inexistentes, SVGs inline extensos ou mistura de bibliotecas no mesmo código.

## When to Use

- Criacao ou refatoracao de interfaces, dashboards, botoes, menus e modais.
- Geracao de componentes em React, Next.js, Electron ou React Native.
- Prototipacao de paginas em HTML puro ou com Tailwind CSS via CDN.
- Qualquer solicitacao de frontend onde icones melhorem a navegacao ou o feedback visual.

## Steps

### 1. Selecione a Biblioteca pelo Ambiente

Escolha apenas uma abordagem conforme a stack do código gerado:

- **React / Next.js / Electron:** Use `lucide-react` como padrao absoluto. Para logotipos de marcas ou tecnologias que nao existem no Lucide (ex: WhatsApp, Google, Discord, Pix), use `@iconify/react` com os prefixos `simple-icons:` ou `logos:`.
- **HTML Puro / Protótipos em Arquivo Único:** Use o Web Component do Iconify (`<iconify-icon icon="lucide:nome"></iconify-icon>`) carregando o script `https://code.iconify.design/iconify-icon/2.1.0/iconify-icon.min.js` no `<head>`.
- **React Native:** Use `lucide-react-native` junto com `react-native-svg`.

### 2. Aplique Nomenclatura Verificada (Anti-Alucinacao)

Use a nomenclatura atualizada do Lucide (PascalCase para componentes React, kebab-case para Iconify). Atente-se aos nomes que mudaram em versoes recentes do Lucide:

- Edicao: `Pencil`, `SquarePen` ou `FilePen` (evite `Edit`, `Edit2` ou `Edit3`).
- Exclusao: `Trash2` ou `Trash`.
- Carregamento/Loading: `Loader2` com a classe `animate-spin`.
- Fechar/Cancelar: `X` ou `CircleX`.
- Confirmar/Sucesso: `Check`, `CheckCircle2` ou `CircleCheck`.
- Alerta/Erro: `AlertTriangle` (ou `TriangleAlert`) e `AlertCircle` (ou `CircleAlert`).
- Configuracoes: `Settings` ou `SlidersHorizontal`.
- Usuario/Perfil: `User`, `Users` ou `UserCircle`.
- Busca: `Search`.
- Menu: `Menu`, `MoreVertical` (ou `EllipsisVertical`) e `MoreHorizontal` (ou `Ellipsis`).
- Setas/Navegacao: `ChevronRight`, `ChevronDown`, `ArrowRight`, `ExternalLink`.
- Visibilidade/Senha: `Eye` e `EyeOff`.

### 3. Padronize a Estilizacao e Acessibilidade

Estilize de forma consistente usando utilitarios do Tailwind CSS (quando aplicavel):

- **Dimensionamento:** Use a classe utilitaria unificada `size-*` (ex: `className="size-4"` para botoes compactos, `size-5` para inputs e menus, `size-6` para cabecalhos) em vez de declarar `w-*` e `h-*` separados.
- **Alinhamento em Botoes:** Em containers flex (`inline-flex items-center gap-2`), adicione `shrink-0` no icone para evitar que ele seja esmagado caso o texto quebre linha.
- **Cores:** Mantenha a heranca de cor automatica (`currentColor`) controlando a cor pelo elemento pai (ex: `text-slate-400 hover:text-slate-100`).
- **Acessibilidade:** Em botoes que possuem apenas icone (sem texto visivel), adicione `aria-label="Acao do botao"` no elemento `<button>`.

### 4. Regra de Fallback Seguro

Se o contexto exigir um conceito muito especifico e houver dúvida se o icone existe no pacote `lucide`:

1. Substitua imediatamente por um equivalente semântico garantido: `Box` (objeto/produto), `Sparkles` (IA/automacao/destaque), `Layers` (categorias/estrutura), `Activity` (status/monitoramento), `FileText` (documento/relatório) ou `CircleDot` (item generico).
2. Caso utilize a API do Iconify dinamicamente em scripts ou ferramentas, consulte `https://api.iconify.design/search?query={termo}&prefix=lucide&limit=5` para validar o nome exato antes de injetar no código.

## Gotchas

- **Evite SVGs inline manuais:** Nao gere tags `<svg><path d="..."/></svg>` longas diretamente no código, a menos que o usuário peca explicitamente um SVG puro sem dependencias. Isso economiza tokens e mantém o código limpo.
- **Nao misture pacotes de UI:** Nao importe `react-icons` (`fa`, `md`, `io`) junto com `lucide-react` no mesmo projeto. Use o Iconify (`@iconify/react`) apenas quando precisar de logotipos de marcas (`simple-icons:*`).
- **Web Component no HTML:** Ao usar `<iconify-icon>`, lembre-se de que ele se comporta como `inline-block`. Para alinhar perfeitamente ao centro de um botao flex, adicione `class="text-lg leading-none"` ou defina `width` e `height` diretamente no componente.
