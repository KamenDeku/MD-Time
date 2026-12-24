// Géneros y recomendaciones: la API de pistas, géneros y recomendaciones se simula con page.route.
// Lo demás (salud, trabajos, etc.) lo responde el servidor de pruebas, sin red real.
// Sin esperas fijas ni reintentos: todo se espera con expect y con el reloj de Playwright.
import { join } from 'node:path';
import { expect, test as base, type Page, type Route } from '@playwright/test';

const SHOTS = join(process.cwd(), '..', '.opencode', 'tasks', 'generos-capturas');

interface MockTrack {
  id: string;
  title: string;
  artist: string | null;
  album: string | null;
  kind: 'audio' | 'video';
  duration: number;
  container: string;
  height: number | null;
  has_cover: boolean;
  created_at: string;
  channel: string | null;
  channel_url: string | null;
  channel_avatar: string | null;
  genres: string[];
  tags: string[];
  genre_source: 'auto' | 'user' | null;
}

function track(id: string, title: string, genres: string[], extra: Partial<MockTrack> = {}): MockTrack {
  return {
    id,
    title,
    artist: 'Artista de prueba',
    album: null,
    kind: 'audio',
    duration: 215,
    container: 'm4a',
    height: null,
    has_cover: false,
    created_at: '2026-12-18T10:00:00Z',
    channel: 'Canal de prueba',
    channel_url: null,
    channel_avatar: null,
    genres,
    tags: [],
    genre_source: genres.length > 0 ? 'auto' : null,
    ...extra,
  };
}

const TRACKS: MockTrack[] = [
  track('t0', 'Sin género alguno', []),
  track('t1', 'Una sola etiqueta', ['J-Pop']),
  track('t2', 'Dos etiquetas', ['Rock', 'Indie rock']),
  track('t3', 'Tres etiquetas con un título bastante largo para comprobar la fila de una línea', ['Rock', 'Indie rock', 'Electrónica']),
  track('t4', 'Cinco etiquetas puestas a mano', ['Rock', 'Pop', 'Soul', 'Funk', 'Un género con un nombre larguísimo de verdad'], { genre_source: 'user' }),
  track('t5', 'Un video', ['Rock'], { kind: 'video', height: 720, container: 'mp4' }),
];

interface Rec {
  operation_id: string | null;
  scope: string | null;
  id: string | null;
  status: string;
  done: number;
  total: number;
  progress: number;
  message: string | null;
  created_at: string | null;
  items: unknown[];
}

const rec = (status: string, extra: Partial<Rec> = {}): Rec => ({
  operation_id: 'op1',
  scope: 'track',
  id: 't1',
  status,
  done: 0,
  total: 3,
  progress: 0,
  message: null,
  created_at: '2026-12-19T09:00:00Z',
  items: [],
  ...extra,
});

const item = (n: number, url = `https://www.youtube.com/watch?v=abcdefghi0${n}`) => ({
  kind: 'track',
  title: `Parecida número ${n}`,
  artist: `Artista ${n}`,
  reason: 'Parecida a lo que ya tienes',
  seed: { title: 'Una sola etiqueta', artist: 'Artista de prueba' },
  score: 3 - n,
  youtube_url: url,
  duration: 180 + n,
});

interface Spy {
  seen: string[];
  patches: Array<Record<string, unknown>>;
  fills: Array<Record<string, unknown>>;
  recPosts: Array<Record<string, unknown>>;
  exports: Array<Record<string, any>>;
  recCancels: number;
}

const test = base.extend<{ spy: Spy }>({
  spy: [
    async ({ page }, use) => {
      const spy: Spy = { seen: [], patches: [], fills: [], recPosts: [], exports: [], recCancels: 0 };
      const problems: string[] = [];
      page.on('pageerror', (error) => problems.push(error.message));
      page.on('request', (request) => spy.seen.push(`${request.method()} ${new URL(request.url()).pathname}`));
      await page.route(
        (url) => url.hostname !== '127.0.0.1',
        (route) => {
          problems.push(`petición externa: ${route.request().url()}`);
          return route.abort();
        },
      );
      await page.addInitScript(() => {
        // El test emite eventos SSE sobre la conexión real de la app.
        const Real = window.EventSource;
        (window as any).EventSource = class extends Real {
          constructor(url: string | URL, init?: EventSourceInit) {
            super(url, init);
            (window as any).__sse = this;
          }
        };
      });
      await use(spy);
      // Recomendar nunca descarga ni encola.
      expect(spy.seen.filter((line) => line.includes('/api/downloads'))).toEqual([]);
      expect(problems).toEqual([]);
    },
    { auto: true },
  ],
});

const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, json: body });
const apiError = (route: Route, status: number, code: string, message: string) =>
  json(route, { error: { code, message } }, status);

/** Pistas simuladas (con búsqueda y tipo, como el servidor) y espías de lo que se envía. */
async function mockTracks(page: Page, spy: Spy, tracks: MockTrack[] = TRACKS): Promise<void> {
  await page.route(/\/api\/tracks(\?.*)?$/, (route) => {
    const url = new URL(route.request().url());
    const q = (url.searchParams.get('q') ?? '').toLowerCase();
    const kind = url.searchParams.get('kind');
    return json(
      route,
      tracks.filter(
        (t) => (!q || t.title.toLowerCase().includes(q)) && (!kind || t.kind === kind),
      ),
    );
  });
  await page.route('**/api/exports', (route) => {
    spy.exports.push(route.request().postDataJSON());
    return json(route, { job_id: 'job-x', status: 'queued' }, 202);
  });
}

async function openLibrary(page: Page, spy: Spy, tracks: MockTrack[] = TRACKS): Promise<void> {
  await mockTracks(page, spy, tracks);
  await page.goto('/');
  await page.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name: 'Biblioteca' }).click();
  await expect(page.locator('li.track')).toHaveCount(tracks.length);
}

const row = (page: Page, title: string) => page.locator('li.track').filter({ hasText: title });
const counts = (page: Page) => page.locator('.sel-count');
const noHScroll = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

async function emit(page: Page, state: Rec): Promise<void> {
  await page.waitForFunction(() => Boolean((window as any).__sse)); // el flujo real abre con el primer dato (hasta 15 s): no se espera su `open`
  await page.evaluate(
    (data) =>
      (window as any).__sse.dispatchEvent(new MessageEvent('recommend', { data: JSON.stringify(data) })),
    state,
  );
}

async function openMenuRecommend(page: Page, title: string): Promise<void> {
  await row(page, title).getByRole('button', { name: /^Más acciones de / }).click();
  await page.getByRole('menuitem', { name: 'Recomendar parecidas' }).click();
}

// -- Chips y alineación ---------------------------------------------------------------------

for (const width of [360, 420, 1440, 1920]) {
  test(`${width}px: chips de género sin romper filas ni crear scroll horizontal`, async ({ page, spy }) => {
    await page.setViewportSize({ width, height: width <= 600 ? 860 : 900 });
    await openLibrary(page, spy);
    const rows = page.locator('li.track');
    // Todas las filas miden lo mismo (con o sin géneros): nada de tercera línea.
    // (la primera fila no lleva borde superior: se compara la altura del contenido de la fila).
    const heights = await rows.evaluateAll((items) =>
      items.map((el) => Math.round(parseFloat(getComputedStyle(el).height) - parseFloat(getComputedStyle(el).borderTopWidth))),
    );
    expect(heights).toEqual(heights.map(() => heights[0]));
    // Sin género: nada ruidoso.
    await expect(row(page, 'Sin género alguno').locator('.genres')).toHaveCount(0);
    // Cada fila con géneros muestra uno o dos chips y «+N» con el resto.
    const maxShown = width <= 600 ? 1 : 2;
    const many = row(page, 'Cinco etiquetas');
    await expect(many.locator('.genres .genre-chip:not(.genre-more)')).toHaveCount(maxShown);
    await expect(many.locator('.genre-more')).toHaveText(`+${5 - maxShown}`);
    // Los chips caben dentro de la columna del nombre.
    const fits = await rows.evaluateAll((items) =>
      items.every((el) => {
        const info = el.querySelector('.track-info')!.getBoundingClientRect();
        return [...el.querySelectorAll('.genres')].every((g) => g.getBoundingClientRect().right <= info.right + 1);
      }),
    );
    expect(fits).toBe(true);
    expect(await noHScroll(page)).toBe(true);
    if (width === 1440 || width === 420) {
      await page.screenshot({ path: join(SHOTS, `biblioteca-${width}.png`) });
    }
  });
}

test('«+N» muestra los géneros restantes en un tooltip y con teclado', async ({ page, spy }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await openLibrary(page, spy);
  const more = row(page, 'Tres etiquetas').locator('.genre-more');
  await expect(more).toHaveAttribute('aria-label', 'Más géneros: Electrónica');
  // Con teclado: del título al «+N» (el tooltip sale con :focus-visible).
  await row(page, 'Tres etiquetas').locator('.thumb').focus();
  await page.keyboard.press('Tab');
  await page.keyboard.press('Tab');
  await expect(more).toBeFocused();
  await expect(page.getByRole('tooltip')).toHaveText('Electrónica');
});

// -- Filtro y selección --------------------------------------------------------------------

test('el filtro de género se combina con búsqueda y tipo, y la selección solo alcanza lo visible', async ({ page, spy }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await openLibrary(page, spy);
  const genre = page.getByLabel('Filtrar por género');
  await expect(genre.locator('option')).toHaveText([
    'Todos los géneros',
    'Electrónica (1)',
    'Funk (1)',
    'Indie rock (2)',
    'J-Pop (1)',
    'Pop (1)',
    'Rock (4)',
    'Soul (1)',
    'Un género con un nombre larguísimo de verdad (1)',
    'Sin género (1)',
  ]);

  await page.getByRole('checkbox', { name: /^Seleccionar todo$/ }).check();
  await expect(counts(page)).toHaveText('6 de 6 marcadas');

  // Al filtrar, lo que queda oculto deja de estar marcado (aunque se quite el filtro).
  await genre.selectOption('Rock');
  await expect(page.locator('li.track')).toHaveCount(4);
  await expect(counts(page)).toHaveText('4 de 4 marcadas');
  await expect(page.getByRole('checkbox', { name: 'Seleccionar lo filtrado' })).toBeChecked();
  await genre.selectOption('');
  await expect(page.locator('li.track')).toHaveCount(6);
  await expect(counts(page)).toHaveText('4 de 6 marcadas');
  // Con selección parcial, la casilla de la cabecera desmarca todo.
  await page.getByRole('checkbox', { name: 'Seleccionar todo' }).click();
  await genre.selectOption('Rock');
  await expect(counts(page)).toHaveText('0 de 4 marcadas');

  // Combina con el tipo (el servidor) y con la búsqueda.
  await page.getByLabel('Filtrar por tipo').selectOption('video');
  await expect(page.locator('li.track')).toHaveCount(1);
  await page.getByLabel('Filtrar por tipo').selectOption('all');
  await expect(page.locator('li.track')).toHaveCount(4);
  await page.getByLabel('Buscar en la biblioteca').fill('etiquetas');
  await expect(page.locator('li.track')).toHaveCount(3);
  await expect(counts(page)).toHaveText('0 de 3 marcadas');

  // «Seleccionar lo filtrado» y Exportar solo alcanzan esas 3.
  await page.getByRole('checkbox', { name: 'Seleccionar lo filtrado' }).check();
  await expect(counts(page)).toHaveText('3 de 3 marcadas');
  await page.getByRole('button', { name: 'Exportar 3 pistas' }).click();
  await expect.poll(() => spy.exports.length).toBe(1);
  expect(spy.exports[0].tracks.map((t: { track_id: string }) => t.track_id).sort()).toEqual(['t2', 't3', 't4']);
});

test('«Sin género» muestra solo las pistas sin géneros y vacío da un mensaje claro', async ({ page, spy }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await openLibrary(page, spy);
  await page.getByLabel('Filtrar por género').selectOption({ label: 'Sin género (1)' });
  await expect(page.locator('li.track')).toHaveCount(1);
  await expect(page.locator('li.track')).toContainText('Sin género alguno');
  await page.getByLabel('Buscar en la biblioteca').fill('zzz');
  await expect(page.getByRole('heading', { name: 'Sin resultados' })).toBeVisible();
  await expect(page.locator('li.track')).toHaveCount(0);
});

// -- Editor ---------------------------------------------------------------------------------

async function openEditor(page: Page, spy: Spy, source: MockTrack, onPatch?: (route: Route, body: any) => Promise<void> | void) {
  await mockTracks(page, spy);
  await page.route(`**/api/tracks/${source.id}`, async (route) => {
    if (route.request().method() === 'PATCH') {
      const body = route.request().postDataJSON();
      spy.patches.push(body);
      if (onPatch) {
        return onPatch(route, body);
      }
      return json(route, { ...source, vcodec: null, acodec: 'aac', source_url: null, has_user_cover: false, ...body });
    }
    return json(route, { ...source, vcodec: null, acodec: 'aac', source_url: null, has_user_cover: false });
  });
  await page.route(`**/api/tracks/${source.id}/peaks`, (route) => apiError(route, 409, 'conflict', 'sin onda'));
  await page.route(`**/api/tracks/${source.id}/media`, (route) => route.fulfill({ status: 404, body: '' }));
  await page.goto('/');
  await page.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name: 'Biblioteca' }).click();
  await page.getByRole('button', { name: `Editar ${source.title}` }).click();
  await expect(page.getByLabel('Géneros', { exact: true })).toBeVisible();
}

test('Editor: añadir y quitar géneros con teclado, límite de 5 y guardado a mano', async ({ page, spy }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const source = track('t2', 'Dos etiquetas', ['Rock', 'Indie rock']);
  await openEditor(page, spy, source, (route, body) =>
    json(route, {
      ...source,
      ...body,
      genres: body.genres,
      genre_source: 'user',
      vcodec: null,
      acodec: null,
      source_url: null,
      has_user_cover: false,
    }),
  );
  const field = page.getByLabel('Géneros', { exact: true });
  const list = page.getByRole('list', { name: 'Géneros de la pista' });
  await expect(page.locator('[data-genre-source="auto"]')).toContainText('Automáticos');
  await expect(list.getByRole('listitem')).toHaveText(['Rock ×', 'Indie rock ×']);

  await field.fill('Pop');
  await field.press('Enter'); // no envía el formulario de datos
  await field.fill('soul, funk');
  await field.press('Enter');
  await expect(list.getByRole('listitem')).toHaveText(['Rock ×', 'Indie rock ×', 'Pop ×', 'soul ×', 'funk ×']);
  expect(spy.patches).toEqual([]);

  // Sexto: error visible junto al campo y sin añadirlo.
  await field.fill('Jazz');
  await field.press('Enter');
  await expect(page.locator('[data-genre-error]')).toHaveText('Máximo 5 géneros: quita alguno para añadir otro.');
  await expect(list.getByRole('listitem')).toHaveCount(5);

  // Repetido (sin importar mayúsculas) se ignora; quitar con Retroceso y con el botón ×.
  await field.fill('');
  await field.press('Backspace');
  await expect(list.getByRole('listitem')).toHaveCount(4);
  await page.getByRole('button', { name: 'Quitar Rock' }).click();
  await expect(list.getByRole('listitem')).toHaveCount(3);
  await field.fill('INDIE ROCK');
  await field.press('Enter');
  await expect(list.getByRole('listitem')).toHaveCount(3);
  await expect(field).toBeFocused();

  await page.getByRole('button', { name: 'Guardar géneros' }).click();
  await expect.poll(() => spy.patches).toEqual([{ genres: ['Indie rock', 'Pop', 'soul'] }]);
  await expect(page.locator('[data-genre-source="user"]')).toContainText('Puestos a mano');
  await expect(page.getByRole('status').filter({ hasText: 'Géneros guardados.' })).toBeVisible();
  await page.screenshot({ path: join(SHOTS, 'editor-1440.png') });
});

test('Editor: «Volver a automático» envía genres null y los errores del servidor salen junto al campo', async ({ page, spy }) => {
  await page.setViewportSize({ width: 420, height: 860 });
  const source = track('t4', 'Cinco etiquetas puestas a mano', ['Rock', 'Pop'], { genre_source: 'user' });
  let fail = true;
  await openEditor(page, spy, source, (route, body) => {
    if (fail) {
      fail = false;
      return apiError(route, 422, 'invalid_request', 'Géneros no válidos.');
    }
    return json(route, { ...source, genres: ['Funk'], genre_source: 'auto', vcodec: null, acodec: null, source_url: null, has_user_cover: false });
  });
  await expect(page.locator('[data-genre-source="user"]')).toContainText('Puestos a mano');
  await page.getByRole('button', { name: 'Volver a automático' }).click();
  await expect(page.locator('[data-genre-error]')).toHaveText('Géneros no válidos.');
  await expect(page.getByLabel('Géneros', { exact: true })).toHaveAttribute('aria-invalid', 'true');
  await page.screenshot({ path: join(SHOTS, 'editor-420.png') });
  await page.getByRole('button', { name: 'Volver a automático' }).click();
  await expect.poll(() => spy.patches).toEqual([{ genres: null }, { genres: null }]);
  await expect(page.locator('[data-genre-source="auto"]')).toContainText('Automáticos');
  await expect(page.getByRole('button', { name: 'Volver a automático' })).toHaveCount(0);
  await expect(page.getByRole('list', { name: 'Géneros de la pista' }).getByRole('listitem')).toHaveText(['Funk ×']);
  expect(await noHScroll(page)).toBe(true);
});

// -- Rellenar géneros -------------------------------------------------------------------------

test('Rellenar géneros: con selección envía solo esos ids; sin selección, toda la biblioteca', async ({ page, spy }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await openLibrary(page, spy);
  await page.route('**/api/genres/fill', (route) => {
    const body = route.request().postDataJSON();
    spy.fills.push(body);
    return json(route, body.track_ids ? { total: 2, updated: 1, without_genre: 1 } : { total: 6, updated: 3, without_genre: 0 });
  });
  const open = page.locator('.sel-actions').getByRole('button', { name: 'Rellenar géneros' });
  const dialog = page.getByRole('dialog', { name: 'Rellenar géneros' });

  // Con selección.
  await page.getByRole('checkbox', { name: 'Seleccionar Sin género alguno' }).check();
  await page.getByRole('checkbox', { name: 'Seleccionar Una sola etiqueta' }).check();
  await open.click();
  await expect(dialog).toContainText('2 pistas marcadas');
  await expect(dialog).toContainText('sin internet');
  await expect(dialog).toContainText('a mano no se tocan');
  await dialog.getByRole('button', { name: 'Rellenar géneros' }).click();
  await expect(dialog.locator('[data-fill-result]')).toContainText('2 pistas revisadas: 1 cambió.');
  await expect(dialog.locator('[data-fill-result]')).toContainText('1 sigue sin género porque YouTube no lo indica.');
  expect(spy.fills).toEqual([{ track_ids: ['t0', 't1'], force: false }]);
  await dialog.getByRole('button', { name: 'Cerrar' }).click();

  // Sin selección y con «volver a calcular».
  await page.getByRole('checkbox', { name: 'Seleccionar todo' }).click();
  await open.click();
  await expect(dialog).toContainText('toda la biblioteca');
  await dialog.getByRole('checkbox').check();
  await page.screenshot({ path: join(SHOTS, 'rellenar-1440.png') });
  await dialog.getByRole('button', { name: 'Rellenar géneros' }).click();
  await expect(dialog.locator('[data-fill-result]')).toContainText('Todas las revisadas tienen género.');
  expect(spy.fills[1]).toEqual({ track_ids: null, force: true });
});

test('Rellenar géneros: el error del servidor se ve en el panel', async ({ page, spy }) => {
  await openLibrary(page, spy);
  await page.route('**/api/genres/fill', (route) => apiError(route, 404, 'not_found', 'La pista no existe.'));
  await page.locator('.sel-actions').getByRole('button', { name: 'Rellenar géneros' }).click();
  const dialog = page.getByRole('dialog', { name: 'Rellenar géneros' });
  await dialog.getByRole('button', { name: 'Rellenar géneros' }).click();
  await expect(dialog.getByRole('alert')).toHaveText('La pista no existe.');
});

// -- Recomendaciones ------------------------------------------------------------------------

async function mockRecs(
  page: Page,
  spy: Spy,
  start: (route: Route, body: any) => Promise<void> | void,
  get?: (route: Route) => Promise<void> | void,
) {
  await page.route(/\/api\/recommendations(\?.*)?$/, (route) => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON();
      spy.recPosts.push(body);
      return start(route, body);
    }
    return get ? get(route) : json(route, rec('idle', { operation_id: null, scope: null, id: null }));
  });
  await page.route('**/api/recommendations/cancel', (route) => {
    spy.recCancels += 1;
    return json(route, rec('cancelled', { done: 1 }), 202);
  });
}

test('Recomendar: aviso la primera vez, progreso por SSE, resultado y links seguros', async ({ page, spy }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await openLibrary(page, spy);
  await mockRecs(page, spy, (route) => json(route, rec('running'), 202));
  await openMenuRecommend(page, 'Una sola etiqueta');
  const dialog = page.getByRole('dialog', { name: 'Parecidas a «Una sola etiqueta»' });
  // El aviso no inicia la búsqueda por sí solo.
  await expect(dialog).toContainText('YouTube recibirá el id de las canciones base');
  expect(spy.recPosts).toEqual([]);
  await expect(dialog.getByRole('button', { name: /descarg|encola/i })).toHaveCount(0);
  await dialog.getByRole('button', { name: 'Entendido, buscar' }).click();
  await expect(dialog).toContainText('Leyendo el Mix de YouTube de 0 de 3 canciones base');
  expect(spy.recPosts).toEqual([{ scope: 'track', id: 't1', refresh: false }]);

  await emit(page, rec('running', { done: 2, progress: 2 / 3 }));
  await expect(dialog).toContainText('de 2 de 3 canciones base');
  await expect(dialog.getByRole('progressbar', { name: 'Progreso de la búsqueda' })).toHaveAttribute('aria-valuenow', '67');

  const items = [
    item(1),
    item(2, 'https://youtu.be/abcdefghi02'),
    item(3, 'javascript:alert(1)'),
    item(4, 'http://www.youtube.com/watch?v=abcdefghi04'),
    item(5, 'https://www.youtube.com.evil.example/watch?v=1'),
    item(6, 'https://evil.example/https://www.youtube.com/watch?v=1'),
    item(7, 'https://user:pw@www.youtube.com/watch?v=abcdefghi07'),
  ];
  items[0].title = '<img src=x onerror=alert(1)> Con HTML';
  await emit(page, rec('done', { done: 3, progress: 1, items }));
  const list = dialog.getByRole('list', { name: 'Canciones parecidas' });
  await expect(list.getByRole('listitem')).toHaveCount(7);
  await expect(dialog.locator('img')).toHaveCount(0); // los textos siempre son texto
  await expect(list.getByRole('listitem').first()).toContainText('<img src=x onerror=alert(1)> Con HTML');
  await expect(list.getByRole('listitem').first()).toContainText('Parecida a Una sola etiqueta · Artista de prueba');
  await expect(list.getByRole('listitem').first()).toContainText('3:01');
  const links = dialog.getByRole('link');
  await expect(links).toHaveCount(2);
  for (const index of [0, 1]) {
    await expect(links.nth(index)).toHaveAttribute('target', '_blank');
    await expect(links.nth(index)).toHaveAttribute('rel', 'noopener noreferrer');
  }
  await expect(links.nth(0)).toHaveAttribute('href', 'https://www.youtube.com/watch?v=abcdefghi01');
  await expect(links.nth(1)).toHaveAttribute('href', 'https://youtu.be/abcdefghi02');
  await expect(dialog.getByText('Sin link')).toHaveCount(5);
  await page.screenshot({ path: join(SHOTS, 'recomendaciones-1440.png') });

  // Cerrar no pierde el resultado: al volver no se pide otra búsqueda ni se repite el aviso.
  await dialog.getByRole('button', { name: 'Cerrar' }).click();
  await expect(dialog).toBeHidden();
  await openMenuRecommend(page, 'Una sola etiqueta');
  await expect(list.getByRole('listitem')).toHaveCount(7);
  expect(spy.recPosts).toHaveLength(1);

  // Actualizar usa refresh.
  await dialog.getByRole('button', { name: 'Actualizar' }).click();
  await expect.poll(() => spy.recPosts.at(-1)).toEqual({ scope: 'track', id: 't1', refresh: true });
});

test('Recomendar: móvil 420, cancelar, cancelado y vuelta a buscar', async ({ page, spy }) => {
  await page.setViewportSize({ width: 420, height: 860 });
  await page.addInitScript(() => localStorage.setItem('md-time.recomendar.aviso', '1'));
  await openLibrary(page, spy);
  await mockRecs(page, spy, (route) => json(route, rec('running'), 202));
  await openMenuRecommend(page, 'Una sola etiqueta');
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('Leyendo el Mix');
  await page.screenshot({ path: join(SHOTS, 'recomendaciones-420-progreso.png') });
  await dialog.getByRole('button', { name: 'Cancelar búsqueda' }).click();
  await expect(dialog).toContainText('Búsqueda cancelada');
  expect(spy.recCancels).toBe(1);
  await expect(dialog.getByRole('button', { name: 'Buscar de nuevo' })).toBeVisible();
  expect(await noHScroll(page)).toBe(true);
  await emit(page, rec('done', { done: 3, progress: 1, items: [item(1), item(2)] }));
  await expect(dialog.getByRole('listitem')).toHaveCount(2);
  expect(await noHScroll(page)).toBe(true);
  expect(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  await page.screenshot({ path: join(SHOTS, 'recomendaciones-420.png') });
});

test('Recomendar: respaldo con GET cuando no llega el SSE', async ({ page, spy }) => {
  await page.clock.install();
  await page.addInitScript(() => localStorage.setItem('md-time.recomendar.aviso', '1'));
  await openLibrary(page, spy);
  let polls = 0;
  await mockRecs(
    page,
    spy,
    (route) => json(route, rec('running'), 202),
    (route) => {
      polls += 1;
      expect(new URL(route.request().url()).search).toBe('?scope=track&id=t1');
      return json(route, rec('done', { done: 3, progress: 1, items: [item(1)] }));
    },
  );
  await openMenuRecommend(page, 'Una sola etiqueta');
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('Leyendo el Mix');
  await page.clock.runFor(3100);
  await expect(dialog.getByRole('listitem')).toHaveCount(1);
  expect(polls).toBeGreaterThan(0);
});

for (const [name, setup, expected] of [
  ['vacío', (route: Route) => json(route, rec('done', { done: 3, progress: 1, message: 'YouTube no devolvió música parecida que no tengas ya.' })), 'Sin recomendaciones nuevas'],
  ['error', (route: Route) => json(route, rec('failed', { message: 'No se pudo leer el Mix de YouTube: fallo' })), 'No se pudo buscar'],
  ['pide sesión', (route: Route) => json(route, rec('limited', { message: 'YouTube pide iniciar sesión.', items: [item(1)] })), 'YouTube pide iniciar sesión'],
  ['limitado', (route: Route) => json(route, rec('limited', { message: 'Demasiadas lecturas.', items: [item(1)] })), 'YouTube limitó las lecturas'],
  ['sin semillas', (route: Route) => apiError(route, 422, 'no_seeds', 'Esta pista no viene de YouTube.'), 'No hay de dónde partir'],
  ['error del servidor', (route: Route) => apiError(route, 404, 'not_found', 'La pista no existe.'), 'La pista no existe.'],
] as const) {
  test(`Recomendar: estado «${name}»`, async ({ page, spy }) => {
    await page.setViewportSize({ width: 420, height: 860 });
    await page.addInitScript(() => localStorage.setItem('md-time.recomendar.aviso', '1'));
    await openLibrary(page, spy);
    await mockRecs(page, spy, (route) => setup(route));
    await openMenuRecommend(page, 'Una sola etiqueta');
    await expect(page.getByRole('dialog')).toContainText(expected);
    expect(await noHScroll(page)).toBe(true);
    if (name === 'pide sesión') {
      await page.screenshot({ path: join(SHOTS, 'recomendaciones-420-sesion.png') });
    }
  });
}

test('Recomendar: sin conexión permite reintentar', async ({ page, spy }) => {
  await page.addInitScript(() => localStorage.setItem('md-time.recomendar.aviso', '1'));
  await openLibrary(page, spy);
  let fail = true;
  await mockRecs(page, spy, (route) => {
    if (fail) {
      fail = false;
      return route.abort('connectionrefused');
    }
    return json(route, rec('done', { done: 3, progress: 1, items: [item(1)] }));
  });
  await openMenuRecommend(page, 'Una sola etiqueta');
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('Sin conexión con el servidor');
  await dialog.getByRole('button', { name: 'Reintentar' }).click();
  await expect(dialog.getByRole('listitem')).toHaveCount(1);
});

test('Recomendar: otra tanda en curso se ofrece ver o cancelar', async ({ page, spy }) => {
  await page.addInitScript(() => localStorage.setItem('md-time.recomendar.aviso', '1'));
  await openLibrary(page, spy);
  let busy = true;
  await mockRecs(
    page,
    spy,
    (route) =>
      busy ? apiError(route, 409, 'conflict', 'Ya hay una búsqueda de música parecida en marcha.') : json(route, rec('running'), 202),
    (route) => json(route, busy ? rec('running', { scope: 'library', id: null, done: 4, total: 20 }) : rec('idle')),
  );
  await openMenuRecommend(page, 'Una sola etiqueta');
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('Ya hay otra búsqueda en marcha');
  await expect(dialog).toContainText('toda la biblioteca (4 de 20 leídas)');

  // Verla: el panel pasa a esa tanda.
  await dialog.getByRole('button', { name: 'Ver la que está en curso' }).click();
  await expect(dialog).toContainText('Leyendo el Mix de YouTube de 4 de 20');
  await emit(page, rec('done', { scope: 'library', id: null, done: 20, total: 20, progress: 1, items: [item(1)] }));
  await expect(dialog.getByRole('listitem')).toHaveCount(1);
  await dialog.getByRole('button', { name: 'Cerrar' }).click();

  // Cancelarla y buscar la nueva.
  busy = true;
  await openMenuRecommend(page, 'Dos etiquetas');
  await expect(dialog).toContainText('Ya hay otra búsqueda en marcha');
  busy = false;
  await dialog.getByRole('button', { name: 'Cancelarla y buscar esta' }).click();
  await expect.poll(() => spy.recCancels).toBe(1);
  await expect(dialog).toContainText('Leyendo el Mix de YouTube');
  expect(spy.recPosts.at(-1)).toEqual({ scope: 'track', id: 't2', refresh: false });
});

test('Recomendar: toda la biblioteca y desde una descarga terminada de la Cola', async ({ page, spy }) => {
  await page.addInitScript(() => localStorage.setItem('md-time.recomendar.aviso', '1'));
  await page.route('**/api/jobs?*', (route) =>
    json(route, [
      { id: 'job-ok', type: 'download', status: 'done', created_at: '2026-12-12T10:00:00Z', finished_at: '2026-12-12T10:01:00Z', total: 2, done: 2, failed: 0, retries: [] },
      { id: 'job-fail', type: 'download', status: 'failed', created_at: '2026-12-11T10:00:00Z', finished_at: '2026-12-11T10:01:00Z', total: 1, done: 0, failed: 1, retries: [] },
      { id: 'job-exp', type: 'export', status: 'done', created_at: '2026-12-10T10:00:00Z', finished_at: '2026-12-10T10:01:00Z', total: 1, done: 1, failed: 0, retries: [] },
    ]),
  );
  await openLibrary(page, spy);
  await mockRecs(page, spy, (route, body) =>
    json(route, rec('running', { scope: body.scope, id: body.id }), 202),
  );
  await page.locator('.sel-actions').getByRole('button', { name: 'Parecidas a mi biblioteca' }).click();
  const dialog = page.getByRole('dialog', { name: 'Parecidas a toda la biblioteca' });
  await expect(dialog).toContainText('Leyendo el Mix');
  expect(spy.recPosts.at(-1)).toEqual({ scope: 'library', id: null, refresh: false });
  await dialog.getByRole('button', { name: 'Cerrar' }).click();

  // La barra de selección cabe sin scroll horizontal y sin texto cortado en móvil y escritorio.
  for (const width of [360, 420, 1440]) {
    await page.setViewportSize({ width, height: 800 });
    const fit = await page.locator('.sel-actions').evaluate((bar) => ({
      overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      clipped: [...bar.querySelectorAll('button')].filter((b) => b.scrollWidth > b.clientWidth + 1).length,
    }));
    expect(fit, `barra de selección a ${width} px`).toEqual({ overflowX: 0, clipped: 0 });
  }
  await page.setViewportSize({ width: 1440, height: 900 });

  await page.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name: 'Cola' }).click();
  await page.getByRole('button', { name: /^12 dic 2026/ }).click();
  await page.getByRole('button', { name: /^11 dic 2026/ }).click();
  await page.getByRole('button', { name: /^10 dic 2026/ }).click();
  // Solo la descarga que terminó con algo listo ofrece recomendar (no la fallida ni la exportación).
  await expect(page.getByRole('button', { name: 'Recomendar parecidas' })).toHaveCount(1);
  await page.getByRole('button', { name: 'Recomendar parecidas' }).click();
  await expect(page.getByRole('dialog', { name: /^Parecidas a la descarga del / })).toContainText('Leyendo el Mix');
  expect(spy.recPosts.at(-1)).toEqual({ scope: 'job', id: 'job-ok', refresh: false });
});

test('teclado y foco: el menú abre el panel, el foco queda dentro y Escape lo cierra', async ({ page, spy }) => {
  await page.addInitScript(() => localStorage.setItem('md-time.recomendar.aviso', '1'));
  await openLibrary(page, spy);
  await mockRecs(page, spy, (route) => json(route, rec('done', { done: 3, progress: 1, items: [item(1)] })));
  const trigger = row(page, 'Una sola etiqueta').getByRole('button', { name: /^Más acciones de / });
  await trigger.focus();
  await page.keyboard.press('Enter');
  await page.getByRole('menuitem', { name: 'Recomendar parecidas' }).focus();
  await page.keyboard.press('Enter');
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('listitem')).toHaveCount(1);
  expect(await dialog.evaluate((el) => el.contains(document.activeElement))).toBe(true);
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
});

// -- Detalles y rendimiento ---------------------------------------------------------------------

test('la consola en reposo separa «descargar» de «Sin descargas»', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  const line = page.locator('.rest-line');
  expect(await line.evaluate((el) => (el as HTMLElement).innerText)).toContain('descargar · Sin descargas en curso.');
});

test('500 pistas con géneros: la lista y el filtro siguen fluidos', async ({ page, spy }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const names = ['Rock', 'Pop', 'Indie rock', 'Jazz', 'Funk', 'Soul', 'Electrónica', 'Folk'];
  const many = Array.from({ length: 500 }, (_, index) =>
    track(`m${index}`, `Pista ${index}`, index % 7 === 0 ? [] : [names[index % 8], names[(index + 3) % 8]]),
  );
  await openLibrary(page, spy, many);
  const filterMs = await page.evaluate(async () => {
    const select = document.querySelector<HTMLSelectElement>('#library-genre')!;
    const start = performance.now();
    select.value = 'Rock';
    select.dispatchEvent(new Event('change', { bubbles: true }));
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    return performance.now() - start;
  });
  expect(filterMs).toBeLessThan(1500);
  const expected = many.filter((t) => t.genres.includes('Rock')).length;
  await expect(page.locator('li.track')).toHaveCount(expected);
  await page.getByRole('checkbox', { name: 'Seleccionar lo filtrado' }).check();
  await expect(counts(page)).toHaveText(`${expected} de ${expected} marcadas`);
  expect(await noHScroll(page)).toBe(true);
});
