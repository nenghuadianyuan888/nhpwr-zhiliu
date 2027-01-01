# -*- coding: utf-8 -*-
"""导出 _backlinks/logs/api_publish_state.json 为清单 CSV。用法: python3 export_api_csv.py <out.csv>"""
import csv, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
state = json.load(open(os.path.join(HERE, "logs", "api_publish_state.json"), encoding="utf-8"))
hosts = {"zhiliu": "zhiliu.nhpwr.com", "suidao": "suidao.nhpwr.com", "gaosu": "gaosu.nhpwr.com",
         "cctv": "cctv.nhpwr.com", "tongxin": "tongxin.nhpwr.com"}
out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "api_links.csv")
rows = state.get("published", [])
with open(out, "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["序号", "站点", "站点域名", "平台", "标题", "外链URL", "发布时间"])
    for i, p in enumerate(rows, 1):
        w.writerow([i, p["site"], hosts.get(p["site"], ""), p["platform"], p.get("title", ""), p["url"], p.get("at", "")])
print("exported", len(rows), "->", out)
