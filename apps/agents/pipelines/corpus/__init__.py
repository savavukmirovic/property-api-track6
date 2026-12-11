"""The code corpus: the NYC law PDFs the agents cite, from download to pgvector.

manifest.json   what the corpus is: each PDF's URL and sha256, and the pinned
                Docling artifacts (manifest.py reads it)
download.py     ``agents-setup``: fetches what the manifest pins, online. It never
                imports the agents package, whose guard refuses the internet
repin.py        ``make corpus-repin``: accepts a new edition of the PDFs
walker.py       a converted PDF, cut into its sections
chunks.py       a section, cut into chunks for the embedder
store.py        the corpus tables: what is loaded, and one document per transaction
load_code.py    ``corpus-load``: Docling, walker, chunks, embeddings, store; offline
verify.py       ``make corpus-verify``: the loaded corpus against the PDFs
"""
