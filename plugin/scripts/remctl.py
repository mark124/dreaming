"""Dreaming, idea stages: REM (night) and daydream (day). The non-AI steps.

The filing pass (dreamctl.py) keeps memory notes true. These stages use the
same notes to make new ideas: a cheap generator writes many short dreams,
each seeded by a live problem plus one "medium-distance" note that holds a
real asset; a strict judge keeps at most two, and names one unowned risk.

  python remctl.py inbox             print (and create) the inbox folder for input files
  python remctl.py prepare [--day] [--problem-file F] [--context-file F] [--seeds F]
                                     copy + filter memory, pick seeds and asset notes
  python remctl.py search-in RUN     REM with web search on: stage the judge's generic
                                     one-line idea descriptions in a separate folder
  python remctl.py search-out RUN    hand the prior-art results back to the judge
  python remctl.py finish RUN        check the journal, record what was shown
  python remctl.py feedback RUN --dream A --keep|--discard [--reason-file F]
                                     record the owner's verdict; later runs use it
  python remctl.py journal [--json] [--all]
                                     list recent finished journals and their verdicts

Input files (problem, context, reason) are best written to the inbox folder;
files read from there are deleted once read. RUN is a run folder name (or its
full path); it must be a run of this project. Every command takes --project
DIR (default: current folder). Files live beside the filing pass's, in
~/.claude-dreaming/<project-slug>/: inbox/, rem_runs/ and rem_feedback.jsonl.

Web search is OFF unless config.json sets "rem_web_search": true. Even then
the searching agent is given only filtered one-line idea descriptions in its
own folder, never the memory copy.

Pairing is a heuristic: asset notes are picked at a medium word distance from
the problem's home note (not linked to it, some shared words).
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
DAY = {"problems": 1, "assets_per_problem": 8, "dreams_per_problem": 6, "shown_max": 1}
NO_NIGHTMARE = re.compile(r"^(no (clear )?nightmare\b.*|not applicable\b.*|none\.?|n/a\.?)$", re.I)
RUN_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{6}_(night|day)(~\d+)?$")
SEARCH_LINE = re.compile(r"^- (D\d+):[ \t]+(\S.*)$", re.M)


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


def load_notes(view, source):
    """Notes in the agents' copy; recency from frontmatter `modified:` or else the source file's time."""
    notes = {}
    for p in sorted(Path(view).glob("*.md")):
        text = p.read_text(encoding="utf-8", errors="replace")
        desc, typ, mod = meta(text)
        if not mod:
            try:
                mod = datetime.fromtimestamp((Path(source) / p.name).stat().st_mtime, timezone.utc).strftime("%Y-%m-%d")
            except OSError:
                mod = "0000"
        notes[p.stem.lower()] = dict(file=p.name, desc=desc, type=typ, modified=mod,
                                     links=links(text), words=words(desc + " " + text[:3000]),
                                     asset=len(ASSET.findall(text)) - len(PAPERWORK.findall(text)))
    nbr = {k: set() for k in notes}
    for k, n in notes.items():
        if NOT_A_HALF.match(n["file"]):  # an index links everything; it must not make every pair "close"
            continue
        for o in n["links"]:
            if o in notes and o != k and not NOT_A_HALF.match(notes[o]["file"]):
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


def off_target(notes, nbr, x, y):
    """How far a pair is from 'medium distance'. Notes sharing no words at all rank last."""
    d = distance(notes, nbr, x, y)
    return abs(d - TARGET_DISTANCE) + (1.0 if d >= 1.0 else 0.0)


def verdicts(home):
    """The latest verdict for each (run, dream): later answers replace earlier ones."""
    v = {}
    f = Path(home) / "rem_feedback.jsonl"
    if f.exists():
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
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


class Filter:
    """Removes never-open names (patterns) and lines that quote a never-open note (hashes)
    from any free text before it enters an agents' folder. Filters first, cuts second."""

    def __init__(self, skip, memory):
        skip = {s.lower() for s in skip}
        self.pats = privacy.patterns(skip)
        hidden = [p for p in Path(memory).rglob("*.md") if p.name.lower() in skip and privacy.safe_note(p, memory)]
        self.keys = privacy.fingerprints(hidden)
        # Each longer sentence of a hidden note, normalized (kept in memory only), so a quote is
        # caught anywhere inside a line, not only as a whole line.
        self.sentences = set()
        for p in hidden:
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for s in re.split(r"(?<=[.!?;:])\s+|\n", text):
                n = self.norm(s)
                if len(n) >= 20:
                    self.sentences.add(n)

    @staticmethod
    def norm(s):
        return " ".join(re.sub(r"[^\w\s]", " ", s.lower()).split())

    def private(self, line):
        """A line that quotes a never-open note: a whole line, or one of its sentences anywhere in it."""
        if privacy.has_private_text(line, self.keys):
            return True
        n = " " + self.norm(line) + " "
        return any(" " + s + " " in n for s in self.sentences)

    def __call__(self, text, limit=None):
        text = text if text.endswith("\n") else text + "\n"
        kept = "".join(ln for ln in text.splitlines(keepends=True) if not self.private(ln))
        if self.pats:
            kept = privacy.scrub_text(kept, self.pats)[0]
        return kept[:limit] if limit else kept


def nightmare_section(journal):
    m = re.search(r"^## Nightmare[ \t]*\n(.*?)(?=^## |\Z)", journal, re.M | re.S)
    return m.group(1) if m else ""


def nightmare_body(journal):
    body = " ".join(nightmare_section(journal).split())
    return "" if not body or NO_NIGHTMARE.match(body) else body


def past_nightmares(rem_runs, clean, limit=10):
    """Nightmares of earlier FINISHED night runs, filtered against today's never-open list."""
    found = []
    for rj in sorted(Path(rem_runs).glob("*_night*/run.json"), reverse=True):
        try:
            info = json.loads(rj.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        j = rj.parent / "agent" / "DREAM_JOURNAL.md"
        if not isinstance(info, dict) or not info.get("finished") or not j.is_file():
            continue
        text = j.read_text(encoding="utf-8", errors="replace")
        if not nightmare_body(text):
            continue
        body = " ".join(clean(nightmare_section(text)).split())[:400]  # filter first, then join and cut
        if body:
            found.append(f"- {rj.parent.name}: {body}")
        if len(found) >= limit:
            break
    return found


def pick_home(notes, cands, text):
    """The note that best matches a problem's words (the problem's 'home')."""
    w = words(text)
    best = max(cands, key=lambda k: (len(w & notes[k]["words"]), notes[k]["modified"]), default=None)
    return best if best and w & notes[best]["words"] else None


def inbox_dir(project):
    d = Path(dreamctl.resolve(project)["home"]) / "inbox"
    d.mkdir(parents=True, exist_ok=True)
    return d


def take_input(path, project):
    """Read an input file; delete it if it sits in this project's inbox."""
    f = Path(path)
    try:
        text = f.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        raise RunError(f"cannot read {path}: {e.strerror or e}")
    try:
        if f.resolve().parent == inbox_dir(project).resolve():
            f.unlink()
    except OSError:
        pass
    return text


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
    """A run folder of THIS project's rem_runs, given by bare name or full path; never a symlink."""
    p = dreamctl.resolve(project)
    rem_runs = (Path(p["home"]) / "rem_runs").resolve()
    given = Path(run_arg)
    run = rem_runs / given.name
    if given != Path(given.name) and given.resolve() != run.resolve():
        raise RunError(f"run path is outside this project's rem_runs folder: {run_arg}")
    if not RUN_NAME.match(given.name) or run.is_symlink() or not run.is_dir() \
            or run.resolve().parent != rem_runs or not (run / "run.json").is_file():
        raise RunError(f"not a REM or daydream run of this project: {run_arg}")
    return p, run


def run_info(run):
    try:
        info = json.loads((run / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RunError(f"run.json is unreadable in {run.name}: {e}")
    if not isinstance(info, dict):
        raise RunError(f"run.json is not an object in {run.name}")
    return info


def cmd_inbox(a):
    dreamctl.out({"inbox": str(inbox_dir(a.project))})
    return 0


def cmd_prepare(a):
    # Read (and so remove from the inbox) every input file first, whatever happens next.
    texts, errors = {}, []
    for key, path in (("problem", a.problem_file), ("context", a.context_file), ("seeds", a.seeds)):
        try:
            texts[key] = take_input(path, a.project) if path else ""
        except RunError as e:
            errors.append(str(e))
    if errors:
        raise RunError("; ".join(errors))
    problem_text, context_text, seeds_text = texts["problem"], texts["context"], texts["seeds"]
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
    clean = Filter(skip, mem)

    # Inputs are read, filtered and checked before anything is written.
    raw_problems = list(a.problem or [])
    raw_problems += [ln for ln in problem_text.splitlines() if ln.strip()]
    seeds = []
    for t in raw_problems:
        t2 = " ".join(clean(str(t)).split())[:500]
        if not t2:
            raise RunError("a problem was empty, or named or quoted a never-open note; reword it")
        seeds.append({"problem": t2, "home": None})
    if a.seeds:
        try:
            raw = json.loads(seeds_text)
        except ValueError:
            raise RunError("--seeds is not valid JSON")
        if not isinstance(raw, list) or not all(isinstance(s, dict) for s in raw) or \
                not all(isinstance(s.get("problem") or s.get("home"), str) for s in raw):
            raise RunError("--seeds must be a JSON list of {problem, home} objects with text values")
        for s in raw:
            t2 = " ".join(clean(s["problem"]).split())[:500] if isinstance(s.get("problem"), str) else None
            if s.get("problem") and not t2:
                raise RunError("a seed problem named or quoted a never-open note; reword it")
            seeds.append({"problem": t2, "home": s.get("home") if isinstance(s.get("home"), str) else None})
    if len(seeds) > mode["problems"]:
        raise RunError(f"at most {mode['problems']} problem(s) in this mode (got {len(seeds)})")
    context = clean(context_text, 2000) if context_text else ""

    rem_runs = Path(p["home"]) / "rem_runs"
    run = new_run(rem_runs, a.day)
    stage = run / "staging"
    try:
        view = stage / "memory"
        dreamctl.copy_md(mem, view, skip)
        lines_scrubbed = dreamctl.scrub_view(view, skip)
        if p["profile"]:
            prof = privacy.strip_never_open_section(privacy.read_text_any(p["profile"]))
            (stage / "profile.md").write_text(clean(prof), encoding="utf-8")
        if context.strip():
            (stage / "context.md").write_text(context, encoding="utf-8")

        notes, nbr = load_notes(view, mem)
        halves = [k for k, n in notes.items() if not NOT_A_HALF.match(n["file"])]
        homes = [k for k in halves if notes[k]["type"] == "project"] or halves
        fw = feedback_weights(p["home"])

        def asset_score(k):
            return notes[k]["asset"] + fw.get(notes[k]["file"].lower(), 0)

        if not seeds:  # no problem named: recent notes; the generator states each one's open problem
            recent = sorted(homes, key=lambda k: notes[k]["modified"], reverse=True)[:mode["problems"] * 4]
            for k in random.Random(a.seed).sample(recent, min(mode["problems"], len(recent))):
                seeds.append({"problem": None, "home": notes[k]["file"]})
        if not seeds:
            raise RunError("no notes to dream on")

        problems = []
        for s in seeds:
            home = None
            if s.get("home"):
                want = s["home"].replace("\\", "/").split("/")[-1].lower()
                home = next((k for k, n in notes.items() if n["file"].lower() == want), None)
                if not home:
                    raise RunError(f"seed home note is not in the memory copy: {s['home']}")
            elif s["problem"]:
                home = pick_home(notes, homes, s["problem"])
            pool = [y for y in halves if y != home and (not home or y not in nbr[home])]
            pool = [y for y in pool if asset_score(y) > 0] or pool
            if home:
                pool = sorted(pool, key=lambda y: off_target(notes, nbr, home, y))[:40]
            picks = sorted(pool, key=asset_score, reverse=True)[:mode["assets_per_problem"]]
            if not picks:
                raise RunError("not enough notes to pair with the problem")
            problems.append({"problem": s["problem"] or "(state the open problem in the home note)",
                             "home": notes[home]["file"] if home else None,
                             "dreams": min(mode["dreams_per_problem"], len(picks)),
                             "asset_notes": [{"file": notes[y]["file"],
                                              "distance": round(distance(notes, nbr, home, y), 3) if home else None}
                                             for y in picks]})
        if not a.day:
            nm = past_nightmares(rem_runs, clean)
            (stage / "past_nightmares.md").write_text(
                "Risks already raised in earlier journals (do not raise again):\n" + ("\n".join(nm) or "- none") + "\n",
                encoding="utf-8")
        plan = {"mode": "day" if a.day else "night", "created": now().isoformat(timespec="seconds"),
                "shown_max": mode["shown_max"], "web_search": web, "problems": problems}
        dreamctl.write_atomic(stage / "seeds.json", json.dumps(plan, indent=1, ensure_ascii=False))
        stage.rename(run / "agent")  # the agents' folder appears only once fully staged
        dreamctl.write_atomic(run / "run.json", json.dumps({"mode": plan["mode"], "project": p["project"],
                                                             "created": plan["created"], "hidden": len(skip),
                                                             "lines_scrubbed": lines_scrubbed, "web_search": web,
                                                             "shown_max": plan["shown_max"]}, indent=1))
    except OSError as e:
        shutil.rmtree(run, ignore_errors=True)
        raise RunError(f"could not stage the run: {e}")
    except BaseException:
        shutil.rmtree(run, ignore_errors=True)  # never leave a half-staged run behind
        raise
    agent = run / "agent"
    dreamctl.out({"run": str(run), "run_name": run.name, "agent_dir": str(agent), "mode": plan["mode"],
                  "notes_in_view": len(notes), "hidden_notes": len(skip), "lines_scrubbed": lines_scrubbed,
                  "problems": problems, "dreams_total": sum(pr["dreams"] for pr in problems),
                  "shown_max": mode["shown_max"], "web_search": web, "feedback_verdicts_used": len(verdicts(p["home"]))})
    return 0


def cmd_search_in(a):
    p, run = get_run(a.project, a.run)
    if not run_info(run).get("web_search"):
        raise RunError("web search is off for this run")
    src = run / "agent" / "prior_art_in.md"
    text = src.read_text(encoding="utf-8", errors="replace") if src.is_file() else ""
    mem = Path(p["memory"])
    matched, _ = dreamctl.never_open_list(p["profile"], p["config"], mem)
    clean = Filter(set(matched), mem)
    lines = []
    for did, desc in SEARCH_LINE.findall(text):
        desc = re.sub(r"[\w.\-]+\.md\b", "", desc)          # never a note file name
        desc = " ".join(clean(desc).split())[:240]
        if len(desc) >= 12:
            lines.append(f"- {did}: {desc}")
    out = run / "search"
    if out.exists():
        shutil.rmtree(out)
    if not lines:
        dreamctl.out({"search_dir": None, "ideas": 0})
        return 0
    out.mkdir()
    (out / "prior_art_in.md").write_text("\n".join(lines[:5]) + "\n", encoding="utf-8")
    dreamctl.out({"search_dir": str(out), "ideas": len(lines[:5])})
    return 0


def cmd_search_out(a):
    _, run = get_run(a.project, a.run)
    src = run / "search" / "prior_art.md"
    if not src.is_file():
        raise RunError("the prior-art agent wrote no prior_art.md")
    text = src.read_text(encoding="utf-8", errors="replace")[:8000]  # web-derived: capped, and data only
    (run / "agent" / "prior_art.md").write_text(text, encoding="utf-8")
    dreamctl.out({"copied": str(run / "agent" / "prior_art.md")})
    return 0


def _shown(journal):
    return re.findall(r"^## Dream ([A-Z])[ \t]*[:\u2014\u2013-][ \t]*(.+?)[ \t]*(?:\(problem[^)\n]*\))?[ \t]*$",
                      journal, re.M)


def _has_nightmare(journal):
    return bool(nightmare_body(journal))


def cmd_finish(a):
    _, run = get_run(a.project, a.run)
    j = run / "agent" / "DREAM_JOURNAL.md"
    text = j.read_text(encoding="utf-8", errors="replace") if j.is_file() else ""
    if not text.strip():
        raise RunError("the judge wrote no DREAM_JOURNAL.md")
    info = run_info(run)
    shown = _shown(text)
    warnings = []
    ids = [i for i, _ in shown]
    if not shown and re.search(r"^## Dream\b", text, re.M):
        warnings.append("the journal has dream headings this script could not read; verdicts cannot be recorded")
    if len(set(ids)) != len(ids):
        warnings.append("the journal repeats a dream letter")
    if len(shown) > info.get("shown_max", 2):
        warnings.append(f"the journal shows {len(shown)} dreams; the limit is {info.get('shown_max')}")
    nightmare = _has_nightmare(text) and info.get("mode") == "night"
    info.update(finished=now().isoformat(timespec="seconds"), shown=[{"id": i, "title": t} for i, t in shown],
                has_nightmare=nightmare)
    dreamctl.write_atomic(run / "run.json", json.dumps(info, indent=1, ensure_ascii=False))
    dreamctl.out({"run": str(run), "run_name": run.name, "journal": str(j), "shown": info["shown"],
                  "nightmare": nightmare, "warnings": warnings})
    return 0


def cmd_feedback(a):
    p, run = get_run(a.project, a.run)
    info = run_info(run)
    dream = a.dream.strip().upper()
    if not info.get("finished"):
        raise RunError("this run is not finished; run finish first")
    if dream not in {s.get("id") for s in info.get("shown", [])}:
        raise RunError(f"dream {dream} was not shown in this run")
    reason = " ".join(take_input(a.reason_file, a.project).split())[:300] if a.reason_file else ""
    try:
        seeds = json.loads((run / "agent" / "seeds.json").read_text(encoding="utf-8"))
        offered = [n["file"] for pr in seeds["problems"] for n in pr["asset_notes"]]
    except (OSError, ValueError, KeyError, TypeError):
        offered = []
    jp = run / "agent" / "DREAM_JOURNAL.md"
    try:
        journal = jp.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        raise RunError(f"cannot read the journal: {e}")
    parts = re.split(r"(?=^## )", journal, flags=re.M)
    section = next((x for x in parts if re.match(r"## Dream %s\b" % re.escape(dream), x)), "")
    first_italic = re.search(r"^\*(.+?)\*[ \t]*$", section, re.M)
    where = (first_italic.group(1) if first_italic else section).lower()
    cited = sorted((f for f in offered if f.lower() in where), key=lambda f: where.index(f.lower()))
    row = {"time": now().isoformat(timespec="seconds"), "run": run.name, "dream": dream,
           "verdict": "keep" if a.keep else "discard", "reason": reason, "asset_notes": cited[:1]}
    box = "- [x] Keep  - [ ] Discard" if a.keep else "- [ ] Keep  - [x] Discard"
    for i, part in enumerate(parts):
        if re.match(r"## Dream %s\b" % re.escape(dream), part):
            parts[i] = re.sub(r"- \[.\] Keep[ \t]+- \[.\] Discard[ \t]+Reason:[^\n]*",
                              lambda _m: f"{box}   Reason: (recorded {row['time'][:10]})", part)
    dreamctl.write_atomic(jp, "".join(parts))  # the reason itself stays out of the agents' folder
    with open(Path(p["home"]) / "rem_feedback.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    dreamctl.out(row)
    return 0


def cmd_journal(a):
    home = Path(dreamctl.resolve(a.project)["home"])
    v = verdicts(home)
    rows = []
    for rj in sorted((home / "rem_runs").glob("*/run.json"), reverse=True):
        try:
            info = json.loads(rj.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(info, dict) or (not info.get("finished") and not a.all):
            continue
        run = rj.parent
        rows.append({"run": run.name, "path": str(run), "mode": info.get("mode"), "finished": info.get("finished"),
                     "journal": str(run / "agent" / "DREAM_JOURNAL.md"), "nightmare": info.get("has_nightmare"),
                     "shown": [dict(s, verdict=v.get((run.name, s.get("id")), {}).get("verdict", "open"))
                               for s in info.get("shown", []) if isinstance(s, dict)]})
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

    add("inbox", cmd_inbox)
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
