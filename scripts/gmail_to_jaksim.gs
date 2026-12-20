/**
 * 작심삼백일 · 지메일 채용 메일 연동 (Google Apps Script, 읽기 전용)
 *
 * 1) 프로젝트 설정에서 "appsscript.json 매니페스트 파일을 편집기에 표시"를 켜고
 *    scripts/appsscript.json 내용으로 바꾸기 (지메일은 읽기만 요청)
 * 2) 디스코드에서 /메일연결 → 받은 코드를 아래 CONNECT_CODE 따옴표 안에 붙여 넣기
 * 3) 위쪽 함수 목록에서 install 선택 → 실행 → 권한 허용
 *    ("확인되지 않은 앱" 경고는 내가 만든 스크립트라 뜨는 것: 고급 → (안전하지 않음)으로 이동)
 * 이후 15분마다 채용 관련 메일만 골라 봇으로 보낸다. 봇은 회사·전형 단계만 노션에 기록하고 본문은 저장하지 않는다.
 * 같은 메일을 두 번 처리하지 않는 장치는 봇 쪽에 있다. 그만두려면 stop 을 실행하면 된다.
 * 처음 연결할 때 지난 2주 메일까지 넣으려면 backfill 을 한 번 실행한다.
 */
const CONNECT_CODE = '';

// 채용 관련 메일만 고르는 검색식 (지메일 검색창 문법과 같다). 필요하면 회사 채용 사이트 도메인을 추가한다.
const QUERY = [
  'newer_than:2d',
  '(subject:(지원 OR 접수 OR 입사 OR 서류 OR 전형 OR 면접 OR 합격 OR 불합격 OR 결과 OR 코딩테스트 OR 코테 OR 과제',
  'OR 인적성 OR 역량검사 OR AI역량 OR 채용 OR apply OR applying OR application OR applied OR interview OR offer OR assessment)',
  'OR from:(saramin.co.kr OR jobkorea.co.kr OR wanted.co.kr OR greetinghr.com OR ninehire.com OR flex.team',
  'OR jumpit.co.kr OR programmers.co.kr OR rememberapp.co.kr OR catch.co.kr OR recruiter.co.kr OR incruit.com',
  'OR midashri.com OR jobda.im OR lever.co OR greenhouse.io OR myworkday.com OR recruit OR careers))',
].join(' ');

function config() {
  if (!CONNECT_CODE) throw new Error('CONNECT_CODE를 먼저 넣어 주세요 (/메일연결)');
  return JSON.parse(Utilities.newBlob(Utilities.base64DecodeWebSafe(CONNECT_CODE)).getDataAsString());
}

function collect(query, since, limit) {
  const messages = [];
  GmailApp.search(query, 0, 100).forEach(function (t) {
    t.getMessages().forEach(function (m) {
      if (m.getDate().getTime() < since) return;
      messages.push({
        id: m.getId(), from: m.getFrom(), subject: m.getSubject(),
        date: m.getDate().toISOString(), body: m.getPlainBody().slice(0, 2000),
      });
    });
  });
  // 오래된 메일부터 보내야 노션에 지원 -> 서류 합격 -> 면접 순서로 기록된다
  messages.sort(function (a, b) { return a.date < b.date ? -1 : 1; });
  return messages.slice(0, limit);
}

function send(cfg, messages) {
  const body = JSON.stringify({ key: cfg.k, messages: messages });
  // 서명과 전송에 똑같은 UTF-8 바이트를 쓴다 (한글 제목이 있어도 서명이 맞게)
  const bytes = Utilities.newBlob(body).getBytes();
  const keyBytes = Utilities.newBlob(cfg.s).getBytes();
  const sig = Utilities.computeHmacSha256Signature(bytes, keyBytes)
    .map(function (b) { return ('0' + (b & 0xff).toString(16)).slice(-2); }).join('');
  const res = UrlFetchApp.fetch(cfg.u, {
    method: 'post', contentType: 'application/json; charset=utf-8', payload: bytes,
    headers: { 'X-Jaksim-Signature': 'sha256=' + sig }, muteHttpExceptions: true,
  });
  const code = res.getResponseCode();
  if (code < 200 || code >= 300) {
    console.log('봇 응답 ' + code + ': ' + res.getContentText().slice(0, 200));  // 404면 /메일연결을 다시 하고 코드를 바꾸기
  }
  return code >= 200 && code < 300;
}

function run() {
  const cfg = config();
  const props = PropertiesService.getScriptProperties();
  const since = Number(props.getProperty('lastRun') || Date.now() - 2 * 24 * 3600 * 1000) - 5 * 60 * 1000;
  const startedAt = Date.now();
  const messages = collect(QUERY, since, 15);
  if (!messages.length) { props.setProperty('lastRun', String(startedAt)); console.log('새 채용 메일 없음'); return; }
  if (send(cfg, messages)) {
    props.setProperty('lastRun', String(startedAt));
    console.log('보낸 메일 ' + messages.length + '개');
  }
}

/**
 * 처음 한 번만: 지난 DAYS일 동안의 채용 메일을 보낸다.
 * AI에 요청이 몰리지 않게 10통씩 60초 간격으로, 한 번에 최대 40통(봇의 하루 메일 분류 한도)까지.
 * 메일이 더 많으면 다음 날 backfill을 한 번 더 실행하면 이어서 처리된다 (이미 처리한 메일은 봇이 건너뛴다).
 */
function backfill() {
  const DAYS = 14, BATCH = 10, MAX = 40;
  const cfg = config();
  const props = PropertiesService.getScriptProperties();
  // 어디까지 보냈는지 기억해서, 다음 날 다시 실행하면 그 뒤부터 이어서 보낸다
  const cursor = props.getProperty('backfillCursor');
  const since = Math.max(Date.now() - DAYS * 24 * 3600 * 1000, cursor ? new Date(cursor).getTime() + 1 : 0);
  const all = collect(QUERY.replace('newer_than:2d', 'newer_than:' + DAYS + 'd'), since, 500);
  const messages = all.slice(0, MAX);
  console.log('보낼 채용 관련 메일 ' + all.length + '개 중 이번에 ' + messages.length + '개');
  for (let i = 0; i < messages.length; i += BATCH) {
    if (i > 0) Utilities.sleep(60 * 1000);
    const batch = messages.slice(i, i + BATCH);
    if (!send(cfg, batch)) return;
    props.setProperty('backfillCursor', batch[batch.length - 1].date);
    console.log((i + 1) + '~' + Math.min(i + BATCH, messages.length) + '번째 보냄');
  }
  console.log(all.length > MAX ? '오늘 몫 완료: 나머지는 내일 backfill을 한 번 더 실행하세요'
                               : '완료: 2~3분 뒤 노션 지원 현황을 확인하세요');
}

function install() {
  stop();
  ScriptApp.newTrigger('run').timeBased().everyMinutes(15).create();
  run();
  console.log('설치 완료: 15분마다 실행돼요');
}

function stop() {
  ScriptApp.getProjectTriggers().forEach(function (t) { ScriptApp.deleteTrigger(t); });
}
