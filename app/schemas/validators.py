"""Pydantic input validation schemas for TapCash REST API endpoints."""

from pydantic import BaseModel, Field, field_validator


class TapBatchSchema(BaseModel):
    session_id: str = Field(..., min_length=10, max_length=64)
    sequence_number: int = Field(..., ge=1)
    tap_count: int = Field(..., ge=1, le=500)
    idempotency_key: str = Field(..., min_length=6, max_length=128)
    signature: str = Field(..., min_length=32, max_length=128)


class WithdrawalRequestSchema(BaseModel):
    amount_php: str = Field(..., min_length=1, max_length=20)
    method_code: str = Field(..., pattern="^(gcash|maya|GCASH|MAYA)$")
    account_name: str = Field(..., min_length=2, max_length=120)
    account_number: str = Field(..., min_length=10, max_length=20)
    confirmed: bool = True
    idempotency_key: str | None = Field(default=None, max_length=128)

    @field_validator("confirmed")
    @classmethod
    def must_confirm(cls, v: bool) -> bool:
        if not v:
            raise ValueError("You must confirm your payout details.")
        return v


class SupportTicketSchema(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    subject: str = Field(..., min_length=3, max_length=160)
    category: str = Field(default="general", max_length=48)
    message: str = Field(..., min_length=10, max_length=4000)
