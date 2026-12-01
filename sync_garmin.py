import os
import json
import datetime
from garminconnect import Garmin
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import buildfrom googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

DAYS_BACK = 14
FOLDER_ID = os.environ["GDRIVE_FOLDER_ID"]
GARMIN_EMAIL = os.environ["GARMIN_EMAIL"]
GARMIN_PASSWORD = os.environ["GARMIN_PASSWORD"]
GCP_SA_JSON = os.environ["GCP_SERVICE_ACCOUNT_JSON"]


def safe_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as e:
        return {"error": str(e)}


def init_garmin():
    client = Garmin(GARMIN_EMAIL, GARMIN_PASSWORD)
    client.login()
    return client


def init_drive():
    creds_info = json.loads(GCP_SA_JSON)
    creds = service_account.Credentials.from_service_account_info(
        creds_info, scopes=["https://www.googleapis.com/auth/drive"]
    )
    return build("drive", "v3", credentials=creds)


def upload_or_update_file(drive, local_path, remote_name, mime_type):
    query = f"name = '{remote_name}' and '{FOLDER_ID}' in parents and trashed = false"
    results = drive.files().list(q=query, fields="files(id, name)").execute()
    files = results.get("files", [])

    media = MediaFileUpload(local_path, mimetype=mime_type, resumable=True)
    if files:
        file_id = files[0]["id"]
        drive.files().update(fileId=file_id, media_body=media).execute()
    else:
        metadata = {"name": remote_name, "parents": [FOLDER_ID]}
        drive.files().create(body=metadata, media_body=media, fields="id").execute()


def main():
    garmin = init_garmin()
    today = datetime.date.today()
    start_date = today - datetime.timedelta(days=DAYS_BACK - 1)

    raw_dump = {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "user_profile": safe_call(garmin.get_user_profile),
        "training_status": safe_call(garmin.get_training_status, today.isoformat()),
        "training_readiness": safe_call(garmin.get_training_readiness, today.isoformat()),
        "max_metrics_vo2": safe_call(garmin.get_max_metrics, today.isoformat()),
        "endurance_score": safe_call(garmin.get_endurance_score, today.isoformat()),
        "hill_score": safe_call(garmin.get_hill_score, today.isoformat()),
        "daily": {},
        "activities": [],
    }

    md_lines = [
        f"# Garmin Connect – Pełny Raport ({start_date} do {today})",
        f"Aktualizacja UTC: {raw_dump['generated_at']}\n",
        "## Podsumowanie dzienne (14 dni)",
        "| Data | RHR | Śr. HR | Max HR | HRV (noc) | Status HRV | Sen (h) | Deep/REM | Wynik snu | Śr. Stres | Body Battery (Max/Min) | Kroki | SpO2 | Oddech |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]

    for i in range(DAYS_BACK):
        d = (today - datetime.timedelta(days=i)).isoformat()
        stats = safe_call(garmin.get_stats, d)
        sleep = safe_call(garmin.get_sleep_data, d)
        hrv = safe_call(garmin.get_hrv_data, d)
        stress = safe_call(garmin.get_stress_data, d)
        bb = safe_call(garmin.get_body_battery, d)
        resp = safe_call(garmin.get_respiration_data, d)
        spo2 = safe_call(garmin.get_spo2_data, d)
        hydration = safe_call(garmin.get_hydration_data, d)
        rhr_detail = safe_call(garmin.get_rhr_day, d)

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

        # Wyciąganie czytelnych pól do tabeli Markdown dla Gemini
        rhr = stats.get("restingHeartRate", "-") if isinstance(stats, dict) else "-"
        avg_hr = stats.get("minAvgHeartRate", "-") if isinstance(stats, dict) else "-"
        max_hr = stats.get("maxHeartRate", "-") if isinstance(stats, dict) else "-"
        avg_stress = stats.get("averageStressLevel", "-") if isinstance(stats, dict) else "-"
        steps = stats.get("totalSteps", "-") if isinstance(stats, dict) else "-"
        bb_high = stats.get("bodyBatteryHighestValue", "-") if isinstance(stats, dict) else "-"
        bb_low = stats.get("bodyBatteryLowestValue", "-") if isinstance(stats, dict) else "-"

        hrv_summary = hrv.get("hrvSummary", {}) if isinstance(hrv, dict) else {}
        hrv_val = hrv_summary.get("lastNightAvg", "-")
        hrv_status = hrv_summary.get("status", "-")

        sleep_dto = sleep.get("dailySleepDTO", {}) if isinstance(sleep, dict) else {}
        sleep_sec = sleep_dto.get("sleepTimeSeconds") or 0
        deep_sec = sleep_dto.get("deepSleepSeconds") or 0
        rem_sec = sleep_dto.get("remSleepSeconds") or 0
        sleep_score = (
            sleep_dto.get("sleepScores", {}).get("overall", {}).get("value", "-")
            if isinstance(sleep_dto.get("sleepScores"), dict)
            else "-"
        )
        sleep_h = f"{sleep_sec / 3600:.1f}" if sleep_sec else "-"
        deep_rem = f"{deep_sec // 60}m / {rem_sec // 60}m" if sleep_sec else "-"

        avg_spo2 = spo2.get("averageSpO2", "-") if isinstance(spo2, dict) else "-"
        avg_resp = resp.get("avgWakingRespirationValue", "-") if isinstance(resp, dict) else "-"

        md_lines.append(
            f"| {d} | {rhr} | {avg_hr} | {max_hr} | {hrv_val} | {hrv_status} | "
            f"{sleep_h} | {deep_rem} | {sleep_score} | {avg_stress} | {bb_high}/{bb_low} | "
            f"{steps} | {avg_spo2} | {avg_resp} |"
        )

    # Aktywności z ostatnich 14 dni + strefy tętna + szczegóły
    activities = safe_call(garmin.get_activities_by_date, start_date.isoformat(), today.isoformat())
    md_lines.append("\n## Aktywności (14 dni)")

    if isinstance(activities, list):
        for act in activities:
            act_id = act.get("activityId")
            hr_zones = safe_call(garmin.get_activity_hr_in_timezones, act_id) if act_id else {}
            details = safe_call(garmin.get_activity, act_id) if act_id else {}

            raw_dump["activities"].append({
                "summary": act,
                "details": details,
                "hr_zones": hr_zones,
            })

            name = act.get("activityName", "Aktywność")
            start_local = act.get("startTimeLocal", "")[:16]
            dur_min = round((act.get("duration") or 0) / 60, 1)
            avg_hr = act.get("averageHR", "-")
            max_hr = act.get("maxHR", "-")
            cal = act.get("calories", "-")
            te_aero = act.get("aerobicTrainingEffect", "-")
            te_anaero = act.get("anaerobicTrainingEffect", "-")

            zones_str = ""
            if isinstance(hr_zones, list):
                zones_str = ", ".join(
                    f"Z{z.get('zoneNumber')}: {round((z.get('secsInZone') or 0)/60, 1)}m"
                    for z in hr_zones
                )

            md_lines.append(
                f"- **{start_local} | {name}**: czas {dur_min} min, śr. HR {avg_hr} bpm, "
                f"max HR {max_hr} bpm, {cal} kcal, TE tlenowy/beztlenowy: {te_aero}/{te_anaero}"
                + (f" | Strefy: [{zones_str}]" if zones_str else "")
            )

    with open("garmin_ai_summary_14d.md", "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines))

    with open("garmin_raw_all_metrics.json", "w", encoding="utf-8") as f:
        json.dump(raw_dump, f, ensure_ascii=False, indent=2)

    drive = init_drive()
    upload_or_update_file(drive, "garmin_ai_summary_14d.md", "garmin_ai_summary_14d.md", "text/markdown")
    upload_or_update_file(drive, "garmin_raw_all_metrics.json", "garmin_raw_all_metrics.json", "application/json")
    print("Synchronizacja zakończona pomyślnie.")


if __name__ == "__main__":
    main()
