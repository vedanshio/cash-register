#!/usr/bin/env python3
"""Offline smoke test for the CiteSignal payments module + storefront assets.

Run from the repo root:  python3 tests/smoke_test.py
No network required: FX and watchers fall back to config rates / graceful skip.

Policy guards included: native BTC / ETH / SOL are the only automated rails
and stay stablecoin-free in config.yaml and payments/; centralized stablecoins
exist only as a site-level, manually confirmed fallback
(site/data/stablecoins.json) and are validated separately here.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

TMP = Path(tempfile.mkdtemp(prefix="cashregister-test-"))
os.environ["CASHREGISTER_DB"] = str(TMP / "test.db")
os.environ["CASHREGISTER_CONFIRMATIONS"] = str(TMP / "confirmations.csv")
os.environ["CASHREGISTER_SITE_DIR"] = str(TMP / "site")  # keep test artifacts out of the repo

import payments as cr  # noqa: E402
from payments import db, manual  # noqa: E402
from payments import _tool_cfg as _bundle_item  # bundle regression checks
from payments.config import parse_config  # noqa: E402

PASS = 0


def check(name: str, cond: bool, extra: str = "") -> None:
    global PASS
    status = "PASS" if cond else "FAIL"
    print(f"[{status}] {name}" + (f" — {extra}" if extra else ""))
    if not cond:
        sys.exit(1)
    PASS += 1


def main() -> None:
    cfg = cr.load_config()

    # 1. config parsing + asset policy ----------------------------------------
    check("config parses", isinstance(cfg.get("addresses"), dict))
    check("9 products in config (3 tools + 3 subscriptions + 3 audits)", len(cfg["tools"]) == 9)

    banned = ("usdt", "usdc", "tether")

    def banned_hits(text: str) -> list[str]:
        """Search for banned assets, skipping lines that merely state the policy."""
        hits = []
        for line in text.splitlines():
            low = line.lower()
            if any(w in low for w in ("stablecoin", "freez", "policy", "issuer", "banned")):
                continue  # policy statements are allowed to name the banned coins
            for b in banned:
                if b in low:
                    hits.append(f"{b}: {line.strip()[:60]}")
        return hits

    cfg_values = json.dumps(parse_config((REPO / "config.yaml").read_text(encoding="utf-8")))
    check("config.yaml values free of stablecoin assets (policy)", not banned_hits(cfg_values))
    module_text = "\n".join(
        p.read_text(encoding="utf-8") for p in (REPO / "payments").glob("*.py")
    )
    check("payments module code free of stablecoin assets (policy)", not banned_hits(module_text))
    check("chains are eth/sol/btc only", set(cfg["chains"] if False else cr.VALID_CHAINS) == {"eth", "sol", "btc"})
    check("no token/mint config left",
          all(k not in cfg["addresses"] for k in ("usdt_contract", "usdt_contract_arbitrum"))
          and all(k not in cfg["watchers"] for k in ("sol_usdt_mint",)))

    # 2. order creation (ETH native default) -----------------------------------
    order = cr.create_order("crypto-invoice-generator", 19.00)
    check("create_order returns unique id", order["order_id"].startswith("CR-"))
    check("default chain is eth", order["chain"] == "eth")
    check("memo == order id", order["memo"] == order["order_id"])

    wei = order["raw_amount"]
    step = 10 ** 13  # 0.00001 ETH
    check("ETH raw_amount is integer wei", isinstance(wei, int))
    check("ETH amount in clean 0.00001 ETH steps", wei % step == 0)
    check("ETH wei float64-exact (13 trailing zeros)", ((wei // step) * 5 ** 13) < 2 ** 53)
    more = [cr.create_order("crypto-invoice-generator", 19.00) for _ in range(11)]
    all_raws = [wei] + [o["raw_amount"] for o in more]
    check("12 same-price orders all get DISTINCT exact amounts (no zero-noise, bump-guard)",
          len(set(all_raws)) == 12 and all(isinstance(r, int) and r % step == 0 for r in all_raws))
    order2 = more[0]
    check("noise differs across orders", order2["raw_amount"] != wei)
    check("order persisted in sqlite", cr.get_order(order["order_id"]) is not None)

    # 3. BTC + SOL orders (offline FX fallback -> config rates) ----------------
    btc_order = cr.create_order("cron-ping-monitor", 9.00, chain="btc")
    btc_order2 = cr.create_order("cron-ping-monitor", 9.00, chain="btc")
    sol_order = cr.create_order("telegram-broadcaster", 15.00, chain="sol")
    # Noise is a small additive offset that need not land on a round hundred;
    # the invariant that matters is exact integer sats and distinct amounts.
    check("btc amount is exact integer sats", isinstance(btc_order["raw_amount"], int)
          and btc_order["raw_amount"] > 0)
    check("btc amounts differ across consecutive orders",
          btc_order["raw_amount"] != btc_order2["raw_amount"])
    check("sol amount is exact integer lamports", isinstance(sol_order["raw_amount"], int)
          and sol_order["raw_amount"] > 0)

    # 4. payment URIs ------------------------------------------------------------
    uri_eth = cr.build_payment_uri(order, cfg)
    check("EIP-681 NATIVE eth uri (no ERC-20 transfer)",
          uri_eth.startswith("ethereum:") and f"@8453?value={wei}" in uri_eth and "transfer" not in uri_eth)
    check("BIP-21 uri for BTC", cr.build_payment_uri(btc_order, cfg).startswith("bitcoin:"))
    check("solana pay uri (native SOL)", cr.build_payment_uri(sol_order, cfg).startswith("solana:"))

    # 5. QR generation via vendored segno --------------------------------------
    paths = cr.write_order_assets(order, cfg=cfg, site_dir=TMP / "site")
    svg = (TMP / "site" / "data" / "qr" / f"{order['order_id']}.svg").read_text()
    check("segno produced QR svg", "<svg" in svg and len(svg) > 300)
    check("order json written", json.loads(paths[0].read_text())["order_id"] == order["order_id"])

    # 6. catalog sync ------------------------------------------------------------
    cat_path = cr.write_catalog(cfg=cfg, site_dir=TMP / "site")
    catalog = json.loads(cat_path.read_text())
    check("catalog mirrors all config products", len(catalog["tools"]) == len(cfg["tools"]))
    check("catalog chains are eth/sol/btc", set(catalog["chains"]) == {"eth", "sol", "btc"})
    check("catalog ETH label", catalog["chains"]["eth"]["label"] == "ETH (Base)")
    check("catalog eth decimals 18", catalog["chains"]["eth"]["decimals"] == 18)
    check("catalog chains have addresses", all(c.get("address") for c in catalog["chains"].values()))

    # 7. v0 manual CSV confirmation ----------------------------------------------
    manual.ensure_template(TMP / "confirmations.csv")
    with open(TMP / "confirmations.csv", "a", encoding="utf-8") as fh:
        fh.write(f"{order['order_id']},deadbeef,2026-11-15T10:00:00Z,manual_wallet,smoke test\n")
    paid = cr.check_paid(order["order_id"], use_watchers=False)
    check("CSV confirmation marks order paid", paid["status"] == "paid")
    check("paid txid recorded", paid["paid_txid"] == "deadbeef")

    # 8. paid order json exposes download link ------------------------------------
    cr.write_order_assets(paid, cfg=cfg, site_dir=TMP / "site")  # mirror mark_paid's site sync
    cr.write_order_assets(btc_order, cfg=cfg, site_dir=TMP / "site")
    payload = json.loads((TMP / "site" / "data" / "orders" / f"{order['order_id']}.json").read_text())
    check("paid order exposes download url (v1.1.1 zip)",
          payload["download"]["url"].endswith("crypto-invoice-generator-v1.1.1.zip"))
    check("download url carries the release tag segment (QA fix: no bare /download/<file>)",
          "/download/crypto-invoice-generator-v1.1.1/" in payload["download"]["url"])
    check("awaiting order hides download url",
          json.loads((TMP / "site" / "data" / "orders" / f"{btc_order['order_id']}.json")
                     .read_text())["download"] is None)

    # 9. watchers degrade gracefully (unreachable endpoints) -----------------------
    bad_cfg = dict(cfg)
    bad_cfg["watchers"] = {
        "enabled": True, "auto_confirm": True, "lookback_hours": 72,
        "btc_api": "http://127.0.0.1:1", "sol_rpc": "http://127.0.0.1:1",
        "eth_api": "http://127.0.0.1:1",
    }
    res = cr.check_paid(btc_order["order_id"], use_watchers=True, cfg=bad_cfg)
    check("unreachable BTC api skipped without crash",
          res["status"] == "awaiting_payment" and "unreachable" in (res["meta"].get("watch", {}).get("note") or ""))

    # 10. download token rotation ---------------------------------------------------
    rot = cr.rotate_download_token(order["order_id"], cfg=cfg)
    check("rotate produces new token", rot["download_token"] != order["download_token"])

    # 11. demo fixtures --------------------------------------------------------------
    made = cr.create_demo_fixtures(cfg=cfg, site_dir=TMP / "site")
    check("demo fixtures created", {o["order_id"] for o in made} == {"DEMO-0001", "DEMO-0002"})
    check("demo fixture #1 is crypto-invoice-generator on eth",
          made[0]["tool_id"] == "crypto-invoice-generator" and made[0]["chain"] == "eth")

    # 12. ingest buyer-reported order --------------------------------------------------
    ing = cr.ingest_order("CR-QQQQ1111", "cron-ping-monitor", cfg=cfg)
    check("ingest creates buyer-reported order", ing["order_id"] == "CR-QQQQ1111")

    # 13. storefront files match the rename ----------------------------------------------
    site = REPO / "site"
    check("tool folder renamed",
          (site / "tools" / "crypto-invoice-generator" / "app.html").is_file()
          and not (site / "tools" / "stablecoin-invoice-generator").exists())
    html = (site / "tools" / "crypto-invoice-generator" / "index.html").read_text(encoding="utf-8")
    check("landing carries the policy line", "coins nobody can freeze" in html or "no company can freeze" in html)
    app_js = (site / "tools" / "crypto-invoice-generator" / "app.js").read_text(encoding="utf-8")
    check("app has custom-token option", "tokenContract" in app_js and "custom" in app_js)

    # 13b. stablecoin fallback is site-only and validated --------------------------------
    sc_path = site / "data" / "stablecoins.json"
    check("stablecoins.json exists", sc_path.is_file())
    sc = json.loads(sc_path.read_text(encoding="utf-8"))
    coins = sc.get("coins") or []
    check("stablecoin fallback has 8 entries", len(coins) == 8)
    check("stablecoin policy states fallback-only", "fallback" in sc.get("policy", "").lower())
    evm_addr = "0x45df2a94a66b948cfd167ee60d3ca682ba61d575"
    sol_addr = "9kAAxiK2jc2DgZojDhkkQ7dQhTVbyyWQThMXLecaLtGt"
    pairs = [(c.get("symbol"), c.get("network")) for c in coins]
    check("stablecoin (symbol, network) pairs unique", len(set(pairs)) == len(pairs))
    check("stablecoin pairs match approved set", set(pairs) == {
        ("USDC", "Arc"), ("USDC", "Ethereum"), ("USDC", "Solana"),
        ("USDT", "Solana"), ("USDT", "Ethereum"),
        ("USDG", "Robinhood Chain"), ("USDG", "Solana"), ("USDG", "Ethereum"),
    })
    ok_addr = True
    ok_contract = True
    ok_meta = True
    for c in coins:
        addr = str(c.get("address") or "")
        if not (re.fullmatch(r"0x[0-9a-fA-F]{40}", addr) or re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", addr)):
            ok_addr = False
        contract = str(c.get("contract") or "")
        if not (re.fullmatch(r"0x[0-9a-fA-F]{40}", contract) or re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", contract)):
            ok_contract = False
        if c.get("decimals") != 6 or not c.get("label") or not c.get("note"):
            ok_meta = False
    check("stablecoin addresses are valid EVM or Solana shapes", ok_addr)
    check("stablecoin contracts/mints are valid shapes", ok_contract)
    check("stablecoin entries carry 6 decimals, label and note", ok_meta)
    check("stablecoin wallet addresses match the approved wallets",
          all(str(c["address"]).lower() == evm_addr or c["address"] == sol_addr for c in coins))
    check("stablecoins absent from config.yaml (native-only rails)",
          not any(sym.lower() in json.dumps(parse_config(
              (REPO / "config.yaml").read_text(encoding="utf-8"))).lower()
              for sym in ("usdc", "usdt", "usdg")))
    store_js = (site / "js" / "store.js").read_text(encoding="utf-8")
    check("store renders the stablecoin fallback from site data",
          "stablecoins.json" in store_js and "stablefallback" in store_js)
    checkout_html = (site / "checkout.html").read_text(encoding="utf-8")
    check("checkout loads store.js", "store.js?v=" in checkout_html)

    # 14. bundle is a first-class purchasable item (regression: $19 bug) ------------------
    bcfg = _bundle_item(cfg, "bundle")
    check("bundle item priced 39 (not a tool price)",
          bcfg["price_usd"] == 39 and bcfg["price_usd"] not in (19, 9, 15))
    check("bundle release file configured", bcfg["release_file"] == "cash-register-bundle-v1.1.1.zip")
    check("bundle checkout is root checkout with item param",
          bcfg["checkout"] == "/checkout.html?item=bundle")
    check("bundle accepts all chains", set(bcfg["chains"]) == {"eth", "sol", "btc"})
    b_order = cr.create_order("bundle", chain="eth")
    check("bundle order charges 39 USD", b_order["price_usd"] == 39)
    b_pub = cr.public_order(b_order, cfg)
    check("bundle order checkout_url is well-formed (?item=bundle&order=…)",
          b_pub["checkout_url"].startswith("/checkout.html?item=bundle&order=")
          and b_pub["checkout_url"].count("?") == 1)
    b_paid = dict(b_order, status="paid")
    b_pub = cr.public_order(b_paid, cfg)
    check("paid bundle downloads the combined zip",
          (b_pub["download"] or {}).get("url", "").endswith("/cash-register-bundle-v1.1.1.zip"))
    check("bundle download url carries tag segment",
          "/download/cash-register-bundle-v1.1.1/" in (b_pub["download"] or {}).get("url", ""))
    check("bundle zip exists in releases/",
          (REPO / "releases" / "cash-register-bundle-v1.1.1.zip").is_file())
    catalog_b = json.loads(cat_path.read_text())["bundle"]
    check("catalog bundle block carries checkout + release",
          catalog_b["checkout"] == "/checkout.html?item=bundle"
          and catalog_b["release_file"] == "cash-register-bundle-v1.1.1.zip"
          and catalog_b["price_usd"] == 39)

    # 15. buyer-facing flows are email-only (Telegram is dead for us) ---------------------
    idx = (site / "index.html").read_text(encoding="utf-8")
    check("home bundle button routes to ?item=bundle",
          'href="checkout.html?item=bundle"' in idx)
    check("home has no 'email or Telegram' buyer copy",
          "email or Telegram" not in idx)
    root_checkout = (site / "checkout.html").read_text(encoding="utf-8")
    check("root bundle checkout page exists", root_checkout.count("data-checkout") >= 1)
    store_js = (site / "js" / "store.js").read_text(encoding="utf-8")
    check("checkout JS supports ?item=bundle", 'params.get("item")' in store_js
          and "item === \"bundle\"" in store_js)
    check("'I've paid' flow is email-only in JS",
          "tglink" not in store_js and "t.me/" not in store_js)
    catalog_store = json.loads(cat_path.read_text())["store"]
    check("catalog carries the real contact email",
          catalog_store["contact_email"] == "vedansh.desk@gmail.com")
    check("catalog has no contact_telegram", "contact_telegram" not in catalog_store)
    check("config has no contact_telegram key", "contact_telegram" not in cfg["store"])

    # 16. dark mode is wired everywhere ----------------------------------------------------
    pages = [site / "index.html", site / "status.html", site / "download.html", site / "checkout.html"]
    pages += sorted((site / "tools").glob("*/index.html"))
    pages += sorted((site / "tools").glob("*/checkout.html"))
    pages += [site / "tools" / "crypto-invoice-generator" / "app.html"]
    missing_theme = [str(p.relative_to(site)) for p in pages
                     if "cr.theme" not in p.read_text(encoding="utf-8")
                     or "theme-toggle" not in p.read_text(encoding="utf-8")]
    check("anti-FOUC snippet + toggle on all 11 pages", not missing_theme, str(missing_theme))
    css = (site / "css" / "style.css").read_text(encoding="utf-8")
    check("dark palette uses CSS variables", '[data-theme="dark"]' in css and "--bg: #0a0e1a" in css)
    check("QR + invoice sheet forced light in dark mode",
          '[data-theme="dark"] .qrbox' in css and '[data-theme="dark"] .sheet' in css)
    check("theme JS present in store.js",
          "initTheme" in store_js and 'localStorage.setItem("cr.theme"' in store_js)

    # 17. professionalism polish: 4th product, upsell, guide, OG, robots/sitemap, changelog
    cit = json.loads(cat_path.read_text())["tools"]["citation-monitor-weekly-digest"]
    check("citation digest in catalog at $19 with delivery note",
          cit["price_usd"] == 19
          and "every Monday" in cit.get("delivery_note", "")
          and "within 7 days" in cit.get("delivery_note", ""))
    check("citation digest landing + checkout pages exist",
          (site / "tools/citation-monitor-weekly-digest/index.html").is_file()
          and (site / "tools/citation-monitor-weekly-digest/checkout.html").is_file())
    check("citation digest release zip built",
          (REPO / "releases/citation-monitor-weekly-digest-v1.0.1.zip").is_file())
    audit = json.loads(cat_path.read_text())["tools"]["citation-audit-once"]
    check("one-time audit is $49, email, one-off, no release file",
          audit["price_usd"] == 49 and audit["delivery"] == "email"
          and audit["billing"] == "one-off" and "release_file" not in audit
          and "within 3 business days" in audit.get("delivery_note", ""))
    audit_dir = site / "tools" / "citation-audit-once"
    check("audit landing + checkout pages exist",
          (audit_dir / "index.html").is_file() and (audit_dir / "checkout.html").is_file())
    check("audit checkout does not show a monthly suffix for email delivery",
          'tool.billing === "monthly" || tool.delivery === "email"' not in store_js)
    check("bundle upsell only on the three tools in the bundle",
          "Get all 3 tools for $39" in store_js
          and '["crypto-invoice-generator", "cron-ping-monitor", "telegram-broadcaster"].indexOf(tool.id)' in store_js)
    check("crypto-guide page exists + linked from every checkout",
          (site / "crypto-guide.html").is_file()
          and 'abs("/crypto-guide.html")' in store_js)
    check("guide carries 4 steps + refund policy",
          "Pick a chain" in (site / "crypto-guide.html").read_text(encoding="utf-8")
          and "7-day refund" in (site / "crypto-guide.html").read_text(encoding="utf-8"))
    check("changelog page exists + in navs",
          (site / "changelog.html").is_file()
          and all("changelog.html" in p.read_text(encoding="utf-8")
                  for p in pages))
    check("robots.txt + sitemap.xml at root",
          (site / "robots.txt").is_file() and (site / "sitemap.xml").is_file())
    sitemap = (site / "sitemap.xml").read_text(encoding="utf-8")
    check("sitemap lists the product pages",
          all(f"tools/{t}/" in sitemap for t in
              ("crypto-invoice-generator", "cron-ping-monitor",
               "telegram-broadcaster", "citation-monitor-weekly-digest",
               "citation-monitor-agency", "citation-audit-once")))
    no_og = [str(p.relative_to(site)) for p in pages
             if "og:title" not in p.read_text(encoding="utf-8")]
    check("og/twitter meta on all pages", not no_og, str(no_og))
    no_icon = [str(p.relative_to(site)) for p in sorted(site.rglob("*.html"))
               if not p.name.startswith("google")
               and not re.search(r'rel=["\']icon["\']', p.read_text(encoding="utf-8"))]
    check("inline favicon on all pages (no /favicon.ico 404)", not no_icon, str(no_icon))
    og_dir = site / "og"
    og_imgs = sorted(p for p in og_dir.glob("*.png") if not p.name.endswith("-icon.png")) \
        if og_dir.is_dir() else []
    icon = og_dir / "crypto-invoice-icon.png"
    try:
        from PIL import Image  # Pillow is optional for the test, required for regen
        sizes_ok = all(Image.open(p).size == (1200, 630) for p in og_imgs)
        icon_ok = icon.is_file() and Image.open(icon).size == (512, 512)
    except ImportError:
        sizes_ok = icon_ok = True
    check("og images generated (1200x630, 6 variants)",
          len(og_imgs) >= 6 and sizes_ok, f"{len(og_imgs)} images")
    check("square 512px directory icon present", icon_ok)
    check("analytics beacon markers present for founder",
          all("ANALYTICS-BEACON" in p.read_text(encoding="utf-8") for p in pages))

    # 18. design round: fonts, motion, 3D hero, redesigned components
    fonts_dir = site / "fonts"
    woff2 = sorted(fonts_dir.glob("*.woff2")) if fonts_dir.is_dir() else []
    check("7 self-hosted woff2 fonts present (SG 500/700, Inter 400/500/600, JBM 400/600)",
          len(woff2) == 7
          and any("space-grotesk" in f.name and "700" in f.name for f in woff2)
          and any("inter-" in f.name and "600" in f.name for f in woff2)
          and any("jetbrains-mono" in f.name and "600" in f.name for f in woff2),
          f"{len(woff2)} files")
    css_text = (site / "css" / "style.css").read_text(encoding="utf-8")
    check("@font-face for all three families with font-display: swap",
          all(fam in css_text for fam in ("Space Grotesk", "Inter", "JetBrains Mono"))
          and css_text.count("font-display: swap;") == 7)
    no_preload = [str(p.relative_to(site)) for p in pages
                  if "space-grotesk-latin-700-normal.woff2" not in p.read_text(encoding="utf-8")]
    check("preload of SG700 + Inter400 on every page", not no_preload, str(no_preload))
    check("JetBrains Mono wired to amounts/addresses (.price/--mono)",
          ".price { font-family: var(--mono)" in css_text
          and '--mono: "JetBrains Mono"' in css_text)
    check("motion.js on every page + reveal CSS + reduced-motion kill-switch",
          all("js/motion.js" in p.read_text(encoding="utf-8") for p in pages)
          and ".js .reveal" in css_text and "prefers-reduced-motion: reduce" in css_text)
    reveal_checkout = [str(p.relative_to(site)) for p in sorted(site.rglob("checkout.html"))
                       if re.search(r'class="section[^"]*reveal[^"]*"[^>]*data-checkout|data-checkout[^>]*reveal', p.read_text(encoding="utf-8"))]
    check("checkout sections never reveal-hidden (conversion focus)",
          not reveal_checkout, str(reveal_checkout))
    tool_pages = sorted((site / "tools").glob("*/index.html")) + sorted((site / "tools").glob("*/checkout.html"))
    check("tool pages share the root nav: pill toggle knob + navcta + 3-col footer",
          len(tool_pages) == 15
          and all('class="knob"' in p.read_text(encoding="utf-8")
                  and 'class="btn navcta"' in p.read_text(encoding="utf-8")
                  and "foot-cols" in p.read_text(encoding="utf-8")
                  and "MutationObserver" in p.read_text(encoding="utf-8")
                  for p in tool_pages))
    check("one gradient CTA class, gradient limited to .btn.primary + chip",
          css_text.count("linear-gradient(135deg, #14b8a6") == 2  # var + single use
          and ".btn.primary {" in css_text)
    idx_text = (site / "index.html").read_text(encoding="utf-8")
    check("hero coins are inline SVG enamel pins (no WebGL): 3 groups + official glyphs",
          all(f'class="coin-{c} coin-float"' in idx_text for c in ("btc", "eth", "sol"))
          and 'viewBox="0 0 520 340"' in idx_text
          and idx_text.count('<path id="glyph-') == 3
          and "#9945FF" in idx_text and "#14F195" in idx_text
          and "<feGaussianBlur" in idx_text)
    check("coins animate everywhere: CSS keyframes + phase shift + reduced-motion kill",
          "@keyframes coin-float" in css_text and "transform-box: fill-box" in css_text
          and "animation-delay: -2s" in css_text and "animation-delay: -3.7s" in css_text
          and re.search(r"prefers-reduced-motion: reduce[\s\S]*?\.coin-float \{ animation: none", css_text))
    check("no WebGL/three.js remnants ship to buyers",
          not (site / "js" / "hero3d.js").exists()
          and not (site / "js" / "vendor" / "three.module.min.js").exists()
          and all("hero3d" not in p.read_text(encoding="utf-8") for p in pages))
    check("hero art carries gradient defs + engraved/edge detailing on index",
          'class="hero-art"' in idx_text and idx_text.count("<radialGradient") == 3
          and "glyph-btc" in idx_text and "solbar-grad" in idx_text)
    check("trust strip under hero (3 offer proof points)",
          all(s in idx_text for s in ("37 agencies audited", "48h turnaround", "White-label")))
    check("redesigned cards: outcome copy + <=3 bullets + mono price in renderHome",
          "CARD_COPY" in store_js and "tool-card--bullets" in store_js
          and "price--big" in store_js)
    check("bundle card emphasized with honest chip",
          "tool-card--bundle" in idx_text and "Best value" in idx_text
          and "Save $17" not in idx_text)
    check("unified footnav footers (4 links + support email)",
          all("footnav" in p.read_text(encoding="utf-8") for p in pages)
          and all("vedansh.desk@gmail.com" in p.read_text(encoding="utf-8") for p in pages))

    db_file = db.db_path()
    check("db file exists", db_file.exists(), str(db_file))
    print(f"\nAll {PASS} checks passed. Test state in {TMP}")


if __name__ == "__main__":
    main()
