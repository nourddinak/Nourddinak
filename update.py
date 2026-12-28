"""Draws the live cards in assets/, keeps star history in data/ and refreshes the project links in README.md.

Run: GITHUB_TOKEN=$(gh auth token) python update.py
"""
import base64
import html
import json
import os
import re
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import median

USER = "nourddinak"
ROOT = Path(__file__).parent

# repo: name, two lines of text, accent colour, Google Play id, card art
APPS = {
    "sonixy": ("Sonixy", "Download music, play it", "offline, with synced lyrics.", "#8b5cf6", None, "phone"),
    "playpresence": ("PlayPresence", "Show what you're listening", "to, live, anywhere.", "#d7ff3a", "com.openapps.playpresence", "phone"),
    "DevToggle": ("DevToggle", "Debug switches in your", "Quick Settings. No root.", "#22d3ee", None, "photo"),
    "CutNet": ("CutNet", "Cut any Android app off", "the internet in one tap.", "#e9b949", "com.cutnet.openapps", "phone"),
    "gallerya": ("Gallerya", "A private, offline gallery", "for photos and videos.", "#d8b98a", "com.nourddinak.Gallerya", "phone"),
    "worldwide-3d-map": ("Worldwide 3D map", "The whole planet in 3D,", "in your browser.", "#6d7dff", None, "photo"),
    "auto-clicker-extension": ("Auto clicker", "Record clicks in Chrome,", "then replay them.", "#ff5a55", None, "phone"),
    "Gitnova": ("GitNova", "Run Git and GitHub in", "plain English.", "#00d8ff", None, "icon"),
    "audio-to-mp3-whatsapp-web": ("Voice to MP3", "Save WhatsApp Web voice", "messages, fully offline.", "#a1a1aa", None, "icon"),
    "bridgeapi": ("BridgeAPI", "The backend that keeps", "my apps running.", "#46d78a", None, "icon"),
    "crashdash": ("CrashDash", "Your own private crash", "dashboard for Android.", "#7c5cff", None, "icon"),
    "fleetwatch": ("Fleetwatch", "Watch and control every", "app on your servers.", "#c8f31d", None, "icon"),
}
REPOS = ["BandLock", *(repo for repo in APPS if repo not in ("gallerya", "bridgeapi"))]  # those two have no public repo
TAGLINES = {"bridgeapi": "Behind 4 of my apps", "crashdash": "Self-hosted", "fleetwatch": "Self-hosted"}

# file name: issue title, label, bar colour. The titles must match the links in README.md
VOTES = {
    "vote-bandlock": ("Vote: More BandLock", "More BandLock", "#4d90ff"),
    "vote-sonixy": ("Vote: More Sonixy", "More Sonixy", "#8b5cf6"),
    "vote-playpresence": ("Vote: More PlayPresence", "More PlayPresence", "#d7ff3a"),
    "vote-new": ("Vote: A brand new app", "A brand new app", "#ffffff"),
}


def graphql(query):
    request = urllib.request.Request(
        "https://api.github.com/graphql", json.dumps({"query": query}).encode(),
        {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "User-Agent": "profile-readme"})
    with urllib.request.urlopen(request, timeout=60) as response:
        body = json.load(response)
    if body.get("errors"):
        raise SystemExit(f"GitHub API error: {body['errors']}")  # the last good profile stays up
    return body["data"]


def fetch():
    repos = "".join(
        f'r{i}:repository(owner:"{USER}",name:"{repo}"){{stargazerCount latestRelease{{tagName}}'
       
        " releases(first:100){nodes{tagName publishedAt releaseAssets(first:30){nodes{name downloadCount}}}}}"
        for i, repo in enumerate(REPOS))
    data = graphql(f"""{{user(login:"{USER}"){{
      contributionsCollection{{contributionCalendar{{totalContributions
        weeks{{contributionDays{{date weekday contributionCount}}}}}}}}
      repositories(first:100,ownerAffiliations:OWNER,isFork:false,privacy:PUBLIC){{nodes{{stargazerCount
        languages(first:20){{edges{{size node{{name color}}}}}}}}}}}}
      {repos}}}""")
    return data["user"], {repo: data[f"r{i}"] for i, repo in enumerate(REPOS)}


def outside_repos():
    """The public repo of every pull request merged outside this account. Search shows the workflow none of them."""
    repos, after = [], ""
    while True:
        page = graphql(f"""{{user(login:"{USER}"){{pullRequests(states:MERGED,first:100{after},orderBy:{{field:CREATED_AT,direction:DESC}}){{
          pageInfo{{hasNextPage endCursor}} nodes{{repository{{nameWithOwner url stargazerCount isPrivate owner{{login}}}}}}}}}}}}""")
        page = page["user"]["pullRequests"]
        repos += [pr["repository"] for pr in page["nodes"]]
        if not page["pageInfo"]["hasNextPage"]:
            return [r for r in repos if not r["isPrivate"] and r["owner"]["login"].lower() != USER]
        after = f',after:"{page["pageInfo"]["endCursor"]}"'


def user_issues():
    """Every issue other people opened on the projects shown here."""
    issues = []
    for repo in REPOS:
        after = ""
        while True:
            page = graphql(f"""{{repository(owner:"{USER}",name:"{repo}"){{issues(first:50{after}){{pageInfo{{hasNextPage endCursor}}
              nodes{{createdAt closedAt stateReason author{{login __typename}} comments(first:50){{nodes{{createdAt author{{login}}}}}}}}}}}}}}""")
            page = page["repository"]["issues"]
            issues += [i for i in page["nodes"] if login(i) != USER and (i["author"] or {}).get("__typename") != "Bot"]
            if not page["pageInfo"]["hasNextPage"]:
                break
            after = f',after:"{page["pageInfo"]["endCursor"]}"'
    return issues


def login(post):
    return (post["author"] or {}).get("login", "").lower()  # deleted accounts have no author


def reply_hours(issues, now):
    """The middle wait for my first answer. An issue without one counts as waiting until it closed, or until now."""
    waits = []
    for issue in issues:
        replies = [c["createdAt"] for c in issue["comments"]["nodes"] if login(c) == USER]
        end = min(replies) if replies else issue["closedAt"]
        waits.append((datetime.fromisoformat(end) if end else now) - datetime.fromisoformat(issue["createdAt"]))
    return median(waits).total_seconds() / 3600 if waits else 0


def new_stars(saved):
    """Add new stars from the public activity feed. The workflow's login may not read stargazer lists."""
    for repo in REPOS:
        people = {person[1]: person for person in saved["people"].get(repo, [])}
        try:
            request = urllib.request.Request(
                f"https://api.github.com/repos/{USER}/{repo}/events?per_page=100",
                headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "User-Agent": "profile-readme"})
            with urllib.request.urlopen(request, timeout=30) as response:
                events = json.load(response)
        except OSError as error:
            print(f"Star feed failed for {repo}: {error}")
            events = []
        for event in reversed(events):
            login = event["actor"]["login"]
            if event["type"] == "WatchEvent" and event["created_at"] > saved["since"] and login.lower() != USER:
                people[login] = [event["created_at"], login, event["actor"]["avatar_url"].rstrip("?") + "?s=120"]
        saved["people"][repo] = sorted(people.values())[-7:]
    return saved


def votes():
    """One vote per person: their newest vote issue wins, open or closed."""
    options = {title: key for key, (title, _, _) in VOTES.items()}
    chosen, after = {}, ""
    while True:
        page = graphql(f"""{{repository(owner:"{USER}",name:"{USER}"){{issues(first:100{after},
          orderBy:{{field:CREATED_AT,direction:ASC}}){{pageInfo{{hasNextPage endCursor}} nodes{{title author{{login}}}}}}}}}}""")
        page = page["repository"]["issues"]
        for issue in page["nodes"]:
            if issue["title"] in options and issue["author"]:
                chosen[issue["author"]["login"]] = options[issue["title"]]
        if not page["pageInfo"]["hasNextPage"]:
            return {key: list(chosen.values()).count(key) for key in VOTES}
        after = f',after:"{page["pageInfo"]["endCursor"]}"'


def ratings():
    """Google Play hides ratings on small apps, so take the ones shown on nourddinak.top."""
    try:
        request = urllib.request.Request("https://nourddinak.top", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=30) as response:
            page = response.read().decode("utf-8", "replace")
    except OSError as error:
        print(f"Ratings failed: {error}")
        return {}
    return dict(re.findall(r'<a class="lib-open" href="https://play\.google\.com/store/apps/details\?id=([\w.]+)".*?<strong>([\d.]+) ', page, re.S))


def play_installs(app_id):
    """Google Play has no public API, so read the page and show no number if that stops working."""
    try:
        request = urllib.request.Request(
            f"https://play.google.com/store/apps/details?id={app_id}&hl=en&gl=US", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=30) as response:
            found = re.search(r">([\d.,]+[KMB]?\+)<", response.read().decode("utf-8", "replace"))
    except OSError as error:
        found = print(f"Google Play failed for {app_id}: {error}")
    return found and found[1]


def downloads(repo):
    # skip updater metadata and checksums, which are fetched by machines
    return sum(a["downloadCount"] for r in repo["releases"]["nodes"] for a in r["releaseAssets"]["nodes"]
               if a["name"].endswith((".apk", ".aab", ".exe", ".dmg", ".zip")))


def art(name):
    kind = {"jpg": "image/jpeg", "webp": "image/webp", "svg": "image/svg+xml", "woff2": "font/woff2"}[name.rsplit(".", 1)[1]]
    return f"data:{kind};base64,{base64.b64encode((ROOT / 'art' / name).read_bytes()).decode()}"


def icon_art(repo):
    return art(next((ROOT / "art").glob(f"icon-{repo}.*")).name)


def svg(w, h, label, body, css="", radius=22):
    """A black rounded card with the font built in, since GitHub blocks outside files."""
    fonts = "".join(f"@font-face{{font-family:J;font-weight:{n};src:url({art(f'pjs{n}.woff2')})}}" for n in (500, 700))
    return f"""<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="{html.escape(label)}">
<style>{fonts}text{{font-family:J,system-ui,sans-serif;font-weight:500;fill:#a9abb4}}.b{{font-weight:700;fill:#fff}}{css}@media(prefers-reduced-motion:reduce){{*{{animation:none!important}}}}</style>
<defs><clipPath id="card"><rect width="{w}" height="{h}" rx="{radius}"/></clipPath></defs>
<g clip-path="url(#card)"><rect width="{w}" height="{h}" fill="#050506"/>
{body}</g><rect x=".5" y=".5" width="{w - 1}" height="{h - 1}" rx="{radius - .5}" fill="none" stroke="#fff" stroke-opacity=".13"/></svg>
"""


def phone(name, x, y, w, ratio, tilt):
    h = w * ratio
    r = w * .115
    return f"""<g transform="rotate({tilt} {x + w / 2} {y})"><rect x="{x - 5}" y="{y - 5}" width="{w + 10}" height="{h + 10}" rx="{r + 5}" fill="#17181c" stroke="#5b5d66"/>
<clipPath id="screen"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}"/></clipPath>
<image href="{art(name + '.jpg')}" x="{x}" y="{y}" width="{w}" height="{h}" preserveAspectRatio="xMidYMin slice" clip-path="url(#screen)"/></g>"""


def glow(colour, cx, cy, r, opacity=.45):
    return f"""<radialGradient id="glow" gradientUnits="userSpaceOnUse" cx="{cx}" cy="{cy}" r="{r}"><stop stop-color="{colour}" stop-opacity="{opacity}"/><stop offset="1" stop-color="{colour}" stop-opacity="0"/></radialGradient>
<rect width="100%" height="100%" fill="url(#glow)"/>"""


def hero(total):
    return svg(830, 420, f"Noureddine Aderak. I build apps people actually use. {total:,} downloads so far.", f"""
<defs><linearGradient id="fade"><stop offset=".45" stop-color="#fff"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
<mask id="m"><rect width="420" height="420" fill="url(#fade)"/></mask>
<linearGradient id="n1"><stop stop-color="#fff"/><stop offset=".52" stop-color="#f4f4f6"/><stop offset="1" stop-color="#8e9098"/></linearGradient>
<linearGradient id="n2"><stop stop-color="#8b8d96"/><stop offset="1" stop-color="#63656d"/></linearGradient>
<linearGradient id="shine" gradientUnits="userSpaceOnUse" x1="0" x2="130"><stop stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
<radialGradient id="planet" cx=".35" cy=".08" r=".75"><stop stop-color="#23252d"/><stop offset=".6" stop-color="#0a0b0e"/><stop offset="1" stop-color="#050506"/></radialGradient>
<linearGradient id="rim"><stop stop-color="#fff" stop-opacity="0"/><stop offset=".45" stop-color="#fff" stop-opacity=".95"/><stop offset="1" stop-color="#fff" stop-opacity=".1"/></linearGradient>
<filter id="blur" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="9"/></filter>
<clipPath id="name"><text x="352" y="150" font-size="82" letter-spacing="-3.4">Noureddine</text><text x="352" y="232" font-size="82" letter-spacing="-3.4">Aderak</text></clipPath></defs>
<image href="{art('portrait.jpg')}" width="420" height="420" mask="url(#m)"/>
<circle class="halo" cx="720" cy="690" r="352" fill="none" stroke="#dfe6ff" stroke-width="7" filter="url(#blur)"/>
<circle cx="720" cy="690" r="350" fill="url(#planet)"/><circle cx="720" cy="690" r="350" fill="none" stroke="url(#rim)" stroke-width="1.6"/>
<text x="352" y="150" font-size="82" letter-spacing="-3.4" style="fill:url(#n1)">Noureddine</text>
<text x="352" y="232" font-size="82" letter-spacing="-3.4" style="fill:url(#n2)">Aderak</text>
<g clip-path="url(#name)"><rect class="shine" width="130" height="420" fill="url(#shine)"/></g>
<path class="spark" d="M668 184q3 19 22 22q-19 3-22 22q-3-19-22-22q19-3 22-22z" fill="#fff"/>
<text x="355" y="284" font-size="24">I build apps people actually use.</text>
<text x="355" y="318" font-size="24"><tspan class="b">{total:,}</tspan> downloads so far.</text>""", """
.shine{animation:s 7s 1s ease-in-out infinite both}@keyframes s{0%{transform:translateX(200px)}35%,to{transform:translateX(860px)}}
.spark{transform-box:fill-box;transform-origin:center;animation:t 7s ease-in-out infinite}@keyframes t{0%,to{transform:scale(1)}50%{transform:scale(.55) rotate(45deg)}}
.halo{opacity:.8;animation:h 7s ease-in-out infinite}@keyframes h{50%{opacity:.4}}""")


def bandlock(repo, stars):
    history = sorted((date.fromisoformat(day), n) for day, n in stars.items())
    first, span = history[0][0], (history[-1][0] - history[0][0]).days or 1
    most = max(n for _, n in history) or 1
    points = [(44 + 470 * (d - first).days / span, 392 - 82 * n / most) for d, n in history]
    line = "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in points)
    count = downloads(repo)
    version = html.escape(repo["latestRelease"]["tagName"]) if repo["latestRelease"] else ""
    return svg(830, 420, f"BandLock: lock your phone to fast Wi-Fi, no root. {count:,} downloads, {repo['stargazerCount']:,} stars, latest version {version}.", f"""
{glow('#2f7bff', 690, 250, 430, .5)}
<linearGradient id="area" x2="0" y2="1"><stop stop-color="#4d90ff" stop-opacity=".38"/><stop offset="1" stop-color="#4d90ff" stop-opacity="0"/></linearGradient>
<image href="{art('icon-BandLock.webp')}" x="44" y="40" width="68" height="68"/>
<text class="b" x="130" y="90" font-size="46" letter-spacing="-1.6">BandLock</text>
<text x="44" y="150" font-size="24">Lock your phone to fast Wi-Fi,</text><text x="44" y="182" font-size="24">network by network. No root.</text>
<text class="b" x="42" y="258" font-size="58" letter-spacing="-2">{count:,}</text><text x="44" y="288" font-size="22">downloads</text>
<path d="{line}L514 420L44 420z" fill="url(#area)"/><path d="{line}" fill="none" stroke="#7fb0ff" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>
<circle cx="{points[-1][0]:.1f}" cy="{points[-1][1]:.1f}" r="6" fill="#fff"/><text x="500" y="292" text-anchor="end" font-size="22"><tspan class="b">{repo['stargazerCount']:,}</tspan> stars</text>
{phone('BandLock', 566, 52, 212, 2.05, 5)}""")


def app_card(repo, data, rating):
    name, line1, line2, accent, play_id, kind = APPS[repo]
    count, stars = (downloads(data), data["stargazerCount"]) if data else (0, 0)
    facts = []
    if play_id:
        installs = play_installs(play_id)
        facts.append(f"{installs} installs" if installs else "On Google Play")
    elif count >= 100:
        facts.append(f"{count:,} downloads")
    if stars >= 5:
        facts.append(f"{stars:,} stars")
    if not facts:
        facts.append(TAGLINES.get(repo, "Free"))
        if data and data["latestRelease"]:
            facts.append(html.escape(data["latestRelease"]["tagName"]))
    fact = ", ".join(facts)
    star = f'<path d="M32 206.500l2.600 5.300 5.800.8-4.200 4.100 1 5.800-5.200-2.700-5.200 2.700 1-5.800-4.200-4.100 5.800-.8z" fill="{accent}"/>' if rating else ""
    rated = f'<tspan>{html.escape(rating)}</tspan><tspan dx="14">{fact}</tspan>' if rating else fact
    if kind == "phone":
        ratio = {"playpresence": 1.777, "auto-clicker-extension": 1.49}.get(repo, 2.05)
        picture = glow(accent, 345, 130, 210) + phone(repo, 272, 34, 122, ratio, 6)
    elif kind == "photo":
        x, w = (205, 250) if repo == "DevToggle" else (90, 370)
        picture = f"""<linearGradient id="f"><stop stop-color="#fff" stop-opacity="0"/><stop offset=".55" stop-color="#fff"/></linearGradient>
<mask id="m"><rect x="{x}" width="{w}" height="250" fill="url(#f)"/></mask>
<image href="{art(repo + '.jpg')}" x="{x}" width="{w}" height="250" preserveAspectRatio="xMidYMid slice" mask="url(#m)"/>"""
    else:
        picture = (glow(accent, 330, 125, 190, .32)
                   + f'<clipPath id="i"><rect x="272" y="66" width="118" height="118" rx="27"/></clipPath>'
                     f'<image href="{icon_art(repo)}" x="272" y="66" width="118" height="118" clip-path="url(#i)"/>')
    icon = "" if kind == "icon" or repo == "worldwide-3d-map" else (
        f'<clipPath id="i"><rect x="24" y="24" width="46" height="46" rx="11"/></clipPath>'
        f'<image href="{icon_art(repo)}" x="24" y="24" width="46" height="46" clip-path="url(#i)"/>')
    return svg(410, 250, f"{name}: {line1} {line2} {f'Rated {rating}, ' if rating else ''}{fact}.", f"""{picture}
{icon}<text class="b" x="24" y="122" font-size="25" letter-spacing="-.7">{name}</text>
<text x="24" y="150" font-size="16">{line1}</text><text x="24" y="172" font-size="16">{line2}</text>
{star}<text x="{47 if rating else 24}" y="221" font-size="16" class="b">{rated}</text>""")


def level(count):
    return sum(count >= n for n in (1, 3, 7, 16))


def activity(calendar, stars, merged):
    dots = []
    weeks = calendar["weeks"][-53:]
    for w, week in enumerate(weeks):
        for day in week["contributionDays"]:
            shade = ("#1b1c21", "#4b4d57", "#858792", "#c4c6ce", "#ffffff")[level(day["contributionCount"])]
            dots.append(f'<rect x="{44 + (w + 53 - len(weeks)) * 14.08:.1f}" y="{150 + day["weekday"] * 14.08:.1f}" width="10.6" height="10.6" rx="3" fill="{shade}"/>')
    figures = ((44, calendar["totalContributions"], "contributions this year"), (330, stars, "stars"), (450, merged, "pull requests merged elsewhere"))
    return svg(830, 290, ", ".join(f"{n:,} {label}" for _, n, label in figures), "".join(
        f'<text class="b" x="{x}" y="84" font-size="48" letter-spacing="-1.6">{n:,}</text><text x="{x + 2}" y="114" font-size="21">{label}</text>'
        for x, n, label in figures) + "".join(dots))


def short(day):
    return f"{day.day} {day:%b}"


def streaks(days):
    """Current and longest run of days with contributions. A quiet today does not end the streak yet."""
    run = longest = 0
    for _, count in days:
        run = run + 1 if count else 0
        longest = max(longest, run)
    current = 0
    for _, count in reversed(days[:-1] if not days[-1][1] else days):
        if not count:
            break
        current += 1
    return current, longest


def plural(n, word):
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def small_card(value, line, colour):
    return svg(410, 140, f"{value} {line}", f"""{glow(colour, 400, 0, 260, .3)}
<text class="b" x="24" y="72" font-size="46" letter-spacing="-1.5">{value}</text><text x="26" y="106" font-size="17">{line}</text>""")


def streak_card(days):
    current, longest = streaks(days)
    return small_card(plural(current, "day"), f"current streak, longest is {plural(longest, 'day')}", "#ff8a3d")


def best_day_card(days):
    day, count = max(days, key=lambda d: d[1])
    return small_card(f"{count:,}", f"contributions on {short(day)}, my best day", "#46d78a")


def solved_card(issues):
    solved = sum(i["stateReason"] == "COMPLETED" for i in issues)
    return small_card(f"{solved:,} solved", f"bugs and ideas from users, out of {len(issues):,}", "#4d90ff")


def reply_card(issues):
    hours = reply_hours(issues, datetime.now(timezone.utc))
    value = plural(round(hours / 24), "day") if hours >= 48 else plural(max(1, round(hours)), "hour")
    return small_card(value, "is my usual time to reply to users", "#b06bff")


def saved(name):
    path = ROOT / f"data/{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def log_today(name, count):
    """GitHub keeps no history of these numbers, so save one per day."""
    return {**saved(name), datetime.now(timezone.utc).date().isoformat(): count}


def avatar(url):
    """GitHub blocks outside images inside a card, so build the picture in."""
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            raw = response.read()
    except OSError as error:
        print(f"Avatar failed: {error}")
        return ""
    kind = "png" if raw.startswith(b"\x89PNG") else "gif" if raw.startswith(b"GIF") else "jpeg"
    return f"data:image/{kind};base64,{base64.b64encode(raw).decode()}"


def latest_stars(people_by_repo):
    """Six people: the newest on each project first, then the newest overall. Nobody shows twice."""
    stars = sorted(((when, repo, login, url) for repo, people in people_by_repo.items() for when, login, url in people), reverse=True)
    first = list({star[1]: star for star in reversed(stars)}.values())
    people = {}
    for star in sorted(first, reverse=True) + stars:
        people.setdefault(star[2], star)
    return [(login, APPS[repo][0] if repo in APPS else repo, url)
            for _, repo, login, url in sorted(list(people.values())[:6], reverse=True)]


def stars_card(people):
    cells = []
    for i, (login, project, url) in enumerate(people):
        x, y = 44 + i % 3 * 252, 40 + i // 3 * 92
        name = login if len(login) <= 13 else login[:12] + "..."
        cells.append(f'<clipPath id="a{i}"><circle cx="{x + 30}" cy="{y + 30}" r="30"/></clipPath><circle cx="{x + 30}" cy="{y + 30}" r="30" fill="#24262d"/>'
                     f'<image href="{avatar(url)}" x="{x}" y="{y}" width="60" height="60" clip-path="url(#a{i})"/>'
                     f'<text class="b" x="{x + 74}" y="{y + 26}" font-size="21">{html.escape(name)}</text><text x="{x + 74}" y="{y + 52}" font-size="19">{html.escape(project)}</text>')
    return svg(830, 232, "Newest stars: " + ", ".join(f"{login} on {project}" for login, project, _ in people), "".join(cells))


def vote_cards(counts):
    total = sum(counts.values())
    cards = {}
    for key, (_, label, colour) in VOTES.items():
        share = counts[key] / total if total else 0
        cards[key] = svg(410, 92, f"{label}: {plural(counts[key], 'vote')}", f"""<text class="b" x="24" y="42" font-size="20" letter-spacing="-.4">{label}</text>
<text x="386" y="42" font-size="17" text-anchor="end">{plural(counts[key], 'vote')}</text>
<rect x="24" y="60" width="362" height="10" rx="5" fill="#24262d"/><rect x="24" y="60" width="{362 * share:.1f}" height="10" rx="5" fill="{colour}"/>""")
    return cards


def shipped(repos):
    """The newest release of each project. Drafts have no publish date, so they never show."""
    releases = sorted((max((r["publishedAt"], repo, r["tagName"]) for r in data["releases"]["nodes"] if r["publishedAt"])
                       for repo, data in repos.items() if data["latestRelease"]), reverse=True)[:5]
    rows, spoken = [], []
    for i, (published, repo, tag) in enumerate(releases):
        name = APPS[repo][0] if repo in APPS else repo
        day = datetime.fromisoformat(published.replace("Z", "+00:00"))
        date, tag, y = f"{day.day} {day:%b}", html.escape(tag), 92 + i * 41
        spoken.append(f"{name} {tag}, {date}")
        rows.append(f'<clipPath id="i{i}"><rect x="24" y="{y - 21}" width="30" height="30" rx="8"/></clipPath>'
                    f'<image href="{icon_art(repo)}" x="24" y="{y - 21}" width="30" height="30" clip-path="url(#i{i})"/>'
                    f'<text x="68" y="{y}" font-size="17"><tspan class="b">{name}</tspan><tspan dx="7">{tag}</tspan></text>'
                    f'<text x="386" y="{y}" font-size="16" text-anchor="end">{date}</text>')
    return svg(410, 290, "Just shipped: " + "; ".join(spoken),
               glow("#5b6cff", 400, 0, 300, .3) + '<text class="b" x="24" y="46" font-size="22" letter-spacing="-.6">Just shipped</text>' + "".join(rows))


def languages(nodes):
    sizes, colours = {}, {}
    for edge in (e for node in nodes for e in node["languages"]["edges"]):
        name = edge["node"]["name"]
        sizes[name] = sizes.get(name, 0) + edge["size"]
        colours[name] = edge["node"]["color"] or "#8b8d96"
    total = sum(sizes.values())
    top = sorted(sizes, key=lambda name: -sizes[name])[:5]
    bar, rows, spoken, x = [], [], [], 24.0
    for i, name in enumerate(top):
        share, y = sizes[name] / total, 122 + i * 33
        bar.append(f'<rect x="{x:.1f}" y="66" width="{share * 362:.1f}" height="16" fill="{colours[name]}"/>')
        x += share * 362
        spoken.append(f"{name} {share:.0%}")
        rows.append(f'<circle cx="31" cy="{y - 6}" r="6" fill="{colours[name]}"/><text class="b" x="48" y="{y}" font-size="17">{html.escape(name)}</text>'
                    f'<text x="386" y="{y}" font-size="17" text-anchor="end">{share:.0%}</text>')
    return svg(410, 290, "Languages in my public code: " + ", ".join(spoken),
               '<text class="b" x="24" y="46" font-size="22" letter-spacing="-.6">Languages I write</text>'
               '<clipPath id="bar"><rect x="24" y="66" width="362" height="16" rx="8"/></clipPath>'
               f'<g clip-path="url(#bar)"><rect x="24" y="66" width="362" height="16" fill="#3a3c44"/>{"".join(bar)}</g>{"".join(rows)}')


def project_links(repos):
    return ", ".join(f'<a href="{r["url"]}">{r["nameWithOwner"]}</a>' for r in repos)


def fill(readme, key, text):
    readme, n = re.subn(rf"(<!--{key}-->).*?(<!--/{key}-->)", lambda m: m[1] + text + m[2], readme, flags=re.S)
    if n != 1:
        raise SystemExit(f"README.md needs exactly one {key} block, found {n}")
    return readme


def main():
    assert [level(n) for n in (0, 1, 3, 7, 16)] == [0, 1, 2, 3, 4]
    assert streaks([(0, 1), (0, 1), (0, 0), (0, 2), (0, 0)]) == (1, 2)
    said = lambda when, who: {"createdAt": f"2026-01-0{when}T00:00:00Z", "author": who and {"login": who}}
    asked = lambda closed, *replies: {**said(1, "fan"), "closedAt": closed, "comments": {"nodes": list(replies)}}
    assert reply_hours([asked(None, said(2, None), said(3, "Nourddinak")), asked("2026-01-02T00:00:00Z"), asked(None)],
                       datetime(2026, 1, 9, tzinfo=timezone.utc)) == 48
    user, repos = fetch()
    issues = user_issues()
    merged = outside_repos()
    calendar = user["contributionsCollection"]["contributionCalendar"]
    days = [(date.fromisoformat(d["date"]), d["contributionCount"]) for w in calendar["weeks"] for d in w["contributionDays"]]
    history = {
        "BandLock-stars": log_today("BandLock-stars", repos["BandLock"]["stargazerCount"]),
        "new-stars": new_stars(saved("new-stars")),
    }
    rated = ratings()
    projects = sorted({r["nameWithOwner"]: r for r in merged}.values(), key=lambda r: -r["stargazerCount"])[:5]
    files = {
        "hero": hero(sum(map(downloads, repos.values()))),
        "BandLock": bandlock(repos["BandLock"], history["BandLock-stars"]),
        "activity": activity(calendar,
                             sum(r["stargazerCount"] for r in user["repositories"]["nodes"]),
                             len(merged)),
        "streak": streak_card(days),
        "best-day": best_day_card(days),
        "solved": solved_card(issues),
        "reply": reply_card(issues),
        "stars": stars_card(latest_stars(history["new-stars"]["people"])),
        **vote_cards(votes()),
        "shipped": shipped(repos),
        "languages": languages(user["repositories"]["nodes"]),
        **{repo: app_card(repo, repos.get(repo), rated.get(APPS[repo][4])) for repo in APPS},
    }
    readme = fill((ROOT / "README.md").read_text(encoding="utf-8"), "merges", project_links(projects))
    # write only once everything above has worked
    for name, numbers in history.items():
        (ROOT / f"data/{name}.json").write_text(json.dumps(numbers, indent=0) + "\n", encoding="utf-8", newline="\n")
    for name, text in files.items():
        (ROOT / f"assets/{name}.svg").write_text(text, encoding="utf-8", newline="\n")
    (ROOT / "README.md").write_text(readme, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
