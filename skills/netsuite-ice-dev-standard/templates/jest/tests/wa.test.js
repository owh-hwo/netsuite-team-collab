// Unit test of {{SCRIPT_FILE}}
// Run: npm test | Evidence export: npm run test:evidence
// Keep business logic in lib/ modules and test it there; test here only what the entry point decides.
// Replace every it.todo with a real case from the Acceptance Criteria, then add negative and edge cases.
import script from '{{MODULE_PATH}}';
import record from 'N/record';
import Record from 'N/record/instance';
import log from 'N/log';

jest.mock('N/record');
jest.mock('N/record/instance');
jest.mock('N/log');

beforeEach(() => {
    jest.clearAllMocks();
});

const context = (values = {}, type = 'edit') => {
    Record.getValue.mockImplementation(({ fieldId }) => values[fieldId]);
    return { newRecord: Record, oldRecord: null, workflowId: 1, type };
};

describe('{{SCRIPT_FILE}} entry points', () => {
    it('exposes onAction', () => {
        expect(typeof script.onAction).toBe('function');
        expect(context({ total: 10 }).newRecord.getValue({ fieldId: 'total' })).toBe(10);
    });

    it.todo('returns the expected value to the workflow');
    it.todo('negative: missing input');
});
