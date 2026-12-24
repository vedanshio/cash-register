/* CiteSignal storefront JS — vanilla, no build step.
 * Serves: home tool grid, per-tool checkout, order status, download gating.
 * All data comes from statically generated JSON (payments CLI -> site/data/).
 */
(function () {
  "use strict";

  /* ---- base path (works at site root and under GitHub Pages /<repo>/) ---- */
  var BASE = (function () {
    var s = document.currentScript ? document.currentScript.src : "";
    var m = s.match(/^(.*\/)js\/store\.js/);
    return m ? m[1] : "/";
  })();

  function abs(p) {
    if (!p) return p;
    return p.indexOf("/") === 0 ? BASE + p.slice(1) : p;
  }

  function $(sel, el) { return (el || document).querySelector(sel); }
  function $$(sel, el) { return Array.prototype.slice.call((el || document).querySelectorAll(sel)); }

  function fetchJSON(path) {
    return fetch(abs(path)).then(function (r) {
      if (!r.ok) { var e = new Error("HTTP " + r.status); e.status = r.status; throw e; }
      return r.json();
    });
  }

  var catalogPromise = null;
  function catalog() {
    if (!catalogPromise) { catalogPromise = fetchJSON("/data/catalog.json").catch(function () { return null; }); }
    return catalogPromise;
  }

  /* Stablecoin payment config is site-only and deliberately NOT part of the
   * payments module: BTC/ETH/SOL stay the only automated watcher rails.
   * These payments are confirmed manually and swapped immediately. */
  var stablecoinsPromise = null;
  function stablecoins() {
    if (!stablecoinsPromise) {
      stablecoinsPromise = fetchJSON("/data/stablecoins.json").catch(function () { return null; });
    }
    return stablecoinsPromise;
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function money(n) { return "$" + Number(n).toFixed(2); }

  /* Email-delivered tools: one source of truth for the brief and turnaround,
   * so checkout, order status, and download pages match the product page. */
  function emailBriefItems(tool) {
    if (tool.id === "mcp-private-report") return [
      "the package name and pinned version",
      "required env names and non-secret test values",
      "the inbox that should receive the report"
    ];
    if (tool.id === "agency-audit-white-label") return [
      "the brand URL",
      "one line on what the client sells",
      "the client's 3 main buyer use cases",
      "3–5 competitor names",
      "your logo file",
      "the cover name",
      "the delivery inbox"
    ];
    if (tool.id === "agency-audit-white-label-3") return [
      "the 3 brand URLs",
      "one line on what each client sells",
      "each client's 3 main buyer use cases",
      "3–5 competitor names for each brand",
      "your logo file",
      "the cover names",
      "the delivery inbox"
    ];
    if (tool.billing === "monthly") return [
      "the product or brand URL to track",
      "one line on what you sell",
      "3–5 competitor names",
      "the inbox that should receive the digest"
    ];
    return [
      "the brand URL",
      "one line on what you sell",
      "your 3 main buyer use cases",
      "3–5 competitor names",
      "the inbox that should receive the report"
    ];
  }

  function emailBriefPhrase(tool) {
    var items = emailBriefItems(tool);
    return items.slice(0, -1).join(", ") + " and " + items[items.length - 1];
  }

  function emailPromise(tool) {
    if (tool.billing === "monthly") return "First digest within 7 days, then every Monday.";
    var note = String(tool.delivery_note || "").trim();
    if (note) {
      var i = note.indexOf(". ");
      return i > 0 ? note.slice(0, i + 1) : note;
    }
    if (tool.id === "mcp-private-report") return "Delivered by email within 2 business days.";
    return "Your one-time audit is delivered within 24 hours.";
  }

  function emailStepLabel(tool) {
    if (tool.billing === "monthly") return "First digest queued (email within 7 days)";
    if (tool.id === "mcp-private-report") return "Report queued (email within 2 business days)";
    if (tool.id === "agency-audit-white-label") return "Report queued (email within 24 hours)";
    if (tool.id === "agency-audit-white-label-3") return "Reports queued (email within 24 hours)";
    return "Audit queued (email within 24 hours)";
  }

  /* ------------------------------------------------------------------ */
  /* demo-mode banner: addresses still placeholders                      */
  /* ------------------------------------------------------------------ */
  function demoBanner() {
    var host = $("[data-demo-banner]");
    if (!host) return;
    catalog().then(function (cat) {
      if (!cat) return;
      var placeholder = Object.keys(cat.chains || {}).some(function (k) {
        return String(cat.chains[k].address || "").toUpperCase().indexOf("PLACEHOLDER") !== -1;
      });
      if (placeholder) {
        host.innerHTML = "<strong>Demo mode.</strong> Wallet addresses in this store are placeholders. " +
          "Replace them in <code>config.yaml</code> (see LAUNCH_CHECKLIST.md) before selling.";
      } else {
        host.innerHTML = "<strong>Live store.</strong> You pay the wallet shown at checkout — " +
          "always the exact amount, and your order id is your receipt.";
      }
    });
  }

  /* ------------------------------------------------------------------ */
  /* home: render the tool grid from the catalog                          */
  /* ------------------------------------------------------------------ */
  /* card copy: outcome-led headline + <=3 scannable bullets per tool */
  var CARD_COPY = {
    "crypto-invoice-generator": {
      headline: "Look professional when crypto clients pay you",
      bullets: ["Free forever — no signup, no payment",
                "Printable invoice + QR any wallet can scan",
                "BTC / ETH (Base) / SOL — 100% client-side"]
    },
    "cron-ping-monitor": {
      headline: "Know a cron job died before your users do",
      bullets: ["One-line ping, email alert on a miss",
                "Static status page on $0 hosting",
                "SQLite history — zero infrastructure"]
    },
    "telegram-broadcaster": {
      headline: "Reach your Telegram list without a SaaS bill",
      bullets: ["Broadcast + schedule with the raw Bot API",
                "One file, no framework to install",
                "Batched sends that respect rate limits"]
    },
    "citation-monitor-weekly-digest": {
      headline: "Know where AI engines cite you — every Monday",
      bullets: ["36 real buyer questions, 2 engines weekly",
                "You vs competitors, with quoted answers",
                "3 ranked changes that flip the gap"]
    },
    "citation-monitor-agency": {
      headline: "AI-visibility reports for your whole client roster",
      bullets: ["3 brands tracked in parallel",
                "One Monday report, per-brand sections",
                "Client-ready tables you can forward"]
    },
    "citation-audit-once": {
      headline: "Find out what AI says about you — in 24 hours",
      bullets: ["36 buyer questions × Groq + Gemini",
                "Visibility score, competitor table, quoted answers",
                "Ranked 30-day fix plan — $29, delivered in 24h"]
    },
    "mcp-private-report": {
      headline: "Your MCP server, tested with your real config",
      bullets: ["Install → handshake → list → one call",
                "Exact error, stderr tail, tool inventory",
                "3 ranked fixes + one re-run, 2 days"]
    },
    "agency-audit-white-label": {
      headline: "Sell AI visibility audits under your own brand",
      bullets: ["36 buyer questions vs 3–5 competitors",
                "Your logo, client-ready report in 24h",
                "$29 per brand — we never contact your client"]
    },
    "agency-audit-white-label-3": {
      headline: "Three client audits, one fixed price",
      bullets: ["$23 per brand — your logo on every report",
                "Same 36-question method, 24h turnaround",
                "$69 for three, delivered by email"]
    }
  };

  function renderHome() {
    var grid = $("[data-tools-grid]");
    if (!grid) return;
    catalog().then(function (cat) {
      if (!cat || !cat.tools) { grid.innerHTML = "<p class='muted'>Catalog unavailable (open via a web server, e.g. <code>python3 -m http.server</code>).</p>"; return; }
      grid.innerHTML = Object.keys(cat.tools).map(function (id) {
        var t = cat.tools[id];
        var copy = CARD_COPY[id] || { headline: t.blurb, bullets: [] };
        var isSub = t.billing === "monthly";
        var bullets = copy.bullets.slice(0, 3).map(function (b) {
          return "<li>" + esc(b) + "</li>";
        }).join("");
        var priceRow = t.free
          ? "<div class='price'><span class='price--big'>Free</span> <small>no signup, no payment</small></div>"
          : "<div class='price'><span class='price--big'>" + money(t.price_usd) + "</span>" +
            " <small>" + (isSub ? "/month, crypto" : "one-off, crypto") + "</small></div>";
        var actions = t.free
          ? "<a class='btn' href='" + esc(abs(t.landing)) + "'>Use free tool</a>"
          : "<a class='btn' href='" + esc(abs(t.checkout)) + "'>Buy with crypto</a>" +
            "<a class='btn ghost small' href='" + esc(abs(t.landing)) + "'>Details</a>";
        return "<div class='card tool-card' data-tool-card='" + esc(id) + "'>" +
          "<h3>" + esc(copy.headline) + "</h3>" +
          "<p class='tool-card--what'>" + esc(t.name) + "</p>" +
          (bullets ? "<ul class='tool-card--bullets'>" + bullets + "</ul>" : "<p>" + esc(t.blurb) + "</p>") +
          priceRow +
          "<div class='row'>" + actions + "</div>" +
          "</div>";
      }).join("");
      var b = $("[data-bundle]");
      if (b && cat.bundle) {
        b.textContent = money(cat.bundle.price_usd);
        var bundleNote = $("[data-bundle-note]");
        if (bundleNote) bundleNote.textContent = cat.bundle.note || "";
      }
    });
  }

  /* ------------------------------------------------------------------ */
  /* landing pages: inject price by tool id                              */
  /* ------------------------------------------------------------------ */
  function pageToolId() {
    var m = location.pathname.match(/tools\/([^/]+)\//);
    return m ? m[1] : null;
  }

  function injectPrices() {
    var ids = $$("[data-price-for]");
    if (!ids.length) return;
    catalog().then(function (cat) {
      if (!cat) return;
      ids.forEach(function (el) {
        var t = (cat.tools || {})[el.getAttribute("data-price-for")];
        if (t) el.textContent = money(t.price_usd);
      });
      var bundle = $("[data-bundle]");
      if (bundle && cat.bundle) bundle.textContent = money(cat.bundle.price_usd);
    });
  }

  /* ------------------------------------------------------------------ */
  /* client-side order id (unambiguous alphabet, mirrors payments/ids.py) */
  /* ------------------------------------------------------------------ */
  var ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  function newOrderId() {
    var buf = new Uint32Array(8);
    (window.crypto || window.msCrypto).getRandomValues(buf);
    var out = "CR-";
    for (var i = 0; i < 8; i++) out += ALPHABET[buf[i] % ALPHABET.length];
    return out;
  }

  /* Keep the checkout id stable across reloads. A buyer who reloads must not
   * lose the memo/QR they already sent; a fresh id is only generated after a
   * report is sent or the buyer explicitly asks for a new id. */
  function pendingKey(tool) { return "cr.pending." + tool.id; }
  function readPendingId(tool) {
    try {
      var v = localStorage.getItem(pendingKey(tool));
      return /^CR-[A-Z2-9]{8}$/.test(v || "") ? v : null;
    } catch (e) { return null; }
  }
  function writePendingId(tool, id) {
    try { localStorage.setItem(pendingKey(tool), id); } catch (e) {}
  }
  function clearPendingId(tool) {
    try { localStorage.removeItem(pendingKey(tool)); } catch (e) {}
  }

  /* ---- payment URI builders (mirror payments/uris.py) ----------------
   * Asset policy: native ETH on Ethereum mainnet or Base (EIP-681 value),
   * native SOL, native BTC only.
   * ------------------------------------------------------------------ */
  function isEthChain(chain) { return chain === "eth" || chain === "eth_base"; }

  function paymentUri(chain, ch, amount, rawUnits, memo) {
    if (isEthChain(chain)) {
      // rawUnits = exact wei; always a clean 0.00001 ETH step => float64-exact
      return "ethereum:" + ch.address + "@" + ch.chain_id + "?value=" + rawUnits;
    }
    if (chain === "btc") {
      return "bitcoin:" + ch.address + "?amount=" + amount.toFixed(8) +
        "&label=" + encodeURIComponent(memo) + "&message=" + encodeURIComponent(memo);
    }
    if (chain === "sol") {
      return "solana:" + ch.address + "?amount=" + amount + "&memo=" + encodeURIComponent(memo);
    }
    return ch.address;
  }

  function makeQR(text, host) {
    if (!host) return;
    host.innerHTML = "";
    if (!text) return;
    var qr = qrcode(0, "M");
    qr.addData(text);
    qr.make();
    host.innerHTML = qr.createSvgTag({ cellSize: 4, margin: 2, scalable: true });
    var svg = host.querySelector("svg");
    if (svg) { svg.style.width = "180px"; svg.style.height = "180px"; }
  }

  function copyText(text, btn) {
    function done() {
      if (!btn) return;
      var old = btn.textContent;
      btn.textContent = "Copied!";
      setTimeout(function () { btn.textContent = old; }, 1200);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, done);
    } else {
      var ta = document.createElement("textarea");
      ta.value = text; document.body.appendChild(ta); ta.select();
      try { document.execCommand("copy"); } catch (e) {}
      document.body.removeChild(ta); done();
    }
  }

  /* ---- payment instructions (rendered for every option) -------------- */
  var SUPPORT_EMAIL = "vedansh.desk@gmail.com";

  function payHelpHTML(contactEmail) {
    var email = contactEmail || SUPPORT_EMAIL;
    return "<p class='payhelp'>Not sure about a step? Email <a href='mailto:" + esc(email) + "'>" +
      esc(email) + "</a> with your order id and what you're seeing — a real person will walk you through it.</p>";
  }

  function networkDisplay(chain, ch) {
    ch = ch || {};
    if (chain === "eth") return "Ethereum mainnet (chain ID " + (ch.chain_id || 1) + ")";
    if (chain === "eth_base") return "Base (chain ID " + (ch.chain_id || 8453) + ")";
    if (chain === "sol") return "Solana mainnet";
    if (chain === "btc") return "Bitcoin (on-chain)";
    return ch.chain_name || ch.label || chain;
  }

  function networkRule(chain) {
    if (chain === "eth") {
      return "Send on Ethereum mainnet. The same 0x address also exists on Base, but this order only counts if your ETH arrives on Ethereum.";
    }
    if (chain === "eth_base") {
      return "Send on Base. The same 0x address also exists on Ethereum mainnet, but this order only counts if your ETH arrives on Base.";
    }
    if (chain === "sol") return "Send on Solana only.";
    if (chain === "btc") return "Send Bitcoin on-chain only — not Lightning, and not an internal exchange transfer.";
    return "";
  }

  function nativeStepsHTML(chain, ch, opts) {
    opts = opts || {};
    var amt = "<code>" + esc(opts.amountText || "the exact amount shown above") + "</code>";
    var oid = "<code>" + esc(opts.orderId || "your order id") + "</code>";
    var addr = "<code>" + esc((ch || {}).address || "the address shown above") + "</code>";
    var heading, lead, steps;
    if (chain === "eth") {
      heading = "ETH on Ethereum mainnet";
      lead = "New to crypto? You only need the app where your ETH already is. These five steps cover the rest.";
      steps = [
        "Open the app where your ETH is stored — a wallet such as <strong>MetaMask, Trust Wallet, Coinbase Wallet, Rabby</strong>, or a hardware wallet like <strong>Ledger or Trezor</strong>. Using an exchange (Coinbase, Binance, Kraken…)? Choose <strong>Withdraw / Send</strong>, pick <strong>ETH on Ethereum</strong>, and paste the address below.",
        "Choose the <strong>Ethereum mainnet</strong> network (chain ID 1 — the network's number; some wallets just call it “Ethereum”). Don't use Base or another network, even if your wallet shows the same 0x address there.",
        "Send <strong>exactly " + amt + "</strong> to " + addr + ". Tap <strong>copy</strong> or scan the QR with your phone wallet — it fills in the network, address and exact amount. Keep a little extra ETH for the network fee; the fee is paid on top, not taken from the amount.",
        "If your wallet shows a <strong>memo / note</strong> field, paste your order id " + oid + ". No memo field? That's fine — the exact amount is enough. Please don't round the amount: the extra decimal digits are what identify your order.",
        "After sending, open your wallet's activity and copy the <strong>transaction ID</strong> (txid — your payment receipt). Then click <strong>Email payment details</strong> in the “Already paid?” panel below, paste it and send. We confirm automatically and by hand, usually within minutes."
      ];
    } else if (chain === "eth_base") {
      heading = "ETH on Base";
      lead = "Base is a low-fee Ethereum network. You only need the app where your ETH already is — these five steps cover the rest.";
      steps = [
        "Open the app where your ETH is stored — a wallet such as <strong>MetaMask, Trust Wallet, Coinbase Wallet, Rabby</strong>, or a hardware wallet like <strong>Ledger or Trezor</strong>. Using an exchange? Choose <strong>Withdraw / Send</strong>, pick <strong>ETH on Base</strong> (sometimes called just “Base”), and paste the address below. If your exchange doesn't list Base, email us first.",
        "Choose the <strong>Base</strong> network (chain ID 8453 — Base's network number). Don't use Ethereum mainnet or another network, even though the same 0x address can appear there.",
        "Send <strong>exactly " + amt + "</strong> to " + addr + ". Tap <strong>copy</strong> or scan the QR with your phone wallet — it fills in the network, address and exact amount. Keep a little ETH for the fee; Base fees are usually a few cents.",
        "If your wallet shows a <strong>memo / note</strong> field, paste your order id " + oid + ". No memo field? That's fine — the exact amount is enough. Please don't round the amount: the extra decimal digits identify your order.",
        "After sending, open your wallet's activity and copy the <strong>transaction ID</strong> (txid). Then click <strong>Email payment details</strong> in the “Already paid?” panel below, paste it and send. We confirm automatically and by hand, usually within minutes."
      ];
    } else if (chain === "sol") {
      heading = "SOL on Solana";
      lead = "New to crypto? You only need the app where your SOL already is. These five steps cover the rest.";
      steps = [
        "Open the app where your SOL is stored — a wallet such as <strong>Phantom, Solflare, Backpack, Trust Wallet</strong>, or a hardware wallet. Using an exchange (Coinbase, Binance, Kraken…)? Choose <strong>Withdraw / Send</strong>, pick <strong>SOL on Solana</strong>, and paste the address below.",
        "Send <strong>exactly " + amt + "</strong> to " + addr + ". Tap <strong>copy</strong> or scan the QR with your phone wallet (Phantom and Solflare both scan) — it fills in the address, amount and your order id. Keep a little SOL for the network fee; it's usually a fraction of a cent.",
        "If your wallet shows a <strong>memo / note</strong> field, paste your order id " + oid + ". If it doesn't, the exact amount is enough. Please don't round the amount — the exact number identifies your order.",
        "After sending, copy the <strong>transaction signature</strong> (txid) from your wallet's activity — it's your payment receipt.",
        "Click <strong>Email payment details</strong> in the “Already paid?” panel below, paste it and send. We confirm automatically and by hand, usually within minutes."
      ];
    } else if (chain === "btc") {
      heading = "BTC on Bitcoin";
      lead = "New to crypto? You only need the app where your BTC already is. These five steps cover the rest.";
      steps = [
        "Open the app where your BTC is stored — a wallet such as <strong>Trust Wallet, BlueWallet, Coinbase Wallet, Electrum, Sparrow</strong>, Bitcoin Core, or a hardware wallet like <strong>Ledger or Trezor</strong>. Using an exchange? Choose <strong>Withdraw / Send</strong>, pick <strong>Bitcoin (on-chain)</strong>, and paste the address below. Use on-chain Bitcoin only — not Lightning, and not an exchange internal transfer.",
        "Send <strong>exactly " + amt + "</strong> to " + addr + ". Tap <strong>copy</strong> or scan the QR — it fills in the address and exact amount. Keep a little extra BTC for the network fee; Bitcoin fees move with network traffic.",
        "If your wallet has a <strong>note</strong> field, add your order id " + oid + ". Keep all 8 decimal places — don't round the amount, because the exact number identifies your order.",
        "After sending, copy the <strong>transaction ID</strong> (txid) from your wallet — it's your payment receipt.",
        "Click <strong>Email payment details</strong> in the “Already paid?” panel below, paste it and send. Bitcoin confirmations can take a few minutes to an hour depending on traffic; we check automatically and by hand after that."
      ];
    } else {
      heading = "your selected network";
      lead = "These five steps match the network you selected above.";
      steps = [
        "Open the app where your crypto is stored — a wallet such as <strong>MetaMask, Trust Wallet, Coinbase Wallet, Phantom or Solflare</strong>, or a hardware wallet. Using an exchange? Choose <strong>Withdraw / Send</strong> and pick the network shown above.",
        "Make sure the wallet is on <strong>" + esc(networkDisplay(chain, ch)) + "</strong>.",
        "Send <strong>exactly " + amt + "</strong> to " + addr + " — tap copy or scan the QR.",
        "Add your order id " + oid + " as a memo / note if your wallet offers one. Don't round the amount.",
        "Copy the <strong>transaction ID</strong> (txid) from your wallet, then click <strong>Email payment details</strong> below and send it to us."
      ];
    }
    return "<div class='instructions'><h4>How to pay with " + esc(heading) + " — step by step</h4>" +
      "<p class='paylead'>" + lead + "</p>" +
      "<ol class='paysteps'>" + steps.map(function (s) { return "<li>" + s + "</li>"; }).join("") +
      "</ol>" + payHelpHTML(opts.contactEmail) + "</div>";
  }

  function stableWalletHint(c) {
    var net = String(c.network || "");
    if (net === "Ethereum") return "MetaMask, Trust Wallet, Coinbase Wallet, Rabby, or an EVM hardware wallet";
    if (net === "Solana") return "Phantom, Solflare, Backpack, Trust Wallet, or another Solana wallet";
    if (net === "Arc") return "MetaMask, Trust Wallet, Coinbase Wallet, Rabby, or the wallet recommended by Arc";
    if (net === "Robinhood Chain") return "MetaMask, Trust Wallet, Coinbase Wallet, Rabby, or the wallet recommended by Robinhood Chain";
    return "MetaMask, Trust Wallet, Coinbase Wallet, Phantom, Solflare, or a wallet that supports " + (net || "the network");
  }

  function stableStepsHTML(c, tool, oid, amount, contactEmail) {
    var sym = esc(c.symbol || "stablecoin");
    var net = esc(c.network || c.label || "");
    var addr = "<code>" + esc(c.address || "") + "</code>";
    var steps = [
      "Open the app where your " + sym + " is stored. Popular choices: " + esc(stableWalletHint(c)) + ". If your wallet doesn't list <strong>" + net + "</strong> yet, add it from the network's official instructions — or email us and we'll help. Using an exchange (Coinbase, Binance, Kraken…)? Choose <strong>Withdraw / Send</strong>, pick the network shown above and paste the address. If your exchange doesn't list this network, email us first.",
      "Choose the network <strong>" + net + "</strong> and the token <strong>" + sym + "</strong> in your wallet. The long code shown above under <strong>Official token ID</strong> is the token's official ID — it's how you know you're sending the real " + sym + ", not a look-alike coin. If your wallet shows a token ID, compare it before you confirm.",
      "Send <strong>exactly <code>" + esc(amount) + "</code></strong> to " + addr + ". Tap <strong>copy</strong> or scan the QR — it fills in the receiving address; then pick " + sym + " on " + net + " in your wallet. Keep a little of the network's fee coin if your wallet asks for one; the fee is extra, not taken from the amount.",
      "Send only " + sym + " on " + net + " — a different network or token can be hard to recover. If your wallet has a <strong>memo / note</strong> field, paste your order id <code>" + esc(oid) + "</code>; if it doesn't, the exact amount plus the transaction ID is enough. Please don't round the amount.",
      "After sending, copy the <strong>transaction ID</strong> (txid / hash) from your wallet, click <strong>Email stablecoin payment details</strong> — the email opens with your order id, network, token and amount already filled in — paste the ID and send. We confirm stablecoin payments by hand (usually within a few hours), unlock your order, and swap the stablecoins to BTC / ETH / SOL right away."
    ];
    return "<div class='instructions'><h4>How to pay with " + sym + " on " + esc(c.network || "") + " — step by step</h4>" +
      "<p class='paylead'>A stablecoin is a digital dollar — 1 " + sym + " is about $1. These five steps match the option you picked above.</p>" +
      "<ol class='paysteps'>" + steps.map(function (s) { return "<li>" + s + "</li>"; }).join("") +
      "</ol>" + payHelpHTML(contactEmail) + "</div>";
  }

  /* ------------------------------------------------------------------ */
  /* checkout page                                                       */
  /* ------------------------------------------------------------------ */
  function renderCheckout() {
    var root = $("[data-checkout]");
    if (!root) return;
    var params = new URLSearchParams(location.search);
    var item = params.get("item") || pageToolId();
    var urlOrder = params.get("order");

    catalog().then(function (cat) {
      if (!cat) { root.innerHTML = "<p class='muted'>Catalog unavailable — serve this site over HTTP.</p>"; return; }
      var tool = null;
      if (item === "bundle" && cat.bundle) {
        tool = {
          id: "bundle",
          name: "Lifetime bundle — all tools",
          price_usd: cat.bundle.price_usd,
          chains: Object.keys(cat.chains)
        };
      } else {
        tool = (cat.tools || {})[item];
        if (tool) tool.id = item;
      }
      if (!tool) { root.innerHTML = "<p class='muted'>Unknown item.</p>"; return; }
      if (tool.free) {
        var freeUrl = abs(tool.landing || "/");
        root.innerHTML = "<div class='card' style='max-width:640px'><h3>This tool is free</h3>" +
          "<p>No payment or checkout is needed. Open the free app and start invoicing.</p>" +
          "<a class='btn' href='" + esc(freeUrl) + "'>Open the free tool →</a></div>";
        return;
      }
      $$("[data-tool-name]").forEach(function (el) { el.textContent = tool.name; });

      if (urlOrder) { renderCheckoutWithOrder(cat, tool, urlOrder); }
      else { renderSelfServe(cat, tool); }
    });
  }

  function chainRow(chain) {
    return "<div class='kv'><span class='label'>Network</span><span>" + esc(chain) + "</span></div>";
  }

  function renderCheckoutWithOrder(cat, tool, orderId) {
    var root = $("[data-checkout]");
    fetchJSON("/data/orders/" + encodeURIComponent(orderId) + ".json").then(function (o) {
      var ch = cat.chains[o.chain] || {};
      var netText = networkDisplay(o.chain, {
        chain_id: ch.chain_id, chain_name: o.chain_name, label: ch.label
      });
      var stepCh = { address: o.address, chain_id: ch.chain_id };
      var badge = "<span class='badge " + esc(o.status) + "'>" + esc(o.status.replace("_", " ")) + "</span>";
      o.chain_text = netText;
      root.innerHTML =
        "<h3 class='mt0'>Order " + esc(o.order_id) + " " + badge + "</h3>" +
        "<p class='muted'>" + esc(o.tool.name) + " — " + money(o.price_usd) + "</p>" +
        (o.status === "paid" && o.tool.delivery === "email"
          ? "<div class='panel'><h3>You're in. " +
            (o.tool.billing === "monthly" ? "Your digest starts now." :
             o.tool.id === "mcp-private-report" ? "Your report is queued." : "Your audit is queued.") + "</h3>" +
            "<p>Email <a href='mailto:" + esc((cat.store || {}).contact_email || "vedansh.desk@gmail.com") + "'>" +
            esc((cat.store || {}).contact_email || "vedansh.desk@gmail.com") + "</a> with your order id and:</p>" +
            "<ul>" + emailBriefItems(o.tool).map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ul>" +
            "<p class='hint'>" + esc(emailPromise(o.tool)) +
            " Order " + esc(o.order_id) + " is your receipt.</p></div>"
          : o.status === "paid" && o.download
          ? "<div class='panel'><h3>You're in. Download:</h3>" +
            "<a class='btn' id='dl' href='" + esc(abs(o.download.url)) + "'>Download " + esc(o.tool.name) + "</a>" +
            "<p class='hint'>Direct download from our release page. Keep this order id as your receipt.</p></div>"
          : "<div class='paybox'><div>" +
            "<div class='kv'><span class='label'>Send exactly</span><code id='amt'>" + esc(o.amount) + " " + esc(o.currency) + "</code>" +
            "<button class='btn ghost small copy-btn' data-copy='amt'>copy</button></div>" +
            "<div class='kv'><span class='label'>To</span><code id='addr'>" + esc(o.address) + "</code>" +
            "<button class='btn ghost small copy-btn' data-copy='addr'>copy</button></div>" +
            "<div class='kv'><span class='label'>Memo / note</span><code id='memo'>" + esc(o.memo) + "</code>" +
            "<button class='btn ghost small copy-btn' data-copy='memo'>copy</button></div>" +
            "<div class='kv'><span class='label'>Network</span><span>" + esc(netText) + "</span></div>" +
            (tool.delivery_note
              ? "<div class='kv'><span class='label'>Delivery</span>" + esc(tool.delivery_note) + "</div>"
              : "") +
            "<p class='hint'>Use the app where your crypto is stored — the exact amount (and the memo, if your wallet has one) is how we match your payment to this order.</p>" +
            "</div><div class='qrbox'><div class='qr' id='qrhost'></div>" +
            "<p class='hint'>On a phone, scan this with your wallet. On a computer, use the copy buttons.</p></div></div>" +
            nativeStepsHTML(o.chain, stepCh, {
              amountText: o.amount + " " + o.currency,
              orderId: o.order_id,
              contactEmail: (cat.store || {}).contact_email
            }) +
            "<div id='stablehost'></div>" +
            ivePaidBox(o)) +
        "<p><a href='" + esc(abs(o.status_url)) + "'>Check order status →</a></p>";
      if (o.payment_uri && o.status !== "paid") makeQR(o.payment_uri, $("#qrhost"));
      wireCopyButtons();
      wireIvePaid(o);
      if (o.status !== "paid") {
        stablecoins().then(function (sc) {
          var host = $("#stablehost");
          if (!host || !sc || !sc.coins || !sc.coins.length) return;
          var email = (cat.store || {}).contact_email || "vedansh.desk@gmail.com";
          var stableTool = { id: tool.id, name: o.tool.name, price_usd: o.price_usd, billing: o.tool.billing };
          host.innerHTML = stablecoinFallbackHTML(sc, stableTool, email);
          wireStablecoinFallback(sc, stableTool, function () { return o.order_id; }, email);
        });
      }
    }).catch(function (e) {
      root.innerHTML = "<p>Order <code>" + esc(orderId) + "</code> not found (" + e.message + ").</p>" +
        "<p class='hint'>If you just paid, the founder may not have ingested it yet. " +
        "Try again in a few minutes or use the self-serve checkout below.</p>" +
        "<p><a class='btn ghost' href='checkout.html'>Self-serve checkout</a></p>";
    });
  }

  function stablecoinFallbackHTML(data, tool, contactEmail) {
    var coins = data.coins || [];
    return "<section class='panel stablesection' id='stablefallback' aria-labelledby='stableheading'>" +
      "<p class='eyebrow' style='margin:0 0 8px'>Another way to pay</p>" +
      "<h3 id='stableheading'>Prefer a digital dollar? Pay with USDC, USDT or USDG</h3>" +
      "<p class='hint'>A stablecoin is a digital dollar — 1 USDC, USDT or USDG is about $1. If you don't hold BTC, ETH or SOL, " +
      "pick your stablecoin and network below, send exactly the USD amount, and email us the transaction ID. " +
      "We confirm these payments by hand, usually within a few hours, and swap them to BTC / ETH / SOL right away.</p>" +
      "<div class='picks-label'>Choose your stablecoin and network:</div>" +
      "<div class='stablepick' id='stablepick' role='radiogroup' aria-label='Stablecoin and network'>" +
        coins.map(function (c, i) {
          return "<label><input type='radio' name='stablepick' value='" + i + "'" + (i === 0 ? " checked" : "") + ">" +
            esc(c.label) + "</label>";
        }).join("") +
      "</div>" +
      "<div class='paybox'><div>" +
        "<div class='kv'><span class='label'>Send exactly</span><code id='stableamt'></code>" +
          "<button class='btn ghost small copy-btn' data-copy='stableamt' type='button'>copy</button></div>" +
        "<div class='kv'><span class='label'>To</span><code id='stableaddr'></code>" +
          "<button class='btn ghost small copy-btn' data-copy='stableaddr' type='button'>copy</button></div>" +
        "<div class='kv'><span class='label'>Memo / note</span><code id='stablememo'></code>" +
          "<button class='btn ghost small copy-btn' data-copy='stablememo' type='button'>copy</button></div>" +
        "<div class='kv'><span class='label'>Network</span><span id='stablenet'></span></div>" +
        "<div class='kv'><span class='label' id='stablecontractlabel'>Official token ID</span><code id='stablecontract'></code>" +
          "<button class='btn ghost small copy-btn' data-copy='stablecontract' type='button'>copy</button></div>" +
        "<p class='hint' id='stablenote'></p>" +
        "<a class='btn' id='stablereport' href='mailto:" + esc(contactEmail) + "'>Email stablecoin payment details</a>" +
      "</div><div class='qrbox'><div class='qr' id='stableqr'></div>" +
      "<p class='hint'>Scan this with your wallet to fill in the receiving address. Then choose the matching network and token.</p></div></div>" +
      "<div id='stableinstructions'></div>" +
      "</section>";
  }

  function wireStablecoinFallback(data, tool, getOrderId, contactEmail) {
    var host = $("#stablefallback");
    var picks = host ? $$("input[name='stablepick']", host) : [];
    if (!host || !picks.length) return null;
    var coins = data.coins || [];
    function current() {
      var sel = host.querySelector("input[name='stablepick']:checked");
      return coins[Number(sel ? sel.value : 0) || 0] || coins[0];
    }
    function refresh() {
      var c = current();
      if (!c) return;
      var oid = getOrderId();
      var amount = Number(tool.price_usd).toFixed(2) + " " + c.symbol +
        (tool.billing === "monthly" ? " / month" : "");
      $("#stableamt").textContent = amount;
      $("#stableaddr").textContent = c.address;
      $("#stablememo").textContent = oid;
      $("#stablenet").textContent = c.label;
      $("#stablecontractlabel").textContent = c.contract_label || "Official token ID";
      $("#stablecontract").textContent = c.contract || "";
      $("#stablenote").textContent = c.note || "";
      $("#stableinstructions").innerHTML = stableStepsHTML(c, tool, oid, amount, contactEmail);
      makeQR(c.address, $("#stableqr"));
      var body = "STABLECOIN PAYMENT REPORT\n" +
        "tool: " + tool.name + "\n" +
        "order id: " + oid + "\n" +
        "chain: " + c.label + "\n" +
        "official token ID: " + (c.contract || "") + "\n" +
        "amount sent: " + amount + "\n" +
        "txid: (paste here)\n" +
        "memo used: " + oid + "\n";
      $("#stablereport").href = "mailto:" + contactEmail +
        "?subject=" + encodeURIComponent("Stablecoin payment — order " + oid) +
        "&body=" + encodeURIComponent(body);
    }
    picks.forEach(function (el) { el.addEventListener("change", refresh); });
    wireCopyButtons(host);
    refresh();
    return refresh;
  }

  function renderSelfServe(cat, tool) {
    var root = $("[data-checkout]");
    var chains = (tool.chains && tool.chains.length ? tool.chains : Object.keys(cat.chains));
    var orderId = readPendingId(tool) || newOrderId();
    writePendingId(tool, orderId);
    var fx = cat.fx || {};

    root.innerHTML =
      "<h3 class='mt0'>Checkout — <span data-tool-name>" + esc(tool.name) + "</span></h3>" +
      (function () { try { document.title = "Checkout — " + tool.name; } catch (e) {} return ""; })() +
      "<div class='payintro'><strong>Payment options:</strong> " +
        chains.map(function (c) {
          return "<span class='payopt'>" + esc((cat.chains[c] || {}).label || c) + "</span>";
        }).join("") +
        "<span class='payopt fallback'>USDC / USDT / USDG also accepted</span>" +
        "<span class='payintro-note'>Every option has plain-English, step-by-step instructions below. Prefer a digital dollar? <a href='#stablefallback'>Stablecoin payments (USDC, USDT or USDG) are accepted too</a> — all options are shown further down.</span></div>" +
      "<div class='chainpick' id='chainpick'>" + chains.map(function (c, i) {
        return "<label title='" + esc(networkDisplay(c, cat.chains[c])) + "'><input type='radio' name='chain' value='" + esc(c) + "'" + (i === 0 ? " checked" : "") + ">" +
          esc((cat.chains[c] || {}).label || c) + "</label>";
      }).join("") + "</div>" +
      "<p class='hint netrule' id='netrule'></p>" +
      "<div class='panel paypanel'><div class='paybox'><div>" +
      "<div class='kv'><span class='label'>Price</span><code id='usd'>" + money(tool.price_usd) +
        (tool.billing === "monthly" ? " / month" : "") + "</code></div>" +
      "<div class='kv'><span class='label'>Network</span><span id='netname'></span></div>" +
      (tool.delivery_note
        ? "<div class='kv'><span class='label'>Delivery</span>" + esc(tool.delivery_note) + "</div>"
        : "") +
      "<div class='kv'><span class='label'>Send exactly</span><code id='amt'></code>" +
      "<button class='btn ghost small copy-btn' data-copy='amt'>copy</button></div>" +
      "<div class='kv'><span class='label'>To</span><code id='addr'></code>" +
      "<button class='btn ghost small copy-btn' data-copy='addr'>copy</button></div>" +
      "<div class='kv'><span class='label'>Memo / note</span><code id='memo'></code>" +
      "<button class='btn ghost small copy-btn' data-copy='memo'>copy</button></div>" +
      "<p class='hint' id='fxhint'></p>" +
      "<p class='hint'>The memo is just your order id — paste it if your wallet has a note field. " +
      "If it doesn't, the exact amount is enough to match your payment. Payments are checked automatically and confirmed by hand.</p>" +
      (tool.delivery === "email"
        ? "<p class='hint'><strong>After payment:</strong> use the “Email payment details” button in the “Already paid?” panel below, or email " +
          "<a href='mailto:" + esc((cat.store || {}).contact_email || "vedansh.desk@gmail.com") + "'>" +
          esc((cat.store || {}).contact_email || "vedansh.desk@gmail.com") + "</a>, with your order id and " +
          esc(emailBriefPhrase(tool)) + ". " +
          esc(emailPromise(tool)) + "</p>"
        : "") +
      "</div><div class='qrbox'><div class='qr' id='qrhost'></div><p class='hint'>On a phone, scan this with your wallet. On a computer, use the copy buttons.</p></div></div>" +
      "<div id='paysteps'></div></div>" +
      "<div id='stablehost'></div>" +
      (tool.id === "citation-audit-once"
        ? "<div class='upsell'>🔁 <strong>Want this every week?</strong> The weekly Citation Monitor is $19/month — " +
          "same 36 questions, tracked week over week. " +
          "<a href='" + abs("/tools/citation-monitor-weekly-digest/") + "'>See the weekly plan →</a></div>"
        : ["cron-ping-monitor", "telegram-broadcaster"].indexOf(tool.id) >= 0
        ? "<div class='upsell'>💎 <strong>Get both paid tools for $19</strong> — one payment, lifetime updates. " +
          "<a href='" + abs("/checkout.html?item=bundle") + "'>See the bundle →</a></div>"
        : "") +
      "<p class='hint'>New to crypto? Read the <a href='" + abs("/crypto-guide.html") + "'>plain-English payment guide</a> (1 min) — it explains wallets, networks, fees and memos. " +
      "Refunds within 7 days — email vedansh.desk@gmail.com.</p>" +
      ivePaidBox(null) +
      "<p class='hint'>Order id: <code id='oid'>" + esc(orderId) + "</code> <button class='btn ghost small' id='reid'>new id</button> " +
      "— write it down, you'll use it on the <a href='" + abs("/status.html") + "'>status page</a>.</p>";

    var state = { chain: chains[0] };
    var refreshPaid = null;
    var refreshStable = null;
    function refresh() {
      var c = $("#chainpick input:checked") ? $("#chainpick input:checked").value : chains[0];
      state.chain = c;
      var ch = cat.chains[c] || {};
      var memo = orderId;
      var amtText, rawUnits, amountCrypto;
      if (isEthChain(c) && fx.usd_eth) {
        // integer math in clean 0.00001 ETH steps (10^13 wei) — float64-exact
        var steps = Math.round(Number(tool.price_usd) * fx.usd_eth * 1e5); // units of 0.00001 ETH
        amountCrypto = steps / 1e5;
        rawUnits = steps * 1e13; // exact wei (clean steps keep it float64-exact)
        amtText = amountCrypto.toFixed(5) + " ETH";
      } else if (c === "btc" && fx.usd_btc) {
        amountCrypto = tool.price_usd * fx.usd_btc;
        rawUnits = Math.round(amountCrypto * 1e8);
        amtText = amountCrypto.toFixed(8) + " BTC";
      } else if (c === "sol" && fx.usd_sol) {
        amountCrypto = tool.price_usd * fx.usd_sol;
        rawUnits = Math.round(amountCrypto * 1e9);
        amtText = amountCrypto.toFixed(9) + " SOL";
      } else {
        amountCrypto = null; rawUnits = null;
        amtText = "equivalent of " + money(tool.price_usd);
      }
      var netText = networkDisplay(c, ch);
      state.chainName = netText;
      $("#netname").textContent = netText;
      $("#netrule").textContent = networkRule(c);
      $("#amt").textContent = amtText;
      $("#addr").textContent = ch.address;
      $("#memo").textContent = memo;
      $("#paysteps").innerHTML = nativeStepsHTML(c, ch, {
        amountText: amtText,
        orderId: memo,
        contactEmail: (cat.store || {}).contact_email
      });
      $("#fxhint").textContent = (fx && fx.source)
        ? "Rate snapshot: 1 USD ≈ " +
          (c === "btc" ? fx.usd_btc.toFixed(8) + " BTC"
            : isEthChain(c) ? fx.usd_eth.toFixed(6) + " ETH"
            : fx.usd_sol.toFixed(9) + " SOL") +
          " (" + fx.source + ", " + (fx.updated_at || "") + "). Founder verifies the received value."
        : "";
      makeQR(paymentUri(c, ch, amountCrypto || 0, rawUnits || 0, memo), $("#qrhost"));
      state.amountText = amtText;
      if (refreshPaid) refreshPaid();
      if (refreshStable) refreshStable();
    }
    refresh();
    $("#chainpick").addEventListener("change", refresh);
    $("#reid").addEventListener("click", function () {
      orderId = newOrderId(); writePendingId(tool, orderId);
      $("#oid").textContent = orderId; refresh();
    });

    wireCopyButtons();
    stablecoins().then(function (sc) {
      var host = $("#stablehost");
      if (!host || !sc || !sc.coins || !sc.coins.length) return;
      var email = (cat.store || {}).contact_email || "vedansh.desk@gmail.com";
      host.innerHTML = stablecoinFallbackHTML(sc, tool, email);
      refreshStable = wireStablecoinFallback(sc, tool, function () { return orderId; }, email);
    });
    refreshPaid = wireIvePaid({
      order_id_text: function () { return orderId; },
      tool: tool, chain: state.chain,
      chain_text: function () { return state.chainName || state.chain; },
      amount_text: function () { return state.amountText; },
      self_serve: true,
      on_report: function () { clearPendingId(tool); }
    });
  }

  function ivePaidBox(order) {
    return "<div class='panel' id='ivepaid'><h3>Already paid? Tell the founder.</h3>" +
      "<div class='row'>" +
      "<label class='field' style='flex:1;min-width:220px'>Amount you sent" +
      "<input type='text' id='paidamt' placeholder='e.g. 0.01078 ETH'></label>" +
      "<label class='field' style='flex:1;min-width:220px'>Transaction ID (txid) — optional" +
      "<input type='text' id='paidtx' placeholder='0x… / signature…'></label>" +
      "</div>" +
      "<div class='row'>" +
      "<a class='btn' id='mailto'>Email payment details</a>" +
      "<button class='btn ghost' id='copyreport'>Copy report</button>" +
      "</div>" +
      "<p class='hint'>The button opens your email app with everything prefilled. Your transaction ID is in your wallet's activity — " +
      "it looks like a long code starting with 0x for ETH or a shorter signature for SOL. After you send the email, " +
      "we check it automatically and by hand, and your order unlocks on the " +
      "<a href='" + abs("/status.html") + "'>status page</a>. Allow a few minutes.</p></div>";
  }

  function reportText(o, amt, tx) {
    function val(v) { return typeof v === "function" ? v() : (v || ""); }
    var oid = val(o.order_id_text || o.order_id);
    return "ORDER REPORT\n" +
      "tool: " + o.tool.name + "\n" +
      "order id: " + oid + "\n" +
      "chain: " + val(o.chain_text || o.chain) + "\n" +
      "amount sent: " + (amt || (o.amount_text ? o.amount_text() : "")) + "\n" +
      "txid: " + (tx || "(not provided)") + "\n" +
      "memo used: " + oid + "\n";
  }

  function wireIvePaid(o) {
    var box = $("#ivepaid");
    if (!box) return null;
    var mailto = $("#mailto"), cp = $("#copyreport");
    var founderEmail = null;
    catalog().then(function (cat) {
      if (!cat) return;
      founderEmail = cat.store.contact_email;
      refreshLinks();
    });

    function currentId() {
      return typeof o.order_id_text === "function" ? o.order_id_text() : o.order_id;
    }
    function body() {
      var amt = $("#paidamt") ? $("#paidamt").value : "";
      var tx = $("#paidtx") ? $("#paidtx").value : "";
      return reportText(o, amt, tx);
    }
    function refreshLinks() {
      var b = body();
      if (mailto) mailto.href = "mailto:" + (founderEmail || "") +
        "?subject=" + encodeURIComponent("Payment report — order " + currentId()) +
        "&body=" + encodeURIComponent(b);
    }
    ["#paidamt", "#paidtx"].forEach(function (sel) {
      var el = $(sel); if (el) el.addEventListener("input", refreshLinks);
    });
    refreshLinks();

    // Only remember an order once the buyer actually reports/copies it — not
    // on every page view, and not before they have committed to a memo.
    function remember() {
      try {
        var id = currentId();
        var mine = JSON.parse(localStorage.getItem("cr.myorders") || "[]");
        if (!mine.some(function (m) { return m.id === id; })) {
          mine.unshift({ id: id, tool: o.tool.name, at: new Date().toISOString() });
          localStorage.setItem("cr.myorders", JSON.stringify(mine.slice(0, 20)));
        }
      } catch (e) {}
    }
    function reported() {
      remember();
      if (o.on_report) setTimeout(o.on_report, 800);
    }
    if (mailto) mailto.addEventListener("click", reported);
    if (cp) cp.addEventListener("click", function () {
      copyText(body(), cp);
      reported();
    });

    return refreshLinks;
  }

  function wireCopyButtons(scope) {
    $$("[data-copy]", scope || document).forEach(function (btn) {
      var target = $("#" + btn.getAttribute("data-copy"));
      if (!target) return;
      btn.addEventListener("click", function () { copyText(target.textContent, btn); });
    });
  }

  /* ------------------------------------------------------------------ */
  /* status page                                                         */
  /* ------------------------------------------------------------------ */
  function renderStatus() {
    var root = $("[data-status]");
    if (!root) return;
    var oid = new URLSearchParams(location.search).get("order");
    var mine = [];
    try { mine = JSON.parse(localStorage.getItem("cr.myorders") || "[]"); } catch (e) {}

    function form(html) {
      root.innerHTML = html +
        (mine.length ? "<h3>Your recent orders (this browser)</h3>" + mine.map(function (m) {
          return "<p><a href='" + abs("/status.html") + "?order=" + encodeURIComponent(m.id) + "'>" +
            esc(m.id) + "</a> — " + esc(m.tool) + " <span class='muted'>" + esc((m.at || "").slice(0, 10)) + "</span></p>";
        }).join("") : "") +
        "<h3>Look up an order</h3><form id='sform' class='row'>" +
        "<input type='text' id='sid' placeholder='CR-XXXXXXXX' style='max-width:220px'>" +
        "<button class='btn' type='submit'>Check</button></form>";
      $("#sform").addEventListener("submit", function (ev) {
        ev.preventDefault();
        location.href = abs("/status.html") + "?order=" + encodeURIComponent($("#sid").value.trim().toUpperCase());
      });
    }

    if (!oid) {
      form("<h2>Order status</h2><p class='muted'>Enter your order id, or pick a recent order below.</p>");
      return;
    }

    fetchJSON("/data/orders/" + encodeURIComponent(oid) + ".json").then(function (o) {
      var emailDelivery = o.tool.delivery === "email";
      var steps = [
        { key: "created", label: "Order created — payment details issued", done: true },
        { key: "sent", label: "You sent the payment (exact amount + memo)", done: o.status !== "awaiting_payment" },
        { key: "confirmed", label: "Founder confirmed (manual CSV / on-chain watcher)", done: o.status === "paid" || o.status === "delivered" },
        { key: "download", label: emailDelivery ? emailStepLabel(o.tool) : "Download link unlocked",
          done: o.status === "paid" || o.status === "delivered" }
      ];
      root.innerHTML =
        "<h2 class='mt0'>Order " + esc(o.order_id) + " <span class='badge " + esc(o.status) + "'>" +
        esc(o.status.replace("_", " ")) + "</span></h2>" +
        "<p>" + esc(o.tool.name) + " — " + esc(o.chain_name) + " — " + money(o.price_usd) + "</p>" +
        "<ul class='timeline'>" + steps.map(function (s) {
          return "<li" + (s.done ? " class='done'" : "") + ">" + esc(s.label) + "</li>";
        }).join("") + "</ul>" +
        (o.status === "paid" && emailDelivery
          ? "<a class='btn' href='" + abs("/download.html") + "?order=" + encodeURIComponent(o.order_id) + "'>See delivery steps →</a> "
          : o.status === "paid" && o.download
          ? "<a class='btn' href='" + esc(abs(o.download.url)) + "'>Go to download →</a> "
          : o.status === "awaiting_payment"
            ? "<a class='btn ghost' href='" + esc(abs(o.checkout_url)) + "'>Show payment details →</a> "
            : "") +
        (emailDelivery
          ? ""
          : "<a class='btn ghost' href='" + abs("/download.html") + "?order=" + encodeURIComponent(o.order_id) + "'>Download page</a>") +
        "<p class='hint'>Watch note: " + esc(o.watch_note || "—") + "</p>";
    }).catch(function () {
      form("<h2>Order status</h2><p>Order <code>" + esc(oid) + "</code> isn't registered yet.</p>" +
        "<p class='hint'>If you just paid and reported it, the founder processes confirmations in batches — " +
        "retry in a few minutes. Double-check the id (format CR-XXXXXXXX).</p>");
    });
  }

  /* ------------------------------------------------------------------ */
  /* download page                                                       */
  /* ------------------------------------------------------------------ */
  function renderDownload() {
    var root = $("[data-download]");
    if (!root) return;
    var oid = new URLSearchParams(location.search).get("order");
    if (!oid) {
      root.innerHTML = "<p>Missing order id. Find it on the <a href='" + abs("/status.html") + "'>status page</a>.</p>";
      return;
    }
    fetchJSON("/data/orders/" + encodeURIComponent(oid) + ".json").then(function (o) {
      if (o.status !== "paid" && o.status !== "delivered") {
        root.innerHTML = "<h2 class='mt0'>Not unlocked yet</h2>" +
          "<p>Order <code>" + esc(oid) + "</code> is <b>" + esc(o.status.replace("_", " ")) + "</b>.</p>" +
          "<p><a href='" + esc(abs(o.status_url)) + "'>Check status →</a></p>";
        return;
      }
      if (o.tool.delivery === "email") {
        root.innerHTML = "<h2 class='mt0'>Delivery — " + esc(o.tool.name) + "</h2>" +
          "<p class='muted'>Order " + esc(o.order_id) + " · " +
          esc(o.tool.delivery_note || "Delivered by email") + "</p>" +
          "<div class='panel'><h3>Next step: send your details</h3>" +
          "<p>Email <a href='mailto:vedansh.desk@gmail.com'>vedansh.desk@gmail.com</a> " +
          "with your order id and:</p>" +
          "<ul>" + emailBriefItems(o.tool).map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ul>" +
          "<p class='hint'>" + esc(emailPromise(o.tool)) +
          " Order " + esc(o.order_id) + " is your receipt.</p></div>" +
          "<p><a class='btn ghost' href='" + esc(abs(o.status_url)) + "'>Check status →</a></p>";
        return;
      }
      root.innerHTML = "<h2 class='mt0'>Download — " + esc(o.tool.name) + "</h2>" +
        "<p class='muted'>Order " + esc(o.order_id) + " · token " + esc((o.download || {}).token || "") + "</p>" +
        "<a class='btn' href='" + esc(abs((o.download || {}).url)) + "'>Download files</a>" +
        "<p class='hint'>Delivered via GitHub Releases (free). If the link 404s, the release was rotated — " +
        "message the founder with your order id for a fresh link.</p>";
    }).catch(function () {
      root.innerHTML = "<p>Order <code>" + esc(oid) + "</code> not found. " +
        "<a href='" + abs("/status.html") + "'>Back to status.</a></p>";
    });
  }

  /* ------------------------------------------------------------------ */
  /* dark mode — CSS variables only; choice persists in localStorage      */
  /* (the head anti-FOUC snippet already set data-theme before CSS paint) */
  /* ------------------------------------------------------------------ */
  function initTheme() {
    var btn = $("#theme-toggle");
    if (!btn) return;
    applyTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light");
    btn.addEventListener("click", function () {
      var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      applyTheme(next);
      try { localStorage.setItem("cr.theme", next); } catch (e) {}
    });
  }

  function applyTheme(theme) {
    var btn = $("#theme-toggle");
    document.documentElement.setAttribute("data-theme", theme);
    if (btn) {
      /* Pill switch: keep the existing knob node so its transform transition
       * actually animates (replacing innerHTML with the legacy emoji killed the
       * slide and made the observer transplant the knob at its end position). */
      if (btn.querySelector(".knob")) {
        btn.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
        btn.setAttribute("aria-label", theme === "dark" ? "Switch to light mode" : "Switch to dark mode");
      } else {
        btn.textContent = theme === "dark" ? "☀️" : "🌙";
      }
    }
  }

  /* ------------------------------------------------------------------ */
  function init() {
    initTheme();
    demoBanner();
    renderHome();
    injectPrices();
    renderCheckout();
    renderStatus();
    renderDownload();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
