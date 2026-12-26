# 能华直流远供 · DC Remote Power Systems

Static bilingual website for **zhiliu.nhpwr.com** (NH POWER / Jinan Nenghua).

- Chinese: `/`  ·  English: `/en/`
- 产品中心 / Products, 解决方案 / Solutions, 选型指南 / Sizing guide, 压降计算器 / Voltage-drop calculator, 案例 / Cases, 支持 / Support, 新闻 / News, 关于 / About, 联系 / Contact
- Every inner page has a banner; product images are customer photos cut out with transparent background.
- SEO/GEO: semantic HTML, canonical + hreflang, sitemap.xml / sitemap-en.xml, robots.txt, JSON-LD (Organization, WebSite, Breadcrumb, Product, FAQPage, Article), RSS, llms.txt / llms-full.txt, `ai/*.json`, `data/geo.json`.
- Daily automation: `.github/workflows/daily-auto.yml` regenerates 10 Chinese news articles per day at 08:20 Beijing time, commits the site, deploys `gh-pages`, and pushes URLs to IndexNow.
- Source: `_build/` (pure Python 3, no third-party runtime dependencies except Pillow & reportlab for local asset generation; CI only needs Python 3 + requests).
- Rebuild locally: `python3 _build/build.py --site zhiliu`
- Daily generation: `python3 _build/daily_gen.py --site zhiliu` then `python3 _build/daily_publish.py --site zhiliu`

Contact: 0531-68684888 · 18766446695 · 18766446695@163.com · 山东省济南市高新区联合财富广场1号楼1506
