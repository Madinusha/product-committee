"""Заявки на роли: кто какую заявку видит и кто может её подтвердить.

Правила (запрос Коли, 05.12.2026):
- заявку на editor подтверждают editor и admin, заявку на admin - только admin;
- свою заявку подтверждать нельзя;
- пока заявка не подтверждена, пользователь остаётся user.
"""
import logging
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from backend.api.deps import SessionDep, require_editor
from backend.core.models import RoleRequestListResponse, RoleRequestOut, RoleReviewResponse
from backend.db.models import RoleRequest, User

logger = logging.getLogger("backend.roles")

router = APIRouter(prefix="/roles", tags=["roles"])

EditorDep = Annotated[User, Depends(require_editor)]

# какую заявку может подтверждать каждая роль
CAN_APPROVE = {"admin": ("admin",), "editor": ("admin", "editor")}


def _can_review(reviewer_role: str, requested_role: str) -> bool:
    return reviewer_role in CAN_APPROVE.get(requested_role, ())


@router.get("/requests", response_model=RoleRequestListResponse)
async def list_requests(session: SessionDep, user: EditorDep) -> RoleRequestListResponse:
    """Ожидающие подтверждения заявки, которые текущий пользователь вправе рассматривать."""
    rows = (await session.execute(
        select(RoleRequest, User)
        .join(User, User.id == RoleRequest.user_id)
        .where(RoleRequest.status == "pending")
        .order_by(RoleRequest.created_at)
    )).all()
    entries = [
        RoleRequestOut(
            id=req.id, user_id=member.id, username=member.username, email=member.email,
            requested_role=req.requested_role, status=req.status, created_at=req.created_at,
        )
        for req, member in rows
        if _can_review(user.role, req.requested_role)
    ]
    return RoleRequestListResponse(entries=entries)


async def _review(request_id: int, decision: str, session: SessionDep, user: EditorDep) -> RoleReviewResponse:
    req = await session.get(RoleRequest, request_id)
    if req is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Заявка не найдена")
    if req.status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Заявка уже рассмотрена: {req.status}")
    if not _can_review(user.role, req.requested_role):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Недостаточно прав для этой заявки")
    if req.user_id == user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Нельзя подтверждать свою заявку")

    member = await session.get(User, req.user_id)
    req.status = decision
    req.reviewer_id = user.id
    req.reviewed_at = datetime.now(UTC)
    if decision == "approved" and member is not None and _rank(req.requested_role) > _rank(member.role):
        member.role = req.requested_role
    await session.commit()
    logger.info("Заявка #%s на роль %s: %s (пользователь %s)", req.id, req.requested_role, decision, req.user_id)
    return RoleReviewResponse(id=req.id, status=req.status, user_id=req.user_id,
                              role=member.role if member else "")


def _rank(role: str) -> int:
    """user < editor < admin: подтверждение не понижает уже выданную роль."""
    return {"user": 0, "editor": 1, "admin": 2}.get(role, 0)


@router.post("/requests/{request_id}/approve", response_model=RoleReviewResponse)
async def approve_request(request_id: int, session: SessionDep, user: EditorDep) -> RoleReviewResponse:
    """Подтвердить заявку: пользователь получает запрошенную роль сразу (токен проверяется по БД)."""
    return await _review(request_id, "approved", session, user)


@router.post("/requests/{request_id}/reject", response_model=RoleReviewResponse)
async def reject_request(request_id: int, session: SessionDep, user: EditorDep) -> RoleReviewResponse:
    """Отклонить заявку: пользователь остаётся со своей текущей ролью."""
    return await _review(request_id, "rejected", session, user)
