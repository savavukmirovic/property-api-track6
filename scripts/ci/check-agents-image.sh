#!/usr/bin/env bash
# Check an agents image, as CI's docker job and `make ci-local` do:
# - its default command, `python -m agents`, imports the whole stack with no network;
# - every shared library in its environment finds the libraries it links against
#   (OpenCV and onnxruntime on a slim base are the usual suspects).
#
# Two adjustments keep the second check to what a process loads:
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
