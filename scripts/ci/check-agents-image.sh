#!/usr/bin/env bash
# Check an agents image, as CI's docker job and `make ci-local` do:
# - its default command, `python -m agents`, imports the whole stack with no network;
# - the corpus entry points start with no network: corpus-load reads manifest.json and
#   imports Docling under the guard; agents-setup imports its module, and the Hub client
#   it loads only when it downloads;
# - so do the worker's and the reports' (agents.worker, agents.report, agents.drill,
#   evals.reports): `--help` imports each under the guard, the worker's with the flow,
#   the crews and CrewAI;
# - every shared library in its environment finds the libraries it links against
#   (OpenCV and onnxruntime on a slim base are the usual suspects).
#
# Two adjustments keep the library check (the last one) to what a process loads:
# - torchvision's extensions find libtorch and libc10 only once torch is imported, which
#   always comes first, so torch's library folder is on the search path here;
# - torch ships a libgfortran that nothing links (scipy and OpenCV bring their own),
#   and it needs libquadmath, which the base lacks. That one file is skipped. If a
#   library ever links it, ldd reports the missing libquadmath for that library.
#
# usage: scripts/ci/check-agents-image.sh IMAGE
set -euo pipefail
image=${1:?usage: scripts/ci/check-agents-image.sh IMAGE}

# A library may swallow the guard's refusal, so its marker line counts as a failure too.
selfcheck=$(docker run --rm --network none "$image" 2>&1)
printf '%s\n' "$selfcheck"
if grep -q 'LOCAL-ONLY BLOCKED' <<<"$selfcheck"; then
  echo "agents image: the self-check reached for the network" >&2
  exit 1
fi

for module in pipelines.corpus.load_code pipelines.corpus.download agents.retrieval \
  evals.retrieval pipelines.corpus.ocr_deeds evals.ocr agents.worker agents.report \
  agents.drill evals.reports; do
  if ! docker run --rm --network none "$image" python -m "$module" --help >/dev/null; then
    echo "agents image: python -m $module does not start" >&2
    exit 1
  fi
done
if ! docker run --rm --network none "$image" python -c \
  'from huggingface_hub import snapshot_download' >/dev/null; then
  echo "agents image: agents-setup's Hub client does not import" >&2
  exit 1
fi
# Deed OCR reads RapidOCR's models from its wheel, offline.
if ! docker run --rm --network none "$image" python -c '
import pipelines.corpus.ocr_deeds as deeds
missing = [str(path) for path in deeds.rapidocr_models().values() if not path.is_file()]
raise SystemExit(", ".join(missing) or None)' >/dev/null; then
  echo "agents image: the RapidOCR models are not where deeds-ocr reads them" >&2
  exit 1
fi
echo "agents image: the corpus and report entry points start"

missing=$(docker run --rm --network none --entrypoint sh "$image" -c '
  torch_lib=$(echo /app/.venv/lib/python3*/site-packages/torch/lib)
  export LD_LIBRARY_PATH=$torch_lib
  find /app/.venv -type f -name "*.so*" ! -path "$torch_lib/libgfortran.so.5" |
    while IFS= read -r lib; do
      ldd "$lib" 2>/dev/null | sed -n "s|^[[:space:]]*\(.* => not found\)|$lib: \1|p"
    done')
if [ -n "$missing" ]; then
  echo "agents image: shared libraries that do not resolve:" >&2
  echo "$missing" >&2
  exit 1
fi
echo "agents image: every shared library in /app/.venv resolves"
