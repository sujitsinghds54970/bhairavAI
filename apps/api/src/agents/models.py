from collections.abc import Callable
from threading import Lock
from typing import Any

import httpx
from groq import APIStatusError as GroqAPIStatusError
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.runnables import Runnable
from langchain_groq import ChatGroq
from langchain_openai import ChatOpenAI
from openai import APIStatusError, BadRequestError
from pydantic import SecretStr

from src.core.config import ModelPriority, Settings, get_settings


class VisionNotSupportedError(ValueError):
    pass


ModelTransform = Callable[[BaseChatModel], Runnable[Any, Any]]
_PROVIDER_FAILURES = (
    APIStatusError,
    GroqAPIStatusError,
    httpx.TransportError,
    TimeoutError,
)
_STATUS_LOCK = Lock()
_MODEL_STATUS: dict[str, Any] = {
    "active_provider": None,
    "active_model": None,
    "fallback_count": 0,
    "last_fallback_provider": None,
    "last_fallback_model": None,
    "last_fallback_from_model": None,
}


class _ModelStatusCallback(BaseCallbackHandler):
    def __init__(
        self,
        *,
        provider: str,
        model: str,
        fallback: bool,
        primary_model: str,
    ) -> None:
        self.provider = provider
        self.model = model
        self.fallback = fallback
        self.primary_model = primary_model

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[Any]],
        **kwargs: Any,
    ) -> None:
        del serialized, messages, kwargs
        with _STATUS_LOCK:
            _MODEL_STATUS["active_provider"] = self.provider
            _MODEL_STATUS["active_model"] = self.model
            if self.fallback:
                _MODEL_STATUS["fallback_count"] += 1
                _MODEL_STATUS["last_fallback_provider"] = self.provider
                _MODEL_STATUS["last_fallback_model"] = self.model
                _MODEL_STATUS["last_fallback_from_model"] = self.primary_model


class ModelRouter:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _api_key(self, priority: ModelPriority) -> str:
        key_attribute = priority.env_key.casefold()
        return str(getattr(self.settings, key_attribute, "")).strip()

    @staticmethod
    def model_id(priority: ModelPriority) -> str:
        return f"{priority.provider}:{priority.model}"

    def available_models(self) -> list[dict[str, str]]:
        return [
            {
                "id": self.model_id(priority),
                "provider": priority.provider,
                "model": priority.model,
            }
            for priority in self.settings.model_priority_list
            if self._api_key(priority)
        ]

    def _configured_models(
        self,
        *,
        supports_vision: bool = False,
        role: str | None = None,
        preferred_model: str | None = None,
    ) -> list[tuple[ModelPriority, BaseChatModel]]:
        priorities = self.settings.model_priority_list
        if role == "OWNER":
            openai_priority = next(
                (
                    priority
                    for priority in priorities
                    if priority.provider == "openai" and self._api_key(priority)
                ),
                None,
            )
            if openai_priority is not None:
                priorities = [
                    openai_priority.model_copy(update={"model": "gpt-4o"}),
                    *(priority for priority in priorities if priority is not openai_priority),
                ]
        elif role in {"PUBLIC", "MEMBER"}:
            available_public_priorities = [
                priority
                for priority in priorities
                if priority.provider in {"google", "groq"} and self._api_key(priority)
            ]
            google_priority = next(
                (
                    priority
                    for priority in available_public_priorities
                    if priority.provider == "google"
                ),
                None,
            )
            groq_priorities = [
                priority for priority in available_public_priorities if priority.provider == "groq"
            ]
            if google_priority is not None:
                priorities = [
                    google_priority.model_copy(update={"model": "gemini-2.5-flash"}),
                    *groq_priorities,
                ]
            else:
                priorities = groq_priorities
            if not priorities:
                raise ValueError("Public chat requires a configured Gemini or Groq model API key.")

        if preferred_model is not None:
            if preferred_model == "local:bhairav-local":
                local_model = ChatOpenAI(
                    model="bhairav-local",
                    base_url="http://localhost:11434/v1",
                    api_key=SecretStr("ollama"),
                    temperature=0,
                    timeout=60,
                    max_retries=1,
                )
                with _STATUS_LOCK:
                    _MODEL_STATUS["active_provider"] = "ollama"
                    _MODEL_STATUS["active_model"] = "bhairav-local"
                return [
                    (
                        ModelPriority(
                            provider="openai",
                            model="bhairav-local",
                            env_key="OPENAI_API_KEY",
                        ),
                        local_model,
                    )
                ]
            eligible_priorities = (
                [
                    priority
                    for priority in self.settings.model_priority_list
                    if priority.provider in {"google", "groq"}
                ]
                if role in {"PUBLIC", "MEMBER"}
                else self.settings.model_priority_list
            )
            selected = next(
                (
                    priority
                    for priority in eligible_priorities
                    if self.model_id(priority) == preferred_model and self._api_key(priority)
                ),
                None,
            )
            if selected is None:
                raise ValueError("The selected chat model is not configured for this chat role.")
            priorities = [
                selected,
                *(
                    priority
                    for priority in priorities
                    if self.model_id(priority) != preferred_model
                ),
            ]

        configured = [
            priority
            for priority in priorities
            if self._api_key(priority)
            and (not supports_vision or priority.provider in {"openai", "google"})
        ]
        if not configured:
            if supports_vision:
                raise VisionNotSupportedError(
                    "Image understanding requires a configured OpenAI or Gemini model."
                )
            raise ValueError("No configured model API keys were found in MODEL_PRIORITY_LIST.")

        primary_model = configured[0].model
        models: list[tuple[ModelPriority, BaseChatModel]] = []
        for index, priority in enumerate(configured):
            callbacks = [
                _ModelStatusCallback(
                    provider=priority.provider,
                    model=priority.model,
                    fallback=index > 0,
                    primary_model=primary_model,
                )
            ]
            api_key = SecretStr(self._api_key(priority))
            if priority.provider == "openai":
                model = ChatOpenAI(
                    model=priority.model,
                    api_key=api_key,
                    temperature=0,
                    timeout=60,
                    max_retries=1,
                    callbacks=callbacks,
                )
            elif priority.provider == "google":
                from langchain_google_genai import ChatGoogleGenerativeAI

                model = ChatGoogleGenerativeAI(
                    model=priority.model,
                    google_api_key=api_key,
                    temperature=0,
                    streaming=True,
                    max_retries=1,
                    callbacks=callbacks,
                )
            elif priority.provider == "deepseek":
                model = ChatOpenAI(
                    model=priority.model,
                    base_url="https://api.deepseek.com",
                    api_key=api_key,
                    temperature=0,
                    timeout=60,
                    max_retries=1,
                    callbacks=callbacks,
                )
            elif priority.provider == "groq":
                model = ChatGroq(
                    model=priority.model,
                    api_key=api_key,
                    temperature=0,
                    streaming=True,
                    max_retries=1,
                    callbacks=callbacks,
                )
            else:
                model = ChatOpenAI(
                    model=priority.model,
                    base_url="https://openrouter.ai/api/v1",
                    api_key=api_key,
                    temperature=0,
                    timeout=60,
                    max_retries=1,
                    callbacks=callbacks,
                )
            models.append((priority, model))
        return models

    def get_primary_model(
        self,
        *,
        supports_vision: bool = False,
        role: str | None = None,
    ) -> BaseChatModel:
        return self._configured_models(
            supports_vision=supports_vision,
            role=role,
        )[0][1]

    def has_vision_model(self) -> bool:
        return any(
            priority.provider in {"openai", "google"} and self._api_key(priority)
            for priority in self.settings.model_priority_list
        )

    def get_llm_with_fallbacks(
        self,
        *,
        transform: ModelTransform | None = None,
        supports_vision: bool = False,
        role: str | None = None,
        preferred_model: str | None = None,
    ) -> Runnable[Any, Any]:
        configured = self._configured_models(
            supports_vision=supports_vision,
            role=role,
            preferred_model=preferred_model,
        )
        runnable_models = [
            transform(model) if transform is not None else model for _, model in configured
        ]
        primary, *fallbacks = runnable_models
        if not fallbacks:
            return primary
        exceptions_to_handle: tuple[type[Exception], ...] = _PROVIDER_FAILURES
        if any(priority.provider == "google" for priority, _ in configured):
            from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError

            exceptions_to_handle = (*exceptions_to_handle, ChatGoogleGenerativeAIError)
        return primary.with_fallbacks(
            fallbacks,
            exceptions_to_handle=exceptions_to_handle,
        )

    def get_llm_for_user(
        self,
        user_role: str,
        *,
        transform: ModelTransform | None = None,
        supports_vision: bool = False,
        preferred_model: str | None = None,
    ) -> Runnable[Any, Any]:
        return self.get_llm_with_fallbacks(
            transform=transform,
            supports_vision=supports_vision,
            role=user_role,
            preferred_model=preferred_model,
        )

    def get_status(self) -> dict[str, Any]:
        configured = [
            {"provider": item.provider, "model": item.model}
            for item in self.settings.model_priority_list
            if self._api_key(item)
        ]
        with _STATUS_LOCK:
            current_status = dict(_MODEL_STATUS)
        return {
            **current_status,
            "configured_primary": configured[0] if configured else None,
        }


def create_chat_model(
    model_name: str,
    settings: Settings | None = None,
    *,
    supports_vision: bool = False,
    role: str | None = None,
) -> BaseChatModel:
    del model_name
    return ModelRouter(settings).get_primary_model(
        supports_vision=supports_vision,
        role=role,
    )


def create_groq_fallback_model(settings: Settings) -> BaseChatModel | None:
    groq_priority = next(
        (
            priority
            for priority in settings.model_priority_list
            if priority.provider == "groq" and settings.groq_api_key
        ),
        None,
    )
    if groq_priority is None:
        return None
    groq_only_settings = settings.model_copy(
        update={
            "model_priority_list": [groq_priority],
            "groq_api_key": settings.groq_api_key,
        }
    )
    return ModelRouter(groq_only_settings).get_primary_model()


def with_openai_bad_request_fallback(
    primary: Runnable[Any, Any],
    fallback: Runnable[Any, Any] | None,
    settings: Settings,
    *,
    supports_vision: bool = False,
) -> Runnable[Any, Any]:
    if (
        settings.llm_provider == "openai"
        and settings.groq_api_key
        and fallback is not None
        and not supports_vision
    ):
        return primary.with_fallbacks(
            [fallback],
            exceptions_to_handle=(BadRequestError,),
        )
    return primary
