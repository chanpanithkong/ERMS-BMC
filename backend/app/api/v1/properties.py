"""Properties and buildings (FR-PROP-001, FR-PROP-002). Units follow in Phase 2."""
import uuid
from datetime import date
from typing import List, Literal, Optional
from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.org import check_user, scoped_branch
from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.exceptions import conflict, unprocessable
from app.models.auth import User
from app.models.org import Branch
from app.models.property import Building, Property, PropertyType
from app.schemas.common import Address, Code, StrictModel, ok
from app.services.common import apply_changes, apply_sort, assert_transition, audit, check_version, deny_as_missing, like, paginate, row

router = APIRouter(tags=["Properties"])
TRANSITIONS = {"ACTIVE": ["INACTIVE"], "INACTIVE": ["ACTIVE"]}


class PropertyFields(StrictModel):
    name_km: Optional[str] = Field(default=None, max_length=150)
    address: Address = Field(default_factory=Address)
    owner_entity: Optional[str] = Field(default=None, max_length=150)
    manager_user_id: Optional[uuid.UUID] = None
    floors: Optional[int] = Field(default=None, ge=1, le=200)
    description: Optional[str] = Field(default=None, max_length=4000)
    acquisition_date: Optional[date] = None
    registration_no: Optional[str] = Field(default=None, max_length=80)
    notes: Optional[str] = Field(default=None, max_length=4000)


class PropertyCreate(PropertyFields):
    code: Code
    name_en: str = Field(..., min_length=2, max_length=150)
    branch_id: uuid.UUID
    property_type_id: uuid.UUID


class PropertyUpdate(PropertyFields):
    name_en: str = Field(default="", min_length=2, max_length=150)
    branch_id: uuid.UUID = Field(default=None)
    property_type_id: uuid.UUID = Field(default=None)


class StatusBody(StrictModel):
    to_status: Literal["ACTIVE", "INACTIVE"]
    reason: str = Field(..., min_length=3, max_length=500)


class BuildingBody(StrictModel):
    code: Code
    name_en: str = Field(..., min_length=1, max_length=120)
    name_km: Optional[str] = Field(default=None, max_length=120)
    floor_labels: List[str] = Field(default_factory=list, max_length=200)
    is_active: bool = True


class TypeBody(StrictModel):
    code: Code
    name_en: str = Field(..., min_length=2, max_length=80)
    name_km: Optional[str] = Field(default=None, max_length=80)
    is_active: bool = True


async def scoped_property(db: AsyncSession, cu: CurrentUser, property_id: uuid.UUID, lock: bool = False) -> Property:
    stmt = select(Property).where(Property.id == property_id, cu.property_filter())
    p = (await db.execute(stmt.with_for_update() if lock else stmt)).scalar_one_or_none()
    if p is None:
        raise await deny_as_missing(db, cu, "Property", property_id, "Property")
    return p


async def _check_type(db: AsyncSession, type_id: uuid.UUID) -> None:
    if not (await db.execute(select(PropertyType.id).where(PropertyType.id == type_id, PropertyType.is_active.is_(True)))).first():
        raise unprocessable("INVALID_PROPERTY_TYPE", "Choose an active property type")


async def _labels(db: AsyncSession, rows: list[Property]) -> list[dict]:
    types = {t.id: t for t in (await db.execute(select(PropertyType))).scalars()}
    branches = dict((await db.execute(select(Branch.id, Branch.code).where(Branch.id.in_({r.branch_id for r in rows})))).tuples().all())
    managers = dict((await db.execute(select(User.id, User.full_name_en).where(User.id.in_({r.manager_user_id for r in rows if r.manager_user_id})))).tuples().all())
    return [{**row(r), "type_name_en": types[r.property_type_id].name_en, "type_name_km": types[r.property_type_id].name_km,
             "branch_code": branches.get(r.branch_id), "manager_name": managers.get(r.manager_user_id)} for r in rows]


# ------------------------------------------------------------------------------- types
@router.get("/property-types")
async def list_types(cu: CurrentUser = Depends(require_permission("properties", "view")), db: AsyncSession = Depends(get_db)):
    return ok([row(r) for r in (await db.execute(select(PropertyType).order_by(PropertyType.name_en))).scalars()])


@router.put("/property-types")
async def save_type(payload: TypeBody, cu: CurrentUser = Depends(require_permission("settings", "update")), db: AsyncSession = Depends(get_db)):
    t = (await db.execute(select(PropertyType).where(PropertyType.code == payload.code))).scalar_one_or_none()
    if t is None:
        t = PropertyType(**payload.model_dump(), created_by=cu.id)
        db.add(t)
        old, new = None, payload.model_dump()
    else:
        old, new = apply_changes(t, payload.model_dump())
    await audit(db, cu, "property_type.saved", "PropertyType", t.id, old=old, new=new)
    await db.commit()
    return ok(row(t))


@router.get("/property-managers")
async def list_manager_choices(cu: CurrentUser = Depends(require_permission("properties", "view")), db: AsyncSession = Depends(get_db)):
    """Names for the manager picker; no other account data."""
    rows = (await db.execute(select(User.id, User.full_name_en, User.full_name_km).where(User.status == "ACTIVE").order_by(User.full_name_en))).all()
    return ok([{"id": str(i), "name_en": en, "name_km": km} for i, en, km in rows])


# ------------------------------------------------------------------------------- properties
@router.get("/properties")
async def list_properties(
    q: Optional[str] = None, branch_id: Optional[uuid.UUID] = None, property_type_id: Optional[uuid.UUID] = None,
    status: Optional[Literal["ACTIVE", "INACTIVE"]] = None, sort: Optional[str] = None, page: int = 1, page_size: int = 25,
    cu: CurrentUser = Depends(require_permission("properties", "view")), db: AsyncSession = Depends(get_db),
):
    stmt = select(Property).where(cu.property_filter())
    if q:
        stmt = stmt.where(or_(*(c.ilike(like(q), escape="\\") for c in (Property.code, Property.name_en, Property.name_km, Property.owner_entity))))
    if branch_id:
        stmt = stmt.where(Property.branch_id == branch_id)
    if property_type_id:
        stmt = stmt.where(Property.property_type_id == property_type_id)
    if status:
        stmt = stmt.where(Property.status == status)
    stmt = apply_sort(stmt, Property, sort, ("code", "name_en", "status", "created_at"), "code")
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    return ok(await _labels(db, rows), page=page, page_size=page_size, total=total)


@router.post("/properties", status_code=201)
async def create_property(payload: PropertyCreate, cu: CurrentUser = Depends(require_permission("properties", "create")), db: AsyncSession = Depends(get_db)):
    branch = await scoped_branch(db, cu, payload.branch_id)
    if branch.id not in cu.scopes["BRANCH"] and branch.company_id not in cu.scopes["COMPANY"]:
        # Access to single properties does not include adding new ones to their branch.
        raise unprocessable("BRANCH_ACCESS_REQUIRED", "You need access to the whole branch to add a property")
    if not branch.is_active:
        raise unprocessable("BRANCH_INACTIVE", "The branch is closed")
    await _check_type(db, payload.property_type_id)
    await check_user(db, payload.manager_user_id)
    if (await db.execute(select(Property.id).where(Property.company_id == branch.company_id, Property.code == payload.code))).first():
        raise conflict("DUPLICATE_CODE", "Property code already exists in this company", "លេខកូដអចលនទ្រព្យមានរួចហើយ")
    p = Property(**payload.model_dump(), company_id=branch.company_id, created_by=cu.id)
    db.add(p)
    await audit(db, cu, "property.created", "Property", p.id, new=payload.model_dump())
    await db.commit()
    return ok((await _labels(db, [p]))[0])


@router.get("/properties/{property_id}")
async def get_property(property_id: uuid.UUID, cu: CurrentUser = Depends(require_permission("properties", "view")), db: AsyncSession = Depends(get_db)):
    p = await scoped_property(db, cu, property_id)
    buildings = (await db.execute(select(Building).where(Building.property_id == p.id).order_by(Building.code))).scalars()
    return ok({**(await _labels(db, [p]))[0], "buildings": [row(b) for b in buildings]})


@router.patch("/properties/{property_id}")
async def update_property(property_id: uuid.UUID, payload: PropertyUpdate, request: Request, cu: CurrentUser = Depends(require_permission("properties", "update")), db: AsyncSession = Depends(get_db)):
    p = await scoped_property(db, cu, property_id, lock=True)
    check_version(request, p)
    values = payload.model_dump(exclude_unset=True)
    if values.get("branch_id", p.branch_id) != p.branch_id:
        branch = await scoped_branch(db, cu, values["branch_id"])
        if branch.company_id != p.company_id:
            raise unprocessable("OTHER_COMPANY", "A property cannot move to another company")
        if not branch.is_active:
            raise unprocessable("BRANCH_INACTIVE", "The branch is closed")
    if "property_type_id" in values and values["property_type_id"] != p.property_type_id:
        await _check_type(db, values["property_type_id"])
    if values.get("manager_user_id") and values["manager_user_id"] != p.manager_user_id:
        await check_user(db, values["manager_user_id"])
    old, new = apply_changes(p, values)
    await audit(db, cu, "property.updated", "Property", p.id, old=old, new=new)
    await db.commit()
    return ok((await _labels(db, [p]))[0])


@router.post("/properties/{property_id}/status")
async def change_property_status(property_id: uuid.UUID, payload: StatusBody, cu: CurrentUser = Depends(require_permission("properties", "approve")), db: AsyncSession = Depends(get_db)):
    p = await scoped_property(db, cu, property_id, lock=True)
    assert_transition(TRANSITIONS, p.status, payload.to_status, "Property")
    old, p.status = p.status, payload.to_status
    p.row_version += 1
    await audit(db, cu, "property.status_changed", "Property", p.id, old={"status": old}, new={"status": p.status}, reason=payload.reason)
    await db.commit()
    return ok({"id": str(p.id), "status": p.status})


# ------------------------------------------------------------------------------- buildings
@router.post("/properties/{property_id}/buildings", status_code=201)
async def add_building(property_id: uuid.UUID, payload: BuildingBody, cu: CurrentUser = Depends(require_permission("properties", "update")), db: AsyncSession = Depends(get_db)):
    p = await scoped_property(db, cu, property_id)
    if (await db.execute(select(Building.id).where(Building.property_id == p.id, Building.code == payload.code))).first():
        raise conflict("DUPLICATE_CODE", "Building code already exists in this property")
    b = Building(**payload.model_dump(), property_id=p.id, created_by=cu.id)
    db.add(b)
    await audit(db, cu, "building.created", "Property", p.id, new=payload.model_dump())
    await db.commit()
    return ok(row(b))


@router.put("/properties/{property_id}/buildings/{building_id}")
async def update_building(property_id: uuid.UUID, building_id: uuid.UUID, payload: BuildingBody, cu: CurrentUser = Depends(require_permission("properties", "update")), db: AsyncSession = Depends(get_db)):
    p = await scoped_property(db, cu, property_id)
    b = (await db.execute(select(Building).where(Building.id == building_id, Building.property_id == p.id).with_for_update())).scalar_one_or_none()
    if b is None:
        raise await deny_as_missing(db, cu, "Building", building_id, "Building")
    if payload.code != b.code:
        raise unprocessable("READ_ONLY_FIELD", "The building code cannot be changed")
    old, new = apply_changes(b, payload.model_dump())
    await audit(db, cu, "building.updated", "Property", p.id, old=old, new=new)
    await db.commit()
    return ok(row(b))
