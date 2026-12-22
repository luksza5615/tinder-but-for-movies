import { Platform } from 'react-native';
import { authClient } from './auth';

declare const process: { env: { EXPO_PUBLIC_API_URL?: string } };

export type VodMarket = {
  checked_at: string; link: string | null; source: 'JustWatch';
  providers: {
    id: number; name: string; logo_path: string | null;
    access_types: ('flatrate' | 'free' | 'ads' | 'rent' | 'buy')[];
  }[];
};

export type Series = {
  creators: string[];
  number_of_seasons: number; number_of_episodes: number;
  last_air_date: string | null; status: string; type: string;
  seasons: {
    id: number; name: string; season_number: number; episode_count: number;
    air_date: string | null; poster_path: string | null;
  }[];
};

export type Movie = {
  media_type?: 'movie' | 'tv'; tmdb_id?: number; series?: Series;
  title_pl?: string | null; overview_pl?: string | null; tagline_pl?: string | null;
  origin_countries?: string[]; popularity?: number; vote_count?: number; vod?: Partial<Record<string, VodMarket>>;
  id: number; title: string; year: number | null; rating: number; runtime: number | null;
  genres: string[]; director: string; cast: string; overview: string;
  tagline: string; poster: string; backdrop: string; color: string; reason?: string; source?: 'screenward';
};
export type MovieSearch = { filters: string[]; movies: Movie[] };
export type Action = 'like' | 'pass' | 'watched';
export type WatchlistActivity = Record<Action, Movie[]>;
export type Preferences = { media_types: string[]; languages: string[]; vod: string[]; genres: string[]; min_year: number | null; min_rating: number; max_runtime: number };
export type State = {
  preferences: Preferences; genres: string[]; catalogue_size: number;
  votes: { movie: Movie; action: Action }[]; can_undo: boolean;
};

const base = process.env.EXPO_PUBLIC_API_URL?.trim().replace(/\/+$/, '') || (Platform.OS === 'web' && typeof window !== 'undefined' ? (window.location.port === '8081' ? 'http://localhost:8000' : window.location.origin) : 'http://localhost:8000');

export class AccessError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

async function request<T>(userId: string, path: string, method = 'GET', body?: unknown, timeout = 75000): Promise<T> {
  const endpoint = new URL(base);
  if (endpoint.protocol !== 'https:' && !(endpoint.protocol === 'http:' && ['localhost', '127.0.0.1', '[::1]'].includes(endpoint.hostname))) {
    throw new Error('Use an HTTPS API address or localhost to sign in securely.');
  }
  const { data, error: sessionError } = await authClient().getSession();
  if (sessionError) throw sessionError;
  if (!data.session) throw new AccessError(401, 'Please sign in with Google.');
  // Another tab can switch accounts before this screen receives the auth event.
  if (data.session.user.id !== userId) throw new AccessError(401, 'Your account has changed. Please reload Frame.');
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), timeout);
  try {
    const response = await fetch(`${base}${path}`, {
      method, headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${data.session.access_token}` },
      body: body === undefined ? undefined : JSON.stringify(body), signal: abort.signal,
    });
    if (!response.ok) {
      const error = await response.json().catch(() => null);
      const message = typeof error?.detail === 'string' ? error.detail : `Something went wrong (${response.status}). Please try again.`;
      if (response.status === 401 || response.status === 403) throw new AccessError(response.status, message);
      throw new Error(message);
    }
    return await response.json() as T;
  } catch (error) {
    if (error instanceof Error && (error.name === 'AbortError' || error.message.includes('fetch') || error.message.includes('Network'))) {
      throw new Error('Cannot reach Frame right now. Check your connection and make sure the API is running.');
    }
    throw error;
  } finally { clearTimeout(timer); }
}

export const apiForUser = (userId: string) => ({
  state: () => request<State>(userId, '/api/state'),
  otherWatchlists: () => request<WatchlistActivity>(userId, '/api/watchlist/activity'),
  recommendations: (filters?: Preferences, preferId?: number) => request<Movie[]>(userId,
    `/api/recommendations?limit=20${preferId === undefined ? '' : `&prefer_id=${preferId}`}`, filters ? 'POST' : 'GET', filters),
  searchMovies: (query: string) => request<MovieSearch>(userId, '/api/movies/search', 'POST', { query }, 60000),
  vote: (movie: Movie, action: Action) => request(userId, '/api/votes', 'POST', { movie_id: movie.id, action }),
  removeFromWatchlist: (movieId: number) => request(userId, `/api/watchlist/${movieId}`, 'DELETE'),
  undo: () => request<{ movie_id: number }>(userId, '/api/undo', 'POST'),
  preferences: (preferences: Preferences) => request(userId, '/api/preferences', 'PUT', preferences),
});
export const poster = (movie: Movie) => `https://image.tmdb.org/t/p/w780${movie.poster}`;
