import asyncio
import smtplib
import uuid
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any, Protocol

import httpx

from app.core.config import Settings
from app.core.errors import AppError
from app.observability.logging import get_logger

logger = get_logger(__name__)


class ExternalActionError(AppError):
    """Raised when an external email or ticket integration fails or is unconfigured."""

    def __init__(self, code: str, message: str, status_code: int = 502) -> None:
        super().__init__(code=code, message=message, status_code=status_code)


class EmailProvider(Protocol):
    """Protocol for modular email delivery providers."""

    async def send_email(
        self,
        recipient_email: str,
        subject: str,
        body: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        """Deliver an email and return confirmed delivery metadata."""


class TicketProvider(Protocol):
    """Protocol for modular support ticket providers."""

    async def create_ticket(
        self,
        title: str,
        description: str,
        priority: str,
        customer_id: str | None,
        idempotency_key: str,
    ) -> dict[str, Any]:
        """Create a support ticket and return confirmed ticket metadata."""


class ConfigurableEmailProvider:
    """Email provider supporting SMTP and webhook delivery (never fakes success)."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._http_client = http_client

    async def send_email(
        self,
        recipient_email: str,
        subject: str,
        body: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        provider = self._settings.email_provider
        if provider == "disabled":
            raise ExternalActionError(
                code="EMAIL_PROVIDER_NOT_CONFIGURED",
                message=(
                    "Email delivery is not configured (EMAIL_PROVIDER=disabled). "
                    "Cannot confirm email delivery."
                ),
                status_code=503,
            )

        if provider == "smtp":
            return await self._send_smtp(recipient_email, subject, body)

        if provider == "webhook":
            return await self._send_webhook(recipient_email, subject, body, idempotency_key)

        raise ExternalActionError(
            code="EMAIL_PROVIDER_INVALID",
            message=f"Unsupported email provider '{provider}'.",
            status_code=500,
        )

    async def _send_smtp(self, recipient_email: str, subject: str, body: str) -> dict[str, Any]:
        if not self._settings.smtp_host:
            raise ExternalActionError(
                code="SMTP_NOT_CONFIGURED",
                message="SMTP_HOST is required when EMAIL_PROVIDER=smtp.",
                status_code=503,
            )

        msg = EmailMessage()
        msg["From"] = self._settings.email_from
        msg["To"] = recipient_email
        msg["Subject"] = subject
        msg.set_content(body)

        def _deliver() -> None:
            with smtplib.SMTP(
                self._settings.smtp_host,
                self._settings.smtp_port,
                timeout=self._settings.action_timeout_seconds,
            ) as server:
                if self._settings.smtp_use_tls:
                    server.starttls()
                if self._settings.smtp_username:
                    server.login(self._settings.smtp_username, self._settings.smtp_password)
                server.send_message(msg)

        try:
            await asyncio.to_thread(_deliver)
        except Exception as exc:
            logger.error("smtp_delivery_failed", recipient=recipient_email, error=str(exc))
            raise ExternalActionError(
                code="EMAIL_DELIVERY_FAILED",
                message=f"SMTP delivery failed: {exc}",
            ) from exc

        return {
            "delivery_id": f"smtp-{uuid.uuid4()}",
            "recipient_email": recipient_email,
            "provider": "smtp",
            "status": "sent",
            "sent_at": datetime.now(UTC),
        }

    async def _send_webhook(
        self,
        recipient_email: str,
        subject: str,
        body: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        if not self._settings.email_webhook_url:
            raise ExternalActionError(
                code="EMAIL_WEBHOOK_NOT_CONFIGURED",
                message="EMAIL_WEBHOOK_URL is required when EMAIL_PROVIDER=webhook.",
                status_code=503,
            )

        payload = {
            "to": recipient_email,
            "from": self._settings.email_from,
            "subject": subject,
            "body": body,
            "idempotency_key": idempotency_key,
        }
        timeout = httpx.Timeout(self._settings.action_timeout_seconds)
        try:
            if self._http_client is not None:
                resp = await self._http_client.post(
                    self._settings.email_webhook_url, json=payload, timeout=timeout
                )
            else:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    resp = await client.post(self._settings.email_webhook_url, json=payload)

            if resp.status_code >= 400:
                raise ExternalActionError(
                    code="EMAIL_DELIVERY_FAILED",
                    message=f"Email webhook returned HTTP {resp.status_code}.",
                )
            data = resp.json() if resp.content else {}
        except ExternalActionError:
            raise
        except Exception as exc:
            raise ExternalActionError(
                code="EMAIL_DELIVERY_FAILED",
                message=f"Email webhook request failed: {exc}",
            ) from exc

        return {
            "delivery_id": str(data.get("delivery_id") or f"wh-{uuid.uuid4()}"),
            "recipient_email": recipient_email,
            "provider": "webhook",
            "status": "sent",
            "sent_at": datetime.now(UTC),
        }


class ConfigurableTicketProvider:
    """Support ticket provider via webhook integration (never fakes success)."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._http_client = http_client

    async def create_ticket(
        self,
        title: str,
        description: str,
        priority: str,
        customer_id: str | None,
        idempotency_key: str,
    ) -> dict[str, Any]:
        if self._settings.ticket_provider == "disabled" or not self._settings.ticket_webhook_url:
            raise ExternalActionError(
                code="TICKET_PROVIDER_NOT_CONFIGURED",
                message=(
                    "Ticket integration is not configured (TICKET_PROVIDER=disabled). "
                    "Cannot confirm ticket creation."
                ),
                status_code=503,
            )

        payload = {
            "title": title,
            "description": description,
            "priority": priority,
            "customer_id": customer_id,
            "idempotency_key": idempotency_key,
        }
        timeout = httpx.Timeout(self._settings.action_timeout_seconds)
        try:
            if self._http_client is not None:
                resp = await self._http_client.post(
                    self._settings.ticket_webhook_url, json=payload, timeout=timeout
                )
            else:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    resp = await client.post(self._settings.ticket_webhook_url, json=payload)

            if resp.status_code >= 400:
                raise ExternalActionError(
                    code="TICKET_CREATION_FAILED",
                    message=f"Ticket webhook returned HTTP {resp.status_code}.",
                )
            data = resp.json() if resp.content else {}
        except ExternalActionError:
            raise
        except Exception as exc:
            raise ExternalActionError(
                code="TICKET_CREATION_FAILED",
                message=f"Ticket webhook request failed: {exc}",
            ) from exc

        return {
            "ticket_id": str(data.get("ticket_id") or f"TKT-{uuid.uuid4().hex[:8].upper()}"),
            "title": title,
            "priority": priority,
            "provider": "webhook",
            "status": "created",
            "created_at": datetime.now(UTC),
        }
