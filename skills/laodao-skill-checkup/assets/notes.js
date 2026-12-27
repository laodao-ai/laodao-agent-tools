// 划选写意见、看列表、复制意见。意见存在浏览器里，复制后粘回对话。
// 源码里不能出现脚本结束标签和 HTML 注释开头，否则会截断页面。说明都单独占一行：写进页面时按行去掉。
(function () {
  'use strict';

  // ── 处理文字，不碰页面 ─────────────────────────────────────────────────────────

  // 引用最多留多少个字。
  const QUOTE_MAX = 500;
  // 前后文各留多少个字。
  const CONTEXT_MAX = 32;
  // 取前后文时往外看多远，留足源码里的缩进空白。
  const CONTEXT_WINDOW = 400;

  function isHigh(c) { return c >= 0xD800 && c <= 0xDBFF; }
  function isLow(c) { return c >= 0xDC00 && c <= 0xDFFF; }

  // 取前 max 个码点，不把一个字的代理对切成两半。
  function headCodepoints(text, max) {
    let i = 0;
    for (let count = 0; i < text.length && count < max; count++) {
      i += isHigh(text.charCodeAt(i)) && i + 1 < text.length && isLow(text.charCodeAt(i + 1)) ? 2 : 1;
    }
    const out = text.slice(0, i);
    // 输入本身可能在代理对中间被切过，末尾剩半个就去掉。
    return out && isHigh(out.charCodeAt(out.length - 1)) ? out.slice(0, -1) : out;
  }

  function tailCodepoints(text, max) {
    let i = text.length;
    for (let count = 0; i > 0 && count < max; count++) {
      i -= isLow(text.charCodeAt(i - 1)) && i - 2 >= 0 && isHigh(text.charCodeAt(i - 2)) ? 2 : 1;
    }
    const out = text.slice(i);
    return out && isLow(out.charCodeAt(0)) ? out.slice(1) : out;
  }

  // 定位时两边都去掉空白再比：页面重写后换行和缩进常会变，字没变就该找得到。
  // rawOf[k] 是去空白后第 k 个字符在原文里的位置。
  function compactText(raw) {
    const chars = [], rawOf = [];
    for (let i = 0; i < raw.length; i++) {
      if (/\s/.test(raw[i])) continue;
      chars.push(raw[i]);
      rawOf.push(i);
    }
    return { text: chars.join(''), rawOf: rawOf };
  }

  function withoutSpace(text) { return String(text || '').replace(/\s+/g, ''); }

  // 在去掉空白的正文里找意见原文的起点，找不到返回 -1。
  // 依次试「前文 + 原文 + 后文」「前文 + 原文」，最后只在原文全篇唯一时采用。
  // 前后文都为空时跳过前两级：那等于「取第一处」，原文出现多处会指错地方。
  function locateNote(compact, note) {
    const quote = withoutSpace(note.quote);
    if (!quote) return -1;
    const before = withoutSpace(note.before);
    const after = withoutSpace(note.after);
    let i;
    if (before || after) {
      i = compact.indexOf(before + quote + after);
      if (i >= 0) return i + before.length;
    }
    if (before) {
      i = compact.indexOf(before + quote);
      if (i >= 0) return i + before.length;
    }
    i = compact.indexOf(quote);
    return i >= 0 && compact.indexOf(quote, i + 1) < 0 ? i : -1;
  }

  // 选区分段拼成给人看的引用。pieces = [{text, pre, breakBefore}]。
  // 普通文字的连续空白并成一个空格；pre 里的空白原样留；breakBefore 表示和上一段不在同一行。
  function joinPieces(pieces) {
    let out = '';
    pieces.forEach(function (p) {
      let text = p.pre ? p.text : p.text.replace(/\s+/g, ' ');
      if (p.breakBefore && out) {
        out = out.replace(/ +$/, '') + '\n';
        if (!p.pre) text = text.replace(/^ /, '');
      }
      out += text;
    });
    return out.trim();
  }

  // 截断后的原文和它紧邻的前后文。start 是选区在正文里的起点，quote 是拼好的引用。
  function selectionContext(raw, start, quote) {
    const kept = headCodepoints(quote, QUOTE_MAX);
    // 引用的空白和正文不一样，按非空白字数往后数，得到引用在正文里的终点。
    let left = withoutSpace(kept).length, end = start;
    while (end < raw.length && left > 0) {
      if (!/\s/.test(raw[end])) left -= 1;
      end += 1;
    }
    const oneSpace = function (s) { return s.replace(/\s+/g, ' '); };
    return {
      quote: kept,
      before: tailCodepoints(oneSpace(raw.slice(Math.max(0, start - CONTEXT_WINDOW), start)), CONTEXT_MAX),
      after: headCodepoints(oneSpace(raw.slice(end, end + CONTEXT_WINDOW)), CONTEXT_MAX),
    };
  }

  function isNoteId(s) { return typeof s === 'string' && /^[0-9a-f]{16}$/.test(s); }
  function idFromBytes(bytes) {
    return Array.from(bytes, function (b) { return (b < 16 ? '0' : '') + b.toString(16); }).join('');
  }

  function pad2(n) { return (n < 10 ? '0' : '') + n; }
  function formatLocalTime(d) {
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + ' ' +
      pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds());
  }

  function oneLine(s) { return String(s).replace(/\s*[\r\n]+\s*/g, ' ').trim(); }

  // 一条意见出自哪里：页面写在 data-where 里，没有时用标题。
  function whereText(note) {
    return oneLine(note.where || note.heading || '（没有标题）');
  }

  function toLines(text) { return String(text).replace(/\r\n?/g, '\n').split('\n'); }

  // 复制文本：第一行说怎么处理，后面是各条意见。args = {title, source, page, version, copiedAt, notes}
  function buildCopyText(args) {
    const parts = [
      '请用 laodao-skill-checkup 处理：下面是看了评估报告后写的意见，逐条改源文件 `' + args.source + '`，再重出报告。',
      '',
      '# ' + oneLine(args.title) + '的意见',
      '',
      '页面：`' + args.page + '`，' + args.version,
      '复制于：' + args.copiedAt,
    ];
    args.notes.forEach(function (n) {
      parts.push('', '## ' + n.n + '. ' + whereText(n), '', '划选的原文：', '');
      parts.push(toLines(n.quote).map(function (l) { return '> ' + l; }).join('\n'), '', '意见：', '');
      // 意见里以 # 开头的行加反斜杠，免得被当成下一条意见的标题。
      parts.push(toLines(n.comment).map(function (l) { return l.charAt(0) === '#' ? '\\' + l : l; }).join('\n'));
    });
    return parts.join('\n') + '\n';
  }

  function str(v) { return typeof v === 'string' ? v : ''; }

  // 规整一条存在浏览器里的意见。缺引用或意见正文的返回 null。
  function cleanNote(raw) {
    if (!raw || typeof raw.quote !== 'string' || typeof raw.comment !== 'string') return null;
    return {
      id: isNoteId(raw.id) ? raw.id : '', n: typeof raw.n === 'number' ? raw.n : 0,
      heading: str(raw.heading), anchor: str(raw.anchor), where: str(raw.where),
      quote: raw.quote, before: str(raw.before), after: str(raw.after), comment: raw.comment,
      copied: raw.copied === true,
    };
  }

  // 等页面自己的脚本先跑完再定位，它们可能会在加载时生成正文。
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();

  function start() {
    // ── 状态 ────────────────────────────────────────────────────────────────
    const root = document.querySelector('main');
    const storeKey = 'laodao-skill-checkup:' + location.pathname;
    // 意见存 localStorage。
    const state = { next: 1, notes: [] };
    // 划选还没写成意见的选区 {range, segments}。
    let pending = null;
    // 意见输入框的状态 {noteId, draft, returnFocus}。
    let dialog = null;
    // 复制框的状态 {ids, returnFocus}。
    let copying = null;

    // ── 界面骨架。放进 Shadow DOM，页面样式和这里的样式互不影响 ────────────────────────
    function make(tag, className, text) {
      const el = document.createElement(tag);
      if (className) el.className = className;
      if (text !== undefined) el.textContent = text;
      return el;
    }
    function makeButton(text, className, onClick) {
      const b = make('button', className, text);
      b.type = 'button';
      if (onClick) b.addEventListener('click', onClick);
      return b;
    }

    // 宿主挂在 html 下，不挂在 body 下：body 可能是网格或带 transform，会影响固定定位和页面自己的选择器。
    const host = make('div');
    host.id = 'note-host';
    host.setAttribute('data-no-annotate', '');
    const shadow = host.attachShadow({ mode: 'open' });
    const ui = make('div', 'note-ui');
    shadow.append(make('style', '', document.getElementById('note-style').textContent), ui);
    document.documentElement.append(host);
    // 页面可能用键盘翻页。在批注界面里打字时，按键不传给页面。
    ['keydown', 'keyup', 'keypress'].forEach(function (type) {
      host.addEventListener(type, function (e) { e.stopPropagation(); });
    });

    const notices = make('div', 'note-notices');
    const toggle = makeButton('', 'note-toggle', function () { setDrawer(true); });
    toggle.setAttribute('aria-expanded', 'false');
    const annotateBtn = makeButton('写意见', 'note-write');
    annotateBtn.hidden = true;

    const drawer = make('section', 'note-drawer');
    drawer.hidden = true;
    drawer.setAttribute('aria-label', '意见');
    const drawerHead = make('div', 'note-drawer-head');
    const drawerTitle = make('h2');
    drawerTitle.tabIndex = -1;
    const drawerClose = makeButton('收起', 'note-btn note-drawer-close', function () { setDrawer(false); });
    drawerHead.append(drawerTitle, drawerClose);
    const actions = make('div', 'note-actions');
    const copyBtn = makeButton('复制意见', 'note-btn note-primary note-copy', function () { doCopy(false, copyBtn); });
    const copyAllBtn = makeButton('复制全部', 'note-btn note-copy-all', function () { doCopy(true, copyAllBtn); });
    const clearBtn = makeButton('清空', 'note-btn note-clear', clearNotes);
    actions.append(copyBtn, copyAllBtn, clearBtn);
    const scroll = make('div', 'note-scroll');
    const hint = make('p', 'note-hint note-jump-hint');
    hint.setAttribute('role', 'status');
    const emptyHint = make('p', 'note-hint', '在正文划选文字，点「写意见」。');
    const noteList = make('ol', 'note-list note-list-items');
    scroll.append(hint, emptyHint, noteList);
    drawer.append(drawerHead, actions, scroll);

    function makeDialog(id, title) {
      const overlay = make('div', 'note-overlay');
      overlay.hidden = true;
      const panel = make('div', 'note-panel');
      panel.id = id;
      panel.setAttribute('role', 'dialog');
      panel.setAttribute('aria-modal', 'true');
      panel.setAttribute('aria-label', title);
      const heading = make('h2', '', title);
      panel.append(heading);
      overlay.append(panel);
      return { overlay: overlay, panel: panel, heading: heading };
    }

    const noteDialog = makeDialog('note-dialog', '写意见');
    const noteQuote = make('div', 'note-quote');
    const noteText = make('textarea', 'note-text');
    noteText.rows = 5;
    noteText.setAttribute('aria-label', '意见');
    const noteError = make('p', 'note-error');
    noteError.setAttribute('role', 'status');
    const noteActions = make('div', 'note-panel-actions');
    noteActions.append(makeButton('取消', 'note-btn', function () { closeNoteDialog(true); }),
      makeButton('保存', 'note-btn note-primary note-save', saveNoteDialog));
    noteDialog.panel.append(noteQuote, noteText, noteError, make('p', 'note-hint', 'Ctrl/⌘ + Enter 保存，Esc 取消'), noteActions);

    const copyDialog = makeDialog('note-copy-dialog', '复制意见');
    const copyStatus = make('p', 'note-hint note-copy-status');
    copyStatus.setAttribute('role', 'status');
    const copyText = make('textarea', 'note-copy-text');
    copyText.rows = 14;
    copyText.readOnly = true;
    copyText.setAttribute('aria-label', '意见全文');
    const markBtn = makeButton('标记为已复制', 'note-btn', function () {
      markCopied(copying.ids);
      markBtn.hidden = true;
      copyStatus.textContent = '已标记为已复制。';
    });
    const copyActions = make('div', 'note-panel-actions');
    copyActions.append(markBtn, makeButton('关闭', 'note-btn note-primary note-copy-close', closeCopyDialog));
    copyDialog.panel.append(copyStatus, copyText, copyActions);

    ui.append(notices, annotateBtn, toggle, drawer, noteDialog.overlay, copyDialog.overlay);

    const shownNotices = new Set();
    function showNotice(text) {
      // 每次保存都会失败，只提示一次。
      if (shownNotices.has(text)) return;
      shownNotices.add(text);
      const box = make('div', 'note-notice');
      box.setAttribute('role', 'alert');
      box.append(make('span', '', text), makeButton('知道了', 'note-btn', function () { box.remove(); }));
      notices.append(box);
    }

    // ── 存取 ──────────────────────────────────────────────────────────────────
    const STORAGE_WARNING = '意见存不进浏览器，刷新后会丢。写完请及时复制。';

    function saveState() {
      try {
        localStorage.setItem(storeKey, JSON.stringify({ next: state.next, notes: state.notes.map(cleanNote) }));
      } catch (e) { showNotice(STORAGE_WARNING); }
    }

    function newNoteId() { return idFromBytes(crypto.getRandomValues(new Uint8Array(8))); }

    function loadState() {
      // 先试写一次：有的环境读得出、写不进，要在写意见之前就提示。
      try {
        localStorage.setItem(storeKey + ':probe', '1');
        localStorage.removeItem(storeKey + ':probe');
      } catch (e) {
        showNotice(STORAGE_WARNING);
      }
      try {
        const stored = JSON.parse(localStorage.getItem(storeKey));
        if (!stored || !Array.isArray(stored.notes)) return;
        state.notes = stored.notes.map(cleanNote).filter(Boolean);
        state.notes.forEach(function (n) { if (!n.id) n.id = newNoteId(); });
        const largest = Math.max(0, ...state.notes.map(function (n) { return n.n; }));
        state.next = Math.max(Number(stored.next) || 1, largest + 1);
        // 读不出或存档坏了，当作没有意见。
      } catch (e) { state.notes = []; }
    }

    // ── 正文文字 ────────────────────────────────────────────────────────────────
    // 脚本和样式的内容不是正文。带 data-no-annotate 的不接受意见。
    const SKIPPED = 'script, style, noscript, template, textarea, [data-no-annotate]';

    function elementOf(node) { return node.nodeType === 1 ? node : node.parentElement; }
    function isSkipped(node) { return !!node.parentElement.closest(SKIPPED); }

    function textNodesIn(container) {
      const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
      const nodes = [];
      while (walker.nextNode()) nodes.push(walker.currentNode);
      return nodes;
    }

    // 正文全文，以及每个文本节点在全文里的起点。
    function readText() {
      const nodes = textNodesIn(root).filter(function (node) { return !isSkipped(node); });
      const startOf = new Map();
      let raw = '';
      nodes.forEach(function (node) { startOf.set(node, raw.length); raw += node.data; });
      const compact = compactText(raw);
      return { nodes: nodes, startOf: startOf, raw: raw, compact: compact.text, rawOf: compact.rawOf };
    }

    // 选区覆盖的文本分段 [{node, start, end}]。选区带到正文之外的文字时返回空。
    function segmentsOfRange(range) {
      const segments = [];
      for (const node of textNodesIn(elementOf(range.commonAncestorContainer))) {
        // 三击选整段时，终点常落在下一段的开头。intersectsNode 不会把那一段算进来。
        if (!range.intersectsNode(node) || isSkipped(node)) continue;
        const start = node === range.startContainer ? range.startOffset : 0;
        const end = node === range.endContainer ? range.endOffset : node.data.length;
        if (end <= start) continue;
        if (!root.contains(node)) {
          if (/\S/.test(node.data.slice(start, end))) return [];
          continue;
        }
        segments.push({ node: node, start: start, end: end });
      }
      return segments;
    }

    function hasText(segment) { return /\S/.test(segment.node.data.slice(segment.start, segment.end)); }

    // 在正文里找一条意见，返回 {status, segments}。
    // hl 已定位并高亮；unmarked 原文还在但没高亮；orphan 原文对不上了。
    function placeNote(text, note) {
      const quote = withoutSpace(note.quote);
      const at = locateNote(text.compact, note);
      if (at < 0) {
        // 原文出现多处、前后文又都变了：不猜是哪一处。
        return { status: quote && text.compact.indexOf(quote) >= 0 ? 'unmarked' : 'orphan', segments: [] };
      }
      const from = text.rawOf[at], to = text.rawOf[at + quote.length - 1] + 1;
      const segments = text.nodes.map(function (node) {
        const base = text.startOf.get(node);
        return { node: node, start: Math.max(0, from - base), end: Math.min(node.data.length, to - base) };
      }).filter(function (s) { return s.end > s.start && hasText(s); });
      return { status: canHighlight ? 'hl' : 'unmarked', segments: segments };
    }

    // ── 高亮。用 CSS 自定义高亮：不改正文的结构，弹性布局和 SVG 都不会被撑坏 ──────────────
    const canHighlight = typeof Highlight === 'function' && !!(window.CSS && CSS.highlights);

    function paint(name, segments, priority) {
      if (!canHighlight) return;
      const highlight = new Highlight();
      highlight.priority = priority;
      segments.forEach(function (s) {
        const range = document.createRange();
        range.setStart(s.node, s.start);
        range.setEnd(s.node, s.end);
        highlight.add(range);
      });
      CSS.highlights.set(name, highlight);
    }

    // 意见有变动后调用：重算要显示哪些、在正文哪里，再重画高亮和列表。
    function refresh() {
      const text = readText();
      const marked = [];
      state.notes.forEach(function (note) {
        const placed = placeNote(text, note);
        note.status = placed.status;
        marked.push(...placed.segments);
      });
      paint('note-mark', marked, 1);
      drawList();
    }

    // ── 划选和「写意见」按钮 ──────────────────────────────────────────────────────
    // 手指或鼠标正按着「写意见」。
    let pressing = false;

    function captureSelection() {
      const selection = window.getSelection();
      if (!selection || !selection.rangeCount || selection.isCollapsed) return null;
      const range = selection.getRangeAt(0);
      const segments = segmentsOfRange(range);
      return segments.some(hasText) ? { range: range.cloneRange(), segments: segments } : null;
    }

    function placeAnnotateBtn() {
      if (!pending || annotateBtn.hidden) return;
      const rects = pending.range.getClientRects();
      const rect = rects.length ? rects[rects.length - 1] : pending.range.getBoundingClientRect();
      let top = rect.bottom + 8;
      if (top > window.innerHeight - 44) top = rect.top - 44;
      // 选区滚出视口时按钮停在边缘，仍然点得到。
      annotateBtn.style.top = Math.min(Math.max(8, top), window.innerHeight - 44) + 'px';
      annotateBtn.style.left = Math.min(Math.max(8, rect.right), window.innerWidth - 100) + 'px';
    }

    document.addEventListener('selectionchange', function () {
      // 触屏上点按钮会先清掉选区，这时不能把按钮收走。
      if (dialog || copying || pressing) return;
      pending = captureSelection();
      annotateBtn.hidden = !pending;
      placeAnnotateBtn();
    });
    // capture：正文可能在自己的滚动容器里滚，那种滚动事件不冒泡。
    window.addEventListener('scroll', placeAnnotateBtn, { passive: true, capture: true });
    window.addEventListener('resize', placeAnnotateBtn);
    annotateBtn.addEventListener('pointerdown', function () { pressing = true; });
    window.addEventListener('pointerup', function () { setTimeout(function () { pressing = false; }, 0); }, true);
    window.addEventListener('pointercancel', function () { pressing = false; }, true);
    // 保住选区。
    annotateBtn.addEventListener('mousedown', function (e) { e.preventDefault(); });
    annotateBtn.addEventListener('click', function () {
      if (pending) openNoteDialog(null, describeSelection(pending.segments), toggle);
    });

    // 最近的非行内祖先。两段文字的这个祖先不同，就说明不在同一行里。
    function blockOf(node) {
      let el = node.parentElement;
      while (el.parentElement && /^(inline|contents)$/.test(getComputedStyle(el).display)) el = el.parentElement;
      return el;
    }

    function quoteOf(segments) {
      let lastBlock = null;
      const pieces = [];
      segments.forEach(function (s) {
        const text = s.node.data.slice(s.start, s.end);
        const block = blockOf(s.node);
        const pre = /^(pre|break-spaces)/.test(getComputedStyle(s.node.parentElement).whiteSpace);
        // 标签之间的缩进和换行不是内容；同一行里两个元素之间的空格是。
        if (!pre && !/\S/.test(text) && block !== lastBlock) return;
        const afterBr = !!s.node.previousSibling && s.node.previousSibling.nodeName === 'BR';
        pieces.push({ text: text, pre: pre, breakBefore: block !== lastBlock || afterBr });
        lastBlock = block;
      });
      return joinPieces(pieces);
    }

    // 选区之前最近的标题。放在别的小节、折叠区或侧栏里的标题不算：它管不到这里。
    function headingBefore(node) {
      let found = '';
      root.querySelectorAll('h1, h2, h3, h4, h5, h6').forEach(function (h) {
        const scope = h.closest('section, article, aside, details, nav');
        const precedes = h.contains(node) || (h.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING);
        if (precedes && (!scope || scope.contains(node)) && !h.closest(SKIPPED)) found = h.textContent.replace(/\s+/g, ' ').trim();
      });
      return found;
    }

    // 选区 → 一条还没有意见正文的意见。
    function describeSelection(segments) {
      const withText = segments.filter(hasText);
      const first = withText[0];
      const el = first.node.parentElement;
      const text = readText();
      const context = selectionContext(text.raw, text.startOf.get(first.node) + first.start, quoteOf(segments));
      const anchorEl = el.closest('[id]');
      const whereEl = el.closest('[data-where]');
      return {
        heading: headingBefore(first.node),
        anchor: anchorEl ? anchorEl.id : '',
        where: whereEl ? whereEl.getAttribute('data-where') : '',
        quote: context.quote, before: context.before, after: context.after,
      };
    }

    // ── 对话框 ────────────────────────────────────────────────────────────────
    // 在捕获阶段统一处理：焦点落在页面上时 Esc 也要能关闭，Tab 要能回到对话框里。
    // 输入法组字时的按键留给输入法。
    document.addEventListener('keydown', function (e) {
      if (e.isComposing || e.keyCode === 229) return;
      const open = copying ? copyDialog : dialog ? noteDialog : null;
      if (!open) {
        if (e.key === 'Escape' && !drawer.hidden && shadow.activeElement) setDrawer(false);
        return;
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        if (copying) closeCopyDialog(); else closeNoteDialog(true);
      } else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && dialog && !copying) {
        e.preventDefault();
        saveNoteDialog();
      } else if (e.key === 'Tab') {
        const items = Array.from(open.panel.querySelectorAll('textarea, button')).filter(function (el) { return !el.hidden; });
        const at = items.indexOf(shadow.activeElement);
        const next = at < 0 ? 0 : (at + (e.shiftKey ? -1 : 1) + items.length) % items.length;
        e.preventDefault();
        items[next].focus();
      }
    }, true);

    // 原来的按钮可能已经随列表重画没了，或随抽屉收起了，那就落到还看得见的地方。
    function restoreFocus(target) {
      const usable = [target, drawerTitle, toggle].find(function (el) {
        return el && el.isConnected && !el.disabled && el.getClientRects().length > 0;
      });
      if (usable) usable.focus();
    }

    // note 是要编辑的意见；新写时为 null，draft 是选区的描述。
    function openNoteDialog(note, draft, returnFocus) {
      dialog = { noteId: note ? note.id : null, draft: draft, returnFocus: returnFocus };
      noteDialog.heading.textContent = note ? '编辑意见' : '写意见';
      noteQuote.textContent = (note || draft).quote;
      noteText.value = note ? note.comment : '';
      noteError.textContent = '';
      noteDialog.overlay.hidden = false;
      noteText.focus();
    }

    function closeNoteDialog(cancelled) {
      const closed = dialog;
      dialog = null;
      noteDialog.overlay.hidden = true;
      if (cancelled && closed.draft && pending) {
        // 取消新写的意见：选区放回去，「写意见」按钮还在。
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(pending.range);
        return;
      }
      restoreFocus(closed.returnFocus);
    }

    function saveNoteDialog() {
      const comment = noteText.value.trim();
      if (!comment) {
        noteError.textContent = '意见不能为空';
        noteText.focus();
        return;
      }
      if (dialog.noteId) {
        const note = state.notes.find(function (n) { return n.id === dialog.noteId; });
        if (note) { note.comment = comment; note.copied = false; }
      } else {
        state.notes.push(Object.assign({ id: newNoteId(), n: state.next, comment: comment, copied: false }, dialog.draft));
        state.next += 1;
        pending = null;
        annotateBtn.hidden = true;
        window.getSelection().removeAllRanges();
      }
      saveState();
      refresh();
      closeNoteDialog(false);
    }

    // ── 意见列表 ────────────────────────────────────────────────────────────────
    const STATUS_TEXT = { orphan: '原文已对不上', unmarked: '未在正文高亮' };
    let clearTimer = null;

    function setDrawer(open) {
      drawer.hidden = !open;
      toggle.hidden = open;
      toggle.setAttribute('aria-expanded', String(open));
      // 页面脚本可能在这期间改过正文，打开时重新定位一次。
      if (open) { refresh(); drawerTitle.focus(); } else toggle.focus();
    }

    function buildItem(note, options) {
      const li = make('li', 'note-item');
      const head = make('div', 'note-item-head', options.head + ' ' + whereText(note));
      options.badges.filter(Boolean).forEach(function (text) { head.append(make('span', 'note-badge', text)); });
      li.append(head, make('div', 'note-quote', note.quote), make('div', 'note-comment', note.comment));
      const row = make('div', 'note-item-actions');
      if (options.status !== 'orphan') row.append(makeButton('定位', 'note-btn note-jump', function () { jumpTo(note); }));
      row.append(...options.buttons);
      if (row.childNodes.length) li.append(row);
      return li;
    }

    function drawList() {
      // 先撤掉「清空」的定时器，免得它把之后新进入的确认状态提前还原。
      clearTimeout(clearTimer);
      clearBtn.dataset.armed = '';
      clearBtn.textContent = '清空';
      hint.textContent = '';

      const total = state.notes.length;
      const fresh = state.notes.filter(function (n) { return !n.copied; }).length;
      toggle.textContent = '意见 ' + total + (fresh ? ' · ' + fresh + ' 条未复制' : '');
      drawerTitle.textContent = '意见（' + total + '）';
      emptyHint.hidden = total > 0;
      copyBtn.textContent = '复制意见（' + fresh + '）';
      copyBtn.disabled = fresh === 0;
      copyAllBtn.disabled = total === 0;
      clearBtn.disabled = total === 0;

      noteList.replaceChildren(...state.notes.map(function (note) {
        const edit = makeButton('编辑', 'note-btn note-edit', function () { openNoteDialog(note, null, edit); });
        const del = makeButton('删除', 'note-btn note-delete', function () { deleteNotes([note.id]); });
        return buildItem(note, {
          head: '#' + note.n, status: note.status, buttons: [edit, del],
          badges: [note.copied && '已复制', STATUS_TEXT[note.status]],
        });
      }));
    }

    function deleteNotes(ids) {
      state.notes = state.notes.filter(function (n) { return ids.indexOf(n.id) < 0; });
      saveState();
      refresh();
      drawerTitle.focus();
    }

    // 清空要点两次，4 秒内没点第二次就还原。
    function clearNotes() {
      if (clearBtn.dataset.armed) {
        deleteNotes(state.notes.map(function (n) { return n.id; }));
        return;
      }
      clearBtn.dataset.armed = '1';
      clearBtn.textContent = '再点一次确认清空';
      clearTimer = setTimeout(function () { clearBtn.dataset.armed = ''; clearBtn.textContent = '清空'; }, 4000);
    }

    // 展开包着 el 的所有折叠区。el 在 summary 里时，那一层收着也看得见，不用展开。
    function openFolds(el) {
      for (let child = el; child.parentElement; child = child.parentElement) {
        const parent = child.parentElement;
        if (parent.nodeName === 'DETAILS' && child.nodeName !== 'SUMMARY') parent.open = true;
      }
    }

    function overlaps(a, b) { return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom; }

    function jumpTo(note) {
      hint.textContent = '';
      const segments = placeNote(readText(), note).segments;
      if (!segments.length) {
        const anchorEl = note.anchor && document.getElementById(note.anchor);
        if (anchorEl) { openFolds(anchorEl); anchorEl.scrollIntoView({ block: 'start', behavior: 'instant' }); }
        hint.textContent = '分不清是哪一处' + (anchorEl ? '，已滚到它所在的小节' : '，没有滚动') + '。';
        return;
      }
      const target = segments[0].node.parentElement;
      openFolds(target);
      target.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
      const range = document.createRange();
      range.setStart(segments[0].node, segments[0].start);
      range.setEnd(segments[0].node, segments[0].end);
      let rect = range.getBoundingClientRect();
      if (!rect.width && !rect.height) {
        hint.textContent = '这段文字现在没有显示，可能在没打开的标签页里。';
        return;
      }
      if (rect.top < 0 || rect.bottom > window.innerHeight) {
        // 段落比屏幕还高时，居中的是段落，不是这句话。
        window.scrollBy({ top: rect.top - window.innerHeight / 2, behavior: 'instant' });
        rect = range.getBoundingClientRect();
      }
      paint('note-flash', segments, 2);
      setTimeout(function () { paint('note-flash', [], 2); }, 1200);
      // 抽屉正好盖住这句话时收起来，窄屏上基本都会。
      if (overlaps(rect, drawer.getBoundingClientRect())) setDrawer(false);
    }

    // ── 复制 ──────────────────────────────────────────────────────────────────
    function markCopied(ids) {
      state.notes.forEach(function (n) { if (ids.indexOf(n.id) >= 0) n.copied = true; });
      saveState();
      refresh();
    }

    function legacyCopy() {
      copyText.focus();
      copyText.select();
      try { return document.execCommand('copy'); } catch (e) { return false; }
    }

    // 先试 Clipboard API，不行再试 execCommand。返回有没有成功。
    async function autoCopy(text) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (e) {
        return legacyCopy();
      }
    }

    async function doCopy(all, returnFocus) {
      const picked = state.notes.filter(function (n) { return all || !n.copied; });
      if (!picked.length) return;
      const path = decodeURIComponent(location.pathname);
      const text = buildCopyText({
        title: document.title, source: root.dataset.source, version: root.dataset.version,
        // 给别人看的页面，复制出去的文字里不带本机的目录。
        page: root.dataset.shared ? path.split('/').pop() : path,
        copiedAt: formatLocalTime(new Date()), notes: picked,
      });
      const current = { ids: picked.map(function (n) { return n.id; }), returnFocus: returnFocus };
      copying = current;
      copyText.value = text;
      copyStatus.textContent = '正在复制…';
      markBtn.hidden = true;
      copyDialog.overlay.hidden = false;
      copyText.focus();
      copyText.select();
      const ok = await autoCopy(text);
      // 剪贴板已经写进去了就算已复制，不管对话框是不是已经关了。
      if (ok) markCopied(current.ids);
      if (copying !== current) return;
      copyText.focus();
      copyText.select();
      markBtn.hidden = ok;
      copyStatus.textContent = ok
        ? '已复制 ' + picked.length + ' 条意见。粘贴不出来时，下面的全文已选中，可以手动复制。'
        : '自动复制失败。下面的全文已选中，请按 Ctrl/⌘ + C 手动复制，再点「标记为已复制」。';
    }

    function closeCopyDialog() {
      const closed = copying;
      copying = null;
      copyDialog.overlay.hidden = true;
      restoreFocus(closed.returnFocus);
    }

    // ── 启动 ──────────────────────────────────────────────────────────────────
    loadState();
    refresh();
  }
})();
