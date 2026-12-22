import assert from 'node:assert/strict';
import test from 'node:test';
import { detailMeta, movieDescription, movieOrigins, movieTitles, ratingText, seriesCounts } from '../src/movieDisplay.ts';

test('cards and details round ratings to one decimal for both sources', () => {
  for (const source of [undefined, 'screenward']) {
    for (const [rating, expected] of [[7.8499, '7.8'], [8.35, '8.4'], [7.9876, '8.0'], [9, '9.0']]) {
      assert.equal(ratingText({ source, rating }), expected);
      assert.equal(detailMeta({ source, rating }), '★ ' + expected);
    }
  }
});

test('TV summaries distinguish episode duration and season counts', () => {
  const series = { number_of_seasons: 1, number_of_episodes: 8 };
  assert.equal(seriesCounts(series), '1 season · 8 episodes');
  assert.equal(detailMeta({ series, runtime: 44, rating: 8 }), '44 min / ep · ★ 8.0');
});

test('origin countries use English names and handle co-productions and missing data', () => {
  assert.equal(movieOrigins({ origin_countries: ['PL'] }), 'Poland');
  assert.equal(movieOrigins({ origin_countries: ['DE', 'PL'] }), 'Germany, Poland');
  assert.equal(movieOrigins({ origin_countries: [] }), '');
  assert.equal(movieOrigins({}), '');
});

const film = { title: 'The Hunt', tagline: 'English tagline', overview: 'English overview', rating: 8.3 };

test('English title leads and only a distinct Polish title appears below it', () => {
  assert.deepEqual(movieTitles({ ...film, title_pl: 'Polowanie' }), {
    primary: film.title, secondary: 'Polowanie',
  });
  for (const title_pl of [null, undefined, ' ', film.title]) {
    assert.deepEqual(movieTitles({ ...film, title_pl }), { primary: film.title, secondary: null });
  }
});

test('tagline and overview fall back independently', () => {
  assert.deepEqual(movieDescription({ ...film, tagline_pl: 'Hasło', overview_pl: ' ' }),
    { tagline: 'Hasło', overview: film.overview });
  assert.deepEqual(movieDescription({ ...film, tagline_pl: null, overview_pl: 'Opis' }),
    { tagline: film.tagline, overview: 'Opis' });
});

test('vote count follows rating and missing stats differ from zero', () => {
  assert.equal(detailMeta({ ...film, year: 2012, runtime: 115, vote_count: 12345, popularity: 12.34 }),
    '2012 · 115 min · ★ 8.3 (12,345) · Popularity 12.3');
  assert.equal(detailMeta({ ...film, vote_count: 0, popularity: 0 }), '★ 8.3 (0) · Popularity 0.0');
  assert.equal(detailMeta({ ...film, source: 'screenward' }), '★ 8.3');
});
