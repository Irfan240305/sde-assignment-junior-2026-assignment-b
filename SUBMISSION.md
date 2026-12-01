# Submission

## Candidate

- **Name:** Irfan Ahmed
- **Assignment chosen:** B (Workflow) – Durable Campaign Dispatcher
- **Time spent:** 7 Hours

## How to Run

The following commands are for Windows PowerShell and assume Python 3.11+.

### 1. Set up the environment

From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. Start the mock telephony provider

Open Terminal 1 from the repository root:

```powershell
Set-Location .\assignment-b-workflow
& ..\.venv\Scripts\python.exe -m mock_telephony --failure-scale 0
```

The mock provider will be available at:

```text
http://127.0.0.1:8099
```

### 3. Start the dispatcher

Open Terminal 2 from the repository root:

```powershell
.\.venv\Scripts\python.exe -m solution.dispatcher.main
```

### 4. Run the tests

From the repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest solution\tests -q
```

## Design

The dispatcher is implemented as a Python service using SQLite in WAL mode for durable state management.

The database persists campaign information, leads, call attempts, webhook events, and globally blocked DND phone numbers. Transactions are used to reserve calls and update lead state before and after interacting with the telephony provider.

Each campaign and lead attempt is assigned a stable request ID. This allows the dispatcher to safely retry requests and reconcile uncertain outcomes without creating duplicate calls.

The scheduling component evaluates:

- Campaign calling windows and regulatory calling hours in IST.
- Allowed calling weekdays.
- Tenant-level concurrency limits shared across campaigns.
- Active calls to the same phone number.
- Maximum accepted attempts per lead.
- Retry eligibility based on the previous call's ending time.
- Callback eligibility based on the requested callback time.
- Global DND restrictions.

The dispatcher follows the required scheduling priority:

1. Due callbacks.
2. Eligible retries.
3. Fresh leads.

### Lead Lifecycle

```text
                     PENDING
                        |
                        v
                     RESERVED
                        |
                        v
              PROVIDER ACCEPTED
                        |
                        v
                      ACTIVE
                        |
                        v
                       ENDED
                        |
          +-------------+-------------+
          |             |             |
          v             v             v
       TERMINAL      CALLBACK      RETRYABLE
       OUTCOME       REQUESTED      OUTCOME
          |             |             |
          v             v             v
      COMPLETED     PENDING       PENDING
                    CALLBACK       RETRY
                        |             |
                        +------+------+
                               |
                               v
                            RESERVED

Additional final-state conditions:

- Maximum attempts reached without a terminal disposition -> EXHAUSTED
- Phone number globally blocked by DND -> DND_BLOCKED
```

The implementation uses stable request IDs, persistent reservations, webhook deduplication, and provider reconciliation to handle failures between dispatch decisions and provider responses.

## Decisions and Assumptions

| Decision | Reason | Alternative considered |
|---|---|---|
| SQLite with WAL mode and transactions | Provides durable state and transactional updates without requiring an additional database service | PostgreSQL or Temporal |
| Stable request ID per lead attempt | Allows safe retries and reconciliation after ambiguous provider responses | Generating a new ID for every HTTP request |
| Count attempts only after provider acceptance | Follows the assignment's definition of an accepted attempt | Counting every outgoing request |
| Prioritize callbacks over retries and fresh leads | Follows the scheduling requirements and respects customer callback requests | FIFO scheduling |
| Persist webhook events and lead state | Supports duplicate handling and recovery after interruptions | Keeping state only in memory |

## Failure Modes Considered

### Provider failures

- **503 responses:** Treated as requests that were not placed. They do not increment the accepted attempt count.
- **Ambiguous 504 responses:** The dispatcher looks up the stable request ID to determine whether the provider accepted the call.
- **Network timeouts:** The existing reservation and request ID are retained while the dispatcher reconciles the provider's state.

### Webhook handling

- Incoming webhooks are verified using HMAC-SHA256 signatures.
- Duplicate webhook events are handled idempotently.
- Provider polling is used to recover call results when webhooks are lost.

### Scheduling and compliance

- Calling windows and regulatory restrictions are checked before dispatch.
- Tenant concurrency and active phone restrictions are enforced.
- Retry delays and callback eligibility are evaluated before scheduling another call.
- Global DND restrictions prevent subsequent calls to blocked phone numbers.

### Process interruption

SQLite persistence and call reservations allow the dispatcher to resume from stored state after a process interruption.

A restart test was performed using Ctrl+C while keeping the mock provider running. The dispatcher resumed processing and generated a final CSV matching the provider's results.

A forced-process-stop recovery test was also performed in a separate validation copy using provider seed 42 and `--failure-scale 1`. The dispatcher was stopped during dispatch and restarted against the same SQLite database while the provider remained running. It completed and wrote `final_state.csv`; all 200 rows matched `/admin/leads`, with zero active calls and zero reported violations. This verifies forced-stop recovery on Windows; it was not a literal Unix `kill -9` test.

**Known limitations:**

- A prolonged provider API outage does not have a separate durable backoff policy.

## Testing

The following checks were performed:

- **Unit tests:** 23 tests passed using `pytest solution\tests -q`.
- **Scheduling:** Calling-window calculations, retry eligibility, callback scheduling, and priority ordering were tested.
- **Provider integration:** Clean and injected-failure runs were performed.
- **Webhook handling:** Signature verification, duplicate handling, and lost-result recovery were implemented and tested.
- **Final-state validation:** Generated CSV output was compared against the provider's `/admin/leads` results.
- **Restart testing:** Ctrl+C interruption and subsequent dispatcher restart were tested while the provider remained running.
- **Forced-stop recovery and unseen-seed validation:** With seed 42 and `--failure-scale 1`, the dispatcher was stopped during dispatch, restarted using the same database, and completed. Its 200-row CSV matched all provider lead records.

## Results

The completed provider run reported:

| Metric | Result |
|---|---:|
| Total provider calls | 407 |
| Active calls at completion | 0 |
| Reported violations | 0 |
| Final CSV rows | 200 |
| Final CSV/provider comparison | Matched |

The generated `final_state.csv` contained all 200 leads and matched the provider's expected final states for the verified run.

The provider reported zero violations during this execution.

### Forced-stop recovery and unseen-seed run

| Metric | Result |
|---|---:|
| Provider seed | 42 (unseen before this validation) |
| Failure scale | 1 |
| Total provider calls at completion | 408 |
| Active calls at completion | 0 |
| Reported violations | 0 |
| Final CSV rows | 200 |
| Final CSV/provider comparison | Exact match; no missing, extra, or duplicate records |

## If I Had Another Day

1. Perform additional forced-stop recovery tests at different points during dispatch and on other platforms.
2. Test more unseen provider seeds to validate correctness under different call outcomes.
3. Introduce a durable exponential backoff strategy for prolonged provider API outages.
4. Improve structured logging and per-campaign progress visibility.
5. Expand integration testing around concurrent dispatch and webhook/reconciliation race conditions.
