"""
Unit tests for MarketSherlock Balanced Lean & Token Optimization pipeline (v3.1-HQ).
Uses pure stdlib unittest with zero network calls and zero Telegram dispatches.
"""
import unittest
from datetime import datetime
from unittest.mock import patch

from src.ai_investigator import (
    build_article_index,
    build_investigation_prompt,
    normalize_analysis_data,
)
from src.holiday_guard import get_set_non_trading_reason
from src.news_curator import _merge_dedup
from src.notifier import send_telegram_briefing
from src.reporter import build_prerendered_html, generate_markdown_report
from src.state_manager import get_recent_history_context


def _make_mock_news():
    long_url = "https://news.google.com/rss/articles/" + ("A" * 220) + "?oc=5"
    thai = [
        {
            "title": f"ข่าวหุ้นไทยรอบสัปดาห์ที่ {i}",
            "source": "LINE TODAY",
            "link": f"{long_url}&t={i}",
            "pub_date": "Mon, 28 Dec 2026 08:00:00 GMT",
            "pub_iso": "2026-12-28",
        }
        for i in range(1, 9)
    ]
    glob = [
        {
            "title": f"Global macro weekly update {i}",
            "source": "Reuters",
            "link": f"{long_url}&g={i}",
            "pub_date": "Mon, 28 Dec 2026 08:00:00 GMT",
            "pub_iso": "2026-12-28",
        }
        for i in range(1, 9)
    ]
    return {"thai_articles": thai, "global_articles": glob}


def _make_mock_snapshot():
    return "\n".join([
        "| สินทรัพย์ / ดัชนี | สัญลักษณ์ | ราคาปิดล่าสุด | ผลตอบแทนรอบสัปดาห์ (1W) | กรอบสัปดาห์ (1W High-Low) | สัญญาณแท่งเทียน |",
        "| :--- | :--- | :---: | :---: | :---: | :---: |",
        "| **SET Index** | `^SET.BK` | 1,464.30 | +13.26 (+0.91%) | `1,449.71 - 1,470.27` | 🟢 |",
        "| **S&P 500** | `^GSPC` | 7,430.93 | +234.33 (+3.26%) | `7,181.06 - 7,436.59` | 🟢 |",
        "| **US 10Y Yield** | `^TNX` | 5.03% | +0.06 (+1.15%) | `4.97% - 5.04%` | 🟢 |",
        "| **Crude Oil (WTI)** | `CL=F` | 80.81 | -0.44 (-0.54%) | `79.89 - 85.08` | 🔴 |",
        "| **Gold (Spot/Futures)** | `GC=F` | 3,608.40 | -69.50 (-1.89%) | `3,581.60 - 3,708.00` | 🔴 |",
        "| **USD/THB** | `THB=X` | 34.07THB | +0.04 (+0.12%) | `33.88THB - 34.28THB` | ⚪ |",
    ])


class TestLeanPipeline(unittest.TestCase):
    def test_prompt_has_no_urls_and_is_lean(self):
        news = _make_mock_news()
        prompt = build_investigation_prompt(
            _make_mock_snapshot(),
            news,
            "2026-W53 (2026-12-28): หุ้นไทยปิดปีบวก | Fed คงดอกเบี้ย",
        )
        self.assertNotIn("http://", prompt)
        self.assertNotIn("https://", prompt)
        for i in range(1, 9):
            self.assertIn(f"T{i} ", prompt)
            self.assertIn(f"G{i} ", prompt)
        self.assertLess(len(prompt), 4500, f"Prompt too long: {len(prompt)} chars")

    def test_source_id_resolution_cases(self):
        news = _make_mock_news()
        _, _, lookup = build_article_index(news)
        parsed = {
            "main_stories": [
                {"source_id": "T1", "title": "Exact TH"},
                {"source_id": "[g2]", "title": "Lower bracketed GL"},
                {"source_id": "2", "title": "Numeric fallback"},
            ]
        }
        norm = normalize_analysis_data(parsed, lookup)
        self.assertEqual(norm["main_stories"][0]["source_url"], news["thai_articles"][0]["link"])
        self.assertEqual(norm["main_stories"][0]["source_name"], "LINE TODAY")
        self.assertEqual(norm["main_stories"][1]["source_url"], news["global_articles"][1]["link"])
        self.assertEqual(norm["main_stories"][1]["source_name"], "Reuters")
        self.assertEqual(norm["main_stories"][2]["source_url"], news["thai_articles"][1]["link"])
        self.assertNotIn("source_id", norm["main_stories"][0])

        # Legacy explicit URL & invalid ID fallback
        legacy_and_bad = {
            "main_stories": [
                {"source_url": "https://example.com/news", "source_name": "Example", "title": "Legacy"},
                {"source_id": "Z99", "title": "Invalid ID"},
            ]
        }
        norm2 = normalize_analysis_data(legacy_and_bad, lookup)
        self.assertEqual(norm2["main_stories"][0]["source_url"], "https://example.com/news")
        self.assertEqual(norm2["main_stories"][0]["source_name"], "Example")
        self.assertEqual(norm2["main_stories"][1]["source_url"], news["thai_articles"][0]["link"])

    def test_normalize_analysis_data_guardrails(self):
        _, _, lookup = build_article_index(_make_mock_news())
        parsed = {
            "market_sentiment": {"score": 145, "label": "UnknownLabel"},
            "bull_bear": {"bull_pct": 63},
            "asset_allocation": [
                {"asset": "Cash", "pct": 30},
                {"asset": "Thai Equity", "pct": 30},
                {"asset": "Global Equity", "pct": 30},
                {"asset": "Gold", "pct": 20},
            ],
            "main_stories": [
                {"threat_level": 9, "title": "A", "source_id": "T1"},
                {"threat_level": -2, "title": "B", "source_id": "G1"},
            ],
            "market_briefs": [{"tag": "Bonds", "headline": "Yield", "text": "Up"}],
        }
        norm = normalize_analysis_data(parsed, lookup)
        self.assertEqual(norm["market_sentiment"]["score"], 100)
        self.assertEqual(norm["market_sentiment"]["label"], "Extreme Greed")
        self.assertEqual(norm["bull_bear"]["bull_pct"], 63)
        self.assertEqual(norm["bull_bear"]["bear_pct"], 37)
        self.assertEqual(sum(a["pct"] for a in norm["asset_allocation"]), 100)
        self.assertTrue(all(a["color"].startswith("#") and len(a["color"]) == 7 for a in norm["asset_allocation"]))
        self.assertEqual(norm["main_stories"][0]["threat_level"], 5)
        self.assertEqual(norm["main_stories"][1]["threat_level"], 1)
        self.assertEqual(norm["market_briefs"][0]["tag"], "#Bonds")
        self.assertTrue(len(norm["beneficiaries"]) >= 1)
        self.assertTrue(len(norm["risks"]) >= 1)
        self.assertTrue(len(norm["strategies"]) >= 1)

        # Second allocation sum edge case (3 items summing to 30 -> normalized to 100)
        norm_alloc2 = normalize_analysis_data(
            {"asset_allocation": [{"asset": "A", "pct": 10}, {"asset": "B", "pct": 10}, {"asset": "C", "pct": 10}]},
            lookup,
        )
        self.assertEqual(sum(a["pct"] for a in norm_alloc2["asset_allocation"]), 100)

    def test_news_curator_merge_cap_and_priority(self):
        group_a = [
            {"title": "Social post 1", "source": "Facebook", "pub_iso": "2026-12-29", "link": "u1"},
            {"title": "Trusted Reuters", "source": "Reuters", "pub_iso": "2026-12-27", "link": "u2"},
        ] + [
            {"title": f"Generic {i}", "source": "SomeBlog", "pub_iso": f"2026-12-2{i % 9}", "link": f"g{i}"}
            for i in range(1, 7)
        ]
        group_b = [
            {"title": "trusted reuters", "source": "Reuters", "pub_iso": "2026-12-27", "link": "dup"},
            {"title": "Bloomberg Alert", "source": "Bloomberg", "pub_iso": "2026-12-26", "link": "u3"},
        ]
        merged = _merge_dedup([group_a, group_b], limit=8)
        self.assertEqual(len(merged), 8)
        self.assertEqual(merged[0]["source"], "Reuters")
        self.assertEqual(merged[1]["source"], "Bloomberg")
        titles_lower = [m["title"].lower() for m in merged]
        self.assertEqual(len(titles_lower), len(set(titles_lower)))

    def test_state_manager_compact_history(self):
        fake_hist = [
            {"week_id": f"2026-W{49+i}", "date": f"2026-12-0{i+1}", "topics": [{"title": f"Topic A{i}"}, {"title": f"Topic B{i}"}]}
            for i in range(5)
        ]
        with patch("src.state_manager.load_history", return_value=fake_hist):
            ctx = get_recent_history_context()
        lines = ctx.splitlines()
        self.assertEqual(len(lines), 3)
        self.assertNotIn("W49", ctx)
        self.assertNotIn("W50", ctx)
        self.assertIn("2026-W53", lines[-1])
        self.assertIn(" | ", lines[-1])

    def test_reporter_and_notifier_local_guard(self):
        news = _make_mock_news()
        _, _, lookup = build_article_index(news)
        norm = normalize_analysis_data(
            {
                "market_sentiment": {"score": 58, "label": "Neutral", "rationale": "แรงซื้อสลับขาย <จับตา>"},
                "bull_bear": {"bull_pct": 55, "summary": "กระทิงนำนิดหน่อย", "bull_drivers": ["กำไรดี"], "bear_drivers": ["ยีลด์สูง"]},
                "asset_allocation": [
                    {"asset": "เงินสด", "pct": 35},
                    {"asset": "หุ้นไทย", "pct": 25},
                    {"asset": "หุ้นโลก", "pct": 30},
                    {"asset": "ทองคำ", "pct": 10},
                ],
                "main_stories": [
                    {
                        "threat_level": 7,
                        "title": "คดี 1 หุ้นไทย <ทดสอบ>",
                        "tldr": "สรุปคม 1 ประโยค",
                        "summary": "ขยายความไม่ซ้ำ TL;DR",
                        "takeaway": "รอเบรกแนวต้าน 1,470",
                        "continuity": "ประเด็นใหม่",
                        "source_id": "T1",
                    },
                    {"threat_level": 4, "title": "คดี 2", "tldr": "T2", "summary": "S2", "takeaway": "K2", "source_id": "G1"},
                    {"threat_level": 3, "title": "คดี 3", "tldr": "T3", "summary": "S3", "takeaway": "K3", "source_id": "G2"},
                ],
                "market_briefs": [{"tag": "#Rates", "headline": "บอนด์นิ่ง", "text": "แกว่งแคบ"}],
                "watchlist": [{"time": "อังคาร 20:30 น.", "event": "ISM สหรัฐ"}],
                "beneficiaries": ["หุ้นปันผล"],
                "risks": ["พลังงาน"],
                "strategies": ["ตั้งรับโซน 1,445 จุด"],
            },
            lookup,
        )
        payload = {
            "week_id": "2026-W53",
            "date": "2026-12-29",
            "date_formatted": "29 ธันวาคม 2569",
            "time": "15:00 น.",
            "snapshot_markdown": _make_mock_snapshot(),
            "snapshot_items": [
                {"name": "SET Index", "symbol": "^SET.BK", "price_display": "1,464.30", "change_display": "+13.26 (+0.91%)", "percent_change": 0.91, "status": "🟢"},
                {"name": "S&P 500", "symbol": "^GSPC", "price_display": "7,430.93", "change_display": "+234.33 (+3.26%)", "percent_change": 3.26, "status": "🟢"},
            ],
            **norm,
        }
        md = generate_markdown_report(payload)
        self.assertIn("⭐⭐⭐⭐⭐", md)
        self.assertNotIn("⭐⭐⭐⭐⭐⭐", md)
        self.assertIn(news["thai_articles"][0]["link"], md)

        html_doc = build_prerendered_html(payload, md)
        for sec_id in ("sec-sentiment", "sec-heatmap", "sec-stories", "sec-tugwar", "sec-alloc", "sec-briefs", "sec-watchlist"):
            self.assertIn(f'id="{sec_id}"', html_doc)
        for theme in ("light", "sepia", "dark"):
            self.assertIn(f'data-theme-btn="{theme}"', html_doc)
        self.assertIn("&lt;ทดสอบ&gt;", html_doc)

        with patch.dict("os.environ", {"GITHUB_ACTIONS": "false", "FORCE_TELEGRAM": ""}, clear=False):
            self.assertFalse(send_telegram_briefing(payload))

    def test_holiday_guard_regression(self):
        self.assertIsNotNone(get_set_non_trading_reason(datetime(2026, 12, 31)))
        self.assertIsNotNone(get_set_non_trading_reason(datetime(2027, 1, 1)))
        self.assertIsNone(get_set_non_trading_reason(datetime(2027, 1, 4)))
        self.assertIsNotNone(get_set_non_trading_reason(datetime(2027, 2, 22)))


if __name__ == "__main__":
    unittest.main()
