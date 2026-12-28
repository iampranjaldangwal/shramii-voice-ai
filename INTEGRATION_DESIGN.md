# Production integration design — one-page architecture

**Scope:** home appliance repair confirmation, consent-aware rescheduling, FAQ and human escalation. This repository implements only the text simulator. The following describes a proposed production integration, not deployed endpoints.

```mermaid
flowchart LR
    B["Booking platform"] -->|"GET tomorrow's visits"| W["Campaign worker + durable queue"]
    W -->|"Create outbound call (consented numbers)"| T["Twilio / Exotel"]
    T -->|"Signed DTMF, speech, status webhooks"| A["Voice API + idempotency"]
    A --> S["Streaming STT (Hindi / English)"]
    S --> G["LangGraph: conversation → RAG → scheduler"]
    G -->|"Grounded reply"| V["Streaming TTS"]
    V --> T
    G -->|"Transactional slot reservation + audit"| P[("PostgreSQL")]
    G -->|"Transcript + extracted JSON + decisions"| M[("MongoDB")]
    G -->|"Unclear / urgent / unknown"| H["Human review queue"]
    P -->|"Outbox / event publisher"| B
    G -.-> L["LangSmith (redacted traces)"]
```

| Interface / event (proposed) | Responsibility |
|---|---|
| `GET /api/visits?date=YYYY-MM-DD` | Booking platform exposes tomorrow's visits and contact consent. Worker checks opt-out before dialing. |
| `POST /webhooks/voice/start`, `POST /webhooks/voice/input` | Verify provider signatures; return IVR prompt or handle DTMF/speech. Map provider CallSid/CallUUID to a session; Twilio Gather or Exotel equivalent. |
| `POST /webhooks/voice/status` | Persist busy, no-answer, completed and failed events. Bounded retry only when permitted; opt-out suppresses all future automated calls. |
| `POST /api/booking-events`, `GET /api/schedule?date=...` | Outbox publishes confirmed/rescheduled/cancelled decisions; read query shows canonical technician schedule. |
| `POST /api/handoffs` | Durable priority queue and human operator screen; urgent bypasses normal scheduling; unknown pricing stays unquoted. |

**Data & locking.** PostgreSQL owns `customers` (consent), `technicians`, `visits`, `waiting_list`, `call_responses` and `final_schedule`. The prototype serializes writes with a guard-row UPDATE and database-enforced UNIQUE(technician_id, visit_date, slot). Production can partition guard locks by date/region or lock individual inventory rows in stable order (SELECT ... FOR UPDATE), recheck availability, update the reservation and enqueue compatible FIFO promotion in the same transaction. Keep the original reservation if a requested time is full. Promote only customers who have opted into that exact slot; otherwise send an invitation rather than confirm. MongoDB holds flexible transcript, model JSON and decision documents keyed by event ID. A transactional PostgreSQL outbox, idempotent Mongo upsert and event worker prevent cross-store partial failures. Persist provider event IDs uniquely; repeated callbacks must not reapply an action.

**Speech/latency target (design estimates, not measured):** stream STT partials while the person speaks; after end of utterance allow roughly 300–700 ms final STT, 300–1,000 ms extraction/RAG/model, 30–150 ms DB, 200–500 ms to first TTS audio (about 0.8–2.4 s total plus network variance). DTMF can skip STT/LLM. Add timeouts, barge-in and voice activity detection. Confirm any uncertain speech, particularly dates/slots. Use Hindi/English voices and a keypad escape route.

**Failures and privacy.** Validate webhook signatures, authenticate booking APIs, rate-limit, use queue retries/dead-lettering, retain call state durably, and apply per-event idempotency. On DB outage do not confirm or switch production bookings silently to a local database: pause updates, alert operations and reconcile queued events. On STT/LLM failure offer keypad or human; on missing FAQ entry do not estimate. Safety hazards receive conservative immediate warnings and priority human review. Obtain call/recording consent, minimise PII, redact LangSmith inputs, encrypt storage, enforce role-based access, retention/deletion and audit logs. Never call non-consenting numbers.
