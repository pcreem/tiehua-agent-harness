# Taiwan Tourism Agent - Evaluation Dashboard
# Hugging Face Space Deployment

This Space deploys the Taiwan Tourism Agent Evaluation Dashboard as a Streamlit app.

## Setup

1. Create a new Space on Hugging Face with SDK: Streamlit
2. Add these secrets in Space settings:
   - `KILO_API_KEY`: Your Kilo AI API key
   - `KILO_BASE_URL`: https://api.kilo.ai/api/gateway (optional)
   - `KILO_MODEL`: nvidia/nemotron-3-ultra-550b-a55b:free (optional)

## Files

- `app.py` - Main Streamlit application
- `requirements.txt` - Python dependencies
- `dashboard/` - Dashboard source code

## Local Development

```bash
cd dashboard
pip install -r requirements.txt
streamlit run app.py
```

## Environment Variables

Required:
- `KILO_API_KEY`: Kilo AI API key for LLM Judge and agent

Optional:
- `KILO_BASE_URL`: Custom base URL (default: https://api.kilo.ai/api/gateway)
- `KILO_MODEL`: Default model (default: nvidia/nemotron-3-ultra-550b-a55b:free)

## Data

The dashboard expects evaluation reports in `evaluation/reports/` directory.
Reports should be JSON files with the evaluation results structure.

## Features

- 📊 Overview metrics (pass rate, avg score, retries)
- 🔧 Tool usage analytics
- 🛡️ Safety metrics and violations
- 🤖 LLM Judge evaluation results
- 📅 Evaluation timeline
- 📊 Interactive visualizations with Plotly