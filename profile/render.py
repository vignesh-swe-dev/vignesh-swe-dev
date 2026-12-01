#!/usr/bin/env python3
"""Animated GitHub profile README generator.

Writes every card into profile/cards/ plus README.md.
  python profile/render.py              # live data if GITHUB_TOKEN is set, else SAMPLE data
  STATIC=1 python profile/render.py     # final frame only, no animation
Edit profile/config.json to change any text.
"""
import base64, colorsys, datetime as dt, html, io, json, math, os, random, re, sys
import urllib.request
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "cards"
CFG = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
ICONS = json.loads((HERE / "icons.json").read_text(encoding="utf-8"))
STATIC = os.environ.get("STATIC") == "1"
USER = CFG["username"]

BG, BORDER, TEXT, MUTED = "#0F1012", "#26292E", "#F3EEE6", "#A29C94"
TANG, BUTTER, SAGE, BLUSH = "#FF8A3D", "#FFD45C", "#8FD694", "#FF9EB1"
HEAT = ["#1C1E22", "#2E4429", "#4C7A38", "#8FD694", "#FFD45C", "#FF8A3D"]
INK, PANEL = "#17130F", "#1C1E22"
ACCENTS = [TANG, BLUSH, SAGE, BUTTER]

FONT_FILES = {
    "b5": "bricolage-grotesque-latin-500-normal.woff",
    "b7": "bricolage-grotesque-latin-700-normal.woff",
    "b8": "bricolage-grotesque-latin-800-normal.woff",
    "m": "fragment-mono-latin-400-normal.woff",
}


# ───────────────────────────── fonts ─────────────────────────────
class Font:
    def __init__(self, key):
        self.key = key
        self.path = HERE / "fonts" / FONT_FILES[key]
        f = TTFont(self.path)
        self.cmap = f.getBestCmap()
        self.hmtx = f["hmtx"]
        self.upm = f["head"].unitsPerEm

    def width(self, s, size, spacing=0):
        total = 0
        for ch in s:
            glyph = self.cmap.get(ord(ch), ".notdef")
            total += self.hmtx[glyph][0]
        return total * size / self.upm + spacing * len(s)

    def data_uri(self, chars):
        opts = subset.Options()
        opts.flavor = "woff"
        opts.layout_features = []          # no kerning, so hmtx widths are exact
        opts.notdef_outline = True
        f = TTFont(self.path, recalcTimestamp=False)
        s = subset.Subsetter(opts)
        s.populate(text="".join(sorted(chars)) or " ")
        s.subset(f)
        f.flavor = "woff"
        buf = io.BytesIO()
        f.save(buf)
        return "data:font/woff;base64," + base64.b64encode(buf.getvalue()).decode()


FONTS = {k: Font(k) for k in FONT_FILES}


# ───────────────────────────── helpers ─────────────────────────────
def esc(s):
    return html.escape(str(s), quote=True)


def n(v):
    return f"{v:.2f}".rstrip("0").rstrip(".")


def mix(a, b, t):
    a = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(a, b))


def shade(c, k):
    return mix(c, "#000000", k)


def fmt(v):
    if v >= 10000:
        return f"{v / 1000:.1f}k"
    return f"{v:,}"


def day(d, year=False):
    d = dt.date.fromisoformat(d)
    return f"{d:%b} {d.day}" + (f", {d.year}" if year else "")


class Card:
    def __init__(self, w, h, label, bg=True):
        self.w, self.h, self.label = w, h, label
        self.chars = {k: set() for k in FONTS}
        self.css, self.defs, self.body = [], [], []
        self.uid = 0
        if bg:
            self.add(f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="18" fill="{BG}" stroke="{BORDER}" stroke-width="2"/>')

    def add(self, s):
        self.body.append(s)

    def id(self, p="i"):
        self.uid += 1
        return f"{p}{self.uid}"

    def text(self, x, y, s, size, font="b5", fill=TEXT, anchor="start", extra="", spacing=0, maxw=None):
        s = str(s)
        if maxw:
            w = FONTS[font].width(s, size, spacing)
            if w > maxw:
                size = size * maxw / w
        missing = [c for c in s if ord(c) not in FONTS[font].cmap]
        if missing:
            print(f"  warning: font {font} lacks {missing!r} ({self.label})", file=sys.stderr)
        self.chars[font].update(s)
        sp = f' letter-spacing="{spacing}"' if spacing else ""
        an = f' text-anchor="{anchor}"' if anchor != "start" else ""
        return f'<text x="{n(x)}" y="{n(y)}" class="{font}" font-size="{n(size)}" fill="{fill}"{an}{sp} {extra}>{esc(s)}</text>'

    def t(self, *a, **k):
        self.add(self.text(*a, **k))

    def anim(self, selector, frames, dur, easing="linear", delay=0, count="infinite", fill="both"):
        """CSS keyframe animation. The element's un-animated state must be the final frame."""
        if STATIC:
            return
        name = self.id("k")
        body = "".join(f"{n(p)}%{{{c}}}" for p, c in frames)
        self.css.append(f"@keyframes {name}{{{body}}}")
        self.css.append(f"{selector}{{animation:{name} {n(dur)}s {easing} {n(delay)}s {count} {fill}}}")

    def motion(self, moving, still):
        """SMIL content with a still twin for reduced-motion and STATIC mode."""
        if STATIC:
            self.add(still)
        else:
            self.add(f'<g class="mv">{moving}</g><g class="st">{still}</g>')

    def icon(self, slug, x, y, size, fill=None, extra=""):
        ic = ICONS[slug]
        fill = fill or brand(slug)
        k = size / 24
        return f'<path transform="translate({n(x)} {n(y)}) scale({n(k)})" d="{ic["path"]}" fill="{fill}" {extra}/>'

    def sample_chip(self, data, x=None, y=14):
        if not data["sample"]:
            return
        label = "SAMPLE DATA"
        w = FONTS["m"].width(label, 12) + 18
        x = self.w - w - 16 if x is None else x
        self.add(f'<rect x="{n(x)}" y="{y}" width="{n(w)}" height="22" rx="11" fill="{BG}" stroke="{BUTTER}" stroke-dasharray="4 3"/>')
        self.t(x + 9, y + 15, label, 12, "m", BUTTER)

    def save(self, name):
        faces, classes = [], []
        for k, font in FONTS.items():
            if self.chars[k]:
                faces.append(f"@font-face{{font-family:F{k};src:url({font.data_uri(self.chars[k])}) format('woff')}}")
                classes.append(f".{k}{{font-family:F{k},{'monospace' if k == 'm' else 'sans-serif'};font-kerning:none;font-variant-ligatures:none;white-space:pre}}")
        motion_css = (".st{display:none}"
                      "@media (prefers-reduced-motion:reduce){*{animation:none!important}.mv{display:none}.st{display:inline}}")
        css = "".join(faces + classes + self.css) + motion_css
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}" '
               f'role="img" aria-label="{esc(self.label)}"><title>{esc(self.label)}</title><style>{css}</style>'
               f'<defs>{"".join(self.defs)}</defs>{"".join(self.body)}</svg>')
        (OUT / f"{name}.svg").write_text(svg, encoding="utf-8")
        print(f"  {name}.svg  {len(svg) / 1024:.0f} KB")


def brand(slug):
    """Brand colour; very light colours are darkened and very dark ones are left for light surfaces."""
    c = "#" + ICONS[slug]["hex"]
    r, g, b = (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    if lum > 0.55:
        c = shade(c, 0.28 if lum > 0.75 else 0.2)
    return c


def wrap(s, font, size, maxw):
    lines, cur = [], ""
    for word in s.split():
        trial = (cur + " " + word).strip()
        if cur and FONTS[font].width(trial, size) > maxw:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + ([cur] if cur else [])


# ───────────────────────────── data ─────────────────────────────
def http(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "profile-cards", **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def gql(token, query, variables):
    raw = http("https://api.github.com/graphql",
               json.dumps({"query": query, "variables": variables}).encode(),
               {"Authorization": f"bearer {token}", "Content-Type": "application/json"})
    res = json.loads(raw)
    if res.get("errors") or not res.get("data", {}).get("user"):
        raise RuntimeError(f"GraphQL error: {res.get('errors') or 'user not found'}")
    return res["data"]["user"]


Q_USER = """query($login:String!,$cursor:String){user(login:$login){
 createdAt followers{totalCount} pullRequests{totalCount} issues{totalCount}
 repositoriesContributedTo(first:1,contributionTypes:[COMMIT,ISSUE,PULL_REQUEST,REPOSITORY]){totalCount}
 repositories(first:100,after:$cursor,ownerAffiliations:OWNER,isFork:false,privacy:PUBLIC){
  totalCount pageInfo{hasNextPage endCursor}
  nodes{stargazerCount languages(first:10,orderBy:{field:SIZE,direction:DESC}){edges{size node{name color}}}}}}}"""

Q_YEAR = """query($login:String!,$from:DateTime!,$to:DateTime!){user(login:$login){
 contributionsCollection(from:$from,to:$to){totalCommitContributions
  contributionCalendar{weeks{contributionDays{date contributionCount}}}}}}"""


def fetch_live(token):
    today = dt.datetime.now(dt.timezone.utc).date()
    cursor, stars, langs, first = None, 0, {}, None
    while True:
        u = gql(token, Q_USER, {"login": USER, "cursor": cursor})
        first = first or u
        for repo in u["repositories"]["nodes"]:
            stars += repo["stargazerCount"]
            for e in repo["languages"]["edges"]:
                name = e["node"]["name"]
                size, color = langs.get(name, (0, e["node"]["color"] or MUTED))
                langs[name] = (size + e["size"], color)
        page = u["repositories"]["pageInfo"]
        if not page["hasNextPage"]:
            break
        cursor = page["endCursor"]
    created = first["createdAt"][:10]
    days, commits = {}, 0
    for year in range(int(created[:4]), today.year + 1):
        c = gql(token, Q_YEAR, {"login": USER, "from": f"{year}-01-01T00:00:00Z",
                                "to": f"{year}-12-31T23:59:59Z"})["contributionsCollection"]
        commits += c["totalCommitContributions"]
        for w in c["contributionCalendar"]["weeks"]:
            for d in w["contributionDays"]:
                if d["date"] <= today.isoformat():
                    days[d["date"]] = d["contributionCount"]
    return {
        "sample": False, "created": created, "days": sorted(days.items()), "commits": commits,
        "prs": first["pullRequests"]["totalCount"], "issues": first["issues"]["totalCount"],
        "stars": stars, "followers": first["followers"]["totalCount"],
        "repos": first["repositories"]["totalCount"],
        "contributed": first["repositoriesContributedTo"]["totalCount"],
        "langs": sorted(((k, v[0], v[1]) for k, v in langs.items()), key=lambda x: -x[1]),
    }


def sample_data():
    rnd = random.Random(7)
    today = dt.datetime.now(dt.timezone.utc).date()
    start = today - dt.timedelta(days=500)
    days = []
    for i in range(501):
        d = start + dt.timedelta(days=i)
        v = 0 if rnd.random() < 0.38 else int(rnd.expovariate(1 / 3.2)) + 1
        if i > 488:
            v = max(v, 1)
        days.append((d.isoformat(), v))
    total = sum(v for _, v in days)
    return {"sample": True, "created": start.isoformat(), "days": days, "commits": int(total * 0.8),
            "prs": 24, "issues": 11, "stars": 14, "followers": 18, "repos": 22, "contributed": 6,
            "langs": [("JavaScript", 52000, "#F1E05A"), ("TypeScript", 31000, "#3178C6"), ("Python", 14000, "#3572A5"),
                      ("CSS", 9000, "#663399"), ("HTML", 5000, "#E34C26"), ("Shell", 900, "#89E051")]}


def parse_achievements(page):
    found = {}
    parts = re.split(r'alt="Achievement: ', page)
    for chunk in parts[1:]:
        name = html.unescape(chunk.split('"', 1)[0]).strip()
        m = re.search(r'achievement-tier-label[^>]*>\s*x(\d+)', chunk[:900])
        found[name] = max(found.get(name, 1), int(m.group(1)) if m else 1)
    return list(found.items())


def get_achievements(sample):
    if sample:
        return [("Pull Shark", 2), ("Quickdraw", 1), ("YOLO", 1), ("Pair Extraordinaire", 3), ("Starstruck", 1)]
    try:
        return parse_achievements(http(f"https://github.com/{USER}?tab=achievements").decode("utf-8", "replace"))
    except Exception as e:
        print(f"  achievements unavailable: {e}", file=sys.stderr)
        return None


def get_avatar(offline):
    own = HERE / "avatar.jpg"              # a picture you supply wins over the GitHub photo
    if own.exists():
        im = Image.open(own).convert("RGB")
        side = min(im.size)
        return im.crop((0, 0, side, side)).resize((400, 400), Image.LANCZOS), False
    if not offline:
        try:
            im = Image.open(io.BytesIO(http(f"https://avatars.githubusercontent.com/{USER}?s=460"))).convert("RGB")
            side = min(im.size)
            return im.crop((0, 0, side, side)).resize((300, 300)), False
        except Exception as e:
            print(f"  avatar unavailable: {e}", file=sys.stderr)
    # placeholder: initials on a warm gradient, labelled as a sample
    im = Image.new("RGB", (300, 300))
    d = ImageDraw.Draw(im)
    for y in range(300):
        d.line([(0, y), (300, y)], fill=mix(TANG, SAGE, y / 299))
    initials = "".join(w[0] for w in CFG["name"].split()[:2]).upper()
    d.text((150, 135), initials, font=ImageFont.truetype(str(FONTS["b8"].path), 130), fill=BG, anchor="mm")
    d.text((150, 232), "sample avatar", font=ImageFont.truetype(str(FONTS["m"].path), 22), fill=BG, anchor="mm")
    return im, True


def streaks(days):
    best = (0, None, None)
    run, start = 0, None
    for d, v in days:
        if v:
            start = start if run else d
            run += 1
            if run > best[0]:
                best = (run, start, d)
        else:
            run = 0
    i = len(days) - 1
    if i >= 0 and days[i][1] == 0:     # today may still be in progress
        i -= 1
    end, cur, first = None, 0, None
    while i >= 0 and days[i][1]:
        end = end or days[i][0]
        first = days[i][0]
        cur += 1
        i -= 1
    return (cur, first, end), best


# ───────────────────────────── 1. header ─────────────────────────────
def card_header(data, avatar, sample_avatar):
    W, H = 1280, 520
    c = Card(W, H, f"{CFG['name']} — {CFG['roles'][0]}")
    cx, cy, R = 290, 260, 134
    buf = io.BytesIO()
    avatar.save(buf, "JPEG", quality=84)
    uri = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    c.defs.append(f'<clipPath id="face"><circle cx="{cx}" cy="{cy}" r="{R}"/></clipPath>'
                  f'<linearGradient id="ring" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{TANG}"/>'
                  f'<stop offset=".5" stop-color="{BUTTER}"/><stop offset="1" stop-color="{SAGE}"/></linearGradient>'
                  f'<linearGradient id="scan" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/>'
                  f'<stop offset=".5" stop-color="#fff" stop-opacity=".65"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>')

    # halo: 52 weekly bars
    vals = [v for _, v in data["days"]][-364:]
    vals = [0] * (364 - len(vals)) + vals
    weeks = [sum(vals[i * 7:i * 7 + 7]) for i in range(52)]
    top = max(weeks) or 1
    for i, v in enumerate(weeks):
        level = 0 if not v else 1 + min(4, int(v / top * 4.999))
        length = 6 + 28 * v / top
        c.add(f'<g transform="rotate({n(i * 360 / 52)} {cx} {cy})"><rect class="h{i % 13}" x="{cx - 3}" y="{n(cy - 160 - length)}" '
              f'width="6" height="{n(length)}" rx="3" fill="{HEAT[level] if level else "#2A2D33"}"/></g>')
    for j in range(13):
        c.anim(f".h{j}", [(0, "opacity:.45"), (50, "opacity:1"), (100, "opacity:.45")], 3.25, "ease-in-out", j * 0.25)

    # orbit
    orb = 214
    c.add(f'<circle cx="{cx}" cy="{cy}" r="{orb}" fill="none" stroke="{BORDER}" stroke-width="1.5" stroke-dasharray="4 8"/>')
    logos = ["javascript", "typescript", "react", "nodedotjs", "python", "mongodb", "mysql", "googlegemini"]
    path = f"M {cx + orb} {cy} a {orb} {orb} 0 1 1 {-2 * orb} 0 a {orb} {orb} 0 1 1 {2 * orb} 0"
    moving, still = [], []
    for i, s in enumerate(logos):
        body = f'<circle r="22" fill="{TEXT}" stroke="{BORDER}" stroke-width="2"/>' + c.icon(s, -13, -13, 26)
        moving.append(f'<g>{body}<animateMotion dur="36s" begin="-{n(i * 36 / 8)}s" repeatCount="indefinite" path="{path}"/></g>')
        a = i * math.pi / 4
        still.append(f'<g transform="translate({n(cx + orb * math.cos(a))} {n(cy + orb * math.sin(a))})">{body}</g>')
    c.motion("".join(moving), "".join(still))

    # spinning ring
    c.add(f'<circle class="spin" cx="{cx}" cy="{cy}" r="{R + 11}" fill="none" stroke="url(#ring)" stroke-width="7"/>')
    c.css.append(f".spin{{transform-origin:{cx}px {cy}px}}")
    c.anim(".spin", [(0, "transform:rotate(0deg)"), (100, "transform:rotate(360deg)")], 8)
    c.add(f'<circle cx="{cx}" cy="{cy}" r="{R}" fill="{PANEL}"/>')

    # photo + tiles
    c.add(f'<image class="photo" href="{uri}" x="{cx - R}" y="{cy - R}" width="{2 * R}" height="{2 * R}" clip-path="url(#face)"/>')
    if not STATIC:
        step = R * math.sqrt(math.pi / 450)
        small = avatar.resize((int(2 * R / step) + 1,) * 2, Image.LANCZOS)
        rnd = random.Random(3)
        tiles = []
        cols = small.size[0]
        for gy in range(cols):
            for gx in range(cols):
                x, y = cx - R + gx * step, cy - R + gy * step
                if math.hypot(x + step / 2 - cx, y + step / 2 - cy) > R:
                    continue
                color = "#%02X%02X%02X" % small.getpixel((gx, gy))
                ang, dist = rnd.uniform(0, 2 * math.pi), rnd.uniform(60, 190)
                tiles.append(f'<rect class="tl d{rnd.randrange(6)}" x="{n(x)}" y="{n(y)}" width="{n(step + .4)}" height="{n(step + .4)}" '
                             f'fill="{color}" style="--dx:{n(dist * math.cos(ang))}px;--dy:{n(dist * math.sin(ang))}px;--r:{rnd.randrange(-220, 220)}deg"/>')
        c.add("".join(tiles))
        c.css.append(".tl{opacity:0;transform-box:fill-box;transform-origin:center}")
        away = "transform:translate(var(--dx),var(--dy)) rotate(var(--r)) scale(.4);opacity:0"
        home = "transform:translate(0px,0px) rotate(0deg) scale(1)"
        for j in range(6):
            a = j * 1.5
            c.anim(f".d{j}", [(0, away), (2 + a, away), (18 + a, home + ";opacity:1"), (31, home + ";opacity:1"),
                              (37, home + ";opacity:0"), (81, home + ";opacity:0"), (84, home + ";opacity:1"),
                              (88 + a / 2, home + ";opacity:1"), (100, away)], 14, "cubic-bezier(.3,.7,.3,1)")
        c.anim(".photo", [(0, "opacity:0"), (29, "opacity:0"), (36, "opacity:1"), (80, "opacity:1"),
                          (85, "opacity:0"), (100, "opacity:0")], 14)
        c.add(f'<g clip-path="url(#face)"><rect class="scan" x="{cx - R}" y="{cy - R - 70}" width="{2 * R}" height="60" fill="url(#scan)" opacity="0"/></g>')
        c.anim(".scan", [(0, "transform:translateY(0px);opacity:0"), (42, "transform:translateY(0px);opacity:0"),
                         (43, "transform:translateY(0px);opacity:1"), (56, f"transform:translateY({2 * R + 80}px);opacity:1"),
                         (57, f"transform:translateY({2 * R + 80}px);opacity:0"), (100, "transform:translateY(0px);opacity:0")], 14)

    # status bubble
    status = CFG["status"]
    sw = FONTS["m"].width(status, 15) + 44
    bx, by = cx + 56, cy + 104
    c.add(f'<g class="bob"><rect x="{bx}" y="{by}" width="{n(sw)}" height="34" rx="17" fill="{TEXT}" stroke="{BG}" stroke-width="3"/>'
          f'<circle class="dot" cx="{bx + 18}" cy="{by + 17}" r="6" fill="#3FA34D"/>'
          + c.text(bx + 30, by + 22, status, 15, "m", INK) + "</g>")
    c.anim(".bob", [(0, "transform:translateY(0px)"), (50, "transform:translateY(-6px)"), (100, "transform:translateY(0px)")], 3, "ease-in-out")
    c.anim(".dot", [(0, "opacity:1"), (50, "opacity:.35"), (100, "opacity:1")], 1.6)

    # right column
    X = 580
    c.t(X, 82, "~/github $ whoami", 20, "m", SAGE)
    c.t(X - 3, 162, CFG["name"], 70, "b8", maxw=660)
    roles, size = CFG["roles"], 26
    adv = FONTS["m"].width("M", size)
    total = 14.0
    slot = total / len(roles)
    moving, still = [], []
    for i, role in enumerate(roles):
        L = len(role)
        events = [(0.0, 0)]
        t0 = i * slot
        for k in range(1, L + 1):
            events.append((t0 + k * slot * 0.45 / L, k))
        for k in range(L - 1, -1, -1):
            events.append((t0 + slot * 0.82 + (L - k) * slot * 0.17 / L, k))
        keys = ";".join(f"{t / total:.5f}" for t, _ in events)
        widths = ";".join(n(k * adv) for _, k in events)
        xs = ";".join(n(X + k * adv + 2) for _, k in events)
        show = ";".join("1" if t0 <= t < t0 + slot else "0" for t, _ in [(0, 0), (t0, 0), (t0 + slot - .001, 0)])
        c.defs.append(f'<clipPath id="ty{i}"><rect x="{X}" y="188" width="0" height="40">'
                      f'<animate attributeName="width" values="{widths}" keyTimes="{keys}" calcMode="discrete" dur="{total}s" repeatCount="indefinite"/></rect></clipPath>')
        # cursor only visible during this role's time slot
        vis_t = [0, t0 / total, min(1, (t0 + slot) / total)]
        vis_v = ["hidden", "visible", "hidden"]
        if i == 0:
            vis_t, vis_v = vis_t[1:], vis_v[1:]
        if i == len(roles) - 1:
            vis_t, vis_v = vis_t[:-1], vis_v[:-1]
        cursor = (f'<rect x="{X}" y="192" width="13" height="30" fill="{TANG}" visibility="hidden">'
                  f'<animate attributeName="x" values="{xs}" keyTimes="{keys}" calcMode="discrete" dur="{total}s" repeatCount="indefinite"/>'
                  f'<animate attributeName="visibility" values="{";".join(vis_v)}" keyTimes="{";".join(f"{v:.5f}" for v in vis_t)}" '
                  f'calcMode="discrete" dur="{total}s" repeatCount="indefinite"/></rect>')
        moving.append(f'<g clip-path="url(#ty{i})">{c.text(X, 217, role, size, "m")}</g>{cursor}')
    still.append(c.text(X, 217, roles[0], size, "m") + f'<rect x="{n(X + len(roles[0]) * adv + 4)}" y="192" width="13" height="30" fill="{TANG}"/>')
    c.motion("".join(moving), "".join(still))

    third = ("book", "Learning: " + CFG["learning"]) if CFG.get("learning") else ("target", CFG["goal"])
    lines = [("pin", CFG["location"], TANG), ("cap", CFG["college"], BUTTER), (third[0], third[1], SAGE)]
    glyphs = {
        "pin": '<path d="M10 1a7 7 0 0 1 7 7c0 5-7 11-7 11S3 13 3 8a7 7 0 0 1 7-7z"/><circle cx="10" cy="8" r="2.5"/>',
        "cap": '<path d="M1 7l9-4 9 4-9 4z"/><path d="M5 9.5V14c3 2.500 7 2.500 10 0V9.500M19 7v6"/>',
        "book": '<path d="M10 4C7 2 4 2 2 3v13c2-1 5-1 8 1 3-2 6-2 8-1V3c-2-1-5-1-8 1zM10 4v13"/>',
        "target": '<circle cx="10" cy="10" r="8.500"/><circle cx="10" cy="10" r="4.500"/><circle cx="10" cy="10" r="1"/>',
    }
    for i, (g, s, col) in enumerate(lines):
        y = 268 + i * 38
        c.add(f'<g transform="translate({X} {y - 16})" fill="none" stroke="{col}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round">{glyphs[g]}</g>')
        c.t(X + 32, y, s, 20, "b5", MUTED, maxw=630)
    year = sum(v for _, v in data["days"][-365:])
    stats = [("followers", data["followers"]), ("stars", data["stars"]), ("repos", data["repos"]), ("contributions / yr", year)]
    for i, (label, v) in enumerate(stats):
        x = X + i * 160
        c.add(f'<rect x="{x}" y="390" width="148" height="88" rx="12" fill="{PANEL}" stroke="{BORDER}"/>')
        c.t(x + 16, 434, fmt(v), 34, "b8", ACCENTS[i], maxw=120)
        c.t(x + 16, 461, label, 12.5, "m", MUTED, maxw=122)
    if data["sample"] or sample_avatar:
        c.sample_chip({"sample": True})
    c.save("header")


# ───────────────────────────── 2. chat ─────────────────────────────
def card_chat(avatar):
    msgs = []
    for q, a in CFG["chat"]:
        msgs += [(False, q), (True, a)]
    boxes, y = [], 112
    for mine, s in msgs:
        lines = wrap(s, "b5", 22, 760)
        w = max(FONTS["b5"].width(l, 22) for l in lines) + 44
        h = 24 + 30 * len(lines)
        boxes.append((mine, lines, y, w, h))
        y += h + 16
    W, H = 1280, y + 16
    c = Card(W, H, f"Chat: about {CFG['name']}")
    buf = io.BytesIO()
    avatar.resize((96, 96), Image.LANCZOS).save(buf, "JPEG", quality=85)
    uri = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    c.defs.append('<clipPath id="mini"><circle cx="62" cy="48" r="28"/></clipPath>')
    c.add(f'<path d="M2 92V20A18 18 0 0 1 20 2H1260a18 18 0 0 1 18 18V92z" fill="{PANEL}"/><line x1="2" y1="92" x2="1278" y2="92" stroke="{BORDER}" stroke-width="2"/>')
    c.add(f'<image href="{uri}" x="34" y="20" width="56" height="56" clip-path="url(#mini)"/>'
          f'<circle class="on" cx="83" cy="68" r="8" fill="#3FA34D" stroke="{PANEL}" stroke-width="3"/>')
    c.anim(".on", [(0, "opacity:1"), (50, "opacity:.4"), (100, "opacity:1")], 2)
    c.t(106, 44, CFG["name"], 26, "b7")
    c.t(106, 72, "online · usually replies in a commit", 16, "m", MUTED)
    c.t(1246, 55, "about.chat", 16, "m", MUTED, anchor="end")
    T = 22
    for i, (mine, lines, y, w, h) in enumerate(boxes):
        x = W - 34 - w if mine else 34
        fill, ink = (TANG, INK) if mine else ("#2A2D33", TEXT)
        tail = (f'M{n(x + w - 20)} {y + h}h26q-12-6-10-20z' if mine else f'M{x + 20} {y + h}h-26q12-6 10-20z')
        s = f'<g class="msg{i}"><rect x="{n(x)}" y="{y}" width="{n(w)}" height="{h}" rx="20" fill="{fill}"/><path d="{tail}" fill="{fill}"/>'
        s += "".join(c.text(x + 22, y + 34 + j * 30, line, 22, "b5", ink) for j, line in enumerate(lines))
        c.add(s + "</g>")
        start = (0.5 + i * (16.5 / max(1, len(boxes) - 1)))
        on = (start + 1.0) / T * 100
        c.css.append(f".msg{i}{{transform-box:fill-box;transform-origin:{'right' if mine else 'left'} bottom}}")
        c.anim(f".msg{i}", [(0, "opacity:0;transform:scale(.7)"), (on - .1, "opacity:0;transform:scale(.7)"),
                          (on + 1.4, "opacity:1;transform:scale(1.03)"), (on + 2.2, "opacity:1;transform:scale(1)"),
                          (96, "opacity:1;transform:scale(1)"), (99, "opacity:0;transform:scale(1)"), (100, "opacity:0;transform:scale(.7)")], T)
        if STATIC:
            continue
        dx = W - 34 - 92 if mine else 34
        dots = f'<g class="ty{i}" opacity="0"><rect x="{dx}" y="{y}" width="92" height="44" rx="22" fill="{fill}"/>'
        dots += "".join(f'<circle class="p{k}" cx="{dx + 26 + k * 20}" cy="{y + 22}" r="6" fill="{ink}"/>' for k in range(3))
        c.add(dots + "</g>")
        a = start / T * 100
        c.anim(f".ty{i}", [(0, "opacity:0"), (a - .1, "opacity:0"), (a, "opacity:1"), (on - .2, "opacity:1"), (on, "opacity:0"), (100, "opacity:0")], T)
    for k in range(3):
        c.anim(f".p{k}", [(0, "transform:translateY(0px)"), (25, "transform:translateY(-7px)"), (50, "transform:translateY(0px)"), (100, "transform:translateY(0px)")], .9, "ease-in-out", k * .15)
    c.save("about")


# ───────────────────────────── 3. tech stack ─────────────────────────────
def card_stack():
    rings = CFG["stack"]
    W, gap = 1280, 232
    H = 70 + gap * len(rings) + 20
    total = sum(len(r["tools"]) for r in rings)
    c = Card(W, H, "Tech stack: " + ", ".join(t[0] for r in rings for t in r["tools"]))
    c.t(40, 50, "Tech Stack", 32, "b8")
    c.t(W - 40, 48, f"{total} tools in orbit", 16, "m", MUTED, anchor="end")
    c.defs.append('<radialGradient id="ball" cx=".38" cy=".32" r=".75"><stop offset="0" stop-color="#FFFFFF"/>'
                  '<stop offset=".55" stop-color="#EDE6DA"/><stop offset="1" stop-color="#B7AD9E"/></radialGradient>'
                  '<radialGradient id="rim"><stop offset=".72" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".38"/></radialGradient>'
                  '<radialGradient id="shadow"><stop offset="0" stop-color="#000" stop-opacity=".75"/><stop offset="1" stop-color="#000" stop-opacity="0"/></radialGradient>')
    rx, ry, STEPS = 530, 52, 48
    for k, ring in enumerate(rings):
        cx, cy = 640, 168 + k * gap
        tilt = math.radians(-2.5 if k % 2 == 0 else 2.5)
        direction = 1 if k % 2 == 0 else -1
        ct, st = math.cos(tilt), math.sin(tilt)

        def pos(theta):
            x, y = rx * math.cos(theta), ry * math.sin(theta)
            d = (math.sin(theta) + 1) / 2
            return cx + x * ct - y * st, cy + x * st + y * ct, .62 + .5 * d, .5 + .5 * d

        def half(sign):
            edge = 0 if sign < 0 else -.8
            pts = [(-700, edge), (700, edge), (700, sign * 200), (-700, sign * 200)]
            return " ".join(f"{n(cx + x * ct - y * st)},{n(cy + x * st + y * ct)}" for x, y in pts)

        c.defs.append(f'<clipPath id="bk{k}"><polygon points="{half(-1)}"/></clipPath><clipPath id="fr{k}"><polygon points="{half(1)}"/></clipPath>')
        ell = f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" transform="rotate({n(math.degrees(tilt))} {cx} {cy})" fill="none" stroke="{ring["color"]}"'
        c.add(ell + ' stroke-width="1.5" stroke-opacity=".28" stroke-dasharray="3 7"/>')
        c.t(cx, cy - 96, ring["title"], 18, "m", ring["color"], anchor="middle")
        back, front, still = [], [], []
        count = len(ring["tools"])
        for i, tool in enumerate(ring["tools"]):
            label, slug = tool[0], tool[1]
            sid = f"s{k}_{i}"
            sym = (f'<g id="{sid}"><title>{esc(label)}</title><ellipse cx="0" cy="38" rx="28" ry="7" fill="url(#shadow)"/>'
                   '<circle r="34" fill="url(#ball)"/><circle r="34" fill="url(#rim)"/>')
            if slug:
                sym += c.icon(slug, -18, -18, 36)
            else:
                short = tool[2]
                sym += c.text(0, 6, short, 19, "b8", INK, anchor="middle", maxw=50)
            sym += '<ellipse cx="-12" cy="-19" rx="11" ry="6" transform="rotate(-32 -12 -19)" fill="#fff" opacity=".75"/></g>'
            c.defs.append(sym)
            base = 2 * math.pi * i / count + k * .3
            ps = [pos(base + direction * 2 * math.pi * s / STEPS) for s in range(STEPS + 1)]
            tr = ";".join(f"{x:.1f},{y:.1f}" for x, y, _, _ in ps)
            sc = ";".join(f"{s:.3f}" for _, _, s, _ in ps)
            op = ";".join(f"{o:.2f}" for _, _, _, o in ps)
            dur = 26 + 3 * k
            g = (f'<g><animateTransform attributeName="transform" type="translate" values="{tr}" dur="{dur}s" repeatCount="indefinite"/>'
                 f'<g><animateTransform attributeName="transform" type="scale" values="{sc}" dur="{dur}s" repeatCount="indefinite"/>'
                 f'<animate attributeName="opacity" values="{op}" dur="{dur}s" repeatCount="indefinite"/><use href="#{sid}"/></g></g>')
            back.append(g)
            front.append(g)
            x, y, s, o = pos(base)
            still.append((math.sin(base), f'<g transform="translate({n(x)} {n(y)}) scale({n(s)})" opacity="{n(o)}"><use href="#{sid}"/></g>'))
        c.motion(f'<g clip-path="url(#bk{k})">{"".join(back)}</g><g clip-path="url(#fr{k})">{"".join(front)}</g>',
                 "".join(s for _, s in sorted(still)))
    c.save("stack")


# ───────────────────────────── 4. stats + languages ─────────────────────────────
def rank_of(d):
    parts = [(d["commits"], 250, 2), (d["prs"], 50, 3), (d["issues"], 25, 1), (d["stars"], 50, 4), (d["followers"], 25, 1)]
    score = sum(w * (1 - 2 ** (-v / med)) for v, med, w in parts) / sum(w for _, _, w in parts)
    for limit, label in [(.85, "S"), (.70, "A+"), (.55, "A"), (.40, "A-"), (.25, "B+")]:
        if score >= limit:
            return label
    return "B"


def card_stats(data):
    c = Card(630, 400, "GitHub stats")
    c.t(30, 46, "GitHub Stats", 28, "b8")
    c.t(30, 70, "all time · log scale", 13, "m", MUTED)
    items = [("commits", data["commits"], TANG), ("PRs", data["prs"], BUTTER), ("issues", data["issues"], SAGE),
             ("stars", data["stars"], BLUSH), ("contrib to", data["contributed"], TANG)]
    top = max(v for _, v, _ in items) or 1
    floor = 330
    c.add(f'<path d="M24 {floor}H404l30-18H54z" fill="{PANEL}" stroke="{BORDER}"/>')
    for i, (label, v, col) in enumerate(items):
        x = 40 + i * 76
        h = 8 + 180 * math.log10(v + 1) / math.log10(top + 1)
        y = floor - 6 - h
        c.add(f'<g class="bar{i}"><rect x="{x}" y="{n(y)}" width="44" height="{n(h)}" fill="{col}"/>'
              f'<path d="M{x + 44} {n(y)}l16-10v{n(h)}l-16 10z" fill="{shade(col, .38)}"/>'
              f'<path d="M{x} {n(y)}l16-10h44l-16 10z" fill="{mix(col, "#FFFFFF", .35)}"/></g>')
        c.css.append(f".bar{i}{{transform-origin:0px {floor - 6}px}}")
        c.anim(f".bar{i}", [(0, "transform:scaleY(.01)"), (3 + i * 3, "transform:scaleY(.01)"), (17 + i * 3, "transform:scaleY(1.06)"),
                            (21 + i * 3, "transform:scaleY(1)"), (94, "transform:scaleY(1)"), (100, "transform:scaleY(.01)")], 9, "ease-out")
        c.add(f'<g class="val{i}">' + c.text(x + 28, y - 18, fmt(v), 19, "b8", anchor="middle", maxw=66) + "</g>")
        c.css.append(f".val{i}{{transform-box:fill-box;transform-origin:center bottom}}")
        c.anim(f".val{i}", [(0, "opacity:0;transform:scale(.2)"), (19 + i * 3, "opacity:0;transform:scale(.2)"), (24 + i * 3, "opacity:1;transform:scale(1.25)"),
                            (28 + i * 3, "opacity:1;transform:scale(1)"), (94, "opacity:1;transform:scale(1)"), (100, "opacity:0;transform:scale(1)")], 9, "ease-out")
        c.t(x + 22, 354, label, 12, "m", MUTED, anchor="middle", maxw=72)
    cx, cy = 534, 200
    c.defs.append('<linearGradient id="gold" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#FFF1B8"/><stop offset=".35" stop-color="#FFD45C"/>'
                  '<stop offset=".7" stop-color="#C98E1E"/><stop offset="1" stop-color="#FFE48A"/></linearGradient>')
    c.add(f'<ellipse cx="{cx}" cy="300" rx="52" ry="9" fill="#000" opacity=".5"/><g class="coin">'
          f'<circle cx="{cx + 6}" cy="{cy + 4}" r="68" fill="#8A5E0E"/><circle cx="{cx}" cy="{cy}" r="68" fill="url(#gold)"/>'
          f'<circle cx="{cx}" cy="{cy}" r="55" fill="none" stroke="#8A5E0E" stroke-width="2.500" stroke-dasharray="3 4"/>'
          + c.text(cx, cy + 20, rank_of(data), 58, "b8", "#5A3B05", anchor="middle") + "</g>")
    c.css.append(f".coin{{transform-origin:{cx}px {cy}px}}")
    c.anim(".coin", [(0, "transform:scaleX(1)"), (76, "transform:scaleX(1)"), (82, "transform:scaleX(.04)"), (88, "transform:scaleX(-1)"),
                     (88.01, "transform:scaleX(-1)"), (94, "transform:scaleX(-.04)"), (100, "transform:scaleX(1)")], 6, "ease-in-out")
    c.t(cx, 340, "rank", 14, "m", MUTED, anchor="middle")
    c.sample_chip(data, y=28)
    c.save("stats")


def card_langs(data):
    c = Card(630, 400, "Most used languages")
    c.t(30, 46, "Most Used Languages", 28, "b8")
    c.t(30, 70, "by bytes across public repos", 13, "m", MUTED)
    langs = data["langs"]
    total = sum(s for _, s, _ in langs)
    if not total:
        c.t(315, 220, "No language data yet", 24, "b7", MUTED, anchor="middle")
        c.save("languages")
        return
    items = [(name, s / total, col) for name, s, col in langs[:5]]
    rest = 1 - sum(p for _, p, _ in items)
    if rest > .0005:
        items.append(("Other", rest, MUTED))
    cx, cy, rx, ry, k, depth = 190, 205, 148, 90, .54, 34

    def pt(a, inner=False, dy=0):
        f = k if inner else 1
        return cx + rx * f * math.cos(a), cy + ry * f * math.sin(a) + dy

    def seq(a0, a1, inner=False, dy=0):
        m = max(2, int((a1 - a0) / .08) + 2)
        return [pt(a0 + (a1 - a0) * j / (m - 1), inner, dy) for j in range(m)]

    def poly(pts, fill):
        return f'<path d="M{"L".join(f"{x:.1f} {y:.1f}" for x, y in pts)}Z" fill="{fill}" stroke="{fill}" stroke-width=".6"/>'

    slices, a = [], -math.pi / 2
    for i, (name, p, col) in enumerate(items):
        a1 = a + p * 2 * math.pi
        slices.append((i, a, a1, col))
        a = a1
    for i, a0, a1, col in sorted(slices, key=lambda s: math.sin((s[1] + s[2]) / 2)):
        s = ""
        for lo, hi, inner in [(math.pi, 2 * math.pi, True), (-math.pi, 0, True), (0, math.pi, False), (2 * math.pi, 3 * math.pi, False)]:
            u, v = max(a0, lo), min(a1, hi)
            if v > u:
                s += poly(seq(u, v, inner) + seq(u, v, inner, depth)[::-1], shade(col, .55 if inner else .38))
        for edge in (a0, a1):
            if math.cos(edge) * (1 if edge == a0 else -1) != 0:
                s += poly([pt(edge), pt(edge, True), pt(edge, True, depth), pt(edge, False, depth)], shade(col, .48))
        s += poly(seq(a0, a1) + seq(a0, a1, True)[::-1], col)
        c.add(f'<g class="sl{i}">{s}</g>')
        on = 4 + i * 4
        frames = [(0, "opacity:0;transform:translateY(-90px)"), (on, "opacity:0;transform:translateY(-90px)"),
                  (on + 8, "opacity:1;transform:translateY(4px)"), (on + 11, "opacity:1;transform:translateY(0px)")]
        if i == 0:
            frames += [(42, "opacity:1;transform:translateY(0px)"), (50, "opacity:1;transform:translateY(-18px)"), (58, "opacity:1;transform:translateY(0px)"),
                       (68, "opacity:1;transform:translateY(0px)"), (76, "opacity:1;transform:translateY(-18px)"), (84, "opacity:1;transform:translateY(0px)")]
        frames += [(95, "opacity:1;transform:translateY(0px)"), (100, "opacity:0;transform:translateY(0px)")]
        c.anim(f".sl{i}", frames, 10, "ease-in-out")
    step = 40
    y0 = 218 - step * len(items) / 2 + 14
    for i, (name, p, col) in enumerate(items):
        y = y0 + i * step
        c.add(f'<rect x="374" y="{n(y - 13)}" width="15" height="15" rx="4" fill="{col}"/>')
        c.t(400, y, name, 18, "b7", maxw=130)
        c.t(600, y, f"{p * 100:.1f}%", 15, "m", MUTED, anchor="end")
    c.sample_chip(data, y=14, x=490)
    c.save("languages")


# ───────────────────────────── 5. streak ─────────────────────────────
def card_streak(data):
    c = Card(1280, 280, "Contribution streak")
    (cur, c0, c1), (best, b0, b1) = streaks(data["days"])
    total = sum(v for _, v in data["days"])
    first = next((d for d, v in data["days"] if v), data["created"])
    for x in (426, 854):
        c.add(f'<line x1="{x}" y1="40" x2="{x}" y2="240" stroke="{BORDER}" stroke-width="2"/>')
    c.t(213, 132, fmt(total), 72, "b8", BUTTER, anchor="middle")
    c.t(213, 178, "Total Contributions", 22, "b7", anchor="middle")
    c.t(213, 210, f"{day(first, True)} – Present", 14, "m", MUTED, anchor="middle")
    c.t(1067, 132, str(best), 72, "b8", SAGE, anchor="middle")
    c.t(1067, 178, "Longest Streak", 22, "b7", anchor="middle")
    c.t(1067, 210, f"{day(b0, True)} – {day(b1, True)}" if best else "start one today", 14, "m", MUTED, anchor="middle")
    cx, cy, r = 640, 112, 66
    C = 2 * math.pi * r
    frac = cur / best if best else 0
    c.add(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{PANEL}" stroke-width="10"/>')
    c.add(f'<circle class="prog" cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{TANG}" stroke-width="10" stroke-linecap="round" '
          f'stroke-dasharray="{n(C * frac)} {n(C)}" transform="rotate(-90 {cx} {cy})" opacity="{1 if cur else 0}"/>')
    if cur:
        c.anim(".prog", [(0, f"stroke-dasharray:0px {n(C)}px"), (30, f"stroke-dasharray:{n(C * frac)}px {n(C)}px"), (100, f"stroke-dasharray:{n(C * frac)}px {n(C)}px")], 7, "ease-out")
    c.add(f'<circle cx="{cx}" cy="{cy - r}" r="22" fill="{BG}"/>')
    c.add(f'<g class="flame"><path d="M640 18c4 13 19 19 19 36a19 19 0 0 1-38 0c0-8 4-13 8-17 0 6 3 9 6 10-3-10 0-21 5-29z" fill="{TANG}"/>'
          f'<path d="M640 46c3 7 10 10 10 17a10 10 0 0 1-20 0c0-7 7-10 10-17z" fill="{BUTTER}"/></g>')
    c.css.append(".flame{transform-origin:640px 74px}")
    c.anim(".flame", [(0, "transform:scale(1,1) rotate(0deg)"), (25, "transform:scale(.93,1.09) rotate(-3deg)"), (50, "transform:scale(1.05,.96) rotate(1deg)"),
                      (75, "transform:scale(.96,1.07) rotate(3deg)"), (100, "transform:scale(1,1) rotate(0deg)")], 1.1, "ease-in-out")
    c.t(cx, cy + 20, str(cur), 54, "b8", anchor="middle", maxw=100)
    c.t(cx, 218, "Current Streak", 22, "b7", TANG, anchor="middle")
    c.t(cx, 248, (day(c0) + " – " + day(c1)) if cur else "no active streak", 14, "m", MUTED, anchor="middle")
    c.sample_chip(data)
    c.save("streak")


# ───────────────────────────── 6. tetris ─────────────────────────────
def level(v, top):
    return 0 if not v else min(5, 1 + int(4.999 * math.sqrt(v / top)))


def calendar_grid(days):
    """53 columns x 7 rows, Sunday first, ending today."""
    lookup = dict(days)
    today = dt.date.fromisoformat(days[-1][0])
    start = today - dt.timedelta(days=(today.weekday() + 1) % 7 + 52 * 7)
    cells = []
    d = start
    while d <= today:
        i = (d - start).days
        cells.append((i // 7, i % 7, d, lookup.get(d.isoformat(), 0)))
        d += dt.timedelta(days=1)
    return cells


def card_tetris(data):
    c = Card(1280, 370, "Contribution Tetris: the last year of contributions")
    cells = calendar_grid(data["days"])
    top = max(v for *_, v in cells) or 1
    X, Y, S, P = 98, 158, 18, 21.5
    c.t(34, 46, "Contribution Tetris", 28, "b8")
    c.t(34, 70, f"{sum(v for *_, v in cells):,} contributions in the last year", 14, "m", MUTED)
    c.add(f'<rect x="{X - 16}" y="86" width="{n(53 * P + 28)}" height="6" rx="3" fill="#3A3E45"/>')
    T, D0, DC = 16.0, .4, .12

    def pc(t):
        return t / T * 100

    clear = [(pc(12.6), "transform:translateY(0px) scale(1);opacity:1"), (pc(13.0), "transform:translateY(0px) scale(1.4);opacity:.9"),
             (pc(13.7), "transform:translateY(0px) scale(0);opacity:0"), (100, "transform:translateY(0px) scale(0);opacity:0")]
    mask_cells = []
    for col, row, d, v in cells:
        x, y = X + col * P, Y + row * P
        c.add(f'<rect x="{n(x)}" y="{n(Y + row * P)}" width="{S}" height="{S}" rx="4" fill="#141619"/>')
    for col, row, d, v in cells:
        x, y = X + col * P, Y + row * P
        name = f"c{col}_{row}"
        c.add(f'<rect class="tc {name}" x="{n(x)}" y="{n(y)}" width="{S}" height="{S}" rx="4" fill="{HEAT[level(v, top)]}"/>')
        mask_cells.append(f'<rect x="{n(x)}" y="{n(y)}" width="{S}" height="{S}" rx="4" fill="#fff"/>')
        t0 = D0 + col * DC + (6 - row) * .025
        up = f"transform:translateY({n(122 - y)}px) scale(1);opacity:0"
        c.anim(f".{name}", [(0, up), (pc(t0), up), (pc(t0 + .02), up[:-1] + "1"), (pc(t0 + .34), "transform:translateY(0px) scale(1);opacity:1"),
                            (pc(t0 + .43), "transform:translateY(-6px) scale(1);opacity:1"), (pc(t0 + .52), "transform:translateY(0px) scale(1);opacity:1")] + clear, T)
    c.css.append(".tc{transform-box:fill-box;transform-origin:center}")
    # month + weekday labels
    last_x = -100
    for col, row, d, v in cells:
        if d.day == 1 or (col, row) == (0, 0):
            x = X + col * P
            nxt = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
            if (col, row) == (0, 0) and (nxt - d).days < 21:
                continue
            if x - last_x > 40 and x < 1200:
                c.t(x, 148, f"{d:%b}", 12, "m", MUTED)
                last_x = x
    for row, label in [(1, "Mon"), (3, "Wed"), (5, "Fri")]:
        c.t(X - 14, Y + row * P + 14, label, 12, "m", MUTED, anchor="end")
    # light sweep through a mask
    if not STATIC:
        c.defs.append(f'<mask id="cm" maskUnits="userSpaceOnUse" x="0" y="0" width="1280" height="370">{"".join(mask_cells)}</mask>'
                      '<linearGradient id="sw"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" stop-opacity=".75"/>'
                      '<stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>')
        c.add(f'<g mask="url(#cm)"><rect class="sweep" x="{X - 200}" y="{Y - 10}" width="180" height="{n(7 * P + 20)}" fill="url(#sw)" opacity="0"/></g>')
        c.anim(".sweep", [(0, "transform:translateX(0px);opacity:0"), (pc(8), "transform:translateX(0px);opacity:0"), (pc(8.05), "transform:translateX(0px);opacity:1"),
                          (pc(10.6), "transform:translateX(1420px);opacity:1"), (pc(10.65), "transform:translateX(1420px);opacity:0"), (100, "transform:translateX(0px);opacity:0")], T)
    # today pulse
    col, row, d, v = cells[-1]
    c.add(f'<rect class="today" x="{n(X + col * P - 2)}" y="{n(Y + row * P - 2)}" width="{S + 4}" height="{S + 4}" rx="6" fill="none" stroke="{TEXT}" stroke-width="2"/>')
    c.css.append(".today{transform-box:fill-box;transform-origin:center}")
    c.anim(".today", [(0, "transform:scale(1);opacity:1"), (50, "transform:scale(1.35);opacity:.25"), (100, "transform:scale(1);opacity:1")], 1.6)
    # busiest day tooltip
    col, row, d, v = max(cells, key=lambda x: x[3])
    if v:
        label = f"busiest: {v} on {d:%b} {d.day}"
        w = FONTS["m"].width(label, 13) + 22
        bx = X + col * P + S / 2
        tx = min(max(bx - w / 2, 20), 1260 - w)
        by = Y + row * P
        c.add(f'<g class="tip"><rect x="{n(tx)}" y="{n(by - 38)}" width="{n(w)}" height="28" rx="8" fill="{TEXT}"/>'
              f'<path d="M{n(bx - 6)} {n(by - 11)}h12l-6 8z" fill="{TEXT}"/>' + c.text(tx + 11, by - 19, label, 13, "m", INK) + "</g>")
        c.anim(".tip", [(0, "opacity:0"), (pc(8.6), "opacity:0"), (pc(9), "opacity:1"), (pc(12.3), "opacity:1"), (pc(12.6), "opacity:0"), (100, "opacity:0")], T)
    # crane
    end = D0 + 52 * DC
    far = 52 * P
    rest = X + S / 2
    c.add(f'<g class="crane" transform="translate(0 0)"><rect x="{n(rest - 22)}" y="78" width="44" height="20" rx="5" fill="{BUTTER}"/>'
          f'<circle cx="{n(rest - 12)}" cy="89" r="3.500" fill="{INK}"/><circle cx="{n(rest + 12)}" cy="89" r="3.500" fill="{INK}"/>'
          f'<g class="hook"><line x1="{n(rest)}" y1="98" x2="{n(rest)}" y2="114" stroke="{MUTED}" stroke-width="2"/>'
          f'<path d="M{n(rest - 12)} 130v-9q0-7 7-7h10q7 0 7 7v9" fill="none" stroke="{BUTTER}" stroke-width="3" stroke-linecap="round"/>'
          f'<rect class="held" x="{n(rest - S / 2)}" y="120" width="{S}" height="{S}" rx="4" fill="{TANG}" opacity="0"/></g></g>')
    c.anim(".crane", [(0, "transform:translateX(0px)"), (pc(D0), "transform:translateX(0px)"), (pc(end), f"transform:translateX({n(far)}px)"),
                      (pc(13.8), f"transform:translateX({n(far)}px)"), (pc(15.7), "transform:translateX(0px)"), (100, "transform:translateX(0px)")], T)
    c.anim(".held", [(0, "opacity:1"), (pc(end), "opacity:1"), (pc(end + .05), "opacity:0"), (pc(15.7), "opacity:0"), (100, "opacity:1")], T)
    if not STATIC:
        c.anim(".hook", [(0, "transform:translateY(0px)"), (50, "transform:translateY(3px)"), (100, "transform:translateY(0px)")], .48)
    # legend
    c.t(1090, 345, "Less", 12, "m", MUTED, anchor="end")
    for i, col in enumerate(HEAT):
        c.add(f'<rect x="{1100 + i * 20}" y="333" width="15" height="15" rx="3" fill="{col}"/>')
    c.t(1228, 345, "More", 12, "m", MUTED)
    c.sample_chip(data)
    c.save("tetris")


# ───────────────────────────── 7. activity ribbon ─────────────────────────────
def card_activity(data):
    c = Card(1280, 400, "Contribution activity for the last 60 days")
    days = data["days"][-60:]
    vals = [v for _, v in days]
    top = max(vals) or 1
    X0, X1, floor, hmax, dx, dy = 74, 1180, 330, 190, 26, -17
    m = len(days)
    pts = [(X0 + (X1 - X0) * i / max(1, m - 1), floor - 6 - hmax * v / top) for i, v in enumerate(vals)]
    c.t(34, 46, "Contribution Activity", 28, "b8")
    c.t(34, 70, f"{sum(vals)} contributions in the last {m} days", 14, "m", MUTED)
    c.add(f'<path d="M{X0} {floor}H{X1}l{dx} {dy}H{X0 + dx}z" fill="{PANEL}"/>')
    grid = "".join(f"M{n(X0 + (X1 - X0) * i / 12)} {floor}l{dx} {dy}" for i in range(13))
    grid += "".join(f"M{n(X0 + dx * k / 3)} {n(floor + dy * k / 3)}h{X1 - X0}" for k in range(4))
    c.add(f'<path d="{grid}" stroke="#353941" stroke-width="1" fill="none"/>')
    c.defs.append(f'<linearGradient id="front" gradientUnits="userSpaceOnUse" x1="0" y1="{floor - hmax}" x2="0" y2="{floor}">'
                  f'<stop offset="0" stop-color="{TANG}" stop-opacity=".95"/><stop offset="1" stop-color="#5A2A0C" stop-opacity=".92"/></linearGradient>')
    s = '<g class="rise">'
    for (x, y), (x2, y2), a, b in zip(pts, pts[1:], vals, vals[1:]):
        col = mix(BUTTER, TANG, (a + b) / 2 / top)
        s += f'<path d="M{n(x)} {n(y)}L{n(x2)} {n(y2)}l{dx} {dy}L{n(x + dx)} {n(y + dy)}z" fill="{col}" stroke="{shade(col, .2)}" stroke-width=".8"/>'
    ex, ey = pts[-1]
    s += f'<path d="M{n(ex)} {n(ey)}l{dx} {dy}V{floor + dy}l{-dx} {-dy}z" fill="#7A3A12"/>'
    line = "L".join(f"{x:.1f} {y:.1f}" for x, y in pts)
    s += f'<path d="M{X0} {floor}L{line}L{n(ex)} {floor}z" fill="url(#front)"/><path d="M{line}" fill="none" stroke="{BUTTER}" stroke-width="2"/></g>'
    c.add(s)
    c.css.append(f".rise{{transform-origin:0px {floor}px}}")
    c.anim(".rise", [(0, "transform:scaleY(.01)"), (18, "transform:scaleY(1.04)"), (22, "transform:scaleY(1)"), (96, "transform:scaleY(1)"), (100, "transform:scaleY(.01)")], 12, "ease-out")
    pi = vals.index(max(vals))
    px, py = pts[pi]
    dot = f'<circle r="11" fill="{TEXT}" opacity=".25"/><circle r="5.500" fill="{TEXT}"/>'
    c.motion(f'<g class="rider">{dot}<animateMotion dur="9s" repeatCount="indefinite" path="M{line}"/></g>', f'<g transform="translate({n(px)} {n(py)})">{dot}</g>')
    c.anim(".rider", [(0, "opacity:0"), (22, "opacity:0"), (25, "opacity:1"), (95, "opacity:1"), (100, "opacity:0")], 12)
    if max(vals):
        label = f"peak {max(vals)} · {day(days[pi][0])}"
        w = FONTS["m"].width(label, 13) + 22
        tx = min(max(px - w / 2, 20), 1260 - w)
        c.add(f'<g class="peak"><line x1="{n(px)}" y1="{n(py - 6)}" x2="{n(px)}" y2="{n(py - 22)}" stroke="{TEXT}"/>'
              f'<rect x="{n(tx)}" y="{n(py - 50)}" width="{n(w)}" height="28" rx="8" fill="{TEXT}"/>' + c.text(tx + 11, py - 31, label, 13, "m", INK) + "</g>")
        c.anim(".peak", [(0, "opacity:0"), (22, "opacity:0"), (27, "opacity:1"), (95, "opacity:1"), (100, "opacity:0")], 12)
    for i, anchor in [(0, "start"), (m // 2, "middle"), (m - 1, "end")]:
        c.t(pts[i][0], 362, day(days[i][0]), 13, "m", MUTED, anchor=anchor)
    c.sample_chip(data)
    c.save("activity")


# ───────────────────────────── 8. trophies ─────────────────────────────
def card_trophies(data):
    c = Card(1280, 390, "Trophy cabinet")
    years = (dt.date.fromisoformat(data["days"][-1][0]) - dt.date.fromisoformat(data["created"])).days / 365.25
    items = [("Commits", data["commits"], 200, 1000), ("Stars", data["stars"], 10, 50), ("Pull Requests", data["prs"], 20, 100),
             ("Repositories", data["repos"], 15, 40), ("Followers", data["followers"], 20, 100), ("Issues", data["issues"], 10, 50),
             ("Years", round(years, 1), 2, 4)]
    c.t(34, 46, "Trophy Cabinet", 28, "b8")
    c.t(1246, 44, "S = gold · A = silver · B = bronze", 13, "m", MUTED, anchor="end")
    metals = {"S": ("#7A5205", "#FFD45C", "#FFF6CE"), "A": ("#555C66", "#BFC6CE", "#FFFFFF"), "B": ("#5E2F14", "#C97B45", "#FFD2AE")}
    for key, (lo, mid, hi) in metals.items():
        move = "" if STATIC else '<animateTransform attributeName="gradientTransform" type="translate" values="0 0;2 0" dur="5s" repeatCount="indefinite"/>'
        stops = (f'<stop offset="0" stop-color="{lo}"/><stop offset=".35" stop-color="{mid}"/><stop offset=".55" stop-color="{hi}"/>'
                 f'<stop offset=".75" stop-color="{mid}"/><stop offset="1" stop-color="{lo}"/>')
        for gid, anim in ((f"m{key}", move), (f"s{key}", "")):
            c.defs.append(f'<linearGradient id="{gid}" x1="0" y1="0" x2="1" y2="0" spreadMethod="reflect">{stops}{anim}</linearGradient>')
        c.css.append(f"@media (prefers-reduced-motion:reduce){{.f{key}{{fill:url(#s{key})}}.o{key}{{stroke:url(#s{key})}}}}")
    c.defs.append('<linearGradient id="spot" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFF3D6" stop-opacity=".2"/>'
                  '<stop offset="1" stop-color="#FFF3D6" stop-opacity="0"/></linearGradient>'
                  '<linearGradient id="ped" x1="0" x2="1" y1="0" y2="0"><stop offset="0" stop-color="#1A1C20"/><stop offset=".5" stop-color="#454A53"/><stop offset="1" stop-color="#1A1C20"/></linearGradient>')
    for i, (name, v, silver, gold) in enumerate(items):
        cx = 112 + i * 176
        tier = "S" if v >= gold else "A" if v >= silver else "B"
        goal = gold if tier != "B" else silver
        frac = min(1, v / goal)
        fill = f"url(#m{tier})"
        c.add(f'<path d="M{cx - 24} 70h48l34 188h-116z" fill="url(#spot)"/>')
        c.add(f'<ellipse cx="{cx}" cy="258" rx="58" ry="12" fill="#101114"/><path d="M{cx - 52} 230v24a52 12 0 0 0 104 0v-24z" fill="url(#ped)"/>'
              f'<ellipse cx="{cx}" cy="230" rx="52" ry="12" fill="#50555F"/><ellipse class="gl{i}" cx="{cx}" cy="230" rx="30" ry="6" fill="#000" opacity=".4"/>')
        c.add(f'<g class="cup{i}">'
              f'<path d="M{cx - 34} 106c-26 0-24 38 8 46M{cx + 34} 106c26 0 24 38-8 46" class="o{tier}" fill="none" stroke="{fill}" stroke-width="7"/>'
              f'<path d="M{cx - 38} 96h76c0 46-14 70-38 74-24-4-38-28-38-74z" class="f{tier}" fill="{fill}"/>'
              f'<ellipse cx="{cx}" cy="96" rx="38" ry="7" fill="{metals[tier][2]}"/><ellipse cx="{cx}" cy="97" rx="31" ry="4.500" fill="{metals[tier][0]}"/>'
              f'<path d="M{cx - 8} 168h16l4 24h-24z" class="f{tier}" fill="{fill}"/><path d="M{cx - 26} 190h52l5 18h-62z" class="f{tier}" fill="{fill}"/>'
              + c.text(cx, 145, tier, 34, "b8", metals[tier][0], anchor="middle",
                       extra=f'stroke="{metals[tier][2]}" stroke-width="4" paint-order="stroke"') + "</g>")
        c.anim(f".cup{i}", [(0, "transform:translateY(0px)"), (50, "transform:translateY(-10px)"), (100, "transform:translateY(0px)")], 3.6, "ease-in-out", -i * .5)
        c.t(cx, 300, name, 18, "b7", anchor="middle", maxw=160)
        c.t(cx, 324, f"{v:g}" if isinstance(v, float) else fmt(v), 15, "m", MUTED, anchor="middle")
        c.add(f'<rect x="{cx - 56}" y="338" width="112" height="8" rx="4" fill="{PANEL}"/>'
              f'<rect class="pg{i}" x="{cx - 56}" y="338" width="{n(max(0, 112 * frac))}" height="8" rx="4" fill="{metals[tier][1]}"/>')
        c.css.append(f".pg{i}{{transform-origin:{cx - 56}px 0px}}")
        c.anim(f".pg{i}", [(0, "transform:scaleX(0)"), (30, "transform:scaleX(1)"), (100, "transform:scaleX(1)")], 7, "ease-out")
        c.t(cx, 368, "maxed" if frac >= 1 and tier == "S" else f"next at {goal}", 11, "m", MUTED, anchor="middle")
    c.sample_chip(data, x=560, y=26)
    c.save("trophies")


# ───────────────────────────── 9. achievements ─────────────────────────────
GLYPHS = {   # original line drawings
    "Pull Shark": '<circle cx="-14" cy="-14" r="6"/><circle cx="-14" cy="16" r="6"/><circle cx="16" cy="16" r="6"/><path d="M-14-8V10M16 10V-4q0-10-12-10H-2M5-22l-8 8 8 8"/>',
    "Quickdraw": '<path d="M5-26L-16 5H-1L-6 26 17-6H2z"/>',
    "YOLO": '<circle r="23"/><path d="M-11-8v3M11-8v3M-13 7q13 14 26 0"/>',
    "Pair Extraordinaire": '<circle cx="-10" r="16"/><circle cx="10" r="16"/>',
    "Galaxy Brain": '<circle r="7"/><ellipse rx="26" ry="10" transform="rotate(30)"/><ellipse rx="26" ry="10" transform="rotate(-30)"/>',
    "Starstruck": '<path d="M0-25L7-8 25-7 11 5 15 23 0 13-15 23-11 5-25-7-7-8z"/>',
    "Public Sponsor": '<path d="M0 21C-34-1-18-30 0-12 18-30 34-1 0 21z"/>',
    "default": '<circle cy="-7" r="16"/><path d="M-10 6l-6 20 16-9 16 9-6-20"/>',
}


def card_achievements(ach, data):
    shown = (ach or [])[:16]
    rows = [shown[i:i + 8] for i in range(0, len(shown), 8)] or [[]]
    H = 90 + 190 * len(rows)
    c = Card(1280, H, "GitHub achievements: " + (", ".join(a for a, _ in shown) or "none yet"))
    c.t(34, 46, "GitHub Achievements", 28, "b8")

    def hexagon(r):
        return " ".join(f"{n(r * math.cos(math.pi / 3 * k - math.pi / 2))},{n(r * math.sin(math.pi / 3 * k - math.pi / 2))}" for k in range(6))

    if not shown:
        for i in range(5):
            c.add(f'<polygon transform="translate({400 + i * 120} 142)" points="{hexagon(52)}" fill="{PANEL}" stroke="{BORDER}" stroke-width="3" stroke-dasharray="6 6"/>')
        msg = "Achievements could not be loaded" if ach is None else "No achievements to show yet"
        c.t(640, 245, msg, 18, "m", MUTED, anchor="middle")
    for r, row in enumerate(rows):
        for i, (name, tier) in enumerate(row):
            idx = r * 8 + i
            cx = 640 - (len(row) - 1) * 76 + i * 152
            cy = 142 + r * 190
            col = ACCENTS[idx % 4]
            s = (f'<g transform="translate({cx} {cy})"><g class="hx{idx}"><polygon points="{hexagon(60)}" fill="{shade(col, .45)}" transform="translate(4 5)"/>'
                 f'<polygon points="{hexagon(60)}" fill="{col}"/><polygon points="{hexagon(49)}" fill="{BG}"/>'
                 f'<g fill="none" stroke="{col}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round">{GLYPHS.get(name, GLYPHS["default"])}</g>')
            if tier > 1:
                s += f'<rect x="22" y="30" width="40" height="24" rx="12" fill="{TEXT}"/>' + c.text(42, 47, f"x{tier}", 14, "m", INK, anchor="middle")
            c.add(s + "</g>" + c.text(0, 88, name, 15, "b7", anchor="middle", maxw=140) + "</g>")
            on = 2 + idx * 3
            flip = 55 + idx * 4 % 35
            c.anim(f".hx{idx}", [(0, "transform:scale(0) rotate(-180deg)"), (on, "transform:scale(0) rotate(-180deg)"), (on + 10, "transform:scale(1.12) rotate(8deg)"),
                                 (on + 13, "transform:scale(1) rotate(0deg)"), (flip, "transform:scale(1,1) rotate(0deg)"), (flip + 3, "transform:scale(0,1) rotate(0deg)"),
                                 (flip + 6, "transform:scale(1,1) rotate(0deg)"), (97, "transform:scale(1) rotate(0deg)"), (100, "transform:scale(0) rotate(-180deg)")], 12, "ease-in-out")
    c.sample_chip(data)
    c.save("achievements")


# ───────────────────────────── 10-12. platforms, projects, links, footer ─────────────────────────────
def shine(c, key, x, y, w, h, delay):
    c.defs.append(f'<clipPath id="cl{key}"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="18"/></clipPath>')
    c.add(f'<g clip-path="url(#cl{key})"><g transform="translate({x - 120} {y - 20})"><rect class="sh{key}" width="60" height="{h + 40}" fill="#fff" opacity="0" transform="skewX(-18)"/></g></g>')
    c.anim(f".sh{key}", [(0, "transform:translateX(0px) skewX(-18deg);opacity:.35"), (28, f"transform:translateX({w + 220}px) skewX(-18deg);opacity:.35"),
                         (28.1, "transform:translateX(0px) skewX(-18deg);opacity:0"), (100, "transform:translateX(0px) skewX(-18deg);opacity:0")], 6, "ease-in-out", delay)


def card_platforms():
    c = Card(1280, 330, "Competitive programming")
    c.t(34, 46, "Competitive Programming", 28, "b8")
    for i, p in enumerate(CFG["platforms"][:4]):
        x, y, w, h = 28 + i * 309, 76, 297, 222
        col = ACCENTS[i]
        c.add(f'<g class="pc{i}"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="18" fill="{col}"/>')
        c.defs.append(f'<clipPath id="wm{i}"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="18"/></clipPath>')
        c.add(f'<g clip-path="url(#wm{i})">' + c.icon(p["slug"], x + 140, y + 40, 200, INK, 'opacity=".12"') + "</g>")
        c.add(c.icon(p["slug"], x + 22, y + 22, 30, INK))
        c.t(x + 64, y + 45, p["name"], 22, "b8", INK, maxw=w - 84)
        solved = p.get("solved")
        c.t(x + 20, y + 120, "Not added" if solved is None else fmt(solved), 38 if solved is None else 62, "b8", INK)
        c.t(x + 22, y + 150, "add count in config.json" if solved is None else "problems solved", 13, "m", INK)
        frac = 0 if solved is None else min(1, solved / max(1, p["goal"]))
        c.add(f'<rect x="{x + 22}" y="{y + 168}" width="{w - 44}" height="10" rx="5" fill="{INK}" opacity=".18"/>'
              f'<rect class="bar{i}" x="{x + 22}" y="{y + 168}" width="{n((w - 44) * frac)}" height="10" rx="5" fill="{INK}"/>')
        c.css.append(f".bar{i}{{transform-origin:{x + 22}px 0px}}")
        c.anim(f".bar{i}", [(0, "transform:scaleX(0)"), (35, "transform:scaleX(1)"), (100, "transform:scaleX(1)")], 6, "ease-out")
        handle = ("@" + p["handle"]) if p.get("handle") else ""
        c.t(x + 22, y + 204, handle, 13, "m", INK, maxw=170)
        if solved is not None:
            c.t(x + w - 22, y + 204, f"goal {p['goal']}", 13, "m", INK, anchor="end")
        shine(c, f"p{i}", x, y, w, h, i * .5)
        c.add("</g>")
        c.anim(f".pc{i}", [(0, "transform:translateY(0px)"), (50, "transform:translateY(-8px)"), (100, "transform:translateY(0px)")], 4, "ease-in-out", -i * .7)
    c.save("platforms")


def card_projects():
    for i, p in enumerate(CFG["projects"][:4]):
        c = Card(630, 260, f"{p['name']}: {p['desc']}", bg=False)
        col = ACCENTS[i]
        c.add(f'<g class="pj"><rect x="2" y="8" width="626" height="244" rx="18" fill="{col}"/>')
        c.add(f'<g fill="none" stroke="{INK}" stroke-width="2.500" stroke-linejoin="round"><path d="M30 38q0-4 4-4h18v26H34q-4 0-4 4zM30 64q0 4 4 4h18v-8"/></g>')
        c.t(66, 60, p["name"], 30, "b8", INK, maxw=440)
        c.add(f'<rect x="530" y="37" width="72" height="28" rx="14" fill="none" stroke="{INK}" stroke-width="1.500"/>')
        c.t(566, 56, "Public", 13, "m", INK, anchor="middle")
        lines = wrap(p["desc"], "b5", 21, 570)
        if len(lines) > 2:
            print(f"  warning: description for {p['name']} is longer than two lines", file=sys.stderr)
        for j, line in enumerate(lines[:2]):
            c.t(30, 108 + j * 31, line, 21, "b5", INK, maxw=570)
        lw = FONTS["m"].width(p["lang"], 14) + 44
        c.add(f'<rect x="30" y="162" width="{n(lw)}" height="30" rx="15" fill="{INK}"/><circle cx="48" cy="177" r="6" fill="{col}"/>')
        c.t(60, 182, p["lang"], 14, "m", TEXT)
        x = 30
        for label, slug in p["tech"]:
            w = FONTS["m"].width(label, 13) + 46
            if x + w > 602:
                break
            c.add(f'<rect x="{n(x)}" y="205" width="{n(w)}" height="32" rx="9" fill="{TEXT}"/>' + c.icon(slug, x + 10, 213, 16))
            c.t(x + 34, 226, label, 13, "m", INK)
            x += w + 10
        shine(c, "j", 2, 8, 626, 244, i * .8)
        c.add("</g>")
        c.anim(".pj", [(0, "transform:translateY(0px)"), (50, "transform:translateY(-6px)"), (100, "transform:translateY(0px)")], 4.5, "ease-in-out", -i * .9)
        c.save(f"project-{i + 1}")


def link_list():
    L = CFG["links"]
    out = []
    if L.get("email"):
        out.append(("email", "Email", "gmail", "mailto:" + L["email"]))
    if L.get("linkedin"):
        out.append(("linkedin", "LinkedIn", None, L["linkedin"]))
    for p in CFG["platforms"]:
        if p.get("url"):
            label = "GfG" if p["slug"] == "geeksforgeeks" else p["name"]
            out.append((p["slug"], label, p["slug"], p["url"]))
    if L.get("substack"):
        out.append(("substack", "Substack", "substack", L["substack"]))
    if L.get("portfolio"):
        out.append(("portfolio", "Portfolio", "vercel", L["portfolio"]))
    if len(out) < 7:
        out.insert(min(2, len(out)), ("github", "GitHub", "github", f"https://github.com/{USER}"))
    return out[:8]


def card_links():
    for i, (key, label, slug, _) in enumerate(link_list()):
        c = Card(170, 140, label, bg=False)
        col = ACCENTS[i % 4]
        c.add(f'<rect x="2" y="2" width="166" height="130" rx="18" fill="{BG}" stroke="{BORDER}" stroke-width="2"/>')
        if slug:
            colour = "#" + ICONS[slug]["hex"]
            if slug in ("github", "vercel") or sum(int(ICONS[slug]["hex"][j:j + 2], 16) for j in (0, 2, 4)) < 200:
                colour = TEXT
            c.add(c.icon(slug, 61, 22, 48, colour))
        else:   # generic profile-card glyph
            c.add(f'<g fill="none" stroke="{col}" stroke-width="3.500" stroke-linecap="round" stroke-linejoin="round">'
                  '<rect x="58" y="26" width="54" height="40" rx="7"/><circle cx="74" cy="40" r="5"/><path d="M66 57q8-12 16 0M91 40h12M91 52h12"/></g>')
        c.t(85, 103, label, 20, "b7", anchor="middle", maxw=146)
        c.add(f'<rect class="u" x="45" y="116" width="80" height="12" rx="6" fill="{col}" opacity=".22"/><rect class="u" x="50" y="120" width="70" height="4" rx="2" fill="{col}"/>')
        c.css.append(".u{transform-origin:85px 122px}")
        c.anim(".u", [(0, "transform:scaleX(.35);opacity:.15"), (50, "transform:scaleX(1);opacity:.9"), (100, "transform:scaleX(.35);opacity:.15")], 2.8, "ease-in-out", -i * .35)
        c.save(f"link-{key}")


def card_footer():
    c = Card(1280, 90, CFG["footer"])
    s = CFG["footer"]
    size = min(22, 22 * 1180 / FONTS["m"].width(s, 22))
    w = FONTS["m"].width(s, size)
    x = 640 - w / 2
    adv = w / len(s)
    T, typed = 12.0, 4.5
    times = [k * typed / len(s) for k in range(len(s) + 1)]
    keys = ";".join(f"{t / T:.5f}" for t in times)
    c.defs.append(f'<clipPath id="ft"><rect x="{n(x)}" y="20" width="{n(w)}" height="50">' +
                  ("" if STATIC else f'<animate attributeName="width" values="{";".join(n(k * adv) for k in range(len(s) + 1))}" keyTimes="{keys}" calcMode="discrete" dur="{T}s" repeatCount="indefinite"/>')
                  + "</rect></clipPath>")
    moving = (f'<g clip-path="url(#ft)">{c.text(x, 53, s, size, "m")}</g><rect class="cur" x="{n(x + 3)}" y="32" width="11" height="26" fill="{TANG}">'
              f'<animate attributeName="x" values="{";".join(n(x + k * adv + 3) for k in range(len(s) + 1))}" keyTimes="{keys}" calcMode="discrete" dur="{T}s" repeatCount="indefinite"/></rect>')
    c.motion(moving, c.text(x, 53, s, size, "m"))
    c.anim(".cur", [(0, "opacity:1"), (49, "opacity:1"), (50, "opacity:0"), (100, "opacity:0")], 1)
    c.save("footer")


# ───────────────────────────── README ─────────────────────────────
def readme(data):
    def img(name, alt, width="100%"):
        return f'<img src="./profile/cards/{name}.svg" width="{width}" alt="{esc(alt)}" />'

    def block(*items):
        return '<p align="center">\n  ' + "\n  ".join(items) + "\n</p>\n"

    gh = f"https://github.com/{USER}"
    out = [f"<!-- Generated by profile/render.py. Edit profile/config.json, not this file. -->\n",
           block(img("header", f"{CFG['name']}, {CFG['roles'][0]}, {CFG['location']}")),
           block(f'<img src="https://komarev.com/ghpvc/?username={USER}&amp;color=FF8A3D&amp;style=flat-square&amp;label=Profile+views" alt="Profile views" />'),
           block(img("about", " ".join(a for _, a in CFG["chat"]))),
           block(img("stack", "Tech stack: " + ", ".join(t[0] for r in CFG["stack"] for t in r["tools"]))),
           block(img("stats", "GitHub stats", "49%"), img("languages", "Most used languages", "49%")),
           block(img("streak", "Contribution streak")), block(img("tetris", "Contribution Tetris")),
           block(img("activity", "Contribution activity, last 60 days")), block(img("trophies", "Trophy cabinet")),
           block(img("achievements", "GitHub achievements"))]
    if any(p.get("solved") is not None for p in CFG["platforms"]):
        out.append(block(img("platforms", "Competitive programming")))
    cards = [f'<a href="{gh}/{esc(p["repo"])}">{img(f"project-{i + 1}", p["name"] + ": " + p["desc"], "49%")}</a>'
             for i, p in enumerate(CFG["projects"][:4])]
    out += [block(*cards[:2]), block(*cards[2:])]
    links = link_list()
    size = "13.4%" if len(links) <= 7 else "11.8%"
    out.append(block(*[f'<a href="{esc(url)}">{img("link-" + key, label, size)}</a>' for key, label, _, url in links]))
    out.append(block(img("footer", CFG["footer"])))
    (ROOT / "README.md").write_text("\n".join(p for p in out if p.strip() != '<p align="center">\n  \n</p>'), encoding="utf-8")
    print("  README.md")


def main():
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    OUT.mkdir(exist_ok=True)
    if token:
        try:
            data = fetch_live(token)
        except Exception as e:
            # keep the cards that are already committed rather than overwrite them with sample numbers
            sys.exit(f"GitHub API failed, cards left unchanged: {e}")
    else:
        print("No GITHUB_TOKEN: rendering clearly labelled SAMPLE data")
        data = sample_data()
    avatar, sample_avatar = get_avatar(offline=not token)
    card_header(data, avatar, sample_avatar)
    card_chat(avatar)
    card_stack()
    card_stats(data)
    card_langs(data)
    card_streak(data)
    card_tetris(data)
    card_activity(data)
    card_trophies(data)
    card_achievements(get_achievements(data["sample"]), data)
    card_platforms()
    card_projects()
    card_links()
    card_footer()
    readme(data)


if __name__ == "__main__":
    main()
