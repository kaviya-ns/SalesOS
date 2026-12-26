"""Intersect - BDM beat & visit tool.  Run:  python app.py   (open http://localhost:8000)
Python 3.9+ standard library only. No install step."""
import json, os, sqlite3, time, hmac, secrets, datetime as D, collections as C
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import core
from core import OUTLETS, BDMS, M, CLUSTER, hav, NEAR_M

# Demo clock: the supplied data ends on core.ASOF, so "today" in the app is that day (real time of day).
# Set DEMO_CLOCK=real to use the real date instead.
_OFF = 0.0 if os.environ.get("DEMO_CLOCK") == "real" else (
    D.datetime.combine(core.ASOF, D.datetime.now().time()).timestamp() - time.time())


def now():
    return time.time() + _OFF


def today():
    return D.date.fromtimestamp(now())


def when(ts):
    d = D.datetime.fromtimestamp(ts)
    return f"{core.ago(d.date(), today())}, {d.strftime('%I:%M %p').lstrip('0').lower()}"


ROOT = os.path.dirname(os.path.abspath(__file__))
DB = sqlite3.connect(os.path.join(ROOT, "visits.db"), check_same_thread=False)
DB.row_factory = sqlite3.Row
DB.execute("""CREATE TABLE IF NOT EXISTS visits(id INTEGER PRIMARY KEY, bdm TEXT, outlet TEXT, start_ts REAL, end_ts REAL,
 lat REAL, lon REAL, dist_m REAL, method TEXT, status TEXT, answers TEXT, order_units INT, order_value INT,
 collected INT, next_date TEXT, note TEXT, items_done INT, simulated INT)""")
DB.commit()


def new_visits():
    return [dict(r) for r in DB.execute("SELECT * FROM visits ORDER BY start_ts")]


def legacy_last_seen():
    """Last credible visit date from the supplied CSV log only (keeps the weekly plan stable)."""
    d = {}
    for v in core.AUDIT:
        if v["credible"] and v["date"]:
            d[v["outlet"]] = max(d.get(v["outlet"], v["date"]), v["date"])
    return d


def finished_outlets(bdm):
    return {r["outlet"] for r in DB.execute("SELECT DISTINCT outlet FROM visits WHERE bdm=? AND end_ts IS NOT NULL", (bdm,))}


def last_seen():
    """Last date each outlet was seen - supplied log (credible only) + visits recorded in this tool."""
    d = legacy_last_seen()
    for v in new_visits():
        if v["end_ts"] and v["status"] in ("verified", "partial", "learned"):
            dt = D.date.fromtimestamp(v["end_ts"])
            d[v["outlet"]] = max(d.get(v["outlet"], dt), dt)
    return d


def weekly_plan(bdm):
    """Stable 5-day beat for a BDM, with completion and sequential day-lock state."""
    seen = legacy_last_seen()
    done = finished_outlets(bdm)
    items = [outlet_card(c, seen) for c, o in OUTLETS.items() if o["bdm"] == bdm]
    scores = sorted(x["score"] for x in items if x["score"] > 0)
    for x in items:  # 1-5 pips: how worth a visit this outlet is, relative to the rest of the territory
        r = sum(1 for s in scores if s <= x["score"]) / max(1, len(scores))
        x["pips"] = 1 + int(min(r, .999) * 5) if x["score"] > 0 else 1
    ranked = sorted(items, key=lambda x: -x["score"])
    raw_plan = core.nearest_days(list(ranked))
    day_of = {}
    days = []
    active_day = len(raw_plan) + 1
    for i, outs in enumerate(raw_plan, 1):
        for o in outs: day_of[o["code"]] = i
        rem = [o for o in outs if o["code"] not in done]
        if rem and active_day > len(raw_plan):
            active_day = i
        days.append(dict(day=i, total=len(outs), done_count=len(outs) - len(rem),
                         completed=len(rem) == 0, outlets=rem))
    for d in days:
        d["unlocked"] = d["day"] <= active_day
    return items, ranked, days, day_of, done, active_day


def lock_reason(bdm, code):
    _, _, days, day_of, done, active_day = weekly_plan(bdm)
    if code in done:
        return True, "Visit already recorded for this outlet."
    dnum = day_of.get(code)
    if dnum is not None and dnum > active_day:
        return False, f"Finish Day {active_day} before starting Day {dnum} visits."
    if dnum is None and active_day <= len(days):
        return False, f"Finish Day {active_day} before visiting extra outlets."
    return False, None


def max_order_date():
    return max(today(), D.date.today()) + D.timedelta(days=365)


def outlet_card(code, seen):
    o, m = OUTLETS[code], M[code]
    score, reasons, days = core.priority(code, seen)
    return dict(code=code, name=o["name"], type=o["type"], town=o["town"], owner=o["owner"], phone=o["phone"],
                lat=o["lat"], lon=o["lon"], credit_days=o["credit_days"], score=score, reasons=reasons, days_since=days,
                spark=[s["value"] for s in m["series"]], segment=m["segment"], tier=m["tier"], cur=m["cur"]["value"], prev=m["prev"]["value"], change_pct=m["change_pct"],
                shared_wall=len(CLUSTER.get(code, [])) > 0)


def photo_of(code):
    p = os.path.join(ROOT, "static", "img", "bdm", code + ".jpg")
    return f"/img/bdm/{code}.jpg?v={int(os.path.getmtime(p))}" if os.path.isfile(p) else "/img/bdm/default.svg"


def api_bdms(_):
    return [dict(b, photo=photo_of(b['code']), outlets=sum(1 for o in OUTLETS.values() if o["bdm"] == b["code"])) for b in BDMS.values()]


def api_beat(q):
    bdm = q["bdm"][0]
    items, ranked, days, _, done, active_day = weekly_plan(bdm)
    remaining_all = [x for x in ranked if x["code"] not in done]
    return dict(bdm=dict(BDMS[bdm], photo=photo_of(bdm)), today=today().isoformat(), today_text=today().strftime("%a %d %b"),
                max_date=max_order_date().isoformat(), month=core.CUR, prev_month=core.PREV, done_today=sorted(done),
                active_day=min(active_day, len(days)), plan=days, all=remaining_all,
                summary=dict(billing=sum(1 for x in items if x["segment"] == "billing"),
                             lapsed=sum(1 for x in items if x["segment"] == "lapsed"),
                             never=sum(1 for x in items if x["segment"] == "never"),
                             cur=sum(x["cur"] for x in items), prev=sum(x["prev"] for x in items)))


def api_outlet(q):
    code = q["code"][0]
    bdm = q["bdm"][0]
    seen = last_seen()
    o = OUTLETS[code]
    already_done, locked = lock_reason(bdm, code)
    legacy = [dict(date=core.ago(v["date"]), raw=str(v["date"]), purpose=v["purpose"], remarks=v["remarks"], credible=v["credible"])
              for v in core.AUDIT if v["outlet"] == code]
    legacy.sort(key=lambda v: v["raw"], reverse=True)
    mine = [dict(date=when(v["start_ts"]), status=v["status"], note=v["note"],
                 order_value=v["order_value"], collected=v["collected"]) for v in new_visits() if v["outlet"] == code and v["end_ts"]][::-1]
    neighbours = [dict(code=c, name=OUTLETS[c]["name"], owner=OUTLETS[c]["owner"]) for c in CLUSTER.get(code, [])]
    return dict(outlet=dict(outlet_card(code, seen), pips=None), series=M[code]["series"], checklist=core.checklist(o["type"]),
                legacy=legacy[:5], mine=mine[:5], neighbours=neighbours,
                already_done=already_done, locked_reason=locked,
                min_date=D.date.today().isoformat(), max_date=D.date.today().isoformat())


def api_nearby(q):
    lat, lon = float(q["lat"][0]), float(q["lon"][0])
    bdm = q.get("bdm", [None])[0]
    res = []
    for c, o in OUTLETS.items():
        if o["lat"] is None: continue
        d = hav(lat, lon, o["lat"], o["lon"])
        if d <= 150: res.append(dict(code=c, name=o["name"], owner=o["owner"], type=o["type"], dist=round(d)))
    return sorted(res, key=lambda x: x["dist"])


def post_start(b):
    bdm, code = b["bdm"], b["outlet"]
    _, locked = lock_reason(bdm, code)
    if locked:
        return dict(error=locked), 400
    o = OUTLETS[code]
    lat, lon = b.get("lat"), b.get("lon")
    if lat is None:
        return dict(error="Location needed to check in. Allow location access."), 400
    if o["lat"] is None:
        dist, method, status = None, "first-visit pin", "learned"
    else:
        dist = hav(lat, lon, o["lat"], o["lon"])
        near = [c for c in CLUSTER.get(code, [])]
        if dist <= NEAR_M and near and not b.get("confirmed_outlet"):
            return dict(needs_confirm=True, message="Another outlet shares a wall with this one. GPS cannot tell them apart. Confirm which owner you are sitting with.",
                        candidates=[dict(code=code, name=o["name"], owner=o["owner"])] +
                        [dict(code=c, name=OUTLETS[c]["name"], owner=OUTLETS[c]["owner"]) for c in near]), 200
        if dist <= NEAR_M:
            method, status = ("shared-wall, owner confirmed" if near else "gps"), "open"
        else:
            method, status = "off-site", "open"
    DB.execute("DELETE FROM visits WHERE bdm=? AND outlet=? AND end_ts IS NULL", (bdm, code))
    ts = now()
    cur = DB.execute("INSERT INTO visits(bdm,outlet,start_ts,lat,lon,dist_m,method,status,simulated) VALUES(?,?,?,?,?,?,?,?,?)",
                     (bdm, code, ts, lat, lon, dist, method, "learned" if status == "learned" else "open", 1 if b.get("simulated") else 0))
    DB.commit()
    return dict(visit_id=cur.lastrowid, start_ts=ts, dist=None if dist is None else round(dist), method=method,
                warn=(f"You are {round(dist)} m from the outlet pin. This visit will be marked unverified." if method == "off-site" else None)), 200


def _nonneg_int(val, label):
    if val is None or str(val).strip() == "":
        return None, f"Enter {label}."
    try:
        n = int(str(val).strip())
    except ValueError:
        return None, f"{label} must be a whole number."
    if n < 0:
        return None, f"{label} cannot be negative."
    return n, None


def post_finish(b):
    r = DB.execute("SELECT * FROM visits WHERE id=?", (b["visit_id"],)).fetchone()
    if not r: return dict(error="no such visit"), 404
    if r["end_ts"] or r["outlet"] in finished_outlets(r["bdm"]):
        return dict(error="Visit already recorded for this outlet."), 400
    ans = b.get("answers") or {}
    for k, label in (("review", "Review"), ("blocker", "Holding back"), ("help", "Our help")):
        if not str(ans.get(k) or "").strip():
            return dict(error=f"Complete '{label}' before finishing."), 400
    collected, err = _nonneg_int(b.get("collected"), "amount collected (0 if none)")
    if err: return dict(error=err), 400
    order_units, err = _nonneg_int(b.get("order_units"), "order units (0 if none)")
    if err: return dict(error=err), 400
    order_value, err = _nonneg_int(b.get("order_value"), "order value (0 if none)")
    if err: return dict(error=err), 400
    nd_raw = D.date.today().isoformat()
    end = now()
    elapsed_sec = max(1, round(end - r["start_ts"]))
    mins = elapsed_sec / 60.0
    done = 5
    if r["status"] == "learned":
        status = "learned"
    elif r["method"] == "off-site" or r["dist_m"] is None:
        status = "unverified"
    elif mins >= 3:
        status = "verified"
    else:
        status = "partial"
    DB.execute("UPDATE visits SET end_ts=?, status=?, answers=?, order_units=?, order_value=?, collected=?, next_date=?, note=?, items_done=? WHERE id=?",
               (end, status, json.dumps(ans), order_units, order_value, collected, nd_raw, b.get("note"), done, r["id"]))
    if r["status"] == "learned" and OUTLETS[r["outlet"]]["lat"] is None:
        OUTLETS[r["outlet"]]["lat"], OUTLETS[r["outlet"]]["lon"] = r["lat"], r["lon"]
    DB.commit()
    return dict(status=status, minutes=round(mins, 1), seconds=elapsed_sec, items_done=done), 200


def api_myvisits(q):
    bdm = q["bdm"][0]
    out = []
    for v in reversed(new_visits()):
        if v["bdm"] != bdm or not v["end_ts"]: continue
        sec = max(1, round(v["end_ts"] - v["start_ts"]))
        out.append(dict(id=v["id"], outlet=v["outlet"], name=OUTLETS[v["outlet"]]["name"], status=v["status"], method=v["method"],
                        when=when(v["start_ts"]), mins=round(sec / 60, 1), dur=f"{sec // 60}:{sec % 60:02d}",
                        order_value=v["order_value"], collected=v["collected"], items_done=v["items_done"]))
    return out[:40]


def tool_audit_rows():
    """Convert finished visits recorded in this tool into the same row shape as core.AUDIT."""
    rows = []
    for v in new_visits():
        if not v["end_ts"]: continue
        o = OUTLETS[v["outlet"]]
        dt = D.datetime.fromtimestamp(v["start_ts"])
        edt = D.datetime.fromtimestamp(v["end_ts"])
        sec = max(1, round(v["end_ts"] - v["start_ts"]))
        flags = []
        if v["status"] == "unverified": flags.append("offsite")
        elif v["status"] == "partial": flags.append("short")
        credible = v["status"] in ("verified", "learned")
        try: ans = json.loads(v["answers"] or "{}")
        except Exception: ans = {}
        rows.append(dict(
            id=f"T{v['id']:04d}", source="tool", bdm=v["bdm"], outlet=v["outlet"],
            logged_name=o["name"], date=dt.date(), time=dt.strftime("%I:%M %p").lstrip("0").lower(),
            end_time=edt.strftime("%I:%M %p").lstrip("0").lower(),
            dur=round(sec / 60, 1), dur_text=f"{sec // 60}:{sec % 60:02d}",
            purpose="Tool visit", remarks=v["note"] or "", flags=flags, credible=credible,
            status=v["status"], method=v["method"], dist_m=None if v["dist_m"] is None else round(v["dist_m"]),
            answers=ans, order_units=v["order_units"], order_value=v["order_value"],
            collected=v["collected"], next_date=v["next_date"], start_ts=v["start_ts"]
        ))
    return rows


def api_owner(_):
    seen = last_seen()
    T = tool_audit_rows()
    A = T + core.AUDIT
    n = len(A)
    flags = C.Counter(f for v in A for f in v["flags"])
    live_val = C.Counter()
    live_col = C.Counter()
    for v in T:
        live_val[v["outlet"]] += v["order_value"] or 0
        live_col[v["outlet"]] += v["collected"] or 0
    tiers = C.Counter(); tmin = C.Counter(); tval = C.Counter()
    for c, m in M.items(): tval[m["tier"]] += m["total"] + live_val[c]
    for v in A:
        t = M[v["outlet"]]["tier"]; tiers[t] += 1; tmin[t] += v["dur"] or 0
    seg_counts = C.Counter("billing" if live_val[c] > 0 else m["segment"] for c, m in M.items())
    # Live-only snapshot for the "At a glance" Live toggle so every single new visit visibly moves the charts
    ltiers = C.Counter(); ltval = C.Counter(); lseg = C.Counter()
    for v in T:
        t = M[v["outlet"]]["tier"]; ltiers[t] += 1; ltval[t] += (v["order_value"] or 0) or M[v["outlet"]]["cur"]["value"]
    for c in {v["outlet"] for v in T}:
        lseg["billing" if live_val[c] > 0 else M[c]["segment"]] += 1
    ln = len(T)
    live_glance = dict(
        rows=ln, credible=sum(v["credible"] for v in T),
        orders_value=sum(live_val.values()), collected_value=sum(live_col.values()),
        tiers=[dict(tier=t, visits_pct=round(ltiers[t] / max(1, ln) * 100) if ln else 0,
                    value_pct=round(ltval[t] / max(1, sum(ltval.values())) * 100) if sum(ltval.values()) else 0) for t in "ABCX"],
        billing=lseg["billing"], lapsed=lseg["lapsed"], never=lseg["never"],
        outlets=len({v["outlet"] for v in T}))
    per = []
    for b in BDMS.values():
        rows = [v for v in A if v["bdm"] == b["code"]]
        mine = [o for o in OUTLETS if OUTLETS[o]["bdm"] == b["code"]]
        a_out = [o for o in mine if M[o]["tier"] == "A"]
        a_unseen = [o for o in a_out if not seen.get(o) or (today() - seen[o]).days > 45]
        cred = sum(v["credible"] for v in rows)
        tl = C.Counter(M[v["outlet"]]["tier"] for v in rows)
        nv = [v for v in T if v["bdm"] == b["code"]]
        per.append(dict(code=b["code"], name=b["name"], territory=b["territory"], logged=len(rows), credible=cred,
                        credible_pct=round(cred / max(1, len(rows)) * 100), outlets=len(mine), a_outlets=len(a_out),
                        a_unseen=len(a_unseen), tierA=tl["A"], tierX=tl["X"], tier_pct_X=round(tl["X"] / max(1, len(rows)) * 100),
                        tier_pct_A=round(tl["A"] / max(1, len(rows)) * 100),
                        mix=[round(tl[t] / max(1, len(rows)) * 100) for t in "ABCX"], photo=photo_of(b['code']),
                        out_of_terr=sum(1 for v in rows if "territory" in v["flags"]),
                        in_tool=len(nv), verified=sum(1 for v in nv if v["status"] == "verified")))
    clusters, seen_c = [], set()
    dup_canon = {x: min([x] + l) for x, l in core.DUPLICATES.items()}
    for c, l in CLUSTER.items():
        if not l: continue
        g = sorted({dup_canon[x] for x in [c] + l})
        key = tuple(g)
        if len(g) < 2 or key in seen_c: continue
        seen_c.add(key)
        a, b0 = OUTLETS[g[0]], OUTLETS[g[1]]
        dist = round(hav(a["lat"], a["lon"], b0["lat"], b0["lon"]))
        clusters.append(dict(territory=a["territory"], dist=dist,
                             outlets=[dict(code=x, name=OUTLETS[x]["name"], owner=OUTLETS[x]["owner"]) for x in g]))
    dups, seen_d = [], set()
    for c, l in core.DUPLICATES.items():
        if l and c not in seen_d:
            g = sorted([c] + l); seen_d.update(g)
            dups.append(dict(territory=OUTLETS[g[0]]["territory"],
                             outlets=[dict(code=x, name=OUTLETS[x]["name"], owner=OUTLETS[x]["owner"]) for x in g]))
    blockers = C.Counter()
    for v in T:
        bl = v["answers"].get("blocker")
        if bl: blockers[bl] += 1
    return dict(
        totals=dict(rows=n, credible=sum(v["credible"] for v in A), outlets=len(OUTLETS),
                    billing=seg_counts["billing"], lapsed=seg_counts["lapsed"], never=seg_counts["never"],
                    visited_outlets=len({v["outlet"] for v in A}),
                    no_conversation=flags["nocontact"] + 0, month=core.CUR,
                    live_orders=sum(live_val.values()), live_collected=sum(live_col.values())),
        live=live_glance,
        flags=[dict(key=k, text=core.FLAG_TEXT[k], short=core.FLAG_SHORT[k], n=flags[k], pct=round(flags[k] / n * 100)) for k in sorted(flags, key=lambda k: -flags[k])],
        tiers=[dict(tier=t, visits_pct=round(tiers[t] / n * 100), minutes_pct=round(tmin[t] / max(1, sum(tmin.values())) * 100),
                    value_pct=round(tval[t] / max(1, sum(tval.values())) * 100)) for t in "ABCX"],
        bdms=sorted(per, key=lambda x: x["credible_pct"]),
        clusters=clusters, duplicates=dups, blockers=blockers.most_common(), new_visits=len(T))


def api_log(q):
    bdm = q.get("bdm", [None])[0]; flag = q.get("flag", [None])[0]
    rows = [v for v in (tool_audit_rows() + core.AUDIT) if (not bdm or v["bdm"] == bdm) and (not flag or flag in v["flags"])]
    rows.sort(key=lambda v: (1 if v.get("source") == "tool" else 0, v["date"], v["time"]), reverse=True)
    return [dict(id=v["id"], source=v.get("source", "csv"), status=v.get("status"), bdm=v["bdm"], outlet=v["outlet"],
                 logged_name=v["logged_name"], real_name=OUTLETS[v["outlet"]]["name"],
                 date=core.ago(v["date"], today()), time=v["time"], end_time=v.get("end_time"), dur=v.get("dur_text") or v["dur"],
                 purpose=v["purpose"], remarks=v["remarks"],
                 flags=[dict(key=f, text=core.FLAG_TEXT[f], short=core.FLAG_SHORT[f]) for f in v["flags"]], credible=v["credible"]) for v in rows[:60]]


def api_logrow(q):
    vid = q["id"][0]
    v = next(x for x in (tool_audit_rows() + core.AUDIT) if x["id"] == vid)
    o = OUTLETS[v["outlet"]]
    dstr = core.ago(v["date"], today())
    return dict(row=dict(v, date=dstr + ("" if dstr[0].isdigit() and "ago" not in dstr else " (" + v["date"].strftime("%d %b").lstrip("0") + ")")),
                flags=[dict(key=f, text=core.FLAG_TEXT[f], short=core.FLAG_SHORT[f]) for f in v["flags"]],
                outlet=dict(name=o["name"], town=o["town"], territory=o["territory"], tier=M[v["outlet"]]["tier"],
                            cur=M[v["outlet"]]["cur"]["value"], segment=M[v["outlet"]]["segment"]),
                bdm_territory=BDMS[v["bdm"]]["territory"], neighbours=[OUTLETS[c]["name"] for c in CLUSTER.get(v["outlet"], [])])



# ------------------------------------------------------------------ auth
# Demo credentials (override with env vars). Usernames: BDM001..BDM012 or "owner".
BDM_PASSWORD = os.environ.get("BDM_PASSWORD", "bdm123")
OWNER_PASSWORD = os.environ.get("OWNER_PASSWORD", "Intersect#2026")
SESSIONS = {}


def check_login(user, pw):
    user = (user or "").strip()
    if user.lower() == "owner" and hmac.compare_digest(pw or "", OWNER_PASSWORD):
        return dict(role="owner", name="Owner", bdm=None)
    b = BDMS.get(user.upper())
    if b and hmac.compare_digest(pw or "", BDM_PASSWORD):
        return dict(role="bdm", name=b["name"], bdm=b["code"])
    return None


def me(sess):
    return dict(role=sess["role"], name=sess["name"], bdm=sess["bdm"],
                photo=photo_of(sess["bdm"]) if sess["bdm"] else None)


def api_people(_):
    """Public: names for the sign-in screen only (no secrets)."""
    return [dict(code=b["code"], name=b["name"], territory=b["territory"], photo=photo_of(b["code"])) for b in BDMS.values()]


def save_photo(code, data):
    if code not in BDMS: return dict(error="unknown BDM"), 404
    if len(data) > 2_000_000 or data[:3] != b"\xff\xd8\xff": return dict(error="Send a JPEG under 2 MB"), 400
    with open(os.path.join(ROOT, "static", "img", "bdm", code + ".jpg"), "wb") as f: f.write(data)
    return dict(photo=photo_of(code)), 200


# role: who may call it. "bdm" calls are pinned to the signed-in BDM.
GET = {"/api/people": (api_people, None), "/api/bdms": (api_bdms, "owner"), "/api/beat": (api_beat, "bdm"),
       "/api/outlet": (api_outlet, "bdm"), "/api/nearby": (api_nearby, "bdm"), "/api/myvisits": (api_myvisits, "bdm"),
       "/api/owner": (api_owner, "owner"), "/api/log": (api_log, "owner"), "/api/logrow": (api_logrow, "owner")}
POST = {"/api/start": (post_start, "bdm"), "/api/finish": (post_finish, "bdm")}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, obj, code=200, ctype="application/json", headers=None):
        body = obj if isinstance(obj, bytes) else json.dumps(obj, default=str).encode()
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)

    def session(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "sid" and v in SESSIONS: return SESSIONS[v]
        return None

    def guard(self, role, sess):
        """Returns an error tuple, or None if allowed."""
        if role is None: return None
        if not sess: return dict(error="Sign in first"), 401
        if role != sess["role"]: return dict(error="Not allowed for your account"), 403
        return None

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/api/me":
            s = self.session()
            return self.send(me(s) if s else dict(error="Sign in first"), 200 if s else 401)
        if u.path in GET:
            fn, role = GET[u.path]
            s = self.session(); bad = self.guard(role, s)
            if bad: return self.send(*bad)
            q = parse_qs(u.query)
            if role == "bdm":
                q["bdm"] = [s["bdm"]]
                if "code" in q and q["code"][0] in OUTLETS and OUTLETS[q["code"][0]]["bdm"] != s["bdm"]:
                    return self.send(dict(error="That outlet is not in your territory"), 403)
            try: return self.send(fn(q))
            except Exception as e: return self.send(dict(error=str(e)), 500)
        f = "index.html" if u.path == "/" else u.path.lstrip("/")
        p = os.path.normpath(os.path.join(ROOT, "static", f))
        if p.startswith(os.path.join(ROOT, "static")) and os.path.isfile(p):
            ct = {"html": "text/html; charset=utf-8", "jpg": "image/jpeg", "png": "image/png", "svg": "image/svg+xml"}.get(p.rsplit(".", 1)[-1], "application/octet-stream")
            return self.send(open(p, "rb").read(), ctype=ct, headers={"Cache-Control": "no-cache"})
        self.send(b"not found", 404, "text/plain")

    def do_POST(self):
        u = urlparse(self.path)
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        s = self.session()
        try:
            if u.path == "/api/login":
                b = json.loads(raw or b"{}")
                sess = check_login(b.get("username"), b.get("password"))
                if not sess: return self.send(dict(error="Wrong username or password"), 401)
                sid = secrets.token_hex(16); SESSIONS[sid] = sess
                return self.send(me(sess), headers={"Set-Cookie": f"sid={sid}; Path=/; HttpOnly; SameSite=Lax"})
            if u.path == "/api/logout":
                for part in (self.headers.get("Cookie") or "").split(";"):
                    k, _, v = part.strip().partition("=")
                    if k == "sid": SESSIONS.pop(v, None)
                return self.send(dict(ok=True), headers={"Set-Cookie": "sid=; Path=/; Max-Age=0"})
            if u.path == "/api/photo":  # raw JPEG body; a BDM sets their own photo only
                if not s: return self.send(dict(error="Sign in first"), 401)
                if s["role"] != "bdm": return self.send(dict(error="Only a BDM can change their own photo"), 403)
                code = parse_qs(u.query).get("bdm", [s["bdm"]])[0]
                if code != s["bdm"]: return self.send(dict(error="Not your photo"), 403)
                return self.send(*save_photo(code, raw))
            if u.path in POST:
                fn, role = POST[u.path]
                bad = self.guard(role, s)
                if bad: return self.send(*bad)
                body = json.loads(raw or b"{}")
                body["bdm"] = s["bdm"]
                oc = body.get("outlet")
                if oc and (oc not in OUTLETS or OUTLETS[oc]["bdm"] != s["bdm"]):
                    return self.send(dict(error="That outlet is not in your territory"), 403)
                if u.path == "/api/finish":
                    r = DB.execute("SELECT bdm FROM visits WHERE id=?", (body.get("visit_id"),)).fetchone()
                    if not r or r["bdm"] != s["bdm"]: return self.send(dict(error="Not your visit"), 403)
                res, code = fn(body); return self.send(res, code)
        except Exception as e:
            return self.send(dict(error=str(e)), 500)
        self.send(b"not found", 404, "text/plain")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    print(f"Intersect running -> http://localhost:{port}   (BDM001..BDM012 / {BDM_PASSWORD},  owner / {OWNER_PASSWORD})")
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
