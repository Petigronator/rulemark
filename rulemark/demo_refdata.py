"""The FICTIONAL reference file for the demo and the public desktop build.

PUBLIC-REPO RULE (decisions.md #17): nothing in this file is real. Every company, ticker,
fund and fund family is invented, and every name says "(fictional)". No external check
was made that a fictional ticker is unused in the real world; the demo says so on screen
and tests/test_demo_refdata.py compares it with the real lists whenever they are on the
developer's PC.

The text below is written in the REAL file formats (Nasdaq Trader's pipe-separated lists
and the SEC's company_tickers.json) on purpose: it goes through the very same parsers
as the real files, so the demo shows the production logic, not a mock-up.

The cases it can show:
  ARVO / ARVU       one letter different         BLTX / BLXT   two letters swapped
  DLMR / DLMRW      one letter more (warrants)   CRYN / CRYN.B two share classes
  FJORD (unknown)   -> FJRD: contains it, and the first word of the company name
  KHT / KGT / KOT   same issuer fund family, near tickers (the founder's VHT case)
  KDXL / KDXS       fictional leveraged 3x and inverse -3x funds, named after DMKX
"""
from functools import lru_cache

from rulemark.refdata import (
    RefIndex,
    parse_nasdaqlisted,
    parse_otherlisted,
    parse_sec_tickers,
)

NASDAQ_LISTED = """\
Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares
ARVO|Arvo Systems, Inc. - Common Stock (fictional)|Q|N|N|100|N|N
ARVU|Arvu Marine Holdings, Inc. - Common Stock (fictional)|S|N|N|100|N|N
BLTX|Boltix Energy Corp. - Common Stock (fictional)|Q|N|N|100|N|N
BLXT|Blixt Textiles Ltd. - Ordinary Shares (fictional)|S|N|N|100|N|N
CRYN|Cryon Biotech, Inc. - Class A Common Stock (fictional)|Q|N|N|100|N|N
CRYN.B|Cryon Biotech, Inc. - Class B Common Stock (fictional)|Q|N|N|100|N|N
DLMR|Dalmar Foods, Inc. - Common Stock (fictional)|Q|N|N|100|N|N
DLMRW|Dalmar Foods, Inc. - Warrants (fictional)|S|N|N|100|N|N
EMBR|Ember Motors Corp. - Common Stock (fictional)|Q|N|N|100|N|N
FJRD|Fjord Logistics Ltd. - Common Stock (fictional)|Q|N|N|100|N|N
File Creation Time: 0105202609:30|||||||
"""

OTHER_LISTED = """\
ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol
DMKX|Demo Market Index Fund (fictional)|P|DMKX|Y|100|N|DMKX
KDX|Kestrel DMKX Index ETF (fictional)|P|KDX|Y|100|N|KDX
KDXL|Kestrel Daily DMKX Bull 3X Shares (fictional)|P|KDXL|Y|100|N|KDXL
KDXS|Kestrel Daily DMKX Bear 3X Shares (fictional)|P|KDXS|Y|100|N|KDXS
KGT|Kestrel Information Tech ETF (fictional)|P|KGT|Y|100|N|KGT
KHT|Kestrel Health Care ETF (fictional)|P|KHT|Y|100|N|KHT
KOT|Kestrel Mid-Cap Growth ETF (fictional)|P|KOT|Y|100|N|KOT
File Creation Time: 0105202609:30||||||
"""

# CIKs here are invented (far above any real one). Both Cryon share classes share one.
SEC_COMPANY_TICKERS = """\
{"0":{"cik_str":9100001,"ticker":"ARVO","title":"Arvo Systems, Inc. (fictional)"},
 "1":{"cik_str":9100002,"ticker":"BLTX","title":"Boltix Energy Corp. (fictional)"},
 "2":{"cik_str":9100003,"ticker":"CRYN","title":"Cryon Biotech, Inc. (fictional)"},
 "3":{"cik_str":9100003,"ticker":"CRYN-B","title":"Cryon Biotech, Inc. (fictional)"},
 "4":{"cik_str":9100004,"ticker":"DLMR","title":"Dalmar Foods, Inc. (fictional)"},
 "5":{"cik_str":9100005,"ticker":"EMBR","title":"Ember Motors Corp. (fictional)"},
 "6":{"cik_str":9100006,"ticker":"FJRD","title":"Fjord Logistics Ltd. (fictional)"}}
"""


@lru_cache
def demo_index() -> RefIndex:
    nasdaq = parse_nasdaqlisted(NASDAQ_LISTED)
    return RefIndex.build(
        nasdaq=nasdaq, other=parse_otherlisted(OTHER_LISTED),
        sec=parse_sec_tickers(SEC_COMPANY_TICKERS), sec_as_of=nasdaq.as_of, demo=True,
    )
