// Jest configuration for a SuiteCloud project (Account Customization Project).
// SDF project folder is ./src ; tests are in ./__tests__ ; raw results go to ./test-evidence
const SuiteCloudJestConfiguration = require('@oracle/suitecloud-unit-testing/jest-configuration/SuiteCloudJestConfiguration');

const base = SuiteCloudJestConfiguration.build({
    projectFolder: 'src',
    projectType: SuiteCloudJestConfiguration.ProjectType.ACP,
});

module.exports = Object.assign({}, base, {
    testMatch: ['<rootDir>/__tests__/**/*.test.js'],
    clearMocks: true,
    collectCoverageFrom: ['src/FileCabinet/SuiteScripts/**/*.js'],
    // Critical logic lives in lib/ modules: 80 percent is the floor there (Governance Gate 5).
    // Coverage is not the only quality measure: review what the tests assert.
    coverageThreshold: {
        './src/FileCabinet/SuiteScripts/**/lib/*.js': { lines: 80, functions: 80, statements: 80, branches: 70 },
    },
});
