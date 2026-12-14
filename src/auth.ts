import { AuthClient } from '@supabase/auth-js';
import { authStorage, callbackUrl, initialCallback, openAuthorization, preparePKCE } from './authPlatform';

declare const process: { env: { EXPO_PUBLIC_SUPABASE_URL?: string; EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY?: string } };
const projectUrl = process.env.EXPO_PUBLIC_SUPABASE_URL?.trim().replace(/\/+$/, '') ?? '';
const publicKey = process.env.EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY?.trim() ?? '';
export const authConfigured = projectUrl.startsWith('https://') && publicKey.startsWith('sb_publishable_');
let client: InstanceType<typeof AuthClient> | undefined;

export function authClient() {
  if (!authConfigured) {
    throw new Error('Google sign-in is not configured. Set the public Supabase URL and publishable key, then rebuild Frame.');
  }
  return client ??= new AuthClient({
    url: projectUrl + '/auth/v1', headers: { apikey: publicKey },
    storageKey: 'frame-auth-' + new URL(projectUrl).hostname, storage: authStorage,
    flowType: 'pkce', persistSession: true, autoRefreshToken: true, detectSessionInUrl: false,
  });
}

async function finishGoogleSignIn(rawUrl: string) {
  const url = new URL(rawUrl);
  const target = new URL(callbackUrl());
  if (url.protocol !== target.protocol || url.host !== target.host || url.pathname !== target.pathname) return;
  if (url.searchParams.has('error') || new URLSearchParams(url.hash.slice(1)).has('error')) {
    throw new Error('Google sign-in was not completed. You can try again.');
  }
  const code = url.searchParams.get('code');
  if (code) {
    const { error } = await authClient().exchangeCodeForSession(code);
    if (error) throw error;
  }
}

let initialization: Promise<void> | undefined;
export function restoreSignIn() {
  return initialization ??= (async () => {
    const { error } = await authClient().initialize();
    if (error) throw error;
    const url = await initialCallback();
    if (url) await finishGoogleSignIn(url);
  })();
}

export async function signInWithGoogle() {
  preparePKCE();
  const { data, error } = await authClient().signInWithOAuth({
    provider: 'google',
    options: { redirectTo: callbackUrl(), skipBrowserRedirect: true, queryParams: { prompt: 'select_account' } },
  });
  if (error) throw error;
  if (new URL(data.url).searchParams.get('code_challenge_method')?.toLowerCase() !== 's256') {
    throw new Error('Secure Google sign-in is unavailable on this device.');
  }
  const url = await openAuthorization(data.url);
  if (url) await finishGoogleSignIn(url);
}

export async function signOut() {
  const { error } = await authClient().signOut({ scope: 'local' });
  if (error) throw error;
}
