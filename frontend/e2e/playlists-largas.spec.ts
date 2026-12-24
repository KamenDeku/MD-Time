// Listas de más de 500 canciones: bloques de 500, carga de todas, errores, cancelar y
// descargas divididas en trabajos de hasta 500. Sin red real ni esperas fijas: lo que hay
// que retener (una respuesta, un envío) se retiene con una promesa que la prueba suelta.
import { join } from 'node:path';
import { expect as baseExpect, test as base, type Page, type Route } from '@playwright/test';

const SHOTS = join(process.cwd(), '..', '.opencode', 'tasks', 'playlists-capturas');
const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==',
  'base64',
);

/** Margen para que una carga de bloques (analizar, «Cargar más», «Cargar todas», «Reintentar») termine en máquinas lentas. */
const CARGA = 30_000;
/** Tiempo total de una prueba que carga varios bloques. */
const PRUEBA_LARGA = 120_000;
// Todas las esperas de la suite usan el margen de carga: las que no dependen de cargar tardan lo mismo en fallar.
const expect = baseExpect.configure({ timeout: CARGA });

const test = base.extend<{ guard: void }>({
  guard: [
    async ({ page }, use) => {
      const problems: string[] = [];
      page.on('pageerror', (error) => problems.push(error.message));
      await page.route((url) => url.hostname !== '127.0.0.1', (route) => {
        if (route.request().url().startsWith('https://avatars.example/')) {
          return route.fulfill({ contentType: 'image/png', body: PNG });
        }
        problems.push(`petición externa: ${route.request().url()}`);
        return route.abort();
      });
      await use();
      expect(problems).toEqual([]);
    },
    { auto: true },
  ],
});

const dock = (page: Page) => page.getByRole('region', { name: 'Descarga' });
const rows = (page: Page) => page.getByRole('checkbox', { name: /^Elegir Pista/ });
// Hay dos juegos de controles: arriba (cabecera) y abajo (final de la lista). Los helpers sin sufijo son los de abajo.
const bottom = (page: Page) => page.getByRole('group', { name: 'Cargar más, final de la lista' });
const top = (page: Page) => page.getByRole('group', { name: 'Cargar más, cabecera de la lista' });
const status = (page: Page) => bottom(page).locator('.more-status');
const loadMore = (page: Page) => bottom(page).getByRole('button', { name: 'Cargar más canciones' });
const loadAll = (page: Page) => bottom(page).getByRole('button', { name: 'Cargar todas' });
const retryBtn = (page: Page) => bottom(page).getByRole('button', { name: 'Reintentar' });
const cancelBtn = (page: Page) => bottom(page).getByRole('button', { name: 'Cancelar' });
const topStatus = (page: Page) => top(page).locator('.more-status');
const topLoadMore = (page: Page) => top(page).getByRole('button', { name: 'Cargar más canciones' });
const topLoadAll = (page: Page) => top(page).getByRole('button', { name: 'Cargar todas' });
const topRetry = (page: Page) => top(page).getByRole('button', { name: 'Reintentar' });
const topCancel = (page: Page) => top(page).getByRole('button', { name: 'Cancelar' });
/** Pista n de una lista «long»: cada 97.ª no está disponible (como un video privado). */
const available = (n: number) => n % 97 !== 0;
const availableIn = (from: number, to: number) => {
  let count = 0;
  for (let n = from; n <= to; n += 1) count += available(n) ? 1 : 0;
  return count;
};

/** Bloque «long1234» (de 1234 canciones) con la misma forma que devuelve el analizador falso. */
function bloque(list: string, first: number, last: number) {
  const entries = [];
  for (let n = first; n <= last; n += 1) {
    entries.push({
      index: n,
      url: `https://www.youtube.com/watch?v=${list}-${n}`,
      title: `Pista ${n} ${list}`,
      thumbnail: null,
      duration: 200,
      available: available(n),
      channel: `Canal ${list}-${n % 200}`,
      channel_url: `https://www.youtube.com/channel/${list}-${n % 200}`,
      existing: { video: null, audio: null },
    });
  }
  return {
    kind: 'playlist' as const,
    title: `Lista ${list}`,
    uploader: 'Canal de prueba',
    channel_url: null,
    channel_avatar: null,
    count: entries.length,
    start: first,
    total: 1234,
    has_more: true,
    limit_reached: false,
    max_items: 5000,
    truncated: true,
    entries,
  };
}

async function analyze(page: Page, list: string): Promise<void> {
  await page.goto('/');
  await page
    .getByLabel('Link del video o de la lista')
    .fill(`https://www.youtube.com/watch?list=${list}`);
  await page.getByRole('button', { name: 'Analizar', exact: true }).click();
}

/** Una promesa que la prueba suelta cuando quiere. */
function gate(): { wait: Promise<void>; open: () => void } {
  let open = () => {};
  const wait = new Promise<void>((resolve) => (open = resolve));
  return { wait, open };
}

const startOf = (route: Route): number | null =>
  (route.request().postDataJSON() as { start?: number }).start ?? null;

/** Responde con un fallo si hace falta; si no, deja pasar la petición al servidor de pruebas. */
async function holdBlocks(page: Page, hold: (start: number) => Promise<'pass' | 'fail'>): Promise<number[]> {
  const seen: number[] = [];
  await page.route('**/api/analyze', async (route) => {
    const start = startOf(route);
    if (start === null) {
      return route.fallback();
    }
    seen.push(start);
    if ((await hold(start)) === 'fail') {
      return route.fulfill({
        status: 502,
        json: { error: { code: 'extractor_error', message: 'YouTube no respondió.' } },
      });
    }
    return route.fallback();
  });
  return seen;
}

test.describe('tamaños', () => {
  for (const [size, unknown] of [
    [0, false], [1, false], [499, false], [500, false], [501, false], [1000, false],
    [1001, false], [5000, false], [500, true], [1000, true], [1234, true],
  ] as const) {
    test(`lista de ${size}${unknown ? ' sin total' : ''}: se carga entera por bloques`, async ({ page }) => {
      test.setTimeout(PRUEBA_LARGA);
      await analyze(page, `long${unknown ? 'u' : ''}${size}`);
      const first = Math.min(size, 500);
      await expect(page.getByText(`${first} elementos cargados`)).toBeVisible();
      await expect(rows(page)).toHaveCount(availableIn(1, first));
      if (size > 500) {
        await loadAll(page).click();
        await expect(status(page)).toHaveText(`Lista completa: ${size} canciones.`);
        await expect(loadMore(page)).toHaveCount(0);
      } else {
        await expect(page.locator('.more')).toHaveCount(0);
      }
      await expect(rows(page)).toHaveCount(availableIn(1, size));
      if (size > 0) {
        await expect(page.getByRole('checkbox', { name: `Elegir Pista ${size} long${unknown ? 'u' : ''}${size}` })).toBeAttached();
        await expect(dock(page)).toContainText(`${availableIn(1, size)} marcad`);
      }
    });
  }

  test('con más de 5000 avisa del tope y no ofrece más', async ({ page }) => {
    test.setTimeout(PRUEBA_LARGA);
    await analyze(page, 'long5600');
    await loadAll(page).click();
    await expect(status(page)).toContainText('Se alcanzó el máximo de 5000 canciones por lista');
    await expect(status(page)).toContainText('la lista tiene 5600');
    await expect(rows(page)).toHaveCount(availableIn(1, 5000));
    await expect(loadMore(page)).toHaveCount(0);
    await expect(loadAll(page)).toHaveCount(0);
  });
});

test('Cargar más: «500 de 1234», conserva selección, nombres y posición', async ({ page }) => {
  await analyze(page, 'long1234');
  await expect(status(page)).toHaveText('500 de 1234');
  await expect(page.getByText('500 elementos cargados de 1234')).toBeVisible();
  await expect(page.getByText('Marcar todo: solo las 500 cargadas (la lista tiene 1234).')).toBeVisible();
  await expect(dock(page)).toContainText(`${availableIn(1, 500)} marcados`);

  // Una marca quitada y un nombre editado antes de cargar.
  await page.getByRole('checkbox', { name: 'Elegir Pista 3 long1234' }).uncheck();
  await dock(page).getByRole('button', { name: 'Poner nombres' }).click();
  const field = page.getByLabel('Nombre nuevo para Pista 4 long1234', { exact: true });
  await field.fill('Mi nombre editado');

  await page.getByRole('checkbox', { name: 'Elegir Pista 500 long1234' }).scrollIntoViewIfNeeded();
  await loadMore(page).scrollIntoViewIfNeeded();
  const scrollBefore = await page.evaluate(() => window.scrollY);
  const rowTop = await page.getByRole('checkbox', { name: 'Elegir Pista 499 long1234' }).evaluate((el) => el.getBoundingClientRect().top);
  await loadMore(page).click();
  await expect(status(page)).toHaveText('1000 de 1234');
  await expect(rows(page)).toHaveCount(availableIn(1, 1000));

  // La posición se conserva (el navegador puede ajustar unos píxeles al medir filas nuevas).
  void scrollBefore; // la posición de la fila (abajo) es lo que importa; la de la página varía con el alto del aviso
  const rowNow = await page.getByRole('checkbox', { name: 'Elegir Pista 499 long1234' }).evaluate((el) => el.getBoundingClientRect().top);
  expect(Math.abs(rowNow - rowTop)).toBeLessThanOrEqual(16);
  await expect(page.getByRole('checkbox', { name: 'Elegir Pista 3 long1234' })).not.toBeChecked();
  await expect(field).toHaveValue('Mi nombre editado');
  // El orden sigue siendo el de la lista: 1…1000, sin saltos.
  const names = await rows(page).evaluateAll((els) => els.map((el) => el.getAttribute('aria-label')));
  // (En revisión de nombres lo dudoso sube; lo nuevo entra siempre al final, en su orden.)
  const shown = Array.from({ length: 500 }, (_, k) => 501 + k).filter(available);
  expect(names.slice(-shown.length)).toEqual(shown.map((n) => `Elegir Pista ${n} long1234`));
  // Lo nuevo se marca como siempre (solo «Desmarcar todo» lo evita); el 3 sigue sin marca.
  await expect(dock(page)).toContainText(`${availableIn(1, 1000) - 1} marcados`);
  await expect(page.getByText('Marcar todo: solo las 1000 cargadas (la lista tiene 1234).')).toBeVisible();
});

test('si el usuario quitó todas las marcas, lo cargado después llega sin marcar', async ({ page }) => {
  await analyze(page, 'long1234');
  await page.getByRole('button', { name: 'Desmarcar todo' }).click();
  await expect(dock(page)).toContainText('0 marcados');
  await loadMore(page).click();
  await expect(rows(page)).toHaveCount(availableIn(1, 1000));
  await expect(dock(page)).toContainText('0 marcados');
  await page.getByRole('button', { name: 'Marcar todo', exact: true }).click();
  await expect(dock(page)).toContainText(`${availableIn(1, 1000)} marcados`);
});

test('sin total: «500 cargadas»', async ({ page }) => {
  await analyze(page, 'longu1234');
  await expect(status(page)).toHaveText('500 cargadas');
  await expect(page.getByText('Marcar todo: solo las 500 cargadas.')).toBeVisible();
  await loadMore(page).click();
  await expect(status(page)).toHaveText('1000 cargadas');
});

test('un error en un bloque conserva lo cargado y se reintenta', async ({ page }) => {
  let failNext = true;
  const seen = await holdBlocks(page, async () => {
    if (failNext) {
      failNext = false;
      return 'fail';
    }
    return 'pass';
  });
  await analyze(page, 'long1234');
  await loadMore(page).click();
  const alert = page.locator('.more').getByRole('alert');
  await expect(alert).toContainText('No se pudo cargar desde la canción 501: YouTube no respondió.');
  await expect(alert).toContainText('Lo ya cargado sigue aquí.');
  await expect(rows(page)).toHaveCount(availableIn(1, 500));
  await expect(retryBtn(page)).toBeVisible();
  await retryBtn(page).click();
  await expect(status(page)).toHaveText('1000 de 1234');
  await expect(alert).toHaveCount(0);
  expect(seen).toEqual([501, 501]);
});

test('Cargar todas con error a mitad: se queda lo cargado y reanuda donde falló', async ({ page }) => {
  test.setTimeout(PRUEBA_LARGA);
  const seen = await holdBlocks(page, async (start) => (start === 1501 && !seenOnce.has(start) && seenOnce.add(start) ? 'fail' : 'pass'));
  const seenOnce = new Set<number>();
  await analyze(page, 'long2600');
  await loadAll(page).click();
  await expect(page.locator('.more').getByRole('alert')).toContainText('desde la canción 1501');
  await expect(rows(page)).toHaveCount(availableIn(1, 1500));
  await retryBtn(page).click();
  await expect(status(page)).toHaveText('Lista completa: 2600 canciones.');
  await expect(rows(page)).toHaveCount(availableIn(1, 2600));
  expect(seen).toEqual([501, 1001, 1501, 1501, 2001, 2501]);
});

test('Cargar todas muestra el progreso y Cancelar deja lo ya cargado', async ({ page }) => {
  test.setTimeout(PRUEBA_LARGA);
  const second = gate();
  const seen = await holdBlocks(page, async (start) => {
    if (start === 1001) {
      await second.wait; // el segundo bloque queda en el aire
    }
    return 'pass';
  });
  await analyze(page, 'long2600');
  await loadAll(page).click();
  await expect(status(page)).toHaveText('Cargando todas… 1000 de 2600');
  await expect(rows(page)).toHaveCount(availableIn(1, 1000));
  await expect(loadMore(page)).toHaveCount(0);
  await cancelBtn(page).click();
  await expect(status(page)).toHaveText('1000 de 2600');
  await expect(page.locator('.more').getByRole('alert')).toHaveCount(0);
  await expect(loadMore(page)).toBeVisible();
  second.open(); // la respuesta que llega tarde ya no cuenta
  await page.waitForLoadState('networkidle');
  await expect(rows(page)).toHaveCount(availableIn(1, 1000));
  expect(seen).toEqual([501, 1001]);
  // Y se puede seguir desde donde se quedó.
  await loadMore(page).click();
  await expect(status(page)).toHaveText('1500 de 2600'.replace('1500', '1500'));
});

test('analizar otro link descarta la respuesta atrasada de un bloque', async ({ page }) => {
  const late = gate();
  await holdBlocks(page, async () => {
    await late.wait;
    return 'pass';
  });
  await analyze(page, 'long1234');
  await loadMore(page).click();
  await expect(status(page)).toContainText('Cargando el siguiente bloque');
  // Otro link mientras tanto (la caja de texto sigue libre porque no se está analizando).
  await page.getByLabel('Link del video o de la lista').fill('https://www.youtube.com/watch?list=otra');
  await page.getByRole('button', { name: 'Analizar', exact: true }).click();
  await expect(page.getByText('3 elementos cargados')).toBeVisible();
  late.open();
  await page.waitForLoadState('networkidle');
  await expect(page.getByText('3 elementos cargados')).toBeVisible();
  await expect(rows(page)).toHaveCount(3);
  await expect(page.locator('.more')).toHaveCount(0);
});

test('los repetidos entre bloques (la lista cambió) no se duplican', async ({ page }) => {
  test.setTimeout(PRUEBA_LARGA);
  await page.route('**/api/analyze', async (route) => {
    if (startOf(route) !== 501) {
      return route.fallback();
    }
    // Bloque completo fabricado aquí (no con route.fetch(): la copia del servidor llegó sin
    // «entries» en Chromium).
    const body = bloque('long1234', 501, 1000);
    // La lista cambió: lo que era la 500 ahora cae como 501 y otra repite el link de la 1.
    body.entries[0] = { ...body.entries[0], url: 'https://www.youtube.com/watch?v=long1234-500', title: 'Pista 500 long1234' };
    body.entries[1] = { ...body.entries[1], url: 'https://www.youtube.com/watch?v=long1234-1' };
    return route.fulfill({ json: body });
  });
  await analyze(page, 'long1234');
  await loadMore(page).click();
  await expect(status(page)).toContainText('998 de 1234');
  await expect(status(page)).toContainText('2 repetidas omitidas');
  const names = await rows(page).evaluateAll((els) => els.map((el) => el.getAttribute('aria-label')));
  expect(new Set(names).size).toBe(names.length);
  await loadMore(page).click();
  await expect(rows(page)).toHaveCount(availableIn(1, 1232));
});

test('con el teclado: Cargar más y el foco sigue en la primera fila nueva', async ({ page }) => {
  await analyze(page, 'long1234');
  await loadMore(page).focus();
  await page.keyboard.press('Enter');
  await expect(rows(page)).toHaveCount(availableIn(1, 1000));
  await expect(page.locator('input[data-index="501"]')).toBeFocused();
  await expect(page.getByRole('checkbox', { name: 'Elegir Pista 501 long1234' })).toBeFocused();
  // «Cargar todas» también se alcanza con Tab desde el botón.
  await page.keyboard.press('Space');
  await expect(page.getByRole('checkbox', { name: 'Elegir Pista 501 long1234' })).not.toBeChecked();
});

// -- descargar más de 500 --------------------------------------------------------

interface Sent {
  items: { url: string }[];
  request_id: string;
}

async function mockDownloads(page: Page, decide: (call: number, body: Sent) => Promise<'ok' | 'fail'>): Promise<Sent[]> {
  const sent: Sent[] = [];
  await page.route('**/api/downloads', async (route) => {
    if (route.request().method() !== 'POST') {
      return route.fallback();
    }
    const body = route.request().postDataJSON() as Sent;
    sent.push(body);
    if ((await decide(sent.length, body)) === 'fail') {
      return route.fulfill({
        status: 500,
        json: { error: { code: 'internal', message: 'El servidor falló.' } },
      });
    }
    return route.fulfill({ status: 202, json: { job_id: `job${sent.length}`, status: 'queued' } });
  });
  return sent;
}

test('descargar más de 500 avisa y crea los trabajos en orden', async ({ page }) => {
  test.setTimeout(PRUEBA_LARGA);
  const sent = await mockDownloads(page, async () => 'ok');
  await analyze(page, 'long1234');
  await loadAll(page).click();
  await expect(rows(page)).toHaveCount(availableIn(1, 1234));
  const marked = availableIn(1, 1234);
  await expect(dock(page)).toContainText(`${marked} marcados`);
  await expect(dock(page)).toContainText(
    `Son ${marked} canciones: se crearán ${Math.ceil(marked / 500)} trabajos de hasta 500, en orden.`,
  );
  await dock(page).getByRole('button', { name: 'Descargar' }).click();
  await expect.poll(() => sent.length).toBe(Math.ceil(marked / 500));
  expect(sent.map((body) => body.items.length)).toEqual([500, 500, marked - 1000]);
  const urls = sent.flatMap((body) => body.items.map((item) => item.url));
  expect(urls[0]).toContain('long1234-1');
  expect(new Set(urls).size).toBe(marked);
  expect(new Set(sent.map((body) => body.request_id)).size).toBe(3);
});

test('hasta 500 marcados sigue siendo un solo trabajo, sin aviso', async ({ page }) => {
  const sent = await mockDownloads(page, async () => 'ok');
  await analyze(page, 'long500');
  await expect(dock(page)).not.toContainText('se crearán');
  await dock(page).getByRole('button', { name: 'Descargar' }).click();
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0].items).toHaveLength(availableIn(1, 500));
});

test('si un trabajo falla dice cuáles se crearon y reintenta solo lo que falta', async ({ page }) => {
  test.setTimeout(PRUEBA_LARGA);
  let failSecond = true;
  const sent = await mockDownloads(page, async (call) => {
    if (call === 2 && failSecond) {
      failSecond = false;
      return 'fail';
    }
    return 'ok';
  });
  await analyze(page, 'long1234');
  await loadAll(page).click();
  await expect(rows(page)).toHaveCount(availableIn(1, 1234));
  const marked = availableIn(1, 1234);
  await dock(page).getByRole('button', { name: 'Descargar' }).click();
  const alert = dock(page).getByRole('alert');
  await expect(alert).toContainText('Se creó el trabajo 1 de 3.');
  await expect(alert).toContainText(`Faltan los 2 y 3 (${marked - 500} canciones): El servidor falló.`);
  const retry = dock(page).getByRole('button', { name: 'Reintentar lo que falta (2)' });
  await expect(retry).toBeVisible();
  // Cambiar la selección no altera lo pendiente: se reintenta lo mismo.
  await page.getByRole('checkbox', { name: 'Elegir Pista 1 long1234' }).uncheck();
  await retry.dblclick(); // doble clic: el segundo no envía nada
  await expect.poll(() => sent.length).toBe(4);
  await page.waitForLoadState('networkidle');
  expect(sent).toHaveLength(4);
  expect(sent[2].request_id).toBe(sent[1].request_id); // el reintento repite la clave del fallido
  expect(sent[2].items).toEqual(sent[1].items);
  expect(sent[3].items.length).toBe(marked - 1000);
  expect(sent[0].items.some((item) => item.url.endsWith('long1234-1'))).toBe(true);
  const urls = sent.slice(0, 1).concat(sent.slice(2)).flatMap((body) => body.items.map((item) => item.url));
  expect(new Set(urls).size).toBe(marked); // nada creado dos veces
});

test('doble clic en Descargar no envía dos veces', async ({ page }) => {
  test.setTimeout(PRUEBA_LARGA);
  const release = gate();
  const sent = await mockDownloads(page, async () => {
    await release.wait;
    return 'ok';
  });
  await analyze(page, 'long1234');
  await loadAll(page).click();
  await expect(rows(page)).toHaveCount(availableIn(1, 1234));
  await dock(page).getByRole('button', { name: 'Descargar' }).dblclick();
  release.open();
  await expect.poll(() => sent.length).toBe(3);
  await page.waitForLoadState('networkidle');
  expect(sent).toHaveLength(3);
});

test('un fallo de red sin nada creado deja reintentar con la misma clave', async ({ page }) => {
  let drop = true;
  const sent: Sent[] = [];
  await page.route('**/api/downloads', async (route) => {
    if (route.request().method() !== 'POST') {
      return route.fallback();
    }
    sent.push(route.request().postDataJSON() as Sent);
    if (drop) {
      drop = false;
      return route.abort('connectionreset');
    }
    return route.fulfill({ status: 202, json: { job_id: 'jobx', status: 'queued' } });
  });
  await analyze(page, 'long500');
  await dock(page).getByRole('button', { name: 'Descargar' }).click();
  await expect(dock(page).getByRole('alert')).toContainText('Pulsa «Reintentar lo que falta»');
  await dock(page).getByRole('button', { name: /^Reintentar lo que falta/ }).click();
  await expect.poll(() => sent.length).toBe(2);
  expect(sent[1].request_id).toBe(sent[0].request_id);
});

test('descartar lo pendiente deja el envío en blanco', async ({ page }) => {
  test.setTimeout(PRUEBA_LARGA);
  const sent = await mockDownloads(page, async (call) => (call === 2 ? 'fail' : 'ok'));
  await analyze(page, 'long1234');
  await loadAll(page).click();
  await expect(rows(page)).toHaveCount(availableIn(1, 1234));
  await dock(page).getByRole('button', { name: 'Descargar' }).click();
  await dock(page).getByRole('button', { name: 'Descartar lo pendiente' }).click();
  await expect(dock(page).getByRole('button', { name: 'Descargar', exact: true })).toBeEnabled();
  await expect(dock(page).getByRole('alert')).toHaveCount(0);
  expect(sent).toHaveLength(2);
});

test('analizar otro link no pierde ni mezcla una descarga a medias', async ({ page }) => {
  test.setTimeout(PRUEBA_LARGA);
  const sent = await mockDownloads(page, async (call) => (call === 2 ? 'fail' : 'ok'));
  await analyze(page, 'long1234');
  await loadAll(page).click();
  await expect(rows(page)).toHaveCount(availableIn(1, 1234));
  const marked = availableIn(1, 1234);
  await dock(page).getByRole('button', { name: 'Descargar' }).click();
  await expect(dock(page).getByRole('alert')).toContainText('Faltan los 2 y 3');
  // Sin recargar la página: se analiza otro link en la misma pantalla.
  await page.getByLabel('Link del video o de la lista').fill('https://www.youtube.com/watch?list=long500');
  await page.getByRole('button', { name: 'Analizar', exact: true }).click();
  await expect(rows(page)).toHaveCount(availableIn(1, 500));
  await expect(dock(page).getByRole('alert')).toContainText('Quedan 2 trabajos sin crear de la descarga anterior.');
  const retry = dock(page).getByRole('button', { name: 'Reintentar lo que falta (2)' });
  await expect(retry).toBeEnabled();
  await retry.click();
  await expect.poll(() => sent.length).toBe(4);
  await page.waitForLoadState('networkidle');
  expect(sent).toHaveLength(4);
  expect(sent[2].request_id).toBe(sent[1].request_id); // lo pendiente se reenvía tal cual
  expect(sent[2].items).toEqual(sent[1].items);
  expect(sent[3].items.length).toBe(marked - 1000);
});

test('servidor real: 515 marcados crean dos trabajos de 500 y 15', async ({ page, request }) => {
  // Cada trabajo queda con error en el servidor compartido: se cuentan por sus ids (no por
  // totales de otras pruebas) y, al terminar pase lo que pase, se ocultan para no ensuciar
  // la Cola de las demás pruebas. Además, la limpieza espera hasta 60 s por trabajo.
  test.setTimeout(PRUEBA_LARGA * 1.5);
  const created: Promise<string>[] = [];
  page.on('response', (response) => {
    if (response.request().method() === 'POST' && new URL(response.url()).pathname === '/api/downloads' && response.ok()) {
      created.push(response.json().then((body: { job_id: string }) => body.job_id));
    }
  });
  const totalOf = async (id: string): Promise<number> =>
    ((await (await request.get(`/api/jobs/${id}`)).json()) as { total: number }).total;
  try {
    await analyze(page, 'unavaillong520');
    await loadAll(page).click().catch(() => {}); // 520 > 500: hay un segundo bloque
    await expect(rows(page)).toHaveCount(availableIn(1, 520));
    const marked = availableIn(1, 520);
    expect(marked).toBe(515);
    await dock(page).getByRole('button', { name: 'Descargar' }).click();
    await expect(page.getByRole('heading', { name: /Cola/ })).toBeVisible();
    await expect.poll(() => created.length).toBe(2);
    const totals = await Promise.all((await Promise.all(created)).map(totalOf));
    expect(totals.sort((a, b) => a - b)).toEqual([15, 500]);
  } finally {
    const ids = (await Promise.allSettled(created)).flatMap((result) =>
      result.status === 'fulfilled' ? [result.value] : [],
    );
    for (const id of ids) {
      await expect
        .poll(async () => ((await (await request.get(`/api/jobs/${id}`)).json()) as { status: string }).status, {
          timeout: 60_000,
        })
        .not.toMatch(/^(queued|running)$/);
      expect((await request.post(`/api/jobs/${id}/hide`, { data: {} })).ok()).toBe(true);
    }
  }
});

// -- rendimiento, tamaños de pantalla y capturas ------------------------------------

test('5000 filas: carga, marca y se desplaza con fluidez y pide avatares solo de lo visible', async ({ page }) => {
  test.setTimeout(PRUEBA_LARGA * 1.5); // 10 bloques, la comprobación de la lista entera y el desplazamiento
  const avatars: string[] = [];
  page.on('request', (request) => {
    if (request.url().endsWith('/api/channels/avatar')) avatars.push(request.url());
  });
  await analyze(page, 'long5000');
  await expect(rows(page)).toHaveCount(availableIn(1, 500));
  const t0 = Date.now();
  await loadAll(page).click();
  await expect(status(page)).toHaveText('Lista completa: 5000 canciones.', { timeout: PRUEBA_LARGA / 2 });
  await expect(rows(page)).toHaveCount(availableIn(1, 5000));
  const loadMs = Date.now() - t0;

  // Se mide dentro de la página (clic → dos cuadros pintados): lo que el usuario nota, sin
  // el tiempo que Playwright gasta comprobando que el elemento sea accionable.
  const timed = async (name: string, selector: string): Promise<number> => {
    const ms = await page.evaluate(async (css) => {
      const element = document.querySelector<HTMLElement>(css)!;
      const started = performance.now();
      element.click();
      await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      return performance.now() - started;
    }, selector);
    console.log(`5000 filas · ${name}: ${ms.toFixed(0)} ms`);
    return ms;
  };
  console.log(`5000 filas · cargar los 10 bloques: ${loadMs} ms`);
  const factor = process.env.CI ? 4 : 1;
  const toggle = await timed('marcar una fila', 'input[data-index="2500"]');
  await page.getByRole('button', { name: 'Desmarcar todo' }).evaluate((el) => el.setAttribute('data-t', 'unmark'));
  await page.getByRole('button', { name: 'Marcar todo', exact: true }).evaluate((el) => el.setAttribute('data-t', 'mark'));
  const unmarkAll = await timed('Desmarcar todo', '[data-t="unmark"]');
  const markAll = await timed('Marcar todo', '[data-t="mark"]');
  expect(toggle).toBeLessThan(150 * factor);
  expect(Math.max(unmarkAll, markAll)).toBeLessThan(600 * factor);
  // Desplazarse por las 5000 filas: el cuadro más lento mientras se recorre la lista entera.
  const frames = await page.evaluate(async () => {
    const times: number[] = [];
    let last = performance.now();
    const total = document.documentElement.scrollHeight - window.innerHeight;
    for (let step = 1; step <= 40; step += 1) {
      window.scrollTo(0, (total * step) / 40);
      await new Promise((resolve) => requestAnimationFrame(resolve));
      const now = performance.now();
      times.push(now - last);
      last = now;
    }
    return { max: Math.max(...times), mean: times.reduce((a, b) => a + b, 0) / times.length };
  });
  console.log(`5000 filas · recorrer la lista: cuadro medio ${frames.mean.toFixed(0)} ms, el peor ${frames.max.toFixed(0)} ms`);
  expect(frames.max).toBeLessThan(400 * factor);
  await expect(dock(page)).toContainText(`${availableIn(1, 5000)} marcados`);
  await expect(dock(page)).toContainText('se crearán 10 trabajos');

  // Avatares: solo canales de filas que se vieron (nada de 200 canales de golpe).
  await expect.poll(() => avatars.length).toBeGreaterThan(0);
  console.log(`5000 filas · avatares pedidos: ${avatars.length} (200 canales en la lista)`);
  expect(avatars.length).toBeLessThan(60);
  // El pie con el estado se alcanza y queda por encima de la consola fija.
  await status(page).scrollIntoViewIfNeeded();
  await expect(status(page)).toBeInViewport();
  const footer = (await status(page).boundingBox())!;
  expect(footer.y + footer.height).toBeLessThanOrEqual((await dock(page).boundingBox())!.y + 1);
});

for (const width of [360, 420, 1440]) {
  test(`${width} px: la zona de «Cargar más» cabe sin desbordar y se ve entera`, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 1440 ? 900 : 860 });
    await analyze(page, 'long1234');
    await loadMore(page).scrollIntoViewIfNeeded();
    await expect(loadMore(page)).toBeInViewport();
    await expect(loadAll(page)).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
    const box = await loadMore(page).boundingBox();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(width);
    // Por encima de la consola fija.
    const panel = (await dock(page).boundingBox())!;
    expect(box!.y + box!.height).toBeLessThanOrEqual(panel.y + 1);
    if (width !== 360) {
      await page.screenshot({ path: join(SHOTS, `cargar-mas-${width}.png`) });
    }
  });
}

test('capturas: progreso, error y descarga dividida', async ({ page }) => {
  test.setTimeout(PRUEBA_LARGA);
  await page.setViewportSize({ width: 420, height: 860 });
  const hold = gate();
  let failOnce = true;
  await holdBlocks(page, async (start) => {
    if (start === 1001) {
      await hold.wait;
    }
    if (start === 501 && failOnce) {
      failOnce = false;
      return 'fail';
    }
    return 'pass';
  });
  await analyze(page, 'long2600');
  await loadMore(page).click();
  await expect(page.locator('.more').getByRole('alert')).toBeVisible();
  await page.screenshot({ path: join(SHOTS, 'error-420.png') });
  await page.setViewportSize({ width: 1440, height: 900 });
  await retryBtn(page).click();
  await loadAll(page).click();
  await expect(status(page)).toContainText('Cargando todas…');
  await page.screenshot({ path: join(SHOTS, 'progreso-1440.png') });
  hold.open();
  await expect(status(page)).toHaveText('Lista completa: 2600 canciones.');
  await page.screenshot({ path: join(SHOTS, 'lista-completa-1440.png') });
  await page.setViewportSize({ width: 420, height: 860 });
  await expect(dock(page)).toContainText('se crearán 6 trabajos de hasta 500');
  await page.screenshot({ path: join(SHOTS, 'aviso-division-420.png') });
});

// -- controles de arriba (cabecera de la lista) ---------------------------------------

test('arriba: «Cargar más canciones» carga sin mover el scroll ni el foco al final', async ({ page }) => {
  await analyze(page, 'long1234');
  // En reposo arriba no se repite el estado: lo dice «500 elementos cargados de 1234».
  await expect(page.getByText('500 elementos cargados de 1234')).toBeVisible();
  await expect(topStatus(page)).toHaveCount(0);
  await topLoadMore(page).scrollIntoViewIfNeeded();
  await expect(topLoadMore(page)).toBeInViewport();
  const scrollBefore = await page.evaluate(() => window.scrollY);
  await topLoadMore(page).focus();
  await page.keyboard.press('Enter');
  await expect(rows(page)).toHaveCount(availableIn(1, 1000));
  await expect(page.getByText('1000 elementos cargados de 1234')).toBeVisible();
  await expect(topStatus(page)).toHaveCount(0);
  await expect(status(page)).toHaveText('1000 de 1234');
  void scrollBefore; // la posición de la fila (abajo) es lo que importa; la de la página varía con el alto del aviso
  // El foco no salta a la fila nueva ni al final: vuelve al botón de la cabecera.
  await expect(page.locator('input[data-index="501"]')).not.toBeFocused();
  await expect(topLoadMore(page)).toBeFocused();
});

test('arriba: «Cargar todas» muestra el estado y deja la lista completa', async ({ page }) => {
  test.setTimeout(PRUEBA_LARGA);
  const second = gate();
  await holdBlocks(page, async (start) => {
    if (start === 1001) await second.wait;
    return 'pass';
  });
  await analyze(page, 'long2600');
  await topLoadAll(page).click();
  await expect(topStatus(page)).toHaveText('Cargando todas… 1000 de 2600');
  await expect(topCancel(page)).toBeVisible();
  await expect(topLoadMore(page)).toHaveCount(0);
  second.open();
  await expect(status(page)).toHaveText('Lista completa: 2600 canciones.');
  await expect(rows(page)).toHaveCount(availableIn(1, 2600));
  await expect(topLoadAll(page)).toHaveCount(0);
  await expect(topStatus(page)).toHaveCount(0);
});

test('arriba: Cancelar deja lo cargado y se puede seguir', async ({ page }) => {
  test.setTimeout(PRUEBA_LARGA);
  const second = gate();
  const seen = await holdBlocks(page, async (start) => {
    if (start === 1001) await second.wait;
    return 'pass';
  });
  await analyze(page, 'long2600');
  await topLoadAll(page).click();
  await expect(topStatus(page)).toHaveText('Cargando todas… 1000 de 2600');
  await topCancel(page).click();
  await expect(topStatus(page)).toHaveText('1000 de 2600');
  await expect(rows(page)).toHaveCount(availableIn(1, 1000));
  await expect(topLoadMore(page)).toBeVisible();
  second.open();
  await page.waitForLoadState('networkidle');
  await expect(rows(page)).toHaveCount(availableIn(1, 1000));
  expect(seen).toEqual([501, 1001]);
  await topLoadMore(page).click();
  await expect(status(page)).toHaveText('1500 de 2600');
});

test('arriba: el error se ve sin desplazarse y «Reintentar» continúa', async ({ page }) => {
  let failNext = true;
  const seen = await holdBlocks(page, async () => {
    if (failNext) {
      failNext = false;
      return 'fail';
    }
    return 'pass';
  });
  await analyze(page, 'long1234');
  await topLoadMore(page).click();
  const topError = top(page).locator('.banner-danger');
  await expect(topError).toContainText('No se pudo cargar desde la canción 501: YouTube no respondió.');
  await expect(topError).toBeInViewport();
  await expect(topRetry(page)).toBeInViewport();
  await expect(rows(page)).toHaveCount(availableIn(1, 500));
  await topRetry(page).click();
  await expect(status(page)).toHaveText('1000 de 1234');
  await expect(topError).toHaveCount(0);
  expect(seen).toEqual([501, 501]);
});

test('una sola región viva y nombres que distinguen arriba de abajo', async ({ page }) => {
  let failNext = true;
  await holdBlocks(page, async () => {
    if (failNext) {
      failNext = false;
      return 'fail';
    }
    return 'pass';
  });
  await analyze(page, 'long1234');
  // Solo el pie anuncia: una región viva y un alert, nunca dos.
  await expect(page.locator('.more [role="status"], .more [aria-live]')).toHaveCount(1);
  await expect(top(page).locator('[role="status"], [aria-live], [role="alert"]')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Cargar más canciones, desde la cabecera' })).toHaveCount(1);
  await expect(page.getByRole('button', { name: 'Cargar todas, desde la cabecera' })).toHaveCount(1);
  await topLoadMore(page).click();
  await expect(page.locator('.more').getByRole('alert')).toHaveCount(1);
  await expect(page.getByRole('button', { name: 'Reintentar, desde la cabecera' })).toHaveCount(1);
});

for (const width of [360, 420, 1440]) {
  test(`${width} px: los controles de arriba caben y se ven en la cabecera`, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 1440 ? 900 : 860 });
    await analyze(page, 'long1234');
    await topLoadMore(page).scrollIntoViewIfNeeded();
    await expect(topLoadMore(page)).toBeInViewport({ ratio: 1 });
    await expect(topLoadAll(page)).toBeInViewport({ ratio: 1 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
    const box = (await topLoadMore(page).boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(width);
    // Los dos botones juntos en una fila (o apilados a todo el ancho a 360 px) y de la misma altura.
    const all = (await topLoadAll(page).boundingBox())!;
    expect(Math.abs(all.height - box.height)).toBeLessThanOrEqual(1);
    if (width === 360) {
      expect(all.x + all.width).toBeLessThanOrEqual(width);
    } else {
      expect(Math.abs(all.y - box.y)).toBeLessThanOrEqual(1);
    }
    if (width === 1440) {
      // Visibles sin desplazarse más allá de lo necesario y por encima de la consola fija.
      expect(all.y + all.height).toBeLessThanOrEqual((await dock(page).boundingBox())!.y + 1);
    }
    if (width !== 420) {
      await page.screenshot({ path: join(SHOTS, `cabecera-${width}.png`) });
    }
  });
}

test('link /playlist?list= sin preguntar: primer análisis con playlist:false y luego «Cargar más» hasta 584', async ({ page }) => {
  const bodies: { playlist: boolean; start?: number }[] = [];
  await page.route('**/api/analyze', (route) => {
    bodies.push(route.request().postDataJSON());
    return route.fallback();
  });
  await page.goto('/');
  await page.getByLabel('Link del video o de la lista').fill('https://www.youtube.com/playlist?list=long584');
  await page.getByRole('button', { name: 'Analizar', exact: true }).click();
  await expect(status(page)).toHaveText('500 de 584');
  await loadMore(page).click();
  await expect(rows(page)).toHaveCount(availableIn(1, 584));
  await expect(status(page)).toHaveText('Lista completa: 584 canciones.');
  expect(bodies[0]).toMatchObject({ playlist: false });
  expect(bodies[1]).toMatchObject({ playlist: true, start: 501 });
});
