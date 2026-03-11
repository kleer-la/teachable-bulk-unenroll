#!/usr/bin/env python3
"""Tests for unenroll_inactive.py"""

import csv
import json
import os
import tempfile
import pytest
from unittest.mock import patch, MagicMock

from unenroll_inactive import (
    load_users_from_csv,
    load_progress,
    save_progress,
    get_user_courses,
    unenroll_user,
    find_csv_files,
)


# --- Fixtures ---

@pytest.fixture
def csv_file(tmp_path):
    """Create a temporary CSV with sample Teachable user export data."""
    def _make(rows):
        path = tmp_path / "User-test.csv"
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=[
                "userid", "fullname", "email", "phone_number", "lastlogin",
                "joined_at", "course_count", "src", "country", "sign_in_count",
                "unsubscribe_from_marketing_emails", "affiliate_code",
                "billing_address_line", "billing_address_city",
                "billing_address_region", "billing_address_zipcode",
                "billing_address_country", "delivery_address_line",
                "delivery_address_city", "delivery_address_region",
                "delivery_address_zipcode", "delivery_address_country",
                "tags", "affiliate_earnings", "affiliate_sales",
            ])
            w.writeheader()
            for r in rows:
                row = {
                    "userid": r[0], "fullname": r[1], "email": r[2],
                    "phone_number": "", "lastlogin": r[3], "joined_at": r[4],
                    "course_count": r[5], "src": "", "country": "CO",
                    "sign_in_count": "1", "unsubscribe_from_marketing_emails": "false",
                    "affiliate_code": "", "billing_address_line": "",
                    "billing_address_city": "", "billing_address_region": "",
                    "billing_address_zipcode": "", "billing_address_country": "",
                    "delivery_address_line": "", "delivery_address_city": "",
                    "delivery_address_region": "", "delivery_address_zipcode": "",
                    "delivery_address_country": "", "tags": "",
                    "affiliate_earnings": "0", "affiliate_sales": "0",
                }
                w.writerow(row)
        return str(path)
    return _make


@pytest.fixture
def mock_session():
    return MagicMock(spec_set=["get", "post", "headers"])


# --- load_users_from_csv ---

class TestLoadUsersFromCSV:
    def test_filters_by_cutoff_date(self, csv_file):
        path = csv_file([
            ("1", "Old User", "old@test.com", "2023-06-15", "2023-01-01", "2"),
            ("2", "New User", "new@test.com", "2025-03-01", "2025-01-01", "1"),
        ])
        users = load_users_from_csv([path], "2025-01-01")
        assert len(users) == 1
        assert "1" in users
        assert users["1"]["email"] == "old@test.com"

    def test_excludes_zero_courses(self, csv_file):
        path = csv_file([
            ("1", "No Courses", "none@test.com", "2023-06-15", "2023-01-01", "0"),
            ("2", "Has Courses", "some@test.com", "2023-06-15", "2023-01-01", "3"),
        ])
        users = load_users_from_csv([path], "2025-01-01")
        assert len(users) == 1
        assert "2" in users

    def test_excludes_empty_lastlogin(self, csv_file):
        path = csv_file([
            ("1", "No Login", "nologin@test.com", "", "2023-01-01", "2"),
        ])
        users = load_users_from_csv([path], "2025-01-01")
        assert len(users) == 0

    def test_deduplicates_across_files(self, csv_file, tmp_path):
        path1 = csv_file([
            ("1", "User One", "user@test.com", "2023-06-15", "2023-01-01", "2"),
        ])
        # Create a second file
        path2 = str(tmp_path / "User-test2.csv")
        import shutil
        shutil.copy(path1, path2)

        users = load_users_from_csv([path1, path2], "2025-01-01")
        assert len(users) == 1

    def test_multiple_files_different_users(self, csv_file, tmp_path):
        path1 = csv_file([
            ("1", "User One", "one@test.com", "2023-01-01", "2022-01-01", "1"),
        ])
        path2 = str(tmp_path / "User-test2.csv")
        with open(path1) as src, open(path2, "w") as dst:
            reader = csv.DictReader(src)
            writer = csv.DictWriter(dst, fieldnames=reader.fieldnames)
            writer.writeheader()
            writer.writerow({**next(reader), "userid": "2", "email": "two@test.com", "fullname": "User Two"})

        users = load_users_from_csv([path1, path2], "2025-01-01")
        assert len(users) == 2

    def test_cutoff_boundary(self, csv_file):
        """Users with lastlogin exactly on cutoff date are excluded."""
        path = csv_file([
            ("1", "Boundary", "boundary@test.com", "2025-01-01", "2024-01-01", "1"),
            ("2", "Day Before", "before@test.com", "2024-12-31", "2024-01-01", "1"),
        ])
        users = load_users_from_csv([path], "2025-01-01")
        assert len(users) == 1
        assert "2" in users


# --- Progress ---

class TestProgress:
    def test_load_empty(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        assert load_progress() == set()

    def test_save_and_load(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        save_progress({"1", "2", "3"})
        loaded = load_progress()
        assert loaded == {"1", "2", "3"}

    def test_resume_idempotent(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        save_progress({"1", "2"})
        save_progress({"1", "2", "3"})
        assert load_progress() == {"1", "2", "3"}


# --- API: get_user_courses ---

class TestGetUserCourses:
    def test_returns_active_courses(self, mock_session):
        mock_session.get.return_value = MagicMock(
            status_code=200,
            json=lambda: {
                "courses": [
                    {"course_id": 100, "course_name": "Active", "is_active_enrollment": True},
                    {"course_id": 200, "course_name": "Inactive", "is_active_enrollment": False},
                ]
            },
        )
        courses = get_user_courses(mock_session, "123", rate=1000)
        assert len(courses) == 1
        assert courses[0]["course_id"] == 100

    def test_user_not_found(self, mock_session):
        mock_session.get.return_value = MagicMock(status_code=404)
        assert get_user_courses(mock_session, "999", rate=1000) is None

    def test_no_courses(self, mock_session):
        mock_session.get.return_value = MagicMock(
            status_code=200,
            json=lambda: {"courses": []},
        )
        assert get_user_courses(mock_session, "123", rate=1000) == []

    def test_all_inactive(self, mock_session):
        mock_session.get.return_value = MagicMock(
            status_code=200,
            json=lambda: {
                "courses": [
                    {"course_id": 100, "is_active_enrollment": False},
                    {"course_id": 200, "is_active_enrollment": False},
                ]
            },
        )
        assert get_user_courses(mock_session, "123", rate=1000) == []


# --- API: unenroll_user ---

class TestUnenrollUser:
    def test_success(self, mock_session):
        mock_session.post.return_value = MagicMock(status_code=204)
        ok, detail = unenroll_user(mock_session, "123", 100, rate=1000)
        assert ok is True
        assert detail == "ok"
        mock_session.post.assert_called_once_with(
            f"{API_BASE}/unenroll",
            json={"user_id": 123, "course_id": 100},
        )

    def test_not_found(self, mock_session):
        mock_session.post.return_value = MagicMock(
            status_code=404,
            text='{"message":"Sorry, we couldn\'t enroll a user"}',
        )
        ok, detail = unenroll_user(mock_session, "123", 999, rate=1000)
        assert ok is False
        assert "404" in detail

    def test_server_error(self, mock_session):
        mock_session.post.return_value = MagicMock(
            status_code=500,
            text="Internal Server Error",
        )
        ok, detail = unenroll_user(mock_session, "123", 100, rate=1000)
        assert ok is False
        assert "500" in detail


# --- find_csv_files ---

class TestFindCSVFiles:
    def test_finds_user_csvs(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "User-abc-123.csv").touch()
        (tmp_path / "User-def-456.csv").touch()
        (tmp_path / "other.csv").touch()
        found = find_csv_files()
        assert len(found) == 2
        assert all("User-" in f for f in found)

    def test_no_csvs(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        assert find_csv_files() == []


API_BASE = "https://developers.teachable.com/v1"
