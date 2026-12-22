import type { Movie, Series } from './api';

const regions = typeof Intl !== 'undefined' && typeof Intl.DisplayNames === 'function'
  ? new Intl.DisplayNames(['en'], { type: 'region' })
  : null;

export function movieOrigins(movie: Movie) {
  return (movie.origin_countries ?? [])
    .map(code => /^[A-Z]{2}$/.test(code) ? regions?.of(code) ?? code : code)
    .join(', ');
}

export function movieTitles(movie: Movie) {
  const polish = movie.title_pl?.trim();
  return { primary: movie.title, secondary: polish && polish !== movie.title ? polish : null };
}

export function movieDescription(movie: Movie) {
  return {
    tagline: movie.tagline_pl?.trim() || movie.tagline,
    overview: movie.overview_pl?.trim() || movie.overview,
  };
}

export function ratingText(movie: Movie) {
  return (Math.round(movie.rating * 10) / 10).toFixed(1);
}

export function seriesCounts(series: Series) {
  const { number_of_seasons: seasons, number_of_episodes: episodes } = series;
  return `${seasons} season${seasons === 1 ? '' : 's'} · ${episodes} episode${episodes === 1 ? '' : 's'}`;
}

export function detailMeta(movie: Movie) {
  const votes = movie.vote_count == null ? '' : ` (${movie.vote_count.toLocaleString('en-US')})`;
  return [
    movie.year, movie.runtime && `${movie.runtime} min${movie.series ? ' / ep' : ''}`, `★ ${ratingText(movie)}${votes}`,
    movie.popularity != null && `Popularity ${movie.popularity.toFixed(1)}`,
  ].filter(Boolean).join(' · ');
}
