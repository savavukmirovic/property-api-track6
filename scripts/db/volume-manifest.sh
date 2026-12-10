#!/bin/sh
# Print a manifest of a directory tree: type, mode and owner of every entry, then the
# sha256 of every regular file. Two trees with the same manifest hold the same bytes.
# Runs inside a container (scripts/db/migrate-volume.sh mounts it); POSIX sh only.
set -eu
cd "$1"
find . -printf '%y %m %U %G %p\n' | LC_ALL=C sort
find . -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum
