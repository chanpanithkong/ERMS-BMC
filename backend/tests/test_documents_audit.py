"""DOC and AUD acceptance tests (AT-DOC-01/02, AT-AUD-02, TC-SEC-003)."""
import io
import uuid
import zipfile
from datetime import timedelta

import pytest
from openpyxl import Workbook
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings
from app.core.database import AsyncSessionLocal, engine
from app.models.auth import AuditLog
from app.models.base import utc_now
from app.models.document import Attachment, DocumentVersion
from app.services.common import verify_audit_chain
from tests.conftest import API, As, code, new_client, property_id

pytestmark = pytest.mark.asyncio(loop_scope="session")
PDF = b"%PDF-1.4\n%private content of the tenant\n%%EOF"


async def category(u: As, c: str) -> str:
    return next(x["id"] for x in await u.get("/documents/categories") if x["code"] == c)


async def tenant(u: As) -> str:
    return next(t["id"] for t in await u.get("/tenants?page_size=200") if t["name_en"] == "Sok Pheakdey")


async def upload(u: As, entity: str, eid: str, cat: str, expect: int = 201, name: str = "file.pdf", data: bytes = PDF, **form):
    fields = {"entity_type": entity, "entity_id": eid, "category_id": await category(u, cat), "title": "Test document", **form}
    return await u.req("POST", "/documents", expect, data=fields, files={"file": (name, data, "application/pdf")})


async def test_at_doc_01_restricted_document():
    off = await As.user("rentoff")
    tid = await tenant(off)
    d = (await upload(off, "TENANT", tid, "TENANT_ID", classification="INTERNAL")).json()["data"]
    assert d["classification"] == "RESTRICTED"  # never looser than the category
    maint = await As.user("maint")
    await maint.post(f"/documents/{d['id']}/download", expect=404)
    auditor = await As.user("auditor")
    assert (await auditor.get(f"/audit-logs?entity_id={d['id']}&action=document.access_denied"))[0]["username"] == "maint"
    assert "DENIED" in {x["action"] for x in await auditor.get(f"/documents/{d['id']}/access-log")}
    assert d["id"] not in {x["id"] for x in await (await As.user("cashier")).get(f"/documents?entity_type=TENANT&entity_id={tid}")}
    assert d["id"] in {x["id"] for x in await off.get(f"/documents?entity_type=TENANT&entity_id={tid}")}


async def test_signed_download_expiry_and_revoked_rights():
    off = await As.user("rentoff")
    d = (await upload(off, "TENANT", await tenant(off), "TENANT_ID", name="អត្តសញ្ញាណ.pdf")).json()["data"]
    link = (await off.post(f"/documents/{d['id']}/download", expect=200)).json()["data"]
    assert link["expires_in"] == 300
    async with new_client() as anon:
        r = await anon.get(link["url"])
        assert r.status_code == 200 and r.content == PDF and "attachment" in r.headers["content-disposition"]
        assert (await anon.get(link["url"][:-3] + "abc")).status_code == 401
        assert (await anon.get(f"{API}/documents/content/{off.token}")).status_code == 401  # another kind of token
    from app.core.security import _token, create_download_token
    async with AsyncSessionLocal() as db:
        v = (await db.execute(select(DocumentVersion).where(DocumentVersion.attachment_id == uuid.UUID(d["id"])))).scalar_one()
    cashier = await As.user("cashier")
    async with new_client() as anon:
        assert (await anon.get(f"{API}/documents/content/{create_download_token(str(v.id), cashier.me['id'])}")).status_code == 404
        old = _token({"sub": off.me["id"], "ver": str(v.id), "type": "download"}, timedelta(seconds=-1))
        assert code(await anon.get(f"{API}/documents/content/{old}")) == "LINK_EXPIRED"
    from pathlib import Path
    stored = [f.read_bytes() for f in Path(get_settings().UPLOAD_DIR).rglob("*") if f.is_file()]
    assert stored and not any(b"private content" in s for s in stored)  # encrypted at rest


async def test_at_doc_02_files_checked_by_content():
    mgr = await As.user("propmgr")
    p1 = await property_id(mgr, "P1")
    book, wb = io.BytesIO(), Workbook()
    wb.save(book)
    macro = io.BytesIO(book.getvalue())
    with zipfile.ZipFile(macro, "a") as z:
        z.writestr("xl/vbaProject.bin", b"x")
    bad = [("evil.pdf", b"MZ\x90\x00 executable"), ("page.pdf", b"<html></html>"), ("photo.exe", b"\xff\xd8\xff\xe0"), ("a.png", PDF), ("m.xlsx", macro.getvalue()), ("e.pdf", b"")]
    for name, data in bad:
        assert code(await upload(mgr, "PROPERTY", p1, "PHOTO", 422, name, data)) == "INVALID_FILE_TYPE", name
    await upload(mgr, "PROPERTY", p1, "PHOTO", 201, "ok.xlsx", book.getvalue())
    big = PDF + b"0" * (10 * 1024 * 1024)
    assert code(await upload(mgr, "PROPERTY", p1, "PHOTO", 422, "big.pdf", big)) == "FILE_TOO_LARGE"


async def test_upload_blocked_when_scanner_down(monkeypatch):
    mgr = await As.user("propmgr")
    monkeypatch.setattr(get_settings(), "CLAMAV_HOST", "127.0.0.1")
    monkeypatch.setattr(get_settings(), "CLAMAV_PORT", 1)
    assert code(await upload(mgr, "PROPERTY", await property_id(mgr, "P1"), "PHOTO", 503)) == "SCANNER_UNAVAILABLE"


async def test_versions_hold_and_delete():
    gm, mgr = await As.user("gm"), await As.user("propmgr")
    p1 = await property_id(gm, "P1")
    d = (await upload(gm, "PROPERTY", p1, "OWNERSHIP")).json()["data"]
    r = await mgr.req("POST", f"/documents/{d['id']}/versions", 201, files={"file": ("v2.pdf", PDF + b"2", "application/pdf")})
    assert r.json()["data"]["version"] == 2
    doc = next(x for x in await gm.get(f"/documents?entity_type=PROPERTY&entity_id={p1}") if x["id"] == d["id"])
    assert [v["version_no"] for v in doc["versions"]] == [2, 1] and "object_key" not in str(doc)
    old = (await gm.post(f"/documents/{d['id']}/download?version=1", expect=200)).json()["data"]["url"]
    assert (await gm.http.get(old)).content == PDF
    await gm.post(f"/documents/{d['id']}/legal-hold", {"legal_hold": True, "reason": "Court case"}, 200)
    assert code(await gm.post(f"/documents/{d['id']}/delete", {"reason": "Clean up"}, 409)) == "LEGAL_HOLD"
    await gm.post(f"/documents/{d['id']}/legal-hold", {"legal_hold": False, "reason": "Closed"}, 200)
    await gm.post(f"/documents/{d['id']}/delete", {"reason": "Clean up"}, 200)
    await gm.post(f"/documents/{d['id']}/download", expect=404)
    actions = {x["action"] for x in await (await As.user("auditor")).get(f"/documents/{d['id']}/access-log")}
    assert {"UPLOAD", "REPLACE", "DOWNLOAD", "DELETE"} <= actions


async def test_document_scope_and_retention():
    owner, mgr, admin = await As.user("owner"), await As.user("propmgr"), await As.user("sysadmin")
    p2 = await property_id(owner, "P2")
    d = (await upload(owner, "PROPERTY", p2, "PHOTO")).json()["data"]
    await mgr.get(f"/documents?entity_type=PROPERTY&entity_id={p2}", 404)
    await mgr.post(f"/documents/{d['id']}/download", expect=404)
    await admin.put("/documents/categories", {"code": "PHOTO", "name_en": "Photographs", "classification": "INTERNAL", "retention_months": 12}, 200)
    async with AsyncSessionLocal() as db:
        await db.execute(update(Attachment).where(Attachment.id == uuid.UUID(d["id"])).values(created_at=utc_now() - timedelta(days=400)))
        await db.commit()
    assert d["id"] in {x["id"] for x in await owner.get("/documents/retention-due")}


async def test_audit_content_search_and_export():
    gm, auditor = await As.user("gm"), await As.user("auditor")
    p3 = await property_id(gm, "P3")
    p = await gm.get(f"/properties/{p3}")
    await gm.patch(f"/properties/{p3}", {"floors": 14}, p["row_version"], 200)
    e = (await auditor.get(f"/audit-logs?user=gm&entity_type=Property&entity_id={p3}"))[0]
    assert (e["old_values"], e["new_values"], e["role_code"]) == ({"floors": 12}, {"floors": 14}, "GM")
    assert e["correlation_id"] and e["endpoint"].startswith("PATCH ") and e["created_at"]
    assert (await auditor.req("GET", "/audit-logs/export?user=gm", 200)).content[:2] == b"PK"
    assert (await auditor.get("/audit-logs?action=export"))[0]["entity_type"] == "AUDIT_LOG"
    assert code(await auditor.get("/audit-logs?date_from=2025-01-01&date_to=2026-12-31", 422)) == "DATE_RANGE_TOO_LONG"
    await (await As.user("propmgr")).get("/audit-logs", 403)
    assert not [x for x in await auditor.get("/audit-logs?page_size=200") if "Rental@Demo2026" in str(x)]


async def test_tc_sec_003_audit_is_immutable_and_tampering_detected():
    auditor = await As.user("auditor")
    assert (await auditor.post("/audit-logs/verify", expect=200)).json()["data"]["valid"] is True
    for sql in ("UPDATE audit_logs SET username = 'x' WHERE seq = 2", "DELETE FROM audit_logs WHERE seq = 2"):
        async with AsyncSessionLocal() as db:
            with pytest.raises(DBAPIError, match="append-only"):
                await db.execute(text(sql))
    pg = engine.dialect.name == "postgresql"
    # A superuser removes the protection and edits an entry; everything is rolled back afterwards.
    async with AsyncSessionLocal() as db:
        await db.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER audit_logs_immutable" if pg else "DROP TRIGGER audit_logs_no_update"))
        await db.execute(update(AuditLog).where(AuditLog.seq == 2).values(username="intruder"))
        result = await verify_audit_chain(db)
        assert result["valid"] is False and result["broken_at_seq"] == 2
        await db.rollback()
    async with AsyncSessionLocal() as db:
        ok_now = await verify_audit_chain(db)
        assert ok_now["valid"] is True
        assert (await verify_audit_chain(db, ok_now["last_seq"] + 5))["valid"] is False  # entries cut from the end


async def test_blocked_attempts_in_control_report():
    items = (await (await As.user("owner")).get("/reports/control-exceptions"))["items"]
    assert "BLOCKED_ACCESS" in {i["type"] for i in items}
    await (await As.user("cashier")).get("/reports/control-exceptions", 403)
