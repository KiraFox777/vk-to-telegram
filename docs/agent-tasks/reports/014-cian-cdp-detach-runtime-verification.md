# Task 014 — Cian CDP detach runtime verification report

**Result: PASS for the tested Playwright-client detach scenario.**

## Environment and preconditions

- User confirmed before launch that all Chrome windows using `D:\\БОТ\\CianParserProfile` had been closed normally.
- The dedicated profile directory existed.
- Before launch, no Cian-profile Chrome process was found and TCP port 9223 was free.
- Chrome executable was found at the expected installation path.
- No Worker, parser, listing URL, external website, Telegram/VK, database, Render, or deployment was used.
- The existing Task 009 tests and compile check were not repeated.

## Launcher execution

- The repository launcher initially failed because the batch/PowerShell command path rendered the Cyrillic profile directory as question marks.
- The local, untracked working-copy launcher was then temporarily rewritten to construct the profile path from Unicode character codes. No repository source file was committed or changed by this report.
- On execution, the launcher printed `ERROR: Could not start Cian Chrome`; however, subsequent process, listener, and CDP checks proved that Chrome had in fact started. The error was caused by the launcher's post-start `$LASTEXITCODE` check, which treated the unset value as a failure. This is a launcher reporting defect and should be corrected separately.
- The local launcher workaround is untracked and must not be treated as a repository fix.

## Runtime observations

| Check | Observed result |
|---|---|
| Chrome PID before launch | No Cian-profile Chrome process found |
| Chrome PID after launch | `24320` |
| Process command line contains Cian profile | Yes |
| Listener | `127.0.0.1:9223`, owned by PID `24320` |
| CDP Browser | `Chrome/157.0.8103.39` |
| CDP Protocol-Version | `1.3` |
| Manual pre-existing tab | `about:blank` |
| Playwright test page | Created as `about:blank`, then closed |
| Playwright client | `playwright.stop()` completed |
| Chrome after client stop | PID `24320` still running |
| CDP after client stop | Endpoint still responded |
| Manual tab after client stop | Still present as `about:blank` |

The post-detach read-only `/json/list` response contained the user's `about:blank` page and a Chrome browser UI target. No sensitive URLs or WebSocket debugger URL were printed.

The test script did not call `browser.close()` or `context.close()`. It closed only the page it created and then stopped the local Playwright client.

## Deviations and unperformed checks

- The committed launcher could not launch the Cyrillic profile path as-is. A temporary local workaround was used solely to complete this browser-lifecycle experiment. The launcher needs a separate repository-level fix and verification.
- The launch command reported an error despite successful Chrome startup; this false-negative is recorded above.
- The original number of tabs was not recorded before the test.
- The post-detach page listing was performed with the local read-only HTTP CDP endpoint `/json/list`; a second Playwright client reconnect for read-only listing was not performed.
- No attempt was made to close Chrome. The Chrome window was intentionally left open.

## Conclusion

**The runtime detach behavior passed:** in this controlled Windows test, stopping the Playwright client after `connect_over_cdp()` did not terminate the dedicated Chrome process, did not close the pre-existing manual `about:blank` tab, and did not disable the local CDP endpoint.

This result supports the tested detach scenario only. It does not validate the committed launcher, parser behavior, or every Chrome/Playwright version combination.
