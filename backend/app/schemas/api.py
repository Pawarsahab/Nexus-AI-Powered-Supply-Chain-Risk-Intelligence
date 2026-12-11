"""Request and response models for the API. Response bodies of list endpoints use the envelope
`{"data": [...], "meta": {...}}` from backend/app/api/query.py."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

Role = Literal["executive", "logistics_manager", "procurement_manager", "inventory_planner", "analyst",
               "data_scientist", "admin"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UserOut(BaseModel):
    user_id: int
    email: str
    full_name: str | None = None
    role: Role
    is_active: bool
    last_login_at: datetime | None = None
    created_at: datetime | None = None


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105  (the OAuth2 token type, not a secret)
    expires_in: int = Field(description="Seconds until the access token expires")
    user: UserOut


class RefreshIn(Strict):
    refresh_token: str = Field(min_length=20, max_length=200)


class PasswordChangeIn(Strict):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class UserCreateIn(Strict):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)
    role: Role
    full_name: str | None = Field(None, max_length=120)


class UserUpdateIn(Strict):
    role: Role | None = None
    is_active: bool | None = None
    full_name: str | None = Field(None, max_length=120)


class NoteIn(Strict):
    note: str | None = Field(None, max_length=2000)


class ResolveIn(Strict):
    note: str = Field(min_length=3, max_length=2000, description="What was done")


class ThresholdIn(Strict):
    value: float | None = Field(description="New value; null resets to the configs/alerts.yaml default")


class AlertRunIn(Strict):
    as_of: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    rules: list[str] | None = None


class DecisionIn(Strict):
    decision: Literal["approved", "rejected", "withdrawn"]
    note: str | None = Field(None, max_length=2000)


class RecDecisionIn(Strict):
    rec_ids: list[int] = Field(min_length=1, max_length=500)
    decision: Literal["approved", "rejected"]
    note: str | None = Field(None, max_length=2000)


class QuestionIn(Strict):
    question: str = Field(min_length=4, max_length=1000)


class AgentQuestionIn(QuestionIn):
    use_llm: bool = Field(True, description="False answers with rules and templates only (no Groq call)")


class ScenarioIn(Strict):
    spec: dict[str, Any] = Field(description="A scenario spec: {name, shocks: [...]} as in configs/scenarios.yaml")
    reuse: bool = Field(True, description="Return the stored result when the same scenario was run before")


class ReportIn(Strict):
    use_llm: bool = False
