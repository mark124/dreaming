# Privacy

**Dreaming collects nothing for Rowset LLC.** There is no telemetry, no update check, no analytics
and no server. The only places your data goes are your own Claude Code session (below) and, only if
you turn prior-art search on, a web search service (below). The plugin's scripts import only the
Python standard library and open no network connections. Nothing is sent to Rowset LLC.

## What it reads
- Your own Claude Code session transcripts for the project (`~/.claude/projects/<project>/*.jsonl`,
  plus any `extra_stores` you add), from where the last pass stopped.
- Your own Claude memory notes for that project, the profile you write, and the project register
  if you name one.

Transcripts and notes often hold personal details (names, emails, plans). Dreaming treats them as
yours and keeps them on your machine.

## What goes to Claude
The analysis is done by Claude agents running in **your own Claude Code session**, under your own
Claude account, exactly like any other request you make in Claude Code. The agents are given only
the run's own folder: the rendered transcript chunks and a copy of your memory notes. Before that:
- common secret formats are masked (best effort; see the README);
- notes you list as "never open", and lines that name or quote them, are left out.

How Anthropic handles that traffic is set by your Claude account's terms, not by this plugin.

**Web searches (off unless you turn them on).** If you set `"rem_web_search": true` in a project's
`config.json`, `/dreaming:rem` checks whether its ideas already exist. The judge writes one generic
line per surviving idea (at most 5), the controller filters them again, and a separate agent with
no file access is passed only those lines (Claude Code may add some start-up context of its own,
such as git status) and searches with Claude Code's web search tool, at most
two searches per idea. Those lines, and
the search words chosen from them, go to the search service. The agents are told to leave out
names, companies, places and private details; that is an instruction, not a filter the plugin can
enforce. `/dreaming:daydream` and the filing pass never search.

## What it stores, and where
Everything stays on your machine, under `~/.claude-dreaming/<project>/` (or `DREAMING_HOME`):
- `config.json`, `state.json` (how far each transcript was read) and your profile;
- one folder per pass, holding the rendered chunks, the agents' findings and proposals, a copy of
  your notes from before the pass, and reports;
- for the idea stages, one folder per REM or daydream run (`rem_runs/`): a copy of your notes and
  of your profile (without its never-open list), the run settings (`seeds.json`, `run.json`), the
  problem text, the daydream context lines, filtered excerpts of earlier nightmares, the raw
  dreams, the judge's notes, any search lines and results, and the journal; your Keep/Discard
  answers with their reasons (`rem_feedback.jsonl`); and `inbox/`, where input text waits only
  until the controller reads it.

Nothing is deleted automatically; remove run folders when you no longer need to undo a pass.
Old REM and daydream run folders keep the copy of your notes made at the time, including notes you
mark never-open later; delete those run folders if that matters to you.
If you set `archive_dest`, processed transcripts are zipped to that folder, which you choose.
Local transcripts are deleted only if you turn on `prune_after_days`.

## Contact
Rowset LLC, mark@rowset.co
