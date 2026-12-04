"""Dreaming, idea stages: REM (night) and daydream (day). The non-AI steps.

The filing pass (dreamctl.py) keeps memory notes true. These stages use the
same notes to make new ideas: a cheap generator writes many short dreams,
each seeded by a live problem plus one "medium-distance" note that holds a
real asset; a strict judge keeps at most two, and names one unowned risk.

  python remctl.py prepare [--day] [--problem TEXT]... [--seeds FILE]
                                     copy + filter memory, pick seeds and asset notes
  python remctl.py finish RUN        check the journal exists, add it to the journal index
  python remctl.py feedback RUN --dream A --keep|--discard [--reason TEXT]
                                     record the owner's verdict; later runs use it
  python remctl.py journal [--json]  list recent journals and their verdicts

Every command takes --project DIR (default: current folder). Files live beside
the filing pass's, in ~/.claude-dreaming/<project-slug>/: rem_runs/, rem_feedback.jsonl.

Design notes (see README): seeds are live problems, not two random notes;
asset notes are picked at MEDIUM distance from the problem's home note (not
linked, some shared words), because "mostly familiar plus one unusual
ingredient" beats maximum distance in the research on idea generation.
"""
import argparse
import json
import random
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dreamctl  # noqa: E402

NOT_A_HALF = re.compile(r"^(_|memory\.md$)", re.I)  # index and housekeeping notes
STOP = set("""a an the and or of to in on for with by at from is are was were be been it its this that these those
as not no but if then so we i you he she they them his her our my your their me one two new via per about after
before into out up down over under all any each more most less than also only just still now use used using see
note notes memory why how claude user owner""".split())
ASSET = re.compile(r"\b(built|build|tool|script|pipeline|dataset|data set|api|model|repo|deployed|live|app|site|"
                   r"page|recipes?|scorer|benchmark|corpus|simulator|plugin|audience|users?|customers?|channel|"
                   r"followers|database|sqlite|index|prototype|service|agent)\b", re.I)
PAPERWORK = re.compile(r"\b(submitted|deadline|due|registered|portal|invoice|w-9|nda|certif\w*|budget|"
                       r"application|declined|rejected|password|login|billing)\b", re.I)
LINK = re.compile(r"\[\[([^\]|#]+)|\]\(([^)#]+?\.md)\)")
TARGET_DISTANCE = 0.85
NIGHT = {"problems": 3, "assets_per_problem": 8, "dreams_per_problem": 4, "shown_max": 2, "searches": True}
DAY = {"problems": 1, "assets_per_problem": 6, "dreams_per_problem": 6, "shown_max": 1, "searches": False}


def now():
    return datetime.now(timezone.utc)


def words(text):
    return {w for w in re.findall(r"[a-z][a-z0-9]{3,}", text.lower()) if w not in STOP and not w.isdigit()}


def links(text):
    found = set()
    for a, b in LINK.findall(text):
        n = (a or b).strip().split("/")[-1].lower()
        found.add(n[:-3] if n.endswith(".md") else n)
    return found


def meta(text):
    d = re.search(r"^description:\s*(.+)$", text, re.M)
    t = re.search(r"^\s*type:\s*(\w+)", text, re.M)
    m = re.search(r"modified:\s*['\"]?(\d{4}-\d{2}-\d{2})", text)
    return (d.group(1).strip().strip('"') if d else ""), (t.group(1).lower() if t else ""), (m.group(1) if m else "")


def load_notes(view):
    notes = {}
    for p in sorted(Path(view).glob("*.md")):
        text = p.read_text(encoding="utf-8", errors="replace")
        desc, typ, mod = meta(text)
        notes[p.stem.lower()] = dict(file=p.name, desc=desc, type=typ, modified=mod or "0000",
                                     links=links(text), words=words(desc + " " + text[:3000]),
                                     asset=len(ASSET.findall(text)) - len(PAPERWORK.findall(text)))
    nbr = {k: set() for k in notes}
    for k, n in notes.items():
        for o in n["links"]:
            if o in notes and o != k:
                nbr[k].add(o)
                nbr[o].add(k)
    return notes, nbr


def distance(notes, nbr, x, y):
    """0 = linked, 0.3 = share a neighbor, else 1 - word Jaccard."""
    if y in nbr[x]:
        return 0.0
    if nbr[x] & nbr[y]:
        return 0.3
    wx, wy = notes[x]["words"], notes[y]["words"]
    return 1.0 - len(wx & wy) / max(1, len(wx | wy))


def feedback_weights(home):
    """Asset notes behind kept dreams get a bonus; behind discarded ones, a penalty."""
    w = {}
    f = Path(home) / "rem_feedback.jsonl"
    if not f.exists():
        return w
    for line in f.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        for n in r.get("asset_notes", []):
            w[n.lower()] = w.get(n.lower(), 0) + (3 if r.get("verdict") == "keep" else -2)
    return w


def past_nightmares(rem_runs, limit=10):
    """The nightmare sections of earlier journals, so the judge does not raise the same risk twice."""
    found = []
    for j in sorted(Path(rem_runs).glob("*/agent/DREAM_JOURNAL.md"), reverse=True)[:limit]:
        m = re.search(r"^## Nightmare\s*\n(.+?)(?=^## |\Z)", j.read_text(encoding="utf-8", errors="replace"), re.M | re.S)
        if m and m.group(1).strip():
            found.append(f"- {j.parent.parent.name}: {' '.join(m.group(1).split())[:400]}")
    return found


def pick_home(notes, cands, text):
    """The note that best matches a problem's words (the problem's 'home')."""
    w = words(text)
    best = max(cands, key=lambda k: (len(w & notes[k]["words"]), notes[k]["modified"]), default=None)
    return best if best and w & notes[best]["words"] else None


def cmd_prepare(a):
    p = dreamctl.resolve(a.project)
    mem = Path(p["memory"])
    if not mem.is_dir():
        return dreamctl.out({"error": "no memory folder", "memory": str(mem)}) or 1
    cfg = p["config"]
    mode = DAY if a.day else NIGHT
    matched, unmatched = dreamctl.never_open_list(p["profile"], cfg, mem)
    if unmatched:
        return dreamctl.out({"error": "never-open entries match no note; fix the profile or config first",
                             "unmatched": unmatched}) or 2
    skip = set(matched)
    rem_runs = Path(p["home"]) / "rem_runs"
    run = rem_runs / (now().strftime("%Y-%m-%d_%H%M%S") + ("_day" if a.day else "_night"))
    n = 2
    while run.exists():
        run = run.with_name(run.name.split("~")[0] + f"~{n}")
        n += 1
    agent = run / "agent"
    view = agent / "memory"
    dreamctl.copy_md(mem, view, skip)
    scrubbed = dreamctl.scrub_view(view, skip)
    if p["profile"]:
        (agent / "profile.md").write_text(Path(p["profile"]).read_text(encoding="utf-8", errors="replace"),
                                          encoding="utf-8")
        dreamctl.scrub_file(agent / "profile.md", dreamctl.privacy.patterns(skip))

    notes, nbr = load_notes(view)
    typed = [k for k, n in notes.items() if not NOT_A_HALF.match(n["file"]) and n["type"] == "project"]
    cands = typed or [k for k, n in notes.items() if not NOT_A_HALF.match(n["file"])]
    fw = feedback_weights(p["home"])

    def asset_score(k):
        return notes[k]["asset"] + fw.get(notes[k]["file"].lower(), 0)

    seeds = []
    for t in a.problem or []:
        seeds.append({"problem": t, "home": None})
    if a.seeds:
        seeds += json.loads(Path(a.seeds).read_text(encoding="utf-8"))
    if not seeds:  # no problem named: the most recent notes; the generator states each one's open problem
        recent = sorted(cands, key=lambda k: notes[k]["modified"], reverse=True)[:mode["problems"] * 4]
        rng = random.Random(a.seed)
        for k in rng.sample(recent, min(mode["problems"], len(recent))):
            seeds.append({"problem": None, "home": notes[k]["file"]})
    seeds = seeds[:max(mode["problems"], len(a.problem or []))]

    problems = []
    for s in seeds:
        home = Path(s["home"]).stem.lower() if s.get("home") else pick_home(notes, cands, s["problem"] or "")
        if home and home not in notes:
            return dreamctl.out({"error": "seed home note not in the memory copy", "home": s["home"]}) or 2
        pool = [y for y in cands if y != home and (not home or y not in nbr[home])]
        if home:
            near = sorted(pool, key=lambda y: abs(distance(notes, nbr, home, y) - TARGET_DISTANCE))[:40]
        else:
            near = pool
        picks = sorted(near, key=asset_score, reverse=True)[:mode["assets_per_problem"]]
        problems.append({"problem": s["problem"] or "(state the open problem in the home note)",
                         "home": notes[home]["file"] if home else None,
                         "asset_notes": [{"file": notes[y]["file"],
                                          "distance": round(distance(notes, nbr, home, y), 3) if home else None}
                                         for y in picks]})
    nightmares = past_nightmares(rem_runs)
    (agent / "past_nightmares.md").write_text("Risks already raised in earlier journals (do not raise again):\n"
                                              + ("\n".join(nightmares) or "- none"), encoding="utf-8")
    plan = {"mode": "day" if a.day else "night", "created": now().isoformat(timespec="seconds"),
            "dreams_per_problem": mode["dreams_per_problem"], "shown_max": mode["shown_max"],
            "web_search": mode["searches"], "problems": problems}
    dreamctl.write_atomic(agent / "seeds.json", json.dumps(plan, indent=1, ensure_ascii=False))
    dreamctl.write_atomic(run / "run.json", json.dumps({"mode": plan["mode"], "project": p["project"],
                                                         "created": plan["created"], "hidden": len(skip),
                                                         "lines_scrubbed": scrubbed}, indent=1))
    dreamctl.out({"run": str(run), "agent_dir": str(agent), "mode": plan["mode"], "notes_in_view": len(notes),
                  "hidden_notes": len(skip), "lines_scrubbed": scrubbed, "problems": problems,
                  "dreams_total": len(problems) * mode["dreams_per_problem"], "shown_max": mode["shown_max"],
                  "web_search": mode["searches"], "feedback_rows_used": len(fw)})
    return 0


def _shown(journal):
    return re.findall(r"^## Dream ([A-Z]):\s*(.+?)\s*(?:\(problem.*)?$", journal, re.M)


def _has_nightmare(journal):
    m = re.search(r"^## Nightmare\s*\n(.*?)(?=^## |\Z)", journal, re.M | re.S)
    body = " ".join(m.group(1).split()).lower() if m else ""
    return bool(body) and not re.match(r"(no nightmare|not applicable|none\b|n/a)", body)


def cmd_finish(a):
    run = Path(a.run)
    j = run / "agent" / "DREAM_JOURNAL.md"
    if not j.exists():
        return dreamctl.out({"error": "the judge wrote no DREAM_JOURNAL.md", "run": str(run)}) or 1
    text = j.read_text(encoding="utf-8", errors="replace")
    info = json.loads((run / "run.json").read_text(encoding="utf-8"))
    info.update(finished=now().isoformat(timespec="seconds"), shown=[{"id": i, "title": t} for i, t in _shown(text)],
                has_nightmare=_has_nightmare(text))
    dreamctl.write_atomic(run / "run.json", json.dumps(info, indent=1, ensure_ascii=False))
    dreamctl.out({"run": str(run), "journal": str(j), "shown": info["shown"], "nightmare": info["has_nightmare"]})
    return 0


def cmd_feedback(a):
    run = Path(a.run)
    seeds = json.loads((run / "agent" / "seeds.json").read_text(encoding="utf-8"))
    journal = (run / "agent" / "DREAM_JOURNAL.md").read_text(encoding="utf-8", errors="replace")
    m = re.search(r"^## Dream %s:.*?\n\*(.+?)\*" % re.escape(a.dream.upper()), journal, re.M)
    notes = re.findall(r"[\w.\-]+\.md", m.group(1)) if m else []
    del seeds  # read only to confirm this is a REM run folder
    row = {"time": now().isoformat(timespec="seconds"), "run": run.name, "dream": a.dream.upper(),
           "verdict": "keep" if a.keep else "discard", "reason": a.reason or "", "asset_notes": notes}
    home = Path(dreamctl.resolve(a.project)["home"])
    home.mkdir(parents=True, exist_ok=True)
    with open(home / "rem_feedback.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    # tick the box in the journal so the file shows the verdict too
    box = "- [x] Keep  - [ ] Discard" if a.keep else "- [ ] Keep  - [x] Discard"
    jp = run / "agent" / "DREAM_JOURNAL.md"
    parts = re.split(r"(?=^## )", journal, flags=re.M)
    for i, part in enumerate(parts):
        if re.match(r"## Dream %s:" % re.escape(a.dream.upper()), part):
            parts[i] = re.sub(r"- \[.\] Keep\s+- \[.\] Discard\s+Reason:.*",
                              f"{box}   Reason: {a.reason or '-'}", part)
    dreamctl.write_atomic(jp, "".join(parts))
    dreamctl.out(row)
    return 0


def cmd_journal(a):
    home = Path(dreamctl.resolve(a.project)["home"])
    fb = {}
    f = home / "rem_feedback.jsonl"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                fb[(r["run"], r["dream"])] = r["verdict"]
            except (ValueError, KeyError):
                pass
    rows = []
    for rj in sorted((home / "rem_runs").glob("*/run.json"), reverse=True)[:a.limit]:
        info = json.loads(rj.read_text(encoding="utf-8"))
        run = rj.parent
        rows.append({"run": str(run), "mode": info.get("mode"), "finished": info.get("finished"),
                     "journal": str(run / "agent" / "DREAM_JOURNAL.md"),
                     "shown": [dict(s, verdict=fb.get((run.name, s["id"]), "open")) for s in info.get("shown", [])]})
    if a.json:
        dreamctl.out(rows)
    else:
        for r in rows:
            print(r["run"], r["mode"], "; ".join(f"{s['id']} {s['title']} [{s['verdict']}]" for s in r["shown"]) or "(none shown)")
    return 0


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn):
        sp = sub.add_parser(name)
        sp.add_argument("--project")
        sp.set_defaults(fn=fn)
        return sp

    sp = add("prepare", cmd_prepare)
    sp.add_argument("--day", action="store_true", help="daydream: one problem, quick, no web search")
    sp.add_argument("--problem", action="append", help="a live problem in plain words (repeatable)")
    sp.add_argument("--seeds", help="JSON list of {problem, home}")
    sp.add_argument("--seed", type=int)
    sp = add("finish", cmd_finish)
    sp.add_argument("run")
    sp = add("feedback", cmd_feedback)
    sp.add_argument("run")
    sp.add_argument("--dream", required=True)
    g = sp.add_mutually_exclusive_group(required=True)
    g.add_argument("--keep", action="store_true")
    g.add_argument("--discard", action="store_true")
    sp.add_argument("--reason")
    sp = add("journal", cmd_journal)
    sp.add_argument("--json", action="store_true")
    sp.add_argument("--limit", type=int, default=10)
    a = ap.parse_args()
    try:
        return a.fn(a)
    except dreamctl.ConfigError as e:
        dreamctl.out({"error": str(e)})
        return 2


if __name__ == "__main__":
    sys.exit(main())
