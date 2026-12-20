# SmartWaste Multi-Agent System

An integrated multi-agent waste management simulation combining bin telemetry monitoring, AI-assisted citizen reporting (Gemini + LangGraph), OR-Tools Capacitated Vehicle Routing (CVRP), vehicle & fuel simulation, landfill diversion routing, and a multi-page Streamlit dashboard.

## Prerequisites

- Python 3.10+
- Virtual environment (recommended)

## Installation

```bash
python -m venv venv
# Windows PowerShell:
.\venv\Scripts\Activate.ps1
# macOS/Linux:
# source venv/bin/activate

pip install -r requirements.txt
```

## Running the Complete Application

### 1. Launch the Streamlit Dashboard (One Command)

```bash
streamlit run dashboard/app.py
```

### 2. Run the End-to-End CLI Simulation

```bash
python main.py
```

## Gemini API & Offline Simulation Mode

- By default (`config/settings.json`), `fallback_to_simulation` is `true`.
- If `GEMINI_API_KEY` is not set (or the Gemini API is unreachable), `GeminiService` automatically uses its deterministic offline simulation extractor so the full workflow and dashboard operate without external API connectivity.
- To enable live Gemini extraction, set `GEMINI_API_KEY` before launching:

```powershell
$env:GEMINI_API_KEY="your-api-key"
streamlit run dashboard/app.py
```

## Running Tests

```bash
python -m unittest discover -s tests -v
```
