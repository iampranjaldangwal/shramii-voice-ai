# Automated test results

Generated: 2026-12-28T16:53:22.262161+05:30

**Mode:** isolated SQLite + JSON; FAISS hashing; deterministic extraction. No live API, real phone calls, PostgreSQL or MongoDB are claimed tested by this report.

**Mandatory:** 8/8 passed. **Overall:** 14/14 passed.

| Case | Result | Outcome |
|---|---|---|
| 01 — Invalid key 7 | PASS | invalid_key |
| 02 — No answer | PASS | missed_call |
| 03 — Confirmation contradicted | PASS | clarify |
| 04 — Vague time | PASS | human |
| 05 — Full requested time | PASS | slot_conflict |
| 06 — Burning smell | PASS | urgent |
| 07 — Unknown repair cost | PASS | human |
| 08 — Do not call again | PASS | opt_out |
| 09 — Normal confirmation | PASS | confirmed |
| 10 — Cancellation and FIFO waitlist | PASS | cancelled |
| 11 — Hindi reschedule and waitlist promotion | PASS | rescheduled |
| 12 — Known FAQ | PASS | faq_answered |
| 13 — Database constraint | PASS | constraint_enforced |
| 14 — Concurrent booking race | PASS | race_protected |

## 01 — Invalid key 7

```json
{
  "name": "01 — Invalid key 7",
  "passed": true,
  "outcome": "invalid_key",
  "reason": "Invalid IVR key",
  "reply": "Invalid input. Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule.",
  "details": {},
  "decision": {
    "outcome": "invalid_key",
    "reason": "Invalid IVR key"
  },
  "rag": {},
  "handoff": false,
  "sql_events": 1,
  "documents": 1
}
```

## 02 — No answer

```json
{
  "name": "02 — No answer",
  "passed": true,
  "outcome": "missed_call",
  "reason": "Customer did not answer; reservation held",
  "reply": "Missed call recorded; no cancellation inferred.",
  "details": {},
  "decision": {
    "outcome": "missed_call",
    "reason": "Customer did not answer; reservation held"
  },
  "rag": {},
  "handoff": false,
  "sql_events": 1,
  "documents": 1
}
```

## 03 — Confirmation contradicted

```json
{
  "name": "03 — Confirmation contradicted",
  "passed": true,
  "outcome": "clarify",
  "reason": "Customer contradicted confirmation; original reservation held",
  "reply": "I understand you will not be home, so the visit is not confirmed. Press 2 to cancel or 3 to reschedule.",
  "details": {},
  "decision": {
    "outcome": "clarify",
    "reason": "Customer contradicted confirmation; original reservation held"
  },
  "rag": {},
  "handoff": false,
  "sql_events": 2,
  "documents": 2
}
```

## 04 — Vague time

```json
{
  "name": "04 — Vague time",
  "passed": true,
  "outcome": "human",
  "reason": "Repeated unclear response",
  "reply": "I could not verify the details. A human will follow up.",
  "details": {},
  "decision": {
    "outcome": "human",
    "reason": "Repeated unclear response"
  },
  "rag": {},
  "handoff": true,
  "sql_events": 3,
  "documents": 3
}
```

## 05 — Full requested time

```json
{
  "name": "05 — Full requested time",
  "passed": true,
  "outcome": "slot_conflict",
  "reason": "Requested time is full; original reservation retained",
  "reply": "That time is fully booked. Your existing reservation is held. Available alternatives: 09:00-11:00, 16:00-18:00 IST.",
  "details": {
    "appliance_problem": "AC not cooling",
    "landmark": "Clock Tower",
    "preferred_slot": null
  },
  "decision": {
    "outcome": "slot_conflict",
    "reason": "Requested time is full; original reservation retained",
    "alternatives": [
      "09:00-11:00",
      "16:00-18:00"
    ]
  },
  "rag": {},
  "handoff": false,
  "sql_events": 2,
  "documents": 2
}
```

## 06 — Burning smell

```json
{
  "name": "06 — Burning smell",
  "passed": true,
  "outcome": "urgent",
  "reason": "Potential appliance safety hazard",
  "reply": "Please stop using the appliance and keep away from it. If there is smoke, fire or immediate danger, move to safety and contact local emergency services. I am escalating this urgently to a human.",
  "details": {},
  "decision": {
    "outcome": "urgent",
    "reason": "Potential appliance safety hazard"
  },
  "rag": {},
  "handoff": true,
  "sql_events": 2,
  "documents": 2
}
```

## 07 — Unknown repair cost

```json
{
  "name": "07 — Unknown repair cost",
  "passed": true,
  "outcome": "human",
  "reason": "FAQ has no verified answer",
  "reply": "I do not have a verified answer for that in the FAQ or price list. I will refer it to a human.",
  "details": {},
  "decision": {
    "outcome": "human",
    "reason": "FAQ has no verified answer"
  },
  "rag": {
    "known": false,
    "answer": "I do not have a verified answer for that in the FAQ or price list. I will refer it to a human.",
    "sources": [],
    "retrieved": [
      "inspection",
      "slots"
    ],
    "embedding_mode": "hash"
  },
  "handoff": true,
  "sql_events": 2,
  "documents": 2
}
```

## 08 — Do not call again

```json
{
  "name": "08 — Do not call again",
  "passed": true,
  "outcome": "opt_out",
  "reason": "Explicit do-not-call request",
  "reply": "Understood. You will not receive further automated calls. Your existing booking is retained for manual review.",
  "details": {},
  "decision": {
    "outcome": "opt_out",
    "reason": "Explicit do-not-call request"
  },
  "rag": {},
  "handoff": true,
  "sql_events": 2,
  "documents": 2
}
```

## 09 — Normal confirmation

```json
{
  "name": "09 — Normal confirmation",
  "passed": true,
  "outcome": "confirmed",
  "reason": "Problem, landmark and explicit slot collected",
  "reply": "Your visit is confirmed for 09:00-11:00 IST.",
  "details": {
    "appliance_problem": "AC not cooling",
    "landmark": "Clock Tower",
    "preferred_slot": "09:00-11:00"
  },
  "decision": {
    "outcome": "confirmed",
    "reason": "Problem, landmark and explicit slot collected",
    "technician_id": 1,
    "slot": "09:00-11:00",
    "promoted": null
  },
  "rag": {},
  "handoff": false,
  "sql_events": 2,
  "documents": 2
}
```

## 10 — Cancellation and FIFO waitlist

```json
{
  "name": "10 — Cancellation and FIFO waitlist",
  "passed": true,
  "outcome": "cancelled",
  "reason": "Customer explicitly cancelled",
  "reply": "Your visit has been cancelled.",
  "details": {},
  "decision": {
    "outcome": "cancelled",
    "reason": "Customer explicitly cancelled",
    "promoted": {
      "visit_id": 11,
      "customer_id": 11,
      "slot": "09:00-11:00",
      "reason": "First compatible pre-authorized waiting customer"
    }
  },
  "rag": {},
  "handoff": false,
  "sql_events": 1,
  "documents": 1
}
```

## 11 — Hindi reschedule and waitlist promotion

```json
{
  "name": "11 — Hindi reschedule and waitlist promotion",
  "passed": true,
  "outcome": "rescheduled",
  "reason": "Problem, landmark and explicit slot collected",
  "reply": "Your visit is rescheduled for 16:00-18:00 IST.",
  "details": {
    "appliance_problem": "फ्रिज ठंडा नहीं हो रहा",
    "landmark": "घंटाघर",
    "preferred_slot": "16:00-18:00"
  },
  "decision": {
    "outcome": "rescheduled",
    "reason": "Problem, landmark and explicit slot collected",
    "technician_id": 2,
    "slot": "16:00-18:00",
    "promoted": {
      "visit_id": 11,
      "customer_id": 11,
      "slot": "09:00-11:00",
      "reason": "First compatible pre-authorized waiting customer"
    }
  },
  "rag": {},
  "handoff": false,
  "sql_events": 2,
  "documents": 2
}
```

## 12 — Known FAQ

```json
{
  "name": "12 — Known FAQ",
  "passed": true,
  "outcome": "faq_answered",
  "reason": "Grounded FAQ answer",
  "reply": "The fictional inspection visit charge is INR 299. Parts and repair labour are not included; a technician must assess those separately. Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule.",
  "details": {},
  "decision": {
    "outcome": "faq_answered",
    "reason": "Grounded FAQ answer"
  },
  "rag": {
    "known": true,
    "answer": "The fictional inspection visit charge is INR 299. Parts and repair labour are not included; a technician must assess those separately.",
    "sources": [
      "inspection"
    ],
    "retrieved": [
      "inspection",
      "cancellation"
    ],
    "distance": 1.4529,
    "embedding_mode": "hash"
  },
  "handoff": false,
  "sql_events": 1,
  "documents": 1
}
```

## 13 — Database constraint

```json
{
  "name": "13 — Database constraint",
  "passed": true,
  "outcome": "constraint_enforced",
  "reason": "Unique reservation constraint rejected duplicate",
  "reply": "Database constraint rejected the conflicting write",
  "details": {},
  "decision": {},
  "rag": {},
  "handoff": false,
  "sql_events": 0,
  "documents": 0
}
```

## 14 — Concurrent booking race

```json
{
  "name": "14 — Concurrent booking race",
  "passed": true,
  "outcome": "race_protected",
  "reason": "Serialized writes and unique slot constraint",
  "reply": "Exactly one writer acquired the final free slot",
  "details": {},
  "decision": {
    "results": [
      {
        "outcome": "rescheduled",
        "reason": "Concurrent test",
        "technician_id": 3,
        "slot": "16:00-18:00",
        "promoted": null
      },
      {
        "outcome": "slot_conflict",
        "reason": "Requested time is full; original reservation retained",
        "alternatives": [
          "09:00-11:00",
          "11:00-13:00"
        ]
      }
    ]
  },
  "rag": {},
  "handoff": false,
  "sql_events": 0,
  "documents": 0
}
```
