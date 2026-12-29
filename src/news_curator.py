"""
News Curator - Ingests fresh 7-day financial news from trusted RSS feeds
"""
import time
import urllib.error
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

MAX_ARTICLE_AGE_DAYS = 10
RSS_REQUEST_DELAY_SEC = 0.6
RSS_429_BACKOFF_SEC = 1.5
LOW_SIGNAL_SOURCES = {"facebook", "tiktok", "instagram", "x", "twitter", "youtube"}
TRUSTED_SOURCE_KEYWORDS = (
    "bloomberg",
    "reuters",
    "financial times",
    "wall street journal",
    "wsj",
    "infoquest",
    "bangkok post",
    "the standard",
    "กรุงเทพธุรกิจ",
    "krungthep",
    "ธนาคารแห่งประเทศไทย",
    "ตลาดหลักทรัพย์",
    "ก.ล.ต.",
    "สภาพัฒน์",
    "boi",
    "line today",
    "prachachat",
    "ประชาชาติ",
    "kaohoon",
    "ข่าวหุ้น",
    "thunhoon",
    "ทันหุ้น",
    "cnbc",
    "business times",
)


def _is_trusted_source(source_name: str) -> bool:
    """Return True if source name matches a trusted financial news outlet keyword."""
    norm = (source_name or "").strip().lower()
    return any(k in norm for k in TRUSTED_SOURCE_KEYWORDS)


def _parse_pub_date(pub_date: str) -> datetime:
    """Parse RSS pubDate to UTC datetime; return epoch on failure."""
    try:
        dt = parsedate_to_datetime(pub_date)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)


def fetch_rss_feed(
    query: str,
    lang: str = "th",
    region: str = "TH",
    limit: int = 8,
    max_age_days: int = MAX_ARTICLE_AGE_DAYS,
) -> List[Dict[str, Any]]:
    """Fetch articles from Google News RSS feed, filtered by recency and deduplicated."""
    articles: List[Dict[str, Any]] = []
    seen_titles = set()
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)

    try:
        encoded_q = urllib.parse.quote(query)
        url = f"https://news.google.com/rss/search?q={encoded_q}&hl={lang}&gl={region}&ceid={region}:{lang}"
        req = urllib.request.Request(url, headers=HEADERS)
        xml_data = None
        for attempt in range(2):
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    xml_data = resp.read()
                break
            except urllib.error.HTTPError as http_err:
                if http_err.code == 429 and attempt == 0:
                    print(f"[NewsCurator] HTTP 429 on '{query}', retrying in {RSS_429_BACKOFF_SEC}s...")
                    time.sleep(RSS_429_BACKOFF_SEC)
                    continue
                raise
        if xml_data is None:
            return []

        root = ET.fromstring(xml_data)
        items = root.findall(".//item")

        for item in items:
            title = item.find("title").text if item.find("title") is not None else ""
            link = item.find("link").text if item.find("link") is not None else ""
            pub_date = item.find("pubDate").text if item.find("pubDate") is not None else ""
            source_el = item.find("source")
            source_name = source_el.text if source_el is not None else "Financial News"

            pub_dt = _parse_pub_date(pub_date)
            if max_age_days > 0 and pub_dt < cutoff:
                continue

            # Clean title (Google News often appends ' - SourceName')
            clean_title = (title.rsplit(" - ", 1)[0] if " - " in title else title).strip()
            norm_key = clean_title.lower()
            if not clean_title or norm_key in seen_titles:
                continue
            seen_titles.add(norm_key)

            src_clean = source_name.strip()
            is_low_signal = src_clean.lower() in LOW_SIGNAL_SOURCES
            articles.append({
                "title": clean_title,
                "source": src_clean,
                "link": link.strip(),
                "pub_date": pub_date.strip(),
                "pub_iso": pub_dt.strftime("%Y-%m-%d"),
                "_sort_ts": pub_dt.timestamp(),
                "_low_signal": is_low_signal,
                "_trusted": _is_trusted_source(src_clean),
            })
    except Exception as e:
        print(f"[NewsCurator] Error fetching query '{query}': {e}")

    # Prefer non-social financial outlets, trusted sources, then newest articles first
    articles.sort(key=lambda a: (not a["_low_signal"], a["_trusted"], a["_sort_ts"]), reverse=True)
    cleaned = []
    for a in articles[:limit]:
        cleaned.append({
            "title": a["title"],
            "source": a["source"],
            "link": a["link"],
            "pub_date": a["pub_date"],
            "pub_iso": a["pub_iso"],
        })
    return cleaned


def _merge_dedup(groups: List[List[Dict[str, Any]]], limit: int = 8) -> List[Dict[str, Any]]:
    """Merge multiple RSS result sets, deduplicating by title and keeping high-signal freshest first."""
    merged: List[Dict[str, Any]] = []
    seen = set()
    for group in groups:
        for item in group:
            key = item["title"].lower()
            if key in seen:
                continue
            seen.add(key)
            merged.append(item)
    merged.sort(
        key=lambda a: (
            a.get("source", "").strip().lower() not in LOW_SIGNAL_SOURCES,
            _is_trusted_source(a.get("source", "")),
            a.get("pub_iso", ""),
        ),
        reverse=True,
    )
    return merged[:limit]


def get_curated_raw_news() -> Dict[str, List[Dict[str, Any]]]:
    """
    Fetch fresh (<= 7-10 day) Thai and Global financial news (8 TH + 8 Global = 16 high-signal items).
    Uses focused sub-queries with `when:7d` and polite spacing to prevent HTTP 429 rate limits.
    """
    # 1. Thai Market, Policy & Regulators (split into concise queries so `when:7d` returns fresh results)
    thai_equities = fetch_rss_feed("หุ้นไทย when:7d", lang="th", region="TH", limit=6)
    time.sleep(RSS_REQUEST_DELAY_SEC)
    thai_policy = fetch_rss_feed("SET Index OR ธปท OR ก.ล.ต. OR กนง. when:7d", lang="th", region="TH", limit=6)
    time.sleep(RSS_REQUEST_DELAY_SEC)
    thai_macro = fetch_rss_feed("เศรษฐกิจไทย OR เงินบาท OR สภาพัฒน์ when:7d", lang="th", region="TH", limit=5)
    thai_articles = _merge_dedup([thai_equities, thai_policy, thai_macro], limit=8)

    # 2. Global Economy & Commodities (Wall Street, Fed, Treasury, Oil, Gold)
    time.sleep(RSS_REQUEST_DELAY_SEC)
    global_macro = fetch_rss_feed(
        "Federal Reserve OR Wall Street OR Treasury Yield OR Inflation when:7d",
        lang="en-US",
        region="US",
        limit=6,
    )
    time.sleep(RSS_REQUEST_DELAY_SEC)
    global_commodities = fetch_rss_feed(
        "Crude Oil OR Gold Price OR US Dollar when:7d",
        lang="en-US",
        region="US",
        limit=5,
    )
    global_articles = _merge_dedup([global_macro, global_commodities], limit=8)

    return {
        "thai_articles": thai_articles,
        "global_articles": global_articles,
    }


if __name__ == "__main__":
    news = get_curated_raw_news()
    print(f"Fetched {len(news['thai_articles'])} fresh Thai news and {len(news['global_articles'])} fresh Global news.")
    for item in news["thai_articles"][:5]:
        print(f"- [{item['pub_iso']}] [{item['source']}] {item['title']}")
    print("---")
    for item in news["global_articles"][:5]:
        print(f"- [{item['pub_iso']}] [{item['source']}] {item['title']}")
