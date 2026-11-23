from __future__ import annotations

import dataclasses

from fastapi import APIRouter, HTTPException, Request

from invstr.api.deps import SessionDep
from invstr.api.schemas import SettingsBody, jsonable
from invstr.app_settings import get_app_settings, update_app_settings

router = APIRouter(prefix="/api")


@router.get("/settings")
def read_settings(s: SessionDep):
    return jsonable(dataclasses.asdict(get_app_settings(s)))


@router.put("/settings")
def write_settings(body: SettingsBody, request: Request, s: SessionDep):
    try:
        new = update_app_settings(s, **body.model_dump(exclude_none=True))
    except ValueError as e:
        s.rollback()
        raise HTTPException(422, str(e)) from e
    if request.app.state.monitor is not None:
        request.app.state.monitor.relogin_weekday = new.relogin_weekday
    return jsonable(dataclasses.asdict(new))
