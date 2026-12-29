import json
import re
from pathlib import Path

import pytest
from bcb import currency

FIXTURES = Path(__file__).parent / "fixtures"

# ---------------------------------------------------------------------------
# Factory functions for generating mock data
# ---------------------------------------------------------------------------


def make_currency_list_csv(
    symbols: list[str] | None = None,
    codes: list[int] | None = None,
) -> str:
    """Generate minimal valid currency list CSV.

    Parameters
    ----------
    symbols : list[str], optional
        List of currency symbols (default: ["USD"])
    codes : list[int], optional
        List of corresponding currency codes (default: [61])

    Returns
    -------
    str
        Valid CSV with currency metadata
    """
    if symbols is None:
        symbols = ["USD"]
    if codes is None:
        codes = [61]

    header = "Codigo;Nome;Simbolo;CodPais;NomePais;Tipo;DataExclusao\n"
    rows = []
    for symbol, code in zip(symbols, codes, strict=True):
        rows.append(f"{code};{symbol.upper()} CURRENCY;{symbol};999;COUNTRY;A;\n")
    return header + "".join(rows)


def make_ptax_rates_json(
    num_days: int = 5,
    start_date: str = "2020-12-01",
    bid_base: float = 5.0,
    ask_base: float = 5.1,
    code: int = 220,
) -> str:
    """Generate a ``PTAX_Site`` ``CotacaoPeridoMoeda`` response.

    One closing rate per day: ``bid_base + i * 0.01`` (``taxaCompra``) and
    ``ask_base + i * 0.01`` (``taxaVenda``). The parities are set apart from
    the rates so a test fails if the wrong column is read.
    """
    from datetime import datetime, timedelta

    first = datetime.strptime(start_date, "%Y-%m-%d")
    rows = [
        {
            "dataCotacao": (first + timedelta(days=i)).strftime("%Y-%m-%d"),
            "paridadeCompra": 9.0,
            "paridadeVenda": 9.5,
            "taxaCompra": round(bid_base + i * 0.01, 4),
            "taxaVenda": round(ask_base + i * 0.01, 4),
            "pmFixing": None,
            "codigoMoeda": code,
            "tipoMoeda": "A",
        }
        for i in range(num_days)
    ]
    return json.dumps({"value": rows})


def make_sgs_response(
    code: int = 1,
    num_rows: int = 5,
    start_date: str = "01/01/2021",
) -> str:
    """Generate minimal valid SGS JSON response.

    Parameters
    ----------
    code : int
        SGS code (only for documentation, not in response)
    num_rows : int
        Number of rows to generate (default: 5)
    start_date : str
        Starting date in DD/MM/YYYY format (default: "01/01/2021")

    Returns
    -------
    str
        Valid JSON array of SGS data points
    """
    from datetime import datetime, timedelta

    date_obj = datetime.strptime(start_date, "%d/%m/%Y")
    rows = []
    for i in range(num_rows):
        current_date = date_obj + timedelta(days=i)
        date_str = current_date.strftime("%d/%m/%Y")
        value = 5.0 + (i * 0.1)
        rows.append(f'{{"data":"{date_str}","valor":"{value:.4f}"}}')
    return "[" + ",".join(rows) + "]"


def make_odata_metadata_xml(
    properties: list[tuple[str, str]] | None = None,
) -> bytes:
    """Generate minimal valid OData metadata XML.

    Parameters
    ----------
    properties : list[tuple[str, str]], optional
        List of (property_name, edm_type) tuples (default: basic set)

    Returns
    -------
    bytes
        Valid OData $metadata XML response
    """
    if properties is None:
        properties = [
            ("Indicador", "Edm.String"),
            ("Data", "Edm.Date"),
            ("Mediana", "Edm.Decimal"),
        ]

    property_defs = "\n        ".join(
        f'<Property Name="{name}" Type="{type_}"/>' for name, type_ in properties
    )

    xml = f"""<?xml version="1.0" encoding="utf-8"?>
<edmx:Edmx Version="4.0" xmlns:edmx="http://docs.oasis-open.org/odata/ns/edmx">
  <edmx:DataServices>
    <Schema Namespace="IFBCB_DadosSeries_v2" xmlns="http://docs.oasis-open.org/odata/ns/edm">
      <EntityType Name="Expectativa">
        {property_defs}
      </EntityType>
      <EntityContainer Name="IFBCB_DadosSeries_v2">
        <EntitySet Name="ExpectativasMercadoAnuais"
                   EntityType="IFBCB_DadosSeries_v2.Expectativa"/>
      </EntityContainer>
    </Schema>
  </edmx:DataServices>
</edmx:Edmx>"""
    return xml.encode()


def make_odata_query_response(
    records: list[dict] | None = None,
) -> str:
    """Generate minimal valid OData query response JSON.

    Parameters
    ----------
    records : list[dict], optional
        List of record dicts (default: single IPCA record)

    Returns
    -------
    str
        Valid JSON OData response with "value" key
    """
    import json

    if records is None:
        records = [{"Indicador": "IPCA", "Data": "2021-01-04", "Mediana": 4.5}]
    return json.dumps({"value": records})


# ---------------------------------------------------------------------------
# Mock data constants (generated from factories for backward compatibility)
# ---------------------------------------------------------------------------

PTAX_RATES_JSON = make_ptax_rates_json(
    num_days=5,
    start_date="2020-12-01",
    bid_base=5.0,
    ask_base=5.1,
)

# Real USD closing rates (code 220) of 2024-01-02..03 from CotacaoPeridoMoeda,
# JSON and CSV. 2024-01-02: 4.8910 / 4.8916, as in docs/currency.ipynb.
PTAX_USD_20240102_JSON = """{"value": [
  {"dataCotacao": "2024-01-02", "paridadeCompra": 1.00000, "paridadeVenda": 1.00000,
   "taxaCompra": 4.89100, "taxaVenda": 4.89160, "pmFixing": null,
   "codigoMoeda": 220, "tipoMoeda": "A"},
  {"dataCotacao": "2024-01-03", "paridadeCompra": 1.00000, "paridadeVenda": 1.00000,
   "taxaCompra": 4.92060, "taxaVenda": 4.92120, "pmFixing": null,
   "codigoMoeda": 220, "tipoMoeda": "A"}
]}"""
PTAX_CSV_HEADER = (
    "dataCotacao,paridadeCompra,paridadeVenda,taxaCompra,taxaVenda,pmFixing,"
    "codigoMoeda,tipoMoeda\n"
)
PTAX_USD_20240102_CSV = (
    PTAX_CSV_HEADER + '2024-01-02,1,1,"4,891","4,8916",null,220,A\n'
    '2024-01-03,1,1,"4,9206","4,9212",null,220,A\n'
)
PTAX_EMPTY_JSON = '{"value": []}'


def _moeda_pais(code, symbol, country, excluded=None):
    return {
        "codigo": code,
        "nomeMoeda": f"{symbol} CURRENCY",
        "simbolo": symbol,
        "codigoPais": country,
        "tipoMoeda": "A",
        "dataExclusaoPtax": excluded,
    }


# MoedaPais lists one row per country. USD and EUR have several; MXN has two
# excluded codes and an active one; VEF only an excluded one.
PTAX_MOEDA_PAIS_JSON = json.dumps(
    {
        "value": [
            _moeda_pais("220", "USD", 2496),
            _moeda_pais("220", "USD", 4766),
            _moeda_pais("978", "EUR", 230),
            _moeda_pais("978", "EUR", 728),
            _moeda_pais("785", "ZAR", 7560),
            _moeda_pais("645", "MXN", 4936, "08/07/2008"),
            _moeda_pais("741", "MXN", 4936),
            _moeda_pais("646", "MXN", 4936, "03/06/2008"),
            _moeda_pais("026", "VEF", 8508, "19/08/2018"),
        ]
    }
)

# Real PTAX_Site service root and $metadata (saved 2026-12-29).
PTAX_SITE_BASE_URL = (
    "https://olinda.bcb.gov.br/olinda/servico/PTAX_Site/versao/v1/odata/"
)
PTAX_SITE_METADATA_URL = PTAX_SITE_BASE_URL + "$metadata"
PTAX_SITE_ROOT_JSON = (FIXTURES / "ptax_site_root.json").read_text(encoding="utf-8")
PTAX_SITE_METADATA_XML = (FIXTURES / "ptax_site_metadata.xml").read_bytes()
PTAX_MOEDA_PAIS_URL = re.compile(r".*/PTAX_Site/.*/MoedaPais\(\).*")
PTAX_RATE_URL = re.compile(r".*/PTAX_Site/.*/CotacaoPeridoMoeda\(.*")


def ptax_rate_url(code: int) -> re.Pattern[str]:
    """``CotacaoPeridoMoeda`` URL for one currency code (``220`` is USD)."""
    return re.compile(rf".*/CotacaoPeridoMoeda\(.*%40codigoMoeda={code}(&.*)?$")


def add_ptax_site_mocks(httpx_mock):
    """Mock what the first ``currency.get`` of a session fetches once:
    the ``PTAX_Site`` service root, its ``$metadata`` and ``MoedaPais``."""
    httpx_mock.add_response(url=PTAX_SITE_BASE_URL, text=PTAX_SITE_ROOT_JSON)
    httpx_mock.add_response(url=PTAX_SITE_METADATA_URL, content=PTAX_SITE_METADATA_XML)
    httpx_mock.add_response(url=PTAX_MOEDA_PAIS_URL, text=PTAX_MOEDA_PAIS_JSON)


PTAX_BASE_URL = "https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/"
PTAX_METADATA_URL = (
    "https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/$metadata"
)
PTAX_SERVICE_ROOT_JSON = """{
  "@odata.context": "https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/$metadata",
  "value": [
    {"name": "CotacaoMoedaPeriodo", "kind": "FunctionImport", "url": "CotacaoMoedaPeriodo"},
    {"name": "CotacaoMoedaDia", "kind": "FunctionImport", "url": "CotacaoMoedaDia"}
  ]
}"""
PTAX_METADATA_XML = b"""<?xml version="1.0" encoding="utf-8"?>
<edmx:Edmx Version="4.0" xmlns:edmx="http://docs.oasis-open.org/odata/ns/edmx">
  <edmx:DataServices>
    <Schema Namespace="br.gov.bcb.olinda.servico.PTAX" xmlns="http://docs.oasis-open.org/odata/ns/edm">
      <EntityType Name="TipoCotacaoMoeda">
        <Property Name="cotacaoCompra" Type="Edm.Decimal"/>
        <Property Name="dataHoraCotacao" Type="Edm.String"/>
      </EntityType>
      <Function Name="CotacaoMoedaPeriodo">
        <Parameter Name="moeda" Type="Edm.String" Nullable="false"/>
        <Parameter Name="dataInicial" Type="Edm.String" Nullable="false"/>
        <Parameter Name="dataFinalCotacao" Type="Edm.String" Nullable="false"/>
        <ReturnType Type="Collection(br.gov.bcb.olinda.servico.PTAX.TipoCotacaoMoeda)"/>
      </Function>
      <Function Name="CotacaoMoedaDia">
        <Parameter Name="moeda" Type="Edm.String" Nullable="false"/>
        <Parameter Name="dataCotacao" Type="Edm.String" Nullable="false"/>
        <ReturnType Type="Collection(br.gov.bcb.olinda.servico.PTAX.TipoCotacaoMoeda)"/>
      </Function>
      <EntityContainer Name="Container">
        <EntitySet Name="_CotacaoMoedaPeriodo" EntityType="br.gov.bcb.olinda.servico.PTAX.TipoCotacaoMoeda"/>
        <EntitySet Name="_CotacaoMoedaDia" EntityType="br.gov.bcb.olinda.servico.PTAX.TipoCotacaoMoeda"/>
        <FunctionImport Name="CotacaoMoedaPeriodo"
                        Function="br.gov.bcb.olinda.servico.PTAX.CotacaoMoedaPeriodo"
                        EntitySet="br.gov.bcb.olinda.servico.PTAX._CotacaoMoedaPeriodo"/>
        <FunctionImport Name="CotacaoMoedaDia"
                        Function="br.gov.bcb.olinda.servico.PTAX.CotacaoMoedaDia"
                        EntitySet="br.gov.bcb.olinda.servico.PTAX._CotacaoMoedaDia"/>
      </EntityContainer>
    </Schema>
  </edmx:DataServices>
</edmx:Edmx>"""
# Note: This format doesn't match the factory output exactly, but tests
# are designed to work with it. The factory generates a slightly different
# format that would also be valid.
CURRENCY_LIST_CSV = (
    "Codigo;Nome;Simbolo;CodPais;NomePais;Tipo;DataExclusao\n"
    "61;DOLLAR DOS EUA;USD;249;EUA;A;\n"
)

SGS_JSON_5 = (
    '[{"data":"18/01/2021","valor":"5.1234"},'
    '{"data":"19/01/2021","valor":"5.2345"},'
    '{"data":"20/01/2021","valor":"5.3456"},'
    '{"data":"21/01/2021","valor":"5.4567"},'
    '{"data":"22/01/2021","valor":"5.5678"}]'
)

ODATA_METADATA_XML = make_odata_metadata_xml()

ODATA_SERVICE_ROOT_JSON = """{
  "@odata.context": "https://olinda.bcb.gov.br/olinda/servico/Expectativas/versao/v1/odata/$metadata",
  "value": [
    {"name": "ExpectativasMercadoAnuais", "kind": "EntitySet", "url": "ExpectativasMercadoAnuais"}
  ]
}"""

ODATA_QUERY_RESPONSE_JSON = make_odata_query_response()

# Response with two date columns to test DATE_COLUMNS selectivity
ODATA_QUERY_RESPONSE_MULTI_DATE_JSON = make_odata_query_response(
    records=[
        {
            "Indicador": "IPCA",
            "Data": "2021-01-04",
            "DataVigencia": "2021-06-01",
            "Mediana": 4.5,
        }
    ]
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def clear_currency_cache():
    """Clear module-level currency cache before and after each test."""
    currency.clear_cache()
    yield
    currency.clear_cache()


@pytest.fixture(autouse=True)
def clear_odata_cache():
    """Clear module-level OData metadata cache before and after each test."""
    from bcb.odata import framework as odata_framework

    odata_framework._METADATA_CACHE.clear()
    yield
    odata_framework._METADATA_CACHE.clear()
