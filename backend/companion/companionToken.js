// Keychain (iOS) / Keystore (Android) storage for the Herald Companion bearer token used by
// Bluetooth cuff and Winslow Band uploads. Never AsyncStorage: the token can post readings.
import * as SecureStore from 'expo-secure-store';

const KEY = 'herald.companion_token';
const OPTIONS = {keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY};

export const storeCompanionToken = token => SecureStore.setItemAsync(KEY, token, OPTIONS);
export const readCompanionToken = () => SecureStore.getItemAsync(KEY, OPTIONS);
export const clearCompanionToken = () => SecureStore.deleteItemAsync(KEY, OPTIONS);
