import { defineConfig } from '@playwright/test';

// The MCP serves the built site itself and passes the origin in CU_MCP_BASE_URL.
export default defineConfig({
  testDir: './tests/hardware',
  workers: 1,
  timeout: 180000,
  use: { baseURL: process.env.CU_MCP_BASE_URL, channel: 'chromium' }
});
