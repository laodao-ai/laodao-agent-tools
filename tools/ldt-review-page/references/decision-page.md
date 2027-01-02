# 要作者做决定的页面

评审报告、阶段报告、几个方案选一个，都算。作者要的是「要我决定什么」，不是「发现了什么」。

## 判断先写进原文

分类、推荐和代价是评审者的判断。先写进 Markdown 报告，页面再从报告出，这样页面上的内容仍然都来自原文。手上只有一串评审意见、没有报告时，先写一份报告。页尾写明：事实以哪些文档为准，哪些是评审时的判断。

## 怎么说

1. **先分拣**：要你决定的、我直接改的、只是告诉你的。后两类几句话带过，不和第一类混在一起。
2. **每个问题单独能看懂**：原来要什么，卡在哪里，有哪些选择，推荐哪个，各有什么代价。
3. **先说事情，编号放在后面的括号里或一节的最末尾。** 简称第一次出现时解释。
4. **影响大的排前面。** 同一个原因引起的几条，合成一个问题。

## 页面结构

1. **首屏：总览图。** 画被审的东西本身：全貌是什么样，由哪几块组成，怎么连起来。有问题要定的那一块标橙色，写上问题的编号圆点，点了跳过去。作者先知道在说什么，才判断得了。
2. **「要你定的」，紧接在总览图下面。** 一张分堆图：要作者定的放最上面一行，每块能点，跳到对应的一节。其余的只写条数和大意。没有要定的，就写明看完没问题可以批准。
3. **每个要定的问题一节**，按这个顺序：标题是一个问句；一两句背景；一两张帮作者判断的图或表；几种做法并排，标出推荐，每种都写代价；「请你回答」；最末尾是编号。
4. **报告的其余内容**：照常一节一节展开。
5. **零碎条目**：放最后一节，默认收起，每条一句完整的话加编号。

每个问题那一节加 `data-src`，作者写的意见才能找回原文的位置。

## 图要准

- 先定这张图帮作者判断什么，再选形式：比较用表格，先后和阻断用流程图。没有合适的图就写文字。
- 不许走到的一步用 `<li class="blocked">`，箭头会画成 ✕。画成普通箭头，意思就反了。
- 没实测的、没定的、只是举例的，在图上直接标出来。
- 只对一部分成立的结论，把范围写全。例如「只有 Linux 版不支持」，不写成「不支持」。
- 画完逐格对照原文，条数用脚本核对。

## 写法

样式已在基础模板里。总览图里有问题的一块写成 `<a class="node orange" href="#q1">`，名字前加 `<span class="number">1</span>`。总览图下面的「要你定的」：

```html
<section id="decide">
<div class="section-head"><h2>要你定的</h2></div>
<div class="body"><div class="scroll"><div class="frame">
 <div class="frame-row"><div class="frame-label"><b>现在要你定</b>1 件</div><div class="frame-body"><div class="node-grid">
  <a class="node orange" href="#q1"><b><span class="number">1</span>书弄丢了怎么赔</b><p>赔钱，还是赔一本别的</p></a>
 </div></div></div>
 <div class="frame-row grey"><div class="frame-label"><b>不用你定</b>6 条</div><div class="frame-body">已经按原来的约定改好了。</div></div>
</div></div></div>
</section>
```

一个要定的问题：

```html
<section id="q1" data-src="docs/plan.md#没定的">
<div class="section-head"><span class="number">1</span><h2>书弄丢了怎么赔？</h2></div>
<div class="intro"><p>书是邻居捐的，没有定价。现在的规矩只说了超期，没说弄丢。</p></div>
<div class="block"><h3>两种做法</h3>
<div class="body"><div class="node-grid opts">
 <div class="node blue"><span class="tag blue">推荐</span><h4>赔一本别的</h4><ul><li>不用估价，也不用管钱。</li><li>代价：赔来的书可能没人看。</li></ul></div>
 <div class="node"><h4>赔钱</h4><ul><li>能买回同一本。</li><li>代价：要有人定价、收钱、记账。</li></ul></div>
</div></div>
<div class="after"><div class="ask"><b>请你回答</b><ol><li>按推荐做吗？</li></ol></div></div>
<div class="after"><p class="refs">对应：待定 2</p></div></div>
</section>
```

表格里出问题的那一格用 `<td class="hot">`。
