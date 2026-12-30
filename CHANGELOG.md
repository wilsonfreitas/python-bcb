# Changelog

## [Unreleased]

### Fixed
- Requests that BCB's firewall rejects are now reported as `BCBAPIBlockedError`. The rejection is an HTML page titled "Request Rejected" served with status 200, so it passed the status check and reached the parsers: `sgs.get_json()` returned the page as if it were the series JSON. `raise_for_status()` now checks the body before a 200 is accepted, and the SGS fetch path checks it before parsing. `with_retry` retries the new error, because a block is often temporary. (#88)
- `currency.get` and `currency.async_get` raised `CurrencyNotFoundError` for every symbol, USD and EUR included, since 12/2026: the legacy PTAX pages (`ptax.bcb.gov.br/ptax_internet/...`) now redirect to an HTML page on bcb.gov.br, the currency id list came back empty and the empty list was cached for the session. Rates now come from the service behind the "Cotação de moedas" tab of https://www.bcb.gov.br/estabilidadefinanceira/cotacoesmoedas: the OData service `PTAX_Site` on olinda.bcb.gov.br (`CotacaoPeridoMoeda`, one closing rate per day, `bid` = `taxaCompra`, `ask` = `taxaVenda`). The symbol is mapped to the BCB currency code with `MoedaPais` (the active code, or else the most recently excluded one, so retired currencies such as VEF keep their history). The values are the same as before (the series in `docs/currency.ipynb`, USD/EUR 2000–2021 included, are unchanged), and all ~160 currencies of the page are served. Days the service repeats (USD and EUR on 2019-11-12 and 2019-12-23, some rows with nulls) give one row with the rate. An empty code list is never cached. (#94)
- OData function parameters of type `Edm.Decimal` were sent as `220.0`; whole numbers are now sent as `220`. Olinda answers 500 to `220.0` (`PTAX_Site`). (#94)

### Changed
- `currency.get` fetches the `PTAX_Site` service root, `$metadata` and `MoedaPais` once per session (three requests on the first call); `clear_cache()` drops them. `async_get` loads them in a worker thread, so the event loop is not blocked. (#94)
- `output="text"` returns the service's CSV (`dataCotacao,paridadeCompra,paridadeVenda,taxaCompra,taxaVenda,pmFixing,codigoMoeda,tipoMoeda`, decimal comma) instead of the old 8-column PTAX CSV. (#94)
- HTTP errors and invalid JSON of the currency requests now raise `ODataError`, like the other OData APIs, instead of `BCBAPIError` / `BCBRateLimitError`. Both derive from `BCBError`. A period without rates (a weekend, for example) still raises `BCBAPIError`, and an unknown symbol `CurrencyNotFoundError`. (#94)

## [0.5.1] - 2026-12-17

### Fixed
- All OData APIs (`PTAX`, `Expectativas`, ...) failed with a DNS error since 12–13/12/2026: Olinda's service root now puts an internal host (`was-p.bcnet.bcb.gov.br`) in `@odata.context`. The `$metadata` URL is now built from the service root (`<root>/$metadata`), as the OData standard defines, and `@odata.context` is ignored. This also makes `ODataAPI` work with the new SGS OData service (`https://www3.bcb.gov.br/sgspub/rest/odata/`), which returns a relative `"$metadata"`. (#91, #92)
- OData metadata with a simple entity set name in `FunctionImport` (`EntitySet="_CotacaoMoedaDia"`, used by Olinda since 12/2026) raised `ODataError`; both simple and qualified names are now accepted. (#91)

## [0.5.0] - 2026-11-28

### Breaking changes
- SGS series that return a period (TR 226, TBF 253, ...) are now indexed by `(Date, enddate)`, and the raw `dataFim` column is gone. Mixing them with series without an end date in the wide output raises `ValueError`; use `tidy=True` or `multi=False`. (#75, #83)
- `Endpoint.get()`/`async_get()` raise `TypeError` for a positional argument that is not a filter, orderby or property. Before, it was silently ignored and the whole dataset was returned. (#82)

### Changed
- Test coverage raised to 99.9% (every module ≥ 99%) with branch coverage on; CI now fails below 90% (`branch = true`, `fail_under = 90`). Duplicated sync/async code now shares one helper each (`EndpointQuery.collect`/`async_collect`, `Endpoint.get`/`async_get`, OData query string, currency result shaping), and unreachable branches were removed. (#82)
- `Endpoint.get()`/`async_get()` raise `TypeError` for a positional argument that is not a filter, orderby or property, instead of silently ignoring it. (#82)
- Documentation moved from Sphinx to MkDocs (Material theme, mkdocstrings for the API reference). Pages with examples are Jupyter notebooks saved with their output, so building the docs no longer calls the BCB APIs and an API outage can no longer break the build. Page URLs (`sgs.html`, `currency.html`, ...) are unchanged. The `docs` dependency group now has `mkdocs-material`, `mkdocstrings[python]` and `mkdocs-jupyter` instead of Sphinx. (#80)

### Added
- SGS queries longer than 10 years are now split into windows of up to 10 years and joined, so daily series no longer fail with the API's 10-year limit. Applies to `get`, `get_json`, `async_get` and `async_get_json`; `last=N` is unchanged. Windows with no data (e.g. before the series starts) are skipped. (#76)

### Fixed
- `Endpoint.get()`/`async_get()` silently dropped a combined filter passed positionally, e.g. `ep.get((ep.A > 1) & (ep.B == 'x'))`, and downloaded the whole dataset. (#82)
- OData `Edm.Date` filters with `pd.NaT` raised a raw `ValueError`; they now raise `ODataError`. (#82)
- `currency.get` crashed with `AttributeError` when BCB returned an empty HTML page; it now raises `BCBAPIError`. (#82)
- SGS series that return a period (e.g. TR 226, TBF 253) no longer produce duplicate `dataFim` string columns. A start date can repeat with different end dates, so these series are now indexed by `(Date, enddate)` (both datetime), and several of them line up on the exact period. Mixing them with series without an end date in the wide output raises `ValueError`; use `tidy=True` (adds an `enddate` column, `NaT` for the others) or `multi=False`. Applies to `get` and `async_get`. (#75, #83)
- Queries split into 10-year windows no longer drop period-series rows that share a start date: repeated rows are now detected by `(data, dataFim)`. (#83)

## [0.4.2] - 2026-11-22

### Added
- `BaseODataAPI` and `ODataAPI` accept a `parameter_formatters` argument, so `ODataAPI(url)` users can set how function import parameters are formatted without writing a subclass. Instance formatters are merged on top of the class `PARAMETER_FORMATTERS`: `PTAX()` keeps its date formatters, and callers can add to or override them for one instance only. Thanks @jackiectl2. (#70, #74)

### Changed
- Improved the PyPI project page: added license metadata (`MIT`), keywords, classifiers and project links (documentation, repository, issues, changelog), and made the README examples link absolute so it works on PyPI. (#67)

## [0.4.1] - 2026-10-23

### Fixed
- PTAX date parameters (`dataCotacao`, `dataInicial`, `dataInicialCotacao`, `dataFinalCotacao`) are now sent as `MM-DD-YYYY`. The `M/D/YYYY` format introduced in 0.4.0 made the PTAX service return empty results. (#69)

### Changed
- Updated vulnerable transitive dependencies in `uv.lock`. (#68)

## [0.4.0] - 2026-06-15

### Added
- Added `tidy=True` to `sgs.get()`, `sgs.async_get()`, `currency.get()`, and `currency.async_get()` for long-form DataFrame output. SGS tidy output uses `Date`, `series`, and `value`; currency tidy output uses `Date`, `symbol`, `side`, and `value`. The default wide DataFrame output and `output="text"` behavior are unchanged.
- Added per-call `timeout` support across SGS, currency, and OData APIs, including sync and async paths, so slow calls can override the shared HTTP client timeout without changing global defaults.
- Added explicit OR composition for OData filters with the `|` operator, including nested combinations with `&`.
- Added retry handling for transient SGS request failures.

### Changed
- Improved OData `describe()` output: detailed endpoint information is now shown by default, while `describe(full=False)` keeps the compact endpoint summary.
- PTAX date parameters now accept ISO date strings, `datetime.date`, `datetime.datetime`, and `pandas.Timestamp`; generalized inputs are converted to the PTAX service format `M/D/YYYY`.
- Strengthened public API validation, OData literal serialization, HTTP error mapping, currency response parsing, and async currency missing-symbol behavior.

### Fixed
- Fixed documentation drift around async client shutdown, timeout usage, raw text output, PTAX date parameters, and tidy DataFrame schemas.
- Fixed brittle currency integration expectations for missing symbols.

## [0.3.6] - 2026-03-26

### Added
- **Async API Support** — All modules now have async counterparts: `sgs.async_get()`, `sgs.async_get_json()`, `currency.async_get()`, `ODataQuery.async_text()`, `ODataQuery.async_collect()`, `Endpoint.async_get()` for concurrent data fetching with `asyncio.gather()`
- **Logging Infrastructure** — Debug-level logging for all HTTP requests/responses (URL, status, response length) and warning-level logging for connection retry attempts across currency, sgs, and odata modules
- **Comprehensive Test Coverage** — Added 36 new tests: 12 negative tests for currency API (404/429/500 errors, malformed CSV), 15 negative tests for SGS API (malformed JSON, invalid inputs), 9 async tests; total 103 unit tests with proper mock isolation
- **Example Scripts** — Added `examples/` directory with 4 comprehensive usage examples: SGS time series, currency exchange rates, OData queries with filters/sorting, and async API usage (all translated to Portuguese)
- **Async Documentation** — New `docs/async.rst` with comprehensive guide to async APIs, examples with `asyncio.gather()`, performance comparisons, and semaphore patterns
- **Portuguese Documentation** — Translated README.md and all example scripts to Portuguese (docstrings and comments)
- **Enhanced Documentation** — Added "Which Module to Use?" decision table and FAQ section to README covering module differences, data coverage, async usage, error handling, logging setup, caching, and long-running applications
- **Factory Functions** in tests/conftest.py — Parameterizable mock data generators: `make_currency_id_list_html()`, `make_currency_list_csv()`, `make_currency_rate_csv()`, `make_sgs_response()`, `make_odata_metadata_xml()`, `make_odata_query_response()`
- **Cache Clearing Fixtures** — Added automatic OData metadata cache clearing between tests to prevent pytest-httpx mock assertion errors
- **Sidebar Navigation** — Configured Furo theme with global sidebar navigation appearing on all documentation pages

### Changed
- **Exception Handling** — Updated `bcb/currency.py` `get()` function to wrap `_get_symbol()` calls in try-except, allowing skipping of missing currencies while maintaining fail-fast for internal errors (per Phase 2 architecture)
- **Test Organization** — Added `clear_odata_cache` fixture for proper test isolation; fixed `test_clear_cache` to use new `_ThreadSafeCache` API; renamed `test_get_symbol_unknown_currency_returns_none` to `test_get_symbol_unknown_currency_raises` to match fail-fast semantics
- **Cache Management** — Added explicit `_CacheKey` namedtuple for structured cache keys in currency module; enhanced thread-safe cache with clear, get, set operations

### Fixed
- **Cache State Issues** — Resolved pytest-httpx unused mock assertions by implementing `clear_odata_cache` fixture that clears global `_METADATA_CACHE` between tests
- **Test Failures** — Fixed 2 failing tests (`test_clear_cache`, `test_get_symbol_unknown_currency_returns_none`) to work with Phase 2 architecture changes and Phase 3 cache refactor
- **Example API Constraints** — Updated examples to respect API limits: `last=20` (not 30) for SGS; fixed OData filter syntax and `select()` variadic arguments

## [0.3.5] - 2026-02-27
- Added `output="text"` parameter to `sgs.get()`, `currency.get()`, `EndpointQuery.collect()`, and `Endpoint.get()` — returns raw API response text (JSON for SGS and OData, CSV for currency) instead of a DataFrame; multi-code/symbol calls return `dict[key, str]`; default behavior unchanged
- Migrated from Poetry to uv for package management (PEP 621 + hatchling build backend)
- Replaced `black` and `pycodestyle` with `ruff` for linting and formatting

## [0.3.4] - 2026-02-25
- Replaced `requests` with `httpx` as the sole HTTP client across all modules
- Added custom exceptions: `BCBError`, `BCBAPIError`, `CurrencyNotFoundError`, `SGSError`, `ODataError`
- Added full type annotations with `mypy --strict` compliance
- Added `DATE_COLUMNS` class attribute to `BaseODataAPI` for configurable date column detection
- Renamed internal `CACHE` to `_CACHE` in `currency` module; added `currency.clear_cache()`
- Overhauled test suite with mocked HTTP unit tests and a separate `tests/integration/` layer
- Added CI/CD workflows: test matrix (Python 3.10–3.12), lint (black + mypy), Sphinx docs build
- Fixed Sphinx docs build: updated `taxajuros` example to match BCB API rename of `'Cheque especial - Pré-fixado'` → `'Cheque especial - Prefixado'`

## [0.3.3] - 2025-04-21
- Improved error handling in SGS API
- Added type hints to the bcb.sgs and sgs.currency modules
- Added function sgs.get_json to retrieve raw JSON data returned from SGS API

## [0.3.2] - 2025-03-01
- Poetry lock file updated
- Replaced http with https in SGS URL

## [0.3.1] - 2024-12-24
- Add Regional economy series support (tks @anapaulagomes)

## [0.3.0] - 2024-06-12
- Dependencies updated

## [0.2.0] - 2023-07-22
- Date columns of some OData API endpoints are now formatted in the returned Dataframe (Issue #3)
- New methods ODataQuery.raw and ODataQuery.text

## [0.1.9] - 2023-06-26
- Created class bcb.ODataAPI to directly wrap OData APIs
- Updated documentation
- Updated pyproject.toml

## [0.1.8] - 2022-09-10
- Updated documentation
- Migrated to poetry

## [0.1.7] - 2022-01-22
- Added httpx to install_requirements
- Updated docs
- sgs.TaxaJuros upgraded to v2

## [0.1.6] - 2022-01-16
- Updated README
- Updated requirements files including `httpx`
- Added `autosummary_generate` to sphinx conf.py


## [0.1.5] - 2022-01-16
- Implemented the definetive wraper for OData APIs.
  - A few APIs have been unlocked: Expectativas, PTAX, taxaJuros, MercadoImobiliario, SPI
- Updated documentation

## [0.1.4] - 2021-12-27
- Changed arguments start_date and end_date to start and end to bring conformity with commom python data libraries like Quandl and pandas-datareader, for example.
- bcb.currency.get multi argument, which refers to multivariate time series returned (defaults to True)
- bcb.sgs.get groupby argument
- Sphinx docs implemented

## [0.1.3] - 2021-04-14
- BUG fix in get_valid_currency_list: recurrent ConnectionError
- Added side and group_by arguments to currency.get function
- New notebooks with examples
- Added join argument to sgs.get function

## [0.1.2] - 2021-01-25
- New sgs module downloads time series from SGS BACEN's site
- Notebooks created to show a few examples
- Date class moved to utils module

## [0.1.1] - 2021-01-16

- Bug fixes

## [0.1.0] - 2021-01-16

- First commit
- currency module downloads currency rates quoted in Brazilian Real (BRL)
