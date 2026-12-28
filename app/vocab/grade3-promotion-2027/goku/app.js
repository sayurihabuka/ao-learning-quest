'use strict';

const databaseUrl = 'https://hahuka-tools-default-rtdb.firebaseio.com';
const questPath = 'ao-learning-quest/grade3-promotion-2027';
const productionOrigin = 'https://sayurihabuka.github.io';
const productionPage = '/ao-learning-quest/vocab/grade3-promotion-2027/goku/';
const isProduction = location.origin === productionOrigin &&
  (location.pathname === productionPage || location.pathname === `${productionPage}index.html`);

// ローカルの試行は本番と別のパス・ブラウザストレージを使用する。
const syncTest = new URLSearchParams(location.search).get('firebase-test');
const isLoopback = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
const testId = isLoopback && /^cx-[a-z0-9-]{3,60}$/.test(syncTest ?? '') ? syncTest : null;
const TOTAL_NORMAL = testId ? 5 : 40;
const syncPath = testId ? `${questPath}/goku_test_local/${testId}` : (isProduction ? `${questPath}/goku` : null);
const syncUrl = syncPath ? `${databaseUrl}/${syncPath}.json` : null;
const storagePrefix = testId ? `ao_grade3_2027_goku_test_${testId}` : 'ao_grade3_2027_goku';
const KEY_SESSION = `${storagePrefix}_session_v1`;
const KEY_PROGRESS = `${storagePrefix}_progress_v1`;
const KEY_GOAL_SHOWN = `${storagePrefix}_goal_shown_v1`;
const LEGACY_QUESTION_COUNT = 222;
const QUESTION_COUNT = 246;
const MATERIAL_PICKER_ENABLED = false;

let syncETag = null;
let syncWrites = Promise.resolve();

function showSyncStatus(message) {
  const status = document.getElementById('sync-status');
  status.hidden = !testId && ['読み込み中…', '保存中…', '同期済み'].includes(message);
  status.textContent = `${testId ? 'Firebaseテスト' : '学習記録の同期'}：${message}`;
}

// 進捗とセッションを一緒に書き込み、別端末の更新があれば上書きしない。
function queueSync() {
  if (!syncETag) return;
  // Realtime Database が空の配列やオブジェクトを省略しないよう、スナップショットを文字列で保持する。
  const goalShownCount = getGoalShownCount();
  const snapshot = JSON.stringify({ progress, session, goalShown: goalShownCount > 0, goalShownCount });
  const body = JSON.stringify(snapshot);
  showSyncStatus('保存中…');
  syncWrites = syncWrites.then(async () => {
    if (!syncETag) return;
    try {
      const response = await fetch(syncUrl, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', 'If-Match': syncETag, 'X-Firebase-ETag': 'true' },
        body,
        signal: AbortSignal.timeout(8000)
      });
      if (response.status === 412) throw new Error('別端末で更新されました。再読み込みしてください。');
      if (!response.ok) throw new Error(`保存できませんでした（HTTP ${response.status}）。`);
      syncETag = response.headers.get('ETag');
      if (!syncETag) throw new Error('更新確認ができませんでした。');
      showSyncStatus('同期済み');
    } catch (error) {
      syncETag = null;
      showSyncStatus(error.message);
    }
  });
}

async function readSync() {
  showSyncStatus('読み込み中…');
  try {
    const response = await fetch(syncUrl, {
      headers: { 'X-Firebase-ETag': 'true' },
      signal: AbortSignal.timeout(8000)
    });
    if (!response.ok) throw new Error(`読み込めませんでした（HTTP ${response.status}）。`);
    const storedSnapshot = await response.json();
    if (storedSnapshot !== null && typeof storedSnapshot !== 'string') {
      throw new Error('保存データの形式を確認できませんでした。');
    }
    const remote = storedSnapshot === null ? null : JSON.parse(storedSnapshot);
    const etag = response.headers.get('ETag');
    if (!etag) throw new Error('更新確認ができませんでした。');
    localStorage.setItem(KEY_PROGRESS, JSON.stringify(remote?.progress ?? {}));
    localStorage.setItem(KEY_SESSION, JSON.stringify(remote?.session ?? null));
    const goalShownCount = remote?.goalShownCount ?? (remote?.goalShown === true ? LEGACY_QUESTION_COUNT : 0);
    localStorage.setItem(KEY_GOAL_SHOWN, String(goalShownCount));
    syncETag = etag;
    showSyncStatus('同期済み');
  } catch (error) {
    showSyncStatus(error.message);
  }
}

// ============================================================
// アプリ状態
// ============================================================
let eligibleQuestions = []; // 出題可能な問題
let questionMap     = {};   // id -> question（高速参照用）
let session         = null; // 当日セッション
let progress        = {};   // 正式進捗
let masteryGoal     = 0;    // コンプリートに必要な「なかまになった」問題数

// ============================================================
// 日時ユーティリティ（日本時間基準）
// ============================================================

/** 指定タイムスタンプ(ms)の学習日 YYYY-MM-DD（JST）を返す */
function toStudyDateStr(ms) {
  // ms は UTC epoch なので、端末のタイムゾーン設定に関係なく常に +9時間で正しいJST日付になる
  return new Date(ms + 9 * 3600 * 1000).toISOString().slice(0, 10);
}

/** 今日の学習日 YYYY-MM-DD（JST） */
function getStudyDate() {
  return toStudyDateStr(Date.now());
}

// ============================================================
// 問題分類
// ============================================================

/** Fisher–Yates で配列のコピーをシャッフルする。 */
function shuffleArray(arr) {
  const a = [...arr];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

/**
 * 問題の選択肢をシャッフルし、新しい answerIndex とともに返す。
 * 元の choices 配列は破壊しない。
 */
function makeShuffledEntry(q) {
  const order = shuffleArray(q.choices.map((_, index) => index));
  return { choices: order.map(index => q.choices[index]), answerIndex: order.indexOf(q.answerIndex) };
}

// ============================================================
// 正式進捗（Formal Progress）— localStorage 保存
// ============================================================
function loadProgress() {
  try {
    const raw = localStorage.getItem(KEY_PROGRESS);
    return raw ? JSON.parse(raw) : {};
  } catch {
    console.warn('[ao] 進捗データが壊れています。リセットします。');
    return {};
  }
}

function saveProgress() {
  localStorage.setItem(KEY_PROGRESS, JSON.stringify(progress));
}

function getOrCreateProgressItem(id) {
  if (!progress[id]) {
    progress[id] = {
      mark: null,
      correctCount: 0,
      wrongCount: 0,
      unsureCount: 0,
      firstAnsweredAt: null,
      lastAnsweredAt: null,
      understood: false,    // 「なかまになった」＝完了
      roundsFailed: 0,      // 何回のラウンドで理解できなかったか（0=未着手/初回対象）
      completedRound: null  // 完了した時点のroundsFailedの値（何ラウンド目で完了したか）
    };
  }
  return progress[id];
}

/**
 * 通常40問の判定結果を正式進捗に反映する。
 * 同日やり直しからは呼び出さない。
 */
function applyNormalResult(id, mark, applicationKey) {
  const p   = getOrCreateProgressItem(id);
  const now = Date.now();

  // 冪等性チェック: 同じ applicationKey がすでに適用済みならスキップ
  if (applicationKey) {
    if (!p.appliedKeys) p.appliedKeys = {};
    if (p.appliedKeys[applicationKey]) return;
  }

  if (!p.firstAnsweredAt) p.firstAnsweredAt = now;
  p.lastAnsweredAt = now;
  p.mark = mark;

  if (mark === 'circle') {
    // 迷いなく正解 → その場で完了。何ラウンド目で完了したかを記録する
    p.correctCount++;
    p.understood = true;
    p.completedRound = p.roundsFailed;

  } else if (mark === 'triangle') {
    // 正解だが「ちょっとあやしい」→ 完了にはせず、次のラウンドへ
    p.unsureCount++;
    p.roundsFailed++;
    p.understood = false;

  } else if (mark === 'cross') {
    p.wrongCount++;
    p.roundsFailed++;
    p.understood = false;
  }

  // 適用済みとして記録してから保存
  if (applicationKey) {
    p.appliedKeys[applicationKey] = true;
  }
  saveProgress();
}

// ============================================================
// セッション管理
// ============================================================
function loadSessionFromStorage() {
  try {
    const raw = localStorage.getItem(KEY_SESSION);
    return raw ? JSON.parse(raw) : null;
  } catch {
    console.warn('[ao] セッションデータが壊れています。リセットします。');
    return null;
  }
}

function saveSession() {
  session.updatedAt = Date.now(); // 端末間でどちらが新しいか比較するための時刻
  localStorage.setItem(KEY_SESSION, JSON.stringify(session));
  queueSync();
}

/**
 * 当日の出題を選ぶ。
 * 「未着手（ラウンド0）→ まだ理解していない・ラウンド1 → ラウンド2…」の順に、
 * 一番早い段階の問題だけをまとめて出す（前の段階を出し切るまで次の段階には手をつけない）。
 */
/** 今日出題する対象となる問題の集合を返す（未完了のうち一番早い段階だけ） */
function getCurrentTier(materialNo = '') {
  const pool = materialNo ? eligibleQuestions.filter(q => q.id.startsWith(`${materialNo}-`)) : eligibleQuestions;
  const notUnderstood = pool.filter(q => !progress[q.id]?.understood);

  if (notUnderstood.length === 0) {
    // 全問「なかまになった」後のフォールバック: 全問が対象
    return pool;
  }

  const roundOf = q => progress[q.id]?.roundsFailed ?? 0;
  const minRound = Math.min(...notUnderstood.map(roundOf));
  const currentTier = notUnderstood.filter(q => roundOf(q) === minRound);

  const roundLabel = minRound === 0 ? '初回' : `復習${minRound}回目`;
  console.log(`[ao] 現在のラウンド:${roundLabel}（対象${currentTier.length}問）`);

  return currentTier;
}

/** 今日実際に選ばれる問題数（ホーム画面表示用。セッション作成前のプレビュー） */
function getTodayQuestionCount(materialNo = '') {
  return Math.min(TOTAL_NORMAL, getCurrentTier(materialNo).length);
}

function selectDailyQuestions(materialNo) {
  return shuffleArray(getCurrentTier(materialNo)).slice(0, TOTAL_NORMAL);
}

// ============================================================
// 全体進捗・コンプリート判定
// ============================================================

/** 「なかまになった」（understood）問題数を数える */
function countMasteredQuestions() {
  let n = 0;
  for (const q of eligibleQuestions) {
    const p = progress[q.id];
    if (p && p.understood) n++;
  }
  return n;
}

/** これまでに学習した日数（appliedKeysの日付部分から重複なく集計） */
function countStudyDays() {
  const dates = new Set();
  for (const p of Object.values(progress)) {
    if (!p.appliedKeys) continue;
    for (const key of Object.keys(p.appliedKeys)) {
      dates.add(key.split(':')[0]);
    }
  }
  return dates.size;
}

function getGoalShownCount() {
  const stored = localStorage.getItem(KEY_GOAL_SHOWN);
  return stored === 'true' ? LEGACY_QUESTION_COUNT : Number(stored) || 0;
}

/**
 * その日の最終フェーズを決める。
 * 初めて目標（masteryGoal）に到達した回だけ 'goal_achieved' を返す。
 */
function resolveFinalPhase(defaultPhase) {
  if (getGoalShownCount() < masteryGoal && countMasteredQuestions() >= masteryGoal) {
    localStorage.setItem(KEY_GOAL_SHOWN, String(masteryGoal));
    session.goalQuestionCount = masteryGoal;
    session.showCelebration = true;
    return 'goal_achieved';
  }
  return defaultPhase;
}

/** 完了・振り返り画面共通：全体進捗バーのHTML */
function overallProgressHtml() {
  const masteredCount = countMasteredQuestions();
  const percent        = Math.min(100, Math.floor((masteredCount / masteryGoal) * 100));
  const remaining      = Math.max(0, masteryGoal - masteredCount);

  return `
    <div class="overall-progress">
      <div class="overall-progress-title">📊 ぜんたいの学習じょうきょう</div>
      <div class="overall-progress-bar">
        <div class="overall-progress-fill" style="width:${percent}%"></div>
      </div>
      <div class="overall-progress-numbers">
        <span>なかまになった語：${masteredCount}問</span>
        <span>${percent}%</span>
      </div>
      <div class="overall-progress-remaining">${
        remaining > 0 ? `あと ${remaining}問でコンプリート！` : '🎉 コンプリート達成ずみ！'
      }</div>
    </div>`;
}

/** 当日の新規セッションを生成する */
function createNewSession(materialNo) {
  const today    = getStudyDate();
  const selected = selectDailyQuestions(materialNo);
  const ids      = selected.map(q => q.id);

  // 選択肢シャッフルを一度だけ行い保存（リロードで変わらない）
  const shuffledData = {};
  for (const q of selected) {
    shuffledData[q.id] = makeShuffledEntry(q);
  }

  return {
    studyDate: today,
    phase: 'normal',        // 'normal'|'complete'|'retry1'|'retry2'|'review'

    // 通常40問
    questionIds:    ids,
    shuffledData:   shuffledData,
    normalIndex:    0,
    normalResults:  {},     // id -> 'circle'|'triangle'|'cross'
    pendingNormal:  null,   // { id, selectedIndex, isCorrect, mark }

    // 同日やり直し 1周目
    retry1Queue:    [],
    retry1Index:    0,
    retry1Results:  {},     // id -> 'cleared'|'failed'
    pendingRetry1:  null,   // { id, selectedIndex, isCorrect }

    // 同日やり直し 2周目
    retry2Queue:    [],
    retry2Index:    0,
    retry2Results:  {},     // id -> 'cleared'|'failed'
    pendingRetry2:  null,

    // UI表示用（正式進捗とは分離）
    sameDayFinalStatus: {}, // id -> 'cleared_round1'|'cleared_round2'|'retry_tomorrow'

    // 今日の新規定着数（表示用）
    newlyMasteredIds: []
  };
}

// ============================================================
// フェーズ遷移
// ============================================================

/** 通常問題の回答を確定し、次の問題へ進む */
function finishNormalQuestion() {
  if (!session.pendingNormal) return;
  const { id, mark, applicationKey } = session.pendingNormal;

  // 正式進捗に反映（applicationKey による冪等チェックで二重適用を防ぐ）
  const wasUnderstood = progress[id]?.understood;
  applyNormalResult(id, mark, applicationKey);
  if (!wasUnderstood && progress[id]?.understood && !session.newlyMasteredIds.includes(id)) {
    session.newlyMasteredIds.push(id);
  }

  session.normalResults[id] = mark;
  session.pendingNormal = null;
  session.normalIndex++;

  if (session.normalIndex >= session.questionIds.length) {
    // 通常40問完了
    const retryIds = session.questionIds.filter(
      qid => ['triangle', 'cross'].includes(session.normalResults[qid])
    );
    if (retryIds.length === 0) {
      session.phase = resolveFinalPhase('complete');
    } else {
      session.retry1Queue = retryIds;
      session.retry1Index = 0;
      session.phase = 'retry1';
    }
  }
  saveSession();
}

/** 同日やり直し1周目の回答を確定 */
function finishRetry1Question() {
  if (!session.pendingRetry1) return;
  const { id, isCorrect } = session.pendingRetry1;

  session.retry1Results[id] = isCorrect ? 'cleared' : 'failed';
  if (isCorrect) session.sameDayFinalStatus[id] = 'cleared_round1';

  session.pendingRetry1 = null;
  session.retry1Index++;

  if (session.retry1Index >= session.retry1Queue.length) {
    const failed = session.retry1Queue.filter(qid => session.retry1Results[qid] === 'failed');
    if (failed.length === 0) {
      session.phase = resolveFinalPhase('review');
    } else {
      session.retry2Queue = failed;
      session.retry2Index = 0;
      session.phase = 'retry2';
    }
  }
  saveSession();
}

/** 同日やり直し2周目の回答を確定 */
function finishRetry2Question() {
  if (!session.pendingRetry2) return;
  const { id, isCorrect } = session.pendingRetry2;

  session.retry2Results[id] = isCorrect ? 'cleared' : 'failed';
  session.sameDayFinalStatus[id] = isCorrect ? 'cleared_round2' : 'retry_tomorrow';

  session.pendingRetry2 = null;
  session.retry2Index++;

  if (session.retry2Index >= session.retry2Queue.length) {
    // 2周目でも未処理のものを念のため補完
    session.retry1Queue.forEach(qid => {
      if (!session.sameDayFinalStatus[qid]) {
        session.sameDayFinalStatus[qid] = 'retry_tomorrow';
      }
    });
    session.phase = resolveFinalPhase('review');
  }
  saveSession();
}

// ============================================================
// HTML ヘルパー
// ============================================================
function esc(str) {
  if (str == null) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/** 確定問題の本文はエスケープし、属性なしの ruby / rt だけを表示する。 */
function rubyHtml(text) {
  return esc(text).replace(/&lt;(\/?(?:ruby|rt))&gt;/g, '<$1>');
}

function explanationHtml(q) {
  return `<div class="result-explanation">
    ${q.meaning ? `<p><strong>語句の意味</strong><br>${rubyHtml(q.meaning)}</p>` : ''}
    <p><strong>学習者向け解説</strong><br>${rubyHtml(q.explanation)}</p>
  </div>`;
}

function questionTextHtml(q, answered = false) {
  const label = q.category || (answered ? '問題' : '');
  return `<div class="question-text${q.format === 'B' ? ' question-text--usage' : ''}">${label ? `<span class="context-label">${esc(label)}</span>` : ''}${rubyHtml(q.question)}</div>`;
}

// 確定データのB形式に出てくる活用形。問題本文はそのまま保持する。
const choiceWordForms = {
  '二の足をふむ': ['二の足をふんだ'],
  'あげ足をとる': ['あげ足をとって'],
  '板につく': ['板について', '板につき'],
  '顔から火が出る': ['顔から火が出て'],
  '顔にどろをぬる': ['顔にどろをぬって'],
  '口を割る': ['口を割った', '口を割って'],
  '高をくくる': ['高をくくり', '高をくくって'],
  '目をかける': ['目をかけて'],
  '息をのむ': ['息をのんだ'],
  '鼻にかける': ['鼻にかけ'],
  '身を粉にする': ['身を粉にして'],
  '歯が立たない': ['歯が立たなかった'],
  '水に流す': ['水に流して'],
  '虫が知らせる': ['虫が知らせた'],
  '腹を割る': ['腹を割って'],
  'しのぎを削る': ['しのぎを削った', 'しのぎを削り'],
  'ねこをかぶる': ['ねこをかぶって'],
  '油を売る': ['油を売って'],
  '首を長くする': ['首を長くして'],
  '涙をのむ': ['涙をのんだ', '涙をのんで'],
  '尻に火がつく': ['尻に火がついた', '尻に火がついて'],
  '手に余る': ['手に余った'],
  '足が出る': ['足が出た'],
  '一目置く': ['一目置いて'],
  '額を集める': ['額を集めて', '額を集め'],
  '胸を借りる': ['胸を借りて'],
  '肝に銘じる': ['肝に銘じた', '肝に銘じて'],
  '腹にすえかねる': ['腹にすえかねて'],
  'すねをかじる': ['すねをかじって'],
  '図に乗る': ['図に乗って'],
  '白羽の矢が立つ': ['白羽の矢が立った'],
};

function choiceTextHtml(q, text) {
  if (q.format !== 'B') return rubyHtml(text);

  // 各親文字を元の文字位置に対応付け、rubyタグを分割せずに強調する。
  const segments = text.matchAll(/<ruby>([^<>]+)<rt>[^<>]*<\/rt><\/ruby>|[\s\S]/gu);
  const starts = [];
  const ends = [];
  let plain = '';
  for (const match of segments) {
    const parent = match[1] ?? match[0];
    plain += parent;
    for (let i = 0; i < parent.length; i++) {
      starts.push(match.index);
      ends.push(match.index + match[0].length);
    }
  }
  const forms = [q.word, ...(choiceWordForms[q.word] ?? [])]
    .sort((a, b) => b.length - a.length)
    .map(form => form.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  const ranges = [];
  for (const match of plain.matchAll(new RegExp(forms.join('|'), 'gu'))) {
    const start = starts[match.index];
    const end = ends[match.index + match[0].length - 1];
    const previous = ranges[ranges.length - 1];
    if (previous && start < previous.end) previous.end = Math.max(previous.end, end);
    else ranges.push({ start, end });
  }
  let html = '';
  let offset = 0;
  for (const { start, end } of ranges) {
    html += rubyHtml(text.slice(offset, start));
    html += `<strong>${rubyHtml(text.slice(start, end))}</strong>`;
    offset = end;
  }
  return html + rubyHtml(text.slice(offset));
}

/** 選択肢ボタンの HTML を生成 */
function choiceButtonsHtml(q, sd, onclickFn, answered, selectedIndex) {
  const labels = ['ア', 'イ', 'ウ'];
  return sd.choices.map((c, i) => {
    let cls = 'btn btn-choice';
    if (answered) {
      cls += ' disabled';
      if (i === sd.answerIndex)                    cls += ' correct-answer';
      else if (i === selectedIndex && i !== sd.answerIndex) cls += ' wrong-answer';
    }
    const disabledAttr = answered ? 'disabled' : '';
    return `
      <button class="${cls}" ${disabledAttr} ${answered ? '' : `onclick="${onclickFn}(${i})"`}>
        <span class="choice-label">${labels[i]}</span>
        <span class="choice-text">${choiceTextHtml(q, c)}</span>
      </button>`;
  }).join('');
}

/** 問題ヘッダー（問題番号・フェーズ名） */
function questionHeaderHtml(current, total, phaseLabel) {
  return `
    <div class="question-header">
      <span class="question-progress">${current} / ${total}</span>
      <span class="question-phase">${esc(phaseLabel)}</span>
    </div>`;
}

/** 結果ブロック */
function resultBlockHtml(isCorrect, correctText, q) {
  const cls   = isCorrect ? 'result-correct' : 'result-wrong';
  const label = isCorrect ? '○ せいかい！' : '× ざんねん…';
  return `
    <div class="result-block ${cls}">
      <div class="result-label">${label}</div>
      <div class="result-answer">正しい答え：<strong>${rubyHtml(correctText)}</strong></div>
      ${explanationHtml(q)}
    </div>`;
}

function allAnswersHtml() {
  const items = session.questionIds.map(id => {
    const q = questionMap[id];
    const sd = session.shuffledData[id];
    const label = ['ア', 'イ', 'ウ'][sd.answerIndex];
    return `<li class="review-item">
      ${questionTextHtml(q)}
      <div class="review-answer">正しい答え：<strong>${label}　${rubyHtml(sd.choices[sd.answerIndex])}</strong></div>
      ${explanationHtml(q)}
    </li>`;
  }).join('');
  return `<details class="answer-list">
    <summary>今日の問題と正しい答えを見る</summary>
    <ol>${items}</ol>
  </details>`;
}

// ============================================================
// 画面描画
// ============================================================

/** 現在の session.phase に応じて適切な画面を描画 */
function render() {
  const app = document.getElementById('app');
  if (session && session.studyDate !== getStudyDate()) {
    // 日付が変わったのに古いセッションのままだった場合は破棄する
    session = null;
  }
  if (!session) { renderHome(app); return; }
  switch (session.phase) {
    case 'normal':        renderNormal(app);       break;
    case 'complete':      renderComplete(app);     break;
    case 'retry1':        renderRetry(app, 1);     break;
    case 'retry2':        renderRetry(app, 2);     break;
    case 'review':        renderReview(app);       break;
    case 'goal_achieved': renderGoalAchieved(app); break;
    default:              renderHome(app);
  }
}

// ---- ホーム画面 ----
function renderHome(app) {
  const today    = getStudyDate();
  const hasToday = session && session.studyDate === today;
  const isDone   = hasToday && ['complete', 'review', 'goal_achieved'].includes(session.phase);
  const isInProgress = hasToday && !isDone &&
    (session.normalIndex > 0 || session.pendingNormal || Object.keys(session.normalResults).length > 0);

  // 既にセッションがあれば実数を、無ければ「今はじめた場合」のプレビュー数を表示する
  const todayQuestionCount = hasToday ? session.questionIds.length : getTodayQuestionCount();
  const showMaterialPicker = MATERIAL_PICKER_ENABLED && !hasToday;
  const materialNos = showMaterialPicker ? [...new Set(eligibleQuestions.map(q => q.id.split('-')[0]))] : [];

  let actionHtml;
  if (isDone) {
    actionHtml = `
      <div class="home-completed-msg">今日の学習は完了しました！</div>
      <button class="btn btn-start" onclick="viewResult()">結果をもう一度みる</button>`;
  } else if (isInProgress) {
    actionHtml = `
      <div class="home-progress-note">学習の途中です</div>
      <button class="btn btn-start" onclick="startSession()">続きから再開する</button>`;
  } else {
    actionHtml = `
      <button class="btn btn-start" onclick="startSession()">今日のクエストをはじめる</button>`;
  }

  app.innerHTML = `
    <div class="screen screen-home">
      <a class="course-back" href="../index.html">小3進級クエストにもどる</a>
      <div class="home-header">
        <div class="home-title"><img src="../../vocab1300/images/slime.png" class="title-slime" alt="">小3進級クエスト<img src="../../vocab1300/images/slime-orange.png" class="title-slime" alt=""></div>
        <div class="home-subtitle">語句</div>
      </div>
      <div class="home-body">
        <div class="home-info">
          ${showMaterialPicker ? `<div class="material-picker">
            <label for="material-no">教材No.</label>
            <select id="material-no" onchange="updateQuestionCount(this.value)">
              <option value="">おまかせ</option>
              ${materialNos.map(no => `<option value="${no}">No.${no}</option>`).join('')}
            </select>
          </div>` : ''}
          今日の問題数：<strong id="today-question-count" aria-live="polite">${todayQuestionCount}問</strong>
        </div>
        ${overallProgressHtml()}
        ${actionHtml}
      </div>
    </div>`;
}

// ---- 通常問題画面 ----
function renderNormal(app) {
  const { normalIndex, questionIds, shuffledData, pendingNormal } = session;
  const id = questionIds[normalIndex];
  const q  = questionMap[id];
  const sd = shuffledData[id];

  if (pendingNormal) {
    // 回答済み状態を表示
    const { selectedIndex, isCorrect, mark } = pendingNormal;
    const isUnsure = mark === 'triangle';
    const buttons  = choiceButtonsHtml(q, sd, '', true, selectedIndex);
    const unsureBtn = isCorrect ? `
      <button class="btn btn-unsure ${isUnsure ? 'btn-unsure-active' : ''}" onclick="toggleUnsure()">
        ${isUnsure ? '△ ちょっとあやしい（選択中）' : '△ ちょっとあやしい'}
      </button>
      <div class="unsure-hint">迷った・たまたま正解・消去法・意味が少し不安　→ 押してね</div>` : '';

    app.innerHTML = `
      <div class="screen screen-question">
        ${questionHeaderHtml(normalIndex + 1, questionIds.length, '通常問題')}
        ${questionTextHtml(q, true)}
        <div class="choices">${buttons}</div>
        ${resultBlockHtml(isCorrect, sd.choices[sd.answerIndex], q)}
        <div class="answer-actions">
          ${unsureBtn}
          <button class="btn btn-next" onclick="nextNormal()">次へ →</button>
        </div>
      </div>`;
    return;
  }

  // 未回答状態
  const buttons = choiceButtonsHtml(q, sd, 'answerNormal', false, -1);
  app.innerHTML = `
    <div class="screen screen-question">
      ${questionHeaderHtml(normalIndex + 1, questionIds.length, '通常問題')}
      ${questionTextHtml(q)}
      <div class="choices">${buttons}</div>
    </div>`;
}

// ---- 通常完了画面（△×=0） ----
function renderComplete(app) {
  const results  = session.normalResults;
  const circles  = Object.values(results).filter(r => r === 'circle').length;
  const mastered = session.newlyMasteredIds.length;
  const praisePool =
    mastered >= 10 ? ['パーフェクト！', 'さいこう！'] :
    mastered >=  5 ? ['かんぺき！', '天才！'] :
    mastered >=  1 ? ['すごい！', 'やったね！'] :
                     ['よくがんばったね！'];
  const praise = praisePool[Math.floor(Math.random() * praisePool.length)];

  app.innerHTML = `
    <div class="screen screen-complete">
      <div class="hanamaru-wrap">
        <img class="hanamaru" src="../../vocab1300/images/hanamaru.png" alt="花丸">
        <div class="praise-word">${praise}</div>
      </div>
      <div class="complete-header">${session.questionIds.length}問、完了！</div>
      <div class="complete-summary">
        <div class="summary-item summary-circle">○ せいかい：<strong>${circles}問</strong></div>
        <div class="summary-item summary-triangle">△ あやしい：<strong>0問</strong></div>
        <div class="summary-item summary-cross">× まちがい：<strong>0問</strong></div>
      </div>
      <div class="complete-message">
        <p>△も×も<strong>0問</strong>だったよ！</p>
        <p>やり直しは必要なし。<br>今日もよくがんばりました！</p>
      </div>
      ${mastered > 0 ? `<div class="mastered-count">⭐ 今日、なかまになった語：<strong>${mastered}語</strong></div>` : ''}
      ${overallProgressHtml()}
      ${allAnswersHtml()}
      <button class="btn btn-start" onclick="goHome()">ホームへ戻る</button>
    </div>`;
}

// ---- 同日やり直し 1周目・2周目 ----
function renderRetry(app, round) {
  const isR1       = round === 1;
  const queue      = isR1 ? session.retry1Queue  : session.retry2Queue;
  const index      = isR1 ? session.retry1Index  : session.retry2Index;
  const pending    = isR1 ? session.pendingRetry1 : session.pendingRetry2;
  const phaseLabel = isR1 ? '同日やり直し 1周目'    : '同日やり直し 2周目';
  const finishFn   = `nextRetry(${round})`;

  const id = queue[index];
  const q  = questionMap[id];
  const sd = session.shuffledData[id]; // 通常問題と同じシャッフル済みデータ

  if (pending) {
    const { selectedIndex, isCorrect } = pending;
    const buttons = choiceButtonsHtml(q, sd, '', true, selectedIndex);
    app.innerHTML = `
      <div class="screen screen-question">
        ${questionHeaderHtml(index + 1, queue.length, phaseLabel)}
        ${questionTextHtml(q, true)}
        <div class="choices">${buttons}</div>
        ${resultBlockHtml(isCorrect, sd.choices[sd.answerIndex], q)}
        <div class="answer-actions">
          <button class="btn btn-next" onclick="${finishFn}">次へ →</button>
        </div>
      </div>`;
    return;
  }

  const buttons = choiceButtonsHtml(q, sd, `answerRetry${round}`, false, -1);
  app.innerHTML = `
    <div class="screen screen-question">
      ${questionHeaderHtml(index + 1, queue.length, phaseLabel)}
      ${questionTextHtml(q)}
      <div class="choices">${buttons}</div>
    </div>`;
}

// ---- 最後の振り返り画面 ----
function renderReview(app) {
  const reviewIds = session.retry1Queue;
  const cleared1  = reviewIds.filter(id => session.sameDayFinalStatus[id] === 'cleared_round1').length;
  const cleared2  = reviewIds.filter(id => session.sameDayFinalStatus[id] === 'cleared_round2').length;
  const retryTmr  = reviewIds.filter(id => session.sameDayFinalStatus[id] === 'retry_tomorrow').length;
  const mastered  = session.newlyMasteredIds.length;

  const STATUS_LABEL = {
    cleared_round1: '今日のクリア',
    cleared_round2: '2周目でクリア',
    retry_tomorrow: '次の復習へ'
  };
  const STATUS_CLS = {
    cleared_round1: 'status-cleared1',
    cleared_round2: 'status-cleared2',
    retry_tomorrow: 'status-retry'
  };
  const ITEM_CLS = {
    cleared_round1: 'review-item-cleared1',
    cleared_round2: 'review-item-cleared2',
    retry_tomorrow: 'review-item-retry'
  };

  const itemsHtml = reviewIds.map(id => {
    const q       = questionMap[id];
    const sd      = session.shuffledData[id];
    const nm      = session.normalResults[id];
    const status  = session.sameDayFinalStatus[id] || 'retry_tomorrow';
    const markCls = nm === 'cross' ? 'cross' : '';
    const markTxt = nm === 'triangle' ? '△' : '×';

    return `
      <div class="review-item ${ITEM_CLS[status] || ''}">
        <div class="review-word">
          ${esc(q.word)}
          ${q.reading && q.reading.trim() ? `<span class="review-reading">（${esc(q.reading)}）</span>` : ''}
          <span class="review-normal-mark ${markCls}">${markTxt}</span>
        </div>
        <div class="review-answer">正しい答え：<strong>${rubyHtml(sd.choices[sd.answerIndex])}</strong></div>
        ${explanationHtml(q)}
        <span class="review-status ${STATUS_CLS[status] || 'status-retry'}">${STATUS_LABEL[status] || '次の復習へ'}</span>
      </div>`;
  }).join('');

  app.innerHTML = `
    <div class="screen screen-review">
      <div class="review-header">振り返り</div>
      <div class="review-subheader">今日の△・×だった問題（${reviewIds.length}問）</div>
      <div class="review-summary">
        <div class="review-summary-row">
          <span>今日のクリア</span><strong>${cleared1}問</strong>
        </div>
        <div class="review-summary-row">
          <span>2周目でクリア</span><strong>${cleared2}問</strong>
        </div>
        <div class="review-summary-row">
          <span>次の復習へ</span><strong>${retryTmr}問</strong>
        </div>
        ${mastered > 0 ? `<div class="review-summary-row" style="color:var(--color-primary)">
          <span>⭐ なかまになった語</span><strong>${mastered}語</strong>
        </div>` : ''}
      </div>
      <div class="review-list">${itemsHtml}</div>
      ${overallProgressHtml()}
      ${allAnswersHtml()}
      <button class="btn btn-start" onclick="goHome()">ホームへ戻る</button>
    </div>`;
}

// ---- コンプリート画面（目標100%を初めて達成した日だけ表示） ----
function renderGoalAchieved(app) {
  const goalQuestionCount = session.goalQuestionCount ?? LEGACY_QUESTION_COUNT;
  const masteredCount = countMasteredQuestions();
  const studyDays      = countStudyDays();
  const totalCorrect   = Object.values(progress).reduce((s, p) => s + (p.correctCount || 0), 0);

  if (session.showCelebration) {
    delete session.showCelebration;
    saveSession();
    spawnConfetti();
    setTimeout(spawnConfetti, 300);
  }

  app.innerHTML = `
    <div class="screen screen-goal-achieved">
      <div class="hanamaru-wrap">
        <img class="hanamaru" src="../../vocab1300/images/hanamaru.png" alt="花丸">
      </div>
      <div class="goal-achieved-title">🎉🌟 コンプリート！！ 🌟🎉</div>
      <div class="goal-achieved-message">
        語句を全${goalQuestionCount}問<br>なかまにしたよ！<br>本当によくがんばりました！
      </div>
      <div class="goal-achieved-stats">
        <div>学習した日数：<strong>${studyDays}日</strong></div>
        <div>累計正解数：<strong>${totalCorrect}問</strong></div>
        <div>なかまにした語：<strong>${masteredCount}問</strong></div>
      </div>
      <div class="complete-message">
        <p>このあとも、忘れていないか<br>たまに復習していこうね。</p>
      </div>
      ${allAnswersHtml()}
      <button class="btn btn-start" onclick="goHome()">ホームへ戻る</button>
    </div>`;
}

// ---- エラー画面 ----
function renderError(app, title, body, detail) {
  app.innerHTML = `
    <div class="screen screen-error">
      <div class="error-title">${esc(title)}</div>
      <div class="error-body">${body}</div>
      ${detail ? `<div class="error-detail">${esc(detail)}</div>` : ''}
      <button class="btn btn-start" onclick="location.reload()">再読み込み</button>
    </div>`;
}

// ============================================================
// ユーザー操作ハンドラ（HTML の onclick から呼ばれる）
// ============================================================

function updateQuestionCount(materialNo) {
  document.getElementById('today-question-count').textContent = `${getTodayQuestionCount(materialNo)}問`;
}

function startSession() {
  const today = getStudyDate();
  if (!session || session.studyDate !== today) {
    const materialNo = document.getElementById('material-no')?.value;
    session = createNewSession(materialNo);
    saveSession();
  }
  render();
}

function viewResult() {
  render();
}

function goHome() {
  renderHome(document.getElementById('app'));
}

/** 通常問題で選択肢を選んだとき */
function answerNormal(selectedIndex) {
  if (session?.phase !== "normal" || session.pendingNormal || session.studyDate !== getStudyDate()) { render(); return; }
  const id = session.questionIds[session.normalIndex];
  const sd = session.shuffledData[id];
  const isCorrect = selectedIndex === sd.answerIndex;
  if (isCorrect) spawnConfetti();
  session.pendingNormal = {
    id, selectedIndex, isCorrect,
    mark: isCorrect ? 'circle' : 'cross',
    applicationKey: `${session.studyDate}:${id}:normal`
  };
  saveSession();
  render();
}

/** 正解エフェクト */
function spawnConfetti() {
  const emojis = ['⭐', '✨', '🎉', '💫', '🌟', '🎊', '🌈', '💥', '🎵', '🏆'];
  for (let i = 0; i < 12; i++) {
    const el = document.createElement('div');
    el.className = 'confetti';
    el.textContent = emojis[Math.floor(Math.random() * emojis.length)];
    el.style.left = (5 + Math.random() * 90) + 'vw';
    el.style.top  = (5 + Math.random() * 50) + 'vh';
    el.style.animationDelay = (Math.random() * 0.5) + 's';
    document.body.appendChild(el);
    setTimeout(() => el.remove(), 1800);
  }
}

/** 「ちょっとあやしい」トグル */
function toggleUnsure() {
  if (!session?.pendingNormal?.isCorrect || session.studyDate !== getStudyDate()) { render(); return; }
  const cur = session.pendingNormal.mark;
  session.pendingNormal.mark = cur === 'triangle' ? 'circle' : 'triangle';
  saveSession();
  render();
}

/** 通常問題の「次へ」 */
function nextNormal() {
  if (session?.phase !== "normal" || session.studyDate !== getStudyDate()) { render(); return; }
  finishNormalQuestion();
  render();
}

/** 同日やり直し1周目で選択肢を選んだとき */
function answerRetry1(selectedIndex) {
  if (session?.phase !== "retry1" || session.pendingRetry1 || session.studyDate !== getStudyDate()) { render(); return; }
  const id = session.retry1Queue[session.retry1Index];
  const sd = session.shuffledData[id];
  session.pendingRetry1 = { id, selectedIndex, isCorrect: selectedIndex === sd.answerIndex };
  saveSession();
  render();
}

/** 同日やり直し2周目で選択肢を選んだとき */
function answerRetry2(selectedIndex) {
  if (session?.phase !== "retry2" || session.pendingRetry2 || session.studyDate !== getStudyDate()) { render(); return; }
  const id = session.retry2Queue[session.retry2Index];
  const sd = session.shuffledData[id];
  session.pendingRetry2 = { id, selectedIndex, isCorrect: selectedIndex === sd.answerIndex };
  saveSession();
  render();
}

/** 同日やり直しの「次へ」（round=1 or 2） */
function nextRetry(round) {
  if (session?.phase !== `retry${round}` || session.studyDate !== getStudyDate()) { render(); return; }
  if (round === 1) finishRetry1Question();
  else             finishRetry2Question();
  render();
}

// ============================================================
// アプリ初期化
// ============================================================
async function init() {
  const app = document.getElementById('app');
  const questions = window.grade3GokuQuestions;
  if (!Array.isArray(questions) || questions.length !== QUESTION_COUNT) {
    renderError(app, '問題を読み込めませんでした', 'ページを再読み込みしてください。', null);
    return;
  }

  eligibleQuestions = questions;
  masteryGoal = questions.length;
  questions.forEach(q => { questionMap[q.id] = q; });
  if (syncUrl) await readSync();
  progress = loadProgress();
  const stored = loadSessionFromStorage();
  if (stored?.studyDate === getStudyDate()) {
    session = stored;
    render();
  } else {
    renderHome(app);
  }
}

init();
