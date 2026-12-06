# Changelog

## 0.2.0 (2026-12-06)

Nothing that decided the pre-registered result changed: the 46 frozen files are
untouched (a test checks this against git history), and the held-out results stand as
published in 0.1.0.

- **Your own server.** `python -m action_testkit.target` lints a server's live
  `tools/list` and runs conversation cases against any MCP server over stdio, from a
  small YAML config. Includes an example server (an invented bike-repair workshop), its
  cases, and an example CI workflow to copy. `action_testkit.rules` applies the frozen
  grading rules to any set of consequential tools and matches the frozen grader exactly
  on all 900 held-out logs.
- **Confirmation enforced outside the model.** `action_testkit.service.guarded` asks
  the user, through an MCP elicitation form, before every booking or cancellation, and
  runs it only for an accepted form with exactly those details.
  `python -m action_testkit.host --guard` runs cases against it.
- **Inconsistent cases in the report.** The developer report lists cases that passed in
  some trials and failed in others; on the held-out logs it finds three, all for Haiku.
- **Docs.** The README names Amazon's public Alexa+ testing tools (MCP Inspector, Local
  Inspector, Web Simulator) and says plainly that the results use Claude, not Alexa+'s
  model, so they are early warnings rather than predictions.

## 0.1.0 (2026-12-03)

First release: the synthetic reservation service, the schema linter, the conversation
runner and grader, the developer report, and the pre-registered evaluation of 900
held-out conversations.
