# -*- coding: utf-8 -*-
"""五站 · 第三方内容 API 批量外链发布（GitHub Actions 服务器侧运行）

为什么放 Actions 跑：云主机出口经 envoy 代理，telegra.ph / graph.org / glanote.com 一律 503；
GitHub Actions（ubuntu-latest）出口正常，且不受本机/云电脑开关机影响。

平台（全部走公开 API，无需账号）：
  telegraph  https://api.telegra.ph      createAccount -> createPage（每站独立 token，页面 index/follow）
  graph      https://api.graph.org       Telegraph 镜像站，协议相同但 token 独立；约 100 页后 FLOOD_WAIT
  glanote    https://glanote.com/api/articles  JSON {title, content(md)}；每 IP 每小时约 10 篇
  envssh     https://envs.sh             multipart 上传 txt，text/plain 直出

内容：每页 = 站内文章（标题 + 摘要 + 原文链接）+ 站点档案（英文）+ 压降算例 + 产品页链接 + 官网链接（3 条本站链接）。
状态：_backlinks/logs/api_publish_state.json（token / seq / published / counts）
用法：
  python3 _backlinks/api_publish.py --sites zhiliu,suidao,gaosu,cctv,tongxin \
      --platforms telegraph,graph,glanote,envssh --per-platform 30 --git-sync
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "_build"))

import backlinks_marathon as bm  # noqa: E402  提供五站英文档案 PROFILES

PROFILES = bm.PROFILES
SITE_KEYS = list(PROFILES.keys())
STATE_PATH = os.path.join(HERE, "logs", "api_publish_state.json")
TZ = datetime.timezone(datetime.timedelta(hours=8))

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}

LOADS = [0.3, 0.5, 0.8, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0]
SECTIONS = [6, 10, 16, 25, 35, 50, 70]
RHO = 0.0175  # Ω·mm²/m copper at 20 °C
SLEEP = {"telegraph": 0.5, "graph": 1.2, "glanote": 1.0, "envssh": 0.5}

DATA = {}


class FloodWait(Exception):
    pass


class RateLimited(Exception):
    pass


def now_iso():
    return datetime.datetime.now(TZ).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def log(msg):
    print("[api %s] %s" % (now_iso(), msg), flush=True)


def short(s, n=200):
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


def load_state():
    if os.path.exists(STATE_PATH):
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                s = json.load(f)
            if isinstance(s, dict):
                s.setdefault("seq", {})
                s.setdefault("tokens", {})
                s.setdefault("counts", {})
                s.setdefault("published", [])
                return s
        except Exception:
            pass
    return {"updated_at": None, "seq": {}, "tokens": {}, "counts": {}, "published": [], "last_error": None}


def save_state(state):
    state["updated_at"] = now_iso()
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_PATH)


def git_sync(msg):
    try:
        subprocess.run(["git", "add", "_backlinks/logs/api_publish_state.json"], cwd=ROOT, check=False,
                       capture_output=True, text=True)
        st = subprocess.run(["git", "status", "--porcelain", "--", "_backlinks/logs/api_publish_state.json"],
                            cwd=ROOT, capture_output=True, text=True)
        if not st.stdout.strip():
            return True
        subprocess.run(["git", "commit", "-m", msg], cwd=ROOT, check=True, capture_output=True, text=True)
        subprocess.run(["git", "pull", "--rebase", "origin", "main"], cwd=ROOT, capture_output=True, text=True)
        for _ in range(2):
            p = subprocess.run(["git", "push", "origin", "HEAD:main"], cwd=ROOT, capture_output=True, text=True)
            if p.returncode == 0:
                return True
            subprocess.run(["git", "pull", "--rebase", "origin", "main"], cwd=ROOT, capture_output=True, text=True)
        log("git push failed: " + short(p.stderr or p.stdout, 180))
        return False
    except Exception as e:
        log("git_sync error: " + short(e, 180))
        return False


# ---------------------------------------------------------------------------
# 内容生成
# ---------------------------------------------------------------------------

def scenario(n):
    """距离/负载/电压/截面/压降组合，保证压降 <= 12%。"""
    L = 1 + (n * 7) % 12
    P = LOADS[(n * 3 + n // 8) % len(LOADS)]
    V = 300 + (n * 13) % 100
    si = n % len(SECTIONS)
    I = P * 1000.0 / V
    S = SECTIONS[si]
    pct = 0.0
    for _ in range(40):
        I = P * 1000.0 / V
        S = SECTIONS[si % len(SECTIONS)]
        R = RHO * 2 * L * 1000 / S
        pct = I * R / V * 100
        if pct <= 12:
            break
        if S < SECTIONS[-1]:
            si += 1
        elif P > 0.3:
            P = round(P * 0.7, 2)
        elif L > 1:
            L -= 1
        else:
            break
    return dict(L=L, P=P, V=V, I=I, S=S, pct=pct)


def load_site(site):
    if site in DATA:
        return DATA[site]
    prof = PROFILES[site]
    base = prof["site_url"]
    arts, prods = [], []
    try:
        r = requests.get(base + "ai/articles.json", headers=HEADERS, timeout=60)
        if r.status_code == 200:
            arts = r.json().get("articles", []) or []
    except Exception as e:
        log("load articles failed %s: %s" % (site, short(e, 120)))
    try:
        r = requests.get(base + "ai/products.json", headers=HEADERS, timeout=60)
        if r.status_code == 200:
            prods = r.json().get("products", []) or []
    except Exception as e:
        log("load products failed %s: %s" % (site, short(e, 120)))
    DATA[site] = {"articles": arts, "products": prods}
    log("loaded %s: articles=%d products=%d" % (site, len(arts), len(prods)))
    return DATA[site]


def pick(site, idx):
    d = load_site(site)
    arts = d["articles"]
    prods = d["products"]
    if not arts:
        raise RuntimeError("no articles for " + site)
    a = arts[(idx * 7919 + 13) % len(arts)]
    p = prods[idx % len(prods)] if prods else None
    return a, p


def scenario_sentence(idx):
    sc = scenario(idx)
    return ("Example sizing: %d km route, %g kW load at %d V DC (%.1f A), %d mm2 copper conductor "
            "gives about %.1f%% voltage drop." % (sc["L"], sc["P"], sc["V"], sc["I"], sc["S"], sc["pct"]))


def build_title(site, idx):
    a, _ = pick(site, idx)
    return (a.get("title") or PROFILES[site]["title"]).strip()[:100]


def build_nodes(site, idx):
    """Telegraph 节点数组（graph.org 同协议）。"""
    prof = PROFILES[site]
    a, p = pick(site, idx)
    host = prof["host"]
    nodes = [
        {"tag": "p", "children": [a.get("excerpt") or prof["desc"]]},
        {"tag": "p", "children": [prof["desc"]]},
        {"tag": "p", "children": [scenario_sentence(idx)]},
        {"tag": "p", "children": [
            "Read the full article: ",
            {"tag": "a", "attrs": {"href": a["url"], "target": "_blank"}, "children": [(a.get("title") or host)[:80]]},
        ]},
    ]
    if p:
        pname = (p.get("name_en") or p.get("name") or "Product").strip()
        nodes.append({"tag": "p", "children": [
            "Related product: ",
            {"tag": "a", "attrs": {"href": p.get("url_zh") or p.get("url"), "target": "_blank"}, "children": [pname]},
            " — " + short(p.get("tagline_en") or p.get("tagline") or "", 140),
        ]})
    nodes.append({"tag": "p", "children": [
        "Official website: ",
        {"tag": "a", "attrs": {"href": prof["site_url"], "target": "_blank"}, "children": [prof["title"]]},
    ]})
    return build_title(site, idx), nodes


def build_md(site, idx):
    """Markdown 版（glanote / envs.sh）。"""
    prof = PROFILES[site]
    a, p = pick(site, idx)
    lines = ["## " + (a.get("title") or prof["title"]), "", a.get("excerpt") or prof["desc"], "",
             prof["desc"], "", scenario_sentence(idx), ""]
    lines.append("- Full article: [%s](%s)" % ((a.get("title") or prof["host"]).replace("]", "）")[:80], a["url"]))
    if p:
        pname = (p.get("name_en") or p.get("name") or "Product").strip().replace("]", "）")
        lines.append("- Product: [%s](%s)" % (pname, p.get("url_zh") or p.get("url")))
    lines.append("- Official website: [%s](%s)" % (prof["title"], prof["site_url"]))
    return build_title(site, idx), "\n".join(lines)


# ---------------------------------------------------------------------------
# 平台发布
# ---------------------------------------------------------------------------

def verify(url, host, timeout=20):
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        return r.status_code == 200 and host in r.text
    except Exception:
        return False


def ensure_token(session, platform, site, state):
    tokens = state.setdefault("tokens", {}).setdefault(platform, {})
    tok = tokens.get(site)
    if tok:
        return tok
    prof = PROFILES[site]
    api = "https://api.telegra.ph" if platform == "telegraph" else "https://api.graph.org"
    r = session.post(api + "/createAccount",
                     data={"short_name": "nhpwr_%s" % site, "author_name": prof["author"],
                           "author_url": prof["site_url"]}, timeout=30)
    try:
        j = r.json()
    except Exception:
        raise RuntimeError("createAccount non-json HTTP %s %s" % (r.status_code, short(r.text, 100)))
    if not j.get("ok"):
        raise RuntimeError("createAccount error: %s" % short(j.get("error"), 120))
    tok = (j.get("result") or {}).get("access_token")
    if not tok:
        raise RuntimeError("createAccount no token")
    tokens[site] = tok
    return tok


def pub_telegraph_family(session, platform, site, idx, state):
    prof = PROFILES[site]
    api = "https://api.telegra.ph" if platform == "telegraph" else "https://api.graph.org"
    base = "https://telegra.ph" if platform == "telegraph" else "https://graph.org"
    tok = ensure_token(session, platform, site, state)
    title, nodes = build_nodes(site, idx)
    r = session.post(api + "/createPage",
                     data={"access_token": tok, "title": title, "author_name": prof["author"],
                           "author_url": prof["site_url"],
                           "content": json.dumps(nodes, ensure_ascii=False), "return_content": "false"},
                     timeout=40)
    try:
        j = r.json()
    except Exception:
        raise RuntimeError("createPage non-json HTTP %s %s" % (r.status_code, short(r.text, 100)))
    if not j.get("ok"):
        err = str(j.get("error", ""))
        if "FLOOD" in err.upper():
            raise FloodWait(err)
        raise RuntimeError("createPage error: " + short(err, 150))
    url = (j.get("result") or {}).get("url") or ""
    if url.startswith("/"):
        url = base + url
    if not url:
        raise RuntimeError("createPage no url")
    if not verify(url, prof["host"]):
        raise RuntimeError("verify failed: " + url)
    return url


def find_glanote_url(obj):
    if isinstance(obj, str):
        if obj.startswith("http") and "glanote.com" in obj:
            return obj
        return None
    if isinstance(obj, dict):
        for v in obj.values():
            u = find_glanote_url(v)
            if u:
                return u
    if isinstance(obj, (list, tuple)):
        for v in obj:
            u = find_glanote_url(v)
            if u:
                return u
    return None


def pub_glanote(session, site, idx, state):
    prof = PROFILES[site]
    title, md = build_md(site, idx)
    h = dict(HEADERS)
    h.update({"Content-Type": "application/json", "Accept": "application/json",
              "Origin": "https://glanote.com", "Referer": "https://glanote.com/"})
    r = session.post("https://glanote.com/api/articles", data=json.dumps({"title": title, "content": md}),
                     headers=h, timeout=45)
    if r.status_code == 429:
        raise RateLimited(short(r.text, 120))
    if r.status_code not in (200, 201):
        txt = short(r.text, 200)
        if "limit" in txt.lower() or "hour" in txt.lower() or "too many" in txt.lower():
            raise RateLimited(txt)
        raise RuntimeError("glanote HTTP %s %s" % (r.status_code, txt))
    try:
        j = r.json()
    except Exception:
        raise RuntimeError("glanote non-json: " + short(r.text, 120))
    url = find_glanote_url(j)
    if not url:
        slug = None
        if isinstance(j, dict):
            slug = j.get("slug") or (j.get("data") or {}).get("slug") if isinstance(j.get("data"), dict) else j.get("slug")
        if slug:
            url = "https://glanote.com/" + str(slug).lstrip("/")
    if not url:
        raise RuntimeError("glanote no url: " + short(json.dumps(j, ensure_ascii=False), 150))
    if not verify(url, prof["host"]):
        raise RuntimeError("verify failed: " + url)
    return url


def pub_envssh(session, site, idx, state):
    prof = PROFILES[site]
    title, md = build_md(site, idx)
    fn = "%s-%d.txt" % (site, idx)
    r = session.post("https://envs.sh", files={"file": (fn, md.encode("utf-8"), "text/plain")},
                     headers={"User-Agent": UA}, timeout=40)
    url = (r.text or "").strip()
    if not url.startswith("http"):
        raise RuntimeError("envs.sh HTTP %s %s" % (r.status_code, short(url, 120)))
    if not verify(url, prof["host"]):
        raise RuntimeError("verify failed: " + url)
    return url


def publish(plat, session, site, idx, state):
    if plat in ("telegraph", "graph"):
        return pub_telegraph_family(session, plat, site, idx, state)
    if plat == "glanote":
        return pub_glanote(session, site, idx, state)
    if plat == "envssh":
        return pub_envssh(session, site, idx, state)
    raise ValueError("unknown platform " + plat)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

LOCK = threading.Lock()


def norm_tokens(state, platform, site):
    t = state.setdefault("tokens", {}).setdefault(platform, {}).get(site)
    if isinstance(t, str):
        t = [t]
        state["tokens"][platform][site] = t
    if not isinstance(t, list):
        t = []
        state["tokens"][platform][site] = t
    return t


def ensure_tokens(session, platform, site, state, n):
    tl = norm_tokens(state, platform, site)
    api = "https://api.telegra.ph" if platform == "telegraph" else "https://api.graph.org"
    prof = PROFILES[site]
    while len(tl) < n:
        r = session.post(api + "/createAccount",
                         data={"short_name": "nhpwr_%s_%d" % (site, len(tl)),
                               "author_name": prof["author"], "author_url": prof["site_url"]}, timeout=30)
        try:
            j = r.json()
        except Exception:
            raise RuntimeError("createAccount non-json HTTP %s" % r.status_code)
        if not j.get("ok"):
            err = str(j.get("error", ""))
            if "FLOOD" in err.upper():
                w = wait_seconds(err)
                if w > 300:
                    raise FloodWait(err)
                time.sleep(w + 2)
                continue
            raise RuntimeError("createAccount: " + short(err, 120))
        tl.append(j["result"]["access_token"])
        time.sleep(0.2)
    return tl


def post_with_token(session, platform, site, tok, idx):
    prof = PROFILES[site]
    api = "https://api.telegra.ph" if platform == "telegraph" else "https://api.graph.org"
    base = "https://telegra.ph" if platform == "telegraph" else "https://graph.org"
    title, nodes = build_nodes(site, idx)
    r = session.post(api + "/createPage",
                     data={"access_token": tok, "title": title, "author_name": prof["author"],
                           "author_url": prof["site_url"],
                           "content": json.dumps(nodes, ensure_ascii=False), "return_content": "false"},
                     timeout=40)
    try:
        j = r.json()
    except Exception:
        raise RuntimeError("createPage non-json HTTP %s" % r.status_code)
    if not j.get("ok"):
        err = str(j.get("error", ""))
        if "FLOOD" in err.upper():
            raise FloodWait(err)
        raise RuntimeError("createPage: " + short(err, 140))
    url = (j.get("result") or {}).get("url") or ""
    if url.startswith("/"):
        url = base + url
    if not url:
        raise RuntimeError("createPage no url")
    if not verify(url, prof["host"]):
        raise RuntimeError("verify failed: " + url)
    return url


def wait_seconds(err):
    m = re.search(r"(\d+)", str(err))
    return int(m.group(1)) if m else 10


def publish_pool(platform, sites, per_site, state, accounts, workers):
    """telegraph/graph：每站多 token 池 + 多线程并发批量发布。"""
    main_sess = requests.Session()
    main_sess.headers.update(HEADERS)
    for site in sites:
        load_site(site)
        try:
            ensure_tokens(main_sess, platform, site, state, accounts)
        except Exception as e:
            log("ensure_tokens %s %s: %s" % (platform, site, short(e, 140)))
    save_state(state)
    log("%s pool tokens=%s" % (platform, {s: len(norm_tokens(state, platform, s)) for s in sites}))

    tok_ptr = state.setdefault("tok_ptr", {})
    items = []
    for site in sites:
        toks = norm_tokens(state, platform, site)
        if not toks:
            continue
        key = "%s:%s" % (platform, site)
        base = int(tok_ptr.get(key, 0))
        rem = per_site
        i = 0
        while rem > 0:
            c = min(100, rem)
            items.append((site, toks[(base + i) % len(toks)], c))
            rem -= c
            i += 1
        tok_ptr[key] = (base + i) % len(toks)
    log("%s pool START items=%d total_target=%d workers=%d" % (platform, len(items), per_site * len(sites), workers))
    local = threading.local()
    stats = {"ok": 0, "fail": 0, "flood": 0}

    def work(item):
        site, tok, cnt = item
        s = getattr(local, "sess", None)
        if s is None:
            s = requests.Session()
            s.headers.update(HEADERS)
            local.sess = s
        done = 0
        for _ in range(cnt):
            with LOCK:
                key = "%s:%s" % (platform, site)
                idx = int(state["seq"].get(key, 0))
                state["seq"][key] = idx + 1
            attempts = 0
            while True:
                attempts += 1
                try:
                    url = post_with_token(s, platform, site, tok, idx)
                    with LOCK:
                        state["published"].append({"site": site, "platform": platform, "url": url,
                                                   "title": build_title(site, idx), "at": now_iso()})
                        state["counts"][platform] = int(state["counts"].get(platform, 0)) + 1
                        stats["ok"] += 1
                        done += 1
                        if stats["ok"] % 50 == 0:
                            save_state(state)
                            log("%s progress ok=%d fail=%d flood=%d total=%d"
                                % (platform, stats["ok"], stats["fail"], stats["flood"], len(state["published"])))
                    break
                except FloodWait as e:
                    w = wait_seconds(e)
                    with LOCK:
                        stats["flood"] += 1
                    if w > 300 or attempts > 15:
                        log("%s token flood halt after %d posts: %s" % (platform, done, short(e, 80)))
                        return done
                    time.sleep(w + 2)
                except Exception as e:
                    with LOCK:
                        stats["fail"] += 1
                        state["last_error"] = {"platform": platform, "site": site, "err": short(e, 140), "at": now_iso()}
                    log("%s FAIL %s #%d %s" % (platform, site, idx + 1, short(e, 140)))
                    if attempts > 3:
                        break
                    time.sleep(2.0)
        return done

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(work, it) for it in items]
        for f in as_completed(futs):
            try:
                f.result()
            except Exception as e:
                log("worker err: " + short(e, 140))
    save_state(state)
    log("%s pool DONE ok=%d fail=%d flooded_tokens=%d counts=%s"
        % (platform, stats["ok"], stats["fail"], stats["flood"], state["counts"]))
    return stats["ok"]


def publish_envssh_parallel(sites, quota, state, workers):
    """envs.sh 并发批量发布：每站 quota 篇 → 共 quota*len(sites) 条。"""
    tasks = []
    for _r in range(quota):
        for site in sites:
            key = "envssh:%s" % site
            idx = int(state["seq"].get(key, 0))
            state["seq"][key] = idx + 1
            tasks.append((site, idx))
    total = len(tasks)
    log("envssh parallel START tasks=%d workers=%d" % (total, workers))
    local = threading.local()

    def work(site, idx):
        sess = getattr(local, "sess", None)
        if sess is None:
            sess = requests.Session()
            sess.headers.update(HEADERS)
            local.sess = sess
        return pub_envssh(sess, site, idx, state)

    ok_n = 0
    fail_n = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(work, site, idx): (site, idx) for site, idx in tasks}
        for i, fut in enumerate(as_completed(futs), 1):
            site, idx = futs[fut]
            try:
                url = fut.result()
                ok_n += 1
                state["published"].append({"site": site, "platform": "envssh", "url": url,
                                           "title": build_title(site, idx), "at": now_iso()})
                state["counts"]["envssh"] = int(state["counts"].get("envssh", 0)) + 1
            except Exception as e:
                fail_n += 1
                state["last_error"] = {"platform": "envssh", "site": site,
                                       "err": "%s: %s" % (type(e).__name__, short(e, 160)), "at": now_iso()}
                log("FAIL envssh %s #%d %s" % (site, idx + 1, short(e, 140)))
            if i % 25 == 0 or i == total:
                save_state(state)
                log("envssh progress %d/%d ok=%d fail=%d total=%d" % (i, total, ok_n, fail_n, len(state["published"])))
    return ok_n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sites", default=",".join(SITE_KEYS))
    ap.add_argument("--platforms", default="telegraph,graph,glanote,envssh")
    ap.add_argument("--per-platform", type=int, default=30)
    ap.add_argument("--git-sync", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=1, help="并发线程数（envs.sh 并发；telegraph/graph 池模式并发）")
    ap.add_argument("--per-site", type=int, default=0, help="telegraph/graph 池模式：每站本轮新增条数（>0 时启用多 token 池）")
    ap.add_argument("--accounts", type=int, default=1, help="telegraph/graph 池模式：每站账号（token）数")
    a = ap.parse_args()

    sites = [s.strip() for s in a.sites.split(",") if s.strip() in PROFILES]
    platforms = [p.strip() for p in a.platforms.split(",") if p.strip()]
    if not sites:
        log("no valid sites")
        return 1

    if a.dry_run:
        for site in sites:
            title, nodes = build_nodes(site, 3)
            log("DRY %s title=%s nodes=%d first=%s" % (site, title, len(nodes), short(nodes[0]["children"][0], 60)))
        return 0

    state = load_state()
    session = requests.Session()
    session.headers.update(HEADERS)

    # glanote：每 IP 每小时约 10 篇 → 均摊到各站
    glanote_quota = max(1, 10 // len(sites))
    caps = {"telegraph": a.per_platform, "graph": a.per_platform,
            "glanote": glanote_quota, "envssh": a.per_platform}

    log("START sites=%s platforms=%s per_platform=%d caps=%s total_so_far=%d"
        % (sites, platforms, a.per_platform, caps, len(state["published"])))

    added = 0
    for plat in platforms:
        quota = caps.get(plat, a.per_platform)
        if a.per_site > 0 and plat in ("telegraph", "graph"):
            got = publish_pool(plat, sites, a.per_site, state, max(1, a.accounts), max(1, a.workers))
            added += got
            save_state(state)
            log("PLATFORM-DONE %s counts=%s" % (plat, state["counts"]))
            if a.git_sync:
                git_sync("chore(api-backlinks): %s 池发布 %d 条（累计 %d）" % (plat, got, len(state["published"])))
            continue
        if plat == "envssh" and a.workers > 1:
            added += publish_envssh_parallel(sites, quota, state, a.workers)
            save_state(state)
            log("PLATFORM-DONE %s counts=%s" % (plat, state["counts"]))
            if a.git_sync:
                git_sync("chore(api-backlinks): %s 发布 %d 条（累计 %d）" % (plat, added, len(state["published"])))
            continue
        stop = False
        blocked = set()   # FloodWait 只封当前 token → 单站停用，其余站继续
        fails = 0
        for _r in range(quota):
            if stop:
                break
            for site in sites:
                if stop:
                    break
                if site in blocked:
                    continue
                key = "%s:%s" % (plat, site)
                idx = int(state["seq"].get(key, 0))
                ok = False
                err = None
                flooded = False
                for attempt in range(2):
                    try:
                        url = publish(plat, session, site, idx, state)
                        ok = True
                        break
                    except FloodWait as e:
                        err = "flood: " + short(e, 120)
                        flooded = True
                        break
                    except RateLimited as e:
                        err = "ratelimited: " + short(e, 120)
                        stop = True
                        break
                    except Exception as e:
                        err = "%s: %s" % (type(e).__name__, short(e, 160))
                        time.sleep(1.5)
                state["seq"][key] = idx + 1
                if ok:
                    added += 1
                    fails = 0
                    state["published"].append({"site": site, "platform": plat, "url": url,
                                               "title": build_title(site, idx), "at": now_iso()})
                    state["counts"][plat] = int(state["counts"].get(plat, 0)) + 1
                    log("OK %s %s #%d url=%s (total=%d)" % (plat, site, idx + 1, url, len(state["published"])))
                else:
                    fails += 1
                    state["last_error"] = {"platform": plat, "site": site, "err": err, "at": now_iso()}
                    log("FAIL %s %s #%d %s" % (plat, site, idx + 1, err))
                    if flooded:
                        blocked.add(site)
                        log("BLOCK %s %s token flood, blocked=%d/%d sites" % (plat, site, len(blocked), len(sites)))
                        if len(blocked) >= len(sites):
                            stop = True
                    elif fails >= 4:
                        log("STOP %s after %d consecutive failures" % (plat, fails))
                        stop = True
                save_state(state)
                if not stop:
                    time.sleep(SLEEP.get(plat, 0.6))
        save_state(state)
        log("PLATFORM-DONE %s counts=%s" % (plat, state["counts"]))
        if a.git_sync:
            git_sync("chore(api-backlinks): %s 发布 %d 条（累计 %d）" % (plat, added, len(state["published"])))

    save_state(state)
    log("DONE added=%d total=%d counts=%s" % (added, len(state["published"]), state["counts"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
