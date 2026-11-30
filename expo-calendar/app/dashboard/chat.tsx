import { useHeaderHeight } from 'expo-router/react-navigation';
import * as React from 'react';
import {
  FlatList,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  TextInput,
  View,
  type NativeSyntheticEvent,
  type TextInputKeyPressEventData,
} from 'react-native';

import { ActivityIndicator } from '@/components/nativewindui/ActivityIndicator';
import { Icon } from '@/components/nativewindui/Icon';
import { Text } from '@/components/nativewindui/Text';
import { useColorScheme } from '@/lib/useColorScheme';
import { useGetChatHistoryQuery, useSendChatMessageMutation } from '@/store/api';
import type { ChatMessage } from '@/store/types';

const SUGGESTIONS = [
  'What events do I have next week?',
  "What's on my calendar today?",
  'When is my next free afternoon this week?',
];

// Sent with each message so the assistant reads "today" in the device's zone.
const DEVICE_TIMEZONE = Intl.DateTimeFormat().resolvedOptions().timeZone;

export default function ChatScreen() {
  const { colors } = useColorScheme();
  const headerHeight = useHeaderHeight();
  const { data: messages = [], isLoading: historyLoading } = useGetChatHistoryQuery();
  const [sendMessage, { isLoading: isSending }] = useSendChatMessageMutation();
  const [draft, setDraft] = React.useState('');
  // Shown in the list while waiting for the reply, then replaced by the saved copy.
  const [pending, setPending] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);

  async function send(text: string) {
    const message = text.trim();
    if (!message || isSending) return;
    setDraft('');
    setError(null);
    setPending(message);
    try {
      await sendMessage({ message, timezone: DEVICE_TIMEZONE }).unwrap();
    } catch (err) {
      setError(errorMessage(err));
      setDraft(message); // Let the user retry without retyping.
    } finally {
      setPending(null);
    }
  }

  // Web: Enter sends, Shift+Enter adds a new line.
  function handleKeyPress(event: NativeSyntheticEvent<TextInputKeyPressEventData>) {
    const native = event.nativeEvent as TextInputKeyPressEventData & { shiftKey?: boolean };
    if (Platform.OS === 'web' && native.key === 'Enter' && !native.shiftKey) {
      event.preventDefault();
      send(draft);
    }
  }

  // The list is inverted so it starts at, and stays pinned to, the newest message.
  const items: ListItem[] = React.useMemo(() => {
    const list: ListItem[] = messages.map((m) => ({ key: String(m.id), message: m }));
    if (pending) {
      list.push({ key: 'pending', message: { role: 'user', content: pending } });
      list.push({ key: 'thinking', thinking: true });
    }
    return list.reverse();
  }, [messages, pending]);

  const canSend = draft.trim().length > 0 && !isSending;

  return (
    <KeyboardAvoidingView
      className="flex-1 bg-background"
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      keyboardVerticalOffset={headerHeight}>
      {historyLoading ? (
        <View className="flex-1 items-center justify-center">
          <ActivityIndicator />
        </View>
      ) : items.length === 0 ? (
        <EmptyState onPick={send} />
      ) : (
        <FlatList
          inverted
          data={items}
          keyExtractor={(item) => item.key}
          renderItem={({ item }) =>
            'thinking' in item ? <ThinkingBubble /> : <MessageBubble message={item.message} />
          }
          contentContainerClassName="gap-2 px-4 py-4"
          keyboardShouldPersistTaps="handled"
        />
      )}

      {error && (
        <Text variant="footnote" className="px-4 pb-1" style={{ color: colors.destructive }}>
          {error}
        </Text>
      )}

      <View className="flex-row items-end gap-2 border-t border-border bg-card px-3 py-2">
        <TextInput
          value={draft}
          onChangeText={setDraft}
          onKeyPress={handleKeyPress}
          placeholder="Ask about your calendar…"
          placeholderTextColor={colors.grey}
          multiline
          maxLength={4000}
          className="max-h-32 flex-1 rounded-2xl border border-border bg-background px-3.5 py-2 text-[17px] text-foreground"
        />
        <Pressable
          onPress={() => send(draft)}
          disabled={!canSend}
          accessibilityLabel="Send message"
          className="mb-0.5 h-9 w-9 items-center justify-center rounded-full"
          style={{ backgroundColor: canSend ? colors.primary : colors.grey4 }}>
          <Icon name="paperplane.fill" size={18} color="white" />
        </Pressable>
      </View>
    </KeyboardAvoidingView>
  );
}

type ListItem =
  { key: string; message: Pick<ChatMessage, 'role' | 'content'> } | { key: string; thinking: true };

function MessageBubble({ message }: { message: Pick<ChatMessage, 'role' | 'content'> }) {
  const { colors } = useColorScheme();
  const isUser = message.role === 'user';
  // bg-primary renders transparent on web (see components/nativewindui/Button.tsx),
  // so the user bubble is colored explicitly.
  return (
    <View
      className={`max-w-[85%] rounded-2xl px-3.5 py-2.5 ${isUser ? 'self-end' : 'self-start bg-card'}`}
      style={isUser ? { backgroundColor: colors.primary } : undefined}>
      <Text selectable style={isUser ? { color: 'white' } : undefined}>
        {message.content}
      </Text>
    </View>
  );
}

function ThinkingBubble() {
  return (
    <View className="flex-row items-center gap-2 self-start rounded-2xl bg-card px-3.5 py-2.5">
      <ActivityIndicator size="small" />
      <Text color="tertiary">Thinking…</Text>
    </View>
  );
}

function EmptyState({ onPick }: { onPick: (text: string) => void }) {
  const { colors } = useColorScheme();
  return (
    <View className="flex-1 items-center justify-center gap-4 px-6">
      <Icon name="message" size={40} color={colors.grey} />
      <Text variant="title3" className="text-center font-semibold">
        Ask about your schedule
      </Text>
      <Text color="tertiary" className="text-center">
        The assistant can look up your calendars and events to answer.
      </Text>
      <View className="w-full max-w-md gap-2">
        {SUGGESTIONS.map((suggestion) => (
          <Pressable
            key={suggestion}
            onPress={() => onPick(suggestion)}
            className="rounded-xl border border-border bg-card px-4 py-3 active:opacity-70">
            <Text>{suggestion}</Text>
          </Pressable>
        ))}
      </View>
    </View>
  );
}

function errorMessage(err: unknown): string {
  const data = (err as { data?: { detail?: unknown; message?: unknown } })?.data;
  if (typeof data?.detail === 'string') return data.detail;
  if (Array.isArray(data?.message)) return String(data.message[0]);
  return 'Something went wrong. Please try again.';
}
