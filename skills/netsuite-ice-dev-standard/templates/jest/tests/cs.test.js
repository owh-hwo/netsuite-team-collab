// Unit test of {{SCRIPT_FILE}}
// Run: npm test | Evidence export: npm run test:evidence
// Keep business logic in lib/ modules and test it there; test here only what the entry point decides.
// Replace every it.todo with a real case from the Acceptance Criteria, then add negative and edge cases.
import script from '{{MODULE_PATH}}';
import currentRecord from 'N/currentRecord';
import CurrentRecord from 'N/currentRecord/instance';

jest.mock('N/currentRecord');
jest.mock('N/currentRecord/instance');

beforeEach(() => {
    jest.clearAllMocks();
});

const context = (values = {}, extra = {}) => {
    CurrentRecord.getValue.mockImplementation(({ fieldId }) => values[fieldId]);
    return Object.assign({ currentRecord: CurrentRecord, mode: 'create' }, extra);
};

describe('{{SCRIPT_FILE}} entry points', () => {
    it('exposes at least one Client Script entry point', () => {
        const names = ['pageInit', 'fieldChanged', 'postSourcing', 'sublistChanged', 'lineInit', 'validateField',
            'validateLine', 'validateInsert', 'validateDelete', 'saveRecord'];
        expect(names.filter((p) => typeof script[p] === 'function').length).toBeGreaterThan(0);
    });

    it('builds a context the way the script receives it', () => {
        expect(context({ entity: 7 }).currentRecord.getValue({ fieldId: 'entity' })).toBe(7);
    });

    it.todo('fieldChanged: reacts only to the watched field');
    it.todo('saveRecord: returns true for valid data');
    it.todo('negative: saveRecord returns false and tells the user why');
    it.todo('edge: empty sublist');
});
