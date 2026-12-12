# Track 6 demo script

A walk-through of Track 6 on the demo building, 55 W 35 St (BBL 1008370012), from a
running stack to an approved report, then again with the network cable pulled. It takes
about 30 minutes of attention, plus 15 to 30 minutes of waiting while the worker
generates the draft on a CPU.

## Before you start

- The stack is up and every service is healthy: `make up-check` exits 0.
- The reviewer account exists (`make reviewer`, in your own terminal, see
  [review.md](review.md)), and the BFF was restarted after it.
- For the offline part: within the last 24 hours you opened the demo building online,
  as the reviewer, and added it to your watchlist. Violations are cached for one day.
  Past that the API calls Socrata, which it cannot reach offline.

## 1. What a viewer sees

1. Open http://localhost:3000/properties/1008370012 and sign in as
   `demo@example.com` / `demo`.
2. The property profile is V1's. The corrective-actions panel shows either the last
   approved report or one neutral sentence saying that nothing is approved yet.
3. There is no Generate button and no draft. A viewer gets the public answer only.
4. Sign out.

## 2. Generate a draft

1. Sign in as the reviewer and open the same page.
2. The panel shows the worker's state. **Generate draft** is enabled when:
   - the worker is online and its setup is complete;
   - no run is active for this lot;
   - no draft is waiting for review.

   Otherwise the panel says which of these holds.
3. Click **Generate draft**. The run is queued, and the panel counts the violations
   done ("n of m") and refreshes every 5 seconds.
4. Meanwhile, in a terminal, `docker compose logs -f agents` shows the worker's state.
   The run's steps go to `corrective_action_run_steps`, which no route serves.

## 3. Review it

For each finding the reviewer sees:

- the violation: source, ID, class, date and description;
- the cited section, its title, page and source, and the section text;
- the evidence and the corrective action, as plain text;
- how the section was found: declared by the violation, or chosen by the model from
  the search.

Check each finding against the rubric ([rubric-v1.md](rubric-v1.md)). Accept it, or
reject it with one or more of R1 to R4 and an optional comment. Model text cannot be
edited.

Below the findings, "Not analysed" lists the violations left out, each with a reason:

- law not in the corpus (the 1968 Building Code, the MDL);
- a section the code has repealed;
- no match among the candidates;
- the cap of 8, the time budget, or the guardrails.

Choose **Approve: publish the accepted findings** or **Reject: publish nothing**, then
**Save the review**. A second review of the same report is refused.

## 4. What is published

1. Sign out, then sign in as the viewer. The panel shows the approved findings only,
   with the AI disclosure (model, rubric version, corpus version and code edition) and
   the coverage counts. The reviewer is named by the display name only. Their email,
   their comments, the rejected findings and the reject reasons are not shown.
2. Open http://localhost:3000/properties/1008370012/report, the print page. It prints
   the approved report only. Opened by the reviewer while a newer draft waits, it says
   that the draft is not included.
3. In a terminal: `make export-report BBL=1008370012` prints the same answer as JSON.
   `make review-stats` counts the decisions by criterion.

## 5. Show that a made-up citation never reaches a report

    make fabrication-drill
    make eval-reports

The drill runs a scripted model that makes things up against the real corpus. Each
variant ends as expected, and the made-up section appears only in the trace.
`eval-reports` checks every stored report against its own citations and finds no
problem.

## 6. Pull the cable

1. Disconnect the network: cable out, Wi-Fi off.
2. `curl -sS --max-time 5 https://example.com` fails.
3. `docker compose down`, then `docker compose up -d`, or `make up-offline`, which
   neither builds nor pulls images. Every service comes up, and every init service
   exits 0 without the network.
4. Open the demo building from the watchlist, or at `/properties/1008370012`. Search
   needs NYC Geosearch, so it does not work offline.
5. Repeat steps 2 to 4 above: generate, review, approve, print.
6. `make offline-check` finds no refused connection and no refused prompt, and its
   negative control fails as it should.
7. Reconnect the network.

Record the commands and their results in `docs/track6/evidence/` as described in
[evidence/README.md](evidence/README.md).
