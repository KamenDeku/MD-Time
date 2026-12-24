// Botón ⏻ de encender y apagar. Nunca abre los enlaces reales de Windows: un oyente de clics
// los intercepta y los anota. Windows se simula con el user agent; /api/health se controla
// con page.route y el tiempo con page.clock (sin esperas fijas).
import { expect, test, type Page } from '@playwright/test';

const WINDOWS_UA =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36';
const LINUX_UA =
  'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36';
const ON = 'mdtime-encender:';
const OFF = 'mdtime-apagar:';

/** Anota los enlaces mdtime-… que la página intenta abrir y evita abrirlos de verdad. */
async function interceptLinks(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const opened: string[] = [];
    Object.assign(window, { opened });
    document.addEventListener(
      'click',
      (event) => {
        const link = event.target instanceof Element ? event.target.closest('a') : null;
        const href = link?.getAttribute('href') ?? '';
        if (href.startsWith('mdtime-')) {
          event.preventDefault();
          opened.push(href);
        }
      },
      true,
    );
  });
}

const opened = (page: Page) =>
  page.evaluate(() => (window as unknown as { opened: string[] }).opened);

/** Controla /api/health: `alive` decide si responde; `calls` cuenta las consultas. */
async function controlHealth(page: Page): Promise<{ alive: boolean; calls: number }> {
  const state = { alive: false, calls: 0 };
  await page.route('**/api/health', (route) => {
    state.calls += 1;
    return state.alive ? route.fulfill({ json: { status: 'ok' } }) : route.abort('connectionrefused');
  });
  return state;
}

/** Marca la página para saber si se recargó. */
async function markPage(page: Page): Promise<void> {
  await page.evaluate(() => Object.assign(window, { sinRecargar: true }));
}
/**
 * Solo este error significa que una recarga destruyó el contexto a mitad de una lectura.
 * Cualquier otro error sigue fallando la prueba.
 */
const esRecarga = (error: unknown) =>
  error instanceof Error && error.message.includes('Execution context was destroyed');

// Si la página se recarga justo durante la consulta, el contexto se destruye: eso cuenta como recarga.
const reloaded = (page: Page) =>
  page
    .evaluate(() => !('sinRecargar' in window))
    .catch((error: unknown) => {
      if (esRecarga(error)) return true;
      throw error;
    });

/** Hora del reloj falso, o null si una recarga destruye el contexto antes de leerla. */
const horaSinRecargar = (page: Page) =>
  page.evaluate(() => Date.now()).catch((error: unknown) => {
    if (esRecarga(error)) return null;
    throw error;
  });

/** Avanza el reloj falso de a poco: cada consulta a /api/health es asíncrona y real. */
async function advanceUntil(page: Page, done: () => Promise<boolean>, step = 2000): Promise<void> {
  await expect
    .poll(
      async () => {
        // Si una recarga interrumpe el avance, la siguiente vuelta lo comprueba con done().
        await page.clock.runFor(step).catch((error: unknown) => {
          if (!esRecarga(error)) throw error;
        });
        return done();
      },
      { intervals: [20], timeout: 30_000 },
    )
    .toBe(true);
}

test.describe('encender (pantalla de servidor apagado), en Windows', () => {
  test.use({ userAgent: WINDOWS_UA });

  test('enciende, espera y entra sola cuando responde', async ({ page }) => {
    await interceptLinks(page);
    const health = await controlHealth(page);
    await page.clock.install();
    await page.goto('/offline.html');
    await markPage(page);
    const button = page.getByRole('button', { name: 'Encender MD-Time' });
    await expect(button).toBeVisible();
    await expect(page.getByRole('button', { name: 'Reintentar' })).toBeVisible();

    await button.click();
    expect(await opened(page)).toEqual([ON]);
    await expect(page.getByRole('status').filter({ hasText: 'Encendiendo…' })).toBeVisible();
    await expect(button).toBeDisabled();

    await advanceUntil(page, async () => health.calls >= 2);
    expect(await reloaded(page)).toBe(false);

    health.alive = true;
    await advanceUntil(page, () => reloaded(page));
    // Entró sin pulsar nada más: un solo enlace abierto.
    expect(await opened(page)).toEqual([]);
  });

  test('a los 20 s explica qué revisar y sigue esperando', async ({ page }) => {
    await interceptLinks(page);
    const health = await controlHealth(page);
    await page.clock.install();
    await page.goto('/offline.html');
    await markPage(page);
    await page.getByRole('button', { name: 'Encender MD-Time' }).click();
    const start = await page.evaluate(() => Date.now());

    const hint = page.getByText('Sigo esperando');
    await advanceUntil(page, async () => health.calls >= 3);
    await expect(hint).toBeHidden();

    await advanceUntil(page, () => hint.isVisible());
    const elapsed = (await page.evaluate(() => Date.now())) - start;
    expect(elapsed).toBeGreaterThanOrEqual(20_000);
    expect(elapsed).toBeLessThan(26_000);
    // Dice qué pasa si el 8780 estaba ocupado (la página no consulta otros puertos).
    await expect(page.getByText('MD-Time se abre en otra ventana con otra dirección')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Encender MD-Time' })).toBeDisabled();

    // Sigue consultando y entra cuando por fin responde.
    health.alive = true;
    await advanceUntil(page, () => reloaded(page));
  });

  test('tras 4 minutos sin respuesta deja de esperar y permite reintentar', async ({ page }) => {
    await interceptLinks(page);
    const health = await controlHealth(page);
    await page.clock.install();
    await page.goto('/offline.html');
    await page.getByRole('button', { name: 'Encender MD-Time' }).click();
    const start = await page.evaluate(() => Date.now());

    const button = page.getByRole('button', { name: 'Encender MD-Time' });
    await advanceUntil(page, () => button.isEnabled(), 5000);
    const elapsed = (await page.evaluate(() => Date.now())) - start;
    expect(elapsed).toBeGreaterThanOrEqual(240_000);
    await expect(page.getByText('no respondió en 4 minutos')).toBeVisible();

    const calls = health.calls;
    await page.clock.runFor(20_000);
    expect(health.calls).toBe(calls);

    await button.click();
    expect(await opened(page)).toEqual([ON, ON]);
    await expect(button).toBeDisabled();
  });

  test('una consulta colgada no alarga la espera: se rinde a los 4 minutos justos', async ({ page }) => {
    await interceptLinks(page);
    // La consulta nunca responde: la espera la cortan los 4 minutos, no la respuesta.
    await page.route('**/api/health', () => undefined);
    await page.clock.install();
    await page.goto('/offline.html');
    await page.getByRole('button', { name: 'Encender MD-Time' }).click();
    const start = await page.evaluate(() => Date.now());

    const button = page.getByRole('button', { name: 'Encender MD-Time' });
    await advanceUntil(page, () => button.isEnabled(), 1000);
    const elapsed = (await page.evaluate(() => Date.now())) - start;
    expect(elapsed).toBeGreaterThanOrEqual(240_000);
    expect(elapsed).toBeLessThanOrEqual(241_000);
    await expect(page.getByText('no respondió en 4 minutos')).toBeVisible();
  });

  test('si responde justo antes de los 4 minutos, entra igual', async ({ page }) => {
    await interceptLinks(page);
    let alive = false;
    let servidoEn = -1;
    await page.route('**/api/health', async (route) => {
      if (!alive) return;
      // Instante del reloj falso en que el servidor responde (no el de la prueba, que va después).
      const ahora = await horaSinRecargar(page);
      // Si una recarga destruyó el contexto, esta consulta pertenece a una página que ya no existe.
      if (ahora === null) return;
      servidoEn = ahora - start;
      await route.fulfill({ json: { status: 'ok' } });
    });
    await page.clock.install();
    await page.goto('/offline.html');
    await markPage(page);
    await page.getByRole('button', { name: 'Encender MD-Time' }).click();
    const start = await page.evaluate(() => Date.now());

    await advanceUntil(
      page,
      async () => {
        // A partir de 236 s, la siguiente consulta (a los 237 s) recibe respuesta.
        const ahora = await horaSinRecargar(page);
        if (ahora !== null && ahora - start >= 236_000) alive = true;
        return reloaded(page);
      },
      1000,
    );
    expect(servidoEn).toBeGreaterThanOrEqual(236_000);
    expect(servidoEn).toBeLessThan(240_000);
    await expect(page.getByText('no respondió en 4 minutos')).toHaveCount(0);
  });
});

test.describe('apagar (botón ⏻ de la app), en Windows', () => {
  test.use({ userAgent: WINDOWS_UA });

  const job = (status: string, retries: unknown[] = []) => ({
    id: `job-${status}-${retries.length}`,
    type: 'download',
    status,
    created_at: '2026-12-18T10:00:00Z',
    finished_at: null,
    total: 1,
    done: 0,
    failed: 0,
    retries,
  });

  async function openApp(page: Page, jobs: unknown[] = []) {
    await interceptLinks(page);
    await page.route('**/api/jobs?*', (route) => route.fulfill({ json: jobs }));
    await page.goto('/');
    await markPage(page);
    return page.getByRole('button', { name: 'Apagar MD-Time' });
  }

  test('el botón va al final de la navegación', async ({ page }) => {
    const power = await openApp(page);
    const buttons = page.getByRole('navigation', { name: 'Secciones' }).getByRole('button');
    await expect(buttons).toHaveCount(6); // cinco secciones y apagar
    await expect(buttons.last()).toHaveAccessibleName('Apagar MD-Time');
    await expect(power).toBeVisible();
  });

  test('con trabajos activos avisa cuántos y cancelar no abre nada', async ({ page }) => {
    const power = await openApp(page, [job('running', [job('queued')]), job('done')]);
    await power.click();
    const dialog = page.getByRole('dialog', { name: 'Apagar MD-Time' });
    await expect(dialog.getByText('Hay 2 descargas o conversiones en curso')).toBeVisible();
    await dialog.getByRole('button', { name: 'Cancelar' }).click();
    await expect(dialog).toBeHidden();
    expect(await opened(page)).toEqual([]);
    expect(await reloaded(page)).toBe(false);
  });

  test('sin trabajos: confirma, abre el enlace y pasa a encendido cuando el servidor calla', async ({
    page,
  }) => {
    const power = await openApp(page);
    const health = await controlHealth(page);
    health.alive = true;
    await power.click();
    const dialog = page.getByRole('dialog', { name: 'Apagar MD-Time' });
    await expect(dialog.getByText('No hay trabajos en curso')).toBeVisible();
    expect(await opened(page)).toEqual([]);

    await dialog.getByRole('button', { name: 'Apagar', exact: true }).click();
    expect(await opened(page)).toEqual([OFF]);
    await expect(dialog.getByRole('status')).toHaveText('Apagando…');

    await expect.poll(() => health.calls).toBeGreaterThanOrEqual(1);
    expect(await reloaded(page)).toBe(false);
    health.alive = false;
    await expect.poll(() => reloaded(page)).toBe(true);
  });

  test('si en 60 s sigue encendido lo dice y permite reintentar', async ({ page }) => {
    await interceptLinks(page);
    await page.route('**/api/jobs?*', (route) => route.fulfill({ json: [] }));
    const health = await controlHealth(page);
    health.alive = true;
    await page.clock.install();
    await page.goto('/');
    await page.getByRole('button', { name: 'Apagar MD-Time' }).click();
    const dialog = page.getByRole('dialog', { name: 'Apagar MD-Time' });
    await dialog.getByRole('button', { name: 'Apagar', exact: true }).click();
    const start = await page.evaluate(() => Date.now());

    const slow = dialog.getByText('sigue encendido después de 60 segundos');
    // Pasos menores que el tiempo máximo de cada consulta (3 s): la respuesta real no se pierde.
    await advanceUntil(page, () => slow.isVisible(), 1000);
    expect((await page.evaluate(() => Date.now())) - start).toBeGreaterThanOrEqual(60_000);

    await dialog.getByRole('button', { name: 'Reintentar' }).click();
    expect(await opened(page)).toEqual([OFF, OFF]);
    await expect(dialog.getByRole('status')).toHaveText('Apagando…');
  });
});

test.describe('fuera de Windows', () => {
  test.use({ userAgent: LINUX_UA });

  test('la pantalla de apagado es la de siempre', async ({ page }) => {
    await page.goto('/offline.html');
    await expect(page.getByRole('heading', { name: 'El servidor de MD-Time está apagado' })).toBeVisible();
    await expect(page.getByText('./start.sh')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Encender MD-Time' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Reintentar' })).toBeVisible();
  });

  test('no hay botón de apagar', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('navigation', { name: 'Secciones' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Apagar MD-Time' })).toHaveCount(0);
  });
});

test.describe('móvil', () => {
  test.use({ userAgent: WINDOWS_UA, viewport: { width: 360, height: 740 }, hasTouch: true });

  test('el botón cabe en la navegación y mide al menos 44 px', async ({ page }) => {
    await page.goto('/');
    const power = page.getByRole('button', { name: 'Apagar MD-Time' });
    await expect(power).toBeVisible();
    const box = await power.boundingBox();
    expect(box?.height).toBeGreaterThanOrEqual(44);
    expect(box?.width).toBeGreaterThanOrEqual(44);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    const nav = await page.getByRole('navigation', { name: 'Secciones' }).boundingBox();
    expect(box!.x + box!.width).toBeLessThanOrEqual(360);
    expect(nav!.x + nav!.width).toBeLessThanOrEqual(360);
  });
});

test.describe('logo con el botón ⏻ (Windows)', () => {
  test.use({ userAgent: WINDOWS_UA, hasTouch: true });

  for (const width of [360, 390, 420]) {
    test(`a ${width} px el logo no se aplasta ni se recorta`, async ({ page }) => {
      await page.setViewportSize({ width, height: 740 });
      await page.goto('/');
      const brand = page.getByRole('img', { name: 'MD-Time' });
      await expect(brand).toBeVisible();
      const nav = (await page.getByRole('navigation', { name: 'Secciones' }).boundingBox())!;
      const box = (await brand.boundingBox())!;
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(nav.x);
      // Icono siempre entero (cuadrado); el nombre, si se ve, con su proporción de 42 × 9 y legible.
      const icon = (await brand.locator('img').boundingBox())!;
      expect(Math.abs(icon.width - icon.height)).toBeLessThanOrEqual(1);
      expect(icon.width).toBeGreaterThanOrEqual(24);
      const wordmark = brand.locator('svg.logo');
      if (await wordmark.isVisible()) {
        const word = (await wordmark.boundingBox())!;
        expect(word.width).toBeGreaterThanOrEqual(54);
        expect(Math.abs(word.width / word.height - 42 / 9)).toBeLessThan(0.1);
        expect(word.x + word.width).toBeLessThanOrEqual(nav.x);
      } else {
        expect(width).toBeLessThanOrEqual(570); // con cinco pestañas y ⏻ el nombre solo cabe desde 571 px
      }
      for (const name of ['Link', 'Cola', 'Biblioteca', 'Archivos', 'Ajustes']) {
        await expect(page.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name })).toBeInViewport({ ratio: 1 });
      }
      await expect(page.getByRole('button', { name: 'Apagar MD-Time' })).toBeInViewport({ ratio: 1 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    });
  }
});
