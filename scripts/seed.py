"""Deterministic synthetic data seeder (SEED = 322) for Flagged benchmarks & dev."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import io
import json
from pathlib import Path
import random
import sys
import time as time_mod
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import Engine, text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.auth import hash_password  # noqa: E402
from app.config import Settings  # noqa: E402
from app.database import create_db_engine  # noqa: E402
from app.models import (  # noqa: E402
    AssignedDepartment,
    PostCategory,
    PostPriority,
    PostStatus,
    UserRole,
)
from scripts.init_db import init_db  # noqa: E402

SEED = 322
STUDENT_PASSWORD = "DemoStudent!2026"
OFFICIAL_PASSWORD = "DemoOfficial!2026"
DEFAULT_MANIFEST_PATH = PROJECT_ROOT / "load_tests" / "test_manifest.json"

PHOTO_WIDTH = 1000
PHOTO_HEIGHT = 700
PHOTO_JPEG_QUALITY = 84
TEXTURE_TILE_COUNT = 12

OFFICIAL_ACCOUNTS: tuple[tuple[str, str, str], ...] = (
    ("Dr. Nadia Mansour", "official_it@campus.test", AssignedDepartment.IT.value),
    ("Eng. Tariq Haddad", "official_facilities@campus.test", AssignedDepartment.FACILITIES.value),
    ("Layla Darwish", "official_affairs@campus.test", AssignedDepartment.STUDENT_AFFAIRS.value),
    ("Prof. Karim Nasser", "official_academics@campus.test", AssignedDepartment.ACADEMIC_AFFAIRS.value),
    ("Omar Khalil", "official_services@campus.test", AssignedDepartment.CAMPUS_SERVICES.value),
)

SEARCH_TERMS: tuple[str, ...] = (
    "wifi",
    "projector",
    "lab",
    "water",
    "library",
    "hvac",
    "portal",
    "parking",
    "printer",
    "outlet",
)

_FIRST_NAMES: tuple[str, ...] = (
    "Amina", "Zaid", "Lina", "Youssef", "Maya", "Tariq", "Nour", "Rami", "Salma", "Karim",
    "Hana", "Adam", "Dina", "Sami", "Farah", "Omar", "Reem", "Bilal", "Jana", "Nabil",
)
_LAST_NAMES: tuple[str, ...] = (
    "Saleh", "Mansoor", "Haddad", "Nasser", "Khoury", "Darwish", "Al-Masri", "Farouk",
    "Barakat", "Sabbagh", "Tamimi", "Qasim", "Shaheen", "Hamdan", "Najjar", "Zaydan",
    "Badawi", "Khatib", "Ayoub", "Shami",
)

_CATEGORY_SPECS: dict[PostCategory, dict[str, Any]] = {
    PostCategory.WIFI_IT: {
        "weight": 22,
        "default_dept": AssignedDepartment.IT.value,
        "locations": (
            "Main Library - Floor 2",
            "Building A - Lecture Hall 101",
            "Engineering Hall 204",
            "Student Center Atrium",
            "Building C - Lab 7",
            "Science Auditorium 201",
            "Dormitory Courtyard East",
            "Design Studio - Floor 3",
        ),
        "templates": (
            (
                "Campus WiFi drops during peak lectures in {loc}",
                "Eduroam WiFi disconnects every 10 minutes on the 5 GHz band in {loc}. Students lose access to quiz submissions and course slides.",
            ),
            (
                "Weak WiFi signal near west study tables in {loc}",
                "WiFi coverage drops to one bar near the windows in {loc}, making video lectures and cloud lab uploads stall.",
            ),
            (
                "Classroom projector HDMI signal flickering in {loc}",
                "The overhead projector in {loc} flashes black whenever laptops connect via HDMI or USB-C adapter.",
            ),
            (
                "Campus portal SSO timeout during registration at {loc}",
                "Single sign-on redirects hang with gateway timeout errors when accessing the campus portal from {loc}.",
            ),
            (
                "Ethernet wall jacks offline at {loc}",
                "Three wired RJ45 ports along the front row of {loc} show no link light for lab laptops.",
            ),
            (
                "Network printer queue stuck offline in {loc}",
                "Shared laser printer queue in {loc} keeps reporting offline despite paper and toner being full.",
            ),
        ),
        "palette": {
            "header": (30, 64, 175),
            "accent_fill": (219, 234, 254),
            "accent_border": (37, 99, 235),
            "label": "WIFI & CAMPUS IT",
        },
    },
    PostCategory.LABS: {
        "weight": 20,
        "default_dept": AssignedDepartment.IT.value,
        "locations": (
            "Building B - Lab 3",
            "Engineering Wing - Computer Lab 1",
            "Science Hall - Bio Lab 4",
            "Robotics Lab 102",
            "CS Annex - Workstation Lab 7",
            "CAD Studio Room 210",
            "Electronics Lab 305",
            "Media Production Lab 12",
        ),
        "templates": (
            (
                "Lab workstation fails to boot Linux image in {loc}",
                "Workstation #14 in {loc} stops at a boot checksum error and cannot launch required IDE tools.",
            ),
            (
                "Loose power outlet strip under bench 4 in {loc}",
                "The surge outlet strip in {loc} sparks slightly when chargers are plugged in and needs inspection.",
            ),
            (
                "Missing keyboards and unresponsive mice in {loc}",
                "Four lab PCs in {loc} have jammed keys or missing USB receivers ahead of practical assessments.",
            ),
            (
                "Oscilloscope calibration drift on bench 2 in {loc}",
                "Lab signal generator and scope readings in {loc} drift by 15% after ten minutes of warmup.",
            ),
            (
                "Compiler license server unreachable from {loc}",
                "CAD and simulation software on all lab machines in {loc} fail license checkout on startup.",
            ),
            (
                "Lab projector bulbs dim and unreadable in {loc}",
                "Code snippets projected at the front of {loc} are washed out unless all room lights are turned off.",
            ),
        ),
        "palette": {
            "header": (15, 118, 110),
            "accent_fill": (204, 251, 241),
            "accent_border": (13, 148, 136),
            "label": "LABS & EQUIPMENT",
        },
    },
    PostCategory.FACILITIES: {
        "weight": 20,
        "default_dept": AssignedDepartment.FACILITIES.value,
        "locations": (
            "Building D - Room 108",
            "Science Auditorium 204",
            "Main Library - Floor 3",
            "Engineering Wing Elevator B",
            "Lecture Hall 305",
            "Building E - Stairwell 2",
            "Campus Gym Locker Room",
            "Building A - Ground Corridor",
        ),
        "templates": (
            (
                "HVAC cooling stuck warm in {loc}",
                "Air conditioning in {loc} blows warm air during afternoon classes, raising room temperature above 29C.",
            ),
            (
                "Water dispenser leak on floor near {loc}",
                "The chilled water fountain outside {loc} leaks onto the tiled hallway creating a slip hazard.",
            ),
            (
                "Flickering ceiling LEDs in {loc}",
                "Two overhead light fixtures in {loc} strobe continuously throughout morning lectures.",
            ),
            (
                "Elevator door sensor delaying close in {loc}",
                "The elevator servicing {loc} pauses for 30 seconds on floor 2 before doors shut smoothly.",
            ),
            (
                "Broken desk hinges and wobbly chairs in {loc}",
                "Six folding tablet-arm chairs in row C of {loc} have detached fasteners.",
            ),
            (
                "Door badge reader unresponsive at {loc}",
                "Student ID tap lock at {loc} flashes red for valid evening access cards.",
            ),
        ),
        "palette": {
            "header": (180, 83, 9),
            "accent_fill": (254, 243, 199),
            "accent_border": (217, 119, 6),
            "label": "FACILITIES & MAINTENANCE",
        },
    },
    PostCategory.ACADEMICS: {
        "weight": 18,
        "default_dept": AssignedDepartment.ACADEMIC_AFFAIRS.value,
        "locations": (
            "Registrar Office Counter",
            "Engineering Hall 102",
            "Faculty of Science - Advising Desk",
            "Main Auditorium 101",
            "Exam Hall C",
            "Department of CS - Room 214",
            "Graduate Seminar Room 402",
            "Online Course Portal",
        ),
        "templates": (
            (
                "Course portal syllabus links return 404 for {loc}",
                "Uploaded PDF lecture packs linked through the academic portal for sections in {loc} return missing file errors.",
            ),
            (
                "Exam room seating chart mismatch at {loc}",
                "Printed roster posted outside {loc} omits transfer students registered this week.",
            ),
            (
                "Overlapping lab and core lecture schedule in {loc}",
                "Required section timings in {loc} conflict with compulsory sophomore physics tutorial slots.",
            ),
            (
                "Recorded lecture audio missing in {loc}",
                "Classroom capture system in {loc} uploaded video slides without microphone audio.",
            ),
            (
                "Waitlist notification delay for capstone in {loc}",
                "Advising approval timestamps on the course portal did not release seat holds automatically.",
            ),
            (
                "Acoustic echo makes rear rows hard to hear in {loc}",
                "Ceiling microphone array in {loc} clips during Q&A sessions.",
            ),
        ),
        "palette": {
            "header": (109, 40, 217),
            "accent_fill": (237, 233, 254),
            "accent_border": (124, 58, 237),
            "label": "ACADEMIC AFFAIRS",
        },
    },
    PostCategory.CAMPUS_SERVICES: {
        "weight": 20,
        "default_dept": AssignedDepartment.CAMPUS_SERVICES.value,
        "locations": (
            "Campus Cafeteria - Main Counter",
            "Parking Lot B",
            "North Gate Shuttle Stop",
            "Student Print & Copy Center",
            "Main Library - Ground Floor",
            "Health & Wellness Clinic",
            "Library Overnight Study Wing",
            "South Campus Bike Rack",
        ),
        "templates": (
            (
                "Print kiosk paper jam and card reader error at {loc}",
                "Self-service printer station at {loc} deducts print quota but stalls on tray 2.",
            ),
            (
                "Parking Lot B barrier gate stuck open at {loc}",
                "Overflow student parking permit scanner at {loc} fails to read QR passes during 8 AM rush.",
            ),
            (
                "Campus shuttle arrival display frozen at {loc}",
                "Digital shuttle timetable board at {loc} has been stuck on yesterday's loop schedule.",
            ),
            (
                "Not enough power outlets in study booths at {loc}",
                "Half of the floor outlet boxes in {loc} have tripped breakers and lack USB power.",
            ),
            (
                "Water refill station filter warning light on at {loc}",
                "Bottle filler near {loc} shows red filter status and very slow water flow.",
            ),
            (
                "Cafeteria allergen labels missing on trays at {loc}",
                "Hot meal station at {loc} needs updated ingredient cards for dairy and nut items.",
            ),
        ),
        "palette": {
            "header": (30, 41, 59),
            "accent_fill": (226, 232, 240),
            "accent_border": (71, 85, 105),
            "label": "CAMPUS SERVICES",
        },
    },
}

_DETAIL_VARIATIONS: tuple[str, ...] = (
    "Reported during peak morning traffic between classes.",
    "Observed consistently over the past three academic days.",
    "Confirmed by multiple students attending the same section.",
    "Affects accessibility and daily workflow for nearby rooms.",
    "Happens intermittently whenever room occupancy exceeds half capacity.",
    "Temporary workaround failed after device reboot.",
    "Photos and diagnostic notes attached for rapid triage.",
    "Requires follow-up before upcoming midterm lab evaluations.",
)

_OFFICIAL_NOTES_FIXED: tuple[str, ...] = (
    "Resolved on site by campus technical staff and verified under load.",
    "Replacement hardware installed and tested across adjacent rooms.",
    "Maintenance work order completed; normal service has been restored.",
    "Configuration patched and verified with follow-up monitoring.",
)
_OFFICIAL_NOTES_ACTIVE: tuple[str, ...] = (
    "Assigned to field team for physical inspection this week.",
    "Diagnostics underway; replacement components have been ordered.",
    "Ticket acknowledged and queued in priority maintenance schedule.",
    "Temporarily mitigated while permanent fix is scheduled off-hours.",
)
_STUDENT_COMMENTS: tuple[str, ...] = (
    "Seeing the exact same problem here this morning.",
    "Thank you for flagging this — half our row ran into this yesterday.",
    "Can confirm it happened again right before the 11 AM lecture.",
    "Workaround helped briefly, but the issue returned after ten minutes.",
    "Upvoting for visibility before lab assessments start next week.",
    "Checked the neighboring desk too and noticed the same behavior.",
    "Any ETA on when maintenance can inspect this room?",
    "Appreciate the detailed location note — makes it easy to reproduce.",
)
_OFFICIAL_COMMENTS: tuple[str, ...] = (
    "Official Update: Ticket logged with our dispatch desk for inspection.",
    "Official Update: Technician scheduled to inspect the room today.",
    "Official Update: Replacement part arrived; installation queued.",
    "Official Update: Issue verified and closed after post-fix check.",
)


@dataclass(frozen=True)
class SeedScale:
    """Dataset cardinality configuration for full vs --small seeding."""

    mode: str
    students: int
    posts: int
    attachments: int
    votes: int
    comments: int


FULL_SCALE = SeedScale(
    mode="full",
    students=200,
    posts=10_000,
    attachments=1_000,
    votes=50_000,
    comments=20_000,
)
SMALL_SCALE = SeedScale(
    mode="small",
    students=50,
    posts=500,
    attachments=50,
    votes=2_500,
    comments=1_000,
)


@dataclass
class _PostDraft:
    id: int
    author_id: int
    is_anonymous: bool
    title: str
    description: str
    category: PostCategory
    location: str
    status: PostStatus
    priority: PostPriority
    assigned_department: str | None
    duplicate_of_id: int | None
    official_note: str | None
    is_archived: bool
    created_at: datetime
    updated_at: datetime


def _build_student_rows(
    rng: random.Random,
    *,
    num_students: int,
    student_hash: str,
    official_hash: str,
    base_midnight: datetime,
) -> list[tuple[str, str, str, str, str | None, datetime]]:
    """Build deterministic student + official rows for COPY into users."""
    name_pairs = [(f, l) for f in _FIRST_NAMES for l in _LAST_NAMES]
    rng.shuffle(name_pairs)

    users: list[tuple[str, str, str, str, str | None, datetime]] = []
    for idx in range(1, num_students + 1):
        first, last = name_pairs[(idx - 1) % len(name_pairs)]
        full_name = f"{first} {last}"
        email = f"student_{idx:03d}@campus.test"
        created_at = base_midnight - timedelta(days=30 + (idx % 30), hours=(idx % 12))
        users.append((full_name, email, student_hash, UserRole.STUDENT.value, None, created_at))

    for idx, (full_name, email, department) in enumerate(OFFICIAL_ACCOUNTS):
        created_at = base_midnight - timedelta(days=60 + idx)
        users.append((full_name, email, official_hash, UserRole.OFFICIAL.value, department, created_at))

    return users


def _weighted_choice(rng: random.Random, options: list[tuple[Any, int]]) -> Any:
    values = [item[0] for item in options]
    weights = [item[1] for item in options]
    return rng.choices(values, weights=weights, k=1)[0]


def _build_posts(
    rng: random.Random,
    *,
    scale: SeedScale,
    base_midnight: datetime,
) -> tuple[list[_PostDraft], set[int], set[int]]:
    """Build deterministic posts, hot indices, and attachment post indices."""
    num_posts = scale.posts
    num_students = scale.students
    categories = list(_CATEGORY_SPECS.keys())
    category_weights = [_CATEGORY_SPECS[cat]["weight"] for cat in categories]

    hot_indices = sorted(rng.sample(range(num_posts), 50))
    hot_set = set(hot_indices)

    non_hot_indices = [idx for idx in range(num_posts) if idx not in hot_set]
    archived_count = round(num_posts * 0.02)
    archived_set = set(rng.sample(non_hot_indices, archived_count))

    # Select attachment posts strictly from non-archived posts, biasing half of hot posts
    # so the default feed page showcases crisp photo evidence immediately.
    hot_with_photo = rng.sample(hot_indices, min(25, scale.attachments))
    remaining_photo_needed = scale.attachments - len(hot_with_photo)
    photo_pool = [
        idx
        for idx in non_hot_indices
        if idx not in archived_set
    ]
    other_photo_indices = rng.sample(photo_pool, remaining_photo_needed)
    attachment_indices = sorted([*hot_with_photo, *other_photo_indices])

    anon_count = round(num_posts * 0.15)
    anon_set = set(rng.sample(range(num_posts), anon_count))

    dup_count = round(num_posts * 0.05)
    dup_candidate_pool = [
        idx
        for idx in non_hot_indices
        if idx not in archived_set
    ]
    dup_child_indices = sorted(rng.sample(dup_candidate_pool, dup_count))
    dup_child_set = set(dup_child_indices)

    canonical_pool = [
        idx
        for idx in range(num_posts)
        if idx not in archived_set and idx not in dup_child_set
    ]

    status_weights = [
        (PostStatus.OPEN, 35),
        (PostStatus.UNDER_REVIEW, 20),
        (PostStatus.IN_PROGRESS, 19),
        (PostStatus.FIXED, 19),
        (PostStatus.CLOSED, 7),
    ]
    hot_status_weights = [
        (PostStatus.OPEN, 32),
        (PostStatus.UNDER_REVIEW, 24),
        (PostStatus.IN_PROGRESS, 24),
        (PostStatus.FIXED, 15),
        (PostStatus.CLOSED, 5),
    ]
    priority_weights = [
        (PostPriority.LOW, 20),
        (PostPriority.MEDIUM, 45),
        (PostPriority.HIGH, 23),
        (PostPriority.URGENT, 12),
    ]
    all_depts = [dept.value for dept in AssignedDepartment]

    drafts: list[_PostDraft] = []
    canonical_by_category: dict[PostCategory, list[int]] = {cat: [] for cat in categories}

    for idx in range(num_posts):
        post_id = idx + 1
        author_id = rng.randint(1, num_students)
        category: PostCategory = rng.choices(categories, weights=category_weights, k=1)[0]
        spec = _CATEGORY_SPECS[category]
        location = rng.choice(spec["locations"])
        title_tpl, desc_tpl = rng.choice(spec["templates"])
        detail_suffix = rng.choice(_DETAIL_VARIATIONS)

        raw_title = title_tpl.format(loc=location)
        if len(raw_title) > 150:
            raw_title = raw_title[:147].rstrip() + "..."
        title = f"{raw_title}"
        description = f"{desc_tpl.format(loc=location)} {detail_suffix} [Ref #{post_id:05d}]"

        is_archived = idx in archived_set
        is_anonymous = idx in anon_set

        if idx in dup_child_set:
            status = PostStatus.CLOSED
        elif idx in hot_set:
            status = _weighted_choice(rng, hot_status_weights)
        else:
            status = _weighted_choice(rng, status_weights)

        priority: PostPriority = _weighted_choice(rng, priority_weights)

        if status == PostStatus.OPEN:
            assign_prob = 0.25
        else:
            assign_prob = 0.85

        if rng.random() < assign_prob:
            if rng.random() < 0.82:
                assigned_department = spec["default_dept"]
            else:
                assigned_department = rng.choice(all_depts)
        else:
            assigned_department = None

        official_note: str | None = None
        if status == PostStatus.FIXED and rng.random() < 0.85:
            official_note = rng.choice(_OFFICIAL_NOTES_FIXED)
        elif status in (PostStatus.UNDER_REVIEW, PostStatus.IN_PROGRESS, PostStatus.CLOSED) and rng.random() < 0.55:
            official_note = rng.choice(_OFFICIAL_NOTES_ACTIVE)

        day_offset = rng.randint(0, 29)
        if day_offset == 0:
            # Midnight UTC on today's date guarantees created_at <= NOW() at any run time.
            created_at = base_midnight
            updated_at = base_midnight
        else:
            created_at = (
                base_midnight
                - timedelta(days=day_offset)
                + timedelta(
                    hours=rng.randint(7, 22),
                    minutes=rng.randint(0, 59),
                    seconds=rng.randint(0, 59),
                )
            )
            if status == PostStatus.OPEN and not is_archived and idx not in dup_child_set:
                updated_at = created_at
            else:
                candidate_updated = created_at + timedelta(hours=rng.randint(1, 72))
                updated_at = min(candidate_updated, base_midnight)

        draft = _PostDraft(
            id=post_id,
            author_id=author_id,
            is_anonymous=is_anonymous,
            title=title[:160],
            description=description,
            category=category,
            location=location[:100],
            status=status,
            priority=priority,
            assigned_department=assigned_department,
            duplicate_of_id=None,
            official_note=official_note,
            is_archived=is_archived,
            created_at=created_at,
            updated_at=updated_at,
        )
        drafts.append(draft)

        if not is_archived and idx not in dup_child_set:
            canonical_by_category[category].append(post_id)

    # Link duplicate children strictly to canonical (non-archived, non-duplicate) parents.
    fallback_canonical = [idx + 1 for idx in canonical_pool]
    for child_idx in dup_child_indices:
        child = drafts[child_idx]
        cat_pool = canonical_by_category[child.category]
        parent_id = rng.choice(cat_pool if cat_pool else fallback_canonical)
        child.duplicate_of_id = parent_id
        child.official_note = f"Consolidated under primary issue #{parent_id}."

    return drafts, hot_set, set(attachment_indices)


def _allocate_vote_counts(
    rng: random.Random,
    *,
    drafts: list[_PostDraft],
    hot_set: set[int],
    scale: SeedScale,
) -> list[int]:
    """Allocate exact scale.votes across posts using a Zipf/hot-post distribution."""
    num_posts = scale.posts
    total_votes = scale.votes
    num_students = scale.students

    counts = [0] * num_posts
    hot_ordered = sorted(hot_set)
    rng.shuffle(hot_ordered)

    if scale.mode == "small":
        # 50 students max per post: top 10 get 35..48 votes, next 40 get 14..29 votes.
        for rank, idx in enumerate(hot_ordered):
            if rank < 10:
                counts[idx] = max(35, min(num_students, 48 - rank + rng.randint(-1, 1)))
            else:
                base = 29 - ((rank - 10) * 15) // 39
                counts[idx] = max(14, min(32, base + rng.randint(-1, 1)))
        tail_cap = 12
    else:
        # 200 students: top 50 issues reach ~150-200 votes cleanly.
        for rank, idx in enumerate(hot_ordered):
            base = 198 - rank
            counts[idx] = max(150, min(num_students, base + rng.randint(-2, 2)))
        tail_cap = 135

    remaining_votes = total_votes - sum(counts)
    if remaining_votes < 0:
        raise RuntimeError("Hot-post vote allocation exceeded total vote budget")

    tail_indices = [
        idx
        for idx, draft in enumerate(drafts)
        if idx not in hot_set and not draft.is_archived
    ]
    rng.shuffle(tail_indices)

    weights = [1.0 / ((rank + 2) ** 1.05) for rank in range(len(tail_indices))]
    weight_sum = sum(weights)

    for pos, idx in enumerate(tail_indices):
        raw_alloc = int((weights[pos] / weight_sum) * remaining_votes)
        counts[idx] = min(tail_cap, raw_alloc)

    deficit = total_votes - sum(counts)
    # Distribute leftover votes deterministically along the front of the Zipf tail.
    cursor = 0
    while deficit > 0:
        idx = tail_indices[cursor % len(tail_indices)]
        if counts[idx] < tail_cap:
            counts[idx] += 1
            deficit -= 1
        cursor += 1
        if cursor > len(tail_indices) * (tail_cap + 2):
            raise RuntimeError("Unable to distribute vote deficit within cap")

    while deficit < 0:
        for idx in reversed(tail_indices):
            if counts[idx] > 0:
                counts[idx] -= 1
                deficit += 1
                if deficit == 0:
                    break

    return counts


def _allocate_comment_counts(
    rng: random.Random,
    *,
    drafts: list[_PostDraft],
    vote_counts: list[int],
    total_comments: int,
) -> list[int]:
    """Allocate exact total_comments biased toward active, high-voted non-archived posts."""
    counts = [0] * len(drafts)
    eligible = [idx for idx, draft in enumerate(drafts) if not draft.is_archived]
    weights = [float(vote_counts[idx] + 3) for idx in eligible]
    weight_sum = sum(weights)

    for pos, idx in enumerate(eligible):
        counts[idx] = int((weights[pos] / weight_sum) * total_comments)

    deficit = total_comments - sum(counts)
    ranked_eligible = sorted(eligible, key=lambda i: (-vote_counts[i], i))
    cursor = 0
    while deficit > 0:
        idx = ranked_eligible[cursor % len(ranked_eligible)]
        counts[idx] += 1
        deficit -= 1
        cursor += 1

    while deficit < 0:
        for idx in reversed(ranked_eligible):
            if counts[idx] > 0:
                counts[idx] -= 1
                deficit += 1
                if deficit == 0:
                    break

    return counts


def _build_texture_tiles(rng: random.Random) -> list[Image.Image]:
    """Prebuild deterministic grayscale-tinted RGB noise tiles in memory."""
    tiles: list[Image.Image] = []
    for _ in range(TEXTURE_TILE_COUNT):
        raw = rng.randbytes(500 * 350)
        tile = Image.frombytes("L", (500, 350), raw)
        tiles.append(tile.resize((PHOTO_WIDTH, PHOTO_HEIGHT), Image.Resampling.BILINEAR).convert("RGB"))
    return tiles


def _render_issue_card_jpeg(
    draft: _PostDraft,
    tile: Image.Image,
    *,
    font_lg: ImageFont.ImageFont,
    font_md: ImageFont.ImageFont,
    font_sm: ImageFont.ImageFont,
) -> bytes:
    """Render a deterministic 1000x700 textured campus issue evidence card as JPEG."""
    palette = _CATEGORY_SPECS[draft.category]["palette"]
    base = Image.new("RGB", (PHOTO_WIDTH, PHOTO_HEIGHT), (241, 245, 249))
    img = Image.blend(base, tile, 0.24)
    draw = ImageDraw.Draw(img)

    # Header bar
    draw.rectangle([0, 0, PHOTO_WIDTH, 88], fill=palette["header"])
    draw.text(
        (36, 26),
        f"FLAGGED CAMPUS EVIDENCE // {palette['label']}",
        fill=(255, 255, 255),
        font=font_lg,
    )

    # Outer evidence frame + blueprint grid
    draw.rectangle([42, 118, 958, 636], outline=(100, 116, 139), width=3)
    for gx in range(110, 930, 82):
        draw.line([(gx, 148), (gx, 606)], fill=(203, 213, 225), width=1)
    for gy in range(170, 600, 72):
        draw.line([(68, gy), (932, gy)], fill=(203, 213, 225), width=1)

    # Left schematic highlight block
    draw.rectangle(
        [76, 178, 412, 536],
        fill=palette["accent_fill"],
        outline=palette["accent_border"],
        width=3,
    )
    draw.rectangle([108, 214, 380, 332], outline=palette["header"], width=3)
    draw.line([(108, 214), (380, 332)], fill=palette["accent_border"], width=2)
    draw.line([(380, 214), (108, 332)], fill=palette["accent_border"], width=2)
    draw.text((112, 368), f"ISSUE #{draft.id:05d}", fill=palette["header"], font=font_lg)
    draw.text((112, 416), f"STATUS: {draft.status.value.upper()}", fill=(30, 41, 59), font=font_sm)
    draw.text((112, 448), f"PRIORITY: {draft.priority.value.upper()}", fill=(30, 41, 59), font=font_sm)

    # Right text panel
    title_line_1 = draft.title[:36]
    title_line_2 = draft.title[36:72]
    draw.text((444, 198), title_line_1, fill=(15, 23, 42), font=font_md)
    if title_line_2:
        draw.text((444, 232), title_line_2, fill=(15, 23, 42), font=font_md)
    draw.text((444, 290), f"Location: {draft.location[:42]}", fill=(51, 65, 85), font=font_sm)
    draw.text(
        (444, 326),
        f"Category: {draft.category.value}  |  Dept: {draft.assigned_department or 'Unassigned'}",
        fill=(51, 65, 85),
        font=font_sm,
    )
    draw.text(
        (444, 362),
        f"Logged: {draft.created_at.strftime('%Y-%m-%d %H:%M UTC')}",
        fill=(71, 85, 105),
        font=font_sm,
    )
    draw.rectangle([444, 422, 910, 520], outline=(148, 163, 184), width=2)
    draw.text(
        (462, 458),
        "SYNTHETIC BENCHMARK CARD (SEED 322)",
        fill=(71, 85, 105),
        font=font_sm,
    )

    # Footer bar
    draw.text(
        (44, 654),
        "Flagged CET 322 Track B — Programmatic Pillow Attachment (1000x700 JPEG)",
        fill=(100, 116, 139),
        font=font_sm,
    )

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=PHOTO_JPEG_QUALITY)
    return buf.getvalue()


def _copy_rows(cur: Any, sql: str, rows: list[tuple[Any, ...]]) -> None:
    with cur.copy(sql) as copy:
        for row in rows:
            copy.write_row(row)


def seed_database(
    engine: Engine,
    *,
    reset: bool = False,
    small: bool = False,
    manifest_path: Path | str = DEFAULT_MANIFEST_PATH,
    bcrypt_rounds: int | None = None,
) -> dict[str, Any]:
    """Seed PostgreSQL deterministically (SEED = 322) and export test_manifest.json."""
    scale = SMALL_SCALE if small else FULL_SCALE
    resolved_manifest_path = Path(manifest_path)

    init_db(engine)

    with engine.begin() as sa_conn:
        sa_conn.execute(text("SET LOCAL lock_timeout = '15s'"))
        has_existing = sa_conn.execute(
            text("SELECT EXISTS(SELECT 1 FROM users) OR EXISTS(SELECT 1 FROM posts)")
        ).scalar_one()
        if has_existing and not reset:
            raise RuntimeError(
                "Database already contains data. Re-run with --reset to truncate and re-seed."
            )

        # Truncate when --reset is passed OR when DB is empty so SERIAL sequences start at 1.
        sa_conn.execute(
            text("TRUNCATE TABLE comments, votes, attachments, posts, users RESTART IDENTITY CASCADE")
        )

        rng = random.Random(SEED)
        today_utc = datetime.now(timezone.utc).date()
        base_midnight = datetime.combine(today_utc, time.min)

        student_hash = hash_password(STUDENT_PASSWORD, rounds=bcrypt_rounds)
        official_hash = hash_password(OFFICIAL_PASSWORD, rounds=bcrypt_rounds)

        user_rows = _build_student_rows(
            rng,
            num_students=scale.students,
            student_hash=student_hash,
            official_hash=official_hash,
            base_midnight=base_midnight,
        )
        drafts, hot_set, attachment_set = _build_posts(
            rng,
            scale=scale,
            base_midnight=base_midnight,
        )
        vote_counts = _allocate_vote_counts(
            rng,
            drafts=drafts,
            hot_set=hot_set,
            scale=scale,
        )
        comment_counts = _allocate_comment_counts(
            rng,
            drafts=drafts,
            vote_counts=vote_counts,
            total_comments=scale.comments,
        )

        # Build votes and comments deterministically before writing to PostgreSQL.
        student_ids = list(range(1, scale.students + 1))
        dept_to_official_id = {
            dept: scale.students + 1 + offset
            for offset, (_, _, dept) in enumerate(OFFICIAL_ACCOUNTS)
        }
        official_ids = list(dept_to_official_id.values())

        vote_rows: list[tuple[int, int, datetime]] = []
        for idx, k in enumerate(vote_counts):
            if k <= 0:
                continue
            post = drafts[idx]
            voters = rng.sample(student_ids, k)
            for voter_id in voters:
                vote_rows.append((post.id, voter_id, post.created_at))

        comment_rows: list[tuple[int, int, str, datetime]] = []
        for idx, k in enumerate(comment_counts):
            if k <= 0:
                continue
            post = drafts[idx]
            default_dept = _CATEGORY_SPECS[post.category]["default_dept"]
            preferred_official_id = dept_to_official_id.get(
                post.assigned_department or default_dept,
                official_ids[0],
            )
            for c_idx in range(k):
                is_official_reply = rng.random() < 0.20
                if is_official_reply:
                    author_id = preferred_official_id
                    body = rng.choice(_OFFICIAL_COMMENTS)
                else:
                    author_id = rng.choice(student_ids)
                    body = rng.choice(_STUDENT_COMMENTS)
                c_time = min(post.created_at + timedelta(minutes=15 * (c_idx + 1)), base_midnight)
                comment_rows.append((post.id, author_id, body, c_time))

        tiles = _build_texture_tiles(rng)
        font_lg = ImageFont.load_default(size=28)
        font_md = ImageFont.load_default(size=22)
        font_sm = ImageFont.load_default(size=18)

        raw_conn = sa_conn.connection.driver_connection
        with raw_conn.cursor() as cur:
            _copy_rows(
                cur,
                "COPY users (full_name, email, password_hash, role, department, created_at) FROM STDIN",
                user_rows,
            )

            post_copy_rows = [
                (
                    d.author_id,
                    d.is_anonymous,
                    d.title,
                    d.description,
                    d.category.value,
                    d.location,
                    d.status.value,
                    d.priority.value,
                    d.assigned_department,
                    None,  # Linked after COPY to avoid forward FK ordering conflicts.
                    d.official_note,
                    d.is_archived,
                    0,
                    0,
                    d.created_at,
                    d.updated_at,
                )
                for d in drafts
            ]
            _copy_rows(
                cur,
                (
                    "COPY posts (author_id, is_anonymous, title, description, category, location, "
                    "status, priority, assigned_department, duplicate_of_id, official_note, "
                    "is_archived, vote_count, comment_count, created_at, updated_at) FROM STDIN"
                ),
                post_copy_rows,
            )

            dup_pairs = [(d.id, d.duplicate_of_id) for d in drafts if d.duplicate_of_id is not None]
            if dup_pairs:
                child_ids = [pair[0] for pair in dup_pairs]
                parent_ids = [pair[1] for pair in dup_pairs]
                cur.execute(
                    """
                    UPDATE posts AS p
                    SET duplicate_of_id = v.parent_id
                    FROM unnest(%s::int[], %s::int[]) AS v(child_id, parent_id)
                    WHERE p.id = v.child_id
                    """,
                    (child_ids, parent_ids),
                )

            # Stream Pillow JPEG attachments directly in binary COPY to keep memory low.
            with cur.copy(
                "COPY attachments (post_id, filename, mime_type, size_bytes, width, height, data, created_at) "
                "FROM STDIN (FORMAT BINARY)"
            ) as att_copy:
                att_copy.set_types(
                    ["int4", "varchar", "varchar", "int4", "int4", "int4", "bytea", "timestamp"]
                )
                for idx in sorted(attachment_set):
                    draft = drafts[idx]
                    jpeg_bytes = _render_issue_card_jpeg(
                        draft,
                        tiles[idx % len(tiles)],
                        font_lg=font_lg,
                        font_md=font_md,
                        font_sm=font_sm,
                    )
                    att_copy.write_row(
                        (
                            draft.id,
                            f"seed_issue_{draft.id:05d}.jpg",
                            "image/jpeg",
                            len(jpeg_bytes),
                            PHOTO_WIDTH,
                            PHOTO_HEIGHT,
                            jpeg_bytes,
                            draft.created_at,
                        )
                    )

            _copy_rows(
                cur,
                "COPY votes (post_id, user_id, created_at) FROM STDIN",
                vote_rows,
            )
            _copy_rows(
                cur,
                "COPY comments (post_id, author_id, body, created_at) FROM STDIN",
                comment_rows,
            )

        # Sync denormalized counters strictly from PostgreSQL truth inside the same transaction.
        sa_conn.execute(
            text(
                """
                UPDATE posts AS p
                SET vote_count = v.cnt
                FROM (
                    SELECT p2.id AS post_id, COUNT(vt.id)::INT AS cnt
                    FROM posts AS p2
                    LEFT JOIN votes AS vt ON vt.post_id = p2.id
                    GROUP BY p2.id
                ) AS v
                WHERE p.id = v.post_id
                """
            )
        )
        sa_conn.execute(
            text(
                """
                UPDATE posts AS p
                SET comment_count = c.cnt
                FROM (
                    SELECT p2.id AS post_id, COUNT(cm.id)::INT AS cnt
                    FROM posts AS p2
                    LEFT JOIN comments AS cm ON cm.post_id = p2.id
                    GROUP BY p2.id
                ) AS c
                WHERE p.id = c.post_id
                """
            )
        )

        hot_post_ids = [
            int(row[0])
            for row in sa_conn.execute(
                text(
                    """
                    SELECT id FROM posts
                    WHERE is_archived = FALSE
                    ORDER BY vote_count DESC, created_at DESC, id DESC
                    LIMIT 50
                    """
                )
            ).all()
        ]
        sample_post_ids = [
            int(row[0])
            for row in sa_conn.execute(
                text(
                    """
                    SELECT id FROM posts
                    WHERE is_archived = FALSE
                    ORDER BY id ASC
                    LIMIT 200
                    """
                )
            ).all()
        ]
        attachment_ids = [
            int(row[0])
            for row in sa_conn.execute(
                text(
                    """
                    SELECT a.id
                    FROM attachments AS a
                    JOIN posts AS p ON p.id = a.post_id
                    WHERE p.is_archived = FALSE
                    ORDER BY a.id ASC
                    """
                )
            ).all()
        ]

    # Reclaim dead tuples from counter-sync UPDATEs and refresh planner stats immediately.
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as analyze_conn:
        analyze_conn.execute(text("VACUUM ANALYZE users, posts, attachments, votes, comments"))

    manifest: dict[str, Any] = {
        "seed": SEED,
        "mode": scale.mode,
        "counts": {
            "users": scale.students + len(OFFICIAL_ACCOUNTS),
            "students": scale.students,
            "officials": len(OFFICIAL_ACCOUNTS),
            "posts": scale.posts,
            "attachments": scale.attachments,
            "votes": scale.votes,
            "comments": scale.comments,
        },
        "student_password": STUDENT_PASSWORD,
        "official_password": OFFICIAL_PASSWORD,
        "student_emails": [f"student_{idx:03d}@campus.test" for idx in range(1, scale.students + 1)],
        "official_emails": [email for _, email, _ in OFFICIAL_ACCOUNTS],
        "hot_post_ids": hot_post_ids,
        "post_ids": sample_post_ids,
        "attachment_ids": attachment_ids,
        "search_terms": list(SEARCH_TERMS),
        "categories": [cat.value for cat in PostCategory],
    }

    resolved_manifest_path.parent.mkdir(parents=True, exist_ok=True)
    resolved_manifest_path.write_text(
        json.dumps(manifest, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Seed PostgreSQL with deterministic synthetic Flagged campus data (SEED = 322).",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Truncate all tables (RESTART IDENTITY CASCADE) before seeding.",
    )
    parser.add_argument(
        "--small",
        action="store_true",
        help="Seed compact dataset (50 students, 5 officials, 500 posts, 50 photos, 2,500 votes, 1,000 comments).",
    )
    parser.add_argument(
        "--manifest-path",
        type=Path,
        default=DEFAULT_MANIFEST_PATH,
        help="Output path for generated load_tests/test_manifest.json.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for deterministic synthetic database seeding."""
    args = _parse_args(argv)
    settings = Settings.from_env()
    engine = create_db_engine(settings)

    start = time_mod.perf_counter()
    try:
        manifest = seed_database(
            engine,
            reset=args.reset,
            small=args.small,
            manifest_path=args.manifest_path,
            bcrypt_rounds=settings.bcrypt_rounds,
        )
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()

    elapsed = time_mod.perf_counter() - start
    counts = manifest["counts"]
    print(
        f"Seeded Flagged ({manifest['mode']} mode, SEED={manifest['seed']}) in {elapsed:.2f}s: "
        f"users={counts['users']}, posts={counts['posts']}, attachments={counts['attachments']}, "
        f"votes={counts['votes']}, comments={counts['comments']} -> {args.manifest_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
