import { existsSync } from 'node:fs';
import { defineConfig, devices } from '@playwright/test';

// Distinto de 8765 (la app real) para no probar nunca contra tus datos.
// E2E_PORT permite otro puerto cuando dos worktrees ejecutan la suite a la vez.
const PORT = Number(process.env.E2E_PORT ?? 8799);
const venv =
  process.platform === 'win32'
    ? '../backend/.venv/Scripts/python.exe'
    : '../backend/.venv/bin/python';
const python = existsSync(venv) ? venv : 'python';

export default defineConfig({
  testDir: './e2e',
  // Un solo servidor con una sola cola de trabajos: las pruebas van de una en una.
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  reporter: 'list',
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: 'retain-on-failure',
  },
  projects: [
    { name: 'firefox', use: { ...devices['Desktop Firefox'] } },
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
  ],
  webServer: {
    command: `"${python}" e2e/server.py ${PORT}`,
    url: `http://127.0.0.1:${PORT}/api/health`,
    reuseExistingServer: false,
    gracefulShutdown: { signal: 'SIGTERM', timeout: 5000 },
  },
});
