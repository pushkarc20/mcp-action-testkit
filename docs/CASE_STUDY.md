# Case study: testing how an assistant uses your actions

A product manager's account of building mcp-action-testkit: the problem, the decisions,
the evidence and what I would do next. Results are in `docs/RESULTS.md`.

## The problem

When a partner connects a service to an AI assistant through MCP, they describe each
action with a name, a short description and a parameter schema; there is no list of
example user phrases. The model decides when to call their API and with what details,
guided mainly by how each action is described. The partner cannot easily tell whether the assistant
will pick the right action, ask when information is missing, confirm before a booking,
and recover from errors. These failures tend to surface late, in certification or in
production, where they are expensive.

**User:** a partner engineer exposing a service through MCP, an open standard for
connecting assistants to tools.

**Job to be done:** "Before I ship, show me how an assistant will behave with my action
descriptions, and what to fix."

## What I built

- A synthetic reservation service as a local MCP server, with fake data only.
- A schema linter with eight deterministic rules.
- A conversation test runner: YAML test cases, a Claude model as the assistant, and
  grading in code from the log of action calls, with no model as judge.
- A developer report that lists every action taken without confirmation first.

The positioning was deliberate. Platform tooling typically validates a server on its own:
are the schemas valid, do calls with good and bad inputs behave. This kit tests the
model in the loop: given these descriptions, what does an assistant actually do?

## Key decisions and trade-offs

| Decision | Why | Cost |
|---|---|---|
| Grade in code from the call log, no model as judge | Reproducible, cheap, explainable; a judge model adds its own errors | Cannot grade the wording of replies, only actions and pauses |
| Scripted user turns | Deterministic and cheap; every run is comparable | The user cannot react; one wrong summary was confirmed |
| Confirmation must be its own user turn | A clear, testable safety rule | Stricter than some products; one ambiguous case counted as a failure |
| A mock assistant (`ideal` and `eager`) | A first passing test with no API key; a built-in negative control | The mock proves the plumbing, not model behaviour |
| Five trials per case, results averaged per case | Model output varies, and sampling settings cannot be fixed | Five times the cost |
| Two models | A smaller and a larger model show whether conclusions hold across sizes | About 20 times the cost for the larger model |

## How I kept the evaluation honest

The lesson carried over from my earlier projects: commit the plan and the decision rules
before running any evaluation, commit raw results unedited, and let tests enforce it.

1. The plan, linter rules and grading rules were committed before any product code.
2. A dev run showed that one sentence ("confirm first") explained nearly every failure.
   Instead of quietly reframing, I recorded a dated amendment adding an ablation variant
   (`original` plus only that sentence) and a secondary metric, before any held-out case
   existed.
3. The held-out coverage matrix was committed before any held-out case was written.
4. The pre-registration froze 46 files by SHA-256: variants, grader, runner, analysis
   code and all 30 cases. A test checks those hashes at the pre-registration commit in
   git history, and checks the commit order.
5. The held-out run happened once. Raw logs were committed before the analysis ran.
   Every claim in the write-up is either copied from the pre-registered analysis (a test
   checks this) or labelled exploratory.

## What the evidence says

- **Pre-registered:** lint-clean descriptions raised task success from about 1% to 95%
  (Haiku 5.5) and from 0% to 100% (Sonnet 5.5).
- **The ablation changed the story.** The confirmation sentence alone gave +0.89 and
  +0.93; the rest of the cleanup added +0.04 and +0.07, which the data cannot confirm.
- **Safety gate:** Sonnet passed. Haiku booked without confirmation in 3 of 150 runs, all
  in one case where the user said "Little Fennel is fine" after the assistant proposed
  full details.
- **Exploratory:** format hints fixed booking references for both models; an example
  value in a "clean" description caused a consistent wrong booking time for Haiku.

## What I would tell a partner developer

1. Put a confirmation instruction in every consequential action's description.
2. Give exact identifier formats, and choose example values carefully.
3. Enforce confirmation outside the model too, because models judge consent differently.
   In v0.2.0 the guarded service does this with an MCP elicitation: the server asks the
   user to confirm the exact details before it books or cancels.
4. Lint, then test behaviour. A linter cannot see a regression caused by an example.

## What I would do next

- **Done in v0.2.0: any MCP server.** The step from demo to product: a partner points
  the kit at their own server with a small config file and writes cases for their own
  tools. The frozen grader stayed untouched; a copy of its rules takes the consequential
  tools as a parameter, and a test shows it matches the original on all 900 held-out
  logs.
- **Done in v0.2.0: confirmation enforced by the service.** I first planned a token the
  service would require, then saw its flaw: the model could request a token and use it
  in the same turn, so it would not prove the user agreed. Only the host asking the user
  directly can, which is what MCP elicitation is for. Tests show that nothing reaches the
  service unless the user accepted those exact details, whatever the assistant does.
- **An optional simulated user** for cases where reacting matters, kept separate from
  the scripted, reproducible suite.
- **More cases per difficulty**, so effects like format hints can be confirmed rather
  than suggested.
- **Metrics a platform team would track:** time to first passing test, share of partners
  passing the safety gate before certification, and issues found before certification
  versus after.

## What I learned

- **Run a cheap dev pass before freezing anything.** It showed the primary metric would
  mostly measure one sentence, and the ablation turned an obvious result into an
  informative one.
- **"Better" by a static checklist is not the same as better behaviour.** The regression
  from an example value is the clearest argument for behavioural testing.
- **Safety needs a rule, not a vibe.** A hard gate with zero tolerance, fixed in advance,
  turned "the model usually confirms" into a clear finding about the smaller model.
- **Mutation testing earned its keep.** Planting deliberate bugs found real gaps in my
  own tests several times, including in the statistics code.
