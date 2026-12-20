#!/usr/bin/env python3
"""Check an LLM wiki without an LLM. Exit 1 when it finds a fault.

Usage: lint_wiki.py [WIKI_ROOT]

A FINDING is a fault to fix. A NOTE is information, for example an origin
that is not on this machine. Only findings change the exit code.
"""

import errno
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_index import find_root, parse_frontmatter, render, wiki_pages  # noqa: E402

FOLDER_TYPE = {"sources": "source", "projects": "project", "topics": "topic"}
STATUSES = {"current", "provisional", "superseded"}
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
WIKILINK = re.compile(r"\[\[([^\]|#]*?)(?:#[^\]|]*?)?(?:\\?\|[^\]]*)?\]\]")
MDLINK = re.compile(r"\]\(([^)\s]+)\)")
FENCE = re.compile(r"```.*?```", re.S)
INLINE_CODE = re.compile(r"`[^`\n]*`")
REPO_ORIGIN = re.compile(r"^([^/@\s]+)/([^/@\s]+)@([0-9a-f]{7,40}):(.+)$")
SKIP_DIRS = {".git", ".obsidian", ".trash", "node_modules", ".venv", "venv", "__pycache__"}


class Report:
    def __init__(self):
        self.findings = []
        self.notes = []

    def finding(self, kind, where, text):
        self.findings.append(f"FINDING {kind} {where}: {text}")

    def note(self, kind, where, text):
        self.notes.append(f"NOTE {kind} {where}: {text}")


def as_list(value):
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        return [item for item in value if item.strip()]
    return []


def strip_code(text):
    return INLINE_CODE.sub("", FENCE.sub("", text))


def vault_files(root):
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in SKIP_DIRS]
        for filename in filenames:
            files.append(Path(dirpath) / filename)
    return files


def link_resolver(root, files):
    by_stem = {}
    by_name = {}
    for path in files:
        if path.suffix == ".md":
            by_stem.setdefault(path.stem.lower(), []).append(path)
        by_name.setdefault(path.name.lower(), []).append(path)

    def resolve(target):
        target = target.strip()
        if not target:
            return None
        if "/" in target:
            for candidate in (root / target, root / (target + ".md")):
                if candidate.is_file():
                    return candidate
            return None
        hits = by_stem.get(target.lower()) or by_name.get(target.lower())
        return hits[0] if hits else None

    return resolve


def check_pages(root, pages, report):
    names = {}
    aliases = {}
    fields_by_page = {}
    for path in pages:
        rel = path.relative_to(root).as_posix()
        fields, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
        names.setdefault(path.stem.lower(), []).append(rel)
        if fields is None:
            report.finding("frontmatter", rel, "missing or not valid")
            continue
        fields_by_page[path] = fields
        parts = path.relative_to(root / "wiki").parts
        expected = FOLDER_TYPE.get(parts[0]) if len(parts) > 1 else None
        if expected is None:
            report.finding("location", rel, "a page must be in wiki/sources, wiki/projects, or wiki/topics")
        elif fields.get("type") != expected:
            report.finding("frontmatter", rel, f"type must be '{expected}' in this folder")
        status = fields.get("status")
        if not isinstance(status, str) or status not in STATUSES:
            report.finding("frontmatter", rel, "status must be current, provisional, or superseded")
        if not DATE.match(str(fields.get("updated", ""))):
            report.finding("frontmatter", rel, "updated must be YYYY-MM-DD")
        summary = fields.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            report.finding("frontmatter", rel, "summary is missing")
        if fields.get("type") == "source":
            raws = as_list(fields.get("raw"))
            origins = as_list(fields.get("origin"))
            if not raws or not origins:
                report.finding("frontmatter", rel, "a source page needs 'raw' and 'origin'")
            elif len(raws) != len(origins):
                report.finding("frontmatter", rel, "'raw' and 'origin' must list the same number of items")
            if not DATE.match(str(fields.get("read", ""))):
                report.finding("frontmatter", rel, "read must be YYYY-MM-DD")
        page_aliases = fields.get("aliases", [])
        if isinstance(page_aliases, str):
            page_aliases = [page_aliases]
        for alias in page_aliases:
            aliases.setdefault(alias.strip().lower(), []).append(rel)

    for name, rels in names.items():
        if len(rels) > 1:
            report.finding("duplicate-name", ", ".join(rels), f"two pages named '{name}'; links are ambiguous")
    for alias, rels in aliases.items():
        owners = set(rels) | set(names.get(alias, []))
        if len(owners) > 1:
            report.finding("duplicate-alias", ", ".join(sorted(owners)), f"'{alias}' names more than one page")
    return fields_by_page


def check_links(root, pages, resolve, report):
    inbound = {path: 0 for path in pages}
    sources = list(pages)
    index = root / "index.md"
    if index.is_file():
        sources.append(index)
    for path in sources:
        rel = path.relative_to(root).as_posix()
        text = strip_code(path.read_text(encoding="utf-8"))
        targets = []
        for match in WIKILINK.finditer(text):
            if not match.group(1).strip():
                continue
            target = resolve(match.group(1))
            if target is None:
                report.finding("broken-link", rel, f"[[{match.group(1)}]]")
            else:
                targets.append(target)
        for match in MDLINK.finditer(text):
            link = match.group(1)
            if re.match(r"^[a-z][a-z0-9+.-]*:", link, re.I) or link.startswith("#"):
                continue
            target = (path.parent / unquote(link.split("#")[0])).resolve()
            if not target.exists():
                report.finding("broken-link", rel, f"({link})")
            else:
                targets.append(target)
        if path == index:
            continue
        for target in targets:
            if target in inbound and target != path:
                inbound[target] += 1
    for path, count in inbound.items():
        if count == 0:
            report.finding("orphan", path.relative_to(root).as_posix(), "no other page links to it")


def find_clone(owner, repo, cache):
    key = f"{owner}/{repo}".lower()
    if key in cache:
        return cache[key]
    cache[key] = None
    roots = os.environ.get("WIKI_REPO_ROOTS", "~/devel").split(":")
    for base in roots:
        base = Path(os.path.expanduser(base))
        if not base.is_dir():
            continue
        for dirpath, dirnames, _ in os.walk(base):
            depth = len(Path(dirpath).relative_to(base).parts)
            if ".git" in dirnames or (Path(dirpath) / ".git").is_file():
                url = subprocess.run(
                    ["git", "-C", dirpath, "remote", "get-url", "origin"],
                    capture_output=True, text=True,
                ).stdout.strip().lower()
                if url.endswith(f"/{key}") or url.endswith(f"/{key}.git") or url.endswith(f":{key}.git") or url.endswith(f":{key}"):
                    cache[key] = Path(dirpath)
                    return cache[key]
                dirnames[:] = []
                continue
            dirnames[:] = [name for name in dirnames if name not in SKIP_DIRS and not name.startswith(".")]
            if depth >= 3:
                dirnames[:] = []
    return None


def check_origins(root, fields_by_page, report):
    clones = {}
    for path, fields in fields_by_page.items():
        if fields.get("type") != "source":
            continue
        rel = path.relative_to(root).as_posix()
        raws = as_list(fields.get("raw"))
        origins = as_list(fields.get("origin"))
        if len(raws) != len(origins):
            continue
        ref = fields.get("ref") if isinstance(fields.get("ref"), str) and fields.get("ref") else "HEAD"
        for raw_value, origin in zip(raws, origins):
            check_origin(root, rel, raw_value, origin, ref, clones, report)


def check_origin(root, rel, raw_value, origin, ref, clones, report):
    copy = root / raw_value
    if not copy.is_file():
        report.finding("missing-raw", rel, f"{raw_value} does not exist")
        return
    if re.match(r"^https?://", origin):
        return
    match = REPO_ORIGIN.match(origin)
    if match:
        owner, repo, _, repo_path = match.groups()
        clone = find_clone(owner, repo, clones)
        if clone is None:
            report.note("origin-absent", rel, f"no clone of {owner}/{repo} on this machine")
            return
        shown = subprocess.run(
            ["git", "-C", str(clone), "show", f"origin/{ref}:{repo_path}"], capture_output=True
        )
        if shown.returncode != 0:
            report.note("origin-absent", rel, f"origin/{ref}:{repo_path} is not in {clone}")
        elif shown.stdout != copy.read_bytes():
            report.finding("origin-changed", rel, f"origin/{ref}:{repo_path} differs from {raw_value} (as of the last fetch in {clone})")
        return
    origin_path = Path(os.path.expanduser(origin))
    if not origin_path.is_file():
        report.note("origin-absent", rel, f"{origin} is not on this machine")
        return
    try:
        current = origin_path.read_bytes()
    except OSError as error:
        if error.errno == errno.EDEADLK:
            report.note("origin-evicted", rel, f"iCloud has not downloaded {origin}")
            return
        raise
    if current != copy.read_bytes():
        report.finding("origin-changed", rel, f"{origin} differs from {raw_value}")


def check_raw(root, report):
    raw = root / "raw"
    if not raw.is_dir():
        return
    by_digest = {}
    for path in sorted(raw.rglob("*")):
        if not path.is_file() or path.name in {".gitkeep", ".DS_Store"}:
            continue
        rel = path.relative_to(root).as_posix()
        parts = path.relative_to(raw).parts
        top = parts[0]
        valid = False
        if top == "repos":
            valid = len(parts) >= 4
        elif top in {"notes", "home", "assets"}:
            valid = len(parts) >= 2
        elif top == "clips":
            valid = len(parts) >= 2 and DATE.match(parts[-1][:10]) is not None
        if not valid:
            report.finding("raw-name", rel, "the name does not follow the naming rule of raw/")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        by_digest.setdefault(digest, []).append(rel)
    for rels in by_digest.values():
        if len(rels) > 1:
            report.finding("raw-duplicate", ", ".join(rels), "same content under two names")


def main(argv):
    root = find_root(argv[0] if argv else None)
    if not (root / "AGENTS.md").is_file():
        sys.exit(f"lint_wiki.py: {root} is not a wiki: it has no AGENTS.md")
    report = Report()
    pages = wiki_pages(root)
    files = vault_files(root)
    fields_by_page = check_pages(root, pages, report)
    check_links(root, pages, link_resolver(root, files), report)
    index = root / "index.md"
    if not index.is_file() or index.read_text(encoding="utf-8") != render(root):
        report.finding("stale-index", "index.md", "run build_index.py")
    check_origins(root, fields_by_page, report)
    check_raw(root, report)
    for line in report.findings + report.notes:
        print(line)
    print(f"{len(report.findings)} findings, {len(report.notes)} notes, {len(pages)} pages")
    return 1 if report.findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
