import type { Action, Movie, State, WatchlistActivity } from './api';

const otherLabels = {
  like: 'Saved by others',
  watched: 'Watched by others',
  pass: 'Passed by others',
} as const;

export type BadgeLabel = 'You' | 'You + others' | typeof otherLabels[Action];
type Entry = { movie: Movie; badge?: BadgeLabel };

export function buildWatchlists(votes: State['votes'], activity: WatchlistActivity | null) {
  // Match by action as well as title ID. A film can appear in several views.
  function group(action: Action) {
    const theirs = activity?.[action] ?? [];
    const theirIds = new Set(theirs.map(movie => movie.id));
    const mine: Entry[] = votes.filter(vote => vote.action === action).map(({ movie }) => ({
      movie,
      badge: theirIds.has(movie.id) ? 'You + others' : action === 'like' ? undefined : 'You',
    }));
    const myIds = new Set(mine.map(entry => entry.movie.id));
    const others: Entry[] = theirs.filter(movie => !myIds.has(movie.id))
      .map(movie => ({ movie, badge: otherLabels[action] }));
    return { mine, others, all: [...mine, ...others] };
  }

  return { ...group('like'), watched: group('watched').all, passed: group('pass').all };
}

export type Watchlists = ReturnType<typeof buildWatchlists>;
export type ListFilter = keyof Watchlists;
