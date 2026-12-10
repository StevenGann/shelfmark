"""HTTP API for the IPN code vocabulary and the pairs in use."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from . import auth
from .deps import Conn
from .repo import parts as repo

router = APIRouter(
    prefix="/api/ipn",
    tags=["ipn"],
    dependencies=[Depends(auth.require("viewer"))],
)


@router.get("/codes")
def ipn_codes(conn: Conn) -> dict:
    return repo.ipn_codes(conn)
