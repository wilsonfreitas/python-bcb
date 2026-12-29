from __future__ import annotations

import asyncio
import logging
import threading
from datetime import date, timedelta
from io import StringIO
from typing import Dict, List, Literal, NamedTuple, NoReturn, Union, cast, overload

import httpx
import pandas as pd

from bcb.http import (
    RequestTimeout,
    get_client,
    raise_for_request_error,
    raise_for_status,
    timeout_kwargs,
)
from bcb.exceptions import BCBAPIError, CurrencyNotFoundError
from bcb.odata.api import EndpointQuery, ODataAPI, _format_ptax_date_parameter
from bcb.utils import Date, DateInput

logger = logging.getLogger(__name__)

"""
O módulo :py:mod:`bcb.currency` consulta as cotações de fechamento do conversor
de moedas do BCB (aba "Cotação de moedas" de
https://www.bcb.gov.br/estabilidadefinanceira/cotacoesmoedas), que usa o serviço
OData ``PTAX_Site`` do Olinda.
"""

# The service behind the "Cotação de moedas" tab of
# https://www.bcb.gov.br/estabilidadefinanceira/cotacoesmoedas (not the public PTAX one).
_PTAX_SITE_URL = "https://olinda.bcb.gov.br/olinda/servico/PTAX_Site/versao/v1/odata/"
_RATE_FIELDS = ("dataCotacao", "taxaCompra", "taxaVenda")
_CSV_HEADER = "dataCotacao,"
_PTAX_SITE: ODataAPI | None = None


def _ptax_site(timeout: RequestTimeout = None) -> ODataAPI:
    """The ``PTAX_Site`` OData service, built once per session.

    Building it fetches the service root and ``$metadata`` (two requests);
    :func:`clear_cache` drops it so the next call builds it again.
    """
    global _PTAX_SITE
    if _PTAX_SITE is None:
        api = ODataAPI(
            _PTAX_SITE_URL,
            timeout=timeout,
            parameter_formatters={
                "inicioPeriodo": _format_ptax_date_parameter,  # MM-DD-YYYY
                "fimPeriodo": _format_ptax_date_parameter,
            },
        )
        # The caller's timeout is for this setup only; each query passes its own.
        api._timeout = None
        _PTAX_SITE = api
    return _PTAX_SITE


def _no_rates(symbol: str) -> BCBAPIError:
    return BCBAPIError(
        f"BCB API returned no exchange rates for {symbol} in the requested period",
        status_code=400,
    )


class _CacheKey(NamedTuple):
    """Structured cache key for currency module.

    Attributes
    ----------
    type : str
        Cache type: "currency_id_list" or "currency_list"
    """

    type: str

    def __repr__(self) -> str:
        return f"CacheKey(type={self.type!r})"


class _ThreadSafeCache:
    """Thread-safe cache wrapper for currency data.

    Parameters
    ----------
    initial_data : dict, optional
        Initial cache data (default: empty)
    """

    def __init__(self, initial_data: dict[_CacheKey, pd.DataFrame] | None = None):
        self._lock = threading.RLock()
        self._data: dict[_CacheKey, pd.DataFrame] = initial_data or {}

    def get(self, key: _CacheKey) -> pd.DataFrame | None:
        """Get value from cache.

        Parameters
        ----------
        key : _CacheKey
            Cache key

        Returns
        -------
        pd.DataFrame | None
            Cached DataFrame or None if not found
        """
        with self._lock:
            return self._data.get(key)

    def set(self, key: _CacheKey, value: pd.DataFrame) -> None:
        """Set value in cache.

        Parameters
        ----------
        key : _CacheKey
            Cache key
        value : pd.DataFrame
            DataFrame to cache
        """
        with self._lock:
            self._data[key] = value

    def clear(self) -> None:
        """Clear all cache entries."""
        with self._lock:
            self._data.clear()


# Default module-level cache instance
_DEFAULT_CACHE = _ThreadSafeCache()


def clear_cache(cache: _ThreadSafeCache | None = None) -> None:
    """Clear the module-level session cache.

    :func:`get` keeps the ``PTAX_Site`` OData service (service root and
    ``$metadata``) and its currency code table, and :func:`get_currency_list`
    keeps the full currency master table for the duration of the Python session so that repeated
    calls do not make redundant HTTP requests.  Call this
    function to force a fresh fetch on the next request (useful in tests or
    long-running scripts where the master data may have changed).

    Parameters
    ----------
    cache : _ThreadSafeCache, optional
        Cache instance to clear. If None, uses module-level default.
    """
    global _PTAX_SITE
    _PTAX_SITE = None
    (cache or _DEFAULT_CACHE).clear()


def _get_valid_currency_list(
    _date: date,
    n: int = 0,
    max_rollback: int = 30,
    *,
    timeout: RequestTimeout = None,
) -> "httpx.Response":
    """Fetch currency list CSV, rolling back dates if necessary.

    Attempts to fetch the currency master file for the given date.
    If the file doesn't exist (common for weekends/holidays), rolls back
    to the previous day and retries. Connection errors trigger retries
    on the same date.

    Parameters
    ----------
    _date : date
        Target date to fetch
    n : int
        Current connection retry attempt (internal use)
    max_rollback : int
        Maximum number of days to roll back before giving up

    Returns
    -------
    httpx.Response
        Response object with CSV content

    Raises
    ------
    BCBAPIError
        If unable to fetch after max rollback days exceeded
    """
    # Check if we've rolled back too far
    days_rolled_back = (date.today() - _date).days
    if days_rolled_back > max_rollback:
        raise BCBAPIError(
            f"No currency list available in last {max_rollback} days",
            status_code=503,  # Service Unavailable
        )

    url2 = f"https://www4.bcb.gov.br/Download/fechamento/M{_date:%Y%m%d}.csv"
    logger.debug(f"Fetching currency list from {url2}")
    try:
        res = get_client().get(url2, **timeout_kwargs(timeout))
    except httpx.HTTPError as ex:
        # Connection error: retry same date up to 3 times
        if n >= 3:
            raise_for_request_error(ex, context="Currency list")
        logger.warning(
            f"Connection error fetching {url2}, retrying (attempt {n + 1}/3)"
        )
        return _get_valid_currency_list(_date, n + 1, max_rollback, timeout=timeout)

    logger.debug(
        f"Currency list response: status={res.status_code}, length={len(res.content)}"
    )
    if res.status_code == 200:
        return res
    if res.status_code == 429 or res.status_code >= 500:
        raise_for_status(res, context="Currency list")

    # Non-200 response (file not found for date): roll back to previous day
    logger.debug(f"Currency list not found for {_date}, rolling back to previous day")
    return _get_valid_currency_list(
        _date - timedelta(1), 0, max_rollback, timeout=timeout
    )


def get_currency_list(
    cache: _ThreadSafeCache | None = None,
    *,
    timeout: RequestTimeout = None,
) -> pd.DataFrame:
    """Listagem com todas as moedas disponíveis na API e suas configurações de paridade.

    Parameters
    ----------
    cache : _ThreadSafeCache, optional
        Cache instance to use. If None, uses module-level default.

    Returns
    -------
    pd.DataFrame
        Tabela com a listagem de moedas disponíveis.

    Raises
    ------
    BCBAPIError
        If API returns error response
    """
    cache = cache or _DEFAULT_CACHE
    cache_key = _CacheKey(type="currency_list")
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    res = _get_valid_currency_list(date.today(), timeout=timeout)
    df = pd.read_csv(StringIO(res.text), delimiter=";")
    df.columns = [
        "code",
        "name",
        "symbol",
        "country_code",
        "country_name",
        "type",
        "exclusion_date",
    ]
    df = df.loc[~df["country_code"].isna()]
    df["exclusion_date"] = pd.to_datetime(df["exclusion_date"], dayfirst=True)
    df["country_code"] = df["country_code"].astype("int32")
    df["code"] = df["code"].astype("int32")
    df["symbol"] = df["symbol"].str.strip()
    cache.set(cache_key, df)
    return df


def _currency_codes(timeout: RequestTimeout = None) -> pd.DataFrame:
    """Symbol -> BCB currency code, from ``MoedaPais`` (cached).

    Returns
    -------
    pd.DataFrame
        DataFrame with columns: symbol, code
    """
    cache_key = _CacheKey(type="currency_codes")
    cached = _DEFAULT_CACHE.get(cache_key)
    if cached is not None:
        return cached

    df = _ptax_site(timeout).get_endpoint("MoedaPais").query().collect(timeout=timeout)
    if df.empty or not {"simbolo", "codigo", "dataExclusaoPtax"} <= set(df.columns):
        # Never cache an empty table: that is what made every symbol fail in #94.
        raise BCBAPIError("BCB currency code list is empty", status_code=502)
    df = df.assign(
        excluded=pd.to_datetime(df["dataExclusaoPtax"], format="%d/%m/%Y"),
        symbol=df["simbolo"].astype(str).str.strip(),
        code=df["codigo"].astype("int32"),
    )
    # One row per country: keep the active code, else the most recently excluded.
    df = df.sort_values("excluded", na_position="last").drop_duplicates(
        "symbol", keep="last"
    )
    codes = df[["symbol", "code"]].reset_index(drop=True)
    _DEFAULT_CACHE.set(cache_key, codes)
    return codes


def _get_currency_code(symbol: str, *, timeout: RequestTimeout = None) -> int:
    codes = _currency_codes(timeout)
    matches = codes.loc[codes["symbol"] == symbol, "code"]
    if matches.empty:
        raise CurrencyNotFoundError(f"Unknown currency symbol: {symbol}")
    return int(matches.iloc[0])


def _rates_query(
    symbol: str, start: DateInput, end: DateInput, timeout: RequestTimeout
) -> EndpointQuery:
    code = _get_currency_code(symbol, timeout=timeout)
    return (
        _ptax_site(timeout)
        .get_endpoint("CotacaoPeridoMoeda")
        .query()
        .parameters(codigoMoeda=code, inicioPeriodo=start, fimPeriodo=end)
    )


def _raise_no_valid_currency_symbols(symbols: List[str]) -> NoReturn:
    requested = ", ".join(symbols) if symbols else "<empty>"
    raise CurrencyNotFoundError(f"No valid currency symbols found: {requested}")


def _parse_rates(df: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """Daily closing rates as ``(symbol, bid)`` / ``(symbol, ask)`` columns.

    ``bid`` is ``taxaCompra`` and ``ask`` is ``taxaVenda`` (BRL per unit of
    the currency), the values of the old PTAX CSV.
    """
    if df.empty:
        raise _no_rates(symbol)
    missing = [f for f in _RATE_FIELDS if f not in df.columns]
    if missing:
        raise BCBAPIError(
            f"Currency data for {symbol}: missing fields {', '.join(missing)}",
            status_code=502,
        )
    # The service repeats some days, with the rates or with nulls (EUR
    # 2019-12-23: one row with rates, four empty ones): keep the rate.
    df = df.dropna(subset=["taxaCompra", "taxaVenda"], how="all")
    if df.empty:
        raise _no_rates(symbol)
    out = pd.DataFrame(
        {
            "bid": df["taxaCompra"].astype("float64").to_numpy(),
            "ask": df["taxaVenda"].astype("float64").to_numpy(),
        },
        index=pd.DatetimeIndex(
            pd.to_datetime(df["dataCotacao"], format="%Y-%m-%d"), name="Date"
        ),
    ).sort_index()
    out = out.loc[~out.index.duplicated(keep="last")]
    out.columns = pd.MultiIndex.from_tuples([(symbol, "bid"), (symbol, "ask")])
    return out


def _checked_csv(text: str, symbol: str) -> str:
    """Return the raw CSV, or raise if it is not CSV or has no rows."""
    lines = text.strip().splitlines()
    if not lines or not lines[0].startswith(_CSV_HEADER):
        raise BCBAPIError(
            f"Currency data for {symbol}: unexpected response, not CSV",
            status_code=502,
        )
    if len(lines) == 1:
        raise _no_rates(symbol)
    return text


def _get_symbol(
    symbol: str,
    start_date: DateInput,
    end_date: DateInput,
    *,
    timeout: RequestTimeout = None,
) -> pd.DataFrame:
    """Fetch the daily closing rates of a symbol."""
    query = _rates_query(symbol, start_date, end_date, timeout)
    return _parse_rates(query.collect(timeout=timeout), symbol)


def _get_symbol_text(
    symbol: str,
    start_date: DateInput,
    end_date: DateInput,
    *,
    timeout: RequestTimeout = None,
) -> str:
    """Fetch the daily closing rates of a symbol as the service's raw CSV."""
    query = _rates_query(symbol, start_date, end_date, timeout).format("text/csv")
    return _checked_csv(query.text(timeout=timeout), symbol)


# Type alias for text output with multiple symbols
CurrencyTextResult = Dict[str, str]  # Maps symbol → raw CSV text
CurrencySide = Literal["ask", "bid", "both"]
CurrencyGroupBy = Literal["symbol", "side"]
CurrencyOutput = Literal["dataframe", "text"]


def _tidy_df(df: pd.DataFrame, side: CurrencySide) -> pd.DataFrame:
    frames = []
    for position, column in enumerate(df.columns):
        symbol, rate_side = column
        if side != "both" and rate_side != side:
            continue
        frames.append(
            pd.DataFrame(
                {
                    "Date": df.index,
                    "symbol": symbol,
                    "side": rate_side,
                    "value": df.iloc[:, position].to_numpy(),
                }
            )
        )
    if not frames:
        return pd.DataFrame(columns=["Date", "symbol", "side", "value"])
    return pd.concat(frames, ignore_index=True)


def _shape_rates(
    dss: List[pd.DataFrame],
    symbols: List[str],
    side: CurrencySide,
    groupby: CurrencyGroupBy,
    tidy: bool,
) -> pd.DataFrame:
    """Join the per-symbol frames and shape them by side/groupby (validated before)."""
    if not dss:
        _raise_no_valid_currency_symbols(symbols)
    df = pd.concat(dss, axis=1)
    if tidy:
        return _tidy_df(df, side)
    by_side = df.reorder_levels([1, 0], axis=1).sort_index(axis=1)
    if side in ("bid", "ask"):
        return by_side[side]
    return df if groupby == "symbol" else by_side


def _normalize_currency_symbols(symbols: Union[str, List[str]]) -> List[str]:
    if isinstance(symbols, str):
        symbols = [symbols]
    if not symbols:
        raise ValueError("At least one currency symbol must be provided")
    for symbol in symbols:
        if not isinstance(symbol, str) or not symbol.strip():
            raise ValueError(f"Currency symbols must be non-empty strings: {symbol!r}")
    return symbols


def _validate_currency_query_inputs(
    symbols: Union[str, List[str]],
    start: DateInput,
    end: DateInput,
    side: str,
    groupby: str,
    output: str,
) -> List[str]:
    if output not in ("dataframe", "text"):
        raise ValueError("Unknown output value, use: dataframe, text")
    if side not in ("bid", "ask", "both"):
        raise ValueError("Unknown side value, use: bid, ask, both")
    if groupby not in ("symbol", "side"):
        raise ValueError("Unknown groupby value, use: symbol, side")
    Date(start)
    Date(end)
    return _normalize_currency_symbols(symbols)


@overload
def get(
    symbols: str,
    start: DateInput,
    end: DateInput,
    side: CurrencySide = ...,
    groupby: CurrencyGroupBy = ...,
    output: Literal["dataframe"] = ...,
    tidy: bool = ...,
    *,
    timeout: RequestTimeout = ...,
) -> pd.DataFrame: ...


@overload
def get(
    symbols: List[str],
    start: DateInput,
    end: DateInput,
    side: CurrencySide = ...,
    groupby: CurrencyGroupBy = ...,
    output: Literal["dataframe"] = ...,
    tidy: bool = ...,
    *,
    timeout: RequestTimeout = ...,
) -> pd.DataFrame: ...


@overload
def get(
    symbols: str,
    start: DateInput,
    end: DateInput,
    side: CurrencySide = ...,
    groupby: CurrencyGroupBy = ...,
    output: Literal["text"] = ...,
    tidy: bool = ...,
    *,
    timeout: RequestTimeout = ...,
) -> str: ...


@overload
def get(
    symbols: List[str],
    start: DateInput,
    end: DateInput,
    side: CurrencySide = ...,
    groupby: CurrencyGroupBy = ...,
    output: Literal["text"] = ...,
    tidy: bool = ...,
    *,
    timeout: RequestTimeout = ...,
) -> CurrencyTextResult: ...


def get(
    symbols: Union[str, List[str]],
    start: DateInput,
    end: DateInput,
    side: CurrencySide = "ask",
    groupby: CurrencyGroupBy = "symbol",
    output: CurrencyOutput = "dataframe",
    tidy: bool = False,
    *,
    timeout: RequestTimeout = None,
) -> Union[pd.DataFrame, str, Dict[str, str]]:
    """
    Retorna um DataFrame pandas com séries temporais com taxas de câmbio.

    Parameters
    ----------

    symbols : str, List[str]
        Códigos das moedas padrão ISO. O código de uma única moeda que
        retorna uma série temporal univariada e uma lista de códigos
        retorna uma série temporal multivariada.
    start : str, date, datetime or bcb.utils.Date
        Data de início da série. Strings usam o formato ``YYYY-MM-DD``;
        ``'today'`` e ``'now'`` também são aceitos.
    end : str, date, datetime or bcb.utils.Date
        Data final da série. Strings usam o formato ``YYYY-MM-DD``;
        ``'today'`` e ``'now'`` também são aceitos.
    side : {"ask", "bid", "both"}, default "ask"
        Define se a série retornada vem com os ``ask`` prices,
        ``bid`` prices ou ``both`` para ambos.
    groupby : {"symbol", "side"}, default "symbol"
        Define se os índices de coluna são agrupados por ``symbol`` ou
        por ``side``.
    output : {"dataframe", "text"}, default "dataframe"
        Define o formato de saída. Use ``"text"`` para retornar o CSV bruto
        do serviço.
    tidy : bool, default False
        Quando ``True`` e ``output='dataframe'``, retorna um DataFrame em
        formato tidy com colunas ``Date``, ``symbol``, ``side`` e ``value``.
        Quando ``False``, mantém o formato largo padrão. Não altera
        ``output='text'``.
    timeout : float or httpx.Timeout, optional
        Timeout por requisição HTTP, em segundos ou como ``httpx.Timeout``.
        Quando omitido, usa o timeout padrão do cliente compartilhado.

    Returns
    -------

    Notes
    -----
    Os dados são os do conversor de moedas do BCB (aba "Cotação de moedas"
    de https://www.bcb.gov.br/estabilidadefinanceira/cotacoesmoedas), que
    usa o serviço OData ``PTAX_Site`` (função ``CotacaoPeridoMoeda``): uma
    cotação de fechamento por dia, com ``bid`` = ``taxaCompra`` e ``ask`` =
    ``taxaVenda``. O símbolo é convertido no código de moeda do BCB pela
    tabela ``MoedaPais``; um símbolo que não está nela levanta
    :class:`~bcb.exceptions.CurrencyNotFoundError` (e é pulado numa lista).
    Um período sem cotação (um fim de semana, por exemplo) levanta
    :class:`~bcb.exceptions.BCBAPIError`. Erros HTTP do serviço levantam
    :class:`~bcb.exceptions.ODataError`.

    O serviço e a tabela de códigos ficam em memória durante a sessão (três
    requisições a mais na primeira chamada: raiz do serviço, ``$metadata`` e
    ``MoedaPais``). Use :func:`clear_cache` para buscá-los de novo.

    DataFrame :
        Série temporal com cotações diárias das moedas solicitadas.
    """
    symbols = _validate_currency_query_inputs(
        symbols, start, end, side, groupby, output
    )

    if output == "text":
        results: Dict[str, str] = {}
        for symbol in symbols:
            try:
                raw = _get_symbol_text(symbol, start, end, timeout=timeout)
                results[symbol] = raw
            except CurrencyNotFoundError:
                pass  # Skip missing currencies
        if not results:
            _raise_no_valid_currency_symbols(symbols)
        if len(symbols) == 1:
            return results[symbols[0]]
        return results

    dss = []
    for symbol in symbols:
        try:
            df1 = _get_symbol(symbol, start, end, timeout=timeout)
            dss.append(df1)
        except CurrencyNotFoundError:
            pass  # Skip missing currencies
    return _shape_rates(dss, symbols, side, groupby, tidy)


async def _async_get_symbol(
    symbol: str,
    start_date: DateInput,
    end_date: DateInput,
    *,
    timeout: RequestTimeout = None,
) -> pd.DataFrame:
    """Async version of _get_symbol()."""
    query = _rates_query(symbol, start_date, end_date, timeout)
    df = cast(pd.DataFrame, await query.async_collect(timeout=timeout))
    return _parse_rates(df, symbol)


async def _async_get_symbol_text(
    symbol: str,
    start_date: DateInput,
    end_date: DateInput,
    *,
    timeout: RequestTimeout = None,
) -> str:
    """Async version of _get_symbol_text()."""
    query = _rates_query(symbol, start_date, end_date, timeout).format("text/csv")
    return _checked_csv(await query.async_text(timeout=timeout), symbol)


async def async_get(
    symbols: Union[str, List[str]],
    start: DateInput,
    end: DateInput,
    side: CurrencySide = "ask",
    groupby: CurrencyGroupBy = "symbol",
    output: CurrencyOutput = "dataframe",
    tidy: bool = False,
    *,
    timeout: RequestTimeout = None,
) -> Union[pd.DataFrame, str, Dict[str, str]]:
    """
    Retorna um DataFrame pandas com séries temporais com taxas de câmbio (async version).

    Uses :func:`asyncio.gather` to fetch multiple symbols concurrently.

    Same signature as :func:`get`, but returns a coroutine.

    Parameters
    ----------
    symbols : str, List[str]
        Códigos das moedas padrão ISO
    start : str, date, datetime or bcb.utils.Date
        Data de início da série. Strings usam o formato ``YYYY-MM-DD``;
        ``'today'`` e ``'now'`` também são aceitos.
    end : str, date, datetime or bcb.utils.Date
        Data final da série. Strings usam o formato ``YYYY-MM-DD``;
        ``'today'`` e ``'now'`` também são aceitos.
    side : {"ask", "bid", "both"}
        ``'ask'``, ``'bid'`` ou ``'both'``
    groupby : {"symbol", "side"}
        ``'symbol'`` ou ``'side'``
    output : {"dataframe", "text"}
        ``'dataframe'`` ou ``'text'``
    tidy : bool, default False
        Quando ``True`` e ``output='dataframe'``, retorna um DataFrame em
        formato tidy com colunas ``Date``, ``symbol``, ``side`` e ``value``.
        Quando ``False``, mantém o formato largo padrão. Não altera
        ``output='text'``.
    timeout : float or httpx.Timeout, optional
        Timeout por requisição HTTP, em segundos ou como ``httpx.Timeout``.
        Quando omitido, usa o timeout padrão do cliente compartilhado.

    Returns
    -------
    Union[pd.DataFrame, str, Dict[str, str]]
        Série temporal conforme especificado
    """
    symbols = _validate_currency_query_inputs(
        symbols, start, end, side, groupby, output
    )
    # The service setup and the code table are sync: load them off the event
    # loop, once, before gather (then each symbol only reads the cache).
    await asyncio.to_thread(_currency_codes, timeout)

    if output == "text":
        results: Dict[str, str] = {}
        texts = await asyncio.gather(
            *[
                _async_get_symbol_text(symbol, start, end, timeout=timeout)
                for symbol in symbols
            ],
            return_exceptions=True,
        )
        for symbol, text in zip(symbols, texts, strict=True):
            if isinstance(text, CurrencyNotFoundError):
                continue
            if isinstance(text, BaseException):
                raise text
            results[symbol] = text
        if not results:
            _raise_no_valid_currency_symbols(symbols)
        if len(symbols) == 1:
            return results[symbols[0]]
        return results

    dss = await asyncio.gather(
        *[_async_get_symbol(symbol, start, end, timeout=timeout) for symbol in symbols],
        return_exceptions=True,
    )
    valid_dss = []
    for df in dss:
        if isinstance(df, CurrencyNotFoundError):
            continue
        if isinstance(df, BaseException):
            raise df
        valid_dss.append(df)

    return _shape_rates(valid_dss, symbols, side, groupby, tidy)
