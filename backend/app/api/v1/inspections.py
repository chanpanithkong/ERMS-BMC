"""Move-in inspections (FR-INS-001..005, FR-INS-009, WF-04). Move-out and settlement come in Phase 4."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.agreements import scoped_agreement
from app.api.v1.org import check_user
from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_user, require_permission
from app.core.exceptions import conflict, forbidden, unprocessable
from app.models.agreement import AgreementUnit, RentalAgreement
from app.models.auth import Notification, Role, User, UserRole
from app.models.base import utc_now
from app.models.document import Attachment, DocumentVersion
from app.models.inspection import ChecklistTemplateItem, Inspection, InspectionItem, InspectionNote, InspectionPhoto, KeyHandover, OpeningReading
from app.models.org import Company
from app.models.property import Property
from app.models.tenant import Tenant, TenantContact
from app.models.unit import RentableUnit, UnitInventoryItem, UnitType
from app.schemas.common import StrictModel, ok
from app.services import unit_service as us
from app.services.common import apply_changes, apply_sort, audit, check_version, deny_as_missing, like, paginate, row
from app.services.email_service import send_email
from app.services.export_service import render_blocks_pdf

router = APIRouter(tags=["Inspections"])
Condition = Literal["GOOD", "FAIR", "DAMAGED", "MISSING"]
TIME = r"^([01]\d|2[0-3]):[0-5]\d$"


class ChecklistBody(StrictModel):
    unit_type_id: Optional[uuid.UUID] = None
    area_en: str = Field(..., min_length=2, max_length=80)
    area_km: Optional[str] = Field(default=None, max_length=80)
    name_en: str = Field(..., min_length=2, max_length=150)
    name_km: Optional[str] = Field(default=None, max_length=150)
    required: bool = True
    sort_order: int = Field(default=0, ge=0, le=9999)
    is_active: bool = True


class InspectionCreate(StrictModel):
    inspection_type: Literal["MOVE_IN"] = "MOVE_IN"
    agreement_id: uuid.UUID
    unit_id: uuid.UUID
    scheduled_on: date
    scheduled_time: Optional[str] = Field(default=None, pattern=TIME)
    inspector_id: Optional[uuid.UUID] = None


class ItemIn(StrictModel):
    id: uuid.UUID
    condition: Optional[Condition] = None
    quantity: Optional[int] = Field(default=None, ge=0, le=10_000)
    notes: Optional[str] = Field(default=None, max_length=1000)


class ReadingIn(StrictModel):
    utility: Literal["ELECTRICITY", "WATER"]
    meter_no: Optional[str] = Field(default=None, max_length=40)
    reading: Decimal = Field(..., ge=0, max_digits=18, decimal_places=3)
    read_on: date


class KeyIn(StrictModel):
    key_type: Literal["KEY", "CARD", "REMOTE"]
    description: str = Field(..., min_length=2, max_length=120)
    quantity_issued: int = Field(..., ge=1, le=100)
    issued_on: date


class InspectionUpdate(StrictModel):
    """Only the lists that are sent are saved. Readings and keys replace what was there."""

    scheduled_on: date = Field(default=None)
    scheduled_time: Optional[str] = Field(default=None, pattern=TIME)
    inspector_id: Optional[uuid.UUID] = None
    move_in_date: Optional[date] = None
    remarks: Optional[str] = Field(default=None, max_length=4000)
    items: List[ItemIn] = Field(default=None, max_length=500)
    readings: List[ReadingIn] = Field(default=None, max_length=10)
    keys: List[KeyIn] = Field(default=None, max_length=50)


class PhotoIn(StrictModel):
    attachment_id: uuid.UUID
    item_id: Optional[uuid.UUID] = None


class AcknowledgeBody(StrictModel):
    name: str = Field(..., min_length=2, max_length=150)
    method: Literal["SIGNATURE", "SIGNED_FORM"]
    attachment_id: uuid.UUID  # the drawn signature or the signed form, uploaded to this inspection
    acknowledged_on: date


class ReasonBody(StrictModel):
    reason: str = Field(..., min_length=3, max_length=500)


class NoteBody(StrictModel):
    body: str = Field(..., min_length=3, max_length=4000)


# ------------------------------------------------------------------------------- helpers
async def scoped_inspection(db: AsyncSession, cu: CurrentUser, inspection_id: uuid.UUID, lock: bool = False) -> Inspection:
    stmt = select(Inspection).where(Inspection.id == inspection_id, Inspection.property_id.in_(select(Property.id).where(cu.property_filter())))
    i = (await db.execute(stmt.with_for_update().execution_options(populate_existing=True) if lock else stmt)).scalar_one_or_none()
    if i is None:
        raise await deny_as_missing(db, cu, "Inspection", inspection_id, "Inspection")
    return i


def _open(i: Inspection) -> None:
    if i.status == "COMPLETED":  # BR-INS-002
        raise conflict("INSPECTION_LOCKED", "A completed inspection cannot be changed. Add a note instead.", "ការត្រួតពិនិត្យដែលបានបញ្ចប់មិនអាចកែបានទេ។ សូមបន្ថែមកំណត់ចំណាំ")
    if i.status == "CANCELLED":
        raise conflict("INVALID_STATE_TRANSITION", "The inspection was cancelled", "ការត្រួតពិនិត្យត្រូវបានបោះបង់")


async def _own_file(db: AsyncSession, i: Inspection, attachment_id: uuid.UUID, images_only: bool) -> Attachment:
    a = await db.get(Attachment, attachment_id)
    if a is None or a.deleted_at or (a.entity_type, a.entity_id) != ("INSPECTION", i.id):
        raise unprocessable("INVALID_FILE", "Upload the file to this inspection first", "សូមបញ្ចូលឯកសារទៅការត្រួតពិនិត្យនេះជាមុនសិន")
    if images_only:
        kind = (await db.execute(select(DocumentVersion.content_type).where(DocumentVersion.attachment_id == a.id, DocumentVersion.version_no == a.current_version))).scalar_one()
        if not kind.startswith("image/"):
            raise unprocessable("INVALID_FILE", "Choose a JPG or PNG picture", "សូមជ្រើសរើសរូបភាព JPG ឬ PNG")
    return a


async def _list_rows(db: AsyncSession, rows: List[Inspection]) -> List[Dict[str, Any]]:
    units = {u.id: u for u in (await db.execute(select(RentableUnit).where(RentableUnit.id.in_({r.unit_id for r in rows})))).scalars()}
    props = {p.id: p for p in (await db.execute(select(Property).where(Property.id.in_({r.property_id for r in rows})))).scalars()}
    agreements = {a.id: (a, t) for a, t in (await db.execute(select(RentalAgreement, Tenant).outerjoin(Tenant, Tenant.id == RentalAgreement.primary_tenant_id).where(RentalAgreement.id.in_({r.agreement_id for r in rows})))).all()}
    names = {u.id: (u.username, u.full_name_en, u.full_name_km) for u in (await db.execute(select(User).where(User.id.in_({r.inspector_id for r in rows if r.inspector_id})))).scalars()}
    out = []
    for r in rows:
        a, t = agreements[r.agreement_id]
        who = names.get(r.inspector_id, (None, None, None))
        out.append({**row(r), "unit_code": units[r.unit_id].code, "property_code": props[r.property_id].code, "property_name_en": props[r.property_id].name_en, "property_name_km": props[r.property_id].name_km,
                    "agreement_no": a.agreement_no, "agreement_status": a.status, "agreement_start": a.start_date.isoformat(), "activation_block": a.activation_block,
                    "tenant_en": t.name_en if t else None, "tenant_km": t.name_km if t else None, "inspector": who[0], "inspector_en": who[1], "inspector_km": who[2]})
    return out


async def _content(db: AsyncSession, i: Inspection) -> Dict[str, list]:
    async def rows(model, *order):
        return list((await db.execute(select(model).where(model.inspection_id == i.id).order_by(*order))).scalars())

    return {"items": await rows(InspectionItem, InspectionItem.section, InspectionItem.sort_order, InspectionItem.name_en), "photos": await rows(InspectionPhoto, InspectionPhoto.created_at),
            "readings": await rows(OpeningReading, OpeningReading.utility), "keys": await rows(KeyHandover, KeyHandover.key_type, KeyHandover.description), "notes": await rows(InspectionNote, InspectionNote.created_at)}


async def _missing(db: AsyncSession, i: Inspection, c: Dict[str, list]) -> List[Dict[str, Any]]:
    """What still has to be done before completion (SRS 6.13 validation rules)."""
    unit, a = await db.get(RentableUnit, i.unit_id), await db.get(RentalAgreement, i.agreement_id)
    out: List[Dict[str, Any]] = []

    def need(code: str, en: str, km: str, item: Optional[InspectionItem] = None) -> None:
        out.append({"code": code, "message_en": en, "message_km": km, "item_id": str(item.id) if item else None})

    if a.status != "ACTIVE":
        need("AGREEMENT_NOT_ACTIVE", "The agreement is not active yet: signature, start date, deposit or advance rent", "កិច្ចសន្យាមិនទាន់សកម្ម")
    with_photo = {p.item_id for p in c["photos"]}
    for x in c["items"]:
        if x.condition is None and x.required:
            need("CONDITION", f"{x.name_en}: choose the condition", f"{x.name_km or x.name_en}៖ សូមជ្រើសរើសស្ថានភាព", x)
        if x.section == "INVENTORY" and x.quantity is None and x.condition != "MISSING":
            need("QUANTITY", f"{x.name_en}: enter the quantity", f"{x.name_km or x.name_en}៖ សូមបញ្ចូលចំនួន", x)
        if x.condition == "DAMAGED" and x.id not in with_photo:
            need("PHOTO", f"{x.name_en}: a photo of the damage is required", f"{x.name_km or x.name_en}៖ ត្រូវមានរូបថតនៃការខូចខាត", x)
    read = {r.utility for r in c["readings"]}
    for utility, meter, en, km in (("ELECTRICITY", unit.electricity_meter, "electricity", "ភ្លើង"), ("WATER", unit.water_meter, "water", "ទឹក")):
        if meter and utility not in read:
            need("READING", f"Enter the opening {en} reading", f"សូមបញ្ចូលលេខកុងទ័រ{km}ដំបូង")
    if not c["keys"]:
        need("KEYS", "Record the keys handed over", "សូមកត់ត្រាសោដែលបានប្រគល់")
    if not i.acknowledged_by:
        need("ACKNOWLEDGEMENT", "The tenant has to acknowledge the record", "អ្នកជួលត្រូវទទួលស្គាល់កំណត់ត្រា")
    return out


# ------------------------------------------------------------------------------- checklist templates
@router.get("/inspections/checklists")
async def list_checklists(cu: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if not (cu.has_permission("inspections", "view") or cu.has_permission("settings", "view")):
        raise forbidden("You do not have permission 'inspections.view'")
    q = select(ChecklistTemplateItem, UnitType).outerjoin(UnitType, UnitType.id == ChecklistTemplateItem.unit_type_id).order_by(ChecklistTemplateItem.sort_order, ChecklistTemplateItem.name_en)
    return ok([{**row(c), "type_name_en": t.name_en if t else None, "type_name_km": t.name_km if t else None} for c, t in (await db.execute(q)).all()])


async def _checklist_type(db: AsyncSession, type_id: Optional[uuid.UUID]) -> None:
    if type_id and await db.get(UnitType, type_id) is None:
        raise unprocessable("INVALID_UNIT_TYPE", "Unknown unit type")


@router.post("/inspections/checklists", status_code=201)
async def add_checklist_item(payload: ChecklistBody, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    await _checklist_type(db, payload.unit_type_id)
    c = ChecklistTemplateItem(**payload.model_dump(), created_by=cu.id)
    db.add(c)
    await audit(db, cu, "checklist.saved", "ChecklistTemplateItem", c.id, new=payload.model_dump())
    await db.commit()
    return ok(row(c))


@router.put("/inspections/checklists/{item_id}")
async def update_checklist_item(item_id: uuid.UUID, payload: ChecklistBody, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    """Inspections already planned keep their own copy."""
    c = await db.get(ChecklistTemplateItem, item_id)
    if c is None:
        raise await deny_as_missing(db, cu, "ChecklistTemplateItem", item_id, "Checklist item")
    await _checklist_type(db, payload.unit_type_id)
    old, new = apply_changes(c, payload.model_dump())
    await audit(db, cu, "checklist.saved", "ChecklistTemplateItem", c.id, old=old, new=new)
    await db.commit()
    return ok(row(c))


# ------------------------------------------------------------------------------- list and planning (FR-INS-004)
@router.get("/inspections")
async def list_inspections(
    q: Optional[str] = None, status: Optional[str] = None, branch_id: Optional[uuid.UUID] = None, mine: bool = False, sort: Optional[str] = None, page: int = 1, page_size: int = 25,
    cu: CurrentUser = Depends(require_permission("inspections", "view")), db: AsyncSession = Depends(get_db),
):
    stmt = select(Inspection).where(Inspection.property_id.in_(select(Property.id).where(cu.property_filter(), Property.branch_id == branch_id if branch_id else True)))
    if q:
        text = like(q)
        stmt = stmt.where(or_(Inspection.unit_id.in_(select(RentableUnit.id).where(RentableUnit.code.ilike(text, escape="\\"))),
                              Inspection.agreement_id.in_(select(RentalAgreement.id).outerjoin(Tenant, Tenant.id == RentalAgreement.primary_tenant_id).where(
                                  or_(*(c.ilike(text, escape="\\") for c in (RentalAgreement.agreement_no, Tenant.name_en, Tenant.name_km)))))))
    if status:
        stmt = stmt.where(Inspection.status == status)
    if mine:
        stmt = stmt.where(Inspection.inspector_id == cu.id)
    stmt = apply_sort(stmt, Inspection, sort, ("scheduled_on", "status", "created_at"), "-scheduled_on")
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    return ok(await _list_rows(db, rows), page=page, page_size=page_size, total=total)


@router.get("/inspections/planning")
async def planning_choices(cu: CurrentUser = Depends(require_permission("inspections", "create")), db: AsyncSession = Depends(get_db)):
    """Units that still need a move-in, and the inspectors to choose from."""
    done = select(Inspection.id).where(Inspection.agreement_id == RentalAgreement.id, Inspection.unit_id == RentableUnit.id, Inspection.status != "CANCELLED").exists()
    q = (select(RentalAgreement, RentableUnit, Tenant).join(AgreementUnit, AgreementUnit.agreement_id == RentalAgreement.id).join(RentableUnit, RentableUnit.id == AgreementUnit.unit_id)
         .outerjoin(Tenant, Tenant.id == RentalAgreement.primary_tenant_id)
         .where(RentalAgreement.property_id.in_(select(Property.id).where(cu.property_filter())), RentalAgreement.status.in_(("SCHEDULED", "ACTIVE")), AgreementUnit.moved_in_on.is_(None), ~done)
         .order_by(RentalAgreement.start_date).limit(500))
    people = (select(User).join(UserRole, UserRole.user_id == User.id).join(Role, Role.id == UserRole.role_id)
              .where(User.status == "ACTIVE", UserRole.status == "ACTIVE", Role.code.in_(("INSPECT", "PROPMGR"))).distinct().order_by(User.full_name_en))
    return ok({"units": [{"agreement_id": str(a.id), "unit_id": str(u.id), "agreement_no": a.agreement_no, "unit_code": u.code, "tenant_en": t.name_en if t else None, "tenant_km": t.name_km if t else None, "start_date": a.start_date.isoformat()} for a, u, t in (await db.execute(q)).all()],
               "inspectors": [{"id": str(u.id), "name_en": u.full_name_en, "name_km": u.full_name_km} for u in (await db.execute(people)).scalars()]})


async def _notify(db: AsyncSession, i: Inspection, what: str) -> Optional[str]:
    """Tell the inspector in the application; returns the tenant's e-mail address, if there is one."""
    unit, a = await db.get(RentableUnit, i.unit_id), await db.get(RentalAgreement, i.agreement_id)
    if i.inspector_id:
        db.add(Notification(user_id=i.inspector_id, title=f"{what}: {unit.code}, {i.scheduled_on:%d/%m/%Y} {i.scheduled_time or ''}".strip(), message=a.agreement_no or "", href=f"/inspections/{i.id}"))
    q = select(TenantContact.value).where(TenantContact.tenant_id == a.primary_tenant_id, TenantContact.contact_type == "EMAIL").order_by(TenantContact.is_primary.desc()).limit(1)
    return (await db.execute(q)).scalar_one_or_none()


async def _mail_tenant(db: AsyncSession, i: Inspection, to: Optional[str]) -> None:
    if to:
        unit, prop = await db.get(RentableUnit, i.unit_id), await db.get(Property, i.property_id)
        when = f"{i.scheduled_on:%d/%m/%Y} {i.scheduled_time or ''}".strip()
        await send_email(to, f"Move-in inspection / ការត្រួតពិនិត្យពេលចូលស្នាក់នៅ: {when}",
                         f"The move-in inspection of unit {unit.code}, {prop.name_en}, is planned for {when}.\n\nការត្រួតពិនិត្យបន្ទប់ {unit.code} {prop.name_km or prop.name_en} គ្រោងនៅ {when}។\n")


@router.post("/inspections", status_code=201)
async def create_inspection(payload: InspectionCreate, cu: CurrentUser = Depends(require_permission("inspections", "create")), db: AsyncSession = Depends(get_db)):
    a = await scoped_agreement(db, cu, payload.agreement_id, lock=True)
    if a.status not in ("SCHEDULED", "ACTIVE"):
        raise conflict("INVALID_STATE_TRANSITION", "Plan the move-in after the agreement is signed", "សូមរៀបចំការចូលស្នាក់នៅក្រោយពេលចុះហត្ថលេខា", {"current": a.status})
    au = (await db.execute(select(AgreementUnit).where(AgreementUnit.agreement_id == a.id, AgreementUnit.unit_id == payload.unit_id))).scalar_one_or_none()
    if au is None:
        raise unprocessable("UNIT_NOT_IN_AGREEMENT", "The unit is not part of this agreement")
    if (await db.execute(select(Inspection.id).where(Inspection.agreement_id == a.id, Inspection.unit_id == payload.unit_id, Inspection.status != "CANCELLED"))).first():
        raise conflict("INSPECTION_EXISTS", "This unit already has a move-in inspection", "បន្ទប់នេះមានការត្រួតពិនិត្យរួចហើយ")
    await check_user(db, payload.inspector_id)
    unit = await db.get(RentableUnit, payload.unit_id)
    i = Inspection(**payload.model_dump(), property_id=a.property_id, status="SCHEDULED", row_version=1, move_in_date=max(au.occupancy_start, payload.scheduled_on), created_by=cu.id)
    db.add(i)
    await db.flush()
    own = select(ChecklistTemplateItem).where(ChecklistTemplateItem.is_active.is_(True)).order_by(ChecklistTemplateItem.sort_order)
    template = (await db.execute(own.where(ChecklistTemplateItem.unit_type_id == unit.unit_type_id))).scalars().all() or (await db.execute(own.where(ChecklistTemplateItem.unit_type_id.is_(None)))).scalars().all()
    for n, c in enumerate(template):
        db.add(InspectionItem(inspection_id=i.id, section="CONDITION", area_en=c.area_en, area_km=c.area_km, name_en=c.name_en, name_km=c.name_km, required=c.required, sort_order=n))
    for n, x in enumerate((await db.execute(select(UnitInventoryItem).where(UnitInventoryItem.unit_id == unit.id, UnitInventoryItem.is_active.is_(True)).order_by(UnitInventoryItem.name_en))).scalars()):
        db.add(InspectionItem(inspection_id=i.id, section="INVENTORY", name_en=x.name_en, name_km=x.name_km, required=True, expected_quantity=x.quantity, inventory_item_id=x.id, sort_order=n))
    mail = await _notify(db, i, "Move-in inspection")
    await audit(db, cu, "inspection.scheduled", "Inspection", i.id, new=payload.model_dump())
    await db.commit()
    await _mail_tenant(db, i, mail)
    return ok({"id": str(i.id), "status": i.status, "tenant_notified": bool(mail)})


# ------------------------------------------------------------------------------- one inspection
@router.get("/inspections/{inspection_id}")
async def get_inspection(inspection_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("inspections", "view")), db: AsyncSession = Depends(get_db)):
    i = await scoped_inspection(db, cu, inspection_id)
    c = await _content(db, i)
    unit = await db.get(RentableUnit, i.unit_id)
    names = dict((await db.execute(select(User.id, User.username))).tuples().all())
    photos: Dict[Optional[uuid.UUID], list] = {}
    for p in c["photos"]:
        photos.setdefault(p.item_id, []).append(str(p.attachment_id))
    return ok({**(await _list_rows(db, [i]))[0], "completed_by": names.get(i.completed_by), "electricity_meter": unit.electricity_meter, "water_meter": unit.water_meter,
               "items": [{**row(x), "photos": photos.get(x.id, [])} for x in c["items"]], "photos": photos.get(None, []), "readings": [row(x) for x in c["readings"]], "keys": [row(x) for x in c["keys"]],
               "notes": [{**row(x), "author": names.get(x.created_by)} for x in c["notes"]], "missing": await _missing(db, i, c) if i.status in ("SCHEDULED", "IN_PROGRESS") else []})


@router.patch("/inspections/{inspection_id}")
async def save_inspection(inspection_id: uuid.UUID, payload: InspectionUpdate, request: Request, cu: CurrentUser = Depends(require_permission("inspections", "create")), db: AsyncSession = Depends(get_db)):
    i = await scoped_inspection(db, cu, inspection_id, lock=True)
    _open(i)
    check_version(request, i)
    values = payload.model_dump(exclude_unset=True, include={"scheduled_on", "scheduled_time", "inspector_id", "move_in_date", "remarks"})
    if values.get("inspector_id"):
        await check_user(db, values["inspector_id"])
    old, new = apply_changes(i, values)
    recorded = {"items", "readings", "keys"} & payload.model_fields_set
    if recorded and i.acknowledged_by:
        # The tenant confirmed another record than this one, so the confirmation has to be given again.
        i.acknowledged_by = i.acknowledged_on = i.acknowledge_method = i.signature_attachment_id = None
        new["acknowledgement"] = "removed"
    if payload.items is not None:
        items = {x.id: x for x in (await db.execute(select(InspectionItem).where(InspectionItem.inspection_id == i.id))).scalars()}
        for x in payload.items:
            if x.id not in items:
                raise unprocessable("INVALID_ITEM", "The item does not belong to this inspection")
            b, n = apply_changes(items[x.id], x.model_dump(exclude_unset=True, exclude={"id"}))
            if n:
                old[items[x.id].name_en], new[items[x.id].name_en] = b, n
    if payload.readings is not None:
        if len({r.utility for r in payload.readings}) != len(payload.readings):
            raise unprocessable("DUPLICATE_READING", "One reading per meter")
        await db.execute(delete(OpeningReading).where(OpeningReading.inspection_id == i.id))
        db.add_all(OpeningReading(inspection_id=i.id, unit_id=i.unit_id, **r.model_dump()) for r in payload.readings)
        new["readings"] = [r.model_dump() for r in payload.readings]
    if payload.keys is not None:
        await db.execute(delete(KeyHandover).where(KeyHandover.inspection_id == i.id))
        db.add_all(KeyHandover(inspection_id=i.id, unit_id=i.unit_id, agreement_id=i.agreement_id, quantity_returned=0, **k.model_dump()) for k in payload.keys)
        new["keys"] = [k.model_dump() for k in payload.keys]
    if recorded:
        i.status = "IN_PROGRESS"
    mail = await _notify(db, i, "Move-in inspection changed") if {"scheduled_on", "scheduled_time", "inspector_id"} & set(new) else None
    await audit(db, cu, "inspection.updated", "Inspection", i.id, old=old, new=new)
    await db.commit()
    await _mail_tenant(db, i, mail)
    return ok({"id": str(i.id), "status": i.status, "row_version": i.row_version})


@router.post("/inspections/{inspection_id}/photos", status_code=201)
async def link_photo(inspection_id: uuid.UUID, payload: PhotoIn, cu: CurrentUser = Depends(require_permission("inspections", "create")), db: AsyncSession = Depends(get_db)):
    """The picture is uploaded as a document of the inspection first; this ties it to an item."""
    i = await scoped_inspection(db, cu, inspection_id, lock=True)
    _open(i)
    await _own_file(db, i, payload.attachment_id, True)
    if payload.item_id and not (await db.execute(select(InspectionItem.id).where(InspectionItem.id == payload.item_id, InspectionItem.inspection_id == i.id))).first():
        raise unprocessable("INVALID_ITEM", "The item does not belong to this inspection")
    if (await db.execute(select(InspectionPhoto.id).where(InspectionPhoto.attachment_id == payload.attachment_id))).first():
        raise conflict("DUPLICATE_PHOTO", "This picture is already used")
    db.add(InspectionPhoto(inspection_id=i.id, item_id=payload.item_id, attachment_id=payload.attachment_id, created_by=cu.id))
    await audit(db, cu, "inspection.photo_added", "Inspection", i.id, new=payload.model_dump())
    await db.commit()
    return ok({"attachment_id": str(payload.attachment_id)})


@router.post("/inspections/{inspection_id}/acknowledge")
async def acknowledge(inspection_id: uuid.UUID, payload: AcknowledgeBody, cu: CurrentUser = Depends(require_permission("inspections", "create")), db: AsyncSession = Depends(get_db)):
    i = await scoped_inspection(db, cu, inspection_id, lock=True)
    _open(i)
    if payload.acknowledged_on > date.today():
        raise unprocessable("INVALID_DATE", "The date is in the future", "កាលបរិច្ឆេទស្ថិតនៅពេលអនាគត")
    await _own_file(db, i, payload.attachment_id, payload.method == "SIGNATURE")
    i.acknowledged_by, i.acknowledge_method, i.acknowledged_on, i.signature_attachment_id, i.status = payload.name, payload.method, payload.acknowledged_on, payload.attachment_id, "IN_PROGRESS"
    i.row_version += 1
    await audit(db, cu, "inspection.acknowledged", "Inspection", i.id, new=payload.model_dump())
    await db.commit()
    return ok({"id": str(i.id), "row_version": i.row_version})


@router.post("/inspections/{inspection_id}/complete")
async def complete_inspection(inspection_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("inspections", "create")), db: AsyncSession = Depends(get_db)):
    """Locks the record and sets the unit Occupied (BR-PROP-002)."""
    i = await scoped_inspection(db, cu, inspection_id, lock=True)
    _open(i)
    unit = (await us.lock_units(db, [i.unit_id]))[i.unit_id]
    gaps = await _missing(db, i, await _content(db, i))
    if gaps:
        raise unprocessable("CHECKLIST_INCOMPLETE", "Not finished yet: " + "; ".join(g["message_en"] for g in gaps[:5]), "មិនទាន់រួចរាល់៖ " + "; ".join(g["message_km"] for g in gaps[:5]), {"missing": gaps})
    moved = i.move_in_date or date.today()
    if moved > date.today():
        raise unprocessable("INVALID_DATE", "The move-in date is in the future", "កាលបរិច្ឆេទចូលស្នាក់នៅស្ថិតនៅពេលអនាគត")
    if unit.status == "UNDER_MAINTENANCE":
        raise conflict("UNIT_UNDER_MAINTENANCE", "Finish the maintenance of the unit first", "ត្រូវបញ្ចប់ការថែទាំបន្ទប់ជាមុនសិន")
    capacity = (await db.execute(select(UnitType.capacity).where(UnitType.id == unit.unit_type_id))).scalar_one()
    if unit.status == "OCCUPIED" and capacity == 1:
        raise conflict("UNIT_OCCUPIED", "The previous tenant has not moved out", "អ្នកជួលមុនមិនទាន់ចាកចេញ")
    i.status, i.completed_at, i.completed_by, i.move_in_date = "COMPLETED", utc_now(), cu.id, moved
    i.row_version += 1
    au = (await db.execute(select(AgreementUnit).where(AgreementUnit.agreement_id == i.agreement_id, AgreementUnit.unit_id == i.unit_id))).scalar_one()
    au.moved_in_on = moved
    await audit(db, cu, "movein.completed", "Inspection", i.id, new={"unit": unit.code, "agreement_id": i.agreement_id, "move_in_date": moved, "acknowledged_by": i.acknowledged_by})
    if unit.status != "OCCUPIED":
        a = await db.get(RentalAgreement, i.agreement_id)
        await us.set_status(db, cu, unit, "OCCUPIED", f"Move-in completed, agreement {a.agreement_no}")
    await db.commit()
    return ok({"id": str(i.id), "status": i.status, "unit_status": unit.status})


@router.post("/inspections/{inspection_id}/cancel")
async def cancel_inspection(inspection_id: uuid.UUID, payload: ReasonBody, cu: CurrentUser = Depends(require_permission("inspections", "create")), db: AsyncSession = Depends(get_db)):
    i = await scoped_inspection(db, cu, inspection_id, lock=True)
    _open(i)
    old, i.status, i.cancel_reason = i.status, "CANCELLED", payload.reason
    i.row_version += 1
    await audit(db, cu, "inspection.cancelled", "Inspection", i.id, old={"status": old}, new={"status": i.status}, reason=payload.reason)
    await db.commit()
    return ok({"id": str(i.id), "status": i.status})


@router.post("/inspections/{inspection_id}/notes", status_code=201)
async def add_note(inspection_id: uuid.UUID, payload: NoteBody, cu: CurrentUser = Depends(require_permission("inspections", "create")), db: AsyncSession = Depends(get_db)):
    i = await scoped_inspection(db, cu, inspection_id)
    n = InspectionNote(inspection_id=i.id, body=payload.body, created_by=cu.id)
    db.add(n)
    await audit(db, cu, "inspection.note_added", "Inspection", i.id, new={"note": payload.body})
    await db.commit()
    return ok(row(n))


CONDITIONS_KM = {"GOOD": "ល្អ", "FAIR": "មធ្យម", "DAMAGED": "ខូច", "MISSING": "បាត់"}


@router.get("/inspections/{inspection_id}/report")
async def inspection_report(inspection_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("inspections", "view")), db: AsyncSession = Depends(get_db)):
    """Bilingual move-in record, also used as the form the tenant signs."""
    i = await scoped_inspection(db, cu, inspection_id)
    info, c = (await _list_rows(db, [i]))[0], await _content(db, i)
    company = await db.get(Company, (await db.get(Property, i.property_id)).company_id)
    photo_count: Dict[Optional[uuid.UUID], int] = {}
    for p in c["photos"]:
        photo_count[p.item_id] = photo_count.get(p.item_id, 0) + 1

    def two(km: Optional[str], en: Optional[str]) -> str:
        return " / ".join(dict.fromkeys(x for x in (km, en) if x))

    def state(x: InspectionItem) -> str:
        return two(CONDITIONS_KM[x.condition], x.condition.title()) if x.condition else ""

    blocks: List[tuple] = [
        ("title", "កំណត់ត្រាចូលស្នាក់នៅ / Move-in record"), ("text", two(company.legal_name_km, company.legal_name_en)),
        ("text", f"កិច្ចសន្យា / Agreement: {info['agreement_no']}"), ("text", f"អចលនទ្រព្យ / Property: {info['property_code']} {two(info['property_name_km'], info['property_name_en'])}   បន្ទប់ / Unit: {info['unit_code']}"),
        ("text", f"អ្នកជួល / Tenant: {two(info['tenant_km'], info['tenant_en'])}"), ("text", f"កាលបរិច្ឆេទចូលស្នាក់នៅ / Move-in date: {i.move_in_date:%d/%m/%Y}" if i.move_in_date else ""),
        ("heading", "ស្ថានភាពបន្ទប់ / Condition"),
        ("table", ["ទីតាំង / Area", "ចំណុច / Item", "ស្ថានភាព / Condition", "កំណត់ចំណាំ / Notes", "រូបថត / Photos"], [[two(x.area_km, x.area_en), two(x.name_km, x.name_en), state(x), x.notes or "", str(photo_count.get(x.id, 0) or "")] for x in c["items"] if x.section == "CONDITION"]),
    ]
    inventory = [x for x in c["items"] if x.section == "INVENTORY"]
    if inventory:
        blocks += [("heading", "សម្ភារៈ / Inventory"), ("table", ["ឈ្មោះ / Item", "ចំនួន / Quantity", "ស្ថានភាព / Condition", "កំណត់ចំណាំ / Notes"], [[two(x.name_km, x.name_en), f"{'' if x.quantity is None else x.quantity} ({x.expected_quantity})", state(x), x.notes or ""] for x in inventory])]
    if c["readings"]:
        blocks += [("heading", "លេខកុងទ័រដំបូង / Opening meter readings"), ("table", ["ប្រភេទ / Utility", "កុងទ័រ / Meter", "លេខអាន / Reading", "កាលបរិច្ឆេទ / Date"], [[{"ELECTRICITY": "ភ្លើង / Electricity", "WATER": "ទឹក / Water"}[r.utility], r.meter_no or "", f"{r.reading:f}", f"{r.read_on:%d/%m/%Y}"] for r in c["readings"]])]
    if c["keys"]:
        blocks += [("heading", "សោ / Keys"), ("table", ["ប្រភេទ / Type", "ពិពណ៌នា / Description", "ចំនួន / Issued", "កាលបរិច្ឆេទ / Date"], [[{"KEY": "សោ / Key", "CARD": "កាត / Card", "REMOTE": "តេឡេ / Remote"}[k.key_type], k.description, str(k.quantity_issued), f"{k.issued_on:%d/%m/%Y}"] for k in c["keys"]])]
    blocks += [("text", i.remarks)] if i.remarks else []
    blocks += [("heading", "កំណត់ចំណាំក្រោយបញ្ចប់ / Notes after completion"), *(("text", f"{n.created_at:%d/%m/%Y}  {n.body}") for n in c["notes"])] if c["notes"] else []
    if i.acknowledged_by:
        blocks.append(("text", f"ទទួលស្គាល់ដោយ / Acknowledged by: {i.acknowledged_by}, {i.acknowledged_on:%d/%m/%Y}"))
    blocks.append(("signatures", ["អ្នកត្រួតពិនិត្យ / Inspector", "អ្នកជួល / Tenant"]))
    pdf = render_blocks_pdf([b for b in blocks if b[1]], f"{info['agreement_no']} - {info['unit_code']}", "" if i.status == "COMPLETED" else "មិនទាន់បញ្ចប់ / NOT COMPLETED")
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="move-in-{info["unit_code"]}.pdf"'})
