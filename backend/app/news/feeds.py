"""Public RSS/Atom feeds used by the news engine. Only publicly offered feeds; no scraping behind paywalls.
Each item links to the original publisher URL. Feeds that fail are reported in system health."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote_plus


@dataclass(frozen=True)
class Feed:
    name: str
    url: str
    region: str
    categories: tuple[str, ...]
    official: bool = False  # primary-source publisher (central bank / regulator / filing system)
    tier: int = 2  # 1 = primary source, 2 = established newsroom, 3 = aggregator


def gnews(q: str) -> str:
    return f"https://news.google.com/rss/search?q={quote_plus(q)}+when:2d&hl=en-US&gl=US&ceid=US:en"


FEEDS: list[Feed] = [
    Feed("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml", "US",
         ("federal_reserve", "central_banks", "interest_rates"), official=True, tier=1),
    Feed("European Central Bank", "https://www.ecb.europa.eu/rss/press.html", "Europe",
         ("central_banks", "european_economy", "interest_rates"), official=True, tier=1),
    Feed("SEC Press Releases", "https://www.sec.gov/news/pressreleases.rss", "US", ("regulation",), official=True, tier=1),
    Feed("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/", "Global", ("crypto",)),
    Feed("Cointelegraph", "https://cointelegraph.com/rss", "Global", ("crypto",)),
    Feed("Decrypt", "https://decrypt.co/feed", "Global", ("crypto",)),
    Feed("CNBC Top News", "https://www.cnbc.com/id/100003114/device/rss/rss.html", "US", ("global_markets", "us_economy")),
    Feed("CNBC Economy", "https://www.cnbc.com/id/20910258/device/rss/rss.html", "US", ("us_economy",)),
    Feed("CNBC Technology", "https://www.cnbc.com/id/19854910/device/rss/rss.html", "US", ("big_tech",)),
    Feed("MarketWatch", "https://feeds.marketwatch.com/marketwatch/topstories/", "US", ("global_markets",)),
    Feed("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml", "Global", ("global_markets",)),
    Feed("Google News: Fed & rates", gnews("Federal Reserve interest rates"), "US",
         ("federal_reserve", "interest_rates"), tier=3),
    Feed("Google News: inflation", gnews("inflation CPI PCE"), "US", ("inflation",), tier=3),
    Feed("Google News: Asian markets", gnews("Asian markets stocks Nikkei Hang Seng"), "Asia", ("asian_markets",), tier=3),
    Feed("Google News: European economy", gnews("European economy ECB eurozone"), "Europe", ("european_economy",), tier=3),
    Feed("Google News: geopolitics & markets", gnews("geopolitics markets sanctions tariffs"), "Global", ("geopolitics",), tier=3),
    Feed("Google News: crypto ETF", gnews("bitcoin ETF OR ether ETF flows"), "Global", ("etf", "crypto", "institutional"), tier=3),
    Feed("Google News: institutional crypto", gnews("institutional investors bitcoin"), "Global", ("institutional", "crypto"), tier=3),
]


def yahoo_ticker_feed(symbols: list[str]) -> Feed:
    return Feed("Yahoo Finance (company news)", f"https://finance.yahoo.com/rss/headline?s={','.join(symbols)}",
                "US", ("company_news",), tier=3)


def edgar_8k_feed(cik: int, ticker: str) -> Feed:
    return Feed(f"SEC EDGAR 8-K: {ticker}",
                f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik:010d}&type=8-K&dateb=&owner=include&count=10&output=atom",
                "US", ("sec_filings", "company_news"), official=True, tier=1)
