'use strict';

window.grade3PuzzleCourse = (() => {
  const rounds = window.grade3PuzzleRounds ?? [];
  const kindLabels = { idiom: 'の穴埋め', four: 'の穴埋め', radical: '', two: 'パズル', three: 'パズル' };

  // 確定データから表示するHTMLはrubyと太字に限る。
  function richText(text) {
    return escapeHtml(text)
      .replace(/&lt;(\/?(?:ruby|rt))&gt;/g, '<$1>')
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  }

  function slot(value, className = '') {
    const label = value ? escapeHtml(value) : '空欄';
    const content = value ? escapeHtml(value) : '';
    return `<span class="slot ${className}${value ? ' slot--filled' : ''}" aria-label="${label}" role="img">${content}</span>`;
  }

  function wordBoard(question, answer) {
    const circle = question.kind === 'idiom' ? 'slot--kana' : '';
    const parts = question.prompt.map((text, index) => `${index ? slot(answer[index - 1], circle) : ''}${text ? `<span>${richText(text)}</span>` : ''}`);
    return `<p class="word-puzzle">${parts.join('')}</p><p class="meaning">${richText(question.meaning)}</p>`;
  }

  function radicalBoard(question, answer) {
    return `<div class="radical-pair">${question.parts.map((text, index) =>
      `<div><p>${index === 0 ? '一つ目' : '二つ目'}</p>
        <div class="radical-character">${slot(answer[index])}<span>${escapeHtml(text)}</span></div></div>`
    ).join('')}</div>`;
  }

  function crossBoard(question, answer) {
    const [top, left, right, bottom] = question.figure.map(escapeHtml);
    const withArrows = question.kind === 'two';
    const center = answer[0] ? escapeHtml(answer[0]) : '空欄';
    return `<div class="cross cross--${question.kind}" role="img" aria-label="上は${top}、下は${bottom}、左は${left}、右は${right}、まん中は${center}。">
      <span class="cross-top">${top}</span>
      ${withArrows ? '<span class="arrow arrow-above">↓</span>' : ''}
      <span class="cross-left">${left}</span>
      ${withArrows ? '<span class="arrow arrow-before">→</span>' : ''}
      ${slot(answer[0], 'cross-center')}
      ${withArrows ? '<span class="arrow arrow-after">→</span>' : ''}
      <span class="cross-right">${right}</span>
      ${withArrows ? '<span class="arrow arrow-below">↓</span>' : ''}
      <span class="cross-bottom">${bottom}</span>
    </div>`;
  }

  function explanationHtml(block) {
    if (typeof block === 'string') return `<p>${richText(block)}</p>`;
    return `<dl class="puzzle-words">${block.slice(1).map(row => {
      const [word, meaning] = row.slice(-2);
      return `<div><dt>${row.length === 3 ? `<span>${richText(row[0])}</span>` : ''}<strong>${richText(word)}</strong></dt>
        <dd>${richText(meaning)}</dd></div>`;
    }).join('')}</dl>`;
  }

  function rowHtml(question, number, view, actions) {
    const showAnswer = ['grading', 'review', 'retry-review'].includes(view);
    const answer = showAnswer ? question.answer : [];
    let board;
    switch (question.kind) {
      case 'radical': board = radicalBoard(question, answer); break;
      case 'two':
      case 'three': board = crossBoard(question, answer); break;
      default: board = wordBoard(question, answer);
    }
    const category = question.kind === 'radical' ? `共通する${richText(question.category)}` : `${richText(question.category)}${kindLabels[question.kind]}`;
    return `<li class="puzzle-card" value="${number}" data-question="${question.id}">
      <h3><span class="puzzle-number">${number}</span><span>${category}</span></h3>
      <p class="puzzle-instruction">${richText(question.instruction)}</p>
      <div class="puzzle-board">${board}</div>
      ${showAnswer ? `<div class="puzzle-explanation">${question.explanation.map(explanationHtml).join('')}</div>` : ''}
      ${actions}
    </li>`;
  }

  function frameHtml(content) {
    return `<div class="screen kanji-screen puzzle-screen">
      <nav class="puzzle-nav" aria-label="クエストの移動と印刷">
        <a class="back" href="../">小3進級クエストにもどる</a>
        <a class="back" href="answer-sheet.pdf" target="_blank" rel="noopener">答案用紙（PDF）</a>
      </nav>
      <header class="puzzle-header">
        <h1>
          <img src="../../vocab1300/images/slime.png" alt="">
          <span>ことば・漢字パズル</span>
          <img src="../../vocab1300/images/slime-orange.png" alt="">
        </h1>
      </header>
      ${content}
    </div>`;
  }

  return {
    questions: rounds.flatMap(round => round.questions),
    nextRound: progress => rounds.find(round => round.questions.some(question => !progress[question.id])),
    writingInstruction: '問題番号と答えを紙に書こう。全部解いたら、おうちの人に採点してもらおう。',
    gradingInstruction: '紙の答えと比べて、すべての空欄が合っていたら○を付けてください。',
    rowHtml, frameHtml,
  };
})();
