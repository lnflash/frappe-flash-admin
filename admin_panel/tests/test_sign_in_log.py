"""The sign-in log holds names as plain text."""

import importlib.util
import sys
import types
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1]
REAL_USERS = {"o'brien@example.com"}


@pytest.fixture
def sign_in_log(monkeypatch):
	fake = types.ModuleType("frappe")
	fake.db = types.SimpleNamespace(exists=lambda doctype, name: doctype == "User" and name in REAL_USERS)
	monkeypatch.setitem(sys.modules, "frappe", fake)
	spec = importlib.util.spec_from_file_location("sign_in_log_under_test", APP / "api" / "sign_in_log.py")
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


class Row(dict):
	def set(self, field, value):
		self[field] = value


@pytest.mark.parametrize(
	"typed",
	[
		"staff@example.com",
		"first.last+erp@example.co.uk",
		"Administrator",
		"José Núñez",
		"flash_sa@getflash.io",
		"support-lookup-bridge@getflash.io",
	],
)
def test_ordinary_names_are_kept(typed, sign_in_log):
	row = Row(user=typed, full_name=typed)
	sign_in_log.plain_names(row)
	assert row == {"user": typed, "full_name": typed}


@pytest.mark.parametrize(
	"typed",
	[
		"<img src=x onerror=alert(1)>",
		"<svg/onload=alert(1)",
		'"><script>alert(1)</script>',
		"a@example.com' onmouseover='alert(1)",
		"&lt;b&gt;",
		"javascript:alert(1)",
		"{{ 7*7 }}",
		"`x`",
	],
)
def test_markup_is_dropped_from_both_names(typed, sign_in_log):
	row = Row(user=typed, full_name=typed)
	sign_in_log.plain_names(row)
	for field in ("user", "full_name"):
		assert row[field]
		assert not set(row[field]) & set("<>\"'&=/():;{}`\\")


def test_a_name_of_only_markup_and_a_very_long_one(sign_in_log):
	row = Row(user="<>", full_name="a" * 5000)
	sign_in_log.plain_names(row)
	assert row == {"user": "invalid name", "full_name": "a" * 140}


def test_a_real_user_keeps_their_own_name(sign_in_log):
	row = Row(user="o'brien@example.com", full_name="Miles O'Brien (Ops)")
	sign_in_log.plain_names(row)
	assert row == {"user": "o'brien@example.com", "full_name": "Miles O'Brien (Ops)"}


def test_rows_without_a_name_are_left_alone(sign_in_log):
	row = Row(user=None, subject="<b>kept</b>")
	sign_in_log.plain_names(row)
	assert row == {"user": None, "subject": "<b>kept</b>"}


def test_the_hook_is_registered():
	namespace = {}
	exec((APP / "hooks.py").read_text(), namespace)
	assert namespace["doc_events"]["Activity Log"] == {"validate": "admin_panel.api.sign_in_log.plain_names"}
