"""Заявки на роли: регистрация с запросом роли и подтверждение (admin/editor)."""

import pytest
from httpx import AsyncClient

from backend.db.models import RoleRequest

PASSWORD = "Role-Test-2026!"


async def _register(client: AsyncClient, name: str, role: str | None = None) -> dict:
    payload = {"email": f"{name}@vpc.dev", "username": name, "password": PASSWORD}
    if role:
        payload["requested_role"] = role
    resp = await client.post("/auth/register", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _token(client: AsyncClient, name: str) -> dict:
    resp = await client.post("/auth/login", json={"email": f"{name}@vpc.dev", "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _me(client: AsyncClient, name: str) -> dict:
    resp = await client.get("/auth/me", headers=await _token(client, name))
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _requests(client: AsyncClient, headers: dict) -> dict[str, int]:
    resp = await client.get("/roles/requests", headers=headers)
    assert resp.status_code == 200, resp.text
    return {e["username"]: e["id"] for e in resp.json()["entries"]}


async def _admin(client: AsyncClient) -> dict:
    await _register(client, "boss")  # первый пользователь получает admin
    return await _token(client, "boss")


async def test_registration_keeps_user_role_until_approved(client):
    """Запрошенная роль не выдаётся сразу: до подтверждения человек остаётся user."""
    assert (await _register(client, "boss"))["role"] == "admin"
    body = await _register(client, "alice", "editor")
    assert body["role"] == "user"
    assert body["requested_roles"] == ["editor"]
    me = await _me(client, "alice")
    assert me["role"] == "user" and me["requested_roles"] == ["editor"]
    assert (await _register(client, "carol"))["requested_roles"] == []


@pytest.mark.parametrize("role", ["editor", "admin"])
async def test_admin_approves_both_kinds_of_requests(client, role):
    boss = await _admin(client)
    await _register(client, "alice", role)
    req = (await _requests(client, boss))["alice"]
    resp = await client.post(f"/roles/requests/{req}/approve", headers=boss)
    assert resp.status_code == 200 and resp.json()["status"] == "approved"
    me = await _me(client, "alice")
    assert me["role"] == role and me["requested_roles"] == []
    assert (await _requests(client, boss)) == {}


async def test_reject_keeps_role_and_request_leaves_queue(client):
    boss = await _admin(client)
    await _register(client, "alice", "admin")
    req = (await _requests(client, boss))["alice"]
    resp = await client.post(f"/roles/requests/{req}/reject", headers=boss)
    assert resp.status_code == 200 and resp.json()["status"] == "rejected"
    assert (await _me(client, "alice"))["role"] == "user"
    assert (await _requests(client, boss)) == {}
    assert (await client.post(f"/roles/requests/{req}/approve", headers=boss)).status_code == 409
    assert (await client.post("/roles/requests/99999/approve", headers=boss)).status_code == 404


async def test_editor_does_not_see_or_approve_admin_requests(client):
    boss = await _admin(client)
    await _register(client, "alice", "editor")
    await _register(client, "bob", "admin")
    await client.post(f"/roles/requests/{(await _requests(client, boss))['alice']}/approve", headers=boss)
    editor = await _token(client, "alice")

    assert await _requests(client, editor) == {}  # заявки на admin редактору не показываются
    bob_req = (await _requests(client, boss))["bob"]
    assert (await client.post(f"/roles/requests/{bob_req}/approve", headers=editor)).status_code == 403
    assert (await _me(client, "bob"))["role"] == "user"


async def test_editor_approves_editor_request(client):
    boss = await _admin(client)
    await _register(client, "alice", "editor")
    await _register(client, "dan", "editor")
    await client.post(f"/roles/requests/{(await _requests(client, boss))['alice']}/approve", headers=boss)
    editor = await _token(client, "alice")

    assert (
        await client.post(f"/roles/requests/{(await _requests(client, editor))['dan']}/approve", headers=editor)
    ).status_code == 200
    assert (await _me(client, "dan"))["role"] == "editor"


async def test_plain_user_cannot_list_or_review(client):
    boss = await _admin(client)
    await _register(client, "alice", "editor")
    user = await _token(client, "alice")
    assert (await client.get("/roles/requests", headers=user)).status_code == 403
    req = (await _requests(client, boss))["alice"]
    assert (await client.post(f"/roles/requests/{req}/approve", headers=user)).status_code == 403


async def test_cannot_approve_own_request(client, db_session_factory):
    boss = await _admin(client)
    boss_id = (await _me(client, "boss"))["id"]
    async with db_session_factory() as session:
        session.add(RoleRequest(user_id=boss_id, requested_role="editor"))
        await session.commit()
    own = (await _requests(client, boss))["boss"]
    assert (await client.post(f"/roles/requests/{own}/approve", headers=boss)).status_code == 403
    assert (await _me(client, "boss"))["role"] == "admin"


async def test_approval_does_not_downgrade_role(client, db_session_factory):
    """Админ с заявкой на editor после её подтверждения остаётся админом."""
    _boss = await _admin(client)
    boss_id = (await _me(client, "boss"))["id"]
    async with db_session_factory() as session:
        session.add(RoleRequest(user_id=boss_id, requested_role="editor"))
        await session.commit()
    async with db_session_factory() as session:  # заявку админа подтверждает другой админ
        from sqlalchemy import update

        from backend.db.models import User

        await _register(client, "boss2")
        await session.execute(update(User).where(User.username == "boss2").values(role="admin"))
        await session.commit()
    other = await _token(client, "boss2")
    await client.post(f"/roles/requests/{(await _requests(client, other))['boss']}/approve", headers=other)
    assert (await _me(client, "boss"))["role"] == "admin"
