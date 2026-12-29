"""Negative test cases for bcb.currency module.

Tests for error handling, malformed data, and edge cases.
"""

import re
from datetime import date, datetime, timedelta

import httpx
import pandas as pd
import pytest

from bcb import currency
from bcb.exceptions import BCBAPIError, CurrencyNotFoundError, ODataError
from tests.conftest import (
    PTAX_EMPTY_JSON,
    PTAX_MOEDA_PAIS_URL,
    PTAX_RATE_URL,
    PTAX_RATES_JSON,
    PTAX_SITE_BASE_URL,
    PTAX_SITE_METADATA_URL,
    PTAX_SITE_METADATA_XML,
    PTAX_SITE_ROOT_JSON,
    add_ptax_site_mocks,
    ptax_rate_url,
)

START = datetime(2020, 12, 1)
END = datetime(2020, 12, 7)

PTAX_CSV_DOWNLOAD_URL = re.compile(r".*www4\.bcb\.gov\.br.*\.csv")
HTML_PAGE = "<!DOCTYPE html><html><body>Cotações</body></html>"


def add_rate_mock(httpx_mock, code=220, **kwargs):
    kwargs.setdefault("text", PTAX_RATES_JSON)
    httpx_mock.add_response(url=ptax_rate_url(code), **kwargs)


# ---------------------------------------------------------------------------
# Service setup errors (service root / $metadata / MoedaPais)
# ---------------------------------------------------------------------------


def test_service_root_error_raises_odata_error(httpx_mock):
    httpx_mock.add_response(url=PTAX_SITE_BASE_URL, status_code=500)
    with pytest.raises(ODataError):
        currency.get("USD", START, END)


def test_service_root_html_page_raises(httpx_mock):
    # What the legacy PTAX pages return now: a 200 HTML page after a redirect.
    httpx_mock.add_response(url=PTAX_SITE_BASE_URL, text=HTML_PAGE)
    with pytest.raises(ODataError, match="invalid JSON"):
        currency.get("USD", START, END)
    assert currency._PTAX_SITE is None  # a failed setup is not kept


@pytest.mark.parametrize("status", [404, 429, 500])
def test_code_list_http_error_raises_and_is_not_cached(httpx_mock, status):
    httpx_mock.add_response(url=PTAX_SITE_BASE_URL, text=PTAX_SITE_ROOT_JSON)
    httpx_mock.add_response(url=PTAX_SITE_METADATA_URL, content=PTAX_SITE_METADATA_XML)
    httpx_mock.add_response(url=PTAX_MOEDA_PAIS_URL, status_code=status)
    with pytest.raises(ODataError):
        currency.get("USD", START, END)
    assert currency._DEFAULT_CACHE.get(currency._CacheKey("currency_codes")) is None


def test_code_list_without_expected_fields_raises(httpx_mock):
    httpx_mock.add_response(url=PTAX_SITE_BASE_URL, text=PTAX_SITE_ROOT_JSON)
    httpx_mock.add_response(url=PTAX_SITE_METADATA_URL, content=PTAX_SITE_METADATA_XML)
    httpx_mock.add_response(url=PTAX_MOEDA_PAIS_URL, text='{"value": [{"x": 1}]}')
    with pytest.raises(BCBAPIError, match="code list is empty"):
        currency.get("USD", START, END)


# ---------------------------------------------------------------------------
# API response errors: rates
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("status", [404, 429, 500])
def test_get_symbol_http_error_raises_odata_error(httpx_mock, status):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock, text="", status_code=status)
    with pytest.raises(ODataError):
        currency._get_symbol("USD", START, END)


def test_get_symbol_timeout_error_raises(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    httpx_mock.add_exception(httpx.TimeoutException("timed out"), url=PTAX_RATE_URL)
    with pytest.raises(ODataError, match="CotacaoPeridoMoeda"):
        currency._get_symbol("USD", START, END)


def test_get_html_page_raises(httpx_mock):
    """An HTML page (e.g. after a redirect) is an error, never parsed as data."""
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock, text=HTML_PAGE, headers={"Content-Type": "text/html"})
    with pytest.raises(ODataError, match="invalid JSON"):
        currency.get("USD", START, END)


def test_get_text_html_page_raises(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock, text=HTML_PAGE, headers={"Content-Type": "text/html"})
    with pytest.raises(BCBAPIError, match="not CSV"):
        currency.get("USD", START, END, output="text")


def test_get_text_period_without_rates_raises(httpx_mock):
    from tests.conftest import PTAX_CSV_HEADER

    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock, text=PTAX_CSV_HEADER)
    with pytest.raises(BCBAPIError, match="no exchange rates for USD"):
        currency.get("USD", START, END, output="text")


def test_get_http_error_is_not_skipped_in_a_list(httpx_mock):
    """Only an unknown symbol is skipped; a server error stops the whole call."""
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock)
    add_rate_mock(httpx_mock, 978, text="", status_code=500)
    with pytest.raises(ODataError):
        currency.get(["USD", "EUR"], START, END)


def test_get_period_without_rates_is_not_skipped_in_a_list(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock)
    add_rate_mock(httpx_mock, 978, text=PTAX_EMPTY_JSON)
    with pytest.raises(BCBAPIError, match="no exchange rates for EUR"):
        currency.get(["USD", "EUR"], START, END)


# ---------------------------------------------------------------------------
# Malformed data
# ---------------------------------------------------------------------------


def test_get_symbol_empty_response_body_raises(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock, text="")
    with pytest.raises(ODataError, match="invalid JSON"):
        currency._get_symbol("USD", START, END)


def test_get_symbol_without_value_list_raises(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock, text='{"error": "x"}')
    with pytest.raises(ODataError, match="value"):
        currency._get_symbol("USD", START, END)


# ---------------------------------------------------------------------------
# Invalid input handling
# ---------------------------------------------------------------------------


def test_get_empty_symbol_list_raises(httpx_mock):
    """Test that empty symbol list raises an error."""
    with pytest.raises(ValueError, match="At least one currency symbol"):
        currency.get([], START, END)


def test_get_blank_symbol_raises():
    """Blank currency symbols fail before HTTP requests."""
    with pytest.raises(ValueError, match="non-empty"):
        currency.get("", START, END)


def test_get_invalid_date_input_raises():
    """Test that invalid date input is handled properly."""
    # Invalid date format should raise ValueError (from Date class)
    with pytest.raises(ValueError):
        currency.get("USD", "invalid-date", END)


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


def test_get_all_symbols_not_found_raises(httpx_mock):
    """Requesting only symbols missing from MoedaPais raises."""
    add_ptax_site_mocks(httpx_mock)
    with pytest.raises(CurrencyNotFoundError):
        currency.get(["ZZ1", "ZZ2"], START, END)


def test_get_mixed_valid_invalid_symbols(httpx_mock):
    """A mix of valid and invalid symbols returns only the valid ones."""
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock)
    df = currency.get(["USD", "ZZ1"], START, END)
    assert "USD" in df.columns.get_level_values(0)
    assert "ZZ1" not in df.columns.get_level_values(0)


# ---------------------------------------------------------------------------
# Currency list download: roll back, retries and limits
# ---------------------------------------------------------------------------


def _csv_dates(httpx_mock):
    """Dates (YYYYMMDD) of the currency list files that were requested."""
    return [
        re.search(r"M(\d{8})\.csv", str(r.url)).group(1)
        for r in httpx_mock.get_requests()
    ]


def test_currency_list_rolls_back_to_previous_day_when_missing(httpx_mock):
    from tests.conftest import CURRENCY_LIST_CSV

    httpx_mock.add_response(url=PTAX_CSV_DOWNLOAD_URL, status_code=404)
    httpx_mock.add_response(url=PTAX_CSV_DOWNLOAD_URL, text=CURRENCY_LIST_CSV)

    res = currency._get_valid_currency_list(date.today())

    assert res.status_code == 200
    today, yesterday = date.today(), date.today() - timedelta(1)
    assert _csv_dates(httpx_mock) == [f"{today:%Y%m%d}", f"{yesterday:%Y%m%d}"]


def test_currency_list_retries_same_day_after_connection_error(httpx_mock):
    from tests.conftest import CURRENCY_LIST_CSV

    httpx_mock.add_exception(httpx.ConnectError("down"), url=PTAX_CSV_DOWNLOAD_URL)
    httpx_mock.add_response(url=PTAX_CSV_DOWNLOAD_URL, text=CURRENCY_LIST_CSV)

    res = currency._get_valid_currency_list(date.today())

    assert res.status_code == 200
    assert len(set(_csv_dates(httpx_mock))) == 1  # same date, two attempts


def test_currency_list_gives_up_after_repeated_connection_errors(httpx_mock):
    httpx_mock.add_exception(
        httpx.ConnectError("down"), url=PTAX_CSV_DOWNLOAD_URL, is_reusable=True
    )

    with pytest.raises(BCBAPIError, match="Currency list"):
        currency._get_valid_currency_list(date.today())

    assert len(httpx_mock.get_requests()) == 4  # first try + 3 retries


def test_currency_list_server_error_raises_without_rollback(httpx_mock):
    httpx_mock.add_response(url=PTAX_CSV_DOWNLOAD_URL, status_code=503)

    with pytest.raises(BCBAPIError, match="Currency list"):
        currency._get_valid_currency_list(date.today())

    assert len(httpx_mock.get_requests()) == 1


def test_currency_list_stops_after_max_rollback(httpx_mock):
    with pytest.raises(BCBAPIError, match="last 2 days") as exc:
        currency._get_valid_currency_list(date.today() - timedelta(3), max_rollback=2)

    assert exc.value.status_code == 503
    assert httpx_mock.get_requests() == []


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def test_tidy_df_with_no_matching_side_returns_empty_frame():
    df = pd.DataFrame(
        {("USD", "bid"): [5.0]},
        index=pd.DatetimeIndex(["2020-12-01"], name="Date"),
    )
    df.columns = pd.MultiIndex.from_tuples(df.columns)

    tidy = currency._tidy_df(df, "ask")

    assert tidy.empty
    assert list(tidy.columns) == ["Date", "symbol", "side", "value"]


def test_cache_key_repr():
    assert repr(currency._CacheKey(type="currency_list")) == (
        "CacheKey(type='currency_list')"
    )
