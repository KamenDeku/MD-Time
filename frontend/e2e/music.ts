import { readdirSync, rmSync } from 'node:fs';
import { join } from 'node:path';

import { expect, type APIRequestContext, type Page } from '@playwright/test';

/** Lo que el servidor de pruebas siembra en su música (`make_local` de server.py). */
const SEEDED = new Set(['suelta.flac', 'rota.wav', 'Discos']);

/**
 * Lo exportado ahora se guarda en la carpeta de música: cada prueba la deja como la encontró,
 * para que las siguientes vean solo los tres archivos propios sembrados.
 */
export async function resetMusic(request: APIRequestContext): Promise<void> {
  const { data_dir } = await (await request.get('/api/settings')).json();
  expect(data_dir).toContain('musica-e2e-');
  const music = join(data_dir, 'mi-musica');
  for (const name of readdirSync(music)) {
    if (!SEEDED.has(name)) rmSync(join(music, name), { recursive: true, force: true });
  }
  const discos = join(music, 'Discos');
  for (const name of readdirSync(discos)) {
    if (name !== 'propia.mp3') rmSync(join(discos, name), { force: true });
  }
}

/** «Mi música»: deja solo los archivos propios (las descargas de la Biblioteca se acumulan entre pruebas). */
export async function onlyMine(page: Page): Promise<void> {
  await page.getByRole('radio', { name: /^Mi música/ }).check();
}

/** Sin descargas en la lista: pruebas de la lista de música propia que no usan el filtro. */
export async function hideDownloads(page: Page): Promise<void> {
  await page.route(/\/api\/files$/, async (route) => {
    const body = await (await route.fetch()).json();
    await route.fulfill({
      json: { ...body, files: body.files.filter((file: { source: string }) => file.source === 'local') },
    });
  });
}
