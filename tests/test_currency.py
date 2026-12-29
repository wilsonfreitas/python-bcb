import json
import re
from datetime import datetime
from urllib.parse import unquote

import pandas as pd
import pytest

from bcb import currency
from bcb.exceptions import BCBAPIError, CurrencyNotFoundError
from tests.conftest import (
    CURRENCY_LIST_CSV,
    PTAX_EMPTY_JSON,
    PTAX_MOEDA_PAIS_JSON,
    PTAX_MOEDA_PAIS_URL,
    PTAX_RATES_JSON,
    PTAX_SITE_BASE_URL,
    PTAX_SITE_METADATA_URL,
    PTAX_SITE_METADATA_XML,
    PTAX_SITE_ROOT_JSON,
    PTAX_USD_20240102_CSV,
    PTAX_USD_20240102_JSON,
    add_ptax_site_mocks,
    ptax_rate_url,
)

START = datetime(2020, 12, 1)
END = datetime(2020, 12, 7)
USD, EUR = 220, 978

PTAX_CSV_DOWNLOAD_URL = re.compile(r".*www4\.bcb\.gov\.br.*\.csv")


def add_currency_list_mock(httpx_mock):
    httpx_mock.add_response(url=PTAX_CSV_DOWNLOAD_URL, text=CURRENCY_LIST_CSV)


def add_rate_mock(httpx_mock, code=USD, text=PTAX_RATES_JSON):
    httpx_mock.add_response(url=ptax_rate_url(code), text=text)


def rate_requests(httpx_mock):
    return [
        unquote(str(r.url))
        for r in httpx_mock.get_requests()
        if "CotacaoPeridoMoeda(" in str(r.url)
    ]


def rates_df(text):
    """The DataFrame ``EndpointQuery.collect()`` builds from the body."""
    return pd.DataFrame(json.loads(text)["value"])


# ---------------------------------------------------------------------------
# Request: PTAX_Site CotacaoPeridoMoeda, as the "Cotação de moedas" page
# ---------------------------------------------------------------------------


def test_get_requests_cotacao_perido_moeda_with_code_and_dates(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock)
    currency.get("USD", "2026-12-21", "2026-12-23")
    (url,) = rate_requests(httpx_mock)
    assert url.startswith(
        "https://olinda.bcb.gov.br/olinda/servico/PTAX_Site/versao/v1/odata/"
        "CotacaoPeridoMoeda(inicioPeriodo=@inicioPeriodo,fimPeriodo=@fimPeriodo,"
        "codigoMoeda=@codigoMoeda)?"
    )
    assert "@inicioPeriodo='12-21-2026'" in url
    assert "@fimPeriodo='12-23-2026'" in url
    assert url.endswith("@codigoMoeda=220")  # not 220.0: Olinda answers 500
    assert "$format=json" in url


def test_no_legacy_ptax_internet_urls():
    # Issue #94: ptax.bcb.gov.br/ptax_internet now redirects to an HTML page.
    source = open(currency.__file__, encoding="utf-8").read()
    assert "ptax_internet" not in source


# ---------------------------------------------------------------------------
# Service and currency codes: fetched once per session
# ---------------------------------------------------------------------------


def test_service_and_codes_are_fetched_once(httpx_mock):
    add_ptax_site_mocks(httpx_mock)  # root, $metadata, MoedaPais: once
    add_rate_mock(httpx_mock)
    add_rate_mock(httpx_mock, EUR)
    currency.get("USD", START, END)
    currency.get("EUR", START, END)
    assert len(httpx_mock.get_requests()) == 5


def test_currency_codes_one_per_symbol(httpx_mock):
    # MoedaPais has one row per country; MXN and VEF have excluded codes.
    add_ptax_site_mocks(httpx_mock)
    codes = currency._currency_codes()
    assert dict(zip(codes["symbol"], codes["code"], strict=True)) == {
        "USD": 220,
        "EUR": 978,
        "ZAR": 785,
        "MXN": 741,  # the active code, not the excluded 645/646
        "VEF": 26,  # only an excluded code: still used, for its history
    }


def test_clear_cache_drops_service_and_codes(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    codes = currency._currency_codes()
    service = currency._PTAX_SITE
    assert currency._currency_codes() is codes

    currency.clear_cache()
    assert currency._PTAX_SITE is None

    # Built again: the service root and MoedaPais ($metadata stays cached).
    httpx_mock.add_response(url=PTAX_SITE_BASE_URL, text=PTAX_SITE_ROOT_JSON)
    httpx_mock.add_response(url=PTAX_MOEDA_PAIS_URL, text=PTAX_MOEDA_PAIS_JSON)
    assert currency._currency_codes() is not codes
    assert currency._PTAX_SITE is not service


def test_empty_code_list_raises_and_is_not_cached(httpx_mock):
    # The #94 bug: an empty currency table was cached and every symbol failed.
    httpx_mock.add_response(url=PTAX_SITE_BASE_URL, text=PTAX_SITE_ROOT_JSON)
    httpx_mock.add_response(url=PTAX_SITE_METADATA_URL, content=PTAX_SITE_METADATA_XML)
    httpx_mock.add_response(url=PTAX_MOEDA_PAIS_URL, text=PTAX_EMPTY_JSON)
    with pytest.raises(BCBAPIError, match="code list is empty"):
        currency._currency_codes()
    assert currency._DEFAULT_CACHE.get(currency._CacheKey("currency_codes")) is None


# ---------------------------------------------------------------------------
# get_currency_list (master file, unchanged)
# ---------------------------------------------------------------------------


def test_get_currency_list(httpx_mock):
    add_currency_list_mock(httpx_mock)
    df = currency.get_currency_list()
    assert isinstance(df, pd.DataFrame)
    assert "symbol" in df.columns
    assert "USD" in df["symbol"].values
    assert df.loc[df["symbol"] == "USD", "code"].iloc[0] == 61


def test_get_currency_list_cached(httpx_mock):
    add_currency_list_mock(httpx_mock)
    assert currency.get_currency_list() is currency.get_currency_list()


# ---------------------------------------------------------------------------
# _parse_rates
# ---------------------------------------------------------------------------


def test_parse_rates_reads_taxa_compra_and_venda():
    df = currency._parse_rates(rates_df(PTAX_RATES_JSON), "USD")
    assert len(df) == 5
    assert df.index[0] == pd.Timestamp("2020-12-01")
    assert df.index.name == "Date"
    assert df[("USD", "bid")].iloc[0] == pytest.approx(5.0)
    assert df[("USD", "ask")].iloc[0] == pytest.approx(5.1)
    assert df[("USD", "bid")].iloc[4] == pytest.approx(5.04)


def test_parse_rates_real_usd_value():
    # Known value: USD closing on 2024-01-02 was 4.8910 (bid) / 4.8916 (ask).
    df = currency._parse_rates(rates_df(PTAX_USD_20240102_JSON), "USD")
    assert df.loc["2024-01-02", ("USD", "bid")] == 4.8910
    assert df.loc["2024-01-02", ("USD", "ask")] == 4.8916


def test_parse_rates_drops_repeated_days():
    # Real answers for 2019-12-23: USD comes five times, identical; EUR once
    # with its rates and four times with nulls. Either way, keep the rate.
    rows = json.loads(PTAX_RATES_JSON)["value"]
    empty = dict(rows[0], taxaCompra=None, taxaVenda=None)
    for extra in (rows[:1] * 4, [empty] * 4):
        df = currency._parse_rates(pd.DataFrame(rows[:1] + extra + rows[1:]), "USD")
        assert df.index.is_unique
        assert len(df) == 5
        assert df[("USD", "bid")].iloc[0] == pytest.approx(5.0)


def test_parse_rates_only_null_rows_raises():
    rows = [
        dict(r, taxaCompra=None, taxaVenda=None)
        for r in json.loads(PTAX_RATES_JSON)["value"]
    ]
    with pytest.raises(BCBAPIError, match="no exchange rates"):
        currency._parse_rates(pd.DataFrame(rows), "USD")


def test_parse_rates_empty_raises():
    with pytest.raises(BCBAPIError, match="no exchange rates for USD"):
        currency._parse_rates(pd.DataFrame(), "USD")


def test_parse_rates_missing_fields_raises():
    df = pd.DataFrame([{"taxaCompra": 5.0}])
    with pytest.raises(BCBAPIError, match="missing fields"):
        currency._parse_rates(df, "USD")


# ---------------------------------------------------------------------------
# get
# ---------------------------------------------------------------------------


def test_currency_get_usd_and_eur_issue_94(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock)
    add_rate_mock(httpx_mock, EUR)
    df = currency.get(["USD", "EUR"], "2026-12-21", "2026-12-23")
    assert sorted(df.columns) == ["EUR", "USD"]
    assert len(df) == 5


@pytest.mark.parametrize("symbol,code", [("ZAR", 785), ("MXN", 741), ("VEF", 26)])
def test_currency_get_uses_active_or_last_code(httpx_mock, symbol, code):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock, code)
    df = currency.get(symbol, START, END)
    assert list(df.columns) == [symbol]


def test_currency_get_ask(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock)
    df = currency.get("USD", START, END, side="ask")
    assert isinstance(df, pd.DataFrame)
    assert "USD" in df.columns
    assert len(df) == 5
    assert df["USD"].iloc[0] == pytest.approx(5.1)


def test_currency_get_bid(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock)
    df = currency.get("USD", START, END, side="bid")
    assert df["USD"].iloc[0] == pytest.approx(5.0)


def test_currency_get_both_symbol_groupby(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock)
    df = currency.get("USD", START, END, side="both", groupby="symbol")
    assert ("USD", "bid") in df.columns
    assert ("USD", "ask") in df.columns


def test_currency_get_both_side_groupby(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock)
    df = currency.get("USD", START, END, side="both", groupby="side")
    assert ("bid", "USD") in df.columns
    assert ("ask", "USD") in df.columns


def test_currency_get_tidy_ask(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock)

    df = currency.get("USD", START, END, side="ask", tidy=True)

    assert list(df.columns) == ["Date", "symbol", "side", "value"]
    assert df["symbol"].unique().tolist() == ["USD"]
    assert df["side"].unique().tolist() == ["ask"]
    assert len(df) == 5


def test_currency_get_tidy_both_sides(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock)

    df = currency.get("USD", START, END, side="both", tidy=True)

    assert list(df.columns) == ["Date", "symbol", "side", "value"]
    assert set(df["side"]) == {"bid", "ask"}
    assert len(df) == 10


def test_currency_get_invalid_side():
    with pytest.raises(ValueError, match="Unknown side"):
        currency.get("USD", START, END, side="mid")  # type: ignore[arg-type]


def test_currency_get_invalid_groupby():
    with pytest.raises(ValueError, match="Unknown groupby"):
        currency.get(
            "USD",
            START,
            END,
            side="both",
            groupby="market",  # type: ignore[arg-type]
        )


def test_currency_get_invalid_output():
    with pytest.raises(ValueError, match="Unknown output"):
        currency.get("USD", START, END, output="json")  # type: ignore[arg-type]


def test_currency_get_unknown_symbol_raises_without_rate_request(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    with pytest.raises(
        CurrencyNotFoundError, match="No valid currency symbols found: ZZ1"
    ):
        currency.get("ZZ1", START, END)
    assert rate_requests(httpx_mock) == []


def test_currency_get_list_all_unknown_raises(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    with pytest.raises(
        CurrencyNotFoundError, match="No valid currency symbols found: ZZ1, ZZ2"
    ):
        currency.get(["ZZ1", "ZZ2"], START, END)


def test_currency_get_mixed_known_unknown_returns_known(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock)
    df = currency.get(["USD", "ZZ1"], START, END)
    assert list(df.columns) == ["USD"]


def test_currency_get_period_without_rates_raises(httpx_mock):
    """A weekend: known symbol, empty answer. Raised, as in 0.5.x."""
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock, text=PTAX_EMPTY_JSON)
    with pytest.raises(BCBAPIError, match="no exchange rates for USD"):
        currency.get("USD", "2024-01-06", "2024-01-07")


# ---------------------------------------------------------------------------
# output="text" — raw CSV of the service
# ---------------------------------------------------------------------------


def test_currency_get_output_text_single_returns_csv(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock, text=PTAX_USD_20240102_CSV)
    result = currency.get("USD", "2024-01-02", "2024-01-03", output="text")
    assert result == PTAX_USD_20240102_CSV
    assert "$format=text/csv" in rate_requests(httpx_mock)[0]


def test_currency_get_tidy_ignores_text_output(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock, text=PTAX_USD_20240102_CSV)
    result = currency.get("USD", START, END, output="text", tidy=True)
    assert isinstance(result, str)


def test_currency_get_output_text_multi_returns_dict(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock, text=PTAX_USD_20240102_CSV)
    result = currency.get(["USD", "ZZ1"], START, END, output="text")
    assert list(result) == ["USD"]
    assert result["USD"] == PTAX_USD_20240102_CSV


def test_currency_get_output_text_unknown_raises(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    with pytest.raises(
        CurrencyNotFoundError, match="No valid currency symbols found: ZZ1"
    ):
        currency.get("ZZ1", START, END, output="text")


def test_currency_get_output_dataframe_is_default(httpx_mock):
    add_ptax_site_mocks(httpx_mock)
    add_rate_mock(httpx_mock)
    assert isinstance(currency.get("USD", START, END), pd.DataFrame)
