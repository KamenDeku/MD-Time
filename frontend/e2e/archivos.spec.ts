import { mkdirSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test as base, type APIRequestContext, type Locator, type Page } from '@playwright/test';

import { onlyMine, resetMusic } from './music';

const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==',
  'base64',
);

// Cada prueba falla si la página lanza un error o intenta salir a internet.
const test = base.extend<{ guard: void }>({
  guard: [
    async ({ page }, use) => {
      const problems: string[] = [];
      page.on('pageerror', (error) => problems.push(error.message));
      await page.route(
        (url) => url.hostname !== '127.0.0.1',
        (route) => {
          problems.push(`petición externa: ${route.request().url()}`);
          return route.abort();
        },
      );
      // Los avatares son imágenes externas: se responden aquí, sin salir a internet.
      await page.route('https://avatars.example/**', (route) =>
        route.fulfill({ contentType: 'image/png', body: PNG }),
      );
      await use();
      expect(problems).toEqual([]);
    },
    { auto: true },
  ],
});

const SHOTS = join(process.cwd(), '..', '.opencode', 'tasks', 'archivos-capturas');
const SHOTS_FILTERS = join(process.cwd(), '..', '.opencode', 'tasks', 'filtros-capturas');

function uniqueId(): string {
  const { project, testId, retry, repeatEachIndex } = test.info();
  return `${project.name}-${testId.slice(-6)}-${retry}-${repeatEachIndex}`;
}

function tab(page: Page, name: 'Link' | 'Cola' | 'Biblioteca' | 'Archivos' | 'Ajustes') {
  return page.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name });
}

const dock = (page: Page) => page.getByRole('region', { name: 'Descarga' });

async function queued(page: Page, button: Locator): Promise<Locator> {
  const response = page.waitForResponse(
    (r) => /\/api\/(local\/)?(downloads|exports)$/.test(r.url()) && r.request().method() === 'POST',
  );
  await button.click();
  const { job_id } = await (await response).json();
  return page.locator(`article[data-job="${job_id}"]`);
}

/** Descarga un video suelto y espera a que termine; devuelve su título. */
async function download(page: Page, id: string): Promise<string> {
  await page.getByLabel('Link del video o de la lista').fill(`https://www.youtube.com/watch?v=${id}`);
  await page.getByRole('button', { name: 'Analizar', exact: true }).click();
  const title = `Canción ${id}`;
  await expect(page.getByRole('heading', { name: title })).toBeVisible();
  const job = await queued(page, dock(page).getByRole('button', { name: 'Descargar' }));
  await expect(job).toContainText('1 de 1 listos');
  return title;
}

const rowOf = (page: Page, text: string | RegExp) =>
  page.locator('ul.files > li').filter({ hasText: text });

const filter = (page: Page, name: 'Todo' | 'Mi música' | 'Descargadas') =>
  page.getByRole('radio', { name: new RegExp(`^${name}`) });

test.beforeEach(async ({ page }) => {
  await page.goto('/');
});

test.afterEach(async ({ request }) => {
  await resetMusic(request);
});

test('Archivos junta música propia y descargas, con filtro, búsqueda y contadores', async ({ page }) => {
  const id = uniqueId().replace(/[^A-Za-z0-9]/g, '');
  const title = await download(page, `dl${id}`);
  await tab(page, 'Archivos').click();
  await expect(page.getByRole('heading', { name: 'Mis archivos' })).toBeVisible();

  const mine = rowOf(page, 'suelta.flac');
  const mineRows = page.locator('ul.files > li:not(:has(.badge))');
  const downloaded = rowOf(page, title);
  await expect(mine).toBeVisible();
  await expect(downloaded).toBeVisible();
  await expect(downloaded.getByText('Descargada')).toBeVisible();
  await expect(mine.getByText('Descargada')).toHaveCount(0);

  const all = await page.locator('ul.files > li').count();
  await expect(page.locator('.list-bar .count')).toHaveText(`${all} archivos`);

  // Solo descargadas: cada fila tiene la marca, y la búsqueda y «marcar todo» respetan el filtro.
  await filter(page, 'Descargadas').check();
  const rows = page.locator('ul.files > li');
  expect(await rows.count()).toBeGreaterThan(0);
  expect(await page.locator('ul.files > li:has(.badge)').count()).toBe(await rows.count());
  await expect(mine).toHaveCount(0);
  await page.getByLabel('Buscar en mis archivos').fill(title);
  await expect(rows).toHaveCount(1);
  await page.getByRole('checkbox', { name: 'Seleccionar lo filtrado' }).check();
  await expect(page.locator('.sel-count')).toHaveText('1 marcado');

  // Cambiar a «Mi música» deja lo marcado fuera del filtro, avisado y contado.
  await page.getByLabel('Buscar en mis archivos').fill('');
  await filter(page, 'Mi música').check();
  await expect(page.locator('ul.files > li:has(.badge)')).toHaveCount(0);
  await expect(mineRows.first()).toBeVisible();
  await expect(page.locator('.sel-count')).toContainText('1 marcado (1 fuera del filtro)');
  await page.getByRole('checkbox', { name: 'Seleccionar lo filtrado' }).check();
  const mineCount = await rows.count();
  await expect(page.locator('.sel-count')).toContainText(`${mineCount + 1} marcados`);
  await page.getByRole('checkbox', { name: 'Seleccionar lo filtrado' }).uncheck();
  await expect(page.locator('.sel-count')).toContainText('1 marcado (1 fuera');

  await filter(page, 'Todo').check();
  await expect(page.locator('.list-bar .count')).toHaveText(`${all} archivos`);
});

test('mide, escucha con onda y exporta una descarga y música propia a la vez', async ({ page }) => {
  const id = uniqueId().replace(/[^A-Za-z0-9]/g, '');
  const title = await download(page, `mix${id}`);
  await tab(page, 'Archivos').click();
  await filter(page, 'Descargadas').check();

  // Una descarga se mide igual que una canción propia.
  const row = rowOf(page, title);
  await row.getByRole('button', { name: /^Medir volumen de / }).click();
  await expect(row).toContainText(/-?\d+(\.\d)? LUFS|Silencio/);

  // Con un solo archivo marcado hay vista previa con onda.
  await row.getByRole('checkbox').check();
  await expect(page.getByText(/^Vista previa: /)).toBeVisible();
  await expect(page.locator('.wave canvas, .wave div').first()).toBeAttached({ timeout: 15_000 });
  await expect(page.getByText('Sin onda')).toHaveCount(0);

  // Selección mixta, con «Conservar formato».
  await filter(page, 'Todo').check();
  await rowOf(page, 'suelta.flac').getByRole('checkbox').check();
  await expect(page.getByLabel('Formato')).toHaveValue('keep');
  await expect(page.getByText(/Nunca reemplazan un archivo/)).toBeVisible();
  const send = page.getByRole('button', { name: 'Igualar 2 archivos' });

  // El primer envío (el de la música propia) llega; el segundo falla: lo ya enviado se desmarca.
  let blockExports = true;
  await page.route('**/api/exports', (route) =>
    blockExports
      ? route.fulfill({ status: 500, json: { error: { code: 'internal', message: 'Falló a propósito.' } } })
      : route.continue(),
  );
  await send.click();
  await expect(page.getByRole('alert').filter({ hasText: 'Se enviaron 1 de 2' })).toBeVisible();
  await expect(page.locator('.sel-count')).toHaveText('1 marcado');

  // Reintentar manda solo lo que faltaba: ni una copia de más.
  blockExports = false;
  const job = await queued(page, page.getByRole('button', { name: 'Igualar 1 archivo' }));
  await expect(job).toContainText('1 de 1 listos', { timeout: 30_000 });

  // De vuelta en Archivos (sin reiniciar), la descarga ya no sale: sale solo la exportada.
  await tab(page, 'Archivos').click();
  await expect(rowOf(page, 'suelta (2).flac').first()).toBeVisible();
  const exported = rowOf(page, title);
  await expect(exported).toHaveCount(1);
  await expect(exported.getByText('Descargada')).toHaveCount(0);
  await expect(page.locator('ul.files > li')).toContainText([/./]);
});

test('Cola: la carpeta de música ausente manda a Ajustes', async ({ page }) => {
  const job = {
    id: 'a'.repeat(32), type: 'export', status: 'failed', created_at: new Date().toISOString(),
    finished_at: new Date().toISOString(), error: null, total: 1, done: 0, failed: 1, retries: [],
  };
  const item = {
    id: 1, position: 1, label: 'Canal - Uno', status: 'failed', progress: 0, track_id: null,
    format: 'mp3', output_name: null, dismissed: false, error_kind: 'music_folder',
    error: 'No existe la carpeta de música. Revisa la carpeta de música en Ajustes → Tus carpetas.',
    error_detail: null, channel: null, channel_url: null, channel_avatar: null,
  };
  await page.route('**/api/jobs?*', (route) => route.fulfill({ json: [job] }));
  await page.route(`**/api/jobs/${job.id}`, (route) => route.fulfill({ json: { ...job, items: [item] } }));
  await page.goto('/');
  await tab(page, 'Cola').click();
  const card = page.locator(`article[data-job="${job.id}"]`);
  await card.getByRole('button', { name: 'Ver canciones' }).click();
  await expect(card.getByText('No existe la carpeta de música.')).toBeVisible();
  mkdirSync(SHOTS, { recursive: true });
  await card.scrollIntoViewIfNeeded();
  await page.screenshot({ path: join(SHOTS, `cola-carpeta-ausente-${page.viewportSize()?.width}.png`) });
  // El aviso de «Con errores» y la tarjeta ofrecen el mismo camino.
  const block = page.locator('#cola-errores');
  await expect(block.getByRole('button', { name: 'Abrir Ajustes' })).toBeVisible();
  await card.getByRole('button', { name: 'Abrir Ajustes' }).click();
  await expect(page.getByRole('heading', { name: 'Tus carpetas' })).toBeVisible();
});

async function exportOwn(request: APIRequestContext, names: string[]): Promise<void> {
  const { files } = await (await request.get('/api/files')).json();
  const ids = files
    .filter((file: { source: string; name: string }) => file.source === 'local' && names.includes(file.name))
    .map((file: { id: string }) => file.id);
  expect(ids).toHaveLength(names.length);
  const created = await request.post('/api/local/exports', {
    data: { files: ids, format: 'keep', mode: 'manual', gain_db: -1 },
  });
  const { job_id } = await created.json();
  await expect
    .poll(async () => (await (await request.get(`/api/jobs/${job_id}`)).json()).status, {
      timeout: 30_000,
    })
    .toBe('done');
}

test('un cambio durante la carga da una carga más al final, sin perder lo marcado', async ({
  page,
  request,
}) => {
  await tab(page, 'Archivos').click();
  await expect(rowOf(page, 'suelta.flac')).toBeVisible();
  await rowOf(page, 'rota.wav').getByRole('checkbox').check();

  let running = 0;
  let peak = 0;
  let calls = 0;
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(/\/api\/files$/, async (route) => {
    peak = Math.max(peak, ++running);
    const first = ++calls === 1;
    const response = await route.fetch(); // la foto se toma al llegar
    if (first) await held;
    running -= 1;
    await route.fulfill({ response });
  });
  await page.getByRole('button', { name: 'Recargar lista' }).click();
  await expect.poll(() => calls).toBe(1);
  await exportOwn(request, ['suelta.flac']);
  await page.waitForTimeout(500); // que llegue el aviso de la Cola
  // Mientras recarga, la lista sigue ahí y se puede marcar.
  await rowOf(page, 'propia.mp3').getByRole('checkbox').check();
  release();

  await expect(rowOf(page, 'suelta (2).flac')).toBeVisible();
  expect(peak).toBe(1);
  expect(calls).toBe(2);
  await expect(rowOf(page, 'rota.wav').getByRole('checkbox')).toBeChecked();
  await expect(rowOf(page, 'propia.mp3').first().getByRole('checkbox')).toBeChecked();
});

test('un trabajo de varias canciones relee la lista una vez, no por canción', async ({
  page,
  request,
}) => {
  await tab(page, 'Archivos').click();
  await expect(rowOf(page, 'suelta.flac')).toBeVisible();
  await page.waitForTimeout(1000); // los trabajos antiguos ya llegaron
  let calls = 0;
  page.on('request', (sent) => {
    if (/\/api\/files$/.test(sent.url())) calls += 1;
  });
  await exportOwn(request, ['suelta.flac', 'propia.mp3']); // sus peticiones no salen de la página
  await expect(rowOf(page, 'suelta (2).flac')).toBeVisible();
  await page.waitForTimeout(1000);
  expect(calls).toBe(1);
});

test('los botones del filtro no van pegados a la línea de arriba', async ({ page }) => {
  await tab(page, 'Archivos').click();
  const bar = await page.locator('.list-bar').boundingBox();
  const chip = await page.locator('.filter-chip').first().boundingBox();
  expect(chip!.y - (bar!.y + bar!.height)).toBeGreaterThanOrEqual(10);
});

const formatChip = (page: Page, name: string) =>
  page.getByRole('group', { name: 'Formato' }).getByRole('checkbox', { name: new RegExp(`^${name}`) });
const originalsChip = (page: Page) => page.getByRole('checkbox', { name: /^Solo originales/ });

test('chips de formato: solo los que hay, con contador, varios a la vez y combinados con la búsqueda', async ({
  page,
}) => {
  await tab(page, 'Archivos').click();
  await onlyMine(page);
  const rows = page.locator('ul.files > li');
  await expect(rows).toHaveCount(3);
  await expect(formatChip(page, 'FLAC')).toBeVisible();
  await expect(formatChip(page, 'WAV')).toBeVisible();
  await expect(formatChip(page, 'MP3')).toBeVisible();
  await expect(formatChip(page, 'MP4')).toHaveCount(0); // solo los formatos que existen
  await expect(page.locator('.format-filter .filter-chip', { hasText: 'FLAC' })).toContainText('1');
  await expect(page.getByRole('group', { name: 'Formato' }).getByRole('checkbox', { name: 'Todos' })).toBeChecked();

  await formatChip(page, 'FLAC').check();
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText('suelta.flac');
  await formatChip(page, 'WAV').check(); // varios a la vez
  await expect(rows).toHaveCount(2);
  await expect(page.locator('.list-bar .count')).toHaveText('2 archivos');

  // La búsqueda se combina con el formato, y «Seleccionar todo» respeta ambos.
  await page.getByLabel('Buscar en mis archivos').fill('rota');
  await expect(rows).toHaveCount(1);
  await page.getByRole('checkbox', { name: 'Seleccionar lo filtrado' }).check();
  await expect(page.locator('.sel-count')).toHaveText('1 marcado');
  await page.getByLabel('Buscar en mis archivos').fill('');
  await expect(page.locator('.sel-count')).toHaveText('1 marcado');
  const all = page.getByRole('checkbox', { name: 'Seleccionar lo filtrado' });
  await all.click(); // parcial: quita lo marcado
  await expect(page.locator('.sel-count')).toHaveText('0 marcados');
  await all.check();
  await expect(page.locator('.sel-count')).toHaveText('2 marcados');
  await all.uncheck();
  await expect(page.locator('.sel-count')).toHaveText('0 marcados');

  // «Todos» limpia la elección.
  await page.getByRole('group', { name: 'Formato' }).getByRole('checkbox', { name: 'Todos' }).check();
  await expect(rows).toHaveCount(3);
  // Un formato por sí solo: MP3.
  await formatChip(page, 'MP3').check();
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText('propia.mp3');
});

test('Solo originales: la descarga se ve y su exportación y la copia « (2)» no; se recuerda', async ({ page }) => {
  const id = uniqueId().replace(/[^A-Za-z0-9]/g, '');
  const title = await download(page, `orig${id}`);
  await tab(page, 'Archivos').click();
  await filter(page, 'Descargadas').check();
  await rowOf(page, title).getByRole('checkbox').check();
  const first = await queued(page, page.getByRole('button', { name: 'Igualar 1 archivo' }));
  await expect(first).toContainText('1 de 1 listos', { timeout: 30_000 });
  await tab(page, 'Archivos').click();
  await rowOf(page, 'suelta.flac').getByRole('checkbox').check();
  const second = await queued(page, page.getByRole('button', { name: 'Igualar 1 archivo' }));
  await expect(second).toContainText('1 de 1 listos', { timeout: 30_000 });

  await tab(page, 'Archivos').click();
  // Vista normal: sale la exportación de la descarga y la copia; la descarga se oculta.
  await expect(rowOf(page, 'suelta (2).flac')).toBeVisible();
  await expect(rowOf(page, title)).toHaveCount(1);
  await expect(rowOf(page, title).getByText('Descargada')).toHaveCount(0);

  await originalsChip(page).check();
  await expect(rowOf(page, 'suelta (2).flac')).toHaveCount(0);
  await expect(rowOf(page, 'suelta.flac')).toBeVisible();
  await expect(rowOf(page, title)).toHaveCount(1);
  await expect(rowOf(page, title).getByText('Descargada')).toBeVisible(); // ahora es la descarga
  const shown = await page.locator('ul.files > li').count();
  await expect(page.locator('.filter-chip', { hasText: 'Solo originales' })).toContainText(String(shown));

  // Combinado con formato y búsqueda.
  await formatChip(page, 'FLAC').check();
  await expect(page.locator('ul.files > li')).toHaveCount(1);
  await formatChip(page, 'FLAC').uncheck();
  await page.getByLabel('Buscar en mis archivos').fill(title);
  await expect(page.locator('ul.files > li')).toHaveCount(1);
  await page.getByLabel('Buscar en mis archivos').fill('');

  // Se recuerda entre visitas.
  await page.reload();
  await tab(page, 'Archivos').click();
  await expect(originalsChip(page)).toBeChecked();
  await expect(rowOf(page, 'suelta (2).flac')).toHaveCount(0);
  await originalsChip(page).uncheck();
  await page.reload();
  await tab(page, 'Archivos').click();
  await expect(originalsChip(page)).not.toBeChecked();
  await expect(rowOf(page, 'suelta (2).flac')).toBeVisible();
});

for (const [name, width, height] of [['escritorio', 1440, 900], ['movil', 390, 844]] as const) {
  test(`filtros de formato y Solo originales: captura ${name}`, async ({ page }) => {
    test.skip(test.info().project.name !== 'firefox', 'las capturas se hacen una vez');
    await page.setViewportSize({ width, height });
    await tab(page, 'Archivos').click();
    await expect(page.locator('ul.files > li').first()).toBeVisible();
    await originalsChip(page).check();
    await formatChip(page, 'FLAC').check();
    await formatChip(page, 'WAV').check();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    mkdirSync(SHOTS_FILTERS, { recursive: true });
    await page.screenshot({ path: join(SHOTS_FILTERS, `filtros-${name}.png`) });
  });
}

for (const width of [360, 420, 1440]) {
  test(`Archivos a ${width} px: sin desbordar y con captura`, async ({ page }) => {
    test.skip(test.info().project.name !== 'firefox', 'las capturas se hacen una vez');
    await page.setViewportSize({ width, height: 900 });
    const id = uniqueId().replace(/[^A-Za-z0-9]/g, '');
    const title = await download(page, `cap${id}`);
    await tab(page, 'Archivos').click();
    await expect(rowOf(page, title)).toBeVisible();
    await rowOf(page, title).getByRole('checkbox').check();
    await rowOf(page, 'suelta.flac').getByRole('checkbox').check();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    mkdirSync(SHOTS, { recursive: true });
    await page.screenshot({ path: join(SHOTS, `archivos-${width}.png`), fullPage: false });
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: join(SHOTS, `archivos-arriba-${width}.png`), fullPage: false });
    await filter(page, 'Descargadas').check();
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: join(SHOTS, `archivos-descargadas-${width}.png`), fullPage: false });
  });
}
