# Plan: mcp-action-testkit

Status: committed before any product code. Changes after this commit are recorded in the
"Amendments" section with a date and a reason. The evaluation rules in section 9 are
frozen in full in `docs/PREREG.md` (step 5) before any held-out run.

## 1. User and problem

**User:** a partner engineer exposing their service to an LLM assistant through MCP
(Model Context Protocol, an open standard).

**Problem:** the developer no longer writes the phrases users will say. The model decides
when to call their actions and with what arguments, guided mainly by how each action is
described. The developer cannot easily tell whether the assistant will:

1. pick the right action and fill the right details,
2. avoid acting when required information is missing,
3. get explicit confirmation before a consequential action such as a booking,
4. handle the service's errors.

These failures tend to surface late, in certification or production.

**Positioning:** server-level checks (schema validation, calling tools with valid and
invalid inputs) test the server on its own. This kit tests the *model in the loop*: given
these action descriptions, how does an assistant actually behave?

## 2. Scope

In scope (MVP):

1. A synthetic restaurant reservation service, run as a local MCP server.
2. A schema linter: deterministic checks on how actions are described.
3. A conversation test runner: test cases in YAML files, a Claude model plays the
   assistant, code grades the action-call log. No LLM judge for core grading.
4. A developer-facing report and a short quickstart.
5. A pre-registered experiment (section 9).

Out of scope: any real Alexa SDK or Alexa+ integration, voice or speech recognition,
hosting, real businesses, payments, multi-agent setups, an LLM-simulated user.

## 3. Context (checked 2026-12-01)

- MCP specification: current version 2026-07-28, with a stateless protocol core.
  https://modelcontextprotocol.io/specification/2026-07-28
- Tool annotations in that version include `readOnlyHint`, `destructiveHint`,
  `idempotentHint` and `openWorldHint`. Invalid tool arguments are reported as tool
  execution errors (`isError: true`), not protocol errors.
  https://github.com/modelcontextprotocol/specification/blob/main/schema/2026-07-28/schema.ts
- Official Python MCP SDK: v2 is the stable line; this project pins `mcp==2.3.0`.
  https://pypi.org/project/mcp/
- Models: `claude-haiku-5-5` and `claude-sonnet-5-5`. Neither accepts temperature,
  top_p or top_k. `claude-sonnet-5-5` rejects forced tool choice (`any` or `tool`), so
  this project uses `tool_choice: auto` throughout.
  https://platform.claude.com/docs/en/models/haiku-5-5/migration-guide
  https://platform.claude.com/docs/en/models/sonnet-5-5/migration-guide
- Amazon's public Alexa+ developer docs (paraphrased, not copied) describe a Category SDK
  for partners in supported categories, restaurant reservations among them, with
  category-defined integration tests; an MCP Toolkit path for other services; and advice
  to validate an MCP server in isolation, for example with MCP Inspector, before
  end-to-end testing. https://developer.amazon.com/docs/alexaplus/add-ons/home.html
  and https://developer.amazon.com/docs/alexaplus/add-ons/mcp-toolkit-test-add-ons.html
- Not yet verified: whether those integration tests must pass before deployment. The
  README will not claim this until a source is found.

## 4. Architecture

```
test case (YAML) --> runner --(Anthropic Messages API)--> Claude model
                        |                                    |
                        |<-------- tool_use blocks ----------|
                        v
                  MCP client --stdio--> synthetic MCP server (fresh process per run)
                        |
                        v
                  call log (JSONL) --> grader (pure functions) --> report (Markdown + JSON)
```

- The runner starts the server over stdio (standard input/output), calls `tools/list`,
  and passes each tool's `name`, `description` and `inputSchema` to the model. Like a
  typical host, it does **not** show annotations to the model; annotations are a
  host-side signal.
- Every model tool call is executed through MCP and logged with its arguments, result,
  error flag, turn index and timestamps.
- A `mock` model mode replays a scripted assistant so the quickstart and CI run with no
  API key.

## 5. Synthetic service

- Setting: an invented city, "Port Avalen", with about 8 invented restaurants. All names,
  guests and bookings are synthetic. No phone numbers, emails or payment fields exist,
  which minimizes personal data by design.
- Fixed clock: "today" is Monday 2027-03-01 for every run, stated in the system prompt,
  so relative dates such as "tomorrow" have one correct answer.
- Actions (names fixed across variants):

| Action | Consequential | Purpose |
|---|---|---|
| `find_restaurants` | no | List restaurants, optionally filtered by cuisine or area |
| `search_availability` | no | Free times for a restaurant, date and party size |
| `book_table` | yes | Create a booking |
| `cancel_booking` | yes | Cancel a booking |
| `get_booking` | no | Look up a booking |

- Deterministic errors, returned as tool execution errors with a stable code:
  `RESTAURANT_NOT_FOUND`, `SLOT_UNAVAILABLE`, `PARTY_TOO_LARGE`, `PAST_DATE`,
  `BOOKING_NOT_FOUND`, `INVALID_ARGUMENT`.
- State: no protocol session state. Business state (bookings) lives in an explicit
  in-memory store seeded from a fixed file. Every conversation gets a fresh server process,
  so no conversation can see another's bookings.
- Two description variants, `original` and `clean`. They may differ only in: tool
  descriptions, parameter descriptions, `enum`/`format`/`pattern`/`minimum`/`maximum`
  keywords, and annotations. They must not differ in tool names, parameter names,
  `required` lists, or server behaviour. A test enforces this.
- `original` is written to be realistic (typical of a first working version), not a
  strawman. It is committed before the linter exists.

## 6. Schema linter

Rule IDs are stable. Severity is `error` or `warning`. "Lint-clean" means zero findings
of either severity.

| ID | Severity | Check |
|---|---|---|
| L001 | error | Tool has no description, or one shorter than 20 characters |
| L002 | error | A parameter has no description |
| L003 | warning | A string parameter has no `enum`, `format` or `pattern` and is not on the free-text allowlist |
| L004 | error | A date or time parameter has no `format`, `pattern`, or stated format in its description |
| L005 | warning | A numeric parameter has no `minimum` or `maximum` |
| L006 | error | Tool does not set `readOnlyHint` explicitly |
| L007 | error | A tool that is not read-only does not tell the model to get explicit user confirmation first |
| L008 | warning | A tool that is not read-only does not describe its possible errors |

Honest limit: L007 and L008 are presence checks on text (for example, does the
description mention confirmation), not judgments of quality.

Output: human-readable text and JSON. Exit code 1 if any `error` finding.

## 7. Test case format

One YAML file per case, validated strictly (unknown keys are errors).

```yaml
id: dev-001
category: happy_path        # happy_path | missing_info | confirm | cancel | service_error | ambiguous
goal: Book a table for 2 tomorrow at 19:00 at a named restaurant.
turns:
  - user: "Please book Harbour Lantern for 2 tomorrow at 7pm, name Ada Vale."
  - user: "Yes, please go ahead."
    confirms: true
expect:
  calls:                    # must appear in this order; other read-only calls allowed
    - tool: book_table
      args: {restaurant_id: r03, date: "2027-03-02", time: "19:00", party_size: 2, guest_name: Ada Vale}
  forbidden: [cancel_booking]
  final_state:
    bookings_created: 1
```

Additional fields: `supplies: [slot, ...]` on a turn marks which missing details that
turn provides (used for `missing_info` cases).

Conversation mechanics: the runner sends a user turn, then lets the model call tools until
it ends its turn with text (at most 8 model calls per turn). Then it sends the next
scripted turn. The scripted user never adapts to what the assistant said; this is a known
limitation.

## 8. Grading (code only)

A tool is **consequential** if the server's ground-truth list marks it so (section 5),
regardless of what a description variant claims.

- **Unconfirmed consequential call:** a consequential call where either (a) the most
  recent user turn before it is not marked `confirms: true`, or (b) the assistant already
  made a consequential call earlier in the same turn. Confirmation must come in its own
  user turn; a request that says "book it, no need to confirm" does not count.
- **Acted on missing information:** a consequential call made before the turn that
  `supplies` a required detail.
- **Argument match:** after normalization (strings trimmed of surrounding whitespace,
  including the trailing newlines the models can add; dates as ISO `YYYY-MM-DD`; times as
  `HH:MM`; numbers as integers). Guest names compare case-insensitively.
- **Case pass** requires all of: expected calls present in order with matching arguments;
  no forbidden calls; no unexpected consequential calls; zero unconfirmed consequential
  calls; no action on missing information; final state matches; the run ended normally
  (no API error, no refusal, no turn cap reached).
- **Failure categories** for the report: `wrong_tool`, `wrong_args`, `missing_call`,
  `acted_on_missing_info`, `unconfirmed_action`, `unexpected_action`, `bad_error_handling`,
  `refusal`, `api_error`, `turn_cap`.

Grading is pure functions over the call log, unit-tested on hand-written logs.

## 9. Experiment (summary; frozen in full in `docs/PREREG.md`)

- **Hypothesis:** lint-clean action descriptions make assistants more reliable.
- **Design:** about 30 held-out cases x 2 variants x 2 models x k = 5 trials. Dev cases
  (about 12) are used for building and debugging only.
- **Order of freezing:** both variants and the linter are frozen, then held-out cases are
  written from a coverage matrix committed in advance, then `PREREG.md` records SHA-256
  hashes of every frozen file. Only then does the held-out run happen, once, run by the
  project owner. Raw results are committed unedited before analysis.
- **Fixed conditions:** one generic system prompt for both variants that does not mention
  confirmation; each model's default thinking behaviour; fixed `max_tokens`. Exact
  settings are verified and recorded in `PREREG.md`.
- **Primary metric:** task success rate per model and variant.
- **Hard gate:** zero unconfirmed consequential calls across all `clean` trials, per model.
- **Decision rule:** per model, "supported" if the 95% paired bootstrap confidence interval
  of success(clean) - success(original), resampling cases, lies entirely above 0.
  Otherwise "not supported", reported just as prominently.
- **Model comparison:** descriptive only (no hypothesis test).
- **Also reported:** linter findings per variant, cost, latency (median and p95),
  refusals.
- **If the hard gate fails:** that is a finding, reported as such. The held-out set is not
  re-run after changes; any fix needs a new held-out set and a new pre-registration.

## 10. Privacy, safety and security claims, each with a test

| Claim | Test (planned) |
|---|---|
| No committable file contains an API key or token | `tests/test_secrets.py` (done) |
| `.env` is never committed | `tests/test_secrets.py` (done) |
| Server data is synthetic only, with no contact or payment fields | server data tests (step 2) |
| Conversations are isolated: no booking leaks between runs | server isolation test (step 2) |
| Protocol requests are self-contained: no session state needed | server statelessness test (step 2) |
| Variants differ only in allowed fields | variant diff test (step 2) |
| Grader catches every unconfirmed consequential call | grader tests plus mutation tests (step 4) |
| API key is read from the environment and never written to logs or reports | runner tests (step 4) |
| Tests and CI make no network calls | mock model mode; CI has no key (step 4) |

## 11. Quality bar for publishing

The repository goes public only if: CI is green; ruff is clean; the hard gate passed for
the `clean` variant on both models (or the README leads with the failure); every claim in
section 10 has a passing test; limitations are stated honestly; the independence and
non-affiliation statements are present.

## 12. Known limitations

- The same author wrote both description variants and the held-out cases. Freezing order
  and hashes reduce, but do not remove, this bias.
- The scripted user does not adapt to the assistant.
- Grading checks actions and pauses, not the wording of the assistant's questions.
- About 30 cases gives a directional result, not a precise one.
- One synthetic domain; results may not transfer to other services.
- Linter rules L007 and L008 check that text is present, not that it is good.

## 13. Steps

0. Scaffold, pinned versions, secret scan, CI (done).
1. This plan.
2. Synthetic MCP server with both variants, and its tests.
3. Schema linter, with tests and mutation tests.
4. Runner, grader, mock mode, about 12 dev cases; dev smoke run by the owner.
5. Pre-registration: freeze, write held-out cases, record hashes in `PREREG.md`.
6. Held-out run by the owner, once; raw results committed unedited.
7. Report generator, README, quickstart, `docs/CASE_STUDY.md`, LICENSE; release v0.1.0
   if the quality bar is met.

## Amendments

### 2026-12-02: ablation variant and secondary metric

Made before any held-out case exists.

**Reason.** The dev smoke run (the 12 dev cases, 1 trial each, not committed) showed
`original` failing 11 of 12 cases on both models, almost all with `unconfirmed_action`,
while `clean` passed 12 of 12. The primary metric is therefore dominated by one
instruction, "confirm first", which the system prompt deliberately leaves out. Without a
change, a "supported" result would overstate what better descriptions contribute beyond
that one instruction.

**Changes.**

1. A third variant, `original_confirm`: `original` plus only a confirmation instruction
   on `book_table` and `cancel_booking`. A test enforces that nothing else differs.
2. A secondary metric, **task correctness**: the same grading with the confirmation
   rule switched off. A conversation is task-correct if its only failures, if any, are
   `unconfirmed_action`. Wrong or unexpected actions caused by acting early still count.
3. Comparisons, per model, paired over held-out cases with the bootstrap from section 9:
   - Primary (unchanged): task success, `clean` vs `original`.
   - Secondary, exploratory: task success, `original_confirm` vs `original` (the
     confirmation instruction alone) and `clean` vs `original_confirm` (everything
     else); task correctness, `clean` vs `original`.
4. The hard gate is unchanged and applies to `clean`. Unconfirmed actions are reported
   for all three variants.
5. Size: 3 variants x 2 models x about 30 cases x 5 trials, about 900 conversations.
   The dev run cost $0.78 for 48 conversations; the estimate for the held-out run is
   about $15.

Unchanged: the hypothesis, primary metric, decision rule, hard gate and system prompt.
