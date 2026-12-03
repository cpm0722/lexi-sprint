"""Active PII redaction pipeline for logs and persistent memory storage.

Scrubs emails, phone numbers, API keys/Bearer tokens, and national/card numbers using
fast deterministic regex patterns, with optional Google Cloud DLP API inspection and
de-identification when ``ENABLE_CLOUD_DLP=true``.
"""

from __future__ import annotations

import os
import re
from typing import Any

_PII_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "EMAIL",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (
        "API_KEY",
        re.compile(r"\b(AIza[0-9A-Za-z\-_]{20,}|sk-[0-9A-Za-z]{16,}|ghp_[0-9A-Za-z]{20,})\b"),
        "[REDACTED_API_KEY]",
    ),
    (
        "BEARER_TOKEN",
        re.compile(r"(?i)bearer\s+[A-Za-z0-9\-._~+/]+=*"),
        "Bearer [REDACTED_TOKEN]",
    ),
    (
        "PHONE",
        re.compile(r"\b(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{2,3}\)?[-.\s]?)\d{3,4}[-.\s]?\d{4}\b"),
        "[REDACTED_PHONE]",
    ),
    (
        "CREDIT_CARD",
        re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b"),
        "[REDACTED_CARD]",
    ),
]


class PIIRedactor:
    """Scrubs sensitive PII from strings and nested payloads prior to logging or storage."""

    def __init__(self, use_cloud_dlp: bool | None = None, project_id: str | None = None) -> None:
        if use_cloud_dlp is None:
            use_cloud_dlp = os.getenv("ENABLE_CLOUD_DLP", "false").lower() == "true"
        self.use_cloud_dlp = use_cloud_dlp
        self.project_id = project_id or os.getenv("GOOGLE_CLOUD_PROJECT", "")
        self._dlp_client = None

    def _get_dlp_client(self):
        if self._dlp_client is None:
            from google.cloud import dlp_v2

            self._dlp_client = dlp_v2.DlpServiceClient()
        return self._dlp_client

    def _redact_with_cloud_dlp(self, text: str) -> str:
        """Call Google Cloud DLP API to de-identify sensitive info types."""
        client = self._get_dlp_client()
        parent = f"projects/{self.project_id}/locations/global"
        inspect_config = {
            "info_types": [
                {"name": "EMAIL_ADDRESS"},
                {"name": "PHONE_NUMBER"},
                {"name": "CREDIT_CARD_NUMBER"},
                {"name": "PERSON_NAME"},
                {"name": "GCP_API_KEY"},
            ]
        }
        deidentify_config = {
            "info_type_transformations": {
                "transformations": [
                    {
                        "primitive_transformation": {
                            "replace_with_info_type_config": {}
                        }
                    }
                ]
            }
        }
        response = client.deidentify_content(
            request={
                "parent": parent,
                "deidentify_config": deidentify_config,
                "inspect_config": inspect_config,
                "item": {"value": text},
            }
        )
        return response.item.value

    def redact_text(self, text: str) -> str:
        """Scrub PII from a single string."""
        if not text:
            return text

        scrubbed = text
        if self.use_cloud_dlp and self.project_id:
            try:
                scrubbed = self._redact_with_cloud_dlp(scrubbed)
            except Exception:  # noqa: BLE001
                # Always fall back to deterministic regex scrubbing so redaction never fails open
                pass

        for _, pattern, replacement in _PII_PATTERNS:
            scrubbed = pattern.sub(replacement, scrubbed)
        return scrubbed

    def redact_payload(self, payload: Any) -> Any:
        """Recursively scrub PII from dicts, lists, tuples, and strings."""
        if isinstance(payload, str):
            return self.redact_text(payload)
        if isinstance(payload, dict):
            return {k: self.redact_payload(v) for k, v in payload.items()}
        if isinstance(payload, list):
            return [self.redact_payload(v) for v in payload]
        if isinstance(payload, tuple):
            return tuple(self.redact_payload(v) for v in payload)
        return payload


_default_redactor = PIIRedactor()


def redact_text(text: str) -> str:
    """Module-level convenience function to redact PII from text."""
    return _default_redactor.redact_text(text)


def redact_payload(payload: Any) -> Any:
    """Module-level convenience function to redact PII from nested structures."""
    return _default_redactor.redact_payload(payload)
