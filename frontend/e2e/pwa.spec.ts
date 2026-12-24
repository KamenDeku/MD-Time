// PWA: manifest, iconos y service worker. Usa un servidor propio para poder apagarlo
// y una copia de dist/ para simular un build nuevo sin tocar el real.
import { spawn, type ChildProcess } from 'node:child_process';
import { appendFileSync, cpSync, existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

const PORT = 8797;
const URL_BASE = `http://127.0.0.1:${PORT}`;
const venv =
  process.platform === 'win32'
    ? '../backend/.venv/Scripts/python.exe'
    : '../backend/.venv/bin/python';
const python = existsSync(venv) ? venv : 'python';

let dist: string;
let server: ChildProcess | null = null;

async function isUp(): Promise<boolean> {
  return fetch(`${URL_BASE}/api/health`).then(
    (response) => response.ok,
    () => false,
  );
}

async function start(): Promise<void> {
  expect(await isUp(), `el puerto ${PORT} está ocupado`).toBe(false);
  server = spawn(python, ['e2e/server.py', String(PORT), dist], { stdio: 'inherit' });
  await expect.poll(isUp, { timeout: 30_000 }).toBe(true);
}

async function stop(): Promise<void> {
  const running = server;
  server = null;
  if (!running || running.exitCode !== null) return;
  const exited = new Promise((resolve) => running.once('exit', resolve));
  running.kill('SIGTERM');
  await exited;
}

test('el worker solo responde a navegaciones propias fuera de /api', () => {
  // Se ejecuta sw.js con un `self` falso: vale igual en cualquier navegador.
  const handlers: Record<string, (event: unknown) => void> = {};
  new Function('self', 'fetch', 'caches', readFileSync('public/sw.js', 'utf-8'))(
    {
      location: { origin: URL_BASE },
      addEventListener: (name: string, handler: (event: unknown) => void) => {
        handlers[name] = handler;
      },
    },
    () => Promise.reject(new Error('sin red')),
    { match: async () => undefined },
  );
  const handled = (url: string, mode = 'navigate') => {
    let responded = false;
    handlers.fetch({
      request: { url, mode },
      respondWith: () => (responded = true),
      waitUntil: () => {},
    });
    return responded;
  };
  expect(handled(`${URL_BASE}/`)).toBe(true);
  expect(handled(`${URL_BASE}/api/tracks/1/media`)).toBe(false);
  expect(handled(`${URL_BASE}/api/events`, 'cors')).toBe(false);
  expect(handled(`${URL_BASE}/assets/index.js`, 'no-cors')).toBe(false);
  expect(handled('https://otro.example/')).toBe(false);
});

test.describe('con servidor propio', () => {
  // La página de «servidor apagado» cambia en Windows (botón ⏻): aquí se prueba la de Linux.
  test.use({
    userAgent:
      'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36',
  });

  test.beforeEach(async () => {
    dist = mkdtempSync(join(tmpdir(), 'musica-pwa-'));
    cpSync('dist', dist, { recursive: true });
    await start();
  });

  test.afterEach(async () => {
    await stop();
    rmSync(dist, { recursive: true, force: true });
  });

  /** Abre la app y espera a que el service worker controle la página. */
  async function openControlled(page: Page): Promise<void> {
    await page.goto(URL_BASE);
    await page.waitForFunction(() => navigator.serviceWorker.controller !== null);
  }

  test('manifest e iconos se sirven con su tipo y tamaño', async ({ page, request }) => {
    await page.goto(URL_BASE);
    const href = await page.locator('link[rel="manifest"]').getAttribute('href');
    const response = await request.get(`${URL_BASE}${href}`);
    expect(response.headers()['content-type']).toContain('application/manifest+json');
    const manifest = await response.json();
    expect(manifest).toMatchObject({ name: 'MD-Time', short_name: 'MD-Time', display: 'standalone', start_url: '/' });
    expect(manifest.icons.map((icon: { sizes: string }) => icon.sizes)).toEqual([
      '192x192',
      '512x512',
      '512x512',
    ]);
    for (const icon of manifest.icons) {
      const image = await request.get(`${URL_BASE}${icon.src}`);
      expect(image.headers()['content-type']).toBe('image/png');
      const png = await image.body();
      // Ancho y alto van en la cabecera IHDR del PNG.
      expect(`${png.readUInt32BE(16)}x${png.readUInt32BE(20)}`).toBe(icon.sizes);
    }
  });

  test('con el servidor apagado sale la página propia y /api no pasa por el worker', async ({
    page,
  }) => {
    const cspErrors: string[] = [];
    page.on('console', (message) => {
      if (message.text().includes('Content-Security-Policy')) cspErrors.push(message.text());
    });
    await openControlled(page);
    expect(await page.evaluate(async () => (await fetch('/api/health')).ok)).toBe(true);

    await stop();
    // Ninguna respuesta guardada: la API falla igual que sin service worker.
    expect(
      await page.evaluate(() =>
        fetch('/api/health').then(
          () => 'respuesta',
          () => 'error de red',
        ),
      ),
    ).toBe('error de red');
    const cached = await page.evaluate(async () => {
      const urls: string[] = [];
      for (const name of await caches.keys()) {
        for (const request of await (await caches.open(name)).keys()) {
          urls.push(new URL(request.url).pathname);
        }
      }
      return urls;
    });
    // La página y el script que ella carga (la CSP solo admite scripts propios).
    expect(cached.sort()).toEqual(['/offline.html', '/offline.js']);
    // Navegar a la API (así se abre una descarga) tampoco devuelve la página offline.
    // En otra pestaña: Chromium puede interrumpir el siguiente goto tras un error.
    const other = await page.context().newPage();
    await expect(other.goto(`${URL_BASE}/api/health`)).rejects.toThrow();
    await other.close();

    await page.goto(URL_BASE);
    await expect(page.getByRole('heading', { name: 'El servidor de MD-Time está apagado' })).toBeVisible();
    await expect(page.getByText('./start.sh')).toBeVisible();
    await expect(page.getByText('start.ps1')).toBeVisible();

    await start();
    await page.getByRole('button', { name: 'Reintentar' }).click();
    await expect(page.getByRole('navigation', { name: 'Secciones' })).toBeVisible();
    expect(cspErrors).toEqual([]);
  });

  test.describe('en Windows', () => {
    test.use({
      userAgent:
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36',
    });

    test('sin servidor, la página guardada enciende y entra sola al responder', async ({ page }) => {
      // Nunca se abre el enlace real: se anota y se cancela.
      await page.addInitScript(() => {
        const opened: string[] = [];
        Object.assign(window, { opened });
        document.addEventListener(
          'click',
          (event) => {
            const href = (event.target as Element).closest?.('a')?.getAttribute('href') ?? '';
            if (href.startsWith('mdtime-')) {
              event.preventDefault();
              opened.push(href);
            }
          },
          true,
        );
      });
      await openControlled(page);
      await stop();
      await page.goto(URL_BASE);
      // El script de la página también sale de la copia guardada (la CSP no admite scripts en línea).
      const button = page.getByRole('button', { name: 'Encender MD-Time' });
      await expect(button).toBeVisible();

      await button.click();
      await expect(page.getByRole('status').filter({ hasText: 'Encendiendo…' })).toBeVisible();
      expect(await page.evaluate(() => (window as unknown as { opened: string[] }).opened)).toEqual([
        'mdtime-encender:',
      ]);
      await start();
      await expect(page.getByRole('navigation', { name: 'Secciones' })).toBeVisible({ timeout: 15_000 });
    });
  });

  test('tras un build nuevo se ve la versión nueva, sin recargar sola', async ({ page }) => {
    await openControlled(page);
    await page.evaluate(async () => {
      await caches.open('musica-viejo');
      Object.assign(window, { sinRecargar: true });
    });

    const index = join(dist, 'index.html');
    writeFileSync(index, readFileSync(index, 'utf-8').replace('<title>MD-Time', '<title>MD-Time 2'));
    appendFileSync(join(dist, 'sw.js'), '\n// build nuevo\n');

    await page.evaluate(async () => {
      const registration = await navigator.serviceWorker.ready;
      const changed = new Promise((resolve) =>
        navigator.serviceWorker.addEventListener('controllerchange', resolve, { once: true }),
      );
      await registration.update();
      await changed;
    });
    await expect
      .poll(() => page.evaluate(() => caches.keys()))
      .toEqual(['musica-offline']);
    expect(await page.evaluate(async () => (await navigator.serviceWorker.ready).waiting)).toBeNull();
    expect(await page.evaluate(() => 'sinRecargar' in window)).toBe(true);

    await page.reload();
    await expect(page).toHaveTitle('MD-Time 2');
  });
});
