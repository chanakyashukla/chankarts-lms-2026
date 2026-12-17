"""
Permanent weekly slot: one action records the recurring timetable row and
generates the upcoming dated sessions — idempotent re-runs, package cap
(held-free extras), conflict skipping and instructor requirements.
"""
import uuid
from datetime import date, time, timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

TEST_DATABASE_URL = "sqlite+aiosqlite:///./test_permanent_slot.db"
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


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest_asyncio.fixture
async def admin_user():
    async with TestSessionLocal() as s:
        u = User(id=uuid.uuid4(), username="psadmin", hashed_password=get_password_hash("0000"),
                 role=UserRole.ADMIN, is_active=True, must_change_pin=False)
        s.add(u)
        await s.flush()
        s.add(Admin(id=uuid.uuid4(), user_id=u.id, first_name="Perm", last_name="Admin",
                    admin_level="super_admin", is_active=True))
        await s.commit()
        return u


def auth(user: User) -> dict:
    tok = create_access_token(data={"sub": str(user.id), "role": user.role.value},
                              expires_delta=timedelta(minutes=30))
    return {"Authorization": f"Bearer {tok}"}


async def _mk_instructor(username: str) -> uuid.UUID:
    async with TestSessionLocal() as s:
        u = User(id=uuid.uuid4(), username=username, hashed_password=get_password_hash("1234"),
                 role=UserRole.INSTRUCTOR, is_active=True, must_change_pin=False)
        s.add(u)
        await s.flush()
        i = Instructor(id=uuid.uuid4(), user_id=u.id, first_name="Teach", last_name=username,
                       is_active=True)
        s.add(i)
        await s.commit()
        return i.id


async def _mk_student(username: str, instructor_id, fee_plan: str = "4_classes") -> tuple:
    async with TestSessionLocal() as s:
        u = User(id=uuid.uuid4(), username=username, hashed_password=get_password_hash("1234"),
                 role=UserRole.STUDENT, is_active=True, must_change_pin=False)
        s.add(u)
        await s.flush()
        st = Student(id=uuid.uuid4(), user_id=u.id, cma_registration_id=f"CMA-2026-{username[:6]}",
                     portal_slug=username, first_name=username.title(), last_name="S", status="active")
        s.add(st)
        await s.flush()
        e = Enrollment(id=uuid.uuid4(), student_id=st.id, programme_id="piano",
                       programme_name="Piano", instructor_id=instructor_id,
                       fee_plan=fee_plan, fee_amount=4500,
                       status="active")
        s.add(e)
        await s.commit()
        return st.id, e.id


async def _mk_session(student_id, enrollment_id, instructor_id, d, s_t, e_t) -> uuid.UUID:
    async with TestSessionLocal() as s:
        row = ClassSession(id=uuid.uuid4(), enrollment_id=enrollment_id, student_id=student_id,
                           instructor_id=instructor_id, scheduled_date=d, scheduled_start=s_t,
                           scheduled_end=e_t, status="scheduled")
        s.add(row)
        await s.commit()
        return row.id


def _body(**over):
    body = {"day": "saturday", "start_time": "10:30", "end_time": "11:30",
            "months": 2, "effective_date": "2027-01-02"}
    body.update(over)
    return body


# ---------------------------------------------------------------------------
# Creates the weekly row + dated sessions; plan cap holds extras free
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_permanent_slot_creates_row_sessions_and_holds_over_cap(client, admin_user):
    h = auth(admin_user)
    inst = await _mk_instructor("psinst")
    sid, eid = await _mk_student("psstu", inst)

    r = await client.post(f"/api/v1/admin/students/{sid}/permanent-slot",
                          json=_body(), headers=h)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["schedule_created"] is True
    assert data["plan_cap"] == 4
    # Jan2027: Saturdays 2,9,16,23,30 → cap keeps first four; 30th stays free
    # Feb2027: Saturdays 6,13,20,27 → four more
    assert len(data["sessions_created"]) == 8
    assert data["held_for_reschedule"] == ["2027-01-30"]
    assert data["skipped_duplicates"] == 0
    dates = [s["date"] for s in data["sessions_created"]]
    assert dates == ["2027-01-02", "2027-01-09", "2027-01-16", "2027-01-23",
                     "2027-02-06", "2027-02-13", "2027-02-20", "2027-02-27"]
    assert all(s["start"] == "10:30" and s["end"] == "11:30" for s in data["sessions_created"])

    # the weekly timetable row is live
    sched = (await client.get("/api/v1/admin/schedules", headers=h)).json()
    rows = [x for x in sched["schedules"] if x.get("student_id") == str(sid)]
    assert len(rows) == 1
    assert rows[0]["day_of_week"] == "saturday"
    assert rows[0]["is_active"] is True

    # January shows exactly the capped four
    m = (await client.get(f"/api/v1/admin/students/{sid}/monthly-schedule?month=2027-01",
                          headers=h)).json()
    assert m["scheduled_total"] == 4


# ---------------------------------------------------------------------------
# Re-running is idempotent: no duplicate rows, no duplicate sessions
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_permanent_slot_rerun_is_idempotent(client, admin_user):
    h = auth(admin_user)
    inst = await _mk_instructor("psinst2")
    sid, eid = await _mk_student("psstu2", inst)

    first = (await client.post(f"/api/v1/admin/students/{sid}/permanent-slot",
                               json=_body(), headers=h)).json()
    assert first["schedule_created"] is True and len(first["sessions_created"]) == 8

    again = (await client.post(f"/api/v1/admin/students/{sid}/permanent-slot",
                               json=_body(), headers=h)).json()
    assert again["schedule_created"] is False      # identical row reused
    assert again["sessions_created"] == []
    assert again["skipped_duplicates"] == 8

    async with TestSessionLocal() as s:
        rows = (await s.execute(select(ClassSchedule).where(
            ClassSchedule.enrollment_id == eid, ClassSchedule.is_active.is_(True)))).scalars().all()
        assert len(rows) == 1
        sess = (await s.execute(select(ClassSession).where(
            ClassSession.student_id == sid))).scalars().all()
        assert len(sess) == 8


# ---------------------------------------------------------------------------
# A date that clashes with an existing instructor class is skipped, reported
# and never overwritten; the other dates are still created
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_permanent_slot_skips_conflicting_dates(client, admin_user):
    h = auth(admin_user)
    inst = await _mk_instructor("psinst3")
    sid, eid = await _mk_student("psstu3", inst)
    # another student's class occupies the instructor on Sat 9 Jan 2027, 10:30-11:30
    sid2, eid2 = await _mk_student("psother", inst)
    await _mk_session(sid2, eid2, inst, date(2027, 1, 9), time(10, 30), time(11, 30))

    data = (await client.post(f"/api/v1/admin/students/{sid}/permanent-slot",
                              json=_body(months=1), headers=h)).json()
    dates = [s["date"] for s in data["sessions_created"]]
    assert "2027-01-09" not in dates
    assert [c["date"] for c in data["skipped_conflicts"]] == ["2027-01-09"]
    # the other student's class is untouched
    async with TestSessionLocal() as s:
        other = (await s.execute(select(ClassSession).where(
            ClassSession.student_id == sid2))).scalars().all()
        assert len(other) == 1 and other[0].scheduled_date == date(2027, 1, 9)


# ---------------------------------------------------------------------------
# No instructor on the enrolment → clear error, nothing written
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_permanent_slot_requires_instructor(client, admin_user):
    h = auth(admin_user)
    sid, eid = await _mk_student("psnoinst", None)

    r = await client.post(f"/api/v1/admin/students/{sid}/permanent-slot",
                          json=_body(months=1), headers=h)
    assert r.status_code == 400
    assert "instructor" in r.json()["detail"].lower()
    async with TestSessionLocal() as s:
        rows = (await s.execute(select(ClassSchedule).where(
            ClassSchedule.enrollment_id == eid))).scalars().all()
        assert rows == []


# ---------------------------------------------------------------------------
# An overlapping weekly row on the same day is refused (409), a second
# non-overlapping slot on the same day is allowed
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_permanent_slot_refuses_overlapping_weekly_row(client, admin_user):
    h = auth(admin_user)
    inst = await _mk_instructor("psinst4")
    sid, eid = await _mk_student("psstu4", inst)

    ok = await client.post(f"/api/v1/admin/students/{sid}/permanent-slot",
                           json=_body(months=1), headers=h)
    assert ok.status_code == 200

    overlap = await client.post(f"/api/v1/admin/students/{sid}/permanent-slot",
                                json=_body(months=1, start_time="11:00", end_time="12:00"),
                                headers=h)
    assert overlap.status_code == 409
    assert "weekly class" in overlap.json()["detail"]["message"]

    second = await client.post(f"/api/v1/admin/students/{sid}/permanent-slot",
                               json=_body(months=1, start_time="13:00", end_time="14:00"),
                               headers=h)
    assert second.status_code == 200
    assert second.json()["schedule_created"] is True


# ---------------------------------------------------------------------------
# The instructor's weekly row for ANOTHER student blocks the slot outright —
# an empty row would exist that can never generate a class and would block
# the other student's monthly saves
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_permanent_slot_refuses_instructor_weekly_clash(client, admin_user):
    h = auth(admin_user)
    inst = await _mk_instructor("psinst5")
    sid_other, eid_other = await _mk_student("psoccupant", inst)
    # another student already holds this instructor on Saturdays 10:30-11:30
    async with TestSessionLocal() as s:
        s.add(ClassSchedule(id=uuid.uuid4(), enrollment_id=eid_other, instructor_id=inst,
                            day_of_week="saturday", start_time=time(10, 30), end_time=time(11, 30),
                            frequency="weekly", is_active=True))
        await s.commit()

    sid, eid = await _mk_student("psblocked", inst)
    r = await client.post(f"/api/v1/admin/students/{sid}/permanent-slot",
                          json=_body(months=1), headers=h)
    assert r.status_code == 409
    assert "another student" in r.json()["detail"]["message"]
    assert "10:30" in r.json()["detail"]["message"] or "10:30 AM" in r.json()["detail"]["message"]
    # nothing was written for the blocked student
    async with TestSessionLocal() as s:
        rows = (await s.execute(select(ClassSchedule).where(
            ClassSchedule.enrollment_id == eid))).scalars().all()
        assert rows == []
