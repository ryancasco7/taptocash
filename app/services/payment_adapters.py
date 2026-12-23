"""Payment provider adapter interface for GCash and Maya payouts.

IMPORTANT:
    TapCash never fakes payment confirmations.
    By default, both adapters are UNCONFIGURED until live merchant agreements,
    API credentials, and webhook secrets are supplied via environment variables.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional

from flask import current_app


@dataclass
class PayoutResult:
    success: bool
    configured: bool
    status: str  # "unconfigured" | "processing" | "paid" | "failed"
    provider_name: str
    provider_reference: Optional[str] = None
    message: str = ""


class PayoutAdapter(ABC):
    provider_name: str = "unconfigured"

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True only when real live merchant credentials are configured."""

    @abstractmethod
    def initiate_payout(
        self,
        *,
        reference_no: str,
        account_name: str,
        account_number: str,
        net_amount_php: str,
    ) -> PayoutResult:
        """Submit payout to authorized provider API (never fabricates success)."""


class UnconfiguredEWalletAdapter(PayoutAdapter):
    """Safe placeholder adapter used when GCash/Maya merchant API credentials are absent."""

    def __init__(self, method_code: str, provider_name: str = "unconfigured"):
        self.method_code = method_code
        self.provider_name = provider_name or f"{method_code}_unconfigured"

    def is_configured(self) -> bool:
        return False

    def initiate_payout(
        self,
        *,
        reference_no: str,
        account_name: str,
        account_number: str,
        net_amount_php: str,
    ) -> PayoutResult:
        return PayoutResult(
            success=False,
            configured=False,
            status="unconfigured",
            provider_name=self.provider_name,
            provider_reference=None,
            message=(
                f"{self.method_code.upper()} automated payout integration is not configured. "
                "Process payout manually through your verified business account and enter the "
                "official provider confirmation reference before marking PAID."
            ),
        )


def get_payout_adapter(method_code: str) -> PayoutAdapter:
    """Resolve the configured payout adapter for GCash or Maya."""
    code = (method_code or "").lower()
    if code == "gcash":
        enabled = current_app.config.get("GCASH_PROVIDER_ENABLED", False)
        api_key = current_app.config.get("GCASH_API_KEY", "")
        if enabled and api_key:
            # Replace with authorized partner SDK/HTTP client once approved.
            return UnconfiguredEWalletAdapter("gcash", current_app.config.get("GCASH_PROVIDER_NAME", "gcash_pending"))
        return UnconfiguredEWalletAdapter("gcash", "gcash_manual_review")
    if code == "maya":
        enabled = current_app.config.get("MAYA_PROVIDER_ENABLED", False)
        api_key = current_app.config.get("MAYA_API_KEY", "")
        if enabled and api_key:
            return UnconfiguredEWalletAdapter("maya", current_app.config.get("MAYA_PROVIDER_NAME", "maya_pending"))
        return UnconfiguredEWalletAdapter("maya", "maya_manual_review")
    return UnconfiguredEWalletAdapter(code or "unknown", "unsupported")
