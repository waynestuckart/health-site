#!/usr/bin/env python3
"""Static site generator for Wayne's Health & Fitness page (stdlib only).

Parses three markdown logs and renders site/index.html, site/style.css and
site/data.json. Only neutral numeric data is published; free-text notes from
the logs are never copied to the output.

Usage: python3 generate.py [--logs DIR] [--out DIR]
"""
import argparse, datetime as dt, html, json, math, os, re, sys
from zoneinfo import ZoneInfo

DEFAULT_LOGS = "/home/box/agent-data/agents/980fd1d8-f116-43f8-a0bf-11b7042804ce/logs"
HERE = os.path.dirname(os.path.abspath(__file__))
GOAL = 4
TZ = ZoneInfo("America/Chicago")

# Safety net: the build fails if any of these show up in the output.
# Stored reversed so this file itself stays free of the words.
_BLOCK_REV = ["ezyw", "gnirocS tcejorP", "ateb", "ivalP", "elozarpemo", "lolidevrac",
              "natrasol", "yregrus", "legnA", "daD", "enosinderp", "kcab"]
BLOCKED = [w[::-1] for w in _BLOCK_REV]

DASH = "—"


# ---------------------------------------------------------------- helpers
def num(s):
    if s is None:
        return None
    s = s.replace(",", "").strip()
    try:
        return float(s) if "." in s else int(s)
    except ValueError:
        return None


def parse_duration(s):
    """Return (seconds|None, approx_bool). Handles '1h 51m', '47m', '1:35:26', '~1:20'."""
    s = s.strip()
    approx = s.startswith("~")
    s = s.lstrip("~").strip()
    m = re.fullmatch(r"(\d+):(\d{2}):(\d{2})", s)
    if m:
        h, mi, se = map(int, m.groups())
        return h * 3600 + mi * 60 + se, approx
    m = re.fullmatch(r"(\d+):(\d{2})", s)
    if m:  # h:mm as used for approximate entries
        h, mi = map(int, m.groups())
        return h * 3600 + mi * 60, approx
    m = re.fullmatch(r"(?:(\d+)h)?\s*(?:(\d+)m)?", s)
    if m and (m.group(1) or m.group(2)):
        return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60, approx
    return None, approx


def fmt_dur(sec, approx=False):
    if sec is None:
        return DASH
    h, r = divmod(int(sec), 3600)
    m, sc = divmod(r, 60)
    if approx:
        return f"~{h}h {m:02d}m"
    return f"{h}:{m:02d}:{sc:02d}" if sc else (f"{h}h {m:02d}m" if h else f"{m}m")


def esc(x):
    return html.escape(str(x), quote=True)


def v(x, suffix="", nd=None):
    if x is None:
        return DASH
    if nd is not None and isinstance(x, (int, float)):
        x = f"{x:,.{nd}f}"
    elif isinstance(x, int):
        x = f"{x:,}"
    return f"{x}{suffix}"


def week_start(d):  # Sunday
    return d - dt.timedelta(days=(d.weekday() + 1) % 7)


# ---------------------------------------------------------------- gym log
def parse_gym(path):
    rows = []
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 6 or not re.match(r"\d{4}-\d{2}-\d{2}", cells[0]):
            continue
        dm = re.match(r"(\d{4})-(\d{2})-(\d{2})(?:–(\d{1,2}))?$", cells[0])
        if not dm:
            continue
        y, mo, d1, d2 = int(dm[1]), int(dm[2]), int(dm[3]), dm[4]
        date = dt.date(y, mo, d1)
        end_date = dt.date(y, mo, int(d2)) if d2 else None
        cells += [""] * (7 - len(cells))
        _, day, c2, c3, c4, c5, notes = cells[:7]
        low = " ".join(cells[2:6]).lower()
        rec = dict(date=date, end_date=end_date, status="gym", start=None, duration_s=None,
                   duration_approx=False, calories=None, avg_hr=None, max_hr=None)
        if re.search(r"\brest\b", low) and c2 in ("—", "-"):
            rec["status"] = "rest"
        elif re.search(r"\bmiss\b", low) and c2 in ("—", "-"):
            rec["status"] = "skipped"
        elif c2 in ("—", "-") and c3 in ("—", "-") and c4 in ("—", "-") and c5 in ("—", "-"):
            rec["status"] = "nodata"
        else:
            if re.fullmatch(r"~?\d+:\d{2}(:\d{2})?", c3):      # shifted layout
                dur, cal, hr = c3, c4, c5
            else:                                              # standard layout
                dur, cal, hr = c4, c5, None
            sm = re.match(r"\d{1,2}:\d{2} [AP]M", c2)
            rec["start"] = sm.group(0) if sm else None
            rec["duration_s"], rec["duration_approx"] = parse_duration(dur)
            cm = re.match(r"([\d,]+)", cal)
            rec["calories"] = num(cm.group(1)) if cm else None
            hay = hr if hr else notes
            if hr is None or True:
                hay = f"{hr or ''} {notes}"
            am = re.search(r"avg(?:\s*HR)?\s*(\d{2,3})", hay)
            mm = re.search(r"max(?:\s*HR)?\s*(\d{2,3})", hay)
            rec["avg_hr"] = int(am.group(1)) if am else None
            rec["max_hr"] = int(mm.group(1)) if mm else None
        rows.append(rec)
    rows.sort(key=lambda r: r["date"])
    return rows


# ---------------------------------------------------------------- body comp
SEG_KEYS = [("la", r"(?:Left Arm|L arm)"), ("ra", r"(?:Right Arm|R arm)"), ("torso", r"Torso"),
            ("ll", r"(?:Left Leg|L leg)"), ("rl", r"(?:Right Leg|R leg)")]
SKIP_PREFIX = ("- change", "- note", "- source", "- scale", "> ")
MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def parse_time(t):
    return dt.datetime.strptime(t, "%I:%M %p").time()


def seg_values(lines, pattern):
    for ln in lines:
        if re.search(pattern, ln, re.I):
            out = {}
            for key, lab in SEG_KEYS:
                m = re.search(lab + r"\s*([\d.]+)", ln, re.I)
                out[key] = num(m.group(1)) if m else None
            return out
    return None


def first(pat, text, group=1):
    m = re.search(pat, text, re.I)
    return num(m.group(group)) if m else None


def multi(label, text):
    pct = lb = None
    for m in re.finditer(label + r":?\s*([^;,\n|]*)", text, re.I):
        seg = m.group(1)
        p = re.search(r"([\d.]+)\s*%", seg)
        l = re.search(r"([\d.]+)\s*lb", seg)
        if p and pct is None:
            pct = num(p.group(1))
        if l and lb is None:
            lb = num(l.group(1))
    return pct, lb


def parse_body(path):
    text = open(path, encoding="utf-8").read().replace("**", "")
    parts = re.split(r"^## ", text, flags=re.M)[1:]
    scans = []
    for part in parts:
        head, _, body = part.partition("\n")
        has_time = True
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})\s*·\s*(\d{1,2}:\d{2} [AP]M)", head)
        if m:
            date = dt.date(int(m[1]), int(m[2]), int(m[3])); tm = parse_time(m[4])
        else:
            m = re.search(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4}), (\d{1,2}:\d{2} [AP]M)", head)
            if m:
                date = dt.date(int(m[3]), MONTHS[m[1]], int(m[2])); tm = parse_time(m[4])
            else:
                m = re.search(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4})", head)
                if not m:
                    continue
                date = dt.date(int(m[3]), MONTHS[m[1]], int(m[2])); tm = dt.time(12, 0); has_time = False
        lines = [l for l in body.splitlines() if l.strip()
                 and not l.strip().lower().startswith(SKIP_PREFIX)]
        t = "\n".join(lines)
        sk_pct, sk_lb = multi("Skeletal Muscle", t)
        w_pct, w_lb = multi("Body Water", t)
        p_pct, p_lb = multi("Protein", t)
        fat_mass = first(r"Fat Content:?\s*([\d.]+)\s*lb", t)
        if fat_mass is None:
            fat_mass = first(r"body fat mass:?\s*([\d.]+)\s*lb", t)
        mm_pct = first(r"Muscle Mass:?\s*[\d.]+\s*lb\s*\(([\d.]+)%\)", t)
        if mm_pct is None:
            mm_pct = first(r"muscle mass%\s*([\d.]+)%", t)
        scans.append(dict(
            datetime=dt.datetime.combine(date, tm),
            has_time=has_time,
            weight=first(r"(?<![\w/])Weight:?\s*([\d.]+)\s*lb", t),
            bmi=first(r"BMI:?\s*([\d.]+)", t),
            score=first(r"Body Index Score:?\s*(\d+)", t) or first(r"Muscle Protection Score:?\s*(\d+)", t),
            body_fat_pct=first(r"Body Fat:?\s*([\d.]+)%", t),
            fat_mass=fat_mass,
            subcutaneous_fat_pct=first(r"Subcutaneous Fat:?\s*([\d.]+)%", t),
            visceral_fat=first(r"Visceral Fat:?\s*(\d+)", t),
            muscle_mass=first(r"Muscle Mass:?\s*([\d.]+)\s*lb", t),
            muscle_mass_pct=mm_pct,
            skeletal_muscle_lb=sk_lb, skeletal_muscle_pct=sk_pct,
            lean_mass=first(r"Lean Body Mass:?\s*([\d.]+)", t),
            bone_mass=first(r"Bone Mass:?\s*([\d.]+)\s*lb", t),
            water_pct=w_pct, water_lb=w_lb, protein_pct=p_pct, protein_lb=p_lb,
            metabolic_age=first(r"Metabolic Age:?\s*(\d+)", t),
            bmr=first(r"BMR:?\s*([\d,]+)", t),
            seg_muscle=seg_values(lines, r"Segmental Muscle|Segments \(muscle\)"),
            seg_fat=seg_values(lines, r"Segmental Fat|Segments \(fat\)"),
        ))
    scans.sort(key=lambda s: s["datetime"])
    return scans


# ---------------------------------------------------------------- supplies
BRANDS = ["Body Fortress Super Advanced ", "MuscleTech Platinum ", "MuscleTech "]


def parse_supplies(path):
    items, notes = [], {}
    text = open(path, encoding="utf-8").read()
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and re.match(r"\d{4}-\d{2}-\d{2}$", cells[0]) and len(cells) >= 3:
            name = cells[1]
            for b in BRANDS:
                name = name.replace(b, "")
            name = {"Whey Protein": "Whey protein powder", "Multivitamin": "Multivitamin"}.get(name.strip(), name.strip())
            qty = cells[2]
            qty = re.sub(r"\s*;?\s*NSF Contents Certified", "", qty).replace("Platinum ", "")
            items.append(dict(date=cells[0], item=name, quantity=qty))
    m = re.search(r"^- Whey:.*?runs low around ([^.\n]*?\d{4})", text, re.M)
    if m:
        notes["Whey protein powder"] = m.group(1).replace("-", "–")
    m = re.search(r"^- Multivitamin:.*?runs low around ([^.\n]*?\d{4})", text, re.M)
    if m:
        notes["Multivitamin"] = m.group(1)
    upd = re.search(r"^Updated:\s*(\S+)", text, re.M)
    return dict(items=items, run_low=notes, updated=upd.group(1) if upd else None)


# ---------------------------------------------------------------- SVG charts
def _nice(lo, hi):
    if lo == hi:
        lo, hi = lo - 1, hi + 1
    pad = (hi - lo) * 0.12
    return lo - pad, hi + pad


def _step(raw, ints=False):
    mag = 10 ** math.floor(math.log10(raw))
    st = next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw)
    return max(st, 1) if ints else st


def svg_chart(series, xlabels, kind="line", goal=None, yfmt="{:g}", ymin=None, w=480, h=270, xs=None):
    """series: list of (name, cssclass, [values|None]); xs optional numeric x positions."""
    L, R, T, B = 44, 12, 12, 34
    n = len(xlabels)
    vals = [x for _, _, ys in series for x in ys if x is not None]
    if goal is not None:
        vals.append(goal)
    if not vals:
        return '<p class="muted">Not enough data yet.</p>'
    lo, hi = min(vals), max(vals)
    if kind == "bar":
        lo = 0 if ymin is None else ymin
    else:
        lo, hi = _nice(lo, hi)
    step = _step((hi - lo) / 4 or 1, ints="{:.0f}" == yfmt)
    lo = math.floor(lo / step) * step if kind != "bar" else lo
    hi = math.ceil(hi / step) * step
    nt = max(1, round((hi - lo) / step))
    pw, ph = w - L - R, h - T - B
    if xs is None:
        xs = list(range(n))
    xmin, xmax = min(xs), max(xs)
    span = (xmax - xmin) or 1
    def X(i):
        if kind == "bar":
            return L + (i + 0.5) / n * pw
        return L + (xs[i] - xmin) / span * pw if n > 1 else L + pw / 2
    def Y(val):
        return T + (1 - (val - lo) / ((hi - lo) or 1)) * ph
    o = [f'<svg viewBox="0 0 {w} {h}" class="chart" role="img" preserveAspectRatio="xMidYMid meet">']
    for k in range(nt + 1):
        gv = lo + (hi - lo) * k / nt
        y = Y(gv)
        o.append(f'<line x1="{L}" x2="{w-R}" y1="{y:.1f}" y2="{y:.1f}" class="grid"/>')
        o.append(f'<text x="{L-6}" y="{y+4:.1f}" class="ax" text-anchor="end">{esc(yfmt.format(gv))}</text>')
    step = max(1, round(n / 6))
    shown = list(range(0, n, step))
    if n > 1 and (n - 1) not in shown:
        if shown and (n - 1 - shown[-1]) < step * 0.6:
            shown[-1] = n - 1
        else:
            shown.append(n - 1)
    for i in shown:
        o.append(f'<text x="{X(i):.1f}" y="{h-12}" class="ax" text-anchor="middle">{esc(xlabels[i])}</text>')
    if goal is not None:
        gy = Y(goal)
        o.append(f'<line x1="{L}" x2="{w-R}" y1="{gy:.1f}" y2="{gy:.1f}" class="goal"/>')
        o.append(f'<text x="{w-R}" y="{gy-4:.1f}" class="ax" text-anchor="end">goal {goal}</text>')
    for name, cls, ys in series:
        if kind == "bar":
            bw = max(2, pw / n * 0.7)
            for i, val in enumerate(ys):
                if val is None:
                    continue
                y = Y(val)
                o.append(f'<rect x="{X(i)-bw/2:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{max(0.5, T+ph-y):.1f}" '
                         f'class="bar {cls}" rx="2"><title>{esc(xlabels[i])}: {esc(yfmt.format(val))}</title></rect>')
        else:
            seg = []
            def flush():
                if len(seg) > 1:
                    o.append('<polyline points="%s" class="ln %s"/>' % (" ".join(f"{a:.1f},{b:.1f}" for a, b, _ in seg), cls))
            for i, val in enumerate(ys):
                if val is None:
                    flush(); seg.clear(); continue
                seg.append((X(i), Y(val), i))
            flush()
            for i, val in enumerate(ys):
                if val is not None:
                    o.append(f'<circle cx="{X(i):.1f}" cy="{Y(val):.1f}" r="{3 if n < 30 else 2}" class="dot {cls}">'
                             f'<title>{esc(xlabels[i])} · {esc(name)}: {esc(yfmt.format(val))}</title></circle>')
    o.append("</svg>")
    return "".join(o)


def legend(items):
    return '<div class="legend">' + "".join(
        f'<span><i class="sw {c}"></i>{esc(n)}</span>' for n, c in items) + "</div>"


# ---------------------------------------------------------------- render
def short(d):
    return f"{d.strftime('%b')} {d.day}"


def long_date(d):
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def delta(cur, prev, nd=1, good_down=None):
    if cur is None or prev is None:
        return ""
    d = round(cur - prev, nd)
    if d == 0:
        return '<span class="delta">no change vs previous scan</span>'
    cls = ""
    if good_down is not None:
        cls = "good" if (d < 0) == good_down else "bad"
    sign = "+" if d > 0 else "−"
    return f'<span class="delta {cls}">{sign}{abs(d):g} vs previous scan</span>'


def build(logs_dir, out_dir, now=None):
    now = now or dt.datetime.now(TZ)
    today = now.date()
    gym = parse_gym(os.path.join(logs_dir, "gym-sessions.md"))
    scans = parse_body(os.path.join(logs_dir, "body-comp.md"))
    sup = parse_supplies(os.path.join(logs_dir, "supplies.md"))

    sessions = [r for r in gym if r["status"] == "gym"]
    # ---- weeks
    ws0 = week_start(sessions[0]["date"]) if sessions else week_start(today)
    cur_ws = week_start(today)
    weeks = []
    w = ws0
    while w <= cur_ws:
        cnt = [s for s in sessions if w <= s["date"] < w + dt.timedelta(days=7)]
        has_rows = any(w <= r["date"] < w + dt.timedelta(days=7) for r in gym)
        weeks.append(dict(start=w, end=w + dt.timedelta(days=6), sessions=len(cnt), has_log_rows=has_rows,
                          minutes=round(sum(s["duration_s"] or 0 for s in cnt if not s["duration_approx"]) / 60),
                          calories=sum(s["calories"] or 0 for s in cnt)))
        w += dt.timedelta(days=7)
    cur = weeks[-1]
    # day strip for current week
    by_date = {}
    for r in gym:
        d = r["date"]
        while True:
            by_date[d] = r
            if r["end_date"] and d < r["end_date"]:
                d += dt.timedelta(days=1)
            else:
                break
    strip = []
    for i in range(7):
        d = cur_ws + dt.timedelta(days=i)
        r = by_date.get(d)
        if r and r["status"] == "gym":
            st, lab = "gym", "Gym"
        elif r and r["status"] == "rest":
            st, lab = "rest", "Rest"
        elif r and r["status"] == "skipped":
            st, lab = "rest", "Skipped"
        elif d > today:
            st, lab = "future", DASH
        elif d == today:
            st, lab = "today", "Today"
        else:
            st, lab = "none", DASH
        strip.append((d, st, lab))

    # ---- HTML pieces
    done = cur["sessions"]
    pct = min(100, round(done / GOAL * 100))
    if done >= GOAL:
        goal_msg = "Goal reached this week 🎉"
    else:
        goal_msg = f"{GOAL - done} more gym day{'s' if GOAL - done != 1 else ''} to hit the weekly goal"
    strip_html = "".join(
        f'<div class="day {st}"><b>{d.strftime("%a")}</b><span>{short(d)}</span><em>{lab}</em></div>'
        for d, st, lab in strip)
    dots = "".join(f'<i class="pip {"on" if k < done else ""}"></i>' for k in range(max(GOAL, done)))

    recent = weeks[-8:][::-1]
    hist = "".join(
        f'<tr><td>{short(x["start"])} – {short(x["end"])}</td><td>{str(x["sessions"]) + " of " + str(GOAL) if x["has_log_rows"] else DASH}</td>'
        f'<td><div class="mini"><i style="width:{min(100, x["sessions"]/GOAL*100):.0f}%" class="{"full" if x["sessions"]>=GOAL else ""}"></i></div></td>'
        f'<td>{v(x["minutes"] or None)}</td><td>{v(x["calories"] or None)}</td></tr>' for x in recent)

    # workout table (newest first)
    trs = []
    shown_ranges = set()
    for r in sorted(gym, key=lambda r: r["date"], reverse=True):
        dstr = short(r["date"]) + (f"–{r['end_date'].day}" if r["end_date"] else "")
        dstr = f'{r["date"].year}-{r["date"].month:02d}-{r["date"].day:02d}' if not r["end_date"] else \
            f'{r["date"]:%Y-%m-%d} to {r["end_date"]:%m-%d}'
        day = "—" if r["end_date"] else r["date"].strftime("%a")
        if r["status"] == "gym":
            trs.append(f'<tr><td>{dstr}</td><td>{day}</td><td>{v(r["start"])}</td>'
                       f'<td>{fmt_dur(r["duration_s"], r["duration_approx"])}</td><td>{v(r["calories"])}</td>'
                       f'<td>{v(r["avg_hr"])}</td><td>{v(r["max_hr"])}</td><td>Weight machines</td></tr>')
        else:
            lab = {"rest": "Rest day", "skipped": "Skipped", "nodata": "Not recorded"}[r["status"]]
            trs.append(f'<tr class="off"><td>{dstr}</td><td>{day}</td><td>{DASH}</td><td>{DASH}</td><td>{DASH}</td>'
                       f'<td>{DASH}</td><td>{DASH}</td><td>{lab}</td></tr>')
    workout_table = ('<div class="scroll"><table><thead><tr><th>Date</th><th>Day</th><th>Start</th><th>Duration</th>'
                     '<th>Calories</th><th>Avg HR</th><th>Max HR</th><th>Type</th></tr></thead><tbody>'
                     + "".join(trs) + "</tbody></table></div>")

    # workout charts (exact values only; approximate / missing are skipped)
    cs = [s for s in sessions]
    lab = [f"{s['date'].month}/{s['date'].day}" for s in cs]
    dur = [round(s["duration_s"] / 60) if s["duration_s"] and not s["duration_approx"] else None for s in cs]
    cal = [s["calories"] for s in cs]
    avg = [s["avg_hr"] for s in cs]
    mx = [s["max_hr"] for s in cs]
    ch_dur = svg_chart([("Minutes", "c1", dur)], lab, kind="bar", yfmt="{:.0f}")
    ch_cal = svg_chart([("Calories", "c2", cal)], lab, kind="bar", yfmt="{:.0f}")
    ch_hr = svg_chart([("Avg HR", "c3", avg), ("Max HR", "c4", mx)], lab, yfmt="{:.0f}") + legend([("Avg HR", "c3"), ("Max HR", "c4")])
    wl = [f"{short(x['start'])}" for x in weeks[-16:]]
    ch_wk = svg_chart([("Sessions", "c1", [x["sessions"] for x in weeks[-16:]])], wl, kind="bar", goal=GOAL, yfmt="{:.0f}")

    # body comp
    latest = scans[-1] if scans else None
    prev = scans[-2] if len(scans) > 1 else None
    cards = []
    if latest:
        def card(label, key, suffix="", nd=1, gd=None, extra=""):
            val = latest.get(key)
            txt = DASH if val is None else (f"{val:,.{nd}f}" if nd else f"{val:,.0f}")
            if val is not None and suffix:
                txt += f'<small>{suffix}</small>'
            dl = delta(val, prev.get(key) if prev else None, nd if nd else 0, gd)
            cards.append(f'<div class="card"><h4>{esc(label)}</h4><div class="big">{txt}</div>{dl}{extra}</div>')
        card("Weight", "weight", " lb", 1, True)
        card("BMI", "bmi", "", 1, True)
        card("Body score", "score", "", 0, False)
        card("Body fat", "body_fat_pct", "%", 1, True)
        card("Fat mass", "fat_mass", " lb", 1, True)
        card("Muscle mass", "muscle_mass", " lb", 1, False)
        card("Skeletal muscle", "skeletal_muscle_pct", "%", 1, False)
        card("Lean mass", "lean_mass", " lb", 1, False)
        card("Subcutaneous fat", "subcutaneous_fat_pct", "%", 1, True)
        card("Visceral fat", "visceral_fat", "", 0, True)
        card("Metabolic age", "metabolic_age", "", 0, True)
        card("BMR", "bmr", " kcal", 0, None)
        card("Body water", "water_pct", "%", 1, None)
        card("Protein", "protein_pct", "%", 1, None)
        card("Bone mass", "bone_mass", " lb", 1, None)
    latest_lbl = (f'{long_date(latest["datetime"].date())}, {latest["datetime"].strftime("%-I:%M %p")}' if latest.get("has_time", True) else long_date(latest["datetime"].date())) if latest else ""

    slabels = [f'{s["datetime"].month}/{s["datetime"].day}' for s in scans]
    sx = [s["datetime"].timestamp() / 86400 for s in scans]
    def bc(title, key, fmt="{:.1f}", cls="c1"):
        vals = [s[key] for s in scans]
        return (f'<div class="panel"><h3>{esc(title)}</h3>' +
                svg_chart([(title, cls, vals)], slabels, xs=sx, yfmt=fmt) + "</div>")
    body_charts = (bc("Weight (lb)", "weight") + bc("Body fat (%)", "body_fat_pct", cls="c2") +
                   bc("Lean mass (lb)", "lean_mass", cls="c3") + bc("Muscle mass (lb)", "muscle_mass", cls="c4") +
                   bc("Visceral fat", "visceral_fat", "{:.0f}", "c2") + bc("BMR (kcal)", "bmr", "{:.0f}", "c1"))

    def seg_panel(title, key, scans_):
        sc = next((s for s in reversed(scans_) if s[key] and any(x is not None for x in s[key].values())), None)
        if not sc:
            return ""
        d = sc[key]
        mxv = max(x for x in d.values() if x is not None)
        names = [("la", "Left arm"), ("ra", "Right arm"), ("torso", "Torso"), ("ll", "Left leg"), ("rl", "Right leg")]
        rows = "".join(
            f'<div class="seg"><span>{n}</span><div class="mini"><i style="width:{(d[k] or 0)/mxv*100:.0f}%"></i></div>'
            f'<b>{v(d[k], " lb")}</b></div>' for k, n in names)
        return f'<div class="panel"><h3>{title}</h3><p class="muted">Scan of {long_date(sc["datetime"].date())}</p>{rows}</div>'
    segs = seg_panel("Segmental muscle", "seg_muscle", scans) + seg_panel("Segmental fat", "seg_fat", scans)

    def f1(x, nd=1, suf=""):
        return DASH if x is None else (f"{x:,.{nd}f}{suf}")
    hdr = ["Date", "Weight (lb)", "BMI", "Score", "Body fat %", "Fat mass (lb)", "Muscle (lb)", "Skeletal muscle (lb)",
           "Skeletal muscle %", "Lean (lb)", "Subcut. fat %", "Visceral fat", "Metabolic age", "BMR (kcal)",
           "Water %", "Water (lb)", "Protein %", "Protein (lb)", "Bone (lb)"]
    brs = []
    for s in reversed(scans):
        brs.append("<tr>" + "".join(f"<td>{c}</td>" for c in [
            f'{s["datetime"]:%Y-%m-%d} {s["datetime"].strftime("%-I:%M %p")}' if s.get("has_time", True) else f'{s["datetime"]:%Y-%m-%d}',
            f1(s["weight"]), f1(s["bmi"]), f1(s["score"], 0), f1(s["body_fat_pct"]), f1(s["fat_mass"]),
            f1(s["muscle_mass"]), f1(s["skeletal_muscle_lb"]), f1(s["skeletal_muscle_pct"]), f1(s["lean_mass"]),
            f1(s["subcutaneous_fat_pct"]), f1(s["visceral_fat"], 0), f1(s["metabolic_age"], 0), f1(s["bmr"], 0),
            f1(s["water_pct"]), f1(s["water_lb"]), f1(s["protein_pct"]), f1(s["protein_lb"]), f1(s["bone_mass"])]) + "</tr>")
    scan_table = ('<div class="scroll"><table class="wide"><thead><tr>' + "".join(f"<th>{h}</th>" for h in hdr) +
                  "</tr></thead><tbody>" + "".join(brs) + "</tbody></table></div>")
    sh = ["Date"] + [f"Muscle {n}" for n in ("L arm", "R arm", "Torso", "L leg", "R leg")] + \
         [f"Fat {n}" for n in ("L arm", "R arm", "Torso", "L leg", "R leg")]
    srs = []
    for s in reversed(scans):
        cells = [f'{s["datetime"]:%Y-%m-%d}']
        for key in ("seg_muscle", "seg_fat"):
            d = s[key]
            cells += [f1(d[k]) if d else DASH for k in ("la", "ra", "torso", "ll", "rl")]
        srs.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    seg_table = ('<div class="scroll"><table class="wide"><thead><tr>' + "".join(f"<th>{h} (lb)</th>" if i else f"<th>{h}</th>" for i, h in enumerate(sh)) +
                 "</tr></thead><tbody>" + "".join(srs) + "</tbody></table></div>")

    # supplies
    sup_rows = ""
    for it in sorted(sup["items"], key=lambda x: x["date"], reverse=True):
        rl = sup["run_low"].get(it["item"])
        sup_rows += (f'<tr><td>{esc(it["item"])}</td><td>{esc(it["quantity"])}</td><td>{esc(it["date"])}</td>'
                     f'<td>{esc(rl) if rl else DASH}</td></tr>')
    sup_html = ('<div class="scroll"><table><thead><tr><th>Item</th><th>Quantity</th><th>Restocked</th><th>Estimated to run low</th></tr></thead><tbody>'
                + sup_rows + "</tbody></table></div>") if sup_rows else '<p class="muted">No supply data yet.</p>'

    # totals
    tot_sessions = len(sessions)
    tot_min = round(sum(s["duration_s"] or 0 for s in sessions if not s["duration_approx"]) / 60)
    last_gym = sessions[-1]["date"] if sessions else None

    updated = long_date(today)
    page = TEMPLATE.format(
        updated=esc(updated), done=done, goal=GOAL, pct=pct, goal_msg=esc(goal_msg), strip=strip_html, dots=dots,
        week_range=f"{long_date(cur_ws)} – {long_date(cur_ws + dt.timedelta(days=6))}",
        hist=hist, tot_sessions=tot_sessions, tot_hours=f"{tot_min/60:.0f}",
        last_gym=short(last_gym) if last_gym else DASH,
        scan_count=len(scans), cards="".join(cards), latest_lbl=latest_lbl,
        ch_dur=ch_dur, ch_cal=ch_cal, ch_hr=ch_hr, ch_wk=ch_wk,
        workout_table=workout_table, body_charts=body_charts, segs=segs,
        scan_table=scan_table, seg_table=seg_table, sup_html=sup_html)

    # ---- data.json
    def ser(o):
        if isinstance(o, (dt.date, dt.datetime)):
            return o.isoformat()
        raise TypeError
    data = dict(
        title="Wayne's Health & Fitness", last_updated=today.isoformat(), timezone="America/Chicago",
        weekly_goal=GOAL,
        current_week=dict(start=cur_ws, end=cur_ws + dt.timedelta(days=6), gym_days=done, goal=GOAL),
        weeks=weeks,
        workouts=[{**{k: r[k] for k in ("date", "status", "start", "duration_s", "duration_approx", "calories", "avg_hr", "max_hr")},
                   "end_date": r["end_date"]} for r in gym],
        body_scans=scans, supplies=sup)
    dj = json.dumps(data, default=ser, indent=2, ensure_ascii=False)

    blob = (page + dj).lower()
    for bad in BLOCKED:
        if bad.lower() in blob:
            sys.exit("BLOCKED WORD FOUND IN OUTPUT (%d chars) — aborting" % len(bad))

    os.makedirs(out_dir, exist_ok=True)
    for name, content in (("index.html", page), ("style.css", CSS), ("data.json", dj + "\n")):
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            f.write(content)
    return data


CSS = """\
:root{--bg:#f5f7fa;--card:#fff;--ink:#14202e;--muted:#667487;--line:#e3e8ee;--accent:#0f766e;--c1:#0f766e;--c2:#d97706;--c3:#2563eb;--c4:#be185d;--good:#15803d;--bad:#b91c1c}
@media (prefers-color-scheme:dark){:root{--bg:#0e141b;--card:#161f29;--ink:#e8eef5;--muted:#93a1b3;--line:#263341;--accent:#2dd4bf;--c1:#2dd4bf;--c2:#fbbf24;--c3:#60a5fa;--c4:#f472b6;--good:#4ade80;--bad:#f87171}}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;font:16px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--ink)}
header{background:linear-gradient(135deg,#0f766e,#1d4ed8);color:#fff;padding:2rem 1rem 1.6rem}
header .in,main{max-width:1100px;margin:0 auto}
header h1{margin:0 0 .2rem;font-size:clamp(1.6rem,5vw,2.4rem)}header p{margin:0;opacity:.9}
nav{position:sticky;top:0;z-index:5;background:var(--card);border-bottom:1px solid var(--line);overflow-x:auto;white-space:nowrap}
nav .in{max-width:1100px;margin:0 auto;padding:0 .5rem}
nav a{display:inline-block;padding:.7rem .8rem;color:var(--ink);text-decoration:none;font-size:.92rem}
nav a:hover{color:var(--accent)}
main{padding:1rem}section{margin:1.8rem 0}
h2{font-size:1.4rem;margin:0 0 .8rem}h3{font-size:1.02rem;margin:0 0 .5rem}h4{margin:0;font-size:.8rem;color:var(--muted);font-weight:600;text-transform:uppercase;letter-spacing:.04em}
.muted{color:var(--muted);font-size:.9rem;margin:.2rem 0 .6rem}
.panel,.card,.hero{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:1rem}
.hero{display:grid;gap:1rem}.hero>div{min-width:0}.panel{min-width:0}
@media(min-width:760px){.hero{grid-template-columns:260px 1fr}}
.count{font-size:3.2rem;font-weight:800;line-height:1}.count small{font-size:1.2rem;color:var(--muted);font-weight:600}
.pips{display:flex;gap:.4rem;margin:.7rem 0}.pip{width:2rem;height:.7rem;border-radius:6px;background:var(--line)}.pip.on{background:var(--accent)}
.strip{display:grid;grid-template-columns:repeat(7,1fr);gap:.4rem}
.day{border:1px solid var(--line);border-radius:10px;padding:.5rem .2rem;text-align:center;font-size:.8rem;display:flex;flex-direction:column;gap:.1rem}
.day b{font-size:.85rem}.day span{color:var(--muted);font-size:.72rem}.day em{font-style:normal;font-weight:600}
.day.gym{background:var(--accent);color:#fff;border-color:var(--accent)}.day.gym span{color:#e6fffb}
.day.rest{background:var(--bg)}.day.today{border:2px dashed var(--accent)}.day.future{opacity:.5}
.grid{display:grid;gap:.8rem;grid-template-columns:repeat(auto-fill,minmax(150px,1fr))}
.grid2{display:grid;gap:.8rem;grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr))}
.card .big{font-size:1.7rem;font-weight:700;margin:.2rem 0}.card .big small{font-size:.9rem;color:var(--muted);font-weight:500}
.delta{font-size:.76rem;color:var(--muted)}.delta.good{color:var(--good)}.delta.bad{color:var(--bad)}
.stats{display:flex;gap:1.5rem;flex-wrap:wrap;margin-top:.8rem}.stats div b{display:block;font-size:1.3rem}.stats span{color:var(--muted);font-size:.8rem}
.scroll{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:14px;max-height:520px;overflow-y:auto}
table{border-collapse:collapse;width:100%;font-size:.88rem}th,td{padding:.5rem .7rem;text-align:left;white-space:nowrap;border-bottom:1px solid var(--line)}
th{position:sticky;top:0;background:var(--card);font-size:.75rem;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);z-index:1}
tr.off td{color:var(--muted)}tbody tr:hover{background:var(--bg)}
.mini{background:var(--line);border-radius:6px;height:.6rem;min-width:90px;overflow:hidden}.mini i{display:block;height:100%;background:var(--c3)}.mini i.full{background:var(--accent)}
.seg{display:grid;grid-template-columns:80px 1fr 70px;gap:.6rem;align-items:center;margin:.45rem 0;font-size:.9rem}.seg b{text-align:right}
.chart{width:100%;height:auto;display:block}.chart .grid{stroke:var(--line);stroke-width:1}.chart .ax{fill:var(--muted);font-size:13px}
.chart .goal{stroke:var(--c2);stroke-dasharray:5 4;stroke-width:1.5}
.chart .ln{fill:none;stroke-width:2.2}.chart .ln.c1,.chart .bar.c1,.chart .dot.c1{stroke:var(--c1);fill:var(--c1)}
.chart .ln.c2,.chart .bar.c2,.chart .dot.c2{stroke:var(--c2);fill:var(--c2)}.chart .ln.c3,.chart .dot.c3{stroke:var(--c3);fill:var(--c3)}
.chart .ln.c4,.chart .dot.c4{stroke:var(--c4);fill:var(--c4)}.chart .ln{fill:none!important}.chart .bar{stroke:none}
.legend{display:flex;gap:1rem;font-size:.85rem;color:var(--muted)}.sw{display:inline-block;width:.8rem;height:.8rem;border-radius:3px;margin-right:.3rem;vertical-align:-1px}
.sw.c1{background:var(--c1)}.sw.c2{background:var(--c2)}.sw.c3{background:var(--c3)}.sw.c4{background:var(--c4)}
footer{max-width:1100px;margin:2rem auto;padding:0 1rem 2rem;color:var(--muted);font-size:.85rem}
"""

TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Wayne's Health &amp; Fitness</title>
<meta name="description" content="Workout log and body composition tracking.">
<link rel="stylesheet" href="style.css"></head><body>
<header><div class="in"><h1>Wayne's Health &amp; Fitness</h1><p>Last updated {updated} (Central Time)</p></div></header>
<nav><div class="in"><a href="#week">This week</a><a href="#workouts">Workouts</a><a href="#body">Body composition</a><a href="#scans">Scan history</a><a href="#supplies">Supplies</a><a href="data.json">data.json</a></div></nav>
<main>
<section id="week"><h2>This week</h2>
<div class="hero"><div><div class="count">{done}<small> of {goal}</small></div><div class="muted">gym days · {week_range}</div>
<div class="pips">{dots}</div><div><b>{goal_msg}</b></div>
<div class="stats"><div><b>{tot_sessions}</b><span>sessions logged</span></div><div><b>{tot_hours}</b><span>hours trained</span></div><div><b>{last_gym}</b><span>last session</span></div></div></div>
<div><div class="strip">{strip}</div>
<div class="scroll" style="margin-top:.8rem;max-height:none"><table><thead><tr><th>Week (Sun–Sat)</th><th>Gym days</th><th>Goal</th><th>Minutes</th><th>Calories</th></tr></thead><tbody>{hist}</tbody></table></div></div></div>
</section>

<section id="workouts"><h2>Workouts</h2>
<div class="grid2">
<div class="panel"><h3>Sessions per week</h3>{ch_wk}</div>
<div class="panel"><h3>Duration per session (minutes)</h3>{ch_dur}</div>
<div class="panel"><h3>Calories per session</h3>{ch_cal}</div>
<div class="panel"><h3>Heart rate per session (bpm)</h3>{ch_hr}</div>
</div>
<h3 style="margin-top:1.2rem">Workout log</h3><p class="muted">Newest first. “—” means the value was not recorded.</p>
{workout_table}
</section>

<section id="body"><h2>Body composition</h2>
<p class="muted">Latest scan: {latest_lbl} · {scan_count} scans recorded</p>
<div class="grid">{cards}</div>
<div class="grid2" style="margin-top:1rem">{segs}</div>
<h3 style="margin-top:1.4rem">Trends</h3>
<div class="grid2">{body_charts}</div>
</section>

<section id="scans"><h2>Scan history</h2>
<p class="muted">All scans, newest first. “—” means the value was not recorded for that scan.</p>
{scan_table}
<h3 style="margin-top:1.2rem">Segmental muscle &amp; fat</h3>
{seg_table}
</section>

<section id="supplies"><h2>Supplies</h2>{sup_html}</section>
</main>
<footer>Generated automatically from workout and scan logs. Weeks run Sunday–Saturday; weekly goal is {goal} gym days. Approximate values are shown with “~”.</footer>
</body></html>
"""

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", default=os.environ.get("HEALTH_LOGS_DIR", DEFAULT_LOGS))
    ap.add_argument("--out", default=os.path.join(HERE, "site"))
    a = ap.parse_args()
    d = build(a.logs, a.out)
    print(f"OK: {len(d['workouts'])} log rows, {len(d['body_scans'])} scans, week {d['current_week']['gym_days']}/{GOAL} -> {a.out}")
