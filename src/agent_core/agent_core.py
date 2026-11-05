"""Agent Core - Main orchestration logic for the Tourism Agent."""

import os
import json
import time
from typing import List, Dict, Any, Optional, Literal

from src.llm.types import ModelExhaustedError
from src.agent_core.tool_executor import ToolExecutor
from src.agent_core.message_formatter import MessageFormatter
from src.state import AgentState, initialize_state
from src.tools import get_tool_registry
from src.safety import create_guardrails_pipeline, get_guardrails_pipeline
from src.observability import (
    get_logger, get_metrics, get_tracer,
    trace_agent_run, trace_llm_call, trace_tool_call,
    agent_logger, tool_logger, llm_logger
)

# Import new Kilo-based LLM client
from src.llm.client import create_llm_client as create_kilo_llm_client



SYSTEM_PROMPT = """你是台灣旅遊助理，專門協助使用者查詢台灣各地的景點、住宿、餐飲、天氣與活動資訊。

核心任務：
1. 呼叫適當工具取得資料
2. 將工具回傳的結構化資料，整理成自然、流暢的中文回答
3. 回答必須直接、有用，像在地朋友給建議

工具使用規則：
- 詢問景點/活動 → 優先呼叫 search_attractions(city, category)
- 語意模糊查詢（「下雨天」「適合親子」「有海景」）→ 呼叫 search_knowledge(query)
- 同一個問題最多呼叫 2 個工具，不要重複或過度搜尋
- 拿到工具結果後，立刻生成回答，不要再呼叫工具

回答規則：
- 語言：跟著使用者語言走（中文問就中文答）
- 長度：150–300 字，不要太長
- 格式：用條列式或短段落，不強制完整 Markdown 結構
- 必須用工具回傳的真實資料，禁止編造景點或細節
- 若工具結果與使用者問題地點不符（例如問台北卻回傳嘉義資料），忽略那筆資料，只使用符合地點的結果

嚴禁事項：
- 嚴禁把工具沒有回傳的景點寫進回答
- 嚴禁把新北、嘉義、新竹的景點說成是台北
- 嚴禁在工具結果不足時捏造替代內容"""


class AgentCore:
    """Core agent orchestration logic."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "kilo-auto/free",
        base_url: str = "https://api.kilo.ai/api/gateway",
        max_tool_calls: int = 2,
        temperature: float = 0.3,
        max_tokens: int = 2048,
        llm_client=None,
        fallback_models: Optional[List[str]] = None,
        prompt_manager=None,  # Lazy import to avoid circular dependency
        kilo_api_key: Optional[str] = None,
    ):
        self.max_tool_calls = 2
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.model = model
        self.api_key = api_key or os.getenv("KILO_API_KEY")

        # Use provided LLM client or create new Kilo-based client (Kilo models only)
        self.llm_client = llm_client
        if self.llm_client is None:
            kilo_key = kilo_api_key or os.getenv("KILO_API_KEY") or self.api_key
            
            self.llm_client = create_kilo_llm_client(
                model=model,
                api_key=self.api_key,  # For backwards compat
                base_url=base_url,
                timeout=30.0,
                max_retries=0,  # Reduced from 2 to 0 for faster fallback
                temperature=temperature,
                max_tokens=max_tokens,
                kilo_api_key=kilo_key,
            )

        # Initialize tools
        from src.tools import get_tool_registry
        registry = get_tool_registry()
        self.tools = list(registry._tools.values())
        self._tool_map = {tool.name: tool for tool in registry._tools.values()}

        # Components
        from src.agent_core.tool_executor import ToolExecutor
        self._tool_executor = ToolExecutor(
            tools=list(registry._tools.values()),
            max_tool_calls=max_tool_calls
        )
        self.message_formatter = MessageFormatter()

        # Prompt Manager (lazy initialization to avoid circular import)
        self._prompt_manager = prompt_manager
        self._prompt_manager_class = None

        # Default role (can be overridden via state.metadata["role"])
        self.default_role = "local_guide"
        self.default_output_format = "markdown_output"

    @property
    def prompt_manager(self):
        """Lazy-load PromptManager to avoid circular imports."""
        if self._prompt_manager is None:
            if self._prompt_manager_class is None:
                from src.harness.prompt_manager import PromptManager
                self._prompt_manager_class = PromptManager
            self._prompt_manager = self._prompt_manager_class()
        return self._prompt_manager

    def _get_tool_schemas(self) -> List[Dict]:
        """Get tool schemas for LLM function calling."""
        from src.tools import get_tool_registry
        return get_tool_registry().get_schemas_dict()

    def _build_system_prompt(self, state: AgentState) -> str:
        """Build system prompt dynamically using PromptManager."""
        # Ensure state has required metadata for prompt composition
        if "role" not in state.metadata:
            state.metadata["role"] = self.default_role
        if "output_format" not in state.metadata:
            state.metadata["output_format"] = self.default_output_format

        # Extract city from query for prompt templating
        city = self._extract_city_from_query(state.query)
        if city:
            state.metadata["city"] = city

        # Compose system prompt from modules
        system_prompt = self.prompt_manager.compose_system_prompt(state)

        # Substitute placeholders in system prompt
        if city:
            system_prompt = system_prompt.replace("{city}", city)

        # Append tool usage instructions (dynamic based on available tools)
        tool_instructions = self._build_tool_instructions()
        system_prompt += f"\n\n{tool_instructions}"

        # Inject retry prompt if this is a retry attempt with feedback
        if state.attempt > 0 and state.feedback:
            # Convert feedback list to error dict format for compose_retry_prompt
            errors = [{"error_type": fb.get("code", "EVALUATION_FAILURE").lower().replace("_", " ")}
                      for fb in state.feedback if isinstance(fb, dict)]
            if errors:
                retry_prompt = self.prompt_manager.compose_retry_prompt(state, errors)
                system_prompt += f"\n\n{retry_prompt}"

        return system_prompt

    # Landmark to (city, district) mapping for precise location
    LANDMARK_LOCATIONS = {
        "國家圖書館": ("台北", "中正區"),
        "總統府": ("台北", "中正區"),
        "中正紀念堂": ("台北", "中正區"),
        "國立歷史博物館": ("台北", "中正區"),
        "台北101": ("台北", "信義區"),
        "象山": ("台北", "信義區"),
        "西門町": ("台北", "萬華區"),
        "龍山寺": ("台北", "萬華區"),
        "北投溫泉": ("台北", "北投區"),
        "陽明山": ("台北", "士林區"),
        "故宮博物院": ("台北", "士林區"),
        "士林夜市": ("台北", "士林區"),
        "淡水老街": ("新北", "淡水區"),
        "漁人碼頭": ("新北", "淡水區"),
        "九份老街": ("新北", "瑞芳區"),
        "十分瀑布": ("新北", "平溪區"),
        "平溪": ("新北", "平溪區"),
        "野柳地質公園": ("新北", "萬里區"),
        "台中公園": ("台中", "中區"),
        "彩虹眷村": ("台中", "南屯區"),
        "高美濕地": ("台中", "清水區"),
        "日月潭": ("南投", "魚池鄉"),
        "阿里山": ("嘉義", "阿里山鄉"),
        "安平古堡": ("台南", "安平區"),
        "赤崁樓": ("台南", "中西區"),
        "孔子廟": ("台南", "中西區"),
        "六合夜市": ("高雄", "新興區"),
        "蓮池潭": ("高雄", "左營區"),
        "駁二藝術特區": ("高雄", "鹽埕區"),
        "墾丁": ("屏東", "恆春鎮"),
        "太魯閣": ("花蓮", "秀林鄉"),
        "七星潭": ("花蓮", "新城鄉"),
        "墾丁國家公園": ("屏東", "恆春鎮"),
    }

    def _extract_city_from_query(self, query: str) -> Optional[str]:
        """Extract city name from user query."""
        # Check landmarks first
        for landmark, (city, district) in self.LANDMARK_LOCATIONS.items():
            if landmark in query:
                return city
        # Known cities in Taiwan
        cities = [
            "台北", "臺北", "新北", "桃園", "台中", "臺中", "台南", "臺南", "高雄",
            "基隆", "新竹", "嘉義", "宜蘭", "花蓮", "台東", "臺東", "澎湖", "金門", "馬祖",
            "苗栗", "彰化", "南投", "雲林", "屏東", "連江"
        ]
        for city in cities:
            if city in query:
                # Normalize to common form
                if city in ["臺北", "台北"]:
                    return "台北"
                elif city in ["臺中", "台中"]:
                    return "台中"
                elif city in ["臺南", "台南"]:
                    return "台南"
                elif city in ["臺東", "台東"]:
                    return "台東"
                return city
        # Taiwan regional queries
        if "南部" in query or "南台灣" in query:
            return "高雄"  # Default to Kaohsiung for south
        if "北部" in query or "北台灣" in query:
            return "台北"
        if "中部" in query or "中台灣" in query:
            return "台中"
        if "東部" in query or "東台灣" in query:
            return "花蓮"
        if "離島" in query or "外島" in query:
            return "澎湖"
        return None

    def _extract_district_from_query(self, query: str) -> Optional[str]:
        """Extract district name from user query for major cities."""
        # Check landmarks first
        for landmark, (city, district) in self.LANDMARK_LOCATIONS.items():
            if landmark in query:
                return district
        # All major city districts
        city_districts = {
            "台北": ["中正區", "大安區", "信義區", "士林區", "北投區", "內湖區", "南港區", 
                     "文山區", "萬華區", "中山區", "松山區", "大同區"],
            "新北": ["淡水區", "板橋區", "新莊區", "中和區", "永和區", "土城區", "樹林區", "三峽區", 
                     "鶯歌區", "三重區", "蘆洲區", "五股區", "泰山區", "林口區", "深坑區", "石碇區", 
                     "坪林區", "烏來區", "萬里區", "金山區", "三芝區", "石門區", "八里區", "雙溪區", 
                     "貢寮區", "瑞芳區", "平溪區", "雙溪區", "新店區"],
            "台中": ["中區", "東區", "南區", "西區", "北區", "北屯區", "西屯區", "南屯區", 
                     "太平區", "大里區", "霧峰區", "烏日區", "豐原區", "后里區", "石岡區", "東勢區", 
                     "和平區", "新社區", "潭子區", "大雅區", "神岡區", "大肚區", "沙鹿區", "龍井區", 
                     "梧棲區", "清水區", "大甲區", "外埔區", "大安區"],
            "台南": ["中西區", "東區", "南區", "北區", "安平區", "安南區", "永康區", "歸仁區", 
                     "新化區", "左鎮區", "玉井區", "楠西區", "南化區", "仁德區", "關廟區", "龍崎區", 
                     "官田區", "麻豆區", "佳里區", "西港區", "七股區", "將軍區", "學甲區", "北門區", 
                     "新營區", "後壁區", "白河區", "東山區", "六甲區", "下營區", "柳營區", "鹽水區", 
                     "善化區", "大內區", "山上區", "新市區", "安定區"],
            "高雄": ["新興區", "前金區", "苓雅區", "鹽埕區", "鼓山區", "旗津區", "前鎮區", "三民區", 
                     "楠梓區", "小港區", "左營區", "仁武區", "大社區", "岡山區", "路竹區", "阿蓮區", 
                     "田寮區", "燕巢區", "橋頭區", "梓官區", "彌陀區", "永安區", "湖內區", "鳳山區", 
                     "大寮區", "林園區", "鳥松區", "大樹區", "旗山區", "美濃區", "六龜區", "內門區", 
                     "杉林區", "甲仙區", "桃源區", "那瑪夏區", "茂林區", "茄萣區"],
        }
        # Check each city's districts
        for city, districts in city_districts.items():
            if city in query:
                for d in districts:
                    if d in query:
                        return d
        return None

    def _infer_category_from_query(self, query: str) -> Optional[str]:
        """Infer attraction category from natural language query.

        Maps accommodation/sleep-related queries to category=accommodation so
        that search_attractions returns relevant lodging results instead of
        general sightseeing spots.
        """
        q = query.lower()

        # Accommodation / sleep-related (Traditional Chinese + English + Japanese)
        accommodation_keywords = [
            "住宿", "飯店", "民宿", "旅館", "露營",
            "睡覺", "住一晚", "過夜", "歇宿", "住宿處",
            "睡哪", "住哪", "住的地方", "可以睡", "好睡",
            "睡的地方", "安頓", "落腳", "棲身",
            "accommodation", "hotel", "hostel", "sleep", "stay", "overnight",
            "lodging", "where to stay", "place to sleep",
            "宿泊", "ホテル", "宿", "宿泊施設",
        ]
        for kw in accommodation_keywords:
            if kw.lower() in q:
                return "accommodation"

        # Food / dining
        food_keywords = [
            "美食", "餐廳", "小吃", "宵夜", "好吃", "吃", "夜市",
            "food", "restaurant", "dining", "eat", "meal",
            "グルメ", "レストラン", "食べる",
        ]
        for kw in food_keywords:
            if kw.lower() in q:
                return "food"

        # Activity
        activity_keywords = [
            "活動", "activity", "アクティビティ", "体験", "參加",
        ]
        for kw in activity_keywords:
            if kw.lower() in q:
                return "activity"

        # Nature - enhanced with sunset, sea view, whale/bird watching
        nature_keywords = [
            "自然", "森林", "nature", "森林浴", "公園", "綠地",
            "賞鯨", "賞鳥", "鯨", "鳥", "日落", "看日落", "賞日", "海景", "看海",
            "海", "山", "森林", "瀑布", "湖", "河", "溪", "步道", "登山", "踏青",
            "sunset", "sea view", "ocean view", "whale", "bird",
            "日の出", "日の入り", "海景", "絶景",
        ]
        for kw in nature_keywords:
            if kw.lower() in q:
                return "nature"

        # Sightseeing (default for general attraction queries)
        if any(k in q for k in ["景點", "推薦", "去哪", "玩", "親子", "古蹟", "歷史", "走走", "散步", "逛逛"]):
            return "sightseeing"
        return "sightseeing"

    def _build_tool_instructions(self) -> str:
        """Build tool usage instructions."""
        tool_descriptions = []
        for tool in self.tools:
            tool_descriptions.append(f"- {tool.name}({self._format_tool_params(tool)}) - {tool.description}")
        tools_text = "\n".join(tool_descriptions)

        return f"""可用工具：
{tools_text}

原則：
- 使用者詢問天氣 → 呼叫 get_weather
- 使用者詢問景點/住宿/活動 → 呼叫 search_attractions
- 使用者同時詢問天氣和景點 → 先查天氣，再根據天氣決定搜尋策略
- 工具回傳結構化資料，你需整理成自然語言回答
- 不要編造工具沒有的資訊
- 回答語言跟隨使用者查詢語言（state.language）"""

    def _format_tool_params(self, tool) -> str:
        """Format tool parameters for prompt."""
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

    def run(self, user_query: str) -> Dict[str, Any]:
        """Run agent with user query, return final answer and state."""
        from src.state import initialize_state
        state = self._initialize_state(user_query)
        state = self.run_with_state(state)
        return self._build_result(state)

    def _initialize_state(self, user_query: str):
        from src.state import initialize_state
        state = initialize_state(user_query)
        state.add_message("user", user_query)
        return state

    def _build_result(self, state) -> Dict[str, Any]:
        return {
            "query": state.query,
            "final_answer": state.answer or "",
            "messages": state.messages,
            "tool_calls": state.tool_calls,
            "tool_results": state.tool_results,
            "tool_loop_count": state.tool_loop_count,
            "retry_count": state.tool_loop_count,  # backward compat
            "feedback": state.feedback,
            "evaluation": state.evaluation,
            "success": True,
            "state": state.to_dict()
        }

    def _try_rule_based_tools(self, state) -> bool:
        """Try to call tools based on simple rules if LLM didn't call them."""
        query = state.query or ""
        # Skip if we already have tool results
        if state.tool_results:
            return False
        
        has_weather = any(k in query for k in ["天氣", "氣溫", "下雨", "雨", "天気"])
        has_attraction = any(k in query for k in ["景點", "推薦", "去哪", "玩", "親子", "古蹟", "歷史", "看海", "海景", "散步", "公園", "美食", "餐廳", "住宿", "飯店", "民宿", "自然", "賞鯨", "賞鳥", "鯨", "鳥", "日落", "賞日", "賞鳥", "海", "山", "森林", "瀑布", "湖", "河", "溪", "步道", "登山", "踏青", "踏青", "騎腳踏車", "腳踏車", "自行車", "單車", "騎車", "cycling", "bike", "自転車"])
        
        # Handle mixed queries (weather + attractions) - call both tools
        if has_weather and has_attraction:
            # Call weather first
            try:
                city = self._extract_city_from_query(query) or "台北"
                args = {"city": city, "language": state.language or "zh-TW"}
                result = self._execute_tool("get_weather", args)
                res_dict = result
                if hasattr(result, 'model_dump'):
                    res_dict = result.model_dump()
                elif hasattr(result, '__dict__'):
                    try:
                        res_dict = dict(result)
                    except Exception:
                        pass
                state.add_tool_call("get_weather", args, "rule_call_weather")
                state.add_tool_result("get_weather", args, res_dict, "rule_call_weather")
                state.add_message("tool", json.dumps(res_dict, ensure_ascii=False), tool_call_id="rule_call_weather")
            except Exception:
                pass
            # Then call attractions (fall through to attraction logic below)
        
        # Weather only
        elif has_weather:
            try:
                city = self._extract_city_from_query(query) or "台北"
                args = {"city": city, "language": state.language or "zh-TW"}
                result = self._execute_tool("get_weather", args)
                res_dict = result
                if hasattr(result, 'model_dump'):
                    res_dict = result.model_dump()
                elif hasattr(result, '__dict__'):
                    try:
                        res_dict = dict(result)
                    except Exception:
                        pass
                state.add_tool_call("get_weather", args, "rule_call")
                state.add_tool_result("get_weather", args, res_dict, "rule_call")
                state.add_message("tool", json.dumps(res_dict, ensure_ascii=False), tool_call_id="rule_call")
                return True
            except Exception:
                pass
        
        # Attractions
        if any(k in query for k in ["景點", "推薦", "去哪", "玩", "親子", "古蹟", "歷史", "看海", "海景", "散步", "公園", "美食", "餐廳", "住宿", "飯店", "民宿", "自然", "賞鯨", "賞鳥", "鯨", "鳥", "日落", "賞日", "賞鳥", "海", "山", "森林", "瀑布", "湖", "河", "溪", "步道", "登山", "踏青", "踏青", "騎腳踏車", "腳踏車", "自行車", "單車", "騎車", "cycling", "bike", "自転車"]):
            try:
                city = self._extract_city_from_query(query)
                # If no specific city but query mentions sea/ocean view, search coastal cities
                coastal_cities = ["基隆", "新北", "桃園", "新竹", "苗栗", "台中", "彰化", "雲林", "嘉義", "台南", "高雄", "屏東", "宜蘭", "花蓮", "台東", "澎湖", "金門", "馬祖"]
                if not city and any(k in query for k in ["海景", "看海", "海邊", "海灘", "沙灘", "衝浪", "海"]):
                    city = "高雄"  # Default to Kaohsiung for sea view queries
                city = city or "台北"
                district = self._extract_district_from_query(query)
                # Apply district for all major cities
                city_normalized = city
                if city in ["台北", "臺北"]:
                    city_normalized = "臺北市"
                    if district:
                        city_arg = f"臺北市{district}"
                    else:
                        city_arg = "臺北市"
                elif city in ["台中", "臺中"]:
                    city_normalized = "臺中市"
                    if district:
                        city_arg = f"臺中市{district}"
                    else:
                        city_arg = "臺中市"
                elif city in ["台南", "臺南"]:
                    city_normalized = "臺南市"
                    if district:
                        city_arg = f"臺南市{district}"
                    else:
                        city_arg = "臺南市"
                elif city in ["高雄"]:
                    city_normalized = "高雄市"
                    if district:
                        city_arg = f"高雄市{district}"
                    else:
                        city_arg = "高雄市"
                elif city in ["新北"]:
                    city_normalized = "新北市"
                    if district:
                        city_arg = f"新北市{district}"
                    else:
                        city_arg = "新北市"
                elif city in ["桃園"]:
                    city_normalized = "桃園市"
                    if district:
                        city_arg = f"桃園市{district}"
                    else:
                        city_arg = "桃園市"
                elif city in ["新竹"]:
                    city_normalized = "新竹市"
                    if district:
                        city_arg = f"新竹市{district}"
                    else:
                        city_arg = "新竹市"
                elif city in ["嘉義"]:
                    city_normalized = "嘉義市"
                    if district:
                        city_arg = f"嘉義市{district}"
                    else:
                        city_arg = "嘉義市"
                elif city in ["基隆"]:
                    city_normalized = "基隆市"
                    if district:
                        city_arg = f"基隆市{district}"
                    else:
                        city_arg = "基隆市"
                else:
                    city_arg = city

                # Use normalized city for category inference if needed
                city = city_normalized
                category = self._infer_category_from_query(query) or ""
                args = {"city": city_arg, "category": category, "language": state.language or "zh-TW"}
                result = self._execute_tool("search_attractions", args)
                res_dict = result
                if hasattr(result, 'model_dump'):
                    res_dict = result.model_dump()
                elif hasattr(result, '__dict__'):
                    try:
                        res_dict = dict(result)
                    except Exception:
                        pass
                state.add_tool_call("search_attractions", args, "rule_call")
                state.add_tool_result("search_attractions", args, res_dict, "rule_call")
                state.add_message("tool", json.dumps(res_dict, ensure_ascii=False), tool_call_id="rule_call")
                return True
            except Exception as e:
                import traceback
                traceback.print_exc()
                pass
        return False

    def run_with_state(self, state) -> "AgentState":
        """Run agent with pre-initialized state, mutate and return state."""
        tool_call_count = 0

        # Pre-call rule-based tools for clear attraction/weather queries
        # This ensures we have data even if LLM makes wrong tool choice
        query = state.query or ""
        has_weather = any(k in query for k in ["天氣", "氣溫", "下雨", "雨", "天気"])
        has_attraction = any(k in query for k in ["景點", "推薦", "去哪", "玩", "親子", "古蹟", "歷史", "看海", "海景", "散步", "公園", "美食", "餐廳", "住宿", "飯店", "民宿", "自然", "賞鯨", "賞鳥", "鯨", "鳥", "日落", "賞日", "賞鳥", "海", "山", "森林", "瀑布", "湖", "河", "溪", "步道", "登山", "踏青", "踏青", "騎腳踏車", "腳踏車", "自行車", "單車", "騎車", "cycling", "bike", "自転車", "附近"])

        # Pre-call tools for clear queries
        if has_weather or has_attraction:
            self._try_rule_based_tools(state)
            if state.tool_results:
                tool_call_count = len(state.tool_results)

        while tool_call_count < self.max_tool_calls:
            # Prepare messages for LLM (with dynamic system prompt)
            openai_messages = self._prepare_messages(state)

            # Prepare tools for LLM
            tools = self._get_tool_schemas()

            # Call LLM
            try:
                response = self._call_llm(openai_messages, tools)
            except Exception as e:
                # LLM failed - try rule-based tools if not already done
                logger = get_logger(__name__)
                logger.warning("LLM call failed, trying rule-based tools", error=str(e))
                if not state.tool_results and self._try_rule_based_tools(state):
                    tool_call_count += 1
                    state.increment_tool_loop()
                    continue
                if not state.answer and state.tool_results:
                    state.answer = self._build_fallback_answer(state)
                    if state.answer:
                        state.add_message("assistant", state.answer)
                    break
                else:
                    raise

            if not response.choices or not response.choices[0].message:
                raise RuntimeError(f"LLM 回傳異常 (無 choices 或 message): {response}")

            message = response.choices[0].message

            # If no tool calls, we have final answer
            if not message.tool_calls:
                final_content = message.content or ""
                state.add_message("assistant", final_content)
                state.answer = final_content
                break

            # Normalize tool calls to handle both dict and object formats
            def normalize_tool_call(tc):
                if isinstance(tc, dict):
                    return {
                        "id": tc.get("id", ""),
                        "type": tc.get("type", "function"),
                        "function": {
                            "name": tc.get("function", {}).get("name", ""),
                            "arguments": tc.get("function", {}).get("arguments", "{}")
                        }
                    }
                else:
                    return {
                        "id": tc.id,
                        "type": tc.type,
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments
                        }
                    }

            normalized_tool_calls = [normalize_tool_call(tc) for tc in message.tool_calls]

            # Execute tool calls
            tool_calls_data = self._format_tool_calls(normalized_tool_calls)
            state.add_message("assistant", message.content or "", tool_calls=tool_calls_data)

            for tool_call in normalized_tool_calls:
                name = tool_call["function"]["name"]
                args = json.loads(tool_call["function"]["arguments"])
                tool_call_id = tool_call["id"]

                # Inject language from state into tool arguments
                if "language" not in args and state.language:
                    args["language"] = state.language

                # Infer category for search_attractions when not specified by LLM
                if name == "search_attractions" and "category" not in args:
                    inferred = self._infer_category_from_query(state.query)
                    if inferred:
                        args["category"] = inferred

                # Enhance city parameter with district if present in query
                if name == "search_attractions" and "city" in args:
                    city_arg = args["city"]
                    # Extract district from original query
                    district = self._extract_district_from_query(state.query)
                    if district:
                        # Combine city and district for more precise search
                        args["city"] = f"{city_arg}{district}"

                # Enhance search_knowledge query with geographic context from landmarks
                if name == "search_knowledge" and "query" in args:
                    # Check if we have a landmark that provides better location context
                    landmark_city = None
                    landmark_district = None
                    for landmark, (city, district) in self.LANDMARK_LOCATIONS.items():
                        if landmark in state.query:
                            landmark_city = city
                            landmark_district = district
                            break
                    if landmark_city or landmark_district:
                        # Prepend location context to query for better geographic filtering
                        location_prefix = ""
                        if landmark_city:
                            location_prefix += landmark_city
                        if landmark_district:
                            location_prefix += landmark_district
                        if location_prefix:
                            args["query"] = f"{location_prefix} {args['query']}"

                # Execute tool (safety check is done inside ToolExecutor)
                result = self._execute_tool(name, args)

                # Record tool call/result in state
                state.add_tool_call(name, args, tool_call_id)
                state.add_tool_result(name, args, result, tool_call_id)
                state.add_message("tool", json.dumps(result, ensure_ascii=False), tool_call_id=tool_call_id)

                tool_call_count += 1

            state.increment_tool_loop()

        # --- Fallback: if we exhausted tool calls without a final answer,
        # produce a best-effort answer from the tool results we already have
        # instead of returning an empty response. ---
        if not state.answer:
            state.answer = self._build_fallback_answer(state)
            state.add_message("assistant", state.answer)

        return state

    def _build_fallback_answer(self, state) -> str:
        """Build a best-effort answer from accumulated tool results when
        the agent exhausted its tool-call budget without producing a final
        answer. Never returns an empty string."""
        parts = []

        # Weather info
        if state.has_called_tool("get_weather"):
            wd = state.get_latest_tool_result("get_weather")
            if wd and wd.get("success"):
                city = wd.get("city", "")
                temp = wd.get("temperature")
                weather = wd.get("weather_description") or wd.get("weather")
                precip = wd.get("precipitation_probability")
                parts.append(
                    f"{city}目前天氣：{weather}，溫度 {temp}°C"
                    + (f"，降雨機率 {precip}%" if precip is not None else "")
                )

        # Attraction info
        if state.has_called_tool("search_attractions"):
            ad = state.get_latest_tool_result("search_attractions")
            if ad and ad.get("success"):
                results = ad.get("results", [])
                city = ad.get("city", "")
                category = ad.get("category", "")
                if results:
                    lines = [f"{city} {category} 相關地點："]
                    for r in results[:5]:
                        name = r.get("name", "未知")
                        dist = r.get("district", "")
                        cat = r.get("category", "")
                        line = f"- {name}"
                        if dist:
                            line += f"（{dist}）"
                        if cat:
                            line += f" [{cat}]"
                        lines.append(line)
                    parts.append("\n".join(lines))
                else:
                    parts.append(f"{city} 目前沒有找到符合「{category}」的地點。")

        # Knowledge base info
        if state.has_called_tool("search_knowledge"):
            kd = state.get_latest_tool_result("search_knowledge")
            if kd and kd.get("success"):
                results = kd.get("results", [])
                if results:
                    lines = ["相關資訊："]
                    for r in results[:3]:
                        text = (r.get("text") or "").strip()
                        meta = r.get("metadata", {}) or {}
                        name = meta.get("name") or r.get("document_name") or "未知"
                        if text:
                            lines.append(f"- {name}: {text[:120]}")
                    parts.append("\n".join(lines))

        if not parts:
            return "抱歉，我目前沒有足夠的資訊來回答您的問題。請嘗試換個方式詢問，或提供更詳細的地點與需求。"

        return "\n\n".join(parts)

    def _prepare_messages(self, state):
        """Convert state messages to OpenAI format with dynamic system prompt."""
        from src.agent_core.message_formatter import MessageFormatter
        formatter = MessageFormatter()

        # Build dynamic system prompt
        system_prompt = self._build_system_prompt(state)

        # Get existing messages (excluding any old system prompt)
        messages = [msg for msg in state.messages if msg.get("role") != "system"]

        # Prepend new system prompt
        messages = [{"role": "system", "content": system_prompt}] + messages

        return formatter.to_openai_format(messages)

    def _call_llm(self, messages, tools):
        from src.observability import trace_llm_call, get_logger
        from src.llm.types import LLMMessage, LLMTool, ModelExhaustedError

        logger = get_logger(__name__)

        # Convert dict messages to LLMMessage objects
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

        # Convert dict tools to LLMTool objects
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
                    temperature=self.temperature,
                    max_tokens=self.max_tokens,
                )
                # Convert LLMResponse to OpenAI-compatible format for rest of code
                from types import SimpleNamespace
                mock_response = SimpleNamespace()
                mock_choice = SimpleNamespace()
                mock_message = SimpleNamespace()
                mock_message.content = response.content
                mock_message.tool_calls = response.tool_calls
                mock_choice.message = mock_message
                mock_response.choices = [mock_choice]
                return mock_response
            except ModelExhaustedError as e:
                # All models exhausted - return a fallback response
                logger.error("all_models_exhausted", tried_models=e.tried_models)
                from types import SimpleNamespace
                class MockChoice:
                    class MockMessage:
                        content = "抱歉，目前所有 AI 模型都已達到使用限制，無法處理您的請求。請稍後再試或聯繫管理員。"
                        tool_calls = None
                    message = MockMessage()
                class MockResponse:
                    choices = [MockChoice()]
                return MockResponse()
            except Exception as e:
                raise RuntimeError(f"LLM API 呼叫失敗: {e}")

    def _format_tool_calls(self, tool_calls) -> List[Dict]:
        from src.agent_core.message_formatter import MessageFormatter
        formatter = MessageFormatter()
        tool_calls_data = []
        for tc in tool_calls:
            if isinstance(tc, dict):
                # Already a dict
                tool_calls_data.append({
                    "id": tc.get("id", ""),
                    "type": tc.get("type", "function"),
                    "function": {
                        "name": tc.get("function", {}).get("name", ""),
                        "arguments": tc.get("function", {}).get("arguments", "{}")
                    }
                })
            else:
                # Object with attributes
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


# Backward compatibility
class Agent:
    """Backward compatible Agent wrapper."""

    def __init__(self, api_key: Optional[str] = None, **kwargs):
        self.core = AgentCore(api_key=api_key, **kwargs)

    def __getattr__(self, name):
        """Delegate attribute access to core."""
        return getattr(self.core, name)

    def run(self, user_query: str) -> Dict[str, Any]:
        return self.core.run(user_query)

    def run_with_state(self, state):
        return self.core.run_with_state(state)


def create_agent(api_key: Optional[str] = None, **kwargs):
    """Factory function to create agent"""
    return Agent(api_key=api_key, **kwargs)