"""Track 6: the local agents of the NYC Property Due Diligence Copilot.

Importing this package installs the local-only guard (``agents/local_only.py``) before
any other module of it runs, so the guard is in place before CrewAI, Docling or an HTTP
client is imported. Every module that imports ``crewai`` lives in this package.
"""

from agents import local_only

local_only.install()
