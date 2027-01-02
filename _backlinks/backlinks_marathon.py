# -*- coding: utf-8 -*-
"""五站夜间外链马拉松（GitHub Actions 服务器侧运行，不依赖本机/云电脑/豆包）。

- 覆盖 5 个远供站点 × 免登录内容平台/目录站队列，按剩余时间均摊逐个探测。
- 每完成一步立即写入 _backlinks/logs 并 git push，保证中断不丢进度。
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse

import requests
from bs4 import BeautifulSoup

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "_build"))
import site_defs as D

LOG_PATH = os.path.join(HERE, "logs", "backlinks_marathon.json")
TZ = datetime.timezone(datetime.timedelta(hours=8))
EMAIL = "18766446695@163.com"
SITE_KEYS = list(D.SITE_ORDER)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": UA,
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

CUR = {}

OVERRIDES = {
    "zhiliu": {
        "title": "Nenghua DC Remote Power",
        "desc": "Nenghua DC remote power systems feed scattered loads 3-20 km away using head-end generators, isolation converters, remote terminals and outdoor cabinets.",
        "features": [
            "Central step-up, 3-20 km DC transmission, local step-down and outdoor distribution",
            "Head-end generators, modular racks, isolation converters and remote terminals",
            "Voltage-drop calculator and selection guide by distance, load and cable size",
            "Bilingual Chinese and English product data, schematics and online inquiry",
            "Manufacturer engineering support from Jinan Nenghua since 2009",
        ],
        "audience": "Plant engineers, system integrators and maintenance teams supplying power to scattered loads over long distances.",
        "use_case": "An engineer enters distance, load and DC voltage into the voltage-drop calculator, chooses a cable section and compares head-end, isolation and terminal equipment before requesting a quotation.",
        "differentiator": "Dedicated DC remote power site with a working voltage-drop calculator, practical cable sizing guidance and manufacturer product data in Chinese and English.",
    },
    "suidao": {
        "title": "Nenghua Tunnel Remote Power",
        "desc": "Nenghua tunnel remote power systems use central step-up at the portal and segmented step-down inside tunnels, with IP65/IP67 cabinets and modules.",
        "features": [
            "Central step-up at the portal and segmented step-down by fire zone or tunnel section",
            "IP65 outdoor cabinets and IP67 waterproof modules for damp and dusty tunnels",
            "Sizing by tunnel profile, cable route, load list and farthest-point voltage drop",
            "Applications for highway, rail, metro and utility tunnels and tunnel retrofits",
            "Bilingual product data, tunnel power schemes and online inquiry form",
        ],
        "audience": "Tunnel electromechanical engineers, EPC contractors and maintenance teams for highway, rail, metro and utility tunnels.",
        "use_case": "An engineer selects a portal head-end, isolation converters, section terminal units and IP65/IP67 outdoor cabinets based on tunnel length, traffic load and voltage-drop limits.",
        "differentiator": "Focused tunnel remote power resource with segmented design guidance, harsh-environment equipment and Chinese-English technical data from a manufacturer.",
    },
    "gaosu": {
        "title": "Nenghua Highway Remote Power",
        "desc": "Nenghua highway remote power systems feed ETC gantries, roadside sensors, cameras and toll stations with central step-up and sectioned DC circuits.",
        "features": [
            "Central step-up at the toll-station room with one main cable along the route",
            "Sectioned circuits for ETC gantries, roadside sensors, cameras and service areas",
            "Farthest-point voltage-drop calculation, SPD coordination and backup planning",
            "Outdoor cabinets, isolation converters and remote terminals for highway sites",
            "Bilingual product data, route design notes and online inquiry form",
        ],
        "audience": "Highway机电 engineers, ETC system integrators and operation teams for expressways and toll networks.",
        "use_case": "An engineer plans central step-up at a toll station, splits routes by section and checks farthest-point voltage drop, surge protection and backup before selecting equipment.",
        "differentiator": "Dedicated highway remote power site covering ETC gantries, route CCTV and roadside sensing with practical section design and bilingual manufacturer data.",
    },
    "cctv": {
        "title": "Nenghua CCTV Remote Power",
        "desc": "Nenghua CCTV remote power systems feed camera pole groups over a 300-400 V DC main line and step down to 48 V with IP67 pole-mounted modules.",
        "features": [
            "One central power point feeds a group of camera poles over a 300-400 V DC main line",
            "IP67 cast-aluminium pole or wall modules step down to 12, 24 or 48 V loads",
            "Avoids a separate mains connection at every camera pole",
            "Applications for safe-city, Xueliang, road traffic and campus CCTV projects",
            "Bilingual product data, voltage-drop guidance and online inquiry form",
        ],
        "audience": "Security system integrators, weak-current contractors and surveillance project owners for city, road and campus CCTV.",
        "use_case": "An integrator calculates the camera pole group load and distance, selects a central power supply, main cable and IP67 pole modules, then reviews product data and sends an inquiry.",
        "differentiator": "Focused CCTV remote power site explaining central 300-400 V DC feeding, pole-mounted step-down and IP67 protection with bilingual manufacturer specifications.",
    },
    "tongxin": {
        "title": "Nenghua Telecom Remote Power",
        "desc": "Nenghua telecom remote power systems serve 5G sites, microwave links, repeaters and edge rooms with DC 48 V modular racks, remote terminals and outdoor cabinets.",
        "features": [
            "Centralized DC 48 V power in the equipment room with local step-down at remote sites",
            "N+1 modular racks, remote terminals, outdoor cabinets and IP67 pole modules",
            "Compatible with 48 V telecom loads and remote monitoring interfaces",
            "Applications for 5G sites, microwave links, repeaters, remote sites and edge rooms",
            "Bilingual product data, configuration guidance and online inquiry form",
        ],
        "audience": "Telecom operators, tower companies and network integrators building 5G, microwave and remote access sites.",
        "use_case": "A network engineer estimates remote site distance and 48 V load, compares N+1 rack, isolation converter and outdoor cabinet options, then sends site parameters for a quotation.",
        "differentiator": "Dedicated telecom remote power site for 5G, microwave and repeater sites, with N+1 architecture, remote monitoring and bilingual manufacturer product data.",
    },
}

def _make_profile(key):
    s = D.SITES[key]
    o = OVERRIDES[key]
    long_desc = (
        o["desc"].rstrip(".") + ". " + (s.get("about_en") or "") +
        " The website provides product specifications, selection guidance, application notes, bilingual technical articles and an online inquiry form for engineers."
    )
    return {
        "key": key, "host": s["domain"], "site_url": f"https://{s['domain']}/",
        "rss_url": f"https://{s['domain']}/rss.xml", "title": o["title"], "author": o["title"],
        "desc": o["desc"], "long_desc": long_desc,
        "features": "\n".join(o["features"]), "audience": o["audience"],
        "use_case": o["use_case"], "differentiator": o["differentiator"],
    }

PROFILES = {k: _make_profile(k) for k in SITE_KEYS}

def apply_site(key):
    CUR.clear(); CUR.update(PROFILES[key])
    global SITE_URL, SITE_HOST, RSS_URL, TITLE, SHORT_DESC, LONG_DESC, FEATURES, AUDIENCE, USE_CASE, DIFFERENTIATOR
    SITE_URL = CUR["site_url"]; SITE_HOST = CUR["host"]; RSS_URL = CUR["rss_url"]
    TITLE = CUR["title"]; SHORT_DESC = CUR["desc"]; LONG_DESC = CUR["long_desc"]
    FEATURES = CUR["features"]; AUDIENCE = CUR["audience"]; USE_CASE = CUR["use_case"]; DIFFERENTIATOR = CUR["differentiator"]

def validate_copy():
    checks = [("TITLE",TITLE,2,30),("DESC",SHORT_DESC,50,250),("FULL",LONG_DESC,300,1000),("FEATURES",FEATURES,100,640),("AUDIENCE",AUDIENCE,30,200),("USE_CASE",USE_CASE,60,260),("DIFFERENTIATOR",DIFFERENTIATOR,25,280)]
    for name,val,lo,hi in checks:
        if not (lo <= len(val) <= hi):
            raise ValueError("%s length %d outside %d-%d for %s" % (name,len(val),lo,hi,TITLE))
    lines=FEATURES.splitlines()
    if not (3 <= len(lines) <= 5): raise ValueError("FEATURES must have 3-5 lines")
    for line in lines:
        if not (10 <= len(line) <= 120): raise ValueError("feature line length %d outside 10-120: %s" % (len(line),line))

# 前 4 个为优先尝试；其余为待探测的通用目录站（页面若无验证码且字段可映射，会自动提交）。
QUEUE = [
    {"key": "telegraph", "name": "Telegraph", "kind": "telegraph", "target": "https://telegra.ph/"},
    {"key": "writeas", "name": "Write.as", "kind": "writeas", "target": "https://write.as/"},
    {"key": "go-findyou", "name": "Go-FindYou.de", "kind": "generic", "target": "https://www.go-findyou.de/eintrag-einreichen"},
    {"key": "informationcrawler", "name": "InformationCrawler", "kind": "generic", "target": "https://www.informationcrawler.com/submit.php"},
    {"key": "linksstart", "name": "Linksstart.nl", "kind": "generic", "target": "https://www.linksstart.nl/nieuwe_link.php"},
    # 以下为待探测目录（来自 Hyklinks / BlogHints 候选池，按顺序逐个探测；验证码/登录/付费会自动跳过）
    {"key": "probe_freeseolink", "name": "FreeSeoLink.org", "kind": "generic", "target": "https://www.freeseolink.org/submit.php"},
    {"key": "probe_lemon", "name": "Lemon Directory", "kind": "generic", "target": "http://www.lemon-directory.com/submit.php"},
    {"key": "probe_redlinker", "name": "Red Linker", "kind": "generic", "target": "http://www.redlinker.com/submit.php"},
    {"key": "probe_alivelinks", "name": "Alive Links", "kind": "generic", "target": "http://www.alivelinks.org/submit.php"},
    {"key": "probe_kizex", "name": "Kizex", "kind": "generic", "target": "https://www.kizex.com/submit.php"},
    {"key": "probe_poordirectory", "name": "Poor Directory", "kind": "generic", "target": "https://www.poordirectory.com/submit.php"},
    {"key": "probe_bluesparkle", "name": "Blue Sparkle Directory", "kind": "generic", "target": "https://www.bluesparkledirectory.com/submit.php"},
    {"key": "probe_royaldirectory", "name": "Royal Directory", "kind": "generic", "target": "https://www.royaldirectory.biz/submit.php"},
    {"key": "probe_sublimelink", "name": "Sublime Link", "kind": "generic", "target": "http://www.sublimelink.org/submit.php"},
    {"key": "probe_bluebook", "name": "BlueBook Directory", "kind": "generic", "target": "https://www.bluebook-directory.com/submit.php"},
    {"key": "probe_sitepromotion", "name": "SitePromotionDirectory", "kind": "generic", "target": "https://www.sitepromotiondirectory.com/submit.php"},
    {"key": "probe_greylinker", "name": "Grey Linker", "kind": "generic", "target": "http://www.greylinker.com/submit.php"},
    {"key": "probe_caida", "name": "Caida", "kind": "generic", "target": "https://caida.eu/submit.php"},
    {"key": "probe_targetlink", "name": "Target Link", "kind": "generic", "target": "http://www.targetlink.biz/submit.php"},
    {"key": "probe_uniquelisting", "name": "Unique Listing", "kind": "generic", "target": "https://www.uniquelisting.com/submit.php"},
    {"key": "probe_blackgreen", "name": "Black Green Directory", "kind": "generic", "target": "https://www.blackgreendirectory.com/submit.php"},
    {"key": "probe_directory9", "name": "Directory 9", "kind": "generic", "target": "https://www.directory9.biz/submit.php"},
    {"key": "probe_ultimatedir", "name": "Ultimate Dir", "kind": "generic", "target": "https://www.ultimatedir.com/submit.php"},
    {"key": "probe_prolink", "name": "Pro Link Directory", "kind": "generic", "target": "https://www.prolinkdirectory.com/submit.php"},
    {"key": "probe_trafficdirectory", "name": "Traffic Directory", "kind": "generic", "target": "https://www.trafficdirectory.org/submit.php"},
    {"key": "probe_familydir", "name": "Family Dir", "kind": "generic", "target": "https://www.familydir.com/submit.php"},
    {"key": "probe_yellowlinker", "name": "Yellow Linker", "kind": "generic", "target": "http://www.yellowlinker.com/submit.php"},
    {"key": "probe_redditdirectory", "name": "Reddit Directory", "kind": "generic", "target": "https://www.reddit-directory.com/submit.php"},
    {"key": "probe_activewebdir", "name": "Active Web Dir", "kind": "generic", "target": "https://www.activewebdir.com/submit.html"},
    {"key": "probe_ilink", "name": "iLink Directory", "kind": "generic", "target": "https://www.ilinkdirectory.com/submit.html"},
    {"key": "probe_qualitylinks", "name": "Quality Links Dir", "kind": "generic", "target": "https://www.qualitylinksdir.com/submit.html"},
    {"key": "probe_elitedir", "name": "Elite Dir", "kind": "generic", "target": "https://www.elitedir.com/submit-a-listing.html"},
    {"key": "probe_ayroo", "name": "Ayroo", "kind": "generic", "target": "https://www.ayroo.com/submit-a-listing/"},
    {"key": "probe_acedir", "name": "Ace Dir", "kind": "generic", "target": "https://www.acedir.com/submit-a-listing/"},
    {"key": "probe_primeLinks", "name": "Prime Links Directory", "kind": "generic", "target": "https://www.primelinksdirectory.com/submit-a-link.html"},
    {"key": "probe_apexdir", "name": "Apex Dir", "kind": "generic", "target": "https://www.apexdir.com/submit.html"},
]


def now_iso():
    return datetime.datetime.now(TZ).isoformat(timespec="seconds")


def load_state(path):
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                s = json.load(f)
            if isinstance(s, dict) and isinstance(s.get("targets"), dict):
                return s
        except Exception:
            pass
    return {"updated_at": None, "last_run": None, "targets": {}}


def save_state(path, state):
    state["updated_at"] = now_iso()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def visible_text(resp):
    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return re.sub(r"\s+", " ", soup.get_text(" ", strip=True))


def short(s, n=260):
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


def git_sync(msg):
    """把状态与日志提交回 main；失败只打印，不中断夜间任务。"""
    rels = ["_backlinks/logs"]
    try:
        subprocess.run(["git", "add"] + rels, cwd=ROOT, check=True, capture_output=True, text=True)
        st = subprocess.run(["git", "status", "--porcelain", "--"] + rels, cwd=ROOT, capture_output=True, text=True)
        if not st.stdout.strip():
            return True
        subprocess.run(["git", "commit", "-m", msg], cwd=ROOT, check=True, capture_output=True, text=True)
        subprocess.run(["git", "pull", "--rebase", "origin", "main"], cwd=ROOT, check=False, capture_output=True, text=True)
        p = subprocess.run(["git", "push", "origin", "HEAD:main"], cwd=ROOT, capture_output=True, text=True)
        if p.returncode != 0:
            print("[marathon] git push failed:", short(p.stderr or p.stdout, 200), flush=True)
            return False
        return True
    except Exception as e:
        print("[marathon] git_sync error:", short(e, 200), flush=True)
        return False


# ---------------------------------------------------------------------------
# 内容平台：Telegraph / Write.as
# ---------------------------------------------------------------------------

def attempt_telegraph(timeout=30):
    apply_site(CUR["key"])
    s = requests.Session()
    s.headers.update(HEADERS)
    try:
        r = s.post("https://api.telegra.ph/createAccount",
                   data={"short_name": "NenghuaPower", "author_name": CUR["author"], "author_url": SITE_URL}, timeout=timeout)
    except Exception as e:
        return {"status": "failed", "detail": "Telegraph API 请求失败: %s" % short(e, 180)}
    if r.status_code != 200:
        return {"status": "failed", "http": r.status_code, "detail": "Telegraph createAccount HTTP %s: %s" % (r.status_code, short(r.text, 140))}
    try:
        token = (r.json().get("result") or {}).get("access_token")
    except Exception:
        return {"status": "failed", "http": r.status_code, "detail": "Telegraph createAccount 非 JSON 响应"}
    if not token:
        return {"status": "failed", "detail": "Telegraph 未返回 access_token: %s" % short(r.text, 160)}
    title = TITLE + " Selection Notes"
    content = [
        {"tag": "p", "children": [SHORT_DESC]},
        {"tag": "p", "children": [LONG_DESC]},
        {"tag": "p", "children": [
            "Official website: ",
            {"tag": "a", "attrs": {"href": SITE_URL, "target": "_blank"}, "children": [TITLE]},
        ]},
    ]
    try:
        r2 = s.post("https://api.telegra.ph/createPage",
                    data={"access_token": token, "title": title, "author_name": CUR["author"],
                          "author_url": SITE_URL, "content": json.dumps(content, ensure_ascii=False), "return_content": "false"},
                    timeout=timeout)
    except Exception as e:
        return {"status": "failed", "detail": "Telegraph createPage 请求失败: %s" % short(e, 180)}
    if r2.status_code != 200:
        return {"status": "failed", "http": r2.status_code, "detail": "Telegraph createPage HTTP %s: %s" % (r2.status_code, short(r2.text, 140))}
    try:
        data = r2.json().get("result") or {}
    except Exception:
        data = {}
    url = data.get("url") or ""
    if url.startswith("/"):
        url = "https://telegra.ph" + url
    if not url:
        return {"status": "failed", "detail": "Telegraph createPage 未返回 URL: %s" % short(r2.text, 160)}
    try:
        rv = s.get(url, timeout=20)
        if rv.status_code == 200 and SITE_HOST in rv.text:
            return {"status": "published", "url": url, "http": rv.status_code, "detail": "Telegraph 文章已上线，正文含官网链接"}
    except Exception:
        pass
    return {"status": "submitted", "url": url, "detail": "Telegraph API 返回页面 URL，待核验"}


def attempt_writeas(timeout=30):
    body = "# %s Selection Notes\n\n%s\n\n%s\n\nOfficial website: [%s](%s)\n" % (TITLE, SHORT_DESC, LONG_DESC, TITLE, SITE_URL)
    s = requests.Session()
    s.headers.update(HEADERS)
    s.headers.update({"Content-Type": "application/json", "Accept": "application/json"})
    try:
        r = s.post("https://write.as/api/posts", data=json.dumps({"body": body}), timeout=timeout)
    except Exception as e:
        return {"status": "failed", "detail": "Write.as 请求失败: %s" % short(e, 180)}
    if r.status_code not in (200, 201):
        return {"status": "failed", "http": r.status_code, "detail": "Write.as HTTP %s: %s" % (r.status_code, short(r.text, 140))}
    try:
        data = (r.json().get("data") or {})
    except Exception:
        data = {}
    url = data.get("url") or ""
    if not url and data.get("id"):
        url = "https://write.as/%s" % data.get("id")
    if not url:
        return {"status": "failed", "http": r.status_code, "detail": "Write.as 未返回文章 URL: %s" % short(r.text, 160)}
    try:
        rv = s.get(url, headers={k: v for k, v in HEADERS.items()}, timeout=20)
        if rv.status_code == 200 and SITE_HOST in rv.text:
            return {"status": "published", "url": url, "http": rv.status_code, "detail": "Write.as 匿名文章已上线，正文含官网链接"}
    except Exception:
        pass
    return {"status": "submitted", "url": url, "detail": "Write.as API 返回文章 URL，待核验"}


# ---------------------------------------------------------------------------
# 通用 HTTP 表单探测 / 提交（仅对无验证码、无密码字段的简单免登录目录）
# ---------------------------------------------------------------------------

URL_RE = re.compile(r"(^|_|\[)(url|website|site|site_url|siteurl|website_url|websiteurl|web|link|links|linkurl|homepage)(_|\]|$)", re.I)
TITLE_RE = re.compile(r"(^|_|\[)(title|sitename|site_title|site_name|name|name_of_site|company|business|firm|naam|titel|nom)(_|\]|$)", re.I)
DESC_RE = re.compile(r"(desc|description|omschrijving|about|message|beschreibung|opis|tagline|summary|details)", re.I)
EMAIL_RE = re.compile(r"(email|e-mail|mail)", re.I)
CAPTCHA_RE = re.compile(r"captcha|turnstile|recaptcha|hcaptcha|are you human|not a robot", re.I)
ERROR_RE = re.compile(
    r"an error has occured|an error has occurred|error occurred|error has occurred|invalid (url|website|email|link)|"
    r"please (enter|fill|provide)|required field|missing required|captcha|security check failed|too many requests|"
    r"already (listed|submitted|exists)|submission failed|access denied|forbidden|not allowed|"
    r"错误|验证码|失败", re.I)
SUCCESS_RE = re.compile(
    r"thank you|thanks|success|submitted|submission received|pending|awaiting|under review|in the queue|"
    r"received|approved|added successfully|listing added|will be reviewed|review within|erfolgreich|überprüfung|"
    r"schválen|schvalen|thanks,|successfully", re.I)
BAD_OPTION_RE = re.compile(r"featured|paid|premium|express|ultimate|sponsor|\\$|€|£", re.I)
GOOD_OPTION_RE = re.compile(
    r"industrial|electrical|electronics|electric|energy|engineering|manufactur|technology|business|"
    r"computers?|science|general|other|misc|zakelijk|energie|industrial goods", re.I)


def attr_key(e):
    return (e.get("name") or e.get("id") or e.get("placeholder") or "").strip()


def decode_resp(r):
    try:
        return r.content.decode("utf-8")
    except Exception:
        try:
            return r.content.decode(r.apparent_encoding or "latin-1", errors="replace")
        except Exception:
            return r.text


def select_choice(select_el):
    opts = select_el.find_all("option")
    if not opts:
        return None
    valid = [(o.get("value"), o.get_text(" ", strip=True)) for o in opts if (o.get("value") is not None and o.get("value") != "")]
    # 先按关键词找非付费选项
    for v, t in valid:
        if GOOD_OPTION_RE.search(t) and not BAD_OPTION_RE.search(t):
            return v
    for v, t in valid:
        if not BAD_OPTION_RE.search(t) and not re.search(r"select|choose|category|rubriek|kategorie|\[top\]", t, re.I):
            return v
    return valid[0][0] if valid else None


def try_generic(entry, timeout=25):
    url = entry["target"]
    s = requests.Session()
    s.headers.update(HEADERS)
    try:
        r = s.get(url, timeout=timeout, allow_redirects=True)
    except Exception as e:
        return {"status": "failed", "detail": "GET 失败: %s" % short(e, 180)}
    if r.status_code != 200 or not r.text:
        return {"status": "failed", "http": r.status_code, "detail": "GET HTTP %s / 空响应" % r.status_code}
    html_text = decode_resp(r)
    if CAPTCHA_RE.search(html_text):
        return {"status": "skipped", "detail": "页面含验证码/Cloudflare 防护，跳过"}
    soup = BeautifulSoup(html_text, "html.parser")
    forms = soup.find_all("form")
    best = None
    for f in forms:
        fields = [e for e in f.find_all(["input", "textarea", "select"]) if e.get("name")]
        if not fields:
            continue
        if any((e.get("type") or "").lower() == "password" for e in fields):
            continue
        names = [e.get("name") for e in fields]
        has_url = any(e.get("type") == "url" or URL_RE.search(e.get("name") or "") for e in fields)
        if not has_url:
            continue
        best = f
        break
    if best is None:
        return {"status": "skipped", "detail": "未发现含 URL 字段的免登录表单"}
    form_text = str(best)
    if CAPTCHA_RE.search(form_text) or "g-recaptcha" in form_text or "cf-turnstile" in form_text or "h-captcha" in form_text:
        return {"status": "skipped", "detail": "表单含验证码，跳过"}
    method = (best.get("method") or "post").lower()
    action = best.get("action") or r.url
    action = urllib.parse.urljoin(r.url, action)
    enctype = (best.get("enctype") or "").lower()
    data = {}
    errors = []
    cat_selects = []
    for e in best.find_all(["input", "textarea", "select"]):
        nm = e.get("name")
        if not nm:
            continue
        typ = (e.get("type") or "text").lower()
        if typ in ("submit", "button", "image", "reset", "file"):
            continue
        if typ == "hidden":
            data[nm] = e.get("value") or ""
            continue
        if typ == "checkbox":
            label = nm + " " + (e.get("id") or "")
            if re.search(r"terms|agree|rules|privacy|gdpr|confirm|consent|accept", label, re.I):
                data[nm] = e.get("value") or "on"
            continue
        if typ == "radio":
            # 仅处理同一 name 一次
            if nm in data:
                continue
            group = best.find_all("input", {"name": nm, "type": "radio"})
            picks = []
            for g in group:
                gid = g.get("id") or ""
                lab = soup.find("label", {"for": gid}) if gid else None
                txt = " ".join(filter(None, [lab.get_text(" ", strip=True) if lab else "", g.get("value") or ""]))
                picks.append((g, txt))
            good = [g for g, t in picks if re.search(r"free|regular|basic|standard|free listing", t, re.I) and not BAD_OPTION_RE.search(t)]
            if good:
                data[nm] = good[0].get("value") or "on"
            elif entry.get("allow_any_radio"):
                data[nm] = picks[0][0].get("value") if picks else ""
            continue
        if e.name == "select":
            if re.search(r"cat", nm, re.I):
                cat_selects.append(e)
            continue
        key = attr_key(e) or nm
        val = None
        if typ == "url" or URL_RE.search(nm):
            val = SITE_URL
        elif typ == "email" or EMAIL_RE.search(nm):
            val = EMAIL
        elif e.name == "textarea" or DESC_RE.search(nm):
            val = SHORT_DESC if len(SHORT_DESC) < 200 else LONG_DESC
        elif TITLE_RE.search(nm):
            val = TITLE
        if val is not None:
            data[nm] = val
    # 填充分类下拉（按页面顺序逐个选择；优先非付费行业类）
    for sel in cat_selects:
        v = select_choice(sel)
        if v is not None:
            data[sel.get("name")] = v
    # 如果含 LINK_TYPE 但没选到免费项，放弃
    if any(e.get("name") == "LINK_TYPE" for e in best.find_all("input")) and "LINK_TYPE" not in data:
        return {"status": "skipped", "detail": "仅见付费/特殊链接类型，未匹配免费档"}
    if not any(v == SITE_URL for v in data.values()):
        return {"status": "skipped", "detail": "未能映射 URL 字段"}
    if not any(v == TITLE for v in data.values()):
        return {"status": "skipped", "detail": "未能映射标题字段"}
    # 旧式 PHP 提交补全
    names = {e.get("name") for e in best.find_all(["input", "textarea", "select"]) if e.get("name")}
    if "formSubmitted" in names:
        data.setdefault("formSubmitted", "1")
    if "continue" in names:
        data.setdefault("continue", "Continue...")
    if "AGREERULES" in names:
        data.setdefault("AGREERULES", "on")
    if "OWNER_NEWSLETTER_ALLOW" in names:
        data.pop("OWNER_NEWSLETTER_ALLOW", None)

    headers = {"Referer": r.url, "Origin": "https://%s" % urllib.parse.urlparse(action).netloc}
    try:
        if "multipart/form-data" in enctype or "multipart" in form_text.lower():
            r2 = s.post(action, data=data, files={"__dummy__": ("", "")}, headers=headers, timeout=timeout, allow_redirects=True)
        else:
            r2 = s.post(action, data=data, headers=headers, timeout=timeout, allow_redirects=True)
    except Exception as e:
        return {"status": "failed", "detail": "POST 失败: %s" % short(e, 180)}
    text = visible_text(r2)
    low = text.lower()
    if ERROR_RE.search(text):
        return {"status": "failed", "http": r2.status_code, "url": r2.url, "detail": "提交后返回报错: %s" % short(text, 220)}
    if SUCCESS_RE.search(text) or r2.status_code in (301, 302, 303):
        return {"status": "submitted", "http": r2.status_code, "url": r2.url, "detail": "自动填表提交成功: %s" % short(text, 220)}
    return {"status": "failed", "http": r2.status_code, "url": r2.url, "detail": "未识别到成功提示: %s" % short(text, 220)}



def dispatch(entry):
    kind = entry.get("kind")
    if kind == "telegraph":
        return attempt_telegraph()
    if kind == "writeas":
        return attempt_writeas()
    return try_generic(entry)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--end", default="2026-12-27T06:45:00+08:00", help="北京时间结束时间（ISO8601）")
    ap.add_argument("--site", default="", help="只处理指定站点 key（zhiliu/suidao/gaosu/cctv/tongxin）")
    ap.add_argument("--only", default="", help="只尝试指定渠道 key")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--git-sync", action="store_true")
    a = ap.parse_args()
    if a.site and a.site not in SITE_KEYS:
        print("unknown site key:", a.site); return 2
    active_sites = [a.site] if a.site else SITE_KEYS
    # validate copy for all active sites
    for k in active_sites:
        apply_site(k); validate_copy()
    states = {}
    for k in active_sites:
        states[k] = load_state(os.path.join(HERE, "logs", f"backlinks_state_{k}.json"))
    # combined log
    log = {"updated_at": now_iso(), "ends_at": a.end, "attempts": []}
    if os.path.exists(LOG_PATH):
        try:
            old = json.load(open(LOG_PATH, encoding="utf-8"))
            if old.get("ends_at") == a.end and isinstance(old.get("attempts"), list):
                log["attempts"] = old["attempts"]
        except Exception:
            pass
    # build interleaved todo: channel first, then 5 sites
    todo = []
    for q in QUEUE:
        for k in active_sites:
            st = states[k]["targets"].get(q["key"], {}).get("status")
            if st in ("published", "submitted", "awaiting_email", "skipped", "failed"):
                continue
            todo.append((k, q))
    if a.only:
        todo = [(k, q) for k, q in todo if q["key"] == a.only]
    if a.dry_run:
        print(json.dumps({"dry_run": True, "now": now_iso(), "end": a.end, "queue_per_site": len(QUEUE),
                          "todo": len(todo), "first_todo": [f"{k}:{q['key']}" for k, q in todo[:12]]}, ensure_ascii=False, indent=2))
        return 0
    end = datetime.datetime.fromisoformat(a.end)
    if end.tzinfo is None:
        end = end.replace(tzinfo=TZ)
    now = datetime.datetime.now(TZ)
    if now >= end:
        print("[marathon] window already ended at", a.end, "now", now_iso()); return 0
    if a.only and todo:
        todo = todo[:1]
    print("[marathon] start %s end %s todo=%d sites=%s" % (now_iso(), a.end, len(todo), ",".join(active_sites)), flush=True)
    idx = 0
    while idx < len(todo):
        now = datetime.datetime.now(TZ)
        if now >= end:
            break
        site_key, q = todo[idx]
        idx += 1
        apply_site(site_key)
        print("[marathon] (%d/%d) %s :: %s %s" % (idx, len(todo), site_key, q["key"], q["name"]), flush=True)
        try:
            res = dispatch(q)
        except Exception as e:
            res = {"status": "failed", "detail": "exception: %s" % short(e, 200)}
        rec = {"at": now_iso(), "site": site_key, "key": q["key"], "name": q["name"], "target": q["target"], **res}
        log["attempts"].append(rec)
        st = states[site_key]
        old = st["targets"].get(q["key"], {})
        if old.get("status") not in ("published", "submitted", "awaiting_email"):
            st["targets"][q["key"]] = {k: v for k, v in rec.items() if k not in ("at", "key", "site")}
            st["targets"][q["key"]]["at"] = rec["at"]
            st["targets"][q["key"]]["name"] = q["name"]
        st["last_run"] = {"at": rec["at"], "processed": [{"site": site_key, "key": q["key"], "status": rec.get("status"), "detail": short(rec.get("detail"), 160)}]}
        save_state(os.path.join(HERE, "logs", f"backlinks_state_{site_key}.json"), st)
        log["updated_at"] = now_iso()
        log["counts"] = {k: sum(1 for x in log["attempts"] if x.get("site") == k) for k in SITE_KEYS}
        try:
            with open(LOG_PATH, "w", encoding="utf-8") as f:
                json.dump(log, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print("[marathon] log write error", short(e, 120), flush=True)
        print("[marathon] result", json.dumps(rec, ensure_ascii=False)[:500], flush=True)
        if a.git_sync:
            git_sync("night-backlinks: %s %s %s" % (site_key, q["key"], rec.get("status")))
        now2 = datetime.datetime.now(TZ)
        if idx >= len(todo) or now2 >= end:
            break
        rem = len(todo) - idx
        wait = (end - now2).total_seconds() / max(1, rem)
        wait = max(30, min(900, wait))
        target_t = now2 + datetime.timedelta(seconds=wait)
        print("[marathon] sleep %.0fs" % wait, flush=True)
        while datetime.datetime.now(TZ) < target_t and datetime.datetime.now(TZ) < end:
            time.sleep(min(30, max(1, (target_t - datetime.datetime.now(TZ)).total_seconds())))
    summary = {}
    for k in active_sites:
        at = [x for x in log["attempts"] if x.get("site") == k]
        summary[k] = {"attempted": len(at), "published": sum(1 for x in at if x.get("status") == "published"), "submitted": sum(1 for x in at if x.get("status") == "submitted"), "skipped": sum(1 for x in at if x.get("status") == "skipped"), "failed": sum(1 for x in at if x.get("status") == "failed")}
    log["summary"] = summary; log["finished_at"] = now_iso(); log["updated_at"] = now_iso()
    try:
        with open(LOG_PATH, "w", encoding="utf-8") as f:
            json.dump(log, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    if a.git_sync:
        git_sync("night-backlinks: finished")
    print("[marathon] finished", json.dumps(summary, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
