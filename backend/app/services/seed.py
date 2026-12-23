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
from app.models.auth import ApprovalLimit, PasswordHistory, Role, RolePermission, User, UserPropertyAccess, UserRole
from app.models.base import utc_now
from app.models.document import DocumentCategory
from app.models.org import Branch, Company, Currency, ExchangeRate, FeeCode, RentalTermDefault
from app.models.property import Building, Property, PropertyType
from app.models.tenant import Tenant, TenantAddress, TenantContact, TenantIdentification, TenantRelationship
from app.services.common import audit, get_system_settings
from app.services.numbering import create_default_sequences, next_number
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


async def seed_initial_data(db: AsyncSession) -> None:
    roles = await sync_roles_and_permissions(db)
    await seed_reference_data(db)
    if get_settings().SEED_DEMO_DATA and get_settings().ENVIRONMENT != "production":
        if (await db.execute(select(Company.id).limit(1))).first() is None and (await db.execute(select(User.id).limit(1))).first() is None:
            await seed_demo_data(db, roles)
    # __SEED_MASTER_DATA__
    await db.commit()
