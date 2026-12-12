"""``corpus-load``: the code PDFs of the manifest, into the corpus tables. Offline.

    python -m pipelines.corpus.load_code [--no-dry-run] [--strict] [--only ID ...]

It runs as a compose init service on the ``airgap`` network, with the database login
and no other secret, after agents-setup has filled the corpus and artifacts volumes,
which it reads only. For each document of the manifest:

- it is skipped when its row has the pinned sha256 and this loader's fingerprint and
  embedding model, with or without its PDF. Its citation (URL, edition, as-of date) is
  brought up to date;
- otherwise its PDF must be in the corpus volume with the pinned sha256. If it is not,
  the document is missing, and setup.json (agents-setup) says why;
- Docling converts it, without OCR (the code PDFs have a text layer), the walker cuts
  it into sections, the chunker cuts those into chunks, Ollama embeds them, and the
  document goes in with all of them in one transaction (store.py).

The fingerprint names what shapes the rows: the versions of Docling and of the libraries
it and the chunker run on (``LIBRARIES``), the pinned artifacts, the conversion options
that ``pipeline_options`` sets (no OCR, the table options), the walker's version and the
document's walking rules (key prefix, running heads), and the chunker's version and
chunk size. When any of them changes, the next run loads the document again. A change to
the walker or the chunker code must bump its version (WALKER_VERSION, CHUNKS_VERSION).

Before it converts anything, it checks what the work needs: the Docling artifacts and
the tokenizer as pinned and, unless it is a dry run, the embedding model on the stack's
Ollama with its pinned digest. Heavy work runs one job at a time (agents/locks.py): if
another job holds the lock, it prints "deferred: worker busy" and does nothing.

A dry run, the default, converts, walks and chunks what needs loading and says what it
would write; it embeds and writes nothing. ``--no-dry-run`` writes. When every document
of the manifest is loaded, the code documents it no longer pins are deleted.

With ``--deeds`` (the compose service passes it), it then OCRs the deed PDFs in
data/deeds under the same lock, as ``python -m pipelines.corpus.ocr_deeds`` does, and
prints that module's lines after its own.

It exits 0 when it is done, and also when the setup is incomplete (offline before the
first download, a model not pulled) or another job holds the lock, so that ``docker
compose up`` goes on; with ``--strict`` (``make corpus-load``) it exits 1 then. A
document that fails to load exits 1 either way. Its summary line:

    corpus-load: documents=4 missing=0 skipped=4 converted=0 sections=0 chunks=0 embedded=0 pruned=0
"""

import agents  # noqa: F401  # the guard first: Docling and transformers read the environment

# isort: split

import argparse
import gc
import json
import sys
import time
from collections.abc import Callable, Collection, Iterator, Sequence
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from types import TracebackType
from typing import Final, Protocol, Self

import httpx
from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.datamodel.pipeline_options import (
    PdfPipelineOptions,
    TableFormerMode,
    TableStructureOptions,
)
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import DoclingDocument
from sqlalchemy import Connection, create_engine
from sqlalchemy.exc import DataError, IntegrityError

from agents import ollama, preflight
from agents.embed import EMBEDDING_DIMENSIONS, Embedder
from agents.locks import try_lock
from agents.model_pins import pinned_embedding
from agents.settings import ModelSettings, Settings
from pipelines.corpus import ocr_deeds, store
from pipelines.corpus.chunks import (
    CHUNKS_VERSION,
    MAX_TOKENS,
    ChunkError,
    SectionChunker,
    load_tokenizer,
)
from pipelines.corpus.manifest import (
    Document,
    Manifest,
    SetupStatus,
    artifacts_volume,
    corpus_volume,
    is_pinned,
    load_manifest,
    plain,
    read_setup_status,
)
from pipelines.corpus.walker import WALKER_VERSION, WalkError, walk

# Chunks per /api/embed call. Each is at most MAX_TOKENS tokens.
EMBED_BATCH: Final = 16
# Seconds one /api/embed call may take, on a CPU.
EMBED_TIMEOUT: Final = 300.0
# The libraries whose versions change what Docling reads from a PDF, or how a chunk is
# counted and split. They come from uv.lock, so a lock update that moves one reloads the
# corpus. torchvision resizes the page images the layout model reads; semchunk splits an
# item longer than a chunk.
LIBRARIES: Final = (
    "docling",
    "docling-core",
    "docling-ibm-models",
    "docling-parse",
    "semchunk",
    "tokenizers",
    "torch",
    "torchvision",
    "transformers",
)


class LoadError(RuntimeError):
    """A document could not be converted, or not into what its manifest entry says."""


def pipeline_options(artifacts_dir: Path | None = None) -> PdfPipelineOptions:
    """Docling's options for a code PDF: no OCR (the code PDFs have a text layer), no
    remote service, and tables in accurate mode. The others are Docling's defaults, which
    move only with its version."""
    return PdfPipelineOptions(
        artifacts_path=artifacts_dir,
        do_ocr=False,
        enable_remote_services=False,
        table_structure_options=TableStructureOptions(
            mode=TableFormerMode.ACCURATE, do_cell_matching=True
        ),
    )


def fingerprint(manifest: Manifest, document: Document) -> str:
    """What shapes the rows of ``document`` (the module's docstring lists it), as one
    line of JSON. It leaves out what only the machine decides: the artifacts' folder, the
    threads Docling runs on. The library versions keep their build label: torch and
    torchvision are "+cpu" in the agents image and plain on macOS, so the fingerprint
    is the image's, and a run on a Mac host would load every document again."""
    options = pipeline_options()
    return json.dumps(
        {
            "libraries": {name: metadata.version(name) for name in LIBRARIES},
            "artifacts": {
                name: f"{artifact.repo}@{artifact.revision}"
                for name, artifact in manifest.artifacts.items()
            },
            "conversion": {
                "ocr": options.do_ocr,
                "tables": options.table_structure_options.model_dump(mode="json"),
            },
            "walker": {
                "version": WALKER_VERSION,
                "key_prefix": document.key_prefix,
                "running_heads": list(document.running_heads),
            },
            "chunks": {"version": CHUNKS_VERSION, "max_tokens": MAX_TOKENS},
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def pinned_embed_model(settings: ModelSettings) -> str | None:
    """The embedding model as the corpus records it ("tag@sha256:..."), or ``None`` when
    the configured tag is not pinned as an embedding model."""
    return pinned_embedding(settings.agents_embed_model)


class Tools(Protocol):
    """What loading needs besides the database. Tests pass their own."""

    embed_model: str

    def problems(self, *, embedding: bool) -> list[str]:
        """What stops a conversion now, and an embedding too when ``embedding``."""
        ...

    def convert(self, path: Path) -> DoclingDocument: ...

    def chunker(self) -> SectionChunker: ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class LocalTools:
    """Docling, the pinned tokenizer and the stack's Ollama, each made when first needed."""

    def __init__(
        self, settings: ModelSettings, manifest: Manifest, artifacts_dir: Path, embed_model: str
    ) -> None:
        self.embed_model = embed_model
        self._settings = settings
        self._manifest = manifest
        self._artifacts_dir = artifacts_dir
        self._converter: DocumentConverter | None = None
        self._chunker: SectionChunker | None = None
        self._http: httpx.Client | None = None
        self._embedder: Embedder | None = None

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        if self._http is not None:
            self._http.close()

    def problems(self, *, embedding: bool) -> list[str]:
        found = [
            f"{name}: not as pinned in {self._artifacts_dir}: {', '.join(missing)}"
            for name, artifact in self._manifest.artifacts.items()
            if (missing := artifact.missing_files(self._artifacts_dir))
        ]
        if embedding:
            with ollama.client(self._settings) as http:
                found.extend(
                    str(problem)
                    for problem in preflight.check(
                        self._settings, http, roles=preflight.EMBEDDING_ONLY
                    )
                )
        return found

    def convert(self, path: Path) -> DoclingDocument:
        if self._converter is None:
            options = pipeline_options(self._artifacts_dir)
            self._converter = DocumentConverter(
                format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
            )
            self._converter.initialize_pipeline(InputFormat.PDF)
        result = self._converter.convert(path, raises_on_error=False)
        if result.status is not ConversionStatus.SUCCESS:
            errors = "; ".join(error.error_message for error in result.errors)
            raise LoadError(f"Docling: {result.status.value}: {errors}"[:500])
        return result.document

    def chunker(self) -> SectionChunker:
        if self._chunker is None:
            folder = self._artifacts_dir / self._manifest.artifacts.tokenizer.folder
            self._chunker = SectionChunker(load_tokenizer(folder))
        return self._chunker

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if self._embedder is None:
            self._http = ollama.client(self._settings, timeout=EMBED_TIMEOUT)
            self._embedder = Embedder(self._settings, self._http)
        return self._embedder.embed(texts)


@dataclass
class Summary:
    documents: int = 0
    missing: int = 0
    skipped: int = 0
    converted: int = 0
    sections: int = 0
    chunks: int = 0
    embedded: int = 0
    pruned: int = 0

    def line(self) -> str:
        counts = " ".join(f"{name}={value}" for name, value in vars(self).items())
        return f"corpus-load: {counts}"


@dataclass
class Result:
    summary: Summary = field(default_factory=Summary)
    # What the setup lacks: missing files, artifacts, the embedding model.
    incomplete: list[str] = field(default_factory=list)
    # Documents that failed to load, with the reason.
    failures: list[str] = field(default_factory=list)
    # Whether every document of the manifest is loaded and current.
    complete: bool = False


Say = Callable[[str], None]

# A document that fails for one of these is reported and the others go on. Anything
# else (the database gone, a bug) stops the run.
_DOCUMENT_ERRORS: Final = (
    LoadError,
    WalkError,
    ChunkError,
    store.StoreError,
    ollama.OllamaError,
    IntegrityError,
    DataError,
)


def run(
    connection: Connection,
    manifest: Manifest,
    tools: Tools,
    *,
    corpus_dir: Path,
    dry_run: bool,
    only: Collection[str] = (),
    say: Say = print,
) -> Result:
    """Load what needs loading. The caller holds the heavy-work lock."""
    result = Result()
    documents = [document for document in manifest.documents if not only or document.id in only]
    result.summary.documents = len(documents)
    with connection.begin():
        stored = store.code_documents(connection)
    setup = read_setup_status(corpus_dir)
    todo = []
    for document in documents:
        row = stored.get(document.sha256)
        if row is not None and store.is_current(
            row, fingerprint(manifest, document), tools.embed_model
        ):
            result.summary.skipped += 1
            refreshed = False
            if not dry_run:
                with connection.begin():
                    refreshed = store.refresh_citation(connection, row, document)
            updated = "; citation updated" if refreshed else ""
            say(f"corpus-load: {document.id}: loaded already{updated}")
            continue
        if not is_pinned(corpus_dir / document.file_name, document.sha256):
            reason = why_missing(document, manifest, setup)
            result.summary.missing += 1
            result.incomplete.append(f"{document.id}: {reason}")
            say(f"corpus-load: {document.id}: missing: {reason}")
            continue
        todo.append(document)
    if todo:
        problems = tools.problems(embedding=not dry_run)
        if problems:
            result.incomplete.extend(problems)
            for problem in problems:
                say(f"corpus-load: not ready: {problem}")
            todo = []
    for document in todo:
        try:
            _load(connection, manifest, document, tools, result, corpus_dir, dry_run, say)
        except _DOCUMENT_ERRORS as error:
            why = _why(error)
            result.failures.append(f"{document.id}: {why}")
            say(f"corpus-load: {document.id}: not loaded: {why}")
    if not dry_run:
        try:
            with connection.begin():
                result.complete = all_current(connection, manifest, tools.embed_model)
                if result.complete:
                    pruned = store.prune(connection, manifest)
                    result.summary.pruned = len(pruned)
                    for sha256 in pruned:
                        say(f"corpus-load: deleted the code document {sha256[:12]}: not pinned")
        except IntegrityError as error:
            if not store.cites_section(error):
                raise
            result.failures.append(f"prune: {CITED}")
            say(f"corpus-load: nothing pruned: {CITED}")
    return result


# What a load says when a report's finding cites a section it would delete.
CITED: Final = (
    "a corrective-action report cites a section this would delete; the stored edition"
    " stays (docs/track6/corpus.md)"
)


def _why(error: Exception) -> str:
    """Why a document was not loaded; a cited section is named, not quoted."""
    if isinstance(error, IntegrityError) and store.cites_section(error):
        return CITED
    return str(error)


def _load(
    connection: Connection,
    manifest: Manifest,
    document: Document,
    tools: Tools,
    result: Result,
    corpus_dir: Path,
    dry_run: bool,
    say: Say,
) -> None:
    started = time.monotonic()
    say(f"corpus-load: {document.id}: converting {document.pages} pages")
    converted = tools.convert(corpus_dir / document.file_name)
    result.summary.converted += 1
    page_count = len(converted.pages)
    if page_count != document.pages:
        raise LoadError(f"Docling read {page_count} pages, the manifest pins {document.pages}")
    walked = walk(converted, key_prefix=document.key_prefix, running_heads=document.running_heads)
    chunker = tools.chunker()
    chunks = {section.key: chunker.chunks(section) for section in walked.sections}
    total = sum(map(len, chunks.values()))
    retired = sum(1 for section in walked.sections if not section.in_force)
    say(
        f"corpus-load: {document.id}: {time.monotonic() - started:.0f} s, "
        f"{len(walked.sections)} sections ({retired} repealed or reserved), {total} chunks; "
        f"left out: {len(walked.unassigned)} structural lines, {walked.running_heads} "
        f"running heads, {walked.page_numbers} page numbers; "
        f"{len(walked.foreign_headings)} headings of another code kept as text"
    )
    if dry_run:
        store.check(
            document,
            page_count=page_count,
            sections=walked.sections,
            chunks={
                key: [_unembedded(c.index, c.page, c.content) for c in found]
                for key, found in chunks.items()
            },
        )
        result.summary.sections += len(walked.sections)
        result.summary.chunks += total
        say(f"corpus-load: {document.id}: dry run, nothing embedded or written")
        return
    started = time.monotonic()
    texts = [chunk.content for found in chunks.values() for chunk in found]
    vectors = iter(_embed(tools, texts))
    embedded = {
        key: [store.StoredChunk(c.index, c.page, c.content, next(vectors)) for c in found]
        for key, found in chunks.items()
    }
    say(
        f"corpus-load: {document.id}: {total} chunks embedded in {time.monotonic() - started:.0f} s"
    )
    with connection.begin():
        store.write_document(
            connection,
            document,
            page_count=page_count,
            fingerprint=fingerprint(manifest, document),
            embed_model=tools.embed_model,
            sections=walked.sections,
            chunks=embedded,
        )
    result.summary.sections += len(walked.sections)
    result.summary.chunks += total
    result.summary.embedded += total
    say(f"corpus-load: {document.id}: written")


def _unembedded(index: int, page: int, content: str) -> store.StoredChunk:
    """A chunk for the dry run's check, with a stand-in embedding."""
    return store.StoredChunk(index, page, content, _STAND_IN)


_STAND_IN: Final = (1.0,) + (0.0,) * (EMBEDDING_DIMENSIONS - 1)


def _embed(tools: Tools, texts: Sequence[str]) -> Iterator[list[float]]:
    for start in range(0, len(texts), EMBED_BATCH):
        batch = texts[start : start + EMBED_BATCH]
        vectors = tools.embed(batch)
        if len(vectors) != len(batch):
            raise ollama.OllamaError(f"{len(vectors)} embeddings for {len(batch)} chunks")
        yield from vectors


def all_current(connection: Connection, manifest: Manifest, embed_model: str) -> bool:
    """Whether every document of ``manifest`` is loaded, as this loader would load it."""
    stored = store.code_documents(connection)
    return all(
        store.is_current(stored.get(document.sha256), fingerprint(manifest, document), embed_model)
        for document in manifest.documents
    )


def why_missing(document: Document, manifest: Manifest, setup: SetupStatus | None) -> str:
    """Why ``document``'s PDF is not in the corpus volume as pinned, as agents-setup saw it."""
    if setup is None:
        return (
            "agents-setup has not run, or its setup.json is unreadable (it downloads the "
            "PDFs, online)"
        )
    if setup.corpus_version != manifest.corpus_version:
        return (
            f"agents-setup last ran for corpus version {setup.corpus_version}, this is "
            f"{manifest.corpus_version}: run it again, online (make corpus-setup)"
        )
    state = setup.documents.get(document.id)
    if state is None or state.ready:
        return "not in the corpus volume as pinned: run agents-setup again (make corpus-setup)"
    return plain(state.detail)


def main(argv: list[str] | None = None) -> int:
    manifest = load_manifest()
    parser = argparse.ArgumentParser(description="Load the code PDFs into the corpus tables")
    parser.add_argument(
        "--dry-run",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="convert, walk and chunk, but embed and write nothing (default: true)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 when the setup is incomplete or another job holds the lock",
    )
    parser.add_argument(
        "--only",
        action="append",
        choices=[document.id for document in manifest.documents],
        metavar="ID",
        help="load only this document of the manifest (repeatable)",
    )
    parser.add_argument(
        "--deeds",
        action="store_true",
        help="then OCR the deed PDFs too (pipelines/corpus/ocr_deeds.py), under the same lock",
    )
    args = parser.parse_args(argv)
    if args.deeds and args.only:
        parser.error("--deeds loads every code document first: leave out --only")
    not_ready = 1 if args.strict else 0
    settings = Settings()
    embed_model = pinned_embed_model(settings)
    if embed_model is None:
        print(
            f"corpus-load: setup incomplete: {settings.agents_embed_model} is not pinned as an "
            "embedding model in agents/models.json"
        )
        return not_ready
    # Parameters stay out of error messages: they hold whole sections and embeddings. A
    # refusal by a table still quotes the refused row (PostgreSQL's DETAIL), which is
    # public code text for a code document; a deed's is named by ocr_deeds.refusal, by
    # its class, SQLSTATE and constraint only.
    engine = create_engine(settings.database_url, hide_parameters=True)
    try:
        with engine.connect() as connection, try_lock(connection) as taken:
            if not taken:
                print("corpus-load: deferred: worker busy (another job holds the lock)")
                return not_ready
            result = _load_codes(connection, settings, manifest, embed_model, args)
            code = _report(result, manifest, dry_run=args.dry_run, not_ready=not_ready)
            if not args.deeds:
                return code
            # The code tools are gone with _load_codes: their models are not held while
            # the deeds are read.
            gc.collect()
            deeds = ocr_deeds.run(
                connection,
                manifest,
                ocr_deeds.LocalDeedTools(manifest, artifacts_volume()),
                deeds_dir=ocr_deeds.deeds_volume(),
                dry_run=args.dry_run,
                recorded=ocr_deeds.recorded_lots(),
            )
    finally:
        engine.dispose()
    ocr_deeds.report(deeds, dry_run=args.dry_run)
    return max(code, ocr_deeds.exit_code(deeds, strict=args.strict))


def _load_codes(
    connection: Connection,
    settings: Settings,
    manifest: Manifest,
    embed_model: str,
    args: argparse.Namespace,
) -> Result:
    with LocalTools(settings, manifest, artifacts_volume(), embed_model) as tools:
        return run(
            connection,
            manifest,
            tools,
            corpus_dir=corpus_volume(),
            dry_run=args.dry_run,
            only=args.only or (),
        )


def _report(result: Result, manifest: Manifest, *, dry_run: bool, not_ready: int) -> int:
    """Print the code documents' outcome; the exit code it calls for."""
    print(result.summary.line())
    if result.failures:
        print(f"corpus-load: failed: {'; '.join(result.failures)}")
        return 1
    if result.incomplete:
        print(f"corpus-load: setup incomplete: {'; '.join(result.incomplete)}")
        return not_ready
    if dry_run:
        print("corpus-load: dry run: nothing embedded or written (--no-dry-run writes)")
    elif result.complete:
        print(f"corpus-load: ready (corpus version {manifest.corpus_version})")
    else:
        print("corpus-load: done; other documents of the manifest are not loaded yet")
    return 0


if __name__ == "__main__":
    sys.exit(main())
