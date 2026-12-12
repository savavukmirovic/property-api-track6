"""A section, cut into the chunks that retrieval searches.

Each section becomes a small DoclingDocument of its own: a heading with its key and
title ("AC 27-2005 Duties of owner"), then its pieces (walker.py) as paragraphs, each on
its page. Docling's HybridChunker cuts that document at item boundaries, splits an item
that is too long, and merges small neighbours (``merge_peers``), so that each chunk,
with the heading in front of it (``contextualize``), is at most ``MAX_TOKENS`` tokens of
the embedding model's own tokenizer. A chunk therefore never crosses a section's
boundary, and every chunk names its section. Its page is the page of its first piece.

A section that is not in force (repealed or reserved) gets no chunks: retrieval never
offers it, though a violation that cites it still finds it by key.

The tokenizer is Qwen3-Embedding-0.6B's, from the files manifest.json pins: the model
that Ollama runs as qwen3-embedding:0.6b. Chunks of 512 tokens fit the context the
embedder is given (agents/embed.py, 2048) with room to spare.
"""

import agents  # noqa: F401  # the guard, before transformers reads the environment

# isort: split

from dataclasses import dataclass
from pathlib import Path
from typing import Final

from docling_core.transforms.chunker.hierarchical_chunker import DocChunk
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.transforms.chunker.tokenizer.base import BaseTokenizer
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
from docling_core.types.doc import BoundingBox, DocItemLabel, DoclingDocument, ProvenanceItem

from pipelines.corpus.walker import Section

# Bump when a change here, or in what agents/embed.py sends for a document, changes a
# chunk's text or what is embedded for it. The loader then loads every document again:
# the version is part of its fingerprint (load_code.py).
CHUNKS_VERSION: Final = 1
MAX_TOKENS: Final = 512
# Docling needs a box for each item; the chunker never reads it.
_NO_BOX: Final = BoundingBox(l=0, t=1, r=1, b=0)


class ChunkError(RuntimeError):
    """The chunker returned something a chunk row cannot hold."""


@dataclass(frozen=True, slots=True)
class Chunk:
    index: int
    page: int
    # The chunk as it is embedded and searched: the section's heading, then its text.
    content: str


def load_tokenizer(folder: Path) -> BaseTokenizer:
    """The embedding model's tokenizer from its pinned files in ``folder``. Never downloads."""
    return HuggingFaceTokenizer.from_pretrained(
        model_name=folder, max_tokens=MAX_TOKENS, local_files_only=True
    )


def section_document(section: Section) -> DoclingDocument:
    """``section`` as a document of its own: its heading, then one paragraph per piece."""
    document = DoclingDocument(name=section.key.replace(" ", "_"))
    document.add_heading(text=f"{section.key} {section.title}", level=1)
    for piece in section.pieces:
        document.add_text(
            label=DocItemLabel.TEXT,
            text=piece.text,
            prov=ProvenanceItem(page_no=piece.page, bbox=_NO_BOX, charspan=(0, len(piece.text))),
        )
    return document


class SectionChunker:
    def __init__(self, tokenizer: BaseTokenizer) -> None:
        self.tokenizer = tokenizer
        self._chunker = HybridChunker(tokenizer=tokenizer, merge_peers=True)

    def chunks(self, section: Section) -> list[Chunk]:
        """The chunks of ``section``, numbered from 0; none if it is not in force."""
        if not section.in_force:
            return []
        found = []
        for index, chunk in enumerate(self._chunker.chunk(dl_doc=section_document(section))):
            if not isinstance(chunk, DocChunk) or not chunk.meta.doc_items:
                raise ChunkError(f"{section.key}: chunk {index} has no items")
            items = chunk.meta.doc_items
            if not items[0].prov:
                raise ChunkError(f"{section.key}: chunk {index} has no page")
            content = self._chunker.contextualize(chunk=chunk).strip()
            if not content:
                raise ChunkError(f"{section.key}: chunk {index} is empty")
            found.append(Chunk(index=index, page=items[0].prov[0].page_no, content=content))
        return found
