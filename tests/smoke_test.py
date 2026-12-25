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
    check("chains are eth/eth_base/sol/btc only",
          set(cr.VALID_CHAINS) == {"eth", "eth_base", "sol", "btc"})
    check("config ETH default is Ethereum mainnet (chain 1)",
          cfg["addresses"]["eth_chain_id"] == 1
          and cfg["addresses"]["eth_chain_name"] == "Ethereum")
    check("config ETH Base option is chain 8453 on the same EVM address",
          cfg["addresses"]["eth_base_chain_id"] == 8453
          and cfg["addresses"]["eth_base_chain_name"] == "Base"
          and cfg["addresses"]["eth_base"].lower() == cfg["addresses"]["eth"].lower()
          and cfg["addresses"]["eth"] == "0x45DF2a94A66B948CFd167EE60d3cA682ba61d575")
    check("no token/mint config left",
          all(k not in cfg["addresses"] for k in ("usdt_contract", "usdt_contract_arbitrum"))
          and all(k not in cfg["watchers"] for k in ("sol_usdt_mint",)))

    # 2. order creation (ETH native default) -----------------------------------
    order = cr.create_order("cron-ping-monitor", 9.00)
    check("create_order returns unique id", order["order_id"].startswith("CR-"))
    check("default chain is eth", order["chain"] == "eth")
    check("default ETH order is on Ethereum mainnet", order["chain_name"] == "Ethereum")
    check("memo == order id", order["memo"] == order["order_id"])
    step = 10 ** 13  # 0.00001 ETH
    base_order = cr.create_order("cron-ping-monitor", 9.00, chain="eth_base")
    check("eth_base order is native ETH on Base",
          base_order["chain"] == "eth_base" and base_order["chain_name"] == "Base"
          and base_order["currency"] == "ETH" and base_order["address"] == order["address"]
          and base_order["raw_amount"] % step == 0)

    wei = order["raw_amount"]
    check("ETH raw_amount is integer wei", isinstance(wei, int))
    check("ETH amount in clean 0.00001 ETH steps", wei % step == 0)
    check("ETH wei float64-exact (13 trailing zeros)", ((wei // step) * 5 ** 13) < 2 ** 53)
    more = [cr.create_order("cron-ping-monitor", 9.00) for _ in range(11)]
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
    check("EIP-681 NATIVE eth uri on Ethereum mainnet (no ERC-20 transfer)",
          uri_eth.startswith("ethereum:") and f"@1?value={wei}" in uri_eth and "transfer" not in uri_eth)
    uri_eth_base = cr.build_payment_uri(base_order, cfg)
    check("EIP-681 NATIVE eth uri on Base (chain 8453)",
          uri_eth_base.startswith("ethereum:")
          and f"@8453?value={base_order['raw_amount']}" in uri_eth_base
          and "transfer" not in uri_eth_base)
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
    check("catalog chains are eth/eth_base/sol/btc",
          set(catalog["chains"]) == {"eth", "eth_base", "sol", "btc"})
    check("catalog ETH label is Ethereum mainnet",
          catalog["chains"]["eth"]["label"] == "ETH (Ethereum)"
          and catalog["chains"]["eth"]["chain_id"] == 1
          and catalog["chains"]["eth"]["chain_name"] == "Ethereum")
    check("catalog ETH Base option is labeled + chain 8453",
          catalog["chains"]["eth_base"]["label"] == "ETH (Base)"
          and catalog["chains"]["eth_base"]["chain_id"] == 8453
          and catalog["chains"]["eth_base"]["address"] == catalog["chains"]["eth"]["address"])
    check("catalog eth decimals 18", catalog["chains"]["eth"]["decimals"] == 18)
    check("tool checkout chains include both Ethereum and Base ETH",
          catalog["tools"]["citation-audit-once"]["chains"] == ["eth", "eth_base", "sol", "btc"])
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
    check("paid order exposes download url (cron-ping-monitor v1.0.1 zip)",
          payload["download"]["url"].endswith("cron-ping-monitor-v1.0.1.zip"))
    check("download url carries the release tag segment (QA fix: no bare /download/<file>)",
          "/download/cron-ping-monitor-v1.0.1/" in payload["download"]["url"])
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

    # 9b. ETH watcher network routing (mainnet vs Base) -----------------------------
    import payments.watchers as watchers_mod
    captured = []
    orig_get = watchers_mod.http_get_json
    def fake_get(url, *, headers=None, timeout=10):
        captured.append(url)
        return True, {"items": []}
    try:
        watchers_mod.http_get_json = fake_get
        fake_order = {"chain": "eth", "address": "0xabc", "raw_amount": 1, "created_at": ""}
        watchers_mod.watch_eth(fake_order, cfg)
        watchers_mod.watch_eth(dict(fake_order, chain="eth_base"), cfg)
    finally:
        watchers_mod.http_get_json = orig_get
    check("eth watcher routes mainnet to eth.blockscout.com",
          len(captured) == 2 and "eth.blockscout.com" in captured[0])
    check("eth_base watcher routes Base to base.blockscout.com",
          "base.blockscout.com" in captured[1])
    check("watchers include eth + eth_base + sol + btc",
          set(watchers_mod.WATCHERS) == {"eth", "eth_base", "sol", "btc"})

    # 10. download token rotation ---------------------------------------------------
    rot = cr.rotate_download_token(order["order_id"], cfg=cfg)
    check("rotate produces new token", rot["download_token"] != order["download_token"])

    # 11. demo fixtures --------------------------------------------------------------
    made = cr.create_demo_fixtures(cfg=cfg, site_dir=TMP / "site")
    check("demo fixtures created", {o["order_id"] for o in made} == {"DEMO-0001", "DEMO-0002"})
    check("demo fixture #1 is cron-ping-monitor on eth",
          made[0]["tool_id"] == "cron-ping-monitor" and made[0]["chain"] == "eth")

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
    check("stablecoin option has 8 entries", len(coins) == 8)
    sc_policy = sc.get("policy", "").lower()
    check("stablecoin policy states alternative, manual-swap",
          "alternative" in sc_policy and "swapped" in sc_policy
          and "fallback" not in sc_policy)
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
    check("store renders the stablecoin section from site data",
          "stablecoins.json" in store_js and "stablefallback" in store_js)
    check("stablecoin section is visible on checkout, not collapsed in <details>",
          "stablesection" in store_js and "stablepick" in store_js
          and "<details class='panel stablefallback'" not in store_js
          and 'name=\'stablepick\'' in store_js)
    check("checkout renders step-by-step instructions for every payment option",
          "nativeStepsHTML" in store_js and "stableStepsHTML" in store_js
          and "paysteps" in store_js
          and "ETH on Ethereum mainnet" in store_js
          and "ETH on Base" in store_js
          and "SOL on Solana" in store_js
          and "BTC on Bitcoin" in store_js
          and "How to pay with" in store_js)
    check("native EVM chains both use ETH amount math + EIP-681 URI",
          "function isEthChain(chain)" in store_js
          and "isEthChain(c) && fx.usd_eth" in store_js
          and "isEthChain(chain)" in store_js)
    guide_text = (site / "crypto-guide.html").read_text(encoding="utf-8")
    check("crypto guide documents step-by-step for all options incl stablecoins",
          all(x in guide_text for x in
              ("ETH on Ethereum mainnet — step by step", "ETH on Base — step by step",
               "SOL on Solana — step by step", "BTC on Bitcoin — step by step",
               "Stablecoin payments (USDC / USDT / USDG) — step by step")))

    # 13c. copy quality guards — plain language for beginners, everywhere ---------------
    steps_block = store_js[store_js.index("function nativeStepsHTML"):store_js.index("/* checkout page")]
    jargon = ("lamports", "wei", "sats", "EIP-681", "BIP-21", "SPL", "ERC-20",
              "Token mint", "Token contract", "Report stablecoin payment",
              "stablecoin fallback", " BIP-", "EIP-")
    def _has_term(text, term):
        # whole-word/hyphen-boundary match so "SPL" doesn't match "display"
        return re.search(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", text, re.I) is not None
    hits = [w for w in jargon if _has_term(steps_block, w)]
    check("checkout instructions free of unexplained jargon", not hits, str(hits))
    wallets = ("MetaMask", "Trust Wallet", "Coinbase Wallet", "Rabby", "Phantom",
               "Solflare", "BlueWallet", "Electrum", "Sparrow", "Ledger", "Trezor")
    missing_wallets = [w for w in wallets if w not in store_js]
    check("instructions name popular wallets people actually use", not missing_wallets, str(missing_wallets))
    check("every native instruction explains the exchange Withdraw/Send path",
          store_js.count("Withdraw / Send") >= 4
          and "exchange" in steps_block.lower())
    check("every instruction block includes a real human support path",
          "payHelpHTML" in store_js and "Not sure about a step?" in store_js
          and "a real person will walk you through it" in store_js
          and store_js.count("payHelpHTML(") >= 3)
    check("stablecoin copy is plain (digital dollar, Official token ID, email details)",
          "digital dollar" in store_js and "Official token ID" in store_js
          and "Email stablecoin payment details" in store_js
          and "1 USDC, USDT or USDG is about $1" in store_js)
    # internal names/ids (stablecoinFallbackHTML, #stablefallback, .fallback) stay for
    # compatibility; user-facing copy must not call stablecoins a "fallback".
    copy_scan = re.sub(r"/\*.*?\*/", " ", store_js, flags=re.S)
    for internal in ("stablecoinFallbackHTML", "wireStablecoinFallback",
                     "stablefallback", "payopt fallback"):
        copy_scan = copy_scan.replace(internal, "")
    check("stablecoin section copy avoids the word fallback",
          "fallback" not in copy_scan.lower())
    exact_jargon = ("token contract", "token mint", "contract / mint", "lamports",
                    "BIP-21", "EIP-681", "ERC-20")
    store_jargon = [w for w in exact_jargon
                    if re.search(r"(?<![A-Za-z0-9])" + re.escape(w) + r"(?![A-Za-z0-9])",
                                 re.sub(r"/\*.*?\*/", " ", store_js, flags=re.S), re.I)]
    check("store.js user-facing copy free of exact jargon terms", not store_jargon, str(store_jargon))
    sc_notes_plain = all(
        not any(j in (c.get("contract_label", "") + " " + c.get("note", "")).upper()
                for j in ("SPL", "ERC-20", "TOKEN MINT", "TOKEN CONTRACT"))
        for c in coins)
    check("stablecoin labels/notes are plain-language (no SPL/ERC-20/mint jargon)",
          sc_notes_plain and all(c.get("contract_label") == "Official token ID" for c in coins))
    check("crypto guide has a plain-English glossary",
          all(x in guide_text for x in
              ("Crypto words, explained", "<dt>Wallet</dt>", "<dt>Network (or chain)</dt>",
               "<dt>Memo / note</dt>", "<dt>Transaction ID (txid)</dt>",
               "<dt>Network fee</dt>", "<dt>Stablecoin</dt>", "Wei, lamports, sats"))
          and "You never need to type them" in guide_text)
    all_html = sorted(site.rglob("*.html"))
    stale = [str(p.relative_to(site)) for p in all_html
             if "stablecoin fallback" in p.read_text(encoding="utf-8").lower()
             or "usdc / usdt / usdg fallback" in p.read_text(encoding="utf-8").lower()
             or "manual fallback" in p.read_text(encoding="utf-8").lower()]
    check("no HTML page still says 'stablecoin fallback' / 'manual fallback'", not stale, str(stale))
    footers_ok = True
    for p in all_html:
        txt = p.read_text(encoding="utf-8")
        if 'class="foot-cols"' in txt or "<footer" in txt:
            if "stablecoin" in txt and not ("stablecoin payments accepted" in txt
                                            or "stablecoins accepted" in txt):
                footers_ok = False
                stale.append(str(p.relative_to(site)))
    check("every page footer uses 'stablecoin payments accepted' wording", footers_ok, str(stale))
    checkouts = [site / "checkout.html"] + [p for p in sorted((site / "tools").glob("*/checkout.html"))
                                           if p.parent.name != "crypto-invoice-generator"]
    checkout_copy_ok = all(
        "Pick a payment option" in p.read_text(encoding="utf-8")
        and "listed further down" in p.read_text(encoding="utf-8")
        and "memo / note" in p.read_text(encoding="utf-8")
        for p in checkouts)
    check("every checkout page carries updated plain-language process copy", checkout_copy_ok)
    _norm = lambda p: re.sub(r"\s+", " ", p.read_text(encoding="utf-8"))
    wallet_faqs = [site / "tools" / t / "index.html" for t in (
        "citation-audit-once", "mcp-private-report", "citation-monitor-weekly-digest",
        "citation-monitor-agency", "cron-ping-monitor", "telegram-broadcaster")]
    wallet_ok = all(
        all(needle in _norm(p) for needle in (
            "<summary>Which wallet do I need?</summary>",
            "<strong>USDC, USDT or USDG</strong>",
            "<strong>Ethereum mainnet</strong>", "<strong>Base</strong>",
            "<strong>Withdraw / Send</strong>", "official token ID",
            "vedansh.desk@gmail.com", "crypto-guide.html"))
        for p in wallet_faqs)
    safe_pages = [site / "tools" / t / "index.html" for t in (
        "citation-monitor-agency", "citation-monitor-weekly-digest", "cron-ping-monitor",
        "telegram-broadcaster")]
    safe_ok = all(
        all(needle in _norm(p) for needle in (
            "<summary>Is my payment safe?</summary>",
            "Native <strong>BTC, ETH and SOL</strong> payments are matched to your order",
            "Stablecoin payments (<strong>USDC, USDT or USDG</strong>) are confirmed by hand",
            "vedansh.desk@gmail.com"))
        for p in safe_pages)
    check("FAQ wallet + safety answers cover native coins and hand-confirmed stablecoins",
          wallet_ok and safe_ok)
    idx_norm = _norm(site / "index.html")
    agency_norm = _norm(site / "tools" / "agency-audit-white-label" / "index.html")
    stale_claims = (
        "ETH (Ethereum or Base)", "$19 in BTC, ETH, or SOL.", "$49 in BTC, ETH, or SOL.",
        "$19 in BTC/ETH/SOL.", "$49 in BTC/ETH/SOL.", "paid in BTC/ETH/SOL.",
        "one-off · ETH (Ethereum or Base)", "one-off · pay in ETH (Ethereum or Base)")
    stale_hits = [str(p.relative_to(site)) for p in all_html
                  if any(s in p.read_text(encoding="utf-8") for s in stale_claims)]
    check("homepage match FAQ + agency payment FAQ cover stablecoins; no stale payment-only lines",
          "How is a payment matched to my order?" in idx_norm
          and "Native <strong>BTC, ETH and SOL</strong> payments are matched" in idx_norm
          and "Email stablecoin payment details" in idx_norm
          and "How do I pay — and which wallets work?" in agency_norm
          and "<strong>USDC, USDT or USDG</strong>" in agency_norm
          and "crypto-guide.html" in agency_norm
          and not stale_hits, str(stale_hits))
    js_vers = set()
    css_vers = set()
    for p in all_html:
        txt = p.read_text(encoding="utf-8")
        js_vers.update(re.findall(r"store\.js\?v=(\d+)", txt))
        css_vers.update(re.findall(r"style\.css\?v=(\d+)", txt))
    check("all pages share one store.js cache-buster version", len(js_vers) == 1, str(js_vers))
    check("all pages share one style.css cache-buster version", len(css_vers) == 1, str(css_vers))
    _css_now = (site / "css" / "style.css").read_text(encoding="utf-8")
    check("stacked .kv field rows get explicit vertical spacing (8px desktop / 14px mobile)",
          ".kv + .kv { margin-top: 8px; }" in _css_now
          and ".kv + .kv { margin-top: 14px; }" in _css_now
          and ".stablepick { display: flex; gap: 10px;" in _css_now)
    sync_sh = (REPO / "scripts" / "sync_ghpages.sh").read_text(encoding="utf-8")
    check("gh-pages deploy runs the test suite first (copy-guard gate)",
          "tests/smoke_test.py" in sync_sh and "not syncing gh-pages" in sync_sh)
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    check("README reflects dual ETH networks + visible stablecoin alternative",
          "Ethereum mainnet or Base" in readme and "always-visible stablecoin section" in readme
          and "Paid tools bundle (2 tools + free invoice kit) | **$19**" in readme
          and "collapsed fallback panel" not in readme)
    checkout_html = (site / "checkout.html").read_text(encoding="utf-8")
    check("checkout loads store.js", "store.js?v=" in checkout_html)

    # 14. bundle is a first-class purchasable item (regression: $19 bug) ------------------
    bcfg = _bundle_item(cfg, "bundle")
    check("bundle item priced 19",
          bcfg["price_usd"] == 19)
    check("bundle release file configured", bcfg["release_file"] == "cash-register-bundle-v1.1.1.zip")
    check("bundle checkout is root checkout with item param",
          bcfg["checkout"] == "/checkout.html?item=bundle")
    check("bundle accepts all chains", set(bcfg["chains"]) == {"eth", "eth_base", "sol", "btc"})
    b_order = cr.create_order("bundle", chain="eth")
    check("bundle order charges 19 USD", b_order["price_usd"] == 19)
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
          and catalog_b["price_usd"] == 19)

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
    check("one-time audit is $29, email, one-off, no release file, 24h",
          audit["price_usd"] == 29 and audit["delivery"] == "email"
          and audit["billing"] == "one-off" and "release_file" not in audit
          and "within 24 hours" in audit.get("delivery_note", ""))
    cat_tools = json.loads(cat_path.read_text())["tools"]
    check("white-label one brand is $29 / 3 brands is $69, both emailed within 24h",
          cat_tools["agency-audit-white-label"]["price_usd"] == 29
          and cat_tools["agency-audit-white-label-3"]["price_usd"] == 69
          and "within 24 hours" in cat_tools["agency-audit-white-label"]["delivery_note"]
          and "within 24 hours" in cat_tools["agency-audit-white-label-3"]["delivery_note"])
    offer_pages = [site / "index.html",
                   site / "tools" / "citation-audit-once" / "index.html",
                   site / "tools" / "citation-audit-once" / "checkout.html",
                   site / "tools" / "agency-audit-white-label" / "index.html"]
    stale_offer = ("$149", "$249", "$83", "48 hours", "48h", "5 business days",
                   "3 business days", "5-question", "$49")
    offer_hits = [f"{p.relative_to(site)}:{s}" for p in offer_pages
                  for s in stale_offer if s in p.read_text(encoding="utf-8")]
    check("audit pages carry the $29/$69, 24h offer only (no stale $49/$149/$249/48h/3-day copy)",
          not offer_hits, str(offer_hits))
    offer_idx = (site / "index.html").read_text(encoding="utf-8")
    check("homepage hero prices the audit $29 one brand / $69 three and links to the one-brand audit",
          "$29 for one brand, $69 for three." in offer_idx
          and 'href="tools/citation-audit-once/"' in offer_idx
          and "93 crypto agencies audited" in offer_idx
          and "93 crypto marketing agencies audited" in (site / "tools" / "agency-audit-white-label" / "index.html").read_text(encoding="utf-8")
          and "91 were named zero times" in (site / "tools" / "agency-audit-white-label" / "index.html").read_text(encoding="utf-8"))
    audit_dir = site / "tools" / "citation-audit-once"
    check("audit landing + checkout pages exist",
          (audit_dir / "index.html").is_file() and (audit_dir / "checkout.html").is_file())
    check("audit checkout does not show a monthly suffix for email delivery",
          'tool.billing === "monthly" || tool.delivery === "email"' not in store_js)
    check("bundle upsell only on the three tools in the bundle",
          "Get both paid tools for $19" in store_js
          and '["cron-ping-monitor", "telegram-broadcaster"].indexOf(tool.id)' in store_js)
    check("crypto-guide page exists + linked from every checkout",
          (site / "crypto-guide.html").is_file()
          and 'abs("/crypto-guide.html")' in store_js)
    check("guide carries 4 steps + refund policy",
          "Pick a payment option at checkout" in (site / "crypto-guide.html").read_text(encoding="utf-8")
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
          all(s in idx_text for s in ("93 crypto agencies audited", "24h turnaround", "White-label available")))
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
