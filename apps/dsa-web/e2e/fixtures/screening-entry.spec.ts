import { expect, test } from '@playwright/test';

for (const state of ['disabled', 'error', 'unavailable'] as const) {
  test(`screening entry remains discoverable: ${state}`, async ({ page }, testInfo) => {
    test.setTimeout(60000);
    let failed = state === 'error';
    const writes: string[] = [];
    await page.route('**/api/**', async (route) => {
      const { pathname } = new URL(route.request().url());
      if (!pathname.startsWith('/api/')) return route.continue();
      if (route.request().method() !== 'GET') writes.push(pathname);
      if (pathname.endsWith('/auth/status')) {
        return route.fulfill({ json: { authEnabled: false, loggedIn: true, setupState: 'no_password' } });
      }
      if (pathname.endsWith('/screening/status')) {
        if (failed) return route.fulfill({ status: 503, json: { detail: 'Fixture status unavailable' } });
        return route.fulfill({ json: { enabled: state === 'unavailable', available: state !== 'unavailable' } });
      }
      if (pathname.endsWith('/data/overview')) {
        return route.fulfill({ json: { providers: [], datasets: [], priorities: [], warnings: [] } });
      }
      return route.fulfill({ json: { items: [], total: 0 } });
    });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/data');
    const nav = page.getByRole('complementary', { name: '桌面侧边导航' });
    const statusReady = page.waitForResponse(response =>
      new URL(response.url()).pathname.endsWith('/screening/status'), { timeout: 20000 });
    await nav.getByRole('link', { name: '选股', exact: true }).click();
    await expect(page).toHaveURL(/\/screening$/);
    await statusReady;
    const runButton = page.getByRole('button', { name: /运行选股/ });
    await expect(runButton).toBeVisible({ timeout: 20000 });
    await expect(runButton).toBeDisabled();
    if (state === 'disabled') {
      await expect(page.getByRole('button', { name: '开启选股', exact: true })).toBeVisible();
    } else {
      await expect(page.getByRole('button', { name: '开启选股', exact: true })).toHaveCount(0);
      await expect(page.getByText(state === 'error' ? '选股状态加载失败' : '选股功能不可用', { exact: true }).first()).toBeVisible();
      await expect(page.getByText('选股未开启', { exact: true })).toHaveCount(0);
    }
    for (const [name, width, height] of [['desktop', 1440, 900], ['mobile', 390, 844]] as const) {
      await page.setViewportSize({ width, height });
      const screenshot = testInfo.outputPath(`screening-entry-${state}-${name}.png`);
      await page.screenshot({ path: screenshot, animations: 'disabled' });
      await testInfo.attach(`${state}-${name}`, { path: screenshot, contentType: 'image/png' });
    }
    if (state === 'error') {
      failed = false;
      await page.getByRole('button', { name: '重试', exact: true }).click();
      await expect(page.getByRole('button', { name: '开启选股', exact: true })).toBeVisible();
      await expect(page.getByText('选股状态加载失败', { exact: true })).toHaveCount(0);
    }
    expect(writes).toEqual([]);
  });
}

for (const language of ['zh', 'en'] as const) {
  test(`screening settings explain the persistent entry: ${language}`, async ({ page }, testInfo) => {
    await page.addInitScript((value) => localStorage.setItem('dsa.uiLanguage', value), language);
    await page.route('**/api/**', async (route) => {
      const { pathname } = new URL(route.request().url());
      if (!pathname.startsWith('/api/')) return route.continue();
      if (pathname.endsWith('/auth/status')) {
        return route.fulfill({ json: { authEnabled: false, loggedIn: true, setupState: 'no_password' } });
      }
      if (pathname === '/api/v1/system/config') {
        return route.fulfill({ json: { configVersion: 'fixture', maskToken: '******', items: [{
          key: 'SCREENING_ENABLED', value: 'false', rawValueExists: true, isMasked: false,
          schema: { key: 'SCREENING_ENABLED', title: '选股', category: 'base', dataType: 'boolean',
            uiControl: 'switch', isSensitive: false, isRequired: false, isEditable: true,
            options: [], validation: {}, displayOrder: 1 },
        }] } });
      }
      if (pathname.endsWith('/setup/status')) return route.fulfill({ json: { checks: [], readyForSmoke: false } });
      return route.fulfill({ json: { enabled: false, available: true, items: [], total: 0 } });
    });
    await page.setViewportSize({ width: 1440, height: 1000 });
    const configReady = page.waitForResponse(response =>
      new URL(response.url()).pathname === '/api/v1/system/config' &&
      response.request().method() === 'GET' && response.ok(),
      { timeout: 15000 });
    await page.goto('/settings');
    await configReady;
    const summary = page.getByText(language === 'zh'
      ? '开启后可运行选股策略，候选可继续进入单股分析；关闭时仍可从导航进入并查看开启提示。'
      : 'Enable screening strategies and continue to single-stock analysis from candidates. When disabled, the navigation entry still opens the setup prompt.', { exact: true });
    await expect(summary).toBeVisible({ timeout: 15000 });
    await summary.scrollIntoViewIfNeeded();
    const screenshot = testInfo.outputPath(`screening-settings-${language}.png`);
    await page.screenshot({ path: screenshot, animations: 'disabled' });
    await testInfo.attach(`settings-${language}`, { path: screenshot, contentType: 'image/png' });
  });
}


for (const language of ['zh', 'en'] as const) {
  test(`market section navigation preserves distinct engines: ${language}`, async ({ page }) => {
    await page.addInitScript(value => localStorage.setItem('dsa.uiLanguage', value), language);
    const writes: string[] = [];
    await page.route('**/api/**', async route => {
      const { pathname } = new URL(route.request().url());
      if (!pathname.startsWith('/api/')) return route.continue();
      if (route.request().method() !== 'GET') writes.push(pathname);
      if (pathname.endsWith('/auth/status')) return route.fulfill({json:{authEnabled:false,loggedIn:true,setupState:'no_password'}});
      if (pathname.endsWith('/screening/status')) return route.fulfill({json:{enabled:true,available:false}});
      if (pathname.endsWith('/pilot/history')) return route.fulfill({json:[]});
      return route.fulfill({json:{items:[],total:0}});
    });
    await page.setViewportSize({width:820,height:1180});
    await page.goto('/screening');
    const nav=page.getByRole('navigation',{name:language==='en'?'Screening sections':'選股功能導航'});
    await expect(nav.getByRole('link')).toHaveCount(3);
    for (const [id,name] of [
      ['screening-hk-us',language==='en'?'HK / US short-term screening':'港股／美股短線選股'],
      ['screening-research',language==='en'?'Research and backtests':'投資研究及回測'],
      ['screening-cn',language==='en'?'Original A-share screening':'原有 A 股策略選股'],
    ]) {
      await expect(page.locator('#'+id)).toHaveCount(1);
      await nav.getByRole('link',{name,exact:true}).click();
      await expect(page).toHaveURL(new RegExp('#'+id+'$'));
    }
    await page.locator('#screening-cn').getByRole('link',{name:language==='en'?'Go to HK / US screening':'前往港股／美股選股'}).click();
    await expect(page).toHaveURL(/#screening-hk-us$/);
    await page.setViewportSize({width:1180,height:820});
    await expect(nav.getByRole('link')).toHaveCount(3);
    expect(writes).toEqual([]);
  });
}
