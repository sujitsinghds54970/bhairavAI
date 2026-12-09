import asyncio
import base64
import json
import mimetypes
import re
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Any

from e2b import SandboxNotRunningException
from e2b import TimeoutException as E2BTimeoutException
from e2b_code_interpreter import AsyncSandbox

from src.core.config import get_settings
from src.core.logging import get_logger

MAX_CODE_LENGTH = 20_000
MAX_ARTIFACT_BYTES = 2_000_000
MAX_ARTIFACTS = 5
MAX_INPUT_ASSETS = 10
MAX_INPUT_ASSET_BYTES = 20_000_000
ARTIFACT_MARKER = "__BHAIRAV_ARTIFACT__"
ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".pdf", ".pptx", ".mp4", ".txt", ".eml"}
PPTX_SKILL_PATH = Path(__file__).resolve().parents[2] / "agents" / "skills" / "pptx_skill.py"
SAFE_ASSET_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\.(?:png|jpg|jpeg)\Z")
logger = get_logger(__name__)
SANDBOX_START_ATTEMPTS = 3
SANDBOX_START_RETRY_DELAY_SECONDS = 1.0


class SandboxStartError(RuntimeError):
    pass


async def _create_sandbox_with_retry(
    *,
    template: str,
    api_key: str,
) -> AsyncSandbox:
    for attempt in range(SANDBOX_START_ATTEMPTS):
        try:
            return await AsyncSandbox.create(
                template=template,
                api_key=api_key,
                timeout=900,
                allow_internet_access=False,
            )
        except (SandboxNotRunningException, E2BTimeoutException, TimeoutError) as exc:
            logger.warning(
                "e2b_sandbox_start_attempt_failed",
                attempt=attempt + 1,
                attempts=SANDBOX_START_ATTEMPTS,
                error_type=type(exc).__name__,
            )
            if attempt + 1 == SANDBOX_START_ATTEMPTS:
                raise SandboxStartError(
                    "E2B sandbox failed to start after three attempts."
                ) from exc
            await asyncio.sleep(SANDBOX_START_RETRY_DELAY_SECONDS * (2**attempt))
    raise RuntimeError("Sandbox startup retry loop exited unexpectedly.")


def _build_sandbox_bootstrap(
    image_assets: Sequence[dict[str, str]],
) -> str:
    if len(image_assets) > MAX_INPUT_ASSETS:
        raise ValueError(f"No more than {MAX_INPUT_ASSETS} generated images can be attached.")

    encoded_assets: list[dict[str, str]] = []
    total_bytes = 0
    for asset in image_assets:
        filename = PurePosixPath(asset.get("filename", "")).name
        encoded_data = asset.get("data_base64", "")
        if not SAFE_ASSET_NAME.fullmatch(filename):
            raise ValueError("Generated image filenames must be safe PNG or JPEG names.")
        if filename in {item["filename"] for item in encoded_assets}:
            raise ValueError(f"Generated image filename is duplicated: {filename}")
        try:
            image_data = base64.b64decode(encoded_data, validate=True)
        except ValueError as exc:
            raise ValueError(f"Generated image {filename} has invalid base64 data.") from exc
        total_bytes += len(image_data)
        if not image_data or total_bytes > MAX_INPUT_ASSET_BYTES:
            raise ValueError("Generated images exceed the sandbox asset size limit.")
        encoded_assets.append({"filename": filename, "data_base64": encoded_data})

    skill_source = PPTX_SKILL_PATH.read_text(encoding="utf-8")
    asset_payload = json.dumps(encoded_assets, ensure_ascii=True)
    helper_payload = json.dumps(skill_source, ensure_ascii=True)
    return f"""
import base64 as _bhairav_base64
import json as _bhairav_json
import sys as _bhairav_sys
from pathlib import Path as _BhairavPath
_bhairav_skill_dir = _BhairavPath('/tmp/bhairav_skills')
_bhairav_skill_dir.mkdir(parents=True, exist_ok=True)
(_bhairav_skill_dir / 'pptx_skill.py').write_text({helper_payload}, encoding='utf-8')
if str(_bhairav_skill_dir) not in _bhairav_sys.path:
    _bhairav_sys.path.insert(0, str(_bhairav_skill_dir))
_bhairav_image_dir = _BhairavPath('/tmp/bhairav_generated_images')
_bhairav_image_dir.mkdir(parents=True, exist_ok=True)
for _bhairav_asset in _bhairav_json.loads({json.dumps(asset_payload)}):
    (_bhairav_image_dir / _bhairav_asset['filename']).write_bytes(
        _bhairav_base64.b64decode(_bhairav_asset['data_base64'], validate=True)
    )
"""


async def execute_python(
    code: str,
    image_assets: Sequence[dict[str, str]] | None = None,
) -> str:
    """Run generated Python in a temporary E2B sandbox and return bounded output/artifacts."""
    if not code.strip() or len(code) > MAX_CODE_LENGTH:
        raise ValueError(f"Code must contain 1 to {MAX_CODE_LENGTH} characters")
    sandbox_bootstrap = _build_sandbox_bootstrap(image_assets or [])
    api_key = get_settings().e2b_api_key
    if not api_key:
        raise RuntimeError("Code execution is unavailable; configure E2B_API_KEY.")
    settings = get_settings()

    collector = f"""
import base64, json, mimetypes
from pathlib import Path
allowed = {sorted(ALLOWED_EXTENSIONS)!r}
seen = set()
count = 0
for root in (Path.cwd(), Path('/tmp')):
    if not root.exists():
        continue
    for path in root.rglob('*'):
        if count >= {MAX_ARTIFACTS}:
            break
        if not path.is_file() or path.suffix.lower() not in allowed or path in seen:
            continue
        seen.add(path)
        try:
            if path.stat().st_size > {MAX_ARTIFACT_BYTES}:
                continue
            data = path.read_bytes()
        except OSError:
            continue
        if not data or len(data) > {MAX_ARTIFACT_BYTES}:
            continue
        item = {{
            'filename': path.name,
            'mime_type': mimetypes.guess_type(path.name)[0] or 'application/octet-stream',
            'data_base64': base64.b64encode(data).decode('ascii'),
        }}
        print({ARTIFACT_MARKER!r} + json.dumps(item, separators=(',', ':')))
        count += 1
"""
    sandbox: AsyncSandbox | None = None
    try:
        sandbox = await _create_sandbox_with_retry(
            template=settings.e2b_template,
            api_key=api_key,
        )
        preflight = """
import importlib.util, shutil
required_modules = {
    'manim': 'manim',
    'moviepy': 'moviepy',
    'python-pptx': 'pptx',
    'matplotlib': 'matplotlib',
    'pandas': 'pandas',
    'plotly': 'plotly',
    'duckdb': 'duckdb',
    'openpyxl': 'openpyxl',
}
missing = [name for name, module in required_modules.items()
           if importlib.util.find_spec(module) is None]
if shutil.which('ffmpeg') is None:
    missing.append('ffmpeg')
if missing:
    raise RuntimeError('Content template is missing dependencies: ' + ', '.join(missing))
"""
        execution = await sandbox.run_code(
            f"{preflight}\n{sandbox_bootstrap}\n{code}\n\n{collector}",
            timeout=840,
            request_timeout=860,
        )
        stdout: list[str] = []
        artifacts: list[dict[str, Any]] = []
        for line in execution.logs.stdout:
            for output_line in line.splitlines():
                if output_line.startswith(ARTIFACT_MARKER):
                    artifact = json.loads(output_line[len(ARTIFACT_MARKER) :])
                    if not isinstance(artifact, dict):
                        continue
                    filename = PurePosixPath(str(artifact.get("filename", ""))).name
                    extension = PurePosixPath(filename).suffix.lower()
                    encoded_data = artifact.get("data_base64")
                    if extension not in ALLOWED_EXTENSIONS or not isinstance(encoded_data, str):
                        continue
                    try:
                        decoded_data = base64.b64decode(encoded_data, validate=True)
                    except ValueError:
                        continue
                    if not decoded_data or len(decoded_data) > MAX_ARTIFACT_BYTES:
                        continue
                    artifacts.append(
                        {
                            "filename": filename,
                            "mime_type": mimetypes.guess_type(filename)[0]
                            or "application/octet-stream",
                            "data_base64": encoded_data,
                        }
                    )
                elif output_line:
                    stdout.append(output_line + "\n")
        stderr = list(execution.logs.stderr)
        execution_error = None
        if execution.error is not None:
            execution_error = str(execution.error)[:2_000]
            stderr.append(execution_error)
        for result in execution.results:
            if result.png and len(result.png) <= MAX_ARTIFACT_BYTES * 4 // 3 and not artifacts:
                artifacts.append(
                    {
                        "filename": "generated-plot.png",
                        "mime_type": "image/png",
                        "data_base64": result.png,
                    }
                )
        unique_artifacts: list[dict[str, Any]] = []
        seen_names: set[str] = set()
        for artifact in artifacts:
            filename = PurePosixPath(str(artifact["filename"])).name[:120]
            if filename in seen_names:
                continue
            seen_names.add(filename)
            artifact["filename"] = filename
            unique_artifacts.append(artifact)
        return json.dumps(
            {
                "stdout": "".join(stdout)[:8_000],
                "stderr": "".join(stderr)[:8_000],
                "artifacts": unique_artifacts[:MAX_ARTIFACTS],
                "error": execution_error,
            },
            ensure_ascii=True,
        )
    except Exception as exc:
        logger.exception(
            "e2b_content_execution_failed",
            error_type=type(exc).__name__,
            template=settings.e2b_template,
        )
        is_timeout = (
            isinstance(exc, TimeoutError | asyncio.TimeoutError) or "timeout" in str(exc).lower()
        )
        return json.dumps(
            {
                "stdout": "",
                "stderr": "",
                "artifacts": [],
                "error": (
                    "E2B sandbox failed to start after three attempts."
                    if isinstance(exc, SandboxStartError)
                    else "The content sandbox timed out. Presentation or video generation is "
                    "temporarily unavailable; try fewer slides or a shorter clip, or request "
                    "a detailed outline or script instead."
                    if is_timeout
                    else (
                        "The content sandbox is unavailable or missing required packages. "
                        "Please try again later or request a detailed script instead."
                    )
                ),
                "fallback_script_required": isinstance(exc, SandboxStartError),
            },
            ensure_ascii=True,
        )
    finally:
        if sandbox is not None:
            try:
                await sandbox.kill()
            except Exception:
                logger.warning("e2b_sandbox_cleanup_failed", template=settings.e2b_template)
