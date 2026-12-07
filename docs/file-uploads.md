# File uploads: event images

Users can attach one image to a calendar event. It is chosen in the event
form and shown on the event details screen. This is the smallest complete
example of file uploads across all three tiers of the app.

## The idea in one picture

```
Expo app (EAS)                 Django (Render)                Supabase
──────────────                 ───────────────                ────────
pick image  ──multipart POST──▶ check login + ownership
 (expo-image-picker)            check type / size / is-an-image
                                upload with SECRET key ───────▶ Storage bucket
                                save path on Event row ───────▶ Postgres
show image  ◀── image_url ───── event JSON includes URL
   │
   └────────── GET image directly (public bucket URL) ────────▶ Storage
```

**Files go to object storage; the database stores only a pointer.** Postgres
holds the *path* (`Event.image_path`), never the bytes.

## Why these choices

| Decision | Reason |
| --- | --- |
| Supabase Storage, not Render's disk | Render's filesystem is wiped on every deploy and isn't shared between instances. Supabase is already our database and auth provider. |
| Upload *through* Django | Django already knows who the user is and which events they own. One place to validate (JPEG/PNG/WebP/GIF, ≤ 5 MB, must really decode as an image) before anything is stored. |
| Secret key lives only in Django | `SUPABASE_SECRET_KEY` can write to any bucket. It is a Render env var and never ships in the Expo bundle (anything `EXPO_PUBLIC_*` is visible to every user). |
| Public bucket for reads | The app displays the image with a plain `<Image source={{uri}}>`, no signed URLs. Trade-off: anyone with the link can view it. The path contains a random UUID, so it can't be guessed. Private data would need a private bucket and signed URLs. |
| Store `image_path`, expose `image_url` | The URL is derived, so changing buckets or domains needs no data migration. |
| Replace/delete cleans up the old file | Otherwise storage accumulates orphans. Cleanup is best-effort: a failure doesn't fail the request. |

## Backend (Django)

- **Model**: `Event.image_path` (nullable string) and migration `0004`.
- **`backend_api/storage.py`**: the only code that talks to Supabase Storage.
  `upload`, `delete`, `public_url`; creates the bucket on first use.
  Files are stored as `<user id>/<event id>/<random>.<ext>`.
- **Endpoint** `POST /api/events/<id>/image/` (multipart, field `image`) sets
  or replaces the image; `DELETE` removes it. Both return the updated event.
  `get_object()` only finds the caller's own events, so other users get 404.
- **Serializer**: `image_url` is read-only, so clients can't write
  `image_path` through the normal event create/update.
- **Errors**: invalid file → 400; storage unavailable or not configured → 503.

## Frontend (Expo)

- **Picking**: `expo-image-picker` in `EventForm`. The form value `image` is
  one of: the existing `image_url`, a newly picked local file, or `null`.
- **Saving is two requests**: save the event as JSON, then upload the image.
  Multipart and JSON are different content types, so they stay separate
  endpoints. The screens decide what to do by comparing form vs. saved event:
  new file → upload, cleared → delete, unchanged → nothing.
- **Reading and sending the file** uses
  [`expo-file-system`](https://docs.expo.dev/versions/latest/sdk/filesystem/)'s
  `File.upload()` on iOS/Android: `new File(uri).upload(url, { uploadType:
  UploadType.MULTIPART, fieldName: 'image', headers })`. The native side
  streams the file from disk, so a large photo is never loaded into JavaScript
  memory. It resolves even for 4xx/5xx responses, so the code checks `status`.
- **Web is the exception**: `expo-file-system` has no web implementation, so
  the browser path fetches the picker's `blob:` URL back into a `Blob` and
  posts it with `fetch` + `FormData`. Metro picks the right file by platform:
  `lib/uploadImage.ts` (native) vs `lib/uploadImage.web.ts`. `store/api.ts`
  calls `uploadImage()` and doesn't care which one it got.
- **Displaying**: `expo-image` renders `image_url` in the form and on the
  event details screen.

## Setup

1. Supabase → Project Settings → API Keys → copy the **secret** key.
2. Set `SUPABASE_SECRET_KEY` locally in `djangobackend/.env` and on the
   Render service. (No bucket setup needed: `event-images` is created on
   first upload.)
3. Run migrations (`build.sh` does this on Render).

## Discussion questions for students

- What would break if the Expo app uploaded with the secret key directly?
- Why store a path rather than the full URL, or the file in the database?
- How would you make images private? (Private bucket + signed URLs.)
- What if the upload fails after the event saved? (We keep the event and tell the user.)
