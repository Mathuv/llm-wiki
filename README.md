# llm-wiki

The [`wiki`](skills/wiki/SKILL.md) skill uses Andrej Karpathy's "LLM Wiki" pattern. The wiki is a Git repo of Markdown files and also an Obsidian vault.
The skill works in pi, Claude Code, and Codex. It has three operations: `ask`, `ingest`, and `lint`.

## Install the skill

```bash
npx skills add Mathuv/llm-wiki -g -a universal --skill wiki -y
mkdir -p ~/.claude/skills
ln -s ~/.agents/skills/wiki ~/.claude/skills/wiki   # Claude Code reads only ~/.claude/skills
```

pi and Codex read `~/.agents/skills`.
`npx skills add` installs the skill in `skills/wiki/`. The pi extension and the tests stay in the repo.

### The `/wiki` command in pi

```bash
pi install git:github.com/Mathuv/llm-wiki
```

Then restart pi or run `/reload`.

Run `pi update --extensions` to update the command. Run `npx skills add Mathuv/llm-wiki -g -a universal --skill wiki -y` again to update the skill.

## The wiki skill

Requirements: `git`, `gh`, Python 3.9 or later (standard library only), [`qmd`](https://github.com/tobi/qmd), and Obsidian 1.12.7 or later with its CLI turned on (optional).

Optional: [`icm`](https://github.com/rtk-ai/icm), a memory for agents. The skill does not run it. An ICM memory can point to a wiki page, but an ingest never uses a memory as a source.

### Use

```text
/wiki ask [<wiki>] <question>
/wiki ingest [<wiki>] <source>
/wiki lint [<wiki>]
```

In pi, type the first letter of the operation or wiki name to get a suggestion. Press Tab after the wiki name to complete a path.
In Claude Code, `/wiki` shows the argument hint only.
In `pi -p`, use `/skill:wiki`. Print mode ends before the forwarded message runs.

### Create a new wiki

Each person keeps their own private wikis in `~/kb`, for example `~/kb/work`.

```bash
mkdir -p ~/kb
cp -R ~/.agents/skills/wiki/template ~/kb/work
cd ~/kb/work && git init -b main
# Fill the placeholders <name>, <owner>, <repo>, and the "This wiki" section in AGENTS.md and README.md.
# Replace <name> in web-clipper.json.
git add -A && git commit -m "docs(wiki): Start the work wiki."
gh repo create <you>/kb-work --private --source . --remote origin --push
```

Then open `~/kb/work` in Obsidian with "Open folder as vault", and add the `qmd` collection and the Web Clipper template as the wiki's `README.md` says.

### Files

- `SKILL.md`: the procedures for `ask`, `ingest`, and `lint`.
- `scripts/copy_source.py`: copies a source into `raw/` under a name that cannot collide across clones, branches, and machines.
- `scripts/build_index.py`: builds `index.md` from the page frontmatter.
- `scripts/lint_wiki.py`: checks links, orphans, frontmatter, aliases, the index, the raw copies, and their origins. Exits 1 on a finding.
- `template/`: the files of a new wiki. `template/web-clipper.json` is the Obsidian Web Clipper template that saves clips in `raw/clips/`.
- `extensions/wiki.ts`: the `/wiki` command for pi.
- `package.json`: the pi package manifest.

## Tests

Run the wiki script tests from the repo root:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```

Run the command tests with Node 22.18 or later:

```bash
node --test "tests/*.test.mjs"
```
