"""Data cleaning, outlet metrics, beat planning and visit-log audit. Stdlib only."""
import csv, math, re, datetime as D, collections as C, os

DATA = os.path.join(os.path.dirname(__file__), "data")

TOWN = {  # raw spelling (lowercase) -> canonical territory
    "chennai": "Chennai", "madras": "Chennai", "madurai": "Madurai", "mdu": "Madurai",
    "karur": "Karur", "tirupur": "Tirupur", "tiruppur": "Tirupur", "vellore": "Vellore",
    "thanjavur": "Thanjavur", "tanjore": "Thanjavur", "dindigul": "Dindigul",
    "coimbatore": "Coimbatore", "cbe": "Coimbatore", "trichy": "Trichy",
    "tiruchirappalli": "Trichy", "tirunelveli": "Tirunelveli", "nellai": "Tirunelveli",
    "erode": "Erode", "salem": "Salem",
}
NEAR_M = 100        # inside this radius of the outlet pin = "at the outlet"
SHARED_WALL_M = 60  # outlets closer than this cannot be told apart by GPS


def rd(name):
    with open(os.path.join(DATA, name), encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def pdate(s):
    for f in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return D.datetime.strptime(s.strip(), f).date()
        except ValueError:
            pass
    return None


def phone(s):
    d = re.sub(r"\D", "", s or "")
    if d.startswith("91") and len(d) == 12:
        d = d[2:]
    return d if len(d) == 10 and d != "0000000000" else None


def hav(a, b, c, d):
    p = math.pi / 180
    x = math.sin((c - a) * p / 2) ** 2 + math.cos(a * p) * math.cos(c * p) * math.sin((d - b) * p / 2) ** 2
    return 12742000 * math.asin(math.sqrt(x))


# ---------------------------------------------------------------- load
BDMS = {}
for r in rd("bdms.csv"):
    BDMS[r["BDM Code"]] = dict(code=r["BDM Code"], name=r["Name"], territory=r["Territory"], phone=phone(r["Phone"]))
BY_TERR = {b["territory"]: b["code"] for b in BDMS.values()}

OUTLETS = {}
for r in rd("outlets.csv"):
    st = r["Status"].strip().lower()
    cd = r["Credit Days"].strip().lower()
    cd = 0 if cd == "cod" else (int(re.sub(r"\D", "", cd)) if re.sub(r"\D", "", cd) else None)
    terr = TOWN.get(r["Town"].strip().lower())
    OUTLETS[r["Outlet Code"]] = dict(
        code=r["Outlet Code"], name=r["Outlet Name"].strip(), type=r["Type"].strip(), territory=terr,
        town=terr, owner=r["Owner Name"].strip(), phone=phone(r["Phone"]), credit_days=cd,
        lat=float(r["Latitude"]) if r["Latitude"] else None,
        lon=float(r["Longitude"]) if r["Longitude"] else None,
        master_status=st.title() if st else "Unknown",
        bdm=BY_TERR.get(terr))

BILL = C.defaultdict(dict)
for r in rd("billing-monthly.csv"):
    BILL[r["Outlet Code"]][r["Month"]] = (int(r["Units"]), int(r["Value"]))
MONTHS = sorted({m for d in BILL.values() for m in d})
CUR, PREV = MONTHS[-1], MONTHS[-2]

LOGROWS = []
for r in rd("visit-log.csv"):
    LOGROWS.append(dict(id=r["Visit ID"], bdm=r["BDM Code"], outlet=r["Outlet Code"], logged_name=r["Outlet Name"],
                        date=pdate(r["Visit Date"]), time=r["Check In"], dur=int(r["Duration (mins)"]) if r["Duration (mins)"] else None,
                        purpose=r["Purpose"].strip(), remarks=r["Remarks"].strip()))
ASOF = max(v["date"] for v in LOGROWS if v["date"])  # demo "today" = last day in the supplied data


def ago(d, today=None):
    """Dates the way people say them."""
    n = ((today or ASOF) - d).days
    if n <= 0: return "Today"
    if n == 1: return "Yesterday"
    if n == 2: return "Day before yesterday"
    if n < 7: return f"{n} days ago"
    if n < 14: return "Last week"
    if n < 28: return f"{n // 7} weeks ago"
    return d.strftime("%d %b").lstrip("0")


def ago_days(n):
    return ago(ASOF - D.timedelta(days=n))


LAST_LOGGED = {}
for v in LOGROWS:
    if v["date"] and (v["outlet"] not in LAST_LOGGED or v["date"] > LAST_LOGGED[v["outlet"]]):
        LAST_LOGGED[v["outlet"]] = v["date"]

# --------------------------------------------------- shared-wall & duplicates
CLUSTER = {}
DUPLICATES = {}
_pts = [o for o in OUTLETS.values() if o["lat"] is not None]
for a in _pts:
    near_diff, near_dup = [], []
    for b in _pts:
        if b is a or abs(a["lat"] - b["lat"]) >= 0.002 or abs(a["lon"] - b["lon"]) >= 0.002:
            continue
        d = hav(a["lat"], a["lon"], b["lat"], b["lon"])
        if d < 1 and a["owner"] == b["owner"]:
            near_dup.append(b["code"])
        elif d <= NEAR_M and a["owner"] != b["owner"]:
            near_diff.append(b["code"])
    CLUSTER[a["code"]] = near_diff
    DUPLICATES[a["code"]] = near_dup


# ---------------------------------------------------------------- metrics
def metrics(code):
    b = BILL.get(code, {})
    series = [b.get(m, (0, 0)) for m in MONTHS]
    cur, prev = b.get(CUR, (0, 0)), b.get(PREV, (0, 0))
    total = sum(v for _, v in series)
    avg_active = total / max(1, sum(1 for _, v in series if v > 0)) if total else 0
    billed = [m for m in MONTHS if b.get(m, (0, 0))[1] > 0]
    if cur[1] > 0:
        seg = "new" if len(billed) == 1 and prev[1] == 0 else "billing"
    elif billed:
        seg = "lapsed"
    else:
        seg = "never"
    last = billed[-1] if billed else None
    since = None
    if last and seg == "lapsed":
        since = (MONTHS.index(CUR) - MONTHS.index(last))
    chg = None
    if prev[1] > 0:
        chg = round((cur[1] - prev[1]) / prev[1] * 100)
    return dict(series=[dict(month=m, units=u, value=v) for m, (u, v) in zip(MONTHS, series)],
                cur=dict(units=cur[0], value=cur[1]), prev=dict(units=prev[0], value=prev[1]),
                total=total, avg_active=round(avg_active), segment=seg, change_pct=chg, months_silent=since)


M = {c: metrics(c) for c in OUTLETS}
_vals = sorted((m["total"] for m in M.values() if m["total"] > 0), reverse=True)
_a_cut = _vals[int(len(_vals) * 0.2)] if _vals else 0
_b_cut = _vals[int(len(_vals) * 0.5)] if _vals else 0
for c, m in M.items():
    m["tier"] = "X" if m["total"] == 0 else "A" if m["total"] >= _a_cut else "B" if m["total"] >= _b_cut else "C"


def priority(code, visits_by_outlet):
    """Score = what a visit is worth. Explained to the BDM in plain words (reasons)."""
    o, m = OUTLETS[code], M[code]
    last = visits_by_outlet.get(code)
    days = (ASOF - last).days if last else 999
    reasons, s = [], 0.0
    base = max(m["avg_active"], 1) / 1000.0  # thousand-rupee scale
    if m["segment"] == "billing":
        s = base * 0.3
        if m["change_pct"] is not None and m["change_pct"] <= -25:
            s += base * 0.9; reasons.append(f"Down {abs(m['change_pct'])}% vs last month")
        elif m["change_pct"] is not None and m["change_pct"] >= 25:
            s += base * 0.2; reasons.append(f"Up {m['change_pct']}% - ask what is working")
        if days > 30:
            s += base * 0.5; reasons.append(("Last seen " + (lambda a: a if a[0].isdigit() else a[0].lower() + a[1:])(ago_days(days))) if days < 999 else "No visit on record")
    elif m["segment"] == "lapsed":
        s = base * (0.9 if m["months_silent"] <= 2 else 0.35)
        reasons.append(f"Stopped billing {m['months_silent']} mo ago (was ~Rs {m['avg_active']//1000}k/mo)")
        if days > 30: s += base * 0.2
    elif m["segment"] == "new":
        s = base * 0.8; reasons.append("Just started billing - keep momentum")
    else:
        s = 8 if o["master_status"] in ("Active", "Hold") else 3
        reasons.append("Never billed in 6 months")
    if o["credit_days"] and o["credit_days"] >= 30 and m["segment"] in ("billing", "lapsed"):
        reasons.append(f"{o['credit_days']}-day credit: check dues")
        s += base * 0.15
    if o["lat"] is None:
        reasons.append("No map pin yet - your visit will set it")
    return round(s, 1), reasons[:3], (days if days < 999 else None)


def nearest_days(items, per_day=8, days=5):
    """Greedy geographic grouping of the top outlets into day-beats."""
    pool = items[: per_day * days]
    plan = []
    while pool and len(plan) < days:
        anchor = pool.pop(0)
        day = [anchor]
        for _ in range(per_day - 1):
            if not pool:
                break
            ref = anchor if anchor["lat"] is not None else day[-1]
            def d(x):
                if ref["lat"] is None or x["lat"] is None:
                    return 5e4 if (ref["lat"] is None) != (x["lat"] is None) else 1e4
                return hav(ref["lat"], ref["lon"], x["lat"], x["lon"])
            pool.sort(key=lambda x: (d(x), -x["score"]))
            day.append(pool.pop(0))
        plan.append(day)
    return plan


# -------------------------------------------------------------- checklists
GENERIC_BLOCKERS = ["Stock not available", "Margin too thin", "Cash flow / credit", "Customers want other brand",
                    "Competitor scheme better", "Footfall dropped", "Nothing - doing fine"]
CHECKLISTS = {
    "General Trade": [
        ("review", "Walk the owner through last month vs this month", "Show the numbers below. Agree on why it moved."),
        ("blocker", "What is holding the shop back?", ["Stock not available", "Margin too thin", "Cash flow / credit", "Customers ask for cheaper brands", "Competitor scheme better", "Nothing - doing fine"]),
        ("help", "Agree one thing WE will do", ["Scheme / margin top-up", "Stock allocation", "Credit review", "Display / POSM", "Staff product training", "Nothing needed"]),
        ("collect", "Collect what is owed", "Record the amount collected (0 if none)."),
        ("order", "Get the next order", "Units and value (0 if none)."),
    ],
    "Premium Reseller": [
        ("review", "Review sell-in vs last month, incl. latest-model mix", "Show the numbers. Which models moved, which sat?"),
        ("blocker", "What is holding the shop back?", ["Launch-model stock short", "Store / display not Apple-standard", "Finance / EMI offers weak", "Trade-in volume low", "Staff not confident on pitch", "Nothing - doing fine"]),
        ("help", "Agree one thing WE will do", ["Launch allocation", "Display refresh / visual merch", "Bank EMI / cashback tie-up", "Trade-in programme", "Staff product training", "Nothing needed"]),
        ("collect", "Collect what is owed", "Record the amount collected (0 if none)."),
        ("order", "Get the next order", "Units and value (0 if none)."),
    ],
    "Mobile Specialist": [
        ("review", "Review iPhone billing vs last month, and model mix", "Show the numbers. Is the owner leaning on other brands?"),
        ("blocker", "What is holding the shop back?", ["Pushing Android instead", "Used / refurb iPhone competition", "Grey-market price undercut", "Margin too thin", "Stock gaps in popular models", "Nothing - doing fine"]),
        ("help", "Agree one thing WE will do", ["Margin / scheme top-up", "Fast-mover stock allocation", "EMI / finance support", "Price-protection assurance", "Display / POSM", "Nothing needed"]),
        ("collect", "Collect what is owed", "Record the amount collected (0 if none)."),
        ("order", "Get the next order", "Units and value (0 if none)."),
    ],
    "Multi-Yard": [
        ("review", "Review billing across ALL yards vs last month", "Show the numbers. Which yard drives it?"),
        ("blocker", "What is holding the group back?", ["Stock imbalance across yards", "Working capital tied up", "Price undercutting between yards", "Credit limit too low", "Slow-moving models piled up", "Nothing - doing fine"]),
        ("help", "Agree one thing WE will do", ["Re-balance stock across yards", "Credit limit / terms review", "Volume-slab scheme", "Single price-list agreement", "Senior (manager) visit", "Nothing needed"]),
        ("collect", "Collect what is owed (all yards)", "Record the amount collected (0 if none)."),
        ("order", "Get the next order", "Units and value (0 if none)."),
    ],
}


def checklist(otype):
    items = CHECKLISTS.get(otype, CHECKLISTS["General Trade"])
    out = []
    for key, title, extra in items:
        out.append(dict(key=key, title=title, options=extra if isinstance(extra, list) else None,
                        hint=extra if isinstance(extra, str) else None))
    return out


# ------------------------------------------------------- legacy log audit
FLAG_SHORT = {"dup": "Duplicates", "name": "Wrong name", "territory": "Out of area", "hours": "Odd hours", "notime": "No time",
              "nodur": "No duration", "short": "Too short", "nocontact": "No meeting", "overload": "Too many",
              "overlap": "Overlapping", "sunday": "Sundays", "wall": "Shared wall", "empty": "No notes", "offsite": "Off site"}
FLAG_TEXT = {
    "dup": "Same BDM, outlet and day logged more than once",
    "name": "Outlet name in log does not match the code",
    "territory": "Outlet is outside this BDM's territory",
    "hours": "Check-in at an impossible hour (before 8 or after 20)",
    "notime": "No check-in time",
    "nodur": "No duration recorded",
    "short": "Under 10 mins - too short for the review conversation",
    "nocontact": "Remark says owner absent / shop closed - no conversation",
    "overload": "More than 12 visits in one day by one BDM",
    "overlap": "Another visit by the same BDM starts before this one could end",
    "sunday": "Logged on a Sunday",
    "wall": "Outlet shares a wall with another - cannot tell which was visited",
    "empty": "No purpose and no remarks - nothing to show it happened",
    "offsite": "Checked in away from the outlet pin (unverified)",
}


def _minutes(t):
    try:
        h, m = t.split(":"); return int(h) * 60 + int(m)
    except Exception:
        return None


def audit():
    byday = C.defaultdict(list)
    for v in LOGROWS:
        byday[(v["bdm"], v["date"])].append(v)
    keyc = C.Counter((v["bdm"], v["outlet"], v["date"]) for v in LOGROWS)
    for v in LOGROWS:
        f = []
        o = OUTLETS[v["outlet"]]
        t = _minutes(v["time"])
        if keyc[(v["bdm"], v["outlet"], v["date"])] > 1: f.append("dup")
        if v["logged_name"] != o["name"]: f.append("name")
        if o["territory"] != BDMS[v["bdm"]]["territory"]: f.append("territory")
        if t is None: f.append("notime")
        elif t < 480 or t > 1200: f.append("hours")
        if v["dur"] is None: f.append("nodur")
        elif v["dur"] < 10: f.append("short")
        if v["remarks"] in ("shop closed", "owner not available"): f.append("nocontact")
        if len(byday[(v["bdm"], v["date"])]) > 12: f.append("overload")
        if v["date"].weekday() == 6: f.append("sunday")
        if CLUSTER.get(v["outlet"]): f.append("wall")
        if not v["purpose"] and not v["remarks"]: f.append("empty")
        if t is not None:
            for w in byday[(v["bdm"], v["date"])]:
                tw = _minutes(w["time"])
                if w is not v and tw is not None and w["outlet"] != v["outlet"] and 0 <= tw - t < (v["dur"] or 0) + 10:
                    f.append("overlap"); break
        v["flags"] = f
        hard = {"dup", "name", "territory", "hours", "notime", "overload", "overlap", "nocontact", "short"}
        v["credible"] = not (set(f) & hard)
    return LOGROWS


AUDIT = audit()
