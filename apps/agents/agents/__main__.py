"""``python -m agents``: check that this environment can run the agents, offline.

It imports what the agents need, CrewAI, Docling with RapidOCR on onnxruntime, OpenCV,
psycopg and pgvector, with the local-only guard in place, and prints their versions. It
is the image's default command; ``make ci-local`` runs it with no network.
"""

import importlib
from importlib.metadata import version

from agents import local_only

MODULES = (
    "crewai",
    "cv2",
    "docling.document_converter",
    "onnxruntime",
    "pgvector.sqlalchemy",
    "psycopg",
    "rapidocr",
    "sqlalchemy",
    "torch",
)
DISTRIBUTIONS = (
    "crewai",
    "docling",
    "onnxruntime",
    "opencv-python-headless",
    "pgvector",
    "psycopg",
    "rapidocr",
    "sqlalchemy",
    "torch",
)


def main() -> int:
    if not local_only.installed():
        print("agents: the local-only guard is not installed")
        return 1
    for module in MODULES:
        importlib.import_module(module)
    print(f"agents: local-only guard installed; imported {', '.join(MODULES)}")
    for name in DISTRIBUTIONS:
        print(f"  {name} {version(name)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
