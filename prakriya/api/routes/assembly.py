"""Assembly session endpoints.

Every endpoint does real work against the assembly engine. Errors:
  404  unknown session
  409  the command is not allowed in the session's current state ({"code", "message"}); nothing changed
  422  invalid plan / observation / settings ({"code", "message"} or FastAPI's validation detail)
Command endpoints return CommandResponse; ``applied`` is false when nothing changed (a skip that still needs the
user's acknowledgement), in which case ``requires_acknowledgement`` says so.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from prakriya.api.sessions import SessionStore
from prakriya.assembly.engine import (AssemblyEngine, InvalidObservation, InvalidTransition, PlanError)
from prakriya.schemas import AssemblyPlan, Observation


class GuidanceOut(BaseModel):
    kind: str
    message: str = Field(description="what to say to the user")
    reason: str = Field(description="why the engine produced this message")
    step_id: Optional[int] = None
    evidence: dict[str, Any] = {}


class CreateSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan: AssemblyPlan
    config: dict[str, float] = Field(default_factory=dict, description="optional per-session threshold overrides")


class ObservationBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observations: list[Observation] = Field(min_length=1)


class SkipRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    acknowledge: bool = Field(default=False, description="must be true to actually skip; false only returns the warning")


class CommandResponse(BaseModel):
    applied: bool
    requires_acknowledgement: bool = False
    guidance: Optional[GuidanceOut] = None
    events: list[dict[str, Any]] = []
    state: dict[str, Any]


class OutcomeOut(BaseModel):
    accepted: bool
    t: float
    verb: str
    confidence: float
    classification: str
    decision: str
    reason: str
    step_id: Optional[int]
    step_state: Optional[str]
    credited: bool
    guidance: Optional[GuidanceOut] = None


class ObservationResponse(BaseModel):
    results: list[OutcomeOut]
    state: dict[str, Any]


def _g(g) -> Optional[dict]:
    return g.to_dict() if g is not None else None


def build_router(store: SessionStore) -> APIRouter:
    r = APIRouter(prefix="/api/assembly", tags=["assembly"])

    def run(session_id: str, fn) -> CommandResponse:
        with store.edit(session_id) as engine:
            try:
                res = fn(engine)
            except InvalidTransition as e:
                raise HTTPException(409, detail={"code": e.code, "message": e.message})
            except InvalidObservation as e:
                raise HTTPException(422, detail={"code": e.code, "message": e.message})
            return CommandResponse(applied=res.applied, requires_acknowledgement=res.requires_acknowledgement,
                                   guidance=_g(res.guidance), events=res.events, state=engine.state())

    @r.post("/sessions", status_code=201, response_model=CommandResponse)
    def create(body: CreateSessionRequest) -> CommandResponse:
        try:
            engine = store.create(body.plan, body.config)
        except PlanError as e:
            raise HTTPException(422, detail={"code": e.code, "message": e.message,
                                             "issues": [i.model_dump() for i in e.issues]})
        except ValueError as e:                        # bad config override
            raise HTTPException(422, detail={"code": "invalid_config", "message": str(e)})
        except OverflowError as e:
            raise HTTPException(429, detail={"code": "too_many_sessions", "message": str(e)})
        return CommandResponse(applied=True, guidance=None, state=engine.state())

    @r.get("/sessions/{session_id}", response_model=dict)
    def get_state(session_id: str) -> dict:
        return store.get(session_id).state()

    @r.get("/sessions/{session_id}/plan", response_model=AssemblyPlan)
    def get_plan_snapshot(session_id: str) -> AssemblyPlan:
        return store.get(session_id).plan

    @r.get("/sessions/{session_id}/events", response_model=dict)
    def get_events(session_id: str) -> dict:
        engine = store.get(session_id)
        return {"events": engine.events.all(), "recent_observations": engine.observations.rows()}

    @r.delete("/sessions/{session_id}", status_code=204)
    def delete(session_id: str) -> None:
        store.delete(session_id)

    @r.post("/sessions/{session_id}/observations", response_model=ObservationResponse)
    def observe(session_id: str, body: ObservationBatch) -> ObservationResponse:
        with store.edit(session_id) as engine:
            if len(body.observations) > engine.cfg.max_batch:
                raise HTTPException(422, detail={"code": "batch_too_large",
                                                 "message": f"At most {engine.cfg.max_batch} observations per request."})
            try:
                outcomes = engine.observe_many(body.observations)
            except InvalidTransition as e:
                raise HTTPException(409, detail={"code": e.code, "message": e.message})
            except InvalidObservation as e:
                raise HTTPException(422, detail={"code": e.code, "message": e.message})
            results = [OutcomeOut(accepted=o.accepted, t=o.t, verb=o.verb, confidence=o.confidence,
                                  classification=o.classification, decision=o.decision, reason=o.reason,
                                  step_id=o.step_id, step_state=o.step_state, credited=o.credited,
                                  guidance=_g(o.guidance)) for o in outcomes]
            return ObservationResponse(results=results, state=engine.state())

    simple = {"start": AssemblyEngine.start, "pause": AssemblyEngine.pause, "resume": AssemblyEngine.resume,
              "repeat": AssemblyEngine.repeat, "confirm": AssemblyEngine.confirm, "reject": AssemblyEngine.reject,
              "next": AssemblyEngine.next, "back": AssemblyEngine.back, "undo": AssemblyEngine.undo,
              "reset": AssemblyEngine.reset}
    def make_endpoint(method):
        def endpoint(session_id: str) -> CommandResponse:
            return run(session_id, lambda e: method(e))
        return endpoint

    for name, method in simple.items():
        r.add_api_route(f"/sessions/{{session_id}}/{name}", make_endpoint(method), methods=["POST"],
                        response_model=CommandResponse, name=name, summary=name.capitalize())

    @r.post("/sessions/{session_id}/skip", response_model=CommandResponse)
    def skip(session_id: str, body: SkipRequest | None = None) -> CommandResponse:
        ack = body.acknowledge if body else False
        return run(session_id, lambda e: e.skip(acknowledge=ack))

    return r
