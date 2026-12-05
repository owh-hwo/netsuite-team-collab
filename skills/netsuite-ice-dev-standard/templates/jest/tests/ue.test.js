// Unit test of {{SCRIPT_FILE}}
// Run: npm test | Evidence export: npm run test:evidence
// Keep business logic in lib/ modules and test it there; test here only what the entry point decides.
// Replace every it.todo with a real case from the Acceptance Criteria, then add negative and edge cases.
import script from '{{MODULE_PATH}}';
import record from 'N/record';
import Record from 'N/record/instance';
import log from 'N/log';
import runtime from 'N/runtime';

jest.mock('N/record');
jest.mock('N/record/instance');
jest.mock('N/log');
jest.mock('N/runtime');

beforeEach(() => {
    jest.clearAllMocks();
});

const context = (type, values = {}, oldValues = null) => {
    Record.getValue.mockImplementation(({ fieldId }) => values[fieldId]);
    const oldRecord = oldValues ? { getValue: ({ fieldId }) => oldValues[fieldId] } : null;
    return { type, newRecord: Record, oldRecord, UserEventType: { CREATE: 'create', EDIT: 'edit', DELETE: 'delete', VIEW: 'view' } };
};

describe('{{SCRIPT_FILE}} entry points', () => {
    it('exposes at least one User Event entry point', () => {
        const points = ['beforeLoad', 'beforeSubmit', 'afterSubmit'].filter((p) => typeof script[p] === 'function');
        expect(points.length).toBeGreaterThan(0);
    });

    it('builds a context the way the script receives it', () => {
        const ctx = context('create', { memo: 'TEST REQ-000' });
        expect(ctx.newRecord.getValue({ fieldId: 'memo' })).toBe('TEST REQ-000');
    });

    it.todo('create: sets the expected field values');
    it.todo('edit: does nothing when the watched fields did not change');
    it.todo('negative: rejects invalid input with a clear error');
    it.todo('edge: empty or missing optional fields');
    it.todo('does not run in execution contexts it should skip');
});
