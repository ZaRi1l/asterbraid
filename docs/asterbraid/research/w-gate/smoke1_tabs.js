// W-CLOSE 브라우저 smoke 1: 로그인 상태, 9개 탭, 쿠키·저장소 검사. __LOGIN_URL__은 실행 때 바뀐다.
async page => {
  const out = { steps: [] };
  const ok = (name, pass, detail) => out.steps.push({ name, pass: !!pass, detail: String(detail === undefined ? '' : detail).slice(0, 300) });
  const url = page.url();
  ok('일회용 주소로 로그인 뒤 주소에 토큰이 남지 않음', /^http:\/\/127\.0\.0\.1:\d+\/$/.test(url), url.replace(/:\d+\//, ':<포트>/'));
  const tabs = await page.$$eval('[data-tab]', els => els.map(e => e.getAttribute('data-tab')));
  ok('탭 9개, 순서', JSON.stringify(tabs) === JSON.stringify(['overview','tasks','agents','decisions','git','activity','commands','backlog','models']), tabs.join(','));
  const names = { overview: '현황', tasks: '작업', agents: '에이전트', decisions: '승인·결정', git: '통합·지표', activity: '활동', commands: '명령', backlog: '남은 일', models: '모델' };
  for (const t of tabs) {
    await page.click('[data-tab=' + t + ']');
    await page.waitForTimeout(1300);
    const sel = await page.getAttribute('[data-tab=' + t + ']', 'aria-selected');
    const label = await page.innerText('[data-tab=' + t + '] .tab-label');
    const body = (await page.innerText('#body')).trim();
    ok('탭 ' + t + ' 열림·라벨·본문', sel === 'true' && label === names[t] && body.length > 10, 'aria-selected=' + sel + ' label=' + label + ' 본문 ' + body.length + '자');
  }
  await page.keyboard.press('1'); await page.waitForTimeout(500);
  ok('숫자 단축키 1 → 현황', (await page.getAttribute('[data-tab=overview]', 'aria-selected')) === 'true');
  await page.click('[data-tab=agents]'); await page.waitForTimeout(800);
  const ag = await page.innerText('#body');
  ok('에이전트 탭: 미지원 안내 + 실행 소유자(legacy) 표시', ag.includes('미지원') && ag.includes('실행 소유자') && ag.includes('Claude Code(legacy)'), ag.slice(0, 80).replace(/\n/g, ' / '));
  await page.click('[data-tab=models]'); await page.waitForTimeout(800);
  const md = await page.innerText('#body');
  ok('모델 탭: 모델 6역할 + effort 미지원(적용 확인 안 됨) 표시', ['implementer','verifier','architect','researcher','designer','Explore'].every(r => md.includes(r)) && md.includes('적용 확인 안 됨'), '');
  const cookies = (await page.context().cookies()).filter(c => c.name.startsWith('ab_web_'));
  const c = cookies[0] || {};
  ok('쿠키: HttpOnly, SameSite=Strict, 세션 쿠키(만료 없음)', cookies.length === 1 && c.httpOnly === true && c.sameSite === 'Strict' && c.expires === -1, 'name=' + c.name + ' httpOnly=' + c.httpOnly + ' sameSite=' + c.sameSite + ' expires=' + c.expires);
  const dc = await page.evaluate(() => document.cookie);
  ok('JS가 쿠키를 읽을 수 없음(document.cookie에 없음)', !dc.includes('ab_web_'), dc ? 'document.cookie 길이 ' + dc.length : '빈 값');
  const ls = await page.evaluate(() => Object.entries(localStorage).map(([k, v]) => [k, String(v)]));
  const leak = ls.some(([k, v]) => /csrf|token|session|cookie/i.test(k) || (c.value && v.includes(c.value)));
  ok('localStorage에 CSRF·쿠키·토큰 없음', !leak, 'keys=' + ls.map(([k]) => k).join(','));
  const r2 = await page.goto('__LOGIN_URL__');
  ok('같은 일회용 주소를 다시 열면 거부(403)', r2.status() === 403, 'status=' + r2.status());
  await page.goto(url); await page.waitForTimeout(1500);
  ok('쿠키 유지: 다시 열어도 화면이 뜸(로그인 상태)', (await page.$$('[data-tab]')).length === 9, await page.title());
  return JSON.stringify(out);
}
