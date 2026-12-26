"""Ask an AI program that is installed on this computer. One call for one click of the owner, no tools, never repeated by itself.

Off, unless the settings file names a program for an agent: "run": "codex" or "run": "gemini".
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from core import HubError, need

LIMIT = 27_000      # bytes: Windows allows about 32,000 characters on a command line
PLACES = {"codex": "OpenAI, through the Codex program on this computer and your own account",
          "gemini": "Google, through the Gemini program on this computer and your own account"}
KEEP = {"SYSTEMROOT", "COMSPEC", "WINDIR", "PATH", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME", "HOMEDRIVE", "HOMEPATH", "TEMP", "TMP", "PATHEXT",
        "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "USERNAME", "OS", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS",
        "USER", "LOGNAME", "TMPDIR", "CODEX_HOME", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"}      # Linux: the last two lead to the keyring that holds the sign-in
SHARED = ("/opt/homebrew/bin", "/usr/local/bin")        # Homebrew and npm. A page that was not started from a terminal often has no such folder in its PATH


def find(kind):
    """The command that starts the program, or None."""
    name = "codex" if kind == "codex" else "agy"        # the Gemini program is Google's Antigravity CLI
    if os.name == "nt":
        name, home = name + ".exe", Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        known = sorted((home / "OpenAI" / "Codex" / "bin").glob("*/codex.exe"), key=lambda p: p.stat().st_mtime, reverse=True) if kind == "codex" else [home / "agy" / "bin" / name]
    else:
        known = [Path(folder) / name for folder in (Path.home() / ".local" / "bin", *SHARED)]
    # Codex: the PATH first. Gemini: the installer's own folder first, because other programs are called agy too.
    places = [name, *map(str, known)] if kind == "codex" else [*map(str, known), name]
    path = next((found for found in map(shutil.which, places) if found and os.path.isabs(found)), None)
    return [path] if path else None


def _run(command, folder, seconds, given=b"", failed="PROGRAM_FAILED"):
    environment = {name: value for name, value in os.environ.items() if name.upper() in KEEP}       # no other secrets of this account
    environment["PATH"] = os.pathsep.join(filter(None, (environment.get("PATH"), os.path.dirname(command[0]))))      # an npm program needs the node beside it
    try:
        done = subprocess.run(command, cwd=folder, env=environment, input=given, capture_output=True, timeout=seconds, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise HubError("PROGRAM_TIME") from None
    except OSError as error:
        raise HubError("PROGRAM_FAILED", type(error).__name__) from None
    need(done.returncode == 0, failed, f"exit {done.returncode}")
    return done


def ask(kind, text):
    """(the program's words, tokens or None). It runs in an empty folder, without tools and without access to files."""
    program = find(kind)
    need(program, "NO_PROGRAM", kind)
    need(len(text.encode("utf-8")) <= LIMIT, "TOO_LONG")
    with tempfile.TemporaryDirectory(prefix="agenthub-run-", ignore_cleanup_errors=True) as folder:
        if kind == "codex":
            known = _run([*program, "login", "status"], folder, 15, failed="PROGRAM_SIGN_IN")
            need(b"ChatGPT" in known.stdout + known.stderr, "PROGRAM_SIGN_IN", kind)
            done = _run([*program, "exec", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config", "--no-subagents", "--sandbox", "read-only", "-c", 'web_search="disabled"',
                         "-c", "features.shell_tool=false", "-c", 'model_reasoning_effort="low"', "--json", "-"], folder, 125, text.encode("utf-8"))
        else:
            _run([*program, "login", "--status"], folder, 15, failed="PROGRAM_SIGN_IN")
            own = Path.home() / ".gemini" / "antigravity-cli" / "settings.json"
            rules = json.loads(own.read_bytes()).get("permissions", {}) if own.is_file() else {}
            deny = rules.get("deny", []) + [name + "(*)" for name in ("command", "read_file", "write_file", "read_url", "execute_url", "mcp")]
            done = _run([*program, "--no-server", "--sandbox", "--mode", "plan", "--settings", json.dumps(dict(permissions=dict(allow=[], ask=rules.get("ask", []), deny=deny)), separators=(",", ":")),
                         "--disable-slash-commands", "--model", "gemini-helium-low", "--output-format", "stream-json", "--print-timeout", "110s", "--print", text], folder, 125)
    return _words(kind, done.stdout)


def _words(kind, raw):
    """The last words of the program, from its list of events."""
    said, tokens = None, None
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if kind == "codex":
            item, used = event.get("item") or {}, event.get("usage") or {}
            if event.get("type") == "item.completed":
                need(item.get("type") not in ("command_execution", "mcp_tool_call", "file_change", "web_search"), "PROGRAM_FAILED", "it used a tool")
                said = item.get("text") if item.get("type") == "agent_message" else said
            if event.get("type") == "turn.completed":
                tokens = used.get("input_tokens", 0) + used.get("output_tokens", 0)
        elif event.get("event") == "result":
            result = event.get("result") if isinstance(event.get("result"), dict) else dict(text=event.get("result"))
            said = next((result[name] for name in ("response", "text", "output", "result") if isinstance(result.get(name), str)), said)
            tokens = (result.get("usage") or {}).get("total_tokens")
    need(isinstance(said, str) and said.strip(), "PROGRAM_FAILED", "no answer")
    return said.strip(), tokens if type(tokens) is int and tokens > 0 else None


def fields(said, needed):
    """What the program wrote, as the fields of an answer. A plain text is fine if nothing else is needed."""
    start, end = said.find("{"), said.rfind("}")
    try:
        found = json.loads(said[start:end + 1]) if 0 <= start < end else None
    except ValueError:
        found = None
    if not isinstance(found, dict) or not isinstance(found.get("text"), str):
        need(not needed, "PROGRAM_FORMAT")
        found = dict(text=said)
    fit = found.get("fit")
    ready = dict(text=found["text"][:19_000], **{name: str(found[name])[:80] for name in ("effort", "vote", "agree", "model") if found.get(name)}, **(dict(fit=fit) if type(fit) is int else {}))
    need(all(name in ready for name in needed), "PROGRAM_FORMAT")
    return {name: value for name, value in ready.items() if name in ("text", "model", *needed)}
