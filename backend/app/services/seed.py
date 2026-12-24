"""Idempotent start-up data.

Reference data (roles, currencies, property types, document categories) is always created when missing.
Demo data (company, users, properties, tenants) is created only when SEED_DEMO_DATA is on and no company exists.
"""
from datetime import date, timedelta
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.rbac import DEFAULT_RBAC_MATRIX, MODULES, ROLE_DEFINITIONS, parse_flags
from app.core.security import blind_index, encrypt_text, hash_password, mask_number
from app.models.expense import ExpenseCategory
from app.models.maintenance import MaintenanceCategory
from app.models.utility import UtilityRate, UtilityType
from app.models.auth import ApprovalLimit, PasswordHistory, Role, RolePermission, User, UserPropertyAccess, UserRole
from app.models.base import utc_now
from app.models.document import DocumentCategory
from app.models.finance import Account, BankAccount
from app.models.org import Branch, Company, Currency, ExchangeRate, FeeCode, RentalTermDefault
from app.models.property import Building, Property, PropertyType
from app.models.inspection import ChecklistTemplateItem
from app.models.tenant import Tenant, TenantAddress, TenantContact, TenantIdentification, TenantRelationship
from app.models.unit import RentableUnit, UnitAttributeDefinition, UnitAttributeValue, UnitBasePrice, UnitInventoryItem, UnitStatusHistory, UnitType
from app.services.common import audit, get_system_settings
from app.services.deposit_service import bring_in_old_funds
from app.services.messaging import ensure_rules
from app.services.numbering import create_default_sequences, next_number
from app.services.utility_service import bring_in_meters
from app.services.posting import ensure_accounts
from app.services.tenant_service import contact_key, name_key

# One shared password for the demo accounts. Keep in sync with DEMO_ACCOUNTS in frontend/src/app/login/page.tsx and README.md.
DEMO_PASSWORD = "Rental@Demo2026"

# (username, role, name EN, name KM, scope)  scope: COMPANY, a branch code, or a property code
SEED_USERS = [
    ("sysadmin", "SYSADMIN", "Sokha Admin", "សុខា អ្នកគ្រប់គ្រង", "COMPANY"),
    ("owner", "OWNER", "Chan Dara", "ចាន់ ដារ៉ា", "COMPANY"),
    ("gm", "GM", "Kim Sreymom", "គឹម ស្រីមុំ", "COMPANY"),
    ("propmgr", "PROPMGR", "Heng Visal", "ហេង វិសាល", "PP1"),
    ("rentoff", "RENTOFF", "Ly Bopha", "លី បុប្ផា", "PP1"),
    ("accountant", "ACCT", "Nuon Pisey", "នួន ពិសី", "COMPANY"),
    ("cashier", "CASHIER", "Sao Channary", "សៅ ចាន់ណារី", "PP1"),
    ("maint", "MAINT", "Phan Rithy", "ផាន់ រិទ្ធី", "PP1"),
    ("inspector", "INSPECT", "Meas Sophal", "មាស សុផល", "PP1"),
    ("auditor", "AUDITOR", "Tep Vanna", "ទេព វណ្ណា", "COMPANY"),
    ("viewer", "READONLY", "Ros Kunthea", "រស់ គន្ធា", "PP1"),
    # __SEED_USERS__
]

CURRENCIES = [("USD", "US Dollar", "ដុល្លារអាមេរិក", "$", 2, "0.01"), ("KHR", "Cambodian Riel", "រៀល", "៛", 0, "100")]

PROPERTY_TYPES = [
    ("APARTMENT", "Apartment building", "អគារផ្ទះល្វែង"), ("HOUSE", "House or villa", "ផ្ទះ ឬវីឡា"), ("OFFICE", "Office building", "អគារការិយាល័យ"),
    ("SHOPHOUSE", "Shophouse", "ផ្ទះអាជីវកម្ម"), ("RETAIL", "Retail or market space", "ទីតាំងលក់ដូរ"), ("WAREHOUSE", "Warehouse", "ឃ្លាំង"),
    ("LAND", "Land", "ដី"), ("PARKING", "Parking", "ចំណតយានយន្ត"),
]

# FR-DOC-001. No retention period is preset: it is a legal decision (D-20).
DOCUMENT_CATEGORIES = [
    ("TENANT_ID", "Tenant identification", "អត្តសញ្ញាណអ្នកជួល", "RESTRICTED"),
    ("AGREEMENT", "Agreements", "កិច្ចសន្យា", "CONFIDENTIAL"),
    ("OWNERSHIP", "Property ownership and management", "កម្មសិទ្ធិ និងការគ្រប់គ្រងអចលនទ្រព្យ", "CONFIDENTIAL"),
    ("INVOICE", "Invoices", "វិក្កយបត្រ", "CONFIDENTIAL"),
    ("RECEIPT", "Receipts", "បង្កាន់ដៃ", "CONFIDENTIAL"),
    ("INSPECTION", "Inspection reports", "របាយការណ៍ត្រួតពិនិត្យ", "INTERNAL"),
    ("MAINTENANCE", "Maintenance records", "កំណត់ត្រាថែទាំ", "INTERNAL"),
    ("UTILITY", "Utility evidence", "ភស្តុតាងទឹកភ្លើង", "INTERNAL"),
    ("SETTLEMENT", "Settlement statements", "របាយការណ៍ទូទាត់", "CONFIDENTIAL"),
    ("TERMINATION", "Termination agreements", "កិច្ចព្រមព្រៀងបញ្ចប់", "CONFIDENTIAL"),
    ("PHOTO", "Photographs", "រូបថត", "INTERNAL"),
    ("LOGO", "Company logo", "និមិត្តសញ្ញាក្រុមហ៊ុន", "INTERNAL"),
]

# FR-PROP-004: (code, EN, KM, capacity, attributes)  attribute: (key, EN, KM, type, unit, required, options)
UNIT_TYPES = [
    ("APARTMENT", "Apartment", "ផ្ទះល្វែង", 1, [("bedrooms", "Bedrooms", "បន្ទប់គេង", "NUMBER", None, True, []), ("bathrooms", "Bathrooms", "បន្ទប់ទឹក", "NUMBER", None, True, []),
                                               ("max_occupancy", "Maximum occupancy", "ចំនួនអ្នកស្នាក់អតិបរមា", "NUMBER", None, False, []), ("balcony", "Balcony", "យ៉រ", "BOOLEAN", None, False, [])]),
    ("ROOM", "Room", "បន្ទប់", 1, [("max_occupancy", "Maximum occupancy", "ចំនួនអ្នកស្នាក់អតិបរមា", "NUMBER", None, True, []), ("private_bathroom", "Private bathroom", "បន្ទប់ទឹកផ្ទាល់ខ្លួន", "BOOLEAN", None, False, [])]),
    ("DORMITORY", "Shared room (beds)", "បន្ទប់រួម (គ្រែ)", 4, [("room_for", "Room for", "សម្រាប់", "CHOICE", None, False, ["Men", "Women", "Mixed"])]),
    ("OFFICE", "Office", "ការិយាល័យ", 1, [("workstations", "Workstations", "កន្លែងធ្វើការ", "NUMBER", None, False, []), ("meeting_rooms", "Meeting rooms", "បន្ទប់ប្រជុំ", "NUMBER", None, False, [])]),
    ("SHOP", "Shop", "ហាង", 1, [("frontage", "Frontage", "ទទឹងមុខហាង", "NUMBER", "m", True, [])]),
    ("WAREHOUSE", "Warehouse", "ឃ្លាំង", 1, [("ceiling_height", "Ceiling height", "កម្ពស់ពិដាន", "NUMBER", "m", True, []), ("loading_bays", "Loading bays", "ច្រកផ្ទុកទំនិញ", "NUMBER", None, False, [])]),
    ("PARKING", "Parking space", "ចំណតយានយន្ត", 1, []),
]

UTILITY_TYPES = [  # (code, EN, KM, unit, method, charge)
    ("ELECTRICITY", "Electricity", "អគ្គិសនី", "kWh", "METERED", "ELECTRICITY"), ("WATER", "Water", "ទឹក", "m3", "METERED", "WATER"), ("SHARED", "Shared cost", "ចំណាយរួម", "share", "SHARED", "SHARED_COST"),
    ("INTERNET", "Internet", "អ៊ីនធឺណិត", "month", "FIXED", "INTERNET"),
]
EXPENSE_CATEGORIES = [  # (code, EN, KM, mapping, capital)
    ("REPAIR", "Repairs", "ជួសជុល", "EXPENSE:REPAIR", False), ("MAINTENANCE", "Maintenance", "ថែទាំ", "EXPENSE:REPAIR", False), ("UTILITY", "Utilities", "ទឹកភ្លើង", "EXPENSE:UTILITY", False),
    ("OPERATING", "Operating costs", "ចំណាយប្រតិបត្តិការ", "EXPENSE:OPERATING", False), ("MANAGEMENT_FEE", "Management fees", "ថ្លៃគ្រប់គ្រង", "EXPENSE:OPERATING", False), ("INSURANCE", "Insurance", "ធានារ៉ាប់រង", "EXPENSE:OPERATING", False),
    ("CLEANING", "Cleaning", "សម្អាត", "EXPENSE:OPERATING", False), ("SHARED_AREA", "Shared areas", "តំបន់រួម", "EXPENSE:OPERATING", False), ("CAPITAL", "Capital improvement", "ការកែលម្អមូលធន", "EXPENSE:CAPITAL", True), ("OTHER", "Other", "ផ្សេងៗ", "EXPENSE:OPERATING", False),
]
MAINTENANCE_CATEGORIES = [
    ("PLUMBING", "Plumbing", "ប្រព័ន្ធទឹក"), ("ELECTRICAL", "Electrical", "ប្រព័ន្ធអគ្គិសនី"), ("AIRCON", "Air conditioning", "ម៉ាស៊ីនត្រជាក់"), ("APPLIANCE", "Appliances and furniture", "ឧបករណ៍ និងគ្រឿងសង្ហារិម"),
    ("DOORS", "Doors, locks and windows", "ទ្វារ សោ និងបង្អួច"), ("STRUCTURE", "Walls, roof and floor", "ជញ្ជាំង ដំបូល និងកម្រាល"), ("LIFT", "Lift", "ជណ្តើរយន្ត"), ("SAFETY", "Fire and safety", "អគ្គិភ័យ និងសុវត្ថិភាព"), ("CLEANING", "Cleaning and pests", "សម្អាត និងសត្វល្អិត"), ("OTHER", "Other", "ផ្សេងៗ"),
]

# The default move-in checklist: (area EN, area KM, item EN, item KM, required)
CHECKLIST = [
    ("Entrance", "ច្រកចូល", "Door and lock", "ទ្វារ និងសោ", True), ("General", "ទូទៅ", "Walls and paint", "ជញ្ជាំង និងថ្នាំលាប", True), ("General", "ទូទៅ", "Floor", "កម្រាលឥដ្ឋ", True),
    ("General", "ទូទៅ", "Ceiling", "ពិដាន", True), ("General", "ទូទៅ", "Windows", "បង្អួច", True), ("General", "ទូទៅ", "Lights and sockets", "ភ្លើង និងព្រីភ្លើង", True),
    ("General", "ទូទៅ", "Air conditioner", "ម៉ាស៊ីនត្រជាក់", False), ("Bathroom", "បន្ទប់ទឹក", "Taps, toilet and drains", "ក្បាលរ៉ូប៊ីណេ បង្គន់ និងលូ", True), ("Kitchen", "ផ្ទះបាយ", "Sink and cupboards", "ឡាបូ និងទូ", False),
    ("Safety", "សុវត្ថិភាព", "Fire extinguisher and exits", "បំពង់ពន្លត់អគ្គិភ័យ និងច្រកចេញ", False),
]


async def sync_roles_and_permissions(db: AsyncSession) -> dict[str, Role]:
    roles: dict[str, Role] = {r.code: r for r in (await db.execute(select(Role))).scalars().all()}
    for code, (name_en, name_km, desc) in ROLE_DEFINITIONS.items():
        if code not in roles:
            roles[code] = Role(code=code, name_en=name_en, name_km=name_km, description=desc, is_system=True)
            db.add(roles[code])
    await db.flush()
    for code, role in roles.items():
        existing = set((await db.execute(select(RolePermission.module).where(RolePermission.role_id == role.id))).scalars())
        matrix = DEFAULT_RBAC_MATRIX.get(code, {})
        # Only modules without a row are added, so changes made in the application survive a restart.
        db.add_all(RolePermission(role_id=role.id, module=m, **parse_flags(matrix.get(m, ""))) for m in MODULES if m not in existing)
    await db.flush()
    return roles


async def seed_reference_data(db: AsyncSession) -> None:
    await get_system_settings(db)

    async def missing(column, rows):
        have = set((await db.execute(select(column))).scalars())
        return [r for r in rows if r[0] not in have]

    for code, en, km, symbol, units, rounding in await missing(Currency.code, CURRENCIES):
        db.add(Currency(code=code, name_en=en, name_km=km, symbol=symbol, minor_units=units, cash_rounding=Decimal(rounding)))
    for code, en, km in await missing(PropertyType.code, PROPERTY_TYPES):
        db.add(PropertyType(code=code, name_en=en, name_km=km))
    for code, en, km, level in await missing(DocumentCategory.code, DOCUMENT_CATEGORIES):
        db.add(DocumentCategory(code=code, name_en=en, name_km=km, classification=level))
    for code, en, km, capacity, attributes in await missing(UnitType.code, UNIT_TYPES):
        t = UnitType(code=code, name_en=en, name_km=km, capacity=capacity)
        db.add(t)
        await db.flush()
        for n, (key, a_en, a_km, kind, label, required, options) in enumerate(attributes):
            db.add(UnitAttributeDefinition(unit_type_id=t.id, key=key, name_en=a_en, name_km=a_km, data_type=kind, unit_label=label, required=required, options=options, sort_order=n, min_value=0 if kind == "NUMBER" else None))
    for code, en, km, unit, method, charge in await missing(UtilityType.code, UTILITY_TYPES):
        db.add(UtilityType(code=code, name_en=en, name_km=km, unit_of_measure=unit, billing_method=method, charge_code=charge))
    for code, en, km, key, capital in await missing(ExpenseCategory.code, EXPENSE_CATEGORIES):
        db.add(ExpenseCategory(code=code, name_en=en, name_km=km, mapping_key=key, is_capital=capital))
    for code, en, km in await missing(MaintenanceCategory.code, MAINTENANCE_CATEGORIES):
        db.add(MaintenanceCategory(code=code, name_en=en, name_km=km))
    if (await db.execute(select(ChecklistTemplateItem.id).limit(1))).first() is None:
        for n, (area, area_km, name, name_km, required) in enumerate(CHECKLIST):
            db.add(ChecklistTemplateItem(area_en=area, area_km=area_km, name_en=name, name_km=name_km, required=required, sort_order=n))
    await db.flush()


def _address(house: str, street: str, commune: tuple[str, str], district: tuple[str, str], province: tuple[str, str]) -> dict:
    return {
        "en": {"house_no": house, "street": street, "village": None, "commune": commune[0], "district": district[0], "province": province[0]},
        "km": {"house_no": house, "street": street, "village": None, "commune": commune[1], "district": district[1], "province": province[1]},
        "postcode": None,
    }


async def seed_demo_data(db: AsyncSession, roles: dict[str, Role]) -> None:
    pp, sr = ("Phnom Penh", "ភ្នំពេញ"), ("Siem Reap", "សៀមរាប")
    bkk = _address("12", "St. 278", ("Boeung Keng Kang 1", "បឹងកេងកង១"), ("Boeung Keng Kang", "បឹងកេងកង"), pp)
    tk = _address("88", "St. 315", ("Boeung Kak 2", "បឹងកក់២"), ("Tuol Kouk", "ទួលគោក"), pp)
    siem = _address("5", "Sivutha Blvd", ("Svay Dangkum", "ស្វាយដង្គំ"), ("Siem Reap", "សៀមរាប"), sr)

    company = Company(code="DEMO", legal_name_en="Demo Property Rental Co., Ltd.", legal_name_km="ក្រុមហ៊ុន ឌេម៉ូ ជួលអចលនទ្រព្យ", address=bkk, phone="023000000", email="info@example.com")
    db.add(company)
    await db.flush()
    pp1 = Branch(company_id=company.id, code="PP1", name_en="Phnom Penh Branch", name_km="សាខាភ្នំពេញ", address=bkk, phone="023000001")
    sr1 = Branch(company_id=company.id, code="SR1", name_en="Siem Reap Branch", name_km="សាខាសៀមរាប", address=siem, phone="063000001")
    db.add_all([pp1, sr1])
    db.add(RentalTermDefault(company_id=company.id))
    # Demonstration value, not an official rate.
    db.add(ExchangeRate(company_id=company.id, from_currency="USD", to_currency="KHR", rate=Decimal("4100"), effective_date=date.today(), source="Demo value"))
    db.add(FeeCode(company_id=company.id, code="CLEANING", name_en="Cleaning fee", name_km="ថ្លៃសម្អាត"))
    await create_default_sequences(db, company.id)

    users: dict[str, User] = {}
    pwd_hash = hash_password(DEMO_PASSWORD)
    for i, (username, _, en, km, _) in enumerate(SEED_USERS):
        users[username] = User(username=username, email=f"{username}@example.com", password_hash=pwd_hash, password_changed_at=utc_now(), status="ACTIVE",
                               full_name_en=en, full_name_km=km, phone=f"0120000{i:02d}")
    db.add_all(users.values())
    await db.flush()
    branches = {"PP1": pp1, "SR1": sr1}
    for username, role, _, _, scope in SEED_USERS:
        uid = users[username].id
        db.add(PasswordHistory(user_id=uid, password_hash=pwd_hash))
        db.add(UserRole(user_id=uid, role_id=roles[role].id, status="ACTIVE"))
        db.add(UserPropertyAccess(user_id=uid, scope_type="COMPANY" if scope == "COMPANY" else "BRANCH", scope_id=company.id if scope == "COMPANY" else branches[scope].id))
    pp1.manager_user_id = users["propmgr"].id

    # Demonstration limits; the Owner sets the real ones (decision still open in the SRS).
    for limit_type, mgr, gm in (("RENT_DISCOUNT_PCT", 5, 15), ("CREDIT_NOTE", 200, 2000), ("REFUND", 500, 5000), ("DEPOSIT_DEDUCTION", 300, 3000), ("EXPENSE", 300, 5000), ("WRITE_OFF", 0, 500)):
        db.add(ApprovalLimit(role_id=roles["PROPMGR"].id, limit_type=limit_type, amount=Decimal(mgr)))
        db.add(ApprovalLimit(role_id=roles["GM"].id, limit_type=limit_type, amount=Decimal(gm)))
        db.add(ApprovalLimit(role_id=roles["OWNER"].id, limit_type=limit_type, amount=None))

    types = {t.code: t for t in (await db.execute(select(PropertyType))).scalars()}
    props = [
        ("P1", "BKK Garden Apartments", "ផ្ទះល្វែង បឹងកេងកង", "APARTMENT", pp1, bkk, 8, "propmgr"),
        ("P2", "Angkor Shophouses", "ផ្ទះអាជីវកម្ម អង្គរ", "SHOPHOUSE", sr1, siem, 3, None),
        ("P3", "Tuol Kouk Office Center", "មជ្ឈមណ្ឌលការិយាល័យ ទួលគោក", "OFFICE", pp1, tk, 12, "propmgr"),
        ("P4", "Siem Reap Warehouse", "ឃ្លាំង សៀមរាប", "WAREHOUSE", sr1, siem, 1, None),
    ]
    for code, en, km, kind, branch, address, floors, manager in props:
        p = Property(company_id=company.id, branch_id=branch.id, property_type_id=types[kind].id, code=code, name_en=en, name_km=km, address=address,
                     owner_entity="Demo Property Rental Co., Ltd.", floors=floors, manager_user_id=users[manager].id if manager else None)
        db.add(p)
        if code == "P1":
            await db.flush()
            db.add(Building(property_id=p.id, code="A", name_en="Building A", name_km="អគារ ក", floor_labels=["G", "1", "2", "3"]))
            db.add(Building(property_id=p.id, code="B", name_en="Building B", name_km="អគារ ខ", floor_labels=["G", "1", "2", "3"]))
    await db.flush()

    tenants = [
        ("INDIVIDUAL", "Sok Pheakdey", "សុខ ភក្តី", pp1, "092111001", "012345001", None),
        ("INDIVIDUAL", "Keo Socheata", "កែវ សុជាតា", pp1, "092111002", "012345002", None),
        ("BUSINESS", "Mekong Trading Co., Ltd.", "ក្រុមហ៊ុន មេគង្គ ត្រេឌីង", pp1, "092111003", None, "DEMO-REG-0003"),
        ("INDIVIDUAL", "Chea Ratanak", "ជា រតនៈ", sr1, "092111004", "012345004", None),
        ("BUSINESS", "Angkor Crafts Co., Ltd.", "ក្រុមហ៊ុន អង្គរ ក្រាហ្វ", sr1, "092111005", None, "DEMO-REG-0005"),
    ]
    for kind, en, km, branch, phone, id_no, reg in tenants:
        t = Tenant(company_id=company.id, branch_id=branch.id, tenant_code=await next_number(db, "TENANT", company, branch), tenant_type=kind, name_en=en, name_km=km,
                   name_key=name_key(en), name_km_key=name_key(km), registration_no=reg, nationality="Cambodian" if kind == "INDIVIDUAL" else None)
        db.add(t)
        await db.flush()
        db.add(TenantContact(tenant_id=t.id, contact_type="PHONE", value=phone, value_key=contact_key("PHONE", phone), is_primary=True))
        db.add(TenantAddress(tenant_id=t.id, address_type="RESIDENTIAL" if kind == "INDIVIDUAL" else "BUSINESS", address=bkk if branch is pp1 else siem))
        db.add(TenantRelationship(tenant_id=t.id, relation_type="EMERGENCY_CONTACT" if kind == "INDIVIDUAL" else "REPRESENTATIVE", name="Demo Contact", phone="092999000"))
        if id_no:
            db.add(TenantIdentification(tenant_id=t.id, id_type="NATIONAL_ID", number_enc=encrypt_text(id_no), number_hash=blind_index(id_no), number_masked=mask_number(id_no),
                                        issuing_country="Cambodia", expiry_date=date.today() + timedelta(days=1500)))
    await audit(db, None, "system.demo_data_created", "Company", company.id, new={"code": company.code})


async def seed_demo_units(db: AsyncSession) -> None:
    """Units for the demonstration company. Runs once: also for a demo database that was made in Phase 1."""
    company = (await db.execute(select(Company).where(Company.code == "DEMO"))).scalar_one_or_none()
    if company is None or (await db.execute(select(RentableUnit.id).where(RentableUnit.company_id == company.id).limit(1))).first():
        return
    types = {t.code: t for t in (await db.execute(select(UnitType))).scalars()}
    definitions = {(d.unit_type_id, d.key): d for d in (await db.execute(select(UnitAttributeDefinition))).scalars()}
    props = {p.code: p for p in (await db.execute(select(Property).where(Property.company_id == company.id))).scalars()}
    buildings = {(b.property_id, b.code): b for b in (await db.execute(select(Building))).scalars()}
    home, office, shop = {"bedrooms": 2, "bathrooms": 1, "balcony": "true"}, {"workstations": 12}, {"frontage": 5}
    rows = [
        # property, building, code, floor, type, size, price, deposit, status, attributes
        ("P1", "A", "A-101", "1", "APARTMENT", 55, 600, 600, "AVAILABLE", home), ("P1", "A", "A-102", "1", "APARTMENT", 55, 600, 600, "AVAILABLE", home),
        ("P1", "A", "A-103", "1", "APARTMENT", 48, 600, 600, "AVAILABLE", {**home, "bedrooms": 1}), ("P1", "A", "A-201", "2", "APARTMENT", 72, 850, 850, "AVAILABLE", {**home, "bedrooms": 3, "bathrooms": 2}),
        ("P1", "A", "A-202", "2", "APARTMENT", 72, 850, 850, "UNAVAILABLE", {}), ("P1", "B", "B-DORM1", "G", "DORMITORY", 40, 80, 80, "AVAILABLE", {"room_for": "Women"}),
        ("P3", None, "O-301", "3", "OFFICE", 120, 1500, 3000, "AVAILABLE", office), ("P3", None, "O-302", "3", "OFFICE", 90, 1100, 2200, "AVAILABLE", office),
        ("P2", None, "S-01", "G", "SHOP", 60, 900, 1800, "AVAILABLE", shop), ("P2", None, "S-02", "G", "SHOP", 75, 1100, 2200, "AVAILABLE", shop),
        ("P4", None, "W-01", None, "WAREHOUSE", 800, 2400, 4800, "AVAILABLE", {"ceiling_height": 8, "loading_bays": 2}),
    ]
    for prop, building, code, floor, kind, size, price, deposit, status, attributes in rows:
        if prop not in props:
            continue
        p, t = props[prop], types[kind]
        b = buildings.get((p.id, building))
        u = RentableUnit(company_id=company.id, property_id=p.id, building_id=b.id if b else None, unit_type_id=t.id, code=code, floor=floor, size=Decimal(size), base_price=Decimal(price), default_deposit=Decimal(deposit),
                         currency="USD", status=status, furnishing="FURNISHED" if kind in ("APARTMENT", "DORMITORY") else "UNFURNISHED", electricity_meter=f"E-{code}", water_meter=None if kind == "DORMITORY" else f"W-{code}", size_unit="SQM", price_period="MONTHLY", row_version=1)
        db.add(u)
        await db.flush()
        for key, value in attributes.items():
            d = definitions[(t.id, key)]
            db.add(UnitAttributeValue(unit_id=u.id, definition_id=d.id, value=str(value), value_num=Decimal(value) if d.data_type == "NUMBER" else None))
        db.add(UnitStatusHistory(unit_id=u.id, from_status=None, to_status=status, reason="Demo data"))
        db.add(UnitBasePrice(unit_id=u.id, amount=u.base_price, currency="USD", effective_from=date(2026, 1, 1), reason="Demo data"))
        if kind == "APARTMENT":
            for en, km, n in (("Bed", "គ្រែ", 2), ("Wardrobe", "ទូខោអាវ", 1), ("Refrigerator", "ទូទឹកកក", 1)):
                db.add(UnitInventoryItem(unit_id=u.id, name_en=en, name_km=km, quantity=n, condition="GOOD"))
    await db.flush()


async def seed_demo_bank(db: AsyncSession) -> None:
    company = (await db.execute(select(Company).where(Company.code == "DEMO"))).scalar_one_or_none()
    if not get_settings().SEED_DEMO_DATA or get_settings().ENVIRONMENT == "production" or company is None or (await db.execute(select(BankAccount.id).limit(1))).first():
        return
    account = (await db.execute(select(Account.id).where(Account.company_id == company.id, Account.code == "1010"))).scalar_one_or_none()
    if account:
        db.add(BankAccount(company_id=company.id, name="Demo Bank USD", bank_name="Demo Bank", account_holder="Demo Property Rental Co., Ltd.", account_number="000 000 000", currency="USD", account_id=account))


async def seed_demo_prices(db: AsyncSession) -> None:
    company = (await db.execute(select(Company).where(Company.code == "DEMO"))).scalar_one_or_none()
    if not get_settings().SEED_DEMO_DATA or get_settings().ENVIRONMENT == "production" or company is None or (await db.execute(select(UtilityRate.id).limit(1))).first():
        return
    types = {t.code: t.id for t in (await db.execute(select(UtilityType))).scalars()}
    steps = [{"upto": "10", "price": "0.30"}, {"upto": "20", "price": "0.45"}, {"upto": None, "price": "0.60"}]
    for code, method, price, tiers in (("ELECTRICITY", "FLAT", "0.20", []), ("WATER", "TIERED", "0", steps), ("INTERNET", "FIXED", "15", [])):
        db.add(UtilityRate(company_id=company.id, utility_type_id=types[code], method=method, currency="USD", price=Decimal(price), tiers=tiers, effective_from=date(2020, 1, 1), source_reference="Demo price, not a real tariff", status="ACTIVE"))


async def seed_initial_data(db: AsyncSession) -> None:
    roles = await sync_roles_and_permissions(db)
    await seed_reference_data(db)
    if get_settings().SEED_DEMO_DATA and get_settings().ENVIRONMENT != "production":
        if (await db.execute(select(Company.id).limit(1))).first() is None and (await db.execute(select(User.id).limit(1))).first() is None:
            await seed_demo_data(db, roles)
        await seed_demo_units(db)
    for company in (await db.execute(select(Company))).scalars().all():
        await create_default_sequences(db, company.id)
        await ensure_accounts(db, company.id)
    await seed_demo_bank(db)
    await seed_demo_prices(db)
    await db.commit()
    await bring_in_old_funds(db)
    await bring_in_meters(db)
    await ensure_rules(db)
    # __SEED_MASTER_DATA__
    await db.commit()
