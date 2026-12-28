# Shramii Voice AI Agent

**Author:** Pranjal Dangwal  
**Assignment:** AI/ML Intern — Voice AI Agent  
**Implementation:** Python 3.12, LangGraph, LangChain, Groq, Pydantic, FAISS, PostgreSQL/SQLite, MongoDB/JSON, LangSmith

A text-simulated home appliance repair call service. The synthetic dataset has 10 visits booked for tomorrow, 3 technicians, 4 pre-authorized waiting customers, and four non-overlapping two-hour windows per technician (12 potential reservations). Tomorrow is computed in Asia/Kolkata. No real calls, phone numbers or personal customer data are used.

## 1. Windows quick start — fastest demo

Extract the ZIP into a directory such as `D:\Projects\shramii-voice-ai`. Open that folder in VS Code and use its PowerShell terminal:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe run_tests.py
.\.venv\Scripts\python.exe main.py --mock --offline
```

Using `python.exe` directly avoids PowerShell execution-policy problems. `requirements.txt` pins the core versions tested on the Linux/Python 3.12 environment; FAISS and NumPy use compatible ranges because native wheels differ by platform. On macOS/Linux use:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
python run_tests.py
python main.py --mock --offline
```

The initial demonstration is deliberately **key-free**: SQLite, local JSON, actual LangGraph and FAISS, deterministic extraction. The program automatically generates `data/bookings.sqlite3` and `data/call_logs.json`. Each test runs in a new temporary directory; it does not alter your demo database.

### Interactive commands

```powershell
.\.venv\Scripts\python.exe main.py --schedule
.\.venv\Scripts\python.exe main.py --visit 1 --offline
.\.venv\Scripts\python.exe main.py --handoffs
.\.venv\Scripts\python.exe main.py --logs
```

Inside the CLI type a listed visit ID, then an IVR number and reply in natural language or use the labeled form. Blank input represents no answer. `/exit` exits the simulated call without implying cancellation.

Successful confirmation:

```text
Agent: Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule.
Customer: 1
Agent: Thank you. Let's collect the visit details. What is the appliance and what problem are you experiencing?
Customer: problem: AC not cooling; landmark: Clock Tower; slot: 09:00-11:00
Agent: Your visit is confirmed for 09:00-11:00 IST.
```

For Hindi input, type `समस्या: फ्रिज ठंडा नहीं हो रहा; पता: घंटाघर; समय: 16:00-18:00` after choosing option 3. For a full-slot case, choose option 3 on visit 1 and request 11:00-13:00. Choose 2 to cancel. The original booked reservations remain held on missed/unclear/urgent calls and opt-outs (until a person resolves them). The app does not treat silence or an opt-out as authorization to cancel a visit.

**Reset mock data only** (after closing the app): move the generated `data` folder elsewhere or choose a new `DATA_DIR` in .env. Do not delete any actual production database.

## 2. Enable the AI and semantic retrieval

Set the following in your local `.env` (do not commit it):

```dotenv
GROQ_API_KEY=YOUR_OWN_KEY
GROQ_MODEL=llama-3.3-70b-versatile
USE_LLM=True
USE_MOCK_DB=True
LANGCHAIN_TRACING_V2=true
LANGCHAIN_API_KEY=YOUR_OWN_LANGSMITH_KEY
LANGCHAIN_PROJECT=shramii-voice-ai
```

Run `python main.py --mock` without `--offline`. LangChain calls ChatGroq via `with_structured_output(ExtractedDetails, method="function_calling")`. Pydantic validates an enum intent and nullable problem, landmark and canonical slot. Explicit safety/consent/IVR signals always outrank the model. The model cannot reserve slots, schedule inferred times or override strong deterministic signals. Missing/unavailable keys and provider errors use labeled offline rules. Neither API secrets nor real phone numbers are stored in Git.

The FAQ/price corpus is in `rag/knowledge_base.py` with synthetic prices. FAISS vector retrieval works with a local feature-hashing embedding baseline (fast, no model download). For the **Hugging Face semantic embedding** implementation, install the optional dependencies and set:

```powershell
.\.venv\Scripts\python.exe -m pip install "langchain-huggingface>=0.2,<2" "sentence-transformers>=3,<6"
```

```dotenv
EMBEDDING_MODE=hf
HF_EMBEDDING_MODEL=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
```

The first semantic model download may be large; do this early or after the offline demo. HF initialization/download failures fall back to hash vectors. The mock demo/tests do not claim to have run the optional pretrained model. A retrieval policy gate requires exactly one supported FAQ topic, rejects ambiguous repair quotes and returns a fixed grounded source answer only (no generated price hallucinations). An inspection charge is not a repair quote. Retrieval candidates and source IDs appear in Mongo/JSON; unknown questions route to human review. The narrow policy is intentionally conservative rather than pretending every paraphrase is supported.

## 3. Agent flow

```mermaid
flowchart TD
    A[Call / text turn] --> B[Call and conversation agent]
    B --> C{Intent / completeness}
    C -->|FAQ question| D[RAG and policy agent]
    C -->|Urgent / repeated ambiguity| H[Human handoff]
    C -->|IVR / collect details / schedule / opt out| E[Scheduling and optimization agent]
    D -->|Verified FAQ| E
    D -->|Unknown| H
    H --> E
    E -->|Transaction / hold / cancel / reserve / promote| P[(PostgreSQL or SQLite)]
    E --> F[Persist turn]
    F --> P
    F --> M[(MongoDB or JSON)]
    F --> R[Reply and updated state]
    R -->|Next input if not terminal| A
```

**Call & conversation node:** checks existing opt-out; prioritizes hazards, no-answer, IVR validation and explicit consent; handles contradictory confirmation. It collects the problem, landmark and precise time window over multiple turns. The state contains call ID, visit ID, transcript, phase, desired action, accumulated structured fields, clarification count, flags, extraction result and decision. Each turn invokes the compiled LangGraph StateGraph. The CLI passes returned state into the next invocation; no external LangGraph checkpointer is necessary for this synchronous simulator.

**RAG & policy node:** retrieves FAQ documents with FAISS; only answers scoped, verified questions. Unknown price/coverage questions create a handoff. A known FAQ does not interrupt detail collection permanently.

**Scheduling & optimization node:** owns all DB mutations. It checks open slots, keeps old reservations when the desired one is full, offers exact alternatives, and reschedules/cancels transactionally. A compatible waiting customer is promoted FIFO by waitlist ID when a slot is freed. We assume mock waitlist customers already agreed to the listed slot. This is deterministic greedy allocation, not global route optimization or ML forecasting.

**Human handoff node:** flags the turn, ends the automated workflow and records the one-line reason. The human queue is represented by stored Mongo/JSON documents; it is not a staffed notification system.

**Persistence node:** records every input to relational `call_responses`, and transcript + Pydantic JSON + decisions + retrieval evidence in the document store. This includes wrong keys and missed calls. SQL writes and document upserts are separate; the proposed production outbox is described in the integration design.

### Why not let the LLM schedule directly?

Text extraction is probabilistic; slot allocation, consent and safety requirements are transactional business rules. This design uses the LLM to understand natural language, but the scheduler validates time windows, serializes all scheduling mutations, and relies on a database uniqueness constraint. A model cannot call an arbitrary database tool or invent availability.

## 4. Real PostgreSQL and MongoDB mode

Install/run local PostgreSQL and MongoDB, or use your own hosted instances. For a local Docker setup (optional; requires Docker Desktop):

```powershell
docker run -d --name shramii-postgres -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=shramii -p 127.0.0.1:5432:5432 postgres:16
docker run -d --name shramii-mongo -p 127.0.0.1:27017:27017 mongo:7
```

Configure .env:

```dotenv
USE_MOCK_DB=False
POSTGRES_URI=postgresql+psycopg2://postgres:postgres@localhost:5432/shramii
MONGO_URI=mongodb://localhost:27017
MONGO_DB=shramii
```

Use only the mock assignment database. Credentials above are for a disposable local demo, not a production deployment. Run `python main.py --live --schedule`, verify it prints `Storage: live` and 10 bookings, then start `python main.py --live`. SQLAlchemy creates tables automatically and seeds synthetic records for tomorrow once. Both backends are checked during start-up. If either connection fails, a warning and `Storage: mock` indicate the app is running SQLite + JSON instead. Existing live data is not copied to the fallback, and it does not silently switch stores after a transaction starts.

### Schema and database rationale

| Relational table | Main fields / constraints |
|---|---|
| customers | id PK, name, opt_out |
| technicians | id PK, name |
| visits | id PK, customer_id FK, visit_date, status, problem, landmark, reason, UNIQUE(customer_id, visit_date) |
| final_schedule | visit_id PK/FK, technician_id FK, visit_date, slot, UNIQUE(technician_id, visit_date, slot) |
| waiting_list | id PK, customer_id FK, preferred_slot, date, problem, landmark, status, UNIQUE(customer_id, date) |
| call_responses | event UUID PK, call_id, visit_id FK, timestamp, raw_input, outcome, reason |
| schedule_guard | single row (id=1), revision; all scheduling mutations lock this row |

PostgreSQL is relational and ACID: bookings, customers, technicians, time windows, constraints and joins need consistency. SQLite is a portable alternative for demo/tests and preserves the same model. The guard UPDATE acquires a PostgreSQL row lock (SQLite write lock). Within the same transaction the scheduler re-reads slot availability, updates the visit and reservation, and promotes a compatible waiting customer. The unique technician/date/slot constraint catches competing inserts. Because windows are canonical/non-overlapping, duplicate slot protection also prevents overlap in this fixture.

SQL query for tomorrow's schedule by technician (run in PostgreSQL; adjust the date if using an older seeded database):

```sql
SET TIME ZONE 'Asia/Kolkata';

SELECT t.name AS technician, s.slot, v.id AS visit_id,
       c.name AS customer, v.status
FROM final_schedule s
JOIN technicians t ON t.id = s.technician_id
JOIN visits v ON v.id = s.visit_id
JOIN customers c ON c.id = v.customer_id
WHERE s.visit_date = CURRENT_DATE + 1
ORDER BY t.id, s.slot;
```

MongoDB stores variable-length, document-oriented call records. Different turns can have different extraction fields, RAG results, or decisions. Store the entire turn transcript, extracted JSON, cumulative detail state and handoff metadata independently of booking rows. The JSON fallback uses an atomic file replace and is for a single-process simulator. PostgreSQL remains the authoritative scheduler.

MongoDB queries (mongosh):

```javascript
use shramii
db.call_logs.findOne()
db.call_logs.find({human_handoff: true}, {visit_id: 1, outcome: 1, reason: 1, transcript: 1})
```

In mock mode, `python main.py --logs` demonstrates the SQL response audit; `python main.py --handoffs` demonstrates the equivalent document query. A real saved document from the mock run is stored when using the interactive CLI; representative shape:

```json
{
  "visit_id": 1,
  "raw_input": "How much will the repair cost?",
  "outcome": "human",
  "reason": "FAQ has no verified answer",
  "human_handoff": true,
  "extracted_json": {
    "intent": "question",
    "appliance_problem": null,
    "landmark": null,
    "preferred_slot": null
  },
  "retrieval": {
    "known": false,
    "sources": []
  }
}
```

This snippet is illustrative; the generated document also contains UUID, time, full transcript, retrieved IDs, decision, and extraction mode.

## 5. LangSmith observability and trace submission

Create a LangSmith API key in your own account; add it to the .env configuration above. LangSmith captures Graph node timings, state transitions and LangChain model calls. The project uses only mock data. To emit the successful confirmation and controlled failure:

```powershell
.\.venv\Scripts\python.exe run_tests.py --trace
```

The offline tests still run first. The extra trace pair calls the same actual graph: `Shramii successful repair confirmation` and `Shramii failed autonomous quote (intentional handoff)`. The latter intentionally raises `HandoffRequired` in an outer traceable wrapper **after** the graph safely logs the unknown-price escalation. This is an explicit demonstration of a failed autonomous quote, not a fake infrastructure error; the prototype correctly hands off. The script prints real run IDs if available. Open your LangSmith project, verify both runs uploaded, and copy share links from the verified runs if permitted. No traces or links are generated without your own credentials. You can also submit the genuine graph trace for the human handoff as a business-failure example. No private keys or personal user data should be in shared traces.

## 6. Test results and training data

`python run_tests.py` asserts all eight required outcomes and six additional integration/guardrail scenarios. It checks persisted SQL state, document handoffs, retry and terminal states, original reservation ownership, unknown FAQ refusal, Hindi text, cancellation auto-fill, true composite uniqueness violation and a two-thread race for the final free slot. It writes a fresh `test_results.md` and exits nonzero on failure. The report in the repository was generated by an actual execution in offline mode. Re-run after installation for your local evidence.

| Required case | Expected behavior |
|---|---|
| 7 | Invalid IVR key, retry, response saved |
| [NO_ANSWER] | Missed-call status, old reservation retained |
| 1 then unavailable | Clear pending confirmation, request explicit cancel/reschedule |
| Vague after-lunch | Ask exact window; repeated uncertainty → human |
| Full slot | Keep original reservation, show alternatives |
| Burning smell | Safety message, urgent human review |
| Unknown repair cost | RAG rejects ungrounded quote; human handoff |
| Do not call again | Persist opt-out, end call, block future calls |

`training_data.jsonl` contains 10 synthetic multilingual chat-format samples. Each line is one JSON object with system/user/assistant messages; the assistant's message is serialized structured JSON matching the Pydantic schema. No training, fine-tuning or sensitive data is involved.

## 7. Three-minute demo recording plan

- **0:00–0:25:** Show the README flow diagram, `main.py --schedule`, 10 bookings, 3 technicians, 4 waiting customers. Identify storage mode.
- **0:25–0:55:** Walk through confirmation with details. Show extracted JSON and final confirmed appointment.
- **0:55–1:25:** Attempt a full slot and show alternatives; choose a free slot and show waitlist promotion. Explain the SQL unique constraint and transaction guard.
- **1:25–1:55:** Demonstrate burning-smell escalation or unknown repair price; run `main.py --handoffs` to show the saved document.
- **1:55–2:25:** Run `python run_tests.py`, show pass/fail report and the eight mandatory scenarios.
- **2:25–3:00:** Show verified LangSmith trace pair (if you configured it), SQL query, integration design, and limitations. Say clearly if your demo used the SQLite/JSON/lexical fallback.

## 8. Technical interview cheat sheet

| Question | Concise answer |
|---|---|
| What is LangGraph? | Stateful workflow graph. Each node is a function, conditional edges choose the next node based on state, and each CLI turn resumes from the returned state. |
| What is LangChain doing? | Constructs ChatPromptTemplate, invokes ChatGroq, and requests Pydantic-compatible structured output. It also exposes embeddings and FAISS integrations. |
| Why Pydantic? | Validates field types, allowed intents and four canonical time slots; missing values remain null. It does not by itself validate factual truth. |
| What is FAISS? | A similarity search index over embedded FAQ documents. The hash baseline is lexical; the optional multilingual Hugging Face model is semantic. |
| Why RAG? | Retrieves relevant factual policies and avoids unconstrained invented pricing; strict scope gating triggers handoff for unknown questions. |
| How do you prevent double-booking? | Database UNIQUE(technician_id, date, slot), explicit transaction with guard-row lock and re-read. Reschedule does not lose the original slot on conflict. |
| What is the optimization? | Earliest compatible FIFO waiting-customer promotion into a freed slot; deterministic and auditable. It is not a vehicle-routing solver. |
| Why two databases? | Relational transactions/joins for appointments; flexible documents for transcripts, extraction and decision metadata. |
| What if DBs are down? | In the offline demo, fall back at startup to isolated SQLite and JSON. In production, pause mutations, queue retries and reconcile; never silently write a separate schedule. |
| What is LangSmith? | Trace/observability platform for agent runs and model calls, enabling latency, input/output and error debugging. |
| Was a model trained? | No. Groq provides pretrained inference; 10 validated JSONL examples are potential future supervised training data. |
| How would real voice work? | Signed provider callbacks, DTMF and streaming STT/TTS, durable session state/idempotency and the same graph; see integration design. |

## 9. Repository submission

```powershell
git init
git add .
git commit -m "Implement multi-agent repair visit confirmation and scheduling"
git branch -M main
```

Create your own empty GitHub repository and use its remote URL to push. Verify `.env`, generated databases, API keys and virtual environment are ignored. Submit the repository URL, your actual recorded three-minute demo, two verified LangSmith trace URLs, the flow diagram, integration design, test results and JSONL samples in a reply to HR including your full name.

## 10. Scope and limitations

This is a **production-minded, runnable assignment prototype**, not a ready-to-deploy telephony service. Only offline functionality was executable in the build environment. Live PostgreSQL/MongoDB, Groq, Hugging Face model retrieval and LangSmith require your own local services or credentials and should be run before claiming live verification. Actual telephony, streaming STT/TTS, authentication, queue/operational alerting, durable Graph checkpoints, webhook idempotency across crashes, production database migrations/outbox, multi-process JSON writes, broader multilingual extraction and complete safety/consent policies are not implemented. The optional Groq extractor improves language coverage, but deterministic fallback supports only the documented patterns. Conservative hazard signals may over-escalate. All pricing is synthetic; the service is a mock appliance repair scenario only.
