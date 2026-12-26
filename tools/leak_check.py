"""The leak check that must pass before every push.

Checks every commit reachable from the given revisions, so also files that a
later commit deleted:
  1. each path that was ever committed is listed in tools/allowed_files.txt
  2. gitleaks finds no secret in any file version, commit message or tag

Findings name the rule and the place, never the secret itself.

Usage: python -I -B tools/leak_check.py [REVISION ...]     (default: HEAD)
       python -I -B tools/leak_check.py --pre-push         (from the git hook)

Exit codes: 0 clean, 1 findings, 2 the check could not run.
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ALLOWED = "tools/allowed_files.txt"
EXCEPTION = "finding:"
INSTALL = "go install github.com/zricethezav/gitleaks/v8@v8.30.1"
GITLINK = "160000"
LEAKS_FOUND = 3  # gitleaks uses 1 for its own errors too, so ask for another code


class CannotCheck(Exception):
    pass


def git(*args, stdin=None):
    env = {**os.environ, "GIT_NO_REPLACE_OBJECTS": "1"}
    done = subprocess.run(["git", *args], input=stdin, capture_output=True, env=env)
    if done.returncode:
        raise CannotCheck(f"git {args[0]}: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def find_gitleaks():
    suffix = ".exe" if os.name == "nt" else ""
    in_go = pathlib.Path.home() / "go" / "bin" / f"gitleaks{suffix}"
    found = shutil.which("gitleaks") or (str(in_go) if in_go.is_file() else None)
    if not found:
        raise CannotCheck(f"gitleaks is not installed. Run: {INSTALL}")
    return found


def read_objects(ids):
    """Yields (id, content) for each git object."""
    data = git("cat-file", "--batch", stdin="".join(f"{i}\n" for i in ids).encode())
    at = 0
    for wanted in ids:
        end = data.index(b"\n", at)
        header = data[at:end].split()
        if len(header) != 3:
            raise CannotCheck(f"git object {wanted} is missing")
        size = int(header[2])
        yield wanted, data[end + 1:end + 1 + size]
        at = end + 1 + size + 1


def committed_files(commits):
    """Returns {(path, blob id): commit} for every file version in the commits."""
    raw = git("diff-tree", "--stdin", "-m", "--root", "-r", "-z", "--no-renames",
              "--raw", "--no-abbrev", stdin="".join(f"{c}\n" for c in commits).encode())
    files = {}
    commit = None
    parts = iter(raw.split(b"\0"))
    for part in parts:
        if part.startswith(b":"):
            _, mode, _, blob, status = part[1:].decode().split()
            path = next(parts).decode(errors="backslashreplace")
            if status != "D":
                files[path, None if mode == GITLINK else blob] = commit
        elif part:
            commit = part.decode().strip()
    return files


def read_allowed(tip):
    """Reads the list from the commit itself, not from the working folder."""
    try:
        text = git("show", f"{tip}:{ALLOWED}").decode()
    except CannotCheck:
        raise CannotCheck(f"commit {tip[:12]} has no {ALLOWED}. "
                          "Merge the main branch into yours first.") from None
    lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in lines if line and not line.startswith("#")]
    exceptions = {line[len(EXCEPTION):] for line in lines if line.startswith(EXCEPTION)}
    return {line for line in lines if not line.startswith(EXCEPTION)}, exceptions


def as_text(content):
    """Makes text in images, UTF-16 files and other binaries visible to gitleaks."""
    if content[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return content.decode("utf-16", errors="replace").encode()
    if b"\0" in content:
        return re.sub(rb"[^\t\r\n\x20-\x7e]+", b"\n", content)
    return content


def scan(contents):
    """Runs gitleaks and returns [(object id, rule, line)]."""
    gitleaks = find_gitleaks()
    # A made-up token that gitleaks must find. If it does not, its silence about
    # the real files means nothing. Joined here so that this file stays clean.
    canary = "ghp_" + "x7Kq2mW9vR4tY8bN3cJ6" + "hF5dS1gL0pZaQeUi"
    # A settings file or variable on this computer must not weaken the check.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GITLEAKS_")}
    with tempfile.TemporaryDirectory() as temp:
        # Named by id, because gitleaks skips some file names, such as lock files.
        folder = pathlib.Path(temp, "objects")
        folder.mkdir()
        (folder / "canary").write_text(canary, encoding="ascii")
        for name, content in contents:
            (folder / name).write_bytes(as_text(content))
        report = pathlib.Path(temp, "report.json")
        done = subprocess.run(
            [gitleaks, "dir", str(folder), "--redact=100", "--ignore-gitleaks-allow",
             "--no-banner", "--log-level=error", f"--exit-code={LEAKS_FOUND}",
             "--report-format=json", f"--report-path={report}"],
            cwd=temp, env=env, capture_output=True)
        if done.returncode != LEAKS_FOUND:
            raise CannotCheck("gitleaks failed or did not find the test token: "
                              + done.stderr.decode(errors="replace").strip())
        found = [(pathlib.PurePath(f["File"].replace("\\", "/")).name, f["RuleID"], f["StartLine"])
                 for f in json.loads(report.read_text(encoding="utf-8"))]
    if not any(name == "canary" for name, _, _ in found):
        raise CannotCheck("gitleaks did not find the test token")
    return sorted({f for f in found if f[0] != "canary"})


def check(revision):
    """Returns the problems in everything that is reachable from the revision."""
    tip = git("rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}").decode().strip()
    allowed, exceptions = read_allowed(tip)
    commits = git("rev-list", tip).decode().split()
    files = committed_files(commits)

    problems = {f"not in {ALLOWED}: {path!a} (commit {commit[:12]})"
                for (path, _), commit in files.items() if path not in allowed}

    places = {}
    for (path, blob), commit in files.items():
        if blob:
            places.setdefault(blob, f"{path!a} (commit {commit[:12]})")
    for commit in commits:
        places[commit] = f"message of commit {commit[:12]}"
    # An annotated tag has a message of its own, and can point to another tag.
    tag = git("rev-parse", "--verify", "--end-of-options", revision).decode().strip()
    while git("cat-file", "-t", tag).strip() == b"tag":
        places[tag] = f"message of tag {tag[:12]}"
        tag = git("cat-file", "tag", tag).split(b"\n", 1)[0].split()[1].decode()

    for name, rule, line in scan(read_objects(list(places))):
        if f"{rule}:{name}" not in exceptions:
            problems.add(f"possible secret, rule {rule}: {places[name]}, line {line}, object {name}")
    print(f"{revision}: {len(commits)} commits, {len(files)} file versions, {len(problems)} problems")
    return problems


def pushed_revisions():
    """Reads what git tells a pre-push hook. A deleted branch has an all-zero id."""
    ids = [line.split()[1] for line in sys.stdin.read().splitlines()]
    return [i for i in ids if i.strip("0")]


def main(args):
    if args != ["--pre-push"] and any(a.startswith("-") for a in args):
        print(__doc__)
        return 0 if args in (["-h"], ["--help"]) else 2
    revisions = pushed_revisions() if args == ["--pre-push"] else args or ["HEAD"]
    try:
        if git("rev-parse", "--is-shallow-repository").strip() == b"true":
            raise CannotCheck("this clone has no full history. Run: git fetch --unshallow")
        problems = sorted(set().union(*(check(r) for r in dict.fromkeys(revisions))))
    except CannotCheck as error:
        print(f"LEAK CHECK COULD NOT RUN: {error}", file=sys.stderr)
        return 2
    for problem in problems:
        print(f"  {problem}", file=sys.stderr)
    if problems:
        print("LEAK CHECK FAILED. See docs/LEAK_CHECK.md for what to do.", file=sys.stderr)
        return 1
    print("Leak check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
