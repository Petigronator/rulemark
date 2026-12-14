"""Small hand-made excerpts in the REAL file formats (not downloads of the real files).

Header lines and column order were checked against the live Nasdaq Trader files on
2026-12-14. Only the handful of rows the tests need are here. A few rows are invented
on purpose (marked) to exercise a rule the real excerpt does not contain.
"""

NASDAQ = """\
Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares
AAPL|Apple Inc. - Common Stock|Q|N|N|100|N|N
GOOG|Alphabet Inc. - Class C Capital Stock|Q|N|N|100|N|N
GOOGL|Alphabet Inc. - Class A Common Stock|Q|N|N|100|N|N
QQQ|Invesco QQQ Trust, Series 1|G|N|N|40|Y|N
QLD|ProShares Ultra QQQ|G|N|N|100|Y|N
SQQQ|ProShares UltraPro Short QQQ|G|N|N|100|Y|N
TQQQ|ProShares UltraPro QQQ|G|N|N|100|Y|N
ZM|Zoom Communications, Inc. - Class A Common Stock|Q|N|N|100|N|N
ZVZZT|NASDAQ TEST STOCK|G|Y|N|100|N|N
AAPLW|Apple Inc. Warrants (invented row)|S|N|N|100|N|N
File Creation Time: 1214202611:01|||||||
"""

OTHER = """\
ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol
BRK.A|Berkshire Hathaway Inc. Common Stock|N|BRK.A|N|1|N|BRK.A
BRK.B|Berkshire Hathaway Inc. New Common Stock|N|BRK.B|N|40|N|BRK.B
SH|ProShares Short S&P500|P|SH|Y|100|N|SH
SDS|ProShares UltraShort S&P500|P|SDS|Y|100|N|SDS
SPXU|ProShares UltraPro Short S&P500|P|SPXU|Y|100|N|SPXU
SSO|ProShares Ultra S&P500|P|SSO|Y|100|N|SSO
UVXY|ProShares Ultra VIX Short-Term Futures ETF|Z|UVXY|Y|100|N|UVXY
SOXL|Direxion Daily Semiconductor Bull 3X Shares|P|SOXL|Y|100|N|SOXL
SOXS|Direxion Daily Semiconductor Bear 3X Shares|P|SOXS|Y|100|N|SOXS
VGSH|Vanguard Short-Term Treasury ETF|Z|VGSH|Y|100|N|VGSH
SHM|SPDR Nuveen Short Term Municipal Bond ETF (invented row)|P|SHM|Y|100|N|SHM
VHT|Vanguard Health Care ETF|P|VHT|Y|40|N|VHT
VGT|Vanguard Information Tech ETF|P|VGT|Y|100|N|VGT
VOT|Vanguard Mid-Cap Growth ETF|P|VOT|Y|100|N|VOT
VOO|Vanguard S&P 500 ETF|P|VOO|Y|40|N|VOO
VHC|VirnetX Holding Corp Common Stock|A|VHC|N|100|N|VHC
VHF|Invented Health Fund ETF (invented row)|P|VHF|Y|100|N|VHF
BULZ|MicroSectors FANG+ Index 3X Leveraged ETN (invented row)|P|BULZ|N|100|N|BULZ
ZZZTX|TXSE Test Stk 5 Common Stock|F|ZZZTX|N|40|Y|ZZZTX
File Creation Time: 1214202611:01||||||
"""

# SEC company_tickers.json shape. ZOOM is an invented OTC-style registrant (the CTO's
# known gap: Nasdaq Trader does not list OTC names, the SEC file can).
SEC = """\
{"0":{"cik_str":1585521,"ticker":"ZM","title":"Zoom Communications, Inc."},
 "1":{"cik_str":1652044,"ticker":"GOOGL","title":"Alphabet Inc."},
 "2":{"cik_str":1652044,"ticker":"GOOG","title":"Alphabet Inc."},
 "3":{"cik_str":1067983,"ticker":"BRK-B","title":"BERKSHIRE HATHAWAY INC"},
 "4":{"cik_str":1067983,"ticker":"BRK-A","title":"BERKSHIRE HATHAWAY INC"},
 "5":{"cik_str":9990001,"ticker":"ZOOM","title":"Zoom Telephonics (invented SEC-only row)"}}
"""
