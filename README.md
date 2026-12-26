# Intersect - a beat and visit tool for BDMs (and the owner)

**Run it (Python 3.9+, no installs, no internet):**

```
python app.py
```
then open http://localhost:8000. Windows/Mac/Linux. ~2 seconds to start. The four CSVs are in `data/`.

Two roles, each with its own login:
- **BDMs** (`BDM001` through `BDM012`, password `bdm123` — override with `BDM_PASSWORD`): this week's beat, Google Maps route for each day, every outlet with the plain-words reason it matters, a check-in, and a 5-item conversation checklist that is different per outlet type.
- **Owner** (`owner`, password `Intersect#2026` — override with `OWNER_PASSWORD`): how far the *supplied* visit log can be trusted, where time is going vs where money is, per-BDM cards, and an inspector for any log row.
- **Profile photos:** BDMs start with a placeholder avatar; clicking it lets a BDM upload their own photo (or the owner upload one for any BDM), cropped to a square and saved in `static/img/bdm/`.

## The thinking in one paragraph
The owner's real problem is trust in the visit log. A log nobody believes is fixed by making the *visit itself* produce evidence as a side effect of the BDM doing their job, not by making them fill in more forms. So the BDM gets something they'd open anyway ("who should I see today and what do I say?"), and the check-in, the checklist answers and the time spent are the by-product the owner can trust.

## What it does for the BDM
- **Ranked beat.** Each outlet gets a score = what a visit is worth: average monthly billing x urgency (down vs last month, recently lapsed, long since seen, credit terms). The top 40 are split into five day-beats, grouped by distance using the outlet pins. Each card says *why* in one line ("Down 38% vs last month", "Stopped billing 2 mo ago, was ~Rs 380k/mo"). 
- **Counter-side screen.** 6-month bars, this month vs last, credit terms, owner and phone, recent visits.
- **Checklist, max 5, by outlet type** (General Trade / Premium Reseller / Mobile Specialist / Multi-Yard). Same five beats - review vs last month, what is holding them back, what we'll do, collect, next order - but the blockers and help options differ by type (e.g. Multi-Yard: stock imbalance across yards; Premium: Apple-standard display). They are tap-choices, not typing, so it takes about a minute. Answers are structured, so the owner can later see *what is holding outlets back* in aggregate.

## How a visit is made believable
- **GPS check-in** against the outlet pin (100 m). Duration is measured by the server from check-in to finish; the BDM never types it.
- A visit is **verified** only if at the outlet, >= 4 of 5 checklist items are answered and >= 3 minutes. Otherwise partial / unverified.
- **Shared walls (Madurai problem).** 42 outlets in the data have a neighbour within 60 m. GPS genuinely cannot separate them, so I don't pretend it can: the BDM is asked "which counter are you at?" with owner names, and the visit is stored as `shared-wall, owner confirmed` - a weaker class of evidence, shown as such. 
- **No pin (108 outlets).** The first visit sets the location, marked `learned`, and it becomes the pin for future visits.
- Off-site check-ins are allowed (real life) but marked **unverified**.

## What the supplied data told me (Owner view)
Cleaning: 40 spellings of 12 towns (Madras/Mdu/CBE/Nellai/Tanjore...), status in 8 spellings, credit days as `30`, `30 days`, `COD`, blank, two date formats, phones with +91/0/blank.
- Only **~45% of the 5,904 log rows hold up** under checks the log itself can support (duplicates, wrong outlet name for the code, outlet outside the BDM's territory, impossible hours, >12 visits in a day, overlapping visits, "owner not available" counted as a visit, <10 min).
- Tier A outlets (top 20% by billing) bring **70% of billing and get 11% of visits**. **41% of visits** go to outlets with no billing in six months.
- "Active" in the outlet master is unreliable (status says ~420 Active; ~280 actually billed in July). I use **billing as the truth** for segmenting: billing / lapsed / never.

## Assumptions
- "Today" is the end of the latest billing month (July 2026), because the data stops there. 
- Territory = the BDM whose territory matches the outlet's canonical town. Outlets are not assigned to BDMs in the files.
- Visit-log flags are rule-based and mostly rows are flagged, not accused; a flag is "can't be relied on", not "lied".
- No receivables data was supplied, so "collect what is owed" records the amount collected; credit days only raise priority. 
- Separate logins are included for all 12 BDMs (`BDM001`–`BDM012` / `bdm123`) and the owner (`owner` / `Intersect#2026`), using in-memory session cookies (sessions reset on server restart).

## Deliberately left out
- **Photos / geofenced proof of display, GST/invoice matching, ERP integration.** Each adds friction or needs data I don't have. The next order will show up in billing; matching promised orders to next month's billing is the cheapest honest check.
- **Offline mode, push reminders, production auth (hashed per-user passwords, persistent sessions).** Needed for production, not for showing the idea.
- **Fraud scoring per BDM.** I show evidence per row, not a "suspicion score". The supplied log is synthetic and flags hit many rows evenly; ranking people on that would be unfair.
- **Route optimisation.** Day-beats use greedy nearest-neighbour on pins, not real road time.

## Next
1. Offline-first PWA (BDMs lose signal); queue check-ins.
2. Close the loop: compare "next order" promised vs actual billing in the following 30 days, per BDM and per outlet type.
3. Receivables feed, so "collect" has a real number.
4. Fix the master: outlet status, canonical town, pin the 108 outlets, merge duplicates found in clusters.
5. A weekly owner digest: outlets that were visited-but-still-declined (what are we offering that does not work?).

## Files
`app.py` server + API + SQLite (visits.db created on first run) - `core.py` cleaning, scoring, checklists, log audit - `static/index.html` UI - `data/` CSVs - `AI-USAGE.md`.
