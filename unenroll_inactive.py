#!/usr/bin/env python3
"""
Bulk unenroll inactive Teachable users.

Reads user export CSVs from Teachable, filters by last login date,
fetches their enrollments via API, and unenrolls them from all courses.

Supports resume via progress file and respects API rate limits.
"""

import csv
import json
import os
import time
import argparse
import glob
import requests
from datetime import datetime

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # dotenv is optional if env vars are set directly

API_BASE = "https://developers.teachable.com/v1"
DEFAULT_CUTOFF = "2025-01-01"
DEFAULT_RATE = 5  # requests per second (API limit is 6/s)
PROGRESS_FILE = "unenroll_progress.json"
LOG_FILE = "unenroll_log.csv"


def build_session(api_key):
    s = requests.Session()
    s.headers.update({"apiKey": api_key})
    return s


def rate_sleep(rate):
    time.sleep(1.0 / rate)


def load_users_from_csv(csv_files, cutoff_date):
    """Load unique users with lastlogin < cutoff and course_count > 0."""
    users = {}
    for f in csv_files:
        with open(f) as fh:
            for row in csv.DictReader(fh):
                uid = row["userid"]
                if uid in users:
                    continue
                if row["lastlogin"] and row["lastlogin"] < cutoff_date and int(row["course_count"]) > 0:
                    users[uid] = {
                        "userid": uid,
                        "email": row["email"],
                        "name": row["fullname"],
                        "lastlogin": row["lastlogin"],
                        "course_count": int(row["course_count"]),
                    }
    return users


def load_progress():
    if os.path.exists(PROGRESS_FILE):
        with open(PROGRESS_FILE) as f:
            return set(json.load(f))
    return set()


def save_progress(done_ids):
    with open(PROGRESS_FILE, "w") as f:
        json.dump(list(done_ids), f)


def log_action(userid, email, course_id, course_name, status, detail=""):
    write_header = not os.path.exists(LOG_FILE)
    with open(LOG_FILE, "a", newline="") as f:
        w = csv.writer(f)
        if write_header:
            w.writerow(["timestamp", "userid", "email", "course_id", "course_name", "status", "detail"])
        w.writerow([datetime.now().isoformat(), userid, email, course_id, course_name, status, detail])


def get_user_courses(session, userid, rate):
    """Fetch user's active course enrollments from API."""
    rate_sleep(rate)
    resp = session.get(f"{API_BASE}/users/{userid}")
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    data = resp.json()
    return [c for c in data.get("courses", []) if c.get("is_active_enrollment")]


def unenroll_user(session, userid, course_id, rate):
    """Unenroll a user from a course. Returns (success, detail)."""
    rate_sleep(rate)
    resp = session.post(f"{API_BASE}/unenroll", json={"user_id": int(userid), "course_id": int(course_id)})
    if resp.status_code == 204:
        return True, "ok"
    return False, f"HTTP {resp.status_code}: {resp.text[:200]}"


def find_csv_files():
    """Auto-detect Teachable user export CSVs in the current directory."""
    return sorted(glob.glob("User-*.csv"))


def main():
    parser = argparse.ArgumentParser(
        description="Bulk unenroll inactive Teachable users",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Environment variables (or .env file):\n"
               "  TEACHABLE_API_KEY     Your Teachable API key (required)\n"
               "  TEACHABLE_CUTOFF_DATE Override default cutoff date",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview without making changes")
    parser.add_argument("--limit", type=int, default=0, help="Process only N users (0=all)")
    parser.add_argument("--cutoff", default=None, help=f"Cutoff date for last login (default: {DEFAULT_CUTOFF})")
    parser.add_argument("--csv", action="append", dest="csv_files", help="CSV file to process (repeatable; defaults to User-*.csv)")
    parser.add_argument("--rate", type=int, default=DEFAULT_RATE, help=f"Max requests per second (default: {DEFAULT_RATE})")
    args = parser.parse_args()

    api_key = os.environ.get("TEACHABLE_API_KEY")
    if not api_key:
        parser.error("TEACHABLE_API_KEY not set. Add it to .env or export it.")

    cutoff = args.cutoff or os.environ.get("TEACHABLE_CUTOFF_DATE", DEFAULT_CUTOFF)
    csv_files = args.csv_files or find_csv_files()

    if not csv_files:
        parser.error("No CSV files found. Place Teachable User-*.csv exports here or use --csv.")

    print(f"CSV files: {csv_files}")
    print(f"Cutoff date: {cutoff}")
    print(f"Rate limit: {args.rate} req/s")

    session = build_session(api_key)

    print(f"Loading users from CSVs...")
    users = load_users_from_csv(csv_files, cutoff)
    print(f"  {len(users)} users with lastlogin < {cutoff} and courses > 0")

    done_ids = load_progress()
    pending = {uid: u for uid, u in users.items() if uid not in done_ids}
    print(f"  {len(done_ids)} already processed, {len(pending)} remaining")

    if args.dry_run:
        print(f"\n[DRY RUN] Would process {len(pending)} users. First 10:")
        for uid, u in list(pending.items())[:10]:
            print(f"  {u['email']} (id={uid}, courses={u['course_count']}, lastlogin={u['lastlogin']})")
        return

    if args.limit:
        pending = dict(list(pending.items())[:args.limit])
        print(f"  Limited to {len(pending)} users")

    total = len(pending)
    unenrolled_count = 0
    error_count = 0
    not_found_count = 0

    for i, (uid, u) in enumerate(pending.items(), 1):
        print(f"\r[{i}/{total}] {u['email']:<45} ", end="", flush=True)

        try:
            courses = get_user_courses(session, uid, args.rate)

            if courses is None:
                print("NOT FOUND in API", flush=True)
                log_action(uid, u["email"], "", "", "not_found", "user not in API")
                not_found_count += 1
                done_ids.add(uid)
                continue

            if not courses:
                print("no active enrollments", flush=True)
                log_action(uid, u["email"], "", "", "skip", "no active enrollments")
                done_ids.add(uid)
                continue

            for c in courses:
                ok, detail = unenroll_user(session, uid, c["course_id"], args.rate)
                status = "unenrolled" if ok else "error"
                log_action(uid, u["email"], c["course_id"], c["course_name"], status, detail)
                if ok:
                    unenrolled_count += 1
                else:
                    error_count += 1
                    print(f"ERROR {c['course_name']}: {detail}", flush=True)

            print(f"unenrolled from {len(courses)} course(s)", flush=True)
            done_ids.add(uid)

        except requests.exceptions.HTTPError as e:
            if e.response is not None and e.response.status_code == 429:
                print("RATE LIMITED - waiting 60s...", flush=True)
                time.sleep(60)
                continue
            print(f"HTTP ERROR: {e}", flush=True)
            log_action(uid, u["email"], "", "", "error", str(e))
            error_count += 1
            done_ids.add(uid)

        except Exception as e:
            print(f"ERROR: {e}", flush=True)
            log_action(uid, u["email"], "", "", "error", str(e))
            error_count += 1
            done_ids.add(uid)

        if i % 50 == 0:
            save_progress(done_ids)

    save_progress(done_ids)
    print(f"\n\nDone!")
    print(f"  Unenrollments: {unenrolled_count}")
    print(f"  Errors: {error_count}")
    print(f"  Not found in API: {not_found_count}")
    print(f"  Log: {LOG_FILE}")
    print(f"  Progress: {PROGRESS_FILE}")


if __name__ == "__main__":
    main()
