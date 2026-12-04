"""Dreaming, idea stages: REM (night) and daydream (day). The non-AI steps.

The filing pass (dreamctl.py) keeps memory notes true. These stages use the
same notes to make new ideas: a cheap generator writes many short dreams,
each seeded by a live problem plus one "medium-distance" note that holds a
real asset; a strict judge keeps at most two, and names one unowned risk.

  python remctl.py prepare [--day] [--problem-file F] [--context-file F] [--seeds F]
                                     copy + filter memory, pick seeds and asset notes
  python remctl.py search-in RUN     REM with web search on: stage the judge's short idea
                                     descriptions in a separate folder for the prior-art agent
  python remctl.py search-out RUN    hand the prior-art results back to the judge
  python remctl.py finish RUN        check the journal, record what was shown
  python remctl.py feedback RUN --dream A --keep|--discard [--reason-file F]
                                     record the owner's verdict; later runs use it
  python remctl.py journal [--json] [--all]
                                     list recent finished journals and their verdicts

RUN may be a run folder name or its full path; it must be a run of this
project. Every command takes --project DIR (default: current folder). Files
live beside the filing pass's, in ~/.claude-dreaming/<project-slug>/:
rem_runs/ and rem_feedback.jsonl.

Web search is OFF unless config.json sets "rem_web_search": true. Even then
the searching agent is given only the judge's one-line idea descriptions in
its own folder, never the memory copy.

Pairing is a heuristic: asset notes are picked at a medium word distance from
the problem's home note (not linked to it, some shared words), after research
that found "mostly familiar plus one unusual ingredient" combinations do well.
"""
import argparse
import json
import random
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dreamctl  # noqa: E402

privacy = dreamctl.privacy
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
LINK = re.compile(r"\[\[([^\]|#]+)|\]\(([^)#]+?\.md)(?:#[^)]*)?\)")
TARGET_DISTANCE = 0.85
NIGHT = {"problems": 3, "assets_per_problem": 8, "dreams_per_problem": 4, "shown_max": 2}
DAY = {"problems": 1, "assets_per_problem": 6, "dreams_per_problem": 6, "shown_max": 1}
NO_NIGHTMARE = re.compile(r"(no nightmare|not applicable|none\b|n/a)", re.I)
RUN_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{6}_(night|day)(~\d+)?$")


class RunError(Exception):
    pass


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


def frontmatter(text):
    m = re.match(r"---\s*\n(.*?)\n---\s*(\n|$)", text, re.S)
    return m.group(1) if m else ""


def meta(text):
    fm = frontmatter(text)
    d = re.search(r"^description:\s*(.+)$", fm, re.M)
    t = re.search(r"^\s*type:\s*(\w+)", fm, re.M)
    m = re.search(r"^\s*modified:\s*['\"]?(\d{4}-\d{2}-\d{2})", fm, re.M)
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


def verdicts(home):
    """The latest verdict for each (run, dream): later answers replace earlier ones."""
    v = {}
    f = Path(home) / "rem_feedback.jsonl"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                v[(r["run"], r["dream"])] = r
            except (ValueError, KeyError, TypeError):
                continue
    return v


def feedback_weights(home):
    """Asset notes behind kept dreams get a bonus; behind discarded ones, a penalty."""
    w = {}
    for r in verdicts(home).values():
        for n in r.get("asset_notes", []):
            w[n.lower()] = w.get(n.lower(), 0) + (3 if r.get("verdict") == "keep" else -2)
    return w


def nightmare_body(journal):
    m = re.search(r"^## Nightmare[ \t]*\n(.*?)(?=^## |\Z)", journal, re.M | re.S)
    body = " ".join(m.group(1).split()) if m else ""
    return "" if not body or NO_NIGHTMARE.match(body) else body


def past_nightmares(rem_runs, pats, limit=10):
    """Nightmares of earlier FINISHED night runs, filtered through today's never-open list,
    so the judge does not raise the same risk twice."""
    found = []
    for rj in sorted(Path(rem_runs).glob("*_night*/run.json"), reverse=True):
        try:
            info = json.loads(rj.read_text(encoding="utf-8"))
        except ValueError:
            continue
        j = rj.parent / "agent" / "DREAM_JOURNAL.md"
        if not info.get("finished") or not j.is_file():
            continue
        body = nightmare_body(j.read_text(encoding="utf-8", errors="replace"))
        if body:
            body, _ = privacy.scrub_text(body[:400] + "\n", pats) if pats else (body[:400], 0)
            if body.strip():
                found.append(f"- {rj.parent.name}: {body.strip()}")
        if len(found) >= limit:
            break
    return found


def pick_home(notes, cands, text):
    """The note that best matches a problem's words (the problem's 'home')."""
    w = words(text)
    best = max(cands, key=lambda k: (len(w & notes[k]["words"]), notes[k]["modified"]), default=None)
    return best if best and w & notes[best]["words"] else None


def read_lines(path):
    return [ln.strip() for ln in Path(path).read_text(encoding="utf-8").splitlines() if ln.strip()]


def scrubbed(text, pats):
    return privacy.scrub_text(text, pats)[0] if pats else text


def new_run(rem_runs, day):
    """Reserve a fresh run folder atomically."""
    rem_runs.mkdir(parents=True, exist_ok=True)
    base = now().strftime("%Y-%m-%d_%H%M%S") + ("_day" if day else "_night")
    for n in range(1, 100):
        run = rem_runs / (base if n == 1 else f"{base}~{n}")
        try:
            run.mkdir()
            return run
        except FileExistsError:
            continue
    raise RunError("could not reserve a run folder")


def get_run(project, run_arg):
    """A run folder of THIS project's rem_runs, given by name or path; never a symlink."""
    p = dreamctl.resolve(project)
    rem_runs = (Path(p["home"]) / "rem_runs").resolve()
    name = Path(run_arg).name
    run = rem_runs / name
    if not RUN_NAME.match(name) or run.is_symlink() or not run.is_dir() \
            or run.resolve().parent != rem_runs or not (run / "run.json").is_file():
        raise RunError(f"not a REM or daydream run of this project: {run_arg}")
    if Path(run_arg).is_absolute() and Path(run_arg).resolve() != run.resolve():
        raise RunError(f"run path is outside this project's rem_runs folder: {run_arg}")
    return p, run


def cmd_prepare(a):
    p = dreamctl.resolve(a.project)
    mem = Path(p["memory"])
    if not mem.is_dir():
        return dreamctl.out({"error": "no memory folder", "memory": str(mem)}) or 1
    cfg = p["config"]
    mode = DAY if a.day else NIGHT
    web = bool(cfg.get("rem_web_search")) and not a.day
    matched, unmatched = dreamctl.never_open_list(p["profile"], cfg, mem)
    if unmatched:
        return dreamctl.out({"error": "never-open entries match no note; fix the profile or config first",
                             "unmatched": unmatched}) or 2
    skip = set(matched)
    pats = privacy.patterns(skip)

    # Seeds are read and checked before anything is written.
    seeds = [{"problem": t, "home": None} for t in (a.problem or [])]
    if a.problem_file:
        seeds += [{"problem": t, "home": None} for t in read_lines(a.problem_file)]
    if a.seeds:
        raw = json.loads(Path(a.seeds).read_text(encoding="utf-8"))
        if not isinstance(raw, list) or not all(isinstance(s, dict) and (s.get("problem") or s.get("home")) for s in raw):
            return dreamctl.out({"error": "--seeds must be a JSON list of {problem, home} objects"}) or 2
        seeds += [{"problem": s.get("problem"), "home": s.get("home")} for s in raw]
    if len(seeds) > mode["problems"]:
        return dreamctl.out({"error": f"at most {mode['problems']} problem(s) in this mode", "given": len(seeds)}) or 2
    for s in seeds:
        if s["problem"]:
            s["problem"] = " ".join(scrubbed(s["problem"] + "\n", pats).split())[:500]
    context = scrubbed(Path(a.context_file).read_text(encoding="utf-8")[:2000], pats) if a.context_file else ""

    rem_runs = Path(p["home"]) / "rem_runs"
    run = new_run(rem_runs, a.day)
    stage = run / "staging"
    try:
        view = stage / "memory"
        dreamctl.copy_md(mem, view, skip)
        lines_scrubbed = dreamctl.scrub_view(view, skip)
        if p["profile"]:
            prof = Path(p["profile"]).read_text(encoding="utf-8", errors="replace")
            (stage / "profile.md").write_text(scrubbed(prof, pats), encoding="utf-8")
        if context.strip():
            (stage / "context.md").write_text(context, encoding="utf-8")

        notes, nbr = load_notes(view)
        typed = [k for k, n in notes.items() if not NOT_A_HALF.match(n["file"]) and n["type"] == "project"]
        cands = typed or [k for k, n in notes.items() if not NOT_A_HALF.match(n["file"])]
        fw = feedback_weights(p["home"])

        def asset_score(k):
            return notes[k]["asset"] + fw.get(notes[k]["file"].lower(), 0)

        if not seeds:  # no problem named: recent notes; the generator states each one's open problem
            recent = sorted(cands, key=lambda k: notes[k]["modified"], reverse=True)[:mode["problems"] * 4]
            for k in random.Random(a.seed).sample(recent, min(mode["problems"], len(recent))):
                seeds.append({"problem": None, "home": notes[k]["file"]})

        problems = []
        for s in seeds:
            home = None
            if s.get("home"):
                want = str(s["home"]).replace("\\", "/").split("/")[-1].lower()
                home = next((k for k, n in notes.items() if n["file"].lower() == want), None)
                if not home:
                    raise RunError(f"seed home note is not in the memory copy: {s['home']}")
            elif s["problem"]:
                home = pick_home(notes, cands, s["problem"])
            pool = [y for y in cands if y != home and (not home or y not in nbr[home])]
            pool = [y for y in pool if asset_score(y) > 0] or pool
            if home:
                pool = sorted(pool, key=lambda y: abs(distance(notes, nbr, home, y) - TARGET_DISTANCE))[:40]
            picks = sorted(pool, key=asset_score, reverse=True)[:mode["assets_per_problem"]]
            problems.append({"problem": s["problem"] or "(state the open problem in the home note)",
                             "home": notes[home]["file"] if home else None,
                             "asset_notes": [{"file": notes[y]["file"],
                                              "distance": round(distance(notes, nbr, home, y), 3) if home else None}
                                             for y in picks]})
        if not a.day:
            nm = past_nightmares(rem_runs, pats)
            (stage / "past_nightmares.md").write_text(
                "Risks already raised in earlier journals (do not raise again):\n" + ("\n".join(nm) or "- none") + "\n",
                encoding="utf-8")
        plan = {"mode": "day" if a.day else "night", "created": now().isoformat(timespec="seconds"),
                "dreams_per_problem": mode["dreams_per_problem"], "shown_max": mode["shown_max"],
                "web_search": web, "problems": problems}
        dreamctl.write_atomic(stage / "seeds.json", json.dumps(plan, indent=1, ensure_ascii=False))
        stage.rename(run / "agent")  # the agents' folder appears only once fully staged
    except Exception as e:
        shutil.rmtree(run, ignore_errors=True)
        if isinstance(e, RunError):
            return dreamctl.out({"error": str(e)}) or 2
        raise
    agent = run / "agent"
    dreamctl.write_atomic(run / "run.json", json.dumps({"mode": plan["mode"], "project": p["project"],
                                                         "created": plan["created"], "hidden": len(skip),
                                                         "lines_scrubbed": lines_scrubbed, "web_search": web,
                                                         "shown_max": plan["shown_max"]}, indent=1))
    dreamctl.out({"run": str(run), "agent_dir": str(agent), "mode": plan["mode"], "notes_in_view": len(notes),
                  "hidden_notes": len(skip), "lines_scrubbed": lines_scrubbed, "problems": problems,
                  "dreams_total": len(problems) * mode["dreams_per_problem"], "shown_max": mode["shown_max"],
                  "web_search": web, "feedback_rows_used": len(fw)})
    return 0


def cmd_search_in(a):
    _, run = get_run(a.project, a.run)
    src = run / "agent" / "prior_art_in.md"
    if not json.loads((run / "run.json").read_text(encoding="utf-8")).get("web_search"):
        raise RunError("web search is off for this run")
    if not src.is_file():
        raise RunError("the judge wrote no prior_art_in.md")
    text = src.read_text(encoding="utf-8", errors="replace")
    items = re.findall(r"^- \S", text, re.M)
    if not 0 < len(items) <= 5:
        raise RunError(f"prior_art_in.md must list 1 to 5 ideas, one '- ' line each (found {len(items)})")
    out = run / "search"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir()
    (out / "prior_art_in.md").write_text(text[:4000], encoding="utf-8")
    dreamctl.out({"search_dir": str(out), "ideas": len(items)})
    return 0


def cmd_search_out(a):
    _, run = get_run(a.project, a.run)
    src = run / "search" / "prior_art.md"
    if not src.is_file():
        raise RunError("the prior-art agent wrote no prior_art.md")
    shutil.copyfile(src, run / "agent" / "prior_art.md")
    dreamctl.out({"copied": str(run / "agent" / "prior_art.md")})
    return 0


def _shown(journal):
    return re.findall(r"^## Dream ([A-Z]):[ \t]*(.+?)[ \t]*(?:\(problem[^)\n]*\))?[ \t]*$", journal, re.M)


def _has_nightmare(journal):
    return bool(nightmare_body(journal))


def cmd_finish(a):
    _, run = get_run(a.project, a.run)
    j = run / "agent" / "DREAM_JOURNAL.md"
    if not j.is_file() or not j.read_text(encoding="utf-8", errors="replace").strip():
        raise RunError("the judge wrote no DREAM_JOURNAL.md")
    text = j.read_text(encoding="utf-8", errors="replace")
    info = json.loads((run / "run.json").read_text(encoding="utf-8"))
    shown = _shown(text)
    warnings = []
    ids = [i for i, _ in shown]
    if len(set(ids)) != len(ids):
        warnings.append("the journal repeats a dream letter")
    if len(shown) > info.get("shown_max", 2):
        warnings.append(f"the journal shows {len(shown)} dreams; the limit is {info.get('shown_max')}")
    nightmare = _has_nightmare(text) and info.get("mode") == "night"
    info.update(finished=now().isoformat(timespec="seconds"), shown=[{"id": i, "title": t} for i, t in shown],
                has_nightmare=nightmare)
    dreamctl.write_atomic(run / "run.json", json.dumps(info, indent=1, ensure_ascii=False))
    dreamctl.out({"run": str(run), "journal": str(j), "shown": info["shown"], "nightmare": nightmare,
                  "warnings": warnings})
    return 0


def cmd_feedback(a):
    p, run = get_run(a.project, a.run)
    info = json.loads((run / "run.json").read_text(encoding="utf-8"))
    dream = a.dream.strip().upper()
    if not info.get("finished"):
        raise RunError("this run is not finished; run finish first")
    if dream not in {s["id"] for s in info.get("shown", [])}:
        raise RunError(f"dream {dream} was not shown in this run")
    reason = " ".join(Path(a.reason_file).read_text(encoding="utf-8").split())[:300] if a.reason_file else ""
    seeds = json.loads((run / "agent" / "seeds.json").read_text(encoding="utf-8"))
    offered = {n["file"].lower(): n["file"] for pr in seeds["problems"] for n in pr["asset_notes"]}
    jp = run / "agent" / "DREAM_JOURNAL.md"
    journal = jp.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"^## Dream %s:.*?\n\*(.+?)\*" % re.escape(dream), journal, re.M)
    cited = [offered[t.lower()] for t in re.findall(r"[\w.\-]+\.md", m.group(1) if m else "") if t.lower() in offered]
    row = {"time": now().isoformat(timespec="seconds"), "run": run.name, "dream": dream,
           "verdict": "keep" if a.keep else "discard", "reason": reason, "asset_notes": cited[:1]}
    box = "- [x] Keep  - [ ] Discard" if a.keep else "- [ ] Keep  - [x] Discard"
    parts = re.split(r"(?=^## )", journal, flags=re.M)
    for i, part in enumerate(parts):
        if re.match(r"## Dream %s:" % re.escape(dream), part):
            parts[i] = re.sub(r"- \[.\] Keep[ \t]+- \[.\] Discard[ \t]+Reason:[^\n]*",
                              lambda _m: f"{box}   Reason: (recorded {row['time'][:10]})", part)
    dreamctl.write_atomic(jp, "".join(parts))  # the reason itself stays out of the agents' folder
    home = Path(p["home"])
    with open(home / "rem_feedback.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    dreamctl.out(row)
    return 0


def cmd_journal(a):
    home = Path(dreamctl.resolve(a.project)["home"])
    v = verdicts(home)
    rows = []
    for rj in sorted((home / "rem_runs").glob("*/run.json"), reverse=True):
        info = json.loads(rj.read_text(encoding="utf-8"))
        if not info.get("finished") and not a.all:
            continue
        run = rj.parent
        rows.append({"run": run.name, "path": str(run), "mode": info.get("mode"), "finished": info.get("finished"),
                     "journal": str(run / "agent" / "DREAM_JOURNAL.md"), "nightmare": info.get("has_nightmare"),
                     "shown": [dict(s, verdict=v.get((run.name, s["id"]), {}).get("verdict", "open"))
                               for s in info.get("shown", [])]})
        if len(rows) >= a.limit:
            break
    if a.json:
        dreamctl.out(rows)
    else:
        for r in rows:
            print(r["run"], r["mode"],
                  "; ".join(f"{s['id']} {s['title']} [{s['verdict']}]" for s in r["shown"]) or "(none shown)")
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
    sp.add_argument("--problem-file", help="a text file, one problem per line (safer than --problem)")
    sp.add_argument("--context-file", help="daydream: a short text file on what the user is doing now")
    sp.add_argument("--seeds", help="JSON list of {problem, home}")
    sp.add_argument("--seed", type=int)
    for name, fn in (("search-in", cmd_search_in), ("search-out", cmd_search_out), ("finish", cmd_finish)):
        add(name, fn).add_argument("run")
    sp = add("feedback", cmd_feedback)
    sp.add_argument("run")
    sp.add_argument("--dream", required=True)
    g = sp.add_mutually_exclusive_group(required=True)
    g.add_argument("--keep", action="store_true")
    g.add_argument("--discard", action="store_true")
    sp.add_argument("--reason-file", help="a text file holding the user's one-line reason")
    sp = add("journal", cmd_journal)
    sp.add_argument("--json", action="store_true")
    sp.add_argument("--all", action="store_true", help="include unfinished runs")
    sp.add_argument("--limit", type=int, default=10)
    a = ap.parse_args()
    try:
        return a.fn(a)
    except (dreamctl.ConfigError, RunError) as e:
        dreamctl.out({"error": str(e)})
        return 2


if __name__ == "__main__":
    sys.exit(main())
