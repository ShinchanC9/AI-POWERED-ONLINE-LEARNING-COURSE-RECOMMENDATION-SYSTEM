"""Request/response models. Every client-supplied field is bounded and typed."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

_EMAIL = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

SLUG_PATTERN = r"^[a-z0-9\-_.~%]{1,200}$"
Slug = Annotated[str, StringConstraints(pattern=SLUG_PATTERN)]
Level = Annotated[int, Field(ge=1, le=3)]
Interest = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)]


def _clean_text(v: str) -> str:
    v = _CONTROL.sub(" ", v).strip()
    return re.sub(r"\s{2,}", " ", v)


def _clean_query(v: str) -> str:
    v = _clean_text(v)
    if len(v) < 3:
        raise ValueError("must contain at least 3 visible characters")
    return v


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ----------------------------------------------------------------- auth
class EmailMixin(Strict):
    email: str = Field(min_length=3, max_length=254)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not _EMAIL.match(v):
            raise ValueError("not a valid e-mail address")
        return v


class RegisterIn(EmailMixin):
    password: str = Field(min_length=1, max_length=256)
    display_name: str = Field(min_length=1, max_length=60)

    @field_validator("display_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = _clean_text(v)
        if not v:
            raise ValueError("must not be empty")
        return v


class LoginIn(EmailMixin):
    password: str = Field(min_length=1, max_length=256)


class ChangePasswordIn(Strict):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    id: int
    email: str
    display_name: str
    role: str
    preferred_level: int | None
    interests: list[str]


class ProfileIn(Strict):
    display_name: str | None = Field(None, min_length=1, max_length=60)
    preferred_level: Level | None = None
    interests: list[Interest] | None = Field(None, max_length=10)

    @field_validator("display_name")
    @classmethod
    def _name(cls, v):
        return _clean_text(v) if v is not None else v

    @field_validator("interests")
    @classmethod
    def _interests(cls, v):
        if v is None:
            return v
        seen, out = set(), []
        for i in (_clean_text(x) for x in v):
            if i and i.casefold() not in seen:
                seen.add(i.casefold())
                out.append(i)
        return out


# ----------------------------------------------------------------- recommendations
class RecommendIn(Strict):
    query: str = Field(min_length=3, max_length=300)
    level: Level | None = None
    k: int = Field(10, ge=1, le=20)
    exclude_saved: bool = True

    @field_validator("query")
    @classmethod
    def _q(cls, v: str) -> str:
        return _clean_query(v)


class ExplainIn(Strict):
    """Explain an already-shown recommendation list. Facts are rebuilt server-side from the slugs."""
    query: str = Field(min_length=3, max_length=300)
    level: Level | None = None
    slugs: list[Slug] = Field(min_length=1, max_length=10)

    @field_validator("query")
    @classmethod
    def _q(cls, v: str) -> str:
        return _clean_query(v)

    @field_validator("slugs")
    @classmethod
    def _unique(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(v))


class CourseCard(BaseModel):
    slug: str
    title: str
    provider: str
    difficulty: str | None
    rating: float | None
    url: str
    domain: str | None
    category: str | None
    n_reviews: int
    share_positive: float | None


class RecommendationOut(BaseModel):
    course: CourseCard
    score: float
    components: dict[str, float]
    reasons: list[str]
    matched_skills: list[str]


class RecommendationMeta(BaseModel):
    retrieval: str
    retrieval_version: str | None
    sentiment_source: str
    explanation_source: Literal["template", "llm"]
    latency_ms: int


class RecommendationsOut(BaseModel):
    items: list[RecommendationOut]
    meta: RecommendationMeta


# ----------------------------------------------------------------- admin
class AdminUserPatch(Strict):
    role: Literal["learner", "admin"] | None = None
    is_active: bool | None = None


class AdminUserOut(BaseModel):
    id: int
    email: str
    display_name: str
    role: str
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None
    saved_courses: int
