"""``CodeSearchTool``: the hybrid code search (agents/retrieval.py) as a CrewAI tool.

The due-diligence pipeline does not depend on tool calls: it runs the search itself
and puts the candidates in the task's text (plan, D5), since Ollama's tool calling still
has open bugs for the models in use. This tool is for an agent given it explicitly,
behind a flag (PR13); no agent carries it by default.

The tool returns plain text: per section its key, title, pages and the passage that
matched (its best chunk, cut at ``PASSAGE_CHARS``). Whatever an agent then cites is
checked against code_sections like any other answer (PR12's checks).
"""

from collections.abc import Callable, Sequence

from crewai.tools import BaseTool
from pydantic import BaseModel, ConfigDict, Field

from agents.retrieval import DEFAULT_LIMIT, Hit, describe

NO_HIT = "No section of the code corpus matches this query."
# A section can run to 54,000 characters (AC 27-2115): a hit gives the passage that
# matched, never the section. A chunk is at most 512 tokens, so it is rarely cut.
PASSAGE_CHARS = 2500


class CodeSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(
        min_length=1,
        max_length=2000,
        description=(
            "A section number such as 28-301.1, or the violation's description in plain words"
        ),
    )


class CodeSearchTool(BaseTool):
    name: str = "search_nyc_code"
    description: str = (
        "Search the NYC Housing Maintenance Code and Administrative Code title 28 "
        "(chapters 1 to 3) by section number, meaning and words. Returns the best "
        "sections, each with its key, title, pages and the passage that matched."
    )
    args_schema: type[BaseModel] = CodeSearchInput
    search: Callable[[str], Sequence[Hit]] = Field(exclude=True)
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=40)

    def _run(self, query: str) -> str:
        hits = list(self.search(query))[: self.limit]
        if not hits:
            return NO_HIT
        return "\n".join(
            f"{rank}. {describe(hit, snippet_chars=PASSAGE_CHARS)}"
            for rank, hit in enumerate(hits, start=1)
        )
