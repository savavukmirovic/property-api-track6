# Track 6 evidence

What a reviewer of Track 6 can check without running anything. Every file here is
produced by a script or exported by a command. None is written by hand.

## What goes here

| File | Made by | Shows |
|---|---|---|
| `offline-<UTC time>.log` | `make offline-drill` | the host network off (`ip route`, a failed `curl`), the stack started without build or pull, every service's health, the init services' exit codes, the worker's heartbeat, and `make offline-check` |
| `fresh-clone-<UTC time>.log` | `make fresh-clone-test` | a clean clone built with `--pull --no-cache` and started on other ports: the demo building's profile answers 200, the corpus is loaded and the worker is ready. The build cache was warm, and the log says so |
| `up-check-online.log`, `up-check-offline.log` | `make up-check` and `make up-check OFFLINE=1`, piped through `tee` | every service healthy, every init service exited 0 |
| `cable-pull.log` | the commands of [demo-script.md](../demo-script.md), step 6, piped through `tee` | the final offline proof: a draft generated, reviewed and approved with the cable out |
| `report-1008370012.json` | `make export-report BBL=1008370012` | the demo building's approved report, as the public answer serves it |
| `review-stats.txt` | `make review-stats` | the decisions by criterion R1 to R4 |
| `e2e-curl.log` | the curl transcript in the `property-api-e2e` project | anonymous users and viewers get no draft and no Generate (403); a reviewer gets 202 and 201, then 409; a forged token is refused |
| `screenshots/*.png` | Playwright on the `/dev/corrective-actions` reference page, and the real stack | every state of the panel: not generated, queued, running, failed, stale, awaiting review, approved, rejected, nothing to analyse, worker offline, setup incomplete; the print page |

Until the verification phase has run, this folder holds this README only.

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
