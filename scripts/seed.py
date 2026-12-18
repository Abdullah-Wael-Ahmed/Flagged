"""Realistic campus data seeder (50 curated posts + cached internet photos) for Flagged."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
import hashlib
import io
import json
from pathlib import Path
import random
import ssl
import sys
import time as time_mod
from typing import Any
from urllib.error import HTTPError, URLError
import urllib.request

from fastapi import HTTPException
from PIL import Image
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
from app.services.image_service import ProcessedImage, process_image_bytes  # noqa: E402
from scripts.init_db import init_db  # noqa: E402

SEED = 322
STUDENT_PASSWORD = "DemoStudent!2026"
OFFICIAL_PASSWORD = "DemoOfficial!2026"
DEFAULT_MANIFEST_PATH = PROJECT_ROOT / "load_tests" / "test_manifest.json"
DEFAULT_CACHE_DIR = PROJECT_ROOT / ".cache" / "seed_photos"

DOWNLOAD_TIMEOUT_SECONDS = 20
DOWNLOAD_MAX_BYTES = 12 * 1024 * 1024
DOWNLOAD_WORKERS = 4
DOWNLOAD_USER_AGENT = "FlaggedCampusSeeder/1.0 (https://github.com/flagged; educational demo)"

_CACHE_EXTENSIONS: tuple[tuple[str, str], ...] = (
    (".webp", "image/webp"),
    (".jpg", "image/jpeg"),
)

OFFICIAL_ACCOUNTS: tuple[tuple[str, str, str], ...] = (
    ("Dr. Nadia Mansour", "nadia.mansour@campus.edu", AssignedDepartment.IT.value),
    ("Eng. Tariq Haddad", "tariq.haddad@campus.edu", AssignedDepartment.FACILITIES.value),
    ("Layla Darwish", "layla.darwish@campus.edu", AssignedDepartment.STUDENT_AFFAIRS.value),
    ("Prof. Karim Nasser", "karim.nasser@campus.edu", AssignedDepartment.ACADEMIC_AFFAIRS.value),
    ("Omar Khalil", "omar.khalil@campus.edu", AssignedDepartment.CAMPUS_SERVICES.value),
)

STUDENT_ACCOUNTS: tuple[tuple[str, str], ...] = (
    ("Amina Saleh", "amina.saleh@campus.edu"),
    ("Daniel Park", "daniel.park@campus.edu"),
    ("Sofia Martinez", "sofia.martinez@campus.edu"),
    ("Youssef Mansoor", "youssef.mansoor@campus.edu"),
    ("Priya Patel", "priya.patel@campus.edu"),
    ("Noah Lindholm", "noah.lindholm@campus.edu"),
    ("Hana Khoury", "hana.khoury@campus.edu"),
    ("Marcus Thompson", "marcus.thompson@campus.edu"),
    ("Lina Farouk", "lina.farouk@campus.edu"),
    ("Ethan Brooks", "ethan.brooks@campus.edu"),
    ("Maya Haddad", "maya.haddad@campus.edu"),
    ("Rami Al-Masri", "rami.almasri@campus.edu"),
    ("Chloe Nguyen", "chloe.nguyen@campus.edu"),
    ("Adam Kowalski", "adam.kowalski@campus.edu"),
    ("Nour Barakat", "nour.barakat@campus.edu"),
    ("Samuel Osei", "samuel.osei@campus.edu"),
    ("Farah Tamimi", "farah.tamimi@campus.edu"),
    ("Lucas Ferreira", "lucas.ferreira@campus.edu"),
    ("Reem Qasim", "reem.qasim@campus.edu"),
    ("Hannah Weber", "hannah.weber@campus.edu"),
    ("Zaid Shaheen", "zaid.shaheen@campus.edu"),
    ("Isabella Rossi", "isabella.rossi@campus.edu"),
    ("Sami Najjar", "sami.najjar@campus.edu"),
    ("Grace Kim", "grace.kim@campus.edu"),
    ("Bilal Hamdan", "bilal.hamdan@campus.edu"),
    ("Olivia Bennett", "olivia.bennett@campus.edu"),
    ("Dina Zaydan", "dina.zaydan@campus.edu"),
    ("Tarek Ayoub", "tarek.ayoub@campus.edu"),
)

SEARCH_TERMS: tuple[str, ...] = (
    "wifi",
    "projector",
    "lab",
    "water",
    "library",
    "leak",
    "printer",
    "outlet",
    "elevator",
    "bike",
)


@dataclass(frozen=True)
class SeedPost:
    """Single curated campus-issue post with its verified photo URL and comments."""

    slug: str
    title: str
    description: str
    category: PostCategory
    location: str
    status: PostStatus
    priority: PostPriority
    assigned_department: str | None
    author_idx: int
    days_ago: int
    hour: int
    votes: int
    photo_url: str
    comments: tuple[tuple[str, str], ...] = ()  # ("student"|"official", body)
    is_anonymous: bool = False
    is_archived: bool = False
    duplicate_of_slug: str | None = None
    official_note: str | None = None


def _build_ssl_context() -> ssl.SSLContext:
    """Use certifi CA bundle when installed (avoids stale Windows trust stores)."""
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


_SSL_CONTEXT = _build_ssl_context()

# 50 visually verified Wikimedia Commons photos paired with realistic campus issues,
# phrased in the original seeder's style/locations so department_model.joblib scores accurately.
SEED_POSTS: tuple[SeedPost, ...] = (
    # --- FACILITIES (12) ---
    SeedPost(
        slug="fac-ceiling-water",
        title="Water-stained ceiling tile leak in Building A - Ground Corridor",
        description=(
            "Water leaks from a soaked drop-ceiling tile in Building A - Ground Corridor, leaving a damp stain "
            "and creating a slip hazard on the tiled hallway below. Observed consistently over the past three academic days."
        ),
        category=PostCategory.FACILITIES,
        location="Building A - Ground Corridor",
        status=PostStatus.IN_PROGRESS,
        priority=PostPriority.HIGH,
        assigned_department=AssignedDepartment.FACILITIES.value,
        author_idx=0,
        days_ago=2,
        hour=9,
        votes=21,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/b/b9/Ceiling_water_damage.jpg/960px-Ceiling_water_damage.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Plumbing team isolated a condensation drain above the corridor; tile replacement scheduled.",
        comments=(
            ("student", "Walked past at 8:30 AM and there's a noticeable damp smell in that corner now."),
            ("official", "Official Update: Our plumber traced the drip to the AC drain pan above the corridor. Tile swap follows once dry."),
            ("student", "Thanks for checking it out so quickly."),
        ),
    ),
    SeedPost(
        slug="fac-ceiling-peel",
        title="Peeling ceiling paint and moisture leak in Building D - Room 108",
        description=(
            "Water seepage behind the plaster ceiling in Building D - Room 108 causes paint flakes to peel "
            "and drop onto desks during afternoon classes. Confirmed by multiple students attending the same section."
        ),
        category=PostCategory.FACILITIES,
        location="Building D - Room 108",
        status=PostStatus.UNDER_REVIEW,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.FACILITIES.value,
        author_idx=2,
        days_ago=8,
        hour=14,
        votes=9,
        photo_url="https://upload.wikimedia.org/wikipedia/commons/1/1a/Ceiling_sheetrock_damaged_by_water_so_paint_was_peeling.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=original",
        official_note="Roofing inspection booked to confirm whether seepage is still active before repainting.",
        comments=(
            ("student", "A few dry paint chips landed right on my notebook during Tuesday's seminar."),
            ("official", "Official Update: Added to the roofing moisture-check list for Thursday morning."),
        ),
    ),
    SeedPost(
        slug="fac-basement-leak",
        title="Hot water leak on floor near Building E - Stairwell 2",
        description=(
            "Steam and standing water leak onto the tiled hallway floor outside Building E - Stairwell 2, "
            "creating a slip hazard near the vending area. Affects accessibility and daily workflow for nearby rooms."
        ),
        category=PostCategory.FACILITIES,
        location="Building E - Stairwell 2",
        status=PostStatus.IN_PROGRESS,
        priority=PostPriority.URGENT,
        assigned_department=AssignedDepartment.FACILITIES.value,
        author_idx=4,
        days_ago=1,
        hour=7,
        votes=26,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a8/2008-03-14_Basement_hot_water_leak_in_the_Murphy_Ballroom_1.jpg/960px-2008-03-14_Basement_hot_water_leak_in_the_Murphy_Ballroom_1.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Emergency valve shutoff in progress; lower corridor temporarily cordoned off.",
        comments=(
            ("student", "Almost slipped heading down to Locker Bay 2 — please put signs on the top stair landing too!"),
            ("official", "Official Update: Emergency crew is on site with wet-vacs and barricades are going up at both entrances."),
            ("student", "Appreciate the fast response. Avoid the basement until they clear it."),
        ),
    ),
    SeedPost(
        slug="fac-rusted-pipe",
        title="Rusted water pipe leak onto floor near Building A - Ground Corridor",
        description=(
            "An overhead pipe outside Building A - Ground Corridor is corroded and leaks water steadily onto "
            "the walkway, creating a slip hazard. Observed consistently over the past three academic days."
        ),
        category=PostCategory.FACILITIES,
        location="Building A - Ground Corridor",
        status=PostStatus.OPEN,
        priority=PostPriority.HIGH,
        assigned_department=AssignedDepartment.FACILITIES.value,
        author_idx=7,
        days_ago=5,
        hour=11,
        votes=14,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/f/f5/Leak_in_rusted_pipe_side_view.jpg/960px-Leak_in_rusted_pipe_side_view.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        comments=(
            ("student", "That spot stays wet even on sunny afternoons because it keeps dripping."),
            ("student", "Looks pretty corroded, probably needs a full section replacement before winter."),
        ),
    ),
    SeedPost(
        slug="fac-broken-sink",
        title="Broken utility sink with detached fasteners in Campus Gym Locker Room",
        description=(
            "The wall-mounted wash sink in Campus Gym Locker Room has a cracked rim and detached fasteners "
            "that shift when water runs. Affects accessibility and daily workflow for nearby rooms."
        ),
        category=PostCategory.FACILITIES,
        location="Campus Gym Locker Room",
        status=PostStatus.UNDER_REVIEW,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.FACILITIES.value,
        author_idx=10,
        days_ago=12,
        hour=16,
        votes=8,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/2/21/Broken_sink.JPG/960px-Broken_sink.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Replacement stainless basin requested through capital maintenance budget.",
        comments=(
            ("student", "We've been using the sink in the next wing instead, though it gets crowded right after class."),
        ),
    ),
    SeedPost(
        slug="fac-toilet-out",
        title="Restroom access closed due to water leak near Main Library - Floor 3",
        description=(
            "The tiled hallway restroom near Main Library - Floor 3 is blocked off with yellow barriers "
            "after a plumbing water leak creating a slip hazard. Temporary workaround failed after maintenance inspection."
        ),
        category=PostCategory.FACILITIES,
        location="Main Library - Floor 3",
        status=PostStatus.IN_PROGRESS,
        priority=PostPriority.HIGH,
        assigned_department=AssignedDepartment.FACILITIES.value,
        author_idx=12,
        days_ago=3,
        hour=13,
        votes=19,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/2/27/Sainsbury%27s_out_of_order_toilet%2C_Low_Hall%2C_Chingford_2020_August_30.jpg/960px-Sainsbury%27s_out_of_order_toilet%2C_Low_Hall%2C_Chingford_2020_August_30.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Backflow valve part arrived today; plumbing crew expects reopening tomorrow afternoon.",
        comments=(
            ("student", "Is there another step-free restroom nearby in the meantime?"),
            ("official", "Official Update: Yes — the single-user accessible restroom beside the East Reading Room remains open. Part arrived today."),
        ),
    ),
    SeedPost(
        slug="fac-broken-door",
        title="Broken door trim and unresponsive latch at Building A - Ground Corridor",
        description=(
            "The exterior door frame at Building A - Ground Corridor has splintered wood trim and a loose "
            "latch that fails to catch valid entry reliably. Reported during peak morning traffic between classes."
        ),
        category=PostCategory.FACILITIES,
        location="Building A - Ground Corridor",
        status=PostStatus.FIXED,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.FACILITIES.value,
        author_idx=15,
        days_ago=14,
        hour=10,
        votes=7,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/1/1d/Broken_door_handle_%283960754933%29.jpg/960px-Broken_door_handle_%283960754933%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Carpentry patched the damaged jamb trim and re-aligned the strike plate. Verified closing cleanly.",
        comments=(
            ("official", "Official Update: Jamb repair and latch realignment completed yesterday morning."),
            ("student", "Tested it this morning — closes smoothly now, thanks!"),
        ),
    ),
    SeedPost(
        slug="fac-broken-bench",
        title="Broken wooden bench and detached fasteners in Campus Gym Locker Room",
        description=(
            "Wooden bench slats outside Campus Gym Locker Room have broken fasteners and snapped boards "
            "along the walkway, leaving sharp edges exposed. Observed consistently over the past three academic days."
        ),
        category=PostCategory.FACILITIES,
        location="Campus Gym Locker Room",
        status=PostStatus.FIXED,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.FACILITIES.value,
        author_idx=18,
        days_ago=4,
        hour=15,
        votes=11,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/1/11/Broken_bench_Briant_Pond_Park_Summit_NJ_2009.jpg/960px-Broken_bench_Briant_Pond_Park_Summit_NJ_2009.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Damaged bench removed and replaced with treated timber slats by grounds crew.",
        comments=(
            ("student", "Saw grounds removing the splintered boards earlier today."),
            ("official", "Official Update: New slats installed and bolted down. Thanks for flagging the hazard."),
        ),
    ),
    SeedPost(
        slug="fac-cracked-sidewalk2",
        title="Cracked walkway concrete and slip hazard near Building E - Stairwell 2",
        description=(
            "Tree roots cracked and lifted the concrete walkway outside Building E - Stairwell 2, creating "
            "a raised hazard in low light. Observed consistently over the past three academic days."
        ),
        category=PostCategory.FACILITIES,
        location="Building E - Stairwell 2",
        status=PostStatus.OPEN,
        priority=PostPriority.URGENT,
        assigned_department=None,
        author_idx=20,
        days_ago=1,
        hour=18,
        votes=23,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/b/ba/Cracked_sidewalk_in_Manhattan.jpg/960px-Cracked_sidewalk_in_Manhattan.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        comments=(
            ("student", "It's even worse for anyone rolling luggage or using a wheelchair — forced onto the road."),
            ("student", "Nearly wiped out biking past here after sunset last night."),
        ),
    ),
    SeedPost(
        slug="fac-elevator-out",
        title="Elevator door out of service in Engineering Wing Elevator B",
        description=(
            "The elevator servicing Engineering Wing Elevator B is blocked out of order with a safety bollard "
            "after repeated door sensor faults. Affects accessibility and daily workflow for nearby rooms."
        ),
        category=PostCategory.FACILITIES,
        location="Engineering Wing Elevator B",
        status=PostStatus.IN_PROGRESS,
        priority=PostPriority.HIGH,
        assigned_department=AssignedDepartment.FACILITIES.value,
        author_idx=22,
        days_ago=3,
        hour=8,
        votes=24,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/f/fb/Rouses_Market%2C_Baronne_Street_New_Orleans%2C_May_2026_-_Parking_garage_elevator_out_of_order.jpg/960px-Rouses_Market%2C_Baronne_Street_New_Orleans%2C_May_2026_-_Parking_garage_elevator_out_of_order.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Elevator vendor replaced the door interlock relay; awaiting final safety inspection.",
        comments=(
            ("student", "Same elevator broke right before midterms too."),
            ("official", "Official Update: Vendor finished the relay swap; state safety sign-off is expected Friday."),
        ),
    ),
    SeedPost(
        slug="fac-cracked-window",
        title="Cracked stairwell window glass pane in Building E - Stairwell 2",
        description=(
            "A diamond glass window pane in Building E - Stairwell 2 has deep spiderweb cracks running to "
            "every edge and rattles when the stairwell door closes. Reported during peak morning traffic between classes."
        ),
        category=PostCategory.FACILITIES,
        location="Building E - Stairwell 2",
        status=PostStatus.OPEN,
        priority=PostPriority.URGENT,
        assigned_department=None,
        author_idx=25,
        days_ago=2,
        hour=12,
        votes=16,
        is_anonymous=True,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/9/9f/Cracked_pane_of_glass_above_the_altar_-_geograph.org.uk_-_7461197.jpg/960px-Cracked_pane_of_glass_above_the_altar_-_geograph.org.uk_-_7461197.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        comments=(
            ("student", "Definitely looks like one strong wind gust could loosen a piece."),
        ),
    ),
    SeedPost(
        slug="fac-fluorescent-u",
        title="Flickering ceiling light fixture without guard in Lecture Hall 305",
        description=(
            "An overhead ceiling light fixture in Lecture Hall 305 is missing its diffuser guard and strobes "
            "continuously throughout morning lectures. Confirmed by multiple students attending the same section."
        ),
        category=PostCategory.FACILITIES,
        location="Lecture Hall 305",
        status=PostStatus.FIXED,
        priority=PostPriority.LOW,
        assigned_department=AssignedDepartment.FACILITIES.value,
        author_idx=27,
        days_ago=19,
        hour=9,
        votes=5,
        is_archived=True,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/5/58/Recessed_U_fluorescent_bulb_ceiling_lighting_without_guard.JPG/960px-Recessed_U_fluorescent_bulb_ceiling_lighting_without_guard.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Upgraded fixture to LED panel and fitted acrylic diffuser. Archived post-verification.",
        comments=(
            ("official", "Official Update: Swapped for an LED retrofit panel with diffuser cover."),
        ),
    ),

    # --- LABS (10) ---
    SeedPost(
        slug="lab-bsod",
        title="Lab workstation fails to boot Linux or Windows in Building B - Lab 3",
        description=(
            "Workstation #14 in Building B - Lab 3 stops at a blue screen crash error and cannot launch "
            "required IDE tools. Confirmed by multiple students attending the same section."
        ),
        category=PostCategory.LABS,
        location="Building B - Lab 3",
        status=PostStatus.OPEN,
        priority=PostPriority.HIGH,
        assigned_department=AssignedDepartment.IT.value,
        author_idx=1,
        days_ago=1,
        hour=11,
        votes=18,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/a/af/Blue_screen_of_death_on_CRT.jpg/960px-Blue_screen_of_death_on_CRT.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        comments=(
            ("student", "Happened to me on Monday too right before submitting Lab 4!"),
            ("student", "Moving to #15 works fine, so maybe bad RAM on #14."),
        ),
    ),
    SeedPost(
        slug="lab-broken-mac",
        title="Lab laptop display dim and unreadable in Media Production Lab 12",
        description=(
            "Loaner laptop #7 in Media Production Lab 12 has dark vertical bands and washed out backlight across "
            "the lower screen unless room lights are turned off. Observed consistently over the past three academic days."
        ),
        category=PostCategory.LABS,
        location="Media Production Lab 12",
        status=PostStatus.UNDER_REVIEW,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.IT.value,
        author_idx=3,
        days_ago=6,
        hour=15,
        votes=8,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/8/8b/Damaged_MacBook_Pro_screen_%281%29.jpg/960px-Damaged_MacBook_Pro_screen_%281%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Removed from loaner rotation while checking AppleCare / display cable repair quote.",
        comments=(
            ("official", "Official Update: Unit #7 pulled from checkout pool for display diagnostics."),
        ),
    ),
    SeedPost(
        slug="lab-broken-key-c",
        title="Broken keyboards and missing keycaps in Engineering Wing - Computer Lab 1",
        description=(
            "Workstation #9 in Engineering Wing - Computer Lab 1 has a snapped C keycap and jammed keys ahead "
            "of practical assessments. Requires follow-up before upcoming midterm lab evaluations."
        ),
        category=PostCategory.LABS,
        location="Engineering Wing - Computer Lab 1",
        status=PostStatus.OPEN,
        priority=PostPriority.LOW,
        assigned_department=None,
        author_idx=5,
        days_ago=4,
        hour=13,
        votes=10,
        photo_url="https://upload.wikimedia.org/wikipedia/commons/d/d9/Dell_XPS_replacement_keyboard_with_broken_%22C%22_key.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=original",
        comments=(
            ("student", "I had to copy-paste the letter c off a PDF during my exam prep yesterday."),
        ),
    ),
    SeedPost(
        slug="lab-broken-key-i",
        title="Broken keyboard with jammed key in Science Hall - Bio Lab 4",
        description=(
            "The lab PC terminal in Science Hall - Bio Lab 4 has a popped-off I key that jams and double-types "
            "during data entry ahead of practical assessments. Requires follow-up before upcoming midterm lab evaluations."
        ),
        category=PostCategory.LABS,
        location="Science Hall - Bio Lab 4",
        status=PostStatus.FIXED,
        priority=PostPriority.LOW,
        assigned_department=AssignedDepartment.IT.value,
        author_idx=6,
        days_ago=3,
        hour=10,
        votes=6,
        photo_url="https://upload.wikimedia.org/wikipedia/commons/a/a3/Broken_key_I_on_QWERTY_keyboard.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=original",
        official_note="Replaced keyboard with a spare Logitech wired unit from IT stock.",
        comments=(
            ("official", "Official Update: Swapped out the damaged keyboard before the afternoon lab section."),
        ),
    ),
    SeedPost(
        slug="lab-dirty-kb1",
        title="Dirty jammed keyboards and unresponsive keys in Robotics Lab 102",
        description=(
            "Shared lab PC keyboards in Robotics Lab 102 are covered in dust, debris, and jammed keys ahead "
            "of practical assessments. Observed consistently over the past three academic days."
        ),
        category=PostCategory.LABS,
        location="Robotics Lab 102",
        status=PostStatus.OPEN,
        priority=PostPriority.LOW,
        assigned_department=AssignedDepartment.CAMPUS_SERVICES.value,
        author_idx=8,
        days_ago=9,
        hour=16,
        votes=7,
        is_anonymous=True,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/9/91/Dirty_keyboard.jpg/960px-Dirty_keyboard.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        comments=(
            ("student", "Some canned air and alcohol wipes at the front desk would help a ton."),
        ),
    ),
    SeedPost(
        slug="lab-dusty-fan",
        title="Lab workstation overheating from clogged CPU fan in CAD Studio Room 210",
        description=(
            "Workstation #4 running CAD and simulation software in CAD Studio Room 210 shuts down due to a "
            "dust-clogged heatsink fan on startup. Temporary workaround failed after device reboot."
        ),
        category=PostCategory.LABS,
        location="CAD Studio Room 210",
        status=PostStatus.IN_PROGRESS,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.IT.value,
        author_idx=11,
        days_ago=2,
        hour=14,
        votes=13,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/2/2c/Dusty_fan_and_heatsink.jpg/960px-Dusty_fan_and_heatsink.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Scheduled blow-out cleaning for the entire CAD Studio row this weekend.",
        comments=(
            ("student", "Probably why half the room sounds like jet engines during renders."),
            ("official", "Official Update: Servicing all 16 towers in CAD Studio Room 210 Saturday morning."),
        ),
    ),
    SeedPost(
        slug="lab-frayed-cord",
        title="Frayed power outlet charger cable at bench in Media Production Lab 12",
        description=(
            "The laptop charger cord in Media Production Lab 12 has frayed insulation wrapped in tape and "
            "sparks slightly when plugged in, so it needs inspection. Observed consistently over the past three academic days."
        ),
        category=PostCategory.LABS,
        location="Media Production Lab 12",
        status=PostStatus.OPEN,
        priority=PostPriority.HIGH,
        assigned_department=None,
        author_idx=13,
        days_ago=3,
        hour=17,
        votes=15,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/3/3f/75_The_esc_Key_Does_not_Help_Me_Escape_the_Fraying_of_Apple_Power_Cords.jpg/960px-75_The_esc_Key_Does_not_Help_Me_Escape_the_Fraying_of_Apple_Power_Cords.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        comments=(
            ("student", "Definitely needs replacing before it shorts out a port."),
        ),
    ),
    SeedPost(
        slug="lab-swollen-bat-s",
        title="Swollen battery hazard on bench 2 in Electronics Lab 305",
        description=(
            "A visibly swollen lithium battery was pulled from a handheld lab instrument on bench 2 in "
            "Electronics Lab 305 and isolated for inspection and safe disposal. Observed consistently over the past three academic days."
        ),
        category=PostCategory.LABS,
        location="Electronics Lab 305",
        status=PostStatus.OPEN,
        priority=PostPriority.URGENT,
        assigned_department=None,
        author_idx=14,
        days_ago=1,
        hour=10,
        votes=22,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e2/20250807_200849_Swollen_Samsung_battery%2C_side.jpg/960px-20250807_200849_Swollen_Samsung_battery%2C_side.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        comments=(
            ("student", "Good call pulling it out right away — definitely don't plug that back in."),
            ("student", "Is there a campus e-waste / Li-ion drum we should use for swollen packs?"),
        ),
    ),
    SeedPost(
        slug="lab-power-strip",
        title="Loose power outlet strip under bench 4 in Electronics Lab 305",
        description=(
            "The multi-socket power outlet strip under bench 4 in Electronics Lab 305 has worn contacts so "
            "chargers sag out when plugged in and needs inspection. Requires follow-up before upcoming midterm lab evaluations."
        ),
        category=PostCategory.LABS,
        location="Electronics Lab 305",
        status=PostStatus.UNDER_REVIEW,
        priority=PostPriority.HIGH,
        assigned_department=AssignedDepartment.FACILITIES.value,
        author_idx=16,
        days_ago=7,
        hour=13,
        votes=14,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/9/9f/2009-365-319_One_Power_Strip_to_Rule_Them_All_%284106215673%29.jpg/960px-2009-365-319_One_Power_Strip_to_Rule_Them_All_%284106215673%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Electrician checking socket tension and grounding across Benches 1–6.",
        comments=(
            ("student", "My oscilloscope rebooted twice when the plug slipped slightly."),
        ),
    ),
    SeedPost(
        slug="lab-3d-fail1",
        title="Lab 3D printer calibration drift on bench 2 in Robotics Lab 102",
        description=(
            "Lab 3D printer readings and nozzle extrusion in Robotics Lab 102 drift mid-print, leaving heavy "
            "stringing and failed overhangs. Confirmed by multiple students attending the same section."
        ),
        category=PostCategory.LABS,
        location="Robotics Lab 102",
        status=PostStatus.FIXED,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.IT.value,
        author_idx=19,
        days_ago=5,
        hour=16,
        votes=11,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/0/01/Dragon_print_2.jpg/960px-Dragon_print_2.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Cleared nozzle, swapped dry PLA spool, and tuned retraction. Calibration cube passed.",
        comments=(
            ("official", "Official Update: Cold-pulled the nozzle and moved filament into the drybox. Back online."),
            ("student", "Ran a 4-hour bracket print today and it came out super clean!"),
        ),
    ),

    # --- WIFI & IT (10) ---
    SeedPost(
        slug="it-spaghetti-rack",
        title="Tangled Ethernet cables in rack causing WiFi drops in Building A - Lecture Hall 101",
        description=(
            "Eduroam WiFi disconnects and wired ports drop in Building A - Lecture Hall 101 because the "
            "network closet rack is packed with unlabeled tangled cables. Temporary workaround failed after device reboot."
        ),
        category=PostCategory.WIFI_IT,
        location="Building A - Lecture Hall 101",
        status=PostStatus.UNDER_REVIEW,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.IT.value,
        author_idx=0,
        days_ago=11,
        hour=10,
        votes=17,
        is_anonymous=True,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/e/ea/Server_Rack_with_Spaghetti-Like_Mass_of_Network_Cables.jpg/960px-Server_Rack_with_Spaghetti-Like_Mass_of_Network_Cables.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Scheduled for summer break structured re-cabling; color-coded patch cords ordered.",
        comments=(
            ("student", "Explains why tracing a single dead room port takes half an hour."),
            ("official", "Official Update: Audit completed; full re-termination scheduled during low-occupancy break."),
        ),
    ),
    SeedPost(
        slug="it-tangled-mrbill",
        title="Ethernet patch cables loose across rack floor at Building C - Lab 7",
        description=(
            "Loose RJ45 Ethernet cables spill across the floor in front of the network rack at Building C - Lab 7, "
            "frequently snagging lab laptops and dropping links. Photos and diagnostic notes attached for rapid triage."
        ),
        category=PostCategory.WIFI_IT,
        location="Building C - Lab 7",
        status=PostStatus.IN_PROGRESS,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.IT.value,
        author_idx=2,
        days_ago=4,
        hour=12,
        votes=9,
        photo_url="https://upload.wikimedia.org/wikipedia/commons/f/f7/Tangled_cables_mrbill.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=original",
        official_note="Cable trays and Velcro ties requested for Thursday lab cleanup.",
        comments=(
            ("student", "We'd gladly help label them during lab hour once we have Velcro straps."),
        ),
    ),
    SeedPost(
        slug="it-kabelsalat",
        title="Loose Ethernet cables under west study tables in Main Library - Floor 2",
        description=(
            "Tangled wired Ethernet cables and power strips hang loose under the west study tables in Main "
            "Library - Floor 2, causing lab laptops to drop offline when kicked. Happens intermittently whenever room occupancy exceeds half capacity."
        ),
        category=PostCategory.WIFI_IT,
        location="Main Library - Floor 2",
        status=PostStatus.OPEN,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.IT.value,
        author_idx=6,
        days_ago=6,
        hour=19,
        votes=12,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/4/4b/Kabelsalat.jpg/960px-Kabelsalat.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        comments=(
            ("student", "Accidentally kicked the power strip off yesterday and killed three laptops."),
        ),
    ),
    SeedPost(
        slug="it-wifi-ap-out",
        title="Campus WiFi drops from outdoor access point in Dormitory Courtyard East",
        description=(
            "Eduroam WiFi disconnects every 10 minutes on the 5 GHz band near the outdoor access point in "
            "Dormitory Courtyard East. Students lose access to quiz submissions and course slides."
        ),
        category=PostCategory.WIFI_IT,
        location="Dormitory Courtyard East",
        status=PostStatus.OPEN,
        priority=PostPriority.HIGH,
        assigned_department=AssignedDepartment.IT.value,
        author_idx=9,
        days_ago=2,
        hour=17,
        votes=20,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/1/19/Outdoors_Wireless_Access_Point.jpg/960px-Outdoors_Wireless_Access_Point.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        comments=(
            ("student", "Same issue on iPhone and Linux laptop — signal shows full bars then refuses DNS."),
            ("student", "Probably water got into the weatherproof gland."),
        ),
    ),
    SeedPost(
        slug="it-wifi-ap-in",
        title="Weak WiFi signal from offline access point in Design Studio - Floor 3",
        description=(
            "The wall-mounted WiFi access point shows no link light in Design Studio - Floor 3, so WiFi coverage "
            "drops to one bar and cloud lab uploads stall. Happens intermittently whenever room occupancy exceeds half capacity."
        ),
        category=PostCategory.WIFI_IT,
        location="Design Studio - Floor 3",
        status=PostStatus.IN_PROGRESS,
        priority=PostPriority.HIGH,
        assigned_department=AssignedDepartment.IT.value,
        author_idx=11,
        days_ago=1,
        hour=14,
        votes=16,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/8/81/Access-point-wireless.jpg/960px-Access-point-wireless.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="PoE switch port showed power fault; network engineer testing alternate drop.",
        comments=(
            ("official", "Official Update: Confirmed PoE port failure on the 3rd-floor switch. Moving to a spare port today."),
        ),
    ),
    SeedPost(
        slug="it-wifi-router",
        title="Campus WiFi drops during peak lectures in Student Center Atrium",
        description=(
            "Eduroam WiFi disconnects every 10 minutes on the 5 GHz band in Student Center Atrium while the "
            "router reboots under load. Students lose access to quiz submissions and course slides."
        ),
        category=PostCategory.WIFI_IT,
        location="Student Center Atrium",
        status=PostStatus.FIXED,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.IT.value,
        author_idx=17,
        days_ago=6,
        hour=15,
        votes=12,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/3/38/20150208ipTIME_A2004NS_Wireless_router.jpg/960px-20150208ipTIME_A2004NS_Wireless_router.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Replaced legacy consumer router with managed campus enterprise WiFi 6 AP.",
        comments=(
            ("official", "Official Update: Installed an enterprise AP tied directly to campus VLAN."),
            ("student", "Night and day difference — zero drops during yesterday's seminar call!"),
        ),
    ),
    SeedPost(
        slug="it-ethernet-wall",
        title="Ethernet wall jacks offline at Engineering Hall 204",
        description=(
            "The wired RJ45 CAT6 wall port along the front podium of Engineering Hall 204 shows no link light "
            "for lab laptops. Students lose access to course slides and wired lab uploads."
        ),
        category=PostCategory.WIFI_IT,
        location="Engineering Hall 204",
        status=PostStatus.FIXED,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.IT.value,
        author_idx=21,
        days_ago=9,
        hour=9,
        votes=6,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/6/6b/Ethernet_Jack_on_Wall_-_CAT6.jpg/960px-Ethernet_Jack_on_Wall_-_CAT6.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Re-punched loose keystone termination behind wall plate; tested at 1 Gbps.",
        comments=(
            ("official", "Official Update: Wall plate re-terminated and verified full gigabit link."),
        ),
    ),
    SeedPost(
        slug="it-video-proj-1",
        title="Classroom projector HDMI signal flickering in Science Auditorium 201",
        description=(
            "The overhead projector in Science Auditorium 201 flashes green and black whenever laptops connect "
            "via HDMI or USB-C adapter. Confirmed by multiple students attending the same section."
        ),
        category=PostCategory.WIFI_IT,
        location="Science Auditorium 201",
        status=PostStatus.OPEN,
        priority=PostPriority.HIGH,
        assigned_department=AssignedDepartment.IT.value,
        author_idx=23,
        days_ago=2,
        hour=10,
        votes=19,
        photo_url="https://upload.wikimedia.org/wikipedia/commons/e/ee/Beamer_Infocus.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=original",
        comments=(
            ("student", "Happened four times during Physics 201 this morning."),
            ("student", "Sounds like a dying HDMI repeater box in the ceiling mount."),
        ),
    ),
    SeedPost(
        slug="it-printer-1",
        title="Network printer queue stuck with paper jam in Main Library - Floor 2",
        description=(
            "The shared laser printer in Main Library - Floor 2 keeps jamming inside the roller path and "
            "reporting offline despite paper and toner being full. Observed consistently over the past three academic days."
        ),
        category=PostCategory.WIFI_IT,
        location="Main Library - Floor 2",
        status=PostStatus.IN_PROGRESS,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.IT.value,
        author_idx=24,
        days_ago=1,
        hour=16,
        votes=15,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/7/70/CX82x_240.26_2.jpg/960px-CX82x_240.26_2.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Printer placed offline; vendor tech replacing worn pickup rollers tomorrow.",
        comments=(
            ("student", "Same thing happened to me — stop by the help desk to get your quota refunded."),
            ("official", "Official Update: Taken offline until roller kit arrives tomorrow morning."),
        ),
    ),
    SeedPost(
        slug="it-copier-1",
        title="Network printer queue stuck offline in Student Center Atrium",
        description=(
            "The shared laser printer queue and card reader in Student Center Atrium keep reporting offline "
            "despite paper and toner being full. Observed consistently over the past three academic days."
        ),
        category=PostCategory.WIFI_IT,
        location="Student Center Atrium",
        status=PostStatus.CLOSED,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.IT.value,
        author_idx=26,
        days_ago=15,
        hour=12,
        votes=6,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/3/38/Hunters_Point_Library_td_%282019-09-24%29_022_-_Cyber_Center.jpg/960px-Hunters_Point_Library_td_%282019-09-24%29_022_-_Cyber_Center.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        duplicate_of_slug="it-printer-1",
        official_note="Duplicate print-queue outage consolidated under the primary Library/Print Bay maintenance ticket.",
        comments=(
            ("official", "Official Update: Linked with the active print-service ticket while campus print vendor visits."),
        ),
    ),

    # --- CAMPUS SERVICES (10) ---
    SeedPost(
        slug="svc-trash-2025",
        title="Overflowing restroom trash bin at Main Library - Ground Floor",
        description=(
            "The paper towel bin near the restroom counter at Main Library - Ground Floor is overflowing onto "
            "the floor during peak hours. Reported during peak morning traffic between classes."
        ),
        category=PostCategory.CAMPUS_SERVICES,
        location="Main Library - Ground Floor",
        status=PostStatus.FIXED,
        priority=PostPriority.LOW,
        assigned_department=AssignedDepartment.CAMPUS_SERVICES.value,
        author_idx=4,
        days_ago=3,
        hour=14,
        votes=8,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/7/76/Overflowing_Trash_Can_2025-08-16_1.jpg/960px-Overflowing_Trash_Can_2025-08-16_1.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Emptied and added an extra midday custodial sweep on busy Tue/Thu days.",
        comments=(
            ("official", "Official Update: Cleaned and switched to a twice-daily pickup schedule."),
        ),
    ),
    SeedPost(
        slug="svc-trash-hel",
        title="Overflowing coffee cup bin at Campus Cafeteria - Main Counter",
        description=(
            "The trash station at Campus Cafeteria - Main Counter fills up with disposable cups and food cartons "
            "before the midday rush. Reported during peak morning traffic between classes."
        ),
        category=PostCategory.CAMPUS_SERVICES,
        location="Campus Cafeteria - Main Counter",
        status=PostStatus.OPEN,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.CAMPUS_SERVICES.value,
        author_idx=7,
        days_ago=2,
        hour=13,
        votes=11,
        is_anonymous=True,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/e/eb/Overflowing_garbage_bin_in_Helsinki%2C_Finland%2C_2019.jpg/960px-Overflowing_garbage_bin_in_Helsinki%2C_Finland%2C_2019.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        comments=(
            ("student", "Putting a second bin next to the condiment station would solve this immediately."),
        ),
    ),
    SeedPost(
        slug="svc-trash-hh",
        title="Overflowing campus trash bin near North Gate Shuttle Stop",
        description=(
            "The outdoor trash bin next to North Gate Shuttle Stop has not been emptied and attracts wasps "
            "along the walkway. Observed consistently over the past three academic days."
        ),
        category=PostCategory.CAMPUS_SERVICES,
        location="North Gate Shuttle Stop",
        status=PostStatus.FIXED,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.CAMPUS_SERVICES.value,
        author_idx=8,
        days_ago=5,
        hour=15,
        votes=10,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/b/bb/Overflowing_Hamburg_street_garbage_bin.jpg/960px-Overflowing_Hamburg_street_garbage_bin.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Cleared bin, hosed down pad, and added weekend pickup run.",
        comments=(
            ("official", "Official Update: Emptied and sanitized the surrounding slab."),
        ),
    ),
    SeedPost(
        slug="svc-paper-spill",
        title="Overflowing print and paper recycling bin at Student Print & Copy Center",
        description=(
            "The paper recycling station outside Student Print & Copy Center is jammed and spilling old flyers "
            "and print sheets across the lot. Observed consistently over the past three academic days."
        ),
        category=PostCategory.CAMPUS_SERVICES,
        location="Student Print & Copy Center",
        status=PostStatus.UNDER_REVIEW,
        priority=PostPriority.LOW,
        assigned_department=AssignedDepartment.CAMPUS_SERVICES.value,
        author_idx=10,
        days_ago=7,
        hour=9,
        votes=7,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/f/fb/AVV_paper_spill_ubt.JPG/960px-AVV_paper_spill_ubt.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Requested extra recycling truck pickup following club fair week.",
        comments=(
            ("student", "Half the flyers blew down into the storm drain near the curb."),
        ),
    ),
    SeedPost(
        slug="svc-pothole1",
        title="Deep asphalt pothole damage at Parking Lot B",
        description=(
            "A deep asphalt pothole near the overflow student parking permit scanner at Parking Lot B damages "
            "tires and rattles bikes during the 8 AM rush. Reported during peak morning traffic between classes."
        ),
        category=PostCategory.CAMPUS_SERVICES,
        location="Parking Lot B",
        status=PostStatus.IN_PROGRESS,
        priority=PostPriority.HIGH,
        assigned_department=AssignedDepartment.CAMPUS_SERVICES.value,
        author_idx=12,
        days_ago=4,
        hour=8,
        votes=25,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/b/b3/Pothole_in_an_asphalt_pavement.jpg/960px-Pothole_in_an_asphalt_pavement.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Cold-patch crew scheduled Friday morning; permanent repave queued for summer.",
        comments=(
            ("student", "Clipped this on my bike Monday night — definitely put a cone next to it."),
            ("official", "Official Update: Hazard cone placed today; cold-patch repair crew arrives Friday at 7 AM."),
        ),
    ),
    SeedPost(
        slug="svc-vending-out",
        title="Vending machine card reader out of order at Campus Cafeteria - Main Counter",
        description=(
            "The self-service beverage vending machine near Campus Cafeteria - Main Counter shows an out-of-order "
            "notice and deducts coins without dispensing. Observed consistently over the past three academic days."
        ),
        category=PostCategory.CAMPUS_SERVICES,
        location="Campus Cafeteria - Main Counter",
        status=PostStatus.OPEN,
        priority=PostPriority.LOW,
        assigned_department=AssignedDepartment.CAMPUS_SERVICES.value,
        author_idx=16,
        days_ago=6,
        hour=17,
        votes=13,
        is_anonymous=True,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/1/1b/Out_of_order_Coca-Cola_vending_machine%2C_Syracuse%2C_NY.jpg/960px-Out_of_order_Coca-Cola_vending_machine%2C_Syracuse%2C_NY.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        comments=(
            ("student", "Can someone unplug it until the vendor actually services it?"),
        ),
    ),
    SeedPost(
        slug="svc-fountain-out",
        title="Water refill station out of order at Library Overnight Study Wing",
        description=(
            "The drinking water bottle filler near Library Overnight Study Wing is taped out of order with "
            "no water flow for students studying late. Observed consistently over the past three academic days."
        ),
        category=PostCategory.CAMPUS_SERVICES,
        location="Library Overnight Study Wing",
        status=PostStatus.UNDER_REVIEW,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.CAMPUS_SERVICES.value,
        author_idx=18,
        days_ago=5,
        hour=12,
        votes=16,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/f/ff/Out_of_Order_Drink_fountain_at_Geelong_Station.jpg/960px-Out_of_Order_Drink_fountain_at_Geelong_Station.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Filter cartridge replacement backordered; vendor ETA is 4 business days.",
        comments=(
            ("student", "Is the ground-floor fountain working properly? Last week the flow was super slow."),
            ("official", "Official Update: Ground-floor fountain was serviced yesterday and is running normally."),
        ),
    ),
    SeedPost(
        slug="svc-bike-crowd",
        title="Overcrowded bike rack lacking space at South Campus Bike Rack",
        description=(
            "All bike slots at South Campus Bike Rack fill up by 9 AM, forcing late arrivals to lock frames "
            "to railings near the exit. Reported during peak morning traffic between classes."
        ),
        category=PostCategory.CAMPUS_SERVICES,
        location="South Campus Bike Rack",
        status=PostStatus.UNDER_REVIEW,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.CAMPUS_SERVICES.value,
        author_idx=20,
        days_ago=10,
        hour=9,
        votes=19,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/4/48/Crowded_bike_rack_SI_Ferry_JFK_jeh.jpg/960px-Crowded_bike_rack_SI_Ferry_JFK_jeh.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Surveying adjacent gravel strip to add 24 additional U-racks next semester.",
        comments=(
            ("student", "Removing the rusted bikes that haven't moved since September would free up a dozen spots right now."),
        ),
    ),
    SeedPost(
        slug="svc-bike-pile",
        title="Damaged shared bikes blocking walkway at South Campus Bike Rack",
        description=(
            "Over a dozen broken share-bikes with bent wheels are piled across the side walkway beside "
            "South Campus Bike Rack, blocking parking access. Affects accessibility and daily workflow for nearby rooms."
        ),
        category=PostCategory.CAMPUS_SERVICES,
        location="South Campus Bike Rack",
        status=PostStatus.FIXED,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.CAMPUS_SERVICES.value,
        author_idx=22,
        days_ago=6,
        hour=18,
        votes=12,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a1/20170814%E6%8D%9F%E5%9D%8F%E7%9A%84ofo%E5%8D%95%E8%BD%A6%E5%A0%86.jpg/960px-20170814%E6%8D%9F%E5%9D%8F%E7%9A%84ofo%E5%8D%95%E8%BD%A6%E5%A0%86.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Bike-share operator cleared the damaged fleet; corridor inspected unobstructed.",
        comments=(
            ("official", "Official Update: Operator removed 15 damaged bikes this morning."),
        ),
    ),
    SeedPost(
        slug="fac-bus-shelter-shat",
        title="Shattered shuttle shelter glass panel at North Gate Shuttle Stop",
        description=(
            "The center tempered glass panel at the campus shuttle shelter at North Gate Shuttle Stop is "
            "shattered with shards behind the bench. Reported during peak morning traffic between classes."
        ),
        category=PostCategory.CAMPUS_SERVICES,
        location="North Gate Shuttle Stop",
        status=PostStatus.OPEN,
        priority=PostPriority.URGENT,
        assigned_department=None,
        author_idx=27,
        days_ago=1,
        hour=20,
        votes=21,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/Shattered_glass_pane_at_Reisterstown_Metro_station_bus_shelter%2C_Baltimore_MD.jpg/960px-Shattered_glass_pane_at_Reisterstown_Metro_station_bus_shelter%2C_Baltimore_MD.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        comments=(
            ("student", "Lots of loose glass on the bench too — please sweep before morning shuttle rush!"),
        ),
    ),

    # --- ACADEMICS (8) ---
    SeedPost(
        slug="acad-exam-0",
        title="Exam room seating chart and aisle labels missing at Exam Hall C",
        description=(
            "Printed seating roster and row markers posted in Exam Hall C omit aisle labels ahead of "
            "upcoming midterm exams. Requires follow-up before upcoming midterm lab evaluations."
        ),
        category=PostCategory.ACADEMICS,
        location="Exam Hall C",
        status=PostStatus.FIXED,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.ACADEMIC_AFFAIRS.value,
        author_idx=1,
        days_ago=3,
        hour=11,
        votes=14,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/3/31/Aula_de_ex%C3%A1menes_Caminos.jpg/960px-Aula_de_ex%C3%A1menes_Caminos.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Printed aisle placards and row stickers applied across all desks in Exam Hall C.",
        comments=(
            ("official", "Official Update: Seat labels and overhead aisle markers are now in place for midterm week."),
        ),
    ),
    SeedPost(
        slug="acad-broken-desk-1",
        title="Exam seating and cramped wooden desks mismatch in Engineering Hall 102",
        description=(
            "Tight desk rows and wobbling wooden tables in Engineering Hall 102 leave little writing space "
            "for students registered in this lecture section. Confirmed by multiple students attending the same section."
        ),
        category=PostCategory.ACADEMICS,
        location="Engineering Hall 102",
        status=PostStatus.OPEN,
        priority=PostPriority.LOW,
        assigned_department=AssignedDepartment.ACADEMIC_AFFAIRS.value,
        author_idx=3,
        days_ago=11,
        hour=13,
        votes=9,
        is_anonymous=True,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e5/34_%D0%BA%D0%B0%D0%B1%D0%B8%D0%BD%D0%B5%D1%82.jpg/960px-34_%D0%BA%D0%B0%D0%B1%D0%B8%D0%BD%D0%B5%D1%82.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        comments=(
            ("student", "Putting folded cardboard under desk legs shouldn't be necessary for a 90-minute exam."),
        ),
    ),
    SeedPost(
        slug="acad-classroom",
        title="Overlapping lab seating capacity mismatch in Department of CS - Room 214",
        description=(
            "Required section enrollment in Department of CS - Room 214 exceeds the 18 available iMac stations "
            "with compulsory studio slots conflicting. Confirmed by multiple students attending the same section."
        ),
        category=PostCategory.ACADEMICS,
        location="Department of CS - Room 214",
        status=PostStatus.UNDER_REVIEW,
        priority=PostPriority.HIGH,
        assigned_department=AssignedDepartment.ACADEMIC_AFFAIRS.value,
        author_idx=5,
        days_ago=6,
        hour=10,
        votes=17,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e8/20161010_4889B_ESBAMA_Classroom.jpg/960px-20161010_4889B_ESBAMA_Classroom.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Registrar reviewing room swap to a 28-station studio starting next week.",
        comments=(
            ("student", "Moving to the larger studio would be huge — thanks for raising this with the department."),
        ),
    ),
    SeedPost(
        slug="acad-lect-hall",
        title="Acoustic echo makes rear rows hard to hear in Main Auditorium 101",
        description=(
            "Ceiling microphone array and rear speakers in Main Auditorium 101 clip during Q&A sessions, "
            "causing recorded lecture audio dropouts. Happens intermittently whenever room occupancy exceeds half capacity."
        ),
        category=PostCategory.ACADEMICS,
        location="Main Auditorium 101",
        status=PostStatus.IN_PROGRESS,
        priority=PostPriority.HIGH,
        assigned_department=AssignedDepartment.ACADEMIC_AFFAIRS.value,
        author_idx=14,
        days_ago=5,
        hour=9,
        votes=20,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/a/aa/11thconvopics7.jpg/960px-11thconvopics7.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="AV specialist recalibrating rear zone delay speakers and lapel mic gain.",
        comments=(
            ("student", "The recorded lecture audio suffers from the exact same clipping too."),
            ("official", "Official Update: AV team is tuning the room equalizer Friday between classes."),
        ),
    ),
    SeedPost(
        slug="acad-mic-1",
        title="Recorded lecture microphone audio missing in Graduate Seminar Room 402",
        description=(
            "Classroom lectern microphone in Graduate Seminar Room 402 crackles and drops microphone audio "
            "when tilted during guest seminars. Confirmed by multiple students attending the same section."
        ),
        category=PostCategory.ACADEMICS,
        location="Graduate Seminar Room 402",
        status=PostStatus.CLOSED,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.ACADEMIC_AFFAIRS.value,
        author_idx=19,
        days_ago=13,
        hour=14,
        votes=7,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/7/7d/Gooseneck_microphone_on_podium_with_stage_bokeh_lights_01.jpg/960px-Gooseneck_microphone_on_podium_with_stage_bokeh_lights_01.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        duplicate_of_slug="acad-lect-hall",
        official_note="Bundled with campus AV audio inspection work order.",
        comments=(
            ("official", "Official Update: Added Graduate Seminar Room 402 podium mic swap to Friday's AV service visit."),
        ),
    ),
    SeedPost(
        slug="acad-board-0",
        title="Worn chalkboard ghosting hard to read in Engineering Hall 102",
        description=(
            "Heavy chalk and marker ghosting across the center board in Engineering Hall 102 makes lecture "
            "proofs hard to read from rear rows during morning sections. Confirmed by multiple students attending the same section."
        ),
        category=PostCategory.ACADEMICS,
        location="Engineering Hall 102",
        status=PostStatus.OPEN,
        priority=PostPriority.LOW,
        assigned_department=AssignedDepartment.ACADEMIC_AFFAIRS.value,
        author_idx=21,
        days_ago=10,
        hour=11,
        votes=10,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/6/61/10.10.23.Sesi%C3%B3n_2_Mapeando_y_preservando_la_herencia_arquitect%C3%B3nica_de_Nuevo_Le%C3%B3n.jpg/960px-10.10.23.Sesi%C3%B3n_2_Mapeando_y_preservando_la_herencia_arquitect%C3%B3nica_de_Nuevo_Le%C3%B3n.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        comments=(
            ("student", "Brighter chalk helps slightly, but resurfacing would make a massive difference."),
        ),
    ),
    SeedPost(
        slug="acad-bulletin",
        title="Waitlist and advising deadlines outdated at Faculty of Science - Advising Desk",
        description=(
            "Advising approval timestamps and printed add/drop deadlines posted outside Faculty of Science - Advising Desk "
            "still show last spring's academic calendar. Observed consistently over the past three academic days."
        ),
        category=PostCategory.ACADEMICS,
        location="Faculty of Science - Advising Desk",
        status=PostStatus.FIXED,
        priority=PostPriority.LOW,
        assigned_department=AssignedDepartment.STUDENT_AFFAIRS.value,
        author_idx=23,
        days_ago=18,
        hour=12,
        votes=6,
        is_archived=True,
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/1/14/2009_at_Lelant_Saltings_station_-_notice_boards.jpg/960px-2009_at_Lelant_Saltings_station_-_notice_boards.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Replaced expired posters with current term schedule and QR link to live portal.",
        comments=(
            ("official", "Official Update: Board refreshed with updated academic calendar."),
        ),
    ),
    SeedPost(
        slug="lab-comp-lab2",
        title="Overlapping lab and core lecture schedule in Department of CS - Room 214",
        description=(
            "Required section timings on the course portal conflict with compulsory sophomore tutorial slots in "
            "Department of CS - Room 214, leaving students locked out. Confirmed by multiple students attending the same section."
        ),
        category=PostCategory.ACADEMICS,
        location="Department of CS - Room 214",
        status=PostStatus.CLOSED,
        priority=PostPriority.MEDIUM,
        assigned_department=AssignedDepartment.ACADEMIC_AFFAIRS.value,
        author_idx=26,
        days_ago=4,
        hour=14,
        votes=11,
        is_anonymous=True,
        duplicate_of_slug="acad-classroom",
        photo_url="https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e9/AI_Lab_1.jpg/960px-AI_Lab_1.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail",
        official_note="Linked with room-capacity & scheduling audit; affected section moved to Lab 3.",
        comments=(
            ("official", "Official Update: Portal calendar corrected — Friday 2 PM session moved to Lab 3 permanently."),
        ),
    ),
)

def _cache_key(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:20]


def _load_cached_photo(cache_dir: Path, url: str, slug: str) -> ProcessedImage | None:
    """Load an already-downloaded compressed photo from disk if present and valid."""
    key = _cache_key(url)
    for ext, mime_type in _CACHE_EXTENSIONS:
        candidate = cache_dir / f"{key}{ext}"
        if not candidate.is_file():
            continue
        try:
            data = candidate.read_bytes()
            with Image.open(io.BytesIO(data)) as img:
                width, height = img.size
            return ProcessedImage(
                filename=f"{slug}{ext}",
                mime_type=mime_type,
                size_bytes=len(data),
                width=width,
                height=height,
                data=data,
            )
        except Exception:
            candidate.unlink(missing_ok=True)
    return None


def _download_bytes(url: str) -> bytes:
    """Download image bytes with size cap and one retry for transient failures."""
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": DOWNLOAD_USER_AGENT})
            with urllib.request.urlopen(
                req,
                timeout=DOWNLOAD_TIMEOUT_SECONDS,
                context=_SSL_CONTEXT,
            ) as resp:
                data = resp.read(DOWNLOAD_MAX_BYTES + 1)
            if len(data) > DOWNLOAD_MAX_BYTES:
                raise ValueError(f"Photo exceeds {DOWNLOAD_MAX_BYTES // (1024 * 1024)} MB safety cap")
            return data
        except HTTPError as exc:
            last_exc = exc
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 1:
                raise
            time_mod.sleep(1.5)
        except (URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt == 1:
                raise
            time_mod.sleep(1.0)
    assert last_exc is not None
    raise last_exc


def _resolve_photo(
    post: SeedPost,
    url: str,
    cache_dir: Path,
) -> tuple[str, ProcessedImage | None, str]:
    """Return (slug, ProcessedImage|None, source) using local cache before network."""
    cached = _load_cached_photo(cache_dir, url, post.slug)
    if cached is not None:
        return post.slug, cached, "cache"

    try:
        raw_bytes = _download_bytes(url)
        processed = process_image_bytes(
            raw_bytes,
            filename=post.slug,
            max_upload_mb=DOWNLOAD_MAX_BYTES // (1024 * 1024),
        )
    except (HTTPException, HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        print(
            f"[warn] Skipping photo for '{post.title}': {exc}",
            file=sys.stderr,
        )
        return post.slug, None, "failed"

    ext = ".webp" if processed.mime_type == "image/webp" else ".jpg"
    target = cache_dir / f"{_cache_key(url)}{ext}"
    tmp_target = cache_dir / f"{_cache_key(url)}.tmp"
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp_target.write_bytes(processed.data)
    tmp_target.replace(target)

    named = ProcessedImage(
        filename=f"{post.slug}{ext}",
        mime_type=processed.mime_type,
        size_bytes=processed.size_bytes,
        width=processed.width,
        height=processed.height,
        data=processed.data,
    )
    return post.slug, named, "downloaded"


def _fetch_all_photos(
    posts: tuple[SeedPost, ...],
    cache_dir: Path,
) -> tuple[dict[str, ProcessedImage], dict[str, int]]:
    """Fetch all post photos concurrently with cache-first lookup and graceful skips."""
    stats = {"cache": 0, "downloaded": 0, "failed": 0}
    results: dict[str, ProcessedImage] = {}

    jobs = [(post, post.photo_url) for post in posts]
    with ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS) as pool:
        for slug, image, source in pool.map(
            lambda pair: _resolve_photo(pair[0], pair[1], cache_dir),
            jobs,
        ):
            stats[source] += 1
            if image is not None:
                results[slug] = image
    return results, stats


def _build_user_rows(
    *,
    student_hash: str,
    official_hash: str,
    base_midnight: datetime,
) -> list[tuple[str, str, str, str, str | None, datetime]]:
    users: list[tuple[str, str, str, str, str | None, datetime]] = []
    for idx, (full_name, email) in enumerate(STUDENT_ACCOUNTS, start=1):
        created_at = base_midnight - timedelta(days=35 + (idx % 25), hours=(idx % 10))
        users.append((full_name, email, student_hash, UserRole.STUDENT.value, None, created_at))
    for idx, (full_name, email, department) in enumerate(OFFICIAL_ACCOUNTS):
        created_at = base_midnight - timedelta(days=90 + idx)
        users.append((full_name, email, official_hash, UserRole.OFFICIAL.value, department, created_at))
    return users


def _copy_rows(cur: Any, sql: str, rows: list[tuple[Any, ...]]) -> None:
    with cur.copy(sql) as copy:
        for row in rows:
            copy.write_row(row)


def seed_database(
    engine: Engine,
    *,
    reset: bool = False,
    manifest_path: Path | str = DEFAULT_MANIFEST_PATH,
    cache_dir: Path | str = DEFAULT_CACHE_DIR,
    bcrypt_rounds: int | None = None,
) -> dict[str, Any]:
    """Seed PostgreSQL with 50 realistic campus posts, believable users, and cached photos."""
    resolved_manifest_path = Path(manifest_path)
    resolved_cache_dir = Path(cache_dir)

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

        # Fetch photos before truncating so slow network I/O never holds DB locks.
        photos, photo_stats = _fetch_all_photos(SEED_POSTS, resolved_cache_dir)

        sa_conn.execute(
            text("TRUNCATE TABLE comments, votes, attachments, posts, users RESTART IDENTITY CASCADE")
        )

        rng = random.Random(SEED)
        today_utc = datetime.now(timezone.utc).date()
        base_midnight = datetime.combine(today_utc, time.min)

        student_hash = hash_password(STUDENT_PASSWORD, rounds=bcrypt_rounds)
        official_hash = hash_password(OFFICIAL_PASSWORD, rounds=bcrypt_rounds)
        user_rows = _build_user_rows(
            student_hash=student_hash,
            official_hash=official_hash,
            base_midnight=base_midnight,
        )

        num_students = len(STUDENT_ACCOUNTS)
        student_ids = list(range(1, num_students + 1))
        dept_to_official_id = {
            dept: num_students + 1 + offset
            for offset, (_, _, dept) in enumerate(OFFICIAL_ACCOUNTS)
        }
        default_official_id = dept_to_official_id[AssignedDepartment.IT.value]

        slug_to_id = {post.slug: idx for idx, post in enumerate(SEED_POSTS, start=1)}
        post_rows: list[tuple[Any, ...]] = []
        dup_pairs: list[tuple[int, int]] = []
        vote_rows: list[tuple[int, int, datetime]] = []
        comment_rows: list[tuple[int, int, str, datetime]] = []
        created_by_id: dict[int, datetime] = {}

        for post_id, post in enumerate(SEED_POSTS, start=1):
            author_id = (post.author_idx % num_students) + 1
            if post.days_ago == 0:
                created_at = base_midnight
                updated_at = base_midnight
            else:
                created_at = base_midnight - timedelta(days=post.days_ago) + timedelta(
                    hours=post.hour,
                    minutes=rng.randint(0, 55),
                )
                if post.status == PostStatus.OPEN and not post.is_archived:
                    updated_at = created_at
                else:
                    updated_at = min(created_at + timedelta(hours=rng.randint(2, 48)), base_midnight)
            created_by_id[post_id] = created_at

            post_rows.append(
                (
                    author_id,
                    post.is_anonymous,
                    post.title[:160],
                    post.description,
                    post.category.value,
                    post.location[:100],
                    post.status.value,
                    post.priority.value,
                    post.assigned_department,
                    None,  # Linked after COPY to avoid forward FK ordering issues.
                    post.official_note,
                    post.is_archived,
                    0,
                    0,
                    created_at,
                    updated_at,
                )
            )

            if post.duplicate_of_slug is not None:
                dup_pairs.append((post_id, slug_to_id[post.duplicate_of_slug]))

            k = max(0, min(post.votes, num_students))
            for voter_id in rng.sample(student_ids, k):
                vote_rows.append((post_id, voter_id, created_at))

            official_id = dept_to_official_id.get(
                post.assigned_department or "",
                default_official_id,
            )
            commenter_pool = [sid for sid in student_ids if sid != author_id]
            for c_idx, (speaker, body) in enumerate(post.comments):
                c_author = official_id if speaker == "official" else rng.choice(commenter_pool)
                c_time = min(created_at + timedelta(minutes=30 * (c_idx + 1)), base_midnight)
                comment_rows.append((post_id, c_author, body, c_time))

        raw_conn = sa_conn.connection.driver_connection
        with raw_conn.cursor() as cur:
            _copy_rows(
                cur,
                "COPY users (full_name, email, password_hash, role, department, created_at) FROM STDIN",
                user_rows,
            )
            _copy_rows(
                cur,
                (
                    "COPY posts (author_id, is_anonymous, title, description, category, location, "
                    "status, priority, assigned_department, duplicate_of_id, official_note, "
                    "is_archived, vote_count, comment_count, created_at, updated_at) FROM STDIN"
                ),
                post_rows,
            )
            if dup_pairs:
                cur.execute(
                    """
                    UPDATE posts AS p
                    SET duplicate_of_id = v.parent_id
                    FROM unnest(%s::int[], %s::int[]) AS v(child_id, parent_id)
                    WHERE p.id = v.child_id
                    """,
                    ([pair[0] for pair in dup_pairs], [pair[1] for pair in dup_pairs]),
                )

            with cur.copy(
                "COPY attachments (post_id, filename, mime_type, size_bytes, width, height, data, created_at) "
                "FROM STDIN (FORMAT BINARY)"
            ) as att_copy:
                att_copy.set_types(
                    ["int4", "varchar", "varchar", "int4", "int4", "int4", "bytea", "timestamp"]
                )
                for post in SEED_POSTS:
                    image = photos.get(post.slug)
                    if image is None:
                        continue
                    post_id = slug_to_id[post.slug]
                    att_copy.write_row(
                        (
                            post_id,
                            image.filename,
                            image.mime_type,
                            image.size_bytes,
                            image.width,
                            image.height,
                            image.data,
                            created_by_id[post_id],
                        )
                    )

            _copy_rows(cur, "COPY votes (post_id, user_id, created_at) FROM STDIN", vote_rows)
            _copy_rows(cur, "COPY comments (post_id, author_id, body, created_at) FROM STDIN", comment_rows)

        # Recompute denormalized counters strictly from PostgreSQL truth.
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
                    "SELECT id FROM posts WHERE is_archived = FALSE "
                    "ORDER BY vote_count DESC, created_at DESC, id DESC LIMIT 20"
                )
            ).all()
        ]
        post_ids = [
            int(row[0])
            for row in sa_conn.execute(
                text("SELECT id FROM posts WHERE is_archived = FALSE ORDER BY id ASC")
            ).all()
        ]
        attachment_ids = [
            int(row[0])
            for row in sa_conn.execute(
                text(
                    "SELECT a.id FROM attachments AS a JOIN posts AS p ON p.id = a.post_id "
                    "WHERE p.is_archived = FALSE ORDER BY a.id ASC"
                )
            ).all()
        ]

    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as analyze_conn:
        analyze_conn.execute(text("VACUUM ANALYZE users, posts, attachments, votes, comments"))

    manifest: dict[str, Any] = {
        "seed": SEED,
        "mode": "realistic",
        "counts": {
            "users": len(user_rows),
            "students": len(STUDENT_ACCOUNTS),
            "officials": len(OFFICIAL_ACCOUNTS),
            "posts": len(SEED_POSTS),
            "attachments": len(photos),
            "votes": len(vote_rows),
            "comments": len(comment_rows),
        },
        "photo_stats": photo_stats,
        "student_password": STUDENT_PASSWORD,
        "official_password": OFFICIAL_PASSWORD,
        "student_emails": [email for _, email in STUDENT_ACCOUNTS],
        "official_emails": [email for _, email, _ in OFFICIAL_ACCOUNTS],
        "hot_post_ids": hot_post_ids,
        "post_ids": post_ids,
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
        description="Seed PostgreSQL with 50 realistic Flagged campus posts and cached internet photos.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Truncate all tables (RESTART IDENTITY CASCADE) before seeding.",
    )
    parser.add_argument(
        "--manifest-path",
        type=Path,
        default=DEFAULT_MANIFEST_PATH,
        help="Output path for generated load_tests/test_manifest.json.",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_CACHE_DIR,
        help="Local cache folder for downloaded seed photos (gitignored).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for seeding realistic campus data."""
    args = _parse_args(argv)
    settings = Settings.from_env()
    engine = create_db_engine(settings)

    start = time_mod.perf_counter()
    try:
        manifest = seed_database(
            engine,
            reset=args.reset,
            manifest_path=args.manifest_path,
            cache_dir=args.cache_dir,
            bcrypt_rounds=settings.bcrypt_rounds,
        )
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()

    elapsed = time_mod.perf_counter() - start
    counts = manifest["counts"]
    pstats = manifest["photo_stats"]
    print(
        f"Seeded Flagged ({manifest['mode']} mode) in {elapsed:.2f}s: "
        f"users={counts['users']}, posts={counts['posts']}, "
        f"attachments={counts['attachments']} (cached={pstats['cache']}, downloaded={pstats['downloaded']}, skipped={pstats['failed']}), "
        f"votes={counts['votes']}, comments={counts['comments']} -> {args.manifest_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
