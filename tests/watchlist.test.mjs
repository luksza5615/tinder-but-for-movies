import assert from 'node:assert/strict';
import test from 'node:test';
import { buildWatchlists } from '../src/watchlist.ts';

const film = id => ({ id });
const vote = (id, action) => ({ movie: film(id), action });
const rows = entries => entries.map(({ movie, badge }) => [movie.id, badge]);

for (const [category, action, common, mine, beloved] of [
  ['saved', 'like', 'Matched with beloved', 'Saved by you', 'Saved by beloved'],
  ['watched', 'watched', 'Watched by both', 'Watched by you', 'Watched by beloved'],
  ['passed', 'pass', 'Passed by both', 'Passed by you', 'Passed by beloved'],
]) {
  test(`${category} has exclusive subgroups and stable Both → Yours → Your beloved order`, () => {
    const votes = [1, 2, 3, 4].map(id => vote(id, action));
    const activity = { like: [], watched: [], pass: [], [action]: [6, 4, 5, 2].map(film) };
    const group = buildWatchlists(votes, activity)[category];
    assert.deepEqual(rows(group.common), [[2, common], [4, common]]);
    assert.deepEqual(rows(group.mine), [[1, mine], [3, mine]]);
    assert.deepEqual(rows(group.beloved), [[6, beloved], [5, beloved]]);
    assert.deepEqual(rows(group.all), [
      [2, common], [4, common], [1, mine], [3, mine], [6, beloved], [5, beloved],
    ]);
  });

  test(`${category} keeps personal choices available without other members’ data`, () => {
    const group = buildWatchlists([vote(1, action)], null)[category];
    assert.deepEqual(rows(group.all), [[1, mine]]);
    assert.deepEqual(group.all, group.mine);
    assert.deepEqual(group.common, []);
    assert.deepEqual(group.beloved, []);
  });
}

test('Different choices for the same film stay independent across categories', () => {
  const lists = buildWatchlists([vote(1, 'like'), vote(2, 'watched'), vote(3, 'pass')], {
    like: [film(3)], watched: [film(1)], pass: [film(2)],
  });
  assert.deepEqual(rows(lists.saved.all), [[1, 'Saved by you'], [3, 'Saved by beloved']]);
  assert.deepEqual(rows(lists.watched.all), [[2, 'Watched by you'], [1, 'Watched by beloved']]);
  assert.deepEqual(rows(lists.passed.all), [[3, 'Passed by you'], [2, 'Passed by beloved']]);
});
