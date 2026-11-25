## Agent skills

### Issue tracker

Local markdown files under `.scratch/<feature-slug>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five canonical triage roles (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context (`GLOSSARY.md` and `docs/adr/` at the repo root). See `docs/agents/domain.md`.

## Workflow
The human starts these steps: /grill-with-docs, /openspec-propose, /openspec-apply-change, /code-review, /openspec-archive-change.
- Specs live only in OpenSpec (openspec/). Never use /to-spec, /implement or /shape-spec. Use /to-tickets and /implement-spec only for a change built as a task graph, and every ticket then cites its OpenSpec change path.
- Vocabulary: GLOSSARY.md. Use its terms in specs, code and tests. It holds vocabulary only, never specs.
- Conventions: agent-os/standards/index.yml. Load only the standards that match the files you touch.
- Build with the tdd skill. Test only at confirmed seams. Do not mock internal modules.
- Commit before review. Review runs in a fresh session: /code-review BASE openspec/changes/NAME. The OpenSpec folder is the spec; ignore issue references in commit messages.
- Bug fixes use diagnosing-bugs and tdd, with no OpenSpec change. Pure refactors set skip_specs: true.

## Skills

Before writing or changing any code, read and follow:
- `.agents/skills/ponytail/SKILL.md` (use the `ultra` level)
- `.agents/skills/karpathy-guidelines/SKILL.md`