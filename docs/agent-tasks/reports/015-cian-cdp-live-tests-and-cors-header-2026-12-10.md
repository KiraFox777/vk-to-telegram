# Cian CDP — live diagnostics and CORS header finding (2026-12-10)

**Scope:** local Windows Chrome/Playwright tests and the Cian loader in PR #208/#209.  
**Repository:** `KiraFox777/vk-to-telegram`.  
**Runtime observed:** Chrome `157.0.8103.39`, Playwright `1.62.0`.  
**Safety:** visible Chrome only; CAPTCHA was completed manually by the user. No solver, cookie injection, fingerprint spoofing, proxy rotation, Worker restart, database operation, external delivery, Render deploy, or production change was performed.

## Executive result

1. After Cian has passed its manual challenge and the listing document is available, the parser retrieves full listing HTML quickly. Across successful requests, HTML was approximately 395–470 KB and retrieval took about 1.2–3.4 seconds.
2. A global `Upgrade-Insecure-Requests: 1` header was directly implicated in a Cian telemetry CORS preflight failure. The browser console explicitly reported that this request header was not allowed by the preflight response's `Access-Control-Allow-Headers`.
3. The header has been removed from the page-wide extra headers in commit `bb234ee493582737f9b816d78ba047893ed6f5cc`. A regression assertion was added in commit `2ff30fe5f3e7ebb0376b7e024939a539e26306f1`.
4. Removing that header fixes the confirmed header-specific CORS defect; it does **not** prove that the initial ServicePipe challenge/blank-page problem is solved. On profile 9231 the user still had to complete the visible CAPTCHA before the parser returned the listing.
5. The Chromium feature flag `--disable-features=AvoidCorsURLLoaderRestartOnRedirect` did not consistently prevent the initial blank/challenge state. It is not established as the root cause or a complete fix.

## Test matrix and observations

The tests used separate Chrome debugging ports and dedicated test profiles so the production profile and existing user browser state were not intentionally reused.

| Port/profile group | Configuration | Observation |
|---|---|---|
| 9224 | Existing profile, without the feature flag | Blank document; ServicePipe challenge resources failed; readiness timeout. |
| 9225 | Separate profile, with the feature flag | Mixed behavior across attempts; some listing fetches succeeded, so the flag was not conclusive. |
| 9226 | Clean control profile, without the feature flag | Listing did not load in the observed attempt. |
| 9227 | Clean profile, with the feature flag | Blank page and ServicePipe failures; readiness timeout. |
| 9228 | Clean profile, with the feature flag | Initially blank. Browser refresh (not Playwright Ctrl+R) exposed the manual challenge; after the user completed it, the parser fetched the listing and a subsequent listing without another challenge. |
| 9229 | Existing profile restarted with the feature flag | Initially blank; manual browser refresh and CAPTCHA resolution restored the listing; next parser fetch succeeded. |
| 9230 | New clean profile, with the feature flag | Initially blank; after manual browser refresh, a subsequent parser fetch succeeded. Whether a CAPTCHA was shown in this attempt was not conclusively established. |
| 9231 | Separate profile; feature flag; global Upgrade-Insecure-Requests header removed | User saw and manually completed CAPTCHA. Then listing 336988109 returned HTTP 200 / 438179 HTML bytes in 3.4 s; listing 336621928 returned HTTP 200 / 469616 bytes in 1.4 s without another CAPTCHA. |

Console/network noise also included GTM connection closure, Yandex Metrika blocked responses, and an isolated third-party 400. These did not prevent successful listing HTML retrieval after the challenge state was resolved.

## What is established vs. what is not

### Established by observed output

- The parser can read a complete Cian listing through the connected Chrome session after the challenge is resolved.
- A successful listing fetch is fast once the page is ready.
- The global extra header was present in the browser's CORS preflight error and was not on the server's allowed-header list.
- The page-wide Playwright header API applies extra headers to every request initiated by that page, not only the top-level document.
- The loader now sends only the existing `Accept` and `Accept-Language` page-wide extra headers; the targeted test asserts that `Upgrade-Insecure-Requests` is absent.

### Not established

- That CORS is the only cause of the initial blank page.
- That the Chromium feature flag fixes the challenge or is required for this code path.
- That every ServicePipe failure is caused by a browser regression rather than server response, network conditions, profile/session state, or challenge behavior.
- That CAPTCHA will disappear after one successful resolution in every session.
- That this experiment validates the full Worker queue, Telegram/VK delivery, or production deployment.

## Documentation cross-check

- Playwright's `page.goto()` supports `wait_until="commit"`; this means the navigation wait completes when a network response is received and the document starts loading. It is an early navigation boundary, not a guarantee that the listing is ready. The current loader therefore continues its own content/challenge readiness polling.
- Playwright documents that `page.set_extra_http_headers()` sends the extra headers with every request initiated by the page. A global custom header can consequently affect cross-origin telemetry and subresources.
- MDN's CORS-safelisted request headers are limited to `Accept`, `Accept-Language`, `Content-Language`, `Content-Type`, and `Range`, subject to value restrictions. `Upgrade-Insecure-Requests` is not in that list. When a request is preflighted, the server must allow the requested non-safelisted headers.
- The reported Playwright/Chromium redirect-interception issues are relevant background, but their reproduction conditions involve DevTools Fetch interception/request routing. The current Cian loader does not register `page.route()` or `context.route()`; those issues are not evidence of this project's root cause. Issue #44117 also reports missing redirect linkage when Fetch interception is active with the feature disabled; this is another reason not to treat the manual feature flag as a universal fix. That reproduction also requires interception and has not been demonstrated in this loader.

References:
- [Playwright Python Page API](https://playwright.dev/python/docs/api/class-page)
- [Playwright Python BrowserType API](https://playwright.dev/python/docs/api/class-browsertype)
- [MDN: CORS-safelisted request header](https://developer.mozilla.org/en-US/docs/Glossary/CORS-safelisted_request_header)
- [MDN: Access-Control-Allow-Headers](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Access-Control-Allow-Headers)
- [Playwright issue #43242](https://github.com/microsoft/playwright/issues/43242)
- [Playwright issue #43332](https://github.com/microsoft/playwright/issues/43332)
- [Playwright issue #44117](https://github.com/microsoft/playwright/issues/44117)

## Code and test state

- `avito_parser_playwright.py`: removed only the page-wide `Upgrade-Insecure-Requests` entry; retained the other existing headers, bounded `commit` navigation, readiness polling, diagnostics, and manual-only challenge behavior.
- `tests/test_cian_page_ready.py`: regression assertion checks the exact page-wide headers and explicitly guards against reintroducing `Upgrade-Insecure-Requests`.
- Before this header change, the local focused suite passed: `11 passed`.
- The focused suite was also run with `CIAN_CDP_URL` temporarily unset because one unit test intentionally verifies the default CDP endpoint `9223`; it passed: `11 passed in 0.25s`.
- Live Windows/browser results above are manual runtime observations, not CI tests. GitHub Actions for the latest branch commit must be checked independently.

## Remaining work

1. Confirm GitHub Actions passes for the latest PR #209 head.
2. Run the focused test suite again after the new regression assertion.
3. In a separate controlled session, compare first-load behavior with the removed header and capture whether the exact telemetry CORS error is gone. Keep CAPTCHA manual.
4. If the blank challenge persists, continue diagnostics before changing the Chromium flag or adding retries. Capture the document response, ServicePipe preflight status/headers, and whether the same profile succeeds after manual browser refresh.
5. Review the current fallback `status_code = response.status if response else 200`: if navigation timed out and no main-document response was captured, reporting HTTP 200 may be misleading. Fix this separately with an explicit regression test rather than bundling it into the header correction.

## Operational constraints

- Keep production Chrome profile, production launcher/port 9223, production Worker, Render, databases, and external delivery untouched unless separately approved.
- Keep Cian CAPTCHA manual.
- Do not close or redirect any of the user's existing Chrome sessions as part of this report.

 
## Follow-up hardening — unknown main-document status

- Fixed the fallback in `fetch_cian_page()`: if `page.goto()` times out and does not return a main-document response, the loader now passes status `0` (unknown) instead of fabricating HTTP `200`.
- `parse_cian_html()` converts that sentinel into `access=http_error`, so the Worker cannot mistake a manually refreshed document with no captured response for a confirmed HTTP-success listing. A regression assertion covers the navigation-timeout path.
- This is diagnostic correctness, not a proposed fix for the initial ServicePipe challenge. The focused CI suite must pass before considering the change validated.
