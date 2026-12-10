// W-CLOSE 브라우저 smoke 3: 미리보기 샌드박스(CSP sandbox) 문서가 관제 API에 쿠키를 싣지 못하는지.
async page => {
  const out = { steps: [] };
  const ctx = page.context();
  await page.click('[data-tab=commands]'); await page.waitForTimeout(1000);
  const reqs = [];
  ctx.on('request', async r => {
    if (/\/api\/session|\/previews\//.test(r.url())) {
      let h = {}; try { h = await r.allHeaders(); } catch (e) {}
      reqs.push({ inPreview: /\/previews\//.test(r.frame().url()), url: r.url().replace(/\/previews\/[0-9a-f]{32}\//, '/previews/<키>/').replace(/:\d+\//, ':<포트>/'), nav: r.isNavigationRequest(), hasCookie: !!h.cookie, origin: h.origin || null, fetchSite: h['sec-fetch-site'] || null });
    }
  });
  const [pop] = await Promise.all([ctx.waitForEvent('page', { timeout: 10000 }), page.getByRole('button', { name: '미리보기 대시보드 열기' }).first().click()]);
  await pop.waitForURL(/\/previews\//, { timeout: 10000 }); await pop.waitForLoadState('load'); await pop.waitForTimeout(800);
  const popUrl = pop.url();
  out.steps.push({ name: '대시보드가 새 탭(/previews/<키>/index.html)으로 열림', pass: /\/previews\/[0-9a-f]{32}\/index\.html$/.test(popUrl), detail: popUrl.replace(/[0-9a-f]{32}/, '<키>').replace(/:\d+\//, ':<포트>/') });
  const base = popUrl.replace(/index\.html$/, '');
  await pop.goto(base + 'T-APR/v1.html'); await pop.waitForTimeout(1500);
  const title = await pop.title();
  out.steps.push({ name: '미리보기 문서 열림 + 스크립트 실행됨(title이 api:…로 바뀜)', pass: /^api:/.test(title), detail: 'title=' + title });
  out.steps.push({ name: '샌드박스 문서의 관제 API fetch가 성공(200)하지 못함', pass: title !== 'api:200', detail: 'title=' + title });
  const apiReqs = reqs.filter(r => /\/api\/session/.test(r.url) && r.inPreview);
  const ctrlReqs = reqs.filter(r => /\/api\/session/.test(r.url) && !r.inPreview);
  out.steps.push({ name: '대조: 관제 화면 자신의 /api/session 요청(' + ctrlReqs.length + '건)에는 쿠키가 실림', pass: ctrlReqs.length > 0 && ctrlReqs.every(r => r.hasCookie), detail: '' });
  out.steps.push({ name: '미리보기 문서가 보낸 /api/session 요청에 쿠키 없음(요청 ' + apiReqs.length + '건)', pass: apiReqs.every(r => !r.hasCookie), detail: JSON.stringify(apiReqs) });
  out.steps.push({ name: '참고: 미리보기 이동 요청 헤더', pass: true, detail: JSON.stringify(reqs.filter(r => r.nav)) });
  const op = await pop.evaluate(() => String(window.opener));
  out.steps.push({ name: 'window.opener === null(열어 준 관제 창에 못 닿음)', pass: op === 'null', detail: op });
  await pop.close();
  return JSON.stringify(out);
}
