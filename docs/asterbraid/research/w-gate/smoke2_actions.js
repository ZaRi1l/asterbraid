// W-CLOSE 브라우저 smoke 2: 행동(승인·수정 요청 2단계·결정 답·의견 2단계·일시 중지/재개·위임 2단계·모델 적용).
async page => {
  const out = { steps: [] };
  try {
  const rec = async (name) => { await page.waitForTimeout(1500); out.steps.push({ name, result: (await page.innerText('#result')).trim().slice(0, 200) }); };
  const gone = async (txt) => { await page.waitForFunction(t => !document.querySelector('#body').innerText.includes(t), txt, { timeout: 8000 }); };
  const tab = async (t) => { await page.click('[data-tab=' + t + ']'); await page.waitForTimeout(1200); };
  await tab('decisions');
  await page.getByRole('button', { name: '승인 v1' }).first().click(); await rec('승인 T-APR v1(한 번 클릭)'); await gone('미리보기 작업 T-APR');
  await page.getByRole('button', { name: 'v1 수정 요청' }).last().click(); await page.waitForTimeout(500);
  out.steps.push({ name: '수정 요청 1단계: 입력창이 뜸', result: String(await page.locator('#body input:visible, #body textarea:visible').count()) + '개 입력창' });
  await page.locator('#body input:visible, #body textarea:visible').first().fill('제목을 크게 해 주세요'); await page.keyboard.press('Enter'); await page.waitForTimeout(500);
  const before = (await page.innerText('#result')).trim();
  out.steps.push({ name: '수정 요청 2단계: 확인 버튼 표시(아직 기록 전)', result: (await page.getByRole('button', { name: '수정 요청 보내기' }).count()) + '개, result=' + before });
  await page.getByRole('button', { name: '수정 요청 보내기' }).click(); await rec('수정 요청 보냄 T-REV'); await gone('미리보기 작업 T-REV');
  await page.getByRole('button', { name: 'B 선택' }).first().click(); await rec('결정 D1 → B(한 번 클릭)'); await gone('고르기');
  await page.getByRole('button', { name: '다른 안·의견' }).first().click(); await page.waitForTimeout(500);
  await page.locator('#body input:visible, #body textarea:visible').first().fill('다른 안도 보고 싶다'); await page.keyboard.press('Enter'); await page.waitForTimeout(500);
  const visibleBtns = await page.$$eval('#body button:visible', els => els.map(e => e.innerText.trim()));
  const confirm = visibleBtns.find(t => /남기기|보내기/.test(t) && !/수정 요청/.test(t));
  out.steps.push({ name: '의견 2단계: 확인 버튼 표시', result: String(confirm) });
  if (confirm) { await page.getByRole('button', { name: confirm }).click(); await rec('결정 의견 남김 D2'); }
  await tab('commands');
  await page.getByRole('button', { name: '새 배정 일시 중지' }).click(); await rec('일시 중지');
  const hdr = (await page.innerText('#head')).replace(/\n/g, ' / ');
  out.steps.push({ name: '일시 중지가 머리말에 보임', result: hdr.includes('일시 중지') ? '보임' : '안 보임: ' + hdr.slice(0, 120) });
  await page.getByRole('button', { name: /재개/ }).first().click(); await rec('재개');
  await page.locator('#body select').first().selectOption({ label: '자리 비움' }); await page.waitForTimeout(400);
  const applyBtns = await page.$$eval('#body button:visible', els => els.map(e => e.innerText.trim()).filter(t => /^적용/.test(t)));
  out.steps.push({ name: '결정 위임 2단계: 고른 뒤 적용 버튼이 나옴', result: applyBtns.join(' | ') });
  if (applyBtns.length) { await page.getByRole('button', { name: applyBtns[0] }).click(); await rec('결정 위임 적용(자리 비움)'); }
  await page.getByRole('button', { name: '끔', exact: true }).click(); await rec('설계 검토 → 끔');
  await page.getByRole('button', { name: '+' }).first().click(); await rec('조사 한도 +1');
  await tab('tasks');
  out.steps.push({ name: '작업 탭: 펼치기 전에는 행동 버튼 없음', result: String(await page.locator('#body button', { hasText: /보류 해제|▲|▼/ }).count()) + '개' });
  await page.locator('#body').getByText('T-BLK', { exact: true }).first().click(); await page.waitForTimeout(600);
  const unb = await page.getByRole('button', { name: '보류 해제' }).count();
  out.steps.push({ name: '작업 T-BLK 펼침: 보류 해제 버튼 표시', result: unb + '개' });
  if (unb) { await page.getByRole('button', { name: '보류 해제' }).first().click(); await rec('보류 해제 T-BLK'); }
  await page.locator('#body').getByText('T-PRIO', { exact: true }).first().click(); await page.waitForTimeout(600);
  const up = await page.$$eval('#body button:visible', els => els.map(e => e.innerText.trim()).filter(t => /▲|▼/.test(t)));
  out.steps.push({ name: '작업 T-PRIO 펼침: 우선순위 ▲▼ 버튼', result: up.join(' ') });
  if (up.length) { await page.getByRole('button', { name: up[0] }).first().click(); await rec('우선순위 ' + up[0]); }
  await tab('models');
  await page.getByRole('button', { name: '절약' }).click(); await page.waitForTimeout(600);
  const mtxt = await page.innerText('#body');
  out.steps.push({ name: '모델 1단계: 선택은 미적용 표시', result: mtxt.includes('미적용') ? '미적용 표시됨' : mtxt.slice(0, 120).replace(/\n/g, ' / ') });
  await page.getByRole('button', { name: /모델 설정 적용/ }).click(); await rec('모델 설정 적용');
  } catch (e) { out.steps.push({ name: '중단: 마지막 성공 단계 뒤에서 예외', pass: false, detail: String(e.message).split('\n')[0].slice(0, 200) + ' | 화면 버튼: ' + (await page.$$eval('#body button:visible, #body input:visible', els => els.map(x => (x.innerText || x.placeholder || '').trim())).catch(() => [])).join('|').slice(0, 300) }); }
  return JSON.stringify(out);
}
