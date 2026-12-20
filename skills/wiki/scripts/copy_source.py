#!/usr/bin/env python3
"""Copy one source into raw/ of an LLM wiki, under a name that cannot collide.

Usage: copy_source.py WIKI_ROOT SOURCE [--branch BRANCH]

Naming rule (one name = one source in one version, on every machine):
  raw/repos/<owner>/<repo>/<path>           a file on the remote default branch
  raw/repos/<owner>/<repo>@<branch>/<path>  a file that only another remote branch has
  raw/notes/<path>                          a note of the Obsidian vault in WIKI_NOTES_VAULT
  raw/home/<path from ~>                    any other file, also an untracked file in a repo

A repo file is copied from the remote ref after `git fetch`, never from the working tree.
Before a copy to a new name, the script looks for the same content in raw/ and reuses it.

Prints one JSON object: raw, origin, ref, status (new, updated, unchanged, reused), sha256.
"""

import argparse
import errno
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

NOTES_VAULT = "~/Library/Mobile Documents/iCloud~md~obsidian/Documents/notes"
MEDIA = {".webm", ".mp3", ".mp4", ".mov", ".m4a", ".wav", ".aac", ".flac", ".mkv", ".avi"}
REMOTE = re.compile(r"(?:github\.com[:/]|^[^:]+:)([^/]+)/([^/]+?)(?:\.git)?/?$")


def fail(message):
    print(f"copy_source.py: {message}", file=sys.stderr)
    sys.exit(2)


def warn(message):
    print(f"copy_source.py: note: {message}", file=sys.stderr)


def git(top, *args, check=True, text=True, timeout=60):
    result = subprocess.run(
        ["git", "-C", str(top), *args], capture_output=True, text=text, timeout=timeout
    )
    if check and result.returncode != 0:
        error = result.stderr if text else result.stderr.decode("utf-8", "replace")
        fail(f"git {' '.join(args)} failed in {top}: {error.strip()}")
    return result


def read_bytes(path):
    try:
        return path.read_bytes()
    except OSError as error:
        if error.errno == errno.EDEADLK:
            fail(f"iCloud has not downloaded {path}. Run: brctl download '{path}'")
        fail(f"cannot read {path}: {error}")


def real_spelling(path):
    path = path.expanduser().resolve()
    if sys.platform == "darwin" and path.exists():
        import fcntl

        fd = os.open(path, os.O_EVTONLY)
        try:
            path = Path(os.fsdecode(fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024)).rstrip(b"\0")))
        finally:
            os.close(fd)
    return path


def under(path, folder):
    try:
        return path.relative_to(folder)
    except ValueError:
        return None


def repo_identity(top):
    result = git(top, "remote", "get-url", "origin", check=False)
    if result.returncode != 0:
        return None
    match = REMOTE.search(result.stdout.strip())
    if not match:
        return None
    return match.group(1), match.group(2)


def default_ref(top):
    result = git(top, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD", check=False)
    if result.returncode == 0 and result.stdout.strip():
        return result.stdout.strip()
    result = git(top, "ls-remote", "--symref", "origin", "HEAD", check=False)
    for line in result.stdout.splitlines():
        if line.startswith("ref: refs/heads/"):
            return "origin/" + line.split()[1][len("refs/heads/"):]
    fail(f"cannot find the default branch of origin in {top}")


def ref_has(top, ref, relpath):
    return git(top, "cat-file", "-e", f"{ref}:{relpath}", check=False).returncode == 0


def from_repo(top, owner, repo, relpath, branch):
    """Return (name, content, origin, ref) for a repo file, or None for an untracked file."""
    fetch = git(top, "fetch", "--quiet", "origin", check=False, timeout=120)
    if fetch.returncode != 0:
        fail(f"git fetch failed in {top}; the copy needs network access to the remote")
    base = default_ref(top)
    ref = f"origin/{branch}" if branch else base
    if not ref_has(top, ref, relpath):
        if branch:
            fail(f"{ref} has no {relpath}")
        upstream = git(top, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", check=False)
        ref = upstream.stdout.strip() if upstream.returncode == 0 else ""
        if not ref.startswith("origin/") or not ref_has(top, ref, relpath):
            tracked = git(top, "ls-files", "--error-unmatch", relpath, check=False)
            if tracked.returncode == 0:
                fail(
                    f"{relpath} is not on the remote. Commit and push it first, "
                    "or pass --branch with the remote branch that has it"
                )
            return None
    branch_name = ref[len("origin/"):]
    commit = git(top, "rev-parse", ref).stdout.strip()
    content = git(top, "show", f"{ref}:{relpath}", text=False).stdout
    if ref == base:
        name = f"raw/repos/{owner}/{repo}/{relpath}"
    else:
        name = f"raw/repos/{owner}/{repo}@{branch_name.replace('/', '-')}/{relpath}"
    worktree = top / relpath
    if worktree.is_file() and worktree.read_bytes() != content:
        warn(f"the working tree differs from {ref}; the copy is the version of {ref}")
    origin = f"{owner}/{repo}@{commit}:{relpath}"
    return name, content, origin, branch_name


def from_file(source, home, notes):
    content = read_bytes(source)
    relative = under(source, home)
    if relative is None:
        fail(f"{source} is outside the home folder; copy it into raw/home/ by hand")
    origin = f"~/{relative.as_posix()}"
    in_notes = under(source, notes)
    if in_notes is not None:
        return f"raw/notes/{in_notes.as_posix()}", content, origin, None
    return f"raw/home/{relative.as_posix()}", content, origin, None


def find_same_content(raw, digest, skip):
    if not raw.is_dir():
        return None
    for path in sorted(raw.rglob("*")):
        if not path.is_file() or path == skip or path.name == ".gitkeep":
            continue
        if hashlib.sha256(path.read_bytes()).hexdigest() == digest:
            return path
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("wiki_root")
    parser.add_argument("source")
    parser.add_argument("--branch", help="remote branch that has the file (without origin/)")
    args = parser.parse_args()

    root = Path(args.wiki_root).expanduser().resolve()
    if not (root / "AGENTS.md").is_file():
        fail(f"{root} is not a wiki: it has no AGENTS.md")
    home = Path.home()
    notes = Path(os.path.expanduser(os.environ.get("WIKI_NOTES_VAULT", NOTES_VAULT)))
    source = real_spelling(Path(args.source))

    session_folders = (".pi/agent/sessions", ".claude/projects", ".codex/sessions")
    if any(under(source, (home / folder).resolve()) is not None for folder in session_folders):
        fail(f"{source}: session files are not a source because they can contain tokens")
    if not source.is_file():
        fail(f"{source} is not a file")
    if source.suffix.lower() in MEDIA:
        fail(f"{source.name} is audio or video, which is not a source")
    if under(source, root) is not None:
        fail(f"{source} is already inside the wiki")

    result = None
    top_result = subprocess.run(
        ["git", "-C", str(source.parent), "rev-parse", "--show-toplevel"],
        capture_output=True, text=True,
    )
    if top_result.returncode == 0:
        top = Path(top_result.stdout.strip())
        identity = repo_identity(top)
        if identity is not None:
            relpath = source.relative_to(top.resolve()).as_posix()
            result = from_repo(top, identity[0], identity[1], relpath, args.branch)
    if result is None:
        if args.branch:
            fail("--branch works only for a file in a Git repo with an origin remote")
        result = from_file(source, home, notes)

    name, content, origin, ref = result
    if ".." in Path(name).parts:
        fail(f"unsafe name {name}")
    digest = hashlib.sha256(content).hexdigest()
    target = root / name
    raw = root / "raw"

    if target.exists():
        if hashlib.sha256(target.read_bytes()).hexdigest() == digest:
            status = "unchanged"
        else:
            target.write_bytes(content)
            status = "updated"
    else:
        same = find_same_content(raw, digest, target)
        if same is not None:
            name = same.relative_to(root).as_posix()
            status = "reused"
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            status = "new"

    print(json.dumps({"raw": name, "origin": origin, "ref": ref, "status": status, "sha256": digest}))


if __name__ == "__main__":
    main()
