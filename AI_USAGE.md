# AI Usage Disclosure

## Tools used

- GitHub Copilot
- ChatGPT

## What I used them for

I used AI tools throughout the Assignment B implementation to understand the requirements, plan the architecture, draft parts of the implementation and tests, and troubleshoot issues.

Specifically, I used them for:

- Breaking down the R1–R9 business rules into implementation tasks.
- Planning the SQLite-based persistence and dispatcher architecture.
- Drafting and reviewing Python code and unit tests.
- Understanding idempotency, webhook verification, retries, callbacks and failure recovery.
- Getting Windows PowerShell and Python environment setup guidance.
- Diagnosing errors and interpreting provider execution results.
- Reviewing the submission documentation and identifying remaining verification gaps.

## What I wrote or decided myself

I selected Assignment B, chose the workflow assignment, set up the private repository and Python environment, and made implementation and testing decisions with AI assistance.

I ran the tests and provider scenarios, examined the generated `final_state.csv`, and compared the results against the provider's `/admin/leads` endpoint.

Much of the implementation was AI-assisted. I take responsibility for understanding the submitted code, its design decisions, limitations and behaviour.

## Where the AI was wrong or unhelpful

One example involved the `c_zen_winback` campaign. An initial suggestion assumed that the campaign would run on Sunday morning. After checking `campaigns.json`, I identified that its allowed calling days were Monday through Friday. We corrected the expected scheduling behaviour accordingly.

Some initial terminal instructions also caused confusion about which process was using the provider port. This required checking the running processes and identifying the correct terminal.

These examples reinforced the importance of verifying AI suggestions against the actual assignment requirements and execution results.

## How I verified AI-generated code

I used the following verification steps:

- Ran the 23 unit tests; all passed.
- Performed clean and injected-failure provider runs.
- Compared the generated 200-row `final_state.csv` against the provider's `/admin/leads` results.
- Checked the provider's `/admin/report` for violations and active calls.
- Tested webhook signature verification, duplicate handling and recovery from missing webhook results.
- Interrupted the dispatcher using Ctrl+C, restarted it while keeping the provider running, and checked that processing resumed correctly.

The verified runs reported zero mismatches and zero provider violations.

A forced `kill -9` restart and execution against an unseen provider seed have not yet been tested.
