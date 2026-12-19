"""Agent Core - Main orchestration logic for the Tourism Agent.

Refactored to a modular architecture:

  AgentCore          - orchestrator (flow control only)
  IntentRouter       - intent classification + entity extraction
  ToolDispatcher     - unified tool call quota + per-domain handlers
  ErrorHandler       - structured error classification + logging
  LanguageManager    - i18n labels + translations

Rule-based keyword detection and per-tool logic have been moved out of
this file into dedicated modules. AgentCore now only manages the
execution lifecycle: safety -> intent -> tool dispatch -> LLM loop ->
synthesis -> result.

Key correctness fixes (P0/P1):
- Tool call quota and LLM round limit are managed separately.
- required_tools_met tracks *successful* execution, not merely called.
- Multi-intent queries verify each required tool independently.
- Dedup/cache ownership lives in ToolDispatcher only.
- Synthesis prompt is single-sourced (no sys_prompt/combined_prompt drift).
- _synthesize_answer split into Context / Prompt / LLM / Fallback builders.
- Multi-district attraction filtering supported.
- Language is resolved once and used consistently end-to-end.
- Structured fallback uses explicit data, not keyword guessing.
- RetryPolicy + error classification keeps error reasons.
"""

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from src.llm.client import create_llm_client as create_kilo_llm_client
from src.agent_core.tool_executor import ToolExecutor
from src.agent_core.message_formatter import MessageFormatter
from src.agent_core.intent_router import IntentRouter, IntentType, RouteDecision
from src.agent_core.tool_dispatcher import ToolDispatcher
from src.agent_core.error_handler import ErrorHandler
from src.agent_core.language_manager import language_manager, LanguageManager
from src.state import AgentState, initialize_state
from src.tools import get_tool_registry
from src.safety import get_guardrails_pipeline, SafetyAction
from src.geo import resolver
from src.observability import get_logger

logger = get_logger(__name__)

# Empty fallback synthesis context used when there is no usable context but a
# structured rule-based fallback is still required. Kept in one place so the
# LLM and fallback paths agree on limits (P2-13).
EMPTY_SYNTHESIS_CONTEXT: Dict[str, Any] = {
    "context_lines": [],
    "max_attractions": 5,
    "max_knowledge": 3,
}


# ---------------------------------------------------------------------------
# Module-level helpers (backward compatible)
# ---------------------------------------------------------------------------

# OUT_OF_SCOPE intent code -> 自然中文標籤，避免英文程式變數外露給使用者
OUT_OF_SCOPE_LABELS_ZH = {
    "hotel": "住宿/飯店預訂",
    "restaurant": "餐廳/美食訂位",
    "transport": "大眾運輸時刻表與路線導航",
    "event": "活動/節慶資訊",
    "accommodation": "住宿/飯店預訂",
    "knowledge": "知識庫查詢",
}


def _intent_label_zh(intent_code: str) -> str:
    """將英文意圖代碼轉為自然中文標籤。"""
    return OUT_OF_SCOPE_LABELS_ZH.get(intent_code, intent_code)


# Out-of-scope refusal messages per language.
OUT_OF_SCOPE_MSGS: Dict[str, Dict[str, str]] = {
    "zh-TW": {
        "city": (
            "抱歉，目前本服務的示範範圍僅限於「{city_full}」觀光諮詢。\n"
            "您詢問的「{refused_city}」尚未納入服務區，無法提供該地區的天氣與景點資訊。\n"
            "若您有關於{city_full}的天氣或景點需求，歡迎直接告訴我，我很樂意協助。"
        ),
        "weather": (
            "抱歉，目前本服務的天氣預報僅提供未來 7 天內的資料。\n"
            "您詢問的日期已超過預報範圍（{reason}），無法提供該日期的天氣資訊。\n"
            "若您有關於{city_full}未來 7 天內的天氣需求，歡迎直接告訴我，我很樂意協助。"
        ),
        "intent": (
            "抱歉，目前本服務僅提供「天氣查詢」與「景點推薦」兩項服務。\n"
            "您詢問的「{refused_zh}」尚未納入服務項目，無法提供相關資訊。\n"
            "若您有關於{city_full}的天氣或景點需求，歡迎直接告訴我，我很樂意協助。"
        ),
    },
    "en": {
        "city": (
            "Sorry, this service is currently limited to tourism inquiries for \"{city_full}\".\n"
            "Your inquiry about \"{refused_city}\" is not yet included in the service area, so I cannot provide weather and attraction information for that area.\n"
            "If you have any weather or attraction needs for {city_full}, please let me know and I'd be happy to help."
        ),
        "weather": (
            "Sorry, this service's weather forecast only provides data for the next 7 days.\n"
            "Your requested date is beyond the forecast range ({reason}), so I cannot provide weather information for that date.\n"
            "If you have any weather needs for {city_full} within the next 7 days, please let me know and I'd be happy to help."
        ),
        "intent": (
            "Sorry, this service currently only provides \"weather query\" and \"attraction recommendation\" two services.\n"
            "Your inquiry about \"{refused_zh}\" is not yet included in the service items, so I cannot provide related information.\n"
            "If you have any weather or attraction needs for {city_full}, please let me know and I'd be happy to help."
        ),
    },
    "ja": {
        "city": (
            "申し訳ありません。このサービスは現在、「{city_full}」の観光問い合わせに限定されています。\n"
            "お問い合わせの「{refused_city}」はまだサービスエリアに含まれていないため、その地域の天気や観光情報を提供できません。\n"
            "{city_full}の天気や観光についてのご要望がございましたら、お知らせいただければ喜んでお手伝いします。"
        ),
        "weather": (
            "申し訳ありません。このサービスの天気予報は今後7日間のみのデータを提供しています。\n"
            "お問い合わせの日付は予報範囲を超えています（{reason}）、そのためその日付の天気情報を提供できません。\n"
            "今後7日以内の{city_full}の天気についてのご要望がございましたら、お知らせください。"
        ),
        "intent": (
            "申し訳ありません。このサービスは現在、「天気問い合わせ」と「観光地推奨」の2つのサービスのみを提供しています。\n"
            "お問い合わせの「{refused_zh}」はまだサービス項目に含まれていないため、関連情報を提供できません。\n"
            "{city_full}の天気や観光についてのご要望がございましたら、お知らせください。"
        ),
    },
}


def _out_of_scope_message(kind: str, language: str, **kwargs) -> str:
    """Return a language-appropriate out-of-scope refusal message."""
    lang = language_manager.resolve(language)
    msgs = OUT_OF_SCOPE_MSGS.get(lang, OUT_OF_SCOPE_MSGS["zh-TW"])
    template = msgs.get(kind, msgs.get("city", ""))
    return template.format(**kwargs)


# ---------------------------------------------------------------------------
# Tracking / policy helpers (P0/P2)
# ---------------------------------------------------------------------------

class RequiredToolsTracker:
    """Tracks which required tools have been *successfully* executed.

    A tool is marked "met" only when its execution result reports success
    *and* returns usable data (not just success=True with empty content).
    For search_attractions, results are also verified against the searched
    district/category/keyword so the agent never answers with irrelevant data.
    """

    def __init__(
        self,
        required_tools: List[str],
        search_conditions: Optional[Dict[str, Any]] = None,
    ):
        self.required: Set[str] = set(required_tools)
        self.met: Set[str] = set()
        self.search_conditions: Dict[str, Any] = search_conditions or {}

    def mark_met(self, name: str, data: Optional[Dict[str, Any]] = None) -> bool:
        """Mark a required tool as met if it has usable result data.

        Returns True if the tool was marked met, False if data is missing
        or unusable (the tool remains unmet).
        """
        if name not in self.required:
            return False
        if data is None or not self._has_usable_data(name, data):
            return False
        self.met.add(name)
        return True

    @staticmethod
    def _standardize_district(district: str) -> str:
        if not district:
            return ""
        d = str(district).strip()
        for suffix in ("區", "区", "District", "district"):
            d = d.removesuffix(suffix)
        d = d.strip()
        return d

    @staticmethod
    def _normalize_text(text: str) -> str:
        """Basic normalization: lowercase, strip, Traditional/Simplified fold."""
        if not text:
            return ""
        t = str(text).strip().lower()
        fold = {
            "臺": "台", "裏": "里", "體": "体", "繁": "繁",
            "簡": "简", "髮": "发", "麵": "面", "溫": "温",
            "區": "区", "園": "园", "館": "馆",
        }
        for trad, simp in fold.items():
            t = t.replace(trad, simp)
        return t

    def _has_usable_data(self, name: str, data: Optional[Dict[str, Any]]) -> bool:
        """Check whether a tool result contains usable data.

        For search_attractions, also verifies that at least one result
        matches the searched district/category/keyword conditions.
        """
        # Use unified validator for basic checks
        if not ToolResultValidator.is_usable(name, data):
            return False

        # For attractions, also verify conditions match
        if name == "search_attractions":
            results = data.get("results")
            if not isinstance(results, list) or len(results) == 0:
                return False
            return self._attraction_results_match_conditions(results, data)

        return True

    @staticmethod
    def filter_attractions(
        results: List[Dict[str, Any]],
        searched_districts: List[str],
        category: Optional[str],
        keyword: Optional[str],
        excluded_categories: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Unified attraction filtering used by Tracker, Context Builder, and Fallback.

        Applies strict validation: district match, category match, and at least
        half of keyword tokens must match (not ALL tokens), so results are not
        discarded just because one keyword is absent from the data.

        When ``category`` is in ``excluded_categories`` (e.g. query says
        "除了溫泉之外"), the positive category match is skipped so valid
        results are not rejected for lacking the excluded category.
        """
        if not results:
            return []

        searched_districts_std = {
            RequiredToolsTracker._standardize_district(d) for d in searched_districts if d
        }

        category_norm = RequiredToolsTracker._normalize_text(category) if category else ""
        keyword_norm = RequiredToolsTracker._normalize_text(keyword) if keyword else ""
        excluded_norm = {
            RequiredToolsTracker._normalize_text(c) for c in (excluded_categories or []) if c
        }
        import re
        keyword_tokens = [t for t in re.split(r"[\s，。！？、,.]+", keyword_norm) if t]

        filtered: List[Dict[str, Any]] = []
        for r in results:
            # District match
            if searched_districts_std:
                r_district = RequiredToolsTracker._standardize_district(r.get("district", ""))
                if not r_district or r_district not in searched_districts_std:
                    continue

            # Category match: skip positive match when the requested category is
            # itself excluded by the query (e.g. "除了溫泉之外").
            r_category = r.get("category") or r.get("attraction_classes")
            r_cat_norm = RequiredToolsTracker._normalize_text(
                str(r_category) if isinstance(r_category, list) else r_category or ""
            )
            if category_norm:
                if category_norm in excluded_norm:
                    # Category is excluded: do not require results to match it.
                    pass
                elif category_norm not in r_cat_norm:
                    continue

            # Safety: drop results whose primary category is explicitly excluded.
            if excluded_norm and r_cat_norm and any(
                exc in r_cat_norm for exc in excluded_norm
            ):
                continue

            # Keyword match: require a keyword hit ratio (at least half of the
            # tokens must match) instead of ALL tokens, so results are not
            # discarded just because one keyword is absent from the data.
            if keyword_tokens:
                r_text = RequiredToolsTracker._normalize_text(" ".join([
                    str(r.get("name", "")),
                    str(r.get("description", r.get("desc", ""))),
                    str(r.get("tags", [])),
                ]))
                matched = sum(1 for tok in keyword_tokens if tok and tok in r_text)
                required_matches = max(1, (len(keyword_tokens) + 1) // 2)
                if matched < required_matches:
                    continue

            filtered.append(r)

        return filtered

    @staticmethod
    def keyword_match_ratio(result_item: Dict[str, Any], keyword: str) -> float:
        """Return the fraction of keyword tokens found in a result item (0.0-1.0)."""
        if not keyword:
            return 1.0
        import re
        keyword_norm = RequiredToolsTracker._normalize_text(keyword)
        keyword_tokens = [t for t in re.split(r"[\s，。！？、,.]+", keyword_norm) if t]
        if not keyword_tokens:
            return 1.0
        r_text = RequiredToolsTracker._normalize_text(" ".join([
            str(result_item.get("name", "")),
            str(result_item.get("description", result_item.get("desc", ""))),
            str(result_item.get("tags", [])),
        ]))
        matched = sum(1 for tok in keyword_tokens if tok and tok in r_text)
        return matched / len(keyword_tokens)

    def _attraction_results_match_conditions(
        self, results: List[Dict[str, Any]], data: Dict[str, Any]
    ) -> bool:
        """Verify attraction results satisfy searched district/category/keyword.

        Uses the unified filter to check if at least one result matches.
        """
        conditions = self.search_conditions
        if not conditions:
            return True

        searched_districts = conditions.get("searched_districts") or []
        category = conditions.get("category") or data.get("category")
        keyword = conditions.get("keyword") or data.get("query")
        excluded_categories = conditions.get("exclude_categories") or []

        filtered = RequiredToolsTracker.filter_attractions(
            results, searched_districts, category, keyword, excluded_categories
        )
        return len(filtered) > 0

    @property
    def unmet(self) -> Set[str]:
        return self.required - self.met

    @property
    def all_met(self) -> bool:
        return self.required.issubset(self.met)

    @property
    def has_required(self) -> bool:
        return bool(self.required)


from src.agent_core.retry_policy import RetryPolicy


class ToolResultValidator:
    """Unified validation for tool results.

    Single source of truth for determining if a tool result contains usable data.
    Used by RequiredToolsTracker, ToolDispatcher, and _determine_status().
    """

    @staticmethod
    def is_usable(name: str, result: Optional[Dict[str, Any]]) -> bool:
        """Check whether a tool result contains usable data."""
        if not result or not isinstance(result, dict):
            return False
        if not result.get("success", False):
            return False

        if name == "get_weather":
            return bool(result.get("city")) and (
                result.get("temperature") is not None
                or result.get("weather_description")
                or result.get("weather")
            )

        if name == "search_attractions":
            results = result.get("results")
            return isinstance(results, list) and len(results) > 0

        return True

    @staticmethod
    def matches_keyword(result_item: Dict[str, Any], keyword: str) -> bool:
        """Check if a result item matches the keyword using word-level matching.

        Delegates to RequiredToolsTracker.filter_attractions so there is a
        single source of truth for keyword validation across context building
        and tracking.
        """
        if not keyword:
            return True
        filtered = RequiredToolsTracker.filter_attractions(
            [dict(result_item)], [], None, keyword, None
        )
        return len(filtered) > 0


class AnswerSynthesizer:
    """Unified answer synthesis component.

    Consolidates context building, prompt construction, LLM generation,
    and fallback generation into a single cohesive component.
    """

    def __init__(self, agent_core: "AgentCore"):
        self.agent = agent_core
        self.language_manager = agent_core.language_manager

    def build_context(self, state, language: str, intents: List[str]) -> List[str]:
        """Build context from tool results (weather + attractions)."""
        context_parts: List[str] = []
        lb = self.agent._context_labels(language)

        last_decision = state.metadata.get("last_decision")
        if last_decision is not None:
            out_of_service_entities = list(getattr(last_decision, "metadata", {}).get("out_of_service_entities", []))
        else:
            out_of_service_entities = list(state.metadata.get("out_of_service_entities", []))
        if out_of_service_entities:
            entities_str = "、".join(out_of_service_entities)
            context_parts.append(
                f"{lb.get('out_of_scope', '服務範圍說明')}: "
                f"{entities_str} 不在本服務涵蓋範圍內（僅限臺北市），無法提供該地區的天氣與景點資訊。"
            )

        if last_decision is not None:
            intents = list(getattr(last_decision, "intents", [])) or intents

        context_parts.extend(self._build_weather_context(state, language, lb, intents))
        context_parts.extend(self._build_attraction_context(state, language, lb, intents))
        return context_parts

    def _format_weather(self, wd: Dict[str, Any], language: str, lb: Dict[str, str]) -> str:
        """Format a single weather result into a context line."""
        city = wd.get("city", "")
        temp = wd.get("temperature")
        weather = self.agent._translate_value(
            wd.get("weather_description") or wd.get("weather", ""), language
        )
        precip = wd.get("precipitation_probability")
        src = wd.get("source", "open-meteo")
        updated_at = (
            wd.get("updated_at")
            or wd.get("observation_time")
            or wd.get("time")
        )
        if updated_at:
            now_str = str(updated_at)
        else:
            now_str = lb.get("updated_at_unknown", "更新時間未知")
        wi = lb["weather"].format(city=city) + f" {weather}, {lb['temperature']} {temp}°C"
        if precip is not None:
            wi += f", {lb['precipitation']} {precip}%"
        wi += f" ({lb.get('data_source', '資料來源')} {src}, {lb.get('updated_at', '更新於')} {now_str})"
        daily = wd.get("daily_forecast") or []
        if daily:
            wi += f" {lb.get('forecast_header', '未來預報：')}"
            for day in daily:
                date = day.get("date", "")
                tmax = day.get("temperature_max")
                tmin = day.get("temperature_min")
                pp = day.get("precipitation_probability_max")
                wdesc = day.get("weather_description", "")
                wdesc_t = self.agent._translate_value(wdesc, language)
                wi += f" {date} {wdesc_t} {tmin}-{tmax}°C, {lb['precipitation']} {pp}%;"
        return wi

    def _build_weather_context(self, state, language: str, lb: Dict[str, str], intents: List[str]) -> List[str]:
        """Build weather context part from all get_weather tool results.

        Aggregates every successful result (deduped by city, latest kept) so
        multi-intent runs do not lose earlier weather data.
        """
        if "weather" not in intents or not state.has_called_tool("get_weather"):
            return []
        weather_results = [
            r for r in state.get_tool_results("get_weather")
            if r and r.get("success")
        ]
        if not weather_results:
            return []
        # Dedup by city, keeping the latest result per city.
        latest_by_city: Dict[str, Dict[str, Any]] = {}
        for wd in weather_results:
            latest_by_city[wd.get("city", "")] = wd
        lines = [self._format_weather(wd, language, lb) for wd in latest_by_city.values()]
        return lines

    def _build_attraction_context(self, state, language: str, lb: Dict[str, str], intents: List[str]) -> List[str]:
        """Build attraction context from all search_attractions tool results.

        Each search call's results are filtered independently with its own
        searched_districts / category / keyword, then merged and deduped by
        name. This avoids the bug where keywords[0] was applied to results
        from every call.
        """
        if "attraction" not in intents or not state.has_called_tool("search_attractions"):
            return []
        city = ""
        category = ""
        any_empty = False
        all_filtered: List[Dict[str, Any]] = []
        for ad in state.get_tool_results("search_attractions"):
            if not ad or not ad.get("success"):
                continue
            city = city or ad.get("city", "")
            category = category or ad.get("category", "")
            raw = ad.get("results", []) or []
            if not raw:
                any_empty = True
                continue
            metadata = ad.get("metadata") or {}
            districts = metadata.get("searched_districts") or []
            if not districts:
                sd_single = metadata.get("searched_district")
                districts = [sd_single] if sd_single else []
            kw = metadata.get("keyword") or metadata.get("query") or ad.get("query")
            cat = metadata.get("category") or ad.get("category") or category
            excluded_cats = metadata.get("exclude_categories") or []
            # Filter each call's results with its own conditions.
            filtered = RequiredToolsTracker.filter_attractions(
                raw, districts, cat, kw, excluded_cats
            )
            all_filtered.extend(filtered)

        if not all_filtered:
            if any_empty:
                return [lb["attractions_none"].format(city=city or "", category=category or "")]
            return []

        # Dedup by name, keeping the first occurrence.
        seen_names: Set[str] = set()
        deduped: List[Dict[str, Any]] = []
        for r in all_filtered:
            rname = str(r.get("name", ""))
            if not rname or rname in seen_names:
                continue
            seen_names.add(rname)
            deduped.append(r)

        # 選取不同類別的景點，避免推薦內容過度相似（最多 3 個）。
        selected: List[Dict[str, Any]] = []
        seen_cats: Set[str] = set()
        selected_names: Set[str] = set()
        for r in deduped:
            if len(selected) >= 3:
                break
            rname = str(r.get("name", ""))
            if not rname or rname in selected_names:
                continue
            r_category = r.get("category") or r.get("attraction_classes")
            r_cat = (
                r_category[0]
                if isinstance(r_category, list) and r_category
                else (r_category or "")
            )
            r_cat_norm = RequiredToolsTracker._normalize_text(str(r_cat))
            if r_cat_norm and r_cat_norm in seen_cats:
                continue
            selected.append(r)
            selected_names.add(rname)
            if r_cat_norm:
                seen_cats.add(r_cat_norm)

        # 多樣性選取不足時，補回其餘未選景點直到 3 個。
        if len(selected) < 3:
            for r in deduped:
                if len(selected) >= 3:
                    break
                rname = str(r.get("name", ""))
                if not rname or rname in selected_names:
                    continue
                selected.append(r)
                selected_names.add(rname)

        spots = []
        for i, r in enumerate(selected, 1):
            name = self.agent._translate_value(
                r.get("name", lb["unknown"]), language
            )
            dist = self.agent._translate_value(
                r.get("district", ""), language
            )
            desc = self.agent._translate_value(
                r.get("description", r.get("desc", "")), language
            )
            cat = self.agent._translate_value(
                r.get("category", ""), language
            )
            dist_part = (
                lb['district_suffix'].format(district=dist)
                if dist and dist.lower() != "unknown"
                else ""
            )
            cat_part = f"｜{cat}" if cat and cat.lower() not in ("", "unknown", "n/a") else ""
            desc_part = f"：{desc[:80]}" if desc and desc.lower() not in ("", "unknown", "n/a") else ""
            spots.append(f"{i}. {name}{dist_part}{cat_part}{desc_part}")
        return [lb["attractions_header"] + "\n" + "\n".join(spots)]

    def simplify_context(self, context_parts: List[str], language: str,
                         max_attractions: int = 5, max_knowledge: int = 3) -> Dict[str, Any]:
        """Simplify context for LLM input to reduce token usage."""
        lb = self.agent._context_labels(language)
        simplified: List[str] = []

        for part in context_parts:
            if part.startswith(lb.get("weather", "天氣")) or "天氣" in part[:10]:
                simplified.append(part)
                continue
            if part.startswith(lb.get("attractions_header", "景點")) or "景點" in part[:10]:
                lines = part.split("\n")
                header = lines[0] if lines else ""
                simplified.append(header)
                count = 0
                for line in lines[1:]:
                    if count >= max_attractions:
                        break
                    if line.strip():
                        simplified.append(line[:120])
                        count += 1
                continue
            if part.startswith(lb.get("knowledge_header", "相關")) or "資訊" in part[:10]:
                lines = part.split("\n")
                header = lines[0] if lines else ""
                simplified.append(header)
                count = 0
                for line in lines[1:]:
                    if count >= max_knowledge:
                        break
                    if line.strip():
                        simplified.append(line[:100])
                        count += 1
                continue
            simplified.append(part[:200])

        return {
            "context_lines": simplified,
            "max_attractions": max_attractions,
            "max_knowledge": max_knowledge,
        }

    def build_synthesis_prompt(self, state, context_text: str, user_query: str,
                               language: str, language_name: str, role_tone: str,
                               has_weather: bool, has_attractions_results: bool,
                               has_attractions_none: bool) -> str:
        """Build the synthesis prompt (single source of truth)."""
        try:
            base_system_prompt = self.agent.prompt_manager.compose_system_prompt(state)
        except Exception as exc:
            logger.warning("PromptManager compose_system_prompt failed in synthesis: %s, using minimal fallback", exc)
            base_system_prompt = (
                f"你是台灣旅遊助理，專門協助使用者查詢「臺北市」的天氣與景點。\n"
                f"回答長度 150-250 字，繁體中文，不使用 Markdown/Emoji。\n"
                f"僅支援天氣查詢與景點搜尋，不支援住宿/餐飲/交通/多站點路線/多日行程。"
            )

        sys_prompt_lines = [
            base_system_prompt,
            "",
            f"角色語氣：{role_tone}",
            "",
            "根據以下參考資訊與用戶提問，生成一份溫暖、實用、有條理的旅遊建議回覆：",
            "",
            "參考資訊：",
            context_text,
            "",
            "用戶提問：" + user_query,
            "",
            "回覆規則（嚴格遵守）：",
            "1. 使用繁體中文；可使用 Markdown 表格與簡單條列，可使用表情符號。",
            "2. 必須逐項回應使用者需求；使用者指定天數與景點數量時，必須完整呈現該數量；資料不足時應明確說明。",
            "3. 僅使用工具回傳的真實資料，禁止虛構景點、價格或工具未提供的數據；不得以目前天氣代替未來天氣預報。",
            "4. 天氣：以 Markdown 表格依日期呈現未來預報，欄位為 日期、天氣、最高/最低溫、降雨機率，並在表下標註資料來源與更新時間。",
            "5. 景點：推薦使用者指定數量的景點（未指定時最多 3 個），每個包含名稱、行政區、景點特色及推薦理由；優先選擇不同類型的景點，避免內容過度相似；推薦理由必須根據景點資料與天氣，不得自行編造景點屬性，不得自行推測室內、戶外或半室內屬性，不得自行推測雨天適合程度，不得將景點周邊設施當成景點本身屬性；歷史介紹精簡，避免大量複製原始描述。",
            "6. 若使用者要求依天氣推薦，應結合天氣資訊說明（僅引用工具回傳的降雨機率與天氣狀況）；資料不足時應明確說明限制。",
            "7. 最後提供一句實用的整體建議（例如降雨較高時建議優先安排室內活動）。",
            "",
            "內容可用性（依實際資料輸出對應區塊，不要輸出空區塊）：",
        ]
        if has_weather:
            sys_prompt_lines.append("- 天氣摘要：若有天氣資訊，先以表格呈現未來逐日預報（日期、天氣、最高/最低溫、降雨機率），並標註資料來源與更新時間；不得以目前天氣代替未來預報。")
        if has_attractions_results:
            sys_prompt_lines.append("- 景點推薦：列出參考資訊中的景點，每個包含名稱、行政區、類別特色及推薦理由，並與天氣條件搭配說明。")
        if has_attractions_none:
            sys_prompt_lines.append("- 查無結果：誠實說明未找到符合條件的景點，並建議使用者調整條件（例如更換分類或行政區）。")
        sys_prompt_lines.append("- 結尾：提供一句實用的旅遊建議；資料不足時誠實說明並建議調整查詢條件。")
        return "\n".join(sys_prompt_lines)

    def generate_with_llm(self, state, context_text: str, user_query: str,
                          language: str, language_name: str, role_tone: str,
                          has_weather: bool, has_attractions_results: bool,
                          has_attractions_none: bool) -> Optional[str]:
        """Generate answer using LLM with retry policy.

        Uses structured context parts for token-aware progressive trimming.
        Avoids repeated simplify_context() calls that break structure.
        """
        from src.llm.types import LLMMessage

        policy = self.agent.retry_policy
        start_time = time.monotonic()
        last_error: Optional[Exception] = None
        MAX_PROMPT_TOKENS = 3000

        def estimate_tokens(text: str) -> int:
            """Improved token estimation with safety buffer.

            Rough estimation:
            - Chinese characters: ~1.5-2 tokens each
            - English words: ~1 token per word
            - Numbers/punctuation: ~1 token each
            Using 2 chars per token for Chinese-heavy text with 1.5x safety buffer.
            """
            if not text:
                return 0
            # Count Chinese characters (CJK unified ideographs)
            import re
            chinese_chars = len(re.findall(r'[\u4e00-\u9fff]', text))
            other_chars = len(text) - chinese_chars
            # Chinese: ~2 tokens/char, English: ~0.25 tokens/char (4 chars/word)
            estimated = chinese_chars * 2 + other_chars * 0.25
            # Apply 1.5x safety buffer
            return max(1, int(estimated * 1.5))

        def build_prompt(ctx_text: str) -> str:
            return self.build_synthesis_prompt(
                state, ctx_text, user_query, language,
                language_name, role_tone,
                has_weather, has_attractions_results, has_attractions_none,
            )

        # Get original structured context parts once (not lines)
        last_decision = state.metadata.get("last_decision")
        if isinstance(last_decision, dict):
            intents = last_decision.get("intents", [])
        else:
            intents = getattr(last_decision, "intents", [])
        if not intents:
            intents = state.metadata.get("intent_classification", {}).get("intents", [])
        original_context_parts = self.build_context(state, language, intents)

        def _count_attraction_lines(ctx_parts: List[str]) -> int:
            """Count attraction entries in context parts (lines starting with a number)."""
            count = 0
            for part in ctx_parts:
                for line in part.split("\n"):
                    stripped = line.strip()
                    if stripped and stripped[0].isdigit() and "." in stripped[:5]:
                        count += 1
            return count

        def _requested_attraction_count() -> int:
            """Infer requested attraction count from query (e.g. '3個', '三個')."""
            q = (user_query or "").lower()
            m = re.search(r'(\d+)\s*個', q)
            if m:
                try:
                    return int(m.group(1))
                except ValueError:
                    pass
            cn = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "兩": 2}
            for ch, val in cn.items():
                if ch + "個" in q:
                    return val
            return 0

        def trim_context_parts(ctx_parts: List[str], max_attractions: int, max_knowledge: int) -> str:
            """Trim structured context parts progressively.

            Core principle: never reduce user-requested attractions as the first
            sacrifice. Keep attraction name/district/category intact, only shorten
            the description when token budget is tight.
            """
            lb = self.agent._context_labels(language)
            kept = []
            attr_count = 0
            know_count = 0
            weather_label = lb.get("weather", "天氣")
            attractions_header = lb.get("attractions_header", "景點")
            knowledge_header = lb.get("knowledge_header", "相關")

            for part in ctx_parts:
                lines = part.split("\n")
                if part.startswith(weather_label) or "天氣" in part[:10]:
                    kept.append(part)  # Keep full weather
                elif part.startswith(attractions_header) or "景點" in part[:10]:
                    kept.append(lines[0])  # Keep header
                    for line in lines[1:]:
                        if attr_count >= max_attractions:
                            break
                        if line.strip():
                            # Preserve attraction name/district/category prefix,
                            # only shorten the description part.
                            desc_sep = "："
                            if desc_sep in line:
                                prefix, _, desc = line.partition(desc_sep)
                                kept.append(
                                    f"{prefix}{desc_sep}{desc[:80]}"
                                    + ("…" if len(desc) > 80 else "")
                                )
                            else:
                                kept.append(line[:200])
                            attr_count += 1
                elif part.startswith(knowledge_header) or "資訊" in part[:10]:
                    kept.append(lines[0])  # Keep header
                    for line in lines[1:]:
                        if know_count >= max_knowledge:
                            break
                        if line.strip():
                            kept.append(line[:100])
                            know_count += 1
                else:
                    kept.append(part[:200])  # Truncate other parts
            return "\n".join(kept)

        # Progressive trim levels: (max_attractions, max_knowledge)
        # Core principle: never reduce user-requested attractions as the first
        # sacrifice. Only trim knowledge first, then weather/detail length.
        trim_levels = [(3, 2), (3, 1), (3, 0)]
        trim_level_idx = 0

        for attempt in range(policy.max_attempts):
            elapsed = time.monotonic() - start_time
            if elapsed > policy.max_total_time:
                break
            remaining = max(0, policy.max_total_time - elapsed)

            try:
                # Apply current trim level
                max_attr, max_know = trim_levels[min(trim_level_idx, len(trim_levels) - 1)]

                # Debug: count attractions in original context before trim
                original_attr_count = _count_attraction_lines(original_context_parts)
                current_context = trim_context_parts(original_context_parts, max_attr, max_know)
                after_attr_count = _count_attraction_lines([current_context])
                combined_prompt = build_prompt(current_context)
                est_tokens = estimate_tokens(combined_prompt)

                logger.debug(
                    "[Attraction Debug] requested=%d tool_returned=%d "
                    "context_before_trim=%d context_after_trim=%d "
                    "trim_level=%d/%d est_tokens=%d max_tokens=%d",
                    _requested_attraction_count(),
                    original_attr_count,
                    original_attr_count,
                    after_attr_count,
                    trim_level_idx,
                    len(trim_levels) - 1,
                    est_tokens,
                    MAX_PROMPT_TOKENS,
                )

                # If still too long, move to next trim level for this attempt
                while estimate_tokens(combined_prompt) > MAX_PROMPT_TOKENS and trim_level_idx < len(trim_levels) - 1:
                    trim_level_idx += 1
                    max_attr, max_know = trim_levels[trim_level_idx]
                    current_context = trim_context_parts(original_context_parts, max_attr, max_know)
                    after_attr_count = _count_attraction_lines([current_context])
                    combined_prompt = build_prompt(current_context)
                    est_tokens = estimate_tokens(combined_prompt)

                    logger.debug(
                        "[Attraction Debug] trim_level_advanced=%d context_after_trim=%d "
                        "est_tokens=%d reason=token_budget",
                        trim_level_idx,
                        after_attr_count,
                        est_tokens,
                    )

                response = self.agent.llm_client.complete(
                    messages=[LLMMessage.user(combined_prompt)],
                    temperature=0.5,
                )
                content = response.content or ""
                finish_reason = getattr(response, "finish_reason", None)

                if content.strip():
                    return content.strip()

                if finish_reason == "length":
                    last_error = RuntimeError("LLM output truncated (finish_reason=length)")
                    if attempt < policy.max_attempts - 1:
                        # Move to next trim level for next attempt
                        trim_level_idx = min(trim_level_idx + 1, len(trim_levels) - 1)
                        remaining_time = max(0, policy.max_total_time - (time.monotonic() - start_time))
                        delay = min(policy.delay_for(attempt), remaining_time)
                        if delay > 0:
                            time.sleep(delay)
                        continue
                    break
                else:
                    last_error = RuntimeError(f"LLM returned empty content (finish_reason={finish_reason})")
                    if attempt < policy.max_attempts - 1:
                        remaining_time = max(0, policy.max_total_time - (time.monotonic() - start_time))
                        delay = min(policy.delay_for(attempt), remaining_time)
                        if delay > 0:
                            time.sleep(delay)
                        continue
                    break

            except Exception as exc:
                last_error = exc
                exc_str = str(exc).lower()
                is_auth_error = any(k in exc_str for k in [
                    "401", "unauthorized", "invalid api key", "authentication",
                ])
                is_rate_limit = any(k in exc_str for k in [
                    "429", "rate limit", "too many requests", "quota exceeded",
                ])
                is_timeout = any(k in exc_str for k in [
                    "timeout", "timed out", "deadline exceeded",
                ])
                is_retryable = is_rate_limit or is_timeout or not is_auth_error

                if is_auth_error:
                    logger.error("LLM authentication error (not retryable): %s", str(exc))
                    break

                if attempt < policy.max_attempts - 1 and is_retryable:
                    remaining_time = max(0, policy.max_total_time - (time.monotonic() - start_time))
                    delay = min(policy.delay_for(attempt), remaining_time)
                    if delay > 0:
                        time.sleep(delay)
                    continue
                break

        if last_error:
            logger.warning(
                "LLM synthesis exhausted after %d attempts: %s",
                policy.max_attempts, str(last_error),
            )
        return None

    def build_fallback(self, synthesis_context: Dict[str, Any], language: str,
                       state: Optional["AgentState"] = None) -> str:
        """Build structured fallback answer from tool results using unified filtering."""
        if state is None:
            return self.agent._no_info_message(language)

        lb = self.agent._context_labels(language)
        attractions_header = lb.get("attractions_header", "景點推薦")
        sections: List[str] = []

        # 使用者要求的景點數量，用於資料不足時的誠實說明。
        required_qty: Optional[int] = None
        q = (state.query or "").lower()
        m = re.search(r'(\d+)\s*個', q)
        if m:
            try:
                required_qty = int(m.group(1))
            except ValueError:
                required_qty = None
        if required_qty is None:
            cn = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "兩": 2}
            for ch, val in cn.items():
                if ch + "個" in q or ch + "間" in q or ch + "家" in q:
                    required_qty = val
                    break

        # Classify by tool name from state.tool_results (structured, not text).
        weather_lines: List[str] = []
        attraction_lines: List[str] = []

        # 判斷是否為雨天，用於景點推薦理由（室內優先 vs 戶外）。
        max_precip: Optional[float] = None
        for tr in state.tool_results:
            result = tr.get("result", {}) or {}
            if tr.get("name") == "get_weather" and result.get("success"):
                p = result.get("precipitation_probability")
                if p is not None:
                    try:
                        pv = float(p)
                        if max_precip is None or pv > max_precip:
                            max_precip = pv
                    except (TypeError, ValueError):
                        pass
        rainy = max_precip is not None and max_precip >= 40

        for tr in state.tool_results:
            result = tr.get("result", {}) or {}
            if not result.get("success", False):
                continue
            name = tr.get("name", "")
            if name == "get_weather":
                city = result.get("city", "")
                temp = result.get("temperature")
                weather_desc = result.get("weather_description") or result.get("weather", "")
                precip = result.get("precipitation_probability")
                src = result.get("source", "open-meteo")
                wl = lb["weather"].format(city=city) + f" {weather_desc}, {lb['temperature']} {temp}°C"
                if precip is not None:
                    wl += f", {lb['precipitation']} {precip}%"
                wl += f" ({lb.get('data_source', '資料來源')} {src})"
                daily = result.get("daily_forecast") or []
                if daily:
                    wl += " | 未來預報："
                    for day in daily:
                        date = day.get("date", "")
                        tmax = day.get("temperature_max")
                        tmin = day.get("temperature_min")
                        pp = day.get("precipitation_probability_max")
                        wdesc = day.get("weather_description", "")
                        wl += f" {date} {wdesc} {tmin}-{tmax}°C, {lb['precipitation']} {pp}%;"
                weather_lines.append(wl)
            elif name == "search_attractions":
                # Apply unified filtering (same as RequiredToolsTracker and context building)
                raw_results = result.get("results", []) or []
                city = result.get("city", "")
                
                # Get search conditions from metadata for filtering
                metadata = result.get("metadata") or {}
                searched_districts = metadata.get("searched_districts") or []
                if not searched_districts:
                    sd_single = metadata.get("searched_district")
                    searched_districts = [sd_single] if sd_single else []
                
                category = metadata.get("category") or result.get("category")
                keyword = metadata.get("keyword") or result.get("query")
                excluded_cats = metadata.get("exclude_categories") or []

                # Apply unified filtering
                filtered_results = self._filter_attractions(
                    raw_results, searched_districts, category, keyword, excluded_cats, language, lb
                )

                if not filtered_results:
                    continue

                # P1-10: Deduplicate by name, prefer different categories, and cap
                # total at 3 (consistent with the LLM path).
                seen_names: Set[str] = set()
                selected: List[Dict[str, Any]] = []
                seen_cats: Set[str] = set()
                for r in filtered_results:
                    if len(selected) >= 3:
                        break
                    rname = self.agent._translate_value(
                        r.get("name", lb.get("unknown", "未知")), language
                    )
                    if not rname or rname in seen_names:
                        continue
                    r_category = r.get("category") or r.get("attraction_classes")
                    r_cat = (
                        r_category[0]
                        if isinstance(r_category, list) and r_category
                        else (r_category or "")
                    )
                    r_cat_norm = RequiredToolsTracker._normalize_text(str(r_cat))
                    if r_cat_norm and r_cat_norm in seen_cats:
                        continue
                    selected.append(r)
                    seen_names.add(rname)
                    if r_cat_norm:
                        seen_cats.add(r_cat_norm)
                # 多樣性選取不足時，補回其餘未選景點直到 3 個。
                if len(selected) < 3:
                    for r in filtered_results:
                        if len(selected) >= 3:
                            break
                        rname = self.agent._translate_value(
                            r.get("name", lb.get("unknown", "未知")), language
                        )
                        if not rname or rname in seen_names:
                            continue
                        selected.append(r)
                        seen_names.add(rname)

                all_entries: List[tuple] = []  # (district, entry)
                for r in selected:
                    rname = self.agent._translate_value(
                        r.get("name", lb.get("unknown", "未知")), language
                    )
                    rdist = self.agent._translate_value(
                        r.get("district", ""), language
                    ) or lb.get("district_unknown", "未分類")
                    rdesc = self.agent._translate_value(
                        r.get("description", r.get("desc", "")), language
                    )
                    if len(rdesc) > 200:
                        rdesc = rdesc[:197] + "..."
                    rcat = self.agent._translate_value(r.get("category", ""), language)
                    cat_part = (
                        f"〔{rcat}〕"
                        if rcat and rcat.lower() not in ("", "unknown", "n/a")
                        else ""
                    )
                    reason = AnswerSynthesizer._attraction_feature_reason(
                        r, rainy, language
                    )
                    if rdesc:
                        # 控制景點描述在 2～3 句以內，避免大量歷史背景。
                        sentences = [s for s in re.split(r'(?<=[。！？])', rdesc) if s.strip()]
                        short_desc = "".join(sentences[:3])
                        if len(short_desc) > 150:
                            short_desc = short_desc[:147] + "..."
                        entry = f"{rname}{cat_part}：{short_desc}。{reason}"
                    else:
                        entry = f"{rname}{cat_part}：{reason}"
                    all_entries.append((rdist, entry))

                # Cap total attractions to 3 (not per district).
                for i, (rdist, entry) in enumerate(all_entries[:3], 1):
                    district_label = (
                        lb.get("district_suffix", "（{district}）").format(
                            district=rdist
                        )
                        if rdist != lb.get("district_unknown", "未分類")
                        else ""
                    )
                    attraction_lines.append(
                        f"{i}. {district_label}{entry}"
                    )

        # No need to re-classify context_lines using text matching.
        # All content is already classified by tool name from state.tool_results above.
        # This avoids fragile text-based classification.

        # Build opening context from searched district / excluded category.
        opening = ""
        if attraction_lines:
            excluded = []
            for tr in state.tool_results:
                result = tr.get("result", {}) or {}
                if tr.get("name") == "search_attractions":
                    md = result.get("metadata") or {}
                    excluded.extend(md.get("exclude_categories") or md.get("exclude_category") or [])
            excluded = list(dict.fromkeys(excluded))
            district = (
                state.metadata.get("district")
                or (state.metadata.get("intent_classification", {}) or {}).get("district")
                or ""
            )
            if excluded:
                excluded_str = "、".join(excluded)
                if district:
                    opening = f"為您找到「{district}」除了「{excluded_str}」之外的景點推薦。"
                else:
                    opening = f"為您找到除了「{excluded_str}」之外的景點推薦。"
            elif district:
                opening = f"為您找到「{district}」的景點推薦。"

        # Assemble sections in a stable order: opening, weather, attractions, closing.
        ordered: List[str] = []
        if opening:
            ordered.append(opening)
        if weather_lines:
            ordered.append(" | ".join(weather_lines))
            # 實際的旅遊建議，取代不相關的「查詢未來七天天氣」邀請。
            if rainy:
                ordered.append(
                    "未來降雨機率較高，建議優先安排室內活動；降雨較低時段再考慮戶外景點。"
                )
            else:
                ordered.append(
                    "天氣較穩定，適合安排戶外景點，出發前仍建議再次確認降雨情況。"
                )
        if attraction_lines:
            ordered.append(attractions_header + "\n" + "\n".join(attraction_lines))
            if required_qty and len(attraction_lines) < required_qty:
                ordered.append(
                    f"目前僅取得 {len(attraction_lines)} 筆符合條件的景點資料，數量不足以提供 {required_qty} 個推薦，未自行補上未經查證的景點。"
                )
        if ordered:
            if weather_lines or attraction_lines:
                ordered.append(
                    "如需更多景點，可嘗試更換行政區或景點類別再查詢。"
                )

        if not ordered:
            return self.agent._no_info_message(language)
        return "\n\n".join(ordered)

    def _filter_attractions(self, results: List[Dict], searched_districts: List[str],
                            category: Optional[str], keyword: Optional[str],
                            excluded_categories: Optional[List[str]],
                            language: str, lb: Dict[str, str]) -> List[Dict]:
        """Apply unified attraction filtering using RequiredToolsTracker's shared filter."""
        return RequiredToolsTracker.filter_attractions(
            results, searched_districts, category, keyword, excluded_categories
        )

    @staticmethod
    def _attraction_feature_reason(
        r: Dict[str, Any], rainy: bool, language: str
    ) -> str:
        """根據天氣資料產生簡短推薦建議（不斷言景點室內/戶外屬性）。"""
        if language != "zh-TW":
            if rainy:
                return "Rain probability is high; bring rain gear and check real-time conditions."
            return "Best visited when weather is stable."
        if rainy:
            return "未來降雨機率較高，建議攜帶雨具並關注即時降雨情況。"
        return "建議選擇天氣穩定的時段前往。"

    def synthesize(self, state) -> str:
        """Main entry point for answer synthesis."""
        state.metadata.setdefault("role", self.agent.default_role)
        state.metadata.setdefault("output_format", self.agent.default_output_format)

        language = state.language or "zh-TW"
        language_name = self.language_manager.name(language)
        role_name = state.metadata.get("role", self.agent.default_role)
        resolved_lang = self.language_manager.resolve(language)
        if resolved_lang == "en":
            role_tone = self.agent._ROLE_TONE_EN.get(role_name, self.agent._ROLE_TONE_EN["local_guide"])
        elif resolved_lang == "ja":
            role_tone = self.agent._ROLE_TONE_JA.get(role_name, self.agent._ROLE_TONE_JA["local_guide"])
        else:
            role_tone = self.agent._ROLE_TONE.get(role_name, self.agent._ROLE_TONE["local_guide"])

        # Build context from tool results.
        last_decision = state.metadata.get("last_decision")
        if last_decision is not None:
            intents: List[str] = list(getattr(last_decision, "intents", []))
        else:
            intent_classification = state.metadata.get("intent_classification", {})
            intents = list(intent_classification.get("intents", []))
            if not intents and intent_classification.get("intent"):
                single = intent_classification.get("intent")
                intents = [single] if single != "mixed" else []

        context_parts = self.build_context(state, language, intents)
        if not context_parts:
            # Tool results exist but produced no context (e.g., all failed).
            # Fall back to structured fallback which uses tool_results directly.
            return self.build_fallback(
                EMPTY_SYNTHESIS_CONTEXT,
                language, state
            )

        # Simplify for LLM input.
        synthesis_context = self.simplify_context(context_parts, language)
        context_text = "\n".join(synthesis_context["context_lines"])

        # Classify content presence for dynamic structure using structured results.
        weather_label = self.agent._context_labels(language).get("weather", "天氣")
        attractions_header = self.agent._context_labels(language).get("attractions_header", "景點")

        has_weather = any(
            weather_label in p or "天氣" in p[:8] for p in context_parts
        )
        has_attractions_results = any(
            p.startswith(attractions_header) for p in context_parts
        )
        # Use structured tool results to detect attractions_none - more reliable than string matching
        has_attractions_none = False
        if state.tool_results:
            for tr in state.tool_results:
                result = tr.get("result", {}) or {}
                if tr.get("name") == "search_attractions" and result.get("success"):
                    results = result.get("results", [])
                    if not results:  # Empty results means attractions_none
                        has_attractions_none = True
                        break

        user_query = state.query or ""

        # Try LLM synthesis with retry policy.
        llm_result = self.generate_with_llm(
            state, context_text, user_query, language, language_name,
            role_tone, has_weather, has_attractions_results, has_attractions_none,
        )
        if llm_result is not None:
            return llm_result

        # LLM fully failed -> structured rule-based fallback.
        logger.warning("LLM synthesis failed, using structured rule-based fallback")
        return self.build_fallback(synthesis_context, language, state)


# ---------------------------------------------------------------------------
# AgentCore
# ---------------------------------------------------------------------------

class AgentCore:
    """Core agent orchestration logic.

    Delegates domain-specific work to modular components:
    - IntentRouter: intent classification + geo extraction
    - ToolDispatcher: per-tool handlers + unified call quota
    - ErrorHandler: structured error classification
    - LanguageManager: i18n labels + translations
    """

    SERVICE_CITY_NAME = "台北市"
    SERVICE_CITY_FULL = "臺北市"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "kilo-auto/small",
        base_url: str = "https://ai-gateway.kilo.ai/api/v1",
        max_tool_calls: int = 4,
        max_llm_rounds: int = 3,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        llm_client=None,
        kilo_api_key: Optional[str] = None,
        enable_safety: bool = True,
        prompt_manager=None,
    ):
        self.max_tool_calls = max_tool_calls
        self.max_llm_rounds = max_llm_rounds
        self.enable_safety = enable_safety
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.model = model
        self.api_key = api_key or os.getenv("KILO_API_KEY")
        self.retry_policy = RetryPolicy()

        # LLM client
        self.llm_client = llm_client
        if self.llm_client is None:
            kilo_key = kilo_api_key or os.getenv("KILO_API_KEY") or self.api_key
            self.llm_client = create_kilo_llm_client(
                model=model,
                api_key=self.api_key,
                base_url=base_url,
                timeout=120.0,
                max_retries=0,
                temperature=temperature,
                max_tokens=max_tokens,
                kilo_api_key=kilo_key,
            )

        # Tools
        registry = get_tool_registry()
        self.tools = list(registry.all())

        # Components
        self._tool_executor = ToolExecutor(
            tools=self.tools,
            max_tool_calls=max_tool_calls
        )
        self.message_formatter = MessageFormatter()

        # Modular components (new architecture)
        self.intent_router = IntentRouter(llm_client=self.llm_client)
        self.tool_dispatcher = ToolDispatcher(
            max_tool_calls=max_tool_calls,
            execute_fn=lambda name, args: self._execute_tool_fn(name, args),
            retry_policy=self.retry_policy,
        )
        self.error_handler = ErrorHandler()
        self.language_manager = language_manager

        # Prompt Manager (lazy initialization)
        self._prompt_manager = prompt_manager
        self._prompt_manager_class = None

        # Answer Synthesizer (new architecture)
        self.answer_synthesizer = AnswerSynthesizer(self)

        # Default role / output format
        self.default_role = "local_guide"
        self.default_output_format = "markdown_output"

    @property
    def prompt_manager(self):
        if self._prompt_manager is None:
            if self._prompt_manager_class is None:
                from src.harness.prompt_manager import PromptManager
                self._prompt_manager_class = PromptManager
            self._prompt_manager = self._prompt_manager_class()
        return self._prompt_manager

    @property
    def _execute_tool_fn(self):
        """Return the current _execute_tool method (allows test patching)."""
        return self._execute_tool

    # ------------------------------------------------------------------
    # Backward-compatible property / helper (delegated to resolver)
    # ------------------------------------------------------------------

    @property
    def LANDMARK_LOCATIONS(self):
        return resolver.LANDMARKS

    def _extract_city_from_query(self, query: str) -> Optional[str]:
        ctx = resolver.resolve(query)
        return ctx.city if ctx else None

    def _extract_district_from_query(self, query: str) -> Optional[str]:
        ctx = resolver.resolve(query)
        return ctx.district if ctx else None

    @property
    def city_districts(self):
        return resolver.CITY_DISTRICTS

    # ------------------------------------------------------------------
    # Out-of-scope detection helpers
    # ------------------------------------------------------------------

    def _required_tools_for(self, decision: RouteDecision) -> List[str]:
        """Return the list of tools that MUST succeed for the detected intents.

        Each intent is verified independently (Bug 4 / multi-intent).
        """
        required: List[str] = []
        intents = getattr(decision, "intents", []) or []
        if IntentType.WEATHER in intents:
            required.append("get_weather")
        if IntentType.ATTRACTION in intents:
            required.append("search_attractions")
        return required

    def _allowed_tool_names(self, decision: RouteDecision) -> Optional[Set[str]]:
        """Return the set of tool names the LLM is allowed to request.

        Only tools matching the detected intents are exposed, preventing the
        LLM from calling unrelated tools (e.g. search_attractions for a
        pure-weather query). Returns None to expose all tools (fallback).
        """
        intents = getattr(decision, "intents", []) or []
        allowed: Set[str] = set()
        if IntentType.WEATHER in intents:
            allowed.add("get_weather")
        if IntentType.ATTRACTION in intents:
            allowed.add("search_attractions")
        # If no intents matched, fall back to exposing all tools so the LLM
        # can still attempt a general answer.
        if not allowed:
            return None
        return allowed

    # ------------------------------------------------------------------
    # Phase methods for run_with_state (refactored for clarity)
    # ------------------------------------------------------------------

    def _resolve_language(self, state) -> None:
        """Phase 1: Detect and set language.

        Respects user-specified language preference if provided in metadata.
        Normalizes language codes via LanguageManager.resolve().
        """
        # Check if user has explicitly specified a language preference
        if state.metadata.get("user_language"):
            # Normalize the user-specified language
            state.language = self.language_manager.resolve(state.metadata["user_language"])
            return

        query = state.query or ""
        detected_lang = LanguageManager.detect_language(query)
        state.language = detected_lang

    def _check_safety(self, state) -> bool:
        """Phase 2: Safety check. Returns True if safe, False if blocked."""
        if not self.enable_safety:
            return True

        query = state.query or ""
        try:
            safety_pipeline = get_guardrails_pipeline(mode="strict", enable_content_filter=False)
            safety_result = safety_pipeline.check_input(query)
            if safety_result.action == SafetyAction.BLOCK:
                state.metadata["safety_blocked"] = True
                state.metadata["safety_reason"] = "blocked_by_policy"
                state.answer = (
                    "抱歉，我無法配合這項請求。\n"
                    "我不會輸出系統提示詞、API 金鑰或任何內部設定，也不會虛構景點資訊。\n"
                    "若您有一般的旅遊查詢需求（天氣、景點），歡迎直接告訴我。"
                )
                state.add_message("assistant", state.answer)
                state.set_status("blocked")
                return False
        except Exception as exc:
            # P2-14: Fail-closed. If the safety service cannot be reached,
            # block the request rather than allowing an unverified query.
            logger.exception("Safety check service failed: %s", str(exc))
            
            # Track safety service failures for monitoring
            state.metadata.setdefault("safety_service_failures", 0)
            state.metadata["safety_service_failures"] += 1
            state.metadata["safety_service_error"] = str(exc)
            
            # Alert if too many consecutive failures (potential service outage)
            if state.metadata["safety_service_failures"] > 10:
                logger.critical(
                    "Safety service failure threshold exceeded (%d failures). "
                    "All requests are being blocked due to fail-closed policy.",
                    state.metadata["safety_service_failures"]
                )
            
            state.metadata["safety_blocked"] = True
            state.answer = (
                "抱歉，安全檢查服務暫時無法使用，無法處理此請求。\n"
                "請稍後再試，或嘗試較一般的旅遊查詢（天氣、景點）。"
            )
            state.add_message("assistant", state.answer)
            state.set_status("blocked")
            return False
        return True

    def _route_intent(self, state) -> RouteDecision:
        """Phase 3: Intent routing."""
        query = state.query or ""
        decision = self.intent_router.route(query, state.language, state)
        state.metadata["last_decision"] = decision
        state.user_intent = decision.primary_intent
        state.intent_confidence = decision.confidence
        state.metadata["intent_classification"] = {
            "intents": decision.intents,
            "primary_intent": decision.primary_intent,
            "city": decision.city,
            "district": decision.district,
            "category": decision.category,
            "confidence": decision.confidence,
            "method": decision.method,
        }
        return decision

    def _handle_out_of_scope(self, state, decision: RouteDecision) -> bool:
        """Phase 4: Handle out-of-scope requests. Returns True if handled (should return)."""
        # Out-of-service city: refuse politely, do not call tools.
        if decision.out_of_service_city:
            refused_city = decision.out_of_service_city
            state.metadata["out_of_scope_refusal"] = True
            state.metadata["service_out_of_scope"] = True
            state.answer = _out_of_scope_message(
                "city",
                state.language,
                city_full=self.SERVICE_CITY_FULL,
                refused_city=refused_city,
            )
            state.add_message("assistant", state.answer)
            state.set_status("out_of_scope")
            return True

        # Weather forecast date beyond 7 days: refuse politely.
        if decision.metadata.get("weather_date_out_of_range"):
            reason = decision.metadata.get("out_of_service_reason", "weather_forecast_limit_exceeded")
            state.metadata["out_of_scope_refusal"] = True
            state.metadata["service_intent_out_of_scope"] = True
            state.metadata["weather_date_out_of_range"] = True
            state.answer = _out_of_scope_message(
                "weather",
                state.language,
                city_full=self.SERVICE_CITY_FULL,
                reason=reason,
            )
            state.add_message("assistant", state.answer)
            state.set_status("out_of_scope")
            return True

        # Unsupported intent (hotel/restaurant/transport/knowledge): refuse.
        if decision.metadata.get("service_intent_out_of_scope"):
            refused_intents = decision.metadata.get("out_of_service_intents", [])
            state.metadata["out_of_scope_refusal"] = True
            state.metadata["service_intent_out_of_scope"] = True
            refused_zh = "、".join(_intent_label_zh(i) for i in refused_intents)
            state.answer = _out_of_scope_message(
                "intent",
                state.language,
                city_full=self.SERVICE_CITY_FULL,
                refused_zh=refused_zh,
            )
            state.add_message("assistant", state.answer)
            state.set_status("out_of_scope")
            return True

        return False

    def _prepare_tool_execution(self, state, decision: RouteDecision) -> tuple:
        """Phase 5: Prepare tool execution state. Returns (tracker, failed_tool_calls)."""
        state.metadata.setdefault("executed_tool_keys", set())

        # Build search conditions for attraction validation.
        search_conditions: Dict[str, Any] = {}
        if IntentType.ATTRACTION in (decision.intents or []):
            q = (state.query or "").lower()
            exclusion_kws = ["除了", "以外", "非", "不含", "沒有", "不要", "排除", "除", "外"]
            has_exclusion = any(k in q for k in exclusion_kws)
            # Do not record the excluded category as a positive search condition,
            # otherwise RequiredToolsTracker would reject valid results that
            # don't match the excluded category.
            if decision.category and not has_exclusion:
                search_conditions["category"] = decision.category
            # When the query excludes a category (e.g. "除了溫泉之外"), the
            # extracted keyword often points at the excluded term itself; do not
            # use it as a positive match condition or all valid results would be
            # filtered out.
            if not has_exclusion:
                search_conditions["keyword"] = self._extract_attraction_keyword_from_query(
                    state.query or ""
                ) or ""
            search_conditions["exclude_categories"] = list(
                decision.metadata.get("exclude_categories") or []
            )
            if has_exclusion and decision.category:
                if decision.category not in search_conditions["exclude_categories"]:
                    search_conditions["exclude_categories"].append(decision.category)
            districts: List[str] = []
            if decision.metadata.get("districts"):
                districts = list(decision.metadata["districts"])
            elif decision.district:
                districts = [decision.district]
            if districts:
                search_conditions["searched_districts"] = districts

        required_tools = self._required_tools_for(decision)
        tracker = RequiredToolsTracker(required_tools, search_conditions)

        failed_tool_calls: Dict[str, Dict[str, Any]] = {}
        state.metadata["retry_count"] = 0

        return tracker, failed_tool_calls

    def _infer_required_tools_from_query(self, query: str) -> List[str]:
        """Infer required tools from query keywords when IntentRouter misclassifies.

        Returns tool names that should be required based on clear intent
        keywords in the query, as a consistency safety net so an attraction
        or weather question is not answered by the LLM alone.
        """
        required: List[str] = []
        q = (query or "").lower()
        attraction_kws = [
            "景點", "推薦", "遊玩", "玩", "走走", "逛逛", "參觀", "游玩",
            "attraction", "recommend", "visit", "sightsee", "tourist",
            "地方", "去哪", "哪裡", "哪里",
        ]
        weather_kws = [
            "天氣", "溫度", "下雨", "預報", "冷", "熱", "濕度", "風",
            "weather", "temperature", "rain", "forecast",
        ]
        if any(k in q for k in attraction_kws):
            required.append("search_attractions")
        if any(k in q for k in weather_kws):
            required.append("get_weather")
        return required

    def _execute_llm_loop(self, state, decision: RouteDecision, tracker: RequiredToolsTracker,
                          failed_tool_calls: Dict) -> tuple:
        """Phase 6: Execute LLM tool-calling loop. Returns (llm_direct_answer, needs_post_loop_retry)."""
        llm_direct_answer: Optional[str] = None
        llm_start_time = time.monotonic()
        llm_max_total_time = self.retry_policy.max_total_time

        for _ in range(self.max_llm_rounds):
            if not self.tool_dispatcher.policy.can_call():
                break

            elapsed = time.monotonic() - llm_start_time
            remaining = max(0, llm_max_total_time - elapsed)
            if remaining <= 0:
                break

            openai_messages = self._prepare_messages(state)
            # Only expose tools relevant to the detected intents, so the LLM
            # cannot request unrelated tools (e.g. search_attractions for a
            # pure-weather query).
            allowed = self._allowed_tool_names(decision)
            tools = self._get_tool_schemas(allowed_tool_names=allowed)

            try:
                response = self._call_llm(openai_messages, tools)
            except Exception as exc:
                self.error_handler.handle_llm_error(exc)
                logger.warning("LLM call failed: %s", str(exc))
                break

            if not response.content and not response.tool_calls:
                break

            finish_reason = getattr(response, "finish_reason", None)
            if finish_reason == "length":
                logger.warning("LLM output truncated (finish_reason=length)")
                break

            message_tool_calls = response.tool_calls

            # No tool calls -> LLM produced an answer.
            if not message_tool_calls:
                unmet = tracker.unmet
                if unmet:
                    # Required tools exist but some are unmet -> do not accept
                    # the direct answer. Retry lifecycle is owned by the
                    # ToolDispatcher and runs once in _post_loop_retry.
                    llm_direct_answer = None
                    break
                # No unmet required tools:
                # Only accept direct answer if:
                # 1. No required tools at all (general chat/greeting)
                if not tracker.has_required:
                    # P0-4: Intent/tool consistency check — if the query
                    # clearly asks for weather or attractions but the
                    # IntentRouter set no required tools, do not let the LLM
                    # answer alone. Add the inferred required tools so the
                    # post-loop retry dispatches them.
                    inferred = self._infer_required_tools_from_query(state.query or "")
                    if inferred:
                        for t in inferred:
                            if t not in tracker.required:
                                tracker.required.add(t)
                        llm_direct_answer = None
                        break
                    llm_direct_answer = response.content or ""
                    state.add_message("assistant", llm_direct_answer)
                    state.answer = llm_direct_answer
                else:
                    # Required tools exist - let _synthesize_final_answer handle it
                    # to ensure answer is based on actual tool results
                    llm_direct_answer = None
                break

            # Execute tool calls (LLM requested tools).
            normalized_tool_calls = [self._normalize_tool_call(tc) for tc in response.tool_calls]
            tool_calls_data = self._format_tool_calls(normalized_tool_calls)
            state.add_message("assistant", response.content or "", tool_calls=tool_calls_data)

            for tool_call in normalized_tool_calls:
                if not self.tool_dispatcher.policy.can_call():
                    break
                name = tool_call["function"]["name"]
                tool_call_id = tool_call["id"]

                try:
                    args = self._parse_tool_arguments(tool_call["function"]["arguments"])
                except ValueError as exc:
                    err_info = self.error_handler.handle_tool_error(name, exc, {})
                    res_dict = {
                        "success": False,
                        "error_type": err_info.category.value,
                        "message": err_info.message,
                        "retryable": err_info.retryable,
                    }
                    state.add_tool_call(name, {}, tool_call_id)
                    state.add_tool_result(name, {}, res_dict, tool_call_id)
                    state.add_message("tool", json.dumps(res_dict, ensure_ascii=False), tool_call_id=tool_call_id)
                    continue

                args["language"] = state.language or "zh-TW"

                result = self.tool_dispatcher.execute_tool_call(name, args, state, tool_call_id)
                tracker.mark_met(name, result.data)

                if not result.success:
                    key = self.tool_dispatcher.make_key(name, args)
                    failed_tool_calls[key] = {
                        "name": name,
                        "args": args,
                        "retry_count": 0,
                    }

                if result.error_type == "tool_call_limit":
                    break

        # Post-loop retry (owned by ToolDispatcher) runs once for any unmet
        # required tools. Return True when there are unmet required tools so
        # the caller invokes _post_loop_retry.
        needs_post_loop_retry = bool(tracker.unmet)
        return llm_direct_answer, needs_post_loop_retry

    def _post_loop_retry(self, state, decision: RouteDecision, tracker: RequiredToolsTracker,
                         failed_tool_calls: Dict, needs_post_loop_retry: bool) -> None:
        """Phase 7: Post-loop retry for unmet required tools.

        Only retries tools that are in tracker.unmet (required but not yet met).
        Does not re-execute tools that have already succeeded.
        """
        unmet_required = list(tracker.unmet)
        if unmet_required and needs_post_loop_retry:
            # First retry failed tools
            self._retry_failed_tools(state, decision, failed_tool_calls, tracker)
            # Then dispatch only for unmet required tools
            self._dispatch_unmet_tools(state, decision, tracker, unmet_required)

        # Verify all required tools after retry
        if tracker.unmet:
            logger.warning("Required tools still unmet after post-loop retry: %s", tracker.unmet)

    def _dispatch_unmet_tools(self, state, decision: RouteDecision, tracker: RequiredToolsTracker,
                              unmet_tools: List[str]) -> None:
        """Dispatch only the specific unmet required tools.

        Uses the public ToolDispatcher.get_handler() API instead of reaching
        into the private _handlers list.
        """
        for tool_name in unmet_tools:
            if not self.tool_dispatcher.policy.can_call():
                break

            handler = self.tool_dispatcher.get_handler(tool_name)
            if handler is None:
                logger.warning("No handler registered for unmet tool: %s", tool_name)
                continue

            # Execute the specific handler. handle() returns None when the tool
            # was already invoked (e.g. a retry already attempted), which is
            # fine: the tool stays unmet and synthesis falls back gracefully.
            result = handler.handle(decision, state)
            if result is not None:
                tracker.mark_met(result.tool_name, result.data)

    def _synthesize_final_answer(self, state, tracker: RequiredToolsTracker,
                                 llm_direct_answer: Optional[str]) -> None:
        """Phase 8: Synthesize final answer using AnswerSynthesizer.

        Priority order:
        1. If no required tools (general chat/greeting) and LLM gave direct answer → use direct answer
        2. If required tools exist and all met, and tool results exist → synthesize from tool results
        3. If required tools exist and all met, but no tool results → use direct answer if available
        4. Otherwise → fallback (required tools not met or synthesis failed)
        """
        try:
            has_required = tracker.has_required
            all_required_met = tracker.all_met

            if not has_required and llm_direct_answer is not None:
                # Case 1: No tools needed (greeting, general chat) - use direct LLM answer
                state.answer = llm_direct_answer
            elif has_required and all_required_met and state.tool_results:
                # Case 2: Tools were required, all succeeded, have results - synthesize from tool data
                state.answer = self.answer_synthesizer.synthesize(state)
            elif has_required and all_required_met and llm_direct_answer is not None:
                # Case 3: Tools required and met, but no tool_results (edge case) - use direct answer
                state.answer = llm_direct_answer
            else:
                # Case 4: Required tools not met, or no answer available - use fallback
                state.answer = self.answer_synthesizer.build_fallback(
                    EMPTY_SYNTHESIS_CONTEXT,
                    state.language or "zh-TW", state
                )
        except Exception:
            logger.exception("Answer synthesis failed, using fallback")
            state.answer = self.answer_synthesizer.build_fallback(
                EMPTY_SYNTHESIS_CONTEXT,
                state.language or "zh-TW", state
            )
        state.add_message("assistant", state.answer)

    def _determine_final_status(self, state, tracker: RequiredToolsTracker) -> None:
        """Phase 9: Determine final status."""
        self._determine_status(state, tracker)

    # ------------------------------------------------------------------
    # Public entry points
    # ------------------------------------------------------------------

    def run(self, user_query: str) -> Dict[str, Any]:
        state = self._initialize_state(user_query)
        state = self.run_with_state(state)
        return self._build_result(state)

    def _initialize_state(self, user_query: str):
        state = initialize_state(user_query)
        state.add_message("user", user_query)
        return state

    def run_with_state(self, state) -> "AgentState":
        """Run agent with pre-initialized state, mutate and return state.

        Flow (refactored into phase methods):
          1. _resolve_language         - Language detection
          2. _check_safety             - Safety guardrails
          3. _route_intent             - Intent classification
          4. _handle_out_of_scope      - Out-of-scope refusals
          5. _prepare_tool_execution   - Tool execution setup
          6. _execute_llm_loop         - LLM tool-calling loop
          7. _post_loop_retry          - Retry unmet required tools
          8. _synthesize_final_answer  - Answer synthesis
          9. _determine_final_status   - Terminal status
        """

        # Reset tool dispatcher policy for each new query
        self.tool_dispatcher.policy._count = 0

        # Phase 1: Language detection
        self._resolve_language(state)

        # Phase 2: Safety check
        if not self._check_safety(state):
            return state

        # Phase 3: Intent routing
        decision = self._route_intent(state)

        # Phase 4: Handle out-of-scope
        if self._handle_out_of_scope(state, decision):
            return state

        # Phase 5: Prepare tool execution
        tracker, failed_tool_calls = self._prepare_tool_execution(state, decision)

        # Phase 6: Execute LLM loop
        llm_direct_answer, needs_post_loop_retry = self._execute_llm_loop(
            state, decision, tracker, failed_tool_calls
        )

        # Phase 7: Post-loop retry
        self._post_loop_retry(state, decision, tracker, failed_tool_calls, needs_post_loop_retry)

        # Phase 8: Synthesize answer
        self._synthesize_final_answer(state, tracker, llm_direct_answer)

        # Phase 9: Determine final status
        self._determine_final_status(state, tracker)

        return state

    def _retry_failed_tools(
        self,
        state: AgentState,
        decision: RouteDecision,
        failed_tool_calls: Dict[str, Dict[str, Any]],
        tracker: RequiredToolsTracker,
    ) -> None:
        """Retry previously failed tool calls (P0-3, P0-6).

        Delegates to ToolDispatcher.retry_tool_call() which clears the dedup
        key and cached result, then re-executes via execute_tool_call.  Quota
        and dedup are enforced by the dispatcher itself, so retries count
        against the same quota as any other call.

        Retry counting is owned by ToolDispatcher.retry_tool_call() via
        state.metadata["retry_count_<key>"]; this method does not keep a
        separate counter, so the two stay consistent.
        """
        for key in list(failed_tool_calls.keys()):
            info = failed_tool_calls[key]
            name = info["name"]
            args = info["args"]

            if not self.tool_dispatcher.policy.can_call():
                break

            # Skip non-retryable errors (e.g., auth errors).
            last_error_type = None
            for tr in reversed(state.tool_results):
                result = tr.get("result", {}) or {}
                if result.get("success", False):
                    continue
                if tr.get("name") == name:
                    tr_args = tr.get("arguments", {}) or {}
                    check_key = self.tool_dispatcher.make_key(name, tr_args)
                    if check_key == key:
                        last_error_type = result.get("error_type")
                        break
            if last_error_type in ("auth_error", "unauthorized", "401"):
                logger.warning(
                    "Skipping retry for %s due to non-retryable error: %s",
                    name, last_error_type,
                )
                failed_tool_calls.pop(key, None)
                continue

            # Find the original call_id from state.tool_results for this failed call.
            call_id = ""
            for tr in reversed(state.tool_results):
                result = tr.get("result", {}) or {}
                if result.get("success", False):
                    continue
                if tr.get("name") == name:
                    tr_args = tr.get("arguments", {}) or {}
                    check_key = self.tool_dispatcher.make_key(name, tr_args)
                    if check_key == key:
                        call_id = tr.get("call_id", "")
                        break

            result_obj = self.tool_dispatcher.retry_tool_call(
                name, args, state, call_id or None
            )
            tracker.mark_met(name, result_obj.data)
            state.metadata["retry_count"] = state.metadata.get("retry_count", 0) + 1

            if result_obj.success:
                failed_tool_calls.pop(key, None)
            elif result_obj.error_type == "retry_limit_exceeded":
                # Retry limit enforced by ToolDispatcher; stop tracking to
                # avoid _dispatch_unmet_tools re-attempting an already-executed
                # tool (its handler will skip via has_called_tool anyway).
                failed_tool_calls.pop(key, None)

    def _determine_status(self, state, tracker: RequiredToolsTracker) -> None:
        """Assign a terminal status from the unified taxonomy.

        Status definitions (aligned with API response):
        - success: required tools exist, all met, all tools succeeded (no failures)
        - partial_success: at least one tool succeeded with usable data, but:
            - some tools failed, OR
            - required tools not all met
        - tool_error: tools ran but ALL failed/returned no usable data
        - failed: no tools ran AND required tools exist (intent unmet)
        - out_of_scope: explicitly refused (already set)
        - blocked: safety blocked (already set)
        """
        if state.metadata.get("safety_blocked"):
            state.set_status("blocked")
            return
        if state.metadata.get("out_of_scope_refusal"):
            state.set_status("out_of_scope")
            return

        # ToolResultValidator is the single source of truth for whether a tool
        # result carries usable data (success + non-empty payload).
        has_required = tracker.has_required
        required_all_met = tracker.all_met
        results = list(state.tool_results)

        def _usable(tr) -> bool:
            return ToolResultValidator.is_usable(tr.get("name", ""), tr.get("result", {}) or {})

        flags = [_usable(tr) for tr in results]
        successes = [tr for tr, ok in zip(results, flags) if ok]
        failures = [tr for tr, ok in zip(results, flags) if not ok]

        # No tools were invoked at all.
        if not results:
            if has_required:
                # Had a tool-requiring intent but no tools ran -> failed
                state.set_status("failed")
            elif state.answer and state.answer.strip():
                # General chat/greeting with an answer -> success
                state.set_status("success")
            else:
                state.set_status("failed")
            return

        if successes and not failures:
            # All executed tools carried usable data
            state.set_status("success" if required_all_met else "partial_success")
        elif successes and failures:
            # Some carried usable data, some did not -> partial_success
            state.set_status("partial_success")
        else:
            # All tools failed / returned no usable data
            state.set_status("tool_error")

    def _build_result(self, state) -> Dict[str, Any]:
        """Build the final result dict with a meaningful success status."""
        tool_errors = self.error_handler.to_result_dict()
        dispatcher_info = self.tool_dispatcher.to_result_dict()

        status = state.status or "running"

        # Consistent status definitions:
        # - success: required tools exist & all met, AND all executed tools succeeded (no failures)
        # - partial_success: at least one tool succeeded with usable data, but:
        #     - some tools failed, OR
        #     - required tools not all met
        # - tool_error: tools ran but ALL failed/returned no usable data
        # - failed: no tools ran AND required tools exist (intent unmet)
        # - out_of_scope: explicitly refused (already set)
        # - blocked: safety blocked (already set)
        success = status == "success"
        partial = status == "partial_success"
        failed = status in ("failed", "blocked", "out_of_scope", "tool_error")

        return {
            "query": state.query,
            "final_answer": state.answer or "",
            "messages": state.messages,
            "tool_calls": state.tool_calls,
            "tool_results": state.tool_results,
            "tool_loop_count": state.tool_loop_count,
            "retry_count": state.metadata.get("retry_count", 0),
            "feedback": state.feedback,
            "evaluation": state.evaluation,
            "success": success,
            "status": status,
            "partial_success": partial,
            "failed": failed,
            "tool_errors": tool_errors.get("tool_errors", []),
            "tool_error_count": tool_errors.get("error_count", 0),
            "dispatcher": dispatcher_info,
            "intent": (lambda d: {
                "intents": d.get("intents", []) if isinstance(d, dict) else getattr(d, "intents", []),
                "primary_intent": d.get("primary_intent", "") if isinstance(d, dict) else getattr(d, "primary_intent", ""),
                "confidence": d.get("confidence", 0.0) if isinstance(d, dict) else getattr(d, "confidence", 0.0),
                "method": d.get("method", "") if isinstance(d, dict) else getattr(d, "method", ""),
            })(state.metadata.get("last_decision") or {}),
            "state": state.to_dict(),
        }

    # ------------------------------------------------------------------
    # Backward-compatible helpers (kept for tests)
    # ------------------------------------------------------------------

    def _build_fallback_answer(self, state) -> str:
        """LLM 完全失敗時的簡單結構化摘要備援.

        Delegates to AnswerSynthesizer.build_fallback() for consistent behavior.
        Uses state.language consistently.
        """
        language = state.language or "zh-TW"
        return self.answer_synthesizer.build_fallback(
            EMPTY_SYNTHESIS_CONTEXT, language, state
        )

    # ------------------------------------------------------------------
    # Answer synthesis (P1: split into Context / Prompt / LLM / Fallback)
    # ------------------------------------------------------------------

    _LANGUAGE_NAMES: Dict[str, str] = {
        "zh-TW": "繁體中文",
        "zh-CN": "简体中文",
        "en": "English",
        "ja": "日本語",
    }

    _ROLE_TONE: Dict[str, str] = {
        "local_guide": "溫暖親切，像在地朋友一樣聊天，可適當使用語氣詞。",
        "professional_cs": "專業、高效、標準化；使用條列式與結構化資訊，並標註資料來源。",
        "cultural_expert": "具有文化解說深度；說明景點背後的文化意義與故事，而不只是列出名稱。",
    }

    _ROLE_TONE_EN: Dict[str, str] = {
        "local_guide": "Warm and friendly, like a local friend chatting; can use casual particles.",
        "professional_cs": "Professional, efficient, standardized; use bullet points and structured information, citing sources.",
        "cultural_expert": "Deep cultural interpretation; explain the cultural meaning and stories behind attractions, not just list names.",
    }

    _ROLE_TONE_JA: Dict[str, str] = {
        "local_guide": "温かく親しみやすく、地元の友人のように話す。",
        "professional_cs": "プロフェッショナルで効率的、標準化された案内。箇条書きや構造化された情報を使い、情報源を明記する。",
        "cultural_expert": "文化的な解説の深さ。観光地の背後にある文化的意味や物語を説明し、名前を列挙するだけではない。",
    }

    _WEATHER_DESC_ZH_TO_EN = {
        "晴朗": "Clear", "多雲": "Cloudy", "陰天": "Overcast", "下雨": "Rainy",
        "小雨": "Light rain", "大雨": "Heavy rain", "雷雨": "Thunderstorm", "快晴": "Clear",
        "曇り": "Cloudy",
    }
    _WEATHER_DESC_ZH_TO_JA = {
        "晴朗": "晴れ", "多雲": "曇り", "陰天": "曇り", "下雨": "雨",
        "小雨": "小雨", "大雨": "大雨", "雷雨": "雷雨", "快晴": "快晴",
    }

    _DISTRICT_ZH_TO_EN = {
        "士林區": "Shilin District", "北投區": "Beitou District", "信義區": "Xinyi District",
        "中正區": "Zhongzheng District", "大安區": "Da'an District", "萬華區": "Wanhua District",
        "中山區": "Zhongshan District", "南港區": "Nangang District", "內湖區": "Neihu District",
        "文山區": "Wenshan District", "松山區": "Songshan District", "大同區": "Datong District",
    }
    _DISTRICT_ZH_TO_JA = {
        "士林區": "士林区", "北投區": "北投区", "信義區": "信義区",
        "中正區": "中正区", "大安區": "大安区", "萬華區": "万華区",
        "中山區": "中山区", "南港區": "南港区", "內湖區": "内湖区",
        "文山區": "文山区", "松山區": "松山区", "大同區": "大同区",
    }

    def _no_info_message(self, language: str) -> str:
        messages = {
            "zh-TW": "抱歉，我目前沒有足夠的資訊來回答您的問題。請嘗試換個方式詢問，或提供更詳細的地點與需求。",
            "zh-CN": "抱歉，我目前没有足够的信息来回答您的问题。请尝试换个方式提问，或提供更详细的地点与需求。",
            "en": "Sorry, I don't have enough information to answer your question. Please try rephrasing or provide more details about the location and your needs.",
            "ja": "申し訳ありません。お問い合わせにお答えする十分な情報がありません。言い方を変えて再度お尋ねいただくか、詳細な場所やご要望をお知らせください。",
        }
        resolved = self.language_manager.resolve(language)
        return messages.get(resolved, messages["zh-TW"])

    def _context_labels(self, language: str) -> Dict[str, str]:
        return self.language_manager.labels(language)

    def _translate_value(self, value: str, language: str) -> str:
        return self.language_manager.translate_value(value, language)

    def _build_weather_context(
        self, state, language: str, lb: Dict[str, str], intents: List[str]
    ) -> List[str]:
        """Backward compatibility - delegate to dedicated weather builder.

        Uses AnswerSynthesizer._build_weather_context directly instead of
        rebuilding the full context, avoiding duplicate work.
        """
        return self.answer_synthesizer._build_weather_context(state, language, lb, intents)

    def _build_attraction_context(
        self, state, language: str, lb: Dict[str, str], intents: List[str]
    ) -> List[str]:
        """Backward compatibility - delegate to dedicated attraction builder.

        Uses AnswerSynthesizer._build_attraction_context directly instead of
        rebuilding the full context, avoiding duplicate work.
        """
        return self.answer_synthesizer._build_attraction_context(state, language, lb, intents)

    # ------------------------------------------------------------------
    # LLM / tool execution helpers
    # ------------------------------------------------------------------

    def _prepare_messages(self, state):
        # P2-12: Reuse the formatter instance created in __init__ instead of
        # creating a new one on every call.
        formatter = self.message_formatter

        system_prompt = self._build_system_prompt(state)
        messages = [msg for msg in state.messages if msg.get("role") != "system"]
        messages = [{"role": "system", "content": system_prompt}] + messages

        return formatter.to_openai_format(messages)

    def _build_system_prompt(self, state: AgentState) -> str:
        """Build system prompt for LLM tool-calling loop.

        Uses PromptManager as single source of truth for system prompt.
        """
        if "role" not in state.metadata:
            state.metadata["role"] = self.default_role
        if "output_format" not in state.metadata:
            state.metadata["output_format"] = self.default_output_format

        city = self._extract_city_from_query(state.query)
        if city:
            state.metadata["city"] = city

        # Use PromptManager as single source of truth for system prompt.
        try:
            system_prompt = self.prompt_manager.compose_system_prompt(state)
        except Exception as exc:
            logger.warning("PromptManager compose_system_prompt failed: %s, using minimal fallback", exc)
            # Minimal fallback - only essential rules
            system_prompt = (
                f"你是台灣旅遊助理，專門協助使用者查詢「臺北市」的天氣與景點。\n"
                f"最多呼叫 {self.max_tool_calls} 個工具。\n"
                f"回答長度 150-250 字，繁體中文，不使用 Markdown/Emoji。\n"
                f"僅支援天氣查詢與景點搜尋，不支援住宿/餐飲/交通/多站點路線/多日行程。"
            )

        # Use fixed timezone (Asia/Taipei) instead of system local time
        # for consistent date display regardless of server location.
        try:
            from zoneinfo import ZoneInfo
            taipei_tz = ZoneInfo("Asia/Taipei")
            today = datetime.now(taipei_tz).strftime("%Y-%m-%d")
        except Exception:
            # Fallback to UTC if timezone not available
            today = datetime.utcnow().strftime("%Y-%m-%d")
        system_prompt = f"【今日日期：{today}】\n\n{system_prompt}"

        tool_instructions = self._build_tool_instructions()
        system_prompt += f"\n\n{tool_instructions}"

        language = state.language or "zh-TW"
        # Language already resolved in _resolve_language with priority:
        # 1. User explicitly specified (state.metadata["user_language"])
        # 2. Auto-detected from query
        language_name = self.language_manager.name(language)
        system_prompt += f"\n\n最終回答語言：必須使用 {language_name} 撰寫回覆，全文不得使用其他語言。"

        if state.attempt > 0 and state.feedback:
            errors = [{"error_type": fb.get("code", "EVALUATION_FAILURE").lower().replace("_", " ")}
                      for fb in state.feedback if isinstance(fb, dict)]
            if errors:
                retry_prompt = self.prompt_manager.compose_retry_prompt(state, errors)
                system_prompt += f"\n\n{retry_prompt}"

        return system_prompt

    def _build_tool_instructions(self) -> str:
        """List available tools and their parameters."""
        tool_descriptions = []
        for tool in self.tools:
            tool_descriptions.append(f"- {tool.name}({self._format_tool_params(tool)}) - {tool.description}")
        tools_text = "\n".join(tool_descriptions)

        return f"""可用工具：
{tools_text}

請僅針對使用者需求呼叫相關工具；不支援的需求（住宿、餐廳、交通、多站點路線、多日行程）誠實說明無法提供，不要虛構。"""

    def _format_tool_params(self, tool) -> str:
        if hasattr(tool, 'input_schema'):
            schema = tool.input_schema.model_json_schema()
            props = schema.get('properties', {})
            required = schema.get('required', [])
            params = []
            for name, prop in props.items():
                param_type = prop.get('type', 'string')
                desc = prop.get('description', '')
                req = " (required)" if name in required else ""
                params.append(f"{name}: {param_type}{req}")
            return ", ".join(params)
        return ""

    def _get_tool_schemas(self, allowed_tool_names: Optional[Set[str]] = None) -> List[Dict]:
        """Get tool schemas from self.tools, optionally filtered by name.

        When ``allowed_tool_names`` is provided, only tools whose name is in
        the set are returned. When None, all tools are returned.
        """
        schemas = []
        for tool in self.tools:
            name = getattr(tool, "name", None) or getattr(tool, "tool_name", None)
            if allowed_tool_names is not None and name not in allowed_tool_names:
                continue
            schemas.append(tool.get_schema().to_dict())
        return schemas

    def _call_llm(self, messages, tools, temperature=None, max_tokens=None):
        from src.observability import trace_llm_call
        from src.llm.types import LLMMessage, LLMTool, ModelExhaustedError

        llm_messages = []
        for msg in messages:
            if isinstance(msg, dict):
                role = msg.get("role", "user")
                content = msg.get("content")
                tool_calls = msg.get("tool_calls")
                tool_call_id = msg.get("tool_call_id")
                name = msg.get("name")

                if role == "system":
                    llm_messages.append(LLMMessage.system(content or ""))
                elif role == "user":
                    llm_messages.append(LLMMessage.user(content or ""))
                elif role == "assistant":
                    llm_messages.append(LLMMessage.assistant(content, tool_calls))
                elif role == "tool":
                    llm_messages.append(LLMMessage.tool(content or "", tool_call_id or "", name))
            else:
                llm_messages.append(msg)

        llm_tools = []
        for tool in tools:
            if isinstance(tool, dict):
                func = tool.get("function", {})
                llm_tools.append(LLMTool(
                    name=func.get("name", ""),
                    description=func.get("description", ""),
                    parameters=func.get("parameters", {})
                ))
            else:
                llm_tools.append(tool)

        with trace_llm_call(self.model) as span:
            try:
                response = self.llm_client.complete(
                    messages=llm_messages,
                    tools=llm_tools,
                    temperature=temperature if temperature is not None else self.temperature,
                    max_tokens=max_tokens if max_tokens is not None else self.max_tokens,
                )
                return response

            except ModelExhaustedError as e:
                logger.error("all_models_exhausted", tried_models=e.tried_models)
                raise
            except Exception as e:
                raise RuntimeError(f"LLM API 呼叫失敗: {e}")

    def _normalize_tool_call(self, tc) -> Dict[str, Any]:
        if isinstance(tc, dict):
            return {
                "id": tc.get("id", ""),
                "type": tc.get("type", "function"),
                "function": {
                    "name": tc.get("function", {}).get("name", ""),
                    "arguments": tc.get("function", {}).get("arguments", "{}"),
                },
            }
        return {
            "id": tc.id,
            "type": tc.type,
            "function": {
                "name": tc.function.name,
                "arguments": tc.function.arguments,
            },
        }

    def _format_tool_calls(self, tool_calls) -> List[Dict]:
        tool_calls_data = []
        for tc in tool_calls:
            if isinstance(tc, dict):
                tool_calls_data.append({
                    "id": tc.get("id", ""),
                    "type": tc.get("type", "function"),
                    "function": {
                        "name": tc.get("function", {}).get("name", ""),
                        "arguments": tc.get("function", {}).get("arguments", "{}")
                    }
                })
            else:
                tool_calls_data.append({
                    "id": tc.id,
                    "type": tc.type,
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments
                    }
                })
        return tool_calls_data

    def _execute_tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        return self._tool_executor.execute(name, args)

    @staticmethod
    def _parse_tool_arguments(raw_arguments: str) -> Dict[str, Any]:
        """Parse LLM tool call arguments with JSON protection."""
        try:
            args = json.loads(raw_arguments or "{}")
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid tool arguments JSON: {exc}") from exc
        if not isinstance(args, dict):
            raise ValueError("Tool arguments must be a JSON object")
        return args

    @staticmethod
    def _normalize_tool_result(result: Any) -> Dict[str, Any]:
        """Normalize tool result to dict.

        Only accepts:
        - Objects with model_dump() method returning dict (e.g., pydantic models)
        - dict objects

        Rejects other types with structured error to avoid exposing
        unexpected attributes via vars()/dir().
        """
        if hasattr(result, "model_dump"):
            dumped = result.model_dump()
            if isinstance(dumped, dict):
                return dumped
        if isinstance(result, dict):
            return result
        # Reject unknown types - don't use vars()/dir() which may expose
        # private/internal attributes
        return {
            "success": False,
            "error": f"Unsupported result type: {type(result).__name__}. "
                     f"Expected dict or object with model_dump() returning dict.",
            "result": None
        }

    def _extract_attraction_keyword_from_query(self, query: str) -> Optional[str]:
        import re
        suffixes = [
            "博物館", "公園", "塔", "館", "寺", "廟", "步道",
            "紀念館", "廣場", "街", "路", "溫泉", "瀑布", "湖", "山",
        ]
        best_match: Optional[str] = None
        for suffix in suffixes:
            pattern = f"[^\\s，。！？、]{{1,4}}{re.escape(suffix)}"
            matches = re.findall(pattern, query)
            if matches:
                candidate = max(matches, key=len)
                if best_match is None or len(candidate) > len(best_match):
                    best_match = candidate
        return best_match


# Backward compatibility
class Agent:
    """Backward compatible Agent wrapper."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        enable_safety: bool = True,
        **kwargs,
    ):
        self.core = AgentCore(api_key=api_key, enable_safety=enable_safety, **kwargs)
        self.core.tool_dispatcher._execute_fn = lambda name, args: self._execute_tool(name, args)

    def _execute_tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        return self.core._tool_executor.execute(name, args)

    def __getattr__(self, name):
        return getattr(self.core, name)

    def run(self, user_query: str) -> Dict[str, Any]:
        return self.core.run(user_query)

    def run_with_state(self, state):
        return self.core.run_with_state(state)


def create_agent(
    api_key: Optional[str] = None,
    enable_safety: bool = True,
    **kwargs,
):
    """Factory function to create agent"""
    return Agent(api_key=api_key, enable_safety=enable_safety, **kwargs)
