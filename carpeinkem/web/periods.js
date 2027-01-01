// Period tracking: locking the dates, and working out the next ones. It all happens in the browser. The server only ever
// gets the locked box, so nothing here may send a passphrase, a recovery code or a date anywhere.
//
// The dates are locked with a random key (AES-GCM). That key is in the box twice: locked with the passphrase, and locked
// with the recovery code. Either one opens it, and a new passphrase only has to lock the key again.
const Periods = (() => {
  const ROUNDS = 600000, PAGE = 4096, LETTERS = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';  // no I, L, O or U, which are easy to mix up
  const LONGEST = 30, STILL = 10, RECENT = 6, MOST = 1000;  // days in one, days before an open one counts as over, cycles to guess from
  const random = n => crypto.getRandomValues(new Uint8Array(n));
  const pack = bytes => { let s = ''; for (const b of new Uint8Array(bytes)) s += String.fromCharCode(b); return btoa(s); };
  const unpack = text => Uint8Array.from(atob(text), c => c.charCodeAt(0));

  // Locking

  async function keyFrom(secret, salt) {
    const start = await crypto.subtle.importKey('raw', new TextEncoder().encode(secret), 'PBKDF2', false, ['deriveKey']);
    return crypto.subtle.deriveKey({ name: 'PBKDF2', hash: 'SHA-256', salt, iterations: ROUNDS }, start, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
  }
  const datesKey = key => crypto.subtle.importKey('raw', key, 'AES-GCM', false, ['encrypt', 'decrypt']);
  const readCode = text => text.toUpperCase().replace(/[^0-9A-Z]/g, '').replace(/O/g, '0').replace(/[IL]/g, '1');
  const readWords = text => text.normalize('NFKC');

  async function lockKey(key, secret) {
    const salt = random(16), iv = random(12);
    return { salt: pack(salt), iv: pack(iv), key: pack(await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, await keyFrom(secret, salt), key)) };
  }
  async function lockDates(key, dates) {
    const text = JSON.stringify(dates), iv = random(12);
    const padded = new TextEncoder().encode(text.padEnd(Math.ceil(text.length / PAGE) * PAGE));  // the size would say how many there are
    return { iv: pack(iv), data: pack(await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, await datesKey(key), padded)) };
  }
  function newCode() {
    const code = [...random(24)].map(b => LETTERS[b % 32]).join('');
    return code.match(/.{4}/g).join('-');
  }
  async function create(words) {
    const key = random(32), code = newCode();
    return { key, code, box: { v: 1, pass: await lockKey(key, readWords(words)), code: await lockKey(key, readCode(code)), dates: await lockDates(key, []) } };
  }
  // The key and the dates, or null if the passphrase or code is wrong.
  async function open(box, typed, withCode = false) {
    const part = withCode ? box.code : box.pass;
    try {
      const outer = await keyFrom(withCode ? readCode(typed) : readWords(typed), unpack(part.salt));
      const key = new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: unpack(part.iv) }, outer, unpack(part.key)));
      const dates = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: unpack(box.dates.iv) }, await datesKey(key), unpack(box.dates.data));
      return { key, dates: JSON.parse(new TextDecoder().decode(dates)) };
    } catch { return null; }
  }
  const withDates = async (box, key, dates) => ({ ...box, dates: await lockDates(key, dates) });
  const withWords = async (box, key, words) => ({ ...box, pass: await lockKey(key, readWords(words)) });
  async function withNewCode(box, key) {
    const code = newCode();
    return { code, box: { ...box, code: await lockKey(key, readCode(code)) } };
  }

  // Dates. A day is written like 2026-12-31. A period is its first and last day, and the last is empty until it's over.

  const number = day => Date.parse(day + 'T00:00Z') / 86400000, dayOf = n => new Date(n * 86400000).toISOString().slice(0, 10);
  const plus = (day, n) => dayOf(number(day) + n), between = (a, b) => number(b) - number(a);
  const real = day => /^\d{4}-\d\d-\d\d$/.test(day) && !isNaN(number(day)) && dayOf(number(day)) === day;
  const middle = list => [...list].sort((a, b) => a - b)[Math.floor((list.length - 1) / 2)];

  // The list with one added, or changed if `insteadOf` is its first day. Throws an Error with what to tell the person.
  function put(dates, first, last, today, insteadOf = '') {
    if (!real(first) || last && !real(last)) throw new Error('Check the dates.');
    if (first > today || last > today) throw new Error('Use days up to today. The ones ahead are worked out for you.');
    if (first < '1970') throw new Error('Check the year.');
    if (last && last < first) throw new Error('The last day is before the first one.');
    if (last && between(first, last) >= LONGEST) throw new Error(`That's more than ${LONGEST} days. Check the months.`);
    const others = dates.filter(p => p[0] !== insteadOf);
    if (others.length >= MOST) throw new Error("That's the most this page can hold. Remove an old one first.");
    for (const [a, b] of others) {
      if (!b && first > a) throw new Error('The one before has no last day yet. Add that first.');
      if (a <= (last || first) && first <= (b || a)) throw new Error("Those days overlap with one that's already here. Change that one instead.");
      if (!last && a > first) throw new Error("There's a later one already, so this one needs a last day.");
    }
    return [...others, [first, last || '']].sort((x, y) => x[0] < y[0] ? -1 : 1);
  }

  // What to say about now and what's next: a guess from these dates alone. `day` is which day of a period it is, or 0. `expected`
  // is the first and last day of the next one, or null with fewer than two to go by, or when it's so late that one is probably missing.
  function outlook(dates, today) {
    const found = { day: 0, open: '', expected: null, cycle: 0, low: 0, high: 0, cycles: dates.slice(1).map((p, i) => between(dates[i][0], p[0])) };
    if (!dates.length) return found;
    const [first, last] = dates.at(-1), recent = found.cycles.slice(-RECENT);
    if (!last) found.open = first;
    if (today <= (last || plus(first, STILL - 1))) found.day = between(first, today) + 1;
    if (recent.length) {
      // The middle one: a period that wasn't added makes a cycle twice as long, which would throw off an average.
      const cycle = middle(recent), lengths = dates.filter(p => p[1]).slice(-RECENT).map(p => between(...p) + 1), start = plus(first, cycle);
      Object.assign(found, { cycle, low: Math.min(...recent), high: Math.max(...recent) });
      if (between(start, today) <= cycle) found.expected = [start, plus(start, (lengths.length ? middle(lengths) : 5) - 1)];
    }
    return found;
  }

  // Last month, this one and the next. Each has its weeks, with null for days of other months. `weekStart` is 0 for Monday.
  function months(dates, expected, today, weekStart) {
    const inside = (day, a, b) => a <= day && day <= b, [year, month] = today.split('-').map(Number);
    const kind = day => dates.some(([a, b]) => inside(day, a, b || (plus(a, STILL - 1) < today ? plus(a, STILL - 1) : today))) ? 'on'
      : expected && day >= today && inside(day, ...expected) ? 'maybe' : '';
    return [-1, 0, 1].map(n => {
      const start = new Date(Date.UTC(year, month - 1 + n, 1)), first = start.toISOString().slice(0, 10), days = new Date(Date.UTC(year, month + n, 0)).getUTCDate();
      const cells = [...Array((start.getUTCDay() + 6 - weekStart) % 7).fill(null), ...Array.from({ length: days }, (_, i) => ({ day: plus(first, i), kind: kind(plus(first, i)) }))];
      while (cells.length % 7) cells.push(null);
      return { first, weeks: Array.from({ length: cells.length / 7 }, (_, i) => cells.slice(i * 7, i * 7 + 7)) };
    });
  }

  // What someone saves for themselves, as a spreadsheet. The browser makes it, so it never comes from the server or goes there.
  const copy = dates => ['First day,Last day', ...dates.map(p => p.join(','))].join('\r\n') + '\r\n';

  return { copy, create, open, withDates, withWords, withNewCode, put, outlook, months, between };
})();
if (typeof module !== 'undefined') module.exports = Periods;
