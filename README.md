# teachable-bulk-unenroll

Bulk unenroll inactive users from a [Teachable](https://teachable.com) school via API.

## The problem

Teachable's admin UI only allows bulk operations on 25 users at a time (the current page). If you need to unenroll thousands of inactive users — for example, before downgrading your plan — this is impractical.

The Teachable API doesn't offer a bulk unenroll endpoint or filtering by last login date either.

## What this does

1. Reads a user export CSV from Teachable (which includes `lastlogin`)
2. Filters users whose last login is before a configurable cutoff date and who have active enrollments
3. For each user, fetches their enrolled courses via API and unenrolls them one by one
4. Handles rate limits (360 req/min), retries on throttling, and saves progress so you can resume interrupted runs

## Setup

```bash
pip install requests python-dotenv
```

Copy `.env.example` to `.env` and fill in your API key:

```bash
cp .env.example .env
```

Your API key is in Teachable admin → Settings → API Keys.

## Exporting users from Teachable

1. Go to your Teachable admin → Users
2. Filter by the date range you want (Teachable exports are limited to the current filter)
3. Click Export → download the CSV
4. Place the CSV file(s) in the same directory as the script

## Usage

```bash
# Preview what would happen (no changes made)
python3 unenroll_inactive.py --dry-run

# Process first 50 users as a test
python3 unenroll_inactive.py --limit 50

# Run on all users
python3 unenroll_inactive.py

# Use a custom cutoff date
python3 unenroll_inactive.py --cutoff 2024-06-01

# Specify CSV files explicitly
python3 unenroll_inactive.py --csv users_2023.csv --csv users_2024.csv
```

### Resuming interrupted runs

Progress is saved to `unenroll_progress.json` every 50 users. If the script is interrupted, just re-run it — already-processed users are skipped.

To start fresh, delete the progress file:

```bash
rm unenroll_progress.json
```

## Output

- `unenroll_log.csv` — detailed log of every action (timestamp, user, course, status)
- `unenroll_progress.json` — set of processed user IDs for resume support
- Console output with real-time progress

## API rate limits

Teachable allows 360 requests per minute. The script defaults to 5 requests/second (conservative). Each user requires 1 request to fetch enrollments + 1 request per course to unenroll.

**Estimated time**: ~6,000 users ≈ 40 minutes.

## License

MIT
