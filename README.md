# 🐛 AI-Powered Code Debugging Assistant

> **Ollama (local LLM) × AST analysis** — submit Python code and receive
> severity-ranked review findings with explanations and fix suggestions.
> **100% free, runs locally, no API keys needed.**

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         CLIENTS                                 │
│                                                                 │
│   ┌──────────────┐       ┌──────────────────────────────────┐   │
│   │  VS Code      │       │  Streamlit UI  (port 8501)       │   │
│   │  Extension    │       │  ┌────────────────────────────┐  │   │
│   │  (TypeScript) │       │  │ Code Editor               │  │   │
│   │               │       │  │ Severity Summary Cards     │  │   │
│   │  • Diagnostics│       │  │ Expandable Issue Cards     │  │   │
│   │  • WebView    │       │  │ Syntax-Highlighted Fixes   │  │   │
│   └──────┬───────┘       └──┴──────────┬─────────────────┘  │   │
│          │                             │                     │   │
└──────────┼─────────────────────────────┼─────────────────────┘   │
           │         HTTPS / JWT         │                         │
           ▼                             ▼                         │
┌──────────────────────────────────────────────────────────────┐   │
│              FastAPI  Backend  (port 8000)                    │   │
│                                                              │   │
│   POST /review ──► ast_analyzer.py ──► llm_reviewer.py       │   │
│                     (stdlib ast)        (Ollama pipeline)     │   │
│                                                              │   │
│   GET  /health     POST /token (dev convenience)             │   │
│                                                              │   │
│   Security: JWT (HS256) · Rate limit (10/min) · CORS         │   │
└──────────────────────────────────────────────────────────────┘   │
           │                                                       │
           ▼                                                       │
┌──────────────────────┐                                           │
│   Ollama (local)     │                                           │
│   (codellama)        │                                           │
│   FREE — no API key  │                                           │
└──────────────────────┘                                           │
```

---

## Prerequisites

| Tool | Version | Notes |
|------|---------|-------|
| Python | ≥ 3.11 | |
| Ollama | latest | [ollama.com/download](https://ollama.com/download) — **free** |
| Docker & Docker Compose | ≥ 24.x / ≥ 2.x | Optional |
| Node.js (for VS Code ext) | ≥ 18 | Optional |

---

## Quick Start

### 1 — Install Ollama (one-time setup)

Download and install from [ollama.com/download](https://ollama.com/download), then pull a model:

```bash
ollama pull codellama
```

> 💡 This downloads the CodeLlama model (~4GB). It's free and runs entirely on your machine.

### 2 — Clone and configure

```bash
git clone https://github.com/kalyan081/ai-code-debugger.git
cd ai-code-debugger

cp .env.example .env
# No API keys needed! Just make sure Ollama is running.
```

### 3 — Run with Docker Compose

```bash
docker-compose up --build
```

| Service | URL |
|---------|-----|
| **API** | http://localhost:8000 |
| **API docs** | http://localhost:8000/docs |
| **Streamlit UI** | http://localhost:8501 |

### 4 — Generate a test JWT

```bash
curl -s -X POST http://localhost:8000/token \
  -H "Content-Type: application/json" \
  -d '{"sub": "dev"}' | python -m json.tool
```

Copy the `access_token` value and paste it into the Streamlit sidebar
or VS Code settings.

---

## Run Locally (without Docker)

```bash
# Make sure Ollama is running (it starts automatically after install)
ollama serve   # if not already running

# Create a virtual environment
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

pip install -r requirements.txt

# Terminal 1 — API
python main.py

# Terminal 2 — Streamlit
streamlit run app.py
```

---

## VS Code Extension

```bash
cd vscode-extension
npm install
npm run compile
```

Press **F5** to launch the Extension Development Host, then:

1. Open a Python file
2. Press **Ctrl+Shift+D** → *AI Code Debugger: Review This File*
3. Set `aiCodeDebugger.jwtToken` in Settings if prompted

See [vscode-extension/README.md](vscode-extension/README.md) for
packaging as a `.vsix`.

---

## API Endpoints

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| `GET` | `/health` | — | Liveness probe |
| `POST` | `/token` | — | Generate a test JWT |
| `POST` | `/review` | JWT | Submit code for review |

### `POST /review` — Request

```json
{
  "code": "def foo(x=[]):\n    pass\n",
  "filename": "example.py"
}
```

### `POST /review` — Response

```json
{
  "filename": "example.py",
  "total_issues": 1,
  "severity_breakdown": {
    "critical": 0,
    "warning": 1,
    "info": 0
  },
  "comments": [
    {
      "line_number": 1,
      "severity": "Warning",
      "issue": "Mutable default argument",
      "explanation": "Default mutable arguments are shared across calls …",
      "fix_suggestion": "def foo(x=None):\n    if x is None:\n        x = []\n"
    }
  ]
}
```

---

## Project Structure

```
ai-code-debugger/
├── ast_analyzer.py          # AST-based static analysis (stdlib only)
├── llm_reviewer.py          # Two-stage Ollama review pipeline (free, local)
├── main.py                  # FastAPI backend (JWT, rate limiting, CORS)
├── app.py                   # Streamlit frontend
├── requirements.txt         # Python dependencies
├── .env.example             # Environment template
├── Dockerfile               # API container
├── Dockerfile.streamlit     # UI container
├── docker-compose.yml       # Orchestration
├── .dockerignore
├── README.md                # ← you are here
└── vscode-extension/
    ├── src/extension.ts     # Extension source
    ├── package.json         # Extension manifest
    ├── tsconfig.json
    ├── .vscodeignore
    └── README.md
```

---

## Why Ollama?

| | OpenAI API | Ollama (this project) |
|---|---|---|
| **Cost** | 💰 Pay per token | ✅ Free forever |
| **Privacy** | Code sent to cloud | ✅ 100% local |
| **API Key** | Required | ✅ Not needed |
| **Internet** | Required | ✅ Works offline |
| **Setup** | Sign up + billing | ✅ One install command |

---

## License

MIT © 2026
