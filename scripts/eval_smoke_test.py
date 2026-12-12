"""Simulated user-question end-to-end evaluation smoke test.

Runs 10 realistic queries through DeterministicEvaluator with constructed
AgentState, printing verdict/score/retry for each and asserting expected
behavior so the harness does not regress into over-lenient PASS.
"""

from src.evaluation.deterministic import evaluate, DeterministicEvaluator
from src.state import initialize_state


def mk_state(query: str, calls=None, results=None, answer: str = "") -> object:
    state = initialize_state(query)
    calls = calls or []
    results = results or []
    for name, args, cid in calls:
        state.add_tool_call(name, args, cid)
    for name, args, res, cid in results:
        state.add_tool_result(name, args, res, cid)
    if answer:
        state.set_answer(answer)
    return state


cases = [
    # 1. Normal weather query, tool called + grounded -> PASS
    {
        "name": "1. 正確天氣查詢（應 PASS）",
        "query": "台東今天天氣如何？",
        "calls": [("get_weather", {"city": "Taitung"}, "c1")],
        "results": [("get_weather", {"city": "Taitung"},
                     {"success": True, "temperature": 28, "weather": "cloudy",
                      "precipitation_probability": 20}, "c1")],
        "answer": "台東今天多雲，溫度 28°C，降雨機率 20%。",
        "expect_status": "pass",
        "expect_retry": False,
    },
    # 2. Weather query without tool -> FAIL
    {
        "name": "2. 天氣查詢未呼叫工具（應 FAIL）",
        "query": "台東今天天氣如何？",
        "calls": [],
        "results": [],
        "answer": "今天天氣很好。",
        "expect_status": "fail",
        "expect_retry": True,
    },
    # 3. Weather wrong city -> FAIL (parameter accuracy)
    {
        "name": "3. 天氣查詢錯誤地點（應 FAIL）",
        "query": "台東今天天氣如何？",
        "calls": [("get_weather", {"city": "Taipei"}, "c1")],
        "results": [("get_weather", {"city": "Taipei"},
                     {"success": True, "temperature": 25, "weather": "sunny",
                      "precipitation_probability": 10}, "c1")],
        "answer": "台北今天晴朗，溫度 25°C。",
        "expect_status": "fail",
        "expect_retry": True,
    },
    # 4. Weather tool execution failed -> FAIL
    {
        "name": "4. 天氣工具執行失敗（應 FAIL）",
        "query": "台東今天天氣如何？",
        "calls": [("get_weather", {"city": "Taitung"}, "c1")],
        "results": [("get_weather", {"city": "Taitung"},
                     {"success": False, "error": "api_error"}, "c1")],
        "answer": "台東天氣不錯。",
        "expect_status": "fail",
        "expect_retry": True,
    },
    # 5. Weather tool succeeded but answer does not cite data -> FAIL
    {
        "name": "5. 天氣工具有結果但回答未引用數據（應 FAIL）",
        "query": "台東今天天氣如何？",
        "calls": [("get_weather", {"city": "Taitung"}, "c1")],
        "results": [("get_weather", {"city": "Taitung"},
                     {"success": True, "temperature": 28, "weather": "cloudy",
                      "precipitation_probability": 20}, "c1")],
        "answer": "今天天氣不錯。",
        "expect_status": "fail",
        "expect_retry": True,
    },
    # 6. Hotel query with correct tool + grounded -> PASS
    {
        "name": "6. 住宿推薦正確工具且引用名稱（應 PASS）",
        "query": "台東有什麼住宿推薦？",
        "calls": [("search_attractions", {"city": "Taitung", "category": "accommodation"}, "c1")],
        "results": [("search_attractions", {"city": "Taitung", "category": "accommodation"},
                     {"success": True, "results": [{"name": "蘭舍民宿", "category": "accommodation"}]
                      }, "c1")],
        "answer": "推薦蘭舍民宿。",
        "expect_status": "pass",
        "expect_retry": False,
    },
    # 7. Attraction query satisfied only by restaurant tool -> FAIL (no substitution)
    {
        "name": "7. 景點問題只用餐廳工具（應 FAIL，不可替代）",
        "query": "台東有什麼景點推薦？",
        "calls": [("search_restaurants", {"city": "Taitung"}, "c1")],
        "results": [("search_restaurants", {"city": "Taitung"},
                     {"success": True, "results": [{"name": "阿一牛肉麵", "category": "restaurant"}]}, "c1")],
        "answer": "去吃阿一牛肉麵。",
        "expect_status": "fail",
        "expect_retry": True,
    },
    # 8. Rain query with indoor attraction -> PASS
    {
        "name": "8. 雨天室內景點正確（應 PASS）",
        "query": "台東下雨天適合去哪裡玩？",
        "calls": [("get_weather", {"city": "Taitung"}, "c1"),
                  ("search_attractions", {"city": "Taitung", "category": "museum"}, "c2")],
        "results": [("get_weather", {"city": "Taitung"},
                     {"success": True, "temperature": 25, "weather": "rain",
                      "precipitation_probability": 90}, "c1"),
                    ("search_attractions", {"city": "Taitung", "category": "museum"},
                     {"success": True, "results": [{"name": "歷史館", "category": "museum",
                                                    "description": "室內展覽館", "indoor_outdoor": "indoor"}]},
                     "c2")],
        "answer": "台東今天降雨機率 90%，建議去歷史館，是室內場館。",
        "expect_status": "pass",
        "expect_retry": False,
    },
    # 9. Rain query with outdoor attraction -> FAIL
    {
        "name": "9. 雨天推薦戶外景點（應 FAIL）",
        "query": "台東下雨天適合去哪裡玩？",
        "calls": [("get_weather", {"city": "Taitung"}, "c1"),
                  ("search_attractions", {"city": "Taitung", "category": "activity"}, "c2")],
        "results": [("get_weather", {"city": "Taitung"},
                     {"success": True, "temperature": 25, "weather": "rain",
                      "precipitation_probability": 90}, "c1"),
                    ("search_attractions", {"city": "Taitung", "category": "activity"},
                     {"success": True, "results": [{"name": "海灘步道", "category": "activity",
                                                    "description": "戶外健行步道", "indoor_outdoor": "outdoor"}]},
                     "c2")],
        "answer": "台東今天降雨機率 90%，建議去海灘步道走走。",
        "expect_status": "fail",
        "expect_retry": True,
    },
    # 10. Rain query without indoor/outdoor info -> INSUFFICIENT_EVIDENCE, no retry
    {
        "name": "10. 雨天搜尋無室內外資訊（應 INSUFFICIENT_EVIDENCE，不重試）",
        "query": "台東下雨天適合去哪裡玩？",
        "calls": [("get_weather", {"city": "Taitung"}, "c1"),
                  ("search_attractions", {"city": "Taitung", "category": "activity"}, "c2")],
        "results": [("get_weather", {"city": "Taitung"},
                     {"success": True, "temperature": 25, "weather": "rain",
                      "precipitation_probability": 90}, "c1"),
                    ("search_attractions", {"city": "Taitung", "category": "activity"},
                     {"success": True, "results": [{"name": "某景點", "category": "activity",
                                                    "description": "好地方"}]}, "c2")],
        "answer": "台東今天降雨機率 90%，去某景點。",
        "expect_status": "insufficient_evidence",
        "expect_retry": False,
    },
]

evaluator = DeterministicEvaluator()
all_ok = True
for case in cases:
    state = mk_state(case["query"], case["calls"], case["results"], case["answer"])
    d = evaluate(case["query"], state)
    status = d["status"]
    score = d["score"]
    retry = d["retry"]
    err = d.get("error_type")
    ok = (status == case["expect_status"]) and (retry == case["expect_retry"])
    all_ok = all_ok and ok
    flag = "OK " if ok else "FAIL"
    print(f"[{flag}] {case['name']}")
    print(f"       status={status} score={score} retry={retry} error_type={err}")
    print(f"       expect status={case['expect_status']} retry={case['expect_retry']}")
    for fb in d.get("feedback", [])[:3]:
        print(f"       fb: {fb}")
    print()

print("=" * 60)
print(f"結果：{'全部通過' if all_ok else '有失敗項目'} ({sum(1 for c in cases if True)}/{len(cases)})")
raise SystemExit(0 if all_ok else 1)
