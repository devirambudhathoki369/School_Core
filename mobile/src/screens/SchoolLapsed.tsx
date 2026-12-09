import { useState } from 'react';
import { ScrollView, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import type { Account } from '@/accounts/store';
import { space, usePalette } from '@/theme';
import { Icon } from '@/ui/Icon';
import { Mark } from '@/ui/Mark';
import { Button, T } from '@/ui/kit';

/**
 * The school's SchoolCore subscription has ended (the server's 403
 * `school_lapsed`). Nothing is wrong with the account, and its session is
 * kept: the day the school renews, "Try again" opens it as it was. Until then
 * the phone can still reach its other accounts, or sign this one out.
 */
export function SchoolLapsed({
  account,
  message,
  others,
  onRetry,
  onSwitch,
  onSignOut,
}: {
  account: Account;
  message: string;
  others: Account[];
  onRetry: () => void;
  onSwitch: (id: string) => void;
  onSignOut: () => Promise<void>;
}) {
  const c = usePalette();
  const insets = useSafeAreaInsets();
  const [leaving, setLeaving] = useState(false);
  return (
    <ScrollView
      style={{ flex: 1, backgroundColor: c.header }}
      contentContainerStyle={{
        paddingTop: insets.top + space.xxxl,
        paddingBottom: insets.bottom + space.xxl,
        paddingHorizontal: space.xxl,
        alignItems: 'center',
        gap: space.lg,
      }}>
      <Mark size={56} onDark />
      <Icon name="lock" size={32} color={c.marigold} />
      <T v="title" tone="onHeader" center>
        {account.school.name} is closed for now
      </T>
      <T tone="onHeaderSoft" center>
        {message}
      </T>
      <T tone="onHeaderSoft" center>
        You stay signed in. Nothing you saved is lost.
      </T>
      <View style={{ alignSelf: 'stretch', gap: space.md, marginTop: space.lg }}>
        <Button title="Try again" icon="refresh" onPress={onRetry} />
        {others.map((other) => (
          <Button
            key={other.id}
            kind="secondary"
            icon="swap"
            title={`Open ${other.name} · ${other.school.name}`}
            onPress={() => onSwitch(other.id)}
          />
        ))}
        <Button
          kind="secondary"
          icon="logout"
          title="Sign out of this account"
          busy={leaving}
          onPress={async () => {
            setLeaving(true);
            try {
              await onSignOut();
            } finally {
              setLeaving(false);
            }
          }}
        />
      </View>
    </ScrollView>
  );
}
