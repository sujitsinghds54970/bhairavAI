import json
import math
import wave
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, Response, UploadFile
from fastapi.testclient import TestClient
from passlib.context import CryptContext
from pydub import AudioSegment
from starlette.datastructures import Headers

from src.api.v1.routes import auth as auth_routes
from src.api.v1.routes.auth import _read_audio
from src.core.config import Settings
from src.core.exceptions import AuthenticationError, register_exception_handlers
from src.core.rbac import UserRole
from src.main import _start_voice_model_warmup
from src.services import auth_service, voice_service
from src.services.voice_service import (
    VoiceBiometricsService,
    cosine_similarity,
    decrypt_embedding,
    encrypt_embedding,
    normalize_passphrase,
)


def test_local_web_origins_include_fallback_dev_ports() -> None:
    settings = Settings(_env_file=None)

    assert "http://localhost:3000" in settings.cors_origin_list
    assert "http://localhost:3002" in settings.cors_origin_list
    assert "http://127.0.0.1:3002" in settings.cors_origin_list
    assert "http://localhost:3002" in settings.webauthn_origin_candidates


def test_cors_origins_accept_json_lists_and_csv() -> None:
    json_settings = Settings(
        _env_file=None,
        cors_origins='["https://bhairavai.in", "https://www.bhairavai.in"]',
    )
    csv_settings = Settings(
        _env_file=None,
        cors_origins="https://example.test,https://www.example.test",
    )

    assert json_settings.cors_origin_list[:2] == [
        "https://bhairavai.in",
        "https://www.bhairavai.in",
    ]
    assert csv_settings.cors_origin_list[:2] == [
        "https://example.test",
        "https://www.example.test",
    ]


@pytest.mark.parametrize(
    ("path", "role", "is_superuser"),
    [
        ("/api/v1/auth/login", UserRole.MEMBER, False),
        ("/api/v1/auth/public-login", UserRole.OWNER, True),
    ],
)
def test_login_routes_reject_roles_for_the_other_login_flow(
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    role: UserRole,
    is_superuser: bool,
) -> None:
    async def return_user(*_args: object, **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(
            id="user-id",
            email="user@example.test",
            role=role,
            is_superuser=is_superuser,
        )

    async def fail_if_token_issued(*_args: object, **_kwargs: object) -> None:
        pytest.fail("A user from the other login flow must not receive a token.")

    monkeypatch.setattr(auth_routes, "verify_user_password", return_user)
    monkeypatch.setattr(auth_routes, "verify_public_user_password", return_user)
    monkeypatch.setattr(auth_routes, "_issue_access_token", fail_if_token_issued)
    app = FastAPI()
    app.state.settings = Settings(_env_file=None)
    app.state.session_factory = object()
    app.state.limiter = auth_routes.limiter
    app.include_router(auth_routes.router, prefix="/api/v1/auth")
    register_exception_handlers(app)

    with TestClient(app) as client:
        response = client.post(
            path,
            headers={"Origin": "http://localhost:3000"},
            json={"email": "user@example.test", "master_password": "not-a-real-password"},
        )

    assert response.status_code == 401


def test_owner_password_login_uses_owner_role_not_legacy_superuser_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def return_owner(*_args: object, **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(
            id="owner-id",
            email="owner@example.test",
            role=UserRole.OWNER,
            is_superuser=False,
        )

    issued: list[str] = []

    async def issue_token(*_args: object, **kwargs: object) -> None:
        issued.append(kwargs["auth_method"])

    monkeypatch.setattr(auth_routes, "verify_user_password", return_owner)
    monkeypatch.setattr(auth_routes, "_issue_access_token", issue_token)
    app = FastAPI()
    app.state.settings = Settings(_env_file=None)
    app.state.session_factory = object()
    app.state.limiter = auth_routes.limiter
    app.include_router(auth_routes.router, prefix="/api/v1/auth")
    register_exception_handlers(app)

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auth/login",
            headers={"Origin": "http://localhost:3000"},
            json={"email": "owner@example.test", "master_password": "correct-password"},
        )

    assert response.status_code == 200
    assert issued == ["password"]


def test_public_signup_accepts_username_and_sets_auth_cookie(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def register_public_member(*_args: object, **kwargs: object) -> SimpleNamespace:
        assert kwargs["full_name"] == "Public User"
        assert kwargs["email"] == "public@example.test"
        assert kwargs["username"] == "public_user"
        return SimpleNamespace(id="user-id")

    async def issue_access_token(
        _request: object,
        response: Response,
        *_args: object,
        **_kwargs: object,
    ) -> None:
        response.set_cookie("bhairav_access_token", "signed-test-token", httponly=True)

    monkeypatch.setattr(auth_routes, "register_public_member", register_public_member)
    monkeypatch.setattr(auth_routes, "_issue_access_token", issue_access_token)
    app = FastAPI()
    app.state.settings = Settings(_env_file=None)
    app.state.session_factory = object()
    app.state.limiter = auth_routes.limiter
    app.include_router(auth_routes.router, prefix="/api/v1/auth")

    with TestClient(app, client=("192.0.2.101", 1234)) as client:
        response = client.post(
            "/api/v1/auth/signup",
            headers={"Origin": "http://localhost:3000"},
            json={
                "full_name": "Public User",
                "email": "public@example.test",
                "username": "public_user",
                "password": "a-strong-password",
            },
        )

    assert response.status_code == 201
    assert response.json() == {"status": "authenticated", "is_saas_admin": False}
    assert "httponly" in response.headers["set-cookie"].lower()


def test_public_login_accepts_username_identifier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def return_member(*_args: object, **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(
            id="member-id",
            role=UserRole.MEMBER,
            is_superuser=False,
        )

    async def issue_access_token(
        _request: object,
        response: Response,
        *_args: object,
        **_kwargs: object,
    ) -> None:
        response.set_cookie("bhairav_access_token", "signed-test-token", httponly=True)

    monkeypatch.setattr(auth_routes, "verify_public_user_password", return_member)
    monkeypatch.setattr(auth_routes, "_issue_access_token", issue_access_token)
    app = FastAPI()
    app.state.settings = Settings(_env_file=None)
    app.state.session_factory = object()
    app.state.limiter = auth_routes.limiter
    app.include_router(auth_routes.router, prefix="/api/v1/auth")

    with TestClient(app, client=("192.0.2.102", 1234)) as client:
        response = client.post(
            "/api/v1/auth/public-login",
            headers={"Origin": "http://localhost:3000"},
            json={"identifier": "public_user", "password": "a-strong-password"},
        )

    assert response.status_code == 200
    assert response.json() == {"status": "authenticated", "is_saas_admin": False}
    assert "httponly" in response.headers["set-cookie"].lower()


@pytest.mark.asyncio
async def test_password_auth_converts_database_role_to_enum(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id = uuid4()
    tenant_id = uuid4()
    row = {
        "id": user_id,
        "email": "owner@example.test",
        "full_name": "Owner",
        "password_hash": "argon2-hash",
        "tenant_id": tenant_id,
        "is_active": True,
        "is_superuser": True,
        "role": "OWNER",
    }

    class FakeResult:
        def mappings(self) -> list[dict[str, object]]:
            return [row]

    class FakeSession:
        async def __aenter__(self) -> "FakeSession":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def execute(self, *_args: object, **_kwargs: object) -> FakeResult:
            return FakeResult()

    async def accept_password(*_args: object) -> bool:
        return True

    monkeypatch.setattr(auth_service, "verify_password", accept_password)

    user = await auth_service.verify_user_password(
        lambda: FakeSession(),  # type: ignore[arg-type]
        "owner@example.test",
        "correct-password",
    )

    assert user.role is UserRole.OWNER


def test_owner_profile_and_split_passkey_routes_are_registered() -> None:
    from src.api.v1.routes import owner as owner_routes

    auth_paths = {route.path for route in auth_routes.router.routes}
    owner_paths = {route.path for route in owner_routes.router.routes}
    assert {
        "/passkey/register/options",
        "/passkey/register/verify",
        "/passkey/login/options",
        "/passkey/login/verify",
    } <= auth_paths
    assert {"/profile", "/password"} <= owner_paths


def test_split_passkey_login_flow_consumes_its_scoped_challenge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.api.dependencies import get_current_tenant_user

    owner_id = uuid4()

    class FakeRedis:
        def __init__(self) -> None:
            self.values: dict[str, str] = {}

        async def set(self, key: str, value: str, *, ex: int) -> None:
            del ex
            self.values[key] = value

        async def getdel(self, key: str) -> str | None:
            return self.values.pop(key, None)

    class FakeSession:
        async def __aenter__(self) -> "FakeSession":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

    async def create_options(*_args: object, **_kwargs: object) -> tuple[str, str]:
        return (
            json.dumps({"allowCredentials": [{"type": "public-key", "id": "credential"}]}),
            "challenge",
        )

    async def verify_credential(*_args: object, **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(
            id=owner_id,
            email="owner@example.test",
            role=UserRole.OWNER,
            is_superuser=False,
        )

    issued: list[object] = []

    async def issue_token(*_args: object, **kwargs: object) -> None:
        issued.append(kwargs.get("auth_method"))

    monkeypatch.setattr(auth_routes, "create_authentication_options", create_options)
    monkeypatch.setattr(auth_routes, "verify_authentication", verify_credential)
    monkeypatch.setattr(auth_routes, "_issue_access_token", issue_token)
    app = FastAPI()
    app.state.settings = Settings(_env_file=None, cors_origins="https://testserver")
    app.state.session_factory = lambda: FakeSession()
    app.state.redis = FakeRedis()
    app.state.limiter = auth_routes.limiter
    app.dependency_overrides[get_current_tenant_user] = lambda: owner_id
    app.include_router(auth_routes.router, prefix="/api/v1/auth")
    register_exception_handlers(app)

    with TestClient(app, base_url="https://testserver") as client:
        options = client.post(
            "/api/v1/auth/passkey/login/options",
            headers={"Origin": "https://testserver"},
        )
        verification = client.post(
            "/api/v1/auth/passkey/login/verify",
            headers={"Origin": "https://testserver"},
            json={"credential": {"id": "credential"}},
        )

    assert options.status_code == 200
    assert "Path=/api/v1/auth/passkey" in options.headers["set-cookie"]
    assert verification.status_code == 200
    assert verification.json()["stage"] == "authenticated"
    assert issued == ["passkey"]


@pytest.mark.asyncio
async def test_voice_model_warmup_can_be_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail_if_started(_: Settings) -> bool:
        pytest.fail("Voice-model warmup should not start when disabled")

    monkeypatch.setattr("src.main._warm_voice_models", fail_if_started)

    assert _start_voice_model_warmup(
        Settings(_env_file=None, voice_model_warmup=False)
    ) is None


def test_voice_embedding_is_encrypted_and_bound_to_secret() -> None:
    settings = Settings(
        jwt_secret="test-jwt-secret-that-is-long-enough-123",
        voice_profile_encryption_key="test-voice-profile-key-that-is-long-enough",
    )
    embedding = [1.0, -0.5, 0.25]

    encrypted = encrypt_embedding(embedding, settings)

    assert embedding != pytest.approx([0.0, 0.0, 0.0])
    assert b"1.0" not in encrypted
    assert decrypt_embedding(encrypted, settings) == embedding

    other_settings = settings.model_copy(
        update={"voice_profile_encryption_key": "different-key-that-is-long-enough"}
    )
    with pytest.raises(RuntimeError, match="could not be decrypted"):
        decrypt_embedding(encrypted, other_settings)


def test_cosine_similarity_and_passphrase_normalization() -> None:
    assert cosine_similarity([1.0, 0.0], [0.8, 0.6]) == pytest.approx(0.8)
    assert normalize_passphrase("  Keep, MY Voice! Safe. ") == "keep my voice safe"

    with pytest.raises(ValueError, match="finite"):
        cosine_similarity([math.nan], [1.0])


@pytest.mark.asyncio
async def test_voice_enrollment_accepts_fuzzy_transcription(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        voice_service.VoiceBiometricsService,
        "_analyze",
        staticmethod(lambda _audio: ("wake up bhairav lets get to work", [0.2, 0.8])),
    )
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        environment="production",
        jwt_secret="test-jwt-secret-that-is-long-enough-123",
        voice_profile_encryption_key="test-voice-profile-key-that-is-long-enough",
    )

    embedding = await VoiceBiometricsService().enroll(
        b"audio",
        "Wake up Bhairav lets get to the work",
        settings=settings,
    )

    assert embedding == [0.2, 0.8]


@pytest.mark.asyncio
async def test_voice_enrollment_rejects_transcription_below_fuzzy_threshold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        voice_service.VoiceBiometricsService,
        "_analyze",
        staticmethod(lambda _audio: ("completely different words", [0.2, 0.8])),
    )
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        environment="production",
        jwt_secret="test-jwt-secret-that-is-long-enough-123",
        voice_profile_encryption_key="test-voice-profile-key-that-is-long-enough",
    )

    with pytest.raises(AuthenticationError, match="did not match"):
        await VoiceBiometricsService().enroll(
            b"audio",
            "Wake up Bhairav lets get to the work",
            settings=settings,
        )


@pytest.mark.asyncio
async def test_voice_enrollment_skips_stt_but_extracts_real_embedding_in_development(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_if_analyzed(_audio: bytes) -> tuple[str, list[float]]:
        raise AssertionError("development enrollment should bypass STT")

    monkeypatch.setattr(
        voice_service.VoiceBiometricsService,
        "_analyze",
        staticmethod(fail_if_analyzed),
    )
    monkeypatch.setattr(
        voice_service.VoiceBiometricsService,
        "_extract_audio_embedding",
        staticmethod(lambda _audio: [0.2, 0.8]),
    )
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        environment="development",
        jwt_secret="test-jwt-secret-that-is-long-enough-123",
        voice_profile_encryption_key="test-voice-profile-key-that-is-long-enough",
    )

    embedding = await VoiceBiometricsService().enroll(
        b"audio",
        "Wake up Bhairav lets get to the work",
        settings=settings,
    )

    assert embedding == [0.2, 0.8]


def test_prepare_waveform_accepts_browser_pcm_wav() -> None:
    recording = BytesIO()
    with wave.open(recording, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16_000)
        wav.writeframes(b"\x00\x00" * 32_000)

    waveform, torch = voice_service._prepare_waveform(recording.getvalue())

    assert waveform.shape == (32_000,)
    assert waveform.dtype == torch.float32


@pytest.mark.asyncio
async def test_read_audio_normalizes_upload_to_mono_16khz_wav() -> None:
    recording = BytesIO()
    AudioSegment.silent(duration=3_000, frame_rate=44_100).set_channels(2).export(
        recording,
        format="wav",
    )
    upload = UploadFile(
        filename="voice.wav",
        file=BytesIO(recording.getvalue()),
        headers=Headers({"content-type": "audio/wav"}),
    )

    normalized = await _read_audio(upload)

    with wave.open(BytesIO(normalized), "rb") as wav:
        assert wav.getnchannels() == 1
        assert wav.getframerate() == 16_000
        assert wav.getsampwidth() == 2
        assert wav.getnframes() == 48_000


@pytest.mark.asyncio
async def test_owner_setup_rejects_missing_voice_embedding() -> None:
    with pytest.raises(ValueError, match="valid voice embedding"):
        auth_service._validate_voice_embedding([])


@pytest.mark.asyncio
async def test_voice_verification_requires_similarity_above_threshold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_analyze(audio: bytes) -> tuple[str, list[float]]:
        assert audio == b"audio"
        return "Keep, my voice safe today.", [0.8, 0.6]

    monkeypatch.setattr(
        voice_service.VoiceBiometricsService,
        "_analyze",
        staticmethod(fake_analyze),
    )
    passphrase_hash = CryptContext(schemes=["argon2"]).hash("keep my voice safe")
    service = VoiceBiometricsService()

    accepted, similarity = await service.verify(
        b"audio",
        "keep my voice safe",
        expected_embedding=[1.0, 0.0],
        passphrase_hash=passphrase_hash,
        similarity_threshold=0.75,
    )
    rejected, _ = await service.verify(
        b"audio",
        "keep my voice safe",
        expected_embedding=[1.0, 0.0],
        passphrase_hash=passphrase_hash,
        similarity_threshold=0.8,
    )

    assert accepted
    assert similarity == pytest.approx(0.8)
    assert not rejected


@pytest.mark.asyncio
async def test_voice_model_warmup_loads_both_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loaded: list[str] = []

    monkeypatch.setattr(voice_service, "_load_transcriber", lambda: loaded.append("asr"))
    monkeypatch.setattr(
        voice_service,
        "_load_speaker_encoder",
        lambda: loaded.append("speaker"),
    )

    await VoiceBiometricsService().warmup()

    assert loaded == ["speaker", "asr"]
