# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Scenarios for the import guard (ADR-063 amended 2026-12-23, TF-5), shared by
the SQLite unit test and the PostgreSQL lane. Each takes an async session
factory on a migrated (or ``create_all``) database.

A "foreign" write runs in a fresh ``contextvars.Context`` — what another HTTP
request is. A write in the import's own context would be the import's own merge
and is exempt by design.
"""

from __future__ import annotations

import asyncio
import contextvars
import uuid

from applire import ownership
from applire.models.profile import MasterProfile, authorized_profile_write
from applire.models.user import User
from applire.schemas.profile import MasterProfileData, Skill


class _Emb:
    async def aembed(self, *a, **k):
        return [0.0] * 8

    async def embed(self, *a, **k):
        return [0.0] * 8


def patch_embeddings(monkeypatch) -> None:
    from applire.services import profile as P

    async def _no_embedding(*a, **k):
        return None

    monkeypatch.setattr(P, "_compute_embedding", _no_embedding)


def _skill_reply(name: str) -> dict:
    return {
        "ops": [{"op": "upsert_skill", "name": name, "said": name, "category": "technical"}],
        "ambiguities": [],
        "denials": [],
    }


class _Provider:
    """Answers every structured call with one skill upsert; ``during`` runs
    inside the first call, while the import waits for its model."""

    def __init__(self, skill: str, during=None, delay: float = 0.0):
        self.skill = skill
        self.during = during
        self.delay = delay
        self.calls = 0

    async def aparse_json(self, prompt, **k):
        self.calls += 1
        if self.calls == 1 and self.during is not None:
            await self.during()
        if self.delay:
            await asyncio.sleep(self.delay)
        return _skill_reply(self.skill)


async def _foreign(coro_fn, uid: uuid.UUID):
    """Run ``coro_fn()`` as another request of ``uid`` would: a fresh context
    (only the owner set, as the auth dependency does), its own task."""

    async def _request():
        with ownership.owner_context(uid):
            return await coro_fn()

    return await asyncio.create_task(_request(), context=contextvars.Context())


async def _seed(S, *, with_profile: bool = True) -> uuid.UUID:
    from applire.services.profile.commit import create_profile_record

    uid = uuid.uuid4()
    with ownership.owner_context(uid):
        async with S() as db:
            db.add(User(id=uid, email=f"tf5-{uid.hex[:8]}@example.org"))
            await db.commit()
            if with_profile:
                rec = await create_profile_record(db, uid)
                with authorized_profile_write():
                    rec.profile_json = MasterProfileData(
                        personal_info={"name": "Mara Muster", "phone": "111"},
                        skills=[Skill(name="Python", status="confirmed")],
                    ).model_dump(mode="json")
                await db.commit()
    return uid


async def _raw_write(S, uid: uuid.UUID, phone: str) -> None:
    """A writer that passed the guard BEFORE the import entered it, landing now."""
    from sqlalchemy import select

    async with S() as db:
        rec = (
            await db.execute(select(MasterProfile).where(MasterProfile.user_id == uid))
        ).scalar_one()
        data = dict(rec.profile_json)
        data["personal_info"] = {**data["personal_info"], "phone": phone}
        with authorized_profile_write():
            rec.profile_json = data
        await db.commit()


async def _merge(S, uid: uuid.UUID, provider, skill: str):
    from applire.services import profile as P

    with ownership.owner_context(uid):
        async with S() as db:
            return await P._apply_merge(
                db,
                MasterProfileData(
                    personal_info={"name": "Mara Muster"},
                    skills=[Skill(name=skill, status="confirmed")],
                ),
                source="cv_upload", emb_provider=_Emb(), provider=provider, user_id=uid,
            )


async def _profile(S, uid: uuid.UUID) -> MasterProfileData:
    from applire.services import profile as P

    with ownership.owner_context(uid):
        async with S() as db:
            r = await P.get_profile(db, user_id=uid)
    return r.profile


def _skills(profile: MasterProfileData) -> set[str]:
    return {s.name for s in profile.skills}


async def foreign_write_refused(S) -> None:
    from applire.services import profile as P
    from applire.services.profile.import_guard import ImportInProgressError, import_running
    from applire.services.profile.snapshots import undo_last_merge

    uid = await _seed(S)
    refused: list[str] = []

    async def edits():
        async def availability():
            async with S() as db:
                await P.record_availability(
                    db, text="3 Monate zum Quartalsende", source="manual_edit", user_id=uid,
                )

        async def phone():
            async with S() as db:
                await P.patch_profile_section(
                    "personal_info", {"phone": "222"}, db, user_id=uid,
                )

        async def undo():
            async with S() as db:
                await undo_last_merge(db, user_id=uid)

        for name, fn in (("availability", availability), ("phone", phone), ("undo", undo)):
            try:
                await _foreign(fn, uid)
            except ImportInProgressError:
                refused.append(name)

    out = await _merge(S, uid, _Provider("SQL", during=edits), "SQL")

    assert refused == ["availability", "phone", "undo"], refused
    assert not import_running(uid), "the guard outlived the merge"
    profile = await _profile(S, uid)
    assert profile.personal_info.phone == "111"
    assert profile.availability is None
    assert _skills(profile) >= {"Python", "SQL"}, "the import's addition is missing"
    assert out.merge_status in ("applied", "partial")

    # Once the import is done the same edit goes through.
    with ownership.owner_context(uid):
        async with S() as db:
            await P.record_availability(
                db, text="3 Monate zum Quartalsende", source="manual_edit", user_id=uid,
            )
    assert (await _profile(S, uid)).availability.text == "3 Monate zum Quartalsende"


async def write_in_flight_remerged(S) -> None:
    uid = await _seed(S)
    provider = _Provider("SQL", during=lambda: _foreign(lambda: _raw_write(S, uid, "333"), uid))

    out = await _merge(S, uid, provider, "SQL")

    profile = await _profile(S, uid)
    assert profile.personal_info.phone == "333", "the in-flight write was overwritten"
    assert _skills(profile) >= {"Python", "SQL"}
    assert out.merge_status in ("applied", "partial")


async def moved_twice_fails(S) -> None:
    from applire.services.profile.commit import ProfileMovedDuringImportError
    from applire.services.profile.import_guard import import_running

    uid = await _seed(S)
    phones = iter(["333", "444"])

    class _Twice(_Provider):
        async def aparse_json(self, prompt, **k):
            # Every reconcile call of either attempt lands a write in flight.
            await _foreign(lambda: _raw_write(S, uid, next(phones, "555")), uid)
            return _skill_reply(self.skill)

    try:
        await _merge(S, uid, _Twice("SQL"), "SQL")
    except ProfileMovedDuringImportError:
        pass
    else:  # pragma: no cover — the assertion below names the failure
        raise AssertionError("a profile that moved twice was still installed over")
    assert not import_running(uid)
    profile = await _profile(S, uid)
    assert "SQL" not in _skills(profile), "the import installed over a moved profile"
    assert profile.personal_info.phone not in ("111",)


async def merge_starts_from_the_row_not_the_session_cache(S) -> None:
    """A request that read the profile earlier (the resolve of a parked upload
    runs in the request's session) must merge from the row as it stands."""
    from applire.services import profile as P

    uid = await _seed(S)
    with ownership.owner_context(uid):
        async with S() as db:
            cached = await P._get_latest(db, uid)  # caches the row in this session
            assert cached.profile_json["personal_info"]["phone"] == "111"  # loaded
            await _raw_write(S, uid, "333")  # another request saves meanwhile
            await P._apply_merge(
                db,
                MasterProfileData(
                    personal_info={"name": "Mara Muster"},
                    skills=[Skill(name="SQL", status="confirmed")],
                ),
                source="cv_upload", emb_provider=_Emb(), provider=_Provider("SQL"),
                user_id=uid,
            )
    profile = await _profile(S, uid)
    assert profile.personal_info.phone == "333"
    assert "SQL" in _skills(profile)


async def two_imports_serialised(S) -> None:
    uid = await _seed(S)
    await asyncio.gather(
        _foreign(lambda: _merge(S, uid, _Provider("Go", delay=0.05), "Go"), uid),
        _foreign(lambda: _merge(S, uid, _Provider("Rust", delay=0.05), "Rust"), uid),
    )
    assert _skills(await _profile(S, uid)) >= {"Python", "Go", "Rust"}


async def first_import_sees_a_created_profile(S) -> None:
    from applire.services.profile.commit import create_profile_record

    uid = await _seed(S, with_profile=False)

    async def create_meanwhile():
        async def _create():
            async with S() as db:
                rec = await create_profile_record(db, uid)
                with authorized_profile_write():
                    rec.profile_json = MasterProfileData(
                        personal_info={"name": "Mara Muster", "phone": "999"},
                        skills=[Skill(name="Python", status="confirmed")],
                    ).model_dump(mode="json")
                await db.commit()

        await _foreign(_create, uid)

    # A first import makes no reconcile call; the profile appears while its
    # verdict pass runs (the await between its read and its install).
    from applire.services import profile as P

    real = P._identity_verdict_ops
    state = {"done": False}

    async def _verdicts(*a, **k):
        if not state["done"]:
            state["done"] = True
            await create_meanwhile()
        return await real(*a, **k)

    P._identity_verdict_ops = _verdicts
    try:
        await _merge(S, uid, _Provider("SQL"), "SQL")
    finally:
        P._identity_verdict_ops = real
    profile = await _profile(S, uid)
    assert profile.personal_info.phone == "999", "the first import overwrote a new profile"
    assert "Python" in _skills(profile)


async def _live_profiles(S, uid: uuid.UUID) -> int:
    from sqlalchemy import func, select

    with ownership.owner_context(uid):  # see _counts
        async with S() as db:
            return (
                await db.execute(
                    select(func.count()).select_from(MasterProfile).where(
                        MasterProfile.user_id == uid, MasterProfile.deleted_at.is_(None)
                    )
                )
            ).scalar_one()


async def _erase(S, uid: uuid.UUID, how: str) -> None:
    from datetime import datetime, timezone

    from sqlalchemy import select

    async with S() as db:
        rec = (
            await db.execute(select(MasterProfile).where(MasterProfile.user_id == uid))
        ).scalar_one()
        if how == "delete":
            await db.delete(rec)
        else:
            rec.deleted_at = datetime.now(timezone.utc)
        await db.commit()


async def _erased_during_import(S, how: str) -> None:
    from applire.services.profile.commit import ProfileErasedDuringImportError

    uid = await _seed(S)
    provider = _Provider("SQL", during=lambda: _foreign(lambda: _erase(S, uid, how), uid))
    try:
        await _merge(S, uid, provider, "SQL")
    except ProfileErasedDuringImportError:
        pass
    else:  # pragma: no cover
        raise AssertionError("an import finished on an erased profile")
    live = await _live_profiles(S, uid)
    assert live == 0, "the import re-created an erased profile"


async def erased_during_import_is_not_recreated(S) -> None:
    await _erased_during_import(S, "delete")


async def tombstoned_during_import_is_not_recreated(S) -> None:
    await _erased_during_import(S, "tombstone")


async def erased_between_the_two_attempts_is_not_recreated(S) -> None:
    """The profile moves (re-merge due) and is erased before the re-run starts:
    the re-run must not take the creation branch."""
    from applire.services import profile as P
    from applire.services.profile.commit import ProfileErasedDuringImportError

    uid = await _seed(S)
    real = P._apply_merge_once
    attempts = {"n": 0}

    async def _once(*a, **k):
        attempts["n"] += 1
        if attempts["n"] == 2:
            await _foreign(lambda: _erase(S, uid, "delete"), uid)
        return await real(*a, **k)

    P._apply_merge_once = _once
    try:
        provider = _Provider("SQL", during=lambda: _foreign(lambda: _raw_write(S, uid, "333"), uid))
        try:
            await _merge(S, uid, provider, "SQL")
        except ProfileErasedDuringImportError:
            pass
        else:  # pragma: no cover
            raise AssertionError("the re-run created a profile after the erasure")
    finally:
        P._apply_merge_once = real
    assert attempts["n"] == 2
    live = await _live_profiles(S, uid)
    assert live == 0, "the re-run re-created an erased profile"


class _Storage:
    def __init__(self) -> None:
        self.saved: list[str] = []

    async def save(self, data: bytes, filename: str) -> str:
        self.saved.append(filename)
        return f"/uploads/{filename}"

    async def delete(self, path: str) -> None:
        pass


async def _counts(S, uid: uuid.UUID) -> dict[str, int]:
    from sqlalchemy import func, select

    from applire.models.import_job import CVImportJob
    from applire.models.uploads import UploadRecord

    # Counted as the person: the unit harness owns every query as someone else,
    # and a count under that owner is always 0.
    with ownership.owner_context(uid):
        async with S() as db:
            return {
                m.__tablename__: (
                    await db.execute(select(func.count()).select_from(m).where(m.user_id == uid))
                ).scalar_one()
                for m in (MasterProfile, UploadRecord, CVImportJob)
            }


async def _seed_job(S, uid: uuid.UUID) -> uuid.UUID:
    from datetime import datetime, timedelta, timezone

    from applire.models.import_job import CVImportJob

    job_id = uuid.uuid4()
    with ownership.owner_context(uid):
        async with S() as db:
            db.add(CVImportJob(
                id=job_id, user_id=uid, filename="cv.txt", status="pending",
                expires_at=datetime.now(timezone.utc) + timedelta(days=1),
            ))
            await db.commit()
    return job_id


async def _real_erase(S, uid: uuid.UUID, *, other_process: bool = False) -> None:
    from applire.services.erasure import erase
    from applire.services.profile import import_guard

    async with S() as db:
        await erase(db, uid, "vault", storage=_Storage())
    if other_process:  # its count lives in that process, never in this one
        import_guard._erasures.clear()


async def _run_job(S, uid: uuid.UUID, *, while_reading, name: str = "Mara Muster") -> _Storage:
    """A real import job whose model calls are stubbed; ``while_reading`` runs
    while the file is being read, before anything of it is stored."""
    from unittest.mock import AsyncMock, patch

    from applire.services import profile as P
    from applire.services.profile import import_jobs

    storage = _Storage()

    async def _extract(*a, **k):
        await while_reading()
        if not name:  # nothing of a CV in it: held for the person's answer
            return {"personal_info": {}, "work_experience": [], "skills": []}
        return {
            "personal_info": {"name": name, "email": "mara@example.org"},
            "work_experience": [{"company": "Beispiel GmbH", "role": "Controllerin", "start_date": "2019-01"}],
            "skills": [{"name": "SAP"}],
        }

    async def _same(incoming, *a, **k):
        return incoming

    job_id = await _seed_job(S, uid)
    with (
        patch.object(P, "extract_with_fallback", _extract),
        patch.object(P, "review_and_refine", AsyncMock(side_effect=lambda **k: k["draft"])),
        patch.object(P, "annotate_expected_fields", AsyncMock()),
        patch.object(P, "enrich_skills", _same),
        patch.object(import_jobs, "get_provider", lambda: _Provider("SAP")),
        patch.object(import_jobs, "get_storage", lambda: storage),
        patch.object(import_jobs, "get_ocr_extractor", lambda: None),
    ):
        await import_jobs.run_import_job_background(
            job_id, b"Mara Muster, Controllerin bei Beispiel GmbH seit 2019, SAP", "cv.txt", "text/plain",
            None, uid, session_factory=S,
        )
    return storage


async def a_job_that_is_not_erased_stores_the_profile(S) -> None:
    """The control: the harness below really creates a profile and an upload."""
    uid = await _seed(S, with_profile=False)

    async def _nothing():
        return None

    storage = await _run_job(S, uid, while_reading=_nothing)
    assert await _counts(S, uid) == {"master_profiles": 1, "uploads": 1, "cv_import_jobs": 1}
    assert storage.saved == ["cv.txt"]


async def _erased_while_the_file_is_read(S, *, with_profile: bool, other_process: bool, name: str) -> None:
    uid = await _seed(S, with_profile=with_profile)
    storage = await _run_job(
        S, uid, name=name,
        while_reading=lambda: _foreign(lambda: _real_erase(S, uid, other_process=other_process), uid),
    )
    counts = await _counts(S, uid)
    assert counts == {"master_profiles": 0, "uploads": 0, "cv_import_jobs": 0}, counts
    assert storage.saved == [], "the erased person's file was stored again"


async def erased_while_reading_stays_erased(S) -> None:
    """Adversarial run 2026-12-24: the delete landed while the CV was being read;
    the import saw no profile and created one from the file."""
    await _erased_while_the_file_is_read(S, with_profile=True, other_process=False, name="Mara Muster")


async def erased_by_another_process_while_reading_stays_erased(S) -> None:
    await _erased_while_the_file_is_read(S, with_profile=True, other_process=True, name="Mara Muster")


async def erased_while_reading_parks_no_upload(S) -> None:
    """A file held for a question (here: it does not look like a CV) is stored too."""

    async def _nothing():
        return None

    control = await _seed(S, with_profile=False)
    parked = await _run_job(S, control, while_reading=_nothing, name="")
    assert parked.saved == ["cv.txt"], "the control was not parked"
    assert (await _counts(S, control))["master_profiles"] == 0, "the control was merged, not parked"
    await _erased_while_the_file_is_read(S, with_profile=False, other_process=True, name="")


async def erased_during_an_import_without_a_job_stays_erased(S) -> None:
    """The synchronous doors have no job row; the count in this process stops them."""
    from applire.services.profile import import_guard
    from applire.services.profile.commit import ProfileErasedDuringImportError

    uid = await _seed(S)
    with import_guard.erasure_watch(uid):
        await _foreign(lambda: _real_erase(S, uid), uid)
        try:
            await _merge(S, uid, _Provider("SQL"), "SQL")
        except ProfileErasedDuringImportError:
            pass
        else:  # pragma: no cover
            raise AssertionError("the import stored an erased person's CV")
    assert await _live_profiles(S, uid) == 0


async def an_import_after_an_erasure_is_a_normal_first_import(S) -> None:
    uid = await _seed(S)
    await _foreign(lambda: _real_erase(S, uid), uid)

    async def _nothing():
        return None

    await _run_job(S, uid, while_reading=_nothing)
    assert (await _counts(S, uid))["master_profiles"] == 1


async def erasure_waits_for_the_install_and_removes_it(S) -> None:
    """PostgreSQL only: the erasure starts after the import's check and before
    its commit. It must wait for the import's lock and then delete its result."""
    from applire.services.profile import commit as C
    from applire.services.profile import import_guard

    uid = await _seed(S, with_profile=False)
    real = C.create_profile_record
    started: dict[str, asyncio.Task] = {}
    early: list[bool] = []

    async def _create(db, user_id, *a, **k):
        if user_id == uid and "t" not in started:
            started["t"] = asyncio.create_task(
                _foreign(lambda: _real_erase(S, uid, other_process=True), uid),
                context=contextvars.Context(),
            )
            await asyncio.sleep(0.5)
            early.append(started["t"].done())  # asserted below: the job swallows an error here
        return await real(db, user_id, *a, **k)

    async def _nothing():
        return None

    C.create_profile_record = _create
    try:
        await _run_job(S, uid, while_reading=_nothing)
    finally:
        C.create_profile_record = real
    await asyncio.wait_for(started["t"], 20)
    assert early == [False], "the erasure did not wait for the import's lock"
    counts = await _counts(S, uid)
    assert counts == {"master_profiles": 0, "uploads": 0, "cv_import_jobs": 0}, counts
    assert not import_guard.import_running(uid)


async def released_after_failure(S) -> None:
    from applire.services.profile.import_guard import import_running

    uid = await _seed(S)

    class _Boom(_Provider):
        async def aparse_json(self, prompt, **k):
            raise RuntimeError("model down")

    try:
        await _merge(S, uid, _Boom("SQL"), "SQL")
    except Exception:  # noqa: BLE001 — the reconcile failure class is not the point
        pass
    assert not import_running(uid), "a failed import left the profile locked"


def exemption_is_per_person() -> None:
    from applire.services.profile import import_guard as g

    a, b = uuid.uuid4(), uuid.uuid4()

    async def run():
        async with g.merge_scope(a):
            g.hold(b)  # another person's import runs too
            try:
                g.refuse_if_importing(a)  # own merge: exempt
                try:
                    g.refuse_if_importing(b)
                except g.ImportInProgressError:
                    return True
                return False
            finally:
                g.release(b)

    assert asyncio.run(run()), "one person's merge exempted a write to another's profile"
    assert not g.import_running(a) and not g.import_running(b)
