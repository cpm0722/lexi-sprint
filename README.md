# LexiSprint Agent — 10-Minute Daily Domain English Learning Agent

**LexiSprint** is a production-structured **Google ADK 2.0** multi-agent web application designed for engineers and new hires onboarding into a new technical domain. Spend **10 minutes before work each day** practicing domain-specific English vocabulary and timed reading comprehension extracted directly from your own reading sources.

---

## Core Features

1. **Multi-Source Ingestion (4 Source Types)**
   - **Web URL**: Fetches technical articles/docs with SSRF protection.
   - **PDF Upload**: Extracts selectable prose across pages via `pypdf`.
   - **Markdown**: Strips code blocks/syntax and extracts clean English sentences.
   - **Google Docs (Public/Shared Link)**: Parses document ID and exports plain text via `/export?format=txt`.
2. **Vocabulary & Expression Subjective Quiz**
   - Highlights an unfamiliar technical term or expression in its original sentence.
   - Accepts **free-form subjective answers in Korean or English** (no multiple-choice).
   - Graded by `AnswerEvaluatorAgent` (0–100 score, `PASS`/`FAIL`, rubric feedback, Self-Eval verified).
3. **Timed Reading Comprehension Quiz**
   - Displays a 3–5 sentence paragraph (1–2 surrounding sentences) with the target sentence highlighted.
   - Runs a **word-count-based countdown timer** (`clamp(round(words / (wpm/60)) + 3, 6, 35)` seconds), then **hides the passage** so the learner writes their own subjective interpretation from comprehension.
4. **Spaced-Repetition Wrong-Answer Notebook**
   - Every `FAIL` is automatically recorded and prioritized first in future 10-minute daily sessions (default: 7 vocab + 3 reading).
   - Graduated after **2 consecutive `PASS`** reviews.

---

## Architecture & Google ADK 2.0 Multi-Agent Design

```mermaid
flowchart TB
    FE["React + Vite + TypeScript + Tailwind SPA"] <--> API["FastAPI Backend + OpenTelemetry"]
    API --> Coord["CoordinatorAgent (gemini-3.8-flash)"]
    Coord --> Ingest["SourceIngestionAgent (SequentialAgent · gemini-3.8-flash)"]
    Coord --> Gen["QuizGeneratorAgent (gemini-4-neon)"]
    Coord --> Eval["AnswerEvaluatorAgent (gemini-4-neon)"]
    Coord --> Plan["ReviewPlannerAgent (gemini-3.8-flash)"]
    Coord <--> Plugins["ObservabilityPlugin + PolicyGuardrailPlugin + HITL Hooks"]
    API <--> DB["SQLite / Cloud SQL + Semantic Vector Memory + Async Consolidator"]
```

### AgentOps Implementation Matrix

| Category | Criteria | Implementation Evidence |
| :--- | :--- | :--- |
| **Tool & Interface Design** | Docstrings, Naming, Schemas, Guided Errors | `agents/tools/*.py`, `agents/schemas/quiz_schemas.py`, `agents/tools/errors.py` (`ToolErrorResponse` with `recovery_instruction`) |
| **Context & Memory** | Constitutions, Compaction, Persistent & Vector State, Async Memory | `agents/prompts/constitutions.py`, `agents/workflow.py` (`EventsCompactionConfig`, `DatabaseSessionService`), `backend/db/semantic_memory.py`, `agents/plugins/async_memory.py` |
| **Orchestration & Logic** | Multi-Agent, Model Routing, Guardrails/Self-Eval, HITL | `agents/workflow.py`, `agents/config.py` (`gemini-3.8-flash` vs `gemini-4-neon`), `agents/plugins/policy_plugin.py`, `agents/tools/hitl_tools.py` |
| **Observability & Tracing** | Structured JSON Logs, Intent vs. Outcome, OpenTelemetry, PII Redaction | `backend/observability/logging.py`, `agents/plugins/observability_plugin.py`, `backend/observability/tracing.py`, `backend/observability/pii_redactor.py` (Regex + optional Cloud DLP) |
| **Infrastructure & CI/CD** | Golden Eval Suite, IaC + `agents-cli`, Secret Manager | `evals/golden_dataset.evalset.json`, `evals/run_eval.py`, `infra/terraform/`, `agents-cli-manifest.yaml`, `backend/config/secrets.py`, `.github/workflows/ci.yml` |

---

## Quick Start (Local Development)

### 1. Prerequisites
- Python 3.11+ & [`uv`](https://docs.astral.sh/uv/)
- Node.js 20+ (for the React frontend)
- *(Optional for cloud deploy)* `gcloud` CLI & `uvx google-agents-cli setup`

### 2. Configure Environment
```bash
cp .env.example .env
# Edit .env and set GOOGLE_API_KEY (or GOOGLE_GENAI_USE_VERTEXAI=true + GOOGLE_CLOUD_PROJECT)
```
> **Note**: Without an API key, LexiSprint automatically uses a deterministic offline fallback so you can run tests, golden evaluations, and UI demos locally with zero credentials.

### 3. Run Backend & Frontend
```bash
# Install Python dependencies
uv sync --extra dev

# Start FastAPI + ADK backend (http://localhost:8000)
uv run uvicorn backend.main:app --reload --port 8000

# In a second terminal, start React frontend (http://localhost:5173)
cd frontend && npm install && npm run dev
```

### 4. Run Tests, Linter, and Golden Evaluation Suite
```bash
uv run ruff check agents backend evals tests
uv run pytest -v
uv run python evals/run_eval.py
```

---

## Deploying to Google Cloud with `gcloud`, `agents-cli`, and Terraform

> **Recommended Authentication (Vertex AI IAM / ADC)**: Cloud Run deployments default to **Vertex AI** (`GOOGLE_GENAI_USE_VERTEXAI=true`, `GOOGLE_CLOUD_LOCATION=global`) using the Cloud Run Service Account (`roles/aiplatform.user`). **No `GOOGLE_API_KEY` is required.**

### Option A: Step-by-Step Deployment with `agents-cli` + `gcloud` (ADK 2.0 Standard)

```bash
# 1. Set your target GCP project & region
export PROJECT_ID="<YOUR_GCP_PROJECT_ID>"
export REGION="us-central1"

gcloud auth login
gcloud auth application-default login
gcloud config set project "$PROJECT_ID"

# 2. Enable required Google Cloud APIs
gcloud services enable \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  cloudbuild.googleapis.com \
  aiplatform.googleapis.com \
  --project="$PROJECT_ID"

# 3. Grant required IAM roles to the default Compute/Cloud Build service account
export PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format="value(projectNumber)")
export RUNTIME_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"

# 3a. Cloud Build permissions (read uploaded source archive, push container image, write build logs)
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${RUNTIME_SA}" \
  --role="roles/cloudbuild.builds.builder" \
  --condition=None

# 3b. Vertex AI runtime permission (invoke Gemini models without an API key)
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${RUNTIME_SA}" \
  --role="roles/aiplatform.user" \
  --condition=None

# 4. Install/verify Google Agents CLI
uvx google-agents-cli setup

# 5. Run read-only pre-deploy validation (dry-run)
agents-cli deploy --dry-run -d cloud_run --project "$PROJECT_ID"

# 6. Deploy agent + React Web UI to Cloud Run
agents-cli deploy -d cloud_run --project "$PROJECT_ID" --env-vars APP_ENV=production

# 7. Verify deployed health endpoint (service deploys with --no-allow-unauthenticated)
export SERVICE_URL=$(gcloud run services describe lexisprint-agent \
  --region="$REGION" --project="$PROJECT_ID" --format="value(status.url)")

curl -sS -H "Authorization: Bearer $(gcloud auth print-identity-token)" \
  "${SERVICE_URL}/api/health"

# 8. Access the deployed Web UI
# Option 8a: Local authenticated proxy (http://127.0.0.1:8080)
gcloud run services proxy lexisprint-agent --region="$REGION" --project="$PROJECT_ID"

# Option 8b: Direct browser access via Identity-Aware Proxy (IAP, Google Sign-In)
gcloud services enable iap.googleapis.com --project="$PROJECT_ID"
agents-cli deploy -d cloud_run --project "$PROJECT_ID" --iap --env-vars APP_ENV=production

# Grant IAP access to permitted Google accounts (must belong to an org-allowed domain if Domain Restricted Sharing is enabled)
gcloud iap web add-iam-policy-binding \
  --resource-type=cloud-run \
  --service=lexisprint-agent \
  --region="$REGION" \
  --project="$PROJECT_ID" \
  --member="user:<YOUR_ALLOWED_USER_EMAIL>" \
  --role="roles/iap.httpsResourceAccessor"

# 9. (Optional) Provision single-project observability (Cloud Trace & Logging)
agents-cli infra single-project
```

*(Optional — only if you prefer the Gemini Developer API with `GOOGLE_GENAI_USE_VERTEXAI=false` instead of Vertex AI)*:
```bash
printf "%s" "<YOUR_API_KEY>" | gcloud secrets create google-api-key --data-file=-
```

### Option B: Using Terraform IaC (`infra/terraform/`, Vertex AI Default)
```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars with your project_id and container_image (use_vertexai = true by default)
terraform init
terraform plan
terraform apply
```

---

## Security & Public Repository Hygiene
- **Zero hardcoded secrets**: All credentials are resolved via Google Cloud Secret Manager (`backend/config/secrets.py`) or local `.env` (gitignored).
- **SSRF & Prompt Injection Defense**: Outbound URLs are validated against internal/metadata IP ranges; learner answers are treated as untrusted data and scrubbed for PII prior to logging and memory persistence.
- **100% Synthetic Data**: All sample documents and golden evaluation cases use publicly safe, synthetic distributed-systems prose.
