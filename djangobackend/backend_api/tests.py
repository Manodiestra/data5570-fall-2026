import io
import time
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo
from types import SimpleNamespace
from unittest import mock

import jwt
from PIL import Image
from cryptography.hazmat.primitives.asymmetric import ec
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from . import chat, storage
from .models import Calendar, ChatMessage, Event, User

# Stand-in for the Supabase project's signing key. The JWKS client is patched
# to return its public half, so tokens are verified for real but offline.
PRIVATE_KEY = ec.generate_private_key(ec.SECP256R1())
OTHER_KEY = ec.generate_private_key(ec.SECP256R1())


def make_token(sub=None, email="user@example.com", key=PRIVATE_KEY, **overrides):
    now = int(time.time())
    claims = {
        "sub": str(sub or uuid.uuid4()),
        "email": email,
        "aud": "authenticated",
        "iss": f"{settings.SUPABASE_URL}/auth/v1",
        "role": "authenticated",
        "iat": now,
        "exp": now + 3600,
        **overrides,
    }
    return jwt.encode(claims, key, algorithm="ES256", headers={"kid": "test"})


class SupabaseAuthTestCase(TestCase):
    def setUp(self):
        fake_jwks = SimpleNamespace(
            get_signing_key_from_jwt=lambda token: SimpleNamespace(key=PRIVATE_KEY.public_key())
        )
        patcher = mock.patch("backend_api.authentication._jwks_client", fake_jwks)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = APIClient()

    def authenticate(self, token):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")


class AuthenticationTests(SupabaseAuthTestCase):
    def test_no_token_is_401(self):
        self.assertEqual(self.client.get("/api/calendars/").status_code, 401)

    def test_valid_token_creates_user_once(self):
        sub = uuid.uuid4()
        self.authenticate(make_token(sub=sub, email="new@example.com"))
        self.assertEqual(self.client.get("/api/calendars/").status_code, 200)
        self.assertEqual(self.client.get("/api/calendars/").status_code, 200)

        user = User.objects.get(supabase_id=sub)
        self.assertEqual(user.email, "new@example.com")
        self.assertFalse(user.has_usable_password())
        self.assertEqual(User.objects.count(), 1)

    def test_rejects_bad_tokens(self):
        bad_tokens = {
            "wrong key": make_token(key=OTHER_KEY),
            "expired": make_token(exp=int(time.time()) - 3600),
            "wrong audience": make_token(aud="anon"),
            "wrong issuer": make_token(iss="https://evil.supabase.co/auth/v1"),
            "garbage": "not-a-jwt",
        }
        for name, token in bad_tokens.items():
            with self.subTest(name):
                self.authenticate(token)
                self.assertEqual(self.client.get("/api/calendars/").status_code, 401)
        self.assertEqual(User.objects.count(), 0)

    def test_does_not_take_over_existing_account_by_email(self):
        User.objects.create_superuser(email="admin@example.com", password="pw", display_name="A")
        self.authenticate(make_token(email="admin@example.com"))
        self.assertEqual(self.client.get("/api/calendars/").status_code, 401)
        self.assertIsNone(User.objects.get(email="admin@example.com").supabase_id)

    def test_me(self):
        self.authenticate(make_token(email="me@example.com"))
        response = self.client.get("/api/users/me/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["email"], "me@example.com")

        response = self.client.patch("/api/users/me/", {"display_name": "Me"}, format="json")
        self.assertEqual(response.json()["display_name"], "Me")


class OwnershipTests(SupabaseAuthTestCase):
    def setUp(self):
        super().setUp()
        self.alice_token = make_token(email="alice@example.com")
        self.bob_token = make_token(email="bob@example.com")

        self.authenticate(self.bob_token)
        bob_calendar = self.client.post("/api/calendars/", {"name": "Bob's"}, format="json")
        self.bob_calendar_id = bob_calendar.json()["id"]
        self.bob_event_id = self.client.post(
            "/api/events/",
            {"calendar": self.bob_calendar_id, "summary": "Secret", "dtstart": "2026-11-12T10:00:00Z"},
            format="json",
        ).json()["id"]

        self.authenticate(self.alice_token)

    def test_create_sets_owner_and_organizer(self):
        calendar_id = self.client.post("/api/calendars/", {"name": "Mine"}, format="json").json()["id"]
        alice = User.objects.get(email="alice@example.com")
        self.assertEqual(Calendar.objects.get(pk=calendar_id).owner, alice)

        event_id = self.client.post(
            "/api/events/",
            {"calendar": calendar_id, "summary": "Lunch", "dtstart": "2026-11-12T12:00:00Z"},
            format="json",
        ).json()["id"]
        self.assertEqual(Event.objects.get(pk=event_id).organizer, alice)

    def test_cannot_see_other_users_data(self):
        self.assertEqual(self.client.get("/api/calendars/").json(), [])
        self.assertEqual(self.client.get("/api/events/").json(), [])
        self.assertEqual(self.client.get(f"/api/calendars/{self.bob_calendar_id}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/events/{self.bob_event_id}/").status_code, 404)
        self.assertEqual(len(self.client.get("/api/users/").json()), 1)

    def test_cannot_modify_other_users_data(self):
        self.assertEqual(
            self.client.patch(
                f"/api/events/{self.bob_event_id}/", {"summary": "Hacked"}, format="json"
            ).status_code,
            404,
        )
        self.assertEqual(self.client.delete(f"/api/calendars/{self.bob_calendar_id}/").status_code, 404)
        self.assertEqual(Event.objects.get(pk=self.bob_event_id).summary, "Secret")

    def test_cannot_add_event_to_other_users_calendar(self):
        response = self.client.post(
            "/api/events/",
            {"calendar": self.bob_calendar_id, "summary": "Spam", "dtstart": "2026-11-12T10:00:00Z"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

        my_calendar = self.client.post("/api/calendars/", {"name": "Mine"}, format="json").json()["id"]
        my_event = self.client.post(
            "/api/events/",
            {"calendar": my_calendar, "summary": "Mine", "dtstart": "2026-11-12T10:00:00Z"},
            format="json",
        ).json()["id"]
        response = self.client.patch(
            f"/api/events/{my_event}/", {"calendar": self.bob_calendar_id}, format="json"
        )
        self.assertEqual(response.status_code, 400)


class ChatToolTests(TestCase):
    """The read-only tools Gemini calls, run directly (no API calls)."""

    def setUp(self):
        self.tz = ZoneInfo("America/Denver")
        self.alice = User.objects.create_user(email="alice@example.com", display_name="Alice")
        self.bob = User.objects.create_user(email="bob@example.com", display_name="Bob")
        self.work = Calendar.objects.create(owner=self.alice, name="Work")
        self.home = Calendar.objects.create(owner=self.alice, name="Home")
        bobs = Calendar.objects.create(owner=self.bob, name="Bob's")

        def at(day, hour):
            return datetime(2026, 12, day, hour, tzinfo=self.tz)

        def event(calendar, summary, start, end=None, **extra):
            return Event.objects.create(
                calendar=calendar, summary=summary, dtstart=start, dtend=end, **extra
            )

        self.standup = event(self.work, "Standup", at(8, 9), at(8, 10))
        self.dentist = event(self.home, "Dentist", at(10, 15), at(10, 16), location="Main St")
        self.later = event(self.work, "Review", at(20, 9), at(20, 10))
        self.weekly = event(
            self.work, "1:1", datetime(2026, 11, 3, 14, tzinfo=self.tz), rrule="FREQ=WEEKLY"
        )
        self.reminder = event(self.home, "Call mom", at(9, 18))  # no dtend
        event(bobs, "Bob's secret", at(9, 12), at(9, 13))

    def summaries(self, result):
        return [e["summary"] for e in result["events"]]

    def test_list_calendars_only_own(self):
        names = [c["name"] for c in chat.list_calendars(self.alice)["calendars"]]
        self.assertEqual(names, ["Home", "Work"])

    def test_list_events_in_week(self):
        # A bare end date includes that whole day.
        result = chat.list_events(self.alice, self.tz, start="2026-12-07", end="2026-12-13")
        self.assertEqual(self.summaries(result), ["1:1", "Standup", "Call mom", "Dentist"])
        self.assertEqual(result["events"][1]["start"], "2026-12-08T09:00-07:00")
        self.assertFalse(result["truncated"])

    def test_list_events_never_returns_other_users_events(self):
        result = chat.list_events(self.alice, self.tz, start="2026-12-01", end="2026-12-31")
        self.assertNotIn("Bob's secret", self.summaries(result))

    def test_list_events_filters(self):
        result = chat.list_events(
            self.alice, self.tz, start="2026-12-01", end="2026-12-31", calendar_id=self.home.id
        )
        self.assertEqual(self.summaries(result), ["Call mom", "Dentist"])
        result = chat.list_events(
            self.alice, self.tz, start="2026-12-01", end="2026-12-31", search="main st"
        )
        self.assertEqual(self.summaries(result), ["Dentist"])

    def test_list_events_includes_event_in_progress(self):
        result = chat.list_events(
            self.alice, self.tz, start="2026-12-08T09:30", end="2026-12-08T11:00"
        )
        self.assertIn("Standup", self.summaries(result))

    def test_list_events_limit(self):
        result = chat.list_events(
            self.alice, self.tz, start="2026-12-01", end="2026-12-31", limit=2
        )
        self.assertEqual(len(result["events"]), 2)
        self.assertTrue(result["truncated"])

    def test_bad_arguments_become_tool_errors(self):
        result = chat.call_tool(self.alice, self.tz, "list_events", {"start": "next tuesday"})
        self.assertIn("error", result)
        result = chat.call_tool(
            self.alice, self.tz, "list_events", {"start": "2026-12-10", "end": "2026-12-01"}
        )
        self.assertIn("error", result)

    def test_get_event_only_own(self):
        self.assertEqual(chat.get_event(self.alice, self.tz, self.dentist.id)["location"], "Main St")
        other = Event.objects.get(summary="Bob's secret")
        self.assertIn("error", chat.get_event(self.alice, self.tz, other.id))

    def test_resolve_timezone(self):
        self.assertEqual(chat.resolve_timezone("Not/AZone", "Europe/Paris").key, "Europe/Paris")
        self.assertEqual(chat.resolve_timezone(None, "").key, "UTC")


class ChatViewTests(SupabaseAuthTestCase):
    def setUp(self):
        super().setUp()
        self.authenticate(make_token(email="chatter@example.com"))

    def test_requires_authentication(self):
        self.client.credentials()
        self.assertEqual(self.client.get("/api/chat/").status_code, 401)
        self.assertEqual(self.client.post("/api/chat/", {"message": "hi"}).status_code, 401)

    @override_settings(GEMINI_API_KEY="")
    def test_unconfigured_is_503_and_saves_nothing(self):
        response = self.client.post("/api/chat/", {"message": "hi"}, format="json")
        self.assertEqual(response.status_code, 503)
        self.assertFalse(ChatMessage.objects.exists())

    def test_conversation_round_trip(self):
        with mock.patch("backend_api.chat.run_chat", return_value="Hello!") as run_chat:
            response = self.client.post(
                "/api/chat/", {"message": "hi", "timezone": "America/Denver"}, format="json"
            )
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json()["reply"]["content"], "Hello!")
            self.assertEqual(run_chat.call_args.args[3].key, "America/Denver")

            # The second message gets the first exchange as history.
            self.client.post("/api/chat/", {"message": "again"}, format="json")
            history = run_chat.call_args.args[2]
            self.assertEqual([m.content for m in history], ["hi", "Hello!"])

        messages = self.client.get("/api/chat/").json()
        self.assertEqual([m["role"] for m in messages], ["user", "model", "user", "model"])

        self.assertEqual(self.client.delete("/api/chat/").status_code, 204)
        self.assertEqual(self.client.get("/api/chat/").json(), [])

    def test_history_is_per_user(self):
        with mock.patch("backend_api.chat.run_chat", return_value="Hi"):
            self.client.post("/api/chat/", {"message": "mine"}, format="json")
        self.authenticate(make_token(email="other@example.com"))
        self.assertEqual(self.client.get("/api/chat/").json(), [])


def _make_png():
    buffer = io.BytesIO()
    Image.new("RGB", (1, 1)).save(buffer, format="PNG")
    return buffer.getvalue()


PNG = _make_png()


class EventImageTests(SupabaseAuthTestCase):
    def setUp(self):
        super().setUp()
        self.owner = User.objects.create_user(email="o@example.com", supabase_id=uuid.uuid4(), display_name="o")
        cal = Calendar.objects.create(owner=self.owner, name="c")
        self.event = Event.objects.create(calendar=cal, summary="e", dtstart=datetime(2026, 1, 1, tzinfo=ZoneInfo("UTC")))
        self.authenticate(make_token(sub=self.owner.supabase_id, email=self.owner.email))
        self.url = f"/api/events/{self.event.pk}/image/"

    def upload(self, name="a.png", data=PNG, content_type="image/png"):
        return self.client.post(
            self.url, {"image": SimpleUploadedFile(name, data, content_type=content_type)}, format="multipart"
        )

    def test_upload_sets_image_url_and_replaces_old_file(self):
        with mock.patch.object(storage, "upload", side_effect=["1/1/a.png", "1/1/b.png"]) as up, \
                mock.patch.object(storage, "delete") as delete:
            first = self.upload()
            self.assertEqual(first.status_code, 200)
            self.assertEqual(first.data["image_url"], storage.public_url("1/1/a.png"))
            self.upload()
            delete.assert_called_once_with("1/1/a.png")
        self.assertEqual(up.call_count, 2)

    def test_delete_clears_image(self):
        self.event.image_path = "1/1/a.png"
        self.event.save()
        with mock.patch.object(storage, "delete") as delete:
            response = self.client.delete(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data["image_url"])
        delete.assert_called_once_with("1/1/a.png")

    def test_rejects_non_images_and_wrong_types(self):
        with mock.patch.object(storage, "upload") as up:
            self.assertEqual(self.upload("a.png", b"not an image").status_code, 400)
            self.assertEqual(self.upload("a.svg", PNG, "image/svg+xml").status_code, 400)
        up.assert_not_called()

    def test_storage_failure_is_503(self):
        with mock.patch.object(storage, "upload", side_effect=storage.StorageError("nope")):
            self.assertEqual(self.upload().status_code, 503)

    def test_other_users_event_404s(self):
        self.authenticate(make_token(email="other@example.com"))
        with mock.patch.object(storage, "upload") as up:
            self.assertEqual(self.upload().status_code, 404)
        up.assert_not_called()

    def test_image_path_not_writable_through_event_update(self):
        self.client.patch(f"/api/events/{self.event.pk}/", {"image_path": "x/y.png"}, format="json")
        self.event.refresh_from_db()
        self.assertIsNone(self.event.image_path)
