"""The corpus manifest: what the corpus is, pinned.

manifest.json, beside this file, holds
- ``corpus_version``: ``make corpus-repin`` raises it whenever a document changes. A
  report records the version its citations came from;
- ``documents``: each code PDF, with
  - ``id``: its file name in the corpus volume (``<id>.pdf``);
  - ``title``: the code it holds, as a citation names it;
  - ``url``: where the city publishes it (https);
  - ``sha256`` and ``pages``: of the file the URL served when it was pinned;
  - ``as_of``: the PDF's own modification date: which version of the code it is;
  - ``key_prefix``: what the keys of its sections start with ("AC 27-2"), so that a
    heading for another code's key is never taken for one of its sections;
  - ``running_heads``: the lines its pages repeat, which are not part of any section;
- ``artifacts``: the Docling layout and table models and the embedding model's
  tokenizer, each a Hugging Face repository at a pinned commit, with the sha256 of
  every file the corpus needs. Docling finds each in ``<artifacts>/<org>--<repo>``.

``SetupStatus`` is what ``agents-setup`` leaves in the corpus volume (``setup.json``):
whether each document and artifact is ready, and why not. ``corpus_volume()`` and
``artifacts_volume()`` are where the PDFs and the artifacts are: the compose volumes,
unless ``CORPUS_DIR`` or ``DOCLING_ARTIFACTS_PATH`` names another folder.

This module must not import the agents package: download.py and repin.py use it, and
they reach the internet, which the guard in that package refuses.
"""

import hashlib
import json
import os
import re
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import Annotated, Final, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

MANIFEST_FILE: Final = Path(__file__).with_name("manifest.json")
SETUP_FILE: Final = "setup.json"
# Where the compose services mount the two corpus volumes (compose.yaml: x-corpus-paths).
CORPUS_DIR: Final = Path("/var/lib/agents/corpus")
ARTIFACTS_DIR: Final = Path("/var/lib/agents/docling")

Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
# The same rule as corpus_documents_url_check (migration 0012).
HttpsUrl = Annotated[str, StringConstraints(pattern=r"^https://[^/?#\s]+([/?#]\S*)?$")]


class _Pinned(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Document(_Pinned):
    id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]*$")]
    title: Annotated[str, StringConstraints(min_length=1)]
    url: HttpsUrl
    sha256: Sha256
    pages: int = Field(ge=1)
    as_of: date
    # The corpus codes: the Housing Maintenance Code, and Title 28 chapters 1 to 3.
    key_prefix: Annotated[str, StringConstraints(pattern=r"^AC (?:27-2|28-[1-3])$")]
    running_heads: tuple[Annotated[str, StringConstraints(min_length=1)], ...] = ()

    @property
    def file_name(self) -> str:
        return f"{self.id}.pdf"

    @property
    def edition(self) -> str:
        """What a citation shows as the source: the code, and which version of it."""
        return f"{self.title}, PDF of {self.as_of.isoformat()}"


class Artifact(_Pinned):
    repo: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")]
    revision: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
    files: dict[str, Sha256] = Field(min_length=1)

    @field_validator("files")
    @classmethod
    def _relative_paths(cls, files: dict[str, str]) -> dict[str, str]:
        for name in files:
            path = PurePosixPath(name)
            if (
                path.is_absolute()
                or ".." in path.parts
                or "\\" in name
                or not name.strip()
                or any(part in ("", ".") for part in name.split("/"))
            ):
                raise ValueError(f"{name!r} is not a path inside the repository")
            # The Hub reads each name as a pattern, where these match other files.
            if any(sign in name for sign in "*?[]"):
                raise ValueError(f"{name!r} is a pattern, not a file of the repository")
        return files

    @property
    def folder(self) -> str:
        """The folder Docling looks in: ``docling-project--docling-layout-heron``."""
        return self.repo.replace("/", "--")

    def missing_files(self, artifacts_dir: Path) -> list[str]:
        """The pinned files that are not in ``artifacts_dir``, or not as pinned."""
        folder = artifacts_dir / self.folder
        return [name for name, sha in self.files.items() if not is_pinned(folder / name, sha)]


class Artifacts(_Pinned):
    layout: Artifact
    tableformer: Artifact
    tokenizer: Artifact

    def items(self) -> list[tuple[str, Artifact]]:
        return [
            ("layout", self.layout),
            ("tableformer", self.tableformer),
            ("tokenizer", self.tokenizer),
        ]


class Manifest(_Pinned):
    corpus_version: int = Field(ge=1)
    documents: tuple[Document, ...] = Field(min_length=1)
    artifacts: Artifacts

    @model_validator(mode="after")
    def _distinct(self) -> Self:
        # One document per code: the walker gives each the keys of its own prefix, and
        # no allowed prefix starts another.
        for field in ("id", "url", "sha256", "key_prefix"):
            values = [getattr(document, field) for document in self.documents]
            if len(set(values)) != len(values):
                raise ValueError(f"two documents share a {field}")
        return self

    def document(self, document_id: str) -> Document:
        for document in self.documents:
            if document.id == document_id:
                return document
        raise KeyError(document_id)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def is_pinned(path: Path, sha256: str) -> bool:
    """Whether ``path`` is a file with exactly the pinned content."""
    return path.is_file() and sha256_file(path) == sha256


def corpus_volume() -> Path:
    """The folder of the code PDFs and setup.json: ``CORPUS_DIR``, or the volume's."""
    return Path(os.environ.get("CORPUS_DIR") or CORPUS_DIR)


def artifacts_volume() -> Path:
    """The folder of the Docling artifacts: ``DOCLING_ARTIFACTS_PATH``, or the volume's."""
    return Path(os.environ.get("DOCLING_ARTIFACTS_PATH") or ARTIFACTS_DIR)


def load_manifest(path: Path = MANIFEST_FILE) -> Manifest:
    return Manifest.model_validate_json(path.read_bytes())


def dump_manifest(manifest: Manifest) -> str:
    """manifest.json as repin.py writes it, and as it is committed."""
    return json.dumps(manifest.model_dump(mode="json"), indent=2) + "\n"


class Readiness(_Pinned):
    ready: bool
    detail: str


class SetupStatus(_Pinned):
    """``setup.json``: what agents-setup found or fetched, and what is missing."""

    corpus_version: int
    complete: bool
    checked_at: datetime
    documents: dict[str, Readiness]
    artifacts: dict[str, Readiness]

    def problems(self) -> list[str]:
        """``<name>: <reason>`` for each document or artifact that is not ready."""
        found = [*self.documents.items(), *self.artifacts.items()]
        return [f"{name}: {state.detail}" for name, state in found if not state.ready]


def read_setup_status(corpus_dir: Path) -> SetupStatus | None:
    """What the last agents-setup run left, or ``None`` if it has not run (or left junk)."""
    try:
        return SetupStatus.model_validate_json((corpus_dir / SETUP_FILE).read_bytes())
    except (OSError, ValueError):
        return None


_SAFE_DETAIL: Final = re.compile(r"[^\x20-\x7e]")


def plain(detail: str, limit: int = 300) -> str:
    """A reason as the status file keeps it: printable ASCII, one line, bounded."""
    return _SAFE_DETAIL.sub("?", " ".join(detail.split()))[:limit]
