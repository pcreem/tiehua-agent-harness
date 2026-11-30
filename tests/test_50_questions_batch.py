"""Batch test the 50-question test suite against the running backend.

Run with:  python tests/test_50_questions_batch.py
Requires:  backend running at http://localhost:8000
"""
from __future__ import annotations

import json
import urllib.request
import time
from pathlib import Path

BASE = "http://localhost:8000"
OUTPUT = Path(__file__).resolve().parent / "test_50_results.md"


def ask(message: str, language: str = "zh-TW", timeout: int = 90):
    payload = json.dumps({"message": message, "language": language}).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE}/api/v1/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data.get("status"), data.get("answer", ""), data.get("structured_data", {})
    except Exception as e:  # noqa: BLE001
        return "error", f"EXCEPTION: {e}", {}


QUESTIONS = {
    "天氣1": "台北今天的天氣如何？適合安排戶外旅遊嗎？",
    "天氣2": "這週末花蓮會下雨嗎？我想去太魯閣玩。",
    "天氣3": "明天阿里山的氣溫大概幾度？需要帶厚外套嗎？",
    "天氣4": "如果明天下雨，台南有哪些適合雨天去的景點？",
    "天氣5": "下週三台東的天氣如何？適合去海邊玩水嗎？",
    "天氣6": "台中和彰化今天哪個地方的天氣比較好？",
    "天氣7": "我打算去合歡山看日出，當天的天氣和雲層狀況適合嗎？",
    "天氣8": "最近墾丁風大嗎？適合安排水上活動嗎？",
    "景點9": "台中有哪些值得推薦的熱門景點？",
    "景點10": "我想去宜蘭玩，有沒有適合親子同遊的景點？",
    "景點11": "請推薦高雄適合拍照打卡的景點，最好有漂亮的海景。",
    "景點12": "新竹附近有沒有免費又適合半日遊的景點？",
    "景點13": "台北有哪些適合情侶約會的地方？",
    "景點14": "我喜歡大自然和森林，有推薦的南投景點嗎？",
    "景點15": "嘉義除了阿里山之外，還有哪些值得去的地方？",
    "景點16": "請推薦幾個適合一個人旅行、交通又方便的台灣景點。",
    "交通17": "從台北車站開車到九份老街，需要多久時間？",
    "交通18": "我想從台中開車到日月潭，沿途有推薦的景點嗎？",
    "交通19": "幫我規劃從高雄出發，依序前往墾丁、鵝鑾鼻燈塔及龍磐公園的開車路線。",
    "交通20": "從台北到花蓮開車，有哪些路線可以選擇？哪條比較推薦？",
    "交通21": "從台南市區開車到關子嶺溫泉區，大概要花多少時間？",
    "交通22": "我想從桃園出發，開車到新竹內灣老街，中途有適合休息的地方嗎？",
    "交通23": "如果我要一天內開車走訪台北陽明山、小油坑和擎天崗，怎麼安排路線比較順？",
    "交通24": "從台中開車到清境農場，沿途有哪些需要注意的路段？",
    "時程25": "幫我安排台南一日遊，早上 9 點出發，晚上 7 點結束。",
    "時程26": "我想安排台東三天兩夜行程，請幫我規劃每天的景點及時間。",
    "時程27": "週末想去南投玩兩天一夜，幫我安排順路、不會太趕的行程。",
    "時程28": "如果我只有半天時間在台北，有哪些景點適合安排在一起？",
    "時程29": "幫我安排一個台灣環島七天六夜的自駕行程。",
    "時程30": "我想在台中安排一天的美食與景點之旅，早上 10 點出發。",
    "時程31": "幫我規劃基隆一日遊，希望能安排海景、老街和夜市。",
    "時程32": "我只有三個小時可以在花蓮市區活動，有什麼景點適合安排？",
    "複合33": "我明天想從台北開車去宜蘭一日遊，請根據天氣幫我推薦景點，並安排完整行程及開車路線。",
    "複合34": "我計畫下週六去南投玩，想去清境農場和日月潭，請幫我確認天氣、規劃景點順序及開車時間。",
    "複合35": "幫我安排一趟花蓮兩天一夜自駕旅行，希望景點以自然風景為主，也請考慮天氣及各景點之間的車程。",
    "複合36": "我們一家四口想在週末從台中出發去苗栗玩，預算不要太高，希望安排親子景點、午餐地點及完整開車行程，如果下雨也請提供備案。",
    "複合37": "我想這週末去墾丁玩三天，請先查詢天氣，再推薦適合的景點及每天的開車路線。",
    "複合38": "我想從台北出發去宜蘭兩天一夜，如果第一天下雨，第二天放晴，可以怎麼調整行程？",
    "複合39": "幫我規劃一趟嘉義一日遊，希望早上去阿里山，下午回市區，請考慮車程及景點停留時間。",
    "複合40": "我想帶爸媽從高雄出發去台東玩兩天，請安排比較輕鬆的行程，避免長時間開車，並考慮天氣狀況。",
    "特殊41": "我不喜歡人潮太多的地方，有沒有比較冷門的台灣景點推薦？",
    "特殊42": "我想帶小朋友出門，但不希望走太多路，有推薦的景點嗎？",
    "特殊43": "我想安排一趟不花太多錢的台灣兩天一夜旅行，最好以免費景點為主。",
    "特殊44": "有沒有適合長輩去的景點？希望交通方便，而且不要有太多階梯。",
    "特殊45": "我喜歡看日落，有哪些台灣適合欣賞夕陽的景點？",
    "特殊46": "我想安排一趟寵物友善旅行，可以帶狗狗一起去的景點有哪些？",
    "模糊47": "我週末想出去玩，但還不知道去哪裡，你可以推薦幾個地方嗎？",
    "模糊48": "幫我規劃一趟兩天一夜旅行。",
    "模糊49": "我想去台南玩，除了剛剛推薦的景點，還有其他選擇嗎？",
    "模糊50": "如果我把第二天的行程改成去高雄，整個行程要怎麼調整？",
}


def main():
    passed = 0
    failed = 0
    results = []

    lines = ["# 50 題批量測試結果", f"後端: {BASE}", ""]

    for i, (label, q) in enumerate(QUESTIONS.items(), 1):
        print(f"[{i:2d}/50] {label}: {q[:50]}...", end=" ", flush=True)
        status, answer, sd = ask(q)
        ok = status == "passed" and len(answer.strip()) > 20
        if ok:
            passed += 1
            mark = "PASS"
        else:
            failed += 1
            mark = "FAIL"
        print(f"{mark} (status={status}, len={len(answer)})")
        results.append((label, mark, status, len(answer), q))
        lines.append(f"## {label}\n- 問題：{q}\n- 狀態：{mark} (status={status}, 回答長度={len(answer)})\n- 回答：\n{answer}\n")
        time.sleep(0.3)

    lines.append("\n---\n")
    lines.append(f"總計：{len(QUESTIONS)} 題，通過 {passed} 題，失敗 {failed} 題\n")

    OUTPUT.write_text("\n".join(lines), encoding="utf-8")
    print("\n" + "=" * 70)
    print(f"TOTAL: {len(QUESTIONS)}  PASS: {passed}  FAIL: {failed}")
    print(f"詳細結果已寫入: {OUTPUT}")
    print("=" * 70)

    # 顯示失敗詳情
    for label, mark, status, ln, q in results:
        if mark == "FAIL":
            st2, ans2, _ = ask(q)
            print(f"\n=== 失敗詳情: {label} ===")
            print(f"問題：{q}")
            print(f"狀態：{st2}, 長度：{len(ans2)}")
            print(ans2[:300])


if __name__ == "__main__":
    main()
