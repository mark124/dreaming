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
    mod = f"  modified: {modified}T00:00:00Z\n" if modified else ""
    (folder / name).write_text(f"---\nname: {name[:-3]}\ndescription: {desc}\nmetadata:\n  type: {typ}\n{mod}---\n"
                               f"{body}\n", encoding="utf-8")


tmp = Path(tempfile.mkdtemp(prefix="remtest_"))
env = dict(os.environ, CLAUDE_CONFIG_DIR=str(tmp / "claude"), DREAMING_HOME=str(tmp / "dreaming"),
           PYTHONIOENCODING="utf-8")
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.update(CLAUDE_CONFIG_DIR=env["CLAUDE_CONFIG_DIR"], DREAMING_HOME=env["DREAMING_HOME"])
import dreamctl  # noqa: E402
import remctl  # noqa: E402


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
note(mem, "secret_plan.md", "Private patent plan", "Do not share this plan with anyone. Built prototype.")
note(mem, "diary_notes.md", "Daily diary", "Built a habit. Personal.")
# Claude Code auto-memory style: no modified date, type reference
note(mem, "recipe_api_reference.md", "Public recipe API with 800 recipes and a scorer",
     "The API and dataset are live; customers use it.", typ="reference", modified=None)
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
check("file outside the inbox is not deleted", Path(pf).exists())
check("agent folder published (no staging left)", agent.is_dir() and not (Path(run1) / "staging").exists())
check("never-open note not copied", not (agent / "memory" / "secret_plan.md").exists())
check("never-open line scrubbed from index", "secret_plan" not in (agent / "memory" / "MEMORY.md").read_text(encoding="utf-8"))
prof = (agent / "profile.md").read_text(encoding="utf-8")
check("profile copy has no never-open list", "secret_plan" not in prof and "already left out" in prof, prof)
pr = out["problems"][0]
check("home picked by problem words", pr["home"] == "bakery_site.md", pr)
files = [n["file"] for n in pr["asset_notes"]]
check("linked note excluded (not medium distance)", "newsletter.md" not in files, files)
check("paperwork note left out when asset notes exist", "tax_forms.md" not in files, files)
check("index note never a half", "MEMORY.md" not in files)
check("each problem says how many dreams", all(x["dreams"] >= 1 for x in out["problems"]))
seeds = json.loads((agent / "seeds.json").read_text(encoding="utf-8"))
check("web search off by default", seeds["web_search"] is False and out["web_search"] is False)
check("night: 2 shown max", seeds["shown_max"] == 2)

# ---- the judge writes a journal; finish; feedback
(agent / "DREAM_JOURNAL.md").write_text(
    "# Dream journal\n12 dreams → 10 → 2 → 1 shown.\n\n## Dream A: Call-a-recipe line   (problem 1)\n\n"
    "*voice_agent.md · seeded by \"come back\"*\n> scene\n**The idea:** x\n"
    "- [ ] Keep  - [ ] Discard   Reason: ____\n\n"
    "## Nightmare\n" + "The key on the site has no rotation date and nobody owns it. " * 8 + "See diary_notes.md.\n",
    encoding="utf-8")
out2, r = rem("finish", out["run_name"])
check("finish reads shown dreams", out2 and out2["shown"] == [{"id": "A", "title": "Call-a-recipe line"}], r.stdout + r.stderr)
check("finish sees nightmare", out2 and out2["nightmare"] is True)
rf = textfile("reason.txt", "cheap to try C:\\work \\1 $(x)\n")
out3, r = rem("feedback", out["run_name"], "--dream", "A", "--keep", "--reason-file", rf)
check("feedback: offered asset note found past a blank line", out3 and out3["asset_notes"] == ["voice_agent.md"],
      r.stdout + r.stderr)
check("feedback: reason kept literally", out3 and out3["reason"] == "cheap to try C:\\work \\1 $(x)", out3)
j = (agent / "DREAM_JOURNAL.md").read_text(encoding="utf-8")
check("journal box ticked, reason kept out of agent folder", "- [x] Keep  - [ ] Discard" in j and "cheap to try" not in j, j)
out3b, r = rem("feedback", out["run_name"], "--dream", "B", "--keep")
check("feedback on a dream not shown is refused", out3b and "error" in out3b and r.returncode == 2, r.stdout)
rem("feedback", out["run_name"], "--dream", "A", "--discard")
out4, r = rem("journal", "--json")
check("later verdict replaces earlier", out4 and out4[0]["shown"][0]["verdict"] == "discard", r.stdout + r.stderr)

# ---- a note allowed on run 1 and hidden before run 2 must not reach run 2 through the nightmare
PROFILE.write_text("# Profile\n## Never open or describe these notes\nsecret_plan.md\ndiary_notes.md\n", encoding="utf-8")
out5, r = rem("prepare")
check("night prepare (no problem) runs", out5 and "run" in out5, r.stdout + r.stderr)
a5 = Path(out5["agent_dir"])
pn = (a5 / "past_nightmares.md").read_text(encoding="utf-8")
check("newly hidden note's nightmare not carried (citation past 400 chars)",
      "diary_notes" not in pn and "rotation" not in pn, pn)
check("reference-type notes can be assets", any(n["file"] == "recipe_api_reference.md"
      for x in out5["problems"] for n in x["asset_notes"]), out5["problems"])
check("no problem named: seeds from recent notes", all(x["home"] for x in out5["problems"])
      and out5["problems"][0]["problem"].startswith("(state"))
check("unfinished run not in journal list", len(rem("journal", "--json")[0]) == 1)

# ---- day mode, inputs from the inbox
inbox = Path(rem("inbox")[0]["inbox"])
cf = inbox / "context.txt"
cf.write_text("Working on the email list. Tried a giveaway already.\nsecret_plan.md is relevant.\n"
              "Do not share this plan with anyone. Built prototype.\n", encoding="utf-8")
pf2 = inbox / "problem.txt"
pf2.write_text("need more email signups\n", encoding="utf-8")
out6, r = rem("prepare", "--day", "--problem-file", str(pf2), "--context-file", str(cf))
check("day prepare runs", out6 and out6["mode"] == "day", r.stdout + r.stderr)
check("inbox input files deleted once read", not cf.exists() and not pf2.exists())
a6 = Path(out6["agent_dir"])
s6 = json.loads((a6 / "seeds.json").read_text(encoding="utf-8"))
check("day: one problem, no search, one shown", len(s6["problems"]) == 1 and s6["web_search"] is False
      and s6["shown_max"] == 1, s6)
check("day: no past nightmares carried", not (a6 / "past_nightmares.md").exists())
ctx = (a6 / "context.md").read_text(encoding="utf-8") if (a6 / "context.md").exists() else ""
check("day: context staged; hidden name and quoted hidden line removed",
      "giveaway" in ctx and "secret_plan" not in ctx and "Do not share" not in ctx, ctx)
check("kept/discarded note weights used", out6["feedback_verdicts_used"] == 1)
(a6 / "DREAM_JOURNAL.md").write_text("# J\n## Dream A: X   (problem 1)\n*a.md*\n\n## Nightmare\nNot applicable (daydream).\n",
                                     encoding="utf-8")
o6f, r = rem("finish", out6["run_name"])
check("'not applicable' is not a nightmare", o6f and o6f["nightmare"] is False, r.stdout + r.stderr)
out7, r = rem("prepare", "--day", "--problem-file", textfile("p3.txt", "one\ntwo\n"))
check("day: two problems refused", out7 and "error" in out7, r.stdout)
o, r = rem("prepare", "--problem-file", textfile("pp.txt", "secret_plan.md\n"))
check("a problem that only names a hidden note is refused", o and "error" in o, r.stdout)
check("'None of the backups...' is a real nightmare", remctl._has_nightmare("## Nightmare\nNone of the backups ran.\n"))
check("'No nightmare tonight.' is none", not remctl._has_nightmare("## Nightmare\nNo nightmare tonight.\n"))

# ---- web search switch, and the search hand-off
cfgf = Path(p["home"], "config.json")
cfgf.write_text(json.dumps({"rem_web_search": True}), encoding="utf-8")
out8, r = rem("prepare", "--problem-file", pf)
check("config turns search on (night)", out8 and out8["web_search"] is True, r.stdout + r.stderr)
o, r = rem("search-in", out8["run_name"])
check("search-in with no file gives no search", o and o.get("ideas") == 0, r.stdout)
(Path(out8["agent_dir"]) / "prior_art_in.md").write_text("- none\n", encoding="utf-8")
o, r = rem("search-in", out8["run_name"])
check("'- none' gives no search", o and o.get("ideas") == 0 and o.get("search_dir") is None, r.stdout)
(Path(out8["agent_dir"]) / "prior_art_in.md").write_text(
    "Header with secret_plan.md\n- D1: phone line that explains recipes from voice_agent.md\n"
    "- D2: secret_plan.md tool\n", encoding="utf-8")
o, r = rem("search-in", out8["run_name"])
sd = Path(o["search_dir"]) if o and o.get("search_dir") else None
sin = (sd / "prior_art_in.md").read_text(encoding="utf-8") if sd else ""
check("search folder holds only the idea lines", sd and sorted(x.name for x in sd.iterdir()) == ["prior_art_in.md"]
      and sd.parent == Path(out8["run"]), r.stdout)
check("search lines filtered (no header, no note names, private line dropped)",
      sin.startswith("- D1: phone line") and ".md" not in sin and "secret" not in sin and "D2" not in sin, sin)
(sd / "prior_art.md").write_text("## D1\n- found nothing\n", encoding="utf-8")
o, r = rem("search-out", out8["run_name"])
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
o, r = rem("finish", os.path.join("..", "x", out["run_name"]))
check("a relative path with folders is refused", o and "error" in o, r.stdout)
bad = Path(p["home"], "rem_runs", "2026-01-01_000000_night")
bad.mkdir()
(bad / "run.json").write_text("{not json", encoding="utf-8")
o, r = rem("journal", "--json")
check("a corrupt run.json does not break the journal list", isinstance(o, list), r.stdout + r.stderr)

# ---- bad seeds and a failed prepare leave nothing behind
before = set(Path(p["home"], "rem_runs").iterdir())
o, r = rem("prepare", "--seeds", textfile("s.json", json.dumps([{"home": "no_such_note.md"}])))
after = set(Path(p["home"], "rem_runs").iterdir())
check("unknown seed home stops prepare", o and "error" in o, r.stdout)
check("failed prepare leaves no run folder", before == after, after - before)
o, r = rem("prepare", "--seeds", textfile("s2.json", json.dumps({"a": 1})))
check("malformed seeds refused before staging", o and "error" in o and set(Path(p["home"], "rem_runs").iterdir()) == after)
o, r = rem("prepare", "--problem-file", str(tmp / "missing.txt"))
check("missing input file gives a clean error", o and "error" in o, r.stdout + r.stderr)

# ---- round-3 regressions
# a full index (links every note) must not make every pair "close"
idx = "\n".join(f"- [[{f.stem}]]" for f in mem.glob("*.md") if f.name != "MEMORY.md")
note(mem, "MEMORY.md", "index", idx, typ="index")
o, r = rem("prepare", "--problem-file", pf)
dists = [n["distance"] for n in o["problems"][0]["asset_notes"]] if o and "problems" in o else []
check("full index does not set every distance to 0.3", dists and any(d != 0.3 for d in dists), dists)
# a hidden note's sentence inside a longer line is caught; upper-case names still work
flt = remctl.Filter({"SECRET_PLAN.MD", "diary_notes.md"}, mem)
check("quoted hidden sentence inside a longer line is dropped",
      "Do not share" not in flt("Earlier we said: Do not share this plan with anyone. Then we moved on.\n"))
check("quoted hidden sentence with no colon is dropped",
      "share this plan" not in flt("He told me do not share this plan with anyone and left\n"))
check("ordinary text passes the filter", "email list" in flt("Working on the email list.\n"))
cf4 = inbox / "context.txt"
cf4.write_text("private summary of the chat\n", encoding="utf-8")
o, r = rem("prepare", "--day", "--problem-file", str(inbox / "missing.txt"), "--context-file", str(cf4))
check("inbox context removed even when the problem file is missing", o and "error" in o and not cf4.exists(), r.stdout)
# inbox files are removed even when prepare stops early
cf3 = inbox / "context.txt"
cf3.write_text("private summary of the chat\n", encoding="utf-8")
pf3 = inbox / "problem.txt"
pf3.write_text("one\ntwo\n", encoding="utf-8")
o, r = rem("prepare", "--day", "--problem-file", str(pf3), "--context-file", str(cf3))
check("inbox emptied even when prepare refuses", o and "error" in o and not cf3.exists() and not pf3.exists(), r.stdout)
# an em-dash dream heading still parses
check("em-dash dream heading parses", remctl._shown("## Dream A — Tap-to-call page\n") == [("A", "Tap-to-call page")])
# search-out caps web text
cfgf.write_text(json.dumps({"rem_web_search": True}), encoding="utf-8")
o9, r = rem("prepare", "--problem-file", pf)
(Path(o9["agent_dir"]) / "prior_art_in.md").write_text("- D1: phone line that explains recipes to cooks\n",
                                                       encoding="utf-8")
o, r = rem("search-in", o9["run_name"])
(Path(o["search_dir"]) / "prior_art.md").write_text("x" * 20000, encoding="utf-8")
rem("search-out", o9["run_name"])
check("search results capped", len((Path(o9["agent_dir"]) / "prior_art.md").read_text(encoding="utf-8")) <= 8000)
cfgf.unlink()

# ---- a never-open line that matches nothing stops the run
PROFILE.write_text("# Profile\n## Never open or describe these notes\nsecret_plan.md\nmisspelt_note.md\n", encoding="utf-8")
o, r = rem("prepare")
check("unmatched never-open line stops prepare", o and "error" in o and r.returncode != 0, r.stdout)

print("\nall passed" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
