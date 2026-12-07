import { createApi, fetchBaseQuery } from '@reduxjs/toolkit/query/react';

import { API_BASE_URL } from '@/lib/api-config';
import { uploadImage } from '@/lib/uploadImage';

import type { RootState } from './index';
import type {
  Calendar,
  CalendarInput,
  ChatInput,
  ChatMessage,
  ChatResponse,
  Event,
  EventInput,
  PickedImage,
  User,
  UserInput,
} from './types';

// Routes come from the DRF DefaultRouter in djangobackend/backend_api/urls.py,
// which requires trailing slashes. List endpoints aren't paginated, so they
// return plain arrays.
type Update<T> = { id: number; changes: Partial<T> };

// Tag each item by id plus a LIST tag, so creates/deletes refetch lists and
// updates refetch only the lists/details that contain that item.
function provideList<T extends string>(type: T, items: { id: number }[] | undefined) {
  return items
    ? [...items.map(({ id }) => ({ type, id })), { type, id: 'LIST' as const }]
    : [{ type, id: 'LIST' as const }];
}

export const api = createApi({
  reducerPath: 'api',
  baseQuery: fetchBaseQuery({
    baseUrl: API_BASE_URL,
    // Send the Supabase access token so Django can verify who's calling.
    prepareHeaders: (headers, { getState }) => {
      const token = (getState() as RootState).auth.accessToken;
      if (token) {
        headers.set('Authorization', `Bearer ${token}`);
      }
      return headers;
    },
  }),
  tagTypes: ['User', 'Calendar', 'Event'],
  endpoints: (build) => ({
    // Users
    getUsers: build.query<User[], void>({
      query: () => 'users/',
      providesTags: (result) => provideList('User', result),
    }),
    getUser: build.query<User, number>({
      query: (id) => `users/${id}/`,
      providesTags: (_result, _error, id) => [{ type: 'User', id }],
    }),
    createUser: build.mutation<User, UserInput>({
      query: (body) => ({ url: 'users/', method: 'POST', body }),
      invalidatesTags: [{ type: 'User', id: 'LIST' }],
    }),
    updateUser: build.mutation<User, Update<UserInput>>({
      query: ({ id, changes }) => ({ url: `users/${id}/`, method: 'PATCH', body: changes }),
      invalidatesTags: (_result, _error, { id }) => [{ type: 'User', id }],
    }),
    deleteUser: build.mutation<void, number>({
      query: (id) => ({ url: `users/${id}/`, method: 'DELETE' }),
      invalidatesTags: (_result, _error, id) => [
        { type: 'User', id },
        { type: 'User', id: 'LIST' },
      ],
    }),

    // Calendars
    getCalendars: build.query<Calendar[], void>({
      query: () => 'calendars/',
      providesTags: (result) => provideList('Calendar', result),
    }),
    getCalendar: build.query<Calendar, number>({
      query: (id) => `calendars/${id}/`,
      providesTags: (_result, _error, id) => [{ type: 'Calendar', id }],
    }),
    createCalendar: build.mutation<Calendar, CalendarInput>({
      query: (body) => ({ url: 'calendars/', method: 'POST', body }),
      invalidatesTags: [{ type: 'Calendar', id: 'LIST' }],
    }),
    updateCalendar: build.mutation<Calendar, Update<CalendarInput>>({
      query: ({ id, changes }) => ({ url: `calendars/${id}/`, method: 'PATCH', body: changes }),
      invalidatesTags: (_result, _error, { id }) => [{ type: 'Calendar', id }],
    }),
    deleteCalendar: build.mutation<void, number>({
      query: (id) => ({ url: `calendars/${id}/`, method: 'DELETE' }),
      // Deleting a calendar cascades to its events on the server.
      invalidatesTags: (_result, _error, id) => [
        { type: 'Calendar', id },
        { type: 'Calendar', id: 'LIST' },
        { type: 'Event', id: 'LIST' },
      ],
    }),

    // Events
    getEvents: build.query<Event[], void>({
      query: () => 'events/',
      providesTags: (result) => provideList('Event', result),
    }),
    getEvent: build.query<Event, number>({
      query: (id) => `events/${id}/`,
      providesTags: (_result, _error, id) => [{ type: 'Event', id }],
    }),
    createEvent: build.mutation<Event, EventInput>({
      query: (body) => ({ url: 'events/', method: 'POST', body }),
      invalidatesTags: [{ type: 'Event', id: 'LIST' }],
    }),
    updateEvent: build.mutation<Event, Update<EventInput>>({
      query: ({ id, changes }) => ({ url: `events/${id}/`, method: 'PATCH', body: changes }),
      invalidatesTags: (_result, _error, { id }) => [{ type: 'Event', id }],
    }),
    deleteEvent: build.mutation<void, number>({
      query: (id) => ({ url: `events/${id}/`, method: 'DELETE' }),
      invalidatesTags: (_result, _error, id) => [
        { type: 'Event', id },
        { type: 'Event', id: 'LIST' },
      ],
    }),

    // Event image. Django validates it and stores it in Supabase Storage, then
    // returns the updated event (with image_url).
    uploadEventImage: build.mutation<Event, { id: number; image: PickedImage }>({
      // queryFn because the upload goes through expo-file-system (native) or
      // fetch + Blob (web) rather than fetchBaseQuery. See lib/uploadImage.
      queryFn: async ({ id, image }, { getState }) => {
        const token = (getState() as RootState).auth.accessToken;
        try {
          // fetchBaseQuery normalizes slashes for us; this bypasses it, so
          // join manually. EXPO_PUBLIC_API_URL may or may not end in "/".
          const url = `${API_BASE_URL.replace(/\/+$/, '')}/events/${id}/image/`;
          const { status, body } = await uploadImage(url, image, token);
          const data = body ? JSON.parse(body) : null;
          return status >= 200 && status < 300 ? { data: data as Event } : { error: { status, data } };
        } catch (error) {
          return { error: { status: 'CUSTOM_ERROR' as const, error: String(error) } };
        }
      },
      invalidatesTags: (_result, _error, { id }) => [{ type: 'Event', id }],
    }),
    deleteEventImage: build.mutation<Event, number>({
      query: (id) => ({ url: `events/${id}/image/`, method: 'DELETE' }),
      invalidatesTags: (_result, _error, id) => [{ type: 'Event', id }],
    }),

    // AI assistant chat. One running conversation per user, stored on the server.
    getChatHistory: build.query<ChatMessage[], void>({
      query: () => 'chat/',
    }),
    sendChatMessage: build.mutation<ChatResponse, ChatInput>({
      query: (body) => ({ url: 'chat/', method: 'POST', body }),
      // Append the saved exchange to the cached history instead of refetching it.
      async onQueryStarted(_input, { dispatch, queryFulfilled }) {
        try {
          const { data } = await queryFulfilled;
          dispatch(
            api.util.updateQueryData('getChatHistory', undefined, (messages) => {
              messages.push(data.user_message, data.reply);
            })
          );
        } catch {
          // The screen shows the error; nothing was saved on the server.
        }
      },
    }),
    clearChat: build.mutation<void, void>({
      query: () => ({ url: 'chat/', method: 'DELETE' }),
      async onQueryStarted(_input, { dispatch, queryFulfilled }) {
        try {
          await queryFulfilled;
          dispatch(api.util.updateQueryData('getChatHistory', undefined, () => []));
        } catch {}
      },
    }),
  }),
});

export const {
  useGetUsersQuery,
  useGetUserQuery,
  useCreateUserMutation,
  useUpdateUserMutation,
  useDeleteUserMutation,
  useGetCalendarsQuery,
  useGetCalendarQuery,
  useCreateCalendarMutation,
  useUpdateCalendarMutation,
  useDeleteCalendarMutation,
  useGetEventsQuery,
  useGetEventQuery,
  useCreateEventMutation,
  useUpdateEventMutation,
  useDeleteEventMutation,
  useUploadEventImageMutation,
  useDeleteEventImageMutation,
  useGetChatHistoryQuery,
  useSendChatMessageMutation,
  useClearChatMutation,
} = api;
