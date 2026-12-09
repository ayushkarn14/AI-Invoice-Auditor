# AI Invoice Auditor

AI Invoice Auditor watches incoming invoices, extracts and translates content, validates data and ERP records, records mismatched fields, creates audit reports, supports human review, and indexes approved invoices into Qdrant for RAG retrieval.

## Architecture

| Service | Purpose | Container port | Host address |
|---|---|---:|---|
| `postgres` | Audit trail, checkpoints, ERP master data, invoice records | 5432 | `localhost:5432` |
| `redis` | Ephemeral LLM response cache; no persistent volume | 6379 | `localhost:6379` |
| `mockerp` | Mock ERP API | 8000 | `localhost:8001` |
| `agent` | Workflow and health API | 8000 | `localhost:8000` |
| `fileworker` | Incoming-directory watcher | None | Not exposed |
| `streamlit` | Human review and chatbot UI | 8501 | `localhost:8501` |

Persistent named volumes:

- `postgres_data`: PostgreSQL data.
- `invoice_files`: original, processed, review-pending, and failed invoices.
- `invoice_reports`: generated report JSON files.
- `qdrant_data`: vector embeddings and chunk payloads.

Redis does not use a named volume. `docker compose down` preserves named volumes; `docker compose down -v` permanently removes all volume data.

## Prerequisites

### Docker deployment

- Docker Engine or Docker Desktop
- Docker Compose v2
- At least 4 GB RAM available to Docker
- AWS credentials when Bedrock extraction or RAG generation is used

Verify Docker:

```bash
docker --version
docker compose version
```

### Local deployment

- Python 3.12
- Tesseract OCR and required language packs
- Poppler utilities
- PostgreSQL
- Redis is optional

Ubuntu/Debian example:

```bash
sudo apt-get update
sudo apt-get install -y python3.12 python3.12-venv tesseract-ocr poppler-utils
sudo apt-get install -y tesseract-ocr-deu tesseract-ocr-eng tesseract-ocr-fra tesseract-ocr-spa
```

## Runtime Configuration

Compose does not require a repository `.env` file. Supply runtime secrets only through the shell environment.

| Variable | Default | Purpose |
|---|---|---|
| `POSTGRES_PASSWORD` | `invoice` | PostgreSQL password |
| `AWS_REGION` | `us-east-1` | AWS Bedrock region |
| `AWS_DEFAULT_REGION` | `us-east-1` | AWS fallback region |
| `AWS_ACCESS_KEY_ID` | Empty | AWS access key |
| `AWS_SECRET_ACCESS_KEY` | Empty | AWS secret key |
| `AWS_SESSION_TOKEN` | Empty | Temporary AWS session token |
| `ERP_API_TOKEN` | Empty | Optional ERP bearer token |
| `REDIS_URL` | `redis://redis:6379/0` | Redis cache URL |
| `DATABASE_URL` | PostgreSQL in Compose | SQLAlchemy database URL |

AWS example:

```bash
export AWS_REGION=us-east-1
export AWS_DEFAULT_REGION=us-east-1
export AWS_ACCESS_KEY_ID='replace-me'
export AWS_SECRET_ACCESS_KEY='replace-me'
export AWS_SESSION_TOKEN='replace-me'
```

Do not copy credentials or `.env` files into Docker images or commit them to Git.

## Start Everything With Docker From Scratch

```bash
git clone <repository-url>
cd sep26-sp1-l1-agentic-ai-a-g4

docker compose config
docker compose build
docker compose up -d
```

Check service and endpoint health:

```bash
docker compose ps
curl --fail http://localhost:8000/health
curl --fail http://localhost:8001/health
curl --fail http://localhost:8501/_stcore/health
```

Open:

- Streamlit UI: http://localhost:8501
- Agent API: http://localhost:8000
- Agent Swagger: http://localhost:8000/docs
- Mock ERP API: http://localhost:8001
- Mock ERP Swagger: http://localhost:8001/docs

## Process an Invoice With Docker

Copy local invoices into the mounted worker volume:

```bash
mkdir -p data/incoming
docker compose cp data/incoming/. fileworker:/app/data/incoming/
```

Supported formats:

- PDF
- DOCX
- PNG
- JPG
- JPEG

Maximum file size: 15 MB.

The worker checks for stable files every five seconds. Files move to:

- `/app/data/processed/`: completed or duplicate files.
- `/app/data/processed/review_pending/`: human-review files.
- `/app/data/processed/failed/`: unsupported or failed files.
- `/app/outputs/reports/`: generated audit reports.

Monitor processing:

```bash
docker compose logs -f fileworker
```

## Review and Retrieval

1. Open http://localhost:8501.
2. Select `Human Review`.
3. Inspect extracted fields and discrepancy rows.
4. Approve, reject, or request changes.
5. Approval indexes the invoice/report into Qdrant.
6. Select `Chatbot` to ask questions about approved invoices.

## Stop and Reset Docker

Stop containers but retain PostgreSQL, invoices, reports, and Qdrant:

```bash
docker compose down
```

Restart:

```bash
docker compose up -d
```

Rebuild after source or dependency changes:

```bash
docker compose build
docker compose up -d --force-recreate
```

Delete every named-volume dataset:

```bash
docker compose down -v
```

Redis cache data is discarded whenever its container is recreated.

## Run Locally Without Docker

### 1. Create a Python environment

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 2. Configure the database

PostgreSQL:

```bash
export DATABASE_URL='postgresql+psycopg://invoice:invoice@localhost:5432/invoice_auditor'
```

SQLite development fallback:

```bash
export DATABASE_URL='sqlite:///./database.db'
```

PostgreSQL is the deployment database; SQLite is suitable for development and tests.

### 3. Start the mock ERP

Terminal 1:

```bash
source .venv/bin/activate
export DATABASE_URL='postgresql+psycopg://invoice:invoice@localhost:5432/invoice_auditor'
python mock_erp_server.py
```

Mock ERP listens on `0.0.0.0:8000` locally.

### 4. Start the agent API

Terminal 2:

```bash
source .venv/bin/activate
export DATABASE_URL='postgresql+psycopg://invoice:invoice@localhost:5432/invoice_auditor'
export ERP_API_BASE_URL='http://127.0.0.1:8000'
uvicorn agent_server:app --host 0.0.0.0 --port 8002
export AGENT_API_BASE_URL='http://127.0.0.1:8002'
```

If the mock ERP also runs on port 8000, use agent port 8002 as shown above.

### 5. Start Redis, optionally

Terminal 3:

```bash
redis-server --save "" --appendonly no
export REDIS_URL='redis://localhost:6379/0'
```

The application runs without Redis caching if Redis is unavailable.

### 6. Start the file worker

Terminal 4:

```bash
source .venv/bin/activate
export DATABASE_URL='postgresql+psycopg://invoice:invoice@localhost:5432/invoice_auditor'
export ERP_API_BASE_URL='http://127.0.0.1:8000'
export REDIS_URL='redis://localhost:6379/0'
export INCOMING_DIR='./data/incoming'
export PROCESSED_DIR='./data/processed'
export REPORT_DIR='./outputs/reports'
export QDRANT_DIR='./qdrant_storage'
python file_worker.py --incoming data/incoming --processed data/processed --interval 5
```

### 7. Start Streamlit

Terminal 5:

```bash
source .venv/bin/activate
export DATABASE_URL='postgresql+psycopg://invoice:invoice@localhost:5432/invoice_auditor'
export ERP_API_BASE_URL='http://127.0.0.1:8000'
export AGENT_API_BASE_URL='http://127.0.0.1:8002'
export REPORT_DIR='./outputs/reports'
export QDRANT_DIR='./qdrant_storage'
streamlit run ui/chatbot.py --server.address 0.0.0.0 --server.port 8501
```

Open http://localhost:8501.

## Workflow Lifecycle

1. The stable-file watcher detects an invoice.
2. A SHA-256 checksum and PostgreSQL processing record are created or reused.
3. Format, size, and duplicate checks run.
4. Text extraction and optional translation run.
5. Structured fields and line items are persisted.
6. Data validation checks fields and line arithmetic.
7. Business validation checks ERP vendor, PO, currency, SKU, quantity, and unit price.
8. One discrepancy database row is persisted for each mismatched field.
9. A JSON report is written and stored in PostgreSQL.
10. Human review decides whether to approve, reject, or request changes.
11. Approval indexes the invoice and report into Qdrant.

Unsupported, empty, oversized, duplicate, failed, rejected, review-pending, and completed files are all recorded in the audit trail.

## API Checks

Mock ERP health:

```bash
curl --fail http://localhost:8001/health
```

Agent health:

```bash
curl --fail http://localhost:8000/health
```

Invoke the agent workflow:

```bash
curl -X POST http://localhost:8000/workflow \
  -H 'Content-Type: application/json' \
  -d '{"file_path":"/app/data/incoming/example.pdf"}'
```

The workflow file path must be visible inside the agent container.

## Tests

Run tests:

```bash
python -m pip install -r requirements.txt
DATABASE_URL='sqlite:///./database.db' pytest -q
```

Validate Compose:

```bash
docker compose config --quiet
```

Inspect logs:

```bash
docker compose logs --tail=100
docker compose logs -f fileworker agent streamlit
```

## Dockerfiles

- `Dockerfile`: legacy/default agent image
- `Dockerfile.agent`: workflow and health API
- `Dockerfile.erp`: mock ERP API
- `Dockerfile.worker`: foreground file watcher
- `Dockerfile.ui`: Streamlit UI

All application Dockerfiles:

- Use pinned Python 3.12.11 base tags
- Install dependencies before copying application source
- Run as an unprivileged user
- Emit logs to stdout/stderr
- Run long-lived foreground processes
- Expose only the service-required container port
- Do not copy credentials or `.env` files

## Docker Operations and Diagnostics

Run these commands from the repository root.

### Service status and logs

```bash
docker compose ps
docker compose config --services
docker compose images
docker compose logs -f
docker compose logs -f fileworker
docker compose logs --tail=100 fileworker
docker compose logs --tail=100 agent
docker compose logs --tail=100 streamlit
docker compose logs --tail=100 mockerp
docker compose logs --tail=100 postgres
docker compose logs -f fileworker agent streamlit
```

### Health endpoints

```bash
curl --fail http://localhost:8000/health
curl --fail http://localhost:8001/health
curl --fail http://localhost:8501/_stcore/health
```

Open in a browser:

- Streamlit: http://localhost:8501
- Agent API: http://localhost:8000
- Agent Swagger: http://localhost:8000/docs
- Mock ERP: http://localhost:8001
- Mock ERP Swagger: http://localhost:8001/docs

### Copy invoices into the worker volume

```bash
mkdir -p data/incoming
docker compose cp data/incoming/. fileworker:/app/data/incoming/
docker compose cp data/incoming/INV_DE_004.pdf fileworker:/app/data/incoming/INV_DE_004.pdf
```

### Inspect files inside containers

```bash
docker compose exec fileworker find /app/data -maxdepth 3 -type f -printf '%P %s bytes\n'
docker compose exec fileworker find /app/data/incoming -maxdepth 1 -type f -printf '%f %s bytes\n'
docker compose exec fileworker find /app/data/processed -maxdepth 2 -type f -printf '%P %s bytes\n'
docker compose exec fileworker find /app/outputs/reports -maxdepth 1 -type f -printf '%f %s bytes\n'
```

Inspect container identity and shared-volume permissions:

```bash
docker compose exec fileworker sh -c 'id; stat -c "%n %U:%G %a %u:%g" /app /app/data /app/data/incoming /app/data/processed /app/outputs /app/outputs/reports'
```

### Inspect Docker volumes

```bash
docker volume ls --filter label=com.docker.compose.project=sep26-sp1-l1-agentic-ai-a-g4
docker volume ls
docker volume inspect sep26-sp1-l1-agentic-ai-a-g4_invoice_files
docker volume inspect sep26-sp1-l1-agentic-ai-a-g4_invoice_reports
docker volume inspect sep26-sp1-l1-agentic-ai-a-g4_postgres_data
docker volume inspect sep26-sp1-l1-agentic-ai-a-g4_qdrant_data
```

View named-volume files through containers:

```bash
docker compose exec fileworker ls -la /app/data
docker compose exec fileworker ls -la /app/data/incoming
docker compose exec fileworker ls -la /app/data/processed
docker compose exec fileworker ls -la /app/outputs/reports
```

### Query PostgreSQL

Open a PostgreSQL shell:

```bash
docker compose exec postgres psql -U invoice -d invoice_auditor
```

View processed files:

```bash
docker compose exec postgres psql -U invoice -d invoice_auditor -c 'SELECT id, file_checksum, document_id, filename, processing_status, processed_at FROM processed_files ORDER BY processed_at DESC;'
docker compose exec postgres psql -U invoice -d invoice_auditor -c 'SELECT processing_status, COUNT(*) FROM processed_files GROUP BY processing_status;'
```

View audit and human-review records:

```bash
docker compose exec postgres psql -U invoice -d invoice_auditor -c 'SELECT invoice_id, invoice_number, vendor_name, review_status, validation_status, processed_at FROM invoice_audit ORDER BY processed_at DESC;'
```

View processing events:

```bash
docker compose exec postgres psql -U invoice -d invoice_auditor -c 'SELECT id, file_checksum, status, message, created_at FROM processing_events ORDER BY created_at DESC LIMIT 30;'
```

Count audit records:

```bash
docker compose exec postgres psql -U invoice -d invoice_auditor -tAc 'SELECT count(*) FROM invoice_audit;'
```

View discrepancy rows:

```bash
docker compose exec postgres psql -U invoice -d invoice_auditor -c 'SELECT field_name, discrepancy_type, actual_value, expected_value, deviation, severity, status FROM invoice_discrepancies ORDER BY id DESC LIMIT 50;'
```

### Remove test processing data

```bash
docker compose exec postgres psql -U invoice -d invoice_auditor -c 'DELETE FROM invoice_discrepancies; DELETE FROM processing_events; DELETE FROM invoice_audit; DELETE FROM processed_files;' 
docker compose exec fileworker sh -c 'rm -rf /app/data/incoming/* /app/data/processed/* /app/outputs/reports/*'
```

Do not run this reset when retained audit data is required.

### Rebuild and recreate services

```bash
docker compose build fileworker
docker compose up -d --force-recreate fileworker

docker compose build agent fileworker streamlit
docker compose up -d --force-recreate agent fileworker streamlit
```

### Fix named-volume ownership

The shared application volumes use UID/GID `10001`:

```bash
docker run --rm -v sep26-sp1-l1-agentic-ai-a-g4_invoice_files:/data alpine:3.20 sh -c 'chown -R 10001:10001 /data && chmod -R u+rwX,g+rwX /data'

docker run --rm -v sep26-sp1-l1-agentic-ai-a-g4_invoice_reports:/data alpine:3.20 sh -c 'chown -R 10001:10001 /data && chmod -R u+rwX,g+rwX /data'

docker run --rm -v sep26-sp1-l1-agentic-ai-a-g4_qdrant_data:/data alpine:3.20 sh -c 'chown -R 10001:10001 /data && chmod -R u+rwX,g+rwX /data'
```

## Troubleshooting

### Service is unhealthy

```bash
docker compose ps
docker compose logs postgres mockerp agent fileworker streamlit redis
```

### Invoice is not processed

- Confirm the file is copied into `invoice_files`.
- Confirm the extension is PDF, DOCX, PNG, JPG, or JPEG.
- Confirm the file is 15 MB or smaller.
- Wait at least five seconds.
- Check `docker compose logs fileworker`.

### AWS or Bedrock fails

- Export AWS variables before starting Compose.
- Confirm credentials and region are valid.
- Confirm the configured models are available in that region.
- Recreate the agent and worker after credential changes.

### PostgreSQL data is missing

Do not run `docker compose down -v` unless data deletion is intentional. Use `docker compose down` for normal teardown.

### Redis is unavailable

This is nonfatal. RAG caching is disabled or skipped, while workflow processing continues.

## Repository Structure

- `agent_server.py`: workflow and health API
- `file_worker.py`: incoming-directory watcher
- `workflow.py`: LangGraph audit workflow
- `mock_erp_server.py`: mock ERP API
- `ui/chatbot.py`: Streamlit UI
- `database.py`: SQLAlchemy setup and initialization
- `models/`: invoice, discrepancy, processing event, ERP, and file models
- `agents/`: extraction, translation, validation, reporting, review, monitoring, and RAG agents
- `AIInvoiceAuditor/config/rules.yaml`: validation rules
- `tests/`: test suite