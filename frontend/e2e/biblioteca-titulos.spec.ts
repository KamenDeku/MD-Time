// Biblioteca: en escritorio el título gana el espacio del canal cuando este solo repite al artista.
import { expect, test, type Page } from '@playwright/test';

const track = (id: string, title: string, artist: string | null, channel: string | null) => ({
  id,
  title,
  artist,
  album: null,
  kind: 'audio',
  duration: 215,
  container: 'm4a',
  height: null,
  has_cover: false,
  created_at: '2026-12-18T10:00:00Z',
  channel,
  channel_url: null,
  channel_avatar: null,
  genres: [],
  tags: [],
  genre_source: null,
});

export const TRACKS = [
  track('mismo', 'Una pista con un título muy largo que antes se cortaba demasiado pronto en escritorio', 'Canal de Prueba', 'Canal de Prueba'),
  track('topic', 'Otra pista larga con el artista repetido en el canal de YouTube Music', 'Artista Uno', 'Artista Uno - Topic'),
  track('distinto', 'Una pista con un título muy largo que antes se cortaba demasiado pronto en escritorio', 'Una Banda', 'Otro Canal Distinto Largo'),
  track('japones', '【東方】とても長い日本語のタイトルがここに入ります、行は一つのままです【原曲アレンジ】', '作者', '作者の公式チャンネル'),
  track('corto', 'Corta', 'Alguien', 'Alguien'),
];

async function openLibrary(page: Page) {
  await page.route('**/api/tracks?*', (route) => route.fulfill({ json: TRACKS }));
  await page.route('**/api/tracks', (route) => route.fulfill({ json: TRACKS }));
  await page.goto('/');
  await page.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name: 'Biblioteca' }).click();
  await expect(page.locator('li.track')).toHaveCount(TRACKS.length);
}

const width = async (locator: ReturnType<Page['locator']>) => (await locator.boundingBox())!.width;

for (const size of [1440, 1100]) {
  test(`${size}px: el título es más ancho que el canal y la fila sigue en una línea`, async ({ page }) => {
    await page.setViewportSize({ width: size, height: 900 });
    await openLibrary(page);
    const rows = page.locator('li.track');
    const heights = await rows
      .locator('.track-title')
      .evaluateAll((items) => items.map((item) => Math.round(item.getBoundingClientRect().height)));
    expect(new Set(heights).size).toBe(1); // ninguno se parte en dos líneas

    for (const index of [0, 1, 2, 3]) {
      const row = rows.nth(index);
      const title = await width(row.locator('.track-title'));
      const channel = await width(row.locator('.track-channel'));
      expect(title, `fila ${index}`).toBeGreaterThan(channel);
    }
    // Canal igual al artista (también «- Topic»): solo el logo, con el nombre accesible.
    // La columna del canal mide lo mismo en todas las filas (cuadrícula fija).
    const column = await width(rows.nth(2).locator('.track-channel'));
    for (const index of [0, 1, 4]) {
      const channel = rows.nth(index).locator('.track-channel');
      expect(Math.abs((await width(channel)) - column)).toBeLessThanOrEqual(1);
      expect(await width(channel.locator('.name'))).toBeLessThanOrEqual(1);
      await expect(channel).toHaveAttribute('title', /.+/);
      await expect(channel.locator('.name')).toHaveText(/.+/);
    }
    // Canal distinto: se conserva el nombre visible.
    expect(await width(rows.nth(2).locator('.track-channel .name'))).toBeGreaterThan(40);
    // El título tiene prioridad de ancho: es la columna más ancha y todas las filas lo igualan.
    expect(await width(rows.nth(0).locator('.track-title'))).toBeGreaterThan(column);
    expect(
      Math.abs(
        (await width(rows.nth(0).locator('.track-title'))) -
          (await width(rows.nth(2).locator('.track-title'))),
      ),
    ).toBeLessThanOrEqual(1);
  });
}

test('el título completo está con hover (title) y con foco de teclado', async ({ page }) => {
  await page.setViewportSize({ width: 1100, height: 900 });
  await openLibrary(page);
  const title = page.locator('li.track').first().locator('.track-title');
  await expect(title).toHaveAttribute('title', TRACKS[0].title);
  await page.locator('li.track').first().locator('.thumb').focus();
  await page.keyboard.press('Tab'); // llegar con el teclado activa :focus-visible
  await expect(title).toBeFocused();
  const full = await title.evaluate((el) => getComputedStyle(el.parentElement!, '::after').content);
  expect(full).toContain('Una pista con un título muy largo');
});

test('420px: el móvil no cambia, el canal sigue con su nombre', async ({ page }) => {
  await page.setViewportSize({ width: 420, height: 900 });
  await openLibrary(page);
  const name = page.locator('li.track').first().locator('.track-channel .name');
  await expect(name).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
