import base64
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from openai import APIStatusError
from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.ns import qn
from pptx.util import Inches

from src.agents.skills.pptx_skill import create_rich_pptx
from src.agents.specialists.creator_agent import (
    GeneratedContent,
    PresentationSlide,
    _create_artifacts,
    create_creator_agent,
)
from src.agents.tools.code_interpreter import _build_sandbox_bootstrap, execute_python
from src.agents.tools.doc_converter import convert_markdown
from src.agents.tools.image_generator import ImageGenerationError, generate_image
from src.agents.tools.music_generator import generate_music
from src.core.config import Settings


@pytest.mark.asyncio
async def test_markdown_converter_returns_a_downloadable_pdf_artifact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_convert_text(
        markdown_content: str,
        *,
        to: str,
        format: str,
        outputfile: str,
        extra_args: list[str],
    ) -> None:
        assert markdown_content == "# Quarterly report"
        assert to == "pdf"
        assert format == "markdown"
        assert extra_args == ["--pdf-engine=weasyprint"]
        Path(outputfile).write_bytes(b"%PDF-test")

    monkeypatch.setattr("src.agents.tools.doc_converter.pypandoc.convert_text", fake_convert_text)

    artifact = await convert_markdown("# Quarterly report", "pdf")

    assert artifact["filename"] == "generated-document.pdf"
    assert artifact["file_type"] == "application/pdf"
    assert base64.b64decode(artifact["data_base64"]) == b"%PDF-test"


@pytest.mark.asyncio
async def test_markdown_converter_rejects_empty_content() -> None:
    with pytest.raises(ValueError, match="1 to 100,000"):
        await convert_markdown("  ", "docx")


@pytest.mark.asyncio
async def test_music_generator_returns_an_mp3_artifact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    audio_bytes = b"ID3-test-music"

    class FakeResponse:
        def __init__(self, value: dict[str, object] | None = None) -> None:
            self.value = value or {}

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return self.value

    class FakeAudioResponse(FakeResponse):
        async def __aenter__(self) -> "FakeAudioResponse":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def aiter_bytes(self):
            yield audio_bytes

    class FakeClient:
        def __init__(self, *, timeout: float) -> None:
            assert timeout == 70

        async def __aenter__(self) -> "FakeClient":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def post(self, url: str, *, headers: dict[str, str], json: dict[str, object]):
            assert url.endswith("/models/meta/musicgen/predictions")
            assert headers["Authorization"] == "Token replicate-test"
            assert json["input"] == {
                "prompt": "A mellow lo-fi beat",
                "duration": 10,
                "output_format": "mp3",
            }
            return FakeResponse(
                {"status": "succeeded", "output": "https://replicate.delivery/audio.mp3"}
            )

        def stream(self, method: str, url: str) -> FakeAudioResponse:
            assert method == "GET"
            assert url == "https://replicate.delivery/audio.mp3"
            return FakeAudioResponse()

    monkeypatch.setattr("src.agents.tools.music_generator.httpx.AsyncClient", FakeClient)
    artifact = await generate_music(
        "A mellow lo-fi beat",
        10,
        Settings(_env_file=None, replicate_api_token="replicate-test"),
    )

    assert artifact["filename"] == "generated-music.mp3"
    assert artifact["mime_type"] == "audio/mpeg"
    assert base64.b64decode(artifact["data_base64"]) == audio_bytes


@pytest.mark.asyncio
async def test_music_generator_requires_replicate_token() -> None:
    with pytest.raises(RuntimeError, match="REPLICATE_API_TOKEN"):
        await generate_music(
            "A mellow lo-fi beat",
            10,
            Settings(_env_file=None, replicate_api_token=""),
        )


@pytest.mark.asyncio
async def test_image_generator_uses_gpt_image_2_and_returns_base64_artifact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    encoded_image = base64.b64encode(b"png-bytes").decode("ascii")

    class FakeImages:
        async def generate(self, **kwargs: object) -> SimpleNamespace:
            assert kwargs["model"] == "gpt-image-2"
            assert kwargs["prompt"] == "A violet nebula"
            assert kwargs["n"] == 1
            assert kwargs["size"] == "1024x1024"
            return SimpleNamespace(
                data=[SimpleNamespace(b64_json=encoded_image)],
            )

    class FakeOpenAIClient:
        def __init__(self, *, api_key: str, timeout: float) -> None:
            assert api_key == "test-key"
            assert timeout == 150.0
            self.images = FakeImages()

        async def close(self) -> None:
            return None

    monkeypatch.setattr("src.agents.tools.image_generator.AsyncOpenAI", FakeOpenAIClient)
    artifact = await generate_image(
        "A violet nebula",
        Settings(_env_file=None, openai_api_key="test-key"),
    )

    assert artifact["mime_type"] == "image/png"
    assert base64.b64decode(artifact["data_base64"]) == b"png-bytes"


@pytest.mark.asyncio
async def test_image_generator_accepts_provider_url_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeImages:
        async def generate(self, **_kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(
                data=[SimpleNamespace(b64_json=None, url="https://images.example.test/image.png")],
            )

    class FakeOpenAIClient:
        def __init__(self, *, api_key: str, timeout: float) -> None:
            assert api_key == "test-key"
            assert timeout == 150.0
            self.images = FakeImages()

        async def close(self) -> None:
            return None

    monkeypatch.setattr("src.agents.tools.image_generator.AsyncOpenAI", FakeOpenAIClient)
    artifact = await generate_image(
        "A violet nebula",
        Settings(_env_file=None, openai_api_key="test-key"),
    )

    assert artifact["file_url"] == "https://images.example.test/image.png"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "message"),
    [(400, "Invalid model"), (403, "Forbidden"), (429, "Rate limit exceeded")],
)
async def test_image_generator_preserves_openai_status_error(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
    message: str,
) -> None:
    class FakeImages:
        async def generate(self, **_kwargs: object) -> SimpleNamespace:
            request = httpx.Request("POST", "https://api.openai.com/v1/images/generations")
            response = httpx.Response(status_code=status_code, request=request)
            raise APIStatusError(message, response=response, body={"message": message})

    class FakeOpenAIClient:
        def __init__(self, *, api_key: str, timeout: float) -> None:
            assert api_key == "test-key"
            assert timeout == 150.0
            self.images = FakeImages()

        async def close(self) -> None:
            return None

    monkeypatch.setattr("src.agents.tools.image_generator.AsyncOpenAI", FakeOpenAIClient)

    error_pattern = f"OpenAI image generation failed \\({status_code}\\)"
    with pytest.raises(RuntimeError, match=error_pattern) as error:
        await generate_image(
            "A violet nebula",
            Settings(_env_file=None, openai_api_key="test-key"),
        )
    assert message in str(error.value)


@pytest.mark.asyncio
async def test_creator_surfaces_openai_image_error_to_chat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeStructuredModel:
        async def ainvoke(self, *_args: object, **_kwargs: object) -> GeneratedContent:
            return GeneratedContent(output_type="image", prompt="People in 1820")

    class FakeModel:
        def with_structured_output(self, _schema: object) -> FakeStructuredModel:
            return FakeStructuredModel()

    async def fail_image_generation(*_args: object, **_kwargs: object) -> dict[str, str]:
        raise ImageGenerationError("OpenAI image generation failed (403): Org not verified.")

    monkeypatch.setattr(
        "src.agents.specialists.creator_agent.ModelRouter.get_llm_with_fallbacks",
        lambda _self, transform=None, **_kwargs: (
            transform(FakeModel()) if transform else FakeModel()
        ),
    )
    monkeypatch.setattr(
        "src.agents.specialists.creator_agent.generate_image",
        fail_image_generation,
    )
    creator = create_creator_agent(Settings(_env_file=None, mock_mode=False))

    result = await creator(
        {
            "task": "Create an image of people in 1820",
            "allowed_agents": ["creator_agent"],
            "messages": [],
        },
        {},
    )

    assert result["messages"][-1].content == (
        "OpenAI image generation failed (403): Org not verified."
    )
    assert all(message.type != "tool" for message in result["messages"])


@pytest.mark.asyncio
async def test_e2b_sandbox_and_code_execution_have_long_timeouts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeSandbox:
        @classmethod
        async def create(cls, **kwargs: object):
            captured["create"] = kwargs
            return cls()

        async def run_code(self, code: str, **kwargs: object) -> SimpleNamespace:
            captured["run_code"] = kwargs
            assert "required_modules" in code
            assert "pptx_skill.py" in code
            return SimpleNamespace(
                logs=SimpleNamespace(stdout=[], stderr=[]),
                error=None,
                results=[],
            )

        async def kill(self) -> None:
            captured["killed"] = True

    monkeypatch.setattr("src.agents.tools.code_interpreter.AsyncSandbox", FakeSandbox)
    monkeypatch.setattr(
        "src.agents.tools.code_interpreter.get_settings",
        lambda: Settings(
            _env_file=None,
            e2b_api_key="test-key",
            e2b_template="test-template",
        ),
    )

    result = json.loads(await execute_python("print('video')"))

    assert captured["create"]["timeout"] == 900
    assert captured["create"]["template"] == "test-template"
    assert captured["run_code"]["timeout"] == 840
    assert captured["run_code"]["request_timeout"] == 860
    assert captured["killed"] is True
    assert result["error"] is None


@pytest.mark.asyncio
async def test_presentation_generation_creates_an_image_for_each_slide_and_passes_assets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    encoded_image = base64.b64encode(b"generated-image").decode("ascii")
    image_prompts: list[str] = []
    captured: dict[str, object] = {}

    async def fake_generate_image(
        prompt: str,
        _settings: Settings,
        *,
        public_user: bool = False,
        public_pro: bool = False,
        redis_client: object | None = None,
        rate_limit_key: str = "",
    ) -> dict[str, str]:
        assert public_user is False
        assert public_pro is False
        assert redis_client is None
        assert rate_limit_key == ""
        image_prompts.append(prompt)
        return {"filename": "generated-image.png", "data_base64": encoded_image}

    async def fake_execute_python(
        code: str,
        *,
        image_assets: list[dict[str, str]],
    ) -> str:
        captured["code"] = code
        captured["image_assets"] = image_assets
        return json.dumps(
            {
                "error": None,
                "artifacts": [
                    {
                        "filename": "generated-presentation.pptx",
                        "mime_type": (
                            "application/vnd.openxmlformats-officedocument.presentationml.presentation"
                        ),
                        "data_base64": base64.b64encode(b"pptx").decode("ascii"),
                    }
                ],
            }
        )

    monkeypatch.setattr(
        "src.agents.specialists.creator_agent.generate_image",
        fake_generate_image,
    )
    monkeypatch.setattr(
        "src.agents.specialists.creator_agent.execute_python",
        fake_execute_python,
    )

    slides = [
        PresentationSlide(
            title=f"Slide {index}",
            bullets=["Key point one", "Key point two"],
            image_prompt=f"An educational digestive system illustration for slide {index}",
        )
        for index in range(1, 4)
    ]
    artifacts = await _create_artifacts(
        GeneratedContent(output_type="presentation", slides=slides),
        Settings(_env_file=None, openai_api_key="test-key"),
    )

    assert len(image_prompts) == 3
    assets = captured["image_assets"]
    assert isinstance(assets, list)
    assert [asset["filename"] for asset in assets] == [
        "slide-01.png",
        "slide-02.png",
        "slide-03.png",
    ]
    assert "create_rich_pptx" in captured["code"]
    assert len(artifacts) == 1
    assert artifacts[0]["filename"] == "generated-presentation.pptx"


@pytest.mark.asyncio
async def test_music_artifact_generation_calls_replicate_musicgen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_generate_music(
        prompt: str,
        duration: int,
        _settings: Settings,
    ) -> dict[str, str]:
        assert prompt == "A mellow lo-fi beat"
        assert duration == 10
        return {
            "filename": "generated-music.mp3",
            "mime_type": "audio/mpeg",
            "file_type": "audio/mpeg",
            "data_base64": base64.b64encode(b"mp3").decode("ascii"),
        }

    monkeypatch.setattr(
        "src.agents.specialists.creator_agent.generate_music",
        fake_generate_music,
    )
    artifacts = await _create_artifacts(
        GeneratedContent(output_type="music", prompt="A mellow lo-fi beat", duration=10),
        Settings(_env_file=None, replicate_api_token="replicate-test"),
    )

    assert len(artifacts) == 1
    assert artifacts[0]["mime_type"] == "audio/mpeg"


def test_sandbox_bootstrap_writes_generated_image_and_pptx_skill() -> None:
    encoded = base64.b64encode(b"image-bytes").decode("ascii")

    bootstrap = _build_sandbox_bootstrap(
        [{"filename": "slide-01.png", "data_base64": encoded}]
    )

    assert "pptx_skill.py" in bootstrap
    assert "slide-01.png" in bootstrap
    assert encoded in bootstrap


def test_rich_pptx_helper_creates_16_by_9_slides_with_embedded_images(
    tmp_path: Path,
) -> None:
    image_path = tmp_path / "digestive-system.png"
    Image.new("RGB", (640, 480), color=(120, 45, 180)).save(image_path)
    output_path = tmp_path / "digestive-system.pptx"

    create_rich_pptx(
        [
            {
                "title": "The Digestive System",
                "bullets": ["Digestion begins in the mouth", "Nutrients are absorbed"],
                "image_path": str(image_path),
            }
        ],
        output_path,
    )

    presentation = Presentation(output_path)
    assert presentation.slide_width == Inches(13.333)
    assert presentation.slide_height == Inches(7.5)
    assert len(presentation.slides) == 1
    slide = presentation.slides[0]
    assert sum(shape.shape_type == MSO_SHAPE_TYPE.PICTURE for shape in slide.shapes) == 1
    assert any(
        shape.has_text_frame and "The Digestive System" in shape.text
        for shape in slide.shapes
    )
    bullet_shape = next(
        shape
        for shape in slide.shapes
        if shape.has_text_frame and "Digestion begins in the mouth" in shape.text
    )
    bullet_element = bullet_shape.text_frame.paragraphs[0]._p.pPr.find(qn("a:buChar"))
    assert bullet_element is not None


@pytest.mark.asyncio
async def test_e2b_timeout_returns_clear_content_timeout_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class TimeoutSandbox:
        @classmethod
        async def create(cls, **_kwargs: object):
            return cls()

        async def run_code(self, _code: str, **_kwargs: object) -> SimpleNamespace:
            raise TimeoutError("sandbox timed out")

        async def kill(self) -> None:
            return None

    monkeypatch.setattr("src.agents.tools.code_interpreter.AsyncSandbox", TimeoutSandbox)
    monkeypatch.setattr(
        "src.agents.tools.code_interpreter.get_settings",
        lambda: Settings(_env_file=None, e2b_api_key="test-key"),
    )

    result = json.loads(await execute_python("render_video()"))

    assert result["error"].startswith("The content sandbox timed out.")
    assert "detailed outline or script instead" in result["error"]
