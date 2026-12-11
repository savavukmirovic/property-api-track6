"""A small code corpus for the search tests: title 28 chapter 3 (one repealed section,
descendants numbered 2 and 10) and one HMC section, each section one chunk on its own
axis. ``embed`` maps a query in ``QUERIES`` to its chunk's axis, any other far away."""

from collections.abc import Mapping, Sequence
from datetime import date

from sqlalchemy import Connection, Engine

from agents.embed import EMBEDDING_DIMENSIONS
from agents.model_pins import pinned_embedding
from agents.settings import ModelSettings
from pipelines.corpus import store
from pipelines.corpus.manifest import Document
from pipelines.corpus.store import StoredChunk
from pipelines.corpus.walker import Piece, Section
from tests.corpus_files import document_entry, manifest

EMBED_TAG = ModelSettings.model_fields["agents_embed_model"].default
PINNED = pinned_embedding(EMBED_TAG)
FAR = 1000  # an axis no chunk lies on: every chunk is equally far from it


def unit(axis: int) -> list[float]:
    return [1.0 if i == axis else 0.0 for i in range(EMBEDDING_DIMENSIONS)]


def document(document_id: str, prefix: str) -> Document:
    entry = document_entry(
        document_id, document_id.encode(), pages=5, key_prefix=prefix, as_of=date(2026, 4, 17)
    )
    return manifest(entry).documents[0]


def section(key: str, title: str, body: str, *, page: int = 1, in_force: bool = True) -> Section:
    text_ = f"\N{SECTION SIGN} {key[3:]} {title}. {body}"
    return Section(
        key=key,
        title=title if in_force else f"{title} [Repealed]",
        text=text_,
        page_start=page,
        page_end=page,
        page_breaks=(),
        pieces=(Piece(text_, page),),
        in_force=in_force,
    )


# key -> (title, body, axis of its one chunk); axis None: repealed, no chunks.
TITLE_28 = {
    "AC 28-305.1": ("Permits required", "No work shall be performed without a permit.", 4),
    "AC 28-301.1": (
        "Owner's responsibilities",
        "All buildings and all parts thereof and all other structures shall be maintained "
        "in a safe condition.",
        1,
    ),
    "AC 28-301.1.2": ("Inspection records", "Records of each inspection shall be kept.", 2),
    "AC 28-301.1.10": ("Tenth item", "A tenth subsection, for numeric order.", 6),
    "AC 28-302.1": ("Exterior walls", "Exterior walls shall be inspected every five years.", 3),
    "AC 28-303.1": ("Old rule", "Repealed by local law.", None),
}
HMC = {"AC 27-2005": ("Duties of owner", "The owner shall keep the premises in repair.", 5)}

QUERIES = {
    "the owner has to keep every building and structure safe": unit(1),
    "landlord must fix the apartment": unit(5),
}


def load(engine: Engine) -> None:
    """Title 28 (chapter 3) and the HMC, as the loader writes them."""
    with engine.begin() as connection:
        write(connection, document("ac28", "AC 28-3"), TITLE_28)
        write(connection, document("hmc", "AC 27-2"), HMC)


def write(
    connection: Connection,
    doc: Document,
    sections: Mapping[str, tuple[str, str, int | None]],
    *,
    embed_model: str | None = PINNED,
) -> None:
    written = [
        section(key, title, body, in_force=axis is not None)
        for key, (title, body, axis) in sections.items()
    ]
    chunks = {
        s.key: [StoredChunk(0, s.page_start, s.text, unit(axis))]
        for s, (_, _, axis) in zip(written, sections.values(), strict=True)
        if axis is not None
    }
    store.write_document(
        connection,
        doc,
        page_count=5,
        fingerprint="fp-1",
        embed_model=embed_model or "other:tag@sha256:" + "1" * 64,
        sections=written,
        chunks=chunks,
    )


def embed(query: str) -> Sequence[float]:
    return QUERIES.get(query, unit(FAR))
