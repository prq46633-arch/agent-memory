"""Memory panel HTTP: public field projection and shared guarded writes."""
from copy import deepcopy
from math import isfinite

from fastapi import APIRouter, Body, Request
from storage_memory.models import (ABOUT_VALUES, LAYER_VALUES, SENTIMENT_VALUES,
                                   SEEN_VALUES, STATUS_VALUES)
from ..http_dto import HTTPDTOError
from ..user_guard import acquire_user_guard
from .routes import _positive_query_id, _runtime

router = APIRouter(prefix="/api/v1")
_MEMORY_FIELDS = ("memory_id", "user_id", "about", "layer", "type", "value", "movie_id",
                  "movie_title", "movie_year", "seen", "sentiment", "confidence", "status",
                  "source_text", "session_id", "created_at", "updated_at", "last_used_at")
_LOG_FIELDS = ("log_id", "memory_id", "session_id", "op", "before", "after", "reason", "created_at")


def _memory(record):
    return {key: deepcopy(record[key]) for key in _MEMORY_FIELDS}


def _result(record):
    change = record["change"]
    if change is not None:
        change = {key: deepcopy(change[key]) for key in _LOG_FIELDS}
        for key in ("before", "after"):
            if change[key] is not None:
                change[key] = {k: v for k, v in change[key].items() if k in _MEMORY_FIELDS}
    return {"memory": _memory(record["memory"]), "change": change}


def _query(request, allowed):
    params = request.query_params
    if set(params) - allowed or any(len(params.getlist(k)) != 1 for k in params):
        raise HTTPDTOError("invalid_request")


def _reason(value):
    if not isinstance(value, str):
        raise HTTPDTOError("invalid_value")
    return value


@router.get("/users/{uid}/memories")
def list_memories(request: Request, uid: str, status: str = "active",
                  layer: str | None = None, about: str | None = None) -> dict:
    owner = _positive_query_id(uid, "invalid_user_id")
    _query(request, {"status", "layer", "about"})
    if (status not in (*STATUS_VALUES, "all") or
            (layer is not None and layer not in LAYER_VALUES) or
            (about is not None and about not in ABOUT_VALUES)):
        raise HTTPDTOError("invalid_value")
    return _runtime(request).run_sync(lambda r: {"memories": [
        _memory(m) for m in r.store.list_memories(owner, status=status, layer=layer, about=about)]})


@router.patch("/memories/{mid}")
def edit_memory(request: Request, mid: str, payload: object = Body(...)) -> dict:
    memory_id = _positive_query_id(mid, "invalid_value")
    if (not isinstance(payload, dict) or set(payload) - {"user_id", "fields", "reason"}
            or not {"user_id", "fields"} <= set(payload)):
        raise HTTPDTOError("invalid_request")
    owner = payload["user_id"]
    if type(owner) is not int or owner <= 0:
        raise HTTPDTOError("invalid_user_id")
    fields = payload["fields"]
    if not isinstance(fields, dict) or not fields:
        raise HTTPDTOError("invalid_value")
    choices = {"sentiment": SENTIMENT_VALUES, "seen": SEEN_VALUES, "layer": LAYER_VALUES}
    for key, value in fields.items():
        if key not in {*choices, "confidence"}:
            raise HTTPDTOError("invalid_field")
        if key == "confidence":
            if type(value) not in (int, float) or not 0 <= value <= 1 or not isfinite(value):
                raise HTTPDTOError("invalid_value")
        elif not isinstance(value, str) or value not in choices[key]:
            raise HTTPDTOError("invalid_value")
    reason = _reason(payload.get("reason", "用户手动修改"))
    def edit(resources):
        with acquire_user_guard(owner):
            return _result(resources.store.edit_memory(owner, memory_id, deepcopy(fields), reason))
    return _runtime(request).run_sync(edit)


@router.delete("/memories/{mid}")
def delete_memory(request: Request, mid: str, user_id: str | None = None,
                  reason: str = "用户手动删除") -> dict:
    memory_id = _positive_query_id(mid, "invalid_value")
    _query(request, {"user_id", "reason"})
    owner = _positive_query_id(user_id, "invalid_user_id")
    reason = _reason(reason)
    def delete(resources):
        with acquire_user_guard(owner):
            return _result(resources.store.delete_memory(owner, memory_id, reason))
    return _runtime(request).run_sync(delete)
