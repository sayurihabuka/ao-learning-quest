'use strict';

const app = document.getElementById('app');
const title = app.dataset.title;
const puzzle = window.grade3PuzzleCourse;
const questions = puzzle?.questions ?? window.grade3KanjiQuestions;
const questionMap = new Map(questions?.map(question => [question.id, question]));
const sync = createKanjiSync(app.dataset.course);
const courseKey = puzzle ? 'puzzle' : `kanji_${app.dataset.course}`;
const storageKey = `ao_grade3_2027_${courseKey}${sync.testId ? `_test_${sync.testId}` : ''}_v1`;
const questionLimit = puzzle ? 38 : sync.testId ? 5 : 40;
const markLabels = { circle: '○', triangle: '△', cross: '×' };
let state;
let screen = 'home';

function studyDate() {
  return new Date(Date.now() + 9 * 3600000).toISOString().slice(0, 10);
}

function readState() {
  const saved = localStorage.getItem(storageKey);
  return saved ? JSON.parse(saved) : { progress: {}, session: null, clearedOn: null };
}

function saveState() {
  localStorage.setItem(storageKey, JSON.stringify(state));
  sync.save(state);
}

function questionPool() {
  const remaining = questions.filter(question => !state.progress[question.id]?.understood);
  if (!remaining.length) return questions;
  const round = question => state.progress[question.id]?.round ?? 0;
  const current = Math.min(...remaining.map(round));
  return remaining.filter(question => round(question) === current);
}

function shuffle(items) {
  const result = [...items];
  for (let i = result.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [result[i], result[j]] = [result[j], result[i]];
  }
  return result;
}

function newBatch(ids, retry = 0) {
  return { ids, retry, unsure: {}, marks: {} };
}

function startSession() {
  const round = puzzle?.nextRound(state.progress);
  const selected = round?.questions ?? shuffle(questionPool()).slice(0, questionLimit);
  const ids = selected.map(question => question.id);
  state.session = {
    activeOn: studyDate(), phase: 'writing', ids, normalMarks: {}, retries: {},
    batch: newBatch(ids), reachedGoal: false,
  };
  if (puzzle) state.session.label = round ? `第${round.number}回` : '復習問題';
}

function markBatch(session) {
  const { batch } = session;
  if (!batch.ids.every(id => ['circle', 'cross'].includes(batch.marks[id]))) return false;
  session.activeOn = studyDate();

  if (batch.retry === 0) {
    session.newlyMasteredCount = 0;
    for (const id of batch.ids) {
      const before = state.progress[id];
      const mark = batch.marks[id] === 'circle' && batch.unsure[id] ? 'triangle' : batch.marks[id];
      if (mark === 'circle' && !before?.understood) session.newlyMasteredCount++;
      session.normalMarks[id] = mark;
      state.progress[id] = {
        mark,
        understood: mark === 'circle',
        round: (before?.round ?? 0) + (mark === 'circle' ? 0 : 1),
      };
    }
    if (!state.clearedOn && masteredCount() === questions.length) {
      state.clearedOn = session.activeOn;
      session.reachedGoal = true;
    }
  } else {
    for (const id of batch.ids) {
      session.retries[id] = { retry: batch.retry, mark: batch.marks[id] };
    }
  }

  const retryIds = batch.retry === 0
    ? batch.ids.filter(id => session.normalMarks[id] !== 'circle')
    : batch.ids.filter(id => batch.marks[id] === 'cross');
  if (retryIds.length && batch.retry < 2) {
    session.batch = newBatch(retryIds, batch.retry + 1);
    session.phase = 'retry-review';
  } else {
    session.phase = 'complete';
  }
  return true;
}

function masteredCount() {
  return questions.filter(question => state.progress[question.id]?.understood).length;
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[char]);
}

function sentenceHtml(parts) {
  return parts.map((part, index) => {
    const text = escapeHtml(part);
    return index % 2 === 1 ? `<strong>${text}</strong>` : text;
  }).join('');
}

function button(action, label, disabled = false) {
  return `<button type="button" class="btn btn-start" data-action="${action}" ${disabled ? 'disabled' : ''}>${label}</button>`;
}

function progressHtml() {
  const done = masteredCount();
  const left = questions.length - done;
  return `<section class="kanji-card kanji-summary" aria-label="学習の進みぐあい">
    <p><strong>${done} / ${questions.length}問</strong> できたよ</p>
    <progress class="kanji-progress" value="${done}" max="${questions.length}" aria-label="全体の達成度"></progress>
    <p>${left ? `あと${left}問でクリア！` : '全問クリア！'}</p>
    ${state.clearedOn && left ? '<p class="kanji-note">100％クリア達成ずみ</p>' : ''}
  </section>`;
}

function homeHtml(session) {
  const action = {
    writing: 'つづきから',
    ready: '採点待ちの問題を開く',
    grading: '採点のつづき',
    'retry-review': '解き直し前の答えを見る',
    complete: '結果をもう一度見る',
  }[session?.phase];
  const round = puzzle && !session ? puzzle.nextRound(state.progress) : null;
  return `${progressHtml()}
    <div class="kanji-card kanji-summary">
      ${session?.label ? `<p><strong>${escapeHtml(session.label)}</strong></p>` : round ? `<p><strong>第${round.number}回</strong></p>` : ''}
      <p>問題数：<strong>${session?.ids.length ?? round?.questions.length ?? Math.min(questionLimit, questionPool().length)}問</strong></p>
    </div>
    ${action ? button('resume', action) : button('start', 'クエストをはじめる')}
    ${session?.phase === 'complete' ? '<button type="button" class="btn kanji-secondary" data-action="next">次の問題に挑戦する</button>' : ''}`;
}

function rowHtml(session, id, view, rowIndex) {
  const question = questionMap.get(id);
  const number = session.ids.indexOf(id) + 1;
  const answer = view === 'grading' || view === 'review' || view === 'retry-review';
  const { batch } = session;
  const unsure = Boolean(batch.unsure[id]);
  const marked = batch.marks[id];
  let actions = '';
  if (view === 'writing' && !batch.retry) {
    actions = `<div class="kanji-actions kanji-actions--unsure">
      <button type="button" class="kanji-control" data-action="unsure" data-id="${id}" aria-pressed="${unsure}" aria-label="${number}番 ちょっとあやしい">△ ちょっとあやしい</button>
    </div>`;
  }
  if (view === 'grading') {
    actions = `<div class="kanji-actions" role="group" aria-label="${number}番の採点">
      ${['circle', 'cross'].map(mark => `<button type="button" class="kanji-control" data-action="mark" data-id="${id}" data-mark="${mark}" aria-pressed="${marked === mark}">${mark === 'circle' ? '○ 正しい' : '× まちがい'}</button>`).join('')}
      <span class="kanji-count">${marked ? '採点済み' : '未採点'}${unsure ? '・あやしい申告あり' : ''}</span>
    </div>`;
  }
  if (view === 'review') {
    const original = session.normalMarks[id];
    const retry = session.retries[id];
    actions = `<p class="kanji-result kanji-result--${original}">通常：${markLabels[original]}${retry ? `　解き直し${retry.retry}周目：${markLabels[retry.mark]}` : ''}</p>`;
  }
  if (puzzle) return puzzle.rowHtml(question, number, view, actions);
  return `<li class="kanji-row" data-color-group="${Math.floor(rowIndex / 5)}" value="${number}">
    <div class="kanji-question">
      <span class="kanji-number">${number}.</span>
      <p class="kanji-sentence">${sentenceHtml(answer ? question.answer : question.prompt)}</p>
    </div>
    ${actions}
  </li>`;
}

function batchHtml(session) {
  const { batch, phase } = session;
  const reviewing = phase === 'ready' && screen === 'questions';
  const label = batch.retry ? `解き直し ${batch.retry}周目` : escapeHtml(session.label ?? '通常問題');
  if (phase === 'retry-review') {
    return `<section aria-labelledby="retry-review-title">
      <h2 class="kanji-title" id="retry-review-title">正しい答えを確認しよう</h2>
      <p>${label}に出る${batch.ids.length}問の答えだよ。覚えたら、解き直しをはじめよう。</p>
      <ol class="kanji-list">${batch.ids.map((id, index) => rowHtml(session, id, 'retry-review', index)).join('')}</ol>
      ${button('start-retry', `${label}をはじめる`)}
    </section>`;
  }
  if (phase === 'ready' && !reviewing) {
    return `<section class="kanji-card">
      <h2 class="kanji-title">採点待ち</h2>
      <p>${label}・${batch.ids.length}問。書いた紙を用意してね。</p>
      <p class="kanji-note">このページを閉じても、あとでここから採点できます。</p>
    </section>
    ${button('grade', '採点する')}
    <button type="button" class="btn kanji-secondary" data-action="questions">問題をもう一度見る</button>`;
  }
  const grading = phase === 'grading';
  const view = grading ? 'grading' : 'writing';
  const marked = batch.ids.filter(id => batch.marks[id]).length;
  const allMarked = marked === batch.ids.length;
  const instruction = grading
    ? puzzle?.gradingInstruction ?? '紙の答えと比べて、すべての太字・下線の部分が合っていたら○を付けてください。'
    : puzzle?.writingInstruction ?? '太字・下線の部分を漢字にして、紙に番号と答えを書こう。';
  return `<section aria-labelledby="batch-title">
    <h2 class="kanji-title" id="batch-title">${grading ? `採点する · ${label}` : label}</h2>
    <p>${instruction}</p>
    <ol class="kanji-list">${batch.ids.map((id, index) => rowHtml(session, id, view, index)).join('')}</ol>
    ${grading ? `<p class="kanji-note" aria-live="polite">${marked} / ${batch.ids.length}問 採点済み</p>${button('confirm', '採点を確定する', !allMarked)}` : button('ready', reviewing ? '採点待ちに戻る' : '書き終わった')}
  </section>`;
}

function resultsHtml(session) {
  const marks = Object.values(session.normalMarks);
  const count = mark => marks.filter(value => value === mark).length;
  const newlyMastered = session.newlyMasteredCount;
  const allies = newlyMastered ?? masteredCount();
  return `<section class="kanji-card kanji-summary" aria-labelledby="result-title">
    <img src="${puzzle ? '../..' : '../../..'}/vocab1300/images/hanamaru.png" width="96" height="96" alt="">
    <h2 class="kanji-title" id="result-title">${session.reachedGoal ? '🎉 100％クリア！' : '学習完了！'}</h2>
    ${puzzle ? `<p>${escapeHtml(session.label)}の得点：<strong>${count('circle') + count('triangle')} / ${session.ids.length}点</strong></p>` : ''}
    ${allies > 0 ? `<p><strong>⭐ ${newlyMastered == null ? 'これまでに ' : ''}${allies}問が なかまになった！</strong></p>` : ''}
    <p>○ ${count('circle')}問　△ ${count('triangle')}問　× ${count('cross')}問</p>
  </section>
  ${progressHtml()}
  <details class="kanji-details">
    <summary class="btn btn-start">今回の問題と正しい答えを見る</summary>
    <ol class="kanji-list">${session.ids.map((id, index) => rowHtml(session, id, 'review', index)).join('')}</ol>
  </details>
  <button type="button" class="btn kanji-secondary" data-action="next">次の問題に挑戦する</button>`;
}

function render() {
  const session = state.session;
  const onHome = screen === 'home' || !session;
  const content = onHome ? homeHtml(session) : session.phase === 'complete' ? resultsHtml(session) : batchHtml(session);
  if (puzzle) {
    app.innerHTML = puzzle.frameHtml(content);
    return;
  }
  app.innerHTML = `<div class="screen kanji-screen">
    <nav class="kanji-nav" aria-label="クエストの移動と印刷">
      <a class="kanji-back" href="../../index.html">小3進級クエストにもどる</a>
      <a class="kanji-back" href="../answer-sheet.pdf" target="_blank" rel="noopener">答案用紙（PDF）</a>
    </nav>
    <header class="kanji-header">
      <h1 class="kanji-heading"><img src="../../../vocab1300/images/slime.png" alt="">${escapeHtml(title)}<img src="../../../vocab1300/images/slime-orange.png" alt=""></h1>
    </header>
    ${content}
  </div>`;
}

app.addEventListener('click', event => {
  const target = event.target.closest('button[data-action]');
  if (!target || !state) return;

  // 同じブラウザで別のタブから進めていた場合は、新しい状態を表示する。
  const latest = readState();
  if (JSON.stringify(state) !== JSON.stringify(latest)) {
    state = latest;
    render();
    return;
  }

  const { action, id, mark } = target.dataset;
  const session = state.session;
  const batch = session?.batch;
  const keepFocus = action === 'mark' || action === 'unsure';
  if ((action === 'start' && !session) || (action === 'next' && session?.phase === 'complete')) {
    startSession();
    screen = 'session';
  } else if (action === 'resume' && session) {
    screen = 'session';
  } else if (action === 'start-retry' && session?.phase === 'retry-review') {
    session.phase = 'writing';
  } else if (action === 'questions' && session?.phase === 'ready') {
    screen = 'questions';
  } else if (action === 'unsure' && (session?.phase === 'writing' || (session?.phase === 'ready' && screen === 'questions'))
      && !batch.retry && batch.ids.includes(id)) {
    batch.unsure[id] = !batch.unsure[id];
  } else if (action === 'ready' && (session?.phase === 'writing' || (session?.phase === 'ready' && screen === 'questions'))) {
    session.phase = 'ready';
    screen = 'session';
  } else if (action === 'grade' && session?.phase === 'ready') {
    session.phase = 'grading';
  } else if (action === 'mark' && session?.phase === 'grading' && batch.ids.includes(id) && ['circle', 'cross'].includes(mark)) {
    batch.marks[id] = mark;
  } else if (action === 'confirm' && session?.phase === 'grading') {
    if (!markBatch(session)) return;
  } else {
    render();
    return;
  }
  if (!['resume', 'questions'].includes(action)) saveState();
  render();
  if (keepFocus) {
    const selector = `button[data-action="${action}"][data-id="${id}"]${mark ? `[data-mark="${mark}"]` : ''}`;
    app.querySelector(selector)?.focus({ preventScroll: true });
  } else {
    window.scrollTo(0, 0);
  }
});

async function init() {
  try {
    if (questionMap.size !== Number(app.dataset.count)) throw new Error('問題データに不足があります');
    const local = readState();
    const remote = await sync.load();
    state = remote ?? local;
    if (remote) localStorage.setItem(storageKey, JSON.stringify(remote));
    render();
  } catch (error) {
    app.textContent = `${title}を開けませんでした。ページを再読み込みしてください。（${error.message}）`;
  }
}

init();
