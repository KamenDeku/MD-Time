import { execFileSync } from 'node:child_process';
import { mkdirSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  expect,
  test as base,
  type APIRequestContext,
  type Locator,
  type Page,
} from '@playwright/test';

import { hideDownloads, onlyMine, resetMusic } from './music';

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
      page.on('console', (message) => {
        if (message.text().includes('Content-Security-Policy')) {
          problems.push(message.text());
        }
      });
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

/** Id propio por navegador, prueba e intento: la biblioteca se comparte. */
function uniqueId(): string {
  const { project, testId, retry, repeatEachIndex } = test.info();
  return `${project.name}-${testId.slice(-6)}-${retry}-${repeatEachIndex}`;
}

async function analyze(page: Page, query: string): Promise<void> {
  await page.getByLabel('Link del video o de la lista').fill(`https://www.youtube.com/watch?${query}`);
  await page.getByRole('button', { name: 'Analizar', exact: true }).click();
}

/** Envía un trabajo y devuelve su tarjeta: la primera de la Cola puede ser una anterior. */
async function queued(page: Page, button: Locator): Promise<Locator> {
  const response = page.waitForResponse(
    (r) => /\/api\/(local\/)?(downloads|exports)$/.test(r.url()) && r.request().method() === 'POST',
  );
  await button.click();
  const { job_id } = await (await response).json();
  return page.locator(`article[data-job="${job_id}"]`);
}

/** Lleva al final la zona que se desplaza: la lista (escritorio) o, si no hay, la página. */
async function scrollToEnd(page: Page): Promise<void> {
  await page.evaluate(() => {
    const main = [...document.querySelectorAll<HTMLElement>('[data-scroll-main]')].find(
      (el) => ['auto', 'scroll'].includes(getComputedStyle(el).overflowY) && el.scrollHeight > el.clientHeight,
    );
    if (main) main.scrollTop = main.scrollHeight;
    // En una ventana muy baja la página también hace scroll (la zona no se aplasta).
    window.scrollTo(0, document.documentElement.scrollHeight);
  });
}

function tab(page: Page, name: 'Link' | 'Cola' | 'Biblioteca' | 'Archivos' | 'Ajustes') {
  return page.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name });
}

/** Casilla de tres estados de la cabecera de una lista (con búsqueda dice «lo filtrado»). */
const selectAll = (page: Page) =>
  page.getByRole('checkbox', { name: /^Seleccionar (todo|lo filtrado)$/ });

/** FLAC: marcados (cabecera de selección) y resultados (barra de búsqueda). */
async function expectCounts(page: Page, marked: number, results: number): Promise<void> {
  await expect(page.locator('.sel-count')).toHaveText(`${marked} ${marked === 1 ? 'marcado' : 'marcados'}`);
  await expect(page.locator('.list-bar .count')).toHaveText(
    `${results} ${results === 1 ? 'resultado' : 'resultados'}`,
  );
}

/** Texto de la descripción a la que apunta aria-describedby (el tooltip propio). */
async function described(target: Locator): Promise<string> {
  return target.evaluate((el) => {
    const id = el.getAttribute('aria-describedby');
    return id ? (document.getElementById(id)?.textContent ?? '') : '';
  });
}

const dock = (page: Page) => page.getByRole('region', { name: 'Descarga' });

/** Abre el menú ⋯ de una fila de la Biblioteca y devuelve el menú. */
async function openRowMenu(page: Page, row: Locator): Promise<Locator> {
  await row.getByRole('button', { name: /^Más acciones de / }).click();
  const menu = page.getByRole('menu');
  await expect(menu).toBeVisible();
  return menu;
}

async function chooseFromMenu(page: Page, row: Locator, item: string): Promise<void> {
  const menu = await openRowMenu(page, row);
  await menu.getByRole('menuitem', { name: item }).click();
}

/** Descarga un video suelto y espera a que termine; devuelve su título. */
async function download(page: Page, id: string): Promise<string> {
  await analyze(page, `v=${id}`);
  const title = `Canción ${id}`;
  await expect(page.getByRole('heading', { name: title })).toBeVisible();
  const job = await queued(page, dock(page).getByRole('button', { name: 'Descargar' }));
  await expect(job).toContainText('1 de 1 listos');
  return title;
}

test.beforeEach(async ({ page }) => {
  await page.goto('/');
});

test.afterEach(async ({ request }) => {
  await resetMusic(request);
});

test('carga la app sin avisos de error', async ({ page }) => {
  await expect(page.getByRole('heading', { name: 'Pega un link' })).toBeVisible();
  await expect(page.getByRole('img', { name: 'MD-Time' })).toBeVisible();
  await expect(dock(page)).toContainText('Analiza un link');
  await expect(page.getByRole('alert')).toHaveCount(0);
});

test('el servidor de pruebas mantiene el control de Origin', async ({ request }) => {
  const response = await request.post('/api/analyze', {
    headers: { origin: 'http://ajena.example' },
    data: { url: 'https://www.youtube.com/watch?v=x', playlist: false },
  });
  expect(response.status()).toBe(403);
  expect((await response.json()).error.code).toBe('bad_origin');
});

test('guarda, usa y quita un acceso rápido', async ({ page }) => {
  await analyze(page, 'v=quick-link');
  await expect(page.getByRole('heading', { name: 'Canción quick-link' })).toBeVisible();

  await page.getByLabel('Nombre del acceso rápido').fill('Mi acceso');
  await page.getByRole('button', { name: 'Guardar link' }).click();
  const quick = page.getByRole('button', { name: 'Mi acceso', exact: true });
  await expect(quick).toBeVisible();

  await quick.click();
  await expect(page.getByRole('heading', { name: 'Canción quick-link' })).toBeVisible();

  await page.getByRole('button', { name: 'Quitar Mi acceso' }).click();
  await expect(quick).toHaveCount(0);
});

test('analiza una lista, marca un elemento y lo descarga', async ({ page }) => {
  const id = uniqueId();
  await analyze(page, `list=${id}`);
  await expect(page.getByRole('heading', { name: `Lista ${id}` })).toBeVisible();
  await expect(dock(page)).toContainText('3 marcados');

  await page.getByRole('button', { name: 'Desmarcar todo' }).click();
  await expect(dock(page).getByRole('button', { name: 'Descargar' })).toBeDisabled();
  await page.getByRole('checkbox', { name: `Elegir Pista 2 ${id}` }).check();
  await expect(dock(page)).toContainText('1 marcado');
  const job = await queued(page, dock(page).getByRole('button', { name: 'Descargar' }));

  await expect(page.getByRole('heading', { name: 'Cola', level: 1 })).toBeVisible();
  await expect(job).toContainText('1 de 1 listos');
  await job.getByRole('button', { name: 'Ver canciones' }).click();
  await expect(job).toContainText(`Pista 2 ${id}`);
});

test('la cola muestra el progreso en vivo y permite cancelar', async ({ page }) => {
  const id = `slow-${uniqueId()}`;
  await analyze(page, `v=${id}`);
  const job = await queued(page, dock(page).getByRole('button', { name: 'Descargar' }));

  await expect(job).toContainText(`Canción ${id}`);
  await expect(job.getByRole('progressbar', { name: `Progreso de Canción ${id}` })).toBeVisible();

  // La consola de Link sigue la misma descarga.
  await tab(page, 'Link').click();
  await expect(dock(page)).toContainText('Nivel 1 de 1');
  await dock(page).getByRole('button', { name: 'Ver cola' }).click();

  await job.getByRole('button', { name: 'Cancelar' }).click();
  await expect(job.getByRole('button', { name: 'Ver canciones' })).toBeVisible();
  await expect(job).toContainText('Cancelad');
});

test('renombra y exporta desde la biblioteca', async ({ page }) => {
  const id = uniqueId();
  const title = await download(page, id);
  const renamed = `Renombrada ${id}`;

  await tab(page, 'Biblioteca').click();
  const row = page.getByRole('listitem').filter({ hasText: title });
  await chooseFromMenu(page, row, 'Renombrar');
  const dialog = page.getByRole('dialog', { name: 'Renombrar pista' });
  await dialog.getByLabel('Título').fill(renamed);
  await dialog.getByRole('button', { name: 'Guardar' }).click();
  await expect(page.getByRole('status')).toContainText('Metadatos guardados.');

  // Se guardó en el servidor, no solo en la pantalla.
  await page.reload();
  await tab(page, 'Biblioteca').click();
  await page.getByRole('checkbox', { name: `Seleccionar ${renamed}` }).check();
  const job = await queued(page, page.getByRole('button', { name: 'Exportar 1 pista' }));

  await expect(job).toContainText('Exportación');
  await expect(job).toContainText('1 de 1 listos');
  await job.getByRole('button', { name: 'Ver canciones' }).click();
  await expect(job).toContainText(`Canal de prueba - ${renamed}.mp3`);
});

test('Link: pone nombres, se corrige uno, se aplican y la descarga los envía', async ({ page }) => {
  const id = uniqueId();
  await analyze(page, `list=${id}`);
  await expect(dock(page)).toContainText('3 marcados');
  await dock(page).getByRole('button', { name: 'Poner nombres' }).click();

  const field = (n: number) => page.getByLabel(`Nombre nuevo para Pista ${n} ${id}`, { exact: true });
  await expect(field(1)).toHaveValue(/Pista 1/);
  const statusChip = page.locator('.chip', { hasText: /^(Segura|Probable|Por revisar)$/ }).first();
  await expect.poll(() => described(statusChip)).toMatch(/^(Segura|Probable|Por revisar):/);
  await expect(page.getByRole('checkbox', { name: /^Elegir Pista/ }).first()).toBeVisible();
  // En revisión nada se descarga todavía.
  await expect(dock(page).getByRole('button', { name: 'Descargar' })).toHaveCount(0);

  await field(2).fill(`Dos ${id} - KR W`);
  await field(1).fill(`Dos ${id} - KR W`); // repetido: se resalta
  await expect(page.getByText('Nombre repetido').first()).toBeVisible();
  await field(1).fill(`Uno ${id}`);
  await page.getByRole('button', { name: `Restablecer Pista 2 ${id}` }).click();
  await expect(field(2)).toHaveValue(/Pista 2/);
  await field(2).fill(`Dos ${id} - KR W`);

  await dock(page).getByRole('button', { name: 'Aplicar nombres' }).click();
  await expect(dock(page)).toContainText('3 nombres aplicados');
  // El foco va a un destino estable, no se pierde con el botón que desaparece.
  await expect(dock(page).getByRole('button', { name: 'Editar nombres' })).toBeFocused();

  const sent = page.waitForRequest(
    (r) => r.url().endsWith('/api/downloads') && r.method() === 'POST',
  );
  const job = await queued(page, dock(page).getByRole('button', { name: 'Descargar' }));
  const body = (await sent).postDataJSON();
  const names = body.items.map((item: { name: string }) => item.name);
  expect(names[0]).toBe(`Uno ${id}`);
  expect(names[1]).toBe(`Dos ${id} - KR W`);
  expect(names).toHaveLength(3);
  await expect(job).toContainText('3 de 3 listos');
  await job.getByRole('button', { name: 'Ver canciones' }).click();
  await expect(job).toContainText(`Dos ${id} - KR W`);
});

test('Link: sin «Poner nombres» la descarga va como siempre', async ({ page }) => {
  const id = uniqueId();
  await analyze(page, `list=${id}`);
  const sent = page.waitForRequest(
    (r) => r.url().endsWith('/api/downloads') && r.method() === 'POST',
  );
  await queued(page, dock(page).getByRole('button', { name: 'Descargar' }));
  const body = (await sent).postDataJSON();
  expect(body.items.every((item: object) => !('name' in item))).toBe(true);
});

test('con 500 elementos la consola sigue fija y no tapa el final', async ({ page }) => {
  const id = `500-${uniqueId()}`;
  await analyze(page, `list=${id}`);
  await expect(page.getByRole('checkbox', { name: /^Elegir Pista/ })).toHaveCount(500);
  await expect(dock(page)).toContainText('500 marcados');

  const viewport = page.viewportSize()!;
  const bottomGap = async () => {
    const box = (await dock(page).boundingBox())!;
    return Math.abs(box.y + box.height - viewport.height);
  };
  expect(await bottomGap()).toBeLessThanOrEqual(1);

  // El foco en el último elemento lo deja por encima de la consola.
  const last = page.getByRole('checkbox', { name: `Elegir Pista 500 ${id}` });
  await page.getByRole('checkbox', { name: `Elegir Pista 499 ${id}` }).focus();
  await page.keyboard.press('Tab');
  await expect(last).toBeFocused();
  await expect(last).toBeInViewport();

  await expect
    .poll(async () => {
      await scrollToEnd(page);
      const row = (await page.getByRole('listitem').last().boundingBox())!;
      const panel = (await dock(page).boundingBox())!;
      return row.y + row.height - panel.y;
    })
    .toBeLessThanOrEqual(0);
  expect(await bottomGap()).toBeLessThanOrEqual(1);
  await expect(dock(page).getByRole('button', { name: 'Descargar' })).toBeInViewport();

  // Poner nombres, revisar y aplicar con 500: se mide que no se atasque.
  // En GitHub el servidor compartido tarda más: margen de 15 s solo en CI.
  const limit = process.env.CI ? 15_000 : 5000;
  const started = Date.now();
  await dock(page).getByRole('button', { name: 'Poner nombres' }).click();
  const field = page.getByLabel(`Nombre nuevo para Pista 500 ${id}`, { exact: true });
  await expect(field).toBeVisible({ timeout: limit });
  const namesMs = Date.now() - started;
  console.log(`Poner nombres con 500 elementos: ${namesMs} ms`);
  expect(namesMs).toBeLessThan(limit);

  const typedAt = Date.now();
  await field.fill(`Corregida ${id}`);
  await expect(field).toHaveValue(`Corregida ${id}`);
  const typedMs = Date.now() - typedAt;
  console.log(`Escribir en un campo con 500 en revisión: ${typedMs} ms`);
  expect(typedMs).toBeLessThan(process.env.CI ? 15_000 : 3000);

  await dock(page).getByRole('button', { name: 'Aplicar nombres' }).click();
  await expect(dock(page).getByRole('button', { name: 'Editar nombres' })).toBeFocused();
  await expect(dock(page)).toContainText('500 nombres aplicados');

  // La consola fija sigue sin tapar el final de la lista en revisión.
  await expect
    .poll(async () => {
      await scrollToEnd(page);
      const row = (await page.getByRole('listitem').last().boundingBox())!;
      const panel = (await dock(page).boundingBox())!;
      return row.y + row.height - panel.y;
    })
    .toBeLessThanOrEqual(0);
  expect(await bottomGap()).toBeLessThanOrEqual(1);
});

test('la cabecera cabe en una fila de 360 a 900 px', async ({ page }) => {
  for (const width of [360, 620, 900]) {
    await page.setViewportSize({ width, height: 700 });
    const header = (await page.getByRole('banner').boundingBox())!;
    const logo = (await page.getByRole('img', { name: 'MD-Time' }).boundingBox())!;
    const nav = (await page.getByRole('navigation', { name: 'Secciones' }).boundingBox())!;

    // El logo no se esconde nunca y todo cabe en la misma fila.
    expect(logo.width).toBeGreaterThan(0);
    expect(logo.x + logo.width).toBeLessThanOrEqual(nav.x);
    expect(nav.x + nav.width).toBeLessThanOrEqual(width);
    expect(nav.y).toBeGreaterThanOrEqual(header.y);
    expect(nav.y + nav.height).toBeLessThanOrEqual(header.y + header.height);
    for (const name of ['Link', 'Cola', 'Biblioteca', 'Archivos', 'Ajustes'] as const) {
      await expect(tab(page, name)).toBeInViewport({ ratio: 1 });
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
      width,
    );
  }
});

test('los avatares se piden solo para las filas visibles y una vez por canal', async ({ page }) => {
  const asked: string[] = [];
  page.on('request', (request) => {
    if (request.url().endsWith('/api/channels/avatar')) {
      asked.push(request.postDataJSON().url);
    }
  });
  const id = `500-${uniqueId()}`;
  await analyze(page, `list=${id}`);
  const first = page.getByRole('listitem').filter({ hasText: `Pista 1 ${id}` });
  await expect(first).toContainText(`Canal ${id}-1`);
  await expect(first.locator('img.avatar')).toBeVisible();
  await page.waitForTimeout(500);
  expect(asked.length).toBeGreaterThan(0);
  expect(asked.length).toBeLessThan(60);
  expect(new Set(asked).size).toBe(asked.length);
});

/** Descarga, abre el editor desde la biblioteca y espera la onda. */
async function openEditor(page: Page, id: string, mode: 'audio' | 'video'): Promise<string> {
  await analyze(page, `v=${id}`);
  const title = `Canción ${id}`;
  await expect(page.getByRole('heading', { name: title })).toBeVisible();
  if (mode === 'video') {
    await dock(page).getByRole('radio', { name: 'Video' }).check();
  }
  const job = await queued(page, dock(page).getByRole('button', { name: 'Descargar' }));
  await expect(job).toContainText('1 de 1 listos');
  await tab(page, 'Biblioteca').click();
  const row = page.getByRole('listitem').filter({ hasText: title });
  await expect(row).toContainText('Canal de prueba');
  await expect(row.locator('img.avatar')).toBeVisible();
  await row.getByRole('button', { name: 'Editar' }).click();
  await expect(page.getByRole('heading', { name: 'Editor', level: 1 })).toBeVisible();
  await expect(page.getByRole('img', { name: 'Onda de audio' }).locator('canvas').first()).toBeAttached();
  await expect(page.getByRole('button', { name: 'Escuchar recorte' })).toBeEnabled();
  return title;
}

test('edita audio: recorte con teclado, escucha, datos, portada y exportación', async ({ page }) => {
  const id = uniqueId();
  await openEditor(page, id, 'audio');

  const start = page.getByLabel('Inicio', { exact: true });
  const end = page.getByLabel('Fin', { exact: true });
  await expect(end).toHaveValue('0:10.000');
  await start.fill('2');
  await start.press('Enter');
  await start.press('ArrowUp');
  await expect(start).toHaveValue('0:02.100');
  await end.fill('0:03');
  await end.press('Enter');
  await expect(end).toHaveValue('0:03.000');

  // Suena desde el inicio y se detiene en el fin.
  await page.getByRole('button', { name: 'Escuchar recorte' }).click();
  const position = () => page.locator('audio').evaluate((a: HTMLAudioElement) => [a.paused, a.currentTime]);
  await expect.poll(position).toEqual([true, expect.closeTo(3, 1)]);

  await page.getByLabel('Nombre', { exact: true }).fill(`Editada ${id}`);
  await page.getByLabel('Álbum').fill('Disco');
  await page.getByRole('button', { name: 'Guardar datos' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Datos guardados.' })).toBeVisible();

  await page.getByLabel(/Subir portada/).setInputFiles({ name: 'x.png', mimeType: 'image/png', buffer: PNG });
  await expect(page.getByRole('img', { name: 'Portada actual' })).toBeVisible();
  await page.getByRole('button', { name: 'Quitar portada subida' }).click();
  await expect(page.getByRole('img', { name: 'Portada actual' })).toHaveCount(0);

  await page.getByRole('radio', { name: /^Automático/ }).check();
  const request = page.waitForRequest('**/api/exports');
  const job = await queued(page, page.getByRole('button', { name: 'Exportar 1 archivo' }));
  expect((await request).postDataJSON()).toMatchObject({
    tracks: [{ trim: { start: 2.1, end: 3 }, metadata: { album: 'Disco' } }],
    formats: ['mp3'],
    loudness: { enabled: true, target_lufs: -14 },
  });
  await expect(job).toContainText('1 de 1 listos');
  await job.getByRole('button', { name: 'Ver canciones' }).click();
  await expect(job).toContainText(`Canal de prueba - Editada ${id}.mp3`);
});

test('edita video y exporta el recorte en MP4', async ({ page }) => {
  const title = await openEditor(page, uniqueId(), 'video');
  await expect(page.locator('video')).toBeVisible();
  const end = page.getByLabel('Fin', { exact: true });
  await end.fill('0:04');
  await end.press('Enter');
  await page.getByRole('checkbox', { name: 'MP3' }).uncheck();
  await page.getByRole('checkbox', { name: 'MP4' }).check();
  const job = await queued(page, page.getByRole('button', { name: 'Exportar 1 archivo' }));
  await expect(job).toContainText('1 de 1 listos', { timeout: 20_000 });
  await job.getByRole('button', { name: 'Ver canciones' }).click();
  await expect(job).toContainText(`${title}.mp4`);
});

test('el recorte se detiene sin requestAnimationFrame y aunque play() no resuelva', async ({ page }) => {
  // Como una pestaña en segundo plano, o un Firefox sin salida de audio.
  await page.addInitScript(() => {
    const play = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function () {
      void play.call(this);
      return new Promise<void>(() => {});
    };
  });
  await page.reload();
  await openEditor(page, uniqueId(), 'audio');
  await page.evaluate(() => (window.requestAnimationFrame = () => 0));
  const end = page.getByLabel('Fin', { exact: true });
  await end.fill('0:01');
  await end.press('Enter');
  const position = () => page.locator('audio').evaluate((a: HTMLAudioElement) => [a.paused, a.currentTime]);
  for (let round = 0; round < 2; round += 1) {
    await page.getByRole('button', { name: 'Escuchar recorte' }).click();
    await expect.poll(position).toEqual([true, expect.closeTo(1, 1)]);
  }
});

test('una lista de trabajos atrasada no pisa el estado final de la Cola', async ({ page }) => {
  let stale = false;
  await page.route(/\/api\/jobs\?limit=/, async (route) => {
    const response = await route.fetch();
    if (!stale) {
      return route.fulfill({ response });
    }
    // Foto de cuando el trabajo aún corría, entregada después del evento "done".
    stale = false;
    const jobs = await response.json();
    await new Promise((resolve) => setTimeout(resolve, 1500));
    await route.fulfill({
      json: jobs.map((job: object) => ({ ...job, status: 'running', done: 0 })),
    });
  });
  await analyze(page, `v=${uniqueId()}`);
  stale = true;
  const job = await queued(page, dock(page).getByRole('button', { name: 'Descargar' }));
  await expect.poll(() => stale).toBe(false);
  await page.waitForTimeout(2500);
  await expect(job).toContainText('1 de 1 listos');
  await expect(job).toContainText('Terminado');
});

test('iguala el volumen de archivos propios, con error por archivo', async ({ page }) => {
  await tab(page, 'Archivos').click();
  await expect(page.getByRole('heading', { name: 'Mis archivos' })).toBeVisible();
  await onlyMine(page);
  const boxes = page.getByRole('checkbox', { name: /^Seleccionar .+\.(flac|mp3|wav)$/ });
  await expect(boxes).toHaveCount(3);

  const search = page.getByLabel('Buscar en mis archivos');
  await search.fill('discos');
  await expect(boxes).toHaveCount(1);
  await search.fill('');

  await page.getByRole('button', { name: 'Medir volumen de suelta.flac' }).click();
  const row = page.getByRole('listitem').filter({ hasText: 'suelta.flac' });
  await expect(row).toContainText(/-\d+(\.\d)? LUFS/);

  await selectAll(page).check();
  await expect(page.getByLabel('Objetivo (LUFS)')).toHaveValue('-14');
  // Con audio marcado no se puede pedir video.
  await expect(page.getByRole('option', { name: 'MP4' })).toBeDisabled();
  const job = await queued(page, page.getByRole('button', { name: 'Igualar 3 archivos' }));

  await expect(job).toContainText('2 de 3 listos', { timeout: 20_000 });
  await job.getByRole('button', { name: 'Ver canciones' }).click();
  await expect(job).toContainText(/Discos\/propia( \(\d+\))?\.mp3/);
  await expect(job).toContainText('rota.wav');
  await expect(job).toContainText('Terminado con 1 error');
  const errors = page.locator('#cola-errores');
  await expect(errors).toBeVisible();
  const failedRow = errors.locator(`li[data-job="${await job.getAttribute('data-job')}"]`);
  const retried = page.waitForResponse(
    (response) =>
      /\/api\/jobs\/[^/]+\/retry$/.test(response.url()) &&
      response.request().method() === 'POST',
  );
  await failedRow.getByRole('button', { name: 'Reintentar rota.wav' }).click();
  expect((await (await retried).json()).job_id).toBeTruthy();
});

test('vista previa de Archivos solo con un archivo marcado', async ({ page }) => {
  await tab(page, 'Archivos').click();
  await expect(page.getByRole('heading', { name: 'Mis archivos' })).toBeVisible();
  const peaks: string[] = [];
  page.on('request', (request) => {
    if (/\/api\/local\/[^/]+\/peaks$/.test(request.url())) peaks.push(request.url());
  });

  const suelta = page.getByRole('checkbox', { name: 'Seleccionar suelta.flac' });
  const propia = page.getByRole('checkbox', { name: 'Seleccionar propia.mp3' });

  await suelta.check();
  await expect(page.locator('audio.local-preview')).toHaveCount(1);
  await expect(page.getByRole('img', { name: 'Onda de audio' })).toBeVisible();
  await expect.poll(() => peaks.length).toBe(1);

  await propia.check();
  await expect(page.locator('audio.local-preview')).toHaveCount(0);
  await expect(page.getByRole('img', { name: 'Onda de audio' })).toHaveCount(0);
  await expect(
    page.getByText('Vista previa disponible con un solo archivo marcado.'),
  ).toBeVisible();
  await expect.poll(() => peaks.length).toBe(1);

  await page.getByRole('radio', { name: 'Manual (dB)' }).check();
  const field = page.getByLabel(/^Ganancia \(dB/);
  await field.fill('3');
  await field.press('Enter');
  await expect(
    page.getByText('No se revisó el pico de los marcados: con ganancia positiva pueden saturar.'),
  ).toBeVisible();

  await propia.uncheck();
  await expect(page.locator('audio.local-preview')).toHaveCount(1);
});

test('la cola pone los errores arriba, avisa en ámbar y reintenta sin la petición original', async ({
  page,
}) => {
  await page.setViewportSize({ width: 620, height: 500 });
  await tab(page, 'Archivos').click();
  await expect(page.getByRole('heading', { name: 'Mis archivos' })).toBeVisible();
  await page.getByRole('checkbox', { name: 'Seleccionar rota.wav' }).check();
  await page.getByRole('checkbox', { name: 'Seleccionar suelta.flac' }).check();
  const job = await queued(page, page.getByRole('button', { name: 'Igualar 2 archivos' }));

  await expect(job).toContainText('1 de 2 listos', { timeout: 20_000 });
  await expect(job).toContainText('Terminado con 1 error');

  const errors = page.locator('#cola-errores');
  await expect(errors).toBeVisible();
  const jobId = await job.getAttribute('data-job');
  const row = errors.locator(`li[data-job="${jobId}"]`);
  await expect(row).toContainText('rota.wav');
  await expect(row).toContainText('Exportación');
  await expect(row.locator('.error-text')).toHaveText(/.+/);
  // El bloque va antes que los trabajos y el resumen queda fijo bajo la cabecera.
  expect((await errors.boundingBox())!.y).toBeLessThan((await job.boundingBox())!.y);
  const summary = page.getByRole('navigation', { name: 'Resumen de la cola' });
  await expect(summary).toContainText('con error');
  const header = (await page.getByRole('banner').boundingBox())!;
  await page.evaluate(() => window.scrollTo(0, 400));
  expect(Math.abs((await summary.boundingBox())!.y - header.height)).toBeLessThanOrEqual(1);

  const itemId = Number(await row.getAttribute('data-item'));
  const retried = page.waitForResponse(
    (response) =>
      /\/api\/jobs\/[^/]+\/retry$/.test(response.url()) &&
      response.request().method() === 'POST',
  );
  await row.getByRole('button', { name: 'Reintentar rota.wav' }).click();
  const response = await retried;
  expect(response.request().postDataJSON().item_ids).toHaveLength(1);
  const { job_id } = await response.json();
  // El reintento ya no es otra tarjeta: va dentro de la del trabajo original.
  await expect(page.locator(`article[data-job="${job_id}"]`)).toHaveCount(0);
  const retriesButton = job.getByRole('button', { name: 'Reintentos: 1' });
  await expect(retriesButton).toBeVisible();

  // El error original deja de ofrecerse; el trabajo nuevo trae su propio error.
  await expect(row).toHaveCount(0);
  await expect(errors.locator(`li[data-job="${job_id}"]`)).toHaveCount(1);
  // Ya terminó: la lista no se abre sola y el clic la abre.
  await expect(retriesButton).toHaveAttribute('aria-expanded', 'false');
  await retriesButton.click();
  await expect(retriesButton).toHaveAttribute('aria-expanded', 'true');
  await expect(job.locator(`li[data-retry="${job_id}"]`)).toContainText('0 de 1 listos');
  // Un segundo intento sobre el mismo elemento ya no crea trabajos.
  const again = await page.request.post(`/api/jobs/${jobId}/retry`, {
    data: { item_ids: [itemId] },
  });
  expect(again.status()).toBe(422);
});

test('un clic en Reintentos manda aunque el reintento siga activo', async ({ page }) => {
  const id = uniqueId();
  const jobId = await apiDownload(page, [`unavail-${id}`]);
  await page.reload();
  await tab(page, 'Cola').click();
  const job = page.locator(`article[data-job="${jobId}"]`);
  const row = page.locator('#cola-errores').locator(`li[data-job="${jobId}"]`);
  await expect(row).toHaveCount(1);

  // Hasta soltar `held`, la lista presenta el reintento como activo: el clic
  // llega con la lista abierta sola, sin depender del instante.
  let held = true;
  await page.route(/\/api\/jobs\?limit=/, async (route) => {
    const jobs = await (await route.fetch()).json();
    for (const entry of jobs) {
      for (const retry of entry.retries ?? []) {
        if (held) {
          retry.status = 'running';
        }
      }
    }
    await route.fulfill({ json: jobs });
  });

  const retried = page.waitForResponse(
    (response) =>
      /\/api\/jobs\/[^/]+\/retry$/.test(response.url()) &&
      response.request().method() === 'POST',
  );
  await row.getByRole('button', { name: `Reintentar Pista unavail-${id}` }).click();
  const { job_id: retryId } = await (await retried).json();

  const button = job.getByRole('button', { name: 'Reintentos: 1' });
  await expect(button).toHaveAttribute('aria-expanded', 'true');
  await expect(job.locator(`li[data-retry="${retryId}"]`)).toContainText('0 de 1 listos');

  await button.click();
  await expect(button).toHaveAttribute('aria-expanded', 'false');
  await expect(job.locator('[data-retry]')).toHaveCount(0);

  // Al terminar de verdad y refrescar la lista, sigue cerrada porque la cerró el usuario.
  held = false;
  const other = await apiDownload(page, [`aviso-${id}`]);
  await expect(page.locator(`article[data-job="${other}"]`)).toBeVisible();
  await expect(button).toHaveAttribute('aria-expanded', 'false');
  await expect(job.locator('[data-retry]')).toHaveCount(0);

  await button.click();
  await expect(button).toHaveAttribute('aria-expanded', 'true');
  await expect(job.locator(`li[data-retry="${retryId}"]`)).toContainText('0 de 1 listos');

  // Limpia: estas tarjetas no deben salir en el bloque de errores de otras pruebas.
  expect((await page.request.post(`/api/jobs/${jobId}/hide`, { data: {} })).ok()).toBe(true);
  expect((await page.request.post(`/api/jobs/${other}/hide`, { data: {} })).ok()).toBe(true);
});

test('traduce errores de descarga, pliega el original y quita los no disponibles', async ({
  page,
}) => {
  let jobId: string | undefined;
  try {
    const created = await page.request.post('/api/downloads', {
      data: {
        mode: 'audio',
        items: [
          { url: 'https://www.youtube.com/watch?v=unavail-e2e-1', title: 'No disponible uno' },
          { url: 'https://www.youtube.com/watch?v=unavail-e2e-2', title: 'No disponible dos' },
          { url: 'https://www.youtube.com/watch?v=bot-e2e', title: 'Anti-bots' },
        ],
      },
    });
    expect(created.status()).toBe(202);
    jobId = (await created.json()).job_id;
    await expect
      .poll(async () => (await (await page.request.get(`/api/jobs/${jobId}`)).json()).status, {
        timeout: 10_000,
      })
      .toBe('failed');

    await page.reload();
    await tab(page, 'Cola').click();
    const errors = page.locator('#cola-errores');
    await expect(errors).toBeVisible();
    const rows = errors.locator(`li[data-job="${jobId}"]`);
    await expect(rows).toHaveCount(3);
    await expect(errors).toContainText('2 no disponibles');
    await expect(errors).toContainText('1 por verificación anti-bots de YouTube');

    const botRow = rows.filter({ hasText: 'Anti-bots' });
    await expect(botRow).toContainText(
      'YouTube pidió verificar que no eres un bot. Espera un rato y reintenta.',
    );
    await expect(botRow).not.toContainText('\x1b');
    const details = botRow.locator('details');
    expect(await details.evaluate((node: HTMLDetailsElement) => node.open)).toBe(false);
    await details.locator('summary').click();
    await expect(details).toContainText('Sign in to confirm you’re not a bot');

    const unavailable = rows.filter({ hasText: 'No disponible' });
    await expect(unavailable).toHaveCount(2);
    for (const row of await unavailable.all()) {
      await expect(row).toContainText('El video ya no está disponible.');
      await expect(row).not.toContainText('\x1b');
      await expect(row.locator('details')).toContainText('Video unavailable');
    }

    await errors.getByRole('button', { name: 'Quitar los no disponibles' }).click();
    await expect(rows).toHaveCount(1);
    await expect(errors).not.toContainText('no disponible');
    await expect(errors).toContainText('1 por verificación anti-bots de YouTube');
  } finally {
    if (jobId) {
      const detail = await (await page.request.get(`/api/jobs/${jobId}`)).json();
      const itemIds = detail.items
        .filter((item: { status: string; dismissed: boolean }) => item.status === 'failed' && !item.dismissed)
        .map((item: { id: number }) => item.id);
      if (itemIds.length > 0) {
        await page.request.post(`/api/jobs/${jobId}/dismiss`, {
          data: { item_ids: itemIds },
        });
      }
    }
  }
});

test('muestra la barra de scroll y las rutas sin abrir ventanas', async ({ page }) => {
  // 30 canciones: con la lista compacta, 3 caben sin desplazar y no habría barra que mover.
  const id = `scroll-${uniqueId()}-long30`;
  await analyze(page, `list=${id}`);
  const bar = page.locator('.scroll-progress > div');
  await expect.poll(() => bar.getAttribute('style')).toContain('scaleX(0)');
  // Escritorio: la zona que se desplaza es la lista de resultados; en móvil, la página.
  await page.evaluate(() => {
    const main = document.querySelector('[data-scroll-main]') as HTMLElement | null;
    if (main && getComputedStyle(main).overflowY === 'auto') main.scrollTop = main.scrollHeight;
    else window.scrollTo(0, document.documentElement.scrollHeight);
  });
  await expect
    .poll(async () => {
      await page.evaluate(() => {
        const main = document.querySelector('[data-scroll-main]') as HTMLElement | null;
        if (main && getComputedStyle(main).overflowY === 'auto') main.scrollTop = main.scrollHeight;
        else window.scrollTo(0, document.documentElement.scrollHeight);
      });
      return bar.getAttribute('style');
    })
    .toContain('scaleX(1)');

  await tab(page, 'Archivos').click();
  await expect(page.getByRole('heading', { name: 'Mis archivos' })).toBeVisible();
  await page
    .getByRole('listitem')
    .filter({ hasText: 'suelta.flac' })
    .getByRole('button', { name: 'Mostrar en carpeta' })
    .click();
  await expect(page.getByRole('status')).toContainText('Ruta:');
});

/** Crea archivos en la música TEMPORAL del servidor de pruebas y los borra al final. */
async function withMusic(
  request: APIRequestContext,
  names: string[],
  run: (folder: string) => Promise<void>,
): Promise<void> {
  const { data_dir } = await (await request.get('/api/settings')).json();
  expect(data_dir).toContain('musica-e2e-');
  const folder = join(data_dir, 'mi-musica', `nombres-${uniqueId()}`);
  mkdirSync(folder);
  try {
    // Contenido distinto: así se ve que ningún renombrado pisa a otro.
    names.forEach((name) => writeFileSync(join(folder, name), name));
    await run(folder);
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
}

async function openNames(page: Page): Promise<void> {
  await tab(page, 'Archivos').click();
  await page.getByRole('tab', { name: 'Ordenar nombres' }).click();
  await page.getByRole('button', { name: 'Poner nombres', exact: true }).click();
}

test('ordena nombres: analiza, avisa del conflicto, aplica y deshace', async ({ page, request }) => {
  const id = uniqueId();
  const good = `Rola ${id} - KR Ex-aid`;
  const taken = `Choque ${id} - KR Ex-aid`;
  const owner = `Choque ${id} - KR Ex-Aid`;
  const unknown = `Nada ${id}`;
  const all = [good, taken, owner, unknown].map((name) => `${name}.mp3`);

  await withMusic(request, all, async (folder) => {
    const files = () => readdirSync(folder).sort();
    await openNames(page);
    await expect(page.getByRole('status').filter({ hasText: 'Analizando' })).toContainText(
      /\d+\s+de\s+\d+\s+·\s+100 %/,
    );
    await page.getByLabel('Buscar propuestas').fill(id);
    const mark = (name: string) => page.getByRole('checkbox', { name: `Marcar ${name}.mp3`, exact: true });
    const nameField = (name: string) => page.getByLabel(`Nombre nuevo para ${name}.mp3`, { exact: true });

    // Solo la segura sin conflicto viene marcada.
    await expect(mark(good)).toBeChecked();
    await expect(mark(taken)).not.toBeChecked();
    await expect(mark(unknown)).toBeDisabled();
    await expect(page.getByRole('listitem').filter({ has: mark(taken) })).toContainText(
      'Nombre repetido',
    );

    await page.getByRole('button', { name: 'Desmarcar lo filtrado' }).click();
    await expect(page.getByRole('button', { name: 'Aplicar 0' })).toBeDisabled();
    await nameField(unknown).fill(`Nada ${id} - KR W`);
    await page.getByRole('button', { name: 'Marcar lo filtrado', exact: true }).click();
    expect(files()).toEqual([...all].sort()); // nada cambia sin aplicar
    await page.getByRole('button', { name: 'Aplicar 3' }).click();

    const result = page.getByRole('region', { name: 'Resultado' });
    await expect(result).toContainText('2 renombrados, 1 omitidos');
    await expect(result).toContainText(`${taken}.mp3: Ya existe un archivo con ese nombre.`);
    expect(files()).toEqual(
      [`Rola ${id} - KR Ex-Aid`, taken, owner, `Nada ${id} - KR W`].map((n) => `${n}.mp3`).sort(),
    );

    await page.getByRole('button', { name: 'Deshacer el último lote (2)' }).click();
    await page
      .getByRole('dialog', { name: 'Deshacer el último lote' })
      .getByRole('button', { name: 'Deshacer' })
      .click();
    await expect(result).toContainText('2 renombrados, 0 omitidos');
    expect(files()).toEqual([...all].sort());
  });
});

test('ordena nombres: pone nombres, corrige, aplica sin diálogo y deshace desde el aviso', async ({
  page,
  request,
}) => {
  const id = uniqueId();
  const good = `Rola ${id} - KR Ex-aid`;
  const other = `Otra ${id} - KR Ex-aid`;
  const unknown = `Nada ${id}`;
  const all = [good, other, unknown].map((name) => `${name}.mp3`);

  await withMusic(request, all, async (folder) => {
    const files = () => readdirSync(folder).sort();
    await openNames(page);
    await page.getByLabel('Buscar propuestas').fill(id);
    const mark = (name: string) => page.getByRole('checkbox', { name: `Marcar ${name}.mp3`, exact: true });
    const nameField = (name: string) => page.getByLabel(`Nombre nuevo para ${name}.mp3`, { exact: true });

    // Los nombres ya vienen escritos y marcados; lo «Por revisar» sale primero.
    await expect(nameField(good)).toHaveValue(`Rola ${id} - KR Ex-Aid`);
    await expect(mark(good)).toBeChecked();
    await expect(mark(other)).toBeChecked();
    await expect(page.getByRole('listitem').first()).toContainText(`${unknown}.mp3`);

    // Se corrige a mano, se restablece y se vuelve a corregir.
    await nameField(other).fill('Otro nombre');
    await page.getByRole('button', { name: `Restablecer ${other}.mp3` }).click();
    await expect(nameField(other)).toHaveValue(`Otra ${id} - KR Ex-Aid`);
    await nameField(other).fill(`Otra ${id} - KR W`);
    await nameField(unknown).fill(`Nada ${id} - KR W`);
    await expect(mark(unknown)).not.toBeChecked();
    expect(files()).toEqual([...all].sort()); // nada cambia sin aplicar

    await page.getByRole('button', { name: 'Desmarcar lo filtrado' }).click();
    await expect(page.getByRole('button', { name: 'Aplicar 0' })).toBeDisabled();
    await page.getByRole('button', { name: 'Marcar seguras' }).click();
    await expect(mark(good)).toBeChecked();
    await expect(mark(other)).toBeChecked();
    await expect(mark(unknown)).not.toBeChecked();
    // Mayús+clic marca el tramo entre dos filas.
    await page.getByRole('button', { name: 'Desmarcar lo filtrado' }).click();
    await mark(unknown).click();
    await mark(good).click({ modifiers: ['Shift'] });
    await expect(page.getByRole('button', { name: 'Aplicar 3' })).toBeVisible();

    await page.getByRole('button', { name: 'Aplicar 3' }).click(); // sin diálogo
    await expect(page.getByRole('dialog')).toHaveCount(0);
    const toast = page.getByRole('status').filter({ hasText: 'archivos renombrados' });
    await expect(toast).toBeVisible();
    // El foco se queda en un destino estable tras aplicar.
    await expect(toast.getByRole('button', { name: 'Deshacer' })).toBeFocused();
    expect(files()).toEqual(
      [`Rola ${id} - KR Ex-Aid`, `Otra ${id} - KR W`, `Nada ${id} - KR W`]
        .map((n) => `${n}.mp3`)
        .sort(),
    );

    await toast.getByRole('button', { name: 'Deshacer' }).click();
    await expect(page.getByRole('region', { name: 'Resultado' })).toContainText(
      '3 renombrados, 0 omitidos',
    );
    expect(files()).toEqual([...all].sort());
  });
});

test('ordena nombres: Mayús+clic marca y desmarca un rango', async ({ page, request }) => {
  const id = uniqueId();
  const names = Array.from({ length: 5 }, (_, n) => `Pista ${n + 1} ${id} - KR Ex-aid.mp3`);

  await withMusic(request, names, async () => {
    await openNames(page);
    await page.getByLabel('Buscar propuestas').fill(id);
    const mark = (n: number) =>
      page.getByRole('checkbox', { name: `Marcar Pista ${n} ${id} - KR Ex-aid.mp3`, exact: true });
    await expect(page.getByRole('button', { name: 'Aplicar 5' })).toBeEnabled();

    await page.getByRole('button', { name: 'Desmarcar lo filtrado' }).click();
    await expect(page.getByRole('button', { name: 'Aplicar 0' })).toBeDisabled();

    await mark(1).click();
    await expect(page.getByRole('button', { name: 'Aplicar 1' })).toBeEnabled();
    await mark(4).click({ modifiers: ['Shift'] });
    await expect(page.getByRole('button', { name: 'Aplicar 4' })).toBeEnabled();
    await expect(mark(1)).toBeChecked();
    await expect(mark(2)).toBeChecked();
    await expect(mark(3)).toBeChecked();
    await expect(mark(4)).toBeChecked();
    await expect(mark(5)).not.toBeChecked();

    // Con el rango ya marcado, Mayús+clic lo desmarca.
    await mark(2).click({ modifiers: ['Shift'] });
    await expect(page.getByRole('button', { name: 'Aplicar 1' })).toBeEnabled();
    await expect(mark(1)).toBeChecked();
    await expect(mark(2)).not.toBeChecked();
    await expect(mark(3)).not.toBeChecked();
    await expect(mark(4)).not.toBeChecked();
  });
});

test('ordena nombres con 1400 archivos: dibuja por páginas y marca todo lo filtrado', async ({
  page,
  request,
}) => {
  const names = Array.from({ length: 1400 }, (_, n) => `Pista ${n} - KR Ex-aid.mp3`);
  await withMusic(request, names, async () => {
    await openNames(page);
    await expect(page.getByRole('checkbox', { name: /^Marcar Pista/ }).first()).toBeChecked();
    await expect(page.getByText('Página 1 de 15')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Aplicar 1400' })).toBeEnabled();
    await page.getByRole('button', { name: 'Desmarcar lo filtrado' }).click();
    await expect(page.getByRole('button', { name: 'Aplicar 0' })).toBeDisabled();
    await page.getByLabel('Filtrar por estado').selectOption('segura');
    await page.getByRole('button', { name: 'Marcar lo filtrado', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Aplicar 1400' })).toBeEnabled();

    // Barras fijas: el submenú y la barra de acciones no se pierden al bajar.
    await page.setViewportSize({ width: 620, height: 500 });
    await page.evaluate(() => window.scrollTo(0, 1200));
    const header = (await page.getByRole('banner').boundingBox())!;
    const subnav = (await page.getByRole('tablist', { name: 'Mis archivos' }).boundingBox())!;
    const bar = (await page.locator('.toolbar-fixed').boundingBox())!;
    expect(Math.abs(subnav.y - header.height)).toBeLessThanOrEqual(1);
    expect(Math.abs(bar.y - (header.height + subnav.height))).toBeLessThanOrEqual(1);
    await expect(page.getByRole('button', { name: 'Aplicar 1400' })).toBeInViewport();
  });
});

test('identifica en YouTube, sugiere sin marcar y recuerda el origen', async ({ page, request }) => {
  const id = uniqueId();
  const found = `Luz ${id}`;
  const none = `nada ${id}`;
  await withMusic(request, [`${found}.mp3`, `${none}.mp3`], async () => {
    await openNames(page);
    await page.getByLabel('Buscar propuestas').fill(id);
    const mark = page.getByRole('checkbox', { name: `Marcar ${found}.mp3`, exact: true });
    await page.getByRole('checkbox', { name: `Marcar ${found}.mp3`, exact: true }).waitFor();
    await page.getByRole('button', { name: /^Identificar en YouTube los por revisar/ }).click();
    const dialog = page.getByRole('dialog', { name: 'Identificar en YouTube' });
    await expect(dialog).toContainText('Solo se envía el nombre limpio');
    await dialog.getByRole('button', { name: 'Buscar' }).click();

    const banner = page.getByRole('group', { name: 'Identificación' });
    await expect(banner).toContainText('Identificación terminada', { timeout: 20_000 });
    await expect(banner).toContainText('100 %');
    const field = page.getByLabel(`Nombre nuevo para ${found}.mp3`, { exact: true });
    await expect(field).toHaveValue(`${found} - Serie Falsa`);
    await expect(mark).not.toBeChecked();
    const row = page.getByRole('listitem').filter({ has: mark });
    await expect(row).toContainText('Sugerencia de YouTube: revísala');
    await expect(page.getByRole('status').filter({ hasText: 'probable sin marcar' })).toBeVisible();
    await page.getByRole('button', { name: 'Marcar también estas' }).click();
    await expect(mark).toBeChecked();
    await expect(page.getByRole('status').filter({ hasText: 'sin marcar' })).toHaveCount(0);
    await expect(row).toContainText('YouTube: 2 resultados');
    await expect(row.getByRole('link', { name: 'Ver resultado' })).toHaveAttribute(
      'href',
      /^https:\/\/www\.youtube\.com\/watch/,
    );
    await expect(page.getByRole('listitem').filter({ hasText: `${none}.mp3` })).toContainText(
      'YouTube: sin sugerencia',
    );
    await row.getByRole('button', { name: 'Recordar este origen' }).click();
    await expect(row.getByRole('button', { name: 'Origen recordado' })).toBeDisabled();
  });
});

test('el nombre por defecto conserva el título aunque haya muchos artistas', async ({ page }) => {
  await openEditor(page, uniqueId(), 'audio');
  const artists = Array.from({ length: 30 }, (_, i) => `Artista ${String(i).padStart(2, '0')}`);
  await page.getByLabel('Artista', { exact: true }).fill(artists.join(', '));
  await page.getByLabel('Nombre', { exact: true }).fill('La canción');
  // Los mismos casos que en backend/tests/test_archivos.py.
  await expect(page.getByLabel('Nombre del archivo (opcional)')).toHaveAttribute(
    'placeholder',
    `${artists.slice(0, 8).join(', ')}… - La canción`,
  );
  await page.getByLabel('Artista', { exact: true }).fill('Alguien');
  await page.getByLabel('Nombre', { exact: true }).fill('曲'.repeat(100));
  await expect(page.getByLabel('Nombre del archivo (opcional)')).toHaveAttribute(
    'placeholder',
    '曲'.repeat(66),
  );
});

test('recuerda el canal y propone el nombre sin pisar el escrito', async ({ page }) => {
  const id = uniqueId();
  const title = await openEditor(page, id, 'audio');
  const field = page.getByLabel('Nombre del archivo (opcional)');
  const remember = page.getByLabel(`Recordar el canal Canal de prueba como`);

  await field.fill('Mi nombre');
  await remember.fill('KR W');
  await page.getByRole('button', { name: 'Recordar este canal' }).click();
  await expect(page.getByText(`Propuesta: ${title} - KR W`)).toBeVisible();
  await expect(field).toHaveValue('Mi nombre');
  await page.getByRole('button', { name: 'Usar propuesta' }).click();
  await expect(field).toHaveValue(`${title} - KR W`);

  await tab(page, 'Biblioteca').click();
  await page.getByRole('checkbox', { name: `Seleccionar ${title}` }).check();
  await page.getByRole('button', { name: 'Proponer nombres' }).click();
  await expect(page.getByLabel(`Nombre para «${title}»`)).toHaveValue(`${title} - KR W`);
  const job = await queued(page, page.getByRole('button', { name: 'Exportar 1 pista' }));
  await expect(job).toContainText('1 de 1 listos');
  await job.getByRole('button', { name: 'Ver canciones' }).click();
  await expect(job).toContainText(`${title} - KR W.mp3`);

  // El canal quedó en las reglas y se pueden editar.
  await tab(page, 'Archivos').click();
  await page.getByRole('tab', { name: 'Reglas' }).click();
  const channel = `https://www.youtube.com/channel/${id}`;
  const inputs = page.getByRole('textbox', { name: /^Canal \d+$/ });
  await expect(inputs.first()).toBeVisible();
  const values = await inputs.evaluateAll((list) => list.map((i) => (i as HTMLInputElement).value));
  const index = values.indexOf(channel) + 1;
  expect(index).toBeGreaterThan(0);
  await page.getByRole('button', { name: `Quitar canal ${index}` }).click();
  await page.getByRole('button', { name: 'Guardar reglas' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Reglas guardadas.' })).toBeVisible();
  await expect(inputs).toHaveCount(values.length - 1);
});

test('cambia el formato de nombres en Reglas, con vista previa y error antes de guardar', async ({
  page,
  request,
}) => {
  const openRules = async () => {
    await tab(page, 'Archivos').click();
    await page.getByRole('tab', { name: 'Reglas' }).click();
  };
  await openRules();
  const field = page.getByRole('textbox', { name: 'Formato de nombres' });
  const save = page.getByRole('button', { name: 'Guardar reglas' });
  const preview = page.locator('dl[aria-label="Vista previa del formato"]');
  await expect(field).toHaveValue('{titulo} - {origen}');
  await expect(preview).toContainText('Excite - KR Ex-Aid');

  await field.fill('{origen}');
  await expect(page.getByRole('alert')).toHaveText('El formato necesita {titulo}.');
  await expect(save).toBeDisabled();

  await field.fill('{origen} - ');
  await page.getByRole('button', { name: 'Insertar {titulo}' }).click();
  await expect(field).toHaveValue('{origen} - {titulo}');
  await expect(preview).toContainText('KR Build - Be The One');
  try {
    await save.click();
    await expect(page.getByRole('status').filter({ hasText: 'Reglas guardadas.' })).toBeVisible();
    await page.reload();
    await openRules();
    await expect(field).toHaveValue('{origen} - {titulo}');
    await page.getByRole('tab', { name: 'Ordenar nombres' }).click();
    await expect(page.getByText('Propone «origen - título»')).toBeVisible();

    await page.getByRole('tab', { name: 'Reglas' }).click();
    await page.getByRole('button', { name: 'Por defecto' }).click();
    await expect(field).toHaveValue('{titulo} - {origen}');
    await save.click();
    await expect(page.getByRole('status').filter({ hasText: 'Reglas guardadas.' })).toBeVisible();
  } finally {
    // Las reglas son de todo el servidor de pruebas: se dejan como estaban.
    const { rules } = await (await request.get('/api/rules')).json();
    await putRules(request, { ...rules, formato: '{titulo} - {origen}' });
  }
});

/** WAV mono de 440 Hz, para poner en la música temporal un archivo que se oiga. */
function toneWav(amplitude: number, seconds = 5, rate = 8000): Buffer {
  const data = Buffer.alloc(seconds * rate * 2);
  for (let n = 0; n < seconds * rate; n += 1) {
    data.writeInt16LE(Math.round(Math.sin((2 * Math.PI * 440 * n) / rate) * amplitude * 32767), n * 2);
  }
  const header = Buffer.alloc(44);
  header.write('RIFF', 0);
  header.writeUInt32LE(36 + data.length, 4);
  header.write('WAVEfmt ', 8);
  header.writeUInt32LE(16, 16);
  header.writeUInt16LE(1, 20);
  header.writeUInt16LE(1, 22);
  header.writeUInt32LE(rate, 24);
  header.writeUInt32LE(rate * 2, 28);
  header.writeUInt16LE(2, 32);
  header.writeUInt16LE(16, 34);
  header.write('data', 36);
  header.writeUInt32LE(data.length, 40);
  return Buffer.concat([header, data]);
}

/** Escucha lo que sale del nodo de ganancia: `window.__heard` es el mayor nivel oído. */
async function tapPreview(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const createGain = AudioContext.prototype.createGain;
    const state = window as unknown as { __heard: number };
    state.__heard = 0;
    AudioContext.prototype.createGain = function () {
      const gain = createGain.call(this);
      const analyser = this.createAnalyser();
      gain.connect(analyser);
      const samples = new Float32Array(analyser.fftSize);
      setInterval(() => {
        analyser.getFloatTimeDomainData(samples);
        state.__heard = samples.reduce((max, v) => Math.max(max, Math.abs(v)), state.__heard);
      }, 10);
      return gain;
    };
  });
  await page.reload();
}

const heard = (page: Page) => page.evaluate(() => (window as unknown as { __heard: number }).__heard);
const forget = (page: Page) =>
  page.evaluate(() => ((window as unknown as { __heard: number }).__heard = 0));

/** Sin dispositivo de audio (p. ej. Firefox en CI) el contexto no arranca nunca. */
const audioRuns = (page: Page) =>
  page.evaluate(async () => {
    const context = new AudioContext();
    const resumed = context.resume().then(() => context.state === 'running');
    return Promise.race([resumed, new Promise<boolean>((r) => setTimeout(() => r(false), 2000))]);
  });

const volumeOf = (page: Page) =>
  page.locator('audio').evaluate((a: HTMLAudioElement) => a.volume);

/** Píxeles pintados de la onda: crece y encoge con su altura. */
const painted = (page: Page) =>
  page.getByRole('img', { name: 'Onda de audio' }).evaluate((host) => {
    const canvas = host.querySelector('div')?.shadowRoot?.querySelector('canvas');
    if (!canvas?.width) return 0;
    const { data } = canvas.getContext('2d')!.getImageData(0, 0, canvas.width, canvas.height);
    let count = 0;
    for (let i = 3; i < data.length; i += 4) count += data[i] ? 1 : 0;
    return count;
  });

/** Arrastra la línea hasta una fracción de la altura de la onda (0 arriba, 1 abajo). */
async function dragLine(page: Page, fraction: number): Promise<void> {
  const line = page.getByRole('slider', { name: 'Volumen manual en dB' });
  await line.scrollIntoViewIfNeeded();
  const from = (await line.boundingBox())!;
  const wave = (await page.getByRole('img', { name: 'Onda de audio' }).boundingBox())!;
  const x = from.x + from.width / 3;
  await page.mouse.move(x, from.y + from.height / 2);
  await page.mouse.down();
  await page.mouse.move(x, wave.y + wave.height * fraction, { steps: 5 });
  await page.mouse.up();
}

test('volumen manual en Archivos: línea, número, onda, escucha y exportación', async ({
  page,
  request,
}) => {
  await tapPreview(page);
  const id = uniqueId();
  const name = `tono-${id}.wav`;
  await withMusic(request, [], async (folder) => {
    writeFileSync(join(folder, name), toneWav(0.5));
    await tab(page, 'Archivos').click();
    const box = page.getByRole('checkbox', { name: `Seleccionar ${name}` });
    await box.check();
    const line = page.getByRole('slider', { name: 'Volumen manual en dB' });
    await expect.poll(() => painted(page)).toBeGreaterThan(0);
    await expect(line).toHaveCount(0); // en automático no hay línea
    const original = await painted(page);

    await page.getByRole('radio', { name: 'Manual (dB)' }).check();
    const field = page.getByLabel(/^Ganancia \(dB/);
    await expect(line).toHaveAttribute('aria-valuenow', '0');

    // Arrastrar: el número y la onda siguen a la línea.
    await dragLine(page, 0.75);
    const dragged = Number(await line.getAttribute('aria-valuenow'));
    expect(dragged).toBeGreaterThan(-21);
    expect(dragged).toBeLessThan(-18);
    await expect(field).toHaveValue(String(dragged));
    await expect.poll(() => painted(page)).toBeLessThan(original / 2);

    // Escribir, tecla a tecla, incluido el signo.
    await field.selectText();
    await field.pressSequentially('-6.5', { delay: 30 });
    await expect(field).toHaveValue('-6.5');
    await expect(line).toHaveAttribute('aria-valuenow', '-6.5');
    await expect(page.getByText(/Va a saturar/)).toHaveCount(0);
    await field.fill('40');
    await field.press('Tab');
    await expect(field).toHaveValue('12');
    await expect(line).toHaveAttribute('aria-valuenow', '12');
    await expect(page.getByText(/Va a saturar/)).toContainText('6.0 dB');
    await expect.poll(() => painted(page)).toBeGreaterThan(original);

    // Teclado sobre la línea.
    await line.focus();
    await line.press('Home');
    await expect(field).toHaveValue('-30');
    await line.press('End');
    await line.press('PageDown');
    await line.press('ArrowDown');
    await expect(field).toHaveValue('8.5');

    // Cambiar de modo: en automático la onda vuelve a su altura y el número se conserva.
    await page.getByRole('radio', { name: 'Automático (igualar a LUFS)' }).check();
    await expect(line).toHaveCount(0);
    await expect(page.getByLabel('Objetivo (LUFS)')).toBeVisible();
    await expect.poll(() => painted(page)).toBe(original);
    await page.getByRole('radio', { name: 'Manual (dB)' }).check();
    await field.fill('-6');
    await field.press('Enter');

    // Suena con la ganancia, también tras quitar el archivo y volver a elegirlo.
    const audio = page.locator('audio.local-preview');
    const runs = await audioRuns(page);
    for (let round = 0; round < 2; round += 1) {
      await forget(page);
      await audio.evaluate((a: HTMLAudioElement) => a.play());
      if (runs) {
        await expect.poll(() => heard(page)).toBeGreaterThan(0.2);
        expect(await heard(page)).toBeLessThan(0.3); // 0.5 a -6 dB
      } else {
        await expect.poll(() => volumeOf(page)).toBeCloseTo(0.501, 2); // -6 dB sin Web Audio
      }
      await box.uncheck();
      await expect(audio).toHaveCount(0);
      await box.check();
      await expect.poll(() => painted(page)).toBeGreaterThan(0);
    }

    const sent = page.waitForRequest('**/api/local/exports');
    const job = await queued(page, page.getByRole('button', { name: 'Igualar 1 archivo' }));
    expect((await sent).postDataJSON()).toMatchObject({ mode: 'manual', gain_db: -6 });
    await expect(job).toContainText('1 de 1 listos');
  });
});

test('volumen manual en el editor: el recorte sigue parando al final', async ({ page }) => {
  await tapPreview(page);
  await openEditor(page, uniqueId(), 'audio');
  await expect.poll(() => painted(page)).toBeGreaterThan(0);
  const original = await painted(page);
  await page.getByRole('radio', { name: 'Manual (dB)' }).check();

  const line = page.getByRole('slider', { name: 'Volumen manual en dB' });
  const field = page.getByLabel(/^Ganancia \(dB/);
  await dragLine(page, 0); // +12: el tono de prueba pica a -8.7 dB
  const gain = Number(await line.getAttribute('aria-valuenow'));
  expect(gain).toBeGreaterThan(6);
  await expect(field).toHaveValue(String(gain));
  await expect.poll(() => painted(page)).toBeGreaterThan(original);
  await expect(page.getByText(/Va a saturar/)).toBeVisible();

  const end = page.getByLabel('Fin', { exact: true });
  await end.fill('0:01');
  await end.press('Enter');
  const position = () =>
    page.locator('audio').evaluate((a: HTMLAudioElement) => [a.paused, a.currentTime]);
  const runs = await audioRuns(page);
  const blocked = page.getByText(/La escucha previa no puede subir el volumen/);
  for (const db of ['6', '-6']) {
    await field.fill(db);
    await field.press('Enter');
    await forget(page);
    await page.getByRole('button', { name: 'Escuchar recorte' }).click();
    await expect.poll(position).toEqual([true, expect.closeTo(1, 1)]);
    if (runs) {
      expect(await heard(page)).toBeGreaterThan(0.001);
      await expect(blocked).toHaveCount(0);
    } else if (db === '6') {
      await expect(blocked).toBeVisible(); // no se puede subir: se avisa y no queda muda
      expect(await volumeOf(page)).toBe(1);
    } else {
      await expect(blocked).toHaveCount(0);
      expect(await volumeOf(page)).toBeCloseTo(0.501, 2);
    }
  }

  const sent = page.waitForRequest('**/api/exports');
  const job = await queued(page, page.getByRole('button', { name: 'Exportar 1 archivo' }));
  expect((await sent).postDataJSON().loudness).toEqual({
    enabled: true,
    mode: 'manual',
    gain_db: -6,
  });
  await expect(job).toContainText('1 de 1 listos');
});

test('editor: controles propios de reproducción (play, búsqueda, tiempo y volumen)', async ({ page }) => {
  await openEditor(page, uniqueId(), 'audio');
  // Sin la barra nativa del navegador.
  await expect(page.locator('audio')).not.toHaveAttribute('controls', /.*/);
  const group = page.getByRole('group', { name: /^Reproducción de/ });
  await expect(group).toBeVisible();
  await expect(group).toContainText('0:00.000 / 0:10.000');

  const media = () => page.locator('audio').evaluate((a: HTMLAudioElement) => [a.paused, a.currentTime, a.muted]);
  await group.getByRole('button', { name: /^Reproducir/ }).click();
  await expect.poll(async () => (await media())[0]).toBe(false);
  await expect(group.getByRole('button', { name: /^Pausar/ })).toBeVisible();
  await group.getByRole('button', { name: /^Pausar/ }).click();
  await expect.poll(async () => (await media())[0]).toBe(true);

  // Búsqueda con el teclado y con "Inicio aquí".
  const seek = group.getByRole('slider', { name: 'Posición de reproducción' });
  await seek.focus();
  await seek.press('End');
  await expect.poll(async () => (await media())[1]).toBeCloseTo(10, 0);
  await seek.press('Home');
  await seek.press('ArrowRight');
  await expect.poll(async () => (await media())[1]).toBeCloseTo(0.1, 1);
  await page.getByRole('button', { name: 'Fin aquí' }).click();
  await expect(page.getByLabel('Fin', { exact: true })).toHaveValue('0:00.100');

  // Silenciar y volumen de escucha: no cambian lo que se exporta.
  const volume = group.getByRole('slider', { name: 'Volumen de escucha' });
  await expect(volume).toHaveAttribute('aria-valuetext', '100 %');
  await group.getByRole('button', { name: 'Silenciar' }).click();
  await expect.poll(async () => (await media())[2]).toBe(true);
  await expect(group.getByRole('button', { name: 'Activar el sonido' })).toHaveAttribute('aria-pressed', 'true');
  await group.getByRole('button', { name: 'Activar el sonido' }).click();
  await expect.poll(async () => (await media())[2]).toBe(false);
  await volume.focus();
  await volume.press('Home');
  await expect(volume).toHaveAttribute('aria-valuetext', '0 %');
  await volume.press('End');
  await expect(volume).toHaveAttribute('aria-valuetext', '100 %');
});

test('editor: sección Volumen con Original, Automático y Manual', async ({ page }) => {
  const title = await openEditor(page, uniqueId(), 'audio');
  const section = page.getByRole('region', { name: 'Volumen' });
  await expect(section).toBeVisible();
  // La casilla escondida del panel Exportar ya no existe.
  await expect(page.getByRole('checkbox', { name: 'Igualar volumen' })).toHaveCount(0);
  await expect(section.getByRole('radio', { name: /^Original/ })).toBeChecked();
  await expect(page.getByLabel('Volumen objetivo (LUFS, de -30 a -5)')).toHaveCount(0);
  await expect(page.getByRole('slider', { name: 'Volumen manual en dB' })).toHaveCount(0);

  const send = async () => {
    const request = page.waitForRequest('**/api/exports');
    await queued(page, page.getByRole('button', { name: 'Exportar 1 archivo' }));
    const loudness = (await request).postDataJSON().loudness;
    // Exportar cierra el editor: se vuelve a abrir desde la biblioteca.
    await tab(page, 'Biblioteca').click();
    await page.getByRole('listitem').filter({ hasText: title }).getByRole('button', { name: 'Editar' }).click();
    await expect(page.getByRole('button', { name: 'Escuchar recorte' })).toBeEnabled();
    return loudness;
  };
  expect(await send()).toEqual({ enabled: false });

  await section.getByRole('radio', { name: /^Automático/ }).check();
  const target = page.getByLabel('Volumen objetivo (LUFS, de -30 a -5)');
  await target.fill('-16');
  expect(await send()).toEqual({ enabled: true, mode: 'auto', target_lufs: -16 });

  await section.getByRole('radio', { name: 'Manual (dB)' }).check();
  await expect(page.getByRole('slider', { name: 'Volumen manual en dB' })).toBeVisible();
  const gain = page.getByLabel(/^Ganancia \(dB/);
  await gain.fill('-3');
  await gain.press('Enter');
  expect(await send()).toEqual({ enabled: true, mode: 'manual', gain_db: -3 });
});

const SHOTS = process.env.CAPTURAS_DIR;
for (const width of [1440, 360]) {
  test(`capturas del editor ${width}`, async ({ page }) => {
    test.skip(!SHOTS, 'solo con CAPTURAS_DIR');
    await page.setViewportSize({ width, height: 1000 });
    for (const mode of ['audio', 'video'] as const) {
      await openEditor(page, `${uniqueId()}${mode}${width}`, mode);
      const wave = page.getByRole('img', { name: 'Onda de audio' });
      await wave.scrollIntoViewIfNeeded();
      await page.waitForTimeout(300);
      await page.screenshot({ path: `${SHOTS}/editor-${mode}-original-${width}.png`, fullPage: true });
      await page.getByRole('radio', { name: 'Manual (dB)' }).check();
      await page.waitForTimeout(300);
      await page.screenshot({ path: `${SHOTS}/editor-${mode}-manual-${width}.png`, fullPage: true });
      await page.goto('/');
    }
  });
}

// -- FLAC y portadas ----------------------------------------------------------

/** Carpeta temporal propia con audio real; el filtro deja fuera el resto. */
async function withAudio(
  page: Page,
  request: APIRequestContext,
  names: string[],
  run: (folder: string, id: string) => Promise<void>,
): Promise<void> {
  const { data_dir } = await (await request.get('/api/settings')).json();
  expect(data_dir).toContain('musica-e2e-');
  const id = uniqueId();
  const folder = join(data_dir, 'mi-musica', `flac-${id}`);
  mkdirSync(folder);
  // Las miniaturas de los candidatos son externas: se responden aquí.
  await page.route('https://i.ytimg.com/**', (route) =>
    route.fulfill({ contentType: 'image/png', body: PNG }),
  );
  try {
    for (const name of names) {
      execFileSync('ffmpeg', [
        ...['-nostdin', '-v', 'error', '-f', 'lavfi'],
        ...['-i', 'sine=frequency=440:duration=1', join(folder, name)],
      ]);
    }
    await tab(page, 'Archivos').click();
    await page.getByRole('tab', { name: 'FLAC y portadas' }).click();
    await page.getByLabel('Buscar archivos').fill(`flac-${id}`);
    await expect(page.getByText(`${names.length} resultados`)).toBeVisible();
    await run(folder, id);
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
}

const select = (page: Page, name: string) =>
  page.getByRole('checkbox', { name: `Seleccionar ${name}`, exact: true });
const review = (page: Page) => page.getByRole('button', { name: 'Revisar y aplicar' });
const confirmation = (page: Page) =>
  page.getByRole('dialog', { name: 'Confirmar conversión irreversible' });

test('FLAC: filtra por texto y formato y no aplica nada a lo oculto', async ({ page, request }) => {
  await withAudio(page, request, ['uno.wav', 'dos.mp3', 'tres.wav'], async (_folder, id) => {
    await expect(page.getByText('0 marcados')).toBeVisible();
    await expect(review(page)).toBeDisabled();
    await selectAll(page).check();
    await expect(page.getByText('3 marcados')).toBeVisible();

    await page.getByRole('button', { name: /^MP3 \(/ }).click();
    await expectCounts(page, 1, 1);
    await page.getByRole('button', { name: /^MP3 \(/ }).click();
    await expectCounts(page, 1, 3);

    await page.getByLabel('Buscar archivos').fill(`${id} tres`);
    await expectCounts(page, 0, 1);
  });
});

test('FLAC: candidatos sin preselección, sin pisar lo escrito ni mezclar archivos', async ({
  page,
  request,
}) => {
  await withAudio(page, request, ['alfa.wav', 'beta.wav'], async () => {
    await select(page, 'alfa.wav').check();
    await select(page, 'beta.wav').check();
    await page.getByRole('button', { name: 'Buscar en YouTube' }).click();

    const alfa = page.getByRole('group', { name: 'Candidatos de alfa.wav' });
    const beta = page.getByRole('group', { name: 'Candidatos de beta.wav' });
    await expect(alfa.getByRole('button')).toHaveCount(2);
    await expect(beta.getByRole('button')).toHaveCount(2);
    await expect(page.locator('.candidate[aria-pressed="true"]')).toHaveCount(0);

    await alfa.getByRole('button').first().click();
    await expect(alfa.getByLabel('Artista del álbum / canal')).toHaveValue('Canal de prueba');
    await expect(alfa.getByLabel('Comentario / enlace')).toHaveValue(/aaaaaaaaaaa$/);
    await expect(beta.getByRole('textbox')).toHaveCount(0);
    await expect(page.getByLabel('Título', { exact: true })).toHaveValue('');

    // Cambiar de candidato sustituye lo automático, no lo escrito a mano.
    await alfa.getByLabel('Álbum / origen').fill('Mi álbum');
    await alfa.getByRole('button').nth(1).click();
    await expect(alfa.getByLabel('Álbum / origen')).toHaveValue('Mi álbum');
    await expect(alfa.getByLabel('Artista del álbum / canal')).toHaveValue('Otro canal');

    await page.getByLabel('Artista', { exact: true }).fill('Aya');
    await review(page).click();
    await expect(confirmation(page)).toContainText('Se escribirá igual en los 2 archivos');
    await expect(confirmation(page)).toContainText('1 archivos llevarán la miniatura');

    let body: { files: Array<Record<string, string>> } | undefined;
    await page.route('**/api/flac/jobs', async (route) => {
      body = route.request().postDataJSON();
      await route.fulfill({
        status: 409,
        json: { error: { code: 'conflict', message: 'Parada por la prueba.' } },
      });
    });
    await confirmation(page).getByRole('button', { name: 'Confirmar conversión' }).click();
    await expect(page.getByRole('alert')).toHaveText('Parada por la prueba.');
    const [first, second] = body!.files;
    expect(first).toMatchObject({ artist: 'Aya', album: 'Mi álbum', video_id: 'bbbbbbbbbbb' });
    expect(first.title).toBeUndefined();
    expect(Object.keys(second).sort()).toEqual(['artist', 'id']);
  });
});

test('FLAC: imagen propia, confirmar sin ser por defecto y convertir WAV y MP3', async ({
  page,
  request,
}) => {
  await withAudio(page, request, ['uno.wav', 'dos.mp3', 'tres.wav'], async (folder) => {
    const files = () => readdirSync(folder).sort();
    const original = ['dos.mp3', 'tres.wav', 'uno.wav'];
    // Ya hay un .flac con su nombre: tres.wav se omite.
    writeFileSync(join(folder, 'tres.flac'), 'ocupado');
    await page.getByRole('button', { name: /^WAV \(/ }).click();
    await page.getByRole('button', { name: /^MP3 \(/ }).click();
    await selectAll(page).check();

    // Candidato e imagen propia a la vez: manda la imagen.
    await page.getByRole('button', { name: 'Buscar en YouTube' }).click();
    const uno = page.getByRole('group', { name: 'Candidatos de uno.wav' });
    await uno.getByRole('button').first().click();
    await page.getByLabel('Imagen de portada').setInputFiles({
      name: 'portada.png',
      mimeType: 'image/png',
      buffer: PNG,
    });
    await expect(page.getByRole('img', { name: 'Portada subida' })).toBeVisible();
    await page.getByLabel('Álbum / origen').last().fill('KR W');

    await review(page).click();
    await expect(confirmation(page)).toContainText('Se convertirán 3 archivos');
    await expect(confirmation(page)).toContainText('SE ELIMINAN');
    await expect(confirmation(page)).toContainText('Espacio libre');
    await expect(confirmation(page).getByRole('button', { name: 'Cancelar' })).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(confirmation(page)).toBeHidden();
    expect(files()).toEqual([...original, 'tres.flac'].sort());

    await review(page).click();
    await confirmation(page).getByRole('button', { name: 'Confirmar conversión' }).click();
    const summary = page.getByRole('status').filter({ hasText: 'Resumen' });
    await expect(summary).toContainText('2 convertidos, 1 omitidos.');
    await expect(summary).toContainText('tres.wav: Ya existe un .flac con ese nombre.');
    await expect(page.getByText('Avance: 3 de 3 (100%)')).toBeVisible();
    expect(files()).toEqual(['dos.flac', 'tres.flac', 'tres.wav', 'uno.flac']);

    // La lista se actualiza y la siguiente tanda empieza limpia.
    await expect(select(page, 'uno.wav')).toHaveCount(0);
    await expectCounts(page, 0, 1);
    await expect(page.getByLabel('Álbum / origen')).toHaveValue('');
    await expect(page.getByRole('img', { name: 'Portada subida' })).toHaveCount(0);
  });
});

test('FLAC: cancelar la búsqueda y la conversión', async ({ page, request }) => {
  await withAudio(page, request, ['lento uno.wav', 'lento dos.wav'], async () => {
    await selectAll(page).check();
    await page.getByRole('button', { name: 'Buscar en YouTube' }).click();
    await page.getByRole('button', { name: 'Cancelar búsqueda' }).click();
    await expect(page.getByRole('button', { name: 'Buscar en YouTube' })).toBeEnabled();

    // Trabajo falso que no termina hasta que se cancela: así no depende del reloj.
    let cancelled = false;
    const items = () =>
      ['done', cancelled ? 'cancelled' : 'running'].map((status, n) => ({
        status,
        label: `${n}.wav`,
        error: null,
      }));
    await page.route('**/api/flac/jobs', (route) =>
      route.fulfill({ status: 202, json: { job_id: 'falso', status: 'queued' } }),
    );
    await page.route('**/api/jobs/falso', (route) =>
      route.fulfill({
        json: { status: cancelled ? 'cancelled' : 'running', total: 2, items: items() },
      }),
    );
    await page.route('**/api/jobs/falso/cancel', (route) => {
      cancelled = true;
      return route.fulfill({ status: 202, json: { status: 'cancelling' } });
    });
    await review(page).click();
    await confirmation(page).getByRole('button', { name: 'Confirmar conversión' }).click();
    await expect(page.getByText('Avance: 1 de 2 (50%)')).toBeVisible();
    await page.getByRole('button', { name: 'Cancelar conversión' }).click();
    await expect(page.getByRole('status').filter({ hasText: 'Resumen' })).toContainText(
      '1 convertidos, 0 omitidos, 1 cancelados.',
    );
    // Cancelado: lo marcado se conserva para poder reintentar.
    await expect(page.getByText('2 marcados')).toBeVisible();
  });
});

async function openRulesScreen(page: Page): Promise<void> {
  await tab(page, 'Archivos').click();
  await page.getByRole('tab', { name: 'Reglas' }).click();
}

/**
 * Deja las reglas del servidor de pruebas como se indica. Sin cabecera Origin (como un cliente
 * que no es un navegador): con un Origin que no es el de la app, el servidor responde 403.
 * Playwright no lanza error con un 4xx, así que se comprueba aquí; si no, la restauración
 * falla en silencio y el estado pasa a las pruebas siguientes (y al otro navegador).
 */
async function putRules(request: APIRequestContext, rules: unknown): Promise<void> {
  const response = await request.put('/api/rules', { data: rules });
  expect(response.ok(), await response.text()).toBe(true);
}

/** Las reglas son de todo el servidor de pruebas: se dejan como estaban. */
async function keepingRules(
  page: Page,
  request: APIRequestContext,
  run: () => Promise<void>,
): Promise<void> {
  const { rules } = await (await request.get('/api/rules')).json();
  try {
    await run();
  } finally {
    await putRules(request, rules);
  }
}

test('ve las reglas de fábrica, las busca y les añade un alias', async ({ page, request }) => {
  await keepingRules(page, request, async () => {
    await openRulesScreen(page);
    const riders = page.locator('details', { has: page.getByRole('heading', { name: 'Kamen Riders' }) });
    await expect(riders.locator('summary')).toContainText('45');
    await expect(riders.getByRole('listitem')).toHaveCount(0); // plegado: no se dibuja
    await riders.locator('summary').click();
    await expect(riders.getByRole('listitem')).toHaveCount(45);
    await expect(riders.getByRole('textbox')).toHaveCount(0);

    const search = page.getByRole('searchbox', { name: 'Buscar en las reglas' });
    await search.fill('エグゼイド');
    await expect(riders.locator('summary')).toContainText('1 de 45');
    const rule = riders.getByRole('listitem').filter({ hasText: 'Ex-Aid' });
    await expect(rule).toContainText('De fábrica');
    await rule.getByRole('button', { name: 'Añadir alias a Ex-Aid' }).click();
    const alias = rule.getByRole('textbox', { name: 'Tus alias de Ex-Aid' });
    await expect(alias).toBeFocused();
    await alias.fill('Doctor Gamer');
    await page.getByRole('button', { name: 'Guardar reglas' }).click();
    await expect(page.getByRole('status').filter({ hasText: 'Reglas guardadas.' })).toBeVisible();

    await page.reload();
    await openRulesScreen(page);
    await expect(alias).toHaveValue('Doctor Gamer'); // con reglas propias, el grupo sale abierto
  });
});

test('sugiere un posible origen y un alias de una regla', async ({ page, request }) => {
  const names = [
    'Alba - Yukine Chris & Kazanari Tsubasa', 'Bruma - Yukine Chris', 'Cielo - Yukine Chris',
    'Duna - Kazanari Tsubasa', 'Eco - Kazanari Tsubasa',
    'Faro 【鷹嶺】', 'Gota 【鷹嶺】', 'Hielo 【鷹嶺】',
  ].map((name) => `${name}.mp3`);
  await keepingRules(page, request, () =>
    withMusic(request, names, async () => {
      await openRulesScreen(page);
      const section = page.getByRole('region', { name: 'Sugerencias' });
      const status = section.getByRole('status');

      const lui = section.getByRole('listitem', { name: '鷹嶺' });
      await lui.getByRole('button', { name: 'Añadir como alias de Lui' }).click();
      await expect(lui.getByRole('textbox', { name: 'Nombre' })).toHaveValue('Lui');
      await lui.getByRole('button', { name: 'Confirmar regla' }).click();
      await expect(status).toContainText('Alias añadidos a «Lui», en Hololive');

      const origin = section.getByRole('listitem', { name: /^Posible origen: / });
      await origin.getByRole('button', { name: 'Añadir como regla' }).click();
      await expect(origin.getByRole('textbox', { name: 'Nombre' })).toHaveValue('');
      await origin.getByRole('textbox', { name: 'Nombre' }).fill('Symphogear');
      await origin.getByRole('button', { name: 'Confirmar regla' }).click();
      await expect(status).toContainText('«Symphogear» añadida en Orígenes');
      await expect(section).toContainText('No hay sugerencias');
    }),
  );
});

test('acepta una sugerencia de regla e ignora otra', async ({ page, request }) => {
  // Cada nombre empieza distinto: solo se repite lo que se espera sugerir.
  const names = [
    'Alba (Outcome Memories)', 'Bruma (OUTCOME.MEMORIES)', 'Cielo (outcome memories)',
    'Duna [Zumbador]', 'Eco [Zumbador]', 'Faro [Zumbador]',
    'Gota - Sonic.exe', 'Hielo - SONIC.exe', 'Isla - Sonic.exe',
  ].map((name) => `${name}.mp3`);
  await keepingRules(page, request, () =>
    withMusic(request, names, async () => {
      await openRulesScreen(page);
      const section = page.getByRole('region', { name: 'Sugerencias' });
      const wanted = section.getByRole('listitem', { name: 'Outcome Memories' });
      await expect(wanted).toContainText('3 archivos');
      await expect(section.getByRole('listitem', { name: /sonic/i })).toHaveCount(0); // ya es regla

      await section
        .getByRole('listitem', { name: 'Zumbador' })
        .getByRole('button', { name: 'Ignorar' })
        .click();
      await expect(section.getByRole('status')).toContainText('no se volverá a sugerir');

      await wanted.getByRole('button', { name: 'Añadir como regla' }).click();
      await wanted.getByRole('textbox', { name: 'Alias, separados por comas' }).fill('OM');
      await wanted.getByRole('button', { name: 'Confirmar regla' }).click();
      await expect(section.getByRole('status')).toContainText('añadida en Orígenes');
      // Va al final de las tuyas (otras pruebas pueden haber dejado alguna).
      await expect(page.getByRole('textbox', { name: /^Orígenes: nombre/ }).last()).toHaveValue(
        'Outcome Memories',
      );

      // Guardar el formulario no pierde lo ignorado, y ninguna de las dos vuelve.
      await page.getByRole('button', { name: 'Guardar reglas' }).click();
      await expect(page.getByRole('status').filter({ hasText: 'Reglas guardadas.' })).toBeVisible();
      await page.reload();
      await openRulesScreen(page);
      await expect(section).toContainText('No hay sugerencias');

      await page.getByRole('tab', { name: 'Ordenar nombres' }).click();
      await page.getByRole('button', { name: 'Poner nombres', exact: true }).click();
      await expect(page.getByRole('textbox', { name: /Alba \(Outcome Memories\)/ })).toHaveValue(
        /- Outcome Memories$/,
      );
    }),
  );
});

/** Crea una descarga por API y espera a que termine. */
async function apiDownload(page: Page, ids: string[]): Promise<string> {
  const created = await page.request.post('/api/downloads', {
    data: {
      mode: 'audio',
      items: ids.map((id) => ({ url: `https://www.youtube.com/watch?v=${id}`, title: `Pista ${id}` })),
    },
  });
  expect(created.status()).toBe(202);
  const { job_id } = await created.json();
  await expect
    .poll(async () => (await (await page.request.get(`/api/jobs/${job_id}`)).json()).status, {
      timeout: 10_000,
    })
    .not.toMatch(/queued|running/);
  return job_id;
}

test('los reintentos van dentro de una sola tarjeta con un chip claro', async ({ page }) => {
  const id = uniqueId();
  const jobId = await apiDownload(page, [`unavail-${id}`, `ok-${id}`]);
  let source = jobId; // se reintenta el último intento: todos cuelgan del original
  for (let round = 0; round < 2; round += 1) {
    const retry = await page.request.post(`/api/jobs/${source}/retry`, { data: {} });
    expect(retry.status()).toBe(202);
    const retryId = (await retry.json()).job_id;
    source = retryId;
    await expect
      .poll(async () => (await (await page.request.get(`/api/jobs/${retryId}`)).json()).status)
      .toBe('failed');
  }

  await page.reload();
  await tab(page, 'Cola').click();
  const card = page.locator(`article[data-job="${jobId}"]`);
  await expect(card).toContainText('1 de 2 listos');
  await expect(card).toContainText('Terminado con 1 error');
  await expect(card.getByRole('button', { name: 'Reintentos: 2' })).toBeVisible();
  // Cada reintento es un trabajo interno, pero no tiene tarjeta propia.
  await expect(card.locator('[data-retry]')).toHaveCount(0);
  await card.getByRole('button', { name: 'Reintentos: 2' }).click();
  await expect(card.locator('[data-retry]')).toHaveCount(2);
  await card.getByRole('button', { name: 'Reintentos: 2' }).click();
  await expect(card.locator('[data-retry]')).toHaveCount(0);
});

test('agrupa por día y deja abierto solo hoy', async ({ page }) => {
  const id = uniqueId();
  const jobId = await apiDownload(page, [`ok-${id}`]);
  await page.route(/\/api\/jobs\?limit=/, async (route) => {
    const jobs = await (await route.fetch()).json();
    const old = new Date(Date.now() - 5 * 86_400_000);
    await route.fulfill({
      json: [
        ...jobs,
        {
          id: 'viejo-e2e', type: 'download', status: 'done', total: 1, done: 1, failed: 0,
          created_at: old.toISOString().replace(/\.\d{3}Z$/, 'Z'), finished_at: null,
          retry_of: null, retries: [],
        },
      ],
    });
  });
  await page.reload();
  await tab(page, 'Cola').click();
  const today = page.locator('section.day', { hasText: 'Hoy' });
  await expect(today.locator(`article[data-job="${jobId}"]`)).toBeVisible();
  const older = page.locator('section.day[data-day]').filter({ hasNotText: 'Hoy' });
  await expect(older).toHaveCount(1);
  await expect(older.locator('article')).toHaveCount(0);
  await older.getByRole('button', { name: /trabajo/ }).click();
  await expect(older.locator('article[data-job="viejo-e2e"]')).toBeVisible();
  await today.getByRole('button', { name: /^.*Hoy/ }).first().click();
  await expect(today.locator('article')).toHaveCount(0);
});

test('quita trabajos de la lista sin borrar canciones y limpia por día y global', async ({ page }) => {
  const id = uniqueId();
  const title = await download(page, `quitar-${id}`);
  const tracks = async () =>
    ((await (await page.request.get('/api/tracks')).json()) as Array<{ title: string }>).map((t) => t.title);
  expect(await tracks()).toContain(title);

  const card = page.locator('article[data-job]', { hasText: 'Descarga' }).first();
  const jobId = await card.getAttribute('data-job');
  await card.getByRole('button', { name: 'Quitar de la lista' }).click();
  await expect(page.locator(`article[data-job="${jobId}"]`)).toHaveCount(0);
  await page.reload();
  await tab(page, 'Cola').click();
  await expect(page.locator(`article[data-job="${jobId}"]`)).toHaveCount(0);
  expect(await tracks()).toContain(title); // la canción sigue en la biblioteca
  // Un trabajo que no existe da 404.
  expect((await page.request.post('/api/jobs/no-existe/hide', { data: {} })).status()).toBe(404);

  const first = await apiDownload(page, [`dia1-${id}`]);
  const second = await apiDownload(page, [`dia2-${id}`]);
  await page.reload();
  await tab(page, 'Cola').click();
  await expect(page.locator(`article[data-job="${first}"]`)).toBeVisible();
  // Con un solo día queda un único «Limpiar terminados» (el de por día solo aparece con varios días).
  await page.getByRole('button', { name: 'Limpiar terminados', exact: true }).click();
  await page.getByRole('button', { name: 'Sí, quitar' }).click();
  await expect(page.locator(`article[data-job="${first}"]`)).toHaveCount(0);
  await expect(page.locator(`article[data-job="${second}"]`)).toHaveCount(0);

  const third = await apiDownload(page, [`dia3-${id}`]);
  await page.reload();
  await tab(page, 'Cola').click();
  await expect(page.locator(`article[data-job="${third}"]`)).toBeVisible();
  await page.getByRole('button', { name: 'Limpiar terminados', exact: true }).click();
  // El global pide confirmar: decir que no no quita nada.
  await page.getByRole('button', { name: 'No', exact: true }).click();
  await expect(page.locator(`article[data-job="${third}"]`)).toBeVisible();
  await page.getByRole('button', { name: 'Limpiar terminados', exact: true }).click();
  await page.getByRole('button', { name: 'Sí, quitar' }).click();
  await expect(page.locator('article[data-job]')).toHaveCount(0);
  expect(await tracks()).toContain(title);
});

test('Biblioteca: seleccionar todo respeta la búsqueda, tiene estado intermedio y exporta todas', async ({ page }) => {
  const id = uniqueId();
  const names = [`${id}-a`, `${id}-b`, `${id}-c`];
  for (const name of names) {
    await tab(page, 'Link').click();
    await download(page, name);
  }
  await tab(page, 'Biblioteca').click();
  await page.getByLabel('Buscar en la biblioteca').fill(id);
  await expect(page.getByRole('checkbox', { name: /^Seleccionar Canción / })).toHaveCount(3);

  const all = selectAll(page);
  const counter = page.getByText(/\d+ de \d+ marcadas/);
  await expect(counter).toHaveText('0 de 3 marcadas');
  await expect(page.getByRole('button', { name: 'Quitar selección' })).toHaveCount(0);

  // Marca solo lo que pasa la búsqueda, aunque haya más pistas en la biblioteca.
  await all.check();
  await expect(counter).toHaveText('3 de 3 marcadas');
  const one = page.getByRole('checkbox', { name: `Seleccionar Canción ${names[1]}` });
  await expect(one).toBeChecked();

  await one.uncheck();
  await expect(counter).toHaveText('2 de 3 marcadas');
  expect(await all.evaluate((el: HTMLInputElement) => el.indeterminate)).toBe(true);

  // Con selección parcial (intermedio) la casilla de la cabecera desmarca todo.
  await all.click();
  await expect(counter).toHaveText('0 de 3 marcadas');
  expect(await all.evaluate((el: HTMLInputElement) => el.indeterminate)).toBe(false);

  // Mayús+clic marca el tramo entre dos pistas.
  const boxes = page.getByRole('checkbox', { name: /^Seleccionar Canción / });
  await boxes.first().click();
  await boxes.last().click({ modifiers: ['Shift'] });
  await expect(counter).toHaveText('3 de 3 marcadas');

  const job = await queued(page, page.getByRole('button', { name: 'Exportar 3 pistas' }));
  await expect(job).toContainText('Exportación');
  await expect(job).toContainText('3 de 3 listos');
});

test('Biblioteca: si falla una tanda de nombres, conserva lo recibido y dice cuántas pistas quedaron', async ({
  page,
}) => {
  const id = uniqueId();
  // 600 pistas falsas: el servidor acepta 500 por tanda, así que son dos peticiones.
  const tracks = Array.from({ length: 600 }, (_, i) => ({
    id: `${id}-t${i}`,
    title: `Pista ${i} ${id}`,
    artist: null,
    album: null,
    kind: 'audio',
    duration: 60,
    container: 'mp3',
    height: null,
    has_cover: false,
    created_at: '2026-12-01T10:00:00Z',
    channel: null,
    channel_url: null,
    channel_avatar: null,
  }));
  await page.route(/\/api\/tracks(\?.*)?$/, (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    return route.fulfill({ json: tracks });
  });
  let calls = 0;
  await page.route('**/api/names/propose', (route) => {
    calls += 1;
    if (calls > 1) {
      return route.fulfill({
        status: 500,
        json: { error: { code: 'boom', message: 'Fallo simulado' } },
      });
    }
    const { tracks: ids } = route.request().postDataJSON() as { tracks: string[] };
    return route.fulfill({
      json: {
        warning: null,
        proposals: ids.map((track_id) => ({
          track_id,
          title: track_id,
          proposed: `Nombre ${track_id}`,
          origin: null,
          status: 'segura',
          changes: true,
          reason: '',
          channel: null,
          channel_url: null,
          channel_avatar: null,
        })),
      },
    });
  });

  await tab(page, 'Biblioteca').click();
  await expect(page.getByRole('checkbox', { name: /^Seleccionar Pista / })).toHaveCount(600);
  await selectAll(page).check();
  await expect(page.getByText('600 de 600 marcadas')).toBeVisible();
  await page.getByRole('button', { name: 'Proponer nombres' }).click();

  await expect(page.getByRole('alert')).toHaveText(
    'Se propusieron nombres para 500 de 600 pistas; el resto falló: Fallo simulado',
  );
  expect(calls).toBe(2);
});

test('tooltips propios: con foco y hover, aria-describedby, Escape y sin repetir la etiqueta', async ({ page }) => {
  const id = uniqueId();
  const title = await download(page, id);
  await tab(page, 'Biblioteca').click();
  await page.getByLabel('Buscar en la biblioteca').fill(id);
  const row = page.getByRole('listitem').filter({ hasText: title });
  const edit = row.getByRole('button', { name: /^Editar / });
  const bubble = page.getByRole('tooltip');

  // Con teclado: el globo aparece al enfocar, describe el botón y Escape lo cierra.
  await expect(bubble).toBeHidden();
  // Una tecla antes del foco: así el navegador lo trata como foco de teclado (:focus-visible).
  const focusWithKeyboard = async (target: Locator) => {
    await page.keyboard.press('Tab');
    await target.focus();
  };
  await focusWithKeyboard(edit);
  await expect(edit).toBeFocused();
  await expect(bubble).toBeVisible();
  await expect(bubble).toHaveText('Cambia título, artista, álbum y portada');
  expect(await described(edit)).toBe('Cambia título, artista, álbum y portada');
  await page.keyboard.press('Escape');
  await expect(bubble).toBeHidden();
  await expect(edit).toBeFocused();

  // Con el ratón: aparece al pasar y se va al salir.
  const play = row.getByRole('button', { name: /^Reproducir / });
  await play.hover();
  await expect(bubble).toBeVisible();
  await expect(bubble).toHaveText('Escucha la pista aquí mismo');
  await page.mouse.move(0, 0);
  await expect(bubble).toBeHidden();

  // El globo cabe en la ventana.
  await focusWithKeyboard(edit);
  await expect(bubble).toBeVisible();
  const box = (await bubble.boundingBox())!;
  const view = page.viewportSize()!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(view.width);
  expect(box.y + box.height).toBeLessThanOrEqual(view.height);

  // Los elementos del menú ⋯ llevan su descripción; Renombrar ya no repite su etiqueta.
  const menu = await openRowMenu(page, row);
  await expect.poll(() => described(menu.getByRole('menuitem', { name: 'Mostrar en carpeta' }))).toBe(
    'Abre la carpeta donde está este archivo',
  );
  await expect.poll(() => described(menu.getByRole('menuitem', { name: 'Borrar' }))).toMatch(/borra su archivo/);
  expect(await described(menu.getByRole('menuitem', { name: 'Renombrar' }))).toBe('');
  await page.keyboard.press('Escape');
  await expect(menu).toBeHidden();

  // Ningún botón lleva un `title` que repita su nombre, y los títulos cortados conservan el completo.
  for (const name of ['Link', 'Biblioteca', 'Cola', 'Archivos'] as const) {
    await tab(page, name).click();
    const repeated = await page.locator('main [title], [role="region"] [title]').evaluateAll((els) =>
      els
        .filter((el) => {
          const text = (el.getAttribute('aria-label') ?? el.textContent ?? '').trim().toLowerCase();
          const hint = (el.getAttribute('title') ?? '').trim().toLowerCase();
          return el.matches('button, [role="tab"], a') && (hint === text || text.includes(hint));
        })
        .map((el) => el.getAttribute('title')),
    );
    expect(repeated, `títulos repetidos en ${name}`).toEqual([]);
  }
  await tab(page, 'Biblioteca').click();
  await expect(row.locator('.row-title')).toHaveAttribute('title', title);
});

/** Una canción descargada y la Biblioteca abierta con su fila. */
async function libraryRow(page: Page): Promise<{ title: string; row: Locator }> {
  const id = uniqueId();
  const title = await download(page, id);
  await tab(page, 'Biblioteca').click();
  await page.getByLabel('Buscar en la biblioteca').fill(id);
  const row = page.getByRole('listitem').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  return { title, row };
}

test('menú ⋯: teclado completo, Escape y foco de vuelta, clic fuera', async ({ page }) => {
  const { row } = await libraryRow(page);
  const trigger = row.getByRole('button', { name: /^Más acciones de / });
  const menu = page.getByRole('menu');
  const items = menu.getByRole('menuitem');

  await expect(trigger).toHaveAttribute('aria-haspopup', 'menu');
  await expect(trigger).toHaveAttribute('aria-expanded', 'false');

  // Enter abre y deja el foco en la primera acción.
  await trigger.focus();
  await page.keyboard.press('Enter');
  await expect(menu).toBeVisible();
  await expect(trigger).toHaveAttribute('aria-expanded', 'true');
  await expect(items).toHaveText(['Renombrar', 'Recomendar parecidas', 'Mostrar en carpeta', 'Borrar']);
  await expect(items.nth(0)).toBeFocused();

  await page.keyboard.press('ArrowDown');
  await expect(items.nth(1)).toBeFocused();
  await page.keyboard.press('End');
  await expect(items.nth(3)).toBeFocused();
  await page.keyboard.press('ArrowDown'); // da la vuelta
  await expect(items.nth(0)).toBeFocused();
  await page.keyboard.press('ArrowUp');
  await expect(items.nth(3)).toBeFocused();
  await page.keyboard.press('Home');
  await expect(items.nth(0)).toBeFocused();

  // Escape cierra y devuelve el foco al botón.
  await page.keyboard.press('Escape');
  await expect(menu).toBeHidden();
  await expect(trigger).toBeFocused();
  await expect(trigger).toHaveAttribute('aria-expanded', 'false');

  // Flecha arriba abre y deja el foco en la última acción.
  await page.keyboard.press('ArrowUp');
  await expect(items.nth(3)).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(trigger).toBeFocused();

  // Flecha abajo también abre; Enter en una acción la ejecuta y cierra.
  await page.keyboard.press('ArrowDown');
  await expect(items.nth(0)).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(menu).toBeHidden();
  const dialog = page.getByRole('dialog', { name: 'Renombrar pista' });
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Cancelar' }).click();
  await expect(dialog).toBeHidden();
  await expect(trigger).toBeFocused();

  // Clic fuera cierra sin cambiar nada.
  await trigger.click();
  await expect(menu).toBeVisible();
  await page.getByRole('heading', { name: 'Biblioteca', level: 1 }).click();
  await expect(menu).toBeHidden();
  await expect(trigger).toHaveAttribute('aria-expanded', 'false');

  // Tab cierra el menú.
  await trigger.click();
  await expect(items.nth(0)).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(menu).toBeHidden();
});

test('menú ⋯: se coloca dentro de la ventana, bajo la cabecera y sin tapar el botón', async ({
  page,
}) => {
  const { row } = await libraryRow(page);
  const trigger = row.getByRole('button', { name: /^Más acciones de / });
  const header = (await page.getByRole('banner').boundingBox())!;
  for (const [width, height] of [
    [700, 360],
    [360, 360],
    [1440, 900],
  ]) {
    await page.setViewportSize({ width, height });
    await trigger.scrollIntoViewIfNeeded();
    const menu = await openRowMenu(page, row);
    const box = (await menu.boundingBox())!;
    const anchor = (await trigger.boundingBox())!;
    expect(box.x, `${width}×${height}`).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(width);
    expect(box.y).toBeGreaterThanOrEqual(header.y + header.height);
    expect(box.y + box.height).toBeLessThanOrEqual(height);
    // Debajo, encima o al lado del botón: nunca lo tapa.
    const apart =
      box.y >= anchor.y + anchor.height ||
      box.y + box.height <= anchor.y ||
      box.x >= anchor.x + anchor.width ||
      box.x + box.width <= anchor.x;
    expect(apart, `${width}×${height} ${JSON.stringify({ box, anchor })}`).toBe(true);
    await page.keyboard.press('Escape');
    await expect(menu).toBeHidden();
  }
});

test('Biblioteca: la portada reproduce la pista y alterna pausa', async ({ page }) => {
  const { title, row } = await libraryRow(page);
  const now = page.getByRole('region', { name: 'Ahora suena' });
  await expect(now).toContainText('Elige una pista');

  await row.getByRole('button', { name: `Reproducir ${title}` }).click();
  await expect(now.getByRole('heading', { name: title })).toBeVisible();
  const audio = page.locator('audio.media-hidden');
  await expect(audio).toBeAttached();
  // Controles propios (los nativos ya no salen).
  await expect(audio).not.toHaveAttribute('controls', /.*/);
  await expect(now.getByRole('group', { name: 'Reproducción de la canción' })).toBeVisible();
  await expect.poll(() => audio.evaluate((a: HTMLAudioElement) => a.paused)).toBe(false);

  // La misma portada pausa y vuelve a reproducir.
  await row.getByRole('button', { name: `Pausar ${title}` }).click();
  await expect.poll(() => audio.evaluate((a: HTMLAudioElement) => a.paused)).toBe(true);
  await row.getByRole('button', { name: `Reproducir ${title}` }).click();
  await expect.poll(() => audio.evaluate((a: HTMLAudioElement) => a.paused)).toBe(false);
});

test('Biblioteca: borrar desde el menú pide confirmación y solo borra al confirmar', async ({
  page,
}) => {
  const { title, row } = await libraryRow(page);

  await chooseFromMenu(page, row, 'Borrar');
  const dialog = page.getByRole('dialog', { name: 'Borrar de la biblioteca' });
  await expect(dialog).toContainText(`¿Borrar «${title}»?`);
  await dialog.getByRole('button', { name: 'Cancelar' }).click();
  await expect(dialog).toBeHidden();
  await expect(row).toHaveCount(1);

  await chooseFromMenu(page, row, 'Borrar');
  await dialog.getByRole('button', { name: 'Borrar pista' }).click();
  await expect(page.getByRole('status')).toContainText('Pista borrada de la biblioteca.');
  await expect(row).toHaveCount(0);
});

test('Biblioteca: Mostrar en carpeta desde el menú avisa de la ruta', async ({ page }) => {
  const { row } = await libraryRow(page);
  await chooseFromMenu(page, row, 'Mostrar en carpeta');
  await expect(page.getByRole('status')).toContainText('Ruta:');
});

test('ninguna pantalla tiene scroll horizontal a 360, 420, 1440 y 1920 px', async ({ page }) => {
  const { row } = await libraryRow(page);
  const fits = async (screen: string, width: number): Promise<void> => {
    const sizes = await page.evaluate(() => ({
      scroll: document.documentElement.scrollWidth,
      client: document.documentElement.clientWidth,
    }));
    expect(sizes.scroll, `${screen} a ${width} px`).toBeLessThanOrEqual(sizes.client);
  };
  const files = (name: string) =>
    page.getByRole('tablist', { name: 'Mis archivos' }).getByRole('tab', { name });

  for (const width of [360, 420, 1440, 1920]) {
    await page.setViewportSize({ width, height: 800 });
    const where = (screen: string) => fits(screen, width);

    await tab(page, 'Link').click();
    await expect(page.getByRole('heading', { name: 'Pega un link' })).toBeVisible();
    await where('Link');

    await tab(page, 'Cola').click();
    await expect(page.getByRole('heading', { name: 'Cola', level: 1 })).toBeVisible();
    await where('Cola');

    await tab(page, 'Biblioteca').click();
    await expect(page.getByRole('heading', { name: 'Biblioteca', level: 1 })).toBeVisible();
    await expect(row).toHaveCount(1);
    await where('Biblioteca');
    // Con la selección y sus acciones a la vista, la lista tampoco se desborda.
    await selectAll(page).check();
    await expect(page.getByRole('button', { name: /^Exportar( \d+ (archivos?|pistas?))?$/ })).toBeVisible();
    await where('Biblioteca con selección');
    await selectAll(page).uncheck();

    await tab(page, 'Archivos').click();
    await files('Volumen').click();
    await expect(page.getByRole('heading', { name: 'Mis archivos' })).toBeVisible();
    await where('Archivos: Volumen');
    await files('FLAC y portadas').click();
    await expect(page.getByRole('heading', { name: 'FLAC y portadas', level: 1 })).toBeVisible();
    await where('Archivos: FLAC');
    await files('Ordenar nombres').click();
    await expect(page.getByRole('heading', { name: 'Ordenar nombres', level: 1 })).toBeVisible();
    await where('Archivos: Ordenar nombres');
    await files('Reglas').click();
    await expect(page.getByRole('heading', { name: 'Reglas de nombres' })).toBeVisible();
    await where('Archivos: Reglas');

    await tab(page, 'Biblioteca').click();
    await row.getByRole('button', { name: /^Editar / }).click();
    await expect(page.getByRole('heading', { name: 'Editor', level: 1 })).toBeVisible();
    await where('Editor');
  }
});

test('Editor a 360 px: el selector de portada no pasa del ancho de la pantalla', async ({ page }) => {
  const { row } = await libraryRow(page);
  await page.setViewportSize({ width: 360, height: 800 });
  await row.getByRole('button', { name: /^Editar / }).click();
  await expect(page.getByRole('heading', { name: 'Editor', level: 1 })).toBeVisible();
  // Chromium mide el selector de archivo más ancho que Firefox; aquí se fuerza un ancho grande
  // para que la prueba detecte el desborde también en Firefox.
  await page.addStyleTag({ content: '#edit-cover { width: 420px; }' });
  const sizes = await page.evaluate(() => ({
    scroll: document.documentElement.scrollWidth,
    client: document.documentElement.clientWidth,
  }));
  expect(sizes.scroll, 'Editor a 360 px').toBeLessThanOrEqual(sizes.client);
  const box = await page.locator('#edit-cover').boundingBox();
  expect(box, 'selector de portada visible').not.toBeNull();
  expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual(sizes.client);
});

// -- Rediseño R2: pestañas, barras, columnas y selección ------------------------

const LIMIT_MS = process.env.CI ? 15_000 : 5000;

function fakeTracks(id: string, count: number): object[] {
  return Array.from({ length: count }, (_, i) => ({
    id: `${id}-t${i}`,
    title: `Pista ${i + 1} ${id}`,
    artist: null,
    album: null,
    kind: 'audio',
    duration: 60,
    container: 'mp3',
    height: null,
    has_cover: false,
    created_at: '2026-12-01T10:00:00Z',
    channel: null,
    channel_url: null,
    channel_avatar: null,
  }));
}

async function mockTracks(page: Page, tracks: object[]): Promise<void> {
  await page.route(/\/api\/tracks(\?.*)?$/, (route) =>
    route.request().method() === 'GET' ? route.fulfill({ json: tracks }) : route.fallback(),
  );
}

const state = (box: Locator) =>
  box.evaluate((el: HTMLInputElement) => ({ checked: el.checked, indeterminate: el.indeterminate }));

test('pestañas de Archivos: una sola parada de Tab, flechas mueven el foco y Enter, Espacio o clic activan', async ({ page }) => {
  await tab(page, 'Archivos').click();
  const list = page.getByRole('tablist', { name: 'Mis archivos' });
  const tabs = list.getByRole('tab');
  await expect(tabs).toHaveText(['Volumen', 'FLAC y portadas', 'Ordenar nombres', 'Reglas']);
  const names = ['Volumen', 'FLAC y portadas', 'Ordenar nombres', 'Reglas'];
  // `active`: pestaña activa (la única con tabindex 0); `focus`: la que tiene el foco.
  const on = async (active: number, focus: number) => {
    for (const [at, name] of names.entries()) {
      const item = list.getByRole('tab', { name });
      await expect(item).toHaveAttribute('aria-selected', String(at === active));
      await expect(item).toHaveAttribute('tabindex', at === active ? '0' : '-1');
    }
    await expect(list.getByRole('tab', { name: names[focus] })).toBeFocused();
    await expect(page.getByRole('tabpanel', { name: names[active] })).toBeVisible();
  };

  await list.getByRole('tab', { name: 'Volumen' }).focus();
  await page.keyboard.press('ArrowRight');
  await on(0, 1); // solo el foco se mueve
  await page.keyboard.press('End');
  await on(0, 3);
  await page.keyboard.press('ArrowRight'); // da la vuelta
  await on(0, 0);
  await page.keyboard.press('ArrowLeft'); // da la vuelta hacia atrás
  await on(0, 3);
  await page.keyboard.press('Home');
  await on(0, 0);
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('Enter');
  await on(1, 1);
  await expect(page.getByRole('heading', { name: 'FLAC y portadas', level: 1 })).toBeVisible();
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('Space');
  await on(3, 3);
  await list.getByRole('tab', { name: 'Ordenar nombres' }).click();
  await on(2, 2);

  // Con Tab se sale de la lista y, al volver con Mayús+Tab, el foco entra por la activa.
  await page.keyboard.press('ArrowRight'); // el foco pasa a «Reglas», detrás de la activa
  await page.keyboard.press('Tab');
  await expect(tabs.filter({ hasText: 'Reglas' })).not.toBeFocused();
  await page.keyboard.press('Shift+Tab');
  await expect(list.getByRole('tab', { name: 'Ordenar nombres' })).toBeFocused();

  // El foco visible se distingue de la pestaña activa (contorno verde, no subrayado).
  await list.getByRole('tab', { name: 'Volumen' }).focus();
  await page.keyboard.press('ArrowRight');
  const focusedOutline = await list.getByRole('tab', { name: 'FLAC y portadas' }).evaluate((el) => getComputedStyle(el).outlineStyle);
  expect(focusedOutline).not.toBe('none');
  await page.keyboard.press('Home');
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: 'Mis archivos', level: 1 })).toBeVisible();

  // Distintas de los botones: sin caja, con subrayado magenta solo en la activa.
  const styles = await list.getByRole('tab').evaluateAll((items) =>
    items.map((item) => {
      const css = getComputedStyle(item);
      return { top: css.borderTopWidth, under: css.borderBottomColor, selected: item.getAttribute('aria-selected') };
    }),
  );
  for (const item of styles) {
    expect(item.top).toBe('0px');
    expect(item.under === 'rgba(0, 0, 0, 0)').toBe(item.selected === 'false');
  }
});

test('pestañas de Archivos: moverse con flechas no desmonta la pantalla ni pierde lo marcado', async ({ page }) => {
  await tab(page, 'Archivos').click();
  await onlyMine(page);
  const list = page.getByRole('tablist', { name: 'Mis archivos' });
  const rows = page.getByRole('checkbox', { name: /^Seleccionar .+\.(flac|mp3|wav)$/ });
  await expect(rows).toHaveCount(3);
  await rows.nth(1).check();
  await expect(page.locator('.sel-count')).toHaveText('1 marcado');

  await list.getByRole('tab', { name: 'Volumen' }).focus();
  for (const key of ['ArrowRight', 'ArrowRight', 'ArrowRight', 'ArrowRight']) {
    await page.keyboard.press(key);
  }
  await expect(list.getByRole('tab', { name: 'Volumen' })).toBeFocused();
  await expect(list.getByRole('tab', { name: 'Volumen' })).toHaveAttribute('aria-selected', 'true');
  await expect(rows.nth(1)).toBeChecked();
  await expect(page.locator('.sel-count')).toHaveText('1 marcado');
});

test('Volumen: casilla de tres estados con y sin búsqueda y rangos con Mayús', async ({ page }) => {
  await hideDownloads(page); // las descargas de otras pruebas no cuentan aquí
  await tab(page, 'Archivos').click();
  await expect(page.getByRole('heading', { name: 'Mis archivos', level: 1 })).toBeVisible();
  const rows = page.getByRole('checkbox', { name: /^Seleccionar .+\.(flac|mp3|wav)$/ });
  await expect(rows).toHaveCount(3);
  const all = selectAll(page);
  const counter = page.locator('.sel-count');

  // Sin búsqueda: «todo».
  await expect(page.getByRole('checkbox', { name: 'Seleccionar todo' })).toBeVisible();
  expect(await state(all)).toEqual({ checked: false, indeterminate: false });
  await rows.nth(0).check();
  expect(await state(all)).toEqual({ checked: false, indeterminate: true });
  await all.click(); // desde el estado intermedio desmarca todo
  expect(await state(all)).toEqual({ checked: false, indeterminate: false });
  await expect(counter).toHaveText('0 marcados');
  await all.click();
  expect(await state(all)).toEqual({ checked: true, indeterminate: false });
  await expect(counter).toHaveText('3 marcados');
  await all.click();
  expect(await state(all)).toEqual({ checked: false, indeterminate: false });
  await expect(counter).toHaveText('0 marcados');

  // Con búsqueda: «lo filtrado», y lo marcado fuera de ella cuenta aparte.
  await rows.nth(0).check();
  await page.getByLabel('Buscar en mis archivos').fill('discos');
  await expect(rows).toHaveCount(1);
  await expect(page.getByRole('checkbox', { name: 'Seleccionar lo filtrado' })).toBeVisible();
  expect(await state(all)).toEqual({ checked: false, indeterminate: false });
  await expect(counter).toHaveText('1 marcado (1 fuera de la búsqueda)');
  await all.check();
  expect(await state(all)).toEqual({ checked: true, indeterminate: false });
  await expect(counter).toHaveText('2 marcados (1 fuera de la búsqueda)');
  await all.uncheck();
  await expect(counter).toHaveText('1 marcado (1 fuera de la búsqueda)');
  await page.getByLabel('Buscar en mis archivos').fill('');
  await all.click(); // estaba en estado intermedio: desmarca todo
  await expect(counter).toHaveText('0 marcados');
  await all.check();
  await expect(counter).toHaveText('3 marcados');
  await all.uncheck();
  await expect(counter).toHaveText('0 marcados');

  // Mayús+clic: marca el tramo y también lo quita.
  await rows.nth(0).click();
  await rows.nth(2).click({ modifiers: ['Shift'] });
  for (const index of [0, 1, 2]) await expect(rows.nth(index)).toBeChecked();
  await rows.nth(1).click(); // ancla nueva en la fila 1 (se desmarca)
  await rows.nth(2).click({ modifiers: ['Shift'] }); // tramo 1-2 se desmarca
  await expect(rows.nth(0)).toBeChecked();
  await expect(rows.nth(1)).not.toBeChecked();
  await expect(rows.nth(2)).not.toBeChecked();
});

test('FLAC: casilla de tres estados con y sin filtro y rangos con Mayús', async ({ page, request }) => {
  await withAudio(page, request, ['uno.wav', 'dos.mp3', 'tres.wav', 'cuatro.wav'], async () => {
    const rows = page.getByRole('checkbox', { name: /^Seleccionar .+\.(wav|mp3)$/ });
    await expect(rows).toHaveCount(4);
    const all = selectAll(page);
    await expect(page.getByRole('checkbox', { name: 'Seleccionar lo filtrado' })).toBeVisible(); // hay texto en la búsqueda
    expect(await state(all)).toEqual({ checked: false, indeterminate: false });
    await rows.nth(0).check();
    expect(await state(all)).toEqual({ checked: false, indeterminate: true });
    await all.click(); // intermedio: desmarca todo
    expect(await state(all)).toEqual({ checked: false, indeterminate: false });
    await expectCounts(page, 0, 4);
    await all.click();
    expect(await state(all)).toEqual({ checked: true, indeterminate: false });
    await expectCounts(page, 4, 4);

    // Con un formato filtrado «todo» son solo los que se ven.
    await page.getByRole('button', { name: /^MP3 \(/ }).click();
    await expectCounts(page, 1, 1);
    expect(await state(all)).toEqual({ checked: true, indeterminate: false });
    await page.getByRole('button', { name: /^MP3 \(/ }).click();
    await expectCounts(page, 1, 4);
    expect(await state(all)).toEqual({ checked: false, indeterminate: true });
    await all.click(); // intermedio: desmarca todo
    await expectCounts(page, 0, 4);
    await all.check();
    await expectCounts(page, 4, 4);
    await all.uncheck();
    await expectCounts(page, 0, 4);

    // Sin búsqueda ni filtro la casilla dice «todo».
    await page.getByLabel('Buscar archivos').fill('');
    await expect(page.getByRole('checkbox', { name: 'Seleccionar todo' })).toBeVisible();
    await page.getByLabel('Buscar archivos').fill('flac-');

    await rows.nth(0).click();
    await rows.nth(2).click({ modifiers: ['Shift'] });
    for (const index of [0, 1, 2]) await expect(rows.nth(index)).toBeChecked();
    await expect(rows.nth(3)).not.toBeChecked();
    await expectCounts(page, 3, 4);
  });
});

test('Biblioteca: «todo» sin y con búsqueda y rango con Mayús en medio de la lista', async ({ page }) => {
  const id = uniqueId();
  const names = ['a', 'b', 'c', 'd'].map((letter) => `${id}-${letter}`);
  for (const name of names) {
    await tab(page, 'Link').click();
    await download(page, name);
  }
  await tab(page, 'Biblioteca').click();
  const search = page.getByLabel('Buscar en la biblioteca');
  const boxes = page.getByRole('checkbox', { name: /^Seleccionar Canción / });
  const all = selectAll(page);
  const counter = page.locator('.sel-count');

  await search.fill(id);
  await expect(boxes).toHaveCount(4);
  await expect(page.getByRole('checkbox', { name: 'Seleccionar lo filtrado' })).toBeVisible();
  await all.check();
  await expect(counter).toHaveText('4 de 4 marcadas');

  // Sin búsqueda «todo» son todas las de la biblioteca; ya había 4 marcadas.
  await search.fill('');
  await expect(page.getByRole('checkbox', { name: 'Seleccionar todo' })).toBeVisible();
  const total = await boxes.count();
  expect(total).toBeGreaterThanOrEqual(4);
  await expect(counter).toHaveText(new RegExp(`^\\d+ de ${total} marcadas$`));
  await page.getByRole('checkbox', { name: 'Seleccionar todo' }).click();
  await expect(counter).toHaveText(`0 de ${total} marcadas`);

  await search.fill(id);
  await expect(boxes).toHaveCount(4);
  await boxes.nth(1).click();
  await boxes.nth(3).click({ modifiers: ['Shift'] });
  await expect(boxes.nth(0)).not.toBeChecked();
  for (const index of [1, 2, 3]) await expect(boxes.nth(index)).toBeChecked();
  expect(await state(all)).toEqual({ checked: false, indeterminate: true });
  await expect(counter).toHaveText('3 de 4 marcadas');
});

test('Biblioteca a 1440 px: las acciones de la lista van en una línea y Exportar solo está en la tarjeta', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { row } = await libraryRow(page);
  const propose = page.getByRole('button', { name: 'Proponer nombres' });
  await row.getByRole('checkbox').check();
  const fill = page.getByRole('button', { name: 'Rellenar géneros' });
  const boxes = await Promise.all([propose, fill].map((button) => button.boundingBox()));
  const [b, c] = boxes.map((box) => box!);
  expect(Math.abs(b.y - c.y)).toBeLessThanOrEqual(2);
  // Exportar vive solo en la tarjeta lateral, no en la barra de la lista.
  await expect(page.locator('.list-sel').getByRole('button', { name: /^Exportar/ })).toHaveCount(0);
  await expect(page.locator('.side').getByRole('button', { name: 'Exportar 1 pista' })).toBeVisible();
  // Y la casilla de la cabecera cae en la columna de las casillas de las filas.
  const head = (await selectAll(page).boundingBox())!;
  const mark = (await row.getByRole('checkbox').boundingBox())!;
  expect(Math.abs(head.x - mark.x)).toBeLessThanOrEqual(1);
});

test('las columnas caen en el mismo sitio en todas las filas', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const id = uniqueId();
  // Títulos de distinta longitud y un canal igual al artista (solo logo) entre otros.
  const tracks = fakeTracks(id, 4).map((track, i) => ({
    ...track,
    title: ['Corta', 'Una pista con un título bastante más largo que las otras', 'Media pista', 'Z'][i],
    artist: i === 2 ? 'Canal Uno' : 'Otra persona',
    kind: i === 3 ? 'video' : 'audio',
    height: i === 3 ? 1080 : null,
    duration: [9, 3725, 215, 59][i],
    channel: 'Canal Uno',
    channel_url: 'https://www.youtube.com/channel/uno',
    channel_avatar: 'https://avatars.example/uno.png',
  }));
  await mockTracks(page, tracks);
  await tab(page, 'Biblioteca').click();
  const rows = page.locator('li.track');
  await expect(rows).toHaveCount(4);
  const columns = async (list: Locator, selectors: string[]) => {
    const found: Array<Array<{ x: number; width: number }>> = [];
    for (const selector of selectors) {
      const boxes = await list.locator(selector).evaluateAll((items) =>
        items.map((item) => {
          const box = item.getBoundingClientRect();
          return { x: Math.round(box.x), width: Math.round(box.width) };
        }),
      );
      found.push(boxes);
    }
    return found;
  };
  const sameColumns = (found: Array<Array<{ x: number; width: number }>>, count: number) => {
    for (const boxes of found) {
      expect(boxes).toHaveLength(count);
      for (const box of boxes) {
        expect(Math.abs(box.x - boxes[0].x)).toBeLessThanOrEqual(1);
        expect(Math.abs(box.width - boxes[0].width)).toBeLessThanOrEqual(1);
      }
    }
  };
  sameColumns(
    await columns(page.locator('ul.tracks'), [
      '.row-check', '.thumb', '.row-name', '.track-channel', '.row-kind', '.row-num', '.row-actions',
    ]),
    4,
  );
  // El nombre se lleva el sobrante: es la columna más ancha.
  const widths = await rows.first().evaluate((li) =>
    [...li.children].map((cell) => cell.getBoundingClientRect().width),
  );
  expect(widths[2]).toBe(Math.max(...widths));

  // Volumen y FLAC: casilla, nombre, tipo, tamaño (y LUFS y acciones en Volumen).
  await tab(page, 'Archivos').click();
  const local = page.locator('ul.files');
  await onlyMine(page);
  await expect(local.locator('li')).toHaveCount(3);
  await page.getByRole('button', { name: 'Medir volumen de suelta.flac' }).click();
  await expect(page.getByRole('listitem').filter({ hasText: 'suelta.flac' })).toContainText('LUFS');
  sameColumns(
    await columns(local, ['.row-check', '.row-name', '.row-kind', '.row-num', '.lufs-cell', '.row-actions']),
    3,
  );
  await page.getByRole('tab', { name: 'FLAC y portadas' }).click();
  await expect(page.locator('ul.files li')).toHaveCount(3);
  sameColumns(await columns(page.locator('ul.files'), ['.row-check', '.row-name', '.row-kind', '.row-num']), 3);
});

test('los campos de búsqueda se leen enteros a 360, 420 y 1440 px', async ({ page }) => {
  const cut = (field: Locator) =>
    field.evaluate((el: HTMLInputElement) => {
      const css = getComputedStyle(el);
      const context = document.createElement('canvas').getContext('2d')!;
      context.font = `${css.fontWeight} ${css.fontSize} ${css.fontFamily}`;
      const room = el.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight);
      return { text: el.placeholder, need: Math.ceil(context.measureText(el.placeholder).width), room: Math.floor(room) };
    });
  for (const width of [360, 420, 1440, 1920]) {
    await page.setViewportSize({ width, height: 800 });
    await tab(page, 'Biblioteca').click();
    const library = await cut(page.getByLabel('Buscar en la biblioteca'));
    await tab(page, 'Archivos').click();
    await page.getByRole('tab', { name: 'Volumen' }).click();
    const local = await cut(page.getByLabel('Buscar en mis archivos'));
    await page.getByRole('tab', { name: 'FLAC y portadas' }).click();
    const flac = await cut(page.getByLabel('Buscar archivos'));
    for (const found of [library, local, flac]) {
      expect(found.need, `«${found.text}» a ${width} px`).toBeLessThanOrEqual(found.room);
    }
    // Las tres barras comparten relleno y alto de campo.
    const sizes = await page.evaluate(() => {
      const bar = document.querySelector('.list-bar')!;
      const css = getComputedStyle(bar);
      return { pad: css.padding, field: bar.querySelector('.search')!.getBoundingClientRect().height };
    });
    expect(sizes.field).toBeGreaterThanOrEqual(40);
  }
});

test('las tres barras de búsqueda tienen el mismo relleno y alto', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const measure = () =>
    page.evaluate(() => {
      const bar = document.querySelector('.list-bar')!;
      const css = getComputedStyle(bar);
      return {
        pad: `${css.paddingTop} ${css.paddingRight} ${css.paddingBottom} ${css.paddingLeft}`,
        height: Math.round(bar.getBoundingClientRect().height),
        field: Math.round(bar.querySelector('.search')!.getBoundingClientRect().height),
      };
    });
  await tab(page, 'Biblioteca').click();
  await expect(page.getByLabel('Buscar en la biblioteca')).toBeVisible();
  const library = await measure();
  await tab(page, 'Archivos').click();
  await expect(page.getByLabel('Buscar en mis archivos')).toBeVisible();
  const local = await measure();
  await page.getByRole('tab', { name: 'FLAC y portadas' }).click();
  await expect(page.getByLabel('Buscar archivos')).toBeVisible();
  const flac = await measure();
  expect(local).toEqual(library);
  expect(flac).toEqual(library);
});

test('con 500 pistas la selección sigue fluida en Biblioteca, Volumen y FLAC', async ({ page }) => {
  const id = uniqueId();
  await mockTracks(page, fakeTracks(id, 500));
  const files = Array.from({ length: 500 }, (_, i) => ({
    id: `${id}-f${i}`,
    name: `Archivo ${i + 1}.mp3`,
    folder: 'Discos',
    ext: 'mp3',
    size: 1000 + i,
    source: 'local',
    kind: 'audio',
  }));
  await page.route(/\/api\/files$/, (route) =>
    route.fulfill({ json: { folder: '/x', exists: true, truncated: false, files } }),
  );
  await page.route(/\/api\/flac\/files(\?.*)?$/, (route) =>
    route.fulfill({
      json: {
        folder: '/x', exists: true, truncated: false, free: 1e9,
        counts: { wav: 0, mp3: 500, m4a: 0, flac: 0 }, files,
      },
    }),
  );
  const timed = async (label: string, run: () => Promise<void>) => {
    const started = Date.now();
    await run();
    const ms = Date.now() - started;
    console.log(`${label}: ${ms} ms`);
    expect(ms).toBeLessThan(LIMIT_MS);
  };

  await tab(page, 'Biblioteca').click();
  const tracks = page.getByRole('checkbox', { name: /^Seleccionar Pista / });
  await expect(tracks).toHaveCount(500);
  await timed('Biblioteca: marcar 500', async () => {
    await selectAll(page).check();
    await expect(page.locator('.sel-count')).toHaveText('500 de 500 marcadas');
  });
  await timed('Biblioteca: quitar 500', async () => {
    await selectAll(page).uncheck();
    await expect(page.locator('.sel-count')).toHaveText('0 de 500 marcadas');
  });
  await timed('Biblioteca: rango de 500 con Mayús', async () => {
    await tracks.first().click();
    await tracks.last().click({ modifiers: ['Shift'] });
    await expect(page.locator('.sel-count')).toHaveText('500 de 500 marcadas');
  });

  await tab(page, 'Archivos').click();
  const local = page.getByRole('checkbox', { name: /^Seleccionar Archivo / });
  await expect(local).toHaveCount(500);
  await timed('Volumen: marcar 500', async () => {
    await selectAll(page).check();
    await expect(page.locator('.sel-count')).toHaveText('500 marcados');
  });
  await timed('Volumen: quitar 500', async () => {
    await selectAll(page).uncheck();
    await expect(page.locator('.sel-count')).toHaveText('0 marcados');
  });
  await timed('Volumen: rango de 500 con Mayús', async () => {
    await local.first().click();
    await local.last().click({ modifiers: ['Shift'] });
    await expect(page.locator('.sel-count')).toHaveText('500 marcados');
  });

  // FLAC pagina de 100 en 100: «todo» alcanza las 5 páginas y el rango, la que se ve.
  await page.getByRole('tab', { name: 'FLAC y portadas' }).click();
  const flac = page.getByRole('checkbox', { name: /^Seleccionar Archivo / });
  await expect(flac).toHaveCount(100);
  await timed('FLAC: marcar 500 en 5 páginas', async () => {
    await selectAll(page).check();
    await expect(page.locator('.sel-count')).toHaveText('500 marcados');
  });
  await timed('FLAC: quitar 500', async () => {
    await selectAll(page).uncheck();
    await expect(page.locator('.sel-count')).toHaveText('0 marcados');
  });
  await timed('FLAC: rango de la página con Mayús', async () => {
    await flac.first().click();
    await flac.last().click({ modifiers: ['Shift'] });
    await expect(page.locator('.sel-count')).toHaveText('100 marcados');
  });
});

// -- R3: consola compacta, estados vacíos, panel, tipografía y ancho --------------------------

test('consola: una línea en reposo, se expande al analizar sin perder el foco y --dock-h cuadra', async ({ page }) => {
  const heights = () =>
    page.evaluate(() => ({
      dock: document.querySelector('[aria-label="Descarga"]')!.getBoundingClientRect().height,
      css: parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--dock-h')),
    }));
  await expect(dock(page)).toBeVisible();
  const rest = await heights();
  expect(rest.dock).toBeLessThanOrEqual(56); // una línea, no ~140 px
  expect(Math.abs(rest.css - rest.dock)).toBeLessThanOrEqual(1);
  // Nada que pulsar mientras está en reposo: sin botones deshabilitados a la vista.
  await expect(dock(page).getByRole('button', { name: 'Descargar' })).toBeHidden();

  const id = uniqueId();
  await page.getByLabel('Link del video o de la lista').fill(`https://www.youtube.com/watch?list=${id}`);
  const analyze = page.getByRole('button', { name: 'Analizar', exact: true });
  await analyze.focus();
  await analyze.press('Enter');
  await expect(dock(page).getByRole('button', { name: 'Descargar' })).toBeVisible();
  // La consola no roba el foco: no queda dentro de ella.
  expect(await page.evaluate(() => document.activeElement?.closest('[aria-label="Descarga"]') ?? null)).toBeNull();
  // Abierta es más alta que en reposo (en escritorio va en una fila: ~84 px; en móvil, más).
  await expect.poll(async () => (await heights()).dock).toBeGreaterThan(70);
  await expect
    .poll(async () => {
      const now = await heights();
      return Math.abs(now.css - now.dock);
    })
    .toBeLessThanOrEqual(1);

  // Con la lista abierta, el final sigue sin quedar tapado.
  await expect
    .poll(async () => {
      await scrollToEnd(page);
      const last = (await page.getByRole('listitem').last().boundingBox())!;
      const panel = (await dock(page).boundingBox())!;
      return last.y + last.height - panel.y;
    })
    .toBeLessThanOrEqual(0);
});

test('Cola vacía: «Ir a Link» lleva a Link', async ({ page }) => {
  await page.route('**/api/jobs?*', (route) =>
    route.request().method() === 'GET' ? route.fulfill({ json: [] }) : route.continue(),
  );
  await tab(page, 'Cola').click();
  await expect(page.getByRole('heading', { name: 'No hay trabajos todavía' })).toBeVisible();
  await page.getByRole('button', { name: 'Ir a Link' }).click();
  await expect(page.getByRole('heading', { name: 'Pega un link', level: 1 })).toBeVisible();
  await expect(tab(page, 'Link')).toHaveAttribute('aria-current', 'page');
});

test('Ordenar nombres explica qué hacer y qué pasará antes de analizar', async ({ page }) => {
  await tab(page, 'Archivos').click();
  await page.getByRole('tab', { name: 'Ordenar nombres' }).click();
  const empty = page.getByRole('region', { name: 'Sin propuestas todavía' });
  await expect(empty).toBeVisible();
  await expect(empty).toContainText('Poner nombres');
  await expect(empty).toContainText('Nada cambia hasta que pulses');
  await page.getByRole('button', { name: 'Poner nombres' }).click();
  await expect(empty).toBeHidden();
  await expect(page.getByRole('region', { name: 'Propuestas' })).toBeVisible();
});

test('Accesos rápidos: «Quitar» es un icono × con nombre accesible', async ({ page }) => {
  const name = `Acceso ${uniqueId()}`;
  await analyze(page, 'v=quick-x');
  await expect(page.getByRole('heading', { name: 'Canción quick-x' })).toBeVisible();
  await page.getByLabel('Nombre del acceso rápido').fill(name);
  await page.getByRole('button', { name: 'Guardar link' }).click();
  const remove = page.getByRole('button', { name: `Quitar ${name}` });
  await expect(remove).toBeVisible();
  await expect(remove).toHaveText('');
  await expect(remove.locator('svg')).toHaveCount(1);
  await remove.click();
  await expect(remove).toHaveCount(0);
});

test('el botón principal queda fijo al pie del panel lateral y no tapa campos ni el foco', async ({ page }) => {
  for (const [width, height] of [[1440, 640], [420, 700]]) {
    await page.setViewportSize({ width, height });
    await tab(page, 'Archivos').click();
    await page.getByRole('tab', { name: 'Volumen' }).click();
    await onlyMine(page);
    const rows = page.getByRole('checkbox', { name: /^Seleccionar .+\.(flac|mp3|wav)$/ });
    await expect(rows).toHaveCount(3);
    await rows.nth(0).check();
    const go = page.getByRole('button', { name: /^Igualar \d+ archivos?$/ });
    await expect(go).toBeVisible();
    // Con el panel a la vista, su botón está a la vista sin recorrer el panel entero.
    const side = page.locator('aside.side');
    await side.evaluate((el) => el.scrollIntoView({ block: 'start' }));
    await page.evaluate(() => window.scrollBy(0, 60));
    await expect(go).toBeInViewport({ ratio: 1 });
    // Al enfocar el último campo del panel, el botón no lo tapa.
    const lastField = side.locator('input, select').last();
    await lastField.focus();
    await expect(lastField).toBeInViewport({ ratio: 1 });
    const [a, b] = await Promise.all([lastField.boundingBox(), go.boundingBox()]);
    expect(a!.y + a!.height).toBeLessThanOrEqual(b!.y + 1);
  }
});

test('tipografía: cinco tamaños como variables, mínimo 0.8rem y respaldo japonés', async ({ page }) => {
  const vars = await page.evaluate(() => {
    const css = getComputedStyle(document.documentElement);
    return {
      sizes: ['xs', 'sm', 'md', 'lg', 'xl'].map((k) => css.getPropertyValue(`--fs-${k}`).trim()),
      ui: css.getPropertyValue('--font-ui'),
    };
  });
  expect(vars.sizes.map(parseFloat)).toEqual([0.8, 0.9, 1, 1.25, 1.5]);
  expect(vars.ui).toContain('Noto Sans CJK JP');
  expect(vars.ui.indexOf('sans-serif')).toBeLessThan(vars.ui.indexOf('Noto Sans CJK JP'));

  const smallest = async (): Promise<string[]> =>
    page.evaluate(() => {
      const bad: string[] = [];
      for (const el of document.querySelectorAll<HTMLElement>('body *')) {
        if (!el.offsetParent && getComputedStyle(el).position !== 'fixed') continue;
        const hasText = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent!.trim());
        if (hasText && parseFloat(getComputedStyle(el).fontSize) < 12.79) {
          bad.push(`${el.tagName}.${el.className} ${getComputedStyle(el).fontSize}`);
        }
      }
      return bad;
    });
  for (const width of [420, 1440]) {
    await page.setViewportSize({ width, height: 800 });
    // Archivos va al final: las pruebas siguientes usan sus pestañas.
    for (const name of ['Link', 'Cola', 'Biblioteca', 'Ajustes', 'Archivos'] as const) {
      await tab(page, name).click();
      expect(await smallest(), `${name} a ${width} px`).toEqual([]);
    }
    for (const view of ['Volumen', 'FLAC y portadas', 'Ordenar nombres', 'Reglas']) {
      await page.getByRole('tab', { name: view }).click();
      expect(await smallest(), `${view} a ${width} px`).toEqual([]);
    }
  }
});

test('la columna principal crece a 1440 px o más y los textos largos siguen cómodos', async ({ page }) => {
  const shell = async (width: number) => {
    await page.setViewportSize({ width, height: 900 });
    return page.evaluate(() => ({
      main: document.querySelector('main')!.getBoundingClientRect().width,
      header: document.querySelector('.app-header-inner')!.getBoundingClientRect().width,
      intro: document.querySelector('.screen-head p')!.getBoundingClientRect().width,
    }));
  };
  const narrow = await shell(1300);
  const wide = await shell(1440);
  const wider = await shell(1920);
  expect(narrow.main).toBeLessThanOrEqual(1180);
  expect(wide.main).toBeGreaterThan(1300);
  expect(wider.main).toBeGreaterThan(wide.main);
  expect(wide.header).toBe(wide.main); // el logo sigue alineado con la columna
  // Párrafo de introducción: nunca más ancho que ~70 caracteres.
  expect(wider.intro).toBeLessThanOrEqual(70 * 16);
});

test('Biblioteca: las acciones de lo marcado caben en una línea a 1440 y 1920 px', async ({ page }) => {
  const { row } = await libraryRow(page);
  for (const width of [1440, 1920]) {
    await page.setViewportSize({ width, height: 900 });
    await row.getByRole('checkbox').check();
    const buttons = [
      page.getByRole('button', { name: 'Rellenar géneros' }),
      page.getByRole('button', { name: 'Proponer nombres' }),
    ];
    const boxes = (await Promise.all(buttons.map((button) => button.boundingBox()))).map((box) => box!);
    for (const box of boxes) {
      expect(Math.abs(box.y - boxes[0].y), `a ${width} px`).toBeLessThanOrEqual(2);
    }
    await row.getByRole('checkbox').uncheck();
  }
});


// -- Ajustes: cookies de YouTube (todo con cookies falsas) ------------------------------------

const COOKIE_SECRET = 'FALSO-valor-secreto-123';
const COOKIE_FILE = 'mis-cookies-privadas-falsas.txt';
const FAR = Math.floor(Date.now() / 1000) + 400 * 86400;

function fakeCookies(extra = ''): Buffer {
  const row = (domain: string, name: string, value: string) =>
    `${domain}\tTRUE\t/\tTRUE\t${FAR}\t${name}\t${value}\n`;
  return Buffer.from(
    '# Netscape HTTP Cookie File\n' +
      row('.youtube.com', 'SAPISID', COOKIE_SECRET) +
      row('.youtube.com', 'PREF', 'f1=1') +
      row('.example.org', 'otro', 'AJENO-no-debe-guardarse') +
      extra,
  );
}

/** El servidor se comparte entre navegadores: cada prueba lo deja sin cookies, como lo encontró. */
async function clearCookies(page: Page): Promise<void> {
  const origin = new URL(page.url() === 'about:blank' ? test.info().project.use.baseURL! : page.url()).origin;
  await page.request.delete('/api/cookies', { headers: { Origin: origin } });
}

async function openSettings(page: Page): Promise<void> {
  await page.goto('/');
  await tab(page, 'Ajustes').click();
  await expect(page.getByRole('heading', { name: 'Ajustes', level: 1 })).toBeVisible();
}

test.describe('Ajustes: cookies', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/');
    await clearCookies(page);
  });
  test.afterEach(async ({ page }) => {
    await clearCookies(page);
  });

  test('subir, reemplazar y quitar, sin dejar nada en el navegador', async ({ page }) => {
    const logs: string[] = [];
    page.on('console', (message) => logs.push(message.text()));
    await openSettings(page);

    const status = page.getByTestId('cookies-status');
    await expect(status).toHaveText('Sin cookies · opcional');
    await expect(page.getByText('Es opcional:')).toBeVisible();
    await expect(page.getByText(/Usa una cuenta secundaria/)).toBeVisible();
    await expect(page.getByRole('button', { name: 'Quitar', exact: true })).toHaveCount(0);

    const picker = page.getByLabel('Elegir archivo de cookies');
    await picker.setInputFiles({ name: COOKIE_FILE, mimeType: 'text/plain', buffer: fakeCookies() });
    await expect(page.getByRole('status').filter({ hasText: 'Cookies guardadas' })).toContainText(
      'Se descartó 1 cookie de otros sitios',
    );
    await expect(page.getByRole('status').filter({ hasText: 'Cookies guardadas' })).toContainText('Descargas');
    await expect(status).toHaveText(/Activas · vencen el \d{1,2} \w{3} \d{4}/);
    await expect(page.locator('input[type="file"]')).toHaveValue('');

    // Reemplazar con otro archivo válido.
    await page.getByLabel('Reemplazar el archivo de cookies').setInputFiles({
      name: 'otro.txt',
      mimeType: 'text/plain',
      buffer: fakeCookies(),
    });
    await expect(page.getByRole('status').filter({ hasText: 'Cookies guardadas' })).toBeVisible();

    // Un archivo malo da un error y no quita las que había.
    await page.getByLabel('Reemplazar el archivo de cookies').setInputFiles({
      name: 'malo.txt',
      mimeType: 'text/plain',
      buffer: Buffer.from('esto no son cookies'),
    });
    const alert = page.getByRole('alert');
    await expect(alert).toBeVisible();
    await expect(alert).not.toContainText('esto no son cookies');
    await expect(status).toHaveText(/Activas/);

    // Quitar pide confirmación y se puede cancelar.
    await page.getByRole('button', { name: 'Quitar', exact: true }).click();
    const dialog = page.getByRole('dialog', { name: 'Quitar las cookies' });
    await expect(dialog).toContainText('no cierra la sesión en YouTube');
    await dialog.getByRole('button', { name: 'Cancelar' }).click();
    await expect(dialog).toBeHidden();
    await expect(status).toHaveText(/Activas/);

    await page.getByRole('button', { name: 'Quitar', exact: true }).click();
    await dialog.getByRole('button', { name: 'Quitar cookies' }).click();
    await expect(status).toHaveText('Sin cookies · opcional');
    await expect(page.getByRole('status').filter({ hasText: 'Cookies quitadas' })).toBeVisible();

    // Nada en la pantalla, la consola ni el almacenamiento del navegador.
    const body = await page.locator('body').innerText();
    for (const secret of [COOKIE_SECRET, COOKIE_FILE, 'AJENO-no-debe-guardarse']) {
      expect(body).not.toContain(secret);
      expect(logs.join('\n')).not.toContain(secret);
    }
    const stored = await page.evaluate(async () => {
      const databases = (await indexedDB.databases?.()) ?? [];
      return {
        local: JSON.stringify({ ...localStorage }),
        session: JSON.stringify({ ...sessionStorage }),
        databases: databases.length,
        caches: await Promise.all(
          (await caches.keys()).map(async (name) => {
            const cache = await caches.open(name);
            return (await cache.keys()).map((request) => request.url);
          }),
        ),
      };
    });
    expect(stored.local + stored.session).not.toMatch(/cookie|FALSO|SAPISID/i);
    expect(stored.databases).toBe(0);
    expect(JSON.stringify(stored.caches)).not.toContain('/api/cookies');
  });

  test('botones desactivados durante la subida y rechazo por tamaño sin enviar', async ({ page }) => {
    let puts = 0;
    await page.route('**/api/cookies', async (route) => {
      if (route.request().method() === 'PUT') {
        puts += 1;
        await new Promise((resolve) => setTimeout(resolve, 800));
      }
      await route.continue();
    });
    await openSettings(page);

    await page.getByLabel('Elegir archivo de cookies').setInputFiles({
      name: 'enorme.txt',
      mimeType: 'text/plain',
      buffer: Buffer.alloc(1024 * 1024 + 1, 97),
    });
    await expect(page.getByRole('alert')).toContainText('1 MB');
    expect(puts).toBe(0);

    await page.getByLabel('Elegir archivo de cookies').setInputFiles({
      name: 'a.txt',
      mimeType: 'text/plain',
      buffer: fakeCookies(),
    });
    await expect(page.getByText('Guardando…')).toBeVisible();
    await expect(page.locator('input[type="file"]')).toBeDisabled();
    await expect(page.getByTestId('cookies-status')).toHaveText(/Activas/);
    await expect(page.getByRole('button', { name: 'Quitar', exact: true })).toBeEnabled();
    expect(puts).toBe(1);
  });

  test('se usa con teclado', async ({ page }) => {
    await openSettings(page);
    const picker = page.locator('input[type="file"]');
    await picker.focus();
    await expect(picker).toBeFocused();
    // Foco visible en el botón que lo rodea.
    const outline = await page.locator('.file-btn').evaluate((el) => getComputedStyle(el).outlineStyle);
    expect(outline).not.toBe('none');
    // Los pasos para exportar se abren con el teclado.
    await page.getByText('Cómo exportar las cookies').focus();
    await page.keyboard.press('Enter');
    await expect(page.getByText('Abre una ventana privada')).toBeVisible();
  });

  test('cabe de 360 a 1440 px sin desbordar, con las cinco pestañas visibles', async ({ page }) => {
    await openSettings(page);
    await page.getByLabel('Elegir archivo de cookies').setInputFiles({
      name: 'a.txt',
      mimeType: 'text/plain',
      buffer: fakeCookies(),
    });
    await expect(page.getByTestId('cookies-status')).toHaveText(/Activas/);
    for (const width of [360, 420, 1440]) {
      await page.setViewportSize({ width, height: 800 });
      for (const name of ['Link', 'Cola', 'Biblioteca', 'Archivos', 'Ajustes'] as const) {
        await expect(tab(page, name)).toBeInViewport({ ratio: 1 });
      }
      const nav = (await page.getByRole('navigation', { name: 'Secciones' }).boundingBox())!;
      const logo = (await page.getByRole('img', { name: 'MD-Time' }).boundingBox())!;
      expect(logo.x + logo.width).toBeLessThanOrEqual(nav.x);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      // Las pestañas no se pisan entre sí.
      const boxes = [];
      for (const name of ['Link', 'Cola', 'Biblioteca', 'Archivos', 'Ajustes'] as const) {
        boxes.push((await tab(page, name).boundingBox())!);
      }
      for (let i = 1; i < boxes.length; i++) {
        expect(boxes[i].x).toBeGreaterThanOrEqual(boxes[i - 1].x + boxes[i - 1].width - 0.5);
      }
    }
  });
});

test.describe('Ajustes: estados que el servidor de prueba no puede producir', () => {
  const base = { mode: 'fallback', expires: null, message: 'x' };
  async function withCookies(page: Page, cookies: Record<string, unknown>): Promise<void> {
    await page.route('**/api/integrations', (route) =>
      route.fulfill({ json: { cookies: { ...base, ...cookies } } }),
    );
  }

  test('cookies de .env: se explica sin rutas y no hay Quitar', async ({ page }) => {
    await withCookies(page, { status: 'active', source: 'env', can_save: true, expires: '2027-03-01' });
    await openSettings(page);
    await expect(page.getByTestId('cookies-status')).toHaveText('Activas · vencen el 1 mar 2027');
    await expect(page.getByText('Se usa el archivo configurado en tu equipo')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Quitar', exact: true })).toHaveCount(0);
    await expect(page.getByLabel('Reemplazar el archivo de cookies')).toBeAttached();
  });

  test('vencidas: aviso con botón que abre Ajustes', async ({ page }) => {
    await withCookies(page, { status: 'expired', source: 'app', can_save: true });
    await page.goto('/');
    const banner = page.locator('.banner').filter({ hasText: 'Cookies de YouTube' });
    await expect(banner).not.toContainText('README');
    await banner.getByRole('button', { name: 'Abrir Ajustes' }).click();
    await expect(page.getByTestId('cookies-status')).toHaveText('Vencidas');
    await expect(page.getByText('Exporta un archivo nuevo')).toBeVisible();
    // En Ajustes el aviso de arriba no se repite.
    await expect(banner).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Quitar', exact: true })).toBeVisible();
  });

  test('sin can_save: se explica y no se ofrece subir', async ({ page }) => {
    await withCookies(page, { status: 'unset', source: 'none', can_save: false });
    await openSettings(page);
    await expect(page.getByText('MD-Time no puede guardar cookies en este equipo.')).toBeVisible();
    await expect(page.locator('input[type="file"]')).toHaveCount(0);
  });
});

test.describe('Ajustes: tus carpetas', () => {
  const good = (overrides: Record<string, unknown> = {}) => ({
    docker: true,
    folders: [
      {
        key: 'data', path: 'C:/Users/TU-USUARIO/Music/MD-Time', exists: true, readable: true,
        writable: true, count: 12, truncated: false,
      },
      {
        key: 'music', path: 'C:/Users/TU-USUARIO/Music', exists: true, readable: true,
        writable: true, count: 340, truncated: false, ...overrides,
      },
    ],
  });

  test('con el servidor real: rutas del equipo, estado y una petición sin rutas', async ({ page }) => {
    const bodies: (string | null)[] = [];
    page.on('request', (request) => {
      if (request.url().endsWith('/api/folders/check')) bodies.push(request.postData());
    });
    await openSettings(page);
    const data = page.getByTestId('folder-data');
    const music = page.getByTestId('folder-music');
    await expect(data).toContainText('C:/Users/TU-USUARIO/Music/MD-Time');
    await expect(music).toContainText('C:/Users/TU-USUARIO/Music');
    await expect(data).toContainText('Lista para usar');
    await expect(data).not.toContainText('Se puede leer');
    await expect(music).toContainText(/\d+ archivos? de audio o video/);
    await expect(data).toContainText(/(\d+ canci(ón|ones)|Todavía no hay canciones)/);
    await expect(page.getByText('Todo bien', { exact: true })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Tus carpetas' })).toBeVisible();
    expect(bodies).toEqual(['{}']);
    // Sin promesas falsas: no hay forma de cambiarlas desde la app.
    await expect(page.getByRole('button', { name: /cambiar|elegir carpeta/i })).toHaveCount(0);
  });

  test('una carpeta con problema explica qué hacer; los pasos mencionan el instalador', async ({ page }) => {
    await page.route('**/api/folders/check', (route) =>
      route.fulfill({ json: good({ exists: false, readable: false, writable: false, count: null }) }),
    );
    await openSettings(page);
    const music = page.getByTestId('folder-music');
    await expect(music).toContainText('No existe');
    await expect(music.getByRole('status')).toContainText('La carpeta no existe.');
    await expect(page.getByText('Todo bien')).toHaveCount(0);
    // Una sola indicación, fuera de las tarjetas; abre el desplegable y le da el foco.
    await expect(page.getByText('Para arreglarlo, mira')).toHaveCount(1);
    await expect(music).not.toContainText('Para arreglarlo');
    await page.getByRole('button', { name: '«Cómo cambiar las carpetas»' }).click();
    await expect(page.locator('summary', { hasText: 'Cómo cambiar las carpetas' })).toBeFocused();
    await expect(page.getByText('Instalar.cmd')).toBeVisible();
    await expect(page.getByText('./start.sh --configurar')).toBeVisible();
  });

  test('sin permiso y sin escritura se distinguen de «no existe»', async ({ page }) => {
    await page.route('**/api/folders/check', (route) =>
      route.fulfill({ json: good({ readable: false, writable: false, count: null }) }),
    );
    await openSettings(page);
    await expect(page.getByTestId('folder-music').getByRole('status')).toContainText('no tiene permiso para leer');
    await expect(page.getByTestId('folder-music')).not.toContainText('La carpeta no existe');
  });

  test('«Volver a comprobar» se desactiva mientras trabaja y no se repite sola', async ({ page }) => {
    let calls = 0;
    let release!: () => void;
    const gate = new Promise<void>((resolve) => (release = resolve));
    await page.route('**/api/folders/check', async (route) => {
      calls += 1;
      if (calls === 2) await gate;
      await route.fulfill({ json: good() });
    });
    await openSettings(page);
    const again = page.getByRole('button', { name: 'Volver a comprobar' });
    await expect(again).toBeEnabled();
    await again.click();
    await expect(page.getByRole('button', { name: 'Comprobando…' })).toBeDisabled();
    release();
    await expect(again).toBeEnabled();
    await page.waitForTimeout(500);
    expect(calls).toBe(2);
  });

  test('si falla la comprobación se avisa con un mensaje fijo', async ({ page }) => {
    await page.route('**/api/folders/check', (route) =>
      route.fulfill({ status: 500, json: { error: { code: 'internal_error', message: 'Error interno.' } } }),
    );
    await openSettings(page);
    await expect(page.getByRole('alert').filter({ hasText: 'No se pudieron comprobar las carpetas' })).toBeVisible();
  });

  test('si ya hay otra comprobación en marcha se avisa sin dar la avería por hecha', async ({ page }) => {
    let calls = 0;
    await page.route('**/api/folders/check', (route) => {
      calls += 1;
      if (calls === 1) {
        return route.fulfill({
          status: 409,
          json: { error: { code: 'folders_busy', message: 'Ya se están comprobando tus carpetas. Espera un momento y vuelve a intentarlo.' } },
        });
      }
      return route.fulfill({ json: good() });
    });
    await openSettings(page);
    await expect(page.getByRole('status').filter({ hasText: 'Ya se están comprobando tus carpetas' })).toBeVisible();
    await expect(page.getByText('No se pudieron comprobar las carpetas')).toHaveCount(0);
    await expect(page.getByText('Comprobando las carpetas…')).toHaveCount(0);
    const again = page.getByRole('button', { name: 'Volver a comprobar' });
    await expect(again).toBeEnabled();
    await again.click();
    await expect(page.getByText('Todo bien', { exact: true })).toBeVisible();
    await expect(page.getByText('Ya se están comprobando tus carpetas')).toHaveCount(0);
  });

  test('«./data» se muestra como carpeta dentro de MD-Time', async ({ page }) => {
    await page.route('**/api/folders/check', (route) =>
      route.fulfill({ json: { ...good(), folders: good().folders.map((f) => ({ ...f, path: f.key === 'data' ? './data' : './music-local' })) } }),
    );
    await openSettings(page);
    await expect(page.getByTestId('folder-data')).toContainText('la carpeta «data» dentro de MD-Time');
  });

  test('Archivos: si falta la carpeta de música lleva a Ajustes', async ({ page }) => {
    await page.route('**/api/files', (route) =>
      route.fulfill({ json: { folder: 'x', exists: false, truncated: false, files: [] } }),
    );
    await page.goto('/');
    await tab(page, 'Archivos').click();
    await expect(page.getByText('No existe la carpeta de música')).toBeVisible();
    await expect(page.locator('body')).not.toContainText('MUSICA_LOCAL');
    await page.getByRole('button', { name: 'Abrir Ajustes' }).click();
    await expect(page.getByRole('heading', { name: 'Tus carpetas' })).toBeVisible();
  });

  const LONG = 'C:/Users/TU-USUARIO/Muy/larga/ruta/de/musica/con/muchas/carpetas/anidadas/para/probar/que/no/desborda/nunca/jamas/de/los/jamases/y/mas';
  for (const width of [360, 420, 768, 1440]) {
    test(`sin desbordar a ${width} px con rutas largas, con problema y con cookies`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.route('**/api/folders/check', (route) =>
        route.fulfill({
          json: {
            docker: true,
            folders: [
              { key: 'data', path: LONG + '/datos', exists: true, readable: true, writable: false, count: 12, truncated: false },
              { key: 'music', path: LONG, exists: true, readable: true, writable: true, count: 500, truncated: true },
            ],
          },
        }),
      );
      await page.route('**/api/integrations', (route) =>
        route.fulfill({
          json: { cookies: { status: 'active', source: 'app', can_save: true, mode: 'fallback', expires: '2027-03-01', message: 'x' } },
        }),
      );
      await openSettings(page);
      await expect(page.getByTestId('folder-music')).toBeVisible();
      await expect(page.getByTestId('folder-data')).toContainText('Con problema');
      await page.locator('summary', { hasText: 'Cómo exportar las cookies' }).click();
      await page.locator('summary', { hasText: 'Cómo cambiar las carpetas' }).click();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      // Ninguna tarjeta ni ruta se sale de su caja.
      for (const id of ['folder-data', 'folder-music']) {
        const card = (await page.getByTestId(id).boundingBox())!;
        expect(card.x + card.width).toBeLessThanOrEqual(width);
        const path = (await page.getByTestId(id).locator('.folder-path').boundingBox())!;
        expect(path.x + path.width).toBeLessThanOrEqual(card.x + card.width + 0.5);
      }
      // Dos columnas con sitio de sobra; una sola en pantallas estrechas.
      const heads = await page.locator('.settings-block').evaluateAll((els) => els.map((el) => el.getBoundingClientRect().x));
      if (width >= 1024) expect(heads[1]).toBeGreaterThan(heads[0] + 100);
      else expect(heads[1]).toBe(heads[0]);
    });
  }

  test('estado de un vistazo: carpetas bien = una sola etiqueta; el detalle solo si falla', async ({ page }) => {
    await page.route('**/api/folders/check', (route) => route.fulfill({ json: good() }));
    await openSettings(page);
    await expect(page.getByText('Lista para usar')).toHaveCount(2);
    await expect(page.getByText('Se puede leer')).toHaveCount(0);
    await expect(page.getByText('Se puede escribir')).toHaveCount(0);
    await expect(page.getByTestId('folder-music').locator('.num')).toHaveText('340');
    await expect(page.getByTestId('folder-music')).toContainText('aquí se guarda lo que exportas');
  });

  test('sin escritura en la música: avisa qué no podrá hacer y muestra el detalle', async ({ page }) => {
    await page.route('**/api/folders/check', (route) => route.fulfill({ json: good({ writable: false }) }));
    await openSettings(page);
    const music = page.getByTestId('folder-music');
    await expect(music.getByRole('status')).toContainText('no podrá guardar exportaciones, corregir nombres ni convertir a FLAC');
    await expect(music).toContainText('No se puede escribir');
    await expect(music.getByRole('status')).toContainText('MD-Time no puede escribir en esta carpeta');
    await expect(music).toContainText('Con problema');
    await expect(page.getByText('Hay un problema')).toBeVisible();
  });

  test('conteo recortado: «Más de 500» destacado', async ({ page }) => {
    await page.route('**/api/folders/check', (route) =>
      route.fulfill({ json: good({ count: 500, truncated: true }) }),
    );
    await openSettings(page);
    await expect(page.getByTestId('folder-music').locator('.num')).toHaveText('Más de 500');
  });

  test('el estado de las cookies inválidas se dice con icono y texto', async ({ page }) => {
    await page.route('**/api/integrations', (route) =>
      route.fulfill({
        json: { cookies: { status: 'invalid', source: 'app', can_save: true, mode: 'fallback', expires: null, message: 'x' } },
      }),
    );
    await openSettings(page);
    const badge = page.getByTestId('cookies-status');
    await expect(badge).toHaveText('Inválidas');
    await expect(badge.locator('svg')).toBeAttached();
    // Se lee como estado, no como botón: sin marco.
    expect(await badge.evaluate((el) => getComputedStyle(el).borderTopWidth)).toBe('0px');
  });

  test('los desplegables tienen área táctil de 44 px', async ({ page }) => {
    await openSettings(page);
    for (const text of ['Cómo exportar las cookies', 'Cómo cambiar las carpetas']) {
      const box = (await page.locator('summary', { hasText: text }).boundingBox())!;
      expect(box.height).toBeGreaterThanOrEqual(44);
    }
  });
});

test.describe('Cabecera con el botón de apagar (Windows)', () => {
  test.use({
    userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36',
  });

  test('cinco pestañas y apagar caben sin desbordar', async ({ page }) => {
    await page.goto('/');
    for (const width of [360, 420, 570, 571, 700, 900]) {
      await page.setViewportSize({ width, height: 700 });
      const nav = (await page.getByRole('navigation', { name: 'Secciones' }).boundingBox())!;
      const logo = (await page.getByRole('img', { name: 'MD-Time' }).boundingBox())!;
      expect(logo.x + logo.width, `logo a ${width}`).toBeLessThanOrEqual(nav.x);
      expect(nav.x + nav.width, `nav a ${width}`).toBeLessThanOrEqual(width);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await expect(tab(page, 'Ajustes')).toBeInViewport({ ratio: 1 });
      await expect(page.locator('.power-button')).toBeInViewport({ ratio: 1 });
    }
  });
});

test('Biblioteca en escritorio: la página no hace scroll y solo se desplaza la lista', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { row } = await libraryRow(page);
  await page.getByLabel('Buscar en la biblioteca').fill('');
  await row.locator('.thumb').click();
  const metrics = await page.evaluate(() => {
    const root = document.documentElement;
    const scroller = document.querySelector('.list-scroll') as HTMLElement;
    const bar = document.querySelector('.list-sel') as HTMLElement;
    const grid = document.querySelector('.library-grid') as HTMLElement;
    return {
      page: root.scrollHeight - root.clientHeight,
      scrollerOverflow: getComputedStyle(scroller).overflowY,
      barPosition: bar.getBoundingClientRect().top,
      scrollerTop: scroller.getBoundingClientRect().top,
      gridBottom: grid.getBoundingClientRect().bottom,
      viewport: window.innerHeight,
    };
  });
  expect(metrics.page).toBeLessThanOrEqual(1);
  expect(metrics.scrollerOverflow).toBe('auto');
  expect(metrics.gridBottom).toBeLessThanOrEqual(metrics.viewport);
  // La cabecera de la lista queda por encima del contenedor que se desplaza.
  expect(metrics.barPosition).toBeLessThan(metrics.scrollerTop);
  await page.screenshot({ path: '../.opencode/tasks/capturas/biblioteca-layout-audio-1440x900.png' });

  // Una sola tarjeta lateral con las dos secciones y un único scroll interno.
  const card = (await page.locator('.side').boundingBox())!;
  const art = (await page.locator('.now-art').boundingBox())!;
  expect(Math.abs(art.width - art.height)).toBeLessThanOrEqual(2);
  expect(art.height).toBeLessThanOrEqual(card.height * 0.38 + 2);
  await expect(page.locator('.side .now')).toBeVisible();
  await expect(page.locator('.side .export')).toBeAttached();
  const nested = await page.evaluate(() =>
    [...document.querySelectorAll('.side *')].filter((el) => {
      const overflow = getComputedStyle(el).overflowY;
      return (overflow === 'auto' || overflow === 'scroll') && !el.classList.contains('side-scroll');
    }).length,
  );
  expect(nested).toBe(0);
  // El bloque de formatos se alcanza con el scroll de la tarjeta.
  await page.locator('.export .hint').last().scrollIntoViewIfNeeded();
  await expect(page.locator('.export .hint').last()).toBeInViewport();
  const tall = (await page.locator('.side').boundingBox())!;
  expect(tall.y + tall.height).toBeLessThanOrEqual(metrics.viewport);
  // El layout llega hasta el borde inferior (el dock, si está visible).
  const dockH = await page.evaluate(() => parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--dock-h')) || 0);
  expect(metrics.viewport - dockH - metrics.gridBottom).toBeLessThanOrEqual(16);

  // En móvil vuelve el scroll normal de la página.
  await page.setViewportSize({ width: 360, height: 740 });
  const overflow = await page.evaluate(() => getComputedStyle(document.querySelector('.list-scroll') as HTMLElement).overflowY);
  expect(overflow).toBe('visible');
  await page.screenshot({ path: '../.opencode/tasks/capturas/biblioteca-layout-360.png', fullPage: true });
});

test('Biblioteca: un video en «Ahora suena» usa controles propios y se ve en 16:9', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const id = uniqueId();
  await analyze(page, `v=${id}`);
  const title = `Canción ${id}`;
  await expect(page.getByRole('heading', { name: title })).toBeVisible();
  await dock(page).getByRole('radio', { name: 'Video' }).check();
  const job = await queued(page, dock(page).getByRole('button', { name: 'Descargar' }));
  await expect(job).toContainText('1 de 1 listos');
  await tab(page, 'Biblioteca').click();
  await page.getByLabel('Buscar en la biblioteca').fill(id);
  const row = page.getByRole('listitem').filter({ hasText: title });
  await row.getByRole('button', { name: `Ver ${title}` }).click();
  const now = page.getByRole('region', { name: 'Ahora suena' });
  const video = now.locator('video');
  await expect(video).toBeVisible();
  await expect(video).not.toHaveAttribute('controls', /.*/);
  await expect(now.getByRole('group', { name: 'Reproducción de el video' })).toBeVisible();
  const box = (await video.boundingBox())!;
  expect(Math.abs(box.width / box.height - 16 / 9)).toBeLessThan(0.05);
  await page.screenshot({ path: '../.opencode/tasks/capturas/biblioteca-layout-video-1440x900.png' });
});

test('Biblioteca a 1440x900 sin pista sonando: «Exportar selección» se ve entero sin scroll', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await libraryRow(page);
  await page.getByLabel('Buscar en la biblioteca').fill('');
  const now = page.getByRole('region', { name: 'Ahora suena' });
  await expect(now).toContainText('Elige una pista');
  // «Ahora suena» queda compacto.
  expect((await now.boundingBox())!.height).toBeLessThan(120);
  const fit = await page.evaluate(() => {
    const scroll = document.querySelector('.side-scroll') as HTMLElement;
    const hint = [...document.querySelectorAll('.export .hint')].at(-1) as HTMLElement;
    return {
      overflow: scroll.scrollHeight - scroll.clientHeight,
      hintBottom: hint.getBoundingClientRect().bottom,
      cardBottom: scroll.getBoundingClientRect().bottom,
    };
  });
  expect(fit.overflow).toBeLessThanOrEqual(1);
  expect(fit.hintBottom).toBeLessThanOrEqual(fit.cardBottom);
  await expect(page.locator('.side').getByText('Igualar volumen')).toBeVisible();
  await page.screenshot({ path: '../.opencode/tasks/capturas/biblioteca-layout-sinpista-1440x900.png' });
});

const SHOT = '../.opencode/tasks/capturas/';

/**
 * Espera a que la maqueta se asiente: sin transiciones en curso y con `--dock-h` igual al alto
 * real del dock. El dock crece con una transición de 0,2 s al llegar un análisis y `fit` lo sigue
 * fotograma a fotograma, así que medir el scroll de página antes de eso da falsos positivos.
 */
async function layoutSettled(page: Page): Promise<void> {
  await expect
    .poll(() =>
      page.evaluate(async () => {
        if (document.getAnimations().length > 0) return false;
        // Un fotograma más: el ajuste de `fit` se mide en requestAnimationFrame.
        await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        const dock = document.querySelector<HTMLElement>('.dock');
        const published = parseFloat(
          getComputedStyle(document.documentElement).getPropertyValue('--dock-h'),
        );
        return document.getAnimations().length === 0 && (!dock || Math.abs(dock.offsetHeight - published) < 1);
      }),
    )
    .toBe(true);
}


async function pageScroll(page: Page): Promise<number> {
  return page.evaluate(() => document.documentElement.scrollHeight - document.documentElement.clientHeight);
}

test('escritorio: ninguna pantalla hace scroll de página y solo se desplazan las zonas largas', async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  const mainScrolls = () =>
    page.evaluate(() =>
      [...document.querySelectorAll<HTMLElement>('[data-scroll-main]')].some(
        (el) => el.scrollHeight - el.clientHeight > 1,
      ),
    );

  // Link vacío cabe entero: ni scroll de página ni zona desplazable.
  await expect(page.getByRole('heading', { name: 'Pega un link' })).toBeVisible();
  expect(await pageScroll(page)).toBeLessThanOrEqual(1);
  await page.screenshot({ path: `${SHOT}pantallas-link-vacio-1440x900.png` });

  // Link con una lista larga: se desplazan los resultados, la cabecera queda fija.
  await analyze(page, `list=500-${uniqueId()}`);
  await expect(page.locator('.entries li').first()).toBeVisible();
  await layoutSettled(page);
  expect(await pageScroll(page)).toBeLessThanOrEqual(1);
  expect(await mainScrolls()).toBe(true);
  await expect(page.locator('.playlist-head')).toBeInViewport();
  await page.screenshot({ path: `${SHOT}pantallas-link-1440x900.png` });

  // Cola con trabajos.
  const id = uniqueId();
  await page.goto('/');
  const title = await download(page, id);
  await tab(page, 'Cola').click();
  await expect(page.getByRole('heading', { name: 'Cola', level: 1 })).toBeVisible();
  expect(await pageScroll(page)).toBeLessThanOrEqual(1);
  await page.screenshot({ path: `${SHOT}pantallas-cola-1440x900.png` });

  await tab(page, 'Archivos').click();
  await expect(page.getByRole('heading', { name: 'Mis archivos' })).toBeVisible();
  await expect(page.locator('li.file').first()).toBeVisible();
  expect(await pageScroll(page)).toBeLessThanOrEqual(1);
  await page.screenshot({ path: `${SHOT}pantallas-archivos-1440x900.png` });

  await tab(page, 'Ajustes').click();
  await expect(page.getByRole('heading', { name: 'Ajustes', level: 1 })).toBeVisible();
  expect(await pageScroll(page)).toBeLessThanOrEqual(1);
  await page.screenshot({ path: `${SHOT}pantallas-ajustes-1440x900.png` });

  await tab(page, 'Biblioteca').click();
  const row = page.getByRole('listitem').filter({ hasText: title });
  await row.getByRole('button', { name: 'Editar' }).click();
  await expect(page.getByRole('heading', { name: 'Editor', level: 1 })).toBeVisible();
  await expect(page.getByRole('heading', { name: title })).toBeVisible();
  expect(await pageScroll(page)).toBeLessThanOrEqual(1);
  await page.screenshot({ path: `${SHOT}pantallas-editor-1440x900.png` });

  // Móvil: cada pantalla vuelve al scroll de página.
  await page.setViewportSize({ width: 360, height: 740 });
  await page.screenshot({ path: `${SHOT}pantallas-editor-360.png`, fullPage: true });
  expect(await pageScroll(page)).toBeGreaterThan(50);
  await page.getByRole('button', { name: /Cerrar|Volver/ }).first().click().catch(() => undefined);
  for (const name of ['Link', 'Cola', 'Archivos', 'Ajustes'] as const) {
    await tab(page, name).click();
    await page.waitForTimeout(250);
    await page.screenshot({ path: `${SHOT}pantallas-${name.toLowerCase()}-360.png`, fullPage: true });
  }
});

test('escritorio: con teclado se llega a todos los controles de Ajustes y del Editor', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const id = uniqueId();
  const title = await download(page, id);

  const walk = async () => {
    const visible = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement;
      const box = el.getBoundingClientRect();
      return { ok: box.bottom > 0 && box.top < window.innerHeight - 8, what: `${el.tagName} ${el.id} ${el.className} ${el.textContent?.slice(0, 30)} ${box.top}/${box.bottom}` };
    });
    expect(visible.ok, visible.what).toBe(true);
  };
  const tabThrough = async (count: number) => {
    for (let i = 0; i < count; i += 1) {
      await page.keyboard.press('Tab');
      await walk();
    }
    expect(await pageScroll(page)).toBeLessThanOrEqual(1);
  };

  await tab(page, 'Ajustes').click();
  await expect(page.getByRole('heading', { name: 'Ajustes', level: 1 })).toBeVisible();
  await tab(page, 'Ajustes').focus();
  await tabThrough(45);

  await tab(page, 'Biblioteca').click();
  await page.getByRole('listitem').filter({ hasText: title }).getByRole('button', { name: 'Editar' }).click();
  await expect(page.getByRole('heading', { name: 'Editor', level: 1 })).toBeVisible();
  await page.getByRole('button', { name: /Volver/ }).focus();
  await tabThrough(60);
});

test('barra de scroll: sigue la lista de Biblioteca en escritorio y la página en móvil', async ({ page }) => {
  // Ventana baja y pocas pistas: la lista ya necesita scroll propio.
  await page.setViewportSize({ width: 1440, height: 900 });
  for (let i = 0; i < 3; i += 1) {
    await page.goto('/');
    await download(page, `${uniqueId()}-${i}`);
  }
  await page.setViewportSize({ width: 1440, height: 520 });
  await tab(page, 'Biblioteca').click();
  const bar = page.locator('.scroll-progress > div');
  const list = page.locator('.list-scroll');
  await expect(page.locator('li.track').nth(2)).toBeVisible();
  await expect.poll(() => bar.getAttribute('style')).toContain('scaleX(0)');
  await list.evaluate((el) => (el.scrollTop = (el.scrollHeight - el.clientHeight) / 2));
  await expect
    .poll(async () => Number(/scaleX\(([\d.]+)\)/.exec((await bar.getAttribute('style')) ?? '')?.[1] ?? 0))
    .toBeGreaterThan(0.3);
  await list.evaluate((el) => (el.scrollTop = el.scrollHeight));
  await expect.poll(() => bar.getAttribute('style')).toContain('scaleX(1)');
  // Filtrar hasta que no quede nada que desplazar: vuelve a 0.
  await page.getByLabel('Buscar en la biblioteca').fill('no-existe-ninguna-pista');
  await expect.poll(() => bar.getAttribute('style')).toContain('scaleX(0)');
  await page.getByLabel('Buscar en la biblioteca').fill('');

  await page.setViewportSize({ width: 360, height: 400 });
  await expect(page.locator('li.track').nth(2)).toBeVisible();
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await expect.poll(() => bar.getAttribute('style')).toContain('scaleX(1)');
  await page.evaluate(() => window.scrollTo(0, 0));
  await expect.poll(() => bar.getAttribute('style')).toContain('scaleX(0)');
});

test('Biblioteca: tarjeta lateral con cerrar, borrar por icono y un único Exportar fijo', async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  const titles: string[] = [];
  for (let i = 0; i < 3; i += 1) {
    await page.goto('/');
    titles.push(await download(page, `${uniqueId()}-t${i}`));
  }
  await tab(page, 'Biblioteca').click();
  const now = page.getByRole('region', { name: 'Ahora suena' });
  const side = page.locator('.side');
  const exportButton = side.getByRole('button', { name: /^Exportar/ });
  const play = (title: string) => page.getByRole('button', { name: `Reproducir ${title}` }).click();

  // Sin pista ni marcas: Exportar está, deshabilitado y con su explicación.
  await expect(exportButton).toBeDisabled();
  await expect(side.locator('[data-export-why]')).toContainText('Marca pistas o pon una a sonar');
  await expect(page.locator('.list-sel').getByRole('button', { name: /^Exportar/ })).toHaveCount(0);

  // Suena una pista sin marcas: se exporta esa. La X queda arriba a la derecha, junto al título.
  await play(titles[0]);
  await expect(now.getByRole('heading', { name: titles[0] })).toBeVisible();
  await expect(exportButton).toHaveText('Exportar esta pista');
  const close = now.getByRole('button', { name: 'Cerrar reproductor' });
  const head = (await now.getByRole('heading', { name: 'Ahora suena' }).boundingBox())!;
  const x = (await close.boundingBox())!;
  expect(Math.abs(x.y + x.height / 2 - (head.y + head.height / 2))).toBeLessThan(14);
  expect(x.x).toBeGreaterThan(head.x + head.width);
  expect(await close.getAttribute('aria-label')).toBe('Cerrar reproductor');
  await page.screenshot({ path: `${SHOT}tarjeta-sonando-sin-marcas-1440x900.png` });

  // Borrar es solo icono, con la misma confirmación de siempre.
  const del = now.getByRole('button', { name: `Borrar ${titles[0]}` });
  await expect(del).toHaveText('');
  await del.click();
  const dialog = page.getByRole('dialog', { name: 'Borrar de la biblioteca' });
  await expect(dialog).toContainText(`¿Borrar «${titles[0]}»?`);
  await dialog.getByRole('button', { name: 'Cancelar' }).click();
  await expect(dialog).toBeHidden();

  // Exportar la pista que suena, sin marcar nada.
  const job = await queued(page, exportButton);
  await expect(job).toContainText('1 de 1 listos');
  await tab(page, 'Biblioteca').click();

  // La X cierra el reproductor.
  await play(titles[1]);
  await expect(now.getByRole('heading', { name: titles[1] })).toBeVisible();
  await now.getByRole('button', { name: 'Cerrar reproductor' }).click();
  await expect(now).toContainText('Elige una pista');
  await expect(exportButton).toBeDisabled();

  // El botón Exportar sigue a la vista aunque la tarjeta haga scroll.
  await page.setViewportSize({ width: 1440, height: 560 });
  await play(titles[1]);
  await expect(exportButton).toBeInViewport();
  const scrolled = await page.locator('.side-scroll').evaluate((el) => {
    el.scrollTop = el.scrollHeight;
    return el.scrollHeight > el.clientHeight;
  });
  expect(scrolled).toBe(true);
  await expect(exportButton).toBeInViewport();
  await page.setViewportSize({ width: 1440, height: 900 });

  // Con una marcada, Ahora suena sigue; con dos desaparece y se detiene la pista.
  await page.getByRole('checkbox', { name: `Seleccionar ${titles[1]}` }).check();
  await expect(exportButton).toHaveText('Exportar 1 pista');
  await expect(now).toBeVisible();
  await page.getByRole('checkbox', { name: `Seleccionar ${titles[2]}` }).check();
  await expect(now).toHaveCount(0);
  await expect(page.locator('audio')).toHaveCount(0);
  await expect(exportButton).toHaveText('Exportar 2 pistas');
  await page.getByRole('checkbox', { name: `Seleccionar ${titles[0]}` }).check();
  await expect(exportButton).toHaveText('Exportar 3 pistas');
  await expect(side.getByRole('heading', { name: 'Exportar selección' })).toBeVisible();
  await page.screenshot({ path: `${SHOT}tarjeta-3-marcadas-1440x900.png` });

  // Al volver a 1 marcada se puede elegir una pista y reaparece.
  await page.getByRole('checkbox', { name: `Seleccionar ${titles[0]}` }).uncheck();
  await page.getByRole('checkbox', { name: `Seleccionar ${titles[2]}` }).uncheck();
  await play(titles[2]);
  await expect(now.getByRole('heading', { name: titles[2] })).toBeVisible();

  // Móvil: la barra fija con Exportar abre la hoja, como siempre.
  await page.setViewportSize({ width: 360, height: 740 });
  await expect(page.locator('.side').getByRole('button', { name: /^Exportar/ })).toHaveCount(0);
  await page.getByRole('toolbar', { name: 'Acciones de las pistas marcadas' }).getByRole('button', { name: 'Exportar' }).click();
  await expect(page.getByRole('dialog', { name: 'Exportar selección' })).toBeVisible();
});

// -- Sub-pantallas de Archivos sin scroll de página (FLAC, Ordenar nombres, Reglas) ------------

/** Progreso (0 a 1) de la barra superior. */
async function topBar(page: Page): Promise<number> {
  const style = (await page.locator('.scroll-progress > div').getAttribute('style')) ?? '';
  return Number(/scaleX\(([\d.]+)\)/.exec(style)?.[1] ?? 0);
}

/** Desplaza la lista de la pantalla y comprueba que la barra superior la sigue. */
async function checkListScroll(page: Page, list: Locator, shot: string): Promise<void> {
  await expect.poll(() => pageScroll(page)).toBeLessThanOrEqual(1);
  expect(await list.evaluate((el) => el.scrollHeight - el.clientHeight)).toBeGreaterThan(50);
  expect(await page.locator('[data-fit-off]').count()).toBe(0);
  await expect.poll(() => topBar(page)).toBe(0);
  await list.evaluate((el) => (el.scrollTop = (el.scrollHeight - el.clientHeight) / 2));
  await expect.poll(() => topBar(page)).toBeGreaterThan(0.3);
  // Las filas con content-visibility cambian de alto al dibujarse: se insiste hasta el final.
  await expect
    .poll(async () => {
      await list.evaluate((el) => (el.scrollTop = el.scrollHeight));
      return topBar(page);
    })
    .toBe(1);
  expect(await pageScroll(page)).toBeLessThanOrEqual(1);
  await page.screenshot({ path: `${SHOT}${shot}-1440x900.png` });
  await list.evaluate((el) => (el.scrollTop = 0));
}

test('escritorio: FLAC, Ordenar nombres y Reglas sin scroll de página; la lista mueve la barra', async ({
  page,
  request,
}) => {
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  const id = uniqueId();
  const audio = Array.from({ length: 40 }, (_, n) => `Pista ${String(n).padStart(2, '0')}.wav`);

  // FLAC: la lista de archivos se desplaza; opciones y «Revisar y aplicar» siempre a la vista.
  await withAudio(page, request, audio, async () => {
    await expect(page.locator('li.file').first()).toBeVisible();
    await checkListScroll(page, page.locator('.flac-list .list-scroll'), 'pantallas-flac');
    await expect(review(page)).toBeInViewport();
    await expect(page.getByRole('button', { name: 'Limpiar metadatos' })).toBeInViewport();
    // Con teclado: el foco de una fila baja la lista, no la página.
    await select(page, 'Pista 39.wav').focus();
    expect(await pageScroll(page)).toBeLessThanOrEqual(1);
    await expect(select(page, 'Pista 39.wav')).toBeInViewport();
    // Ventana baja: el ajuste se apaga y vuelve el scroll de página.
    await page.setViewportSize({ width: 1440, height: 380 });
    await page.waitForTimeout(500);
    await expect(page.locator('section.fit[data-fit-off]')).toHaveCount(1);
    await page.setViewportSize({ width: 360, height: 740 });
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${SHOT}pantallas-flac-360.png`, fullPage: true });
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  // Ordenar nombres: la lista de propuestas; la barra con «Aplicar» queda fija.
  const names = Array.from({ length: 40 }, (_, n) => `Rola ${n} ${id} - KR Ex-aid.mp3`);
  await withMusic(request, names, async () => {
    await openNames(page);
    await page.getByLabel('Buscar propuestas').fill(id);
    await expect(page.getByRole('button', { name: 'Aplicar 40' })).toBeVisible();
    await checkListScroll(page, page.locator('.proposals .list-scroll'), 'pantallas-nombres');
    await expect(page.getByRole('button', { name: /^Aplicar/ })).toBeInViewport();
    await page.setViewportSize({ width: 360, height: 740 });
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${SHOT}pantallas-nombres-360.png`, fullPage: true });
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  // Reglas: las reglas se desplazan; formato y «Guardar reglas» fijos.
  await tab(page, 'Archivos').click();
  await page.getByRole('tab', { name: 'Reglas' }).click();
  await expect(page.getByRole('heading', { name: 'Reglas de nombres', level: 1 })).toBeVisible();
  await page.getByRole('heading', { name: 'Riders', exact: false }).first().click();
  await checkListScroll(page, page.locator('.rules-main'), 'pantallas-reglas');
  await expect(page.getByRole('button', { name: 'Guardar reglas' })).toBeInViewport();
  await expect(page.getByLabel('Formato de nombres')).toBeInViewport();
  await page.setViewportSize({ width: 360, height: 740 });
  await page.waitForTimeout(300);
  await page.screenshot({ path: `${SHOT}pantallas-reglas-360.png`, fullPage: true });
});

test('escritorio: con la ventana muy baja Archivos y Biblioteca no se aplastan y vuelve el scroll de página', async ({
  page,
}) => {
  test.setTimeout(90_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await download(page, uniqueId());
  const grid = (sel: string) => page.locator(sel).evaluate((el) => el.getBoundingClientRect().height);
  const rem = await page.evaluate(() => parseFloat(getComputedStyle(document.documentElement).fontSize));

  for (const [name, sel, min] of [
    ['Archivos', '.local-grid', 14],
    ['Biblioteca', '.library-grid', 14],
  ] as const) {
    await tab(page, name).click();
    await expect(page.locator(sel)).toBeVisible();
    await page.setViewportSize({ width: 1440, height: 900 });
    await layoutSettled(page);
    expect(await pageScroll(page)).toBeLessThanOrEqual(1);
    await expect(page.locator('section.fit[data-fit-off]')).toHaveCount(0);
    // Ventana baja: lo mínimo de la zona no cabe, `fit` se apaga y manda el scroll de página.
    await page.setViewportSize({ width: 1440, height: 420 });
    await expect(page.locator('section.fit[data-fit-off]')).toHaveCount(1);
    expect(await grid(sel)).toBeGreaterThanOrEqual(min * rem - 1);
    expect(await pageScroll(page)).toBeGreaterThan(20);
  }
});
