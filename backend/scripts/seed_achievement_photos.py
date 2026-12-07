#!/usr/bin/env python3
"""Link the celebration photos to their achievements in the student Hall of Fame.

The photos (the student proudly holding their certificate) ship with the
frontend in frontend/assets/achievement-photos/ so they survive redeploys;
this script sets achievements.photo_stored_name on the matching record so
the portal can show them in the "Proud Moments" gallery.

Exact mapping (verified against each certificate — never guessed):

    Prakhyaat Verma  Rockschool Ukulele Entry Level — Distinction      2026-08-20
    Raina Singh      Trinity Initial Electronic Keyboard — Distinction  2026-11-01
    Sana Muttalli    Trinity Initial Electronic Keyboard — Distinction  2026-02-01
    Siri Hosangadi   Trinity Initial Electronic Keyboard — Distinction  2026-01-16
                     (Siri's Grade 1 certificate has no photo — the
                      Initial-level photo must land on the Initial record)

Idempotent: matching is on student + exact title; a photo already linked
is left untouched. Never creates achievements.

Usage:
    cd backend
    python scripts/seed_achievement_photos.py --dry-run
    python scripts/seed_achievement_photos.py --apply
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.achievement import Achievement
from app.models.student import Student
from app.static_frontend import frontend_dir

PHOTO_DIR_NAME = "achievement-photos"

# (student full name, exact achievement title, bundled photo filename)
LINKS = [
    (
        "Prakhyaat Verma",
        "Rockschool Ukulele Entry Level — Distinction",
        "prakhyaat-verma-rsl-ukulele.jpg",
    ),
    (
        "Raina Singh",
        "Trinity Initial Electronic Keyboard — Distinction",
        "raina-singh-trinity-keyboard-initial.jpg",
    ),
    (
        "Sana Muttalli",
        "Trinity Initial Electronic Keyboard — Distinction",
        "sana-muttalli-trinity-keyboard-initial.jpg",
    ),
    (
        "Siri Hosangadi",
        "Trinity Initial Electronic Keyboard — Distinction",
        "siri-hosangadi-trinity-keyboard-initial.jpg",
    ),
]


async def run(apply: bool) -> None:
    photo_dir = frontend_dir() / "assets" / PHOTO_DIR_NAME
    for _, _, filename in LINKS:
        if not (photo_dir / filename).is_file():
            raise SystemExit(f"Missing photo asset: {photo_dir / filename}")

    linked = kept = 0

    async with AsyncSessionLocal() as db:
        for student_name, title, filename in LINKS:
            parts = student_name.split()
            student = (await db.execute(
                select(Student).where(
                    Student.first_name.ilike(parts[0]),
                    Student.last_name.ilike(" ".join(parts[1:])),
                )
            )).scalars().first()

            if student is None:
                print(f"  ! student not found: {student_name}  ({title})")
                continue

            matches = (await db.execute(
                select(Achievement).where(
                    Achievement.student_id == student.id,
                    Achievement.title == title,
                )
            )).scalars().all()

            if not matches:
                print(f"  ! achievement not found: {student_name}: {title}")
                continue
            if len(matches) > 1:
                print(f"  ! ambiguous ({len(matches)} rows), refusing: {student_name}: {title}")
                continue

            row = matches[0]
            if row.photo_stored_name == filename:
                print(f"  = KEEP    {student_name}: {title} -> {filename}")
                kept += 1
                continue

            print(f"  ~ LINK    {student_name}: {title} -> {filename}"
                  + (f" (was {row.photo_stored_name})" if row.photo_stored_name else ""))
            if apply:
                row.photo_stored_name = filename
            linked += 1

        if apply:
            await db.commit()

    mode = "applied" if apply else "dry-run (no changes written)"
    print(f"\n{mode}: {linked} linked, {kept} already linked")
    if not apply and linked:
        print("Re-run with --apply to write these records.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    parser.add_argument("--dry-run", action="store_true", help="report only (default)")
    args = parser.parse_args()
    asyncio.run(run(apply=args.apply))


if __name__ == "__main__":
    main()
