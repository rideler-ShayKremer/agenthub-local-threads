"""One ordinary day with AgentHub, inside one empty folder that you give it. Nothing is deleted at the end.

  python -I -S -B ordinary_day.py ARCHIVE WORK_FOLDER [RESULT_FOLDER]

The day: it installs the reviewed archive into WORK_FOLDER, starts its page for this computer only, and lets four made-up
agents take part. They get keys, do a task, discuss and agree. The page is ended and started again. A second thread comes,
an update to a next version, and the way back to the first version. There is no attack in it.

Where it writes: only in WORK_FOLDER, which has to be there already, to be empty and to be no link. With RESULT_FOLDER it
also puts one copy of the result there. The first lines say where the result will be. The folder stays as it is afterwards, about two megabytes, with the keys of four
agents who do not exist. This program deletes nothing. Only AgentHub removes its own unfinished files in there.

What keeps it in there: a guard (the text GUARD below) runs before every line of AgentHub and in this program. It refuses to
write, rename or remove anything outside, to start another program than this Python and the ssh-keygen of the system, and to
connect to another computer. Every program gets made-up places for the user folder, TEMP and ProgramData. The real ones are
not looked at.

What it leaves running: nothing. Every program that it starts is waited for, and every page is ended by force on every way out,
also after an error or Ctrl+C.

What it does not prove: the guard is no sandbox. AgentHub runs with your rights, and what makes that acceptable is the fixed
SHA-256 of the archive and that it was read. The guard does not see what ssh-keygen itself does. The page is ended by force,
which is not the same as closing its window. The day differs from a real start in four things: the guard, no browser, a free
port, and the page's own list is in WORK_FOLDER.
"""
import contextlib
import hashlib
import http.client
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import threading
import time
import uuid
from pathlib import Path

ARCHIVE = "0373db91e4baa29b81d22aff553cb7d55f26f2a9a22b506e09d4064b7e55f993"        # the only archive that this file accepts
AGENTS = dict(anna="example:anna", ben="example:ben", carl="example:carl", dora="example:dora")
WINDOWS = os.name == "nt"
SYSTEM = os.environ.get("SystemRoot", r"C:\Windows") if WINDOWS else ""
KEYGEN = os.path.join(SYSTEM, "System32", "OpenSSH", "ssh-keygen.exe") if WINDOWS else "/usr/bin/ssh-keygen"
STEPS, PAGES, WORK, ENV = [], [], None, {}

GUARD = r'''"""Keeps a Python program in the folder of this file. It is no sandbox: code that is written to get around it can do so."""
import os
import re
import runpy
import sys

WORK, KEYGEN = os.path.dirname(os.path.abspath(__file__)), %(keygen)r
CHANGES = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
ONE = {"os.mkdir": 2, "os.remove": 1, "os.rmdir": 1, "os.truncate": None, "os.chmod": 2, "os.chown": 3, "os.utime": 3, "os.setxattr": None, "os.removexattr": None}       # where each one says to which open folder a short name belongs
TWO = {"os.rename": (2, 3), "os.link": (2, 3), "os.symlink": (None, 2), "_winapi.CreateJunction": (None, None)}
NEVER = {"os.system", "os.exec", "os.spawn", "os.startfile", "os.startfile/2", "webbrowser.open", "winreg.CreateKey", "winreg.DeleteKey", "winreg.DeleteValue", "winreg.SetValue",
         "sqlite3.connect", "_winapi.CreateFile", "_winapi.CreateNamedPipe"}
CALLS, NAMES = {"socket.connect", "socket.bind", "socket.sendto"}, {"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"}


class Refused(RuntimeError):
    """Not an OSError, so that no program takes it for a full disk or a busy file and goes on."""


def real(path):
    return os.path.normcase(os.path.realpath(os.fsdecode(path)))


def watch(name, also=()):
    """From here on. also: single files outside that may be written."""
    home, free, programs = real(WORK) + os.sep, {real(one) for one in also}, {real(sys.executable), real(KEYGEN)}
    quiet, passed = [], []

    def note(line):
        quiet.append("note")
        try:
            with open(os.path.join(WORK, "guard.txt"), "a", encoding="utf-8") as stream:
                stream.write(f"{name} | {line}\n")
        finally:
            quiet.pop()

    def inside(path, folder=None):
        if isinstance(path, int):       # a file that is open already
            return True
        path = os.fsdecode(path)
        if folder not in (None, -1) and not os.path.isabs(path):
            path = os.path.join(os.readlink(f"/proc/self/fd/{folder}"), path)
        return os.path.normcase(path) == os.path.normcase(os.devnull) or (real(path) + os.sep).startswith(home) or real(path) in free

    def folders_inside():
        """os.open does not say to which open folder a short name belongs. So every folder that is open has to be inside."""
        for one in os.listdir("/proc/self/fd"):
            try:
                target = os.readlink("/proc/self/fd/" + one)
            except OSError:
                continue
            if os.path.isdir(target) and not target.startswith("/proc/") and not inside(target):
                return False
        return True

    def look(event, args):
        if quiet and quiet[-1] == "note":
            return
        if event == "open":
            short = os.name != "nt" and not isinstance(args[0], int) and not os.path.isabs(os.fsdecode(args[0]))
            good, what = not args[2] & CHANGES or inside(args[0]) and (not short or folders_inside()), f"write {args[0]}"
        elif event in ONE:
            good, what = inside(args[0], args[ONE[event]] if ONE[event] else None), f"{event} {args[0]}"
        elif event in TWO:
            good, what = all(inside(path, args[where] if where else None) for path, where in zip(args, TWO[event])), f"{event} {args[0]} {args[1]}"
        elif event in ("subprocess.Popen", "os.posix_spawn"):
            line = args[0] or args[1]
            first = re.match(r'"([^"]+)"|(\S+)', line) if args[0] is None and isinstance(line, str) else None
            line = (first[1] or first[2]) if first else line if isinstance(line, str) else line[0]
            good, what = real(line) in programs, f"start {line}"
            if good and event == "subprocess.Popen":
                passed.append(line)
                note("started | " + os.path.basename(line))
        elif event == "_winapi.CreateProcess":      # Python 3.10 gives no readable name here, so this is only the second half of a good subprocess.Popen
            good, what = bool(passed and passed.pop()), "start a program directly"
        elif event in CALLS:
            good, what = isinstance(args[1], tuple) and args[1][0] == "127.0.0.1", f"{event} {args[1]}"
        elif event in NAMES:
            good, what = args[0] == "127.0.0.1", f"{event} {args[0]}"
        elif event == "ctypes.dlopen":      # these two come from the word import alone. Asking Windows for the real places needs another one
            good, what = args[0] in (None, "kernel32"), f"load {args[0]}"
        else:
            good, what = event not in NEVER, event
        if not good:
            if not quiet:
                note("refused | " + what)
            raise Refused("GUARD: " + what)

    sys.addaudithook(look)
    quiet.append("trial")       # its own trial: a file in a folder that does not exist, so nothing is written even if the guard fails
    try:
        open(os.path.join(os.path.dirname(WORK), "no-such-folder-" + os.urandom(8).hex(), "x"), "x")
    except Refused:
        quiet.pop()
        return
    except OSError:
        pass
    sys.exit("STOP: the guard does not work here")


if __name__ == "__main__":
    sys.argv = sys.argv[1:]
    watch(os.path.basename(sys.argv[0]))
    runpy.run_path(sys.argv[0], run_name="__main__")
'''

INSTALL = r'''"""What the owner's one line does. Two things are different: the places are given, and the last step, opening the page, is only noted."""
import hashlib
import io
import json
import subprocess
import sys
import tarfile
import types

archive, wanted, home, desktop, *words = sys.argv[1:]
with open(archive, "rb") as stream:
    raw = stream.read()
if hashlib.sha256(raw).hexdigest() != wanted:
    sys.exit("STOP: this is another archive")
install, opened = types.ModuleType("install"), []
exec(compile(tarfile.open(fileobj=io.BytesIO(raw)).extractfile("agenthub/install.py").read(), "install.py", "exec"), install.__dict__)
install.subprocess = types.SimpleNamespace(call=lambda command: opened.append(command) or 0, list2cmdline=subprocess.list2cmdline)
try:
    code = install.main(words, raw, home=home, desktop=desktop)
except install.Stop as error:
    code = f"STOP: {error}"
print("\nRESULT " + json.dumps([code, opened]))
'''

new_id = lambda: str(uuid.uuid4())
sha = lambda data: hashlib.sha256(data).hexdigest()


def plain(text):
    """The words without the place of the folder."""
    return text.replace(str(WORK).replace("\\", "\\\\"), "WORK").replace(str(WORK), "WORK")


def step(what, ok, more=""):
    """Notes one step. The day goes on after a wrong one, as far as it can."""
    STEPS.append(dict(step=what, ok=bool(ok), more="" if ok else plain(str(more))[:1500]))
    print("ok    " if ok else "WRONG ", what, "" if ok else "\n        " + STEPS[-1]["more"], flush=True)
    return ok


def guarded(program, *words):
    return [sys.executable, "-I", "-S", "-B", str(WORK / "guard.py"), str(program), *map(str, words)]


def run(program, *words):
    """Starts one Python program with the guard and with made-up places, and waits for its end, for two minutes at most: (exit code, what it said)"""
    done = subprocess.run(guarded(program, *words), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120, cwd=WORK, env=ENV)
    return done.returncode, done.stdout.decode("utf-8", "replace").replace("\r\n", "\n")


def install(archive, home, desktop, *words):
    """One use of the owner's line: (exit code or its STOP, what it said, the command that would open the page or None)"""
    code, said = run(WORK / "install_line.py", archive, sha(archive.read_bytes()), home, desktop, *words)
    text, mark, end = said.rpartition("\nRESULT ")
    if not mark:
        return code, said, None
    code, opened = json.loads(end)
    return code, text, opened[0] if opened else None


class Page:
    """The page, started with the command that the start program noted, without the browser, on a free port, with its own list in our folder."""

    def __init__(self, command):
        place = next(n for n, word in enumerate(command) if word.endswith("page.py"))
        words = [word for word in command[place + 1:] if word != "--open"]
        self.program = subprocess.Popen(guarded(command[place], *words, "--private", WORK / "own", "--port", "0"), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=WORK, env=ENV)
        PAGES.append(self)      # whatever happens from here on, main() ends it
        timer = threading.Timer(60, self.program.kill)
        timer.start()
        first = self.program.stdout.readline().decode("utf-8", "replace")
        timer.cancel()
        found = re.search(r"http://127\.0\.0\.1:(\d+)/", first)
        if not found:
            raise RuntimeError("the page did not start: " + first + self.end())
        self.port = int(found[1])
        self.html = self._ask("GET", "/")
        self.key = re.search(r'name="key" content="([^"]+)"', self.html)[1]

    def _ask(self, method, path, body=None, **head):
        link = http.client.HTTPConnection("127.0.0.1", self.port, timeout=90)
        try:
            link.request(method, path, body, head)
            return link.getresponse().read().decode("utf-8")
        finally:
            link.close()

    def ask(self, what, **words):
        return json.loads(self._ask("POST", "/api/" + what, json.dumps(words), **{"X-Key": self.key, "Content-Type": "application/json"}))

    def end(self):
        """Ends the process by force, without a word to it, and waits until it is gone. How it ends when somebody closes its window is not tried here."""
        if self.program.poll() is None:
            self.program.kill()
        return self.program.communicate(timeout=30)[0].decode("utf-8", "replace") if not self.program.stdout.closed else ""


def agent(name, start, word, message="", *more, text=""):
    """One command of an agent, as its start text gives it. KEY_FILE is a file in our folder, and the guard comes before agent.py."""
    keys = WORK / "keys" / name
    keys.mkdir(parents=True, exist_ok=True)
    first, second = ([one.strip("\"'") for one in re.findall(r'"[^"]*"|\'[^\']*\'|\S+', line)] for line in start.splitlines()[:-1] if re.match(r"python3? .*(new-key|waiting)", line))
    given = lambda *names: [one for name in names for one in ("--" + name, second[second.index("--" + name) + 1])]
    program, folder = next(one for one in second if one.endswith("agent.py")), second[-1]
    if word == "new-key":
        words = first[first.index("new-key"):]
    elif word == "waiting":
        words = second[second.index("waiting"):]
    elif word == "read":
        words = ["read", *given("owner-key", "thread"), os.path.join(folder, message)]
    else:
        (keys / "text.txt").write_text(text, "utf-8")
        words = ["answer", *given("owner-key", "thread", "me", "key"), "--state", "done", "--title", "My answer", "--text-file", str(keys / "text.txt"), *more, os.path.join(folder, message)]
    return run(program, *(str(keys / "key") if one == "KEY_FILE" else one for one in words))


def next_version(archive, place):
    """The same archive with one more line in the page, as a later version would be."""
    room = io.BytesIO()
    with tarfile.open(archive) as old, tarfile.open(fileobj=room, mode="w:gz") as new:
        for one in old.getmembers():
            data = old.extractfile(one).read() + (b"\n<!-- next version -->\n" if one.name == "agenthub/web/index.html" else b"")
            one.size = len(data)
            new.addfile(one, io.BytesIO(data))
    place.write_bytes(room.getvalue())
    return place


def make_desktop():
    """A desktop that is kept in another place, as Dropbox and OneDrive do it. Both places are in our folder. Where no such link can be made, an ordinary folder."""
    kept, link = WORK / "kept in another place" / "Desktop", WORK / "desktop"
    kept.mkdir(parents=True)
    try:
        if WINDOWS:
            import _winapi
            _winapi.CreateJunction(str(kept), str(link))
        else:
            os.symlink(kept, link)
        return link, kept, True
    except OSError:
        link.mkdir(exist_ok=True)       # a link that failed can leave its folder
        return link, link, False


def day(archive):
    desktop, kept, linked = make_desktop()
    home, main, films = WORK / "user" / "Programs" / "AgentHub", WORK / "threads" / "main" / "messages", WORK / "threads" / "films" / "messages"
    home.parent.mkdir(parents=True)
    line = lambda *words, archive=archive: install(archive, home, desktop, *words)
    first = ["owner=tester", f"thread={main}", *(f"agent={name}@{address}" for name, address in AGENTS.items()), "python=" + sha(Path(sys.executable).read_bytes()), "ssh-keygen=" + sha(Path(KEYGEN).read_bytes())]
    both = [*first, f"thread=films@{films}"]
    icon = kept / "AgentHub.cmd"

    print("\nInstalling")
    code, said, none = line(*(word if not word.startswith("python=") else "python=" + "0" * 64 for word in first))
    step("a line that was made for another Python stops, and nothing is there yet", "is not the program that was tested" in str(code) and not home.exists() and not icon.exists(), (code, said))
    code, said, command = line(*first)
    step("the first line checks both programs, installs AgentHub, and wants to open the page", code == 0 and "AgentHub is ready." in said and command, (code, said))
    step("the program, the settings and the empty thread are there", (home / "program" / "agenthub" / "page.py").is_file() and (home / "settings.json").is_file() and main.is_dir() and not list(main.iterdir()))
    step("the icon is on the desktop" + (", which is kept in another place" if linked else " (no link to another place could be made here)"), icon.is_file() and str(icon) in said, said)
    code, said, again = line(*first)
    step("the same line again only opens the page", code == 0 and "there and complete" in said and again == command, (code, said))

    print("\nThe first task")
    page = Page(command)
    try:
        view = page.ask("view")
        step("the page shows four agents without keys, and no alarm", view.get("agents") == list(AGENTS) and not any(k["now"] or k["works"] for k in view["keys"]) and view["alerts"] == [], view)
        start = {}
        for name in AGENTS:
            start[name] = page.ask("start", thread="main", who=name)["text"]
            code, said = agent(name, start[name], "new-key")
            got = page.ask("trust_key", who=name, key="Here are both lines:\n" + said)
            row = next(k for k in page.ask("view")["keys"] if k["who"] == name)
            step(f"{name} makes a key, the owner pastes the answer, and both see the same code", code == 0 and got.get("ok") and bool(row["now"]) and row["now"] in said, (code, said, got, row))
        sent = page.ask("send", thread="main", to=list(AGENTS), title="Say hello", body="Write one sentence.", request=new_id())
        step("a task for all four", sent.get("ok"), sent)
        for name in AGENTS:
            looked, read = agent(name, start[name], "waiting"), agent(name, start[name], "read", sent["name"])
            code, said = agent(name, start[name], "answer", sent["name"], text=f"Hello from {name}.")
            step(f"{name} finds the task, reads it and answers", looked[0] == read[0] == code == 0 and sent["name"] in looked[1] and "GOOD signature" in read[1] and "Write one sentence." in read[1] and "sent: " in said, (looked, read, code, said))
        view = page.ask("view")
        step("the task is done, all four agents work, and there is no alarm", view["tasks"][0]["state"] == "done" and all(k["works"] for k in view["keys"]) and view["alerts"] == [], (view["tasks"], view["keys"], view["alerts"]))
        step("titles are hidden until the owner shows them", "Say hello" not in json.dumps(view["items"]))
        page.ask("show_text", thread="main", on=True)
        words = page.ask("texts", thread="main", names=[m["name"] for m in page.ask("view")["items"]])
        step("then the owner reads the answers", all(f"Hello from {name}." in json.dumps(words) for name in AGENTS), words)

        print("\nA discussion")
        talk = page.ask("discuss", thread="main", seats=list(AGENTS), title="Which film first?", body="Say what you think.", request=new_id(), round="question")
        for name in AGENTS:
            agent(name, start[name], "answer", talk["name"], text="The first one.")
        vote = page.ask("discuss", thread="main", seats=list(AGENTS), title="The decision", body="The first film comes first.", request=new_id(), round="agree", about=talk["name"])
        for name in list(AGENTS)[:3]:
            agent(name, start[name], "answer", vote["name"], "--agree", "yes", text="Yes.")
        before = len(page.ask("view")["agreed"])
        agent("dora", start["dora"], "answer", vote["name"], "--agree", "yes", text="Yes.")
        after = page.ask("view")["agreed"]
        step("they agree only when the last one has signed yes", before == 0 and len(after) == 1, (before, after))

        print("\nStopping work, and the next day")
        page.ask("pause", on=True, request=new_id())
        code, said = agent("anna", start["anna"], "waiting")
        step("the owner stops all work, and an agent sees it", "Work goes on" not in said, said)
        page.ask("pause", on=False, request=new_id())
        code, said = agent("anna", start["anna"], "waiting")
        step("work goes on", code == 0 and "Work goes on" in said, (code, said))
    finally:
        page.end()
    page = Page(command)
    view = page.ask("view")
    page.end()
    step("the page was ended by force and started again: everything is still there", all(k["works"] for k in view["keys"]) and view["tasks"][0]["state"] == "done" and len(view["agreed"]) == 1 and view["alerts"] == [], view["alerts"])

    print("\nA second thread, an update, and the way back")
    code, said, none = line(*both, "update=yes")
    step("a second thread with update=yes", code == 0 and "The settings before are kept in" in said and "The version before" not in said and films.is_dir(), (code, said))
    page = Page(command)
    view = page.ask("view")
    sent = page.ask("send", thread="films", to=["anna"], title="In the second thread", body="Hello", request=new_id())
    step("the page shows both threads, and a task goes into the second one", [t["id"] for t in view["threads"]] == ["main", "films"] and sent.get("ok") and len(page.ask("view", thread="films")["tasks"]) == 1 and all(k["works"] for k in view["keys"]), (view["threads"], sent))
    page.end()
    later = next_version(archive, WORK / "next-version.tgz")
    code, said, none = line(*both, archive=later)
    step("a next version does not come in without update=yes", "add update=yes" in str(code), (code, said))
    if WINDOWS:
        with open(home / "program" / "agenthub" / "page.py", "rb"):     # as if another program was reading it. This takes ten seconds
            code, said, none = line(*both, "update=yes", archive=later)
        if step("while another program holds a file, the update stops, says so, and changes nothing", str(code).startswith("STOP") and "Undone, nothing is left" in str(code), (code, said)):
            code, said, none = line(*both)
            step("and the first version is still complete", code == 0 and "there and complete" in said, (code, said))
        else:
            line(*both, "update=yes")       # back to the first version, so that the rest of the day is the same
    code, said, none = line(*both, "update=yes", archive=later)
    step("the update", code == 0 and "AgentHub is up to date." in said and "The version before is kept in" in said, (code, said))
    page = Page(command)
    view = page.ask("view")
    step("the next version runs with the old keys and messages", "next version" in page.html and all(k["works"] for k in view["keys"]) and view["tasks"][0]["state"] == "done" and view["alerts"] == [], view["alerts"])
    page.end()
    code, said, none = line(*both, "update=yes")
    page = Page(command)
    view = page.ask("view")
    step("the way back: the first version runs again, with everything", code == 0 and "next version" not in page.html and all(k["works"] for k in view["keys"]) and view["alerts"] == [], (code, said, view["alerts"]))
    page.end()


def file_system():
    """The kind of disk on which the folder is, for example NTFS."""
    if not WINDOWS:
        return ""
    import ctypes
    name = ctypes.create_unicode_buffer(64)
    ctypes.windll.kernel32.GetVolumeInformationW(os.path.splitdrive(str(WORK))[0] + "\\", None, 0, None, None, None, name, 64)
    return name.value


def main():
    global WORK
    if len(sys.argv) not in (3, 4):
        print(__doc__)
        return 2
    archive, WORK, began = Path(os.path.abspath(sys.argv[1])), Path(os.path.abspath(sys.argv[2])), time.time()
    if sha(archive.read_bytes()) != ARCHIVE:
        print("STOP: this is another archive")
        return 2
    if not WORK.is_dir() or os.path.normcase(os.path.realpath(WORK)) != os.path.normcase(WORK) or os.listdir(WORK):
        print("STOP: the work folder has to be there, to be empty, and to be no link:", WORK)
        return 2
    mark = f"{'windows' if WINDOWS else 'linux'}-{time.strftime('%Y%m%d-%H%M%S')}"
    copy = Path(os.path.abspath(sys.argv[3])) / f"day-{mark}.json" if len(sys.argv) == 4 else None
    if copy and (not copy.parent.is_dir() or os.path.lexists(copy)):
        print("STOP: the result folder is not there")
        return 2
    sys.stdout.reconfigure(errors="replace")

    disk, guard = file_system(), GUARD % dict(keygen=KEYGEN)        # the disk first: asking Windows is one of the things that the guard refuses
    for name, text in (("guard.py", guard), ("install_line.py", INSTALL)):
        with open(WORK / name, "x", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
    room = dict(__name__="guard", __file__=str(WORK / "guard.py"))
    exec(compile(guard, "guard.py", "exec"), room)
    room["watch"]("ordinary_day.py", [copy] if copy else [])        # from here on this program is guarded too
    places = dict(TEMP="Temp", TMP="Temp", TMPDIR="Temp", LOCALAPPDATA="Local", APPDATA="Roaming", USERPROFILE="", HOME="", ProgramData="ProgramData", ALLUSERSPROFILE="ProgramData")
    ENV.update({name: str(WORK / "profile" / place) if place else str(WORK / "profile") for name, place in places.items()})
    for place in set(ENV.values()):
        os.makedirs(place, exist_ok=True)
    ENV.update({name: os.environ[name] for name in ("SystemRoot", "SystemDrive", "windir") if name in os.environ}, PATH=os.path.join(SYSTEM, "System32") if WINDOWS else "/usr/bin:/bin")

    print("Everything happens in", WORK, "\nThe result will be in", copy or WORK / f"day-{mark}.json")
    trouble = ""
    try:
        day(archive)
    except (Exception, KeyboardInterrupt) as error:
        trouble = plain(f"{type(error).__name__}: {error}")[:3000]
        print("The day ended early:", trouble)
    finally:
        for page in PAGES:
            with contextlib.suppress(subprocess.TimeoutExpired):
                page.end()
    print("\nAfterwards")
    alive = [page.program.pid for page in PAGES if page.program.poll() is None]
    step("every page that was started has ended", not alive, alive)
    lines = [one.split(" | ") for one in (WORK / "guard.txt").read_text("utf-8").splitlines()]
    refused = [plain(" | ".join(one)) for one in lines if one[1] == "refused"]
    started = [one[2] for one in lines if one[1] == "started"]
    step("the guard had to refuse nothing", not refused, refused[:20])
    files = [os.path.join(place, name) for place, folders, names in os.walk(WORK) for name in names if not Path(place).is_relative_to(WORK / "desktop") or not (WORK / "kept in another place" / "Desktop" / name).exists()]
    wrong = [one["step"] for one in STEPS if not one["ok"]]
    version = "Windows %d.%d.%d" % sys.getwindowsversion()[:3] if WINDOWS else "Linux"
    result = dict(archive=ARCHIVE, this_file=sha(Path(__file__).read_bytes()), system=version, file_system=disk, python=sys.version.split()[0], python_sha256=sha(Path(sys.executable).read_bytes()),
                  ssh_keygen_sha256=sha(Path(KEYGEN).read_bytes()), seconds=round(time.time() - began), programs_started={name: started.count(name) for name in sorted(set(started))}, refused=refused,
                  files_left=len(files), bytes_left=sum(os.path.getsize(one) for one in files), steps=STEPS, wrong=wrong, ended_early=trouble)
    for path in (WORK / f"day-{mark}.json", copy):
        if path:
            with open(path, "x", encoding="utf-8") as stream:
                json.dump(result, stream, indent=1)
    print(f"\n{len(STEPS)} steps, {len(wrong)} wrong" + (", ended early" if trouble else "") + f", {result['seconds']} seconds. Started: {result['programs_started']}. Left in the folder: {result['files_left']} files, {result['bytes_left']} bytes")
    print("Nothing was deleted. The folder can go when nobody needs it any more.")
    return 1 if wrong or trouble else 0


if __name__ == "__main__":
    sys.exit(main())
