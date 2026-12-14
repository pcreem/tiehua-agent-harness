import os
from openai import OpenAI

client = OpenAI(
    api_key="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJlbnYiOiJwcm9kdWN0aW9uIiwia2lsb1VzZXJJZCI6IjI0NTViNThlLTYxYTUtNGEzMi1iNzBmLTQ5NjlmMTMyZGRiMSIsImFwaVRva2VuUGVwcGVyIjoiYjRmMzRhMTMtY2Y2MC00Yzk4LWJjYTAtODYzOWU3NWQ1ZjBkIiwidmVyc2lvbiI6MywiaWF0IjoxNzk2OTA4NjI4LCJleHAiOjE3OTk1MDA2Mjh9.2bJFBQ34QoMuMXh1QonnRktL2VfUfsgnjQuh2dbGyT0",
    base_url="https://ai-gateway.kilo.ai/api/v1",
)

response = client.chat.completions.create(
    model="nvidia/nemotron-3.5-super-vl:free",
    messages=[
        {"role": "user", "content": 
         """有旅客想到台南玩 以下是ai產生的部分結果 把全部的資料整理後 
         天氣資訊：目前天氣： 晴朗, 溫度 24.4°C, 降雨機率 8% 未來預報： 2026-12-12 多雲 19.0-28.6°C, 降雨機率 9%; 2026-12-13 雨 20.0-28.7°C, 降雨機率 27%; 2026-12-14 多雲 18.9-27.9°C, 降雨機率 52%; 2026-12-15 晴朗 17.1-26.6°C, 降雨機率 4%; 2026-12-16 晴朗 15.5-26.5°C, 降雨機率 2%; 2026-12-17 晴朗 18.6-28.7°C, 降雨機率 2%; 2026-12-18 多雲 19.4-28.6°C, 降雨機率 4%;

推薦室內景點：
1. 蕭壠文化園區（佳里區）
2. 顏水龍紀念公園（下營區）
3. 下營區產業文化展示館（下營區）
4. 南部科學園區（新市區）
5. 楊逵紀念館（新化區）
1. 未知: 景點名稱：神秘氣場露營區

補充資訊：
周邊可推薦地點：
相關資訊：
地點：臺南市楠西區
類別：nature
         
         回答旅客的問題:我下週想去台南玩，如果遇到下雨，有沒有適合情侶去的室內景點？希望是有文化特色、可以待兩三個小時的地方。"""}
    ],
)

print(response.choices[0].message.content)
