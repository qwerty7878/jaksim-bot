/**
 * 작심삼백일 · 지메일 채용 메일 연동 (Google Apps Script)
 *
 * 1) 디스코드에서 /메일연결 → 받은 코드를 아래 CONNECT_CODE 따옴표 안에 붙여 넣기
 * 2) 위쪽 함수 목록에서 install 선택 → 실행 → 권한 허용
 *    ("확인되지 않은 앱" 경고는 내가 만든 스크립트라 뜨는 것: 고급 → (안전하지 않음)으로 이동)
 * 이후 15분마다 채용 관련 메일만 골라 봇으로 보낸다. 봇은 회사·전형 단계만 노션에 기록하고 본문은 저장하지 않는다.
 * 그만두려면 stop 을 실행하면 된다.
 */
const CONNECT_CODE = '';

// 채용 관련 메일만 고르는 검색식 (지메일 검색창 문법과 같다). 필요하면 회사 채용 사이트 도메인을 추가한다.
const QUERY = [
  'newer_than:2d',
  '-category:promotions',
  '(subject:(지원 OR 접수 OR 서류 OR 전형 OR 면접 OR 합격 OR 결과 OR 코딩테스트 OR 과제 OR 인적성 OR 채용)',
  'OR from:(saramin.co.kr OR jobkorea.co.kr OR wanted.co.kr OR greetinghr.com OR ninehire.com',
  'OR jumpit.co.kr OR programmers.co.kr OR rememberapp.co.kr OR catch.co.kr OR recruiter.co.kr))',
].join(' ');
const LABEL = '작심삼백일';

function run() {
  if (!CONNECT_CODE) throw new Error('CONNECT_CODE를 먼저 넣어 주세요 (/메일연결)');
  const cfg = JSON.parse(Utilities.newBlob(Utilities.base64DecodeWebSafe(CONNECT_CODE)).getDataAsString());
  const props = PropertiesService.getScriptProperties();
  const since = Number(props.getProperty('lastRun') || Date.now() - 2 * 24 * 3600 * 1000) - 5 * 60 * 1000;
  const startedAt = Date.now();

  const threads = GmailApp.search(QUERY, 0, 30);
  const messages = [];
  const touched = [];
  threads.forEach(function (t) {
    t.getMessages().forEach(function (m) {
      if (m.getDate().getTime() < since || messages.length >= 15) return;
      messages.push({
        id: m.getId(), from: m.getFrom(), subject: m.getSubject(),
        date: m.getDate().toISOString(), body: m.getPlainBody().slice(0, 2000),
      });
      touched.push(t);
    });
  });
  if (!messages.length) { props.setProperty('lastRun', String(startedAt)); return; }

  const body = JSON.stringify({ key: cfg.k, messages: messages });
  const sig = Utilities.computeHmacSha256Signature(body, cfg.s)
    .map(function (b) { return ('0' + (b & 0xff).toString(16)).slice(-2); }).join('');
  const res = UrlFetchApp.fetch(cfg.u, {
    method: 'post', contentType: 'application/json', payload: body,
    headers: { 'X-Jaksim-Signature': 'sha256=' + sig }, muteHttpExceptions: true,
  });
  const code = res.getResponseCode();
  if (code >= 200 && code < 300) {
    props.setProperty('lastRun', String(startedAt));
    const label = GmailApp.getUserLabelByName(LABEL) || GmailApp.createLabel(LABEL);
    touched.forEach(function (t) { t.addLabel(label); });  // 보낸 메일 스레드에 표시 (확인용)
    console.log('보낸 메일 ' + messages.length + '개');
  } else {
    console.log('봇 응답 ' + code + ': ' + res.getContentText().slice(0, 200));  // 404면 /메일연결을 다시 하고 코드를 바꾸기
  }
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
