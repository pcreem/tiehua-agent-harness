# System Design

## Architecture

User -> Harness (LangGraph) -> Agent (LLM Tool Calling) -> Tools (weather/attractions) -> Evaluator -> Feedback -> Retry/Fallback -> Final Answer

Safety guardrails wrap every stage: input check (Prompt Injection / PII / toxic content) before the agent, output check after the agent, fail-closed blocking.

## Components

| Component | Responsibility |
|-----------|----------------|
| agent_core | LLM client, tool executor, message formatter, system prompt, LLM Tool Calling loop |
| tools | get_weather, search_attractions (FTS5 full-text search over name/description/tags/categories) |
| harness | LangGraph state graph, intent classification (out-of-scope detection only), language detection, retry policy, feedback builder, human-in-the-loop |
| safety | Prompt Injection detection, PII detection, content filter, input/output guardrails, fail-closed |
| evaluation | Deterministic checks (tool_called, tool_success, parameter_accuracy, answer_completeness, groundedness, requirement_matching) |
| observability | Logging, metrics, tracing for every agent run and LLM call |
| dashboard | Overview, quality/safety reports, execution history, settings |

## Data Flow

1. Data sources: 台北市景點開放資料（377 筆，交通部觀光署）、Open-Meteo 天氣 API。
2. Storage: `data/processed/attractions.json` (SQLite FTS5 for full-text search).
3. Retrieval: FTS5 full-text search over name/description/tags/categories, with district hard constraint and category exclusion support.
4. Execution: LangGraph harness routes input through safety -> agent (LLM Tool Calling decides tool + args) -> safety -> evaluation -> retry/fallback.
5. Evaluation: deterministic evaluator (6 criteria) + optional LLM Judge against test datasets in `evaluation/datasets/`.
6. Observability: every run logged with status, attempt, latency, tool calls, safety decisions.

## Safety & Responsible AI

- **Prompt Injection**: regex detection, fail-closed blocking.
- **PII Detection & Redaction**: Taiwan ID card, phone, email redaction on input/output.
- **Content Filter**: toxic, hate speech, violence, self-harm, illegal activities detection.
- **Hallucination Guard**: groundedness check requiring answers to cite tool results; no fabrication.
- **Fail-closed**: safety checker exceptions block execution rather than allowing unsafe output.

## Evaluation & Test Datasets

Datasets live in `evaluation/datasets/`.

Deterministic evaluator uses 6 criteria:
- `tool_called` — necessary tool was called
- `tool_success` — tool returned success=true
- `parameter_accuracy` — city/district/category args match query
- `answer_completeness` — answer non-empty, not meaningless short reply
- `groundedness` — answer cites tool-returned data, no fabrication
- `requirement_matching` — answer addresses user intent

Out-of-scope refusal (non-Taipei, hotel/restaurant/transport/multi-day itinerary) is treated as correct behavior (`out_of_scope` status, counted as passed in success rate).

## Known Limitations

- Service scope limited to Taipei City weather and attractions only (377 attractions).
- Dataset does not provide indoor/outdoor, family suitability, or rainy-day suitability attributes; these are not used as filters.
- No scheduled/automated data refresh; updates are manual.
- No hotel, restaurant, transport, or multi-day itinerary features.
