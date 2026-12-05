"""News ingestion: fetch feeds concurrently, parse, analyze, cluster duplicates across publishers, persist."""

from __future__ import annotations

import asyncio
import calendar
from datetime import UTC, datetime, timedelta
from typing import Any

import feedparser
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import NewsItem, Watchlist
from app.news import llm
from app.news.analysis import analyze, clean_html, extractive_summary, fingerprint, jaccard
from app.news.feeds import FEEDS, Feed, edgar_8k_feed, yahoo_ticker_feed
from app.providers.fundamentals import _headers as sec_headers
from app.providers.fundamentals import cik_for
from app.providers.http import fetch
from app.reliability import as_utc, health, utcnow

MAX_AGE = timedelta(days=4)


def _published(entry: Any) -> tuple[datetime | None, bool]:
    for k in ("published_parsed", "updated_parsed"):
        t = entry.get(k)
        if t:
            return datetime.fromtimestamp(calendar.timegm(t), UTC), True
    return None, False


def parse_feed(feed: Feed, text: str, now: datetime) -> list[dict[str, Any]]:
    d = feedparser.parse(text)
    items = []
    for e in d.entries[:60]:
        url = e.get("link")
        title = clean_html(e.get("title", ""))
        if not url or not title or not str(url).startswith(("http://", "https://")):
            continue
        pub, known = _published(e)
        if pub is None:
            pub = now
        if pub > now + timedelta(minutes=10):  # clock skew / bad feed data: clamp, flag
            pub, known = now, False
        if now - pub > MAX_AGE:
            continue
        source = feed.name
        src = e.get("source")
        if isinstance(src, dict) and src.get("title"):
            source = f"{src['title']} (via Google News)"
        raw = clean_html(e.get("summary", "") or e.get("description", ""))
        if feed.url.startswith("https://news.google.com"):
            raw = ""  # Google News descriptions only repeat the headline in HTML
        items.append({"url": str(url)[:1000], "headline": title[:1000], "source": source[:128], "feed": feed.name,
                      "published_at": pub, "published_known": known, "raw_summary": raw[:4000], "feed_obj": feed})
    return items


async def _fetch_feed(feed: Feed) -> str:
    headers = sec_headers() if "sec.gov" in feed.url else None
    provider = "sec" if "sec.gov" in feed.url else "rss"
    return str(await fetch(provider, feed.url, headers=headers, as_json=False, attempts=2))


async def company_feeds() -> list[Feed]:
    with session_scope() as s:
        syms = [w.symbol for w in s.scalars(select(Watchlist)).all() if not w.symbol.startswith("^") and "=" not in w.symbol]
    feeds: list[Feed] = []
    if syms and get_settings().enable_yahoo:
        feeds.append(yahoo_ticker_feed(syms[:20]))
    for sym in syms[:12]:
        try:
            found = await cik_for(sym)
        except Exception:  # noqa: BLE001
            break
        if found:
            feeds.append(edgar_8k_feed(found[0], sym))
    return feeds


async def refresh_news() -> dict[str, Any]:
    now = utcnow()
    feeds = FEEDS + await company_feeds()
    results = await asyncio.gather(*(_fetch_feed(f) for f in feeds), return_exceptions=True)
    parsed: list[dict[str, Any]] = []
    feed_status: dict[str, Any] = {}
    for f, r in zip(feeds, results, strict=True):
        if isinstance(r, BaseException):
            feed_status[f.name] = {"ok": False, "error": f"{type(r).__name__}: {r}"[:200]}
            health.failure(f"news_feed:{f.name}", r, kind="news_feed")
            continue
        try:
            items = parse_feed(f, r, now)
        except Exception as e:  # noqa: BLE001
            feed_status[f.name] = {"ok": False, "error": f"parse error: {e}"[:200]}
            health.failure(f"news_feed:{f.name}", e, kind="news_feed")
            continue
        feed_status[f.name] = {"ok": True, "items": len(items)}
        health.success(f"news_feed:{f.name}", kind="news_feed", items=len(items))
        parsed.extend(items)
    added = store(parsed, now)
    llm_done = await enrich_with_llm() if llm.enabled() else 0
    ok = sum(1 for v in feed_status.values() if v["ok"])
    if ok == 0:
        health.failure("feed:news", "all news feeds failed", kind="feed")
    else:
        health.success("feed:news", kind="feed", feeds_ok=ok, feeds_total=len(feeds))
    return {"fetched": len(parsed), "added": added, "feeds_ok": ok, "feeds_total": len(feeds), "llm_enriched": llm_done,
            "feeds": feed_status}


def store(items: list[dict[str, Any]], now: datetime) -> int:
    added = 0
    with session_scope() as s:
        known_urls = set(s.scalars(select(NewsItem.url).where(NewsItem.retrieved_at >= now - timedelta(days=7))).all())
        recent = s.execute(select(NewsItem.id, NewsItem.headline, NewsItem.cluster_id)
                           .where(NewsItem.published_at >= now - timedelta(hours=48))).all()
        prints = [(r.id, fingerprint(r.headline), r.cluster_id) for r in recent]
        for it in sorted(items, key=lambda x: x["published_at"]):
            if it["url"] in known_urls:
                continue
            known_urls.add(it["url"])
            f: Feed = it["feed_obj"]
            a = analyze(it["headline"], it["raw_summary"], f.categories, f.official, f.tier, it["published_at"], now)
            fp = fingerprint(it["headline"])
            cluster = None
            for nid, other, cid in prints:
                if jaccard(fp, other) >= 0.5:
                    cluster = cid
                    leader = s.get(NewsItem, nid)
                    if leader is not None:
                        leader.duplicate_count += 1
                    break
            n = NewsItem(
                url=it["url"], headline=it["headline"], source=it["source"], feed=it["feed"],
                published_at=it["published_at"], retrieved_at=now, region=f.region,
                categories=a["categories"], assets=a["assets"], tickers=a["tickers"], raw_summary=it["raw_summary"],
                summary=extractive_summary(it["raw_summary"], it["headline"]), summary_method="extractive",
                ai_analysis=a["analysis"], story_type=a["story_type"],
                event_tags=a["event_tags"] + ([] if it["published_known"] else ["publish_time_unknown"]),
                sentiment=a["sentiment"], relevance=a["relevance"], volatility_relevance=a["volatility_relevance"],
                time_sensitivity=a["time_sensitivity"], confidence=a["confidence"], is_breaking=a["is_breaking"],
                cluster_id="",
            )
            s.add(n)
            s.flush()
            n.cluster_id = cluster or f"c{n.id}"
            prints.append((n.id, fp, n.cluster_id))
            added += 1
    return added


async def enrich_with_llm() -> int:
    """Claude analysis for the most relevant not-yet-enriched recent items (bounded per cycle)."""
    lim = get_settings().llm_max_summaries_per_cycle
    with session_scope() as s:
        rows = s.scalars(select(NewsItem).where(NewsItem.summary_method == "extractive",
                                                NewsItem.published_at >= utcnow() - timedelta(hours=24))
                         .order_by(NewsItem.relevance.desc()).limit(lim)).all()
        todo = [(r.id, r.headline, r.raw_summary, r.source) for r in rows]
    done = 0
    for nid, h, summ, src in todo:
        res = await llm.analyze_article(h, summ, src)
        if res is None:
            break  # failure already recorded; don't hammer the API this cycle
        with session_scope() as s:
            n = s.get(NewsItem, nid)
            if n is None:
                continue
            n.summary = res.summary
            n.summary_method = f"ai:{get_settings().anthropic_model}"
            n.ai_analysis = {"reported": res.reported, "inferred": res.inferred, "uncertain": res.uncertain,
                             "method": "llm", "affected_assets": res.affected_assets, "confidence": res.confidence}
            # Keep rule-based rumor detection: the model may not downgrade an item flagged as rumor.
            if n.story_type != "rumor_unverified":
                n.story_type = res.story_type
            sent = dict(n.sentiment)
            sent["ai"] = {"positive": res.sentiment_positive, "negative": res.sentiment_negative,
                          "neutral": res.sentiment_neutral, "by_asset": {a.asset: a.score for a in res.asset_sentiment}}
            n.sentiment = sent
            n.relevance = max(0.0, min(1.0, res.market_relevance))
            n.volatility_relevance = max(0.0, min(1.0, res.volatility_relevance))
            n.time_sensitivity = res.time_sensitivity
            n.confidence = max(0.0, min(1.0, res.confidence))
        done += 1
    return done


def item_dict(n: NewsItem, bookmarked: bool = False) -> dict[str, Any]:
    return {
        "id": n.id, "headline": n.headline, "source": n.source, "url": n.url, "feed": n.feed,
        "published_at": as_utc(n.published_at).isoformat(),  # type: ignore[union-attr]
        "retrieved_at": as_utc(n.retrieved_at).isoformat(),  # type: ignore[union-attr]
        "region": n.region, "categories": n.categories, "assets": n.assets, "tickers": n.tickers,
        "summary": n.summary, "summary_method": n.summary_method, "analysis": n.ai_analysis,
        "story_type": n.story_type, "event_tags": n.event_tags, "sentiment": n.sentiment,
        "relevance": n.relevance, "volatility_relevance": n.volatility_relevance,
        "time_sensitivity": n.time_sensitivity, "confidence": n.confidence, "is_breaking": n.is_breaking,
        "cluster_id": n.cluster_id, "duplicate_count": n.duplicate_count, "bookmarked": bookmarked,
    }
