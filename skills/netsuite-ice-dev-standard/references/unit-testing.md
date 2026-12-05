# Unit testing

Jest with `@oracle/suitecloud-unit-testing`, the same stack as the iCE sample project
(jest 29.5.0, @types/jest 29.4.0, @oracle/suitecloud-unit-testing ^1.3.1).

## 1. Where tests live

```
<repo>/                      Git repository, outside the synced folder
  package.json               from scaffold-tests
  jest.config.js             from scaffold-tests (SDF project folder = src, ACP)
  src/FileCabinet/SuiteScripts/<p>_<module>_<feature>/...
  __tests__/<file name>.test.js
  test-evidence/             raw results of test runs (section 6)
  node_modules/              from npm install, never committed
```

- Tests run in the Git repo. Never inside the synced project folder: `node_modules` and
  Jest caches must not sync, and code does not live there (team rule).
  `scaffold-tests` refuses a destination inside a synced folder or a project folder.
- `__tests__/` is outside `src/`, so `deploy.xml` never ships tests to NetSuite.
- `scaffold-tests` writes only missing files and never runs `npm install`. The developer
  runs `npm install` once per clone. A repo that already has its own `package.json` or
  `jest.config.js` keeps them (`KEEP:` in the output): merge the `test:evidence` script
  and the coverage settings by hand.
- SuiteApp project: change `projectType` to `SUITEAPP` in `jest.config.js` and the
  coverage paths to `src/FileCabinet/SuiteApps/...`.

## 2. Structure code so it can be tested

- Entry-point file: thin. It reads the context, calls the library, handles errors and
  logging. No business rule in it.
- `lib/<p>_lib_<module>_<name>.js`: the business logic - calculation, validation, mapping,
  payload building, decisions. Pure functions where possible: values in, values out, no
  `N/record` inside the calculation.
- Access to NetSuite (search, load, save) sits in small functions that are easy to mock.
- Do not touch a member of an `N/` module at define time (outside a function); it fails in
  NetSuite and in tests.

## 3. Skeletons

`scaffold-tests --dest <repo> --script <path with SuiteScripts/...>` writes one test file
per script from `templates/jest/tests/`: ue, cs, sl, mr, ss, rl, wa, pl, mu, lib, and a
generic one for the other types. Each has the imports, `jest.mock` of the usual `N/`
modules, a context builder for that script type, one entry-point check and `it.todo`
lines.

- Replace every `it.todo` with a real test or delete it with a reason. `todo` shows up as
  "Skipped" on the UNIT TEST sheet, where the FC and the reviewer will see it.
- Import the script through the `SuiteScripts/...` path; the Jest configuration maps it to
  `src/FileCabinet/SuiteScripts`.
- Mock pattern (stubs come from the Oracle package, `jest.mock` turns them into mocks):

```js
import record from 'N/record';
import Record from 'N/record/instance';
jest.mock('N/record');
jest.mock('N/record/instance');

record.load.mockReturnValue(Record);
Record.getValue.mockImplementation(({ fieldId }) => ({ total: 150000 }[fieldId]));
// act, then:
expect(Record.setValue).toHaveBeenCalledWith({ fieldId: 'custbody_xcust_appr_level', value: 2 });
```

## 4. What to test

From the Acceptance Criteria, Test Scenario and Technical Design ("Unit Test ที่คาดหวัง"
in the `TC-DEV` handoff):

- every rule: the normal case, each boundary (just below, at, just above), each branch
- negative cases: invalid input, missing mandatory data, wrong type, wrong status
- edge cases: zero, empty, null, very large, rounding, foreign currency when money is involved
- error handling: what is thrown or logged, and that a bad record does not stop a batch
- idempotency where a script can run twice (Map/Reduce, Scheduled, RESTlet retries)
- execution context: the script skips the contexts it must skip
- an upgraded file (2.0 -> 2.1): every exported entry point, including the ones the
  current change did not touch

Assertions must be able to fail: assert values and calls, not just "does not throw".

## 5. Coverage

- Target: at least 80 percent for critical logic (Governance Gate 5). `jest.config.js`
  sets the floor on `lib/` modules. A feature without a `lib/` folder makes that threshold
  report "coverage data not found": move the logic into `lib/`, or adjust the path for
  that repo and say why in `DECISIONS-TECH.md`.
- Coverage is not the quality measure. A file can be 100 percent covered by tests that
  assert nothing. Review what is asserted.
- Mocked `N/` modules prove the logic, not NetSuite behaviour. Transaction processing,
  workflow triggers, permissions, GL impact, governance, record locking, Map/Reduce and
  scheduling behaviour, form behaviour: these are proven in the Sandbox run
  (`sandbox-test-capture.md`), never claimed from unit tests.

## 6. Export for the evidence workbook

```
npm test                    # while developing
npm run test:evidence       # writes test-evidence/jest-results.json
                            #    and test-evidence/coverage/coverage-summary.json
```

Pass both files to `evidence check` and `evidence build` (`--jest`, `--coverage`). Run the
export on the commit that is deployed to the Sandbox, after the last code change. The
gate needs: at least one test, no failed test, no failed suite. If the work has no code
(for example only a saved search), write the reason in the results JSON instead:

```json
"unit_test": { "not_applicable_reason": "งานนี้มีเฉพาะ Saved Search ไม่มีโค้ด" }
```

Add `test-evidence/` to `.gitignore` unless the team decides to keep raw results in Git
(screenshots may show customer data; follow the repository's access rules).
