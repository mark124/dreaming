"""Checks of the idea stages' controller (remctl.py) in a throwaway config folder.
The agents are simulated by writing the files they would write.

Run: python tests/test_remctl.py
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "plugin"
REM = ROOT / "scripts" / "remctl.py"
fails = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ((" :: " + str(detail)[:400]) if detail and not ok else ""))
    if not ok:
        fails.append(name)


def note(folder, name, desc, body, typ="project", modified="2026-12-01"):
    (folder / name).write_text(f"---\nname: {name[:-3]}\ndescription: {desc}\nmetadata:\n  type: {typ}\n"
                               f"  modified: {modified}T00:00:00Z\n---\n{body}\n", encoding="utf-8")


tmp = Path(tempfile.mkdtemp(prefix="remtest_"))
env = dict(os.environ, CLAUDE_CONFIG_DIR=str(tmp / "claude"), DREAMING_HOME=str(tmp / "dreaming"),
           PYTHONIOENCODING="utf-8")
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.update(CLAUDE_CONFIG_DIR=env["CLAUDE_CONFIG_DIR"], DREAMING_HOME=env["DREAMING_HOME"])
import dreamctl  # noqa: E402


def make_project(name):
    project = tmp / name
    project.mkdir()
    p = dreamctl.resolve(str(project))
    mem = Path(p["memory"])
    mem.mkdir(parents=True)
    Path(p["home"]).mkdir(parents=True, exist_ok=True)
    return project, p, mem


project, p, mem = make_project("proj")
note(mem, "MEMORY.md", "index", "- [Bakery](bakery_site.md)\n- [Secret](secret_plan.md)", typ="index")
note(mem, "bakery_site.md", "Recipe site with 800 recipes and a live API", "Built and deployed. Users: 2k/month. "
     "Open problem: few people come back. See [[newsletter]].", modified="2026-12-02")
note(mem, "newsletter.md", "Email list of 300 home cooks", "Audience built from the site. Linked to [[bakery_site]].")
note(mem, "voice_agent.md", "Phone voice agent tool built for a school board", "Built a voice agent and phone line; "
     "the pipeline answers questions from a dataset of decisions.")
note(mem, "tax_forms.md", "W-9 and invoice paperwork", "Submitted the W-9. Invoice due. Deadline next week.")
note(mem, "spice_dataset.md", "Dataset of aroma compounds for 900 foods", "A dataset and scorer built from public "
     "data; recipes and site pages use it.")
note(mem, "secret_plan.md", "Private patent plan", "Do not share. Built prototype.")
note(mem, "diary_notes.md", "Daily diary", "Built a habit. Personal.")
PROFILE = Path(p["home"], "profile.md")
PROFILE.write_text("# Profile\n## Never open or describe these notes\nsecret_plan.md\n", encoding="utf-8")


def rem(*args, proj=None):
    r = subprocess.run([sys.executable, str(REM), *args, "--project", str(proj or project)], capture_output=True,
                       text=True, env=env, encoding="utf-8")
    try:
        return json.loads(r.stdout), r
    except ValueError:
        return None, r


def textfile(name, text):
    f = tmp / name
    f.write_text(text, encoding="utf-8")
    return str(f)


# ---- night, named problem via file (with shell-hostile characters)
pf = textfile("p1.txt", 'few people come back to the recipe site; $HOME "quotes" `ticks`\n')
out, r = rem("prepare", "--problem-file", pf)
check("prepare runs", out and "run" in out, r.stdout + r.stderr)
agent = Path(out["agent_dir"])
run1 = out["run"]
check("problem text kept literally", "$HOME" in out["problems"][0]["problem"], out["problems"][0]["problem"])
check("agent folder published (no staging left)", agent.is_dir() and not (Path(run1) / "staging").exists())
check("never-open note not copied", not (agent / "memory" / "secret_plan.md").exists())
check("never-open line scrubbed from index", "secret_plan" not in (agent / "memory" / "MEMORY.md").read_text(encoding="utf-8"))
check("profile copy has no never-open name", "secret_plan" not in (agent / "profile.md").read_text(encoding="utf-8"))
pr = out["problems"][0]
check("home picked by problem words", pr["home"] == "bakery_site.md", pr)
files = [n["file"] for n in pr["asset_notes"]]
check("linked note excluded (not medium distance)", "newsletter.md" not in files, files)
check("paperwork note left out when asset notes exist", "tax_forms.md" not in files, files)
check("index note never a half", "MEMORY.md" not in files)
seeds = json.loads((agent / "seeds.json").read_text(encoding="utf-8"))
check("web search off by default", seeds["web_search"] is False and out["web_search"] is False)
check("night: 2 shown max", seeds["shown_max"] == 2)

# ---- the judge writes a journal; finish; feedback
(agent / "DREAM_JOURNAL.md").write_text(
    "# Dream journal\n12 dreams → 10 → 2 → 1 shown.\n\n## Dream A: Call-a-recipe line   (problem 1)\n"
    "*voice_agent.md · seeded by \"diary_notes.md come back\"*\n> scene\n**The idea:** x\n"
    "- [ ] Keep  - [ ] Discard   Reason: ____\n\n"
    "## Nightmare\nThe diary_notes.md API key has no rotation date.\n", encoding="utf-8")
out2, r = rem("finish", run1)
check("finish reads shown dreams", out2 and out2["shown"] == [{"id": "A", "title": "Call-a-recipe line"}], r.stdout + r.stderr)
check("finish sees nightmare", out2 and out2["nightmare"] is True)
rf = textfile("reason.txt", "cheap to try C:\\work \\1 $(x)\n")
out3, r = rem("feedback", Path(run1).name, "--dream", "A", "--keep", "--reason-file", rf)
check("feedback: only offered asset notes recorded", out3 and out3["asset_notes"] == ["voice_agent.md"], r.stdout + r.stderr)
check("feedback: reason kept literally", out3 and out3["reason"] == "cheap to try C:\\work \\1 $(x)", out3)
j = (agent / "DREAM_JOURNAL.md").read_text(encoding="utf-8")
check("journal box ticked, reason kept out of agent folder", "- [x] Keep  - [ ] Discard" in j and "cheap to try" not in j, j)
out3b, r = rem("feedback", Path(run1).name, "--dream", "B", "--keep")
check("feedback on a dream not shown is refused", out3b and "error" in out3b and r.returncode == 2, r.stdout)
rem("feedback", Path(run1).name, "--dream", "A", "--discard")
out4, r = rem("journal", "--json")
check("later verdict replaces earlier", out4 and out4[0]["shown"][0]["verdict"] == "discard", r.stdout + r.stderr)

# ---- note allowed on run 1, hidden before run 2: its name must not reach run 2 through the nightmare
PROFILE.write_text("# Profile\n## Never open or describe these notes\nsecret_plan.md\ndiary_notes.md\n", encoding="utf-8")
out5, r = rem("prepare")
check("night prepare (no problem) runs", out5 and "run" in out5, r.stdout + r.stderr)
a5 = Path(out5["agent_dir"])
pn = (a5 / "past_nightmares.md").read_text(encoding="utf-8")
check("newly hidden note's text not carried into past nightmares", "diary_notes" not in pn and "rotation" not in pn, pn)
check("no problem named: seeds from recent notes", all(pp["home"] for pp in out5["problems"])
      and out5["problems"][0]["problem"].startswith("(state"))
check("unfinished run not in journal list", len(rem("journal", "--json")[0]) == 1)

# ---- day mode
cf = textfile("ctx.txt", "Working on the email list. Tried a giveaway already.\nsecret_plan.md is relevant.\n")
out6, r = rem("prepare", "--day", "--problem-file", textfile("p2.txt", "need more email signups\n"), "--context-file", cf)
check("day prepare runs", out6 and out6["mode"] == "day", r.stdout + r.stderr)
a6 = Path(out6["agent_dir"])
s6 = json.loads((a6 / "seeds.json").read_text(encoding="utf-8"))
check("day: one problem, no search, one shown", len(s6["problems"]) == 1 and s6["web_search"] is False
      and s6["shown_max"] == 1, s6)
check("day: no past nightmares carried", not (a6 / "past_nightmares.md").exists())
check("day: context staged and scrubbed", (a6 / "context.md").exists()
      and "secret_plan" not in (a6 / "context.md").read_text(encoding="utf-8"))
check("kept/discarded note weights used", out6["feedback_rows_used"] == 1)
(a6 / "DREAM_JOURNAL.md").write_text("# J\n## Dream A: X   (problem 1)\n*a.md*\n\n## Nightmare\nNot applicable (daydream).\n",
                                     encoding="utf-8")
o6f, r = rem("finish", out6["run"])
check("'not applicable' is not a nightmare", o6f and o6f["nightmare"] is False, r.stdout + r.stderr)
out7, r = rem("prepare", "--day", "--problem-file", textfile("p3.txt", "one\ntwo\n"))
check("day: two problems refused", out7 and "error" in out7, r.stdout)

# ---- web search switch, and the search hand-off
cfgf = Path(p["home"], "config.json")
cfgf.write_text(json.dumps({"rem_web_search": True}), encoding="utf-8")
out8, r = rem("prepare", "--problem-file", pf)
check("config turns search on (night)", out8 and out8["web_search"] is True, r.stdout + r.stderr)
o, r = rem("search-in", out8["run"])
check("search-in refuses without prior_art_in.md", o and "error" in o)
(Path(out8["agent_dir"]) / "prior_art_in.md").write_text("- D1: phone line that explains recipes\n", encoding="utf-8")
o, r = rem("search-in", out8["run"])
sd = Path(o["search_dir"]) if o and "search_dir" in o else None
check("search folder holds only the idea lines", sd and sorted(x.name for x in sd.iterdir()) == ["prior_art_in.md"]
      and sd.parent == Path(out8["run"]), r.stdout)
(sd / "prior_art.md").write_text("## D1\n- found nothing\n", encoding="utf-8")
o, r = rem("search-out", out8["run"])
check("search-out hands results to the judge", (Path(out8["agent_dir"]) / "prior_art.md").exists(), r.stdout)
out8d, r = rem("prepare", "--day", "--problem-file", pf)
check("search never on for daydream", out8d and out8d["web_search"] is False)
cfgf.unlink()

# ---- runs of another project, or outside rem_runs, are refused
project2, p2, mem2 = make_project("other")
note(mem2, "x.md", "x", "built a tool")
o, r = rem("finish", run1, proj=project2)
check("another project's run is refused", o and "error" in o and r.returncode == 2, r.stdout)
o, r = rem("finish", str(tmp))
check("a non-run folder is refused", o and "error" in o)

# ---- bad seeds file and a failed prepare leave nothing behind
before = set(Path(p["home"], "rem_runs").iterdir())
o, r = rem("prepare", "--seeds", textfile("s.json", json.dumps([{"home": "no_such_note.md"}])))
after = set(Path(p["home"], "rem_runs").iterdir())
check("unknown seed home stops prepare", o and "error" in o, r.stdout)
check("failed prepare leaves no run folder", before == after, after - before)
o, r = rem("prepare", "--seeds", textfile("s2.json", json.dumps({"a": 1})))
check("malformed seeds refused before staging", o and "error" in o and set(Path(p["home"], "rem_runs").iterdir()) == after)

# ---- a never-open line that matches nothing stops the run
PROFILE.write_text("# Profile\n## Never open or describe these notes\nsecret_plan.md\nmisspelt_note.md\n", encoding="utf-8")
o, r = rem("prepare")
check("unmatched never-open line stops prepare", o and "error" in o and r.returncode != 0, r.stdout)

print("\nall passed" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
