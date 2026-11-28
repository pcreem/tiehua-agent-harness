import os
from openai import OpenAI

client = OpenAI(
    api_key="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJlbnYiOiJwcm9kdWN0aW9uIiwia2lsb1VzZXJJZCI6IjY4MGM3MGMxLTY0NGEtNGU4NC1hMGEwLWE5OTA0YTg0ZjAyNSIsImFwaVRva2VuUGVwcGVyIjoiYjI1MzEzZWMtM2E2Mi00YTk3LWE4Y2EtMGUxOGY0MmU5YmZhIiwidmVyc2lvbiI6MywiaWF0IjoxNzk1NzU5OTM0LCJleHAiOjE3OTgzNTE5MzR9.M0xLAj8a2CMYLl8QyjjQnstKHXB9yP6GbsA7OToqZHE",
    base_url="https://ai-gateway.kilo.ai/api/v1",
)

response = client.chat.completions.create(
    model="kilo-auto/free",
    messages=[
        {"role": "user", "content": "Why is the sky blue?"}
    ],
)

print(response.choices[0].message.content)
