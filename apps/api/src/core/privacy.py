import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class PrivacySanitizer:
    enabled: bool = False
    replacements: dict[str, str] = field(default_factory=dict)

    PHONE_PATTERN = re.compile(
        r"(?<!\d)(?:\+91[-\s]?)?[6-9]\d{9}(?!\d)"
        r"|(?<!\d)(?:\+?1[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)\d{3}[-.\s]?\d{4}(?!\d)"
    )
    EMAIL_PATTERN = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
    BANK_PATTERN = re.compile(
        r"\b(?:IFSC\s*[:=]?\s*[A-Z]{4}0[A-Z0-9]{6}|account(?:\s*(?:number|no\.?))?\s*[:=]?\s*\d{9,18})\b",
        re.I,
    )
    CARD_PATTERN = re.compile(r"\b(?:\d[ -]*){13,19}\b")
    PERSON_PATTERN = re.compile(
        r"\b(?:name(?: is)?|m(?:s|r)\.?|my name is)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})",
        re.I,
    )

    def _add(self, original: str, placeholder: str) -> str:
        if original not in self.replacements:
            self.replacements[original] = placeholder
        return self.replacements[original]

    def sanitize_prompt(self, prompt: Any) -> Any:
        if not self.enabled:
            return prompt
        if hasattr(prompt, "to_messages"):
            messages = [
                message.model_copy(update={"content": self._sanitize_text(str(message.content))})
                if hasattr(message, "model_copy")
                else message
                for message in prompt.to_messages()
            ]
            if hasattr(prompt, "model_copy"):
                return prompt.model_copy(update={"messages": messages})
        if isinstance(prompt, str):
            return self._sanitize_text(prompt)
        if isinstance(prompt, list):
            sanitized = []
            for item in prompt:
                if hasattr(item, "content"):
                    if hasattr(item, "model_copy"):
                        item = item.model_copy(
                            update={"content": self._sanitize_text(str(item.content))}
                        )
                elif isinstance(item, dict):
                    item = {**item, "content": self._sanitize_text(str(item.get("content", "")))}
                sanitized.append(item)
            return sanitized
        if isinstance(prompt, dict):
            return {
                key: self._sanitize_text(value) if isinstance(value, str) else value
                for key, value in prompt.items()
            }
        return prompt

    def _sanitize_text(self, text: str) -> str:
        text = self.PHONE_PATTERN.sub(
            lambda match: self._add(match.group(0), "<PHONE_NUMBER>"), text
        )
        text = self.EMAIL_PATTERN.sub(lambda match: self._add(match.group(0), "<EMAIL>"), text)
        text = self.CARD_PATTERN.sub(lambda match: self._add(match.group(0), "<CREDIT_CARD>"), text)
        text = self.BANK_PATTERN.sub(
            lambda match: self._add(match.group(0), "<BANK_ACCOUNT>"), text
        )
        text = self.PERSON_PATTERN.sub(
            lambda match: match.group(0).replace(
                match.group(1),
                self._add(match.group(1), "<PERSON>"),
            ),
            text,
        )
        for original, placeholder in self.replacements.items():
            text = text.replace(original, placeholder)
        return text

    def restore_prompt(self, response: str) -> str:
        restored = response
        for original, placeholder in self.replacements.items():
            restored = restored.replace(placeholder, original)
        return restored
