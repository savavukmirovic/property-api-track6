#!/usr/bin/env bash
# make eval-ocr-synthetic: the deed OCR path end to end on a synthetic test document, in
# a throwaway database on the running stack's db. Not a deed: evals/synthetic_ocr.py
# writes a deed-like document of invented text, its exact transcription and its OCR
# manifest. Then, as for real deeds:
#   1. pipelines.corpus.ocr_deeds OCRs it (Docling, full-page RapidOCR) into the tables;
#   2. the same command again, which must OCR nothing (pages_ocr=0);
#   3. evals.ocr scores the OCR text against the transcription (CER).
# The dev database, data/deeds, data/golden/ocr and the committed manifest are never
# touched. The transcript goes to docs/track6/evidence/ocr-synthetic-<UTC time>.log; it
# holds counts and scores, no page text.
set -euo pipefail
cd "$(dirname "$0")/.."

db=track6_synthetic_ocr
stamp=$(date -u +%Y%m%dT%H%M%SZ)
log=docs/track6/evidence/ocr-synthetic-$stamp.log
out=$(mktemp -d "${TMPDIR:-/tmp}/ocr-synthetic.XXXXXX")
chmod 755 "$out"

psql_db() { docker compose exec -T db sh -c "psql -q -v ON_ERROR_STOP=1 -U \"\$POSTGRES_USER\" -d postgres -c \"$1\""; }
cleanup() {
  psql_db "DROP DATABASE IF EXISTS $db" >/dev/null 2>&1 || true
  rm -rf "$out"
}
trap cleanup EXIT

run_corpus() {
  docker compose run --rm --no-deps -T \
    -e POSTGRES_DB="$db" \
    -e DEEDS_DIR=/var/lib/agents/synthetic-deeds \
    -e GOLDEN_OCR_DIR=/var/lib/agents/synthetic-golden \
    -v "$out/deeds:/var/lib/agents/synthetic-deeds:ro" \
    -v "$out/golden-ocr:/var/lib/agents/synthetic-golden:ro" \
    -v "$out/ocr-manifest.json:/app/evals/golden/ocr-manifest.json:ro" \
    corpus-load "$@" 2>&1 | grep -v -E '^\s*(Container|Network|Volume) |Loading weights:'
}

{
  echo "== synthetic OCR test, $stamp"
  echo "A synthetic, deed-like document of invented text (apps/agents/evals/synthetic_ocr.py),"
  echo "typed and damaged like a scan, with its exact transcription. NOT a real deed: this"
  echo "shows the OCR path works end to end; it does not measure OCR on ACRIS deeds."
  echo "host: $(uname -sm), $(nproc) CPUs; throwaway database $db on the stack's db"
  echo
  echo "== the document"
  (cd apps/agents && uv run --locked python -m evals.synthetic_ocr "$out")
  chmod -R a+rX "$out"
  echo
  echo "== throwaway database"
  psql_db "DROP DATABASE IF EXISTS $db"
  psql_db "CREATE DATABASE $db"
  migrated=$(docker compose run --rm --no-deps -T -e POSTGRES_DB="$db" migrate 2>&1)
  grep -E 'Running upgrade' <<<"$migrated" | tail -1
  echo
  echo "== OCR, first run"
  start=$(date +%s)
  run_corpus python -m pipelines.corpus.ocr_deeds --no-dry-run --strict
  echo "took $(( $(date +%s) - start )) s"
  echo
  echo "== OCR, second run: nothing is read again"
  run_corpus python -m pipelines.corpus.ocr_deeds --no-dry-run --strict
  echo
  echo "== CER against the transcription"
  run_corpus python -m evals.ocr
} 2>&1 | tee "$log"
echo "ocr-synthetic: transcript in $log"
