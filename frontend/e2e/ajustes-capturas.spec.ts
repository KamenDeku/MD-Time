import { expect, test, type Page } from '@playwright/test';

// Capturas de cada estado de Ajustes. Solo se ejecuta con CAPTURAS_DIR=<carpeta>.
const DIR = process.env.CAPTURAS_DIR;
const cookie = (extra: Record<string, unknown>) => ({
  cookies: { status: 'unset', source: 'none', can_save: true, mode: 'fallback', expires: null, message: 'x', ...extra },
});
const folder = (key: string, extra: Record<string, unknown> = {}) => ({
  key, path: key === 'data' ? 'C:/Users/TU-USUARIO/Music/MD-Time' : 'C:/Users/TU-USUARIO/Music',
  exists: true, readable: true, writable: true, count: key === 'data' ? 12 : 340, truncated: false, ...extra,
});
const folders = (data = {}, music = {}) => ({ docker: true, folders: [folder('data', data), folder('music', music)] });

const STATES: Record<string, { cookies?: object; folders?: object; delay?: boolean; status?: number; busy?: boolean }> = {
  'sin-cookies': { cookies: cookie({}), folders: folders() },
  'activas': { cookies: cookie({ status: 'active', source: 'app', expires: '2028-01-24' }), folders: folders() },
  'activas-env': { cookies: cookie({ status: 'active', source: 'env', expires: '2027-03-01' }), folders: folders() },
  'vencidas': { cookies: cookie({ status: 'expired', source: 'app' }), folders: folders() },
  'invalidas': { cookies: cookie({ status: 'invalid', source: 'app' }), folders: folders() },
  'sin-permiso-guardar': { cookies: cookie({ can_save: false }), folders: folders() },
  'carpetas-problema': {
    cookies: cookie({}),
    folders: folders({ writable: false }, { exists: false, readable: false, writable: false, count: null }),
  },
  'carpetas-recorte': { cookies: cookie({}), folders: folders({}, { count: 500, truncated: true, path: 'C:/Users/TU-USUARIO/Muy/larga/ruta/de/musica/con/muchas/carpetas/anidadas/para/probar' }) },
  'carpetas-error': { cookies: cookie({}), folders: {}, status: 500 },
  'carpetas-ocupado': { cookies: cookie({}), folders: {}, status: 409, busy: true },
  'cargando': { cookies: cookie({}), folders: folders(), delay: true },
};

async function shot(page: Page, name: string, width: number) {
  await page.screenshot({ path: `${DIR}/ajustes-${name}-${width}.png`, fullPage: true });
}

test.describe('Ajustes: capturas', () => {
  test.skip(!DIR, 'solo con CAPTURAS_DIR');
  for (const width of [360, 768, 1440]) {
    for (const [name, st] of Object.entries(STATES)) {
      test(`captura ${name} ${width}`, async ({ page }) => {
        await page.setViewportSize({ width, height: 900 });
        await page.route('**/api/integrations', async (route) => {
          if (st.delay) await new Promise((r) => setTimeout(r, 60000));
          await route.fulfill({ json: st.cookies });
        });
        await page.route('**/api/folders/check', async (route) => {
          if (st.delay) await new Promise((r) => setTimeout(r, 60000));
          if (st.status) {
            return route.fulfill({
              status: st.status,
              json: { error: { code: st.busy ? 'folders_busy' : 'internal_error', message: st.busy ? 'Ya se están comprobando tus carpetas. Espera un momento y vuelve a intentarlo.' : 'Error interno.' } },
            });
          }
          return route.fulfill({ json: st.folders });
        });
        await page.goto('/');
        await page.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name: 'Ajustes' }).click();
        await expect(page.getByRole('heading', { name: 'Ajustes', level: 1 })).toBeVisible();
        if (!st.delay) await page.waitForTimeout(400);
        if (name === 'sin-cookies' || name === 'activas') {
          await page.locator('summary', { hasText: 'Cómo exportar las cookies' }).click();
        }
        await shot(page, name, width);
        if (name === 'activas') {
          await page.getByRole('button', { name: 'Quitar', exact: true }).click();
          await page.screenshot({ path: `${DIR}/ajustes-quitar-${width}.png` });
        }
      });
    }
  }
});
