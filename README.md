# VaultPlan — Secret-Budget Group Planner

Group planning breaks down when nobody wants to announce their real budget cap, medical constraints, or private dealbreakers in a shared chat. **VaultPlan** gives each participant an isolated AI agent that holds their private constraints inside a sealed vault, negotiates only through polite public proposals over a live WebSocket arena, and guarantees zero secret leakage with a deterministic code-level Privacy Firewall—revealing vaults only after consensus (or deadlock) for a verifiable audit.

## Key Engineering Highlights

- **Hard Vault Isolation (`backend/vault_store.py`)**: Each user's `SecretVault` is stored strictly by `(room_id, user_id)` and injected into LangGraph via closure—never stored on `RoomState` or shared with any other agent.
- **Cyclic LangGraph Negotiation + Max-Min Mediator (`backend/graph.py`)**: Agents propose, counter, reject, or accept in structured JSON (`AgentMove`). Counters reset prior acceptances; hitting `max_rounds` triggers private per-user scoring and picks the max-min fairness winner (or cleanly declares deadlock when any hard constraint would be violated).
- **Deterministic Privacy Firewall (`backend/firewall.py`)**: Audits every outgoing message and proposal highlight for exact budgets (plain, comma, currency, `k`-shorthand), ±20% first-person budget-cap hints, `secret_notes` phrases/keywords, and verbatim dealbreaker claims—auto-rewriting via LLM or falling back to safe templates with zero false positives on public proposal prices.
- **Grounded Venue Search (`backend/tools.py`)**: Public-input-only cascade (`Tavily → Google Places API (New) → curated local cache`), attaching verified badges and snapping wildly hallucinated costs (>35% off).
- **1-Click Judge Demo Mode (`backend/demo_presets.py`, `frontend/`)**: Launch 3 realistic scenarios (`coastal_weekend`, `team_dinner`, `deadlock_mediator`) in either Live Gemini mode or offline Simulated mode, watch real-time firewall intercepts, and run the gated post-negotiation **Reveal Secret Vaults** audit (`403` mid-run, `200` once done).

## Local Setup

### Backend (`FastAPI` + `LangGraph`)

```bash
cd backend
cp .env.example .env   # Add your GOOGLE_API_KEY (optional: TAVILY_API_KEY, GOOGLE_PLACES_API_KEY)
pip install -r requirements.txt
cd ..
uvicorn backend.main:app --reload --port 8000
```

### Frontend (`Vite` + `React` + `TypeScript` + `Tailwind CSS`)

```bash
cd frontend
cp .env.example .env.local   # VITE_API_BASE_URL=http://localhost:8000
npm install
npm run dev
```

Open `http://localhost:5173`. Even without `GOOGLE_API_KEY`, the UI automatically defaults to **Fast Simulated Demo (`use_mock`)** so every scenario works out of the box.

## Running Verification Suites

```bash
python backend/test_phase1.py
python backend/test_phase2.py
python backend/test_phase3.py
python backend/test_phase4.py
python backend/test_phase6.py
```

Or run everything via `pytest`:

```bash
pytest backend/test_phase*.py -v
```

Frontend production build:

```bash
cd frontend && npm run build
```

## Deployment

### Backend on Render (`render.yaml`)

1. Push this repository to GitHub.
2. In Render, click **New → Blueprint** and select this repository (`render.yaml` configures the Python web service automatically).
3. Set the `sync: false` environment variables:
   - `GOOGLE_API_KEY`: your Gemini API key
   - `TAVILY_API_KEY`: *(optional)* for live web venue search (falls back cleanly to `local_cache`)
   - `CORS_ORIGINS`: your Vercel frontend URL (e.g. `https://your-app.vercel.app`)
4. Deploy and note the Render URL (e.g. `https://vaultplan-backend.onrender.com`).

### Frontend on Vercel (`frontend/vercel.json`)

1. In Vercel, import the same GitHub repository and set **Root Directory** to `frontend`.
2. Add environment variable:
   - `VITE_API_BASE_URL`: your Render backend URL (no trailing slash needed; normalized automatically).
3. Deploy — `frontend/vercel.json` handles SPA rewrites cleanly on refresh.
4. Update `CORS_ORIGINS` on Render to include your final Vercel URL if needed.
