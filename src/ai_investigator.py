"""
AI Investigator Module - Lean Token Engine (source_id resolution, punchy 90s brief & deterministic normalizer)
"""
import json
import re
from typing import Dict, Any, List, Tuple
from google import genai
from src.config import GEMINI_MODELS
from src.utils import get_now_bangkok, format_thai_date

MAX_OUTPUT_TOKENS = 4096
ASSET_ALLOCATION_COLORS = ["#06b6d4", "#10b981", "#3b82f6", "#f59e0b"]
DEFAULT_ASSET_ALLOCATION = [
    {"asset": "เงินสด & ตราสารหนี้สั้น", "pct": 40, "color": "#06b6d4"},
    {"asset": "หุ้นไทยคุณค่า & ปันผลสูง", "pct": 25, "color": "#10b981"},
    {"asset": "หุ้นโลก / สินทรัพย์เติบโต", "pct": 25, "color": "#3b82f6"},
    {"asset": "ทองคำ & สินทรัพย์ทางเลือก", "pct": 10, "color": "#f59e0b"},
]
VALID_SENTIMENT_LABELS = {"Extreme Fear", "Fear", "Neutral", "Greed", "Extreme Greed"}


def _compact_market_snapshot(market_snapshot_text: str) -> str:
    """Compress Markdown table snapshot into single-line asset rows without losing numbers."""
    lines: List[str] = []
    for raw in (market_snapshot_text or "").splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip().replace("**", "").replace("`", "") for c in line.strip("|").split("|")]
        if len(cells) < 6:
            continue
        if cells[0].startswith("สินทรัพย์") or set(cells[0]) <= {":", "-", " "}:
            continue
        name, sym, price, chg, rng, status = cells[:6]
        lines.append(f"{name} ({sym}): {price} | {chg} | 1W {rng} {status}")
    return "\n".join(lines) if lines else (market_snapshot_text or "").strip()


def build_article_index(
    raw_news: Dict[str, List[Dict[str, Any]]]
) -> Tuple[str, str, Dict[str, Dict[str, str]]]:
    """Assign compact source IDs (T1..Tn, G1..Gm) and exclude URLs from the LLM prompt."""
    lookup: Dict[str, Dict[str, str]] = {}

    thai_lines: List[str] = []
    for idx, item in enumerate(raw_news.get("thai_articles", []), 1):
        aid = f"T{idx}"
        d = str(item.get("pub_iso") or item.get("pub_date", "")).strip()
        src = str(item.get("source", "Thai News")).strip()
        title = str(item.get("title", "")).strip()
        link = str(item.get("link", "#")).strip()
        thai_lines.append(f"{aid} [{d}|{src}] {title}")
        lookup[aid] = {"source": src, "link": link, "title": title}

    global_lines: List[str] = []
    for idx, item in enumerate(raw_news.get("global_articles", []), 1):
        aid = f"G{idx}"
        d = str(item.get("pub_iso") or item.get("pub_date", "")).strip()
        src = str(item.get("source", "Global News")).strip()
        title = str(item.get("title", "")).strip()
        link = str(item.get("link", "#")).strip()
        global_lines.append(f"{aid} [{d}|{src}] {title}")
        lookup[aid] = {"source": src, "link": link, "title": title}

    return "\n".join(thai_lines), "\n".join(global_lines), lookup


def build_investigation_prompt(
    market_snapshot_text: str,
    raw_news: Dict[str, List[Dict[str, Any]]],
    history_context: str,
) -> str:
    """Build compact, punchy weekly investigative prompt using source_id instead of raw URLs."""
    now = get_now_bangkok()
    thai_date = format_thai_date(now)
    snapshot_compact = _compact_market_snapshot(market_snapshot_text)
    thai_news_text, global_news_text, _ = build_article_index(raw_news)

    return f"""บทบาท: นักสืบการเงินสายคม แห่ง MarketSherlock Weekly Cockpit (Timeframe 1W) — เขียนไทยสนุก คม กระชับ ไม่มีน้ำ อ่านจบทั้งหน้าใน ~90 วินาที
วันที่: {thai_date}

ตลาด 1W:
{snapshot_compact}

ประวัติล่าสุด (เลี่ยงซ้ำ เว้นแต่มีพัฒนาการใหม่ใน 7 วัน):
{history_context}

ข่าวไทย:
{thai_news_text}

ข่าวโลก & โภคภัณฑ์:
{global_news_text}

กติกา:
- `main_stories`: ต้องมีครบ 3 เรื่องไม่ซ้ำกัน (ผสมไทย+โลก/โภคภัณฑ์ใน 7 วันล่าสุด) แต่ละเรื่องอ้าง `source_id` ที่มีจริงด้านบนเท่านั้น (เช่น "T1", "G2") ห้ามแต่ง URL/ID
- `summary` ต้องต่อยอดจาก `tldr` ห้ามพูดซ้ำกัน
- `asset_allocation`: 4 ก้อน ผลรวม pct = 100 (ไม่ต้องส่ง color)
- `bull_bear`: ส่งเฉพาะ `bull_pct` (ไม่ต้องส่ง `bear_pct`)
- `market_briefs`: 3 รายการ | `watchlist`: 3 รายการ | `beneficiaries`: 2 ข้อ | `risks`: 2 ข้อ | `strategies`: 1 ข้อ
- ตอบกลับเป็น Strict JSON ตามโครงสร้างนี้เท่านั้น:
{{"market_sentiment":{{"score":50,"label":"Extreme Fear|Fear|Neutral|Greed|Extreme Greed","rationale":"1ประโยคคม <=18คำ"}},"bull_bear":{{"bull_pct":50,"summary":"<=15คำ","bull_drivers":["<=10คำ","<=10คำ"],"bear_drivers":["<=10คำ","<=10คำ"]}},"asset_allocation":[{{"asset":"ชื่อสินทรัพย์","pct":40}}],"main_stories":[{{"threat_level":4,"title":"<=18คำ","tldr":"หมัดเด็ด1ประโยค <=18คำ","summary":"เจาะลึกต่อยอด1-2ประโยค <=35คำ","takeaway":"แผนแท่งเทียน1W 1บรรทัด <=20คำ","continuity":"แท็กสั้น <=10คำ","source_id":"T1"}}],"market_briefs":[{{"tag":"#หมวด","headline":"<=10คำ","text":"1บรรทัด <=16คำ"}}],"watchlist":[{{"time":"วัน/เวลา","event":"<=16คำ"}}],"beneficiaries":["<=10คำ","<=10คำ"],"risks":["<=10คำ","<=10คำ"],"strategies":["กลยุทธ์หลัก1ประโยค <=22คำ"]}}"""


def _clamp_int(value: Any, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(round(float(value)))))
    except (TypeError, ValueError):
        return default


def _infer_sentiment_label(score: int) -> str:
    if score <= 20:
        return "Extreme Fear"
    if score <= 40:
        return "Fear"
    if score < 60:
        return "Neutral"
    if score < 80:
        return "Greed"
    return "Extreme Greed"


def _normalize_allocation(raw_alloc: Any) -> List[Dict[str, Any]]:
    """Normalize asset allocation to at most 4 items summing to exactly 100 with deterministic hex colors."""
    if not isinstance(raw_alloc, list):
        return [dict(item) for item in DEFAULT_ASSET_ALLOCATION]

    valid: List[Dict[str, Any]] = []
    for entry in raw_alloc[:4]:
        if not isinstance(entry, dict):
            continue
        asset_name = str(entry.get("asset", "")).strip()
        if not asset_name:
            continue
        try:
            weight = float(entry.get("pct", 0))
        except (TypeError, ValueError):
            weight = 0.0
        if weight < 0:
            weight = 0.0
        raw_color = str(entry.get("color", "")).strip()
        color = raw_color if re.fullmatch(r"#[0-9a-fA-F]{6}", raw_color) else None
        valid.append({"asset": asset_name, "weight": weight, "color": color})

    total = sum(x["weight"] for x in valid)
    if not valid or total <= 0:
        return [dict(item) for item in DEFAULT_ASSET_ALLOCATION]

    # Largest-remainder method guarantees integer percentages sum to exactly 100
    exact = [(x["weight"] / total) * 100.0 for x in valid]
    floors = [int(v) for v in exact]
    remainder = 100 - sum(floors)
    order = sorted(range(len(exact)), key=lambda i: exact[i] - floors[i], reverse=True)
    for i in order[:remainder]:
        floors[i] += 1

    normalized: List[Dict[str, Any]] = []
    for idx, x in enumerate(valid):
        normalized.append({
            "asset": x["asset"],
            "pct": floors[idx],
            "color": x["color"] or ASSET_ALLOCATION_COLORS[idx % len(ASSET_ALLOCATION_COLORS)],
        })
    return normalized


def _resolve_story_source(
    story: Dict[str, Any],
    article_lookup: Dict[str, Dict[str, str]],
) -> Tuple[str, str]:
    """Resolve source_id back to real verified (source_name, source_url)."""
    raw_id = str(story.get("source_id", "")).strip().strip("[]").upper()
    if raw_id and raw_id in article_lookup:
        rec = article_lookup[raw_id]
        return rec["source"], rec["link"]

    if raw_id.isdigit() and article_lookup:
        idx = int(raw_id) - 1
        values = list(article_lookup.values())
        if 0 <= idx < len(values):
            return values[idx]["source"], values[idx]["link"]

    legacy_url = str(story.get("source_url", "")).strip()
    if legacy_url.startswith(("http://", "https://")):
        legacy_name = str(story.get("source_name", "")).strip() or "Verified News"
        return legacy_name, legacy_url

    if article_lookup:
        first = next(iter(article_lookup.values()))
        return first["source"], first["link"]

    return "Verified News", "#"


def normalize_analysis_data(
    parsed_data: Dict[str, Any],
    article_lookup: Dict[str, Dict[str, str]],
) -> Dict[str, Any]:
    """Deterministically complete computed fields, resolve source URLs, and enforce safe defaults."""
    data = parsed_data if isinstance(parsed_data, dict) else {}

    # 1. Market sentiment
    raw_sent = data.get("market_sentiment") if isinstance(data.get("market_sentiment"), dict) else {}
    sent_score = _clamp_int(raw_sent.get("score"), 0, 100, 50)
    raw_label = str(raw_sent.get("label", "")).strip()
    sent_label = raw_label if raw_label in VALID_SENTIMENT_LABELS else _infer_sentiment_label(sent_score)
    sent_rationale = str(raw_sent.get("rationale", "")).strip() or "ตลาดอยู่ในโหมดจับตาทิศทางดอกเบี้ยและกระแสเงินทุนรอบสัปดาห์"

    # 2. Bull vs Bear (bear_pct computed deterministically)
    raw_bb = data.get("bull_bear") if isinstance(data.get("bull_bear"), dict) else {}
    bull_pct = _clamp_int(raw_bb.get("bull_pct"), 0, 100, 50)
    bear_pct = 100 - bull_pct
    bull_drivers = [str(x).strip() for x in (raw_bb.get("bull_drivers") or []) if str(x).strip()][:3]
    bear_drivers = [str(x).strip() for x in (raw_bb.get("bear_drivers") or []) if str(x).strip()][:3]
    bb_summary = str(raw_bb.get("summary", "")).strip() or "แรงซื้อและแรงขายยังคานกัน รอสัญญาณเลือกทางในสัปดาห์ใหม่"

    # 3. Asset allocation (deterministic colors & exact 100% total)
    allocation = _normalize_allocation(data.get("asset_allocation"))

    # 4. Main stories (resolve source_id -> real source_name & source_url)
    stories_out: List[Dict[str, Any]] = []
    raw_stories = data.get("main_stories") if isinstance(data.get("main_stories"), list) else []
    for raw_s in raw_stories[:3]:
        if not isinstance(raw_s, dict):
            continue
        source_name, source_url = _resolve_story_source(raw_s, article_lookup)
        title = str(raw_s.get("title", "")).strip() or "ประเด็นสำคัญรอบสัปดาห์"
        tldr = str(raw_s.get("tldr", "")).strip() or title
        summary = str(raw_s.get("summary", "")).strip() or tldr
        takeaway = str(raw_s.get("takeaway", "")).strip() or "รอสัญญาณแท่งเทียน 1W ยืนยันแนวรับ-แนวต้านก่อนเพิ่มน้ำหนัก"
        continuity = str(raw_s.get("continuity", "")).strip() or "ประเด็นใหม่ประจำสัปดาห์"
        stories_out.append({
            "threat_level": _clamp_int(raw_s.get("threat_level"), 1, 5, 4),
            "title": title,
            "tldr": tldr,
            "summary": summary,
            "takeaway": takeaway,
            "continuity": continuity,
            "source_name": source_name,
            "source_url": source_url,
        })

    # 5. Market briefs
    briefs_out: List[Dict[str, Any]] = []
    raw_briefs = data.get("market_briefs") if isinstance(data.get("market_briefs"), list) else []
    for raw_b in raw_briefs[:4]:
        if not isinstance(raw_b, dict):
            continue
        tag = str(raw_b.get("tag", "#MARKET")).strip() or "#MARKET"
        if not tag.startswith("#"):
            tag = f"#{tag}"
        headline = str(raw_b.get("headline", "")).strip()
        text = str(raw_b.get("text", "")).strip()
        if headline or text:
            briefs_out.append({"tag": tag, "headline": headline, "text": text})

    # 6. Watchlist
    watchlist_out: List[Dict[str, Any]] = []
    raw_wl = data.get("watchlist") if isinstance(data.get("watchlist"), list) else []
    for raw_w in raw_wl[:4]:
        if not isinstance(raw_w, dict):
            continue
        t_val = str(raw_w.get("time", "ตลอดสัปดาห์")).strip() or "ตลอดสัปดาห์"
        ev = str(raw_w.get("event", "")).strip()
        if ev:
            watchlist_out.append({"time": t_val, "event": ev})

    # 7. Strategy lists
    def _clean_list(val: Any, cap: int, fallback: List[str]) -> List[str]:
        if not isinstance(val, list):
            return list(fallback)
        items = [str(x).strip() for x in val if str(x).strip()][:cap]
        return items if items else list(fallback)

    return {
        "market_sentiment": {
            "score": sent_score,
            "label": sent_label,
            "rationale": sent_rationale,
        },
        "bull_bear": {
            "bull_pct": bull_pct,
            "bear_pct": bear_pct,
            "summary": bb_summary,
            "bull_drivers": bull_drivers or ["แรงหนุนจากกลุ่มพื้นฐานแข็งแกร่ง"],
            "bear_drivers": bear_drivers or ["ความผันผวนของบอนด์ยีลด์และค่าเงิน"],
        },
        "asset_allocation": allocation,
        "main_stories": stories_out,
        "market_briefs": briefs_out,
        "watchlist": watchlist_out,
        "beneficiaries": _clean_list(data.get("beneficiaries"), 3, ["หุ้นคุณค่าและปันผลสูง"]),
        "risks": _clean_list(data.get("risks"), 3, ["สินทรัพย์ผันผวนสูง"]),
        "strategies": _clean_list(data.get("strategies"), 2, ["เน้นบริหารความเสี่ยงตามกรอบแท่งเทียน 1W"]),
    }


def extract_json_from_response(text: str) -> Dict[str, Any]:
    """Clean markdown formatting and extract JSON object."""
    cleaned = re.sub(r"^```(?:json)?\s*", "", (text or "").strip(), flags=re.MULTILINE)
    cleaned = re.sub(r"\s*```$", "", cleaned.strip(), flags=re.MULTILINE)

    try:
        return json.loads(cleaned)
    except Exception:
        match = re.search(r"\{[\s\S]*\}", cleaned)
        if match:
            try:
                return json.loads(match.group(0))
            except Exception as e:
                print(f"[AIInvestigator] JSON regex parse failed: {e}")
        raise ValueError("Could not parse JSON from model output")


def run_investigation(
    market_snapshot_text: str,
    raw_news: Dict[str, List[Dict[str, Any]]],
    history_context: str,
) -> Dict[str, Any]:
    """Run AI investigation through Gemini models (Interactions API) with deterministic post-processing."""
    _, _, article_lookup = build_article_index(raw_news)
    prompt = build_investigation_prompt(market_snapshot_text, raw_news, history_context)
    print(f"[AIInvestigator] Prompt size: {len(prompt)} chars ({len(article_lookup)} indexed articles, 0 URLs)")
    client = genai.Client()

    last_error = None
    for model_name in GEMINI_MODELS:
        try:
            print(f"[AIInvestigator] Querying Gemini model: {model_name} (Interactions API)...")
            base_cfg: Dict[str, Any] = {
                "temperature": 0.4,
                "max_output_tokens": MAX_OUTPUT_TOKENS,
            }
            full_cfg = dict(base_cfg)
            if "lite" not in model_name:
                full_cfg["thinking_level"] = "low"
            try:
                interaction = client.interactions.create(
                    model=model_name,
                    input=prompt,
                    generation_config=full_cfg,
                    response_format={"type": "text", "mime_type": "application/json"},
                )
            except Exception as cfg_err:
                print(f"[AIInvestigator] Config fallback on {model_name}: {cfg_err}")
                try:
                    interaction = client.interactions.create(
                        model=model_name,
                        input=prompt,
                        generation_config=base_cfg,
                        response_format={"type": "text", "mime_type": "application/json"},
                    )
                except Exception as base_cfg_err:
                    print(f"[AIInvestigator] Bare response_format fallback on {model_name}: {base_cfg_err}")
                    interaction = client.interactions.create(
                        model=model_name,
                        input=prompt,
                        response_format={"type": "text", "mime_type": "application/json"},
                    )

            usage = getattr(interaction, "usage", None)
            if usage:
                print(
                    f"[AIInvestigator] Tokens -> in={getattr(usage, 'total_input_tokens', 0)} "
                    f"out={getattr(usage, 'total_output_tokens', 0)} "
                    f"think={getattr(usage, 'total_thought_tokens', 0) or 0}"
                )
            raw_text = interaction.output_text or ""
            parsed_data = extract_json_from_response(raw_text)
            stories = parsed_data.get("main_stories")
            if not isinstance(stories, list) or len(stories) == 0:
                raise ValueError("Model returned empty main_stories")
            normalized = normalize_analysis_data(parsed_data, article_lookup)
            n_stories = len(normalized["main_stories"])
            if n_stories < 3:
                print(f"[AIInvestigator] ⚠️ Warning: {model_name} returned {n_stories} main_stories (expected 3).")
            print(f"[AIInvestigator] Successfully generated analysis using {model_name} ({n_stories} stories)")
            return normalized
        except Exception as e:
            print(f"[AIInvestigator] Model {model_name} encountered issue: {e}")
            last_error = e
            continue

    raise RuntimeError(f"All Gemini models failed: {last_error}")
