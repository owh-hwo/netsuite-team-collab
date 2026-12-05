// Unit test of {{SCRIPT_FILE}}
// Run: npm test | Evidence export: npm run test:evidence
// Keep business logic in lib/ modules and test it there; test here only what the entry point decides.
// Replace every it.todo with a real case from the Acceptance Criteria, then add negative and edge cases.
import script from '{{MODULE_PATH}}';
import search from 'N/search';
import record from 'N/record';
import log from 'N/log';

jest.mock('N/search');
jest.mock('N/record');
jest.mock('N/log');

beforeEach(() => {
    jest.clearAllMocks();
});

const mapContext = (key, value) => ({ key, value: JSON.stringify(value), write: jest.fn() });
const reduceContext = (key, values) => ({ key, values: values.map((v) => JSON.stringify(v)), write: jest.fn() });
const summary = (errors = {}) => ({
    inputSummary: { error: errors.input || null },
    mapSummary: { errors: { iterator: () => ({ each: (fn) => (errors.map || []).forEach((e) => fn(e.key, e.error)) }) } },
    reduceSummary: { errors: { iterator: () => ({ each: (fn) => (errors.reduce || []).forEach((e) => fn(e.key, e.error)) }) } },
    usage: 0, concurrency: 1, yields: 0,
});

describe('{{SCRIPT_FILE}} entry points', () => {
    it('exposes getInputData and at least map or reduce', () => {
        expect(typeof script.getInputData).toBe('function');
        expect(typeof script.map === 'function' || typeof script.reduce === 'function').toBe(true);
    });

    it('builds stage contexts the way the script receives them', () => {
        expect(JSON.parse(mapContext('1', { id: 1 }).value).id).toBe(1);
        expect(reduceContext('1', [{ id: 1 }]).values.length).toBe(1);
        expect(summary().inputSummary.error).toBeNull();
    });

    it.todo('getInputData: returns the expected search or list');
    it.todo('map: writes the expected key and value');
    it.todo('reduce: updates the record once per key (safe to run twice)');
    it.todo('negative: one bad record does not stop the others');
    it.todo('summarize: logs every map and reduce error');
});
