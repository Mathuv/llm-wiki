# The <name> wiki

An LLM wiki after Andrej Karpathy's "LLM Wiki" pattern. An agent (pi, Claude Code, or Codex) with the `wiki` skill writes the pages. You read them in Obsidian, review each diff, and commit.

- `raw/`: copies of the sources. `wiki/`: the pages. `AGENTS.md`: the rules of this wiki.
- `index.md`: the list of all pages, built by a script. `log.md`: what changed, and when.

## Set up on a machine

1. Clone: `gh repo clone <owner>/<repo> ~/kb/<name>`
2. Obsidian: "Open folder as vault", then select `~/kb/<name>`.
3. The skill, once for each machine:

   ```bash
   npx skills add Mathuv/llm-wiki -g -a universal --skill wiki -y
   mkdir -p ~/.claude/skills
   ln -s ~/.agents/skills/wiki ~/.claude/skills/wiki   # for Claude Code
   pi install git:github.com/Mathuv/llm-wiki            # the /wiki command in pi
   ```

4. Search, once for each wiki:

   ```bash
   qmd --index llm-wiki collection add ~/kb/<name>/wiki --name <name> --mask "**/*.md"
   qmd --index llm-wiki context add qmd://<name> "<purpose of this wiki>"
   qmd --index llm-wiki update
   ```

5. Web Clipper, once for each browser: in its settings, General, add the vault `<name>`. Then open Templates, click Import, and select `~/kb/<name>/web-clipper.json`. The template "Wiki <name>" saves each clip in `raw/clips/` of this wiki. Commit a new clip before you ingest it.

## Use

| Agent | Example |
|---|---|
| pi | `/skill:wiki ingest <name> ~/path/to/source.md` |
| Claude Code | `/wiki ask <name> What is our release process?` |
| Codex | `Use the wiki skill: lint <name>` |

After an ingest, read the changed pages in Obsidian. Check `git diff` for secrets. Use `git status --short --untracked-files=all` to list each new file in `raw/`. Read each of these files before you commit. A copied file can contain a secret. Then run `git commit` and `git push`.

## Decision: Git is the only sync of this wiki

- **Context:** a folder that two sync tools write gets conflicts. The Obsidian help warns that a third-party sync together with Obsidian Sync can lead to "duplicate or corrupted files". iCloud also removes the local content of files, and agents then cannot read them.
- **Decision:** this wiki syncs only with Git and its private GitHub remote. It is never inside iCloud Drive, Dropbox, or a similar folder, and never connected to Obsidian Sync.
- **Consequences:** each machine clones the repo. You pull before an ingest and push after your review. Obsidian on a phone needs a Git app; reading on GitHub works without one.
