"""Says in public how the ordinary day went. Every word that it can say stands in this file. From the result it takes only
yes or no for each step, whole numbers, and versions and hashes that have the expected form.

  python -I -S -B public_result.py RESULT_FOLDER EXIT_CODE
"""
import json
import os
import re
import sys
from pathlib import Path

ICON = "the icon is on the desktop"
STEPS = """a line that was made for another Python stops, and nothing is there yet
the first line checks both programs, installs AgentHub, and wants to open the page
the program, the settings and the empty thread are there
the icon is on the desktop
the same line again only opens the page
the page shows four agents without keys, and no alarm
anna makes a key, the owner pastes the answer, and both see the same code
ben makes a key, the owner pastes the answer, and both see the same code
carl makes a key, the owner pastes the answer, and both see the same code
dora makes a key, the owner pastes the answer, and both see the same code
a task for all four
anna finds the task, reads it and answers
ben finds the task, reads it and answers
carl finds the task, reads it and answers
dora finds the task, reads it and answers
the task is done, all four agents work, and there is no alarm
titles are hidden until the owner shows them
then the owner reads the answers
they agree only when the last one has signed yes
the owner stops all work, and an agent sees it
work goes on
the page was ended by force and started again: everything is still there
a second thread with update=yes
the page shows both threads, and a task goes into the second one
a next version does not come in without update=yes
while another program holds a file, the update stops, says so, and changes nothing
and the first version is still complete
the update
the next version runs with the old keys and messages
the way back: the first version runs again, with everything
every page that was started has ended
the guard had to refuse nothing""".split("\n")
FORMS = dict(archive="[0-9a-f]{64}", this_file="[0-9a-f]{64}", python_sha256="[0-9a-f]{64}", ssh_keygen_sha256="[0-9a-f]{64}", system=r"(Windows|Linux)[0-9. ]{0,20}", file_system="[A-Z0-9]{0,8}", python=r"3\.[0-9]{1,2}\.[0-9]{1,3}")


def report(folder):
    """The lines for a result, and one line in short."""
    found = list(folder.glob("day-*.json"))
    if len(found) != 1:
        return ["There is no result."]
    result = json.loads(found[0].read_text("utf-8"))
    went, others = {}, 0
    for step in result["steps"]:
        name = ICON if str(step["step"]).startswith(ICON) else step["step"]
        others += name not in STEPS
        went[name] = step["ok"] is True and went.get(name, True)
    word = lambda name: "not there" if name not in went else "ok" if went[name] else "WRONG"
    count = [sum(word(name) == one for name in STEPS) for one in ("ok", "WRONG", "not there")]
    lines = [f"{name}: {result[name]}" for name, form in FORMS.items() if isinstance(result[name], str) and re.fullmatch(form, result[name])]
    lines += [f"{name}: {result[name]}" for name in ("seconds", "files_left", "bytes_left") if type(result[name]) is int and 0 <= result[name] < 10 ** 9]
    lines += [f"tries that the guard refused: {min(len(result['refused']), 9999)}", "ended early: " + ("yes" if result["ended_early"] else "no"), f"steps that this file does not know: {min(others, 9999)}"]
    lines += [f"{word(name)}: {name}" for name in STEPS]
    return lines + [f"{count[0]} steps ok, {count[1]} wrong, {count[2]} not there. On Linux the two steps with a held file are never there."]


try:
    said = report(Path(sys.argv[1]))
except Exception:       # whatever it is, nobody outside needs the words of it
    said = ["The result could not be read."]
said.append("exit code of the day: " + (sys.argv[2] if re.fullmatch("[0-9]{1,3}", sys.argv[2]) else "unknown"))
print("\n".join(said))
print("::notice title=ordinary day::" + " ".join(said[-2:]))
if os.environ.get("GITHUB_STEP_SUMMARY"):
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
        stream.write("```\n" + "\n".join(said) + "\n```\n")
