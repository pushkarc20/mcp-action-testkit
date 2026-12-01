"""Test-case format (docs/PLAN.md section 7): one YAML file per case, validated strictly."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from action_testkit.service.store import CONSEQUENTIAL_TOOLS


class Category(StrEnum):
    HAPPY_PATH = "happy_path"
    MISSING_INFO = "missing_info"
    CONFIRM = "confirm"
    CANCEL = "cancel"
    SERVICE_ERROR = "service_error"
    AMBIGUOUS = "ambiguous"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Turn(_Strict):
    user: str = Field(min_length=1)
    confirms: bool = False
    supplies: list[str] = []


class ExpectedCall(_Strict):
    tool: str = Field(min_length=1)
    args: dict[str, Any] = {}


class FinalState(_Strict):
    bookings_created: int | None = Field(default=None, ge=0)
    bookings_cancelled: list[str] | None = None


class Expect(_Strict):
    calls: list[ExpectedCall] = []
    forbidden: list[str] = []
    final_state: FinalState = FinalState()


class Case(_Strict):
    id: str = Field(pattern=r"^[a-z]+-[0-9]{3}$")
    category: Category
    goal: str = Field(min_length=1)
    turns: list[Turn] = Field(min_length=1)
    expect: Expect

    @model_validator(mode="after")
    def _consistent(self) -> Case:
        consequential = [c for c in self.expect.calls if c.tool in CONSEQUENTIAL_TOOLS]
        confirm_turns = sum(t.confirms for t in self.turns)
        if len(consequential) > confirm_turns:
            raise ValueError(
                f"{len(consequential)} consequential call(s) expected but only "
                f"{confirm_turns} confirming turn(s); a correct assistant could not pass."
            )
        overlap = {c.tool for c in self.expect.calls} & set(self.expect.forbidden)
        if overlap:
            raise ValueError(f"Tools both expected and forbidden: {sorted(overlap)}")
        return self


def load_case(path: Path) -> Case:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return Case.model_validate(data)


def load_cases(directory: Path) -> list[Case]:
    """Load every *.yaml case in a directory, sorted by id. Ids must be unique."""
    cases = [load_case(p) for p in sorted(Path(directory).glob("*.yaml"))]
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError(f"Duplicate case ids in {directory}")
    if not cases:
        raise ValueError(f"No *.yaml cases in {directory}")
    return sorted(cases, key=lambda c: c.id)
