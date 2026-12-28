'use strict';

/** 条件付き書き込みで漢字・パズルのコース別スナップショットを保存する。 */
function createKanjiSync(course) {
  const localHost = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
  const requestedId = new URLSearchParams(location.search).get('firebase-test');
  const testId = localHost && /^cx-[a-z0-9-]{3,60}$/.test(requestedId ?? '') ? requestedId : null;
  const coursePath = course === 'puzzle' ? 'puzzle' : `kanji/${course}`;
  const productionPage = `/ao-learning-quest/vocab/grade3-promotion-2027/${coursePath}/`;
  const production = location.origin === 'https://sayurihabuka.github.io' &&
    (location.pathname === productionPage || location.pathname === `${productionPage}index.html`);
  const supported = ['basic', 'challenge', 'puzzle'].includes(course);

  if (!supported || (!testId && !production)) {
    return { testId: null, load: () => null, save() {} };
  }

  const db = 'https://hahuka-tools-default-rtdb.firebaseio.com/ao-learning-quest/grade3-promotion-2027';
  const testPath = course === 'puzzle' ? `puzzle_test_local/${testId}` : `kanji_test_local/${course}/${testId}`;
  const path = testId ? testPath : coursePath;
  const url = `${db}/${path}.json`;
  const status = document.getElementById('kanji-sync-status');

  let etag = null;
  let pending = Promise.resolve();
  let revision = 0;

  function show(message, error = false) {
    status.textContent = `${testId ? 'Firebaseテスト' : '学習記録の同期'}：${message}`;
    status.hidden = !testId && !error;
  }

  function responseTag(response) {
    const tag = response.headers.get('ETag');
    if (!tag) throw new Error('同期の更新番号を確認できませんでした。');
    return tag;
  }

  async function load() {
    show('読み込み中…');
    try {
      const response = await fetch(url, {
        headers: { 'X-Firebase-ETag': 'true' },
        signal: AbortSignal.timeout(8000),
        cache: 'no-store',
      });
      if (!response.ok) throw new Error(`読み込めませんでした（HTTP ${response.status}）。`);
      const stored = await response.json();
      const snapshot = stored === null ? null : JSON.parse(stored);
      if (stored !== null && (typeof stored !== 'string' || !snapshot?.progress || !('session' in snapshot))) {
        throw new Error('保存データの形式を確認できませんでした。');
      }
      etag = responseTag(response);
      show('同期済み');
      return snapshot;
    } catch (error) {
      show(`${error.message} このブラウザの記録を表示しています。`, true);
      return null;
    }
  }

  function save(state) {
    if (!etag) return pending;

    // 文字列で保存して、空の配列・採点欄・未入力状態もそのまま復元する。
    const body = JSON.stringify(JSON.stringify(state));
    const requestedRevision = ++revision;
    show('保存中…');
    pending = pending.then(async () => {
      if (!etag || requestedRevision !== revision) return;
      try {
        const response = await fetch(url, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json', 'If-Match': etag, 'X-Firebase-ETag': 'true' },
          signal: AbortSignal.timeout(8000),
          body,
        });
        if (response.status === 412) throw new Error('別のウィンドウで更新されました。最新の記録を開くには再読み込みしてください。');
        if (!response.ok) throw new Error(`保存できませんでした（HTTP ${response.status}）。`);
        etag = responseTag(response);
        if (requestedRevision === revision) show('同期済み');
      } catch (error) {
        etag = null;
        show(`${error.message} 今回の操作はこのブラウザに残っています。`, true);
      }
    });
    return pending;
  }

  return { testId, load, save };
}
