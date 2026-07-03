#!/usr/bin/env python3
# QuantWatch live-bridge &QuantWaveTech — 03/07 т1
# Локальный мост: отдаёт index.html с ЖИВЫМИ данными из aw-server (localhost:5600).
# Только stdlib. Порт 8902, bind 127.0.0.1.
import http.server, socketserver, urllib.request, urllib.parse, json, re, os, sys
import datetime
from collections import defaultdict

AW = "http://localhost:5600"
PORT = 8902
HOST = "127.0.0.1"
HERE = os.path.dirname(os.path.abspath(__file__))
TPL = os.path.join(HERE, "index.html")
SUPPORT = os.path.join(HERE, "support.js")
TIMEOUT = 6

# ── top-level category → template colour variable (bare JS identifier) ──
WORK_CATS = {"Разработка", "Трейдинг", "AI"}
def cat_color(name):
    if name in WORK_CATS:
        return "accent"
    if name == "Медиа":
        return "media"
    if name in ("Общение", "Соцсети"):
        return "rest"
    return "uncat"  # Система и файлы / Браузер (прочее) / Uncategorized


def aw_get(path):
    with urllib.request.urlopen(AW + path, timeout=TIMEOUT) as r:
        return json.load(r)


def ep(ts):
    """ISO timestamp -> epoch seconds."""
    ts = ts.replace("Z", "+00:00")
    return datetime.datetime.fromisoformat(ts).timestamp()


def fmt_hm(sec):
    """seconds -> 'Nh MMm' (e.g. '3h 05m', '0h 42m')."""
    m = int(round(sec / 60))
    return f"{m // 60}h {m % 60:02d}m"


def merge_intervals(ivs):
    ivs = sorted(ivs)
    out = []
    for s, e in ivs:
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def overlap_len(a0, a1, intervals):
    """total overlap of [a0,a1] with sorted non-overlapping intervals."""
    tot = 0.0
    for s, e in intervals:
        if e <= a0:
            continue
        if s >= a1:
            break
        tot += min(a1, e) - max(a0, s)
    return tot


def build_categorizer(classes):
    rules = []
    for c in classes or []:
        rule = c.get("rule") or c.get(1) if isinstance(c, dict) else None
        if isinstance(c, list):
            # legacy [ [names...], {regex..} ]
            name = c[0]
            rule = c[1] if len(c) > 1 else {}
        else:
            name = c.get("name")
            rule = c.get("rule") or {}
        if not name:
            continue
        top = name[0] if isinstance(name, list) else str(name)
        rx = (rule or {}).get("regex")
        if not rx:
            continue
        flags = re.IGNORECASE if (rule.get("ignore_case", True)) else 0
        try:
            pat = re.compile(rx, flags)
        except re.error:
            continue
        rules.append((pat, top))

    def categorize(text):
        for pat, top in rules:
            if pat.search(text):
                return top
        return "Uncategorized"

    return categorize


def compute():
    """Returns dict of live values, or raises on failure."""
    info = aw_get("/api/0/info")
    hostname = info.get("hostname", "")
    buckets = aw_get("/api/0/buckets/")
    win_b = afk_b = None
    for bid in buckets:
        if bid.startswith("aw-watcher-window"):
            win_b = win_b or bid
            if hostname and hostname in bid:
                win_b = bid
        if bid.startswith("aw-watcher-afk"):
            afk_b = afk_b or bid
            if hostname and hostname in bid:
                afk_b = bid
    if not win_b:
        raise RuntimeError("no window bucket")

    now = datetime.datetime.now().astimezone()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    day_start_ep = day_start.timestamp()
    q = lambda d: urllib.parse.quote(d.isoformat())
    ev_url = f"/events?start={q(day_start)}&end={q(now)}&limit=-1"
    win_ev = aw_get(f"/api/0/buckets/{win_b}{ev_url}")

    # not-afk intervals
    notafk = []
    afk_events = []
    if afk_b:
        afk_events = aw_get(f"/api/0/buckets/{afk_b}{ev_url}")
        for e in afk_events:
            if e.get("data", {}).get("status") == "not-afk":
                s = ep(e["timestamp"])
                notafk.append((s, s + e["duration"]))
    notafk = merge_intervals(notafk)
    # if no afk watcher, treat whole day as active
    has_afk = bool(notafk)

    try:
        classes = aw_get("/api/0/settings").get("classes")
    except Exception:
        classes = None
    categorize = build_categorizer(classes)

    app_time = defaultdict(float)
    app_cat_time = defaultdict(lambda: defaultdict(float))
    title_time = defaultdict(float)
    title_cat = {}
    cat_time = defaultdict(float)
    # segments: list of (start_ep, end_ep, color)
    raw_segs = []
    active_total = 0.0

    for e in win_ev:
        s = ep(e["timestamp"])
        dur = e["duration"]
        en = s + dur
        if has_afk:
            ov = overlap_len(s, en, notafk)
        else:
            ov = dur
        if ov <= 0:
            continue
        d = e.get("data", {})
        app = d.get("app", "?") or "?"
        title = d.get("title", "") or ""
        cat = categorize(f"{app} {title}")
        color = cat_color(cat)
        app_time[app] += ov
        app_cat_time[app][cat] += ov
        title_time[(app, title)] += ov
        title_cat[(app, title)] = color
        cat_time[cat] += ov
        active_total += ov
        raw_segs.append((s, en, color))

    # ── metrics ──
    work_sec = sum(v for c, v in cat_time.items() if c in WORK_CATS)
    rest_sec = max(0.0, active_total - work_sec)
    # focus streak = longest continuous not-afk block
    if has_afk:
        focus_sec = max((e - s) for s, e in notafk)
    else:
        focus_sec = active_total
    focus_min = int(round(focus_sec / 60))
    active_pct = 100.0 if active_total <= 0 else 100.0
    work_pct = int(round(work_sec / active_total * 100)) if active_total else 0
    rest_pct = 100 - work_pct if active_total else 0

    # ── top apps ──
    apps_sorted = sorted(app_time.items(), key=lambda x: -x[1])[:5]
    mx = apps_sorted[0][1] if apps_sorted else 1
    apps = []
    for i, (app, t) in enumerate(apps_sorted, 1):
        cats = app_cat_time[app]
        dom = max(cats.items(), key=lambda x: x[1])[0] if cats else "Uncategorized"
        apps.append({
            "rank": f"{i:02d}", "name": app, "time": fmt_hm(t),
            "pct": round(t / mx * 100) if mx else 0, "color": cat_color(dom),
        })

    # ── top window titles ──
    titles_sorted = sorted(title_time.items(), key=lambda x: -x[1])[:5]
    tmx = titles_sorted[0][1] if titles_sorted else 1
    titles = []
    for (app, title), t in titles_sorted:
        titles.append({
            "app": app, "title": title or app, "time": fmt_hm(t),
            "pct": round(t / tmx * 100) if tmx else 0, "color": title_cat[(app, title)],
        })

    # ── categories (top4 + Uncategorized) ──
    cats_sorted = sorted(cat_time.items(), key=lambda x: -x[1])
    top = [(n, v) for n, v in cats_sorted if n != "Uncategorized"][:4]
    unc = cat_time.get("Uncategorized", 0.0)
    cat_list = []
    for n, v in top:
        pct = int(round(v / active_total * 100)) if active_total else 0
        cat_list.append({"name": n, "color": cat_color(n), "pct": pct})
    if unc > 0 or True:
        pct = int(round(unc / active_total * 100)) if active_total else 0
        cat_list.append({"name": "Uncategorized", "color": "uncat", "pct": pct})

    # ── timeline segments: merge adjacent same-colour, position over 24h ──
    raw_segs.sort()
    merged = []
    for s, en, col in raw_segs:
        if merged and merged[-1][2] == col and s - merged[-1][1] <= 90:
            merged[-1] = (merged[-1][0], max(merged[-1][1], en), col)
        else:
            merged.append([s, en, col])
    seg_out = []
    for s, en, col in merged:
        left = (s - day_start_ep) / 86400.0 * 100.0
        width = (en - s) / 86400.0 * 100.0
        if width < 0.15:
            continue
        seg_out.append((round(left, 2), round(width, 2), col))

    return {
        "apps": apps, "titles": titles, "cats": cat_list, "segs": seg_out,
        "active": fmt_hm(active_total), "work": fmt_hm(work_sec),
        "rest": fmt_hm(rest_sec), "focus_min": focus_min,
        "work_pct": work_pct, "rest_pct": rest_pct,
        "date": now.strftime("%a · %b %-d, %Y"),
        "active_short": _short(active_total),
        "_debug": {
            "active_total_min": round(active_total / 60, 1),
            "work_min": round(work_sec / 60, 1),
            "rest_min": round(rest_sec / 60, 1),
            "focus_min": focus_min,
            "n_win": len(win_ev), "n_seg": len(seg_out),
            "win_b": win_b, "afk_b": afk_b,
        },
    }


def _short(sec):
    m = int(round(sec / 60))
    return f"{m // 60}h{m % 60:02d}"


# ── HTML substitution ──
def js_obj(o, order):
    parts = []
    for k in order:
        v = o[k]
        if k == "color":
            parts.append(f"color:{v}")           # bare identifier
        elif isinstance(v, str):
            parts.append(f"{k}:{json.dumps(v, ensure_ascii=False)}")
        else:
            parts.append(f"{k}:{v}")
    return "{ " + ", ".join(parts) + " }"


def sub_metric(html, label, opacity, h_sec_str):
    # h_sec_str like 'Nh MMm'
    m = re.match(r"(\d+)h (\d+)m", h_sec_str)
    h, mm = m.group(1), m.group(2)
    style = "opacity:0.6;" if opacity else "color:#8493a8;"
    inner = (f'{h}<span style="font-size:18px; {style}">h</span> '
             f'{mm}<span style="font-size:18px; {style}">m</span>')
    pat = re.compile(r"(" + re.escape(label) + r"</div>\s*<div style=\"[^\"]*\">)(.*?)(</div>)", re.S)
    return pat.sub(lambda x: x.group(1) + inner + x.group(3), html, count=1)


def render(html):
    data = compute()

    apps_js = "[\n      " + ",\n      ".join(
        js_obj(a, ["rank", "name", "time", "pct", "color"]) for a in data["apps"]) + ",\n    ]"
    html = re.sub(r"const apps = \[.*?\];",
                  "const apps = " + apps_js + ";", html, count=1, flags=re.S)

    titles_js = "[\n      " + ",\n      ".join(
        js_obj(t, ["title", "app", "time", "color"]) for t in data["titles"]) + ",\n    ]"
    html = re.sub(r"const titles = \[.*?\];",
                  "const titles = " + titles_js + ";", html, count=1, flags=re.S)

    cats_js = "[\n      " + ",\n      ".join(
        "{ name:%s, color:%s, pctLabel:%s, pct:%d }" % (
            json.dumps(c["name"], ensure_ascii=False), c["color"],
            json.dumps(f"{c['pct']}%"), c["pct"]) for c in data["cats"]) + ",\n    ]"
    html = re.sub(r"const cats = \[.*?\];",
                  "const cats = " + cats_js + ";", html, count=1, flags=re.S)

    seg_js = "[\n      " + ",".join(
        f"[{l},{w},{c}]" for (l, w, c) in data["segs"]) + ",\n    ]"
    html = re.sub(r"const segRaw = \[.*?\];",
                  "const segRaw = " + seg_js + ";", html, count=1, flags=re.S)

    # PANELS.Summary — the actually-rendered panels (default tab)
    app_rows = ",\n          ".join(
        "{ rank:'%s', label:%s, sub:'', time:'%s', pct:%d, color:%s }" % (
            a["rank"], json.dumps(a["name"], ensure_ascii=False), a["time"], a["pct"], a["color"])
        for a in data["apps"])
    title_rows = ",\n          ".join(
        "{ rank:'', label:%s, sub:%s, time:'%s', pct:%d, color:%s }" % (
            json.dumps(t["title"], ensure_ascii=False), json.dumps(t["app"], ensure_ascii=False),
            t["time"], t["pct"], t["color"])
        for t in data["titles"])
    summary_js = (
        "Summary: [\n"
        "        { title:'TOP APPLICATIONS', rows:[\n          " + app_rows + ",\n        ]},\n"
        "        { title:'TOP WINDOW TITLES', rows:[\n          " + title_rows + ",\n        ]},\n"
        "      ],\n      Window:")
    html = re.sub(r"Summary: \[.*?\],\n      Window:", summary_js, html, count=1, flags=re.S)

    # header metrics
    html = sub_metric(html, "ACTIVE TIME", False, data["active"])
    html = sub_metric(html, "WORK", True, data["work"])
    html = sub_metric(html, "REST", True, data["rest"])
    # focus streak
    html = re.sub(
        r"(FOCUS STREAK</div>\s*<div style=\"[^\"]*\">)(.*?)(</div>)",
        lambda x: x.group(1) + f'{data["focus_min"]}<span style="font-size:18px; color:#8493a8;">min</span>' + x.group(3),
        html, count=1, flags=re.S)

    # consistency touch-ups (best-effort, guarded by count)
    html = html.replace(">73% of active time<", f">{data['work_pct']}% of active time<", 1)
    html = html.replace(">27% · breaks & media<", f">{data['rest_pct']}% · breaks & media<", 1)
    html = re.sub(r"(font-weight:800; color:#eef3f8;\">)6h12(</span>)",
                  lambda x: x.group(1) + data["active_short"] + x.group(2), html, count=1)
    # header date
    html = html.replace("Fri · Jul 3, 2026", data["date"], 1)

    return html, data["_debug"]


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("[aw_live] " + (fmt % args) + "\n")

    def _send(self, body, ctype, code=200):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            with open(TPL, encoding="utf-8") as f:
                tpl = f.read()
            try:
                html, dbg = render(tpl)
                sys.stderr.write("[aw_live] live data: %s\n" % json.dumps(dbg, ensure_ascii=False))
            except Exception as e:
                import traceback
                sys.stderr.write("[aw_live] FALLBACK to demo (aw-server error): %r\n" % e)
                traceback.print_exc()
                html = tpl
            self._send(html, "text/html; charset=utf-8")
        elif path == "/support.js":
            try:
                with open(SUPPORT, "rb") as f:
                    self._send(f.read(), "application/javascript; charset=utf-8")
            except FileNotFoundError:
                self._send("// not found", "application/javascript", 404)
        else:
            self._send("not found", "text/plain", 404)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


if __name__ == "__main__":
    srv = Server((HOST, PORT), Handler)
    sys.stderr.write(f"[aw_live] QuantWatch live-bridge on http://{HOST}:{PORT}  (aw-server={AW})\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()
