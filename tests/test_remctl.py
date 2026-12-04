"""Checks of the idea stages' controller (remctl.py) in a throwaway config folder.
The two agents are simulated by writing dreams_raw.md and DREAM_JOURNAL.md, as they would.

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
project = tmp / "proj"
project.mkdir()
env = dict(os.environ, CLAUDE_CONFIG_DIR=str(tmp / "claude"), DREAMING_HOME=str(tmp / "dreaming"),
           PYTHONIOENCODING="utf-8")
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.update(CLAUDE_CONFIG_DIR=env["CLAUDE_CONFIG_DIR"], DREAMING_HOME=env["DREAMING_HOME"])
import dreamctl  # noqa: E402

p = dreamctl.resolve(str(project))
mem = Path(p["memory"])
mem.mkdir(parents=True)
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
(Path(p["home"])).mkdir(parents=True, exist_ok=True)
Path(p["home"], "profile.md").write_text("# Profile\n## Never open or describe these notes\nsecret_plan.md\n",
                                         encoding="utf-8")


def rem(*args):
    r = subprocess.run([sys.executable, str(REM), *args, "--project", str(project)], capture_output=True,
                       text=True, env=env, encoding="utf-8")
    try:
        return json.loads(r.stdout), r
    except ValueError:
        return None, r


# night, with a named problem
out, r = rem("prepare", "--problem", "few people come back to the recipe site")
check("prepare runs", out and "run" in out, r.stdout + r.stderr)
agent = Path(out["agent_dir"])
check("never-open note not copied", not (agent / "memory" / "secret_plan.md").exists())
check("never-open line scrubbed from index", "secret_plan" not in (agent / "memory" / "MEMORY.md").read_text(encoding="utf-8"))
check("profile copy has no never-open name", "secret_plan" not in (agent / "profile.md").read_text(encoding="utf-8"))
pr = out["problems"][0]
check("home picked by problem words", pr["home"] == "bakery_site.md", pr)
files = [n["file"] for n in pr["asset_notes"]]
check("linked note excluded (not medium distance)", "newsletter.md" not in files, files)
check("asset-rich notes before paperwork", files.index("spice_dataset.md") < files.index("tax_forms.md")
      if "tax_forms.md" in files else True, files)
check("index note never a half", "MEMORY.md" not in files)
seeds = json.loads((agent / "seeds.json").read_text(encoding="utf-8"))
check("night: search on, 2 shown max", seeds["web_search"] is True and seeds["shown_max"] == 2)

# simulate the judge, then finish + feedback
(agent / "DREAM_JOURNAL.md").write_text(
    "# Dream journal\n12 dreams → 10 → 2 → 1 shown.\n\n## Dream A: Call-a-recipe line   (problem 1)\n"
    "*voice_agent.md · seeded by \"come back\"*\n> scene\n**The idea:** x\n- [ ] Keep  - [ ] Discard   Reason: ____\n\n"
    "## Nightmare\nThe API key on the site has no rotation date (bakery_site.md).\n", encoding="utf-8")
out2, r = rem("finish", out["run"])
check("finish reads shown dreams", out2 and out2["shown"] == [{"id": "A", "title": "Call-a-recipe line"}], r.stdout + r.stderr)
check("finish sees nightmare", out2 and out2["nightmare"] is True)
out3, r = rem("feedback", out["run"], "--dream", "A", "--keep", "--reason", "cheap to try")
check("feedback recorded with asset note", out3 and out3["asset_notes"] == ["voice_agent.md"], r.stdout + r.stderr)
j = (agent / "DREAM_JOURNAL.md").read_text(encoding="utf-8")
check("journal box ticked", "- [x] Keep  - [ ] Discard   Reason: cheap to try" in j, j)

out4, r = rem("journal", "--json")
check("journal lists verdict", out4 and out4[0]["shown"][0]["verdict"] == "keep", r.stdout + r.stderr)

# day mode, no problem named -> falls back; past nightmares passed on
out5, r = rem("prepare", "--day", "--problem", "need more email signups")
check("day prepare runs", out5 and out5["mode"] == "day", r.stdout + r.stderr)
a5 = Path(out5["agent_dir"])
s5 = json.loads((a5 / "seeds.json").read_text(encoding="utf-8"))
check("day: one problem, no search, one shown", len(s5["problems"]) == 1 and s5["web_search"] is False
      and s5["shown_max"] == 1, s5)
check("past nightmare carried over", "rotation date" in (a5 / "past_nightmares.md").read_text(encoding="utf-8"))
check("kept dream's note weighted up", out5["feedback_rows_used"] == 1)

(a5 / "DREAM_JOURNAL.md").write_text("# J\n## Dream A: X   (problem 1)\n*a.md*\n\n## Nightmare\nNot applicable (daydream).\n",
                                    encoding="utf-8")
o5f, r = rem("finish", out5["run"])
check("'not applicable' is not a nightmare", o5f and o5f["nightmare"] is False, r.stdout + r.stderr)

out6, r = rem("prepare")
check("no problem named: seeds from recent notes", out6 and all(pp["home"] for pp in out6["problems"])
      and out6["problems"][0]["problem"].startswith("(state"), r.stdout + r.stderr)

# a never-open line that matches nothing stops the run
Path(p["home"], "profile.md").write_text("# Profile\n## Never open or describe these notes\nsecret_plan.md\nmisspelt_note.md\n",
                                         encoding="utf-8")
out7, r = rem("prepare")
check("unmatched never-open line stops prepare", out7 and "error" in out7 and r.returncode != 0, r.stdout)

print("\nall passed" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
