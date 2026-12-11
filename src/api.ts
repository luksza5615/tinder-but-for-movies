import AsyncStorage from '@react-native-async-storage/async-storage';
import { Platform } from 'react-native';

declare const process: { env: { EXPO_PUBLIC_API_URL?: string } };

export type Movie = {
  id: number; title: string; year: number | null; rating: number; runtime: number | null;
  genres: string[]; director: string; cast: string; overview: string;
  tagline: string; poster: string; backdrop: string; color: string; reason?: string; source?: 'screenward';
};
export type MovieSearch = { filters: string[]; movies: Movie[] };
export type Action = 'like' | 'pass' | 'watched';
export type Preferences = { genres: string[]; min_rating: number; max_runtime: number };
export type State = {
  preferences: Preferences; genres: string[]; catalogue_size: number;
  votes: { movie: Movie; action: Action }[]; can_undo: boolean;
};

const base = process.env.EXPO_PUBLIC_API_URL ?? (Platform.OS === 'web' && typeof window !== 'undefined' ? (window.location.port === '8081' ? 'http://localhost:8000' : window.location.origin) : 'http://localhost:8000');
let token: string | null = null;
let initializing: Promise<void> | null = null;

async function request<T>(path: string, method = 'GET', body?: unknown, timeout = 12000): Promise<T> {
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), timeout);
  try {
    const response = await fetch(`${base}${path}`, {
      method, headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      body: body === undefined ? undefined : JSON.stringify(body), signal: abort.signal,
    });
    if (!response.ok) {
      const error = await response.json().catch(() => null);
      throw new Error(typeof error?.detail === 'string' ? error.detail : `Something went wrong (${response.status}). Please try again.`);
    }
    return await response.json() as T;
  } catch (error) {
    if (error instanceof Error && (error.name === 'AbortError' || error.message.includes('fetch') || error.message.includes('Network'))) {
      throw new Error('Cannot reach Frame right now. Check your connection and make sure the API is running.');
    }
    throw error;
  } finally { clearTimeout(timer); }
}

export const api = {
  async init() {
    if (!initializing) initializing = (async () => {
      token = await AsyncStorage.getItem('frame.device-token');
      if (!token) {
        const result = await request<{ token: string }>('/api/profiles', 'POST');
        token = result.token;
        await AsyncStorage.setItem('frame.device-token', token);
      }
    })().catch(error => { initializing = null; throw error; });
    return initializing;
  },
  state: () => request<State>('/api/state'),
  recommendations: () => request<Movie[]>('/api/recommendations'),
  searchMovies: (query: string) => request<MovieSearch>('/api/movies/search', 'POST', { query }, 60000),
  vote: (movie: Movie, action: Action) => request('/api/votes', 'POST', { movie_id: movie.id, action }),
  undo: () => request<{ movie_id: number }>('/api/undo', 'POST'),
  preferences: (preferences: Preferences) => request('/api/preferences', 'PUT', preferences),
  resetPasses: () => request('/api/history/passes', 'DELETE'),
};
export const poster = (movie: Movie) => `https://image.tmdb.org/t/p/w780${movie.poster}`;
