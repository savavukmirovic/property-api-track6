# Track 6 evidence

What a reviewer of Track 6 can check without running anything. Every file here is
produced by a script or exported by a command. None is written by hand.

## What goes here

| File | Made by | Shows |
|---|---|---|
| `offline-<UTC time>.log` | `make offline-drill` | the host network off (`ip route`, a failed `curl`), the stack started without build or pull, every service's health, the init services' exit codes, the worker's heartbeat, and `make offline-check`. `offline-20261212T001902Z.log` was recorded with the version of the drill that took the whole host network off; it now disconnects only the uplinks |
| `fresh-clone-<UTC time>.log` | `make fresh-clone-test` | a clean clone built with `--pull --no-cache` and started on other ports: the demo building's profile answers 200, the corpus is loaded and the worker is ready. The build cache was warm, and the log says so |
| `ocr-synthetic-<UTC time>.log` | `make eval-ocr-synthetic` | the deed OCR path on a synthetic test document, not a deed: 10 pages OCR'd, a second run that reads nothing again, and the CER against the exact transcription |
| `eval-judge-<UTC time>.log` | `make eval-judge`, with a header line | the judge's codes against each reviewer decision (IDs and codes only), then agreement, precision and recall |
| `oom-cache-<UTC time>.log` | a script against a throwaway Ollama with the stack's image, environment and 16 GiB cap (evaluation.md, "The runner's prompt cache"), with a header line | each runner's anonymous memory and the cgroup's `oom_kill` after each long synthetic prompt, with `LLAMA_ARG_CACHE_RAM` unset, 2048 and 0, for gemma4 and the judge; and the seconds of calls that alternate two prompts, at 2048 and 0 |
| `gpu-host-cpu-<UTC time>.log` | the shared GPU host simulated on a CPU (evaluation.md), with a header line | the gateway's status codes without, with a wrong and with the token, the refusals of another CA, then preflight, `make agents-smoke` and `make offline-check` through the proxy; never the token |
| `eval-hierarchical-<UTC time>.log` | `make eval-hierarchical ARGS="--limit N"`, with a header line giving the call limit | for each case and approach (the Flow, the hierarchical crew): the outcome code, model calls and seconds, then accuracy and checks per approach; IDs and codes only |
| `eval-ocr-vision-<UTC time>.log` | `make eval-ocr-vision ARGS="--models ..."`, with a header line | each vision model's CER and seconds per page of the synthetic test document against RapidOCR's, then the document's CER per escalation threshold; numbers only, never a deed |
| `agents-report-judge-<UTC time>.log` | `make agents-report BBL=1008370012`, with a header line | a report on the demo building with the judge on: its progress, outcome and time |
| `up-check-offline-fresh-<UTC time>.log` | `make up-check OFFLINE=1` on the fresh clone's project, `property-api-fresh`, with a header line | the same checks with every network internal, on a stack with the extensions on, then the stack back on its normal networks |
| `up-check-online.log`, `up-check-offline.log` | `make up-check` and `make up-check OFFLINE=1`, piped through `tee` | every service healthy, every init service exited 0 |
| `report-1008370012.json` | `make export-report BBL=1008370012` | the demo building's approved report, as the public answer serves it |
| `review-stats.txt` | `make review-stats` | the decisions by criterion R1 to R4 |
| `e2e-curl.log` | the curl transcript in the `property-api-e2e` project: its own clone and `.env`, a test reviewer, the code corpus and the demo lot's stored reports copied without their reviews, no worker. The commit it names is from before the final restack, with the same tree | anonymous users and viewers get no draft and no Generate (403); a reviewer gets 202 and 201, then 409; a forged token is refused |
| `playwright-corrective-actions.log` | `pnpm --filter @property/web exec playwright test e2e/correctiveActions.spec.ts --reporter=list`, without the dev server's lines | the panel against mocked routes, on desktop and phone: a viewer sees no draft and no Generate, failed is not shown as empty, print shows only the approved report, sign-out leaves no draft, axe is clean |
| `screenshots/*.png` | Playwright on the `/dev/corrective-actions` reference page, and the real stack | every state of the panel: not generated, queued, running, failed, stale, awaiting review, approved, rejected, nothing to analyse, worker offline, setup incomplete; the print page |

A file not here yet is still pending; [handover.md](../handover.md) says which.

## What never goes here

- **Secrets.** `offline-drill` and `fresh-clone-test` write every secret value from
  `.env` as `***`. The logs saved with `tee` are not masked, so before a commit every
  file here is checked for any `.env` value, without printing one.
- **The reviewer's email.** The exported report carries the display name only; the API
  never stores the email.
- **Deeds.** No deed image, OCR text or transcription. The OCR evidence is numbers only:
  pages, ppi, hashes, CER ([evaluation.md](../evaluation.md)).
- **Model text from the trace.** `corrective_action_run_steps` is not exported. The
  drill and the evals print IDs, outcomes and counts.
