import asyncio
import base64
import hashlib
import json
import math
import re
import unicodedata
import wave
from difflib import SequenceMatcher
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Any

import numpy as np
from cryptography.fernet import Fernet, InvalidToken

from src.core.config import Settings, get_settings
from src.core.exceptions import AuthenticationError
from src.core.logging import get_logger

ENCODER_NAME = "speechbrain/spkrec-ecapa-voxceleb"
MOCK_ENCODER_NAME = "mock/development"
ENROLLMENT_TRANSCRIPT_THRESHOLD = 0.6
SAMPLE_RATE = 16_000
MAX_AUDIO_SECONDS = 20
_NON_WORD = re.compile(r"[^\w\s]", re.UNICODE)
_MULTI_SPACE = re.compile(r"\s+")
logger = get_logger(__name__)


def is_mock_voice_enrollment(settings: Settings) -> bool:
    return settings.mock_mode or settings.environment.casefold() == "development"


def normalize_passphrase(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return _MULTI_SPACE.sub(" ", _NON_WORD.sub("", normalized)).strip()


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or len(left) != len(right):
        raise ValueError("Voice embeddings must have the same non-zero dimension")
    if any(not math.isfinite(value) for value in [*left, *right]):
        raise ValueError("Voice embeddings must contain only finite values")
    dot_product = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        raise ValueError("Voice embedding must not be a zero vector")
    return dot_product / (left_norm * right_norm)


def _voice_fernet(settings: Settings) -> Fernet:
    secret = settings.voice_profile_encryption_key or settings.jwt_secret
    key_material = hashlib.sha256(
        b"bhairav/voice-profile/v1\x00" + secret.encode("utf-8")
    ).digest()
    return Fernet(base64.urlsafe_b64encode(key_material))


def encrypt_embedding(embedding: list[float], settings: Settings | None = None) -> bytes:
    active_settings = settings or get_settings()
    payload = json.dumps(embedding, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return _voice_fernet(active_settings).encrypt(payload)


def decrypt_embedding(
    ciphertext: bytes,
    settings: Settings | None = None,
) -> list[float]:
    active_settings = settings or get_settings()
    try:
        decoded = _voice_fernet(active_settings).decrypt(ciphertext)
        values: Any = json.loads(decoded)
    except (InvalidToken, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Stored voice profile could not be decrypted") from exc
    if (
        not isinstance(values, list)
        or not values
        or any(not isinstance(value, (int, float)) for value in values)
    ):
        raise RuntimeError("Stored voice profile has an invalid embedding")
    return [float(value) for value in values]


@lru_cache(maxsize=1)
def _load_speaker_encoder() -> Any:
    from speechbrain.inference.speaker import EncoderClassifier

    return EncoderClassifier.from_hparams(
        source=ENCODER_NAME,
        savedir=str(Path.home() / ".cache" / "bhairav" / "speechbrain-ecapa"),
        run_opts={"device": "cpu"},
    )


@lru_cache(maxsize=1)
def _load_transcriber() -> Any:
    import whisper

    return whisper.load_model(
        "base",
        device="cpu",
        download_root=str(Path.home() / ".cache" / "bhairav" / "whisper"),
    )


def _prepare_waveform(audio: bytes) -> tuple[Any, Any]:
    import torch
    import torchaudio

    try:
        with wave.open(BytesIO(audio), "rb") as recording:
            channels = recording.getnchannels()
            sample_width = recording.getsampwidth()
            sample_rate = recording.getframerate()
            frame_count = recording.getnframes()
            compression = recording.getcomptype()
            frames = recording.readframes(frame_count)
    except (EOFError, OSError, wave.Error) as exc:
        raise ValueError("Audio must be a valid WAV recording") from exc
    if compression != "NONE" or sample_width != 2:
        raise ValueError("Audio must be an uncompressed 16-bit PCM WAV recording")
    if not 1 <= channels <= 8 or not 8_000 <= sample_rate <= 192_000:
        raise ValueError("Audio WAV has an unsupported channel count or sample rate")
    if frame_count == 0 or len(frames) != frame_count * channels * sample_width:
        raise ValueError("Audio recording is empty or invalid")
    duration = frame_count / sample_rate
    if duration < 2 or duration > MAX_AUDIO_SECONDS:
        raise ValueError(f"Audio recording must be between 2 and {MAX_AUDIO_SECONDS} seconds")

    samples = np.frombuffer(frames, dtype="<i2").astype(np.float32)
    waveform = torch.from_numpy(samples.reshape(-1, channels).T.copy()) / 32768
    if waveform.shape[0] > 1:
        waveform = waveform.mean(dim=0, keepdim=True)
    if sample_rate != SAMPLE_RATE:
        waveform = torchaudio.functional.resample(waveform, sample_rate, SAMPLE_RATE)
    return waveform.squeeze(0).to(torch.float32), torch


def _transcribe(waveform: Any) -> str:
    transcriber = _load_transcriber()
    result = transcriber.transcribe(waveform.detach().cpu().numpy(), fp16=False)
    transcript = result.get("text") if isinstance(result, dict) else None
    if not isinstance(transcript, str):
        raise RuntimeError("Whisper returned an invalid transcription")
    return transcript


def _extract_embedding(waveform: Any) -> list[float]:
    encoder = _load_speaker_encoder()
    embedding = encoder.encode_batch(waveform.unsqueeze(0)).squeeze().detach().cpu().tolist()
    if not isinstance(embedding, list) or not embedding:
        raise RuntimeError("SpeechBrain returned an invalid voice embedding")
    return [float(value) for value in embedding]


class VoiceBiometricsService:
    async def warmup(self, *, include_transcriber: bool = True) -> None:
        await asyncio.to_thread(_load_speaker_encoder)
        if include_transcriber:
            await asyncio.to_thread(_load_transcriber)

    async def transcribe(self, audio: bytes) -> str:
        return await asyncio.to_thread(self._transcribe_audio, audio)

    async def enroll(
        self,
        audio: bytes,
        passphrase: str,
        *,
        settings: Settings | None = None,
    ) -> list[float]:
        normalized_passphrase = normalize_passphrase(passphrase)
        if len(normalized_passphrase.split()) < 4:
            raise ValueError("Voice passphrase must contain at least four words")
        active_settings = settings or get_settings()
        if is_mock_voice_enrollment(active_settings):
            logger.info(
                "voice_enrollment_transcription_skipped",
                environment=active_settings.environment,
            )
            embedding = await asyncio.to_thread(self._extract_audio_embedding, audio)
            _validate_embedding(embedding)
            return embedding

        transcript, embedding = await asyncio.to_thread(self._analyze, audio)
        normalized_transcript = normalize_passphrase(transcript)
        similarity = SequenceMatcher(
            None,
            normalized_passphrase,
            normalized_transcript,
        ).ratio()
        matched = similarity > ENROLLMENT_TRANSCRIPT_THRESHOLD
        logger.info(
            "voice_enrollment_transcription_checked",
            matched=matched,
            similarity=round(similarity, 3),
            transcript_length=len(normalized_transcript),
            expected_length=len(normalized_passphrase),
        )
        if not matched:
            raise AuthenticationError("The recording did not match the voice passphrase")
        return embedding

    async def verify(
        self,
        audio: bytes,
        passphrase: str,
        *,
        expected_embedding: list[float],
        passphrase_hash: str,
        similarity_threshold: float,
        user_id: str | None = None,
    ) -> tuple[bool, float]:
        from passlib.context import CryptContext

        normalized_passphrase = normalize_passphrase(passphrase)
        try:
            phrase_matches = CryptContext(
                schemes=["argon2"],
                deprecated="auto",
            ).verify(normalized_passphrase, passphrase_hash)
        except (TypeError, ValueError):
            phrase_matches = False
        if not phrase_matches:
            logger.info("owner_voice_verification", user_id=user_id, accepted=False)
            return False, 0.0

        transcript, embedding = await asyncio.to_thread(self._analyze, audio)
        normalized_transcript = normalize_passphrase(transcript)
        transcript_similarity = SequenceMatcher(
            None,
            normalized_passphrase,
            normalized_transcript,
        ).ratio()
        similarity = cosine_similarity(expected_embedding, embedding)
        accepted = (
            transcript_similarity > ENROLLMENT_TRANSCRIPT_THRESHOLD
            and similarity > similarity_threshold
        )
        logger.info(
            "owner_voice_verification",
            user_id=user_id,
            transcript_similarity=round(transcript_similarity, 3),
            speaker_similarity=round(similarity, 3),
            accepted=accepted,
        )
        return accepted, similarity

    @staticmethod
    def _analyze(audio: bytes) -> tuple[str, list[float]]:
        waveform, _ = _prepare_waveform(audio)
        transcript = _transcribe(waveform)
        embedding = _extract_embedding(waveform)
        return transcript, embedding

    @staticmethod
    def _extract_audio_embedding(audio: bytes) -> list[float]:
        waveform, _ = _prepare_waveform(audio)
        return _extract_embedding(waveform)

    @staticmethod
    def _transcribe_audio(audio: bytes) -> str:
        waveform, _ = _prepare_waveform(audio)
        return _transcribe(waveform)


def _validate_embedding(embedding: list[float]) -> None:
    if (
        not embedding
        or any(not math.isfinite(value) for value in embedding)
        or all(value == 0 for value in embedding)
    ):
        raise ValueError("Voice enrollment did not produce a valid voice embedding")


async def verify_owner_voice(
    audio_bytes: bytes,
    expected_text: str,
    user_id: str,
    *,
    expected_embedding: list[float],
    passphrase_hash: str,
    similarity_threshold: float,
) -> bool:
    accepted, _ = await VoiceBiometricsService().verify(
        audio_bytes,
        expected_text,
        expected_embedding=expected_embedding,
        passphrase_hash=passphrase_hash,
        similarity_threshold=similarity_threshold,
        user_id=user_id,
    )
    return accepted
