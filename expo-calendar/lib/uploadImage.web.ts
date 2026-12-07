// Web upload. expo-file-system has no web implementation, so use the
// browser's own fetch + FormData. The picker returns a blob:/data: URI, which
// is fetched back into a Blob.
import type { PickedImage } from '@/store/types';

import type { UploadResponse } from './uploadImage';

export async function uploadImage(
  url: string,
  image: PickedImage,
  token: string | null
): Promise<UploadResponse> {
  const form = new FormData();
  form.append('image', await (await fetch(image.uri)).blob(), image.fileName || 'event-image.jpg');
  const response = await fetch(url, {
    method: 'POST',
    // No Content-Type: the browser adds the multipart boundary itself.
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    body: form,
  });
  return { status: response.status, body: await response.text() };
}
