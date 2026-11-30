import { Drawer } from 'expo-router/drawer';
import { Link } from 'expo-router';
import { Alert, Platform, Pressable } from 'react-native';

import { CalendarDrawerContent } from '@/components/calendar/CalendarDrawerContent';
import { Icon } from '@/components/nativewindui/Icon';
import { Text } from '@/components/nativewindui/Text';
import { useColorScheme } from '@/lib/useColorScheme';
import { useClearChatMutation, useGetChatHistoryQuery } from '@/store/api';

export default function DashboardLayout() {
  return (
    <Drawer
      drawerContent={(props) => <CalendarDrawerContent {...props} />}
      screenOptions={{ headerShown: true }}>
      <Drawer.Screen
        name="index"
        options={{ title: 'Calendar', headerRight: () => <NewEventButton /> }}
      />
      <Drawer.Screen
        name="chat"
        options={{ title: 'Assistant', headerRight: () => <ClearChatButton /> }}
      />
    </Drawer>
  );
}

function NewEventButton() {
  // See the comment in components/nativewindui/Button.tsx: bg-primary/
  // text-primary render transparent/inherited on web, so color explicitly.
  const { colors } = useColorScheme();
  return (
    <Link href="/event/new" asChild>
      <Pressable className="flex-row items-center gap-1 px-3 py-1.5 active:opacity-60">
        <Icon name="plus" size={18} color={colors.primary} />
        <Text className="font-medium" style={{ color: colors.primary }}>
          New Event
        </Text>
      </Pressable>
    </Link>
  );
}

function ClearChatButton() {
  const { colors } = useColorScheme();
  const { data: messages = [] } = useGetChatHistoryQuery();
  const [clearChat, { isLoading }] = useClearChatMutation();
  if (messages.length === 0) return null;

  const message = 'Clear this conversation? The assistant will forget it.';
  function confirmClear() {
    // Alert.alert is a no-op on react-native-web, so fall back to the browser dialog.
    if (Platform.OS === 'web') {
      if (window.confirm(message)) clearChat();
      return;
    }
    Alert.alert('Clear chat', message, [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Clear', style: 'destructive', onPress: () => clearChat() },
    ]);
  }

  return (
    <Pressable
      onPress={confirmClear}
      disabled={isLoading}
      accessibilityLabel="Clear conversation"
      className="px-3 py-1.5 active:opacity-60">
      <Icon name="trash" size={20} color={colors.destructive} />
    </Pressable>
  );
}
