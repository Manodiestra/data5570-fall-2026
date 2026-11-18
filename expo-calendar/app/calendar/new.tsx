import { router } from 'expo-router';
import { Alert } from 'react-native';

import { CalendarForm, type CalendarFormValues } from '@/components/calendar/CalendarForm';
import { useCreateCalendarMutation } from '@/store/api';

export default function NewCalendarScreen() {
  const [createCalendar, { isLoading }] = useCreateCalendarMutation();

  async function handleSubmit(values: CalendarFormValues) {
    try {
      await createCalendar({
        name: values.name,
        color: values.color || undefined,
        description: values.description || undefined,
      }).unwrap();
      router.back();
    } catch {
      Alert.alert('Could not create calendar', 'Please try again.');
    }
  }

  return (
    <CalendarForm submitLabel="Create Calendar" isSubmitting={isLoading} onSubmit={handleSubmit} />
  );
}
