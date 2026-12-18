"""
Instructor weekly timetable PDF: Mon–Sun branding, data assembly, auth.
"""
import uuid
from datetime import date, time, timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

TEST_DATABASE_URL = "sqlite+aiosqlite:///./test_weekly_timetable.db"
engine = create_async_engine(TEST_DATABASE_URL, echo=False)
TestSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

from app.main import app
from app.database import get_db, Base
from app.core.roles import UserRole
from app.core.security import create_access_token, get_password_hash
from app.models.user import User
from app.models.admin import Admin
from app.models.instructor import Instructor
from app.models.student import Student
from app.models.enrollment import Enrollment
from app.models.class_schedule import ClassSchedule
from app.models.session import ClassSession
from app.services.timetable import monday_of, weekly_timetable_payload


async def override_get_db():
    async with TestSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


app.dependency_overrides[get_db] = override_get_db


@pytest_asyncio.fixture(autouse=True)
async def setup_database():
    app.dependency_overrides[get_db] = override_get_db
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield
    app.dependency_overrides.pop(get_db, None)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


def _make_token(user: User) -> str:
    return create_access_token(
        data={"sub": str(user.id), "role": user.role.value},
        expires_delta=timedelta(minutes=30),
    )


def auth(user: User) -> dict:
    return {"Authorization": f"Bearer {_make_token(user)}"}


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest_asyncio.fixture
async def setup_world():
    async with TestSessionLocal() as db:
        admin_u = User(username="wtadmin", hashed_password=get_password_hash("x"),
                       role=UserRole.ADMIN, is_active=True, must_change_pin=False)
        db.add(admin_u)
        await db.flush()
        db.add(Admin(user_id=admin_u.id, first_name="WT", last_name="Admin",
                     admin_level="super_admin", is_active=True))

        inst_u = User(username="wtinst", hashed_password=get_password_hash("x"),
                      role=UserRole.INSTRUCTOR, is_active=True, must_change_pin=False)
        db.add(inst_u)
        await db.flush()
        inst = Instructor(user_id=inst_u.id, first_name="Time", last_name="Table",
                          specializations="Piano", is_active=True)
        db.add(inst)

        other_u = User(username="wtelse", hashed_password=get_password_hash("x"),
                       role=UserRole.INSTRUCTOR, is_active=True, must_change_pin=False)
        db.add(other_u)
        await db.flush()
        other = Instructor(user_id=other_u.id, first_name="Oth", last_name="Er",
                           specializations="Guitar", is_active=True)
        db.add(other)

        stu_u = User(username="CMA-7101", hashed_password=get_password_hash("1"),
                     role=UserRole.STUDENT, is_active=True, must_change_pin=False)
        db.add(stu_u)
        await db.flush()
        stu = Student(user_id=stu_u.id, cma_registration_id="CMA-2026-7101",
                      first_name="Week", last_name="Day", status="active")
        db.add(stu)
        await db.flush()
        enr = Enrollment(student_id=stu.id, programme_id="piano", programme_name="Piano",
                         instructor_id=inst.id, fee_plan="4_classes", fee_amount=4500,
                         status="active")
        db.add(enr)
        await db.commit()
        return {"admin": admin_u, "instructor": inst_u, "instructor_id": inst.id,
                "other": other_u, "other_id": other.id,
                "student_id": stu.id, "enrollment_id": enr.id}


async def _mk_session(w, day_offset, start=(17, 0), end=(18, 0), status="scheduled", is_online=False, location=None):
    async with TestSessionLocal() as db:
        s = ClassSession(enrollment_id=w["enrollment_id"], student_id=w["student_id"],
                         instructor_id=w["instructor_id"],
                         scheduled_date=monday_of(None) + timedelta(days=day_offset),
                         scheduled_start=time(*start), scheduled_end=time(*end),
                         status=status, is_online=is_online, location=location)
        db.add(s)
        await db.commit()
        return s


async def _mk_pattern(w, day="wednesday", start=(16, 30), end=(17, 30), is_online=True):
    async with TestSessionLocal() as db:
        row = ClassSchedule(enrollment_id=w["enrollment_id"], instructor_id=w["instructor_id"],
                            day_of_week=day, start_time=time(*start), end_time=time(*end),
                            frequency="weekly", is_active=True, is_online=is_online)
        db.add(row)
        await db.commit()
        return row


# ---------------------------------------------------------------------------
# Endpoint delivers a real PDF
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_instructor_downloads_own_timetable_pdf(client, setup_world):
    w = setup_world
    r = await client.get("/api/v1/sessions/weekly-timetable", headers=auth(w["instructor"]))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert "attachment" in r.headers.get("content-disposition", "")
    assert "ChankArts-Timetable-" in r.headers.get("content-disposition", "")
    assert r.content[:5] == b"%PDF-"
    assert len(r.content) > 1500


@pytest.mark.asyncio
async def test_timetable_with_classes_and_pattern(client, setup_world):
    w = setup_world
    await _mk_session(w, 1, start=(17, 0), end=(18, 0))            # Tuesday
    await _mk_session(w, 2, start=(10, 30), end=(11, 30),
                      status="rescheduling_required")              # Wednesday, pending
    await _mk_pattern(w)                                           # fixed Wednesday row
    r = await client.get("/api/v1/sessions/weekly-timetable", headers=auth(w["instructor"]))
    assert r.status_code == 200
    assert r.content[:5] == b"%PDF-"
    # more content than the empty-week baseline
    async with TestSessionLocal() as db:
        from app.models.instructor import Instructor as Ins
        ins = (await db.execute(select(Ins).where(Ins.id == w["instructor_id"]))).scalar_one()
        payload = await weekly_timetable_payload(db, ins, None)
    assert len(payload["sessions"]) == 2
    assert payload["sessions"][0]["student"] == "Week Day"
    assert payload["sessions"][0]["programme"] == "Piano"
    assert payload["sessions"][0]["mode"].startswith("Offline")
    assert payload["sessions"][1]["note"] == "Reschedule pending"
    assert len(payload["pattern"]) == 1
    assert payload["pattern"][0]["day"] == "Wednesday"
    assert payload["pattern"][0]["mode"] == "Online"
    # validity week is a real Monday→Sunday span
    assert date.fromisoformat(payload["week_start"]).weekday() == 0
    assert date.fromisoformat(payload["week_end"]) - date.fromisoformat(payload["week_start"]) == timedelta(days=6)


@pytest.mark.asyncio
async def test_empty_week_still_returns_valid_pdf(client, setup_world):
    w = setup_world
    r = await client.get("/api/v1/sessions/weekly-timetable",
                         headers=auth(w["instructor"]))
    assert r.status_code == 200
    assert r.content[:5] == b"%PDF-"


# ---------------------------------------------------------------------------
# Auth boundaries
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_instructor_gets_only_their_own_timetable(client, setup_world):
    """The portal endpoint is self-scoped: each instructor downloads their
    own week — never another instructor's classes."""
    w = setup_world
    await _mk_session(w, 1)   # a class for the main instructor this week
    r = await client.get("/api/v1/sessions/weekly-timetable", headers=auth(w["other"]))
    assert r.status_code == 200
    assert r.content[:5] == b"%PDF-"
    async with TestSessionLocal() as db:
        from app.models.instructor import Instructor as Ins
        other_ins = (await db.execute(select(Ins).where(Ins.id == w["other_id"]))).scalar_one()
        payload = await weekly_timetable_payload(db, other_ins, None)
    assert payload["sessions"] == []          # sees nothing of the first instructor
    assert payload["instructor_name"] == "Oth Er"


@pytest.mark.asyncio
async def test_student_cannot_download(client, setup_world):
    w = setup_world
    r = await client.get("/api/v1/sessions/weekly-timetable",
                         headers=auth(await _student_user(w)))
    assert r.status_code == 403


async def _student_user(w):
    async with TestSessionLocal() as db:
        from app.models.student import Student as St
        st = (await db.execute(select(St).where(St.id == w["student_id"]))).scalar_one()
        u = (await db.execute(select(User).where(User.id == st.user_id))).scalar_one()
        return u


@pytest.mark.asyncio
async def test_admin_downloads_for_any_instructor(client, setup_world):
    w = setup_world
    r = await client.get(f"/api/v1/admin/instructors/{w['instructor_id']}/weekly-timetable",
                         headers=auth(w["admin"]))
    assert r.status_code == 200
    assert r.content[:5] == b"%PDF-"

    missing = await client.get(f"/api/v1/admin/instructors/{uuid.uuid4()}/weekly-timetable",
                               headers=auth(w["admin"]))
    assert missing.status_code == 404

    # instructors cannot use the admin route
    r2 = await client.get(f"/api/v1/admin/instructors/{w['instructor_id']}/weekly-timetable",
                          headers=auth(w["instructor"]))
    assert r2.status_code == 403


# ---------------------------------------------------------------------------
# Week normalisation + validation
# ---------------------------------------------------------------------------
def test_monday_of_normalisation():
    assert monday_of("2027-01-07") == date(2027, 1, 4)     # Thursday → that Monday
    assert monday_of("2027-01-04") == date(2027, 1, 4)     # Monday → itself
    assert monday_of("2027-01-03") == date(2026, 12, 28)   # Sunday → previous Monday
    assert monday_of(None) == date.today() - timedelta(days=date.today().weekday())
    with pytest.raises(ValueError):
        monday_of("07-01-2027")


@pytest.mark.asyncio
async def test_invalid_week_param_rejected(client, setup_world):
    w = setup_world
    r = await client.get("/api/v1/sessions/weekly-timetable?week=not-a-date",
                         headers=auth(w["instructor"]))
    assert r.status_code == 422   # FastAPI query pattern rejects before handler
