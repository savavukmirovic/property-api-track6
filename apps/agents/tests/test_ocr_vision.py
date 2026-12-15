"""The OCR escalation's model call, page image and eval, against the fake Ollama server."""

import base64
import io
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from agents import llm, ollama
from agents.prompts import JUDGE_VERSION, OCR_PAGE, OCR_VERSION, RUBRIC_VERSION, ocr_prompt
from agents.settings import ModelSettings
from evals import ocr_vision
from evals.metrics import page_cer
from evals.synthetic_ocr import PAGES, write_pdf
from pipelines.corpus import ocr_deeds
from pipelines.corpus.ocr_deeds import MAX_IMAGE_SIDE, DeedError, page_image
from tests.fake_ollama import FakeOllama, native_chat

VISION = "qwen3-vl:4b-instruct"
PNG = b"\x89PNG not really"


def test_a_page_is_read_through_the_native_chat_with_its_image(
    fake: FakeOllama, model_settings: ModelSettings
) -> None:
    fake.reply("/api/chat", native_chat("  LINE ONE\nLINE TWO \n", model=VISION))
    with ollama.client(model_settings) as http:
        reading = llm.read_page_image(http, VISION, PNG, prompt=OCR_PAGE, seed=7)
    assert reading.text == "LINE ONE\nLINE TWO"
    assert (reading.prompt_tokens, reading.output_tokens) == (2500, 20)
    (call,) = fake.calls("/api/chat")
    assert call.body["model"] == VISION
    assert call.body["stream"] is False
    assert call.body["think"] is False
    assert call.body["options"] == {
        "temperature": 0,
        "seed": 7,
        "num_predict": llm.PAGE_OUTPUT_TOKENS,
    }
    (message,) = call.body["messages"]
    assert message["content"] == OCR_PAGE
    assert base64.b64decode(message["images"][0]) == PNG


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (native_chat("   "), "no text"),
        (native_chat("half a page", done_reason="length"), "cut at"),
        ({"message": None}, "no text"),
    ],
)
def test_a_reading_that_is_empty_or_cut_is_refused(
    fake: FakeOllama, model_settings: ModelSettings, answer: object, reason: str
) -> None:
    fake.reply("/api/chat", answer)
    with ollama.client(model_settings) as http, pytest.raises(llm.PageReadError, match=reason):
        llm.read_page_image(http, VISION, PNG, prompt=OCR_PAGE, seed=7)


@pytest.mark.parametrize("model", ["", "qwen3-vl:235b-cloud"])
def test_no_model_or_a_cloud_model_is_refused_before_any_call(
    fake: FakeOllama, model_settings: ModelSettings, model: str
) -> None:
    with ollama.client(model_settings) as http, pytest.raises(llm.LocalOnlyError):
        llm.read_page_image(http, model, PNG, prompt=OCR_PAGE, seed=7)
    assert fake.calls("/api/chat") == []


def test_a_failed_call_raises_ollamas_error(
    fake: FakeOllama, model_settings: ModelSettings
) -> None:
    fake.reply("/api/chat", {"error": "model not found"}, 404)
    with ollama.client(model_settings) as http, pytest.raises(ollama.OllamaError):
        llm.read_page_image(http, VISION, PNG, prompt=OCR_PAGE, seed=7)


def test_glm_ocr_gets_its_own_prompt_and_the_others_the_transcription_prompt() -> None:
    assert ocr_prompt("glm-ocr:latest") == "Text Recognition:"
    assert ocr_prompt(VISION) == OCR_PAGE
    assert ocr_prompt("gemma4:12b-it-qat") == OCR_PAGE


def test_the_ocr_prompt_has_a_version_of_its_own() -> None:
    assert OCR_VERSION.startswith("ocr-page-v1+")
    assert OCR_VERSION.rpartition("+")[2] not in (RUBRIC_VERSION, JUDGE_VERSION)


def test_a_cloud_vision_model_is_refused_and_none_is_off() -> None:
    with pytest.raises(ValidationError, match="cloud model"):
        ModelSettings(_env_file=None, agents_vision_model="qwen3-vl:235b-cloud")
    assert ModelSettings(_env_file=None, agents_vision_model=" ").agents_vision_model == ""


def test_a_page_image_is_grey_and_at_most_the_largest_side(tmp_path: Path) -> None:
    pdf = tmp_path / "doc.pdf"
    write_pdf(pdf, PAGES[:2])
    for page in (1, 2):
        image = Image.open(io.BytesIO(page_image(pdf, page)))
        assert image.format == "PNG"
        assert image.mode == "L"
        assert max(image.size) == MAX_IMAGE_SIDE


def _engine(name: str, cers: dict[int, str]) -> ocr_vision.Engine:
    """An engine whose page N read ``cers[N]`` against page N's transcription."""
    engine = ocr_vision.Engine(name)
    for page, text in cers.items():
        engine.pages[page] = ocr_vision.PageScore(
            page_cer(text, ocr_vision.transcription(page)), seconds=1.0
        )
    return engine


def test_escalation_reads_the_pages_scored_below_the_threshold_with_the_model() -> None:
    exact = {page: ocr_vision.transcription(page) for page in (1, 2, 3)}
    base = _engine("rapidocr", {1: exact[1], 2: "", 3: exact[3]})
    model = _engine("m", {1: "", 2: exact[2], 3: exact[3]})
    scores: dict[int, float | None] = {1: 0.99, 2: 0.90, 3: None}
    assert ocr_vision.thresholds(scores) == [0.90, 0.99, 1.01]
    count, moved = ocr_vision.escalated(base, model, scores, 0.95)
    # page 2 (0.90) and page 3 (no score) go to the model; page 1 stays RapidOCR's
    assert (moved, count.edits) == (2, 0)
    count, moved = ocr_vision.escalated(base, model, scores, 1.01)
    assert moved == 3
    assert count.edits == page_cer("", exact[1]).edits  # the model's empty page 1


def test_the_eval_scores_each_reading_and_counts_a_failed_page_as_empty(
    fake: FakeOllama, model_settings: ModelSettings, tmp_path: Path
) -> None:
    pdf = tmp_path / "doc.pdf"
    write_pdf(pdf, PAGES[:2])
    fake.reply("/api/chat", native_chat(ocr_vision.transcription(1)))
    fake.reply("/api/chat", native_chat("cut", done_reason="length"))
    with ollama.client(model_settings) as http:
        engine = ocr_vision.read_with(http, VISION, pdf, 2)
    assert engine.pages[1].count.edits == 0
    assert engine.pages[2].failed
    assert engine.pages[2].count.edits == engine.pages[2].count.reference_chars
    assert engine.failures() == 1
    assert [call.body["options"]["seed"] for call in fake.calls("/api/chat")] == [
        ocr_vision.SEED,
        ocr_vision.SEED,
    ]


def test_a_candidate_not_pinned_or_not_on_disk_is_named(
    fake: FakeOllama, model_settings: ModelSettings
) -> None:
    fake.pull_pinned("glm-ocr:latest")
    with ollama.client(model_settings) as http:
        found = ocr_vision.missing(http, ["glm-ocr:latest", VISION, "llava:7b"])
    assert found == [
        f"{VISION}: not on the server's disk as pinned (make models-pull)",
        "llava:7b: not pinned in models.json",
    ]


def test_the_eval_prints_numbers_and_no_text() -> None:
    exact = {page: ocr_vision.transcription(page) for page in (1, 2)}
    base = _engine("rapidocr", {1: exact[1], 2: "SECRET-LOOKING OCR TEXT"})
    model = _engine(VISION, exact)
    scores: dict[int, float | None] = {1: 0.99, 2: 0.95}
    printed = "\n".join(
        [
            *ocr_vision.lines(base, [model], scores, {1: 300, 2: 150}),
            *ocr_vision.json_lines(base, [model], scores),
        ]
    )
    assert "SECRET" not in printed
    assert "BANNER" not in printed and PAGES[0].lines[2] not in printed
    assert f'"prompt_version": "{OCR_VERSION}"' in printed
    assert "below 0.990: 1 pages escalated, document CER 0.000" in printed


def test_every_vision_pin_is_a_candidate_by_default() -> None:
    assert ocr_vision.vision_pins() == ["glm-ocr:latest", VISION]


def test_the_escalation_needs_its_model_pinned_and_on_disk(
    fake: FakeOllama, model_settings: ModelSettings
) -> None:
    fake.pull_pinned("glm-ocr:latest", "qwen3-embedding:0.6b")
    with ollama.client(model_settings) as http:
        assert ocr_deeds.escalation_problems(http, "glm-ocr:latest") == []
        assert ocr_deeds.escalation_problems(http, VISION) == [
            f"vision model {VISION} is not on the server's disk as pinned (make models-pull)"
        ]
        for refused in ("llava:7b", "qwen3-embedding:0.6b"):
            (problem,) = ocr_deeds.escalation_problems(http, refused)
            assert "is not pinned as a vision model" in problem


def test_the_reader_unloads_the_other_models_once_and_returns_the_text(
    fake: FakeOllama, model_settings: ModelSettings, tmp_path: Path
) -> None:
    pdf = tmp_path / "doc.pdf"
    write_pdf(pdf, PAGES[:2])
    fake.loaded["gemma4:12b-it-qat"] = 16384
    fake.reply("/api/chat", native_chat("PAGE ONE"))
    fake.reply("/api/chat", native_chat("PAGE TWO"))
    with ollama.client(model_settings) as http:
        reader = ocr_deeds.VisionReader(http, VISION)
        assert [reader(pdf, 1), reader(pdf, 2)] == ["PAGE ONE", "PAGE TWO"]
    assert [call.body["model"] for call in fake.calls("/api/generate")] == ["gemma4:12b-it-qat"]
    assert reader.used
    (first, _) = fake.calls("/api/chat")
    assert first.body["options"]["seed"] == ocr_deeds.VISION_SEED
    assert first.body["messages"][0]["content"] == ocr_prompt(VISION)


def test_a_reader_that_gets_no_reading_raises_without_the_answer(
    fake: FakeOllama, model_settings: ModelSettings, tmp_path: Path
) -> None:
    pdf = tmp_path / "doc.pdf"
    write_pdf(pdf, PAGES[:1])
    fake.reply("/api/chat", native_chat("A PARTIAL READ", done_reason="length"))
    with ollama.client(model_settings) as http, pytest.raises(DeedError) as raised:
        ocr_deeds.VisionReader(http, VISION)(pdf, 1)
    assert str(raised.value) == "vision model: PageReadError"
