import * as React from 'react';
import { Controller, useForm } from 'react-hook-form';
import * as ImagePicker from 'expo-image-picker';
import { Image } from 'expo-image';
import { Alert, ScrollView, View } from 'react-native';

import { Button } from '@/components/nativewindui/Button';
import { DatePicker } from '@/components/nativewindui/DatePicker';
import { Picker, PickerItem } from '@/components/nativewindui/Picker';
import { Text } from '@/components/nativewindui/Text';
import { TextField } from '@/components/nativewindui/TextField';
import { Toggle } from '@/components/nativewindui/Toggle';
import { useColorScheme } from '@/lib/useColorScheme';
import { useGetCalendarsQuery } from '@/store/api';
import type { EventStatus, PickedImage } from '@/store/types';

export type EventFormValues = {
  summary: string;
  location: string;
  description: string;
  calendar: number | null;
  status: EventStatus;
  is_all_day: boolean;
  dtstart: Date;
  dtend: Date;
  // The picture shown in the form: an existing event's image_url, a newly
  // picked local file, or null for none. Screens compare it to the saved
  // event to decide whether to upload or delete.
  image: PickedImage | null;
};

const STATUS_OPTIONS: EventStatus[] = ['CONFIRMED', 'TENTATIVE', 'CANCELLED'];

interface EventFormProps {
  defaultValues?: Partial<EventFormValues>;
  submitLabel: string;
  isSubmitting?: boolean;
  onSubmit: (values: EventFormValues) => void | Promise<void>;
}

export function EventForm({ defaultValues, submitLabel, isSubmitting, onSubmit }: EventFormProps) {
  const { colors } = useColorScheme();
  const { data: calendars = [] } = useGetCalendarsQuery();

  const {
    control,
    handleSubmit,
    watch,
    getValues,
    setValue,
    formState: { errors },
  } = useForm<EventFormValues>({
    defaultValues: {
      summary: '',
      location: '',
      description: '',
      calendar: calendars[0]?.id ?? null,
      status: 'CONFIRMED',
      is_all_day: false,
      dtstart: new Date(),
      dtend: new Date(Date.now() + 60 * 60 * 1000),
      image: null,
      ...defaultValues,
    },
  });

  // Calendars load asynchronously, so pick a default once they arrive if the
  // caller didn't already specify one (i.e. this is a fresh "new event" form).
  React.useEffect(() => {
    if (!defaultValues?.calendar && calendars.length > 0 && getValues('calendar') == null) {
      setValue('calendar', calendars[0].id);
    }
  }, [calendars, defaultValues?.calendar, getValues, setValue]);

  const isAllDay = watch('is_all_day');

  async function pickImage(onChange: (image: PickedImage) => void) {
    // Web and iOS need no permission for the library picker; Android's system
    // picker doesn't either.
    const result = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ['images'],
      quality: 0.7, // keeps uploads well under the 5 MB server limit
    });
    if (result.canceled) return;
    const asset = result.assets[0];
    onChange({ uri: asset.uri, mimeType: asset.mimeType, fileName: asset.fileName });
  }

  return (
    <ScrollView
      className="flex-1 bg-background"
      contentContainerClassName="gap-4 p-4"
      keyboardShouldPersistTaps="handled">
      <Controller
        control={control}
        name="summary"
        rules={{ required: 'Title is required' }}
        render={({ field }) => (
          <TextField
            label="Title"
            placeholder="Event title"
            value={field.value}
            onChangeText={field.onChange}
            onBlur={field.onBlur}
            error={errors.summary?.message}
          />
        )}
      />

      <View className="gap-1.5">
        <Text variant="subhead" color="secondary">
          Calendar
        </Text>
        <Controller
          control={control}
          name="calendar"
          rules={{ required: true }}
          render={({ field }) => (
            <Picker
              selectedValue={field.value ?? undefined}
              onValueChange={(itemValue) => field.onChange(itemValue)}>
              {calendars.map((calendar) => (
                <PickerItem
                  key={calendar.id}
                  label={calendar.name}
                  value={calendar.id}
                  color={colors.foreground}
                  style={{ backgroundColor: colors.root }}
                />
              ))}
            </Picker>
          )}
        />
        {calendars.length === 0 && (
          <Text variant="footnote" color="tertiary">
            No calendars yet — create one from the drawer before adding events.
          </Text>
        )}
      </View>

      <View className="flex-row items-center justify-between">
        <Text>All day</Text>
        <Controller
          control={control}
          name="is_all_day"
          render={({ field }) => <Toggle value={field.value} onValueChange={field.onChange} />}
        />
      </View>

      <View className="gap-1.5">
        <Text variant="subhead" color="secondary">
          Starts
        </Text>
        <Controller
          control={control}
          name="dtstart"
          rules={{ required: true }}
          render={({ field }) => (
            <DatePicker
              mode={isAllDay ? 'date' : 'datetime'}
              value={field.value}
              onValueChange={(_event, date) => date && field.onChange(date)}
            />
          )}
        />
      </View>

      <View className="gap-1.5">
        <Text variant="subhead" color="secondary">
          Ends
        </Text>
        <Controller
          control={control}
          name="dtend"
          rules={{ required: true }}
          render={({ field }) => (
            <DatePicker
              mode={isAllDay ? 'date' : 'datetime'}
              value={field.value}
              onValueChange={(_event, date) => date && field.onChange(date)}
            />
          )}
        />
      </View>

      <Controller
        control={control}
        name="location"
        render={({ field }) => (
          <TextField
            label="Location"
            placeholder="Optional"
            value={field.value}
            onChangeText={field.onChange}
            onBlur={field.onBlur}
          />
        )}
      />

      <Controller
        control={control}
        name="description"
        render={({ field }) => (
          <TextField
            label="Description"
            placeholder="Optional"
            value={field.value}
            onChangeText={field.onChange}
            onBlur={field.onBlur}
            multiline
            numberOfLines={4}
            className="min-h-24"
          />
        )}
      />

      <View className="gap-1.5">
        <Text variant="subhead" color="secondary">
          Status
        </Text>
        <Controller
          control={control}
          name="status"
          render={({ field }) => (
            <Picker selectedValue={field.value} onValueChange={field.onChange}>
              {STATUS_OPTIONS.map((status) => (
                <PickerItem
                  key={status}
                  label={status}
                  value={status}
                  color={colors.foreground}
                  style={{ backgroundColor: colors.root }}
                />
              ))}
            </Picker>
          )}
        />
      </View>

      <Controller
        control={control}
        name="image"
        render={({ field }) => (
          <View className="gap-1.5">
            <Text variant="subhead" color="secondary">
              Image
            </Text>
            {field.value && (
              <Image
                source={{ uri: field.value.uri }}
                contentFit="cover"
                style={{ width: '100%', aspectRatio: 16 / 9, borderRadius: 12 }}
              />
            )}
            <View className="flex-row gap-3">
              <Button variant="secondary" className="flex-1" onPress={() => pickImage(field.onChange)}>
                <Text>{field.value ? 'Change image' : 'Add image'}</Text>
              </Button>
              {field.value && (
                <Button variant="secondary" className="flex-1" onPress={() => field.onChange(null)}>
                  <Text style={{ color: colors.destructive }}>Remove</Text>
                </Button>
              )}
            </View>
          </View>
        )}
      />

      <Button onPress={handleSubmit(onSubmit)} disabled={isSubmitting || calendars.length === 0}>
        <Text>{isSubmitting ? 'Saving…' : submitLabel}</Text>
      </Button>
    </ScrollView>
  );
}
