import { router, useLocalSearchParams } from 'expo-router';
import { Alert, View } from 'react-native';

import { CalendarForm, type CalendarFormValues } from '@/components/calendar/CalendarForm';
import { ActivityIndicator } from '@/components/nativewindui/ActivityIndicator';
import { Text } from '@/components/nativewindui/Text';
import { useGetCalendarQuery, useUpdateCalendarMutation } from '@/store/api';

export default function EditCalendarScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const calendarId = Number(id);
  const { data: calendar, isLoading } = useGetCalendarQuery(calendarId);
  const [updateCalendar, { isLoading: isSaving }] = useUpdateCalendarMutation();

  async function handleSubmit(values: CalendarFormValues) {
    try {
      await updateCalendar({
        id: calendarId,
        changes: {
          name: values.name,
          // null (not undefined) so clearing a field actually clears it on
          // the server; undefined keys are dropped from the JSON body.
          color: values.color || null,
          description: values.description || null,
        },
      }).unwrap();
      router.back();
    } catch {
      Alert.alert('Could not save calendar', 'Please try again.');
    }
  }

  if (isLoading) {
    return (
      <View className="flex-1 items-center justify-center bg-background">
        <ActivityIndicator />
      </View>
    );
  }

  if (!calendar) {
    return (
      <View className="flex-1 items-center justify-center bg-background">
        <Text color="tertiary">Calendar not found.</Text>
      </View>
    );
  }

  return (
    <CalendarForm
      submitLabel="Save Changes"
      isSubmitting={isSaving}
      defaultValues={{
        name: calendar.name,
        color: calendar.color ?? '',
        description: calendar.description ?? '',
      }}
      onSubmit={handleSubmit}
    />
  );
}
