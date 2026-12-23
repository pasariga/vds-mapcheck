const { test, expect } = require('@playwright/test');
test('second shard', () => expect(process.env.PREFLIGHT_DEMO_FAIL).not.toBe('true'));
