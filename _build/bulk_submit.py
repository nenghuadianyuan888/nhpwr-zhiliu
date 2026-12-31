# -*- coding: utf-8 -*-
"""扩词批量文章（bulk-5001 起）上线后的搜索提交：IndexNow 批量推送 + Bing/Google sitemap ping。

用法：python3 _build/bulk_submit.py --site zhiliu [--dry-run]
"""
import argparse
import datetime
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import site_defs as D

BJ = datetime.timezone(datetime.timedelta(hours=8))
UA = "NH-POWER-SearchSubmit/1.0 (+https://www.nhpwr.com/)"


def now_iso():
    return datetime.datetime.now(BJ).strftime("%Y-%m-%d %H:%M:%S +0800")


def http_get(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, (r.read(160) or b"").decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:
        return 0, str(e)[:120]


def post_json(url, payload, timeout=40):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type": "application/json; charset=utf-8", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, (r.read(200) or b"").decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, (e.read(200) or b"").decode("utf-8", "ignore")
    except Exception as e:
        return 0, str(e)[:120]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True, choices=D.SITE_ORDER)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    key = a.site
    meta = D.SITES[key]
    host = meta["domain"]
    base = f"https://{host}"
    index_key = meta["indexnow_key"]
    key_url = f"{base}/{index_key}.txt"

    plan = json.load(open(os.path.join(HERE, f"expand_plan_{key}.json"), encoding="utf-8"))
    exp_urls = [f"{base}/news/{it['key']}/" for it in plan]
    state_path = os.path.join(HERE, f"bulk_submit_state_{key}.json")
    state = {}
    if os.path.exists(state_path):
        state = json.load(open(state_path, encoding="utf-8"))
    done = set(state.get("indexnow_urls", []))
    todo = [u for u in exp_urls + [f"{base}/news/", f"{base}/sitemap.xml"] if u not in done]

    print(f"{key}: expand_urls={len(exp_urls)} todo={len(todo)}")
    if a.dry_run:
        return 0

    st, body = http_get(key_url, timeout=12)
    if st != 200 or body.strip() != index_key:
        print(f"SKIP: {key_url} not live (HTTP {st})")
        return 1

    result = {"at": now_iso(), "site": key, "url_count": len(todo), "indexnow": []}
    # IndexNow 单次最多 10000 条，这里按 1000 条分批
    ok_all = True
    for i in range(0, len(todo), 1000):
        chunk = todo[i:i + 1000]
        payload = {"host": host, "key": index_key, "keyLocation": key_url, "urlList": chunk}
        for ep in ("https://api.indexnow.org/indexnow", "https://www.bing.com/indexnow"):
            status, resp = post_json(ep, payload)
            result["indexnow"].append({"endpoint": ep, "batch": len(chunk), "status": status, "body": resp[:120]})
            print(f"IndexNow {ep} batch={len(chunk)} -> HTTP {status} {resp[:100]}")
        if 200 <= status < 300:
            done.update(chunk)
        else:
            ok_all = False

    # sitemap ping（Bing 支持 ping；Google 旧 ping 端点已废弃，仍按原流程尝试并在 GSC 侧依赖 robots/sitemap）
    for name, endpoint in (("bing", "https://www.bing.com/ping?sitemap="), ("google", "https://www.google.com/ping?sitemap=")):
        for sm in (base + "/sitemap.xml", base + "/sitemap-en.xml"):
            s, _ = http_get(endpoint + urllib.parse.quote(sm, safe=""), timeout=15)
            print(f"{name} sitemap ping {sm} -> HTTP {s}")
            result[name + "_ping_" + sm.rsplit("/", 1)[-1]] = s

    state.setdefault("indexnow_urls", [])
    state["indexnow_urls"] = sorted(done)
    state["last_run"] = result
    state["last_at"] = result["at"]
    json.dump(state, open(state_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("BULK_SUBMIT_DONE", key, "indexnow_done", len(done), "ok", ok_all)
    return 0


if __name__ == "__main__":
    sys.exit(main())
