# -*- coding: utf-8 -*-
"""GitHub Pages 自定义域名 HTTPS 证书巡检与自动续期触发（GitHub Actions 服务器侧运行）。

GitHub Pages 会为已验证的自定义域名自动签发并续期 Let's Encrypt 证书（到期前自动续签）。
本脚本每次运行做四件事：
  1. 读取仓库 Pages 设置（cname / https_enforced / https_certificate）；
  2. 若未强制 HTTPS，则调用 API 打开 https_enforced；
  3. 若证书状态不是 approved，或 30 天内到期，则触发 Pages 重新构建以重新签发/续期；
  4. 用 openssl 直连站点读取线上证书到期时间，并验证 http:// 是否自动跳转到 https://，写入 _maintenance/https_status.json 归档。

用法：python3 _maintenance/https_check.py --key zhiliu [--git-sync]
环境变量：GITHUB_TOKEN（Actions 内置令牌，需 pages:write 权限）
"""
import argparse
import datetime
import json
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "_build"))
import site_defs as D

TZ = datetime.timezone(datetime.timedelta(hours=8))
API = "https://api.github.com"


def now_iso():
    return datetime.datetime.now(TZ).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def api(method, path, token, body=None, timeout=40):
    url = API + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "nhpwr-https-bot")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            return r.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"message": raw[:200]}


def live_cert(host, port=443):
    """直连站点读取线上证书（Cloudflare 边缘证书）：返回 notAfter 与剩余天数。"""
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((host, port), timeout=15) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as ss:
                cert = ss.getpeercert()
        exp = cert.get("notAfter")
        dt = datetime.datetime.strptime(exp, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=datetime.timezone.utc)
        days = (dt - datetime.datetime.now(datetime.timezone.utc)).days
        issuer = dict(x[0] for x in cert.get("issuer", ()))
        return {"ok": True, "not_after": dt.strftime("%Y-%m-%dT%H:%M:%SZ"), "days_left": days,
                "issuer": issuer.get("organizationName", ""), "subject": host}
    except Exception as e:  # noqa
        return {"ok": False, "error": str(e)[:160]}



def https_redirect(domain):
    """检查 http:// 访问是否自动 301/308 跳转到 https://（Cloudflare Always Use HTTPS / GitHub Pages 强制 HTTPS）。"""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    try:
        req = urllib.request.Request("http://%s/" % domain, method="GET", headers={"User-Agent": "Mozilla/5.0"})
        opener = urllib.request.build_opener(NoRedirect)
        try:
            with opener.open(req, timeout=15) as r:
                code, loc = r.status, r.headers.get("Location", "")
        except urllib.error.HTTPError as e:
            code, loc = e.code, e.headers.get("Location", "")
        ok = code in (301, 302, 307, 308) and loc.lower().startswith("https://")
        return {"ok": ok, "status": code, "location": loc[:160]}
    except Exception as e:  # noqa
        return {"ok": False, "error": str(e)[:160]}


def origin_probe(domain):
    """直连 GitHub Pages 源站 IP 读证书：判断 GitHub 是否为该自定义域名签发了证书（Cloudflare 代理后边缘证书无法反映源站）。"""
    ips = ["185.199.108.153", "185.199.109.153", "185.199.110.153", "185.199.111.153"]
    last = ""
    for ip in ips:
        try:
            ctx = ssl._create_unverified_context()
            with socket.create_connection((ip, 443), timeout=12) as sock:
                with ctx.wrap_socket(sock, server_hostname=domain) as ss:
                    der = ss.getpeercert(True)
            pem = ssl.DER_cert_to_PEM_cert(der)
            tmp = os.path.join(tempfile.gettempdir(), "nhpwr_origin_%s.pem" % domain)
            with open(tmp, "w") as fh:
                fh.write(pem)
            try:
                dec = ssl._ssl._test_decode_cert(tmp)
            finally:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            san = [v for k, v in dec.get("subjectAltName", ()) if k == "DNS"]
            issuer = dict(x[0] for x in dec.get("issuer", ()))
            dt = datetime.datetime.strptime(dec.get("notAfter", ""), "%b %d %H:%M:%S %Y %Z").replace(tzinfo=datetime.timezone.utc)
            return {"ip": ip, "matches_domain": domain in san, "san": san[:6], "issuer": issuer.get("organizationName", ""),
                    "not_after": dt.strftime("%Y-%m-%dT%H:%M:%SZ"), "days_left": (dt - datetime.datetime.now(datetime.timezone.utc)).days}
        except Exception as e:  # noqa
            last = "%s: %s" % (ip, str(e)[:100])
    return {"ok": False, "error": last}

def git_sync(msg):
    def run(args):
        return subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
    run(["git", "add", "_maintenance"])
    st = run(["git", "status", "--porcelain", "--", "_maintenance"])
    if not st.stdout.strip():
        return True
    run(["git", "commit", "-m", msg])
    run(["git", "pull", "--rebase", "origin", "main"])
    p = run(["git", "push", "origin", "HEAD:main"])
    return p.returncode == 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", required=True, choices=D.SITE_ORDER)
    ap.add_argument("--git-sync", action="store_true")
    a = ap.parse_args()

    token = os.environ.get("GITHUB_TOKEN", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    domain = D.SITES[a.key]["domain"]
    status = {"key": a.key, "domain": domain, "checked_at": now_iso(), "repo": repo,
              "policy": "GitHub Pages 自动签发/续期 Let's Encrypt 证书（未走代理时）；域名经 Cloudflare 代理时由 Cloudflare 边缘证书自动续期；本任务每天巡检：证书到期时间、http→https 跳转，异常时触发续期/记录告警", "actions": []}

    if token and repo:
        code, pg = api("GET", f"/repos/{repo}/pages", token)
        status["pages_api_http"] = code
        if code == 200:
            cert = pg.get("https_certificate") or {}
            status["pages_api_keys"] = sorted(pg.keys())
            status["https_enforced"] = pg.get("https_enforced")
            status["cname"] = pg.get("cname")
            status["protected_domain_state"] = pg.get("protected_domain_state")
            status["pending_domain_unverified_at"] = pg.get("pending_domain_unverified_at")
            status["pages_cert_state"] = cert.get("state")
            status["pages_cert_expires_at"] = cert.get("expires_at")
            status["pages_cert_domains"] = cert.get("domains")
            # 1) 未强制 HTTPS -> 打开
            if pg.get("https_enforced") is not True:
                c2, r2 = api("PATCH", f"/repos/{repo}/pages", token, {"https_enforced": True})
                status["actions"].append({"op": "enforce_https", "http": c2,
                                          "result": (r2.get("https_enforced") if c2 == 200 else str(r2)[:200])})
                if c2 == 200:
                    status["https_enforced"] = r2.get("https_enforced", True)
            # 2) 证书未 approved 或 30 天内到期 -> 触发重新构建以重新签发
            exp = cert.get("expires_at")
            near = False
            if exp:
                try:
                    dt = datetime.datetime.strptime(exp[:10], "%Y-%m-%d").date()
                    near = (dt - datetime.datetime.now(TZ).date()).days <= 30
                except Exception:
                    pass
            # 只有 API 明确给出证书对象且状态异常时才触发重建，避免证书字段缺失时每周空跑
            if cert and (cert.get("state") != "approved" or near):
                c3, r3 = api("POST", f"/repos/{repo}/pages/builds", token, {})
                status["actions"].append({"op": "request_pages_build_for_cert", "http": c3,
                                          "result": (r3.get("status") if isinstance(r3, dict) else str(r3)[:120])})
            elif not cert:
                status["actions"].append({"op": "cert_field_missing", "result": "Pages API 未返回 https_certificate，改为仅凭线上证书到期时间判断"})
        else:
            status["actions"].append({"op": "get_pages", "http": code, "result": (pg or {}).get("message", "")[:160] if isinstance(pg, dict) else ""})
    else:
        status["actions"].append({"op": "pages_api", "result": "缺少 GITHUB_TOKEN / GITHUB_REPOSITORY"})

    # 3) 线上证书（边缘证书）到期时间
    live = live_cert(domain)
    status["live_cert"] = live
    # 3a) http:// 是否自动跳转到 https://
    redir = https_redirect(domain)
    status["http_to_https"] = redir
    if not redir.get("ok"):
        status["actions"].append({"op": "http_redirect_missing", "result": "http:// 未自动跳转到 https://，需在 Cloudflare SSL/TLS 打开 Always Use HTTPS 或使用 Redirect Rule", "detail": redir})
    # 3b) GitHub Pages 源站是否已给该自定义域名签发证书
    origin = origin_probe(domain)
    status["origin_cert"] = origin
    if origin.get("matches_domain") is False:
        status["actions"].append({"op": "origin_cert_note", "result": "GitHub Pages 源站未返回该域名证书：域名经 Cloudflare 代理时 GitHub 无法完成域名校验；HTTPS 由 Cloudflare 边缘证书提供并自动续期"})
    if live.get("ok") and live.get("days_left", 999) <= 30:
        status["actions"].append({"op": "warn", "result": f"线上证书 {live['days_left']} 天后到期，边缘证书由 Cloudflare 自动续期（到期前 30 天内续签），若临近到期未换新需检查 Cloudflare SSL/TLS 设置"})

    out = os.path.join(HERE, "https_status.json")
    old = None
    if os.path.exists(out):
        try:
            old = json.load(open(out, encoding="utf-8"))
        except Exception:
            old = None
    keep = old.get("history", []) if isinstance(old, dict) else []
    brief = {"at": status["checked_at"], "https_enforced": status.get("https_enforced"),
             "pages_cert_state": status.get("pages_cert_state"), "pages_cert_expires_at": status.get("pages_cert_expires_at"),
             "http_to_https_ok": bool(redir.get("ok")), "http_status": redir.get("status"),
             "live_not_after": live.get("not_after"), "live_days_left": live.get("days_left")}
    keep.append(brief)
    status["history"] = keep[-24:]
    json.dump(status, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(status, ensure_ascii=False, indent=1))

    if a.git_sync:
        ok = git_sync(f"https({a.key}): cert check {brief['pages_cert_state']} live_days_left={live.get('days_left')}")
        print("[https] git_sync", ok, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
