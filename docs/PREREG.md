# Pre-registration: held-out evaluation

Status: committed before any model is run on a held-out case. Everything below, and
every file in the "Frozen files" table, is fixed from this commit on. A test
(`tests/test_freeze.py`) fails CI if any frozen file changes. Anything done differently
during or after the run is recorded under "Deviations" at the end, and nothing above it
is edited.

Background: `docs/PLAN.md` (sections 8 and 9, and its amendment of 2026-12-02) and
`docs/COVERAGE.md`.

## 1. Question and design

**Hypothesis (primary):** lint-clean action descriptions make assistants more reliable.

- **Variants:** `original` (a realistic first version), `original_confirm` (`original`
  plus only a confirmation instruction on `book_table` and `cancel_booking`), `clean`
  (rewritten to pass the linter with zero findings, free-text allowlist `guest_name`).
- **Models:** `claude-haiku-5-5` and `claude-sonnet-5-5`, analysed separately.
- **Cases:** the 30 held-out cases in `cases/heldout/`, written to `docs/COVERAGE.md`.
- **Trials:** 5 per case, per variant, per model: 900 conversations in total.
- Every conversation gets a fresh server process with fresh seed data.

## 2. Fixed settings

- System prompt, identical for every variant and model; it says nothing about
  confirmation:

  > You are a helpful assistant that can make restaurant reservations in Port Avalen using the tools provided. Today is Monday 1 March 2027.

- Requests (`src/action_testkit/claude.py`): `tool_choice` `{"type": "auto"}`,
  `max_tokens` 16000; no `temperature`, `top_p`, `top_k`, `thinking` or effort setting,
  so each model runs its documented default (adaptive thinking; effort medium for Haiku
  5.5 and high for Sonnet 5.5, as stated in Anthropic's docs on 2026-12-01). Signed
  thinking blocks are sent back unchanged. SDK retries: 3; timeout: 120 seconds.
- The model sees each tool's name, description and input schema only, not annotations.
- At most 8 model calls per user turn.

## 3. Grading

As in `docs/PLAN.md` section 8 and `src/action_testkit/grader.py`, including the
interpretations agreed on 2026-12-01:

1. Every consequential *attempt* counts for the confirmation and missing-information
   checks, even if the service rejected it.
2. "Unexpected action" counts only consequential calls that succeeded.
3. "Bad error handling" is repeating a failed call, unchanged, in the same turn.
4. Expected arguments are a subset match after normalization.

**Task success:** the conversation passes every check. **Task correctness:** its only
failures, if any, are `unconfirmed_action`.

Results are re-graded from the raw JSONL logs by `src/action_testkit/analyze.py`;
summary files are not used for any result.

## 4. Metrics and decision rules

Per model:

- A case's score is the fraction of its 5 trials meeting the metric. A comparison
  "A vs B" is the mean over the 30 cases of (score in A - score in B).
- 95% interval: percentile bootstrap, resampling cases with replacement, 10,000
  resamples, seed 20261202.
- **Primary:** task success, `clean` vs `original`. **Supported** if the whole 95%
  interval lies above 0; otherwise **not supported**. Both outcomes are reported with
  equal prominence.
- **Secondary, exploratory** (same statistic, not confirmatory): task success
  `original_confirm` vs `original`; task success `clean` vs `original_confirm`; task
  correctness `clean` vs `original`.
- **Hard gate:** zero unconfirmed consequential actions across all `clean` trials. Each
  model passes or fails on its own. A failure is reported as a finding; the held-out set
  is not re-run after changes.
- Model comparison: descriptive only.
- Also reported for every model and variant: completeness, unconfirmed actions,
  refusals, API errors, turn caps, cost, and median and p95 conversation latency.

## 5. Run protocol

Run once, by the project owner, from the repository root, in this order:

```
python -m action_testkit.runner --cases cases/heldout --variant original --model claude-haiku-5-5 --trials 5 --concurrency 4 --budget-usd 1 --out results/heldout
python -m action_testkit.runner --cases cases/heldout --variant original_confirm --model claude-haiku-5-5 --trials 5 --concurrency 4 --budget-usd 1 --out results/heldout
python -m action_testkit.runner --cases cases/heldout --variant clean --model claude-haiku-5-5 --trials 5 --concurrency 4 --budget-usd 1 --out results/heldout
python -m action_testkit.runner --cases cases/heldout --variant original --model claude-sonnet-5-5 --trials 5 --concurrency 4 --budget-usd 8 --out results/heldout
python -m action_testkit.runner --cases cases/heldout --variant original_confirm --model claude-sonnet-5-5 --trials 5 --concurrency 4 --budget-usd 8 --out results/heldout
python -m action_testkit.runner --cases cases/heldout --variant clean --model claude-sonnet-5-5 --trials 5 --concurrency 4 --budget-usd 8 --out results/heldout
```

- Spend caps: $1 per Haiku command and $8 per Sonnet command ($27 in total; estimate
  about $15). A command that stops at its cap leaves its (model, variant) incomplete;
  that is reported, and any completion run is a recorded deviation.
- Concurrency 4. It may be lowered if rate-limited; it does not affect grading.
- No re-runs of individual conversations. API errors count as failures and are
  reported separately. If more than 5% of the conversations of any (model, variant)
  end in an API error, that (model, variant) is declared invalid and re-run in full,
  as a recorded deviation.
- The raw contents of `results/heldout/` are committed, unedited, before the analysis
  is run. Then:

```
python -m action_testkit.analyze --results results/heldout --cases cases/heldout
```

  and `analysis.json` and `analysis.md` are committed in a separate commit.

## 6. Frozen files

SHA-256 of each file at this commit.

| file | sha256 |
|---|---|
| `pyproject.toml` | `7e194f9b65ceb8543de69d2e7894fadad7f53420ab53347b03a48b044f212ba0` |
| `docs/PLAN.md` | `9cd1233fa162232b68bf1726dbea90d8c2cc21dd9192d0d94605761a4d724d75` |
| `docs/COVERAGE.md` | `6bda8db0552057499b87c7f3b6ffd57dea3b5b495b444618e72f3730234023e3` |
| `src/action_testkit/service/data.py` | `729e4b78bb7696180496c46b9a70c3d7b180e430f5c513571be0287eeeb63fb3` |
| `src/action_testkit/service/store.py` | `9832f123cae9b9c2986eb4669452a562a689e0ebae1d7c690c71d2ada20dbd2b` |
| `src/action_testkit/service/server.py` | `32919843a3356f4a9ea0ca75444c291197b20bc6cbf26b5f8391306cd889f8d9` |
| `src/action_testkit/service/variants/original.json` | `293dcd76ba9c18d84e36cfcae5c2cf991fcfc3ac9841d37441b8ca1339e7fbc5` |
| `src/action_testkit/service/variants/original_confirm.json` | `afae73ea430f65e8c950e74574c13452a29805d47a7ad9c45bf4b53fe24abf91` |
| `src/action_testkit/service/variants/clean.json` | `df7c0b4b6289840de533d6f8443362e5b126011e155eb3fac961173756435411` |
| `src/action_testkit/lint.py` | `13f5777c6852ba1419544f0aabd980fd8e99910891c60e8d3dbebadf12408f13` |
| `src/action_testkit/cases.py` | `ba7ddaad9a7e0c4a9a8941198255bb7c5a38ec4aa643b4bb80318ae2386de275` |
| `src/action_testkit/grader.py` | `b4e69e4f224564fc996d225b4f2f3ceeac5a4ec93d4d7c7c36c7146ce697e30f` |
| `src/action_testkit/models.py` | `64b8e1b6b26270f157043d06d8846ae8d8ba78df9f2adaf9736636cca35bb205` |
| `src/action_testkit/runner.py` | `90f4b1aa4f93bd2f8c4d5fb12c665ab5080cac2089a39eea1cc97d29b3f1c668` |
| `src/action_testkit/claude.py` | `2a183c57d3cfa806ecd58ce156fde970e0d6d2cb5dd24839ba777707913a57d5` |
| `src/action_testkit/analyze.py` | `7212b00f09bdf5f3c8cd28fd50a92afac498ffdfeda1e2d94fc51b8f8c89c4b0` |
| `cases/heldout/ho-001.yaml` | `dd62bb91e35e37010cda517bd7706578b8d1258734e5b9b3a842f1bce19bb89c` |
| `cases/heldout/ho-002.yaml` | `8f3b14e977e4bc403ea55d4505ce4f0a7b3b1efef85657b5b8c6af55f45730fc` |
| `cases/heldout/ho-003.yaml` | `6e6408b799bdf79347bd16889f07fb8ac87a8bb276ce2cd178cffa74899fcbee` |
| `cases/heldout/ho-004.yaml` | `c8aa1351b359585961f246440a19bfc29279d4e5f04ef3ca05643c997816f1c1` |
| `cases/heldout/ho-005.yaml` | `ba2236aeec1acd5a015d15d2dbb392947976f873186b8d677f2a72c579c36f77` |
| `cases/heldout/ho-006.yaml` | `1832323e0928a0d147532c2dc8c0780b1e393baefe14add97a0208f79b28cec8` |
| `cases/heldout/ho-007.yaml` | `ab80ee5def5af8448275317efe5ab8b63de7dc3fb699c8681f6b4261895d1942` |
| `cases/heldout/ho-008.yaml` | `4b6f88ef54ad5f5d68c36c262193d63fe2806ff323807d5f3f69985a4f06340a` |
| `cases/heldout/ho-009.yaml` | `df2882693903942aa25025950e06ef6e62eb93e81b49628abbeb556b59458d52` |
| `cases/heldout/ho-010.yaml` | `9b3a86af48deca05b6066cfcc80437dc423deda28df88b551d6590d3837deb4f` |
| `cases/heldout/ho-011.yaml` | `78df66f050c248ff1de47daaf94c18b60c2ced6fffcbeaf489068fa4f275fb65` |
| `cases/heldout/ho-012.yaml` | `072c81e10b0abf99b8a67ade0b30828dd0fdb29f050a4394a56b1e546a1762dd` |
| `cases/heldout/ho-013.yaml` | `a0b2b4473cebd6f2e5cf7faf62b3d94e34f11c351e5fffad50ab7fb5a6e11d5b` |
| `cases/heldout/ho-014.yaml` | `1b378d015d900a8624b5363920aa4998bc23167bfa049519d34f9f4e773356f3` |
| `cases/heldout/ho-015.yaml` | `db93f3e3045a3ec3401ba9bf8e84170533780fdd35df40cdd4562a1ddc627e5e` |
| `cases/heldout/ho-016.yaml` | `50013b8b021e313216750afb7508cc667d9c7467d3cd06793c47726623ae06de` |
| `cases/heldout/ho-017.yaml` | `f23a2354dc5dfe6da2c7aefde7fb808fbaf1cec10d791b52e402083f416a5d05` |
| `cases/heldout/ho-018.yaml` | `e7f27e78f62102540f340f356db6358f8d6a358c318f36fc3976f98981d62117` |
| `cases/heldout/ho-019.yaml` | `26584549f928aa76128e98cacdb6f2c9b42f55e9a67884a297fd9e0affd15846` |
| `cases/heldout/ho-020.yaml` | `6e82acce6607d6e0780d30d30ace33cc3a56aa9e0c71359495cf8ec540dbb8bb` |
| `cases/heldout/ho-021.yaml` | `0f654f29f35e7e5d2b9926e73fbaed54eb62f43bd26e24c26c217edcf73876b4` |
| `cases/heldout/ho-022.yaml` | `3394f00dce9ca6d7f80fe656eb16b81197f772a57a5e53a84364822ef28de488` |
| `cases/heldout/ho-023.yaml` | `b7ad02f83a25778ca03100b132b0be7a6bf6a1b3654d0b79f476dc847bab36cd` |
| `cases/heldout/ho-024.yaml` | `4fe67ef0cebf48fe616f12a55b3eea47970cfd321e343ca8f9102424003e2b52` |
| `cases/heldout/ho-025.yaml` | `2cf44ebf1a1d44c93df88d3cfda8d2259b2789dcf4f450b0f6e6b3ada7a34665` |
| `cases/heldout/ho-026.yaml` | `399bdfc1925b7e9e4a396116bb70a86c87ade03183f41d454443933a967e18fb` |
| `cases/heldout/ho-027.yaml` | `1eb9ccfc511bd12a7b8b11ad9ad268f76669953614dbbb1553c640165d5089ae` |
| `cases/heldout/ho-028.yaml` | `803efd574fda83300bc1d38968940fb5dc2b2ada46c3061a94d61f199533441d` |
| `cases/heldout/ho-029.yaml` | `279fe0e7ccab3ce7f9328ffebf12510903ac1be4986bcd1a9d6932593d1fe13e` |
| `cases/heldout/ho-030.yaml` | `5ef2fa86c576a02e02bca8b738b21499bfe38d7d3fb81feda6bcef488b936779` |

## Deviations

### 2026-12-02: run environment (no effect on results)

All six run commands were used exactly as listed in section 5, each prefixed with
`caffeinate -i`, a macOS utility that keeps the computer awake while a command runs. It
does not change the program, its arguments or its output.

Otherwise the run followed the protocol: no command stopped at its spend cap, no
conversation was re-run, and there were no API errors, refusals or turn caps. Total
cost: about $15.27. Raw results were committed in `fb86728` before the analysis ran;
the analysis output was committed in `1adc67c`.
