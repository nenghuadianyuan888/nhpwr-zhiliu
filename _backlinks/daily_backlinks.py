# -*- coding: utf-8 -*-
"""五站每日外链自动发布（GitHub Actions 服务器侧 cron 运行，不依赖本机/云电脑/豆包）。

渠道（全部免登录）：
  terralink    https://rjcwild.xyz/add.php                 免登录目录站，提交即收录
  meweblink    https://meweblink.com/submit/               免登录目录站，填写后自动收录
  chipjourney  https://chipjourney.com/directory/submit/   免登录目录站，自动安检后收录
  develif      https://develif.com/api/submit              免登录目录站，仅接受主域 https://nhpwr.com/
  zearches     https://zearches.com/submit.php             免登录提交，但发布需邮箱验证码（记为 pending_email_verification）
  同模板免登录目录站 7 个（quukke/win55stm/premiumfreethemes/winsparkcl/womokc/register12/register84）
              均为 /add.php 五字段表单（url/category_id/title/description/email），无验证码，提交即收录
  telegraph    https://api.telegra.ph                      每日新建一页，指向当日新发布的技术文章

状态：_backlinks/logs/daily_state_<site>.json
用法：
  python3 _backlinks/daily_backlinks.py --site zhiliu [--only terralink,telegraph] [--dry-run] [--git-sync]
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "_build"))

import backlinks_marathon as bm  # 复用各站英文档案 PROFILES 与校验

TZ = datetime.timezone(datetime.timedelta(hours=8))
EMAIL = "18766446695@163.com"
ROOT_DOMAIN_URL = "https://nhpwr.com/"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

CHANNELS = ["terralink", "meweblink", "chipjourney", "zearches", "develif", "quukke", "win55stm",
            "premiumfreethemes", "winsparkcl", "womokc", "register12", "register84", "crossroads66",
            "roster60", "cornerstone85", "meadow44", "bindery55", "anchor59", "junction77", "keystone54",
            "broadside", "bindery75", "manifest68", "marginalia", "lodestone79", "meadow9", "beacon9",
            "parchment68", "portfolio81", "bindery37", "field41", "grove", "colophon80", "herald34",
            "compass89", "bulletin", "marginalia95", "meridian72", "thicket30", "log43", "codex41",
            "meadow78", "waypoint18", "landmark22", "roster43", "almanac30", "nexus", "curlship",
            "risecsp", "zypid", "telegraph"]
DONE_STATUS = ("published", "submitted", "pending_email_verification", "root_domain_only")
DWELL = 22  # 部分目录站要求“停留几秒”才接受提交


def now_iso():
    return datetime.datetime.now(TZ).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def state_path(key):
    return os.path.join(HERE, "logs", f"daily_state_{key}.json")


def load_state(key):
    p = state_path(key)
    if os.path.exists(p):
        try:
            d = json.load(open(p, encoding="utf-8"))
            if isinstance(d, dict):
                d.setdefault("directories", {})
                d.setdefault("telegraph", {}).setdefault("pages", [])
                return d
        except Exception:
            pass
    return {"site": key, "directories": {}, "telegraph": {"pages": []}}


def save_state(key, st):
    st["updated_at"] = now_iso()
    p = state_path(key)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    json.dump(st, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def git_sync(msg):
    try:
        subprocess.run(["git", "add", "_backlinks/logs"], cwd=ROOT, check=True, capture_output=True, text=True)
        st = subprocess.run(["git", "status", "--porcelain", "--", "_backlinks/logs"], cwd=ROOT, capture_output=True, text=True)
        if not st.stdout.strip():
            return True
        subprocess.run(["git", "commit", "-m", msg], cwd=ROOT, check=True, capture_output=True, text=True)
        subprocess.run(["git", "pull", "--rebase", "origin", "main"], cwd=ROOT, capture_output=True, text=True)
        p = subprocess.run(["git", "push", "origin", "HEAD:main"], cwd=ROOT, capture_output=True, text=True)
        if p.returncode != 0:
            print("[backlinks] git push failed:", (p.stderr or p.stdout)[:200], flush=True)
            return False
        return True
    except Exception as e:
        print("[backlinks] git_sync error:", str(e)[:200], flush=True)
        return False


def retry(method, url, tries=3, timeout=40, session=None, **kw):
    last = None
    for i in range(tries):
        try:
            cli = session or requests
            return cli.request(method, url, timeout=timeout, **kw)
        except Exception as e:  # noqa
            last = e
            time.sleep(4 * (i + 1))
    raise last


def visible(resp):
    t = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", resp.text)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", t)


# ---------------------------------------------------------------------------
# TerraLink  https://rjcwild.xyz/add.php
# ---------------------------------------------------------------------------
def attempt_terralink(p, key):
    s = requests.Session()
    s.headers.update(HEADERS)
    r = retry("GET", "https://rjcwild.xyz/add.php", session=s)
    if r.status_code != 200 or 'name="url"' not in r.text:
        return {"status": "failed", "detail": f"表单页异常 HTTP {r.status_code}"}
    data = {"url": p["site_url"], "category_id": "12", "title": p["title"],
            "description": p["desc"], "email": EMAIL}
    r2 = retry("POST", "https://rjcwild.xyz/add.php", session=s, data=data,
               headers={"Referer": "https://rjcwild.xyz/add.php", "Origin": "https://rjcwild.xyz"})
    if r2.status_code != 200:
        return {"status": "failed", "detail": f"提交 HTTP {r2.status_code}"}
    chk = retry("GET", "https://rjcwild.xyz/", session=s)
    listed = p["host"] in chk.text
    if listed:
        return {"status": "published", "url": "https://rjcwild.xyz/category/machinery-plant",
                "detail": "TerraLink 已收录，首页 Recently Added 可见站点链接"}
    return {"status": "submitted", "url": "https://rjcwild.xyz/", "detail": "已提交，首页暂未出现，待下轮复核"}


# ---------------------------------------------------------------------------
# MeWebLink  https://meweblink.com/submit/
# ---------------------------------------------------------------------------
def attempt_meweblink(p, key):
    s = requests.Session()
    s.headers.update(HEADERS)
    r = retry("GET", "https://meweblink.com/submit/", session=s)
    m = re.search(r'name="csrf" value="([0-9a-f]+)"', r.text)
    if r.status_code != 200 or not m:
        return {"status": "failed", "detail": f"表单页异常 HTTP {r.status_code}"}
    time.sleep(DWELL)
    data = [("csrf", m.group(1)), ("url", p["site_url"]), ("title", p["title"]), ("description", p["desc"]),
            ("category_id", "2"), ("website_type", "business"), ("full_description", p["long_desc"]),
            ("features", p["features"]), ("audience", p["audience"]), ("use_case", p["use_case"]),
            ("differentiator", p["differentiator"]), ("pricing", "contact"), ("access", "none"),
            ("contact_email", EMAIL), ("company_website", ""),
            ("language_choices[]", "English"), ("language_choices[]", "Chinese (Simplified)")]
    r2 = retry("POST", "https://meweblink.com/submit/", session=s, data=data,
               headers={"Referer": "https://meweblink.com/submit/", "Origin": "https://meweblink.com"})
    if "submission-success" in r2.url or "now listed" in r2.text.lower():
        slug = p["host"].replace(".", "-")
        url = "https://meweblink.com/submit/"
        try:
            d = retry("GET", "https://meweblink.com/directory/", session=s)
            mm = re.search(r'(/site/\d+-%s/)' % re.escape(slug), d.text)
            if mm:
                url = "https://meweblink.com" + mm.group(1)
        except Exception:
            pass
        return {"status": "published", "url": url, "detail": "MeWebLink 自动审核通过并已收录"}
    t = visible(r2) if r2.status_code else ""
    if r2.status_code == 422:
        # 可能是停留时间不够，返回失败让下轮重试
        return {"status": "failed", "detail": "表单校验未通过（可能停留时间不足）: " + t[:120]}
    return {"status": "submitted", "url": "https://meweblink.com/submit/", "detail": f"HTTP {r2.status_code} 待复核"}


# ---------------------------------------------------------------------------
# ChipJourney  https://chipjourney.com/directory/submit/
# ---------------------------------------------------------------------------
def attempt_chipjourney(p, key):
    s = requests.Session()
    s.headers.update(HEADERS)
    r = retry("GET", "https://chipjourney.com/directory/submit/", session=s)
    m = re.search(r'name="csrf" value="([0-9a-f]+)"', r.text)
    if r.status_code != 200 or not m:
        return {"status": "failed", "detail": f"表单页异常 HTTP {r.status_code}"}
    time.sleep(DWELL)
    data = [("csrf", m.group(1)), ("website_company", ""), ("url", p["site_url"]), ("title", p["title"]),
            ("category", "technology"), ("website_type", "business"), ("description", p["desc"]),
            ("full_description", p["long_desc"]), ("features", p["features"]), ("audience", p["audience"]),
            ("use_case", p["use_case"]), ("differentiator", p["differentiator"]),
            ("pricing", "contact"), ("access", "none"), ("contact_email", EMAIL), ("agree", "yes"),
            ("language_choices[]", "English"), ("language_choices[]", "Chinese (Simplified)")]
    r2 = retry("POST", "https://chipjourney.com/directory/submit/", session=s, data=data,
               headers={"Referer": "https://chipjourney.com/directory/submit/", "Origin": "https://chipjourney.com"})
    if "received=1" in r2.url or "was received" in r2.text:
        return {"status": "submitted", "url": "https://chipjourney.com/directory/",
                "detail": "ChipJourney 已收件，等待自动安全检查后收录"}
    t = visible(r2)
    return {"status": "failed", "detail": "ChipJourney 未收件: " + t[:120]}


# ---------------------------------------------------------------------------
# Zearches  https://zearches.com/submit.php（需邮箱验证码）
# ---------------------------------------------------------------------------
def attempt_zearches(p, key):
    s = requests.Session()
    s.headers.update(HEADERS)
    r = retry("GET", "https://zearches.com/", session=s)
    mc = re.search(r'name="csrf_token" value="([0-9a-f]+)"', r.text)
    ms = re.search(r'name="form_started_at" value="(\d+)"', r.text)
    if r.status_code != 200 or not mc or not ms:
        return {"status": "failed", "detail": f"表单页异常 HTTP {r.status_code}"}
    time.sleep(DWELL)
    data = [("csrf_token", mc.group(1)), ("form_started_at", ms.group(1)), ("form_origin", "home"),
            ("url", p["site_url"]), ("title", p["title"]), ("directory", "business-company"),
            ("website_type", "business"), ("description", p["desc"]), ("full_description", p["long_desc"]),
            ("features", p["features"]), ("audience", p["audience"]), ("use_case", p["use_case"]),
            ("differentiator", p["differentiator"]), ("pricing", "contact"), ("access", "none"),
            ("contact_email", EMAIL), ("website", ""),
            ("language_choices[]", "English"), ("language_choices[]", "Chinese (Simplified)")]
    r2 = retry("POST", "https://zearches.com/submit.php", session=s, data=data,
               headers={"Referer": "https://zearches.com/", "Origin": "https://zearches.com"})
    if "booking.php" in r2.url:
        return {"status": "pending_email_verification", "url": "https://zearches.com/booking.php",
                "detail": "Zearches 已收件，发布需在 " + EMAIL + " 邮箱点验证码/确认链接"}
    t = visible(r2)
    return {"status": "failed", "detail": "Zearches 提交未进入预约: " + t[:140]}


# ---------------------------------------------------------------------------
# DevElif  https://develif.com/api/submit（仅接受主域 nhpwr.com）
# ---------------------------------------------------------------------------
def attempt_develif(p, key):
    if p["host"] != "nhpwr.com":
        return {"status": "root_domain_only", "detail": "DevElif 仅接受主域 nhpwr.com（子域提交返回 422），由主域统一提交"}
    payload = {"url": ROOT_DOMAIN_URL, "email": EMAIL, "name": "Nenghua Power",
               "description": ("Jinan Nenghua Power is a manufacturer of DC remote power supply systems, "
                               "high-voltage power supplies, variable-frequency power supplies and pulsed power "
                               "equipment for industrial and infrastructure projects."),
               "category": "Technology & Software", "locale": "en"}
    r = retry("POST", "https://develif.com/api/submit", tries=2,
              headers={"User-Agent": UA, "Origin": "https://develif.com", "Referer": "https://develif.com/add",
                       "Content-Type": "application/json"}, json=payload)
    if r.status_code == 200:
        j = r.json()
        slug = j.get("slug")
        if slug:
            return {"status": "published", "url": f"https://develif.com/s/{slug}",
                    "detail": f"DevElif 已发布（{j.get('status','')}）"}
    return {"status": "failed", "detail": f"HTTP {r.status_code}: {r.text[:120]}"}


# ---------------------------------------------------------------------------
# Telegraph：每日一页，指向当日新文章
# ---------------------------------------------------------------------------
def latest_article(key):
    p = os.path.join(ROOT, "_build", f"posts_extra_{key}.json")
    if not os.path.exists(p):
        return None
    try:
        arr = json.load(open(p, encoding="utf-8"))
    except Exception:
        return None
    arr = [x for x in arr if x.get("rel") and x.get("title")]
    if not arr:
        return None
    arr.sort(key=lambda x: (x.get("date", ""), x.get("key", "")))
    return arr[-1]


def attempt_telegraph(p, key, st, date_str):
    tg = st.setdefault("telegraph", {})
    pages = tg.setdefault("pages", [])
    if any(x.get("date") == date_str for x in pages):
        return {"status": "published", "url": pages[-1].get("url", ""), "detail": "今日 Telegraph 页面已发布，跳过"}
    s = requests.Session()
    s.headers.update(HEADERS)
    token = tg.get("access_token")
    if not token:
        r = retry("POST", "https://api.telegra.ph/createAccount", tries=2,
                  data={"short_name": "NenghuaPower", "author_name": p["title"], "author_url": p["site_url"]})
        if r.status_code != 200:
            return {"status": "failed", "detail": f"createAccount HTTP {r.status_code}"}
        token = (r.json().get("result") or {}).get("access_token")
        if not token:
            return {"status": "failed", "detail": "Telegraph 未返回 access_token"}
        tg["access_token"] = token

    art = latest_article(key)
    site_article_url = ""
    art_title = ""
    if art:
        art_title = art.get("title", "")
        site_article_url = p["site_url"].rstrip("/") + "/" + art.get("rel", "").strip("/") + "/"

    title = f"{art_title} | {p['title']}" if art_title else f"{p['title']} — {date_str}"
    if len(title) > 250:
        title = title[:247] + "..."
    content = [
        {"tag": "p", "children": [p["desc"]]},
        {"tag": "p", "children": [p["long_desc"]]},
    ]
    if art_title:
        content.append({"tag": "h3", "children": [art_title]})
        content.append({"tag": "p", "children": ["Read the full article: ",
                                                 {"tag": "a", "attrs": {"href": site_article_url}, "children": [art_title]}]})
    content.append({"tag": "p", "children": ["Official website: ",
                                             {"tag": "a", "attrs": {"href": p["site_url"]}, "children": [p["title"]]}]})
    r2 = retry("POST", "https://api.telegra.ph/createPage", tries=2,
               data={"access_token": token, "title": title, "author_name": p["title"],
                     "author_url": p["site_url"], "content": json.dumps(content, ensure_ascii=False),
                     "return_content": "false"})
    if r2.status_code != 200:
        return {"status": "failed", "detail": f"createPage HTTP {r2.status_code}: {r2.text[:120]}"}
    url = (r2.json().get("result") or {}).get("url") or ""
    if url.startswith("/"):
        url = "https://telegra.ph" + url
    if not url:
        return {"status": "failed", "detail": "createPage 未返回 URL"}
    pages.append({"date": date_str, "url": url, "title": title, "target": site_article_url or p["site_url"], "at": now_iso()})
    tg["pages"] = pages[-400:]
    return {"status": "published", "url": url, "detail": f"Telegraph 新页面已发布，指向 {site_article_url or p['site_url']}"}



# ---------------------------------------------------------------------------
# 同模板免登录目录站（22 分类 / add.php：url, category_id, title, description, email）
# 提交后即时收录（"is now in the index"），首页 Recently added 与分类页可见 dofollow 站点链接
# ---------------------------------------------------------------------------
SIMPLE_DIRS = {
    "quukke": ("https://quukke.top", "https://quukke.top/category/works-industry"),
    "win55stm": ("https://win55stm.top", "https://win55stm.top/category/industrial-supply-manufacturing"),
    "premiumfreethemes": ("https://premiumfreethemes.top", "https://premiumfreethemes.top/category/industrial-plant-machinery"),
    "winsparkcl": ("https://winsparkcl.top", "https://winsparkcl.top/category/industrial-plant-supply-depots"),
    "womokc": ("https://www.womokc.top", "https://www.womokc.top/category/manufacturing-concerns-supply-chains"),
    "register12": ("https://www.temizlikiselbisesi.xyz", "https://www.temizlikiselbisesi.xyz/category/production-and-industrial-supply"),
    "register84": ("https://x19hm1wj.top", "https://x19hm1wj.top/category/industrial-operations-manufacture"),
    "meadow9": ("https://www.textemoticons.top", "https://www.textemoticons.top/category/factories-works-industrial-supply"),
    "beacon9": ("https://superescassez.top", "https://superescassez.top/category/industry-fabrication"),
    "parchment68": ("https://www.sciencemagicstudios.xyz", "https://www.sciencemagicstudios.xyz/category/mills-works"),
    "portfolio81": ("https://potensimaxwin5.xyz", "https://potensimaxwin5.xyz/category/industry-production-pull"),
    "bindery37": ("https://planetary-gearboxes.top", "https://planetary-gearboxes.top/category/industry-manufacturing-ward"),
    "field41": ("https://yisuxun.top", "https://yisuxun.top/category/industrial-works"),
    "grove": ("https://rtpakuratfuji188.xyz", "https://rtpakuratfuji188.xyz/category/industry-production"),
    "colophon80": ("https://terco-dooms.xyz", "https://terco-dooms.xyz/category/heavy-industry-manufacturing"),
    "herald34": ("https://starkpepe.xyz", "https://starkpepe.xyz/category/certified-papers-document-works"),
    "compass89": ("https://tukukoara.top", "https://tukukoara.top/category/industry-and-production"),
    "bulletin": ("https://thietkewebwifim.xyz", "https://thietkewebwifim.xyz/category/industry-production"),
    "marginalia95": ("https://xbadmin.top", "https://xbadmin.top/category/networks-and-promotion"),
    "meridian72": ("https://techaid71.xyz", "https://techaid71.xyz/category/industrial-manufacturing-desk"),
    "thicket30": ("https://sattadelhiborder60.xyz", "https://sattadelhiborder60.xyz/category/industrial-manufacturing-production"),
    "log43": ("https://www.thrsl.xyz", "https://www.thrsl.xyz/category/equipment-supplies"),
    "codex41": ("https://topcash77.top", "https://topcash77.top/category/industry-production"),
    "meadow78": ("https://web3suggest.xyz", "https://web3suggest.xyz/category/workshops-mills-manufactories"),
    "waypoint18": ("https://star-arabs.top", "https://star-arabs.top/category/trade-agricultural-supply"),
    "landmark22": ("https://shtlaty.xyz", "https://shtlaty.xyz/category/manufacture-industrial-processes"),
    "roster43": ("https://trinhgia.top", "https://trinhgia.top/category/manufacturing-industrial-zones"),
    "almanac30": ("https://rtpsultan86.xyz", "https://rtpsultan86.xyz/category/works-industrial-concerns"),
    "nexus": ("https://zerrinnegee.xyz", "https://zerrinnegee.xyz/category/works-register"),
    "crossroads66": ("https://prestige-auto174.xyz", "https://prestige-auto174.xyz/category/industrial-supply"),
    "roster60": ("https://togelonlen88.xyz", "https://togelonlen88.xyz/category/industrial-plant-supply-depots"),
    "cornerstone85": ("https://stephaniegault.xyz", "https://stephaniegault.xyz/category/manufacturing-industry-record"),
    "meadow44": ("https://seastar1.xyz", "https://seastar1.xyz/category/trade-and-manufacture"),
    "bindery55": ("https://www.tian111.xyz", "https://www.tian111.xyz/category/industry-trade"),
    "anchor59": ("https://voxy88gas.xyz", "https://voxy88gas.xyz/category/workshop-trades-manufacture"),
    "junction77": ("https://tongjuyuan.top", "https://tongjuyuan.top/category/industry-fabrication-zone"),
    "keystone54": ("https://psychiclovereading.top", "https://psychiclovereading.top/category/industrial-manufacturing-log"),
    "broadside": ("https://sevendownload.xyz", "https://sevendownload.xyz/category/industry-manufacture-and-trade"),
    "bindery75": ("https://www.superpolaolx500.xyz", "https://www.superpolaolx500.xyz/category/foundries-works"),
    "manifest68": ("https://violincenter.top", "https://violincenter.top/category/workshop-mill"),
    "marginalia": ("https://www.santonigeek.xyz", "https://www.santonigeek.xyz/category/industrial-affairs-desk"),
    "lodestone79": ("https://www.setia888oke.xyz", "https://www.setia888oke.xyz/category/industrial-operations"),
}


def attempt_simple_dir(p, base, cat_url):
    s = requests.Session()
    s.headers.update(HEADERS)
    r = retry("GET", base + "/add.php", session=s)
    if r.status_code != 200 or 'name="url"' not in r.text:
        return {"status": "failed", "detail": f"表单页异常 HTTP {r.status_code}"}
    data = {"url": p["site_url"], "category_id": "12", "title": p["title"],
            "description": p["desc"], "email": EMAIL}
    r2 = retry("POST", base + "/add.php", session=s, data=data,
               headers={"Referer": base + "/add.php", "Origin": base})
    if r2.status_code != 200:
        return {"status": "failed", "detail": f"提交 HTTP {r2.status_code}"}
    chk = retry("GET", base + "/", session=s)
    if p["host"] in chk.text:
        return {"status": "published", "url": cat_url,
                "detail": "免登录目录站即时收录，首页 Recently added 与分类页可见站点链接"}
    return {"status": "submitted", "url": base + "/", "detail": "已提交，首页暂未出现，待下轮复核"}



# ---------------------------------------------------------------------------
# CurlShip  https://curlship.com/api/submit  （bot 友好目录，JSON API 即时上线）
# 免费档出站为 nofollow；站点挂 curlship badge 后可 dofollow（见 /api/verify-badge）
# ---------------------------------------------------------------------------
CURLSHIP_IDS = {"zhiliu": 21082, "suidao": 21083, "gaosu": 21084, "cctv": 21085, "tongxin": 21086}


def attempt_curlship(p, key):
    r = retry("POST", "https://curlship.com/api/submit", session=requests.Session(),
              json={"url": p["site_url"], "email": EMAIL},
              headers=dict(HEADERS, Accept="application/json"))
    if r.status_code in (200, 201):
        try:
            j = r.json()
        except Exception:
            j = {}
        lid = (j.get("listing") or {}).get("id") or CURLSHIP_IDS.get(key)
        if j.get("ok"):
            return {"status": "published", "url": f"https://curlship.com/l/{lid}",
                    "detail": "CurlShip API 即时上线（免费档 nofollow，站点挂 badge 可转 dofollow）"}
    if r.status_code == 409:
        return {"status": "published", "url": "https://curlship.com/", "detail": "CurlShip 已有同域收录"}
    return {"status": "failed", "detail": f"HTTP {r.status_code} {r.text[:120]}"}


# ---------------------------------------------------------------------------
# Risecsp / Zypid  免登录书签站（submit.php：csrf_token + url/title/description/category，即时通过）
# 出站链接为 nofollow；作为蜘蛛入口与品牌曝光渠道保留
# ---------------------------------------------------------------------------
BOOKMARK_SITES = {
    "risecsp": ("https://risecsp.net", {"zhiliu": "CBCaBavQ", "suidao": "KmreoV34", "gaosu": "Zvfy6FLN",
                                        "cctv": "DbGTecuf", "tongxin": "E4niGKyM"}),
    "zypid": ("https://zypid.com", {"zhiliu": "0MkcE9Sg", "suidao": "JRHSsoTs", "gaosu": "RwXgvN21",
                                    "cctv": "aBp4eU92", "tongxin": "kXGuGB0O"}),
}


def attempt_bookmark(p, base, codes, key):
    s = requests.Session()
    s.headers.update(HEADERS)
    s.headers.update({"X-Requested-With": "XMLHttpRequest"})
    r = retry("GET", base + "/submit.php", session=s)
    m = re.search(r'name="csrf_token" value="([^"]+)"', r.text)
    if not m:
        return {"status": "failed", "detail": "提交页缺少 csrf_token"}
    data = {"csrf_token": m.group(1), "honeypot_field": "", "url": p["site_url"],
            "title": p["title"], "description": p["desc"], "category": "Technology"}
    r2 = retry("POST", base + "/submit.php", session=s, data=data,
               headers={"Referer": base + "/submit.php", "Origin": base})
    try:
        j = r2.json()
    except Exception:
        j = {}
    if j.get("success"):
        return {"status": "published", "url": f"{base}/view.php?bookmark={codes.get(key, '')}",
                "detail": "免登录书签站即时通过（nofollow 出站链接）"}
    return {"status": "failed", "detail": str(j)[:150]}


ATTEMPTERS = {
    "terralink": lambda p, k, st, d: attempt_terralink(p, k),
    "meweblink": lambda p, k, st, d: attempt_meweblink(p, k),
    "chipjourney": lambda p, k, st, d: attempt_chipjourney(p, k),
    "zearches": lambda p, k, st, d: attempt_zearches(p, k),
    "develif": lambda p, k, st, d: attempt_develif(p, k),
    "quukke": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["quukke"]),
    "win55stm": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["win55stm"]),
    "premiumfreethemes": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["premiumfreethemes"]),
    "winsparkcl": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["winsparkcl"]),
    "womokc": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["womokc"]),
    "register12": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["register12"]),
    "register84": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["register84"]),
    "meadow9": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["meadow9"]),
    "beacon9": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["beacon9"]),
    "parchment68": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["parchment68"]),
    "portfolio81": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["portfolio81"]),
    "bindery37": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["bindery37"]),
    "field41": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["field41"]),
    "grove": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["grove"]),
    "colophon80": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["colophon80"]),
    "herald34": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["herald34"]),
    "compass89": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["compass89"]),
    "bulletin": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["bulletin"]),
    "marginalia95": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["marginalia95"]),
    "meridian72": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["meridian72"]),
    "thicket30": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["thicket30"]),
    "log43": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["log43"]),
    "codex41": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["codex41"]),
    "meadow78": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["meadow78"]),
    "waypoint18": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["waypoint18"]),
    "landmark22": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["landmark22"]),
    "roster43": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["roster43"]),
    "almanac30": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["almanac30"]),
    "nexus": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["nexus"]),
    "crossroads66": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["crossroads66"]),
    "roster60": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["roster60"]),
    "cornerstone85": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["cornerstone85"]),
    "meadow44": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["meadow44"]),
    "bindery55": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["bindery55"]),
    "anchor59": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["anchor59"]),
    "junction77": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["junction77"]),
    "keystone54": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["keystone54"]),
    "broadside": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["broadside"]),
    "bindery75": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["bindery75"]),
    "manifest68": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["manifest68"]),
    "marginalia": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["marginalia"]),
    "lodestone79": (lambda base, cat: (lambda p, k, st, d: attempt_simple_dir(p, base, cat)))(*SIMPLE_DIRS["lodestone79"]),
    "curlship": lambda p, k, st, d: attempt_curlship(p, k),
    "risecsp": lambda p, k, st, d: attempt_bookmark(p, *BOOKMARK_SITES["risecsp"], k),
    "zypid": lambda p, k, st, d: attempt_bookmark(p, *BOOKMARK_SITES["zypid"], k),
    "telegraph": lambda p, k, st, d: attempt_telegraph(p, k, st, d),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True, choices=bm.SITE_KEYS)
    ap.add_argument("--only", default="", help="逗号分隔渠道名，默认全部")
    ap.add_argument("--date", default="", help="北京日期 YYYY-MM-DD，默认今天")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--git-sync", action="store_true")
    a = ap.parse_args()

    key = a.site
    date_str = a.date or datetime.datetime.now(TZ).date().isoformat()
    prof = bm.PROFILES[key]
    st = load_state(key)
    st.setdefault("site", key)

    only = [x.strip() for x in a.only.split(",") if x.strip()] or CHANNELS
    for ch in only:
        if ch not in ATTEMPTERS:
            continue
        cur = st["directories"].get(ch, {})
        if ch != "telegraph" and cur.get("status") in DONE_STATUS:
            print(f"[backlinks] {key} :: {ch} 已完成（{cur.get('status')}），跳过", flush=True)
            continue
        if a.dry_run:
            print(f"[backlinks] {key} :: {ch} 待执行（当前状态 {cur.get('status', '未开始')}）", flush=True)
            continue
        try:
            res = ATTEMPTERS[ch](prof, key, st, date_str)
        except Exception as e:  # noqa
            res = {"status": "failed", "detail": "异常: " + str(e)[:180]}
        res["at"] = now_iso()
        if ch == "telegraph":
            st["directories"]["telegraph"] = res
        else:
            st["directories"][ch] = res
        save_state(key, st)
        print(f"[backlinks] {key} :: {ch} -> {res.get('status')} {res.get('url','')} | {res.get('detail','')}", flush=True)
        if a.git_sync:
            git_sync(f"backlinks({key}): {ch} {res.get('status')}")
    if not a.dry_run:
        save_state(key, st)
        if a.git_sync:
            git_sync(f"backlinks({key}): daily state {date_str}")
    return 0


if __name__ == "__main__":
    sys.exit(main())