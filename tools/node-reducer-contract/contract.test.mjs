import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import reducer from './reducer.mjs';

const vectors = JSON.parse(readFileSync(new URL('cases.json', import.meta.url), 'utf8'));
assert.equal(typeof reducer, 'function', 'A synchronous default reducer export is required.');

for (const [index, { state, action, expected }] of vectors.entries()) {
    test('reducer case ' + (index + 1), () => {
        const before = structuredClone(state);
        const actionBefore = structuredClone(action);
        const actual = reducer(state, action);
        assert.deepStrictEqual(actual, expected);
        assert.deepStrictEqual(state, before, 'Reducer mutated its input state.');
        assert.deepStrictEqual(action, actionBefore, 'Reducer mutated its action.');
    });
}
