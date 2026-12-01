
import os
import json
import datetime

from garminconnect import Garmin

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload


# ============================================================
# CONFIGURATION
# ============================================================

DAYS_BACK = 14

FOLDER_ID = os.environ["GDRIVE_FOLDER_ID"]

GARMIN_EMAIL = os.environ["GARMIN_EMAIL"]
GARMIN_PASSWORD = os.environ["GARMIN_PASSWORD"]

# Local: token.json
# GitHub Actions: GDRIVE_TOKEN_JSON secret
GDRIVE_TOKEN_JSON = os.getenv("GDRIVE_TOKEN_JSON")

TOKEN_FILE = "token.json"

SUMMARY_FILE = "garmin_ai_summary_14d.md"
RAW_FILE = "garmin_raw_all_metrics.json"

SCOPES = ["https://www.googleapis.com/auth/drive"]


# ============================================================
# SAFE API CALL
# ============================================================

def safe_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)

    except Exception as e:
        print(f"[WARNING] {fn.__name__}: {e}")
        return {"error": str(e)}


# ============================================================
# GARMIN AUTHENTICATION
# ============================================================

def init_garmin():

    print("[INFO] Connecting to Garmin Connect...")

    client = Garmin(
        GARMIN_EMAIL,
        GARMIN_PASSWORD
    )

    client.login()

    print("[SUCCESS] Garmin connected.")

    return client


# ============================================================
# GOOGLE DRIVE AUTHENTICATION
# ============================================================

def init_drive():

    print("[INFO] Connecting to Google Drive...")

    if GDRIVE_TOKEN_JSON:

        creds_info = json.loads(GDRIVE_TOKEN_JSON)

    elif os.path.exists(TOKEN_FILE):

        with open(TOKEN_FILE, "r", encoding="utf-8") as f:
            creds_info = json.load(f)

    else:

        raise FileNotFoundError(
            "Google token not found. Provide token.json "
            "or GDRIVE_TOKEN_JSON."
        )

    creds = Credentials.from_authorized_user_info(
        creds_info,
        scopes=SCOPES
    )

    if creds.expired and creds.refresh_token:

        print("[INFO] Refreshing Google access token...")

        creds.refresh(Request())

        # Save refreshed token locally.
        if not GDRIVE_TOKEN_JSON:

            with open(TOKEN_FILE, "w", encoding="utf-8") as f:
                f.write(creds.to_json())

    if not creds.valid:

        raise RuntimeError(
            "Google credentials are invalid. "
            "Run google_auth.py again."
        )

    drive = build(
        "drive",
        "v3",
        credentials=creds
    )

    print("[SUCCESS] Google Drive connected.")

    return drive


# ============================================================
# GOOGLE DRIVE UPLOAD
# ============================================================

def upload_or_update_file(
    drive,
    local_path,
    remote_name,
    mime_type
):

    print(f"[INFO] Uploading {remote_name}...")

    query = (
        f"name = '{remote_name}' "
        f"and '{FOLDER_ID}' in parents "
        f"and trashed = false"
    )

    results = drive.files().list(
        q=query,
        fields="files(id, name)"
    ).execute()

    files = results.get("files", [])

    media = MediaFileUpload(
        local_path,
        mimetype=mime_type,
        resumable=True
    )

    if files:

        file_id = files[0]["id"]

        drive.files().update(
            fileId=file_id,
            media_body=media
        ).execute()

        print(f"[SUCCESS] Updated {remote_name}")

    else:

        metadata = {
            "name": remote_name,
            "parents": [FOLDER_ID]
        }

        drive.files().create(
            body=metadata,
            media_body=media,
            fields="id"
        ).execute()

        print(f"[SUCCESS] Created {remote_name}")


# ============================================================
# MAIN DATA COLLECTION
# ============================================================

def main():

    print("=" * 60)
    print("GARMIN CONNECT SYNCHRONIZATION")
    print("=" * 60)

    # --------------------------------------------------------
    # 1. Garmin login
    # --------------------------------------------------------

    garmin = init_garmin()

    today = datetime.date.today()

    start_date = today - datetime.timedelta(
        days=DAYS_BACK - 1
    )

    today_str = today.isoformat()
    start_str = start_date.isoformat()

    print(
        f"[INFO] Collecting data: {start_str} - {today_str}"
    )

    # --------------------------------------------------------
    # 2. Initial metrics
    # --------------------------------------------------------

    raw_dump = {

        "generated_at": datetime.datetime.now(
            datetime.timezone.utc
        ).isoformat(),

        "period": {
            "start": start_str,
            "end": today_str,
            "days": DAYS_BACK
        },

        "user_profile": safe_call(
            garmin.get_user_profile
        ),

        "training_status": safe_call(
            garmin.get_training_status,
            today_str
        ),

        "training_readiness": safe_call(
            garmin.get_training_readiness,
            today_str
        ),

        "max_metrics_vo2": safe_call(
            garmin.get_max_metrics,
            today_str
        ),

        "endurance_score": safe_call(
            garmin.get_endurance_score,
            today_str
        ),

        "hill_score": safe_call(
            garmin.get_hill_score,
            today_str
        ),

        "daily": {},

        "activities": [],
    }

    # --------------------------------------------------------
    # 3. Markdown table header
    # --------------------------------------------------------

    md_lines = [

        f"# Garmin Connect – Pełny Raport ({start_str} do {today_str})",

        f"Aktualizacja UTC: {raw_dump['generated_at']}\n",

        "## Podsumowanie dzienne (14 dni)",

        "| Data | RHR | Śr. HR | Max HR | HRV (noc) | Status HRV | Sen (h) | Deep/REM | Wynik snu | Śr. Stres | Body Battery (Max/Min) | Kroki | SpO2 | Oddech |",

        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]

    # --------------------------------------------------------
    # 4. Daily health metrics
    # --------------------------------------------------------

    print("[INFO] Collecting daily health metrics...")

    for i in range(DAYS_BACK):

        d = (
            today - datetime.timedelta(days=i)
        ).isoformat()

        print(f"[INFO] Processing {d}")

        stats = safe_call(
            garmin.get_stats,
            d
        )

        sleep = safe_call(
            garmin.get_sleep_data,
            d
        )

        hrv = safe_call(
            garmin.get_hrv_data,
            d
        )

        stress = safe_call(
            garmin.get_stress_data,
            d
        )

        bb = safe_call(
            garmin.get_body_battery,
            d
        )

        resp = safe_call(
            garmin.get_respiration_data,
            d
        )

        spo2 = safe_call(
            garmin.get_spo2_data,
            d
        )

        hydration = safe_call(
            garmin.get_hydration_data,
            d
        )

        rhr_detail = safe_call(
            garmin.get_rhr_day,
            d
        )

        raw_dump["daily"][d] = {

            "stats": stats,
            "rhr_detail": rhr_detail,
            "sleep": sleep,
            "hrv": hrv,
            "stress": stress,
            "body_battery": bb,
            "respiration": resp,
            "spo2": spo2,
            "hydration": hydration,
        }

        # ----------------------------------------------------
        # Extract readable values
        # ----------------------------------------------------

        rhr = (
            stats.get("restingHeartRate", "-")
            if isinstance(stats, dict) else "-"
        )

        avg_hr = (
            stats.get("minAvgHeartRate", "-")
            if isinstance(stats, dict) else "-"
        )

        max_hr = (
            stats.get("maxHeartRate", "-")
            if isinstance(stats, dict) else "-"
        )

        avg_stress = (
            stats.get("averageStressLevel", "-")
            if isinstance(stats, dict) else "-"
        )

        steps = (
            stats.get("totalSteps", "-")
            if isinstance(stats, dict) else "-"
        )

        bb_high = (
            stats.get("bodyBatteryHighestValue", "-")
            if isinstance(stats, dict) else "-"
        )

        bb_low = (
            stats.get("bodyBatteryLowestValue", "-")
            if isinstance(stats, dict) else "-"
        )

        hrv_summary = (
            hrv.get("hrvSummary", {})
            if isinstance(hrv, dict) else {}
        )

        hrv_val = hrv_summary.get(
            "lastNightAvg", "-"
        )

        hrv_status = hrv_summary.get(
            "status", "-"
        )

        sleep_dto = (
            sleep.get("dailySleepDTO", {})
            if isinstance(sleep, dict) else {}
        )

        sleep_sec = sleep_dto.get(
            "sleepTimeSeconds"
        ) or 0

        deep_sec = sleep_dto.get(
            "deepSleepSeconds"
        ) or 0

        rem_sec = sleep_dto.get(
            "remSleepSeconds"
        ) or 0

        sleep_scores = sleep_dto.get(
            "sleepScores", {}
        )

        sleep_score = "-"

        if isinstance(sleep_scores, dict):

            sleep_score = (
                sleep_scores.get("overall", {}).get(
                    "value", "-"
                )
            )

        sleep_h = (
            f"{sleep_sec / 3600:.1f}"
            if sleep_sec else "-"
        )

        deep_rem = (
            f"{deep_sec // 60}m / {rem_sec // 60}m"
            if sleep_sec else "-"
        )

        avg_spo2 = (
            spo2.get("averageSpO2", "-")
            if isinstance(spo2, dict) else "-"
        )

        avg_resp = (
            resp.get("avgWakingRespirationValue", "-")
            if isinstance(resp, dict) else "-"
        )

        md_lines.append(

            f"| {d} | {rhr} | {avg_hr} | {max_hr} | "
            f"{hrv_val} | {hrv_status} | {sleep_h} | "
            f"{deep_rem} | {sleep_score} | {avg_stress} | "
            f"{bb_high}/{bb_low} | {steps} | "
            f"{avg_spo2} | {avg_resp} |"
        )

    # --------------------------------------------------------
    # 5. Activities
    # --------------------------------------------------------

    print("[INFO] Collecting activities...")

    activities = safe_call(
        garmin.get_activities_by_date,
        start_str,
        today_str
    )

    md_lines.append(
        "\n## Aktywności (14 dni)"
    )

    if isinstance(activities, list):

        for act in activities:

            act_id = act.get("activityId")

            hr_zones = (
                safe_call(
                    garmin.get_activity_hr_in_timezones,
                    act_id
                )
                if act_id else {}
            )

            details = (
                safe_call(
                    garmin.get_activity,
                    act_id
                )
                if act_id else {}
            )

            raw_dump["activities"].append({

                "summary": act,
                "details": details,
                "hr_zones": hr_zones,

            })

            name = act.get(
                "activityName",
                "Aktywność"
            )

            start_local = (
                act.get("startTimeLocal") or ""
            )[:16]

            dur_min = round(
                (act.get("duration") or 0) / 60,
                1
            )

            avg_hr = act.get(
                "averageHR", "-"
            )

            max_hr = act.get(
                "maxHR", "-"
            )

            cal = act.get(
                "calories", "-"
            )

            te_aero = act.get(
                "aerobicTrainingEffect", "-"
            )

            te_anaero = act.get(
                "anaerobicTrainingEffect", "-"
            )

            zones_str = ""

            if isinstance(hr_zones, list):

                zones_str = ", ".join(

                    f"Z{z.get('zoneNumber')}: "
                    f"{round((z.get('secsInZone') or 0) / 60, 1)}m"

                    for z in hr_zones
                )

            md_lines.append(

                f"- **{start_local} | {name}**: "
                f"czas {dur_min} min, "
                f"śr. HR {avg_hr} bpm, "
                f"max HR {max_hr} bpm, "
                f"{cal} kcal, "
                f"TE tlenowy/beztlenowy: "
                f"{te_aero}/{te_anaero}"

                + (
                    f" | Strefy: [{zones_str}]"
                    if zones_str else ""
                )
            )

    else:

        raw_dump["activities_error"] = activities

        md_lines.append(
            f"Błąd pobierania aktywności: {activities}"
        )

    # --------------------------------------------------------
    # 6. Save Markdown report
    # --------------------------------------------------------

    with open(
        SUMMARY_FILE,
        "w",
        encoding="utf-8"
    ) as f:

        f.write("\n".join(md_lines))

    print(f"[SUCCESS] Saved {SUMMARY_FILE}")

    # --------------------------------------------------------
    # 7. Save raw JSON
    # --------------------------------------------------------

    with open(
        RAW_FILE,
        "w",
        encoding="utf-8"
    ) as f:

        json.dump(
            raw_dump,
            f,
            ensure_ascii=False,
            indent=2,
            default=str
        )

    print(f"[SUCCESS] Saved {RAW_FILE}")

    # --------------------------------------------------------
    # 8. Google Drive upload
    # --------------------------------------------------------

    drive = init_drive()

    upload_or_update_file(
        drive,
        SUMMARY_FILE,
        SUMMARY_FILE,
        "text/markdown"
    )

    upload_or_update_file(
        drive,
        RAW_FILE,
        RAW_FILE,
        "application/json"
    )

    # --------------------------------------------------------
    # 9. Finish
    # --------------------------------------------------------

    print("")
    print("=" * 60)
    print("SYNCHRONIZATION COMPLETED")
    print("=" * 60)

    print(
        f"Activities collected: "
        f"{len(raw_dump['activities'])}"
    )

    print(
        f"Daily records collected: "
        f"{len(raw_dump['daily'])}"
    )


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":
    main()
