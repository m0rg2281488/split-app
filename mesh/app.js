'use strict';

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

const DAYS_SHORT = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
const DAYS_FULL = ['Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница', 'Суббота', 'Воскресенье'];
const KEY = 'mesh.schedule.v2';

const uid = () => Math.random().toString(36).slice(2, 9);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

/* ---------------- state ---------------- */

function seedState() {
  const S = (name) => ({ id: uid(), name });
  const algebra = S('Алгебра');
  const prog = S('Программирование');
  const lit = S('Литература');
  const phys = S('Физика');
  const eng = S('Английский');
  const subjects = [algebra, prog, lit, phys, eng];

  const L = (subject, day, start, end, room, type, homework = '') =>
    ({ id: uid(), subjectId: subject.id, day, start, end, room, type, homework, done: false });

  const lessons = [
    L(algebra, 0, '09:00', '09:45', '214', 'Урок', '№ 412–415'),
    L(prog, 0, '10:00', '11:30', '305', 'Пара', 'Доделать задачу про очередь'),
    L(lit, 1, '11:40', '12:25', '118', 'Урок', 'Глава 4, выписать цитаты'),
    L(eng, 1, '12:35', '13:20', '202', 'Урок'),
    L(phys, 2, '09:00', '09:45', '311', 'Урок', 'Лабораторная, стр. 56'),
    L(prog, 3, '10:00', '11:30', '305', 'Пара'),
    L(eng, 4, '12:30', '13:15', '202', 'Урок', 'Эссе 120 слов'),
  ];
  return { subjects, lessons };
}

const BACKUP_KEY = 'mesh.schedule.backup.v2';

const isState = (data) => !!data && Array.isArray(data.subjects) && Array.isArray(data.lessons);

function readStore(key) {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return null;
    const data = JSON.parse(raw);
    return isState(data) ? data : null;
  } catch (e) { return null; }
}

/* Two keys, so a broken or partly cleared storage does not lose the week. */
function writeStore(data) {
  const text = JSON.stringify(data);
  try { localStorage.setItem(KEY, text); } catch (e) { return false; }
  try { localStorage.setItem(BACKUP_KEY, text); } catch (e) {}
  return true;
}

function loadState() {
  const main = readStore(KEY);
  if (main) return main;
  const backup = readStore(BACKUP_KEY);
  if (backup) {
    try { localStorage.setItem(KEY, JSON.stringify(backup)); } catch (e) {}
    return backup;
  }
  const fresh = seedState();
  writeStore(fresh);
  return fresh;
}

let state = loadState();
const save = () => writeStore(state);

/* Extra save when the tab is hidden or closed. */
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') save(); });
window.addEventListener('pagehide', save);

/* ---------------- helpers ---------------- */

const todayIdx = () => (new Date().getDay() + 6) % 7;
const nowHM = () => { const d = new Date(); return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); };
const byTime = (a, b) => a.start.localeCompare(b.start);
const subjectOf = (l) => state.subjects.find((s) => s.id === l.subjectId) || { name: 'Без предмета' };
const lessonsOfDay = (d) => state.lessons.filter((l) => l.day === d).sort(byTime);
const todayIdxOf = (d) => (d.getDay() + 6) % 7;

function startOfWeek(date) {
  const d = new Date(date);
  d.setHours(0, 0, 0, 0);
  d.setDate(d.getDate() - todayIdxOf(d));
  return d;
}

function rangeText(monday) {
  const sunday = new Date(monday); sunday.setDate(monday.getDate() + 6);
  const f = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'long' });
  return `${f.format(monday)} — ${f.format(sunday)} ${sunday.getFullYear()}`;
}

function plusMinutes(time, minutes) {
  const [h, m] = time.split(':').map(Number);
  const total = (h * 60 + m + minutes + 1440) % 1440;
  return String(Math.floor(total / 60)).padStart(2, '0') + ':' + String(total % 60).padStart(2, '0');
}

function findOrCreateSubject(name) {
  const clean = name.trim();
  let subject = state.subjects.find((s) => s.name.toLowerCase() === clean.toLowerCase());
  if (!subject) {
    subject = { id: uid(), name: clean };
    state.subjects.push(subject);
  }
  return subject;
}

/* ---------------- render ---------------- */

function render() {
  renderWeek();
  renderSubjects();
  renderStats();
  renderToday();
}

function renderWeek() {
  const monday = startOfWeek(new Date());
  const tIdx = todayIdx();
  $('#weekRange').textContent = 'Неделя ' + rangeText(monday);

  $('#week').innerHTML = DAYS_SHORT.map((name, i) => {
    const date = new Date(monday); date.setDate(monday.getDate() + i);
    const items = lessonsOfDay(i);
    const cards = items.map(lessonCard).join('') || '<p class="empty">Нет занятий</p>';
    const clear = items.length
      ? `<button type="button" class="day-clear" data-clear-day="${i}" title="Удалить все занятия в этот день">✕</button>`
      : '';
    return `<div class="day ${i === tIdx ? 'is-today' : ''}">
      <div class="day-head"><span class="dname">${name}</span><span class="dnum">${date.getDate()}</span>${clear}</div>
      <div class="day-list">${cards}</div>
      <button type="button" class="add-mini" data-day="${i}">＋ занятие</button>
    </div>`;
  }).join('');
}

/* Allow long names to wrap with a hyphen instead of splitting mid-word. */
function softWrap(text) {
  return String(text).replace(/[\p{L}]{9,}/gu, (word) => {
    let out = '';
    let count = 0;
    for (const ch of word) {
      out += ch;
      count++;
      if (count >= 6 && /[аеёиоуыэюяaeiouy]/i.test(ch) && out.length < word.length) {
        out += '\u00AD';
        count = 0;
      }
    }
    return out;
  });
}

function lessonCard(l) {
  const s = subjectOf(l);
  const hw = l.homework
    ? `<span class="l-hw ${l.done ? 'done' : ''}" title="Домашнее задание">${l.done ? '✓' : '◆'}</span>`
    : '';
  const meta = [l.type, l.room ? 'каб. ' + esc(l.room) : ''].filter(Boolean).join(' · ');
  return `<article class="lesson" data-id="${l.id}">
    <div class="l-top"><span class="l-time">${l.start}–${l.end}</span>${hw}</div>
    <div class="l-name">${esc(softWrap(s.name))}</div>
    <div class="l-meta">${meta}</div>
  </article>`;
}

function renderSubjects() {
  const grid = $('#subjGrid');
  if (!state.subjects.length) {
    grid.innerHTML = '';
    $('#subjEmpty').classList.remove('hidden');
    return;
  }
  $('#subjEmpty').classList.add('hidden');

  grid.innerHTML = state.subjects.map((s) => {
    const lessons = state.lessons.filter((l) => l.subjectId === s.id);
    const hw = lessons.filter((l) => l.homework);
    const hwHtml = hw.map((l) => `<li class="hw-item ${l.done ? 'done' : ''}">
        <input type="checkbox" data-toggle="${l.id}" ${l.done ? 'checked' : ''}>
        <span>${esc(l.homework)} <small style="color:#a3a3a3">· ${DAYS_SHORT[l.day]}</small></span>
      </li>`).join('');
    return `<article class="subj-card">
      <div class="subj-top">
        <h3>${esc(s.name)}</h3>
        <button type="button" class="icon-btn" data-del-subj="${s.id}" title="Удалить предмет">✕</button>
      </div>
      <p class="subj-count">${lessons.length} занятий · ${hw.filter((l) => !l.done).length} незакрытых заданий</p>
      ${hwHtml ? `<ul class="hw-list">${hwHtml}</ul>` : ''}
    </article>`;
  }).join('');
}

function renderStats() {
  const pending = state.lessons.filter((l) => l.homework && !l.done).length;
  $('#stats').innerHTML = `
    <div class="stat"><b>${state.lessons.length}</b><small>занятий</small></div>
    <div class="stat"><b>${state.subjects.length}</b><small>предметов</small></div>
    <div class="stat"><b>${pending}</b><small>заданий</small></div>`;
}

function renderToday() {
  const idx = todayIdx();
  const list = lessonsOfDay(idx);
  const now = nowHM();
  const next = list.find((l) => l.end > now);
  const dateText = new Intl.DateTimeFormat('ru-RU', { weekday: 'short', day: 'numeric', month: 'long' }).format(new Date());
  const card = $('#todayCard');

  if (!next) {
    card.innerHTML = `<div class="tc-label">${esc(dateText)}</div>
      <div class="tc-title">${list.length ? 'На сегодня всё' : 'Сегодня занятий нет'}</div>
      <div class="tc-meta">${list.length ? 'Все занятия на сегодня прошли' : 'Добавьте занятие или загрузите PDF'}</div>`;
    return;
  }
  const s = subjectOf(next);
  const live = next.start <= now;
  card.innerHTML = `<div class="tc-label">${live ? 'Сейчас идёт' : 'Следующее'} · ${esc(dateText)}</div>
    <div class="tc-title">${esc(s.name)}</div>
    <div class="tc-meta">${[next.type, next.room ? 'каб. ' + esc(next.room) : ''].filter(Boolean).join(' · ')}</div>
    <span class="tc-time">${next.start}–${next.end}</span>`;
}

/* ---------------- lesson dialog ---------------- */

let editId = null;
const dlg = $('#lessonDialog');

function fillSubjectList() {
  $('#subjectList').innerHTML = state.subjects.map((s) => `<option value="${esc(s.name)}"></option>`).join('');
}

function openLesson(id = null, day = todayIdx()) {
  editId = id;
  fillSubjectList();
  const f = $('#lessonForm');
  f.reset();
  $('#formErr').classList.add('hidden');

  if (id) {
    const l = state.lessons.find((x) => x.id === id);
    if (!l) return;
    f.day.value = String(l.day);
    f.type.value = l.type;
    f.subject.value = subjectOf(l).name;
    f.start.value = l.start;
    f.end.value = l.end;
    f.room.value = l.room || '';
    f.homework.value = l.homework || '';
    f.done.checked = !!l.done;
    $('#dlgTitle').textContent = 'Изменить занятие';
    $('#btnDelete').classList.remove('hidden');
  } else {
    f.day.value = String(day);
    f.type.value = 'Урок';
    f.subject.value = '';
    f.start.value = '09:00';
    f.end.value = '09:45';
    f.room.value = '';
    f.homework.value = '';
    f.done.checked = false;
    $('#dlgTitle').textContent = 'Новое занятие';
    $('#btnDelete').classList.add('hidden');
  }

  dlg.showModal();
  setTimeout(() => f.subject.focus(), 40);
}

function closeDialog() { dlg.close(); }

function showErr(text) {
  const el = $('#formErr');
  el.textContent = text;
  el.classList.remove('hidden');
}

$('#lessonForm').addEventListener('submit', (e) => {
  e.preventDefault();
  const f = e.target;
  const name = f.subject.value.trim();
  const start = f.start.value;
  const end = f.end.value;

  if (!name) { showErr('Укажите предмет.'); f.subject.focus(); return; }
  if (!start || !end) { showErr('Укажите время начала и конца.'); return; }
  if (end <= start) { showErr('Время конца должно быть позже начала.'); f.end.focus(); return; }

  const subject = findOrCreateSubject(name);
  const data = {
    subjectId: subject.id,
    day: Number(f.day.value),
    type: f.type.value,
    start,
    end,
    room: f.room.value.trim(),
    homework: f.homework.value.trim(),
    done: f.done.checked,
  };

  if (editId) {
    const l = state.lessons.find((x) => x.id === editId);
    if (l) Object.assign(l, data);
  } else {
    state.lessons.push({ id: uid(), ...data });
  }

  save();
  closeDialog();
  render();
});

$('#btnDelete').addEventListener('click', () => {
  if (!editId) return;
  state.lessons = state.lessons.filter((l) => l.id !== editId);
  save();
  closeDialog();
  render();
});

$('#dlgClose').addEventListener('click', closeDialog);
$('#dlgCancel').addEventListener('click', closeDialog);
dlg.addEventListener('click', (e) => { if (e.target === dlg) closeDialog(); });

/* ---------------- PDF import ---------------- */

const DAY_WORDS = [
  ['понедельник', 0], ['вторник', 1], ['среда', 2], ['среду', 2], ['среды', 2],
  ['четверг', 3], ['пятница', 4], ['пятницу', 4], ['суббота', 5], ['субботу', 5], ['воскресенье', 6],
];
const SHORT_DAYS = { пн: 0, вт: 1, ср: 2, чт: 3, пт: 4, сб: 5, вс: 6 };
const SHORT_RE = /(?<![\p{L}])(пн|вт|ср|чт|пт|сб|вс)(?![\p{L}])/iu;
const DAY_WORD_RE = /(?<![\p{L}])(понедельник|вторник|среда|среду|среды|четверг|пятница|пятницу|суббота|субботу|воскресенье|пн|вт|ср|чт|пт|сб|вс)(?![\p{L}])/giu;
const TIME_RE = /(\d{1,2})[:.](\d{2})/g;
const DATE_RE = /(?<!\d)(\d{1,2})[.\/](\d{1,2})(?:[.\/](\d{2,4}))?(?!\d)/;

/* "08.12" or "08.12.2026" -> weekday index 0..6 (Mon..Sun). */
function weekdayFromDate(text) {
  const m = String(text).match(DATE_RE);
  if (!m) return -1;
  const day = Number(m[1]);
  const month = Number(m[2]);
  if (day < 1 || day > 31 || month < 1 || month > 12) return -1;
  let year = m[3] ? Number(m[3]) : new Date().getFullYear();
  if (year < 100) year += 2000;
  const date = new Date(year, month - 1, day);
  if (date.getMonth() !== month - 1) return -1;
  return (date.getDay() + 6) % 7;
}

function dayFromText(text) {
  const low = text.toLowerCase();
  for (const [word, idx] of DAY_WORDS) if (low.includes(word)) return idx;
  const m = low.match(SHORT_RE);
  return m ? SHORT_DAYS[m[1].toLowerCase()] : -1;
}

function cleanName(text) {
  return text
    .replace(TIME_RE, ' ')
    .replace(DAY_WORD_RE, ' ')
    .replace(/[–—]/g, ' ')
    .replace(/(?<![\p{L}])(кабинет|класс|каб|ауд|кл)\.?\s*\d+[а-я]?/giu, ' ')
    .replace(/(?<![\p{L}])(спортзал|зал)(?![\p{L}])/giu, ' ')
    .replace(/(?<![\p{L}\d])\d{1,4}[а-я]?(?![\p{L}\d])/giu, ' ')
    .replace(/[|;•·]+/g, ' ')
    .replace(/^[\s.,:–—-]+|[\s.,:–—-]+$/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

/* ---------- PDF text layout: lines and week tables ---------- */

const DAY_ONLY_RE = /^(понедельник|вторник|среда|четверг|пятница|суббота|воскресенье|пн|вт|ср|чт|пт|сб|вс)$/i;
const TIME_ONLY_RE = /^\d{1,2}[:.]\d{2}(\s*[-–—]\s*\d{1,2}[:.]\d{2})?$/;
const DAY_FULL_MAP = { понедельник: 0, вторник: 1, среда: 2, четверг: 3, пятница: 4, суббота: 5, воскресенье: 6 };

function normalizeItems(raw) {
  return raw
    .map((it) => ({
      x: it.transform[4],
      y: it.transform[5],
      width: it.width || 0,
      page: it.page || 1,
      str: (it.str || '').replace(/\u00a0/g, ' ').trim(),
    }))
    .filter((it) => it.str);
}

/* One text run can hold two cells that sit close. Cut it at the column edges. */
function splitByColumns(it, centers, gap) {
  const w = it.width || 0;
  if (w <= 0) return [{ x: it.x, str: it.str, split: false }];
  // A normal cell is narrower than the column. Split only when the run is clearly wider.
  if (w <= gap * 1.15) return [{ x: it.x + w / 2, str: it.str, split: false }];

  const left = it.x;
  const right = left + w;
  // The next cell starts near its column header, so cut there.
  const cuts = centers.filter((c) => c > left + 4 && c < right - 4);
  if (!cuts.length) return [{ x: left + w / 2, str: it.str, split: false }];

  const bounds = [left, ...cuts, right];
  const len = it.str.length;
  const parts = [];
  for (let i = 0; i < bounds.length - 1; i++) {
    const from = i === 0 ? 0 : cutIndex(it.str, left, w, bounds[i]);
    const to = i === bounds.length - 2 ? len : cutIndex(it.str, left, w, bounds[i + 1]);
    const str = it.str.slice(from, to).trim();
    if (str) parts.push({ x: (bounds[i] + bounds[i + 1]) / 2, str, split: true });
  }
  return parts;
}

/* Place the cut on a capital letter when one is close: subject names start that way. */
function cutIndex(str, left, width, x) {
  const guess = Math.round(((x - left) / width) * str.length);
  for (const step of [0, 1, -1, 2, -2, 3, -3]) {
    const i = guess + step;
    if (i > 0 && i < str.length && /[A-ZА-ЯЁ]/u.test(str[i]) && /[a-zа-яё]/u.test(str[i - 1])) return i;
  }
  return guess;
}

function standaloneDay(text) {
  const t = text.toLowerCase().replace(/[.,:]/g, '').trim();
  if (!DAY_ONLY_RE.test(t)) return -1;
  if (DAY_FULL_MAP[t] !== undefined) return DAY_FULL_MAP[t];
  return SHORT_DAYS[t] !== undefined ? SHORT_DAYS[t] : -1;
}

/* A header cell may hold "Пн", "Пн 08.12" or only "08.12". */
function dayFromHeader(text) {
  const str = String(text).replace(/\u00a0/g, ' ').trim();
  if (!str) return -1;
  const exact = standaloneDay(str);
  if (exact >= 0) return exact;
  if (/\d{1,2}:\d{2}/.test(str)) return -1; // an hour, not a date
  const word = dayFromText(str);
  if (word >= 0) return word;
  return weekdayFromDate(str);
}

/* Dates near the day headers fix the column when the header text is wrong. */
function refineDaysWithDates(items, cols) {
  if (!cols.length) return cols;
  const headerY = cols.reduce((sum, c) => sum + c.y, 0) / cols.length;
  const centers = cols.map((c) => c.x);
  const gaps = centers.slice(1).map((x, i) => x - centers[i]);
  const step = gaps.length ? Math.min(...gaps) : 120;

  const marks = [];
  for (const it of items) {
    if (Math.abs(it.y - headerY) > 26) continue;
    const day = weekdayFromDate(it.str);
    if (day < 0) continue;
    marks.push({ x: it.x + (it.width || 0) / 2, day });
  }
  if (!marks.length) return cols;

  const used = new Set();
  return cols.map((c) => {
    let best = null;
    let bestD = Infinity;
    for (const mark of marks) {
      if (used.has(mark)) continue;
      const d = Math.abs(mark.x - c.x);
      if (d < bestD && d <= step * 0.6) { bestD = d; best = mark; }
    }
    if (!best) return c;
    used.add(best);
    return { ...c, day: best.day };
  });
}

function timesOf(text) {
  return [...text.matchAll(TIME_RE)]
    .map((m) => ({ hour: Number(m[1]), min: Number(m[2]) }))
    .filter((t) => t.hour < 24 && t.min < 60)
    .map((t) => String(t.hour).padStart(2, '0') + ':' + String(t.min).padStart(2, '0'));
}

function dedupeRows(found) {
  const seen = new Set();
  return found.filter((r) => {
    const k = r.day + '|' + r.start + '|' + r.name.toLowerCase();
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  }).sort((a, b) => a.day - b.day || a.start.localeCompare(b.start));
}

/* Group text items into lines, top to bottom. */
function itemsToLines(items) {
  const rows = new Map();
  for (const it of items) {
    let key = null;
    for (const k of rows.keys()) if (Math.abs(k - it.y) <= 3) { key = k; break; }
    if (key === null) { key = it.y; rows.set(key, []); }
    rows.get(key).push(it);
  }
  return [...rows.entries()]
    .sort((a, b) => b[0] - a[0])
    .map(([, arr]) => arr.sort((a, b) => a.x - b.x).map((o) => o.str).join(' ').replace(/\s+/g, ' ').trim());
}

/* Day names that sit in one header row, left to right. */
function dayColumns(items) {
  const heads = items.map((it) => ({ x: it.x + (it.width || 0) / 2, y: it.y, str: it.str, day: dayFromHeader(it.str) }));
  const buckets = new Map();
  for (const h of heads) {
    if (h.day < 0) continue;
    const key = Math.round(h.y / 8);
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key).push(h);
  }
  let best = [];
  for (const arr of buckets.values()) {
    const byDay = new Map();
    for (const h of arr) if (!byDay.has(h.day)) byDay.set(h.day, h);
    if (byDay.size > best.length) best = [...byDay.values()];
  }
  return best.sort((a, b) => a.x - b.x);
}

/* A week table: days in columns, one row per time slot. */
function parseTable(items, cols) {
  const headerY = cols.reduce((sum, c) => sum + c.y, 0) / cols.length;
  const centers = cols.map((c) => c.x);
  const gaps = centers.slice(1).map((x, i) => x - centers[i]);
  const maxGap = gaps.length ? Math.min(...gaps) : 120;

  const nearest = (x) => {
    let best = -1;
    let bestD = Infinity;
    centers.forEach((cx, i) => {
      const d = Math.abs(cx - x);
      if (d < bestD) { bestD = d; best = i; }
    });
    return { index: best, dist: bestD };
  };

  const dayFor = (x) => {
    const n = nearest(x);
    return n.dist <= maxGap * 0.95 ? cols[n.index].day : -1;
  };

  const dayForExact = (x) => {
    const n = nearest(x);
    return n.index >= 0 ? cols[n.index].day : -1;
  };

  const timeLabels = items
    .filter((it) => TIME_ONLY_RE.test(it.str))
    .map((it) => ({ y: it.y, times: timesOf(it.str) }))
    .filter((t) => t.times.length);

  const cells = new Map();
  for (const it of items) {
    if (Math.abs(it.y - headerY) < 6) continue;
    for (const part of splitByColumns(it, centers, maxGap)) {
      const day = part.split ? dayForExact(part.x) : dayFor(part.x);
      if (day < 0) continue;
      const key = day + '|' + Math.round(it.y / 3);
      if (!cells.has(key)) cells.set(key, []);
      cells.get(key).push({ x: part.x, str: part.str });
    }
  }

  const found = [];
  for (const [key, arr] of cells) {
    const [dayStr, yStr] = key.split('|');
    const y = Number(yStr) * 3;
    const text = arr.sort((a, b) => a.x - b.x).map((o) => o.str).join(' ');

    let times = timesOf(text);
    if (!times.length) {
      let near = null;
      let nd = Infinity;
      for (const tl of timeLabels) {
        const d = Math.abs(tl.y - y);
        if (d < nd) { nd = d; near = tl; }
      }
      if (near && nd <= 6) times = near.times;
    }
    if (!times.length) continue;

    const name = cleanName(text);
    if (name.length < 2 || !/[\p{L}]/u.test(name)) continue;

    const start = times[0];
    let end = times[1] || plusMinutes(start, 45);
    if (end <= start) end = plusMinutes(start, 45);
    found.push({ day: Number(dayStr), name, start, end });
  }

  return dedupeRows(found);
}

function parseLines(lines) {
  const found = [];
  let day = -1;

  for (const raw of lines) {
    const line = raw.replace(/\s+/g, ' ').trim();
    if (!line) continue;

    const d = dayFromText(line);
    if (d >= 0) day = d;

    const times = timesOf(line);
    if (!times.length) continue;

    const start = times[0];
    let end = times[1] || plusMinutes(start, 45);
    if (end <= start) end = plusMinutes(start, 45);

    const name = cleanName(line);
    if (name.length < 2 || !/[\p{L}]/u.test(name)) continue;

    found.push({ day: day >= 0 ? day : 0, name, start, end });
  }

  return dedupeRows(found);
}

/* Each PDF page holds one or more days: a day header and the lesson rows under it. */
function pageOf(it) {
  return it.page || 1;
}

/* Each name cell is centred on its time label, so split the lines between labels in order. */
function splitCells(lines, labels) {
  const n = lines.length;
  const m = labels.length;
  const INF = 1e9;
  const dp = Array.from({ length: m + 1 }, () => new Array(n + 1).fill(INF));
  const from = Array.from({ length: m + 1 }, () => new Array(n + 1).fill(0));
  dp[0][0] = 0;

  for (let k = 1; k <= m; k++) {
    for (let i = 0; i <= n; i++) {
      for (let j = 0; j <= i; j++) {
        if (dp[k - 1][j] >= INF) continue;
        let cost = 0;
        if (i > j) {
          let sum = 0;
          for (let t = j; t < i; t++) sum += lines[t].y;
          cost = Math.abs(sum / (i - j) - labels[k - 1].y) + (i - j) * 0.5;
        }
        const total = dp[k - 1][j] + cost;
        if (total < dp[k][i]) { dp[k][i] = total; from[k][i] = j; }
      }
    }
  }

  const result = new Map();
  let i = n;
  for (let k = m; k >= 1; k--) {
    const j = from[k][i];
    result.set(labels[k - 1], lines.slice(j, i));
    i = j;
  }
  return result;
}

function rowsOfDayBlock(items, header, bottom) {
  const day = weekdayFromDate(header.str) >= 0 ? weekdayFromDate(header.str) : dayFromText(header.str);
  if (day < 0) return [];

  const block = items.filter((it) => it.y < header.y - 2 && it.y > bottom + 2);
  const timed = block.filter((it) => timesOf(it.str).length && it.str.trim().length <= 18);
  if (!timed.length) return [];

  // Time labels sit in the left column. Keep the leftmost group.
  const minX = Math.min(...timed.map((it) => it.x));
  const labels = timed.filter((it) => it.x <= minX + 30).sort((a, b) => b.y - a.y);
  if (!labels.length) return [];

  /* The name column is the one right after the time labels; homework sits further right. */
  const nameFrom = minX + 32;
  const colX = [];
  for (const it of block) {
    if (it.x < nameFrom) continue;
    if (it.str.trim().length <= 18 && timesOf(it.str).length) continue;
    const col = colX.find((x) => Math.abs(x - it.x) <= 6);
    if (col === undefined) colX.push(it.x);
  }
  colX.sort((a, b) => a - b);
  const nameLeft = colX.length ? colX[0] - 6 : nameFrom;
  const nextCol = colX.find((x) => x > nameLeft + 45);
  const nameRight = nextCol ? nextCol - 8 : nameLeft + 220;

  const nameItems = block
    .filter((it) => it.x >= nameLeft && it.x <= nameRight && it.str.trim().length > 1)
    .sort((a, b) => b.y - a.y);

  const cells = splitCells(nameItems, labels.slice().sort((a, b) => b.y - a.y));

  const nameFor = (label) => {
    const cell = cells.get(label) || [];
    return cell.slice().sort((a, b) => b.y - a.y || a.x - b.x).map((it) => it.str).join(' ');
  };

  const found = [];
  labels.forEach((label) => {
    const text = nameFor(label);

    const times = timesOf(label.str);
    if (!times.length) return;
    const name = cleanName(text);
    if (name.length < 2 || !/[\p{L}]/u.test(name)) return;

    const start = times[0];
    let end = times[1] || plusMinutes(start, 45);
    if (end <= start) end = plusMinutes(start, 45);
    found.push({ day, name, start, end });
  });
  return found;
}

/* Days that are written as a header inside the page, each with its own rows. */
function parseDayBlocks(items) {
  const pages = new Map();
  for (const it of items) {
    const p = pageOf(it);
    if (!pages.has(p)) pages.set(p, []);
    pages.get(p).push(it);
  }

  const found = [];
  for (const pageItems of pages.values()) {
    const headers = pageItems
      .filter((it) => it.str.length <= 32 && dayFromText(it.str) >= 0 && !/\d{1,2}:\d{2}/.test(it.str))
      .sort((a, b) => b.y - a.y);
    headers.forEach((header, i) => {
      const bottom = i + 1 < headers.length ? headers[i + 1].y : -Infinity;
      found.push(...rowsOfDayBlock(pageItems, header, bottom));
    });
  }
  return dedupeRows(found);
}

function parsePdfItems(raw) {
  const items = normalizeItems(raw);
  const blocks = parseDayBlocks(items);
  if (blocks.length >= 2) return blocks;
  const cols = refineDaysWithDates(items, dayColumns(items));
  if (cols.length >= 2) {
    const table = parseTable(items, cols);
    if (table.length >= 2) return table;
  }
  return parseLines(itemsToLines(items));
}

async function readPdf(file) {
  if (!window.pdfjsLib) throw new Error('Не удалось загрузить средство чтения PDF. Файл vendor/pdf.min.js не найден.');
  window.pdfjsLib.GlobalWorkerOptions.workerSrc = new URL('vendor/pdf.worker.min.js', location.href).href;

  const buf = await file.arrayBuffer();
  const pdf = await window.pdfjsLib.getDocument({ data: buf }).promise;
  const items = [];
  for (let p = 1; p <= pdf.numPages; p++) {
    const page = await pdf.getPage(p);
    const content = await page.getTextContent({ disableCombineTextItems: true });
    for (const it of content.items) items.push({ ...it, page: p });
  }
  return items;
}

let importRows = [];
const impDialog = $('#importDialog');

/* Day name plus its date in the shown week, so the place is clear. */
function dayOptionLabel(j) {
  const monday = startOfWeek(new Date());
  const d = new Date(monday);
  d.setDate(monday.getDate() + j);
  return `${DAYS_SHORT[j]} ${d.getDate()}`;
}

function renderImportRows() {
  $('#impTable').innerHTML = importRows.map((r, i) => `<div class="imp-row" data-i="${i}">
    <input type="checkbox" class="imp-on" ${r.on ? 'checked' : ''} title="Добавить">
    <select class="imp-day">${DAYS_FULL.map((d, j) => `<option value="${j}" ${r.day === j ? 'selected' : ''}>${dayOptionLabel(j)}</option>`).join('')}</select>
    <input class="imp-name" value="${esc(r.name)}">
    <input type="time" class="imp-start" value="${r.start}">
    <input type="time" class="imp-end" value="${r.end}">
  </div>`).join('');
}

function showImportError(text) {
  const err = $('#impErr');
  err.textContent = text;
  err.classList.remove('hidden');
  $('#impApply').disabled = true;
  $('#impTable').innerHTML = '';
}

function openImport(rows) {
  importRows = rows
    .map((r) => ({ ...r, on: true }))
    .sort((a, b) => a.day - b.day || a.start.localeCompare(b.start));
  $('#impErr').classList.add('hidden');
  $('#impApply').disabled = false;
  const days = new Set(rows.map((r) => r.day)).size;
  $('#impNote').textContent = rows.length
    ? `Нашёл ${rows.length} занятий на ${days} ${days === 1 ? 'день' : 'дней'}. Проверьте строки и нажмите «Добавить».`
    : 'Занятия не найдены.';
  renderImportRows();
  if (!rows.length) showImportError('Не нашёл занятия. Нужен текст с временем вида 09:00 и названием предмета.');
  impDialog.showModal();
}

async function handlePdf(file) {
  importRows = [];
  $('#impErr').classList.add('hidden');
  $('#impTable').innerHTML = '';
  $('#impNote').textContent = 'Читаю файл…';
  $('#impApply').disabled = true;
  impDialog.showModal();

  try {
    const items = await readPdf(file);
    const rows = parsePdfItems(items);
    openImport(rows);
    if (!items.length) showImportError('В PDF нет текста. Похоже, это скан или картинка — такой файл прочитать нельзя.');
  } catch (err) {
    $('#impNote').textContent = 'Не получилось прочитать файл.';
    showImportError(err && err.message ? err.message : 'Не получилось прочитать PDF.');
  }
}

$('#btnImport').addEventListener('click', () => {
  if (!window.pdfjsLib) {
    importRows = [];
    impDialog.showModal();
    $('#impNote').textContent = 'Импорт недоступен.';
    showImportError('Не удалось загрузить средство чтения PDF. Файл vendor/pdf.min.js не найден.');
    return;
  }
  $('#filePdf').click();
});

$('#filePdf').addEventListener('change', (e) => {
  const file = e.target.files && e.target.files[0];
  e.target.value = '';
  if (file) handlePdf(file);
});

$('#impApply').addEventListener('click', () => {
  const rows = $$('.imp-row').map((row) => ({
    on: $('.imp-on', row).checked,
    day: Number($('.imp-day', row).value),
    name: $('.imp-name', row).value.trim(),
    start: $('.imp-start', row).value,
    end: $('.imp-end', row).value,
  })).filter((r) => r.on && r.name && r.start && r.end);

  let added = 0;
  rows.forEach((r) => {
    const nameKey = r.name.toLowerCase();
    const dup = state.lessons.some((l) => l.day === r.day && l.start === r.start && subjectOf(l).name.toLowerCase() === nameKey);
    if (dup) return;

    const subject = findOrCreateSubject(r.name);
    state.lessons.push({
      id: uid(),
      subjectId: subject.id,
      day: r.day,
      type: 'Урок',
      start: r.start,
      end: r.end > r.start ? r.end : plusMinutes(r.start, 45),
      room: '',
      homework: '',
      done: false,
    });
    added++;
  });

  save();
  impDialog.close();
  render();
  showView('schedule');
  if (rows.length && !added) alert('Эти занятия уже есть в расписании.');
});

$('#impClose').addEventListener('click', () => impDialog.close());
$('#impCancel').addEventListener('click', () => impDialog.close());
impDialog.addEventListener('click', (e) => { if (e.target === impDialog) impDialog.close(); });

/* ---------------- copy of the schedule in a file ---------------- */

function backupName() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  return `mesh-kopiya-${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}.json`;
}

$('#btnBackup').addEventListener('click', () => {
  const blob = new Blob([JSON.stringify(state, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = backupName();
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

$('#btnRestore').addEventListener('click', () => $('#fileBackup').click());

$('#fileBackup').addEventListener('change', async (e) => {
  const file = e.target.files && e.target.files[0];
  e.target.value = '';
  if (!file) return;
  try {
    const data = JSON.parse(await file.text());
    if (!isState(data)) throw new Error('Это не копия расписания Меш.');
    if (!confirm('Заменить текущее расписание копией из файла?')) return;
    state = {
      subjects: data.subjects.filter((s) => s && s.id && s.name),
      lessons: data.lessons.filter((l) => l && l.id && l.subjectId && l.start && l.end),
    };
    save();
    render();
    showView('schedule');
    alert(`Расписание загружено: ${state.lessons.length} занятий.`);
  } catch (err) {
    alert('Не получилось открыть копию. ' + (err && err.message ? err.message : ''));
  }
});

/* ---------------- events ---------------- */

document.addEventListener('click', (e) => {
  const lesson = e.target.closest('.lesson');
  if (lesson) { openLesson(lesson.dataset.id); return; }

  const addMini = e.target.closest('.add-mini');
  if (addMini) { openLesson(null, Number(addMini.dataset.day)); return; }

  const clearDay = e.target.closest('[data-clear-day]');
  if (clearDay) {
    const day = Number(clearDay.dataset.clearDay);
    const count = state.lessons.filter((l) => l.day === day).length;
    if (!count) return;
    const ok = confirm(`Удалить все занятия в этот день? Их ${count}.`);
    if (!ok) return;
    state.lessons = state.lessons.filter((l) => l.day !== day);
    save();
    render();
    return;
  }

  const delSubj = e.target.closest('[data-del-subj]');
  if (delSubj) {
    const id = delSubj.dataset.delSubj;
    const s = state.subjects.find((x) => x.id === id);
    const count = state.lessons.filter((l) => l.subjectId === id).length;
    const ok = confirm(`Удалить предмет «${s ? s.name : ''}»?` + (count ? ` Вместе с ${count} занятиями.` : ''));
    if (!ok) return;
    state.subjects = state.subjects.filter((x) => x.id !== id);
    state.lessons = state.lessons.filter((l) => l.subjectId !== id);
    save();
    render();
    return;
  }

  const toggle = e.target.closest('[data-toggle]');
  if (toggle) {
    const l = state.lessons.find((x) => x.id === toggle.dataset.toggle);
    if (!l) return;
    l.done = toggle.checked;
    save();
    render();
  }
});

function showView(name) {
  $$('.nav-item').forEach((b) => b.classList.toggle('on', b.dataset.view === name));
  $('#view-schedule').classList.toggle('hidden', name !== 'schedule');
  $('#view-subjects').classList.toggle('hidden', name !== 'subjects');
}

$('#btnAdd').addEventListener('click', () => openLesson(null, todayIdx()));

$$('.nav-item').forEach((btn) => btn.addEventListener('click', () => showView(btn.dataset.view)));

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    if (dlg.open) closeDialog();
    else if (impDialog.open) impDialog.close();
  }
});

render();
