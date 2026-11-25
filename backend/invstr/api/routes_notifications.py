from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, field_validator

from invstr.api.deps import SessionDep, now_of
from invstr.api.schemas import jsonable
from invstr.services.notifications import set_dismissed

router = APIRouter(prefix="/api/notifications")


class KeysBody(BaseModel):
    keys: list[str] = Field(min_length=1, max_length=50)

    @field_validator("keys")
    @classmethod
    def _non_empty(cls, keys: list[str]) -> list[str]:
        if any(not k for k in keys):
            raise ValueError("keys must not be empty")
        return keys


@router.post("/dismiss")
def dismiss(body: KeysBody, request: Request, s: SessionDep):
    out = set_dismissed(s, now_of(request), body.keys, dismiss=True)
    s.commit()
    return jsonable(out)


@router.post("/restore")
def restore(body: KeysBody, request: Request, s: SessionDep):
    out = set_dismissed(s, now_of(request), body.keys, dismiss=False)
    s.commit()
    return jsonable(out)
