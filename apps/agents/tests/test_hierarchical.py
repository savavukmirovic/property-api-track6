"""Hierarchical delegation: built for the eval only, held to the local-only rules, and
its answers held to the same Layer-1 checks as the Flow's."""

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest
from crewai import Agent, Process, Task

from agents import llm as factory
from agents.settings import ModelSettings
from evals import hierarchical
from evals.matcher import Case
from tests.test_checks import EIGHT, SECTION, SECTIONS

PACKAGE = Path(__file__).resolve().parents[1] / "agents"
KEYS = [SECTION.key, "AC 27-2005"]


def coworkers(settings: ModelSettings) -> list[Agent]:
    return [
        factory.local_agent(
            role=role, goal="g", backstory="b", llm=factory.chat_model(settings, seed=1)
        )
        for role in ("Matcher", "Drafter")
    ]


def one_task() -> Task:
    return Task(
        description="Match, then draft.",
        expected_output="e",
        output_pydantic=hierarchical.HierarchicalAnswer,
    )


def test_the_eval_crew_is_hierarchical_with_a_bounded_local_manager(
    model_settings: ModelSettings,
) -> None:
    crew = factory.experimental_hierarchical_crew(
        manager=factory.chat_model(model_settings, seed=1),
        agents=coworkers(model_settings),
        tasks=[one_task()],
        settings=model_settings,
    )
    assert crew.process == Process.hierarchical
    assert isinstance(crew.manager_agent, Agent)
    assert crew.manager_agent.max_iter == factory.MANAGER_MAX_ITER
    assert crew.manager_agent.max_retry_limit == 0
    assert crew.tracing is False and crew.memory is False and crew.planning is False
    assert crew.embedder == factory.crew_embedder(model_settings)
    assert factory.hierarchical_crew_problems(crew, model_settings) == []
    assert all(not agent.allow_delegation for agent in crew.agents)


def test_the_eval_crew_keeps_every_other_rule(model_settings: ModelSettings) -> None:
    delegating = Agent(
        role="Delegating",
        goal="g",
        backstory="b",
        llm=factory.chat_model(model_settings, seed=1),
        allow_delegation=True,
    )
    with pytest.raises(factory.LocalOnlyError, match="'Delegating': it may delegate"):
        factory.experimental_hierarchical_crew(
            manager=factory.chat_model(model_settings, seed=1),
            agents=[delegating],
            tasks=[one_task()],
            settings=model_settings,
        )
    other = model_settings.model_copy(update={"agents_llm_model": "other:1b"})
    with pytest.raises(factory.LocalOnlyError, match="manager: model is"):
        factory.experimental_hierarchical_crew(
            manager=factory.chat_model(other, seed=1),
            agents=coworkers(model_settings),
            tasks=[one_task()],
            settings=model_settings,
        )


def test_the_production_factory_still_refuses_a_hierarchical_crew(
    model_settings: ModelSettings,
) -> None:
    agents = coworkers(model_settings)
    task = Task(description="d", expected_output="e", agent=agents[0])
    crew = factory.local_crew(agents=agents, tasks=[task], settings=model_settings)
    crew.process = Process.hierarchical
    assert "the process is not sequential: a manager makes more calls" in (
        factory.crew_problems(crew, model_settings)
    )


def _imports_of(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    return names


def test_no_production_module_uses_the_eval_crew() -> None:
    production = [*(PACKAGE / "flows").rglob("*.py"), *(PACKAGE / "crews").rglob("*.py")]
    production.append(PACKAGE / "worker.py")
    assert len(production) > 3
    for path in production:
        used = _imports_of(path)
        assert "experimental_hierarchical_crew" not in used, path
        assert "hierarchical" not in used, path


def answer(**fields: str | None) -> SimpleNamespace:
    values: dict[str, str | None] = {
        "code_section": SECTION.key,
        "evidence": EIGHT,
        "corrective_action": "Keep the building in a safe condition.",
    }
    return SimpleNamespace(pydantic=hierarchical.HierarchicalAnswer(**(values | fields)))


def known(keys: object) -> set[str]:
    return set()


def sections_of(keys: object) -> dict[str, object]:
    return dict(SECTIONS)


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        (answer(), (SECTION.key, True, "finding")),
        (answer(code_section=None, evidence=None, corrective_action=None), (None, True, "none")),
        (answer(code_section="AC 28-999.9"), (None, False, "not_a_candidate")),
        (
            answer(evidence="a paraphrase of what the section requires of owners"),
            (
                SECTION.key,
                False,
                "evidence_not_verbatim",
            ),
        ),
        (answer(corrective_action=" "), (SECTION.key, False, "empty_field")),
        (SimpleNamespace(pydantic=None), (None, False, "no_structured_output")),
    ],
)
def test_the_hierarchical_answer_passes_the_flows_checks(
    output: SimpleNamespace, expected: tuple[str | None, bool, str]
) -> None:
    got = hierarchical.check(output, KEYS, sections_of, known)  # type: ignore[arg-type]
    assert got == expected


def test_scores_count_right_sections_passing_findings_calls_and_codes() -> None:
    cases = [SimpleNamespace(id=f"q{n}", expected=(SECTION.key,)) for n in range(3)]
    script = iter(
        [
            (SECTION.key, True, "finding"),
            ("AC 27-2005", False, "evidence_too_short"),
            (None, True, "none"),
        ]
    )

    def approach(case: Case, hits: object) -> tuple[str | None, bool, str]:
        return next(script)

    (score,) = hierarchical.evaluate(
        cases,  # type: ignore[arg-type]
        {case.id: [] for case in cases},
        {"flow": approach},
    )
    assert score.right == {"q0": True, "q1": False, "q2": False}
    assert score.findings() == (1, 2)
    assert score.codes() == {"finding": 1, "evidence_too_short": 1, "none": 1}
    (line,) = hierarchical.lines([score])
    assert line.startswith("flow: section right 1/3 (0.33); findings passing the checks 1/2;")
    assert '"outcomes": {"evidence_too_short": 1, "finding": 1, "none": 1}' in (
        hierarchical.summary_json(score)
    )
