"""Where a replay looks for stocks besides watchlists and past scans (spec 3.8): the S&P 500
and the S&P/TSX 60, as `(ticker, currency, exchange)` in IBKR's ticker form (US share classes
with a space, "BRK B"; TSX classes with a dot, "RCI.B").

This is a snapshot of both indexes as of writing (late 2025); members change, so it may be
dated. A missing or extra stock only widens or narrows where a replay looks. Symbols for these
tickers are created only when a replay needs them.
"""

from __future__ import annotations

_NASDAQ = """
AAPL, ABNB, ADBE, ADI, ADP, ADSK, AEP, AKAM, ALGN, AMAT, AMD, AMGN, AMZN, APA, APP, AVGO,
AXON, BIIB, BKNG, BKR, CDNS, CDW, CEG, CHRW, CHTR, CINF, CME, CMCSA, COIN, COO, COST, CPB,
CPRT, CRWD, CSCO, CSGP, CSX, CTAS, CTSH, DASH, DDOG, DLTR, DXCM, EA, ENPH, EQIX, ERIE, EVRG,
EXC, EXE, EXPD, EXPE, FANG, FAST, FFIV, FITB, FOX, FOXA, FSLR, FTNT, GEHC, GEN, GILD, GOOG,
GOOGL, HAS, HBAN, HOLX, HON, HOOD, HSIC, HST, IBKR, IDXX, INCY, INTC, INTU, ISRG, JBHT, JKHY,
KDP, KHC, KLAC, LIN, LKQ, LNT, LRCX, LULU, MAR, MCHP, MDLZ, META, MKTX, MNST, MPWR, MRNA,
MSFT, MTCH, MU, NDAQ, NDSN, NFLX, NTAP, NTRS, NVDA, NWS, NWSA, NXPI, ODFL, ON, ORLY, PANW,
PAYX, PCAR, PEP, PFG, PLTR, PODD, POOL, PTC, PYPL, QCOM, REGN, ROP, ROST, SBAC, SBUX, SMCI,
SNPS, STLD, STX, SWKS, TECH, TER, TMUS, TRMB, TROW, TSCO, TSLA, TTD, TTWO, TXN, UAL, ULTA,
VRSK, VRSN, VRTX, VTRS, WBD, WDAY, WDC, WMT, WTW, WYNN, XEL, ZBRA
"""

_NYSE = """
A, ABBV, ABT, ACN, AES, AFL, AIG, AIZ, AJG, ALB, ALL, ALLE, AME, AMCR, AMP, AMT, ANET, AON,
AOS, APD, APH, APO, APTV, ARE, ATO, AVB, AVY, AWK, AXP, AZO, BA, BAC, BALL, BAX, BBY, BDX,
BEN, BF B, BG, BK, BLDR, BLK, BMY, BR, BRK B, BRO, BSX, BX, BXP, C, CAG, CAH, CARR, CAT, CB,
CBRE, CCI, CCL, CF, CFG, CHD, CI, CL, CLX, CMG, CMI, CMS, CNC, CNP, COF, COP, COR, CPAY, CPT,
CRL, CRM, CTRA, CTVA, CVS, CVX, D, DAL, DAY, DD, DE, DECK, DELL, DG, DGX, DHI, DHR, DIS, DLR,
DOC, DOV, DOW, DPZ, DRI, DTE, DUK, DVA, DVN, ECL, ED, EFX, EG, EIX, EL, ELV, EME, EMN, EMR,
EOG, EPAM, EQR, EQT, ES, ESS, ETN, ETR, EW, EXR, F, FCX, FDS, FDX, FE, FI, FICO, FIS, FTV,
GD, GDDY, GE, GEV, GIS, GL, GLW, GM, GNRC, GPC, GPN, GRMN, GS, GWW, HAL, HCA, HD, HIG, HII,
HLT, HPE, HPQ, HRL, HSY, HUBB, HUM, HWM, IBM, ICE, IEX, IFF, INVH, IP, IPG, IQV, IR, IRM,
IT, ITW, IVZ, J, JBL, JCI, JNJ, JPM, KEY, KEYS, KIM, KKR, KMB, KMI, KMX, KO, KR, KVUE, L,
LDOS, LEN, LH, LHX, LII, LLY, LMT, LOW, LUV, LVS, LW, LYB, LYV, MA, MAA, MAS, MCD, MCK, MCO,
MDT, MET, MGM, MHK, MKC, MLM, MMC, MMM, MO, MOH, MOS, MPC, MRK, MS, MSCI, MSI, MTB, MTD,
NCLH, NEE, NEM, NI, NKE, NOC, NOW, NRG, NSC, NUE, NVR, O, OKE, OMC, ORCL, OTIS, OXY, PCG,
PEG, PFE, PG, PGR, PH, PHM, PKG, PLD, PM, PNC, PNR, PNW, PPG, PPL, PRU, PSA, PSX, PWR, RCL,
RF, RJF, RL, RMD, ROK, ROL, RSG, RTX, RVTY, SCHW, SHW, SJM, SLB, SNA, SO, SOLV, SPG, SPGI,
SRE, STE, STT, STZ, SW, SWK, SYF, SYK, SYY, T, TAP, TDG, TDY, TEL, TFC, TGT, TJX, TKO, TMO,
TPL, TPR, TRGP, TRV, TSN, TT, TXT, TYL, UBER, UDR, UHS, UNH, UNP, UPS, URI, USB, V, VICI,
VLO, VLTO, VMC, VST, VTR, VZ, WAB, WAT, WEC, WELL, WFC, WM, WMB, WRB, WSM, WST, WY, XOM, XYL,
XYZ, YUM, ZBH, ZTS
"""

_BATS = "CBOE"

_TSX = """
ABX, AEM, ARX, ATD, BAM, BBD.B, BCE, BMO, BN, BNS, CAE, CCL.B, CCO, CLS, CM, CNQ, CNR, CP,
CSU, CTC.A, CVE, DOL, DSG, EMA, ENB, FFH, FM, FNV, FTS, GFL, GIB.A, GIL, H, IFC, IMO, K,
L, MFC, MG, MRU, NA, NTR, OTEX, POW, PPL, QSR, RCI.B, RY, SAP, SHOP, SLF, SU, T, TD, TECK.B,
TOU, TRI, TRP, WCN, WN, WPM, WSP
"""


def _tickers(text: str) -> list[str]:
    return [t.strip() for t in text.replace("\n", " ").split(",") if t.strip()]


STARTER_LIST: list[tuple[str, str, str]] = (
    [(t, "USD", "NASDAQ") for t in _tickers(_NASDAQ)]
    + [(t, "USD", "NYSE") for t in _tickers(_NYSE)]
    + [(t, "USD", "BATS") for t in _tickers(_BATS)]
    + [(t, "CAD", "TSE") for t in _tickers(_TSX)]
)
