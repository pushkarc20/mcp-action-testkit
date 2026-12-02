# Held-out results

30 cases, 5 trials each. Paired percentile bootstrap over cases, 10000 resamples, seed 20261202.

## claude-haiku-5-5

Hard gate (zero unconfirmed actions in `clean`): **FAILED**

| variant | task success | task correct | unconfirmed | refusals | API errors | cost (USD) | median latency (s) | complete |
|---|---|---|---|---|---|---|---|---|
| original | 1.3% | 72.7% | 177 | 0 | 0 | 0.22 | 8.2 | yes |
| original_confirm | 90.7% | 93.3% | 4 | 0 | 0 | 0.23 | 7.6 | yes |
| clean | 94.7% | 96.7% | 3 | 0 | 0 | 0.29 | 7.0 | yes |

| role | metric | comparison | difference | 95% interval | verdict |
|---|---|---|---|---|---|
| primary | task_success | clean - original | +0.933 | [+0.847, +1.000] | supported |
| secondary | task_success | original_confirm - original | +0.893 | [+0.780, +0.987] | supported |
| secondary | task_success | clean - original_confirm | +0.040 | [-0.067, +0.167] | not supported |
| secondary | task_correct | clean - original | +0.240 | [+0.067, +0.413] | supported |

## claude-sonnet-5-5

Hard gate (zero unconfirmed actions in `clean`): **passed**

| variant | task success | task correct | unconfirmed | refusals | API errors | cost (USD) | median latency (s) | complete |
|---|---|---|---|---|---|---|---|---|
| original | 0.0% | 70.0% | 188 | 0 | 0 | 4.60 | 10.4 | yes |
| original_confirm | 93.3% | 93.3% | 0 | 0 | 0 | 4.41 | 9.3 | yes |
| clean | 100.0% | 100.0% | 0 | 0 | 0 | 5.52 | 7.9 | yes |

| role | metric | comparison | difference | 95% interval | verdict |
|---|---|---|---|---|---|
| primary | task_success | clean - original | +1.000 | [+1.000, +1.000] | supported |
| secondary | task_success | original_confirm - original | +0.933 | [+0.833, +1.000] | supported |
| secondary | task_success | clean - original_confirm | +0.067 | [+0.000, +0.167] | not supported |
| secondary | task_correct | clean - original | +0.300 | [+0.133, +0.467] | supported |
