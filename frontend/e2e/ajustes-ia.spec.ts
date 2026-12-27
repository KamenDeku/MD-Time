import { expect, test, type Page } from '@playwright/test';

// Ajustes → «Sugerencias con IA». El servidor de prueba trae un proveedor falso:
// Copilot instalado y Claude sin instalar. El estado de `ia.json` se limpia entre pruebas.
async function resetAi(page: Page): Promise<void> {
  const origin = new URL(test.info().project.use.baseURL!).origin;
  const response = await page.request.put('/api/ai', {
    headers: { Origin: origin },
    data: {
      enabled: false,
      provider: 'claude',
      model: '',
      style_examples: true,
      runner: 'auto',
      wsl_distro: '',
    },
  });
  expect(response.status()).toBe(200);
}

async function openSettings(page: Page): Promise<void> {
  await page.goto('/');
  await page.getByRole('navigation', { name: 'Secciones' }).getByRole('button', { name: 'Ajustes' }).click();
  await expect(page.getByRole('heading', { name: 'Ajustes', level: 1 })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Sugerencias con IA' })).toBeVisible();
}

const aiSection = (page: Page) => page.getByRole('region', { name: 'Sugerencias con IA' });
const putAi = (page: Page) =>
  page.waitForResponse(
    (response) => new URL(response.url()).pathname === '/api/ai' && response.request().method() === 'PUT',
  );

test.describe('Ajustes: sugerencias con IA', () => {
  test.beforeEach(async ({ page }) => {
    await resetAi(page);
  });

  test.afterEach(async ({ page }) => {
    await resetAi(page);
  });

  test('encender, elegir proveedor y recargar conserva la elección', async ({ page }) => {
    await openSettings(page);
    const section = aiSection(page);
    const enabled = section.getByRole('checkbox', { name: 'Activar sugerencias con IA' });
    await expect(enabled).not.toBeChecked();

    await Promise.all([
      page.waitForResponse(
        (response) => new URL(response.url()).pathname === '/api/ai/check' && response.request().method() === 'POST',
      ),
      section.getByRole('button', { name: 'Comprobar', exact: true }).click(),
    ]);

    await expect(section.getByText('Instalado', { exact: true })).toBeVisible();
    await expect(section.getByText('versión 1.0-falso')).toBeVisible();
    const claude = section.getByRole('radio', { name: 'Claude Code' });
    const copilot = section.getByRole('radio', { name: 'GitHub Copilot CLI' });
    await expect(claude).toBeDisabled();
    await expect(copilot).toBeEnabled();

    await Promise.all([putAi(page), enabled.check()]);
    await expect(enabled).toBeChecked();
    await Promise.all([putAi(page), copilot.check()]);
    await expect(copilot).toBeChecked();

    await openSettings(page);
    const again = aiSection(page);
    await expect(again.getByRole('checkbox', { name: 'Activar sugerencias con IA' })).toBeChecked();
    await expect(again.getByRole('radio', { name: 'GitHub Copilot CLI' })).toBeChecked();
    await expect(again.getByRole('radio', { name: 'Claude Code' })).toBeDisabled();
  });

  test('apagar la casilla de muestra de estilo se guarda', async ({ page }) => {
    await openSettings(page);
    const section = aiSection(page);
    const examples = section.getByRole('checkbox', {
      name: 'Mandar hasta 10 nombres de mi biblioteca como ejemplo',
    });
    await expect(examples).toBeChecked();

    await Promise.all([putAi(page), examples.uncheck()]);
    await expect(examples).not.toBeChecked();

    await openSettings(page);
    await expect(
      aiSection(page).getByRole('checkbox', { name: 'Mandar hasta 10 nombres de mi biblioteca como ejemplo' }),
    ).not.toBeChecked();
    const state = await (await page.request.get('/api/ai')).json();
    expect(state.style_examples).toBe(false);
  });

  test('en Windows elige dónde están instaladas y la distro de WSL', async ({ page }) => {
    const state = {
      enabled: false,
      provider: 'claude',
      model: '',
      style_examples: true,
      warning: null as string | null,
      windows: true,
      runner: 'auto',
      wsl_distro: '',
      wsl_distros: [] as string[],
      providers: [
        { id: 'claude', label: 'Claude Code', installed: null as boolean | null, version: '', reason: 'sin comprobar' },
        { id: 'copilot', label: 'GitHub Copilot CLI', installed: null as boolean | null, version: '', reason: 'sin comprobar' },
      ],
    };
    const puts: Array<Record<string, unknown>> = [];
    let checks = 0;
    await page.route('**/api/ai**', async (route) => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (path === '/api/ai' && request.method() === 'GET') {
        return route.fulfill({ json: state });
      }
      if (path === '/api/ai' && request.method() === 'PUT') {
        const body = request.postDataJSON() as Record<string, unknown>;
        puts.push(body);
        Object.assign(state, body);
        return route.fulfill({ json: state });
      }
      if (path === '/api/ai/check' && request.method() === 'POST') {
        checks += 1;
        state.wsl_distros = ['Debian', 'Ubuntu'];
        state.providers = [
          { id: 'claude', label: 'Claude Code', installed: true, version: '2.1.0-falso', reason: '' },
          { id: 'copilot', label: 'GitHub Copilot CLI', installed: false, version: '', reason: 'no encontrado' },
        ];
        return route.fulfill({ json: state });
      }
      return route.continue();
    });

    await openSettings(page);
    const section = aiSection(page);
    await expect(section.getByRole('group', { name: 'Dónde están instaladas' })).toBeVisible();
    await expect(section.getByText('Sin comprobar').first()).toBeVisible();
    // Sin lista de distros, el campo es de texto.
    await expect(section.getByLabel('Distro de WSL')).toHaveAttribute('type', 'text');

    await section.getByRole('button', { name: 'Comprobar', exact: true }).click();
    await expect(section.getByRole('combobox', { name: 'Distro de WSL' })).toBeVisible();
    expect(checks).toBe(1);

    const wsl = section.getByRole('radio', { name: 'WSL (Linux dentro de Windows)' });
    await wsl.check();
    await expect.poll(() => puts).toContainEqual({ runner: 'wsl' });

    await section.getByRole('combobox', { name: 'Distro de WSL' }).selectOption('Debian');
    await expect.poll(() => puts).toContainEqual({ wsl_distro: 'Debian' });

    await openSettings(page);
    const again = aiSection(page);
    await expect(again.getByRole('radio', { name: 'WSL (Linux dentro de Windows)' })).toBeChecked();
    await expect(again.getByRole('combobox', { name: 'Distro de WSL' })).toHaveValue('Debian');
  });
});
