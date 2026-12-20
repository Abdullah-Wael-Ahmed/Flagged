"""Campus data seeder loading docs/flagged_issues (1).csv with 200 shared cached photos."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
import hashlib
import io
import json
from pathlib import Path
import random
import re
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
from app.models import AssignedDepartment, PostCategory, PostStatus, UserRole  # noqa: E402
from app.services.image_service import ProcessedImage, process_image_bytes  # noqa: E402
from scripts.init_db import init_db  # noqa: E402

SEED = 322
STUDENT_PASSWORD = "DemoStudent!2026"
OFFICIAL_PASSWORD = "DemoOfficial!2026"
DEFAULT_CSV_PATH = PROJECT_ROOT / "docs" / "flagged_issues (1).csv"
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

_STUDENT_COMMENTS: dict[str, tuple[str, ...]] = {
    PostCategory.WIFI_IT.value: (
        "Happened to me during this morning's lecture too.",
        "Signal shows full bars on my laptop, then drops right before quiz submissions.",
        "Same problem on both phone and Linux laptop in this area.",
        "Restarting WiFi only helps for a couple of minutes.",
        "Upvoting so IT can check the switch port before midterms.",
        "Still offline as of this afternoon.",
    ),
    PostCategory.LABS.value: (
        "Ran into this exact issue before submitting our lab assignment.",
        "Moving two seats over worked for me, so it looks localized to this station.",
        "Our whole section noticed this during today's practical session.",
        "Please check this before next week's lab evaluation.",
        "Confirming the same error after a full reboot.",
        "Adding a +1 — several students had to share one working bench.",
    ),
    PostCategory.FACILITIES.value: (
        "Walked past this earlier and it is still unresolved.",
        "Definitely creates a safety and accessibility issue during busy hours.",
        "Maintenance should prioritize this before the next class rush.",
        "Confirming this has been going on for multiple days now.",
        "Noticed the same problem again this morning.",
        "Thanks for flagging this — hoping facilities takes a look soon.",
    ),
    PostCategory.CAMPUS_SERVICES.value: (
        "Noticed this during peak lunch hour too.",
        "Gets noticeably worse right between morning and afternoon classes.",
        "Upvoting — students rely on this service every day.",
        "Same issue when I stopped by yesterday evening.",
        "Hope campus services can put up a temporary sign in the meantime.",
        "Confirmed still happening today.",
    ),
    PostCategory.ACADEMICS.value: (
        "Several students in my section ran into the same issue.",
        "Upvoting so this gets sorted out before exams start.",
        "Thanks for reporting — this threw off half the room today.",
        "Checked again this morning and the mismatch is still there.",
        "Affects everyone enrolled in the afternoon tutorial slot too.",
        "Hoping the department can post a quick update soon.",
    ),
}

_OFFICIAL_COMMENTS: tuple[str, ...] = (
    "Official Update: Ticket logged and assigned to the on-call team for inspection.",
    "Official Update: Technician scheduled to inspect this location during the next maintenance window.",
    "Official Update: Temporary mitigation is in place while replacement parts are pending.",
    "Official Update: Work order updated; please reply here if the issue recurs.",
)


@dataclass(frozen=True)
class SeedPhoto:
    """Single cached Wikimedia Commons photo stored once in the attachments table."""

    slug: str
    category: str
    photo_url: str


def _build_ssl_context() -> ssl.SSLContext:
    """Use certifi CA bundle when installed (avoids stale Windows trust stores)."""
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


_SSL_CONTEXT = _build_ssl_context()

# 200 photos (50 original + 150 template-matched Wikimedia Commons photos).
SEED_PHOTOS: tuple[SeedPhoto, ...] = (
    SeedPhoto('fac-ceiling-water', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/b/b9/Ceiling_water_damage.jpg/960px-Ceiling_water_damage.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-ceiling-peel', 'facilities', 'https://upload.wikimedia.org/wikipedia/commons/1/1a/Ceiling_sheetrock_damaged_by_water_so_paint_was_peeling.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=original'),
    SeedPhoto('fac-basement-leak', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a8/2008-03-14_Basement_hot_water_leak_in_the_Murphy_Ballroom_1.jpg/960px-2008-03-14_Basement_hot_water_leak_in_the_Murphy_Ballroom_1.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-rusted-pipe', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/f/f5/Leak_in_rusted_pipe_side_view.jpg/960px-Leak_in_rusted_pipe_side_view.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-broken-sink', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/2/21/Broken_sink.JPG/960px-Broken_sink.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-toilet-out', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/2/27/Sainsbury%27s_out_of_order_toilet%2C_Low_Hall%2C_Chingford_2020_August_30.jpg/960px-Sainsbury%27s_out_of_order_toilet%2C_Low_Hall%2C_Chingford_2020_August_30.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-broken-door', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/1/1d/Broken_door_handle_%283960754933%29.jpg/960px-Broken_door_handle_%283960754933%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-broken-bench', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/1/11/Broken_bench_Briant_Pond_Park_Summit_NJ_2009.jpg/960px-Broken_bench_Briant_Pond_Park_Summit_NJ_2009.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-cracked-sidewalk2', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/b/ba/Cracked_sidewalk_in_Manhattan.jpg/960px-Cracked_sidewalk_in_Manhattan.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-elevator-out', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/f/fb/Rouses_Market%2C_Baronne_Street_New_Orleans%2C_May_2026_-_Parking_garage_elevator_out_of_order.jpg/960px-Rouses_Market%2C_Baronne_Street_New_Orleans%2C_May_2026_-_Parking_garage_elevator_out_of_order.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-cracked-window', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/9/9f/Cracked_pane_of_glass_above_the_altar_-_geograph.org.uk_-_7461197.jpg/960px-Cracked_pane_of_glass_above_the_altar_-_geograph.org.uk_-_7461197.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-fluorescent-u', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/5/58/Recessed_U_fluorescent_bulb_ceiling_lighting_without_guard.JPG/960px-Recessed_U_fluorescent_bulb_ceiling_lighting_without_guard.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-bsod', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/af/Blue_screen_of_death_on_CRT.jpg/960px-Blue_screen_of_death_on_CRT.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-broken-mac', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/8/8b/Damaged_MacBook_Pro_screen_%281%29.jpg/960px-Damaged_MacBook_Pro_screen_%281%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-broken-key-c', 'labs', 'https://upload.wikimedia.org/wikipedia/commons/d/d9/Dell_XPS_replacement_keyboard_with_broken_%22C%22_key.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=original'),
    SeedPhoto('lab-broken-key-i', 'labs', 'https://upload.wikimedia.org/wikipedia/commons/a/a3/Broken_key_I_on_QWERTY_keyboard.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=original'),
    SeedPhoto('lab-dirty-kb1', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/9/91/Dirty_keyboard.jpg/960px-Dirty_keyboard.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-dusty-fan', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/2/2c/Dusty_fan_and_heatsink.jpg/960px-Dusty_fan_and_heatsink.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-frayed-cord', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/3f/75_The_esc_Key_Does_not_Help_Me_Escape_the_Fraying_of_Apple_Power_Cords.jpg/960px-75_The_esc_Key_Does_not_Help_Me_Escape_the_Fraying_of_Apple_Power_Cords.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-swollen-bat-s', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e2/20250807_200849_Swollen_Samsung_battery%2C_side.jpg/960px-20250807_200849_Swollen_Samsung_battery%2C_side.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-power-strip', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/9/9f/2009-365-319_One_Power_Strip_to_Rule_Them_All_%284106215673%29.jpg/960px-2009-365-319_One_Power_Strip_to_Rule_Them_All_%284106215673%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-3d-fail1', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/0/01/Dragon_print_2.jpg/960px-Dragon_print_2.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-spaghetti-rack', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/ea/Server_Rack_with_Spaghetti-Like_Mass_of_Network_Cables.jpg/960px-Server_Rack_with_Spaghetti-Like_Mass_of_Network_Cables.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-tangled-mrbill', 'wifi_it', 'https://upload.wikimedia.org/wikipedia/commons/f/f7/Tangled_cables_mrbill.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=original'),
    SeedPhoto('it-kabelsalat', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/4/4b/Kabelsalat.jpg/960px-Kabelsalat.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-wifi-ap-out', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/1/19/Outdoors_Wireless_Access_Point.jpg/960px-Outdoors_Wireless_Access_Point.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-wifi-ap-in', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/8/81/Access-point-wireless.jpg/960px-Access-point-wireless.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-wifi-router', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/38/20150208ipTIME_A2004NS_Wireless_router.jpg/960px-20150208ipTIME_A2004NS_Wireless_router.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-ethernet-wall', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/6/6b/Ethernet_Jack_on_Wall_-_CAT6.jpg/960px-Ethernet_Jack_on_Wall_-_CAT6.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-video-proj-1', 'wifi_it', 'https://upload.wikimedia.org/wikipedia/commons/e/ee/Beamer_Infocus.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=original'),
    SeedPhoto('it-printer-1', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/7/70/CX82x_240.26_2.jpg/960px-CX82x_240.26_2.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-copier-1', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/38/Hunters_Point_Library_td_%282019-09-24%29_022_-_Cyber_Center.jpg/960px-Hunters_Point_Library_td_%282019-09-24%29_022_-_Cyber_Center.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-trash-2025', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/7/76/Overflowing_Trash_Can_2025-08-16_1.jpg/960px-Overflowing_Trash_Can_2025-08-16_1.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-trash-hel', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/eb/Overflowing_garbage_bin_in_Helsinki%2C_Finland%2C_2019.jpg/960px-Overflowing_garbage_bin_in_Helsinki%2C_Finland%2C_2019.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-trash-hh', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/b/bb/Overflowing_Hamburg_street_garbage_bin.jpg/960px-Overflowing_Hamburg_street_garbage_bin.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-paper-spill', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/f/fb/AVV_paper_spill_ubt.JPG/960px-AVV_paper_spill_ubt.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-pothole1', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/b/b3/Pothole_in_an_asphalt_pavement.jpg/960px-Pothole_in_an_asphalt_pavement.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-vending-out', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/1/1b/Out_of_order_Coca-Cola_vending_machine%2C_Syracuse%2C_NY.jpg/960px-Out_of_order_Coca-Cola_vending_machine%2C_Syracuse%2C_NY.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-fountain-out', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/f/ff/Out_of_Order_Drink_fountain_at_Geelong_Station.jpg/960px-Out_of_Order_Drink_fountain_at_Geelong_Station.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-bike-crowd', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/4/48/Crowded_bike_rack_SI_Ferry_JFK_jeh.jpg/960px-Crowded_bike_rack_SI_Ferry_JFK_jeh.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-bike-pile', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a1/20170814%E6%8D%9F%E5%9D%8F%E7%9A%84ofo%E5%8D%95%E8%BD%A6%E5%A0%86.jpg/960px-20170814%E6%8D%9F%E5%9D%8F%E7%9A%84ofo%E5%8D%95%E8%BD%A6%E5%A0%86.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-bus-shelter-shat', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/Shattered_glass_pane_at_Reisterstown_Metro_station_bus_shelter%2C_Baltimore_MD.jpg/960px-Shattered_glass_pane_at_Reisterstown_Metro_station_bus_shelter%2C_Baltimore_MD.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-exam-0', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/31/Aula_de_ex%C3%A1menes_Caminos.jpg/960px-Aula_de_ex%C3%A1menes_Caminos.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-broken-desk-1', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e5/34_%D0%BA%D0%B0%D0%B1%D0%B8%D0%BD%D0%B5%D1%82.jpg/960px-34_%D0%BA%D0%B0%D0%B1%D0%B8%D0%BD%D0%B5%D1%82.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-classroom', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e8/20161010_4889B_ESBAMA_Classroom.jpg/960px-20161010_4889B_ESBAMA_Classroom.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-lect-hall', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/aa/11thconvopics7.jpg/960px-11thconvopics7.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-mic-1', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/7/7d/Gooseneck_microphone_on_podium_with_stage_bokeh_lights_01.jpg/960px-Gooseneck_microphone_on_podium_with_stage_bokeh_lights_01.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-board-0', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/6/61/10.10.23.Sesi%C3%B3n_2_Mapeando_y_preservando_la_herencia_arquitect%C3%B3nica_de_Nuevo_Le%C3%B3n.jpg/960px-10.10.23.Sesi%C3%B3n_2_Mapeando_y_preservando_la_herencia_arquitect%C3%B3nica_de_Nuevo_Le%C3%B3n.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-bulletin', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/1/14/2009_at_Lelant_Saltings_station_-_notice_boards.jpg/960px-2009_at_Lelant_Saltings_station_-_notice_boards.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-comp-lab2', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e9/AI_Lab_1.jpg/960px-AI_Lab_1.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-echo-01', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/8/80/Rear_panel_of_mixing_console_and_amplifiers_at_concert_of_band_%27Dead_Can_Dance%27_in_Barcelona%2C_May_2022.jpg/960px-Rear_panel_of_mixing_console_and_amplifiers_at_concert_of_band_%27Dead_Can_Dance%27_in_Barcelona%2C_May_2022.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-echo-02', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e5/NTNU_Trondheim%2C_lecture_hall_R1_during_COVID-19_pandemic.jpg/960px-NTNU_Trondheim%2C_lecture_hall_R1_during_COVID-19_pandemic.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-echo-03', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/b/b6/SAC_Auditorium%40CNU_%2820140921181829%29.JPG/960px-SAC_Auditorium%40CNU_%2820140921181829%29.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-echo-04', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/d/d8/Concert_Hall%2C_Severance_Hall%2C_University_Circle%2C_Cleveland%2C_OH.jpg/960px-Concert_Hall%2C_Severance_Hall%2C_University_Circle%2C_Cleveland%2C_OH.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-echo-05', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/d/d2/Chamber_Hall%2C_Severance_Hall%2C_University_Circle%2C_Cleveland%2C_OH.jpg/960px-Chamber_Hall%2C_Severance_Hall%2C_University_Circle%2C_Cleveland%2C_OH.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-404-01', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/d/dc/HTTP_404_STATUS.jpg/960px-HTTP_404_STATUS.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-404-02', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/2/2b/404_store.jpg/960px-404_store.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-404-03', 'academics', 'https://upload.wikimedia.org/wikipedia/commons/a/a3/404_Not_Found.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('acad-404-04', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/8/81/404_error_stock_image.jpg/960px-404_error_stock_image.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-404-05', 'academics', 'https://upload.wikimedia.org/wikipedia/commons/9/9b/404-error-css.png?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('acad-404-06', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a8/White_House.gov_404_error_1-20-09.JPG/960px-White_House.gov_404_error_1-20-09.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-exam-01', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/5/57/Nangarhar_University_exam_hall.jpg/960px-Nangarhar_University_exam_hall.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-exam-02', 'academics', 'https://upload.wikimedia.org/wikipedia/commons/5/5b/EXAM_HALL.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('acad-exam-03', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e5/State_Exam_Hall_%EB%B9%84%EC%B2%9C%EB%8B%B9_%282%29.jpg/960px-State_Exam_Hall_%EB%B9%84%EC%B2%9C%EB%8B%B9_%282%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-exam-04', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/5/5d/Jianshui_-_Examination_Hall_-_P1370211.JPG/960px-Jianshui_-_Examination_Hall_-_P1370211.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-sched-01', 'academics', 'https://upload.wikimedia.org/wikipedia/commons/1/1b/Philomath_University_Classroom.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('acad-sched-02', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/1/17/Class_schedule.jpg/960px-Class_schedule.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-sched-03', 'academics', 'https://upload.wikimedia.org/wikipedia/commons/3/3e/Anming_Hu_class_schedule.png?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('acad-sched-04', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/5/5e/Carver_Center_Opening_-_Class_Schedule_2_%286298898745%29.jpg/960px-Carver_Center_Opening_-_Class_Schedule_2_%286298898745%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-audio-01', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/5/59/%243%2C000_board_%284039603822%29.jpg/960px-%243%2C000_board_%284039603822%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-audio-02', 'academics', 'https://upload.wikimedia.org/wikipedia/commons/4/45/2.4G_FS-FHSS_Wireless_Conference_Microphone.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('acad-audio-03', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/d/dc/TEAC_Model_2_Audio_Mixer_%281975%29_rear_panel_right.jpg/960px-TEAC_Model_2_Audio_Mixer_%281975%29_rear_panel_right.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-audio-04', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/8/89/Boya_Dual_Omni-Directional_Lavalier_Mic_01.png/960px-Boya_Dual_Omni-Directional_Lavalier_Mic_01.png?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-audio-05', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/c/cf/Lavalier_microphone_on_shirt.jpg/960px-Lavalier_microphone_on_shirt.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-waitlist-01', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/3a/Chunghwa_Telecom_bulletin_board_on_Xinyi_Road_20101201.jpg/960px-Chunghwa_Telecom_bulletin_board_on_Xinyi_Road_20101201.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-waitlist-02', 'academics', 'https://upload.wikimedia.org/wikipedia/commons/8/88/Bulletin_board-use.png?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('acad-waitlist-03', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/8/87/ROC-NCL-AAC_right_bulletin_board_20100607.jpg/960px-ROC-NCL-AAC_right_bulletin_board_20100607.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-waitlist-04', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/f/f9/-_01_designer_bacheca.jpg/960px--_01_designer_bacheca.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('acad-waitlist-05', 'academics', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/8/8f/St.Mary%27s_Church_Notice_Board_%5E_Swilland_Village_Notice_Board_-_geograph.org.uk_-_4948545.jpg/960px-St.Mary%27s_Church_Notice_Board_%5E_Swilland_Village_Notice_Board_-_geograph.org.uk_-_4948545.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-cafe-01', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/2/2b/Value_lunch_A_and_Salad_at_Hino_University_cafeteria%2C_-28_%2830155026383%29.jpg/960px-Value_lunch_A_and_Salad_at_Hino_University_cafeteria%2C_-28_%2830155026383%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-cafe-02', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a9/Okosama_lunch_of_Japanese_National_Diet_Library.jpg/960px-Okosama_lunch_of_Japanese_National_Diet_Library.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-cafe-03', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/d/db/Yangzhou_-_Yangnong_Chemical%2C_canteen_lunch%2C_pic01.jpg/960px-Yangzhou_-_Yangnong_Chemical%2C_canteen_lunch%2C_pic01.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-cafe-04', 'campus_services', 'https://upload.wikimedia.org/wikipedia/commons/a/a7/Kobe_Cityhall_Lunch-B_0713.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('svc-cafe-05', 'campus_services', 'https://upload.wikimedia.org/wikipedia/commons/4/46/%E5%AD%A6%E9%A3%9F_%283682992153%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('svc-cafe-06', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/5/56/NEEC_Hachioji_Gakusyoku.jpg/960px-NEEC_Hachioji_Gakusyoku.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-shuttle-01', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a3/Passenger_information_display_at_%C3%9Ajpest-V%C3%A1roskapu_bus_station.JPG/960px-Passenger_information_display_at_%C3%9Ajpest-V%C3%A1roskapu_bus_station.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-shuttle-02', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/1/1b/Bus_display%2C_InnoTrans_2024%2C_Berlin_%28P1200471%29.jpg/960px-Bus_display%2C_InnoTrans_2024%2C_Berlin_%28P1200471%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-shuttle-03', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/b/bc/KMB_Green_Journey_Bus_Display.jpg/960px-KMB_Green_Journey_Bus_Display.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-shuttle-04', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/c/cf/Bus_display%2C_InnoTrans_2024%2C_Berlin_%28P1200468%29.jpg/960px-Bus_display%2C_InnoTrans_2024%2C_Berlin_%28P1200468%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-shuttle-05', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/eb/Platform_and_Arrival_Display_at_16th_St_Mission_Station%2C_October_2021.jpg/960px-Platform_and_Arrival_Display_at_16th_St_Mission_Station%2C_October_2021.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-shuttle-06', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/0/07/Train_arrival_display_at_Racine_station_%28May_2023%29.jpg/960px-Train_arrival_display_at_Racine_station_%28May_2023%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-outlet-01', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a6/CMS_Electracom_pop_up.png/960px-CMS_Electracom_pop_up.png?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-outlet-02', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/d/d5/CMS_Electracom_wireless_charge_on_rail.png/960px-CMS_Electracom_wireless_charge_on_rail.png?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-outlet-03', 'campus_services', 'https://upload.wikimedia.org/wikipedia/commons/3/30/CMS_Electracom_in_desk_module.png?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('svc-outlet-04', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/0/0d/Dornbirn-multiple_%284%29_power_strip_CEE_7_3_socket_and_plug-01ASD.jpg/960px-Dornbirn-multiple_%284%29_power_strip_CEE_7_3_socket_and_plug-01ASD.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-outlet-05', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/c/c6/Replacing_power_outlet_with_USB_outlet.jpg/960px-Replacing_power_outlet_with_USB_outlet.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-outlet-06', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/9/98/Power_outlet_sticker_at_SFO._%2835751330844%29.jpg/960px-Power_outlet_sticker_at_SFO._%2835751330844%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-gate-01', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/c/ce/Parking_boom_barrier_gate_wet_pavement.jpg/960px-Parking_boom_barrier_gate_wet_pavement.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-gate-02', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/7/7b/Parking_boom_barrier_gate_arm_pivot_mechanism.jpg/960px-Parking_boom_barrier_gate_arm_pivot_mechanism.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-gate-03', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/34/Parking_boom_barrier_gate_arm_closed_commercial_entrance.jpg/960px-Parking_boom_barrier_gate_arm_closed_commercial_entrance.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-gate-04', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a6/Parking_boom_barrier_gate_at_night_reflective_arm.jpg/960px-Parking_boom_barrier_gate_at_night_reflective_arm.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-gate-05', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/d/dc/Parking_boom_barrier_gate_side_view_lane.jpg/960px-Parking_boom_barrier_gate_side_view_lane.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-gate-06', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/d/dd/Parking_boom_barrier_gate_arm_raised_open_lane.jpg/960px-Parking_boom_barrier_gate_arm_raised_open_lane.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-kiosk-01', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/f/f6/Furniture-laser-cash-photocopier-286221-pxhere.jpg/960px-Furniture-laser-cash-photocopier-286221-pxhere.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-kiosk-02', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/9/9b/An_Abandoned_Photocopying_Machine.jpg/960px-An_Abandoned_Photocopying_Machine.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-kiosk-03', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/6/66/A_PHOTOCOPY_SHOP.jpg/960px-A_PHOTOCOPY_SHOP.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-kiosk-04', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/4/4e/Xerox_AltaLink_C8045_photocopier.jpg/960px-Xerox_AltaLink_C8045_photocopier.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-kiosk-05', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/0/00/Canon_ImageRUNNER_Advance_C7570i_photocopier.jpg/960px-Canon_ImageRUNNER_Advance_C7570i_photocopier.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-water-01', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/34/Popular_Commercial_Water_Coolers_by_Oasis_and_Elkay_.jpg/960px-Popular_Commercial_Water_Coolers_by_Oasis_and_Elkay_.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-water-02', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/f/f9/Benbrook_Public_Library_Booths_and_Water_Fountains.jpg/960px-Benbrook_Public_Library_Booths_and_Water_Fountains.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-water-03', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/b/b9/Elkay_Water_Bottle_Filler_%2854640546807%29.jpg/960px-Elkay_Water_Bottle_Filler_%2854640546807%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-water-04', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/9/91/Elkay_Water_Cooler_and_Bottle_Filler.jpg/960px-Elkay_Water_Cooler_and_Bottle_Filler.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('svc-water-05', 'campus_services', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/9/90/Water_fountain_and_bottle_filler_in_park.jpg/960px-Water_fountain_and_bottle_filler_in_park.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-chair-01', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e5/Sihoo_M57_mesh_office_chair_18.jpg/960px-Sihoo_M57_mesh_office_chair_18.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-chair-02', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/7/75/Folding_chairs_in_a_display.jpg/960px-Folding_chairs_in_a_display.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-chair-03', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/d/da/1604KELAS.jpg/960px-1604KELAS.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-chair-04', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/c/c9/Classroom_chair.jpg/960px-Classroom_chair.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-chair-05', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/0/0f/Freeman_School_-_chair_in_the_corner.jpg/960px-Freeman_School_-_chair_in_the_corner.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-badge-01', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/3b/Electronic_access_control_%28BSL3_Lab%29_using_personal_identification_number_%28PIN%29.jpg/960px-Electronic_access_control_%28BSL3_Lab%29_using_personal_identification_number_%28PIN%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-badge-02', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/8/8b/14-08-06-barcelona-RalfR-245.jpg/960px-14-08-06-barcelona-RalfR-245.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-badge-03', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/0/07/Access_control_solutions_from_Axis_Communications.jpg/960px-Access_control_solutions_from_Axis_Communications.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-badge-04', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/4/4d/Acuartelamiento_%C2%ABTentegorra%C2%BB_%2820221030_114511%29.jpg/960px-Acuartelamiento_%C2%ABTentegorra%C2%BB_%2820221030_114511%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-badge-05', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/4/40/Adgangskontroll_Skoltegrunnskaien.jpg/960px-Adgangskontroll_Skoltegrunnskaien.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-elev-01', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/5/5c/Control_panel_Bata_elevator_office_nr_21_Zl%C3%ADn.JPG/960px-Control_panel_Bata_elevator_office_nr_21_Zl%C3%ADn.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-elev-02', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/8/81/Analysing_elevator_control_buttons_%287771545062%29.jpg/960px-Analysing_elevator_control_buttons_%287771545062%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-elev-03', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/5/5d/Mit-old-elevator-panel.jpg/960px-Mit-old-elevator-panel.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-elev-04', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/8/82/Old_Elevator_Button_%2840125399803%29.jpg/960px-Old_Elevator_Button_%2840125399803%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-elev-05', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/5/5b/Beijing_Chaoyang_railway_station_elevator_button.jpg/960px-Beijing_Chaoyang_railway_station_elevator_button.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-light-01', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e8/3000K_LED_T-Bar_Ceiling_Light.JPG/960px-3000K_LED_T-Bar_Ceiling_Light.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-light-02', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/af/Compact_fluorescent_light_bulbs_105W_36W_11W.jpg/960px-Compact_fluorescent_light_bulbs_105W_36W_11W.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-light-03', 'facilities', 'https://upload.wikimedia.org/wikipedia/commons/8/87/Fluorescent-light-fixture-ballast-an-error-occurred-circular-fluorescent-light-fixture-ballast.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('fac-light-04', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a3/Circular_fluorescent_light.jpg/960px-Circular_fluorescent_light.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-light-05', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e2/Zeppelintrib%C3%BCne_-_ceiling_light.jpg/960px-Zeppelintrib%C3%BCne_-_ceiling_light.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-hvac-01', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/5/5d/T-86_Round_Thermostat%2C_1953.jpg/960px-T-86_Round_Thermostat%2C_1953.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-hvac-02', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e4/Honeywell_thermostat_in_locked_case.JPG/960px-Honeywell_thermostat_in_locked_case.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-hvac-03', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/9/90/Digital_thermostat_wall.JPG/960px-Digital_thermostat_wall.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-hvac-04', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/3b/Air_conditioner%2C_Sofia_%28P1070790%29.jpg/960px-Air_conditioner%2C_Sofia_%28P1070790%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-hvac-05', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/d/d8/Air_conditioning_vent_20160905.jpg/960px-Air_conditioning_vent_20160905.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-hvac-06', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/1/1e/Honeywell_thermostat_open.jpg/960px-Honeywell_thermostat_open.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-leak-01', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/f/f4/SELA_water_cooler_in_office.jpg/960px-SELA_water_cooler_in_office.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-leak-02', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/2/2f/Bottom_Load_Water_Dispenser.png/960px-Bottom_Load_Water_Dispenser.png?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-leak-03', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/d/d6/Caution_Wet_Floor_sign_in_McDonald%27s_restroom%2C_Fair_Oaks%2C_Virginia.jpg/960px-Caution_Wet_Floor_sign_in_McDonald%27s_restroom%2C_Fair_Oaks%2C_Virginia.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('fac-leak-04', 'facilities', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/f/ff/Wet_floor_sign%2C_Hong_Kong_Baptist_University.JPG/960px-Wet_floor_sign%2C_Hong_Kong_Baptist_University.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-server-01', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/b/b2/Google%27s_First_Server_Rack.jpg/960px-Google%27s_First_Server_Rack.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-server-02', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/2/20/Google_Corkboard_Server_Rack.jpg/960px-Google_Corkboard_Server_Rack.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-server-03', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/2/23/IBM_server_rack_internals_-_IMG_0574.jpg/960px-IBM_server_rack_internals_-_IMG_0574.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-server-04', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/ea/Arduino_error_message.jpg/960px-Arduino_error_message.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-server-05', 'labs', 'https://upload.wikimedia.org/wikipedia/commons/c/c8/Template.py_Error_Message_2.png?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('lab-server-06', 'labs', 'https://upload.wikimedia.org/wikipedia/commons/c/c5/Template.py_Error_Message.png?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('lab-proj-01', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/b/b1/Sharp_ceiling_projector_20070301a.jpg/960px-Sharp_ceiling_projector_20070301a.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-proj-02', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/8/8f/2024-02-14_AOK_Niedersachsen_im_Aufhof_Hannover_Beamer_ausrichten.jpg/960px-2024-02-14_AOK_Niedersachsen_im_Aufhof_Hannover_Beamer_ausrichten.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-proj-03', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/f/fc/3M_pocket_projector_at_B%26H_Photo_jeh.jpg/960px-3M_pocket_projector_at_B%26H_Photo_jeh.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-proj-04', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/0/01/Video_projector_lamp.jpg/960px-Video_projector_lamp.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-proj-05', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/6/65/Video_projector_SHARP_notevision_5_XG-NV5XE_tri_LCD_optical_sub-assembly.jpg/960px-Video_projector_SHARP_notevision_5_XG-NV5XE_tri_LCD_optical_sub-assembly.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-proj-06', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/0/03/London_underground_video_projector.jpg/960px-London_underground_video_projector.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-boot-01', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e2/Linux_kernel_panic_on_an_information_screen.jpg/960px-Linux_kernel_panic_on_an_information_screen.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-boot-02', 'labs', 'https://upload.wikimedia.org/wikipedia/commons/0/0e/Forced-linux-kernel-panic-under-qemu.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('lab-boot-03', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a9/Kernel_panic_at_Rautatalo.jpg/960px-Kernel_panic_at_Rautatalo.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-boot-04', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/6/6f/Out_of_Memory_in_Linux.jpg/960px-Out_of_Memory_in_Linux.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-strip-01', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/c/c6/Mains.plug%2Bsockets.JPG/960px-Mains.plug%2Bsockets.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-strip-02', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/f/fd/Power_strip_inside_with_plug.jpg/960px-Power_strip_inside_with_plug.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-strip-03', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/4/45/%2820241007%29_APC_power_strip.jpg/960px-%2820241007%29_APC_power_strip.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-strip-04', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/8/84/Power_strip_of_National.jpg/960px-Power_strip_of_National.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-kb-01', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/d/d5/Broken_Keys_%28Unsplash%29.jpg/960px-Broken_Keys_%28Unsplash%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-kb-02', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/1/18/IBM_Model_M_SSK_%2819313574711%29.jpg/960px-IBM_Model_M_SSK_%2819313574711%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-kb-03', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/1/16/Das_keyboard_ohne_Keycaps%2C_Katzenhaare.jpg/960px-Das_keyboard_ohne_Keycaps%2C_Katzenhaare.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-kb-04', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/31/Much_keycaps_%2827351178321%29.jpg/960px-Much_keycaps_%2827351178321%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-scope-01', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/c/c5/Screen_of_Hameg_Oscilloscope_HMO3004_Series.jpg/960px-Screen_of_Hameg_Oscilloscope_HMO3004_Series.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-scope-02', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/7/7a/Hameg_Oscilloscope_HMO3004_Series.jpg/960px-Hameg_Oscilloscope_HMO3004_Series.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-scope-03', 'labs', 'https://upload.wikimedia.org/wikipedia/commons/b/bd/SDR_on_the_test_bench_%283705350732%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('lab-scope-04', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/7/7a/Electronics_workbench.jpg/960px-Electronics_workbench.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('lab-scope-05', 'labs', 'https://upload.wikimedia.org/wikipedia/commons/7/7f/HAMlab_-_160-6_10W_%2845979103834%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('lab-scope-06', 'labs', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/0/0e/Tektronix_Oscilloscope_475A.jpg/960px-Tektronix_Oscilloscope_475A.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-wifi-01', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/f/f9/Cisco_Aironet_1131AG_-_Close.jpg/960px-Cisco_Aironet_1131AG_-_Close.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-wifi-02', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a2/Cisco_Aironet_1131AG_-_Open.jpg/960px-Cisco_Aironet_1131AG_-_Open.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-wifi-03', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/1/1e/La_Fonera_FON2412B_%28Wireless_Router%29.jpg/960px-La_Fonera_FON2412B_%28Wireless_Router%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-wifi-04', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/9/9b/Wireless_Router_%2850841204223%29.jpg/960px-Wireless_Router_%2850841204223%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-sso-01', 'wifi_it', 'https://upload.wikimedia.org/wikipedia/commons/4/4f/Http_error_500.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail_unscaled'),
    SeedPhoto('it-sso-02', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/1/1c/504_gateway_timeout_whois-referral_toolforge.png/960px-504_gateway_timeout_whois-referral_toolforge.png?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-sso-03', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/2/26/HTTP_500_Wikimedia_Labs.png/960px-HTTP_500_Wikimedia_Labs.png?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-sso-04', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e1/White_Wikimedia_error_503.png/960px-White_Wikimedia_error_503.png?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-sso-05', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/b/bc/20231208_17_34_27-Wikimedia_Commons_-_Interner_Fehler_-_Der_Server_konnte_keine_tempor%C3%A4re_Datei_speichern.png/960px-20231208_17_34_27-Wikimedia_Commons_-_Interner_Fehler_-_Der_Server_konnte_keine_tempor%C3%A4re_Datei_speichern.png?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-sso-06', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/f/f1/Wikimedia_error_500.png/960px-Wikimedia_error_500.png?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-hdmi-01', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e2/HDMI_Cable_1.JPG/960px-HDMI_Cable_1.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-hdmi-02', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/9/9c/Adapter_cable_hdmi_dvi-d_IMGP1646_smial_wp.jpg/960px-Adapter_cable_hdmi_dvi-d_IMGP1646_smial_wp.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-hdmi-03', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/d/d7/Adapter_cable_hdmi_dvi-d_IMGP1647_smial_wp.jpg/960px-Adapter_cable_hdmi_dvi-d_IMGP1647_smial_wp.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-hdmi-04', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a2/Computer_HDMI_cable_%282026%29.jpg/960px-Computer_HDMI_cable_%282026%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-hdmi-05', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/9/90/HDMI_Cable.JPG/960px-HDMI_Cable.JPG?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-eth-01', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e7/Keystone_wall_plate.jpg/960px-Keystone_wall_plate.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-eth-02', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/6/62/CAT6_Ethernet_Jack_%2853926795433%29.jpg/960px-CAT6_Ethernet_Jack_%2853926795433%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-eth-03', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/d/d2/LAN_Port_-_Ethernet_Jack_on_Cable_Modem_%28Networking_Equipment%29_%2829162483347%29.jpg/960px-LAN_Port_-_Ethernet_Jack_on_Cable_Modem_%28Networking_Equipment%29_%2829162483347%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-print-01', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/5/55/HP_LaserJet_4100TN_and_scanner_Canon_LiDE_35.jpg/960px-HP_LaserJet_4100TN_and_scanner_Canon_LiDE_35.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-print-02', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/8/8d/HP_LaserJet_1020_printer.jpg/960px-HP_LaserJet_1020_printer.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-print-03', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/2/2b/Samsung_ML-2010_%28monochrome_laser_printer%29.jpg/960px-Samsung_ML-2010_%28monochrome_laser_printer%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-print-04', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/3b/HP_LaserJet_Enterprise_M406_Printer.jpg/960px-HP_LaserJet_Enterprise_M406_Printer.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-signal-01', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e0/Wireless_access_point.jpg/960px-Wireless_access_point.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-signal-02', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/35/Linksys_BEFW11S4_on_Comcast_cable_modem_20060327.png/960px-Linksys_BEFW11S4_on_Comcast_cable_modem_20060327.png?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-signal-03', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/3b/2023_TP-Link_Archer_T5E_AC1200_%281%29.jpg/960px-2023_TP-Link_Archer_T5E_AC1200_%281%29.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-signal-04', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/9/98/Ubiquiti_NanoStation_AC_loco_P1110412.jpg/960px-Ubiquiti_NanoStation_AC_loco_P1110412.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
    SeedPhoto('it-signal-05', 'wifi_it', 'https://thumb.wikimedia.org/wikipedia/commons/thumb/6/6e/Ubiquiti_USW_Aggregation_2022-06-08_1.jpg/960px-Ubiquiti_USW_Aggregation_2022-06-08_1.jpg?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=thumbnail'),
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


def _resolve_photo(photo: SeedPhoto, cache_dir: Path) -> tuple[str, ProcessedImage | None, str]:
    """Return (slug, ProcessedImage|None, source) using local cache before network."""
    cached = _load_cached_photo(cache_dir, photo.photo_url, photo.slug)
    if cached is not None:
        return photo.slug, cached, "cache"

    try:
        raw_bytes = _download_bytes(photo.photo_url)
        processed = process_image_bytes(
            raw_bytes,
            filename=photo.slug,
            max_upload_mb=DOWNLOAD_MAX_BYTES // (1024 * 1024),
        )
    except (HTTPException, HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        print(f"[warn] Skipping photo '{photo.slug}': {exc}", file=sys.stderr)
        return photo.slug, None, "failed"

    ext = ".webp" if processed.mime_type == "image/webp" else ".jpg"
    target = cache_dir / f"{_cache_key(photo.photo_url)}{ext}"
    tmp_target = cache_dir / f"{_cache_key(photo.photo_url)}.tmp"
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp_target.write_bytes(processed.data)
    tmp_target.replace(target)

    named = ProcessedImage(
        filename=f"{photo.slug}{ext}",
        mime_type=processed.mime_type,
        size_bytes=processed.size_bytes,
        width=processed.width,
        height=processed.height,
        data=processed.data,
    )
    return photo.slug, named, "downloaded"


def _fetch_all_photos(
    photos: tuple[SeedPhoto, ...],
    cache_dir: Path,
) -> tuple[dict[str, ProcessedImage], dict[str, int]]:
    """Fetch all seed photos concurrently with cache-first lookup and graceful skips."""
    stats = {"cache": 0, "downloaded": 0, "failed": 0}
    results: dict[str, ProcessedImage] = {}
    with ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS) as pool:
        for slug, image, source in pool.map(lambda p: _resolve_photo(p, cache_dir), photos):
            stats[source] += 1
            if image is not None:
                results[slug] = image
    return results, stats


def _load_csv_rows(csv_path: Path) -> list[dict[str, str]]:
    if not csv_path.is_file():
        raise FileNotFoundError(f"Seed CSV not found: {csv_path}")
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _make_email(full_name: str, used_emails: set[str]) -> str:
    local = re.sub(r"[^a-z0-9]+", ".", full_name.lower()).strip(".") or "student"
    candidate = f"{local}@campus.edu"
    suffix = 2
    while candidate in used_emails:
        candidate = f"{local}{suffix}@campus.edu"
        suffix += 1
    used_emails.add(candidate)
    return candidate


def _parse_bool(value: str) -> bool:
    return value.strip().lower() in {"true", "1", "yes"}


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.strip())


def _copy_rows(cur: Any, sql: str, rows: list[tuple[Any, ...]]) -> None:
    with cur.copy(sql) as copy:
        for row in rows:
            copy.write_row(row)


def seed_database(
    engine: Engine,
    *,
    reset: bool = False,
    csv_path: Path | str = DEFAULT_CSV_PATH,
    manifest_path: Path | str = DEFAULT_MANIFEST_PATH,
    cache_dir: Path | str = DEFAULT_CACHE_DIR,
    bcrypt_rounds: int | None = None,
) -> dict[str, Any]:
    """Seed PostgreSQL with 200 shared photos and all campus issues from the mapped CSV."""
    resolved_csv_path = Path(csv_path)
    resolved_manifest_path = Path(manifest_path)
    resolved_cache_dir = Path(cache_dir)

    csv_rows = _load_csv_rows(resolved_csv_path)
    if not csv_rows:
        raise ValueError(f"Seed CSV contains zero rows: {resolved_csv_path}")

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

        # Fetch/cache all photos before truncating so network I/O never holds DB locks.
        photos, photo_stats = _fetch_all_photos(SEED_PHOTOS, resolved_cache_dir)

        sa_conn.execute(
            text("TRUNCATE TABLE comments, votes, posts, attachments, users RESTART IDENTITY CASCADE")
        )

        rng = random.Random(SEED)
        today_utc = datetime.now(timezone.utc).date()
        base_midnight = datetime.combine(today_utc, time.min)

        student_hash = hash_password(STUDENT_PASSWORD, rounds=bcrypt_rounds)
        official_hash = hash_password(OFFICIAL_PASSWORD, rounds=bcrypt_rounds)

        used_emails = {email for _, email, _ in OFFICIAL_ACCOUNTS}
        student_names = sorted(
            {
                row["author_name"].strip()
                for row in csv_rows
                if not _parse_bool(row["is_anonymous"]) and row["author_name"].strip()
            }
        )
        student_accounts = [(name, _make_email(name, used_emails)) for name in student_names]
        name_to_student_id = {name: idx for idx, (name, _) in enumerate(student_accounts, start=1)}

        user_rows: list[tuple[str, str, str, str, str | None, datetime]] = []
        for idx, (full_name, email) in enumerate(student_accounts, start=1):
            created_at = base_midnight - timedelta(days=35 + (idx % 25), hours=(idx % 10))
            user_rows.append((full_name, email, student_hash, UserRole.STUDENT.value, None, created_at))
        for idx, (full_name, email, department) in enumerate(OFFICIAL_ACCOUNTS):
            created_at = base_midnight - timedelta(days=90 + idx)
            user_rows.append((full_name, email, official_hash, UserRole.OFFICIAL.value, department, created_at))

        num_students = len(student_accounts)
        student_ids = list(range(1, num_students + 1))
        dept_to_official_id = {
            dept: num_students + 1 + offset
            for offset, (_, _, dept) in enumerate(OFFICIAL_ACCOUNTS)
        }
        default_official_id = dept_to_official_id[AssignedDepartment.IT.value]

        # Store each unique photo once; posts reference attachments via posts.attachment_id.
        slug_to_attachment_id: dict[str, int] = {}
        attachment_rows: list[tuple[Any, ...]] = []
        for photo in SEED_PHOTOS:
            image = photos.get(photo.slug)
            if image is None:
                continue
            att_id = len(attachment_rows) + 1
            slug_to_attachment_id[photo.slug] = att_id
            attachment_rows.append(
                (
                    image.filename,
                    image.mime_type,
                    image.size_bytes,
                    image.width,
                    image.height,
                    image.data,
                    base_midnight - timedelta(days=30),
                )
            )

        post_rows: list[tuple[Any, ...]] = []
        dup_pairs: list[tuple[int, int]] = []
        vote_rows: list[tuple[int, int, datetime]] = []
        comment_rows: list[tuple[int, int, str, datetime]] = []
        valid_ids = {int(row["id"]) for row in csv_rows}

        for row in csv_rows:
            post_id = int(row["id"])
            is_anonymous = _parse_bool(row["is_anonymous"])
            is_archived = _parse_bool(row["is_archived"])
            author_name = row["author_name"].strip()
            author_id = (
                rng.choice(student_ids)
                if is_anonymous or author_name not in name_to_student_id
                else name_to_student_id[author_name]
            )
            photo_slug = (row.get("photo_slug") or "").strip()
            attachment_id = slug_to_attachment_id.get(photo_slug)
            assigned_department = row["assigned_department"].strip() or None
            official_note = row["official_note"].strip() or None
            created_at = _parse_dt(row["created_at"])
            updated_at = _parse_dt(row["updated_at"])
            category = row["category"].strip()
            status_val = row["status"].strip()

            post_rows.append(
                (
                    post_id,
                    author_id,
                    attachment_id,
                    is_anonymous,
                    row["title"].strip()[:160],
                    row["description"].strip(),
                    category,
                    row["location"].strip()[:100],
                    status_val,
                    row["priority"].strip(),
                    assigned_department,
                    None,  # Linked after COPY to avoid forward FK ordering issues.
                    official_note,
                    is_archived,
                    0,
                    0,
                    created_at,
                    updated_at,
                )
            )

            raw_dup = row["duplicate_of_id"].strip()
            if raw_dup:
                dup_id = int(raw_dup)
                if dup_id in valid_ids and dup_id != post_id:
                    dup_pairs.append((post_id, dup_id))

            target_votes = max(0, min(int(row["vote_count"]), num_students))
            for voter_id in rng.sample(student_ids, target_votes):
                vote_rows.append((post_id, voter_id, created_at))

            target_comments = max(0, int(row["comment_count"]))
            if target_comments > 0:
                pool = _STUDENT_COMMENTS.get(category, _STUDENT_COMMENTS[PostCategory.FACILITIES.value])
                commenter_pool = [sid for sid in student_ids if sid != author_id] or student_ids
                official_id = dept_to_official_id.get(assigned_department or "", default_official_id)
                include_official = bool(official_note) or status_val != PostStatus.OPEN.value
                official_slot = (target_comments // 2) if include_official else -1
                for c_idx in range(target_comments):
                    if c_idx == official_slot:
                        c_author = official_id
                        body = f"Official Update: {official_note}" if official_note else rng.choice(_OFFICIAL_COMMENTS)
                    else:
                        c_author = rng.choice(commenter_pool)
                        body = rng.choice(pool)
                    c_time = created_at + timedelta(minutes=25 * (c_idx + 1))
                    if c_time > updated_at and updated_at >= created_at:
                        c_time = updated_at
                    comment_rows.append((post_id, c_author, body, c_time))

        raw_conn = sa_conn.connection.driver_connection
        with raw_conn.cursor() as cur:
            _copy_rows(
                cur,
                "COPY users (full_name, email, password_hash, role, department, created_at) FROM STDIN",
                user_rows,
            )
            with cur.copy(
                "COPY attachments (filename, mime_type, size_bytes, width, height, data, created_at) "
                "FROM STDIN (FORMAT BINARY)"
            ) as att_copy:
                att_copy.set_types(["varchar", "varchar", "int4", "int4", "int4", "bytea", "timestamp"])
                for att_row in attachment_rows:
                    att_copy.write_row(att_row)

            _copy_rows(
                cur,
                (
                    "COPY posts (id, author_id, attachment_id, is_anonymous, title, description, category, "
                    "location, status, priority, assigned_department, duplicate_of_id, official_note, "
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
            cur.execute(
                "SELECT setval(pg_get_serial_sequence('posts', 'id'), COALESCE((SELECT MAX(id) FROM posts), 1), true)"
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
                    "SELECT DISTINCT attachment_id FROM posts "
                    "WHERE attachment_id IS NOT NULL AND is_archived = FALSE "
                    "ORDER BY attachment_id ASC"
                )
            ).all()
        ]

    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as analyze_conn:
        analyze_conn.execute(text("VACUUM ANALYZE users, attachments, posts, votes, comments"))

    manifest: dict[str, Any] = {
        "seed": SEED,
        "mode": "csv",
        "counts": {
            "users": len(user_rows),
            "students": len(student_accounts),
            "officials": len(OFFICIAL_ACCOUNTS),
            "posts": len(post_rows),
            "attachments": len(attachment_rows),
            "votes": len(vote_rows),
            "comments": len(comment_rows),
        },
        "photo_stats": photo_stats,
        "student_password": STUDENT_PASSWORD,
        "official_password": OFFICIAL_PASSWORD,
        "student_emails": [email for _, email in student_accounts],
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
        description="Seed PostgreSQL from docs/flagged_issues (1).csv with 200 shared cached photos.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Truncate all tables (RESTART IDENTITY CASCADE) before seeding.",
    )
    parser.add_argument(
        "--csv-path",
        type=Path,
        default=DEFAULT_CSV_PATH,
        help="Input CSV path containing mapped photo_slug column.",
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
    """CLI entrypoint for seeding campus data from CSV."""
    args = _parse_args(argv)
    settings = Settings.from_env()
    engine = create_db_engine(settings)

    start = time_mod.perf_counter()
    try:
        manifest = seed_database(
            engine,
            reset=args.reset,
            csv_path=args.csv_path,
            manifest_path=args.manifest_path,
            cache_dir=args.cache_dir,
            bcrypt_rounds=settings.bcrypt_rounds,
        )
    except (RuntimeError, FileNotFoundError, ValueError) as exc:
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
