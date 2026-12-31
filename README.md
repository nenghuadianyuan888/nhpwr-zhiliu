# 能华直流远供 · DC Remote Power Systems

Static bilingual website for **zhiliu.nhpwr.com** (NH POWER / Jinan Nenghua).

- Chinese: `/`  ·  English: `/en/`
- 产品中心 / Products, 解决方案 / Solutions, 选型指南 / Sizing guide, 压降计算器 / Voltage-drop calculator, 案例 / Cases, 支持 / Support, 新闻 / News, 关于 / About, 联系 / Contact
- Every inner page has a banner; product images are customer photos cut out with transparent background.
- SEO/GEO: semantic HTML, canonical + hreflang, sitemap.xml / sitemap-en.xml, robots.txt, JSON-LD (Organization, WebSite, Breadcrumb, Product, FAQPage, Article), RSS, llms.txt / llms-full.txt, `ai/*.json`, `data/geo.json`.
- Daily automation: `.github/workflows/daily-auto.yml` expands 10 long-tail keywords, generates 10 Chinese news articles per day at 08:20 Beijing time, rebuilds the site, commits, deploys `gh-pages`, and pushes URLs to IndexNow.
- Keyword expansion: `_build/keyword_expand.py` combines `场景 × 核心词 × 问题模板` into a long-tail keyword pool (`_build/kw_pool_zhiliu.json`); each day takes 10 unused keywords (ledger kept in the pool) and `daily_gen.py` writes one article per keyword (`make_kw_posts`), skipping the day when its articles already exist (idempotent).
- Size: unreferenced assets and build-only fonts are pruned at publish time, inline SVG icons/logo are served from one sprite (`assets/img/icons.svg`), HTML is minified (`_build/build.py`); source images are re-encoded with `_build/compress_assets.py`.
- Source: `_build/` (pure Python 3, no third-party runtime dependencies except Pillow & reportlab for local asset generation; CI only needs Python 3 + requests).
- Rebuild locally: `python3 _build/build.py --site zhiliu`
- Daily generation: `python3 _build/keyword_expand.py --site zhiliu` → `python3 _build/daily_gen.py --site zhiliu` → `python3 _build/build.py --site zhiliu` → `python3 _build/daily_publish.py --site zhiliu`

Contact: 0531-68684888 · 18766446695 · 18766446695@163.com · 山东省济南市高新区联合财富广场1号楼1506
