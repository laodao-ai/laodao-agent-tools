// 目录、当前节高亮、细节全部展开和收起。不跑脚本时正文照常可读，只是没有目录。
// 说明都单独占一行：写进页面时按行去掉。
(function () {
  'use strict';

  const main = document.querySelector('main');
  if (!main) return;

  function element(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text) el.textContent = text;
    return el;
  }

  // 目录要靠 id 跳转，没有的补一个不重复的。
  function ensureId(el, prefix) {
    let n = 1;
    while (!el.id) {
      if (!document.getElementById(prefix + n)) el.id = prefix + n;
      n += 1;
    }
    return el.id;
  }

  // 小标题里的 .tag 标签不进目录。
  function subheadingText(heading) {
    const copy = heading.cloneNode(true);
    copy.querySelectorAll('.tag').forEach(function (el) { el.remove(); });
    return copy.textContent.replace(/\s+/g, ' ').trim();
  }

  // 一节里的小标题。
  function readSubheadings(section) {
    return Array.from(section.querySelectorAll('h3')).filter(subheadingText).map(function (heading) {
      return { el: heading, id: ensureId(heading, 'heading-'), title: subheadingText(heading) };
    });
  }

  // <main> 下面带标题的 <header> 和 <section> 各算一节。
  function readSections() {
    const sections = [];
    Array.from(main.children).forEach(function (el) {
      const heading = el.matches('header, section') && el.querySelector('h1, h2');
      if (!heading) return;
      const number = el.querySelector('.section-head .number');
      sections.push({
        el: el,
        id: ensureId(el, 'section-'),
        title: heading.textContent.trim(),
        number: number ? number.textContent.trim() : '',
        subs: readSubheadings(el),
      });
    });
    return sections;
  }

  function link(id, number, title) {
    const a = element('a');
    a.href = '#' + id;
    if (number) a.appendChild(element('span', 'toc-number', number));
    a.appendChild(element('span', 'toc-title', title));
    // 长标题在目录里会截断，悬停时看全文。
    a.title = title;
    return a;
  }

  function buildNav(sections) {
    const nav = element('nav');
    nav.setAttribute('aria-label', '目录');
    const list = element('ol', 'toc-list');
    sections.forEach(function (section) {
      const item = element('li');
      item.appendChild(link(section.id, section.number, section.title));
      if (section.subs.length) {
        const subs = element('ol', 'toc-subs');
        section.subs.forEach(function (sub) {
          const row = element('li');
          row.appendChild(link(sub.id, '', sub.title));
          subs.appendChild(row);
        });
        item.appendChild(subs);
      }
      list.appendChild(item);
    });
    nav.appendChild(list);
    return nav;
  }

  // 页面里没有折叠区就不放按钮。
  function buildToggle(details) {
    const button = element('button', 'toggle-details');
    button.type = 'button';
    button.hidden = details.length === 0;
    return button;
  }

  const sections = readSections();
  if (!sections.length) return;
  const details = Array.from(main.querySelectorAll('details'));

  // 宽屏的左侧目录和窄屏的顶部条各有一份目录，由样式决定显示哪一份。
  const side = element('aside', 'toc');
  const sideHead = element('div', 'toc-head');
  sideHead.append(element('b', '', '目录'), buildToggle(details));
  side.append(sideHead, buildNav(sections));

  const bar = element('div', 'topbar');
  const menu = element('details');
  const summary = element('summary', '', '目录');
  const barSection = element('span', 'topbar-section');
  summary.appendChild(barSection);
  menu.append(summary, buildNav(sections));
  bar.append(menu, buildToggle(details));

  // 目录重复正文的标题，不让意见落在上面。
  [side, bar].forEach(function (el) { el.setAttribute('data-no-annotate', ''); });
  document.body.insertBefore(side, main);
  document.body.insertBefore(bar, main);
  document.body.classList.add('with-toc');

  // ── 全部展开 / 收起 ──
  const buttons = [side, bar].map(function (el) { return el.querySelector('.toggle-details'); });

  function allOpen() {
    return details.every(function (el) { return el.open; });
  }
  function updateButtons() {
    buttons.forEach(function (button) { button.textContent = allOpen() ? '细节全部收起' : '细节全部展开'; });
  }
  buttons.forEach(function (button) {
    button.addEventListener('click', function () {
      const open = !allOpen();
      details.forEach(function (el) { el.open = open; });
      updateButtons();
    });
  });
  // 读者单独开合某一个时，按钮上的字要跟着变，各小节的位置也变了。
  details.forEach(function (el) {
    el.addEventListener('toggle', function () { updateButtons(); requestMark(); });
  });
  updateButtons();

  // ── 当前节高亮 ──
  let marked = '';
  let waiting = false;
  // 刚从目录里点的那一项，读者自己滚动之前都高亮它。
  // 小节很短或者靠近页尾时，按位置会算到别的小节。
  let picked = null;

  // 顶边已经越过 y 的最后一个；都没越过就是 null。收起的折叠区里的不算。
  function lastAbove(items, y) {
    let found = null;
    items.forEach(function (item) {
      if (item.el.checkVisibility() && item.el.getBoundingClientRect().top <= y) found = item;
    });
    return found;
  }

  function markCurrent() {
    waiting = false;
    // 页尾的节和小节可能很短，顶边到不了上面那条线，滚到底就算到了最后一个。
    const page = document.documentElement;
    const canScroll = page.scrollHeight > window.innerHeight;
    const atBottom = canScroll && window.scrollY + window.innerHeight >= page.scrollHeight - 2;
    const y = atBottom ? window.innerHeight : Math.min(window.innerHeight * 0.3, 160);
    const section = picked ? picked.section : lastAbove(sections, y) || sections[0];
    const sub = picked ? picked.sub : lastAbove(section.subs, y);

    const key = section.id + '/' + (sub ? sub.id : '');
    if (key === marked) return;
    marked = key;
    barSection.textContent = (section.number + ' ' + section.title).trim();
    document.querySelectorAll('.toc-list').forEach(function (list) {
      Array.from(list.children).forEach(function (item, index) {
        item.classList.toggle('current', sections[index] === section);
      });
      list.querySelectorAll('a').forEach(function (a) {
        const id = a.getAttribute('href').slice(1);
        if (id === section.id || (sub && id === sub.id)) a.setAttribute('aria-current', 'true');
        else a.removeAttribute('aria-current');
      });
    });
    keepInView(side);
  }

  // 目录可能比屏幕高，保证高亮的那一项看得见。小节和它所在的节都高亮时，看小节。
  function keepInView(scroller) {
    const height = scroller.clientHeight;
    if (!height) return;
    const item = Array.from(scroller.querySelectorAll('a[aria-current]')).pop();
    const box = item.getBoundingClientRect();
    const top = box.top - scroller.getBoundingClientRect().top;
    if (top < 60 || top + box.height > height - 20) scroller.scrollTop += top - height * 0.35;
  }

  function requestMark() {
    if (waiting) return;
    waiting = true;
    requestAnimationFrame(markCurrent);
  }
  window.addEventListener('scroll', requestMark, { passive: true });
  window.addEventListener('resize', requestMark);
  ['wheel', 'touchmove', 'keydown', 'pointerdown'].forEach(function (type) {
    window.addEventListener(type, function () { picked = null; }, { passive: true });
  });
  markCurrent();

  // ── 点目录 ──
  // 目标在收起的折叠区里时先展开，浏览器随后才跳得过去。
  function openFolds(el) {
    for (let fold = el.closest('details'); fold; fold = fold.parentElement.closest('details')) fold.open = true;
  }

  function onPick(event) {
    const a = event.target.closest('.toc-list a');
    if (!a) return;
    const id = a.getAttribute('href').slice(1);
    sections.forEach(function (section) {
      if (section.id === id) picked = { section: section, sub: null };
      section.subs.forEach(function (sub) {
        if (sub.id === id) picked = { section: section, sub: sub };
      });
    });
    openFolds(document.getElementById(id));
    menu.open = false;
    requestMark();
  }
  side.addEventListener('click', onPick);
  bar.addEventListener('click', onPick);
  menu.addEventListener('toggle', function () {
    if (menu.open) keepInView(menu.querySelector('nav'));
  });
})();

// 页内跳转：点击由脚本接管，先展开收起的部分，再直接到位，不受页面平滑滚动的影响。
(function () {
  'use strict';
  function find(hash) {
    return /^#(cite|item|rule|point|part|why)-/.test(hash) ? document.getElementById(hash.slice(1)) : null;
  }
  // 展开目标外面收起的部分，标出跳到的行。返回有没有展开过东西。
  function reveal(target) {
    var opened = false;
    for (var box = target.closest('details'); box; box = box.parentElement.closest('details')) {
      if (!box.open) { box.open = true; opened = true; }
    }
    document.querySelectorAll('.lsc-on').forEach(function (el) { el.classList.remove('lsc-on'); });
    document.querySelectorAll('[data-lsc~="' + target.id + '"]').forEach(function (el) { el.classList.add('lsc-on'); });
    return opened;
  }
  // 在收起的标题上划选文字时，松手不算点开。
  document.addEventListener('click', function (event) {
    var summary = event.target.closest('summary');
    var selection = window.getSelection();
    if (summary && !selection.isCollapsed && summary.contains(selection.anchorNode)) event.preventDefault();
  });
  function scrollTo(target) { target.scrollIntoView({ behavior: 'instant', block: 'start' }); }

  document.addEventListener('click', function (event) {
    if (event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    var link = event.target.closest('a[href^="#"]');
    var hash = link ? link.getAttribute('href') : '';
    var target = find(hash);
    if (!target) return;
    event.preventDefault();
    if (location.hash !== hash) {
      // 记下点击前读到哪，后退时直接回到那里。浏览器自己还原时会平滑滚动，或者滚到旧的锚点。
      history.scrollRestoration = 'manual';
      history.replaceState({ lscTop: window.scrollY }, '');
      history.pushState(null, '', hash);
      history.scrollRestoration = 'auto';
    }
    reveal(target);
    scrollTo(target);
  });
  function savedTop() { return history.state && typeof history.state.lscTop === 'number' ? history.state.lscTop : null; }
  window.addEventListener('popstate', function () {
    var top = savedTop();
    if (top === null) return;
    // 地址带 # 时，Chrome 在这个事件之后还会滚到锚点。先关掉平滑滚动，等它滚完再放回原处。
    var style = document.documentElement.style;
    style.scrollBehavior = 'auto';
    window.scrollTo(0, top);
    setTimeout(function () {
      window.scrollTo(0, top);
      style.scrollBehavior = '';
      history.scrollRestoration = 'auto';
    }, 0);
  });
  // 前进、改地址。
  window.addEventListener('hashchange', function () {
    var target = find(location.hash);
    if (!target) return;
    reveal(target);
    if (savedTop() === null) scrollTo(target);
  });
  // 带 # 打开页面时由浏览器滚动。目标原来收着的，展开后补滚一次。
  document.addEventListener('DOMContentLoaded', function () {
    var target = find(location.hash);
    if (target && reveal(target)) scrollTo(target);
  });
})();

// 参考分后面的问号，打开检查了多少项的表：鼠标移上去看，移开就收；点开的会留着，再点一下、点别处、按 Esc 才收。
(function () {
  'use strict';
  const help = document.querySelector('.lsc-help');
  const tip = document.getElementById('score-tip');
  if (!help || !tip) return;
  let pinned = false;
  let closing = 0;

  // 放在问号下面，左右不出窗口；下面放不下就放空处大的那一边，还放不下就在说明里滚动，不盖住问号。
  function show() {
    clearTimeout(closing);
    help.setAttribute('aria-expanded', 'true');
    tip.hidden = false;
    tip.style.maxHeight = '';
    const at = help.getBoundingClientRect();
    const under = window.innerHeight - at.bottom - 16, over = at.top - 16;
    const below = tip.offsetHeight <= under || under >= over;
    tip.style.maxHeight = Math.max(below ? under : over, 80) + 'px';
    tip.style.left = Math.max(8, Math.min(at.left, window.innerWidth - tip.offsetWidth - 8)) + 'px';
    tip.style.top = (below ? at.bottom + 8 : at.top - tip.offsetHeight - 8) + 'px';
  }
  function hide() {
    clearTimeout(closing);
    pinned = false;
    help.setAttribute('aria-expanded', 'false');
    tip.hidden = true;
  }
  // 等一小会儿再收，鼠标来得及移到说明上去。
  function hideSoon() {
    clearTimeout(closing);
    if (!pinned) closing = setTimeout(hide, 160);
  }

  // 触屏点一下也会带出移入移出，只认真鼠标。
  help.addEventListener('pointerenter', function (event) { if (event.pointerType === 'mouse') show(); });
  help.addEventListener('pointerleave', function (event) { if (event.pointerType === 'mouse') hideSoon(); });
  tip.addEventListener('pointerenter', function () { clearTimeout(closing); });
  tip.addEventListener('pointerleave', function (event) { if (event.pointerType === 'mouse') hideSoon(); });
  help.addEventListener('click', function () {
    if (pinned) { hide(); return; }
    show();
    pinned = true;
  });
  tip.addEventListener('click', function (event) { if (event.target.closest('a')) hide(); });
  document.addEventListener('pointerdown', function (event) {
    if (!tip.hidden && !tip.contains(event.target) && !help.contains(event.target)) hide();
  });
  document.addEventListener('keydown', function (event) { if (event.key === 'Escape' && !tip.hidden) hide(); });
  // 问号跟着页面滚走了，说明不留在原地。
  window.addEventListener('scroll', function () { if (!tip.hidden) hide(); }, { passive: true });
  window.addEventListener('resize', hide);
})();
