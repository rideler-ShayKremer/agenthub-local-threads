"""Safe files, signatures and the page's own list. Python standard library, plus the ssh-keygen program of OpenSSH."""
import base64
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl

MAX_FILES, MAX_MESSAGE, MAX_THREAD, MAX_LOG = 5000, 2_000_000, 200_000_000, 50_000_000
SETTLE = 5          # seconds: a new unsigned file may still be written by its author
SPACE = "agenthub-v1"
ZERO = "0" * 64
NAME = re.compile(r"(?:(ACK|RESULT)-)?(\d{4}[A-Z]?)__(\d{4}-\d\d-\d\d)[^_]*__([a-z0-9-]+)__([A-Za-z0-9-]+)\.md")
PUBLIC = re.compile(r"ssh-ed25519 [A-Za-z0-9+/]{68}")
SECRETS = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY|\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{30,}"
    r"|\bgithub_pat_[A-Za-z0-9_]{30,}|\bsk-[A-Za-z0-9_-]{20,}|\bxox[abprs]-[A-Za-z0-9-]{10,}"
    r"|\bAIza[0-9A-Za-z_-]{35}")


class HubError(Exception):
    """A named, expected failure."""

    def __init__(self, code, detail=""):
        super().__init__(code + (": " + detail if detail else ""))
        self.code, self.detail = code, detail


def need(ok, code, detail=""):
    if not ok:
        raise HubError(code, detail)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def check_text(text, limit, name, multiline):
    need(isinstance(text, str), "BAD_FIELD", name)
    text = text.replace("\r\n", "\n").strip()
    need(0 < len(text) <= limit, "BAD_FIELD", name)
    need(all(c == "\t" or c == "\n" and multiline or unicodedata.category(c) not in ("Cc", "Cs", "Zl", "Zp") for c in text), "BAD_FIELD", name)
    need(not SECRETS.search(text), "SECRET_LIKE", name)
    return text


# ---- files

def plain_ancestors(path):
    """Every folder above and including path must be a real folder, not a link or junction."""
    path = Path(os.path.abspath(path))
    for part in (*reversed(path.parents), path):
        info = os.lstat(part)
        redirect = getattr(info, "st_reparse_tag", 0) in (0xA000000C, 0xA0000003)     # link, junction; cloud markers are fine
        need(stat.S_ISDIR(info.st_mode) and not redirect, "UNSAFE_PATH")


def _plain(info):
    linked = stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
    return stat.S_ISREG(info.st_mode) and not linked and info.st_nlink == 1


def _same(a, b):
    return os.path.samestat(a, b) and (a.st_mtime_ns, a.st_size) == (b.st_mtime_ns, b.st_size)


def read_plain(path, limit):
    """(details, bytes) of the very file that was checked, or None if it is linked, changed, too large or gone."""
    try:
        with open(os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)), "rb") as stream:
            opened, named = os.fstat(stream.fileno()), os.lstat(path)
            if _plain(opened) and _plain(named) and _same(opened, named) and named.st_size <= limit:
                raw = stream.read(limit + 1)
                if len(raw) == named.st_size and _same(os.fstat(stream.fileno()), named):
                    return named, raw
    except OSError:
        pass
    return None


class Box:
    """One locked folder. Only one copy of this program writes to it at a time.

    The system drops the lock if the program dies. On Linux every write goes through the open folder itself.
    On Windows the open lock file keeps the folder and its parents from being renamed or replaced.
    """
    LOCK = ".agenthub.lock"

    def __init__(self, folder, pinned):
        self.folder, self.dir, self.lock = folder, None, None
        try:
            if os.name != "nt":
                self.dir = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                info = os.fstat(self.dir)
                need((info.st_dev, info.st_ino) == pinned, "UNSAFE_PATH")
            self.lock = self._open_lock()
            need(_plain(os.fstat(self.lock)) and os.path.samestat(os.fstat(self.lock), self.stat(self.LOCK)), "UNSAFE_PATH")
            until = time.monotonic() + 10
            while not self._try():
                need(time.monotonic() < until, "BUSY")
                time.sleep(0.02)
        except BaseException:
            self.close()
            raise

    def _open_lock(self):
        for left in range(50, -1, -1):
            try:
                return os.open(self._at(self.LOCK), os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600, **self._in())
            except FileNotFoundError:       # macOS says this for a moment when several copies create the file together
                if not left:
                    raise
                time.sleep(0.01)

    def _at(self, name):
        return name if self.dir is not None else self.folder / name

    def _in(self):
        return {} if self.dir is None else dict(dir_fd=self.dir)

    def _try(self):
        try:
            if os.name == "nt":
                os.lseek(self.lock, 0, os.SEEK_SET)
                msvcrt.locking(self.lock, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def close(self):
        for handle in (self.lock, self.dir):
            if handle is not None:
                os.close(handle)
        self.lock = self.dir = None

    def stat(self, name):
        return os.stat(self._at(name), follow_symlinks=False, **self._in())

    def names(self):
        return os.listdir(self.folder if self.dir is None else self.dir)

    def create(self, name, raw):
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        with open(os.open(self._at(name), flags, 0o644, **self._in()), "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())

    def publish(self, temp, final):
        """Give a finished file its name in one step. Fails if the name exists. Never replaces."""
        if os.name == "nt":
            os.rename(self.folder / temp, self.folder / final)      # Windows refuses an existing name
        else:
            os.link(temp, final, src_dir_fd=self.dir, dst_dir_fd=self.dir)
            os.unlink(temp, dir_fd=self.dir)

    def sweep(self):
        """Remove unfinished files of this program. We hold the lock, so no running copy owns them."""
        for name in self.names():
            if re.fullmatch(r"\.agenthub-[0-9a-f-]{36}\.part", name) and stat.S_ISREG(self.stat(name).st_mode):
                os.unlink(self._at(name), **self._in())

    def put(self, author, slug, unique, render, sign):
        """Write a message and its signature. The signature is there before the message is visible."""
        day = datetime.now().strftime("%Y-%m-%d")
        for _ in range(8):
            used = [m[1] for m in (re.match(r"(\d{4})[A-Z]?__", name) for name in self.names()) if m]
            number = f"{max([0] + [int(n) for n in used]) + 1:04d}"
            need(len(number) == 4, "TOO_MANY_FILES")
            name = f"{number}__{day}__{author}__{slug}-{unique}.md"
            raw = "\n".join(render(day)).encode("utf-8")
            temp, proof = (f".agenthub-{uuid.uuid4()}.part" for _ in range(2))
            try:
                self.create(temp, raw)
                self.create(proof, sign(name, raw).encode("ascii"))
                if any(n.startswith(number) for n in self.names()):     # taken while we were writing; nothing is visible yet
                    continue
                self.publish(proof, name + ".sig")
                self.publish(temp, name)
                return number, name, raw
            finally:
                self.sweep()
        raise HubError("BUSY")


def folder_id(folder):
    info = os.lstat(folder)
    return info.st_dev, info.st_ino


# ---- signatures, made and checked by OpenSSH

def _tool():
    fixed = Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "OpenSSH", "ssh-keygen.exe") if os.name == "nt" else Path("/usr/bin/ssh-keygen")
    path = str(fixed) if fixed.exists() else shutil.which("ssh-keygen")
    need(path, "NO_SSH_KEYGEN")
    return path


def _run(*args, stdin=subprocess.DEVNULL):
    try:
        return subprocess.run([_tool(), *map(str, args)], stdin=stdin, capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as error:
        raise HubError("SIGNING_FAILED", type(error).__name__) from None


def new_key(path):
    need(not os.path.lexists(path), "KEY_EXISTS")
    need(_run("-q", "-t", "ed25519", "-N", "", "-C", "", "-f", path).returncode == 0, "SIGNING_FAILED", "new key")
    return public_key(path)


def public_key(path):
    """The public half of a private key file."""
    done = _run("-y", "-P", "", "-f", path)
    found = PUBLIC.match(done.stdout.decode("ascii", "replace"))
    need(done.returncode == 0 and found, "BAD_KEY")
    return found[0]


def code(public):
    """Twelve characters (60 bits) that a person can compare by eye."""
    number = int.from_bytes(hashlib.sha256(base64.b64decode(public.split()[1])).digest()[:8], "big") >> 4
    text = "".join("0123456789ABCDEFGHJKMNPQRSTVWXYZ"[number >> 5 * n & 31] for n in range(11, -1, -1))
    return "-".join(text[n:n + 4] for n in (0, 4, 8))


def statement(thread, name, raw):
    """The exact bytes that are signed. The thread and the file name are in it, so a copy elsewhere is not valid."""
    return f"agenthub-signature-v1\n{thread}\n{name}\n{sha(raw)}\n".encode("utf-8")


def sign(key, text, scratch=None):
    with tempfile.TemporaryDirectory(dir=scratch, prefix="sign-", ignore_cleanup_errors=True) as place:
        part = Path(place, "text")
        part.write_bytes(text)
        done = _run("-q", "-Y", "sign", "-f", key, "-n", SPACE, part)
        need(done.returncode == 0, "SIGNING_FAILED", "sign")
        return Path(place, "text.sig").read_text("ascii").replace("\r\n", "\n")


def verify(who, public, text, signature, scratch=None):
    if not PUBLIC.fullmatch(public) or not re.fullmatch(r"-----BEGIN SSH SIGNATURE-----\n[A-Za-z0-9+/=\n]{1,2000}\n-----END SSH SIGNATURE-----\n?", signature):
        return False
    with tempfile.TemporaryDirectory(dir=scratch, prefix="check-", ignore_cleanup_errors=True) as place:
        Path(place, "text").write_bytes(text)
        Path(place, "sig").write_bytes(signature.encode("ascii"))
        Path(place, "allowed").write_bytes(f'{who} namespaces="{SPACE}" {public}\n'.encode("ascii"))
        with open(Path(place, "text"), "rb") as stream:
            return _run("-Y", "verify", "-f", Path(place, "allowed"), "-I", who, "-n", SPACE, "-s", Path(place, "sig"), stdin=stream).returncode == 0


# ---- the page's own list of what it saw

class Log:
    """One line per message or key decision, first seen first. Each line holds the hash of the line before it.

    The whole file is compared with what this program already read, every time."""
    FIELDS = {"seen": {"thread", "name", "sha256"}, "key": {"who", "public"}, "revoked": {"who", "public"}}

    def __init__(self, path):
        self.path, self.size, self.digest = path, 0, sha(b"")
        self.heads, self.seen, self.keys = [ZERO], {}, []

    def load(self):
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            raw = b""
        need(self.size <= len(raw) <= MAX_LOG and sha(raw[:self.size]) == self.digest, "LOG_DAMAGED", "changed since it was read")
        fresh = raw[self.size:]
        need(not fresh or fresh.endswith(b"\n"), "LOG_DAMAGED", "last line is not complete")
        for line in fresh.splitlines():
            try:
                row = json.loads(line)
                kind = row["kind"]
                good = (row["prev"] == self.heads[-1] and row["seq"] == len(self.heads) and type(row["ms"]) is int
                        and set(row) == {"seq", "prev", "ms", "kind"} | self.FIELDS[kind] and line == self._line(row))
            except (ValueError, KeyError, TypeError):
                good = False
            need(good, "LOG_DAMAGED", f"line {len(self.heads)}")
            self._take(row, line)
        self.size, self.digest = len(raw), sha(raw)

    @staticmethod
    def _line(row):
        return json.dumps(row, sort_keys=True, separators=(",", ":")).encode("ascii")

    def _take(self, row, line):
        self.heads.append(sha(line))
        if row["kind"] == "seen":
            need((row["thread"], row["name"]) not in self.seen, "LOG_DAMAGED", f"line {row['seq']}")
            self.seen[(row["thread"], row["name"])] = row
        else:
            self.keys.append(row)

    def add(self, rows):
        """The caller holds the private folder and has called load()."""
        raw = b""
        for fields in rows:
            row = dict(fields, seq=len(self.heads), prev=self.heads[-1], ms=time.time_ns() // 1_000_000)
            line = self._line(row)
            self._take(row, line)
            raw += line + b"\n"
        if raw:
            with open(self.path, "ab") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            whole = self.path.read_bytes()
            need(len(whole) == self.size + len(raw) and whole.endswith(raw), "LOG_DAMAGED", "changed while writing")
            self.size, self.digest = len(whole), sha(whole)

    def key_at(self, who, seq=None):
        """The key that counted for this name when line seq was written, or now."""
        current = None
        for row in self.keys:
            if row["who"] == who and (seq is None or row["seq"] < seq):
                current = row["public"] if row["kind"] == "key" else None
        return current
