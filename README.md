# CiteSignal

**A reusable crypto-checkout + digital-product-delivery stack** — plus the first
three sellable micro-tools. Built for a solo founder with a $0 service budget:

- **Decentralized assets first**: native **BTC**, native **ETH (Ethereum
  mainnet or Base)** and native **SOL** are the primary rails. No Stripe, no
  PayPal, no KYC, no card processors. Centralized stablecoins (USDC / USDT /
  USDG) are a **visible, manually confirmed alternative** for buyers who prefer
  a digital dollar; they're swapped to BTC / ETH / SOL immediately on receipt.
- **Static storefront**: pure HTML/CSS/JS, no framework, no build step.
  Serves from GitHub Pages or Cloudflare Pages for free.
- **Semi-automated confirmation**: manual CSV (v0) + keyless on-chain watchers
  (v1: mempool.space for BTC, public Solana RPC for SOL, Blockscout + Etherscan
  v2 for native ETH on Ethereum mainnet and Base).
- **Zero pip installs needed to run**: `requests` is optional (stdlib fallback);
  QR generation is vendored (`segno`, `qrcode.js`).

> Demo right now: `cd site && python3 -m http.server 8000` → http://localhost:8000
> Demo orders `DEMO-0001` (paid → download unlocked) and `DEMO-0002` (awaiting)
> are preloaded.

---

## Asset policy (founder decision, enforced in code)

**Decentralized first.** Native **BTC**, native **ETH (Ethereum mainnet,
chain ID 1; Base, chain ID 8453)** and native **SOL** are the primary rails,
the first options at checkout, and the only chains the automated watchers
handle. `tests/smoke_test.py` guards this: the payments module, `config.yaml`,
the catalog and the watchers stay free of USDT/USDC/Tether references and know
only `eth/eth_base/sol/btc` (four EVM/SOL/BTC chain keys, three assets).

**Stablecoin payments are a visible alternative.** A buyer who holds USDC /
USDT / USDG can pay from the always-visible stablecoin section on checkout
(`site/data/stablecoins.json`) listing eight verified network options — never
hidden in a collapsed panel. Each option shows the exact amount, receiving
address, order id / memo, QR, **Official token ID** (contract/mint) and a
prefilled email report to `vedansh.desk@gmail.com`. These payments are
confirmed by hand — they never touch the watchers — and are swapped to
BTC / ETH / SOL immediately on receipt. The stablecoin list is site-level
config only; no stablecoin path exists in the payments module or `config.yaml`.

One deliberate exception lives **outside** our flow: the Crypto Invoice
Generator has an optional *custom token* field so a freelancer using their own
copy of the tool can bill in whatever their client insists on — their choice,
made locally, never routed through this store.

## Repository layout

```
├── config.yaml                # addresses, prices, watcher endpoints (placeholders!)
├── payments/                  # THE REUSABLE MODULE (generic, clean)
│   ├── __init__.py            # create_order / check_paid / mark_paid / sync_static
│   ├── config.py              # tiny YAML-subset parser (no PyYAML)
│   ├── db.py                  # SQLite persistence
│   ├── amounts.py             # exact crypto amounts (integer math; ETH wei in 0.00001 steps)
│   ├── uris.py                # BIP-21 / Solana Pay / EIP-681 (native ETH value)
│   ├── manual.py              # v0: confirmations.csv
│   ├── watchers.py            # v1: BTC / SOL / native-ETH (mainnet + Base) watchers
│   ├── fx.py                  # USD→BTC/ETH/SOL rates (free APIs → config fallback)
│   ├── qr.py                  # segno wrapper (vendored)
│   └── cli.py                 # python3 -m payments create|check|mark|sync|demo|doctor
├── site/                      # the storefront (static, serves anywhere)
│   ├── index.html             # home: tool grid from data/catalog.json
│   ├── crypto-guide.html      # plain-English payment guide + glossary
│   ├── js/store.js            # checkout, per-option instructions, order pages
│   ├── status.html            # order status lookup
│   ├── download.html          # unlocked download page
│   ├── data/                  # catalog.json, stablecoins.json (visible alternative), orders/ + QR SVGs
│   └── tools/<slug>/          # landing + checkout per tool (+ the invoice app)
├── tools_src/
│   ├── cron_ping/             # tool #2: cron pinger + static status page
│   └── tg_broadcast/          # tool #3: telegram broadcast/scheduler (raw API)
├── scripts/build_releases.sh  # builds the 3 release zips into releases/
├── tests/smoke_test.py        # 140+ offline checks of the pipeline + policy/copy guards
└── vendor/                    # segno (BSD-3), qrcode.js (MIT) — no pip needed
```

## How a payment flows, end to end

```
 BUYER                                     FOUNDER (one laptop, $0 infra)
 ─────                                     ──────────────────────────────
 checkout page
   ├─ picks network (ETH Ethereum/Base, SOL, BTC)
   │    or a visible stablecoin option (8 networks)
   ├─ sees exact amount + address + network
   │    + memo + wallet QR + plain-English steps
   │    (QR built client-side)
   ├─ pays from any wallet or exchange
   └─ "Email payment details" → prefilled report
        (mailto, prefilled)  ─────────►  1) `payments ingest --order CR-XX… --tool t
                                                    (registers the id, optional --amount)
                                            2) confirms the money arrived:
                                               v0: wallet app → append row to
                                                   payments/confirmations.csv
                                               v1: `payments check --all`
                                                   runs the on-chain watchers
                                                   (mempool.space / Solana RPC /
                                                   Blockscout + Etherscan for
                                                   ETH on Ethereum mainnet or Base)
                                                   and auto-marks exact matches
                                            3) `payments sync`
                                               rewrites site/data/orders/*.json
                                            4) git push → Pages redeploys

 buyer opens /status.html?order=CR-XX…
   └─ status paid → download link
      (GitHub Releases URL + per-order token)
```

### Matching logic (why exact amounts + memos)

- **ETH (native, Ethereum mainnet or Base)**: the watcher resolves the chain
  from the order (`eth` = chain 1 via Blockscout mainnet then Etherscan v2;
  `eth_base` = chain 8453 via Blockscout Base then Etherscan v2), pulls recent
  normal transactions, and matches `to == receiving address`,
  `value == exact wei`, recent timestamp, plain transfer (empty input). No
  ERC-20 logic exists in the store path.
- **BTC / SOL**: the order carries a per-order "noise" suffix — sats /
  lamports / for ETH clean steps of 0.00001 ETH — derived from the order
  sequence, so two orders rarely demand the same amount → an exact match
  inside the lookback window identifies the payer without a memo.
- **Memos** (where supported — BTC OP_RETURN, Solana Memo program) match the
  order id `CR-XXXXXXXX`.
- **18-decimal discipline**: base conversion goes through `Decimal`, the
  stored truth is integer `raw_amount` (wei), and every wei value ends in 13
  zeros → always exactly representable, no float drift.
- Watchers **never crash the flow**: unreachable API ⇒ chain skipped, note
  stored, manual CSV confirmations always remain the fallback.

## The payments module API (reuse for product #4 …)

```python
from payments import create_order, check_paid, mark_paid, sync_static, load_config

cfg = load_config()                       # reads config.yaml
order = create_order("my-new-tool", 19)   # → order id, memo, exact amount, address
order = check_paid(order["order_id"])     # CSV (v0) + watchers (v1)
mark_paid(order["order_id"], txid="...")  # manual override, always works
sync_static()                             # refreshes site/data/*.json + QR SVGs
```

CLI equivalents: `python3 -m payments create|ingest|check|mark|sync|list|rotate|demo|doctor`.
Run `python3 -m payments doctor` to probe every chain API before launch.

## Delivery — how buyers get files (free)

1. Run `bash scripts/build_releases.sh` → reproducible zips land in
   `releases/` (gitignored), names verified against `config.yaml`.
2. Create the **releases repo** (e.g. `cash-register-releases`), upload each
   zip as a GitHub Release asset with the exact same file name.
3. Put the repo name into `config.yaml → delivery.releases_base`.
4. A **paid** order JSON gets `"download": {"url": <release URL>, "token": …}`;
   `download.html` shows the link only to orders marked paid.
5. **One-time-ness (v0, honest version):** each order gets a random token and
   `payments rotate --order ID` invalidates a leaked link on the next deploy.
   GitHub Release files themselves are not access-controlled — if you need
   hard one-time enforcement later, that's the first thing a paid-tier
   backend would add (see LAUNCH_CHECKLIST.md).
6. **Manual delivery (also v0):** from the buyer's email report you can just
   reply with the release link — the storefront link is a convenience,
   not a dependency.

## How to add tool #4

1. Build it (aim: one file or one folder, stdlib-only).
2. Add a block under `tools:` in `config.yaml` (name, blurb, price, chains,
   `release_file`, landing/checkout paths).
3. Copy `site/tools/<any-tool>/checkout.html` into
   `site/tools/<slug>/checkout.html` (slug = config key); write its landing page.
4. `python3 -m payments sync` → catalog + pages pick it up automatically.
5. Add its zip step to `scripts/build_releases.sh`, run it, upload to the
   releases repo with the name from `release_file`.
   Nothing else changes — checkout, status, and delivery are generic.

## Pricing (suggested, validated shape for micro-tools)

| Item | Price | Why |
|---|---|---|
| Crypto Invoice Generator | **Free** | Free browser app + free offline ZIP; public-domain source. Paid workflow is Crypto Invoice Desk on Agensi ($12) |
| Cron Ping Monitor | **$9** | Impulse-buy tier; status page is instantly understandable |
| Telegram Broadcast Bot | **$15** | Mid-tier; direct revenue value for list owners |
| Paid tools bundle (2 tools + free invoice kit) | **$19** | Cheaper than the two paid tools separately ($24); lifetime updates |
| Citation Monitor — Weekly Digest | **$19 / month** | Recurring weekly AI-visibility tracking |
| Citation Monitor — Agency (3 brands) | **$39 / month** | Weekly per-brand digests for a roster |
| MCP Private Report — Config-Aware | **$19** | Private MCP run with captured errors and ranked fixes |
| AI Visibility Audit — One Brand (36 questions) | **$29** | One-off audit emailed in 24 hours; 3 brands for **$69** |
| White-Label AI Visibility Audit — One Brand | **$29** | Agency-branded client-ready report in 24 hours |
| White-Label AI Visibility Audit — 3 Brands | **$69** | Three agency-branded audits ($23 / brand), 24 hours |

Raise prices, never lower: micro-tools sell on time saved, not cents.

## Local development

```bash
python3 tests/smoke_test.py          # 140+ checks, offline, uses temp dirs (also run by scripts/sync_ghpages.sh before deploy)
cd site && python3 -m http.server    # the storefront demo
python3 -m payments demo             # regenerate demo fixtures
python3 -m payments doctor           # probe chain APIs (ETH needs ETHERSCAN_API_KEY)
bash scripts/build_releases.sh       # build the 3 release zips
```

Only dependency: `requests` (`pip install -r requirements.txt`) — optional;
stdlib `urllib` is used automatically if it's absent.

## Honest limitations (read before launch)

- Addresses in `config.yaml` are live receiving addresses — verify they are
  yours before publishing changes, and never commit placeholders
  (see LAUNCH_CHECKLIST.md).
- Confirmation latency: v0 is manual; expect minutes-to-hours, not seconds.
- The static site is public by design; order JSONs contain no personal data —
  order ids are unguessable (`CR-` + 8 chars from a 32-symbol alphabet).
- True one-time download enforcement and auto-fulfilment without a push are
  backend features (v2); v0 relies on tokens + rotation + manual process.
- ETH/SOL/BTC amounts at checkout use the catalog's FX snapshot; rates drift,
  so the founder verifies received value (per-order noise + memo disambiguate).
