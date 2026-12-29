"""
AI Investigator Module - Enhanced with Sentiment, Bento Threat Levels, Bull/Bear Ratio, and Asset Compass
"""
import os
import json
import re
from typing import Dict, Any, List
from google import genai
from src.config import GEMINI_MODELS, TRUSTED_SOURCES
from src.utils import get_now_bangkok, format_thai_date

def build_investigation_prompt(
    market_snapshot_text: str,
    raw_news: Dict[str, List[Dict[str, Any]]],
    history_context: str
) -> str:
    """Build detailed weekly investigative prompt with grounding news, 1W candlestick performance, and requirements."""
    now = get_now_bangkok()
    thai_date = format_thai_date(now)
    
    # Format Thai news articles
    thai_news_text = ""
    for idx, item in enumerate(raw_news.get("thai_articles", []), 1):
        d = item.get("pub_iso") or item.get("pub_date", "")
        thai_news_text += f"{idx}. [{d}] [{item['source']}] {item['title']}\n   URL: {item['link']}\n"
        
    # Format Global news articles
    global_news_text = ""
    for idx, item in enumerate(raw_news.get("global_articles", []), 1):
        d = item.get("pub_iso") or item.get("pub_date", "")
        global_news_text += f"{idx}. [{d}] [{item['source']}] {item['title']}\n   URL: {item['link']}\n"

    prompt = f"""คุณคือหัวหน้านักยุทธศาสตร์และนักวิเคราะห์ภาพใหญ่ (Macro & Weekly Candlestick Strategist) แห่ง 'MarketSherlock Weekly Cockpit'
ภารกิจ: สรุปภาพรวมและวิเคราะห์พลวัตการลงทุนรอบ 1 สัปดาห์ที่ผ่านมา (1-Week Retrospective) และวางหมากยุทธศาสตร์แท่งเทียนสัปดาห์ใหม่ สำหรับวันที่ {thai_date}

ข้อมูลผลตอบแทนรอบสัปดาห์ (1W Market Performance & Weekly Range):
{market_snapshot_text}

ประวัติการวิเคราะห์สัปดาห์ก่อนหน้า (ใช้ตรวจสอบความต่อเนื่องของภาพใหญ่):
{history_context}

ข่าวสารและพัฒนาการเชิงโครงสร้างสำคัญในรอบสัปดาห์:
[ข่าวตลาดไทย & หน่วยงานกำกับ (SET, BOT, สภาพัฒน์, BOI, ก.ล.ต.)]
{thai_news_text}

[ข่าวตลาดโลก & เศรษฐกิจมหภาค (Fed, Wall Street, บอนด์ยีลด์, น้ำมัน, ทองคำ)]
{global_news_text}

กติกาสำคัญ (ต้องปฏิบัติตามอย่างเคร่งครัด):
1. `main_stories` ต้องมี **ครบ 3 ประเด็นสำคัญที่ไม่ซ้ำกัน** (3 รายการเท่านั้น — ห้ามส่ง 1 หรือ 2 รายการ) โดยผสมผสานข่าวไทยและข่าวโลก/สินค้าโภคภัณฑ์ที่เกิดขึ้นจริงในรอบ 7 วันล่าสุด
2. ห้ามนำหัวข้อที่ซ้ำกับประวัติสัปดาห์ก่อนหน้ามาเป็นประเด็นหลักซ้ำ ๆ เว้นแต่มีข่าวใหม่ที่มีวันที่อยู่ในรอบ 7 วันล่าสุดและมีความคืบหน้าที่แตกต่างชัดเจน
3. `market_briefs` ให้มี 3–4 รายการ และ `watchlist` ให้มี 3 รายการสำหรับสัปดาห์ใหม่นี้
4. ใช้ `source_url` และ `source_name` จากรายการข่าวข้างต้นเท่านั้น ห้ามแต่ง URL เอง

ตอบกลับเป็น JSON เท่านั้น (Strict JSON) ตามโครงสร้างนี้:
{{
  "market_sentiment": {{
    "score": 45,
    "label": "Neutral หรือ Fear หรือ Greed หรือ Extreme Fear หรือ Extreme Greed",
    "rationale": "สรุปอารมณ์ตลาดรอบสัปดาห์ 1 ประโยค (ประเมินจากบอนด์ยีลด์ ดอลลาร์ และสินทรัพย์เสี่ยง)"
  }},
  "bull_bear": {{
    "bull_pct": 45,
    "bear_pct": 55,
    "summary": "สรุปพลังกระทิง vs หมีรอบ 1 สัปดาห์ที่ผ่านมา 1 ประโยค",
    "bull_drivers": ["ปัจจัยหนุนรอบสัปดาห์ที่ 1", "ปัจจัยหนุนรอบสัปดาห์ที่ 2"],
    "bear_drivers": ["ปัจจัยกดดันรอบสัปดาห์ที่ 1", "ปัจจัยกดดันรอบสัปดาห์ที่ 2"]
  }},
  "asset_allocation": [
    {{"asset": "เงินสด & ตราสารหนี้สั้น", "pct": 40, "color": "#06b6d4"}},
    {{"asset": "หุ้นไทยคุณค่า & ปันผลสูง", "pct": 25, "color": "#10b981"}},
    {{"asset": "หุ้นโลก / สินทรัพย์เติบโต", "pct": 25, "color": "#3b82f6"}},
    {{"asset": "ทองคำ & สินทรัพย์ทางเลือก", "pct": 10, "color": "#f59e0b"}}
  ],
  "main_stories": [
    {{
      "threat_level": 5,
      "title": "ประเด็นที่ 1 (เช่น ข่าวไทย/นโยบายตลาดทุนที่เกิดขึ้นในรอบ 7 วันนี้)",
      "tldr": "สรุปหมัดเด็ด 1 สัปดาห์ที่ผ่านมาเกิดอะไรขึ้น 1 ประโยคสั้นๆ",
      "summary": "เนื้อหาเจาะลึกสิ่งที่เกิดขึ้นรอบ 7 วันที่ผ่านมา และความสำคัญเชิงโครงสร้าง 2-3 ประโยค",
      "takeaway": "Actionable Takeaway สำหรับการวางแผนแท่งเทียนสัปดาห์ใหม่",
      "continuity": "พัฒนาการสำคัญเมื่อเทียบกับสัปดาห์ก่อนหน้า (หรือ 'ประเด็นใหม่ประจำสัปดาห์')",
      "source_name": "ชื่อแหล่งข่าวที่น่าเชื่อถือ",
      "source_url": "URL ข่าวจริงจากรายการข้างต้น"
    }},
    {{
      "threat_level": 4,
      "title": "ประเด็นที่ 2 (เช่น เศรษฐกิจมหภาคโลก/Fed/Wall Street ในรอบ 7 วันนี้)",
      "tldr": "สรุปหมัดเด็ด 1 ประโยคสั้นๆ",
      "summary": "เนื้อหาเจาะลึก 2-3 ประโยค",
      "takeaway": "Actionable Takeaway สำหรับแท่งเทียนสัปดาห์ใหม่",
      "continuity": "พัฒนาการสำคัญเมื่อเทียบกับสัปดาห์ก่อนหน้า (หรือ 'ประเด็นใหม่ประจำสัปดาห์')",
      "source_name": "ชื่อแหล่งข่าวที่น่าเชื่อถือ",
      "source_url": "URL ข่าวจริงจากรายการข้างต้น"
    }},
    {{
      "threat_level": 4,
      "title": "ประเด็นที่ 3 (เช่น ค่าเงิน/บอนด์ยีลด์/ทองคำ/น้ำมัน หรือ Sector เด่นในรอบ 7 วันนี้)",
      "tldr": "สรุปหมัดเด็ด 1 ประโยคสั้นๆ",
      "summary": "เนื้อหาเจาะลึก 2-3 ประโยค",
      "takeaway": "Actionable Takeaway สำหรับแท่งเทียนสัปดาห์ใหม่",
      "continuity": "พัฒนาการสำคัญเมื่อเทียบกับสัปดาห์ก่อนหน้า (หรือ 'ประเด็นใหม่ประจำสัปดาห์')",
      "source_name": "ชื่อแหล่งข่าวที่น่าเชื่อถือ",
      "source_url": "URL ข่าวจริงจากรายการข้างต้น"
    }}
  ],
  "market_briefs": [
    {{
      "tag": "#หมวดหมู่ เช่น #Bonds #Equities #Commodities #CentralBanks",
      "headline": "พาดหัวสั้นสรุปสัปดาห์",
      "text": "เนื้อหาพัฒนาการรอบ 1 สัปดาห์ 1 บรรทัด"
    }}
  ],
  "watchlist": [
    {{
      "time": "วัน/เวลา ในสัปดาห์ใหม่นี้ เช่น วันอังคาร 20:30 น. หรือ ปลายสัปดาห์",
      "event": "ตัวเลขเศรษฐกิจหรือวาระสำคัญที่จะกำหนดทิศทางแท่งเทียนสัปดาห์นี้"
    }}
  ],
  "beneficiaries": [
    "กลุ่มสินทรัพย์ที่แท่งเทียน 1W ได้เปรียบในสัปดาห์นี้"
  ],
  "risks": [
    "กลุ่มสินทรัพย์ที่แท่งเทียน 1W ส่อแววพักฐาน/เสี่ยงในสัปดาห์นี้"
  ],
  "strategies": [
    "กลยุทธ์หลักประจำสัปดาห์ (Weekly Strategy & Key Pivot Levels)"
  ]
}}
"""
    return prompt

def extract_json_from_response(text: str) -> Dict[str, Any]:
    """Clean markdown formatting and extract JSON object."""
    cleaned = re.sub(r"^```(?:json)?\s*", "", text.strip(), flags=re.MULTILINE)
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
    history_context: str
) -> Dict[str, Any]:
    """Run AI investigation through Gemini models with automatic fallback."""
    prompt = build_investigation_prompt(market_snapshot_text, raw_news, history_context)
    client = genai.Client()
    
    last_error = None
    for model_name in GEMINI_MODELS:
        try:
            print(f"[AIInvestigator] Querying Gemini model: {model_name} (Interactions API)...")
            gen_cfg: Dict[str, Any] = {"temperature": 0.4}
            if "lite" not in model_name:
                gen_cfg["thinking_level"] = "low"
            try:
                interaction = client.interactions.create(
                    model=model_name,
                    input=prompt,
                    generation_config=gen_cfg,
                    response_format={"type": "text", "mime_type": "application/json"},
                )
            except Exception:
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
            if len(stories) < 3:
                print(f"[AIInvestigator] ⚠️ Warning: {model_name} returned {len(stories)} main_stories (expected 3).")
            print(f"[AIInvestigator] Successfully generated analysis using {model_name} ({len(stories)} stories)")
            return parsed_data
        except Exception as e:
            print(f"[AIInvestigator] Model {model_name} encountered issue: {e}")
            last_error = e
            continue
            
    raise RuntimeError(f"All Gemini models failed: {last_error}")
