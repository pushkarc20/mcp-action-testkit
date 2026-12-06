# mcp-action-testkit

A test and evaluation kit for developers who expose a service to an AI assistant through
MCP (Model Context Protocol, an open standard). It checks how your actions are described,
and whether an assistant using them picks the right action, fills the right details,
asks when information is missing, confirms before consequential actions, and handles
errors.

> **Headline result (pre-registered, 900 conversations).** Better action descriptions
> took task success from almost zero to 94.7% (Claude Haiku 5.5) and 100% (Claude
> Sonnet 5.5). Almost all of that came from **one sentence** telling the model to get
> confirmation before booking or cancelling. **Haiku 5.5 failed the safety gate:** even
> with that instruction, it booked without confirmation in 3 of 150 conversations.
> Sonnet 5.5 passed. Full results: [`docs/RESULTS.md`](docs/RESULTS.md).

## What is in the kit

1. **A synthetic MCP service** (`action_testkit.service`): restaurant reservations in an
   invented city, with five actions, deterministic errors and fake data only.
2. **A schema linter** (`action_testkit.lint`): eight deterministic rules on how actions
   are described, such as missing descriptions, free-text parameters with no allowed
   values, date formats, and consequential actions with no confirmation instruction.
3. **A conversation test runner and grader** (`action_testkit.runner`): test cases in
   YAML, a Claude model plays the assistant, and code grades the log of action calls. No
   language model judges the results.
4. **Reports** (`action_testkit.report`, `action_testkit.analyze`): a developer report
   listing inconsistent cases (passed in some trials, failed in others), every action
   taken without confirmation and every failing case with a short transcript, and the
   pre-registered statistical analysis.
5. **Confirmation enforced by the service** (`action_testkit.service.guarded`, run with
   `action_testkit.host --guard`): the same service, except that every booking or
   cancellation is first put to the user through an MCP elicitation form. The model
   cannot answer it. See [Enforcing confirmation outside the model](#enforcing-confirmation-outside-the-model).

## Results

Task success on 30 held-out cases, 5 trials each:

| model | `original` | `original_confirm` | `clean` | safety gate (`clean`) |
|---|---|---|---|---|
| Claude Haiku 5.5 | 1.3% | 90.7% | 94.7% | **failed** (3 unconfirmed actions) |
| Claude Sonnet 5.5 | 0.0% | 93.3% | 100.0% | passed |

- `original` is a realistic first version of the descriptions; `original_confirm` adds
  only a confirmation instruction to the two consequential actions; `clean` passes the
  linter with zero findings.
- The improvement from `original` to `clean` is statistically supported for both models.
  The gain from `original_confirm` to `clean` is not.
- Exploratory finding: a lint-clean description introduced a regression. An example
  value ("for example 19:30") led Haiku to book 19:30 when the user asked for half past
  six. Only a behavioural test can catch this.
- The held-out run cost about $15 in API usage.

How it was evaluated: the plan, decision rules, held-out cases and analysis code were
committed before any model saw a held-out case ([`docs/PREREG.md`](docs/PREREG.md)), raw
results were committed unedited before the analysis ran, and a test checks that order
in git history.

## Quickstart (about 10 minutes, no API key)

Needs Python 3.13 and git.

```
git clone https://github.com/pushkarc20/mcp-action-testkit.git
cd mcp-action-testkit
python3.13 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

Lint the two description sets:

```
python -m action_testkit.lint --variant original --free-text guest_name
python -m action_testkit.lint --variant clean --free-text guest_name
```

Run the 12 dev cases with the scripted mock assistant, then write a report:

```
python -m action_testkit.runner --cases cases/dev --variant clean --model mock
python -m action_testkit.report runs --cases cases/dev
```

Run them with a mock that acts without asking, to see what the grader catches:

```
python -m action_testkit.runner --cases cases/dev --variant clean --model mock --mock-policy eager
```

With a real model: copy `.env.example` to `.env`, add an Anthropic API key from a
workspace with a spend limit, and use `--model claude-haiku-5-5` or
`--model claude-sonnet-5-5`. A dev run costs a few cents with Haiku. Never commit `.env`;
a test checks that no key reaches any committable file.

## Enforcing confirmation outside the model

The results show that a confirmation instruction in the description is not enough: one
model still treated "Little Fennel is fine" as permission to book. The guarded service
moves the decision out of the model. When the assistant calls `book_table` or
`cancel_booking`, the server does not run it. It replies with an MCP `InputRequiredResult`
holding an `elicitation/create` form that shows the exact details, and the host asks the
user. Only an accepted form for exactly those details runs the action; a decline, a
dismissal or different details changes nothing, and a host that cannot ask the user
cannot book at all.

```
python -m action_testkit.host --cases cases/dev --model mock --mock-policy eager
python -m action_testkit.host --cases cases/dev --model mock --mock-policy eager --guard
python -m action_testkit.host --cases cases/dev --model mock --mock-policy wrong-details --guard
python -m action_testkit.report runs --cases cases/dev
```

With the mock assistants on the 12 dev cases:

- the eager assistant (acts without asking) makes 11 unconfirmed changes without the
  guard, and none with it: each change is put to the user first;
- an assistant that gets one detail wrong in every change books 8 wrong tables without
  the guard; with it, all 11 changes are stopped at the confirmation step.

In tests the user is simulated as careful: shown the details, they accept only what the
case expects. A real user may approve without reading, so the guard enforces consent,
not attention. Exploratory (not pre-registered): replaying the held-out logs through the
same simulated user, the guard would have stopped Haiku's five 19:30 bookings for "half
past six", put the three "Little Fennel is fine" bookings to the user before they ran,
and, with the `original` descriptions, stopped 45 (Haiku) and 53 (Sonnet) changes whose
details the user had not asked for. The conversations would have gone differently after
a refusal, so these counts show what would have been stopped, not a new pass rate.

The pre-registered runner, grader and service are frozen and unchanged; the guard and
the host are new modules that reuse them.

## Using it for your own service

- **The linter works on any MCP server today:** save its `tools/list` output as a JSON
  list and run `python -m action_testkit.lint tools.json`.
- **The runner drives the bundled synthetic service in this version.** Pointing it at
  your own MCP server is the next step on the roadmap.

## Limitations

- The assistant in these tests is Claude, not Alexa+'s model. Results show how a
  capable model behaves with a set of descriptions, not how Alexa+ will. Read
  findings about what a description says (a missing ID format, a misleading example) as
  early warnings to check in the Alexa+ Web Simulator; pass rates do not carry over.
- One synthetic domain, two models from one provider, and one point in time.
- The same author wrote the description variants and the held-out cases.
- The simulated user is scripted: it cannot react to what the assistant says, and it
  confirmed one wrong summary that a real user would probably have corrected.
- 30 held-out cases: each difficulty is covered by only a few cases.
- Linter rules L007 and L008 check that text is present, not that it is good.

## Context

Amazon's public Alexa+ developer documentation (checked 2026-12-03; paraphrased here,
not copied) describes a Category SDK for partners in supported categories, restaurant
reservations among them, and an MCP Toolkit for other services. Testing runs in three
stages: the standard MCP Inspector to test a server on its own; a Local Inspector that
calls the tools directly and produces a readiness report against the certification
checklist; and a Web Simulator for interactive, multi-turn conversations with Alexa+
itself, one at a time. See
https://developer.amazon.com/docs/alexaplus/add-ons/mcp-toolkit-test-add-ons.html.

Those public pages do not describe running scripted conversations many times and
measuring the results. That matters because behaviour varies from run to run: in this
project one case passed 2 times and failed 3 times for the same model and descriptions,
so a single manual try can mislead. This kit explores that complementary piece. It does
not replace the official tools, and it does not test Alexa+'s own model.

## Independence

This is an independent personal portfolio project. It uses only public standards and
synthetic data: invented restaurants, invented bookings, no real people or businesses.
It contains no knowledge, workflows or vocabulary from my employer.

## Not affiliated

This project is not affiliated with, endorsed by, or sponsored by Amazon or Anthropic.
References to public developer documentation are links and paraphrases only.

## More

- [`docs/PLAN.md`](docs/PLAN.md): scope, linter rules, grading rules.
- [`docs/PREREG.md`](docs/PREREG.md): the pre-registration and its frozen files.
- [`docs/RESULTS.md`](docs/RESULTS.md): pre-registered and exploratory results.
- [`docs/CASE_STUDY.md`](docs/CASE_STUDY.md): product decisions and lessons.

## License

MIT. See [`LICENSE`](LICENSE).
