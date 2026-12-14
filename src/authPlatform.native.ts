import AsyncStorage from '@react-native-async-storage/async-storage';
import { fromByteArray } from 'base64-js';
import * as Crypto from 'expo-crypto';
import * as SecureStore from 'expo-secure-store';
import * as WebBrowser from 'expo-web-browser';
import { Linking } from 'react-native';

// Keep only the encryption key in the keychain. A whole Google session can
// exceed the size individual SecureStore entries support on some devices.
const keyName = 'frame.auth.storage-key';
async function loadStorageKey() {
  const saved = await SecureStore.getItemAsync(keyName);
  if (saved) return Crypto.AESEncryptionKey.import(saved, 'base64');
  const key = await Crypto.AESEncryptionKey.generate();
  await SecureStore.setItemAsync(keyName, await key.encoded('base64'), {
    keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
  });
  return key;
}
let keyPromise: ReturnType<typeof loadStorageKey> | undefined;
function storageKey() {
  return keyPromise ??= loadStorageKey().catch(error => { keyPromise = undefined; throw error; });
}
export const authStorage = {
  async getItem(name: string) {
    const saved = await AsyncStorage.getItem(name);
    if (!saved) return null;
    const key = await storageKey();
    try {
      const value = await Crypto.aesDecryptAsync(Crypto.AESSealedData.fromCombined(saved), key, {
        additionalData: new TextEncoder().encode(name),
      });
      return new TextDecoder().decode(value);
    } catch {
      // An OS backup can restore ciphertext without its device-bound key.
      // Treat that session as signed out so the account can sign in afresh.
      await AsyncStorage.removeItem(name);
      return null;
    }
  },
  async setItem(name: string, value: string) {
    const key = await storageKey();
    const encrypted = await Crypto.aesEncryptAsync(new TextEncoder().encode(value), key, {
      additionalData: new TextEncoder().encode(name),
    });
    await AsyncStorage.setItem(name, await encrypted.combined('base64'));
  },
  removeItem: (name: string) => AsyncStorage.removeItem(name),
};
export const callbackUrl = () => 'frame://login-callback';
export const initialCallback = () => Linking.getInitialURL();
export async function openAuthorization(url: string) {
  const result = await WebBrowser.openAuthSessionAsync(url, callbackUrl());
  return result.type === 'success' ? result.url : null;
}
export function preparePKCE() {
  // Hermes can lack WebCrypto. Supply the primitives used by the SDK for S256.
  if (typeof globalThis.btoa !== 'function') {
    globalThis.btoa = input => fromByteArray(Uint8Array.from(input, char => char.charCodeAt(0)));
  }
  if (!globalThis.crypto) Object.defineProperty(globalThis, 'crypto', { value: {} });
  if (!globalThis.crypto.getRandomValues) {
    Object.defineProperty(globalThis.crypto, 'getRandomValues', { value: Crypto.getRandomValues });
  }
  if (!globalThis.crypto.subtle) {
    Object.defineProperty(globalThis.crypto, 'subtle', { value: { digest: Crypto.digest } });
  }
}
