import assert from 'node:assert/strict';
import test from 'node:test';
import { buildWatchlists } from '../src/watchlist.ts';

const film = id => ({ id });
const vote = (id, action) => ({ movie: film(id), action });
const ids = entries => entries.map(({ movie }) => movie.id);

test('Others excludes shared saves but keeps films I watched or passed on', () => {
  const lists = buildWatchlists([vote(1, 'like'), vote(2, 'like'), vote(3, 'watched'), vote(4, 'pass')], {
    like: [film(2), film(3), film(4)], watched: [], pass: [],
  });
  assert.deepEqual(ids(lists.all), [1, 2, 3, 4]);
  assert.deepEqual(ids(lists.mine), [1, 2]);
  assert.deepEqual(ids(lists.others), [3, 4]);
  assert.equal(lists.mine[1].badge, 'You + others');
});

test('Watched and Passed combine titles independently for each action', () => {
  const lists = buildWatchlists([vote(1, 'watched'), vote(2, 'watched'), vote(3, 'pass'), vote(4, 'pass')], {
    like: [film(1)], watched: [film(2), film(3)], pass: [film(4), film(1)],
  });
  assert.deepEqual(lists.watched, [
    { movie: film(1), badge: 'You' },
    { movie: film(2), badge: 'You + others' },
    { movie: film(3), badge: 'Watched by others' },
  ]);
  assert.deepEqual(lists.passed, [
    { movie: film(3), badge: 'You' },
    { movie: film(4), badge: 'You + others' },
    { movie: film(1), badge: 'Passed by others' },
  ]);
});

test('Personal lists remain available without other members’ data', () => {
  const lists = buildWatchlists([vote(1, 'like'), vote(2, 'pass'), vote(3, 'watched')], null);
  assert.deepEqual(ids(lists.all), [1]);
  assert.deepEqual(lists.others, []);
  assert.deepEqual(ids(lists.passed), [2]);
  assert.deepEqual(ids(lists.watched), [3]);
});
