"""Secure secret resolution via Google Cloud Secret Manager with local env fallback.

Never hardcode API keys or credentials in source code. In production
(ENABLE_CLOUD_SECRET_MANAGER=true), secrets are fetched directly from
Google Cloud Secret Manager using Application Default Credentials (ADC).
"""

from __future__ import annotations

import os
from functools import lru_cache

import structlog

logger = structlog.get_logger(__name__)


class SecretManagerClient:
    """Loads secrets from Google Cloud Secret Manager with environment fallback."""

    def __init__(self, project_id: str | None = None, enabled: bool = False) -> None:
        self.project_id = project_id or os.getenv("GOOGLE_CLOUD_PROJECT", "")
        self.enabled = enabled
        self._client = None

    def _get_gcp_client(self):
        if self._client is None:
            from google.cloud import secretmanager  # lazy import for local startup speed

            self._client = secretmanager.SecretManagerServiceClient()
        return self._client

    def get_secret(
        self,
        secret_id: str,
        env_fallback: str | None = None,
        version: str = "latest",
    ) -> str | None:
        """Retrieve a secret value securely.

        Args:
            secret_id: The Secret Manager secret name (e.g., ``google-api-key``).
            env_fallback: Environment variable name to check in local/dev mode.
            version: Secret version string, defaulting to ``latest``.

        Returns:
            The secret string if found, otherwise ``None``.
        """
        if self.enabled and self.project_id:
            resource_name = f"projects/{self.project_id}/secrets/{secret_id}/versions/{version}"
            try:
                client = self._get_gcp_client()
                response = client.access_secret_version(request={"name": resource_name})
                logger.info(
                    "secret_loaded_from_gcp_secret_manager",
                    secret_id=secret_id,
                    version=version,
                )
                return response.payload.data.decode("utf-8").strip()
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "secret_manager_access_failed_falling_back_to_env",
                    secret_id=secret_id,
                    error_type=type(exc).__name__,
                )

        if env_fallback:
            value = os.getenv(env_fallback)
            if value:
                return value.strip()
        return None


@lru_cache(maxsize=1)
def get_secret_manager_client() -> SecretManagerClient:
    """Return a cached SecretManagerClient configured from environment variables."""
    enabled = os.getenv("ENABLE_CLOUD_SECRET_MANAGER", "false").lower() == "true"
    project_id = os.getenv("GOOGLE_CLOUD_PROJECT", "")
    return SecretManagerClient(project_id=project_id, enabled=enabled)
