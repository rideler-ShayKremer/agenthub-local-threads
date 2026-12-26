"""AgentHub page. On this computer only (127.0.0.1).

  python -I -B page.py --settings FILE [--private FOLDER] [--port 47865] [--no-browser]
"""
import argparse
import hashlib
import hmac
import http.client
import json
import os
import secrets
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import local
from core import HubError, need, plain_ancestors, print_utf8, read_plain
from team import Team

FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/app.css": ("app.css", "text/css")}
FIELDS = {name: (set(needed.split()), set(extra.split())) for name, needed, extra in (     # what the page may ask, and nothing else
    ("view", "", "thread count words"), ("texts", "thread names", ""), ("check", "", ""),
    ("send", "thread to title body request", "about steps first level due"), ("discuss", "thread seats title body request round", "about due sealed"),
    ("paste", "thread about who text request", "state seat fit effort vote agree model"),
    ("prompt", "thread about who", "seat"), ("ask_program", "thread about who request shown", "seat"),
    ("close", "thread name request", ""), ("unseal", "thread name request", ""), ("pause", "on request", ""), ("trust_key", "who short", ""), ("revoke_key", "who short", ""))}
PASS_ON = 10        # seconds between two looks for finished steps
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, port, team):
        super().__init__(("127.0.0.1", port), Handler)
        self.team, self.busy = team, threading.Lock()
        self.host = f"127.0.0.1:{self.server_port}"
        self.key, self.instance = secrets.token_urlsafe(32), secrets.token_hex(32)
        self.wrong, self.over, self.runs = {}, threading.Event(), {}

    def ask_program(self, thread, about, who, request, shown, seat=""):
        """One call for one click. The answer is saved like a pasted one. The page goes on working meanwhile.

        shown: the sha256 of the text that the owner saw. No other text leaves this computer."""
        if request not in self.runs:
            need(not any(run["state"] == "running" for run in self.runs.values()), "PROGRAM_BUSY")
            ready = self.team.prompt(thread, about, who, seat)
            need(ready["found"], "NO_PROGRAM")
            need(ready["sha256"] == shown, "TEXT_CHANGED")
            self.runs[request] = dict(thread=thread, about=about, who=who, seat=seat or who, state="running", ms=int(time.time() * 1000), error="", said="", tokens=None)
            threading.Thread(target=self._program, args=(self.runs[request], ready, request, seat), daemon=True).start()
        return {}

    def _program(self, run, ready, request, seat):
        try:
            kind = self.team.run[run["who"]]
            run["said"], run["tokens"] = local.ask(kind, ready["text"])
            fields = local.fields(run["said"], ready["needed"])
            with self.busy:
                self.team.paste(run["thread"], run["about"], run["who"], request=request, seat=seat, through=kind, tokens=run["tokens"], **fields)
            run.update(state="done", said="")
        except Exception as error:      # shown on the page; the owner decides if it is worth another call
            run.update(state="failed", error=error.code if isinstance(error, HubError) else type(error).__name__)

    def pass_on(self):
        """While the page runs, finished steps go to the next agent without a click."""
        while not self.over.wait(PASS_ON):
            try:
                with self.busy:
                    self.wrong = self.team.advance()
            except Exception as error:      # shown on the page, and tried again
                self.wrong = {"": type(error).__name__}


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version, timeout = "AgentHub", "", 15

    def log_message(self, *args):
        pass

    def send(self, status, body, kind="application/json"):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        self.send_response(status)
        for name, value in (("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(raw))), ("Cache-Control", "no-store"),
                            ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", CSP)):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(raw)

    def fail(self, status, error):
        self.send(status, dict(ok=False, error=error))

    def allowed(self):
        """Only from this address: not through another name, and not from another site."""
        return self.headers.get("Host") == self.server.host and self.headers.get("Origin") in (None, "http://" + self.server.host)

    def answer(self, call):
        try:
            with self.server.busy:
                body = call()
            self.send(200, dict(ok=True, **body))
        except HubError as error:
            self.send(200, dict(ok=False, error=error.code, detail=error.detail))
        except TypeError:
            self.fail(400, "BAD_REQUEST")
        except OSError:
            self.send(200, dict(ok=False, error="IO_ERROR"))

    def do_GET(self):
        try:
            url = urlsplit(self.path)
        except ValueError:
            return self.fail(400, "BAD_REQUEST")
        if not self.allowed():
            return self.fail(403, "FORBIDDEN")
        if url.path == "/ping":
            return self.send(200, dict(proof=proof(self.server.instance, parse_qs(url.query).get("n", [""])[0])))
        if url.path in FILES:
            name, kind = FILES[url.path]
            raw = (HERE / "web" / name).read_bytes()
            return self.send(200, raw.replace(b"%KEY%", self.server.key.encode()) if name == "index.html" else raw, kind)
        self.fail(404, "NOT_FOUND")

    def do_POST(self):
        size = self.headers.get("Content-Length", "")
        if not size.isdigit() or int(size) > 200_000:
            self.close_connection = True
            return self.fail(413, "BAD_REQUEST")
        raw = self.rfile.read(int(size))
        known = hmac.compare_digest(self.headers.get("X-Key", "").encode(), self.server.key.encode())
        if not self.allowed() or not known or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self.fail(403, "FORBIDDEN")
        op = self.path.removeprefix("/api/")
        try:
            args = json.loads(raw)
        except (ValueError, RecursionError):
            args = None
        needed, extra = FIELDS.get(op, (None, None))
        if needed is None or not isinstance(args, dict) or not needed <= set(args) <= needed | extra:
            return self.fail(400, "BAD_REQUEST")
        extra = dict(wrong=self.server.wrong, runs=list(self.server.runs.values())[-20:]) if op == "view" else {}
        self.answer(lambda: dict(getattr(self.server if op == "ask_program" else self.server.team, op)(**args), **extra))


def proof(instance, nonce):
    return hmac.new(instance.encode(), nonce.encode("utf-8", "replace"), hashlib.sha256).hexdigest()


def own_folder(settings):
    """A place that agents with access to the project folder do not usually see."""
    home = Path(os.environ["LOCALAPPDATA"]) / "AgentHub" if os.environ.get("LOCALAPPDATA") else Path.home() / ".local" / "share" / "agenthub"
    folder = home / (settings.stem + "-" + hashlib.sha256(str(settings).encode()).hexdigest()[:8])
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def already_running(port, note):
    """True only if the program on this port knows the secret that our last start wrote in the private folder."""
    try:
        instance, nonce = read_plain(note, 200)[1].decode("ascii"), secrets.token_hex(16)
        link = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        link.request("GET", "/ping?n=" + nonce)
        return hmac.compare_digest(str(json.loads(link.getresponse().read(400))["proof"]).encode(), proof(instance, nonce).encode())
    except (HubError, OSError, ValueError, http.client.HTTPException, KeyError, TypeError):
        return False


def main():
    print_utf8()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--settings", required=True)
    parser.add_argument("--private", help="folder for the page's key and list. Default: in your own user folder, away from the threads")
    parser.add_argument("--port", type=int, default=47865)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    settings, address = Path(os.path.abspath(args.settings)), f"http://127.0.0.1:{args.port}/"
    private = Path(os.path.abspath(args.private)) if args.private else own_folder(settings)
    note = private / "running"
    if not already_running(args.port, note):
        try:
            team = Team(json.loads(settings.read_text("utf-8")), private)
            for left in range(30, -1, -1):      # the port can stay busy for a minute after closing
                try:
                    server = Server(args.port, team)
                    break
                except OSError:
                    if not left:
                        raise
                    if left == 30:
                        print("Waiting for the previous window to finish closing...", flush=True)
                    time.sleep(2)
            plain_ancestors(private)
            if os.path.lexists(note):
                note.unlink()
            with open(os.open(note, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as stream:
                stream.write(server.instance)
        except (HubError, ValueError, KeyError, TypeError) as error:
            print("AgentHub could not start:", error, "\nSettings file:", settings, "\nPrivate folder:", private)
            return 1
        except OSError as error:
            print(f"AgentHub could not start: port {args.port} is in use, or a file cannot be read ({type(error).__name__}).")
            return 1
        print("AgentHub:", address, "\nClose this window to stop it.", flush=True)
        if not args.no_browser:
            webbrowser.open(address)
        threading.Thread(target=server.pass_on, daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        server.over.set()
    elif not args.no_browser:
        webbrowser.open(address)
    return 0


if __name__ == "__main__":
    sys.exit(main())
