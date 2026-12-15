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
         "Write a short story about a robot learning to love."}
    ],
)

print(response.choices[0].message.content)
