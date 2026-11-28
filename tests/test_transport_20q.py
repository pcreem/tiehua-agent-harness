"""Comprehensive test simulating chat.py usage through AgentCore + TransportTool."""

import sys
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(override=True)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.tools import get_tool_registry
from src.agent_core.tool_executor import ToolExecutor
from src.agent_core.agent_core import AgentCore


def test_transport_tool_20_questions():
    """Test transport tool with 20 different origin/destination/mode combinations."""
    print("=" * 70)
    print("TEST: TransportTool - 20 questions (ToolExecutor path)")
    print("=" * 70)

    registry = get_tool_registry()
    assert "get_transport_info" in registry.names()
    executor = ToolExecutor(tools=registry.all(), max_tool_calls=5)

    CASES = [
        # Driving - major inter-city
        ("台北", "台東", "driving"),
        ("台北101", "九份老街", "driving"),
        ("高雄", "花蓮", "driving"),
        ("台中", "日月潭", "driving"),
        ("基隆", "墾丁", "driving"),
        ("台北", "新竹", "driving"),
        ("台南", "高雄", "driving"),
        ("花蓮", "台東", "driving"),
        ("台北", "宜蘭", "driving"),
        ("高雄", "台中", "driving"),
        # Walking - short hops
        ("台北101", "台北車站", "walking"),
        ("台北車站", "總統府", "walking"),
        # Cycling
        ("台中", "日月潭", "cycling"),
        # Landmarks with 中正紀念堂 (was failing before)
        ("中正紀念堂", "北投", "driving"),
        ("中正紀念堂", "台北101", "driving"),
        ("故宮博物院", "士林夜市", "driving"),
        ("淡水老街", "西門町", "driving"),
        # More inter-city
        ("新北", "桃園", "driving"),
        ("彰化", "雲林", "driving"),
        ("宜蘭", "太魯閣", "driving"),
    ]

    passed = 0
    failed = 0
    for i, (origin, dest, mode) in enumerate(CASES, 1):
        result = executor.execute("get_transport_info", {
            "origin": origin, "destination": dest, "mode": mode, "language": "zh-TW",
        })
        ok = result.get("success") is True
        if ok:
            passed += 1
            print(f"  [{i:2d}] PASS | {mode:8s} | {origin:8s} -> {dest:6s} | {result.get('distance_km'):>7} km, {result.get('duration_min'):>6} min")
        else:
            failed += 1
            print(f"  [{i:2d}] FAIL | {mode:8s} | {origin:8s} -> {dest:6s} | {result.get('error_type')}: {result.get('message')}")

    print(f"\n  TransportTool: {passed} passed, {failed} failed out of {len(CASES)}")
    return failed == 0


def test_agentcore_intent_detection():
    """Test AgentCore transport intent detection - should NOT misclassify attraction queries."""
    print("\n" + "=" * 70)
    print("TEST: AgentCore intent detection (attraction vs transport)")
    print("=" * 70)

    agent = AgentCore()

    # (query, should_trigger_transport)
    CASES = [
        # Should NOT trigger transport - these are attraction queries
        ("我想到北投走走 預計從中正紀念堂出發 有什麼推薦景點、路線嗎?", False),
        ("台北市有什麼推薦景點?", False),
        ("北投溫泉區有什麼好玩的?", False),
        ("宜蘭有什麼景點推薦?", False),
        # Should trigger transport - clear A to B travel questions
        ("從台北到台東開車多久", True),
        ("台北101 到 九份老街 路程多遠", True),
        ("台北101 到 台北車站 走路多久", True),
        ("高雄到墾丁怎麼去", True),
        ("台中到日月潭 騎車", True),
    ]

    passed = 0
    failed = 0
    for i, (query, should_transport) in enumerate(CASES, 1):
        looks = agent._looks_like_transport_query(query)
        correct = (looks == should_transport)
        if correct:
            passed += 1
            status = "PASS"
        else:
            failed += 1
            status = "FAIL"

        print(f"  [{status}] {query[:60]:60s} | expected_transport={should_transport}, got={looks}")

    print(f"\n  Intent detection: {passed} passed, {failed} failed out of {len(CASES)}")
    return failed == 0


def test_agentcore_transport_origin_dest():
    """Test that origin/destination extraction works correctly."""
    print("\n" + "=" * 70)
    print("TEST: AgentCore origin/destination extraction")
    print("=" * 70)

    agent = AgentCore()

    CASES = [
        ("從台北到台東開車多久", ("台北", "台東")),
        ("台北101 到 九份老街 路程多遠", ("台北101", "九份老街")),
        ("中正紀念堂 到 北投 開車", ("中正紀念堂", "北投")),
        ("台北車站 往 總統府 走路", ("台北車站", "總統府")),
    ]

    passed = 0
    failed = 0
    for i, (query, expected) in enumerate(CASES, 1):
        od = agent._extract_transport_origin_destination(query)
        correct = (od == expected)
        if correct:
            passed += 1
            status = "PASS"
        else:
            failed += 1
            status = "FAIL"
        print(f"  [{status}] {query[:45]:45s} | expected={expected}, got={od}")

    print(f"\n  Origin/Dest extraction: {passed} passed, {failed} failed out of {len(CASES)}")
    return failed == 0


def main():
    results = []
    results.append(("TransportTool 20 questions", test_transport_tool_20_questions()))
    results.append(("AgentCore intent detection", test_agentcore_intent_detection()))
    results.append(("AgentCore origin/dest extraction", test_agentcore_transport_origin_dest()))

    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)
    all_passed = True
    for name, passed in results:
        status = "PASS" if passed else "FAIL"
        print(f"  {status}: {name}")
        if not passed:
            all_passed = False

    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
