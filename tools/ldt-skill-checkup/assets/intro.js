// 开场动画。整段由一条时间线算出来：render(毫秒) 只看这个数和页面大小，同一个数画出来的总是一样。
// 对外的接口是 window.lscIntro：duration、time、seek(毫秒)、play()、skip()、replay()。
// 说明都单独占一行：写进页面时按行去掉。
(function () {
  'use strict';

  const root = document.documentElement;
  const hero = document.querySelector('.hero');
  const source = document.getElementById('lsc-intro-data');
  if (!hero || !source) return;
  const data = JSON.parse(source.textContent);
  const cards = Array.from(hero.querySelectorAll('.lsc-card'));
  const stats = Array.from(hero.querySelectorAll('.lsc-stat'));
  const points = data.blocks.flatMap(function (block) { return block.points; });
  // 每个格子要落到自己的卡片上，对不上就不放。
  if (cards.length !== points.length || stats.length !== data.kinds.length + 2) return;

  // ── 演哪一档 ──
  // 三档的骨架一样：名字、扫描、数字、总评、落到报告上。后半段的节奏和重点不同，哪一级最重就演哪一级。
  const counts = {};
  data.kinds.forEach(function (kind) { counts[kind.css] = kind.count; });
  const act = counts['lsc-must'] ? 'must' : counts['lsc-suggest'] ? 'suggest' : 'good';
  const focus = 'lsc-' + act;
  const focused = points.filter(function (point) { return point.css === focus; }).length;
  // 大拇指和烟花只给总评最好的那一档。
  const cheering = act === 'good' && data.gradeKind === 'lsc-good';
  // 严重的格子多了，逐个停、逐个震会很吵，改成最后一起亮。
  const batch = act === 'must' && focused > 4;

  // ── 节奏，单位毫秒 ──
  // 调快慢只改这张表：每一步演多久，演完停多久。后面的时刻都由它往后累加。
  // 名字带 Hold 的是停留，让人看清画面上的字和数。
  const PACE = {
    must: {
      // 光扫过名字；名字亮着停；缩到左上角。
      sweep: 650, nameHold: 900, shrink: 420,
      // 空格子升起到开始扫。
      boardHold: 560,
      // 扫描一共多久；其中扫到严重的格子时停多久；同一行里相邻两格隔多久；每一格翻多久；curve 越大，前几行越慢。
      scan: 2600, stopHold: 420, flipGap: 62, flip: 340, curve: 1.22,
      // 全部翻完停；单独亮最重的那几格，亮着停。
      scannedHold: 650, focusHold: 1350,
      // 主数字出来到下一个；旁边两个的间隔；最后一个数字到要点那一排；数字全出来以后停。
      main: 750, side: 550, tally: 400, numbersHold: 900,
      // 章落下；盖好停；落到报告上以后，红卡多亮多久。
      press: 180, sealHold: 1600, haloHold: 700,
    },
    suggest: {
      sweep: 650, nameHold: 850, shrink: 420,
      boardHold: 560,
      scan: 2500, stopHold: 0, flipGap: 62, flip: 340, curve: 1.12,
      scannedHold: 450, focusHold: 1300,
      main: 750, side: 550, tally: 400, numbersHold: 900,
      press: 280, sealHold: 1500, haloHold: 0,
    },
    good: {
      sweep: 500, nameHold: 750, shrink: 360,
      boardHold: 480,
      scan: 1850, stopHold: 0, flipGap: 0, flip: 240, curve: 1.55,
      scannedHold: 0, focusHold: 1100,
      main: 700, side: 0, tally: 0, numbersHold: 950,
      press: 160, sealHold: 1900, haloHold: 0,
    },
  }[act];
  // 三档一样的动作：镜头拉回正面、格子收成一条、数字跳到位、拼成小图、放大到原位、光扫出报告。
  const MOVE = { pull: 440, gather: 400, count: 420, join: 440, grow: 460, wipe: 820 };

  // ── 时刻，由上面的表累加出来 ──
  const NAME = { sweep: [130, 130 + PACE.sweep], hit: 130 + PACE.sweep };
  NAME.shrink = [NAME.hit + PACE.nameHold, NAME.hit + PACE.nameHold + PACE.shrink];
  const BOARD = { rise: NAME.shrink[0] + 200, hold: PACE.stopHold, pace: PACE.curve };
  BOARD.scan = [BOARD.rise + PACE.boardHold, BOARD.rise + PACE.boardHold + PACE.scan];
  // 镜头在扫到最后一行时就开始往回拉。
  BOARD.pull = [BOARD.scan[1] - 100, BOARD.scan[1] - 100 + MOVE.pull];
  // 全绿的那一档不等镜头停稳，扫完紧跟着一起闪。
  BOARD.focus = act === 'good' ? BOARD.scan[1] + 40 : BOARD.pull[1] + PACE.scannedHold;
  const NUMBERS = { gather: BOARD.focus + PACE.focusHold };
  NUMBERS.main = NUMBERS.gather + MOVE.gather;
  // 主数字旁边有几个小的。
  const beside = { must: 2, suggest: counts['lsc-verify'] ? 2 : 1, good: 0 }[act];
  NUMBERS.side = [NUMBERS.main + PACE.main, NUMBERS.main + PACE.main + PACE.side].slice(0, beside);
  NUMBERS.tally = beside ? NUMBERS.side[beside - 1] + PACE.tally : NUMBERS.main + PACE.main;
  const SEAL = { fall: NUMBERS.tally + MOVE.count + PACE.numbersHold };
  SEAL.hit = SEAL.fall + PACE.press;
  // 收尾分三步：格子先拼成一张缩小的概览图，整张放大到原位，一道光从上往下扫，扫过的地方露出报告。
  const LAND = { start: SEAL.hit + PACE.sealHold };
  LAND.grow = [LAND.start + MOVE.join, LAND.start + MOVE.join + MOVE.grow];
  // 快放大到位时，光就开始扫。
  LAND.wipe = [LAND.grow[1] - 160, LAND.grow[1] - 160 + MOVE.wipe];
  const DURATION = LAND.wipe[1] + PACE.haloHold;

  // ── 算数 ──
  function clamp(x) { return x < 0 ? 0 : x > 1 ? 1 : x; }
  function part(t, from, to) { return clamp((t - from) / (to - from)); }
  function mix(a, b, p) { return a + (b - a) * p; }
  function easeOut(p) { return 1 - Math.pow(1 - p, 3); }
  function easeOutHard(p) { return p >= 1 ? 1 : 1 - Math.pow(2, -10 * p); }
  function easeInOut(p) { return p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2; }
  function easeInOutSoft(p) { return p * p * (3 - 2 * p); }
  // 弹几下停住。
  function spring(p) { return p >= 1 ? 1 : 1 - Math.exp(-6.5 * p) * Math.cos(11 * p); }
  // 过一点再回来。
  function easeBack(p) { return 1 + 2.4 * Math.pow(p - 1, 3) + 1.4 * Math.pow(p - 1, 2); }
  // 一下猛的，然后衰减。
  function kick(t, at, span) { return t < at ? 0 : Math.exp(-5 * (t - at) / span); }
  // 固定种子的随机数，每次画出来的火花都一样。
  function random(seed) {
    let a = seed;
    return function () {
      a = (a + 0x6D2B79F5) | 0;
      let n = Math.imul(a ^ (a >>> 15), 1 | a);
      n = (n + Math.imul(n ^ (n >>> 7), 61 | n)) ^ n;
      return ((n ^ (n >>> 14)) >>> 0) / 4294967296;
    };
  }

  const COLORS = {
    'lsc-must': '255,52,52', 'lsc-suggest': '255,180,40', 'lsc-verify': '64,146,255',
    'lsc-unchecked': '138,156,168', 'lsc-not-applicable': '104,118,128', 'lsc-good': '48,214,124',
  };
  const ICE = '130,205,255';
  const ORDER = Object.keys(COLORS);

  // ── 搭舞台 ──
  function element(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
  }
  function add(parent, tag, className, text) { return parent.appendChild(element(tag, className, text)); }

  // 大拇指：袖口、手、三道指缝。
  const THUMB = '<svg viewBox="0 0 100 100"><rect x="6" y="45" width="19" height="46" rx="5"/>' +
    '<path d="M31 47C42 42 47 31 48 17C49 6 65 6 67 19C68 28 66 35 63 42H84C94 42 95 55 87 57C94 60 92 71 85 72C90 75 88 85 81 85C84 90 80 95 73 95H51C42 95 37 92 31 90Z"/>' +
    '<path class="lsc-i-lines" d="M71 57H86M71 71.500H84M71 85H80"/></svg>';

  // 真卡片的复制品，去掉 id 和链接，不会被当成正文里的那一张。
  function copyOf(card) {
    const box = element('div', 'lsc-i-copy');
    const copy = card.cloneNode(true);
    [copy].concat(Array.from(copy.querySelectorAll('*'))).forEach(function (el) {
      ['id', 'href', 'title'].forEach(function (name) { el.removeAttribute(name); });
    });
    box.appendChild(copy);
    return box;
  }

  let stage = null;

  function build() {
    const el = element('div', 'lsc-intro');
    // 画面上的内容正文里都有，读屏软件直接读正文。
    el.setAttribute('aria-hidden', 'true');
    el.setAttribute('data-no-annotate', '');
    el.classList.toggle('lsc-i-batch', batch);
    const dark = add(el, 'div', 'lsc-i-dark');
    const canvas = add(dark, 'canvas');
    const world = add(el, 'div', 'lsc-i-world');
    // 扫描光单独一层，镜头和格子那层一样。放在一起的话，翻转的格子会把光切断。
    const light = add(el, 'div', 'lsc-i-world');
    const front = add(el, 'div', 'lsc-i-front');
    const s = { el: el, dark: dark, canvas: canvas, pen: canvas.getContext('2d'), world: world, light: light, front: front };

    s.title = add(front, 'div', 'lsc-i-title', data.title + ' · ' + data.date);
    s.version = add(front, 'div', 'lsc-i-version', data.version);
    s.name = add(front, 'div', 'lsc-i-name');

    s.rules = add(front, 'div', 'lsc-i-rules');
    const total = add(s.rules, 'p');
    total.append('规则');
    s.total = add(total, 'b');
    total.append('条');
    const by = add(s.rules, 'p');
    s.by = data.rules.by.map(function (one) {
      by.append(one.name);
      return { el: add(by, 'b'), count: one.count };
    });

    s.blocks = data.blocks.map(function (block) {
      const label = add(world, 'div', 'lsc-i-block');
      if (block.stage) add(label, 'span', '', block.stage);
      add(label, 'b', '', block.name);
      return { el: label, points: block.points };
    });
    s.beam = add(light, 'div', 'lsc-i-beam');
    s.tiles = points.map(function (point, index) {
      const tile = add(world, 'div', 'lsc-i-tile');
      const blank = add(tile, 'div', 'lsc-i-face lsc-i-blank');
      const names = [add(blank, 'b', '', point.name)];
      const lit = add(tile, 'div', 'lsc-i-face lsc-i-lit ' + point.css);
      names.push(add(lit, 'b', '', point.name));
      const words = add(lit, 'span');
      point.counts.forEach(function (one, n) {
        words.append((n ? ' · ' : '') + one[0] + ' ');
        add(words, 'i', '', one[1]);
      });
      if (!point.counts.length) words.append((point.css === 'lsc-good' ? '✓ ' : '') + point.state);
      const copy = tile.appendChild(copyOf(cards[index]));
      return { el: tile, blank: blank, lit: lit, words: words, names: names, inks: names.concat(words), copy: copy, point: point, card: cards[index] };
    });
    // 收成一条时的先后，和首屏那条细条一样从重到轻。
    s.tiles.slice().sort(function (a, b) {
      return ORDER.indexOf(a.point.css) - ORDER.indexOf(b.point.css);
    }).forEach(function (tile, order) { tile.order = order; });

    // 一个主数字，旁边最多两个小的。
    const kinds = data.kinds, good = data.points['好'];
    const all = !data.points['没查'] && !data.points['有问题'];
    const fine = { name: all ? '个要点全好' : '个要点好', css: 'lsc-good', count: good };
    const shown = { must: kinds, suggest: [kinds[1], fine].concat(kinds[2].count ? [kinds[2]] : []), good: [fine] }[act];
    s.numbers = shown.map(function (one, index) {
      const box = add(front, 'div', 'lsc-i-number ' + (index ? 'lsc-i-side ' : '') + (one.count ? one.css : 'lsc-i-zero'));
      const digits = add(box, 'b');
      add(box, 'span', '', one.name);
      return { el: box, digits: digits, count: one.count, css: one.css, main: !index, slam: index ? NUMBERS.side[index - 1] : NUMBERS.main };
    });

    const tally = add(front, 'div', 'lsc-i-tally');
    s.counts = Object.keys(data.points).map(function (name, index) {
      const one = add(tally, 'div', name === '好' ? 'lsc-good' : '');
      if (index) one.append(name);
      const number = add(one, 'b');
      if (!index) one.append('个' + name);
      return { el: number, count: data.points[name] };
    });
    // 这一档没有单独的待验证数字，有的话写在这里，不藏起来。
    if (act === 'good' && kinds[2].count) {
      const one = add(tally, 'div', 'lsc-verify', kinds[2].name);
      s.counts.push({ el: add(one, 'b'), count: kinds[2].count });
      one.append('条');
    }
    s.tally = { el: tally };

    const seal = add(front, 'div', 'lsc-i-seal ' + data.gradeKind);
    const face = add(seal, 'div', 'lsc-i-seal-face');
    s.seal = { el: seal, face: face, words: add(face, 'b') };
    s.wear = add(face, 'canvas');
    if (cheering) {
      s.thumb = add(seal, 'div', 'lsc-i-thumb');
      s.thumb.innerHTML = THUMB;
    }

    // 首屏那排卡片。舞台上的数字和章先退掉，再由它们接着飞。
    s.stats = stats.map(function (card) {
      const box = add(front, 'div', '');
      return { el: box, copy: box.appendChild(copyOf(card)), card: card };
    });
    // 落定以后，严重的卡多亮一会儿。窄屏上格子在第一屏下面，所以严重那个数的卡也亮。
    s.halos = act !== 'must' ? [] : s.tiles.filter(function (tile) { return tile.point.css === focus; }).concat(s.stats[1]).map(function (one) {
      return { el: add(front, 'div', 'lsc-i-halo'), of: one };
    });
    s.landing = s.tiles.concat(s.stats);
    return s;
  }

  // ── 排位置 ──
  // 名字太长就在连字符后面换行，挑字能放到最大的那种分法。
  function fitName(width, height, most) {
    const pen = stage.pen;
    pen.font = '800 100px ' + getComputedStyle(stage.el).fontFamily;
    const pieces = data.name.split(/(?<=[-_ .])/);
    const sizes = pieces.map(function (text) { return pen.measureText(text).width / 100; });
    let best = null;
    sizes.forEach(function (_, from) {
      sizes.slice(from).forEach(function (_, more) {
        const limit = sizes.slice(from, from + more + 1).reduce(function (a, b) { return a + b; }, 0) + 0.001;
        const lines = [];
        let used = Infinity;
        for (let i = 0; i < pieces.length; i++) {
          if (sizes[i] > limit) return;
          if (used + sizes[i] > limit) { lines.push(''); used = 0; }
          lines[lines.length - 1] += pieces[i];
          used += sizes[i];
        }
        const size = Math.min(most, width / limit, height / (lines.length * 1.08));
        if (!best || size > best.size + 0.5) best = { size: size, lines: lines };
      });
    });
    return best;
  }

  function put(el, x, y, w, h) {
    el.style.transform = 'translate(' + x + 'px,' + y + 'px)';
    if (w !== undefined) { el.style.width = w + 'px'; el.style.height = h + 'px'; }
  }
  function rectOf(el) {
    const box = el.getBoundingClientRect();
    return { x: box.left, y: box.top, w: box.width, h: box.height };
  }

  let L = null;

  function layout() {
    const s = stage;
    const W = s.el.clientWidth, H = s.el.clientHeight;
    const tall = H > W;
    const dw = tall ? 1080 : 1920, dh = tall ? 1920 : 1080;
    const u = Math.min(W / dw, H / dh);
    const X = function (x) { return (W - dw * u) / 2 + x * u; };
    const Y = function (y) { return (H - dh * u) / 2 + y * u; };
    L = { W: W, H: H, u: u, tall: tall, cx: W / 2, cy: H / 2 };
    s.el.style.setProperty('--u', u + 'px');
    s.el.classList.toggle('lsc-i-tall', tall);

    // 画布不超过两倍像素，再细也看不出来，只会变慢。
    const sharp = Math.min(window.devicePixelRatio || 1, 2);
    s.canvas.width = Math.round(W * sharp);
    s.canvas.height = Math.round(H * sharp);
    L.sharp = sharp;

    // 名字。大的居中，小的在左上角。
    const fit = fitName(dw * 0.88 * u, (tall ? 620 : 420) * u, (tall ? 250 : 300) * u);
    s.name.textContent = '';
    s.name.style.fontSize = fit.size + 'px';
    s.letters = [];
    s.lines = fit.lines.map(function (text) {
      const line = add(s.name, 'div');
      Array.from(text).forEach(function (letter) {
        const box = add(line, 'span', '', letter);
        s.letters.push({ el: box, light: add(box, 'i', '', letter) });
      });
      return line;
    });
    s.name.style.transform = 'none';
    s.lines.forEach(function (line) { line.style.transform = 'none'; });
    const nameW = s.name.offsetWidth, nameH = s.name.offsetHeight;
    L.name = { w: nameW, h: nameH, x: L.cx - nameW / 2, y: L.cy - nameH / 2 };
    L.lines = s.lines.map(function (line) { return (nameW - line.offsetWidth) / 2; });
    s.letters.forEach(function (letter) {
      const line = letter.el.parentNode;
      letter.x = L.name.x + L.lines[s.lines.indexOf(line)] + letter.el.offsetLeft + letter.el.offsetWidth / 2;
    });
    const small = tall ? { x: 60, y: 172, w: 560, h: 112 } : { x: 100, y: 96, w: 1060, h: 84 };
    L.small = { x: X(small.x), y: Y(small.y), s: Math.min(small.w * u / nameW, small.h * u / nameH, 1) };
    const titleW = s.title.offsetWidth;
    L.title = { x: L.cx - titleW / 2, y: L.name.y - 92 * u, sx: X(small.x), sy: Y(tall ? 118 : 48), s: 28 / 34 };
    put(s.version, L.cx - s.version.offsetWidth / 2, L.name.y + nameH + 44 * u);
    s.total.textContent = data.rules.total;
    s.by.forEach(function (one) { one.el.textContent = one.count; });
    s.rules.style.width = 'auto';
    L.rules = { x: X(tall ? 1020 : 1820) - s.rules.offsetWidth, y: Y(tall ? 150 : 42) };
    // 数在跳的时候宽度会变，先按最终的宽度定住，不让字左右晃。
    s.rules.style.width = Math.ceil(s.rules.offsetWidth) + 'px';

    // 六块。横屏一块一行，块名在左边。竖屏一行两格，块名在格子上面，格子才够宽，字才放得大。
    const area = tall ? { x: 60, y: 332, w: 960, h: 1500, label: 0, head: 50, gap: 11, block: 20 } : { x: 100, y: 226, w: 1720, h: 800, label: 280, head: 0, gap: 14, block: 14 };
    const rowsOf = s.blocks.map(function (block) { return tall ? Math.ceil(block.points.length / 2) : 1; });
    const rows = rowsOf.reduce(function (a, b) { return a + b; }, 0);
    const rowH = Math.min(140, (area.h - (area.block + area.head) * s.blocks.length + area.block - area.gap * (rows - s.blocks.length)) / rows);
    const family = getComputedStyle(s.el).fontFamily;
    const wide = function (text, weight) {
      s.pen.font = weight + ' 100px ' + family;
      return s.pen.measureText(text).width / 100;
    };
    let y = area.y, index = 0, longest = 0;
    s.blocks.forEach(function (block, n) {
      const height = rowsOf[n] * rowH + (rowsOf[n] - 1) * area.gap;
      const across = tall ? 2 : block.points.length;
      const w = (area.w - area.label - area.gap * (across - 1)) / across;
      block.at = { x: X(area.x), y: Y(y), w: (area.label || area.w) * u, h: (area.head || height) * u };
      block.points.forEach(function (_, k) {
        const tile = s.tiles[index];
        tile.column = k % across;
        tile.across = across;
        tile.block = n;
        tile.at = {
          x: X(area.x + area.label + tile.column * (w + area.gap)),
          y: Y(y + area.head + Math.floor(k / across) * (rowH + area.gap)), w: w * u, h: rowH * u,
        };
        // 竖屏上名字和状态排在一行，放不下就一起缩。
        const need = wide(tile.point.name, 700) * 33 + (tall ? wide(tile.words.textContent, 700) * 33 + 34 : 0);
        const size = Math.min(tall ? 33 : 30, (w - 36) / need * 33);
        tile.names.forEach(function (el) { el.style.fontSize = size * u + 'px'; });
        tile.words.style.fontSize = (tall ? size * 0.97 : 26) * u + 'px';
        index += 1;
      });
      put(block.el, block.at.x, block.at.y, block.at.w, block.at.h);
      longest = y + area.head + height;
      y = longest + area.block;
    });
    L.board = { top: Y(area.y - 30), bottom: Y(longest + 20), x: X(area.x), w: area.w * u };

    // 主数字、旁边的数字、要点那一条。
    const strip = tall ? { x: 70, y: 1500, w: 940, h: 46, gap: 5, words: 1570 } : { x: 210, y: 838, w: 1500, h: 40, gap: 8, words: 906 };
    const sides = s.numbers.length - 1;
    s.numbers.forEach(function (number, n) {
      const place = number.main
        ? (tall ? { x: 60, y: sides ? 330 : 480, w: 960, h: 700, size: 620, room: 860 } : { x: sides ? 150 : 360, y: 180, w: sides ? 860 : 1200, h: 610, size: 490, room: 760 })
        : tall ? { x: sides === 1 ? 300 : 60 + (n - 1) * 480, y: 1050, w: 480, h: 390, size: 280, room: 400 }
          : { x: 1060, y: sides === 1 ? 370 : 240 + (n - 1) * 270, w: 760, h: 250, size: 260, room: 330 };
      number.at = { x: X(place.x), y: Y(place.y), w: place.w * u, h: place.h * u };
      // 位数多的缩小，不压到旁边。一个数字的宽大约是字号的 0.62 倍。
      number.digits.style.fontSize = Math.min(place.size, place.room / 0.62 / String(number.count).length) * u + 'px';
      number.middle = { x: number.at.x + (number.main || tall ? number.at.w / 2 : 200 * u), y: number.at.y + number.at.h * (number.main || tall ? 0.42 : 0.5) };
    });
    const cell = (strip.w - strip.gap * (points.length - 1)) / points.length;
    s.tiles.forEach(function (tile) {
      tile.bar = { x: X(strip.x + tile.order * (cell + strip.gap)), y: Y(strip.y), w: cell * u, h: strip.h * u };
    });
    put(s.tally.el, X(strip.x), Y(strip.words), strip.w * u, 90 * u);
    L.stripTop = Y(strip.y);

    // 章。
    s.seal.words.textContent = data.grade;
    const letters = Array.from(data.grade).length;
    const size = Math.min(tall ? 270 : 280, (tall ? 720 : 1330) / letters);
    s.seal.el.style.setProperty('--size', size);
    const sealW = Math.max(size * letters * 1.05 + (tall ? 160 : 190), 560), sealH = size * 1.12 + 124;
    L.sealY = L.cy - (tall ? 60 : 50) * u;
    s.seal.at = { x: L.cx - sealW * u / 2, y: L.cy - (sealH / 2 + (tall ? 60 : 50)) * u, w: sealW * u, h: sealH * u };
    roughen(s.seal, sealW, sealH, u);

    // 落点：报告里真卡片现在的位置。
    s.landing.forEach(function (one) {
      one.to = rectOf(one.card);
      one.copy.style.width = one.to.w + 'px';
      one.copy.style.height = one.to.h + 'px';
    });
    // 缩小的概览图放在屏幕正中。整张按同一个倍数放大，卡片之间不会压住，也不会变形。
    // 不动点 pin 是放大的中心：缩小时正好居中，放大到 1 倍时正好在原位。
    const box = { left: Infinity, top: Infinity, right: -Infinity, bottom: -Infinity };
    s.landing.forEach(function (one) {
      box.left = Math.min(box.left, one.to.x);
      box.top = Math.min(box.top, one.to.y);
      box.right = Math.max(box.right, one.to.x + one.to.w);
      box.bottom = Math.max(box.bottom, one.to.y + one.to.h);
    });
    L.k = Math.min(0.72, 0.78 * W / (box.right - box.left), 0.56 * H / (box.bottom - box.top));
    L.pin = { x: (L.cx - (box.left + box.right) / 2 * L.k) / (1 - L.k), y: (L.cy - (box.top + box.bottom) / 2 * L.k) / (1 - L.k) };
    scatter();
  }

  // 章的毛边和没沾上墨的小点。
  function roughen(seal, w, h, u) {
    const next = random(11);
    const edge = [];
    const walk = function (x0, y0, x1, y1) {
      const steps = Math.round(Math.hypot(x1 - x0, y1 - y0) / 13);
      for (let i = 0; i < steps; i++) {
        const bite = next() < 0.12 ? next() * 9 : next() * 4;
        const x = mix(x0, x1, i / steps), y = mix(y0, y1, i / steps);
        const dx = x0 === x1 ? (x0 ? -bite : bite) : 0, dy = y0 === y1 ? (y0 ? -bite : bite) : 0;
        edge.push(((x + dx) * u).toFixed(1) + 'px ' + ((y + dy) * u).toFixed(1) + 'px');
      }
    };
    const r = 16;
    walk(r, 0, w - r, 0);
    walk(w, r, w, h - r);
    walk(w - r, h, r, h);
    walk(0, h - r, 0, r);
    seal.face.style.clipPath = 'polygon(' + edge.join(',') + ')';
    const canvas = stage.wear, pen = canvas.getContext('2d');
    canvas.width = Math.round(w);
    canvas.height = Math.round(h);
    for (let i = 0; i < 420; i++) {
      // 靠边的地方磨得多。
      const side = next() < 0.6;
      const x = side && next() < 0.5 ? (next() < 0.5 ? next() * 60 : w - next() * 60) : next() * w;
      const y = side ? (next() < 0.5 ? next() * 46 : h - next() * 46) : next() * h;
      pen.fillStyle = 'rgba(8,12,16,' + (0.15 + next() * 0.4).toFixed(2) + ')';
      pen.beginPath();
      pen.ellipse(x, y, 0.8 + next() * 3.4, 0.6 + next() * 1.8, next() * 3, 0, 7);
      pen.fill();
    }
  }

  // ── 火花和冲击波 ──
  let sparks = [], waves = [], flashes = [];

  function burst(next, at, x, y, color, count, speed, life) {
    for (let i = 0; i < count; i++) {
      const angle = next() * Math.PI * 2;
      sparks.push({
        // 从一圈上往外甩，不在正中间聚成一个点。
        at: at, x: x + Math.cos(angle) * speed * 0.05 * L.u, y: y + Math.sin(angle) * speed * 0.05 * L.u, color: next() < 0.25 ? '255,255,255' : color, life: life * (0.45 + next() * 0.55),
        vx: Math.cos(angle) * speed * (0.15 + next() * next()), vy: Math.sin(angle) * speed * (0.15 + next() * next()) * 0.8,
        size: 1.4 + next() * 3,
      });
    }
  }

  // 一朵烟花：一颗升上去，炸成里外两圈。
  function firework(next, at, x, y, color) {
    const u = L.u;
    sparks.push({ at: at - 300, x: x, y: y + 300 * u, vx: 0, vy: -1700, color: '255,255,255', life: 330, size: 5, tail: 90 });
    [[64, 1], [30, 0.55]].forEach(function (ring) {
      for (let i = 0; i < ring[0]; i++) {
        const angle = (i + next() * 0.5) / ring[0] * Math.PI * 2, speed = 1650 * ring[1] * (0.86 + next() * 0.2);
        sparks.push({
          at: at, x: x, y: y, vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed, tail: 70, twinkle: next() * 6,
          color: ring[1] === 1 ? color : '235,255,242', life: 800 + next() * 420, size: 4.5 + next() * 3.5,
        });
      }
    });
    // 炸开那一下，中间亮一团。
    flashes.push({ at: at, x: x, y: y, color: color });
  }

  function scatter() {
    const s = stage, next = random(29);
    sparks = [];
    waves = [];
    flashes = [];
    // 光扫过名字时，沿路往后甩火花。
    for (let i = 0; i < 150; i++) {
      const p = next();
      sparks.push({
        at: mix(NAME.sweep[0], NAME.sweep[1], p), x: mix(L.name.x - 60 * L.u, L.name.x + L.name.w + 60 * L.u, p),
        y: L.cy + (next() - 0.5) * L.name.h * 1.3, vx: -(200 + next() * 900), vy: (next() - 0.5) * 420,
        color: next() < 0.4 ? '255,255,255' : ICE, life: 300 + next() * 600, size: 1.2 + next() * 2.6,
      });
    }
    waves.push({ at: NAME.hit, x: L.cx, y: L.cy, color: ICE, power: 1 });

    s.tiles.forEach(function (tile) {
      tile.middle = { x: tile.at.x + tile.at.w / 2, y: tile.at.y + tile.at.h / 2 };
      tile.stops = act === 'must' && !batch && tile.point.css === focus;
    });
    // 扫到有严重格子的那几行，光停一下。
    L.stops = s.tiles.filter(function (tile) { return tile.stops; }).map(function (tile) { return Math.round(tile.middle.y); })
      .filter(function (y, n, list) { return list.indexOf(y) === n; }).sort(function (a, b) { return a - b; });
    const sum = { x: 0, y: 0, n: 0 };
    s.tiles.forEach(function (tile) {
      const top = scanTime(tile.at.y), bottom = scanTime(tile.at.y + tile.at.h);
      tile.main = tile.point.css === focus;
      // 全绿的那一档，一格接一格亮过去，跟着光越来越快。
      if (act === 'good') tile.flip = top + (bottom - top) * tile.column / tile.across;
      else tile.flip = tile.main && batch ? BOARD.focus : scanTime(tile.middle.y) + (tile.stops ? 0 : tile.column * PACE.flipGap);
      if (tile.main) { sum.x += tile.middle.x; sum.y += tile.middle.y; sum.n += 1; }
      if (!tile.stops) return;
      burst(next, tile.flip + PACE.flip / 2, tile.middle.x, tile.middle.y, COLORS[focus], 26, 900, 700);
      burst(next, BOARD.focus, tile.middle.x, tile.middle.y, COLORS[focus], 30, 1300, 800);
    });
    if (sum.n) waves.push({ at: BOARD.focus, x: sum.x / sum.n, y: sum.y / sum.n, color: COLORS[focus], power: { must: 0.9, suggest: 0.3, good: 0.8 }[act] });
    s.numbers.forEach(function (number) {
      if (!number.count) return;
      if (act !== 'suggest') burst(next, number.slam + 60, number.middle.x, number.middle.y, COLORS[number.css], number.main ? 80 : 26, number.main ? 2100 : 900, 800);
      waves.push({ at: number.slam + 60, x: number.middle.x, y: number.middle.y, color: COLORS[number.css], power: (number.main ? 0.8 : 0.35) * (act === 'suggest' ? 0.5 : 1) });
    });
    const calm = act === 'suggest';
    burst(next, SEAL.hit, L.cx, L.sealY, COLORS[data.gradeKind], calm ? 60 : 190, calm ? 1700 : 3000, 1100);
    waves.push({ at: SEAL.hit, x: L.cx, y: L.sealY, color: COLORS[data.gradeKind], power: calm ? 0.7 : 1.6 });
    if (!cheering) return;
    // 烟花放在章的四周，不到要点那一条，「没查」看得见。
    const places = L.tall ? [[0.2, 0.2], [0.82, 0.25], [0.3, 0.62], [0.74, 0.12], [0.8, 0.64], [0.14, 0.34], [0.5, 0.15]]
      : [[0.13, 0.34], [0.88, 0.3], [0.42, 0.1], [0.7, 0.12], [0.1, 0.58], [0.92, 0.56], [0.24, 0.2]];
    const tints = [COLORS['lsc-good'], ICE, '150,255,196'];
    places.forEach(function (place, n) {
      firework(next, SEAL.hit + 150 + n * 150, place[0] * L.W, place[1] * L.H, tints[n % tints.length]);
    });
  }

  // 扫描光的位置。scanY 是某一刻光在哪，scanTime 反过来算光什么时候到，停的时间都算在里面。
  function scanMove() { return BOARD.scan[1] - BOARD.scan[0] - (L.stops.length ? BOARD.hold : 0); }
  function scanReach(y) { return scanMove() * Math.pow(clamp((y - L.board.top) / (L.board.bottom - L.board.top)), 1 / BOARD.pace); }
  function scanTime(y) {
    const passed = L.stops.filter(function (stop) { return y > stop + 1; }).length;
    return BOARD.scan[0] + scanReach(y) + (passed ? BOARD.hold * passed / L.stops.length : 0);
  }
  function scanY(t) {
    let left = t - BOARD.scan[0];
    for (let i = 0; i < L.stops.length; i++) {
      const reach = scanReach(L.stops[i]), hold = BOARD.hold / L.stops.length;
      if (left <= reach) break;
      if (left <= reach + hold) return L.stops[i];
      left -= hold;
    }
    return mix(L.board.top, L.board.bottom, Math.pow(clamp(left / scanMove()), BOARD.pace));
  }
  function wipeY(t) { return mix(-0.06 * L.H, 1.2 * L.H, easeInOutSoft(part(t, LAND.wipe[0], LAND.wipe[1]))); }

  // 「可以改进」不震屏。
  function shake(t) {
    if (act === 'suggest') return { x: 0, y: 0 };
    let power = 9 * kick(t, NAME.hit, 380);
    if (act === 'must') {
      power += batch ? 24 * kick(t, BOARD.focus + PACE.flip / 2, 420) : 17 * (kick(t, BOARD.focus, 420) + 0.7 * kick(t, BOARD.focus + 260, 300));
      stage.tiles.forEach(function (tile) { if (tile.stops) power = Math.max(power, 14 * kick(t, tile.flip + PACE.flip / 2, 260)); });
      power += 14 * kick(t, NUMBERS.main + 60, 320);
    }
    power += (act === 'must' ? 32 : 15) * kick(t, SEAL.hit, 420);
    // 收尾时必须停稳，不然落不准。
    power *= (power > 0.3 ? 1 : 0) * (1 - part(t, LAND.start - 200, LAND.start));
    return { x: Math.sin(t * 0.093) * power * L.u, y: Math.cos(t * 0.121) * power * L.u };
  }

  // ── 画每一刻 ──
  function render(t) {
    const s = stage, u = L.u, moved = shake(t);
    s.front.style.transform = 'translate(' + moved.x + 'px,' + moved.y + 'px)';
    const leaving = part(t, LAND.start, LAND.start + 200);
    renderName(t, leaving);
    renderBoard(t, moved);
    renderNumbers(t);
    renderSeal(t);
    renderLanding(t);
    paint(t, moved);
    // 露出报告：深色底从上往下退，边上留一段渐变。
    const y = wipeY(t);
    const mask = t < LAND.wipe[0] ? 'none' : 'linear-gradient(to bottom, transparent ' + (y - 150 * u) + 'px, #000 ' + y + 'px)';
    s.dark.style.webkitMaskImage = mask;
    s.dark.style.maskImage = mask;
    // 光扫过、底下已经露出来的，换回真卡片。复制品的边缘落在半个像素上，和真的差一点。
    s.landing.forEach(function (one) {
      const bare = t >= LAND.wipe[1] || (t >= LAND.grow[1] && y - 150 * u > one.to.y + one.to.h);
      one.card.style.visibility = bare ? 'visible' : '';
      one.el.style.display = bare ? 'none' : '';
    });
  }

  function renderName(t, leaving) {
    const s = stage, u = L.u;
    const p = easeInOut(part(t, NAME.shrink[0], NAME.shrink[1]));
    const push = 1 + 0.05 * part(t, NAME.hit, NAME.shrink[1]) + 0.045 * kick(t, NAME.hit, 300);
    const size = mix(push, L.small.s, p);
    const x = mix(L.cx - L.name.w * push / 2, L.small.x, p), y = mix(L.cy - L.name.h * push / 2, L.small.y, p);
    s.name.style.transform = 'translate(' + x + 'px,' + y + 'px) scale(' + size + ')';
    s.name.style.opacity = 1 - leaving;
    s.lines.forEach(function (line, n) { line.style.transform = 'translateX(' + L.lines[n] * (1 - p) + 'px)'; });
    const beam = mix(L.name.x - 60 * u, L.name.x + L.name.w + 60 * u, part(t, NAME.sweep[0], NAME.sweep[1]));
    s.letters.forEach(function (letter) {
      // 光还差多远到这个字，换算成它亮了多久。
      const since = (beam - letter.x) / (L.name.w + 120 * u) * (NAME.sweep[1] - NAME.sweep[0]) + Math.max(0, t - NAME.sweep[1]);
      const lit = t > NAME.sweep[0] ? clamp(since / 90) : 0;
      const glow = since > 0 ? Math.exp(-since / 260) : 0;
      letter.light.style.opacity = lit;
      letter.light.style.textShadow = lit && t < NAME.shrink[1] ? '0 0 ' + (26 + 60 * glow) * u + 'px rgba(' + ICE + ',' + (0.3 + 0.7 * glow) + ')' : 'none';
      letter.el.style.transform = lit && since < 420 ? 'translateY(' + -26 * u * (1 - easeOut(clamp(since / 420))) + 'px) scale(' + (1 + 0.16 * (1 - easeOut(clamp(since / 420)))) + ')' : 'none';
    });
    const title = L.title;
    s.title.style.transform = 'translate(' + mix(title.x, title.sx, p) + 'px,' + mix(title.y, title.sy, p) + 'px) scale(' + mix(1, title.s, p) + ')';
    s.title.style.opacity = 1 - leaving;
    s.version.style.opacity = part(t, NAME.hit + 100, NAME.hit + 320) * (1 - part(t, NAME.shrink[0] - 60, NAME.shrink[0] + 100));
  }

  function renderBoard(t, moved) {
    const s = stage, u = L.u;
    const near = easeInOut(part(t, BOARD.rise, BOARD.scan[0] + 200)) * (1 - easeInOut(part(t, BOARD.pull[0], BOARD.pull[1])));
    // 镜头：扫描时推近、略微后仰、跟着光往下走，扫完拉回正面。
    const follow = (L.cy - scanY(t)) * (L.tall ? 0.04 : 0.1) * near;
    const zoom = 1 + (L.tall ? 0 : 0.015) * near;
    s.world.style.transform = near || moved.x || moved.y ? 'perspective(' + 1900 * u + 'px) translate(' + moved.x + 'px,' + (moved.y + follow + (L.tall ? 0 : 4 * u * near)) + 'px) rotateX(' + (L.tall ? 5 : 12) * near + 'deg) scale(' + zoom + ')' : 'none';
    s.light.style.transform = s.world.style.transform;

    // 计数跟着光走，光停它也停。
    const counting = (scanY(t) - L.board.top) / (L.board.bottom - L.board.top);
    const gone = part(t, NUMBERS.gather - 60, NUMBERS.gather + 160);
    s.rules.style.opacity = part(t, BOARD.rise, BOARD.rise + 300) * (1 - gone);
    put(s.rules, L.rules.x, L.rules.y);
    s.total.textContent = Math.round(data.rules.total * counting);
    s.by.forEach(function (one) { one.el.textContent = Math.round(one.count * counting); });

    const beamOn = part(t, BOARD.scan[0] - 80, BOARD.scan[0] + 80) * (1 - part(t, BOARD.scan[1] - 60, BOARD.scan[1] + 140));
    // 比屏幕宽，后仰的时候两头也不露出来。
    s.beam.style.width = L.W * 1.6 + 'px';
    s.beam.style.transform = 'translate(' + -0.3 * L.W + 'px,' + (scanY(t) - 200 * u) + 'px)';
    s.beam.style.opacity = beamOn;

    // 扫完单独亮一次。严重：别的压暗，跳两下。一般：平稳亮起。全绿：一起闪一下，不压暗别的。
    const leaving = 1 - part(t, NUMBERS.gather - 80, NUMBERS.gather + 60);
    const dim = { must: 1, suggest: 0.72, good: 0 }[act] * leaving *
      (act === 'must' ? easeOut(part(t, BOARD.focus - 60, BOARD.focus + 120)) : easeInOutSoft(part(t, BOARD.focus, BOARD.focus + 380)));
    const pulse = kick(t, BOARD.focus, 330) + 0.8 * kick(t, BOARD.focus + 260, 330);
    // 单独亮的越少，每一个放得越大；多了会互相盖住，收着点。
    const swell = Math.min(1, 2 / focused);
    s.blocks.forEach(function (block, n) {
      const rise = easeOut(part(t, BOARD.rise + n * 50, BOARD.rise + n * 50 + 420));
      const reached = part(t, scanTime(block.at.y) - 40, scanTime(block.at.y) + 160);
      block.el.style.opacity = rise * mix(0.34, 1, reached) * (1 - 0.72 * dim) * (1 - gone);
      block.el.style.transform = 'translate(' + (block.at.x - 60 * u * (1 - rise)) + 'px,' + block.at.y + 'px)';
    });

    s.tiles.forEach(function (tile) {
      const from = BOARD.rise + 60 + tile.block * 46 + tile.column * 24;
      const rise = easeOut(part(t, from, from + 420));
      const turn = part(t, tile.flip, tile.flip + PACE.flip);
      const lit = turn >= 0.5;
      let box = tile.at, angle = lit ? 90 * (1 - easeBack(turn * 2 - 1)) : -90 * turn * 2 * turn * 2;
      let scale = 1 + (lit ? (tile.stops ? 0.3 : batch ? 0 : 0.08) * kick(t, tile.flip + PACE.flip / 2, tile.stops ? 380 : 220) : 0);
      if (tile.main && act === 'must' && !batch) scale += swell * ((L.tall ? 0.12 : 0.34) * pulse + (L.tall ? 0.06 : 0.22) * dim);
      if (tile.main && act === 'suggest') scale += swell * (L.tall ? 0.04 : 0.1) * dim;

      const gather = easeInOut(part(t, NUMBERS.gather + tile.order * 7, NUMBERS.gather + tile.order * 7 + 420));
      if (gather) {
        // 先缩小再飞，路上不互相盖住。
        const p = easeOut(part(t, NUMBERS.gather + tile.order * 7, NUMBERS.gather + tile.order * 7 + 260));
        box = around(mix(tile.middle.x, tile.bar.x + tile.bar.w / 2, gather), mix(tile.middle.y, tile.bar.y + tile.bar.h / 2, gather),
          mix(tile.at.w, tile.bar.w, p), mix(tile.at.h, tile.bar.h, p));
        scale = mix(scale, 1, p);
      }
      const small = shrunk(t, tile.to);
      const join = easeInOut(part(t, LAND.start + tile.order * 5, LAND.start + tile.order * 5 + 300));
      if (join) {
        // 半路上再缩一点，换位置时少碰到。
        const thin = 1 - 0.45 * Math.sin(join * Math.PI);
        box = join < 1 ? around(mix(tile.bar.x + tile.bar.w / 2, small.x + small.w / 2, join), mix(tile.bar.y + tile.bar.h / 2, small.y + small.h / 2, join),
          mix(tile.bar.w, small.w, join) * thin, mix(tile.bar.h, small.h, join) * thin) : small;
      }
      const still = turn >= 1 && scale < 1.001;
      tile.el.style.width = box.w + 'px';
      tile.el.style.height = box.h + 'px';
      tile.el.style.transform = 'translate(' + box.x + 'px,' + (box.y + 90 * u * (1 - rise)) + 'px)' +
        (still ? '' : ' translateZ(' + (tile.main && scale > 1.02 ? 40 * u : 0) + 'px) perspective(' + 700 * u + 'px) rotateX(' + (angle - 55 * (1 - rise)) + 'deg) scale(' + scale + ')');
      // 放大的那格要压在旁边的上面。
      tile.el.style.zIndex = tile.main && scale > 1.02 ? 1 : '';
      const quiet = act === 'good' ? 1 : mix(1, 0.55, part(t, SEAL.fall, SEAL.hit));
      tile.el.style.opacity = rise * (tile.main ? 1 : 1 - 0.74 * dim) * mix(quiet, 1, clamp(join * 3));
      tile.blank.style.visibility = lit ? 'hidden' : 'visible';
      // 字先退掉，格子才动。
      const ink = 1 - part(t, NUMBERS.gather - 130, NUMBERS.gather - 10);
      tile.inks.forEach(function (el) { el.style.opacity = ink; });
      tile.lit.style.padding = ink ? '' : '0';
      tile.lit.style.borderRadius = gather ? mix(12, 7, gather) * u + 'px' : '';
      // 翻过来的那一下最亮。
      const flash = lit ? kick(t, tile.flip + PACE.flip / 2, act === 'good' ? 420 : 240) + (act === 'good' && tile.main ? 0.9 * kick(t, BOARD.focus, 460) : 0) : 0;
      tile.lit.style.setProperty('--fill', Math.max(tile.point.css === 'lsc-good' ? gather : 0, tile.main && act !== 'suggest' ? 0.8 * Math.min(1, flash) : 0));
      // 拼好、开始放大以后，从舞台上的样子换成报告里的样子。
      const changed = part(t, LAND.grow[0], LAND.grow[0] + 160);
      tile.lit.style.visibility = lit && t < LAND.grow[0] + 280 ? 'visible' : 'hidden';
      tile.lit.style.opacity = 1 - part(t, LAND.grow[0] + 120, LAND.grow[0] + 280);
      showCopy(tile.copy, changed, small.k);
    });
  }

  function around(x, y, w, h) { return { x: x - w / 2, y: y - h / 2, w: w, h: h }; }
  // 整张概览图缩到某个倍数时，这张卡片在哪。
  function shrunk(t, to) {
    const k = mix(L.k, 1, easeInOut(part(t, LAND.grow[0], LAND.grow[1])));
    return { k: k, x: L.pin.x + (to.x - L.pin.x) * k, y: L.pin.y + (to.y - L.pin.y) * k, w: to.w * k, h: to.h * k };
  }
  function showCopy(copy, opacity, k) {
    copy.style.visibility = opacity ? 'visible' : 'hidden';
    copy.style.opacity = opacity;
    copy.style.transform = k >= 1 ? 'none' : 'scale(' + k + ')';
  }

  function renderNumbers(t) {
    const s = stage, calm = act === 'suggest';
    const back = easeOut(part(t, SEAL.fall, SEAL.hit + 60));
    s.numbers.forEach(function (number) {
      const at = number.slam;
      const fall = part(t, at, at + (calm ? 320 : 220));
      // 数从 0 跳到实际的数，比落下来晚一点停。
      number.digits.textContent = Math.round(number.count * easeOut(part(t, at + 40, at + (number.main ? 520 : 400))));
      const from = !number.count ? 1 : calm ? 1.18 : number.main ? 2.3 : 1.5;
      const size = (mix(from, 1, easeOutHard(fall)) + (calm || !number.count ? 0 : 0.08 * kick(t, at + 440, 200))) * mix(1, 0.94, back);
      put(number.el, number.at.x, number.at.y, number.at.w, number.at.h);
      number.el.style.transform += ' scale(' + size + ')';
      number.el.style.visibility = t < at ? 'hidden' : 'visible';
      number.el.style.opacity = clamp(fall * 2.5) * (1 - back);
    });
    s.counts.forEach(function (one) { one.el.textContent = Math.round(one.count * easeOut(part(t, NUMBERS.tally, NUMBERS.tally + MOVE.count))); });
    // 「非常好」那一档盖了章也不压暗这一排，没查几个一直看得清。
    s.tally.el.style.opacity = easeOut(part(t, NUMBERS.tally, NUMBERS.tally + 260)) * mix(1, act === 'good' ? 1 : 0.4, back) * (1 - part(t, LAND.start - 160, LAND.start));
  }

  function renderSeal(t) {
    const seal = stage.seal, to = shrunk(LAND.start, stage.stats[0].to);
    const fall = part(t, SEAL.fall, SEAL.hit), calm = act === 'suggest';
    // 收尾时缩到总评那张卡的位置上，按原来的比例缩，不拉长。
    const join = easeInOut(part(t, LAND.start, LAND.start + 400));
    put(seal.el, mix(seal.at.x, to.x + (to.w - seal.at.w) / 2, join), mix(seal.at.y, to.y + (to.h - seal.at.h) / 2, join), seal.at.w, seal.at.h);
    // 从镜头跟前砸下去，压一下再弹平。平和的那一档轻轻按下去。
    const drop = calm ? mix(1.5, 1, easeInOutSoft(fall)) : mix(3.4, 1, fall * fall * fall);
    const size = fall < 1 ? drop : 1 - (calm ? 0.025 : 0.07) * kick(t, SEAL.hit, 180) + 0.035 * part(t, SEAL.hit, LAND.start);
    seal.el.style.transform += ' rotate(' + mix(calm ? -9 : -17, -6, fall * fall) * (1 - join) + 'deg) scale(' + size * mix(1, to.w / seal.at.w, join) + ')';
    seal.el.style.visibility = t < SEAL.fall || join >= 1 ? 'hidden' : 'visible';
    seal.el.style.opacity = clamp(fall * 2.6) * (1 - part(join, 0.6, 1));
    if (stage.thumb) {
      const pop = part(t, SEAL.hit + 160, SEAL.hit + 860);
      stage.thumb.style.visibility = pop && join < 1 ? 'visible' : 'hidden';
      stage.thumb.style.transform = 'rotate(' + mix(-46, 8, spring(pop)) + 'deg) scale(' + spring(pop) + ')';
    }
  }

  function renderLanding(t) {
    const s = stage;
    const come = part(t, LAND.start + 260, LAND.start + 420);
    s.stats.forEach(function (one) {
      const box = shrunk(t, one.to);
      put(one.el, box.x, box.y, box.w, box.h);
      showCopy(one.copy, come, box.k);
    });
    // 红光从落定时亮起，报告露出来以后再亮一会儿，最后一帧退干净。
    const halo = easeOut(part(t, LAND.grow[1] - 80, LAND.grow[1] + 160)) * (1 - easeInOutSoft(part(t, DURATION - 420, DURATION - 40)));
    s.halos.forEach(function (one) {
      put(one.el, one.of.to.x, one.of.to.y, one.of.to.w, one.of.to.h);
      one.el.style.visibility = halo ? 'visible' : 'hidden';
      one.el.style.opacity = halo;
    });
  }

  // ── 画布：点阵、光、火花 ──
  function glow(pen, x, y, r, color, alpha) {
    if (alpha <= 0.004 || r <= 0) return;
    const fill = pen.createRadialGradient(x, y, 0, x, y, r);
    fill.addColorStop(0, 'rgba(' + color + ',' + alpha + ')');
    fill.addColorStop(0.4, 'rgba(' + color + ',' + alpha * 0.36 + ')');
    fill.addColorStop(1, 'rgba(' + color + ',0)');
    pen.fillStyle = fill;
    pen.fillRect(x - r, y - r, r * 2, r * 2);
  }

  function paint(t, moved) {
    const s = stage, pen = s.pen, u = L.u, W = L.W, H = L.H, big = Math.max(W, H);
    pen.setTransform(L.sharp, 0, 0, L.sharp, 0, 0);
    pen.globalCompositeOperation = 'source-over';
    pen.fillStyle = '#05090d';
    pen.fillRect(0, 0, W, H);
    glow(pen, L.cx, L.cy, big * 0.75, '26,54,76', 0.62);
    pen.setTransform(L.sharp, 0, 0, L.sharp, moved.x * L.sharp, moved.y * L.sharp);
    pen.globalCompositeOperation = 'lighter';

    const sweep = part(t, NAME.sweep[0], NAME.sweep[1]);
    const beamX = mix(L.name.x - 60 * u, L.name.x + L.name.w + 60 * u, sweep);
    const beamPower = part(t, NAME.sweep[0] - 90, NAME.sweep[0]) * (1 - part(t, NAME.hit, NAME.hit + 200));
    const lineY = scanY(t), linePower = part(t, BOARD.scan[0] - 80, BOARD.scan[0] + 80) * (1 - part(t, BOARD.scan[1], BOARD.scan[1] + 200));
    const live = waves.map(function (wave) {
      const p = (t - wave.at) / 900;
      return p > 0 && p < 1 ? { x: wave.x, y: wave.y, r: easeOut(p) * big * 0.85, power: wave.power * (1 - p), color: wave.color } : null;
    }).filter(Boolean);

    // 点阵：平时很暗，光和冲击波经过时亮起来，被推开一点。
    const step = 54 * u;
    for (let y = (H / 2) % step; y < H; y += step) {
      for (let x = (W / 2) % step; x < W; x += step) {
        let light = 0.11, dx = 0, dy = 0, color = '150,190,215';
        if (beamPower) light += 0.7 * beamPower * Math.exp(-Math.abs(x - beamX) / (90 * u));
        if (linePower) light += 0.4 * linePower * Math.exp(-Math.abs(y - lineY) / (70 * u));
        live.forEach(function (wave) {
          const far = Math.hypot(x - wave.x, y - wave.y) || 1;
          const hit = Math.exp(-Math.pow((far - wave.r) / (110 * u), 2)) * wave.power;
          if (hit < 0.02) return;
          light += hit * 0.9;
          dx += (x - wave.x) / far * hit * 26 * u;
          dy += (y - wave.y) / far * hit * 26 * u;
          color = wave.color;
        });
        const size = (1.5 + 2 * Math.min(1, light)) * u;
        pen.fillStyle = 'rgba(' + color + ',' + Math.min(0.95, light).toFixed(3) + ')';
        pen.fillRect(x + dx - size, y + dy - size, size * 2, size * 2);
      }
    }

    // 扫名字的那道光。
    if (beamPower) {
      const tallness = L.name.h * 0.5 + 150 * u;
      // 光尾拉长到左边。只画光的左半边，右边还没扫到。
      pen.save();
      pen.beginPath();
      pen.rect(-60, -60, beamX + 60, H + 120);
      pen.clip();
      pen.translate(beamX, L.cy);
      pen.scale(2.2, 1);
      glow(pen, 0, 0, tallness * 1.15, ICE, 0.6 * beamPower);
      pen.restore();
      glow(pen, beamX, L.cy, 300 * u, ICE, 0.5 * beamPower);
      const core = pen.createLinearGradient(0, L.cy - tallness, 0, L.cy + tallness);
      core.addColorStop(0, 'rgba(255,255,255,0)');
      core.addColorStop(0.5, 'rgba(255,255,255,' + beamPower + ')');
      core.addColorStop(1, 'rgba(255,255,255,0)');
      pen.fillStyle = core;
      pen.fillRect(beamX - 3 * u, L.cy - tallness, 6 * u, tallness * 2);
    }
    glow(pen, L.cx, L.cy, L.name.w * 0.75, ICE, 0.42 * kick(t, NAME.hit, 520));

    s.numbers.forEach(function (number) {
      if (!number.count || t < number.slam) return;
      const leave = 1 - part(t, SEAL.fall, SEAL.hit);
      glow(pen, number.middle.x, number.middle.y, (number.main ? 760 : 360) * u, COLORS[number.css], (0.2 + 0.45 * kick(t, number.slam + 60, 400)) * leave);
    });
    if (t >= SEAL.hit) glow(pen, L.cx, L.sealY, 1000 * u, COLORS[data.gradeKind], (0.34 + 0.36 * kick(t, SEAL.hit, 500)) * (1 - part(t, LAND.start, LAND.start + 300)));

    live.forEach(function (wave) {
      // 环的外沿锐、里面渐隐，像推开的一层光。
      const inner = Math.max(wave.r * 0.72, wave.r - 170 * u);
      const ring = pen.createRadialGradient(wave.x, wave.y, inner, wave.x, wave.y, wave.r + 6 * u);
      const alpha = 0.5 * Math.min(1, wave.power * wave.power);
      ring.addColorStop(0, 'rgba(' + wave.color + ',0)');
      ring.addColorStop(0.93, 'rgba(' + wave.color + ',' + alpha * 0.7 + ')');
      ring.addColorStop(0.97, 'rgba(255,255,255,' + alpha + ')');
      ring.addColorStop(1, 'rgba(' + wave.color + ',0)');
      pen.fillStyle = ring;
      pen.beginPath();
      pen.arc(wave.x, wave.y, wave.r + 6 * u, 0, Math.PI * 2);
      pen.arc(wave.x, wave.y, inner, 0, Math.PI * 2, true);
      pen.fill();
    });

    // 光团画在裁剪外面，不然会切出一条硬边。
    flashes.forEach(function (flash) { glow(pen, flash.x, flash.y, 360 * u, flash.color, 0.6 * kick(t, flash.at, 620)); });
    // 火花不画到要点那一条上，「没查」的灰格子不会被盖过去。
    pen.save();
    pen.beginPath();
    pen.rect(-60, -60, W + 120, (t >= SEAL.hit ? L.stripTop - 14 * u : H + 60) + 60);
    pen.clip();
    sparks.forEach(function (spark) {
      const age = t - spark.at;
      if (age <= 0 || age >= spark.life) return;
      const far = function (ms) { return (1 - Math.exp(-ms / 260)) * 0.26 * u; };
      const left = 1 - age / spark.life, tail = Math.max(0, age - (spark.tail || 34));
      pen.strokeStyle = 'rgba(' + spark.color + ',' + (spark.twinkle === undefined ? left * left : left * (0.7 + 0.3 * Math.sin(age * 0.04 + spark.twinkle))).toFixed(3) + ')';
      pen.lineWidth = spark.size * u;
      pen.beginPath();
      pen.moveTo(spark.x + spark.vx * far(tail), spark.y + spark.vy * far(tail) + tail * tail * 0.00012 * u);
      pen.lineTo(spark.x + spark.vx * far(age), spark.y + spark.vy * far(age) + age * age * 0.00012 * u);
      pen.stroke();
    });

    pen.restore();

    // 整个画面边上泛一下颜色：严重的格子亮起来的时候，盖章的时候。
    if (act === 'must') edge(pen, COLORS[focus], 0.5 * Math.min(1, kick(t, BOARD.focus, 420) + 0.7 * (batch ? 0 : kick(t, BOARD.focus + 260, 420))));
    edge(pen, COLORS[data.gradeKind], { must: 0.4, suggest: 0.12, good: 0.24 }[act] * kick(t, SEAL.hit, 520));

    // 收尾的那道光。
    if (t >= LAND.wipe[0]) {
      const y = wipeY(t), light = pen.createLinearGradient(0, y - 60 * u, 0, y + 260 * u);
      light.addColorStop(0, 'rgba(' + ICE + ',.95)');
      light.addColorStop(0.25, 'rgba(' + ICE + ',.35)');
      light.addColorStop(1, 'rgba(' + ICE + ',0)');
      pen.fillStyle = light;
      pen.fillRect(0, y - 160 * u, W, 420 * u);
    }
  }

  function edge(pen, color, alpha) {
    if (alpha < 0.004) return;
    const fill = pen.createRadialGradient(L.cx, L.cy, Math.min(L.W, L.H) * 0.35, L.cx, L.cy, Math.hypot(L.W, L.H) / 2);
    fill.addColorStop(0, 'rgba(' + color + ',0)');
    fill.addColorStop(1, 'rgba(' + color + ',' + alpha + ')');
    pen.fillStyle = fill;
    pen.fillRect(-60, -60, L.W + 120, L.H + 120);
  }

  // ── 放、停、跳过 ──
  const wait = new URLSearchParams(location.search).get('intro') === 'wait';
  let time = 0, playing = false, last = null, frame = 0, hint = null;

  function mount() {
    if (stage) return;
    if (window.scrollY > 0) window.scrollTo({ top: 0, behavior: 'instant' });
    stage = build();
    document.body.appendChild(stage.el);
    root.classList.add('lsc-intro-on');
    layout();
    root.classList.remove('lsc-intro-cover');
    stage.el.addEventListener('click', onClick);
    LISTEN.forEach(function (one) { window.addEventListener(one[0], one[1], { passive: one[0] !== 'keydown', capture: true }); });
  }

  // 放完和跳过都走这里：舞台整个拿掉，不留下挡点击的东西。
  function leave() {
    pause();
    root.classList.remove('lsc-intro-on', 'lsc-intro-cover');
    if (!stage) return;
    LISTEN.forEach(function (one) { window.removeEventListener(one[0], one[1], { capture: true }); });
    stage.landing.forEach(function (one) { one.card.removeAttribute('style'); });
    stage.el.remove();
    stage = hint = null;
  }

  function show(ms) {
    time = Math.min(Math.max(Number(ms) || 0, 0), DURATION);
    render(time);
  }

  function tick(now) {
    if (!playing) return;
    // 页面切到后台时不走，回来接着放，不会一下跳过去。
    if (last !== null) time += Math.min(now - last, 100);
    last = now;
    if (time >= DURATION) { leave(); return; }
    render(time);
    frame = requestAnimationFrame(tick);
  }

  function pause() {
    playing = false;
    cancelAnimationFrame(frame);
  }

  function dropHint() {
    if (hint) hint.remove();
    hint = null;
  }

  function play() {
    mount();
    pause();
    dropHint();
    if (time >= DURATION) time = 0;
    playing = true;
    last = null;
    frame = requestAnimationFrame(tick);
  }

  // 每次都重搭舞台：浏览器会沿用上一刻画好的图层，同一毫秒从不同方向跳过来，笔画边缘会差一点。
  function seek(ms) {
    leave();
    mount();
    show(ms);
  }

  // 停在第一帧等按键。
  function hold() {
    seek(0);
    hint = add(stage.front, 'div', 'lsc-i-hint', '按空格或点一下开始');
  }

  function replay() {
    leave();
    hideTip();
    time = 0;
    if (wait) hold(); else { seek(0); play(); }
  }

  function onClick() { if (hint) play(); else leave(); }

  const LEAVE_KEYS = ['Escape', 'Tab', ' ', 'Enter', 'ArrowDown', 'ArrowUp', 'PageDown', 'PageUp', 'Home', 'End'];
  function onKey(event) {
    if (event.metaKey || event.ctrlKey || event.altKey || LEAVE_KEYS.indexOf(event.key) < 0) return;
    // 舞台盖着的时候，按键不能落到下面的链接和按钮上。
    event.preventDefault();
    event.stopPropagation();
    // 按住不放会连着来，只认第一下。
    if (event.repeat) return;
    if (hint && (event.key === ' ' || event.key === 'Enter')) play(); else leave();
  }
  function onScroll() { if (window.scrollY > 2) leave(); }
  const LISTEN = [['keydown', onKey], ['wheel', leave], ['touchmove', leave], ['scroll', onScroll], ['hashchange', leave], ['resize', function () {
    layout();
    render(time);
  }]];

  // ── 重播和说明 ──
  // 放在目录末尾：目录不属于正文，不影响版式和写意见。
  const HELP = [['重播', '按 ', ['R']], ['跳过', '点一下、按 ', ['Esc'], '，或者滚动'],
    ['录屏', '地址后面加 ', ['?intro=wait'], '，停在第一帧，按空格开始'], ['不放', '出报告时加 ', ['report.py --no-intro']]];
  const tip = element('div', 'lsc-intro-tip');
  tip.id = 'lsc-intro-tip';
  tip.setAttribute('role', 'tooltip');
  tip.setAttribute('data-no-annotate', '');
  tip.hidden = true;
  add(tip, 'b', '', '开场动画怎么用');
  const list = add(tip, 'dl');
  HELP.forEach(function (one) {
    add(list, 'dt', '', one[0]);
    const words = add(list, 'dd');
    one.slice(1).forEach(function (piece) {
      if (Array.isArray(piece)) add(words, 'code', '', piece[0]); else words.append(piece);
    });
  });
  // 目录自己会滚动、会裁掉伸出去的部分，所以说明放在外面，按问号的位置摆。
  document.body.appendChild(tip);

  // 说明现在是从哪个问号打开的；点开的会留着，移上去看的移开就收。
  let opener = null, openedAt = 0, pinned = false, closing = 0;

  function showTip(button) {
    clearTimeout(closing);
    if (opener && opener !== button) hideTip();
    opener = button;
    button.setAttribute('aria-expanded', 'true');
    tip.hidden = false;
    const at = button.getBoundingClientRect();
    openedAt = at.top;
    const w = tip.offsetWidth, h = tip.offsetHeight;
    const beside = at.right + 10 + w <= window.innerWidth - 8;
    const left = beside ? at.right + 10 : Math.max(8, Math.min(at.left, window.innerWidth - w - 8));
    const top = beside ? at.bottom - h : at.top - h - 8 >= 8 ? at.top - h - 8 : at.bottom + 8;
    tip.style.left = left + 'px';
    tip.style.top = Math.max(8, Math.min(top, window.innerHeight - h - 8)) + 'px';
  }
  function hideTip() {
    clearTimeout(closing);
    if (opener) opener.setAttribute('aria-expanded', 'false');
    opener = null;
    pinned = false;
    tip.hidden = true;
  }
  // 等一小会儿再收，鼠标来得及移到说明上去选字。
  function hideSoon() {
    clearTimeout(closing);
    if (!pinned) closing = setTimeout(hideTip, 160);
  }
  tip.addEventListener('mouseenter', function () { clearTimeout(closing); });
  tip.addEventListener('mouseleave', hideSoon);
  document.addEventListener('pointerdown', function (event) {
    if (opener && !tip.contains(event.target) && !opener.contains(event.target)) hideTip();
  });
  window.addEventListener('resize', hideTip);

  document.querySelectorAll('.toc, .topbar nav').forEach(function (place) {
    const row = add(place, 'div', 'lsc-intro-tools');
    const button = add(row, 'button', 'lsc-intro-replay', '重播开场（R）');
    button.type = 'button';
    button.addEventListener('click', function () {
      const menu = button.closest('details');
      if (menu) menu.open = false;
      button.blur();
      replay();
    });
    const help = add(row, 'button', 'lsc-intro-help', '?');
    help.type = 'button';
    help.setAttribute('aria-label', '开场动画怎么用');
    help.setAttribute('aria-expanded', 'false');
    help.setAttribute('aria-describedby', tip.id);
    // 触屏点一下也会带出 mouseenter，只认真鼠标。
    help.addEventListener('pointerenter', function (event) { if (event.pointerType === 'mouse') showTip(help); });
    help.addEventListener('pointerleave', function (event) { if (event.pointerType === 'mouse') hideSoon(); });
    help.addEventListener('click', function () {
      if (opener === help && pinned) { hideTip(); return; }
      showTip(help);
      pinned = true;
    });
    help.addEventListener('blur', hideSoon);
    // 问号跟着滚走了，说明就不留在原地。点问号时目录自己挪一点的不算。
    place.addEventListener('scroll', function () {
      if (opener && Math.abs(opener.getBoundingClientRect().top - openedAt) > 4) hideTip();
    }, { passive: true });
    if (place.closest('details')) place.closest('details').addEventListener('toggle', hideTip);
  });
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && opener) hideTip();
  });
  document.addEventListener('keydown', function (event) {
    if (event.key.toLowerCase() !== 'r' || event.metaKey || event.ctrlKey || event.altKey || event.repeat) return;
    if (event.target.closest && event.target.closest('input, textarea, select, [contenteditable]')) return;
    replay();
  });

  window.lscIntro = {
    duration: DURATION, play: play, seek: seek, skip: leave, replay: replay,
    // 几个好截图的时刻：名字亮了、扫完、单独亮、数字齐了、盖了章、开始落位。
    marks: { name: NAME.shrink[0] - 100, scanned: BOARD.pull[1], focus: BOARD.focus + 600, numbers: SEAL.fall - 40, seal: LAND.start - 200, land: LAND.start },
    get time() { return time; },
    get playing() { return playing; },
  };

  if (!root.classList.contains('lsc-intro-cover')) return;
  try {
    if (wait) {
      // 看完往下翻过再刷新，也要从第一帧开始。
      history.scrollRestoration = 'manual';
      hold();
    } else if (window.scrollY > 0) leave();
    else { seek(0); play(); }
  } catch (error) {
    // 动画出错不能挡住报告。
    leave();
    console.warn('开场动画没有放：' + error);
  }
})();
