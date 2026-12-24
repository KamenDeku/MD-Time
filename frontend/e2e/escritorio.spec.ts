// Modo escritorio (app de Windows): la API de escritorio se simula con page.route; el recorrido real del
// servidor está en backend/tests/test_desktop.py. Con CAPTURAS_DIR=<carpeta> guarda capturas de cada estado.
import { expect, test, type Page, type Route } from '@playwright/test';

const DIR = process.env.CAPTURAS_DIR;
const WINDOWS_UA =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36';
const DATA = 'C:\\Users\\TU-USUARIO\\Music\\MD-Time';
const MUSIC = 'C:\\Users\\TU-USUARIO\\Music';
const NEW = 'D:\\Colecciones\\Una carpeta con un nombre bastante largo\\MD-Time';

const folder = (key: string, path: string, count: number) => ({
  key, path, exists: true, readable: true, writable: true, count, truncated: false,
});
const proposal = (extra: Record<string, unknown> = {}) => ({
  proposal: 'p1', path: NEW, ok: true, message: 'Se creará una biblioteca nueva en esta carpeta.',
  warnings: [], library: false, count: null, ...extra,
});
const error = (route: Route, status: number, code: string, message: string) =>
  route.fulfill({ status, json: { error: { code, message } } });

interface Fake {
  pick: object;
  applyError?: [number, string, string];
  notice?: string | null;
  alive: boolean;
  instance: string;
  update: [number, object];
  calls: string[];
}

async function desktopApp(page: Page, fake: Partial<Fake> = {}): Promise<Fake> {
  const state: Fake = {
    pick: proposal(), alive: true, instance: 'a', update: [200, {}], calls: [], ...fake,
  };
  await page.route('**/api/desktop/**', async (route) => {
    const name = new URL(route.request().url()).pathname.replace('/api/desktop/', '');
    state.calls.push(`${name} ${route.request().postData()}`);
    if (name === 'folders/pick') return route.fulfill({ json: state.pick });
    if (name === 'folders/apply' && state.applyError) return error(route, ...state.applyError);
    if (name === 'update') return route.fulfill({ status: state.update[0], json: state.update[1] });
    return route.fulfill({ status: 202, json: {} });
  });
  await page.route('**/api/desktop', (route) =>
    state.alive
      ? route.fulfill({
          json: { desktop: true, version: '1.0.0', notice: state.notice ?? null, instance: state.instance },
        })
      : route.abort('connectionrefused'),
  );
  await page.route('**/api/folders/check', (route) =>
    route.fulfill({
      json: { docker: false, folders: [folder('data', DATA, 12), folder('music', MUSIC, 340)] },
    }),
  );
  await page.route('**/api/health', async (route) =>
    state.alive ? route.fallback() : route.abort('connectionrefused'),
  );
  return state;
}

async function openSettings(page: Page): Promise<void> {
  await page.goto('/');
  await page.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name: 'Ajustes' }).click();
  await expect(page.getByRole('heading', { name: 'Ajustes', level: 1 })).toBeVisible();
}

const changeData = (page: Page) =>
  page.getByRole('button', { name: 'Cambiar la carpeta de descargas y biblioteca' });
const dataDialog = (page: Page) => page.getByRole('dialog', { name: 'Cambiar la carpeta de descargas' });

test('muestra «Cambiar» y la versión, y quita lo de Docker y Linux', async ({ page }) => {
  await desktopApp(page);
  await openSettings(page);
  await expect(changeData(page)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Cambiar la carpeta de tu música' })).toBeVisible();
  await expect(page.getByText('MD-Time 1.0.0')).toBeVisible();
  await expect(page.getByText('desde aquí no se pueden')).toHaveCount(0);
  await expect(page.getByText('Cómo cambiar las carpetas')).toHaveCount(0);
  await expect(page.getByText('Instalar.cmd')).toHaveCount(0);
});

test('fuera de escritorio todo sigue igual', async ({ page }) => {
  await openSettings(page);
  await expect(page.getByText('desde aquí no se pueden')).toBeVisible();
  await expect(page.getByText('Cómo cambiar las carpetas')).toBeVisible();
  await expect(page.getByRole('button', { name: /^Cambiar/ })).toHaveCount(0);
  await expect(page.getByText(/^MD-Time \d/)).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Buscar actualizaciones' })).toHaveCount(0);
});

test('elegir, confirmar, reiniciar y volver a Ajustes', async ({ page }) => {
  const fake = await desktopApp(page);
  await openSettings(page);
  await changeData(page).click();
  const dialog = dataDialog(page);
  await expect(dialog.getByText(NEW)).toBeVisible();
  await expect(dialog.getByText('Se empezará sin canciones')).toBeVisible();
  await expect(dialog.getByText('siguen en su carpeta')).toBeVisible();
  expect(fake.calls).toEqual(['folders/pick {"key":"data"}']);

  await dialog.getByRole('button', { name: 'Usar esta carpeta' }).click();
  await expect(dialog.getByText('Reiniciando MD-Time…')).toBeVisible();
  expect(fake.calls[1]).toBe('folders/apply {"proposal":"p1"}');
  await page.keyboard.press('Escape');
  await expect(dialog).toBeVisible();

  await page.evaluate(() => Object.assign(window, { sinRecargar: true }));
  // Una caída sin cambiar de proceso no recarga; otro «instance» sí, aunque no se le viera caer.
  fake.alive = false;
  await page.waitForTimeout(1200);
  fake.alive = true;
  await page.waitForTimeout(1200);
  expect(await page.evaluate(() => 'sinRecargar' in window)).toBe(true);
  fake.instance = 'b';
  await page.waitForFunction(() => !('sinRecargar' in window));
  await expect(page.getByRole('heading', { name: 'Ajustes', level: 1 })).toBeVisible();
});

test('una biblioteca existente dice cuántas canciones y sus avisos', async ({ page }) => {
  await desktopApp(page, {
    pick: proposal({ library: true, count: 57, warnings: ['Esa carpeta está en OneDrive u otra nube.'] }),
  });
  await openSettings(page);
  await changeData(page).click();
  await expect(dataDialog(page).getByText('Tiene 57 canciones.')).toBeVisible();
  await expect(dataDialog(page).getByText('OneDrive')).toBeVisible();
});

test('si no vale dice por qué y no deja usarla', async ({ page }) => {
  await desktopApp(page, {
    pick: proposal({ ok: false, message: 'No uses la raíz de un disco. Elige una carpeta dentro de él.' }),
  });
  await openSettings(page);
  await changeData(page).click();
  const dialog = dataDialog(page);
  await expect(dialog.getByRole('alert')).toContainText('No uses la raíz de un disco');
  await expect(dialog.getByRole('button', { name: 'Usar esta carpeta' })).toHaveCount(0);
  await expect(dialog.getByRole('button', { name: 'Elegir otra' })).toBeVisible();
  await dialog.getByRole('button', { name: 'Cerrar' }).click();
  await expect(dialog).toBeHidden();
});

test('con trabajos activos lo explica y se puede reintentar', async ({ page }) => {
  const fake = await desktopApp(page, {
    applyError: [409, 'jobs_active', 'Hay descargas o conversiones en curso. Espera a que terminen.'],
  });
  await openSettings(page);
  await changeData(page).click();
  const dialog = dataDialog(page);
  await dialog.getByRole('button', { name: 'Usar esta carpeta' }).click();
  await expect(dialog.getByRole('alert')).toContainText('en curso');
  fake.applyError = undefined;
  await dialog.getByRole('button', { name: 'Usar esta carpeta' }).click();
  await expect(dialog.getByText('Reiniciando MD-Time…')).toBeVisible();
});

test('cancelar en el selector no cambia nada; cerrar mientras está abierto corta la petición', async ({ page }) => {
  const fake = await desktopApp(page, { pick: { cancelled: true } });
  await openSettings(page);
  await changeData(page).click();
  await expect(dataDialog(page)).toBeHidden();

  await page.route('**/api/desktop/folders/pick', () => undefined); // el selector sigue abierto
  const aborted = page.waitForEvent('requestfailed', (request) => request.url().endsWith('/folders/pick'));
  await changeData(page).click();
  await expect(dataDialog(page).getByText('Elige la carpeta en la ventana')).toBeVisible();
  await dataDialog(page).getByRole('button', { name: 'Cancelar' }).click();
  await aborted;
  await expect(dataDialog(page)).toBeHidden();
  expect(fake.calls.filter((call) => call.startsWith('folders/apply'))).toEqual([]);
});

test('avisa si volvió a las carpetas de antes', async ({ page }) => {
  await desktopApp(page, { notice: 'carpetas_revertidas' });
  await openSettings(page);
  await expect(page.getByText('MD-Time volvió a las carpetas de antes.')).toBeVisible();
});

const RELEASE = 'https://github.com/KamenDeku/MD-Time/releases/tag/v1.10.0';
const RELEASES = 'https://github.com/KamenDeku/MD-Time/releases';
const NEWER: [number, object] = [200, { newer: true, message: 'Hay una versión nueva: 1.10.0', url: RELEASE }];
const search = (page: Page) => page.getByRole('button', { name: 'Buscar actualizaciones' });

test('busca actualizaciones solo al pulsar y ofrece «Descargar» si hay una nueva', async ({ page }) => {
  const fake = await desktopApp(page, { update: NEWER });
  await openSettings(page);
  await expect(search(page)).toBeVisible();
  await page.waitForTimeout(500);
  expect(fake.calls).toEqual([]);

  await search(page).click();
  await expect(page.getByText('Hay una versión nueva: 1.10.0')).toBeVisible();
  const link = page.getByRole('link', { name: 'Descargar' });
  await expect(link).toHaveAttribute('href', RELEASE);
  await expect(link).toHaveAttribute('target', '_blank');
  expect(fake.calls).toEqual(['update {}']);

  fake.update = [200, { newer: false, message: 'Ya tienes la última versión.' }];
  await search(page).click();
  await expect(page.getByText('Ya tienes la última versión.')).toBeVisible();
  await expect(link).toHaveCount(0);

  fake.update = [502, { error: { code: 'update_unavailable', message: 'No se pudo conectar. Revisa tu internet.' } }];
  await search(page).click();
  await expect(page.getByText('Revisa tu internet')).toBeVisible();

  // 404 de GitHub: no se afirma que no haya versiones; se ofrece abrir la lista en el navegador.
  fake.update = [
    200,
    { newer: false, message: 'No se pudo comprobar. Revisa las versiones en GitHub.', url: RELEASES },
  ];
  await search(page).click();
  await expect(page.getByText('No se pudo comprobar. Revisa las versiones en GitHub.')).toBeVisible();
  await expect(page.getByText('Todavía no hay versiones publicadas.')).toHaveCount(0);
  const versions = page.getByRole('link', { name: 'Ver versiones' });
  await expect(versions).toHaveAttribute('href', RELEASES);
  await expect(versions).toHaveAttribute('target', '_blank');
  await expect(versions).toHaveAttribute('rel', /noopener/);
});

test.describe('salir', () => {
  test.use({ userAgent: WINDOWS_UA });

  test('en la app de Windows no hay botón ⏻: Ajustes dice cómo apagar', async ({ page }) => {
    await desktopApp(page);
    await page.route('**/api/jobs?*', (route) => route.fulfill({ json: [] }));
    await page.goto('/');
    await expect(page.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name: 'Ajustes' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Apagar MD-Time' })).toHaveCount(0);
    await page.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name: 'Ajustes' }).click();
    await expect(page.getByText('Para apagar MD-Time, cierra la ventana. Si hay descargas en curso, termina antes.')).toBeVisible();
  });

  test('sin servidor, la página offline no ofrece los enlaces de Docker', async ({ page }) => {
    await page.goto('/offline.html');
    await page.evaluate(() => localStorage.setItem('mdtime-escritorio', '1'));
    await page.reload();
    await expect(page.getByRole('heading', { name: 'MD-Time está cerrado' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Encender MD-Time' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Reintentar' })).toBeVisible();
  });
});

test.describe('capturas', () => {
  test.skip(!DIR, 'solo con CAPTURAS_DIR');

  for (const width of [360, 768, 1440]) {
    test(`escritorio a ${width} px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      const fake = await desktopApp(page, { notice: 'carpetas_revertidas' });
      const shot = async (name: string, fullPage = false) => {
        await page.screenshot({ path: `${DIR}/${name}-${width}.png`, fullPage });
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      };
      await openSettings(page);
      await expect(changeData(page)).toBeVisible();
      await shot('ajustes', true);
      const dialog = dataDialog(page);
      const states: Array<[string, object]> = [
        ['confirmar-nueva', proposal({ warnings: ['Esa carpeta está en OneDrive u otra nube. Los programas de sincronización pueden bloquear o duplicar archivos de la base de datos; se recomienda otra.'] })],
        ['confirmar-biblioteca', proposal({ library: true, count: 57 })],
        ['no-vale', proposal({ ok: false, message: 'Esa carpeta contiene a la de tu música. Elige una carpeta aparte o una dentro de la música.' })],
      ];
      for (const [name, pick] of states) {
        fake.pick = pick;
        await changeData(page).click();
        await expect(dialog.getByText(NEW)).toBeVisible();
        await shot(name);
        await page.keyboard.press('Escape');
        await expect(dialog).toBeHidden();
      }
      const updates: Array<[string, [number, object]]> = [
        ['actualizacion-nueva', NEWER],
        ['actualizacion-al-dia', [200, { newer: false, message: 'Ya tienes la última versión.' }]],
        ['actualizacion-no-se-pudo-comprobar', [200, { newer: false, message: 'No se pudo comprobar. Revisa las versiones en GitHub.', url: RELEASES }]],
        ['actualizacion-error', [502, { error: { code: 'update_unavailable', message: 'No se pudo conectar. Revisa tu internet e inténtalo otra vez.' } }]],
      ];
      for (const [name, update] of updates) {
        fake.update = update;
        await search(page).click();
        await expect(page.getByText((update[1] as { message?: string }).message ?? 'Revisa tu internet')).toBeVisible();
        await shot(name, true);
      }
      await page.route('**/api/desktop/update', () => undefined); // la consulta sigue en curso
      await search(page).click();
      await expect(page.getByRole('button', { name: 'Buscando…' })).toBeVisible();
      await shot('actualizacion-buscando', true);
      fake.pick = proposal();
      fake.applyError = [409, 'jobs_active', 'Hay descargas o conversiones en curso. Espera a que terminen o cancélalas en la Cola.'];
      await changeData(page).click();
      await dialog.getByRole('button', { name: 'Usar esta carpeta' }).click();
      await expect(dialog.getByRole('alert')).toBeVisible();
      await shot('trabajos-activos');
      fake.applyError = undefined;
      await dialog.getByRole('button', { name: 'Usar esta carpeta' }).click();
      await expect(dialog.getByText('Reiniciando MD-Time…')).toBeVisible();
      await shot('reiniciando');
    });
  }
});
