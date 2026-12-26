# AI usage

**Tool:** Antigravity (Google DeepMind coding agent) in one session, using a Claude Sonnet model for all work. No other AI tools.

**What I had it do**
- Profile the four CSVs (spelling variants, date formats, blanks, duplicates, name/code mismatches, shared-wall candidates).
- Propose the product shape from the brief (BDM-first, evidence as a by-product of the visit) and write the code: `core.py` (cleaning, scoring, checklists, log audit), `app.py` (stdlib HTTP server + SQLite), `static/index.html` (UI).
- Draft the README and the video script.
- Run a browser smoke test of the UI with a sub-agent.

**What I decided / checked myself**
- Chose Python stdlib only so it runs with one command (Node was not on the machine).
- The thresholds (100 m at outlet, 60 m shared wall, 10 min minimum, 45-day unseen) and the checklist wording per outlet type are the AI's first suggestions; they are guesses, not validated with a BDM.
- I verified the headline numbers by running the code against the data (flag counts, tier shares), not by trusting the text.

**Where AI was wrong or needed correction**
- Node assumed available; it was not, so the stack changed.
- The README numbers were drafted from early profiling; check them against the Owner screen before quoting.
