// Shared by the offline scoring page and the CLI. No file or network access.
function requireOk(yes, message) {
  if (!yes) throw new Error(message);
}

function exact(value, required, optional = []) {
  return value && typeof value === 'object' && !Array.isArray(value)
    && required.every(k => Object.hasOwn(value, k))
    && Object.keys(value).every(k => required.includes(k) || optional.includes(k));
}

function text(s, limit) {
  return typeof s === 'string' && s.trim().length > 0 && [...s].length <= limit;
}

function responses(key, file) {
  requireOk(exact(file, ['schema', 'batch', 'reader', 'kind', 'entries'])
    && file.schema === key.schema && file.batch === key.batch && text(file.reader, 80)
    && ['player', 'coach', 'model'].includes(file.kind),
  'Check batch, alias and role. 请核对题组、代号和身份。');
  const ids = Object.keys(key.items);
  requireOk(exact(file.entries, ids), 'Include every question once. 请完整提交，一题一答。');
  return ids.map(token => {
    const entry = file.entries[token], item = key.items[token];
    requireOk(exact(entry, ['guess', 'action', 'confidence'], ['cue', 'replays'])
      && (key.choices.includes(entry.guess) || entry.guess === '?')
      && key.actions.includes(entry.action),
    'Check guess or action. 请核对落点预判和移动选择。');
    const {guess, action, confidence, cue, replays} = entry;
    requireOk((confidence === null || (Number.isFinite(confidence)
      && confidence >= 0 && confidence <= 1 && guess !== '?'))
      && (cue === undefined || text(cue, 300))
      && (replays === undefined || (Number.isSafeInteger(replays) && replays >= 0)),
    'Check confidence, cue or replay count. 请核对把握度、线索和重看次数。');
    const {stage, truth, baseline} = item;
    return {token, stage, guess, truth, baseline, confidence, action,
      cue: cue ?? null, replays: replays ?? null};
  });
}

const attempted = v => v !== null && v !== '?';
function score(rows, field) {
  const selected = rows.filter(r => r.truth !== null);
  const known = selected.filter(r => attempted(r[field]));
  return {
    correct: known.filter(x => x[field] === x.truth).length,
    attempted: known.length, withheld: selected.length - known.length,
    graded: selected.length, unknown: rows.length - selected.length, total: rows.length
  };
}

function paired(rows, a, b) {
  const pair = rows.filter(x => x.truth !== null && attempted(x[a]) && attempted(x[b]));
  const both = pair.filter(x => x[a] === x.truth && x[b] === x.truth).length;
  const firstOnly = pair.filter(x => x[a] === x.truth && x[b] !== x.truth).length;
  const secondOnly = pair.filter(x => x[a] !== x.truth && x[b] === x.truth).length;
  return {matched: pair.length, both, firstOnly, secondOnly,
    neither: pair.length - both - firstOnly - secondOnly,
    agree: pair.filter(x => x[a] === x[b]).length};
}

function grid(rows, key) {
  const dist = {};
  for (const row of rows) {
    const count = dist[row[key]] ??= {};
    const actual = row.truth ?? '?';
    count[actual] = (count[actual] || 0) + 1;
  }
  return dist;
}

function readerStats(rows) {
  const conf = rows.filter(r => r.confidence !== null && r.truth !== null && attempted(r.guess));
  const ok = r => r.guess === r.truth;
  const mean = fn => conf.length ? conf.reduce((sum, r) => sum + fn(r), 0) / conf.length : null;
  const once = rows.filter(r => r.replays === 0);
  return {
    score: score(rows, 'guess'), reference: score(rows, 'baseline'),
    matched: paired(rows, 'guess', 'baseline'),
    actions: grid(rows, 'action'), confusions: grid(rows, 'guess'),
    confidenceN: conf.length, confidenceMean: mean(r => r.confidence),
    confidenceCorrect: conf.filter(ok).length,
    // Binary Brier score for "my selected guess is correct", including three-zone tasks.
    confidenceBrier: mean(r => (r.confidence - Number(ok(r))) ** 2),
    repeatViews: rows.filter(r => r.replays > 0).length,
    replayKnown: rows.filter(r => r.replays !== null).length,
    singleView: score(once, 'guess'), singleMatched: paired(once, 'guess', 'baseline'),
    advanceAgainstDeep: rows.filter(r => r.truth === 'deep' && r.action === 'advance').length
  };
}

export function gradeDrill(key, answers) {
  requireOk(key?.schema === 'courtside-occlusion/v1' && key.items && Object.keys(key.items).length
    && Array.isArray(key.choices) && Array.isArray(key.actions), 'Check private key. 请核对答案文件。');
  requireOk(Array.isArray(answers) && answers.length >= 1 && answers.length <= 10,
    'Select one to ten independent reads. 选择一至十份独立回答。');
  const readers = [], pairs = [];
  for (const file of answers) {
    const rows = responses(key, file);
    const reader = file.reader.trim();
    requireOk(!readers.some(r => r.reader === reader), 'Use different aliases. 请区分作答人。');
    for (const other of readers) {
      const compare = rows.map((x, i) => ({...x, other: other.rows[i].guess}));
      pairs.push({first: reader, second: other.reader, ...paired(compare, 'guess', 'other')});
    }
    const stages = {};
    for (const stage of ['before', 'release', 'net']) {
      const found = rows.filter(x => x.stage === stage);
      if (found.length) stages[stage] = readerStats(found);
    }
    readers.push({reader, kind: file.kind, rows, all: readerStats(rows), stages});
  }
  const {schema, batch, mode, task, items, plan} = key;
  return {schema, batch, mode, task, readers, pairs, items, plan};
}

// After strict parsing, check all member names before accepting the file.
// JSON.parse alone silently accepts duplicate names, including escaped equivalents.
export function parseResponse(raw) {
  const data = JSON.parse(raw);
  const stack = [];
  for (const m of raw.matchAll(/"(?:\\.|[^"\\])*"(\s*:)?|[{}]/g)) {
    if (m[0] === '{') stack.push(new Set());
    else if (m[0] === '}') stack.pop();
    else if (m[1]) {
      const k = JSON.parse(m[0].slice(0, -m[1].length));
      const used = stack.at(-1);
      requireOk(!used.has(k), 'Repeated entry or field. 题号或字段重复。');
      used.add(k);
    }
  }
  return data;
}
