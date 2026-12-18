"""v1 on-chain payment watchers — keyless free APIs, graceful degradation.

Asset policy: the store accepts only decentralized, non-freezable assets.
- BTC:  mempool.space REST (no key) — exact sats match (+ optional OP_RETURN memo)
- SOL:  public Solana RPC — native SOL balance-delta match (+ memo program)
- ETH:  Blockscout v2 (keyless) + Etherscan v2 multichain free tier — NATIVE
        ETH incoming transfers on Ethereum mainnet (chain 1) and Base (8453),
        exact wei match. Blockscout is tried first; Etherscan needs
        ETHERSCAN_API_KEY env var, otherwise the chain is skipped, never crashed.

Matching strategy per order:
1. amount: the exact raw amount (sats / lamports / wei) carries a
   deterministic per-order noise suffix (see amounts.py; for ETH the noise
   is applied in clean steps of 0.00001 ETH), so an exact match within the
   lookback window is treated as the payment.
2. memo:   where the chain supports one (BTC OP_RETURN, Solana Memo program)
   a memo equal to the order id also confirms the match.

Every watcher returns a result dict and NEVER raises. Unreachable APIs or
rate limits produce found=False plus a human-readable note.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import urllib.parse

from .config import get_path
from .http import http_get_json, http_post_json

ZERO = {"found": False, "confirmed": False, "txid": None, "note": "", "checked": 0}


def _result(**kw) -> dict:
    out = dict(ZERO)
    out.update(kw)
    return out


def _order_created_ts(order: dict) -> float:
    raw = order.get("created_at") or ""
    try:
        return _dt.datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


# ---------------------------------------------------------------------------
# BTC — mempool.space
# ---------------------------------------------------------------------------
def watch_btc(order: dict, cfg: dict) -> dict:
    base = get_path(cfg, "watchers.btc_api", "https://mempool.space").rstrip("/")
    addr = order.get("address") or ""
    raw_amount = int(order.get("raw_amount") or 0)
    memo = order.get("memo") or ""
    created_ts = _order_created_ts(order)

    ok, txs = http_get_json(f"{base}/api/address/{addr}/txs", timeout=10)
    if not ok:
        return _result(note=f"mempool.space unreachable: {txs.get('error', '?')}")

    try:
        txs = list(txs)
    except TypeError:
        return _result(note="mempool.space returned unexpected payload")

    checked = 0
    for tx in txs:
        status = tx.get("status") or {}
        block_time = status.get("block_time") or 0
        if created_ts and block_time and block_time < created_ts - 3600:
            continue
        checked += 1
        memo_ok = any(
            (v.get("scriptpubkey_type") == "op_return")
            and memo.lower() in (v.get("scriptpubkey_asnsm", "") or "")
            for v in tx.get("vout", [])
        ) or _memo_in_raw(tx, memo)
        for vout in tx.get("vout", []):
            if vout.get("scriptpubkey_address") != addr:
                continue
            value = int(vout.get("value") or 0)
            if value == raw_amount or (memo_ok and value >= raw_amount):
                confirmed = bool(status.get("confirmed"))
                return _result(
                    found=True, confirmed=confirmed,
                    txid=tx.get("txid"),
                    note="exact amount" + (" + OP_RETURN memo" if memo_ok else ""),
                    checked=checked,
                )
    return _result(note=f"no matching tx in last {checked} btc txs", checked=checked)


# ---------------------------------------------------------------------------
# SOL — public RPC (native SOL only)
# ---------------------------------------------------------------------------
def watch_sol(order: dict, cfg: dict) -> dict:
    rpc = get_path(cfg, "watchers.sol_rpc", "https://api.mainnet-beta.solana.com").rstrip("/")
    addr = order.get("address") or ""
    raw_amount = int(order.get("raw_amount") or 0)
    memo = order.get("memo") or ""
    created_ts = _order_created_ts(order)

    def rpc_call(method, params):
        return http_post_json(rpc, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                              timeout=12)

    ok, resp = rpc_call("getSignaturesForAddress", [addr, {"limit": 25}])
    if not ok:
        return _result(note=f"solana rpc unreachable: {resp.get('error', '?')}")
    sigs = (resp.get("result") or []) if isinstance(resp, dict) else []

    checked = 0
    for sig_info in sigs[:12]:  # stay polite on the public RPC: 12-lookup bound
        block_time = sig_info.get("blockTime") or 0
        if created_ts and block_time and block_time < created_ts - 3600:
            continue
        checked += 1
        ok, resp = rpc_call("getTransaction", [
            sig_info.get("signature"),
            {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0},
        ])
        if not ok or not isinstance(resp, dict) or not resp.get("result"):
            continue
        tx = resp["result"]
        meta = tx.get("meta") or {}

        # native SOL transfer: post - pre balance delta credited to our wallet
        keys = [k.get("pubkey") for k in (tx.get("transaction", {}).get("message", {})
                                          .get("accountKeys") or [])]
        pre = meta.get("preBalances") or []
        post = meta.get("postBalances") or []
        for i, key in enumerate(keys):
            if key == addr and i < len(pre) and i < len(post):
                if post[i] - pre[i] == raw_amount:
                    confirmed = sig_info.get("confirmationStatus") in ("finalized", "confirmed")
                    return _result(found=True, confirmed=bool(confirmed),
                                   txid=sig_info.get("signature"),
                                   note="native SOL balance delta matches", checked=checked)

        # memo-only fallback: memo seen but amount not auto-matched
        if memo and _memo_in_raw(tx, memo):
            return _result(found=False,
                           note=f"memo {memo} seen in tx (amount not auto-matched)",
                           checked=checked)

    return _result(note=f"no matching tx in last {checked} sol sigs", checked=checked)


# ---------------------------------------------------------------------------
# ETH (native, Ethereum mainnet + Base) — Blockscout v2, then Etherscan v2
# ---------------------------------------------------------------------------
def _iso_ts(s) -> int:
    """ISO8601 (Blockscout style) -> epoch seconds; 0 on failure."""
    try:
        return int(_dt.datetime.fromisoformat(
            str(s).replace("Z", "+00:00")).timestamp())
    except (ValueError, TypeError, OverflowError):
        return 0


def _eth_network(order: dict, cfg: dict) -> dict:
    """Resolve the EVM network config for an order (mainnet eth / Base eth_base)."""
    if order.get("chain") == "eth_base":
        return {
            "blockscout": get_path(cfg, "watchers.eth_base_blockscout",
                                   "https://base.blockscout.com"),
            "chain_id": get_path(cfg, "addresses.eth_base_chain_id", 8453),
        }
    return {
        "blockscout": get_path(cfg, "watchers.eth_blockscout",
                               "https://eth.blockscout.com"),
        "chain_id": get_path(cfg, "addresses.eth_chain_id", 1),
    }


def _watch_eth_blockscout(order: dict, cfg: dict) -> dict | None:
    """Blockscout v2 API — free, keyless (Ethereum mainnet or Base by chain).

    Returns None only when the API is unreachable, so callers can fall back.
    """
    net = _eth_network(order, cfg)
    base_url = str(net["blockscout"]).rstrip("/")
    addr = (order.get("address") or "").lower()
    raw_amount = int(order.get("raw_amount") or 0)   # exact wei
    created_ts = _order_created_ts(order)

    url = base_url + "/api/v2/addresses/" + addr + "/transactions?filter=to"
    ok, data = http_get_json(url, timeout=12)
    if not ok:
        return None
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return _result(note="blockscout: unexpected response shape")
    checked = 0
    for t in items[:12]:  # 12-lookup bound, mirroring the Solana watcher
        if not isinstance(t, dict):
            continue
        to = t.get("to")
        to_hash = to.get("hash", "") if isinstance(to, dict) else str(to or "")
        if to_hash.lower() != addr:
            continue
        if (t.get("raw_input") or "0x") not in ("0x", "0x0", ""):
            continue   # plain native transfer only
        ts = _iso_ts(t.get("timestamp"))
        if created_ts and ts and ts < created_ts - 3600:
            continue
        checked += 1
        try:
            value = int(t.get("value") or 0)
        except (ValueError, TypeError):
            continue
        if value == raw_amount:
            return _result(found=True, confirmed=True,
                           txid=t.get("hash"),
                           note="exact native ETH amount (wei)", checked=checked)
    return _result(note=f"no matching tx in last {checked} native ETH txs",
                   checked=checked)


def watch_eth(order: dict, cfg: dict) -> dict:
    """Match INCOMING NATIVE ETH transfers (normal txs, value in wei).

    Provider order: Blockscout (free, keyless) -> Etherscan v2 (needs
    ETHERSCAN_API_KEY). The chain is resolved from the order: `eth` is
    Ethereum mainnet (chain 1), `eth_base` is Base (chain 8453).

    No ERC-20 logic: the store only accepts the native asset. Exact-wei match
    against the order's noisy amount, bounded to the 12 most recent txs (the
    same lookup bound used by the Solana watcher).
    """
    via_blockscout = _watch_eth_blockscout(order, cfg)
    if via_blockscout is not None:
        return via_blockscout

    api_key = os.environ.get("ETHERSCAN_API_KEY", "").strip()
    if not api_key:
        return _result(note="ETH watcher: blockscout unreachable and no "
                            "ETHERSCAN_API_KEY — skipped (manual CSV "
                            "confirmations still work)")
    api = get_path(cfg, "watchers.eth_api", "https://api.etherscan.io/v2/api")
    chain_id = _eth_network(order, cfg)["chain_id"]
    addr = (order.get("address") or "").lower()
    raw_amount = int(order.get("raw_amount") or 0)   # exact wei
    created_ts = _order_created_ts(order)

    params = {
        "chainid": chain_id, "module": "account", "action": "txlist",
        "address": order.get("address"),
        "startblock": 0, "endblock": 99999999, "page": 1, "offset": 25,
        "sort": "desc", "apikey": api_key,
    }
    url = api + "?" + urllib.parse.urlencode(params)
    ok, data = http_get_json(url, timeout=12)
    if not ok:
        return _result(note=f"etherscan unreachable: {data.get('error', '?')}")
    if isinstance(data, dict) and str(data.get("status")) != "1":
        msg = data.get("result", "") if isinstance(data.get("result"), str) else ""
        return _result(note=f"etherscan api: {data.get('message', '?')} {msg}".strip())

    txs = data.get("result") or []
    checked = 0
    for t in txs[:12]:  # 12-lookup bound, mirroring the Solana watcher
        if not isinstance(t, dict):
            continue
        if (t.get("to") or "").lower() != addr:
            continue
        if (t.get("input") or "0x") not in ("0x", "0x0"):   # plain native transfer only
            continue
        ts = int(t.get("timeStamp") or 0)
        if created_ts and ts < created_ts - 3600:
            continue
        checked += 1
        if int(t.get("value") or 0) == raw_amount:
            return _result(found=True, confirmed=True,
                           txid=t.get("hash"),
                           note="exact native ETH amount (wei)", checked=checked)
    return _result(note=f"no matching tx in last {checked} native ETH txs", checked=checked)


def _memo_in_raw(obj, memo: str) -> bool:
    try:
        return memo in json.dumps(obj)
    except (TypeError, ValueError):
        return False


WATCHERS = {"btc": watch_btc, "sol": watch_sol, "eth": watch_eth, "eth_base": watch_eth}


def run_watcher(order: dict, cfg: dict) -> dict | None:
    """Dispatch to the watcher for the order's chain. None if disabled/unknown."""
    if not get_path(cfg, "watchers.enabled", True):
        return None
    fn = WATCHERS.get(order.get("chain"))
    if fn is None:
        return _result(note=f"no watcher for chain {order.get('chain')}")
    try:
        return fn(order, cfg)
    except Exception as exc:  # noqa: BLE001 - watchers must never crash the app
        return _result(note=f"{order.get('chain')} watcher error: {type(exc).__name__}: {exc}")


def probe(cfg: dict) -> dict:
    """Cheap reachability probe for each chain API (used by `payments doctor`)."""
    out = {}
    ok, _ = http_get_json(get_path(cfg, "watchers.btc_api", "https://mempool.space") + "/api/blocks/tip/height",
                          timeout=6)
    out["btc_mempool_space"] = bool(ok)

    ok, resp = http_post_json(get_path(cfg, "watchers.sol_rpc", "https://api.mainnet-beta.solana.com"),
                              {"jsonrpc": "2.0", "id": 1, "method": "getHealth"}, timeout=6)
    out["sol_public_rpc"] = bool(ok and isinstance(resp, dict) and resp.get("result") == "ok")

    out["eth_blockscout"] = bool(http_get_json(
        get_path(cfg, "watchers.eth_blockscout",
                 "https://eth.blockscout.com") + "/api/v2/stats", timeout=6)[0])
    out["eth_base_blockscout"] = bool(http_get_json(
        get_path(cfg, "watchers.eth_base_blockscout",
                 "https://base.blockscout.com") + "/api/v2/stats", timeout=6)[0])
    out["eth_etherscan"] = bool(os.environ.get("ETHERSCAN_API_KEY", "").strip())
    return out
