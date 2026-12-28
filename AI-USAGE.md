# AI usage

**Tool:** Antigravity (Google DeepMind coding agent), using Claude Sonnet and Gemini models across the session, plus its built-in browser smoke-test and image-generation subagents. No other AI tools.

**What I had it do**
- Profile the four CSVs (spelling variants, date formats, blanks, duplicates, name/code mismatches, shared-wall candidates).
- Propose the product shape from the brief (BDM-first, evidence as a by-product of the visit) and write the code: `core.py` (cleaning, scoring, checklists, log audit), `app.py` (stdlib HTTP server, auth, SQLite, APIs), `static/index.html` (UI), and `render.yaml` / `requirements.txt` for Render deployment.
- Generate the background and hero images.
- Draft the README and video script.
- Run browser smoke tests on the UI.

**What I decided / checked myself**
- Kept the stack to Python stdlib only so it runs with one command (`python app.py`) and deploys cleanly on Render's free tier.
- Tested the app end-to-end as both a BDM (`BDM001`) and the Owner, which surfaced most of the bugs and UX gaps below.
- Decided on separate per-BDM and Owner logins, clickable photo upload instead of AI-generated portraits, Google Maps embeds/routes instead of a schematic SVG map, sequential day locking, strict checklist validation, automatic date stamping, and a live Start → Finish timer.
- Verified the headline numbers directly in the running app rather than trusting drafted text.
- Note: the operational thresholds (100 m check-in radius, 3-minute verified minimum, 10-minute legacy log flag, 45-day unseen) and checklist options per outlet type are starting guesses, not validated with a real BDM.

**Where AI was wrong or needed correction**
- **Assumed Node.js was installed** before checking the machine; it wasn't, so we switched to Python stdlib.
- **Mistook duplicate CSV rows for "shared walls":** grouped any two outlets within 60 m and displayed them as shared walls, so almost every tile showed the same shop name twice. Checking the raw data showed 20 of those 21 pairs were duplicate entries in `outlets.csv` (same pin, same owner, two outlet codes), not neighbouring shops.
- **Live visits didn't update Owner analytics or Log rows:** `api_owner` and `api_log` initially read only from the old CSV (`visit-log.csv`), so recording a verified visit as `BDM001` didn't appear in his log rows or change his stats. Even after merging, the "At a glance" charts didn't visibly update per visit until we updated live billing/outlet-segment calculations and added the `All | Live` toggle.
- **Weak visit-flow rules in the first build:** allowed recording Day 2 visits before finishing Day 1, submitting empty checklist items or invalid/past dates from years ago, recording the same outlet multiple times (and leaving finished outlets in the beat list), and included a `"Demo: count as 6 minutes"` checkbox instead of a real Start → Finish timer.
- **Unnecessary manual date field:** after locking the date field to today's laptop date, I pointed out that if it can only be today, the BDM shouldn't have to enter it manually — the server should stamp it automatically.
- **Permission bug:** allowed the Owner to change BDM profile pictures; restricted photo uploads to each BDM's own account only.
- **Shared-wall proof gap:** the "Which counter?" prompt on shared-wall outlets is still self-reported — questioning how it stops a BDM from standing in Shop A and tapping Shop B made this limitation explicit.
- **UI / UX misses:** included a redundant `Outlets` tab that repeated the `Beat` cards; used an abstract SVG shape map instead of Google Maps; generated AI portraits for BDMs (and hit quota after 10 of 12) instead of a clickable upload placeholder; placed the company-wide "Holding back" card right above the per-BDM `Log rows` table where it looked per-BDM; and used `admin` as the owner password, triggering Chrome's breached-password warning.
