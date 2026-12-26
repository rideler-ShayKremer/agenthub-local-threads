"""For agents: make a key, see what waits for you, check the owner's signature, and answer with your own.

  python -I -B agent.py new-key KEY_FILE
  python -I -B agent.py waiting --owner-key PUBLIC --thread ID --me team:writer --key KEY_FILE [--next 20] FOLDER
  python -I -B agent.py read    --owner-key PUBLIC --thread ID MESSAGE_FILE [--by PUBLIC]
  python -I -B agent.py answer  --owner-key PUBLIC --thread ID --me team:writer --key KEY_FILE --state done
                                --title "Draft is ready" --text-file FILE MESSAGE_FILE

--next tells the owner's page in how many minutes you will look again.
In a discussion, answer also takes --seat, --fit, --effort, --model, --vote and --agree. The message says which it needs.
PUBLIC is a line that starts with ssh-ed25519. Get the owner's code from the owner, in your own chat, and compare it
with the code that "read" prints. Keep KEY_FILE where no other agent can read it, never in a thread folder.
"""
import argparse
import json
import os
import secrets
import re
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from core import (NAME, PUBLIC, Box, HubError, check_text, code, folder_id, need, new_key, plain_ancestors, public_key, read_plain,
                  sha, sign, statement, verify)
from jobs import EFFORT, SEAT, STATES, body, header, items, seal


class Thread:
    """One thread folder, seen by one agent. It trusts only files that the owner's page signed."""

    def __init__(self, folder, thread, owner_key, me="", key=None):
        self.folder, self.thread, self.owner_key, self.me = Path(folder).absolute(), thread, " ".join(owner_key.split()[:2]), me
        need(PUBLIC.fullmatch(self.owner_key), "BAD_FIELD", "owner key")
        need(re.fullmatch(r"[a-z0-9-]{1,40}", thread) and re.fullmatch(r"([a-z0-9]+(:[a-z0-9]+)?)?", me), "BAD_FIELD")
        plain_ancestors(self.folder)
        self.known, self.key = {}, Path(key).absolute() if key else None
        need(not self.key or self.folder not in self.key.parents, "KEY_IN_THREAD")
        self.public = public_key(self.key) if key else None

    def read(self, name, by=None):
        """The bytes and the header of a message, if this key signed it. Without a key: the owner's."""
        by = " ".join((by or self.owner_key).split()[:2])
        if (name, by) not in self.known:
            need(isinstance(name, str) and NAME.fullmatch(name) and PUBLIC.fullmatch(by), "BAD_FIELD", "name")
            found, proof = read_plain(self.folder / name, 2_000_000), read_plain(self.folder / (name + ".sig"), 4096)
            need(found, "NOT_FOUND")
            need(proof, "NOT_SIGNED")
            need(verify("signer", by, statement(self.thread, name, found[1]), proof[1].decode("ascii", "replace").replace("\r\n", "\n")), "BAD_SIGNATURE")
            fields, _ = header(found[1].decode("utf-8", "replace"))
            need("unclear" not in fields and fields.get("thread") == self.thread, "UNCLEAR")
            self.known[(name, by)] = found[1], fields
        return self.known[(name, by)]

    def signed(self, by, *kinds):
        """Name, bytes and header of every properly signed message of these kinds, in the order of their numbers."""
        def read(name):
            try:
                return (name, *self.read(name, by))
            except HubError:
                return None
        names = sorted(path.name for path in self.folder.iterdir() if NAME.fullmatch(path.name) and any(f"__{kind}-" in path.name for kind in kinds))
        with ThreadPoolExecutor(4) as pool:
            return [found for found in pool.map(read, names) if found]

    def answers_of(self, address, public):
        """Signed answers of one agent."""
        return [found for found in self.signed(public, address.replace(":", "-") + "__answer") if found[2].get("from") == address]

    def paused(self):
        states = [fields.get("status") for _, _, fields in self.signed(None, "pause", "resume")]
        return bool(states) and states[-1] == "PAUSE"

    def seats(self, fields):
        """The seats of this agent in a discussion. The first one may be used without naming it."""
        mine = {who for who, _, address in (part.partition("=") for part in items(fields.get("names", ""))) if address == self.me}
        return [seat for seat in items(fields.get("seats", "")) if seat.split("/")[0] in mine]

    def holder(self, raw, fields):
        """The other agent that took a task meant for the first one, if its time is not over."""
        keys = dict(part.split("=", 1) for part in items(fields.get("keys", "")) if "=" in part)
        for address, short in keys.items():
            for name, _, said in self.answers_of(address, "ssh-ed25519 " + short) if address != self.me else ():
                fresh = time.time() - (self.folder / name).stat().st_mtime < int(fields.get("hold", "120")) * 60
                if said.get("answers") == sha(raw) and (said.get("task") == "done" or said.get("task") in ("working", "blocked") and fresh):
                    return address
        return None

    def waiting(self):
        """What the owner asked and this agent has not finished. Every entry comes from a message with the owner's signature."""
        jobs, closed, said, open_ones = {}, set(), {}, []
        for name, raw, fields in self.signed(None, "task", "step", "discussion", "closed", "pasted"):
            job = fields.get("task-id") or fields.get("request", "").split(" ")[0]
            if fields.get("status") == "CLOSED":
                closed.add(job)
            elif fields.get("status") == "PASTED" and self.me in items(fields.get("to", "")):
                said.setdefault(fields.get("answers"), {})[fields.get("seat", "")] = fields.get("task")
            elif fields.get("status") in ("TASK", "DISCUSSION") and (self.me in items(fields.get("to", "")) or fields.get("status") == "DISCUSSION" and job in jobs):
                jobs[job] = (name, raw, fields)
        for _, _, fields in self.answers_of(self.me, self.public) if self.public else ():
            said.setdefault(fields.get("answers"), {})[fields.get("seat", "")] = "sealed" if "seal" in fields else fields.get("task")
        for job, (name, raw, fields) in jobs.items():
            answers, seats = said.get(sha(raw), {}), self.seats(fields)
            if fields.get("status") == "DISCUSSION":
                seats = [seat for seat in seats if answers.get(seat) not in ("done", "sealed") and not (seat == seats[0] and answers.get("") == "done")]
                finished = not seats
            else:
                finished = answers.get("") in ("done", "changes") or fields.get("take") == "first" and self.holder(raw, fields)
            if job not in closed and not finished:
                open_ones.append(dict(name=name, kind=fields.get("round") or ("step" if "steps" in fields else "first" if "take" in fields else "task"),
                                      state=answers.get("", "new"), seats=seats, level=fields.get("level", ""), text=body(raw)))
        return open_ones

    def looked(self, minutes):
        """Tell the owner's page that this agent looked just now, and when it will look again. Not signed: it is only a note."""
        need(type(minutes) is int and 0 <= minutes <= 9999, "BAD_FIELD", "next")
        final, temp = self.folder / f"checked__{self.me.replace(':', '-')}.txt", self.folder / f".checked-{uuid.uuid4()}.part"
        temp.write_text(str(minutes), "ascii")
        try:
            os.replace(temp, final)
        except OSError:         # the page may be reading it; the next look will write it again
            temp.unlink(missing_ok=True)

    def _sealed(self, asked, seat):
        """Where the text of a sealed answer waits: beside the key, never in the thread."""
        return Path(f"{self.key}.sealed", f"{asked}-{seat.replace('/', '-')}.json")

    def open_sealed(self):
        """Send the answers whose round is open now. Returns the new file names."""
        sent = []
        for _, _, fields in self.signed(None, "open") if self.key and not self.paused() else ():
            for seat in (part.split("=")[0] for part in items(fields.get("seals", ""))):
                waiting = self._sealed(fields.get("opens", ""), seat)
                if re.fullmatch(r"[0-9a-f]{64}", fields.get("opens", "")) and waiting.is_file():
                    kept = json.loads(waiting.read_text("utf-8"))
                    sent.append(self._send(kept["about"], kept["head"], "done", kept["more"], kept["rest"]))
                    waiting.unlink()
        return sent

    def answer(self, name, state, title, text, seat="", fit=None, effort="", model="", vote="", agree=""):
        raw, fields = self.read(name)
        need(self.me and self.public, "BAD_FIELD", "key")
        need(fields.get("status") in ("TASK", "DISCUSSION"), "NOT_A_TASK")
        need(self.me in items(fields.get("to", "")), "NOT_FOR_YOU")
        need(state in STATES, "BAD_FIELD", "state")
        need(not self.paused(), "PAUSED")
        if fields.get("take") == "first":
            other = self.holder(raw, fields)
            need(not other, "TAKEN", other or "")
        more, kind = [], fields.get("round")
        if kind:
            mine = self.seats(fields)
            seat = seat or (mine[0] if mine else "")
            need(seat in mine, "BAD_FIELD", "seat")
            more = [f"seat: {seat}"]
        if kind and state == "done":
            need(kind != "proposals" or type(fit) is int and 1 <= fit <= 100 and effort in EFFORT, "BAD_FIELD", "fit, effort")
            need(kind != "compare" or SEAT.fullmatch(vote), "BAD_FIELD", "vote")
            need(kind != "agree" or agree in ("yes", "no"), "BAD_FIELD", "agree")
            more += dict(proposals=[f"fit: {fit}", f"effort: {effort}"], compare=[f"vote: {vote}"], agree=[f"agree: {agree}"]).get(kind, [])
        more += [f"model: {check_text(model, 80, 'model', False)}"] if model else []
        title, text = check_text(title, 120, "title", False), check_text(text, 20_000, "text", True)
        head = [f"to: [{fields.get('from', '')}]", "task-id: " + (fields.get("task-id") or fields["request"].split(" ")[0]), f"answers: {sha(raw)}"]
        if fields.get("sealed") != "yes" or state != "done":
            return self._send(name, head, state, more, f"# {title}\n\n{text}\n")
        more.append(f"salt: {secrets.token_hex(32)}")
        rest, kept = f"# {title}\n\n{text}\n", self._sealed(sha(raw), seat)
        kept.parent.mkdir(mode=0o700, exist_ok=True)
        kept.write_text(json.dumps(dict(about=name, head=head, more=more, rest=rest)), "utf-8")
        mark = seal(sha(raw), dict(line.split(": ", 1) for line in more), rest)
        return self._send(name, head, "working", [f"seat: {seat}", f"seal: {mark}"], "# Sealed answer\n\nThe text comes when every participant has sent its seal.\n")

    def _send(self, name, head, state, more, rest):
        box = Box(self.folder, folder_id(self.folder))
        try:
            return box.put(self.me.replace(":", "-"), "answer", str(uuid.uuid4()), lambda day: [
                "---", "from: " + self.me, *head, f"thread: {self.thread}", f"reply-to: [{name[:4]}]", f"about: {name}", f"task: {state}", *more, f"date: {day}", "---", rest],
                lambda new, whole: sign(self.key, statement(self.thread, new, whole)))[1]
        finally:
            box.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    kinds = parser.add_subparsers(dest="do", required=True)
    kinds.add_parser("new-key").add_argument("file")
    for name in ("waiting", "read", "answer"):
        one = kinds.add_parser(name)
        for field in ("--owner-key", "--thread") + (() if name == "read" else ("--me", "--key")):
            one.add_argument(field, required=True)
        if name == "waiting":
            one.add_argument("--next", type=int)
        if name == "read":
            one.add_argument("--by")
        if name == "answer":
            one.add_argument("--state", required=True, choices=STATES)
            one.add_argument("--title", required=True)
            one.add_argument("--text-file", required=True)
            one.add_argument("--fit", type=int)
            for field in ("--seat", "--effort", "--model", "--vote", "--agree"):
                one.add_argument(field, default="")
        one.add_argument("file")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")        # a Windows pipe cannot take every letter of a message
    try:
        path = Path(args.file).absolute()
        if args.do == "new-key":
            public = new_key(path)
            print("public key, for the owner's settings file:", public, "\ncode, to show the owner in your own chat:", code(public))
            return 0
        thread = Thread(path if args.do == "waiting" else path.parent, args.thread, args.owner_key, getattr(args, "me", ""), getattr(args, "key", None))
        if args.do == "waiting":
            print("STOPPED by the owner. Do not work until the owner sends a signed message that work goes on." if thread.paused() else "Work goes on.")
            for name in thread.open_sealed():
                print("opened your sealed answer:", name)
            for row in thread.waiting():
                print(" | ".join([row["name"], row["kind"], row["state"]] + (["as " + ", ".join(row["seats"])] if row["seats"] else []) + (["level: " + row["level"]] if row["level"] else [])))
            if args.next is not None:
                thread.looked(args.next)
        elif args.do == "read":
            raw, _ = thread.read(path.name, args.by)
            print("GOOD signature on", path.name, "\ncode of the signer:", code(args.by or thread.owner_key), "\n")
            print(raw.decode("utf-8", "replace"))
        else:
            print("sent:", thread.answer(path.name, args.state, args.title, Path(args.text_file).read_text("utf-8"), args.seat, args.fit, args.effort, args.model, args.vote, args.agree))
        return 0
    except HubError as error:
        print("STOP:", error)
        return 1


if __name__ == "__main__":
    sys.exit(main())
