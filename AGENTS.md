# NextStage Skills — guia do repositório

Este arquivo é para **maintainers deste repositório**. Diz aos agents como trabalhar no catálogo de skills e no pacote harness.

Projetos consumidores recebem outro `AGENTS.md` — gerado a partir de `packages/harness/templates/AGENTS.md` quando rodam `npx @nextstage-brasil/harness`. Não copie regras de projeto consumidor para cá.

## Idioma

**Artefatos: somente inglês.** **Chat: idioma do humano** (português, se ele escrever em português).

Artefatos que devem ser escritos em inglês:

- `AGENTS.md`, `README.md` e todo outro arquivo markdown (exceto este).
- Instruções de skill (`SKILL.md`), references, checklists e scripts
- Mensagens de commit, descrições de PR e texto de issue
- Entregáveis gravados em arquivo ao trabalhar neste repositório

## Layout do repositório

```
skills/
├── <name>/             # Fonte canônica da skill (SKILL.md + references/, scripts/, evals/)
├── ns-harness/         # Skill base do harness (alwaysInstall)
└── _meta/              # Notas de migração
packages/harness/       # CLI @nextstage-brasil/harness (wizard de install, catálogo, templates)
.agents/skills/         # Skills só de maintainer (my-coder, my-reviewer, code-routing-diagram); .claude/skills é symlink para cá
.claude/rules/          # Regras de projeto para Claude Code
```

Skill ID = nome do diretório (`ns-coder`). Caminho de install: `skills/<name>/` — ver `skills/_meta/MIGRATION.md`.

Ver `README.md` para o catálogo de skills e instruções de install voltadas a usuários finais.

## Fluxo obrigatório para mudanças

Antes de alterar `skills/`, `packages/harness/`, `.agents/skills/` ou `.claude/rules/`, carregue a skill `my-coder` (`.agents/skills/my-coder/SKILL.md`) e siga até o fim, incluindo validação e review gate com `my-reviewer`.

- Rode as duas **na sessão atual**. Não abra subagente, sessão nova ou agent em background para elas.
- Perguntas e análises somente leitura não precisam desse fluxo.

## Criar ou editar uma skill

Antes de rascunhar ou alterar qualquer coisa em `skills/`, **leia e siga** a skill `skill-creator` do usuário:

`~/.agents/skills/skill-creator/SKILL.md`

Leia por esse caminho. Outra skill `skill-creator` listada pelo host (ex.: `anthropic-skills:skill-creator`) é outra versão e grava evals em outro formato.

Use para estrutura, frontmatter, description (triggering), recursos empacotados, evals e iteração. Salve skills de catálogo em `skills/<name>/` e atualize `packages/harness/templates/catalog.json` conforme as convenções abaixo.

- **Exemplo ≠ doutrina.** Caso de falha, incidente ou exemplo dado pelo humano pode motivar a mudança e pode aparecer só em `evals/`. Nunca grave as strings desse exemplo, checklist de camadas, nomes de produto ou frases de chat em `SKILL.md` / `references/`. Generalize para a classe primeiro. Se a regra não se sustenta sem o exemplo, a regra não está pronta.

### Convenções (resumo)

| Item                   | Regra                                                                                            |
| ---------------------- | ------------------------------------------------------------------------------------------------ |
| Diretório              | `skills/<kebab-case-name>/`                                                                      |
| Frontmatter `name`     | Deve bater com o nome do diretório                                                               |
| `SKILL.md`             | Menos de 500 linhas; workflow no body, detalhes em `references/`                                 |
| Templates / checklists | `references/`                                                                                    |
| Scripts                | `scripts/`                                                                                       |
| Evals                  | `evals/evals.json` — 2–3 prompts realistas                                                       |
| Acoplamento harness    | Declare `depends: ns-harness` ao referenciar `./skills/ns-harness/`                              |
| Catálogo               | Adicione ou atualize `depends` em `packages/harness/templates/catalog.json` para cada skill nova |

Regras completas de migração e caminhos: `skills/_meta/MIGRATION.md`.

## Pacote harness

`packages/harness/` publica `@nextstage-brasil/harness`. Ao mudar comportamento de install, presets ou scaffolding:

- Mantenha `templates/catalog.json` sincronizado com `skills/` (validado pelo CI).
- O `AGENTS.md` do consumidor é gerado por `packages/harness/src/generateAgentsMd.js` (`harness agents-md`) — mantenha esse gerador alinhado com `ns-harness` → `references/agents-md/`. Não edite à mão um `AGENTS.md` de consumidor neste repo.
- Rode `npm test` em `packages/harness` antes de abrir um PR.

Ver `packages/harness/README.md` para flags da CLI e release notes.

## Validação

CI (`.github/workflows/validate-skills.yml`) roda em mudanças sob `skills/` e `packages/harness/`:

- Sem referências legacy a `_shared` ou `harness-init`
- Skill `ns-harness` presente
- References do harness declaram `depends` no frontmatter
- Catálogo bate com diretórios de skill (`node packages/harness/scripts/validate-catalog.js`)
- Smoke tests da CLI harness
- Testes dos scripts do homologador, em Python 3.9 e 3.12 (job `qa-homologation-tests`). Mesmo comando local: `python3 -m unittest discover -s skills/ns-qa-homologation/scripts/tests -p 'test_*.py'`. Arquivo de teste novo precisa do prefixo `test_` para entrar.

Rode o validador de catálogo localmente antes de push ao adicionar ou renomear skills.

## Skills de projeto só de maintainer

Skills sob `.agents/skills/` guiam trabalho **neste repositório** apenas. **Não** entram em `catalog.json` e **não** são instaladas pelo harness. `my-coder` e `my-reviewer`: ver **Fluxo obrigatório para mudanças**. `code-routing-diagram`: atualize o Mermaid de code routing depois de mudar routing nas skills `ns-code-`\*.

## Sinal de conclusão

Quando a tarefa estiver totalmente concluída, termine a resposta final exatamente com `Fatto!` para o humano saber que o trabalho terminou (não mid-step / waiting).
