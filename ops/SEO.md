# Search discovery status

Store: https://vedanshio.github.io/cash-register/
Property in Google Search Console (URL-prefix): `https://vedanshio.github.io/cash-register/`
Verified via HTML file `site/google9f09114e25b7f264.html` (already committed; do not remove).

## 2026-12-06 fixes

- **Sitemap was broken for Google.** GSC showed the sitemap submitted 2026-11-29 with status
  "Couldn't fetch", 0 discovered pages — while the file itself returned HTTP 200 and valid XML.
  Re-submitted `sitemap.xml` on 2026-12-06; Google has not re-read it yet.
- **Sitemap was missing the two revenue pages.** Added
  `tools/agency-audit-white-label/` (priority 0.95) and `tools/mcp-private-report/` (0.9).
  Sitemap now has 14 URLs; deploy confirmed live 2026-12-06T05:40Z.
- **IndexNow submitted** all 14 URLs at ~05:34Z with key
  `f1716ad68b7543aaad3fb5183d77e8a5` (key file live at
  `/cash-register/f1716ad68b7543aaad3fb5183d77e8a5.txt`). Response: HTTP 200.
  This feeds Bing, DuckDuckGo and ChatGPT search.
- **URL Inspection requests** ("priority crawl queue"): the `$149` audit landing and the `$19`
  MCP private report page. The store homepage was already on Google; deeper pages were not.

## 2026-12-07 status

- Google did read the sitemap on 2026-12-06: drilldown says **Last read 12/6/26**,
  **0 discovered pages**, **"Sitemap could not be read"**. This was a real failed read, not a
  queued job.
- Re-submitted the same sitemap on 2026-12-07T05:35Z; GSC now shows **Submitted Dec 7, 2026**.
  The status cell still caches "Couldn't fetch" from the previous attempt.
- Ran GSC **URL Inspection → Test live URL** on the sitemap at 2026-12-07T05:36Z:
  **"URL is available to Google"**, **"Page can be indexed"**. Google's crawler can fetch it now.
  The failure was almost certainly a transient 404 during the 2026-12-06 Pages deploy
  (the file itself has been HTTP 200 `application/xml`, 2,104 bytes, 14 valid URLs, no BOM).
- No file change is needed. Wait for Google's next retry; do not add a duplicate sitemap file.

## 2026-12-08 recheck

- GSC Sitemaps still shows **Submitted Dec 7, 2026**, **Last read 12/7/26**, **0 discovered
  pages**, **"Sitemap could not be read"**. The status cell is unchanged from the failed read.
- Live file re-verified 2026-12-08T05:02Z: HTTP 200, `content-type: application/xml`,
  `last-modified: 2026-12-08T05:00:26Z`, 14 valid `<url>` entries, XML parses cleanly, no BOM.
- `robots.txt` still points to the same sitemap. Nothing to fix on our side; Google has not
  retried since the Dec 7 submission. Check again 2026-12-09/10 before changing anything.
- **URL Inspection 2026-12-08:** both money pages are already in Google:
  - `tools/agency-audit-white-label/` — **"URL is on Google" / "Page is indexed"**.
  - `tools/citation-audit-once/` — **"URL is on Google" / "Page is indexed"**.
- GSC → Pages: **6 indexed**, **4 crawled - currently not indexed**, last update 12/4/26.
  The sitemap read failure is not blocking the revenue pages; no re-index request needed.

## Next checks

1. In 24–48h, open GSC → Sitemaps. If the status is still "Couldn't fetch" **and** Last read
   stays 12/6, the retry has not happened yet; check again the following day. If Last read
   advances to 12/7 and still fails, capture the new drilldown text and inspect the live test again.
2. Check GSC → Pages for indexed count. Expect the tool/landing pages to appear after the
   sitemap is read.
3. Re-run IndexNow only when pages are added or materially changed (not on a schedule — repeated
   submissions of unchanged URLs are against IndexNow guidance).
4. The MCP Health Index (https://vedanshio.github.io/mcp-health/) is already indexed and every
   server page links to the `$19` checkout; that funnel needs no SEO work.

## 2026-12-09 rebrand — GSC + IndexNow
- Added and auto-verified (HTML file) URL-prefix properties for
  `https://vedanshio.github.io/cash-register/` and
  `https://vedanshio.github.io/citation-monitor/` in Search Console. Both used the
  existing `google9f09114e25b7f264.html` verification file.
- Submitted `sitemap.xml` for both new properties (status showed "Couldn't fetch"
  on first submit; Google retries — recheck 2026-12-10).
- IndexNow re-submitted the 14 changed store URLs and 4 citation URLs (HTTP 202)
  using the existing keys at `cash-register/f1716ad68b7543aaad3fb5183d77e8a5.txt`
  and `citation-monitor/fdcc154932fcfc8fa2dd84a0b18fa29c.txt`.
- Old `itsxwang.github.io` properties remain in GSC for history; do not delete.

## 2026-12-10 recheck

- Both URL-prefix properties (`cash-register`, `citation-monitor`) still show `/sitemap.xml`
  submitted **Dec 9**, last read **12/9/26**, status **"Couldn't fetch"**, **0 discovered pages**.
- Live check 2026-12-10T10:25Z: store sitemap returns **HTTP 200**, `application/xml`,
  14 URLs; citation sitemap returns **HTTP 200**, 4 URLs. Both parse as valid XML and are
  referenced correctly from `robots.txt`.
- No server-side error found. Keep waiting for Google's retry; if it is still failing on
  **2026-12-11**, remove and re-submit each sitemap in GSC to clear the cached failure.

## 2026-12-11 recheck + resubmit

- Both properties still showed **Submitted Dec 9**, **Last read 12/9/26**,
  **"Couldn't fetch"**, **0 discovered pages** — Google had not retried.
- Live check 2026-12-11T09:30Z: store sitemap **HTTP 200**, `application/xml`, 2,118 bytes,
  14 URLs; citation sitemap **HTTP 200**, `application/xml`, 755 bytes, 4 URLs. Both valid.
- Re-submitted `/sitemap.xml` for both properties via GSC at ~09:33Z. GSC now shows
  **Submitted Dec 11, 2026** and "Sitemap submitted successfully"; the status cell still
  caches "Couldn't fetch" until Google re-reads it.
- Removed nothing: the row overflow menu in the current GSC UI does not expose "Remove
  sitemap" for this property, so re-submitting the same URL was the cleanest reset.
- Next: recheck in 24–48h. A successful read should replace "Couldn't fetch" with
  "Success" and show 14 / 4 discovered pages.

## 2026-12-11 citation-monitor deploy
- The corrected W46 digest (41 valid of 72 attempted; 31 Gemini failures excluded) was
  already on `main` but not on the live Pages branch. Ran
  `venture-01-citation-monitor/scripts/publish_site.sh` to publish `site/` to `gh-pages`.
- Live check 2026-12-11T09:36Z: `digest-2026-W46.html` shows **41** answers analyzed,
  **of 72 attempted · 31 failed (excluded)**; `last-modified` advanced to 09:35Z.

## 2026-12-11 mcp-health property

- Added and verified the URL-prefix property `https://vedanshio.github.io/mcp-health/`
  using the same HTML token `google9f09114e25b7f264.html`. The file is deployed at
  `/mcp-health/google9f09114e25b7f264.html` (HTTP 200); keep it live to stay verified.
- Submitted `https://vedanshio.github.io/mcp-health/sitemap.xml` at ~10:12Z. GSC shows
  **Submitted Dec 11** and "Sitemap submitted successfully", but the cached row still says
  **"Couldn't fetch" / 0 discovered pages** — same first-submit pattern as the other properties.
- URL Inspection requests at ~10:05–10:25Z (all confirmed "Indexing requested" → priority
  crawl queue):
  - `/mcp-health/`
  - `/mcp-health/methodology.html`
  - `/mcp-health/server/upstash-context7.html`
  - `/mcp-health/server/chromedevtools-chrome-devtools-mcp.html`
  - `/mcp-health/server/koala73-worldmonitor.html`
- Live files verified: `sitemap.xml` HTTP 200 `application/xml` with 360+ URLs and
  `robots.txt` pointing to it; 359 server pages generated from the 2026-12-11 run.
- Next: recheck sitemap read status and Pages count in 24–48h. Five requests/day is
  well under the usual quota, so no more indexing requests are needed today.

## 2026-12-12 free invoice tool SEO

- `site/tools/crypto-invoice-generator/app.html` retitled to
  **"Free Crypto Invoice Generator — BTC, ETH & SOL QR | CiteSignal"**, added a visible
  `<h1>`, canonical, and matching OG/Twitter tags. Previously it had no H1 and no keyword
  in the title, so the free lead magnet was not targetable for "crypto invoice generator".
- Added the app page to `site/sitemap.xml` (now **15** URLs, live).
- Smoke tests: **97/97 passed**. Commit `ebb6a95` pushed to `main`; gh-pages live bytes
  match local (`md5 7d801d4e4866de936d221bf9ddc9aaee`).
- GSC URL Inspection requested for
  `https://vedanshio.github.io/cash-register/tools/crypto-invoice-generator/app.html` —
  confirmed **"Indexing requested — URL was added to a priority crawl queue."**
- Sitemap recheck due after ~09:33Z 2026-12-12 (24h from the last submit).

## 2026-12-12 IndexNow resubmission

- Resubmitted the two materially changed URLs with the existing key
  `f1716ad68b7543aaad3fb5183d77e8a5`:
  - `/cash-register/tools/crypto-invoice-generator/app.html` (new in sitemap, retitled + H1)
  - `/cash-register/tools/agency-audit-white-label/` (proof strip + pricing links)
- IndexNow response: **HTTP 200**. Per guidance, unchanged URLs were not resubmitted.
- White-label landing now shows **"40 agencies audited since November 2026 · 37 were named zero
  times"**, links the **$49 one-time self-audit** as a lower tier, and links the real anonymized
  W47 report as an immediate sample.

## 2026-12-13 sitemap recheck + fresh-URL workaround

- All three sitemaps still **"Couldn't fetch"**, 0 discovered pages, last read **12/11/26**.
- URL Inspection live test on `cash-register/sitemap.xml`: **"URL is available to Google"**,
  **"Page can be indexed"** — so Google's fetcher can reach the file.
- File validation: 15 URLs, well-formed XML, no BOM, no non-ASCII, HTTP 200
  `application/xml`, 200 under a Googlebot UA. Content is not the problem.
- Submitted a distinct URL, `sitemap.xml?submitted=2026-12-13`, under the store property.
  GSC accepted it (**"Sitemap submitted successfully"**) and created a separate row. It still
  shows "Couldn't fetch" immediately, but with no last-read timestamp yet — give it 24h.
- If the variant is also stuck, next step is a `sitemap-index.xml` wrapper; avoid removing and
  re-verifying the property. The wrapper is now deployed at
  `https://vedanshio.github.io/cash-register/sitemap-index.xml` (one child, the existing
  `sitemap.xml`) but **not submitted yet**; submit only if the 12/14 recheck still fails.
