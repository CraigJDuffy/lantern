/* Lantern: a short text as a QR code. Up to 42 characters in the size called version 3 (29 x 29) with error correction M, up to 78 in version 4 (33 x 33) with L; no more than that. */
window.QR = (function () {
  'use strict';
  var N, DATA, MORE, LEVEL, exp = [], log = [];
  function size(len) { N = len <= 42 ? 29 : 33; DATA = len <= 42 ? 44 : 80; MORE = len <= 42 ? 26 : 20; LEVEL = len <= 42 ? 0 : 1; return len <= 78; }
  for (var i = 0, x = 1; i < 255; i++) { exp[i] = x; log[x] = i; x = x << 1 ^ (x & 128 ? 285 : 0); }
  function mul(a, b) { return a && b ? exp[(log[a] + log[b]) % 255] : 0; }
  function two(n, len) { return ('000000000000000' + n.toString(2)).slice(-len); }

  /* The text as 44 or 80 bytes (kind, length, characters, padding), then 26 or 20 more with which a smudged picture can still be read. */
  function bytes(text) {
    var bits = '0100' + two(text.length, 8), out = [], gen = [1], rest, i, j;
    for (i = 0; i < text.length; i++) bits += two(text.charCodeAt(i) & 255, 8);
    bits += '0000'; while (bits.length % 8) bits += '0';
    for (i = 0; i < bits.length && out.length < DATA; i += 8) out.push(parseInt(bits.substr(i, 8), 2));
    for (i = 0; out.length < DATA; i++) out.push(i % 2 ? 17 : 236);
    for (i = 0; i < MORE; i++) { gen.push(0); for (j = gen.length - 1; j > 0; j--) gen[j] ^= mul(gen[j - 1], exp[i]); }      // (x - a^0)(x - a^1)…, highest power first
    rest = out.concat(gen.slice(1).map(function () { return 0; }));
    for (i = 0; i < DATA; i++) { var lead = rest[i]; if (lead) for (j = 0; j < gen.length; j++) rest[i + j] ^= mul(gen[j], lead); }
    return out.concat(rest.slice(DATA));
  }
  var MASKS = [function (r, c) { return (r + c) % 2; }, function (r) { return r % 2; }, function (r, c) { return c % 3; }, function (r, c) { return (r + c) % 3; }, function (r, c) { return ((r >> 1) + Math.floor(c / 3)) % 2; },
    function (r, c) { return r * c % 2 + r * c % 3; }, function (r, c) { return (r * c % 2 + r * c % 3) % 2; }, function (r, c) { return ((r + c) % 2 + r * c % 3) % 2; }];

  function draw(data, mask) {
    var g = [], own = [], r, c, i;
    for (r = 0; r < N; r++) { g.push([]); own.push([]); for (c = 0; c < N; c++) { g[r].push(0); own[r].push(0); } }
    var set = function (r, c, on) { if (r >= 0 && c >= 0 && r < N && c < N) { g[r][c] = on ? 1 : 0; own[r][c] = 1; } };
    for (i = 0; i < N; i++) { set(6, i, i % 2 === 0); set(i, 6, i % 2 === 0); }
    [[3, 3], [3, N - 4], [N - 4, 3]].forEach(function (p) { for (r = -4; r <= 4; r++) for (c = -4; c <= 4; c++) { i = Math.max(Math.abs(r), Math.abs(c)); set(p[0] + r, p[1] + c, i !== 2 && i !== 4); } });      // the three big squares
    for (r = -2; r <= 2; r++) for (c = -2; c <= 2; c++) set(N - 7 + r, N - 7 + c, Math.max(Math.abs(r), Math.abs(c)) !== 1);                                                                                            // and the small one
    /* which correction and which mask, twice */
    var f = LEVEL << 3 | mask, rem = f; for (i = 0; i < 10; i++) rem = rem << 1 ^ (rem >> 9 ? 1335 : 0);
    f = (f << 10 | rem) ^ 21522; var bit = function (i) { return f >> i & 1; };
    for (i = 0; i < 6; i++) set(i, 8, bit(i));
    set(7, 8, bit(6)); set(8, 8, bit(7)); set(8, 7, bit(8)); for (i = 9; i < 15; i++) set(8, 14 - i, bit(i));
    for (i = 0; i < 8; i++) set(8, N - 1 - i, bit(i));
    for (i = 8; i < 15; i++) set(N - 15 + i, 8, bit(i));
    set(N - 8, 8, 1);
    /* the bytes in a zigzag, two columns at a time, from the right */
    var n = 0, up = true;
    for (var right = N - 1; right > 0; right -= 2, up = !up) {
      if (right === 6) right = 5;
      for (i = 0; i < N; i++) for (var j = 0; j < 2; j++) {
        r = up ? N - 1 - i : i; c = right - j; if (own[r][c]) continue;
        g[r][c] = (n < data.length * 8 ? data[n >> 3] >> 7 - n % 8 & 1 : 0) ^ (MASKS[mask](r, c) ? 0 : 1); n++;
      }
    }
    return g.map(function (l) { return l.join(''); });
  }
  /* How hard is it to read? Long runs, blocks of one colour, and what looks like one of the big squares. */
  function cost(rows) {
    var cols = rows.map(function (l, i) { return rows.map(function (r) { return r[i]; }).join(''); }), sum = 0, dark = rows.join('').split('1').length - 1;
    rows.concat(cols).forEach(function (l) {
      (l.match(/0{5,}|1{5,}/g) || []).forEach(function (m) { sum += m.length - 2; });
      for (var i = 0; i + 11 <= N; i++) if (/^(10111010000|00001011101)$/.test(l.substr(i, 11))) sum += 40;
    });
    for (var r = 1; r < N; r++) for (var c = 1; c < N; c++) if (rows[r][c] === rows[r - 1][c] && rows[r][c] === rows[r][c - 1] && rows[r][c] === rows[r - 1][c - 1]) sum += 3;
    return sum + 10 * Math.floor(Math.abs(dark * 20 / (N * N) - 10));
  }
  function make(text) {                                        // -> rows of '1' (dark) and '0', or null
    if (!size(text.length)) return null;
    var data = bytes(text);
    return MASKS.map(function (m, i) { return draw(data, i); }).map(function (g) { return [cost(g), g]; }).reduce(function (a, b) { return b[0] < a[0] ? b : a; })[1];
  }
  /* The same as a picture, with the white margin it needs. */
  function svg(text) {
    var d = '', rows = make(text), all = N + 8; if (!rows) return '';
    rows.forEach(function (l, r) { l.replace(/1+/g, function (m, c) { d += 'M' + (c + 4) + ' ' + (r + 4) + 'h' + m.length + 'v1h-' + m.length + 'z'; }); });
    return '<svg viewBox="0 0 ' + all + ' ' + all + '" shape-rendering="crispEdges"><path fill="#fff" d="M0 0h' + all + 'v' + all + 'H0z"/><path d="' + d + '"/></svg>';
  }
  return { make: make, svg: svg };
})();
