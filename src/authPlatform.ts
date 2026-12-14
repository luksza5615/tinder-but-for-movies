// Metro substitutes authPlatform.native.ts in the installed iOS and Android apps.
export const authStorage = undefined; // Use the Supabase browser storage adapter.
export const callbackUrl = () => window.location.origin + '/';
export async function initialCallback() {
  const url = new URL(window.location.href);
  if (!url.searchParams.has('code') && !url.searchParams.has('error') && !url.hash.includes('error=')) return null;
  window.history.replaceState(window.history.state, '', url.pathname);
  return url.href;
}
export async function openAuthorization(url: string): Promise<string | null> {
  window.location.assign(url);
  return null;
}
export function preparePKCE() {
  if (!globalThis.crypto?.subtle?.digest || !globalThis.crypto.getRandomValues) {
    throw new Error('Google sign-in requires HTTPS or localhost.');
  }
}
