"""HTTP API for assembly revisions, the explosion and the build (M8)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from . import auth
from .deps import Conn
from .repo import assemblies as repo
from .repo import parts as parts_repo
from .repo.assemblies import AssemblyCycle, AssemblyShortage, DuplicateLine

router = APIRouter(tags=["assemblies"])

EngineerKey = Annotated[dict, Depends(auth.require("engineer"))]


def _api_actor(key: dict) -> str:
    return key.get("name") or "api"


class AssemblyLineIn(BaseModel):
    component_ipn: str
    quantity: int = Field(ge=1)
    refdes: str | None = None


class AssemblyCreate(BaseModel):
    label: str
    note: str | None = None
    lines: list[AssemblyLineIn]


class AssemblyBuildIn(BaseModel):
    quantity: int = Field(ge=1)
    location: str
    note: str | None = None


def _part_or_404(conn: Conn, ipn: str) -> dict:
    part = parts_repo.get_part(conn, ipn)
    if part is None:
        raise HTTPException(status_code=404, detail="not found")
    return part


def _assembly_error(exc: Exception, code: str) -> HTTPException:
    return HTTPException(status_code=409, detail={"code": code, "message": str(exc)})


@router.get("/api/parts/{ipn}/assembly", dependencies=[Depends(auth.require("viewer"))])
def get_assembly(ipn: str, conn: Conn) -> dict:
    part = _part_or_404(conn, ipn)
    revisions = repo.list_revisions(conn, int(part["id"]))
    return {
        "ipn": ipn,
        "current_revision": revisions[0] if revisions else None,
        "revisions": revisions,
    }


@router.post("/api/parts/{ipn}/assembly", status_code=201)
def create_assembly(ipn: str, body: AssemblyCreate, conn: Conn, key: EngineerKey) -> dict:
    part = _part_or_404(conn, ipn)
    lines = []
    for line in body.lines:
        component = parts_repo.get_part(conn, line.component_ipn)
        if component is None:
            raise HTTPException(status_code=404, detail=f"no part with IPN {line.component_ipn}")
        lines.append(
            {
                "component_id": int(component["id"]),
                "quantity": line.quantity,
                "refdes": line.refdes,
            }
        )
    try:
        return repo.create_revision(
            conn,
            part_id=int(part["id"]),
            label=body.label,
            note=body.note,
            created_by=_api_actor(key),
            lines=lines,
        )
    except AssemblyCycle as e:
        raise _assembly_error(e, "assembly_cycle") from e
    except DuplicateLine as e:
        raise _assembly_error(e, "duplicate_line") from e
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.get("/api/parts/{ipn}/assembly/explode", dependencies=[Depends(auth.require("viewer"))])
def explode_assembly(ipn: str, conn: Conn, quantity: int = Query(default=1, ge=1)) -> dict:
    part = _part_or_404(conn, ipn)
    try:
        return repo.explode(conn, int(part["id"]), quantity)
    except AssemblyCycle as e:
        raise _assembly_error(e, "assembly_cycle") from e
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/api/parts/{ipn}/assembly/build")
def build_assembly(ipn: str, body: AssemblyBuildIn, conn: Conn, key: EngineerKey) -> dict:
    part = _part_or_404(conn, ipn)
    try:
        return repo.build_assembly(
            conn,
            int(part["id"]),
            body.quantity,
            body.location,
            body.note,
            _api_actor(key),
        )
    except AssemblyShortage as e:
        raise _assembly_error(e, "shortage") from e
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except repo.AssemblyError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
