import type { Action, Movie, State, WatchlistActivity } from './api';

const labels = {
  like: { common: 'Matched with beloved', mine: 'Saved by you', beloved: 'Saved by beloved' },
  watched: { common: 'Watched by both', mine: 'Watched by you', beloved: 'Watched by beloved' },
  pass: { common: 'Passed by both', mine: 'Passed by you', beloved: 'Passed by beloved' },
} as const;

type Scope = keyof typeof labels[Action];
export type WatchlistEntry = { movie: Movie; scope: Scope; badge: typeof labels[Action][Scope] };

export function buildWatchlists(votes: State['votes'], activity: WatchlistActivity | null) {
  // Match by action as well as film ID. Keep each account's order within a subgroup.
  function group(action: Action) {
    const entry = (movie: Movie, scope: Scope): WatchlistEntry => ({ movie, scope, badge: labels[action][scope] });
    const remaining = new Map(activity?.[action].map(movie => [movie.id, movie]));
    const common: WatchlistEntry[] = [];
    const mine: WatchlistEntry[] = [];
    for (const vote of votes) {
      if (vote.action !== action) continue;
      if (remaining.delete(vote.movie.id)) common.push(entry(vote.movie, 'common'));
      else mine.push(entry(vote.movie, 'mine'));
    }
    const beloved = Array.from(remaining.values(), movie => entry(movie, 'beloved'));
    return { all: [...common, ...mine, ...beloved], common, mine, beloved };
  }

  return { saved: group('like'), watched: group('watched'), passed: group('pass') };
}

export type Watchlists = ReturnType<typeof buildWatchlists>;
export type ListFilter = { category: keyof Watchlists; scope: 'all' | Scope };
