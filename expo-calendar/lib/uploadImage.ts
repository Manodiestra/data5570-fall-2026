// Native (iOS/Android) upload using expo-file-system's File.upload(), which
// streams the file from disk in native code instead of loading it into JS.
// Web can't do this (see uploadImage.web.ts), so Metro picks that file there.
import { File, UploadType } from 'expo-file-system';

import type { PickedImage } from '@/store/types';

export type UploadResponse = { status: number; body: string };

export async function uploadImage(
  url: string,
  image: PickedImage,
  token: string | null
): Promise<UploadResponse> {
  const file = new File(image.uri);
  // Unlike a thrown error, the promise resolves for 4xx/5xx too, so the
  // caller must check `status`.
  const { status, body } = await file.upload(url, {
    httpMethod: 'POST',
    uploadType: UploadType.MULTIPART,
    fieldName: 'image', // the field name Django's EventImageSerializer expects
    mimeType: image.mimeType ?? undefined,
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  return { status, body };
}
