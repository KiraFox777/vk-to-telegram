# Avito/Cian district resolver decoupling — 2026-12-04

## Goal

Remove the import-time dependency of `avito_parser.py` and `cian_parser.py` on `youla_parser.py` for district resolution, while preserving the existing address parsing and district precedence behavior.

## Implementation

- Added `district_resolver.py` and moved the legacy `get_district_by_address` algorithm into it.
- Kept the legacy function body and rule order. The resolver still applies:
  1. address normalization and street/house extraction;
  2. explicit street/house rules;
  3. curated exact-address mapping;
  4. learned exact-address correction, with protected house-rule recheck;
  5. curated street mapping;
  6. full-street fallback in the address map;
  7. numbered-passage fallback to the base street;
  8. learned street rule as the final fallback.
- Static JSON mappings are loaded lazily on the first non-empty address resolution.
- Added `district_rule_keys.py` for pure normalization shared by the resolver and `district_learning.py`. The resolver does not import `district_learning.py` or the database layer.
- Updated Avito and Cian to import `get_district_by_address` from `district_resolver.py`.
- Kept Youla's public `get_district_by_address` and `set_learned_district_rules` interfaces as compatibility wrappers. The setter updates both the legacy Youla snapshot and the shared resolver snapshot. The wrapper passes the current Youla snapshot explicitly so existing tests that monkeypatch `youla_parser._LEARNED_DISTRICT_RULES` remain valid.

## Regression coverage

Added `tests/test_district_resolver.py` for:
- curated exact-address precedence;
- special street/house rule precedence;
- learned exact-address fallback;
- ensuring Avito and Cian no longer import district logic from Youla.

Existing district-learning tests continue to exercise the legacy Youla wrapper and its monkeypatched learned-rule state.

## Validation

- GitHub Actions workflow: [Python tests #47338917703](https://github.com/KiraFox777/vk-to-telegram/actions/runs/47338917703) — **success**.
- The workflow's test step and application/database compilation step both completed successfully.
- Local Windows test suite has not yet been run by the user.
- No Render service, Worker, database, Chrome/Playwright, Avito, Cian, or external API was started or contacted as part of this code change.

## Git state

- Base: `feature/postgres-foundation` at `fa530dee466157961d204d7543984e83a4c76de9`.
- Working branch: `feature/avito-parser-decoupling-20261204-clean`.
- Implementation commit: `1866be99a13d8d826cd200579cde30a2c8c29255`.
- Documentation commit follows the implementation commit on the same branch.

## Remaining scoped work

1. Remove the hard-coded Windows Chrome executable path from `avito_parser_playwright.py`.
2. Make Avito HTML/screenshot diagnostics opt-in or direct them to an explicit diagnostic directory.
3. Add synthetic HTML fixtures and tests for Avito extraction without Chrome or network access.
