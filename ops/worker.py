#!/usr/bin/env python3
"""24/7 opportunity + money worker.

Runs on GitHub Actions (free minutes, public repo) so the business keeps
scanning while the laptop and the paid LLM session are offline.

What it does each run:
  1. Pulls open paid work from Superteam, GitHub bounty labels, the
     Cryptocurrency Jobs RSS feed, and the current HN "Who is hiring" thread.
  2. Scores the new items with Gemini's free tier (heuristic fallback).
  3. Checks the BTC / SOL / ETH (Ethereum mainnet + Base) receiving addresses.
  4. Writes ops/DIGEST.md and ops/state.json, commits them, and updates a
     single "Ops digest" GitHub issue. New 8+/10 opportunities get a comment,
     which triggers a GitHub email notification.

No third-party Python packages. Keys come from Actions secrets.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE_PATH = ROOT / "state.json"
DIGEST_PATH = ROOT / "DIGEST.md"
TARGETS_PATH = ROOT / "targets.json"

UA = "citesignal-ops-worker/1.0 (+https://vedanshio.github.io/mcp-health/)"
BTC_ADDRESS = "bc1qrqsg3jfedsljtnuhp5vw4cpgmxj6myvfd7ryhp"
SOL_ADDRESS = "9kAAxiK2jc2DgZojDhkkQ7dQhTVbyyWQThMXLecaLtGt"
ETH_ADDRESS = "0x45DF2a94A66B948CFd167EE60d3cA682ba61d575"

CAPABILITIES = """Solo operator capabilities:
- MCP server testing/auditing/fixing (Node/Python, install, handshake, tools/list, one read-only call)
- AI citation/visibility audits with LLM APIs (ChatGPT/Gemini/Perplexity style answers)
- Python automation, scrapers, data pipelines, SQLite
- Static sites, landing pages, HTML/CSS/JS
- Technical writing and developer docs
Not suitable: posting on X/Twitter, Telegram work, video editing, graphic design,
memecoin/airdrop promotion, full-time on-site roles, anything needing a team."""


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def http_get(url: str, headers: dict | None = None, timeout: int = 30, retries: int = 2) -> bytes:
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
    raise last  # type: ignore[misc]


def http_json(url: str, headers: dict | None = None, timeout: int = 30) -> dict | list:
    return json.loads(http_get(url, headers=headers, timeout=timeout).decode("utf-8", "replace"))


def http_post_json(url: str, body: dict, headers: dict | None = None, timeout: int = 30) -> dict:
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"User-Agent": UA, "Content-Type": "application/json", **(headers or {})},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def gh_headers() -> dict:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("OPS_GH_TOKEN") or ""
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def load_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text())
        except Exception:  # noqa: BLE001
            pass
    return {"seen": {}, "alerted": [], "balances": {}, "last_run": None}


def save_state(state: dict) -> None:
    # keep the state file bounded
    seen = state.get("seen", {})
    if len(seen) > 1500:
        keep = sorted(seen.items(), key=lambda kv: kv[1], reverse=True)[:1200]
        state["seen"] = dict(keep)
    state["alerted"] = state.get("alerted", [])[-300:]
    state["last_run"] = iso(now())
    STATE_PATH.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")


def strip_html(text: str) -> str:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text or "", flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception:  # noqa: BLE001
        return None


def money(value: float | None, token: str | None) -> str:
    if value is None:
        return "reward unknown"
    token = (token or "USD").upper()
    return f"${value:,.0f} {token}" if token in {"USD", "USDC", "USDG"} else f"{value:,.2f} {token}"


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------

def scan_superteam() -> list[dict]:
    url = ("https://superteam.fun/api/listings?context=all&tab=bounties&category=All"
           "&status=open&sortBy=Date&order=desc&region=&sponsor=")
    rows = http_json(url)
    if not isinstance(rows, list):
        return []
    out = []
    for x in rows:
        deadline = parse_dt(x.get("deadline"))
        if deadline and deadline < now():
            continue
        item = {
            "id": "st:" + str(x.get("id")),
            "source": "Superteam",
            "title": x.get("title") or "",
            "url": "https://superteam.fun/earn/listing/" + str(x.get("slug") or ""),
            "reward": x.get("rewardAmount"),
            "token": x.get("token") or "USDC",
            "deadline": x.get("deadline"),
            "submissions": (x.get("_count") or {}).get("Submission"),
            "agent_access": x.get("agentAccess"),
            "desc": "",
            "skills": x.get("skills") or [],
        }
        out.append(item)
    # descriptions live on the detail page; fetch a bounded number
    for item in out[:12]:
        try:
            page = http_get(item["url"]).decode("utf-8", "replace")
            m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', page, re.S)
            if not m:
                continue
            data = json.loads(m.group(1))
            listing = (data.get("props", {}).get("pageProps", {}) or {}).get("listing") or {}
            item["desc"] = strip_html(listing.get("description") or "")[:900]
            questions = listing.get("eligibility") or []
            item["questions"] = [q.get("question") for q in questions if isinstance(q, dict)][:5]
        except Exception:  # noqa: BLE001
            pass
    return out


def scan_crypto_jobs() -> list[dict]:
    try:
        xml = http_get("https://cryptocurrencyjobs.co/index.xml").decode("utf-8", "replace")
        root = ET.fromstring(xml)
    except Exception:  # noqa: BLE001
        return []
    out = []
    cutoff = now() - timedelta(days=21)
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        desc = strip_html(item.findtext("description") or "")
        pub = item.findtext("pubDate") or ""
        try:
            from email.utils import parsedate_to_datetime
            published = parsedate_to_datetime(pub)
        except Exception:  # noqa: BLE001
            published = None
        if published and published < cutoff:
            continue
        blob = f"{title} {desc}".lower()
        if not re.search(r"contract|freelance|part[- ]time|fractional|consult", blob):
            continue
        if not re.search(r"ai|ml|agent|python|automat|data|developer|engineer|writer|technical|backend|api|mcp", blob):
            continue
        out.append({
            "id": "cj:" + hashlib.sha1(link.encode()).hexdigest()[:16],
            "source": "CryptoJobs",
            "title": title,
            "url": link,
            "reward": None,
            "token": "USD",
            "deadline": None,
            "submissions": None,
            "desc": desc[:700],
            "skills": [],
        })
    return out[:12]


def scan_github_bounties() -> list[dict]:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("OPS_GH_TOKEN")
    if not token:
        return []
    q = 'is:issue label:bounty state:open created:>2026-09-01'
    url = "https://api.github.com/search/issues?" + urllib.parse.urlencode(
        {"q": q, "per_page": 30, "sort": "created", "order": "desc"}
    )
    try:
        data = http_json(url, headers=gh_headers())
    except Exception:  # noqa: BLE001
        return []
    out = []
    for it in data.get("items", []) if isinstance(data, dict) else []:
        title = it.get("title") or ""
        body = it.get("body") or ""
        blob = f"{title} {body}".lower()
        url = it.get("html_url") or ""
        if "bounty-plaza" in url or "conformance mirror" in blob or "settlement rail" in blob:
            continue
        if re.search(r"\busdc\b|\busdt\b|stablecoin", blob):
            continue
        if re.search(r"credit|credits|karma|points|testnet token", blob):
            continue
        amounts = [int(x) for x in re.findall(r"\$\s?([0-9][0-9,]{1,6})", f"{title} {body}")]
        if not amounts or max(amounts) < 50:
            continue
        out.append({
            "id": "gh:" + str(it.get("id")),
            "source": "GitHub bounty",
            "title": title,
            "url": it.get("html_url") or "",
            "reward": max(amounts),
            "token": "USD",
            "deadline": None,
            "submissions": it.get("comments"),
            "desc": strip_html(body)[:700],
            "skills": [],
        })
    return out[:10]


def scan_hn_contract() -> list[dict]:
    try:
        data = http_json("https://hn.algolia.com/api/v1/search?query=%22Who%20is%20hiring%22&tags=story&hitsPerPage=6")
        hits = data.get("hits", []) if isinstance(data, dict) else []
        story = None
        for h in hits:
            if "who is hiring" in (h.get("title") or "").lower() and h.get("created_at_i", 0) > (now() - timedelta(days=45)).timestamp():
                story = h
                break
        if not story:
            return []
        item = http_json(f"https://hn.algolia.com/api/v1/items/{story['objectID']}")
    except Exception:  # noqa: BLE001
        return []
    out = []
    for child in (item.get("children") or [])[:400]:
        text = strip_html(child.get("text") or "")
        low = text.lower()
        if not re.search(r"contract|freelance|part[- ]time|fractional|consult", low):
            continue
        if not re.search(r"mcp|ai agent|llm|python|automat|agentic|crypto|web3|data pipeline|scrap", low):
            continue
        out.append({
            "id": "hn:" + str(child.get("id")),
            "source": "HN hiring",
            "title": f"HN comment by {child.get('author') or '?'}",
            "url": f"https://news.ycombinator.com/item?id={child.get('id')}",
            "reward": None,
            "token": "USD",
            "deadline": None,
            "submissions": None,
            "desc": text[:700],
            "skills": [],
        })
        if len(out) >= 8:
            break
    return out


def scan_mcp_leads(state: dict) -> list[dict]:
    """Turn the MCP index into outreach leads.

    For the least-recently-checked failing servers, look for recent open issues
    where a user is stuck on install/connection. Each one is a real person with
    the exact problem a $249 audit fixes.
    """
    try:
        targets = json.loads(TARGETS_PATH.read_text())
    except Exception:  # noqa: BLE001
        return []
    scans = state.get("target_scans", {})
    targets.sort(key=lambda t: scans.get(t.get("repo", ""), ""))
    out = []
    for t in targets[:8]:
        repo = t.get("repo") or ""
        if not repo:
            continue
        scans[repo] = iso(now())
        try:
            issues = http_json(
                f"https://api.github.com/repos/{repo}/issues?state=open&sort=created&direction=desc&per_page=10",
                headers=gh_headers())
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(issues, list):
            continue
        for it in issues:
            if it.get("pull_request"):
                continue
            author = ((it.get("user") or {}).get("login") or "").lower()
            if author.endswith("[bot]") or author in {"github-actions", "dependabot", "renovate"}:
                continue
            created = parse_dt(it.get("created_at"))
            if created and created < now() - timedelta(days=30):
                continue
            title = (it.get("title") or "").lower()
            blob = f"{title} {it.get('body') or ''}".lower()
            if re.search(r"acceptance criteria|\bepic\b|roadmap|benchmark|verification|dream cycle|security review|evals?:|^test:|^ci:|refactor|migration|automated|sealmark|smoke test|test run", title):
                continue
            help_signal = re.search(
                r"setup fail|setup failed|install(?:ation)? fail|failed to install|npx|not working|doesn.t work|"
                r"does not work|can(?:no|')t connect|cannot connect|connection failed|failed to connect|handshake|"
                r"troubleshoot|how (?:do i|to) (?:install|connect|set up)|getting started|error when|"
                r"when i (?:run|try|use)|i get", blob)
            if not help_signal:
                continue
            if not re.search(r"mcp|claude|cursor|vscode|windsurf|cline|zed|codex|stdio|server", blob):
                continue
            if (it.get("comments") or 0) > 40:
                continue
            body = strip_html(it.get("body") or "")[:420]
            out.append({
                "id": f"mcp:{repo}:{it.get('number')}",
                "kind": "lead",
                "source": "MCP lead",
                "title": f"{repo} #{it.get('number')}: {(it.get('title') or '')[:90]}",
                "url": it.get("html_url") or "",
                "reward": 249,
                "token": "USD",
                "deadline": None,
                "submissions": it.get("comments"),
                "desc": body,
                "repo": repo,
                "slug": t.get("slug", ""),
                "stars": t.get("stars", 0),
                "stage": t.get("stage"),
                "test_error": t.get("test_error", ""),
                "skills": [],
            })
            if len(out) >= 6:
                break
        if len(out) >= 6:
            break
    state["target_scans"] = scans
    return out


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def heuristic_score(item: dict) -> tuple[float, str, str]:
    blob = f"{item.get('title','')} {item.get('desc','')}".lower()
    if item.get("kind") == "lead":
        title = (item.get("title") or "").lower()
        score = 6.0
        if re.search(r"setup fail|setup failed|install|npx|connect|handshake", title):
            score += 1.0
        if re.search(r"claude|cursor|vscode|windsurf|cline|zed|codex", title):
            score += 0.6
        if (item.get("submissions") or 0) >= 1:
            score += 0.3
        if (item.get("stars") or 0) >= 1000:
            score += 0.3
        score = round(min(9.0, score), 1)
        err = (item.get("test_error") or "").strip()
        detail = f" (our run: {item.get('stage')} stage{': ' + err[:90] if err else ''})"
        pitch = ("Our zero-config harness also failed on this server" + detail +
                 f". Public result: https://vedanshio.github.io/mcp-health/server/{item.get('slug', '')}.html "
                 "— I can share the run log or exact repro command if that helps narrow it down.")
        return score, "Recent setup issue in a repo we already tested", pitch[:280]
    score = 3.0
    reward = item.get("reward")
    if isinstance(reward, (int, float)):
        score += min(4.0, float(reward) / 150.0)
    if item.get("deadline"):
        dl = parse_dt(item["deadline"])
        if dl and dl - now() < timedelta(days=10):
            score += 1.0
    subs = item.get("submissions")
    if isinstance(subs, int):
        if subs < 30:
            score += 1.0
        elif subs > 200:
            score -= 1.5
    if re.search(r"mcp|model context|ai agent|llm|python|automat|scrap|api|backend|data|wallet|crypto", blob):
        score += 1.5
    if re.search(r"x thread|twitter|telegram|video|meme|design|logo|on[- ]site|relocat", blob):
        score -= 3.0
    score = max(0.0, min(10.0, score))
    reason = "Fits existing MCP/AI/automation work" if score >= 6 else "Weak fit or low expected value"
    pitch = "I can deliver this with a tested, reproducible result. Here is the closest relevant work: https://vedanshio.github.io/mcp-health/"
    return round(score, 1), reason, pitch


def gemini_score(items: list[dict]) -> dict[str, dict]:
    key = os.environ.get("GEMINI_API_KEY")
    if not key or not items:
        return {}
    compact = []
    for it in items[:15]:
        compact.append({
            "id": it["id"], "kind": it.get("kind", "job"), "source": it["source"],
            "title": it["title"][:160], "reward": it.get("reward"), "token": it.get("token"),
            "deadline": it.get("deadline"), "submissions": it.get("submissions"),
            "stars": it.get("stars"), "stage": it.get("stage"),
            "desc": (it.get("desc") or "")[:450],
        })
    prompt = (
        CAPABILITIES + "\n\nScore each item 0-10 for this operator. "
        "kind=job is a posted paid task: high score means a solo agent can deliver in <=3 days, "
        "the buyer is reachable, and payment is real. "
        "kind=lead is a GitHub issue where a developer is stuck: score how likely a genuinely helpful "
        "comment starts a $249 MCP audit conversation (potential value, not a posted reward). "
        "Penalize vague, huge, design/video/X/Telegram, or already-saturated items. Return strict JSON only: "
        '[{"id":"...","score":8.5,"reason":"<=20 words","pitch":"<=40 words, specific first line"}]\n\n'
        "OPPORTUNITIES:\n" + json.dumps(compact, ensure_ascii=False)
    )
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 2500,
            "responseMimeType": "application/json",
        },
    }
    url_base = "https://generativelanguage.googleapis.com/v1beta/models/"
    for model in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-lite-latest"):
        try:
            data = http_post_json(url_base + model + ":generateContent", body,
                                  headers={"x-goog-api-key": key}, timeout=60)
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
            parsed = json.loads(text)
            out = {}
            for row in parsed if isinstance(parsed, list) else []:
                if isinstance(row, dict) and row.get("id"):
                    out[str(row["id"])] = {
                        "score": float(row.get("score") or 0),
                        "reason": str(row.get("reason") or "")[:160],
                        "pitch": str(row.get("pitch") or "")[:280],
                    }
            if out:
                return out
        except Exception as exc:  # noqa: BLE001
            print(f"[score] {model} failed: {exc}", file=sys.stderr)
    return {}


# ---------------------------------------------------------------------------
# Money
# ---------------------------------------------------------------------------

def check_balances() -> dict:
    out: dict[str, dict] = {}
    try:
        btc = http_json(f"https://mempool.space/api/address/{BTC_ADDRESS}")
        cs = btc.get("chain_stats", {})
        out["btc"] = {"sats": cs.get("funded_txo_sum", 0) - cs.get("spent_txo_sum", 0),
                      "tx": cs.get("tx_count", 0)}
    except Exception as exc:  # noqa: BLE001
        out["btc"] = {"error": str(exc)[:80]}
    try:
        sol = http_post_json("https://api.mainnet-beta.solana.com", {
            "jsonrpc": "2.0", "id": 1, "method": "getBalance", "params": [SOL_ADDRESS]})
        out["sol"] = {"lamports": int((sol.get("result") or {}).get("value") or 0)}
    except Exception as exc:  # noqa: BLE001
        out["sol"] = {"error": str(exc)[:80]}
    for key, endpoints in (
        ("eth_mainnet", ("https://ethereum-rpc.publicnode.com", "https://cloudflare-eth.com")),
        ("eth_base", ("https://mainnet.base.org",)),
    ):
        last_exc = None
        for url in endpoints:
            try:
                eth = http_post_json(url, {
                    "jsonrpc": "2.0", "id": 1, "method": "eth_getBalance",
                    "params": [ETH_ADDRESS, "latest"]})
                out[key] = {"wei": int(str(eth.get("result") or "0x0"), 16)}
                break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
        if key not in out:
            out[key] = {"error": str(last_exc)[:80]}
    return out


def balance_lines(bal: dict, prev: dict) -> list[str]:
    lines = []
    b = bal.get("btc", {})
    if "error" in b:
        lines.append(f"- BTC: check failed ({b['error']})")
    else:
        lines.append(f"- BTC: {b.get('sats', 0):,} sats · {b.get('tx', 0)} tx")
    s = bal.get("sol", {})
    if "error" in s:
        lines.append(f"- SOL: check failed ({s['error']})")
    else:
        lines.append(f"- SOL: {s.get('lamports', 0) / 1e9:.9f} SOL")
    for key, label in (("eth_mainnet", "ETH (Ethereum)"), ("eth_base", "ETH (Base)")):
        e = bal.get(key, {})
        if "error" in e:
            lines.append(f"- {label}: check failed ({e['error']})")
        else:
            lines.append(f"- {label}: {e.get('wei', 0) / 1e18:.9f} ETH")
    # delta
    def total(d):
        return (d.get("btc", {}).get("sats", 0), d.get("sol", {}).get("lamports", 0),
                d.get("eth_mainnet", {}).get("wei", 0), d.get("eth_base", {}).get("wei", 0))
    if prev and total(prev) != total(bal):
        lines.append("- **Balance changed since the last run.**")
    if total(bal) != (0, 0, 0, 0):
        lines.append("- **MONEY RECEIVED — check the store order log and reply within 1 hour.**")
    return lines


# ---------------------------------------------------------------------------
# Digest + GitHub issue
# ---------------------------------------------------------------------------

def build_digest(items: list[dict], balances: dict, prev_balances: dict, scanned: dict) -> str:
    jobs = [it for it in items if it.get("kind") != "lead"]
    leads = [it for it in items if it.get("kind") == "lead"]
    top_jobs = sorted(jobs, key=lambda x: x.get("score", 0), reverse=True)[:5]
    top_leads = [it for it in sorted(leads, key=lambda x: x.get("score", 0), reverse=True) if it.get("score", 0) >= 5][:4]

    lines = [f"# Ops digest — {iso(now())}", ""]
    lines += ["## Money status", ""]
    lines += balance_lines(balances, prev_balances)

    lines += ["", "## Top paid work", ""]
    if not top_jobs:
        lines += ["No posted paid work matched the filters this run.", ""]
    for i, it in enumerate(top_jobs, 1):
        lines.append(f"### {i}. [{it['title'][:110]}]({it['url']}) — {it.get('score', 0):.1f}/10")
        meta = [it.get("source", "?")]
        if it.get("reward"):
            meta.append(money(it.get("reward"), it.get("token")))
        if it.get("deadline"):
            meta.append("due " + str(it["deadline"])[:10])
        if it.get("submissions") is not None:
            meta.append(f"{it['submissions']} submissions/comments")
        lines.append("- " + " · ".join(meta))
        if it.get("reason"):
            lines.append(f"- Why: {it['reason']}")
        if it.get("pitch"):
            lines.append(f"- Draft first line: {it['pitch']}")
        if it.get("questions"):
            lines.append("- Application questions: " + " | ".join(str(q)[:90] for q in it["questions"]))
        lines.append(f"- Open: {it['url']}")
        lines.append("")

    lines += ["## Outreach queue — MCP leads", ""]
    if not top_leads:
        lines += ["No lead scored 5+/10 this run. Automated setup reports are not buyers; do not chase them.", ""]
    for i, it in enumerate(top_leads, 1):
        lines.append(f"### {i}. [{it['title'][:110]}]({it['url']}) — {it.get('score', 0):.1f}/10")
        lines.append(f"- {it.get('repo')} · {it.get('stars', 0):,} stars · our test stage: {it.get('stage')}")
        if it.get("test_error"):
            lines.append(f"- Captured error: `{it['test_error'][:160]}`")
        if it.get("reason"):
            lines.append(f"- Why: {it['reason']}")
        if it.get("pitch"):
            lines.append(f"- Draft comment: {it['pitch']}")
        lines.append(f"- Open: {it['url']}")
        lines.append("")

    lines += ["## Scanned", ""]
    for k, v in scanned.items():
        lines.append(f"- {k}: {v}")
    lines += ["", "## Human-only", ""]
    human = [it for it in top_jobs if it.get("agent_access") == "HUMAN_ONLY"]
    if human:
        lines.append("- Superteam requires a logged-in submission for: " + ", ".join(it["title"][:50] for it in human))
    else:
        lines.append("- None this run.")

    best_job = top_jobs[0].get("score", 0) if top_jobs else 0
    lines += ["", "## Next action", ""]
    if best_job >= 5:
        lines.append("Open the top paid item, use the draft first line, and submit or reply. "
                     "Do not wait for another scan if it is due in under 48 hours.")
    elif top_leads:
        lines.append("No strong posted work. Post the top outreach comment (after checking it is accurate), "
                     "then send the same one-paragraph offer to 3 more repos from `ops/targets.json`.")
    else:
        lines.append("No strong posted work and no new leads. Spend the session on outbound: "
                     "20 MCP/platform companies, one specific observation each, one $249 audit link.")
    lines.append("")
    return "\n".join(lines)


def publish_issue(digest: str, top: list[dict], state: dict) -> None:
    repo = os.environ.get("GITHUB_REPOSITORY")
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("OPS_GH_TOKEN")
    if not repo or not token:
        return
    headers = gh_headers()
    api = f"https://api.github.com/repos/{repo}"
    try:
        issues = http_json(f"{api}/issues?state=open&per_page=30", headers=headers)
    except Exception as exc:  # noqa: BLE001
        print(f"[issue] list failed: {exc}", file=sys.stderr)
        return
    existing = None
    for it in issues if isinstance(issues, list) else []:
        if (it.get("title") or "").startswith("Ops digest"):
            existing = it
            break
    new_alert = None
    for it in top:
        if it.get("score", 0) >= 8 and it["id"] not in state.get("alerted", []):
            new_alert = it
            break
    try:
        if existing:
            req = urllib.request.Request(
                f"{api}/issues/{existing['number']}", data=json.dumps({"body": digest}).encode(),
                method="PATCH", headers={**headers, "Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=30).read()
            if new_alert:
                comment = (f"New {new_alert['score']:.1f}/10 opportunity: **{new_alert['title'][:100]}**\n\n"
                           f"{money(new_alert.get('reward'), new_alert.get('token'))} · {new_alert['url']}\n\n"
                           f"{new_alert.get('pitch','')}")
                req = urllib.request.Request(
                    f"{api}/issues/{existing['number']}/comments", data=json.dumps({"body": comment}).encode(),
                    method="POST", headers={**headers, "Content-Type": "application/json"})
                urllib.request.urlopen(req, timeout=30).read()
                state.setdefault("alerted", []).append(new_alert["id"])
        else:
            body = {"title": f"Ops digest — {now().strftime('%Y-%m-%d')}", "body": digest, "assignees": ["vedanshio"]}
            req = urllib.request.Request(
                f"{api}/issues", data=json.dumps(body).encode(), method="POST",
                headers={**headers, "Content-Type": "application/json"})
            created = json.loads(urllib.request.urlopen(req, timeout=30).read())
            if new_alert:
                state.setdefault("alerted", []).append(new_alert["id"])
            print(f"[issue] created #{created.get('number')}")
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, urllib.error.HTTPError) and exc.code == 403:
            print("[issue] token can create but not edit issues (403); ops/DIGEST.md is authoritative",
                  file=sys.stderr)
        else:
            print(f"[issue] publish failed: {exc}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    state = load_state()
    scanned = {}
    items: list[dict] = []

    sources = [
        ("Superteam", scan_superteam),
        ("CryptoJobs", scan_crypto_jobs),
        ("GitHub bounties", scan_github_bounties),
        ("HN hiring", scan_hn_contract),
    ]
    for name, fn in sources:
        try:
            rows = fn()
            scanned[name] = len(rows)
            items.extend(rows)
        except Exception as exc:  # noqa: BLE001
            scanned[name] = f"error: {str(exc)[:60]}"

    try:
        leads = scan_mcp_leads(state)
        scanned["MCP leads"] = len(leads)
        items.extend(leads)
    except Exception as exc:  # noqa: BLE001
        scanned["MCP leads"] = f"error: {str(exc)[:60]}"

    # de-dupe within this run
    by_id = {}
    for it in items:
        by_id[it["id"]] = it
    items = list(by_id.values())

    # score only new or top-reward items, keep the rest from state
    new_items = [it for it in items if it["id"] not in state.get("seen", {})]
    score_map = gemini_score(new_items)
    for it in items:
        if it["id"] in score_map:
            it.update(score_map[it["id"]])
        elif it["id"] in state.get("scores", {}):
            it.update(state["scores"][it["id"]])
        else:
            s, reason, pitch = heuristic_score(it)
            it.update({"score": s, "reason": reason, "pitch": pitch})
        state.setdefault("scores", {})[it["id"]] = {
            "score": it.get("score", 0), "reason": it.get("reason", ""), "pitch": it.get("pitch", "")
        }
    # keep scores bounded
    if len(state.get("scores", {})) > 1500:
        state["scores"] = dict(list(state["scores"].items())[-1200:])

    balances = check_balances()
    digest = build_digest(items, balances, state.get("balances", {}), scanned)
    DIGEST_PATH.write_text(digest)

    top = sorted(items, key=lambda x: x.get("score", 0), reverse=True)[:6]
    publish_issue(digest, top, state)

    for it in items:
        state.setdefault("seen", {})[it["id"]] = iso(now())
    state["balances"] = balances
    save_state(state)

    print(f"scanned {scanned}; items={len(items)}; top={[(round(i.get('score',0),1), i['title'][:50]) for i in top[:3]]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
