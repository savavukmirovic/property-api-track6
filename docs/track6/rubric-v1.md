# Corrective-action rubric, v1

The deck says to write the criteria before writing an agent. These are the
criteria. A reviewer accepts a finding only when all four hold, and a
rejection names every criterion that fails. The prompts quote the same
criteria, and the rubric version recorded on each report ties the two
together.

| Id | Criterion | Reject when |
|---|---|---|
| R1 | The cited section applies to the violation. | The section governs a different condition, party or kind of building. |
| R2 | The evidence is a verbatim quote from the cited section that supports R1. | The quote does not say what the finding relies on, or it comes from somewhere else. |
| R3 | The corrective action is concrete and within what the section requires. | It is vague ("address the issue"), or it asks for more than the section requires. |
| R4 | Nothing in the finding goes beyond the cited section and the violation record. | It adds deadlines, penalties, other sections or facts that neither source contains. |

## What the reviewer sees

For each finding:

- the violation as recorded: source, id, status, class, issue date and
  description;
- the cited section's key, title, page, text and source URL;
- the evidence and the corrective action;
- how the match was made: "section stated on the violation" or "matched by
  the model from retrieved candidates".

The section text is shown so the reviewer can check R1 to R4 without leaving
the page, and without a network.

When the judge is on (`AGENTS_JUDGE_MODEL`, on by default), each finding also
shows a second opinion: a second, larger local model's view of which criteria
the finding may fail, by code only ("may fail R3, R4", "no concerns", or why
there is none). It is advice for the reviewer. It changes nothing in the
finding, it is not a review, and the public answer and the print page never
show it. Its prompt asks the same four questions as the table above, and has
its own version (`judge-v1+<12 hex digits>`), so a new judge prompt does not
make an approved report stale. `make eval-judge` measures how often its advice
matches the reviewers' decisions ([evaluation.md](evaluation.md)).

## Recording a review

- One review per report, submitted at once.
- Each finding is accepted, or rejected with one or more of R1 to R4 and an
  optional comment.
- Approving a report publishes its accepted findings. Rejecting it publishes
  nothing. A report with no accepted finding can only be rejected.
- Reviewers never edit generated text. If a finding needs different words, the
  reviewer rejects it and generates a new draft.
- Reviews are append-only. A second review of the same report is refused.
- Until a newer draft is approved, viewers keep seeing the last approved
  report.
- Reject reasons are stored. Version 1 does not feed them back to the model.

## Version

`rubric_version` is `rubric-v1+<12 hex digits>`: this document's version, plus
the first 12 hex digits of the sha256 of the prompt constants. The prompt
constants carry the criteria table above word for word, both columns, and a
test fails when the two differ. So a change to a criterion or to a prompt
changes the version by itself. Any other change to this document, such as how
a review is recorded, needs a new document version (v2), set by hand. Each
stored report keeps the version it was generated under.

## How we learn whether the rubric is any good

The deck says the approval record "is what tells you whether the rubric is any
good". `make review-stats` reports three things:

- the first-pass approval rate;
- rejections per criterion;
- approvals after regeneration, kept separate from first-pass approvals.

Two patterns call for a revision, and that revision is v2:

- a criterion that never fires;
- a criterion that fires on most findings.
