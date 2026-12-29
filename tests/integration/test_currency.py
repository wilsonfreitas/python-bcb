"""Integration tests for bcb.currency — require live BCB network access."""

from datetime import date, datetime

import pandas as pd
import pytest
from pytest import mark

from bcb import currency
from bcb.exceptions import BCBAPIError, CurrencyNotFoundError


@pytest.mark.integration
@mark.flaky(max_runs=20, min_passes=1)
def test_currency_codes_cover_more_than_the_ptax_ten():
    codes = set(currency._currency_codes()["symbol"])
    assert {"USD", "EUR", "ZAR", "ARS", "CNY"} <= codes


@pytest.mark.integration
@mark.flaky(max_runs=20, min_passes=1)
def test_currency_get_known_value():
    # Closing rate of 2024-01-02 (recorded in docs/currency.ipynb): USD bid 4.8910.
    df = currency.get("USD", "2024-01-02", "2024-01-02", side="bid")
    assert df.loc[pd.Timestamp("2024-01-02"), "USD"] == pytest.approx(4.8910)


@pytest.mark.integration
@mark.flaky(max_runs=20, min_passes=1)
@pytest.mark.anyio
async def test_currency_async_get_known_value():
    df = await currency.async_get(["USD", "ZZ1"], "2024-01-02", "2024-01-02", "bid")
    assert list(df.columns) == ["USD"]
    assert df.loc[pd.Timestamp("2024-01-02"), "USD"] == pytest.approx(4.8910)


@pytest.mark.integration
@mark.flaky(max_runs=20, min_passes=1)
def test_currency_get_text_is_csv():
    text = currency.get("USD", "2024-01-02", "2024-01-02", output="text")
    assert text.startswith("dataCotacao,")
    assert '"4,891"' in text


@pytest.mark.integration
@mark.flaky(max_runs=20, min_passes=1)
def test_currency_get_weekend_raises():
    with pytest.raises(BCBAPIError, match="no exchange rates"):
        currency.get("USD", "2024-01-06", "2024-01-07")


@pytest.mark.integration
@mark.flaky(max_runs=20, min_passes=1)
def test_currency_get_symbol():
    start_date = datetime.strptime("2020-12-01", "%Y-%m-%d")
    end_date = datetime.strptime("2020-12-05", "%Y-%m-%d")
    x = currency._get_symbol("USD", start_date, end_date)
    assert isinstance(x, pd.DataFrame)
    with pytest.raises(CurrencyNotFoundError):
        currency._get_symbol("ZZ1", start_date, end_date)
    x = currency.get(["USD", "EUR", "ZAR"], start_date, end_date)
    assert list(x.columns) == ["EUR", "USD", "ZAR"]
    with pytest.raises(CurrencyNotFoundError):
        currency.get(["ZZ1", "ZZ2"], start_date, end_date)


@pytest.mark.integration
@mark.flaky(max_runs=20, min_passes=1)
def test_get_valid_currency_list():
    x = currency._get_valid_currency_list(date.today())
    assert x is not None
