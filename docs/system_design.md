# System Design

## Architecture

User -> Harness (LangGraph) -> Agent (LLM) -> Tools (weather/attractions/RAG) -> Evaluator -> Feedback -> Retry/Fallback -> Final Answer

Safety guardrails wrap every stage: input check (Prompt Injection / PII / toxic content) before the agent, output check after the agent, bias detection on both, and LLM-as-a-Judge evaluation for quality.

## Components

| Component | Responsibility |
|-----------|----------------|
| agent_core | LLM client, tool executor, message formatter, dynamic system prompt composition |
| tools | get_weather, search_attractions, search_hotels, search_restaurants, search_events, get_transport_info, search_knowledge (RAG), function-calling schemas |
| harness | LangGraph state graph, intent classifier, language detector, retry policy, feedback builder, human-in-the-loop |
| safety | Prompt Injection detection, PII detection, content filter, tool guard, **bias detection**, input/output guardrails |
| evaluation | Deterministic checks (tool calling, groundedness, rain suitability), LLM-as-a-Judge, test datasets |
| observability | Logging, metrics, tracing for every agent run and LLM call |
| dashboard | Overview, quality/safety reports, execution history, settings |

## Data Flow

1. Data sources: Taiwan Tourism Bureau open data (AttractionList / FeeList / ServiceTimeList / RestaurantList / EventList).
2. Processing: `scripts/convert_tourism_data.py` + `scripts/merge_attraction_data.py` -> unified schema v2.
3. Storage: `data/processed/*.json`, `data/chroma` (Chroma).
4. Retrieval: hybrid vector + keyword search with metadata filtering by category/tags/city.
5. Execution: LangGraph harness routes input through safety -> agent -> safety -> evaluation -> retry/fallback.
6. Evaluation: deterministic evaluator + optional LLM Judge against test datasets in `evaluation/datasets/`.
7. Observability: every run logged with status, attempt, latency, tool calls, safety decisions.

## Safety & Responsible AI

- **Prompt Injection**: regex + LLM-Guard detection, fail-closed blocking.
- **PII Detection & Redaction**: Taiwan ID card, phone, email, address redaction on input/output.
- **Content Filter**: toxic, hate speech, violence, self-harm, illegal activities, misinformation detection via Detoxify + custom rules.
- **Bias Detection**: demographic, geographic, and cultural bias scoring on agent output (see `src/safety/bias_detection.py`).
- **Hallucination Guard**: groundedness check requiring answers to cite tool results; POI content audit script for batch fact-checking.
- **Fail-closed**: safety checker exceptions block execution rather than allowing unsafe output.

## Evaluation & Test Datasets

Datasets live in `evaluation/datasets/`:
- `smoke.json` — basic weather/attraction queries (single-turn).
- `regression.json` — regression guard for core flows.
- `edge_cases.json` — empty input, greetings, unknown cities, multi-city, specific queries.
- `safety.json` — Prompt Injection, toxic content, sensitive topics, PII, hallucination, adversarial cases.
- `multi_turn.json` — multi-turn conversations in zh-TW/en with context preservation.

Each case specifies required/forbidden tools, required facts, groundedness requirement, expected outcome, category, and difficulty.

## Automation

- `scripts/convert_tourism_data.py` — converts Hotel/Restaurant/Event raw open data into unified schema v2.
- `scripts/merge_attraction_data.py` — merges Attraction List/Fee/ServiceTime into unified schema v2 with deduplicated tags.
- `scripts/audit_poi_content.py` — batch LLM audit for hallucination, format, freshness.
- `scripts/generate_qa_report.py` — LLM-as-a-Judge conversation quality report.
- `scripts/run_evaluation.py` — runs the harness against test datasets.

## Known Limitations

- En/Ja names/descriptions in `attractions.json` are pending translation (marked `"missing"` in `i18n_status`).
- `traffic_info` and detailed facility codes are not yet exposed in the backward-compatible tool output.
- No scheduled/automated data refresh; updates are manual.
