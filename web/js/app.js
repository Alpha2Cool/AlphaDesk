/* AlphaDesk 前端主逻辑 */
const $ = (s, r) => (r || document).querySelector(s);
const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));

addEventListener('error', ev => {
  const el = document.createElement('pre');
  el.style.cssText = 'position:fixed;left:250px;top:60px;z-index:99999;color:#ff9a9d;background:#160a0c;border:1px solid #f0545a;padding:10px 12px;font-size:11px;max-width:820px;white-space:pre-wrap;border-radius:8px';
  el.textContent = 'JS ERROR: ' + ev.message + '\n' + (ev.filename || '') + ' :' + ev.lineno + ':' + ev.colno;
  document.body.appendChild(el);
});

const S = {
  code: '000001',
  market: 'A股',
  span: '10y',
  horizon: 20,
  sub: 'macd',
  overlays: { ma: true, boll: true, lines: true },
  overview: null,
  series: null,
  analysis: null,
  macro: null,
  breadth: null,
  charts: { main: null, sub: null, fc: null, macro: null, breadth: null },
  pinIdx: null,
  syncing: false,
  refreshing: false,
};

const UP = '#f0545a', DOWN = '#12b981', GOLD = '#d9b36b', BLUE = '#7ea7ff',
      VIOLET = '#a389ff', CYAN = '#46b8c9', MUTED = '#8b97a9';

/* ---------------- 悬浮释义 ---------------- */
const TIPS = {
  data: { t: '数据同步状态', b: '指数行情来自东方财富日线接口（腾讯财经为备用源），覆盖 A 股、港股、美股共 10 个核心指数；跨资产来自新浪外盘期货、CBOE 波动率指数与美国财政部收益率曲线。点击右侧刷新按钮可增量更新到最新交易日。' },
  refresh: { t: '刷新行情', b: '增量拉取全部指数从本地库最后一根 K 线到今天的日线，并清空本地指标缓存。新增的交易日会追加进本地数据库，历史行不变。' },
  sim_report: { t: '模拟交易回测', b: '打开 T+1 模拟交易报告：按 A 股 / 港股 / 美股各自的交易制度（T+1 或 T+0、交收、佣金、印花税、滑点），用第 i 日收盘信号、第 i+1 日开盘成交，从近 7 年（倒数第 7 年）开始逐日撮合，给出每个指数的逐年、逐月收益、最大回撤、夏普与买卖明细。<br><b>怎么来的</b>：命令行 <code>python sim_trade.py</code> 生成，报告是静态 HTML，放在 reports/ 目录；点这个按钮只是打开它，不会重新计算。' },
  auto: { t: '自动更新', b: '程序运行期间按各市场交易时段自动增量同步：<b>A 股 09:20–15:10</b>、<b>港股 09:20–16:20</b>、<b>美股 21:20–05:10</b>，盘中每 5 分钟刷新一次当日 K 线；收盘瞬间补抓一次锁定收盘价；连续空闲 3 小时做一次兜底同步。只追加新交易日，近 10 年历史行不动。' },
  temp: { t: '市场综合温度', b: '把当前市场内所有指数的综合评分取平均值，用于横向比较风险偏好：<b>≥65</b> 偏热，<b>45–65</b> 中性，<b>&lt;45</b> 偏冷。' },
  overlay_ma: { t: '均线叠加', b: '显示 MA5 / MA20 / MA60 / MA120。<b>MA20</b> 是短线节奏线，<b>MA60</b> 是中期分水岭，<b>MA120</b> 代表半年成本。' },
  overlay_boll: { t: '布林带', b: '以 20 日均线为中轨、±2 倍标准差为上下轨。价格贴上轨代表强势/超买，贴下轨代表弱势/超卖，带宽扩张意味着波动放大。' },
  overlay_lines: { t: '预警线', b: '红色虚线是你设定的关键价位（支撑/压力）。收盘价上破或下破时会在预警中心生成一条触发记录，并在图上标记触发点。' },
  models: { t: '预测模型构成', b: '动量外推、趋势回归、均值回归、AR(1)、多周期动量，加上<b>跨资产回归</b>（用铜与原油 20 日收益、VIX 20 日变化、铜金比预测 20 日前瞻收益）共六个模型。按最近滚动回测的<b>方向准确率</b>与误差加权合成，表现差的模型权重会自动下降；跨资产模型若样本外方向命中低于 45% 会被直接剔除，避免为了“指标多”而拖累整体。' },
  score_how: { t: '评分算法', b: '趋势 24% + 动量 22% + 位置 14% + 波动 9% + 量能 6% + <b>跨资产 13%</b> + <b>宽度 12%</b>（七个维度，某维缺席时按剩余维度归一）。跨资产维取风险偏好读数，宽度维取 TRIN10 与 MA20 上方比例合成的 0–1 分。' },
  cross_how: { t: '跨资产环境读数', b: '把 12 条宏观/商品序列与当前指数对齐（同一交易日、最多容忍 10 天滞后），分别计算 20 日动量与相对强弱，加权成 0–100 的风险偏好读数：<b>≥62 风险偏好</b>，45–62 中性，34–45 谨慎，<b>&lt;34 避险</b>。该读数占综合评分 15%。' },
  cross_why: { t: '驱动因子明细', b: '每一行给出该因子对风险偏好的贡献（0–100，50 为中性）。铜金比走高代表工业需求回暖；VIX 处于近一年低位代表市场不怕波动；金银比走强常是风险偏好改善的旁证；长端利率快速上行则抬升折现率、压制估值。' },
  macro_chart: { t: '跨资产联动图', b: '把黄金、原油、铜、VIX、10Y 美债收盘价在起点处归一化为 100，用同一坐标轴比较它们近 5 年的相对走势。鼠标悬停可看同日各序列的相对位置。例如 2020 年 3 月 VIX 冲高、2022 年原油与铜同步上行，都会在图上表现为明显的分叉。<br><b>缩放</b>：Ctrl + 滚轮、拖动底部滑块或直接在滑块上拖选一段；双击图内空白处还原。' },
  line_input: { t: '自定义预警线', b: '输入一个价位（如 3600），系统会在图表上画出红色虚线；当收盘价穿越该价位时生成预警。最多保存 8 条。' },
  alert_thr: { t: '阈值编辑', b: '直接修改数值后回车或失焦生效，系统会立即用新阈值重算最近 12 个交易日的触发情况。' },
  ind_ma: { t: '均线结构 MA', b: '<b>算法</b>：N 日收盘价简单移动平均。<br><b>用法</b>：价格在 MA20 上方偏多、下方偏空；MA20 &gt; MA60 &gt; MA120 为多头排列，反之为空头排列。<br><b>阈值</b>：排列状态 + 价格相对 MA20 的位置。' },
  ind_macd: { t: 'MACD（12,26,9）', b: '<b>算法</b>：EMA12 − EMA26 = DIF；DIF 的 9 日 EMA = DEA；柱状 = (DIF − DEA) × 2。<br><b>用法</b>：DIF 上穿 DEA 为金叉（动能转多），下穿为死叉；柱体由负转正代表动能修复。<br><b>注意</b>：震荡市假信号多，需结合趋势过滤。' },
  ind_rsi: { t: 'RSI 相对强弱（14）', b: '<b>算法</b>：14 日平均涨幅 / 平均跌幅，Wilder 平滑，取值 0–100。<br><b>用法</b>：&gt;70 超买、&lt;30 超卖；50 上方偏强。强趋势中 RSI 可长期钝化在高位。<br><b>阈值</b>：本系统默认 70 / 30，可在预警中心调整。' },
  ind_kdj: { t: 'KDJ 随机指标（9,3,3）', b: '<b>算法</b>：9 日 RSV 经两次平滑得到 K、D，J = 3K − 2D。<br><b>用法</b>：K 上穿 D 为短线转强；J &gt; 100 或 &lt; 0 代表极端偏离。<br><b>适用</b>：震荡市敏感，趋势市易钝化。' },
  ind_boll: { t: '布林带 %B（20,2）', b: '<b>算法</b>：中轨为 MA20，上下轨为中轨 ± 2σ；%B =（价格 − 下轨）/（上轨 − 下轨）。<br><b>用法</b>：%B &gt; 95% 贴上轨（强势或超买），&lt; 5% 贴下轨；带宽收窄常预示变盘。' },
  ind_atr: { t: 'ATR 真实波幅（14）', b: '<b>算法</b>：TR = max(当日高低差, |高−昨收|, |低−昨收|)，再取 14 日 Wilder 均值。<br><b>用法</b>：衡量波动而非方向；常用 2×ATR 设止损，ATR 抬升说明风险预算要放宽。' },
  ind_vol: { t: '年化波动率', b: '<b>算法</b>：近 20 个交易日对数收益标准差 × √252。<br><b>用法</b>：&lt;20% 温和，20–30% 正常偏高，&gt;30% 高波动。它决定仓位与止损宽度。' },
  ind_bias: { t: 'BIAS 乖离率（12）', b: '<b>算法</b>：（收盘 − MA12）/ MA12。<br><b>用法</b>：正乖离过大说明价格远离均线、有回归压力；负乖离过大则有反弹动能。A 股常见 |BIAS12| &gt; 8% 为偏离极值。' },
  ind_dd: { t: '回撤（60 日）', b: '<b>算法</b>：（60 日最高 − 当前）/ 60 日最高。<br><b>用法</b>：回撤 &gt;8% 视为趋势走弱预警；&gt;15% 通常意味着中期结构破坏。' },
  ind_pos: { t: '250 日区间分位', b: '<b>算法</b>：当前价在近一年最低–最高区间中的位置。<br><b>用法</b>：&gt;90% 接近年内高位（追高风险），&lt;10% 接近年内低位（关注企稳）。' },
  ind_volratio: { t: '量能比', b: '<b>算法</b>：当日成交量 / 20 日均量。<br><b>用法</b>：&gt;1.5 倍说明资金异动；突破关键位时放量更可信，缩量突破易失败。' },
  ind_mom: { t: '动量（20 日）', b: '<b>算法</b>：收盘 / 20 日前收盘 − 1。<br><b>用法</b>：衡量中期趋势强度；动量由正转负常伴随趋势切换。' },
  ind_cross: { t: '跨资产（风险偏好）', b: '<b>算法</b>：铜金比、原油、VIX 分位、黄金、金银比、10Y 利率变化、VIX9D/VIX 期限结构，各自映射到 0–100 后按权重合成。<br><b>用法</b>：&gt;62 商品与低波动同时支持风险资产；&lt;34 多为金价与波动率同步走强的避险环境。<br><b>注意</b>：跨资产数据来自海外市场，与 A 股存在时区与定价差异。' },
  mx_GOLD: { t: 'COMEX 黄金', b: '纽约商品交易所黄金期货近月连续合约（美元/盎司）。避险需求与真实利率的反向指标：金价持续走强往往对应实际利率下行或避险升温。' },
  mx_OIL: { t: 'WTI 原油', b: '纽约轻质原油近月连续合约（美元/桶）。油价上行代表需求扩张，但过快上涨会推升通胀预期、压缩估值；对航空、化工、油服板块影响最直接。' },
  mx_SILVER: { t: 'COMEX 白银', b: '白银兼具工业与贵金属属性（美元/盎司）。白银/黄金比值走强通常意味着风险偏好改善，比值走弱则是避险主导。' },
  mx_COPPER: { t: 'COMEX 铜', b: '铜被称为“铜博士”，是工业需求与全球制造业景气的先行指标（美分/磅）。铜金比是本系统判定 risk-on / risk-off 的核心因子。' },
  mx_NATGAS: { t: 'NYMEX 天然气', b: '美国天然气近月连续合约（美元/百万英热）。受季节与库存影响大，波动剧烈，主要用于观察能源通胀的边际变化。' },
  mx_VIX: { t: 'VIX 恐慌指数', b: 'CBOE 标普 500 隐含波动率指数。>30 代表恐慌、<15 代表平静。它与股指长期负相关，是风险偏好最直接的度量。' },
  mx_VVIX: { t: 'VVIX 波动率的波动率', b: 'VIX 期权的隐含波动率。VVIX 大幅抬升说明市场对“波动本身”也在定价，通常出现在风险事件初期。' },
  mx_VIX9D: { t: 'VIX9D 短端波动率', b: '9 天期限的隐含波动率。VIX9D 高于 VIX（期限曲线倒挂）意味着短期压力集中，常见于急跌初期。' },
  mx_OVX: { t: 'OVX 原油波动率', b: '原油期权的隐含波动率。OVX 冲高往往伴随地缘事件或供给冲击，是能源通胀风险的温度计。' },
  mx_GVZ: { t: 'GVZ 黄金波动率', b: '黄金期权的隐含波动率。GVZ 与金价同涨通常意味着避险交易拥挤。' },
  mx_US10Y: { t: '美债 10 年收益率', b: '美国 10 年期国债收益率（%）。它是全球资产定价的锚：快速上行会抬高股票折现率，尤其压制高估值成长股。' },
  mx_US2Y: { t: '美债 2 年收益率', b: '美国 2 年期国债收益率（%）。对美联储政策预期最敏感，10Y−2Y 利差倒挂是经典的衰退预警信号。' },
  ind_trin: { t: 'TRIN / 阿姆斯指数（Arms Index）', b: '<b>算法</b>：TRIN =（上涨家数 ÷ 下跌家数）÷（上涨股成交量 ÷ 下跌股成交量）。<br><b>含义</b>：把“上涨的广度”和“上涨的量能”放在一起比。<b>低于 1</b> 说明成交更多落在上涨股上（量能支持上涨，偏多）；<b>高于 1</b> 说明下跌股的成交量占比更大（抛压重，恐慌盘在释放）。<br><b>用法</b>：TRIN 10 日均线做趋势过滤，日均线在 1 附近为均衡；极高（&gt;1.3）常出现在恐慌杀跌尾声，反而是短线反抽的温床；极低（&lt;0.72）代表情绪过热，追高性价比下降。<br><b>本系统口径</b>：<b>A 股 / 港股用全市场逐股数据</b>（沪深约 5200 只、港股约 2600 只），涨跌按不复权收盘价的严格正负判定，量能是逐股成交量累加，与 NYSE 官方 Arms 完全同式；美股没有免费的逐股量能，退回 3 个核心指数样本口径（界面会标注「指数样本」）。' },
  ind_breadth: { t: '市场宽度（Breadth）', b: '<b>算法</b>：该市场核心指数中，收盘价站在自身 MA20 上方的比例（0–100%）。<br><b>用法</b>：指数由少数权重股拉动、多数个股不跟时，宽度会先于指数走弱——这是最经典的顶背离信号；反之底部宽度的修复通常领先于指数转强。<br><b>阈值</b>：&lt;30% 视为宽度恶化（黄色以上预警），≥70% 说明上涨扩散良好。<br><b>口径</b>：这一项始终按核心指数样本计算（逐股 MA20 需要全市场 K 线，按日聚合表里没有），TRIN 与家数则是全市场口径。' },
  breadth_chart: { t: '市场宽度 / TRIN 图', b: '右轴是 TRIN 日线（金色细线）与 10 日均线（蓝色粗线），虚线是 1.00 均衡、1.30 恐慌抛压、0.72 量能过热三条参考线；左轴绿线是<b>净广度 20 日均</b>（（上涨家数−下跌家数）/ 样本 的 20 日平滑，0 为多空平衡，向上代表上涨扩散）。叠加看最有价值：<b>指数在涨、绿线却在掉</b>，说明上涨越来越依赖少数品种。<br><b>缩放</b>：Ctrl + 滚轮 / 底部滑块只看某一段，右轴会按可见区间自动伸缩（全区间固定 0.2–6，避免个别失真读数拉爆坐标）。双击还原。' },
  breadth_how: { t: '宽度读数解释', b: '把当前市场的 TRIN 日线、10 日均线、MA20 上方比例、涨跌家数拼成一句话结论，并说明它对综合评分（12% 权重）的贡献方向。' },
  br_snap: { t: '全市场涨跌家数', b: 'A 股 / 港股的全市场当日上涨 / 下跌 / 平盘家数与涨跌家数比（ADR），来自逐股日线聚合，按日写入本地库。这是“真实市场体感”的口径，与 NYSE Arms 指数同源：ADR &gt; 1 说明上涨家数多于下跌家数。美股没有逐股量能来源，只能显示样本读数。' },
  metrics_how: { t: '指标矩阵怎么读', b: '两列共 15 项指标，每格是「名称 + 当前读数 + 状态标签」。四色状态：<b>偏多（红）</b>、<b>偏空（绿）</b>、<b>警示（橙）</b>、<b>中性（灰）</b>，配色与 K 线涨跌一致，只是方向倾向、不是好坏评价。<br>鼠标移到任意一格，会弹出它的<b>算法、用法、阈值</b>以及<b>当前读数与状态说明</b>。' },
  alerts_how: { t: '预警中心怎么用', b: '系统把 15 条规则在每个交易日重算一遍，右上角显示「已触发 / 规则总数」。每条规则一行：左边是名称与当前读数，右侧数字是可改的<b>触发阈值</b>（回车或失焦立即重算最近 12 个交易日），最右是<b>启用开关</b>。触发时整行变红，并写入下方“最近触发”。<br>悬停任意一行可看这条规则衡量什么、怎么算、阈值多少、当前离触发差多少。' },
  alerts_lines: { t: '自定义预警线', b: '输入你关心的支撑/压力价位（例如 3600），价格结构图上会画出红色虚线。收盘价上穿或下破时触发一次预警，并出现在“最近触发”里。最多保存 8 条，点 × 删除；下方灰色胶囊是系统按 20/60 日高低点与布林带给出的候选价位，点一下即添加。' },
  alerts_events: { t: '最近触发记录', b: '最近 12 个交易日内触发的预警，按日期倒序，同一规则同一天只保留一条。左侧日期、右侧事件描述；<b>三段颜色代表严重度</b>：深红为极端（extreme）、浅红为高（high）、常规为中（mid）。这些记录同时会在价格结构图上标成红点。' },
  alert_count: { t: '触发计数', b: '格式是「当前触发条数 / 规则总数」。只有<b>启用中</b>的规则参与统计；把阈值收紧（更严）触发会变少，放宽则变多。' },
  alert_switch: { t: '规则开关', b: '关掉某条规则后它仍然显示读数，但不再判定触发、也不写入“最近触发”和图上标记。适合在特定行情里临时屏蔽某条噪音规则，行情变化后再打开。' },
  zoom_hint: { t: '图表缩放', b: '跨资产联动与市场宽度默认铺满全区间，只缩放<b>横轴（时间）</b>，纵轴按可见数据自适应。三种方式：<b>Ctrl + 滚轮</b>、拖动<b>底部滑块</b>两端、在滑块条上<b>拖选一段</b>；<b>双击图表</b>或点右上角「重置缩放」还原全区间。' },
  pin_hint: { t: '固定读数卡片', b: '在价格结构图上<b>单击某一天</b>，当天的开高低收、均线、布林、指标与预警会固定成一张卡片，鼠标移开也不消失，右栏图也会留下一条金色竖虚线。<b>再点同一天、按 Esc 或点卡片右上角 ×</b> 关闭；点别的日期则切换。卡片会自动贴合窗口边缘，不会被裁掉。' },
  macro_stale: { t: '跨资产同步状态', b: '显示跨资产序列（黄金、原油、铜、VIX、美债）最近一次更新到哪天。与 A/HK 交易日存在时差，滞后 2 天以内属正常；超过 2 天会用黄字标出滞后天数与具体品种。' },
};

/* ---------------- 工具 ---------------- */
const fmt = (v, d = 2) => (v === null || v === undefined || Number.isNaN(v)) ? '—' :
  Number(v).toLocaleString('zh-CN', { minimumFractionDigits: d, maximumFractionDigits: d });
const pctStr = v => (v === null || v === undefined || Number.isNaN(v)) ? '—' : (v > 0 ? '+' : '') + Number(v).toFixed(2) + '%';
const cls = v => (v > 0 ? 'up' : v < 0 ? 'down' : 'flat');

function api(url, opt) {
  return fetch(url, opt).then(r => r.json()).then(j => {
    if (j && j.error && !j.snapshot && !j.items && !j.dates) throw new Error(j.error);
    return j;
  });
}

function toast(msg) {
  const el = $('#loadingText');
  $('#loading').classList.add('on');
  el.textContent = msg;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => $('#loading').classList.remove('on'), 600);
}

/* ---------------- 悬浮提示 ---------------- */
/* 静态释义在 TIPS；每次渲染时写入的动态释义（带当前读数）放 DYN_TIPS，
   元素用 data-tipkey 指向它，避免把大段 HTML 塞进属性里引起转义问题。 */
const DYN_TIPS = {};
let TIP_ON = null, PIN_EL = null;

/* 把浮层贴到光标附近，并强制限制在窗口可视区内（四个方向都夹紧） */
function placeFixed(el, cx, cy, offX, offY) {
  el.style.visibility = 'hidden';
  el.classList.add('show');
  const m = 10;
  const w = el.offsetWidth, h = el.offsetHeight;
  let x = cx + offX, y = cy + offY;
  if (x + w > innerWidth - m) x = cx - w - offX;
  if (y + h > innerHeight - m) y = cy - h - offY;
  x = Math.min(Math.max(m, x), Math.max(m, innerWidth - w - m));
  y = Math.min(Math.max(m, y), Math.max(m, innerHeight - h - m));
  el.style.left = Math.round(x) + 'px';
  el.style.top = Math.round(y) + 'px';
  el.style.visibility = '';
}

function tipHTML(el) {
  if (el.dataset.tipkey) return DYN_TIPS[el.dataset.tipkey] || null;
  const info = TIPS[el.dataset.tip];
  return info ? `<h4>${info.t}</h4><div>${info.b}</div>` : null;
}

function tipShow(el, e) {
  const html = tipHTML(el);
  if (!html) return;
  const tip = $('#tip');
  tip.innerHTML = html;
  TIP_ON = el;
  placeFixed(tip, e.clientX, e.clientY, 18, 18);
}

function tipHide() { TIP_ON = null; $('#tip').classList.remove('show'); }

document.addEventListener('mouseover', e => {
  const el = e.target.closest && e.target.closest('[data-tip],[data-tipkey]');
  if (!el) return;
  tipShow(el, e);
});
document.addEventListener('mousemove', e => {
  if (!TIP_ON || !TIP_ON.contains(e.target)) return;
  const tip = $('#tip');
  if (tip.classList.contains('show')) placeFixed(tip, e.clientX, e.clientY, 18, 18);
});
document.addEventListener('mouseout', e => {
  if (TIP_ON && !TIP_ON.contains(e.relatedTarget)) tipHide();
});

/* 固定卡片：点某一天后常驻，直到关闭 */
function pinClose() {
  if (PIN_EL) { PIN_EL.remove(); PIN_EL = null; }
  if (S.pinIdx !== null) { S.pinIdx = null; updatePinMark(); }
}

function pinShow(html, cx, cy) {
  if (PIN_EL) { PIN_EL.remove(); PIN_EL = null; }
  const el = document.createElement('div');
  el.className = 'pin-card';
  el.innerHTML = `<button class="pin-x" title="关闭（Esc）">×</button>
    <div class="pin-tag"><i></i>已固定 · 点其他日期切换 · Esc 关闭</div>${html}`;
  document.body.appendChild(el);
  PIN_EL = el;
  placeFixed(el, cx, cy, 26, -18);
  el.querySelector('.pin-x').addEventListener('click', ev => { ev.stopPropagation(); pinClose(); });
}

function reclampPin() {
  if (!PIN_EL) return;
  const r = PIN_EL.getBoundingClientRect();
  placeFixed(PIN_EL, r.left, r.top, 0, 0);
}

addEventListener('resize', reclampPin);
addEventListener('keydown', e => { if (e.key === 'Escape') pinClose(); });

/* ---------------- 时钟 ---------------- */
function tick() {
  const d = new Date();
  $('#clock').textContent = d.toLocaleTimeString('zh-CN', { hour12: false });
}
setInterval(tick, 1000); tick();

/* ---------------- 左栏 ---------------- */
function sparkSVG(arr, up) {
  if (!arr || arr.length < 2) return '';
  const w = 96, h = 20, min = Math.min(...arr), max = Math.max(...arr);
  const rng = max - min || 1;
  const pts = arr.map((v, i) => [i / (arr.length - 1) * w, h - 2 - (v - min) / rng * (h - 4)]);
  const path = pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join('');
  const color = up ? '#f0545a' : '#12b981';
  return `<svg class="irow-spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
    <path d="${path}" fill="none" stroke="${color}" stroke-width="1.2" opacity=".8"/>
  </svg>`;
}

function renderRail() {
  if (!S.overview) return;
  const list = $('#indexList');
  const items = S.overview.items.filter(x => x.market === S.market);
  list.innerHTML = items.map(it => {
    if (it.error) return `<div class="irow"><div class="irow-name">${it.name}</div><div></div><div class="irow-code">数据异常</div></div>`;
    const c = cls(it.pct);
    return `<div class="irow ${it.code === S.code ? 'on' : ''}" data-code="${it.code}">
      <div>
        <div class="irow-name">${it.name}</div>
        <div class="irow-code">${it.code} · ${it.verdict}</div>
      </div>
      <div class="irow-right">
        <div class="irow-price ${c}">${fmt(it.last)}</div>
        <div class="irow-pct ${c}">${pctStr(it.pct)}</div>
      </div>
      ${sparkSVG(it.spark, it.pct > 0)}
    </div>`;
  }).join('');
  $$('.irow', list).forEach(el => el.onclick = () => selectCode(el.dataset.code));

  const all = S.overview.items.filter(x => !x.error);
  const avg = all.reduce((s, x) => s + x.score, 0) / (all.length || 1);
  $('#tempScore').textContent = avg.toFixed(1);
  $('#tempBar').style.width = Math.max(2, avg) + '%';
  $('#tempBar').style.opacity = '.9';
  $('#tempNote').textContent = `${all.length} 个指数 · ${avg >= 65 ? '风险偏好偏热' : avg >= 45 ? '情绪中性' : '风险偏好偏冷'}`;
  const dates = all.map(x => x.date).sort();
  const first = dates[0] || '', last = dates[dates.length - 1] || '';
  $('#dataNote').innerHTML = `数据区间 ${first} ~ ${last}<br>指数 东财 / 腾讯 · 跨资产 新浪 / CBOE / 美债`;
}

/* ---------------- 选择指数 ---------------- */
function selectCode(code) {
  if (!code || (code === S.code && S.series)) return;
  S.code = code;
  $$('.irow').forEach(el => el.classList.toggle('on', el.dataset.code === code));
  load();
}

const sleep = ms => new Promise(r => setTimeout(r, ms));

/* 冷启动时后台正在补数据/算指标，接口可能短暂未就绪：自动重试，绝不把首屏留成空白 */
async function load() {
  $('#loading').classList.add('on');
  for (let attempt = 0; attempt < 40; attempt++) {
    $('#loadingText').textContent = attempt
      ? `正在准备数据…（第 ${attempt + 1} 次尝试）`
      : '正在计算指标与研判…';
    try {
      await loadOnce();
      $('#loading').classList.remove('on');
      return;
    } catch (e) {
      console.error('[AlphaDesk] 数据未就绪，1.5 秒后重试', e);
      $('#loadingText').textContent = '正在准备数据…' + (e && e.message ? '（' + e.message + '）' : '');
      await sleep(1500);
    }
  }
  $('#loading').classList.remove('on');
}

async function loadOnce() {
  if (PIN_EL || S.pinIdx !== null) pinClose();
  {
    let [series, ana, mx, br] = await Promise.all([
      api(`/api/series?code=${S.code}&span=${S.span}`),
      api(`/api/analysis?code=${S.code}&horizon=${S.horizon}`),
      api(`/api/macro?code=${S.code}`).catch(() => null),
      api(`/api/breadth?code=${S.code}&days=760`).catch(() => null),
    ]);
    // 冷启动时后台正在补数据，接口可能短暂未就绪：自动重试，避免首屏空白
    for (let i = 0; i < 12 && (!ana || !ana.snapshot || !series || !series.dates); i++) {
      await new Promise(r => setTimeout(r, 1000));
      if (!series || !series.dates) series = await api(`/api/series?code=${S.code}&span=${S.span}`).catch(() => series);
      if (!ana || !ana.snapshot) ana = await api(`/api/analysis?code=${S.code}&horizon=${S.horizon}`).catch(() => ana);
      if (!mx) mx = await api(`/api/macro?code=${S.code}`).catch(() => null);
      if (!br || !br.dates) br = await api(`/api/breadth?code=${S.code}&days=760`).catch(() => br);
    }
    if (!ana || !ana.snapshot) throw new Error('研判数据还没算好，请点右上角刷新再试');
    if (!series || !series.dates) throw new Error('行情数据未就绪，请稍后刷新');
    S.series = series; S.analysis = ana; S.macro = mx; S.breadth = br;
    if (br && br.market) $('#brHint').textContent = br.source === 'full'
      ? `${br.market} · 全市场 ${br.samples_now} 只（逐股真实家数 · 量能）`
      : `${br.market} · ${br.samples_now} 个核心指数样本`;
    const step = (name, fn) => {
      try { fn(); } catch (e) {
        console.error('[AlphaDesk] 区块渲染失败：' + name, e);
      }
    };
    step('quote', renderQuote);
    step('main', renderMain);
    step('sub', renderSub);
    step('forecast', renderForecast);
    step('cross', renderCross);
    step('macroChart', renderMacroChart);
    step('breadth', renderBreadth);
    step('verdict', renderVerdict);
    step('metrics', renderMetrics);
    step('alerts', renderAlerts);
    const bars = ana.snapshot.bars;
    $('#sbRows').textContent = `${bars} 根日线`;
    $('#sbRange').textContent = `${series.dates[0]} ~ ${series.dates[series.dates.length - 1]}`;
    $('#qCode').textContent = S.code;
    $('#chartRangeHint').textContent = `${series.total} 个交易日 · ${series.span === '5y' ? '近 5 年' : series.span === '10y' ? '近 10 年' : '全部历史'}`;
    if (S.overview) {
      const dates = S.overview.items.filter(x => !x.error).map(x => x.date).sort();
      const first = dates[0] || '', last = dates[dates.length - 1] || '';
      $('#dataNote').innerHTML = `数据区间 ${first} ~ ${last}<br>指数 东财 / 腾讯 · 跨资产 新浪 / CBOE / 美债`;
    }
  }
}

/* ---------------- 报价头 ---------------- */
function renderQuote() {
  const a = S.analysis, s = a.snapshot;
  $('#qName').textContent = a.name;
  $('#qMarket').textContent = a.market;
  $('#qPrice').textContent = fmt(s.close);
  $('#qPrice').className = 'q-price ' + cls(s.pct);
  $('#qDelta').innerHTML = `<b class="${cls(s.pct)}">${s.pct > 0 ? '▲' : s.pct < 0 ? '▼' : '·'} ${pctStr(s.pct)}</b>
    <span style="color:var(--faint)">　${s.pct > 0 ? '+' : ''}${fmt(s.close - s.prev_close)}　${s.date}</span>`;
  const stats = [
    { k: 'MA20 偏离', v: s.ma20 ? ((s.close / s.ma20 - 1) * 100).toFixed(2) + '%' : '—', tip: 'ind_ma', c: s.close > s.ma20 ? UP : DOWN },
    { k: '20 日动量', v: pctStr(s.mom20), tip: 'ind_mom', c: s.mom20 > 0 ? UP : DOWN },
    { k: '年化波动', v: (s.vol20 || 0).toFixed(1) + '%', tip: 'ind_vol', c: s.vol20 >= 30 ? '#e8a33d' : MUTED },
    { k: '综合评分', v: a.score.toFixed(1), tip: 'score_how', c: GOLD },
  ];
  $('#qStats').innerHTML = stats.map(x => `<div class="stat" data-tip="${x.tip}">
    <div class="stat-k">${x.k}</div><div class="stat-v" style="color:${x.c}">${x.v}</div></div>`).join('');
}

/* ---------------- 主图 ---------------- */
const axisCommon = {
  axisLine: { lineStyle: { color: 'rgba(255,255,255,.10)' } },
  axisTick: { show: false },
  axisLabel: { color: '#717d90', fontSize: 10 },
  splitLine: { lineStyle: { color: 'rgba(255,255,255,.045)' } },
};

function baseGrid(bottom) {
  return { left: 10, right: 62, top: 14, bottom: bottom };
}

function tooltipBox() {
  return {
    backgroundColor: 'rgba(10,14,20,.95)', borderColor: 'rgba(217,179,107,.3)', borderWidth: 1,
    textStyle: { color: '#cfd8e4', fontSize: 11 },
    padding: [8, 10], extraCssText: 'border-radius:9px;box-shadow:0 12px 36px rgba(0,0,0,.55);backdrop-filter:blur(8px)',
  };
}

/* 主图的预警线 + 固定日期的金色竖线（合并在同一个 markLine 里，便于缩放后自动跟随） */
function priceLines(d) {
  return (S.overlays.lines && d.lines || []).map(l => ({
    yAxis: l.price, name: `${l.label} ${l.price}`,
    lineStyle: { color: 'rgba(240,84,90,.65)', type: 'dashed', width: 1 },
  }));
}

function mainMarkLine(d) {
  const data = priceLines(d);
  if (S.pinIdx !== null && d.dates[S.pinIdx]) {
    data.push({
      xAxis: d.dates[S.pinIdx], symbol: 'circle', symbolSize: 5,
      lineStyle: { color: 'rgba(217,179,107,.9)', width: 1.2, type: 'dashed' },
      label: { show: false }, itemStyle: { color: '#f0d9a8' },
    });
  }
  return { silent: true, symbol: 'none', label: { color: '#ffb3b5', fontSize: 9, position: 'insideEndTop' }, data };
}

function updatePinMark() {
  const ch = S.charts.main, d = S.series;
  if (!ch || !d) return;
  try {
    ch.setOption({
      series: [{ id: 'kline', markLine: mainMarkLine(d) }],
      tooltip: { show: S.pinIdx === null }, // 固定卡片展开时隐藏轴悬浮提示，避免两张读数叠在一起
    });
  } catch (_) {}
}

/* 主图初始化时绑定一次：单击某日固定卡片（拖动平移不误触） */
function bindMainChart() {
  const ch = S.charts.main, zr = ch.getZr();
  let down = null;
  zr.on('mousedown', e => { down = { x: e.offsetX, y: e.offsetY }; });
  zr.on('click', e => {
    if (!S.series || !down) return;
    if (Math.hypot(e.offsetX - down.x, e.offsetY - down.y) > 5) return;
    let rect;
    try { rect = ch.getModel().getComponent('grid', 0).coordinateSystem.getRect(); } catch (_) { return; }
    if (e.offsetX < rect.x || e.offsetX > rect.x + rect.width || e.offsetY < rect.y || e.offsetY > rect.y + rect.height) return;
    // 单轴 finder 只能传一维像素（传 [x,y] 会返回 null）
    const px = ch.convertFromPixel({ xAxisIndex: 0 }, e.offsetX);
    const idx = Math.round(Number(px));
    if (!Number.isFinite(idx) || idx < 0 || idx >= S.series.dates.length) return;
    if (S.pinIdx === idx) { pinClose(); return; }
    S.pinIdx = idx;
    updatePinMark();
    const box = ch.getDom().getBoundingClientRect();
    const cx = (e.event && e.event.clientX) || (box.left + e.offsetX);
    const cy = (e.event && e.event.clientY) || (box.top + e.offsetY);
    pinShow(mainTip([{ dataIndex: idx }]), cx, cy);
  });
}

function renderMain() {
  if (!S.charts.main) {
    S.charts.main = echarts.init($('#mainChart'), null, { renderer: 'canvas' });
    S.charts.main.on('dataZoom', e => syncZoom('main', e));
    bindMainChart();
  }
  const d = S.series, ind = d.ind, dates = d.dates;
  const ma = [];
  if (S.overlays.ma) {
    ma.push({ name: 'MA5', type: 'line', data: ind.ma5, symbol: 'none', smooth: true, lineStyle: { width: 1, color: 'rgba(126,167,255,.55)' }, emphasis: { disabled: true } });
    ma.push({ name: 'MA20', type: 'line', data: ind.ma20, symbol: 'none', smooth: true, lineStyle: { width: 1.4, color: '#e6c07c' }, emphasis: { disabled: true } });
    ma.push({ name: 'MA60', type: 'line', data: ind.ma60, symbol: 'none', smooth: true, lineStyle: { width: 1.2, color: 'rgba(163,137,255,.75)' }, emphasis: { disabled: true } });
    ma.push({ name: 'MA120', type: 'line', data: ind.ma120, symbol: 'none', smooth: true, lineStyle: { width: 1, color: 'rgba(70,184,201,.55)' }, emphasis: { disabled: true } });
  }
  const boll = [];
  if (S.overlays.boll) {
    boll.push({ name: '布林上轨', type: 'line', data: ind.boll_up, symbol: 'none', lineStyle: { width: 1, color: 'rgba(143,164,201,.55)', type: 'dashed' }, emphasis: { disabled: true } });
    boll.push({ name: '布林下轨', type: 'line', data: ind.boll_low, symbol: 'none', lineStyle: { width: 1, color: 'rgba(143,164,201,.55)', type: 'dashed' }, emphasis: { disabled: true } });
    boll.push({ name: '布林中轨', type: 'line', data: ind.boll_mid, symbol: 'none', lineStyle: { width: 1, color: 'rgba(143,164,201,.22)' }, emphasis: { disabled: true } });
  }

  const events = (S.analysis && S.analysis.alerts.events || []).filter(e => e.severity !== 'low');
  const markLine = mainMarkLine(d);
  const markPoint = {
    symbol: 'circle', symbolSize: 7, silent: true, label: { show: false },
    itemStyle: { color: '#ff6b6f', borderColor: 'rgba(255,255,255,.6)', borderWidth: 1, shadowBlur: 8, shadowColor: 'rgba(240,84,90,.6)' },
    data: events.slice(0, 8).map(e => ({ coord: [e.date, S.series.close[dates.indexOf(e.date)]], value: e.message, itemStyle: { color: e.severity === 'high' ? '#ff5a5f' : '#e8a33d' } }))
  };

  const startPct = Math.max(0, 100 - (S.span === 'all' ? 100 : Math.min(260, dates.length) / dates.length * 100));
  const option = {
    backgroundColor: 'transparent',
    animation: false,
    grid: baseGrid(44),
    xAxis: { type: 'category', data: dates, boundaryGap: true, axisPointer: { label: { show: false } }, axisLine: axisCommon.axisLine, axisTick: axisCommon.axisTick, axisLabel: { color: '#717d90', fontSize: 10, hideOverlap: true, formatter: v => v.slice(2) } },
    yAxis: { scale: true, position: 'right', ...axisCommon, axisLabel: { color: '#717d90', fontSize: 10, formatter: v => v >= 10000 ? (v / 1000).toFixed(1) + 'k' : v.toFixed(0) }, splitNumber: 5 },
    dataZoom: [
      { type: 'inside', xAxisIndex: 0, start: startPct, end: 100, zoomOnMouseWheel: 'ctrl', moveOnMouseWheel: false },
      { type: 'slider', xAxisIndex: 0, height: 12, bottom: 7, left: 12, right: 64, start: startPct, end: 100,
        borderColor: 'transparent', backgroundColor: 'rgba(255,255,255,.03)', fillerColor: 'rgba(217,179,107,.14)',
        showDataShadow: false, brushSelect: false, handleSize: 10,
        handleStyle: { color: '#d9b36b', borderColor: 'transparent', shadowBlur: 0 },
        moveHandleStyle: { color: 'rgba(217,179,107,.3)' }, textStyle: { color: 'transparent' }, dataBackground: { lineStyle: { opacity: 0 }, areaStyle: { opacity: 0 } } },
    ],
    tooltip: {
      trigger: 'axis', confine: true, enterable: false, show: S.pinIdx === null,
      axisPointer: { type: 'cross', lineStyle: { color: 'rgba(217,179,107,.4)', type: 'dashed' }, crossStyle: { color: 'rgba(217,179,107,.3)' }, label: { backgroundColor: '#1b2029', color: '#e6edf7', borderColor: 'rgba(217,179,107,.3)', fontSize: 10 } },
      ...tooltipBox(),
      formatter: mainTip,
    },
    series: [
      { id: 'kline', name: 'K', type: 'candlestick', data: d.ohlc, itemStyle: { color: UP, color0: DOWN, borderColor: UP, borderColor0: DOWN, borderWidth: 1 },
        markLine, markPoint, barMaxWidth: 9 },
      ...ma, ...boll,
    ],
    graphic: [{ type: 'text', right: 70, top: 26, silent: true, style: { text: 'ALPHADESK', fill: 'rgba(255,255,255,.028)', fontSize: 34, fontWeight: 700, fontFamily: 'Bahnschrift' } }],
  };
  S.charts.main.setOption(option, { notMerge: true });
}

function mainTip(params) {
  const arr = Array.isArray(params) ? params : [params];
  const i = arr[0].dataIndex;
  const d = S.series, ind = d.ind;
  const bar = d.ohlc[i]; if (!bar) return '';
  const [o, c, l, h] = bar;
  const pct = i ? (c / d.close[i - 1] - 1) * 100 : 0;
  const col = pct >= 0 ? '#ff7b7e' : '#4ee0a5';
  const row = (k, v, cl) => `<div style="display:flex;justify-content:space-between;gap:18px"><span style="color:#7b8798">${k}</span><span style="font-family:Bahnschrift;${cl ? 'color:' + cl : ''}">${v}</span></div>`;
  const ev = (S.analysis.alerts.events || []).filter(e => e.date === d.dates[i]);
  return `<div style="min-width:186px">
    <div style="color:#d9b36b;font-size:11px;margin-bottom:5px;letter-spacing:.5px">${d.dates[i]}　<span style="color:${col}">${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%</span></div>
    ${row('开', fmt(o))}${row('高', fmt(h))}${row('低', fmt(l))}${row('收', fmt(c), col)}
    <div style="height:1px;background:rgba(255,255,255,.09);margin:5px 0"></div>
    ${row('MA5 / MA20', fmt(ind.ma5[i]) + ' / ' + fmt(ind.ma20[i]))}
    ${row('MA60', fmt(ind.ma60[i]))}
    ${row('布林上 / 下', fmt(ind.boll_up[i]) + ' / ' + fmt(ind.boll_low[i]))}
    ${ind.dif[i] !== null ? row('DIF / DEA', ind.dif[i].toFixed(2) + ' / ' + ind.dea[i].toFixed(2)) : ''}
    ${row('RSI14 / K', fmt(ind.rsi14[i], 1) + ' / ' + fmt(ind.k[i], 1))}
    ${row('量 / 20日均量', ind.volma20[i] ? (d.volume[i] / ind.volma20[i]).toFixed(2) + 'x' : '—')}
    ${ev.length ? `<div style="margin-top:6px;padding-top:5px;border-top:1px dashed rgba(255,255,255,.1);color:#ff9a9d">⚠ ${ev[0].message}</div>` : ''}
  </div>`;
}

/* ---------------- 副图 ---------------- */
function renderSub() {
  if (!S.charts.sub) {
    S.charts.sub = echarts.init($('#subChart'), null, { renderer: 'canvas' });
    S.charts.sub.on('dataZoom', e => syncZoom('sub', e));
  }
  const d = S.series, ind = d.ind, dates = d.dates;
  let series = [], yAxis = null, hint = '', extra = [];
  const base = { type: 'line', symbol: 'none', smooth: true, lineStyle: { width: 1 } };

  if (S.sub === 'macd') {
    hint = `DIF ${fmt(ind.dif.at(-1))}　DEA ${fmt(ind.dea.at(-1))}　柱 ${fmt(ind.hist.at(-1))}`;
    series = [
      { name: '柱', type: 'bar', data: ind.hist.map(v => v), itemStyle: { color: p => p.value >= 0 ? 'rgba(240,84,90,.75)' : 'rgba(18,185,129,.75)' }, barMaxWidth: 4 },
      { ...base, name: 'DIF', data: ind.dif, lineStyle: { width: 1.2, color: '#e6c07c' } },
      { ...base, name: 'DEA', data: ind.dea, lineStyle: { width: 1.2, color: '#7ea7ff' } },
    ];
  } else if (S.sub === 'rsi') {
    hint = `RSI6 ${fmt(ind.rsi6.at(-1), 1)}　RSI14 ${fmt(ind.rsi14.at(-1), 1)}　RSI24 ${fmt(ind.rsi24.at(-1), 1)}`;
    series = [
      { ...base, name: 'RSI6', data: ind.rsi6, lineStyle: { color: 'rgba(240,84,90,.8)' }, markLine: { silent: true, symbol: 'none', data: [{ yAxis: 70 }, { yAxis: 30 }], lineStyle: { color: 'rgba(255,255,255,.16)', type: 'dashed' }, label: { color: '#6d7a8c', fontSize: 9, position: 'insideEndTop' } } },
      { ...base, name: 'RSI14', data: ind.rsi14, lineStyle: { color: '#e6c07c', width: 1.3 } },
      { ...base, name: 'RSI24', data: ind.rsi24, lineStyle: { color: 'rgba(70,184,201,.8)' } },
    ];
  } else if (S.sub === 'kdj') {
    hint = `K ${fmt(ind.k.at(-1), 1)}　D ${fmt(ind.d.at(-1), 1)}　J ${fmt(ind.j.at(-1), 1)}`;
    series = [
      { ...base, name: 'K', data: ind.k, lineStyle: { color: '#e6c07c', width: 1.2 } },
      { ...base, name: 'D', data: ind.d, lineStyle: { color: '#7ea7ff', width: 1.2 } },
      { ...base, name: 'J', data: ind.j, lineStyle: { color: 'rgba(240,84,90,.7)', width: 1 } },
    ];
  } else if (S.sub === 'vol') {
    hint = `量能比 ${d.volume.at(-1) && ind.volma20.at(-1) ? (d.volume.at(-1) / ind.volma20.at(-1)).toFixed(2) + 'x' : '—'}`;
    series = [
      { name: '成交量', type: 'bar', data: d.volume, itemStyle: { color: p => d.close[p.dataIndex] >= (p.dataIndex ? d.close[p.dataIndex - 1] : 0) ? 'rgba(240,84,90,.55)' : 'rgba(18,185,129,.55)' }, barMaxWidth: 6 },
      { ...base, name: '20 日均量', data: ind.volma20, lineStyle: { color: '#e6c07c', width: 1.2 } },
    ];
  } else {
    hint = `ATR ${fmt(ind.atr14.at(-1))}　年化波动 ${fmt(ind.vol20.at(-1), 1)}%`;
    series = [
      { ...base, name: 'ATR14', data: ind.atr14, lineStyle: { color: '#e6c07c', width: 1.3 } },
      { ...base, name: '年化波动率', data: ind.vol20, yAxisIndex: 1, lineStyle: { color: 'rgba(70,184,201,.85)', width: 1.2 } },
    ];
    yAxis = [
      { scale: true, position: 'right', ...axisCommon, axisLabel: { color: '#717d90', fontSize: 10 }, splitNumber: 2, name: '' },
      { scale: true, position: 'right', ...axisCommon, axisLabel: { color: '#717d90', fontSize: 10, formatter: v => v.toFixed(0) + '%' }, splitNumber: 2, splitLine: { show: false }, name: '' },
    ];
  }
  $('#subHint').textContent = hint;

  const startPct = Math.max(0, 100 - (S.span === 'all' ? 100 : Math.min(260, dates.length) / dates.length * 100));
  S.charts.sub.setOption({
    backgroundColor: 'transparent', animation: false,
    grid: { left: 10, right: 62, top: 8, bottom: 6 },
    xAxis: { type: 'category', data: dates, boundaryGap: true, axisPointer: { label: { show: false } }, axisLine: axisCommon.axisLine, axisTick: { show: false }, axisLabel: { show: false }, splitLine: { show: false } },
    yAxis: yAxis || { scale: true, position: 'right', ...axisCommon, axisLabel: { color: '#717d90', fontSize: 10 }, splitNumber: 2 },
    dataZoom: [{ type: 'inside', xAxisIndex: 0, start: startPct, end: 100, zoomOnMouseWheel: 'ctrl', moveOnMouseWheel: false }],
    tooltip: { trigger: 'axis', confine: true, ...tooltipBox(), axisPointer: { type: 'line', lineStyle: { color: 'rgba(217,179,107,.3)' } },
      formatter: p => {
        const i = (Array.isArray(p) ? p[0] : p).dataIndex;
        return `<div style="color:#d9b36b;margin-bottom:4px">${dates[i]}</div>` +
          (Array.isArray(p) ? p : [p]).map(x => `<div style="display:flex;justify-content:space-between;gap:16px"><span style="color:#7b8798">${x.seriesName}</span><span style="font-family:Bahnschrift">${fmt(x.value)}</span></div>`).join('');
      } },
    series,
  }, { notMerge: true });
}

function syncZoom(from, e) {
  if (S.syncing) return;
  const b = (e.batch && e.batch[0]) || e;
  if (b.start === undefined) return;
  S.syncing = true;
  const other = from === 'main' ? S.charts.sub : S.charts.main;
  try { other.dispatchAction({ type: 'dataZoom', start: b.start, end: b.end }); } catch (_) {}
  setTimeout(() => S.syncing = false, 0);
}

/* ---------------- 预测图 ---------------- */
function renderForecast() {
  if (!S.charts.fc) S.charts.fc = echarts.init($('#fcChart'), null, { renderer: 'canvas' });
  const f = S.analysis.forecast;
  if (!f || f.error) { $('#fcStats').innerHTML = `<div class="fc-note">${f && f.error || '暂无预测'}</div>`; return; }
  const d = S.series;
  const hn = Math.min(70, d.close.length);
  const histD = d.dates.slice(-hn), histV = d.close.slice(-hn);
  const futD = f.path.map(x => x.date);
  const allD = histD.concat(futD);
  const act = histV.concat(new Array(futD.length).fill(null));
  const anchor = new Array(hn - 1).fill(null).concat([histV[hn - 1]]);
  const mid = anchor.concat(f.path.map(x => x.mid));
  const p10 = anchor.concat(f.path.map(x => x.p10));
  const p90 = anchor.concat(f.path.map(x => x.p90));
  const vals = act.concat(p10.slice(hn), p90.slice(hn)).filter(v => v !== null);
  const ymin = Math.min(...vals), ymax = Math.max(...vals);
  const pad = (ymax - ymin) * .12 || 1;

  S.charts.fc.setOption({
    backgroundColor: 'transparent', animation: false,
    grid: { left: 10, right: 62, top: 18, bottom: 24 },
    xAxis: { type: 'category', data: allD, boundaryGap: false, axisLine: { lineStyle: { color: 'rgba(255,255,255,.08)' } }, axisTick: { show: false }, axisLabel: { color: '#6a7688', fontSize: 9, interval: Math.ceil(allD.length / 8) } },
    yAxis: { scale: true, min: ymin - pad, max: ymax + pad, position: 'right', ...axisCommon, axisLabel: { color: '#717d90', fontSize: 9, formatter: v => v >= 10000 ? (v / 1000).toFixed(1) + 'k' : v.toFixed(0) }, splitNumber: 3 },
    tooltip: { trigger: 'axis', confine: true, ...tooltipBox(), axisPointer: { type: 'line', lineStyle: { color: 'rgba(217,179,107,.35)' } },
      formatter: p => {
        const i = (Array.isArray(p) ? p[0] : p).dataIndex;
        const dd = allD[i];
        const isF = i >= hn;
        const row = (k, v, c) => `<div style="display:flex;justify-content:space-between;gap:16px"><span style="color:#7b8798">${k}</span><span style="font-family:Bahnschrift;${c ? 'color:' + c : ''}">${fmt(v)}</span></div>`;
        if (!isF) return `<div style="color:#d9b36b;margin-bottom:4px">${dd}</div>${row('收盘', act[i])}`;
        const pt = f.path[i - hn];
        return `<div style="color:#d9b36b;margin-bottom:5px">${dd} · 预测</div>${row('中枢', pt.mid, '#e6c07c')}
          ${row('乐观 (90%)', pt.p90, '#ff8e91')}${row('悲观 (10%)', pt.p10, '#54d9ad')}
          ${row('50% 区间', fmt(pt.p25) + ' ~ ' + fmt(pt.p75))}`;
      } },
    series: [
      { name: '90% 区间', type: 'custom', z: 1, silent: true, clip: true, data: [[0]],
        renderItem: (params, api) => {
          const cv = (d, v) => api.coord([d, v]);
          const low = f.path.map(x => cv(x.date, x.p10));
          const high = f.path.map(x => cv(x.date, x.p90)).reverse();
          const pts = [cv(histD[hn - 1], histV[hn - 1])].concat(low, high);
          return { type: 'polygon', shape: { points: pts }, style: { fill: 'rgba(217,179,107,.05)' } };
        } },
      { name: '50% 区间', type: 'custom', z: 2, silent: true, clip: true, data: [[0]],
        renderItem: (params, api) => {
          const cv = (d, v) => api.coord([d, v]);
          const low = f.path.map(x => cv(x.date, x.p25));
          const high = f.path.map(x => cv(x.date, x.p75)).reverse();
          const pts = [cv(histD[hn - 1], histV[hn - 1])].concat(low, high);
          return { type: 'polygon', shape: { points: pts }, style: { fill: 'rgba(217,179,107,.11)' } };
        } },
      { name: '历史', type: 'line', data: act, symbol: 'none', z: 4, lineStyle: { color: 'rgba(214,224,238,.78)', width: 1.3 },
        areaStyle: { color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: 'rgba(120,150,200,.10)' }, { offset: 1, color: 'rgba(120,150,200,0)' }]) } },
      { name: '预测中枢', type: 'line', data: mid, symbol: 'none', z: 5, lineStyle: { color: '#e6c07c', width: 1.8, type: 'dashed' },
        markLine: { silent: true, symbol: 'none',
          data: [{ yAxis: f.last_close, lineStyle: { color: 'rgba(255,255,255,.14)', type: 'dotted' }, label: { show: false } },
                 { xAxis: histD[hn - 1], lineStyle: { color: 'rgba(255,255,255,.14)', type: 'dashed' }, label: { show: false } }] } },
      { name: '置信边界', type: 'line', data: p90, symbol: 'none', silent: true, z: 3, lineStyle: { color: 'rgba(240,84,90,.30)', width: 1 } },
      { name: '置信边界', type: 'line', data: p10, symbol: 'none', silent: true, z: 3, lineStyle: { color: 'rgba(18,185,129,.30)', width: 1 } },
    ],
  }, { notMerge: true });

  const e = f.end;
  $('#fcStats').innerHTML = `
    <div class="fs" data-tip="models"><div class="fs-k">方向概率 ↑</div><div class="fs-v" style="color:${f.prob_up >= 50 ? UP : DOWN}">${f.prob_up.toFixed(0)}%</div></div>
    <div class="fs"><div class="fs-k">预期收益</div><div class="fs-v" style="color:${e.ret >= 0 ? UP : DOWN}">${e.ret > 0 ? '+' : ''}${e.ret.toFixed(2)}%</div></div>
    <div class="fs"><div class="fs-k">中枢目标</div><div class="fs-v" style="color:#e6c07c">${fmt(e.mid)}</div></div>
    <div class="fs"><div class="fs-k">置信度</div><div class="fs-v">${f.confidence.toFixed(0)}</div></div>
    <div class="fs" style="grid-column:1/-1"><div class="fs-k">90% 区间（${f.horizon} 日）</div><div class="fs-v" style="font-size:12px;color:#aab6c7">${fmt(e.lo)} ~ ${fmt(e.hi)}</div></div>
    <div class="fc-note">回测命中 ${f.backtest.hit}% · 样本 ${f.backtest.samples} 次 · σ ${f.sigma}%<br>${f.disclaimer}，区间随不确定性放大。</div>`;
}

/* ---------------- 跨资产环境（右栏） ---------------- */
const KIND_ORDER = ['商品', '波动率', '利率'];
const KIND_LABEL = { 商品: '商品 · COMMODITY', 波动率: '波动率 · VOLATILITY', 利率: '利率 · RATES' };

function retColor(v) { return v > 0 ? UP : v < 0 ? DOWN : MUTED; }

function renderCross() {
  const cx = S.macro;
  const r = cx && cx.regime;
  if (!r) {
    $('#rgLabel').textContent = '数据不足';
    $('#rgScore').textContent = '—';
    $('#crossList').innerHTML = '';
    $('#crossScoreTag').textContent = '—';
    return;
  }
  const score = r.score;
  const col = score >= 62 ? UP : score >= 45 ? GOLD : score >= 34 ? '#e8a33d' : DOWN;
  $('#rgLabel').textContent = r.label;
  $('#rgLabel').style.color = col;
  $('#rgScore').textContent = score === null ? '—' : score.toFixed(0) + ' / 100';
  $('#rgScore').style.color = col;
  $('#rgNote').textContent = r.note;
  $('#rgMark').style.left = (score === null ? 50 : Math.max(1, Math.min(99, score))) + '%';
  $('#crossScoreTag').textContent = `权重 13%`;

  const groups = {};
  (cx.items || []).forEach(it => (groups[it.kind] = groups[it.kind] || []).push(it));
  $('#crossList').innerHTML = KIND_ORDER.filter(k => groups[k]).map(k => {
    const rows = groups[k].map(it => {
      const chgVal = it.kind === '利率' ? (it.abs20 * 100).toFixed(0) + 'bp' : pctStr(it.ret20);
      const chgCol = it.kind === '利率' ? (it.abs20 > 0 ? '#e8a33d' : it.abs20 < 0 ? DOWN : MUTED) : retColor(it.ret20);
      const unit = it.kind === '利率' ? '%' : '';
      const c = it.corr60;
      const corrBar = c === null || c === undefined ? '' :
        `<div class="xcorr"><b style="left:${c >= 0 ? 50 : 50 - Math.abs(c) * 50}%;width:${Math.abs(c) * 50}%;background:${c >= 0 ? 'rgba(240,84,90,.6)' : 'rgba(18,185,129,.6)'}"></b></div>`;
      const stale = it.age > 2 ? `<small style="color:#c99a4e">滞后 ${it.age} 天</small>` : `<small>${it.date.slice(5)}</small>`;
      return `<div class="xrow" data-tip="mx_${it.code}">
        <div class="xk">${it.short}</div>
        <svg class="xspark" viewBox="0 0 96 16" preserveAspectRatio="none">
          ${sparkPath(it.spark, 96, 16, retColor(it.ret20))}
        </svg>
        <div class="xv">${fmt(it.last)}${unit}
          <small style="color:${chgCol}">${chgVal}</small>
          ${corrBar}
        </div>
      </div>`;
    }).join('');
    return `<div class="xgrp">${KIND_LABEL[k]}</div>` + rows;
  }).join('');

  $('#rgDrivers').innerHTML = (r.drivers || []).map(d => `
    <div class="drv" data-tip="cross_why">
      <span class="drv-k">${d.name}</span>
      <span class="drv-bar"><i style="width:${Math.max(2, d.score)}%;background:${d.score >= 62 ? UP : d.score >= 45 ? '#9aa6b6' : d.score >= 34 ? '#e8a33d' : DOWN}"></i></span>
      <span class="drv-v" style="color:${d.score >= 62 ? UP : d.score < 40 ? DOWN : MUTED}">${d.score.toFixed(0)}</span>
    </div>`).join('');
}

function sparkPath(arr, w, h, color) {
  if (!arr || arr.length < 2) return '';
  const min = Math.min(...arr), max = Math.max(...arr), rng = max - min || 1;
  const pts = arr.map((v, i) => [i / (arr.length - 1) * w, h - 2 - (v - min) / rng * (h - 4)]);
  const d = pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join('');
  return `<path d="${d}" fill="none" stroke="${color}" stroke-width="1.2" opacity=".85"/>`;
}

/* ---------------- 跨资产联动（中间列） ---------------- */
const MX_COLORS = { GOLD: '#e6c07c', OIL: '#f0545a', COPPER: '#c98b5a', VIX: '#7ea7ff', US10Y: '#a389ff' };

const ZOOM_SLIDER = {
  type: 'slider', xAxisIndex: 0, height: 9, bottom: 3, left: 12, right: 64,
  borderColor: 'transparent', backgroundColor: 'rgba(255,255,255,.035)', fillerColor: 'rgba(217,179,107,.16)',
  showDataShadow: false, brushSelect: true, handleSize: 10,
  handleStyle: { color: '#d9b36b', borderColor: 'transparent', shadowBlur: 0 },
  moveHandleStyle: { color: 'rgba(217,179,107,.3)' },
  textStyle: { color: 'transparent' },
  dataBackground: { lineStyle: { opacity: 0 }, areaStyle: { opacity: 0 } },
};

/* 给宏图/宽度图挂上「缩放了才亮」的重置按钮 + 双击还原 */
function zoomCtl(chart, btnId) {
  if (chart.__zoomCtl) return;
  chart.__zoomCtl = true;
  const btn = $(btnId);
  const upd = () => {
    const dz = ((chart.getOption() || {}).dataZoom || [])[0] || {};
    const on = dz.start != null && (dz.start > 0.6 || dz.end < 99.4);
    if (btn) btn.classList.toggle('dis', !on);
  };
  chart.on('dataZoom', () => setTimeout(upd, 0));
  chart.on('dblclick', () => chart.dispatchAction({ type: 'dataZoom', start: 0, end: 100 }));
  if (btn) btn.onclick = () => chart.dispatchAction({ type: 'dataZoom', start: 0, end: 100 });
  upd();
}

function renderMacroChart() {
  if (!S.charts.macro) S.charts.macro = echarts.init($('#macroChart'), null, { renderer: 'canvas' });
  const cx = S.macro;
  if (!cx || !cx.chart || !cx.chart.series.length) { $('#macroStale').textContent = '跨资产数据加载中…'; return; }
  const dates = cx.chart.dates;
  const series = cx.chart.series.map(s => ({
    name: s.name, type: 'line', data: s.data, symbol: 'none', smooth: true,
    lineStyle: { width: 1.5, color: MX_COLORS[s.code] || MUTED },
    emphasis: { focus: 'series', lineStyle: { width: 2.4 } },
  }));
  S.charts.macro.setOption({
    backgroundColor: 'transparent', animation: false,
    grid: { left: 10, right: 62, top: 16, bottom: 26 },
    xAxis: { type: 'category', data: dates, boundaryGap: false, axisLine: axisCommon.axisLine, axisTick: { show: false }, axisLabel: { color: '#717d90', fontSize: 10, hideOverlap: true, formatter: v => v.slice(2) } },
    yAxis: { scale: true, position: 'right', ...axisCommon, splitNumber: 4, axisLabel: { color: '#717d90', fontSize: 10 } },
    dataZoom: [
      { type: 'inside', xAxisIndex: 0, start: 0, end: 100, zoomOnMouseWheel: 'ctrl', moveOnMouseWheel: false },
      { ...ZOOM_SLIDER, start: 0, end: 100 },
    ],
    tooltip: { trigger: 'axis', confine: true, ...tooltipBox(), axisPointer: { type: 'line', lineStyle: { color: 'rgba(217,179,107,.35)' } },
      formatter: p => {
        const i = (Array.isArray(p) ? p[0] : p).dataIndex;
        return `<div style="color:#d9b36b;margin-bottom:5px">${dates[i]}</div>` +
          (Array.isArray(p) ? p : [p]).filter(x => x.value !== null && x.value !== undefined)
            .map(x => `<div style="display:flex;justify-content:space-between;gap:18px"><span style="color:${MX_COLORS[(cx.chart.series.find(s => s.name === x.seriesName) || {}).code] || '#7b8798'}">${x.seriesName}</span><span style="font-family:Bahnschrift">${Number(x.value).toFixed(1)}</span></div>`).join('') +
          `<div style="margin-top:5px;color:#7b8798;font-size:10px">数值为起点归一化指数（起点 = 100）</div>`;
      } },
    series: series.concat([{
      name: '基准', type: 'line', data: dates.map(() => 100), symbol: 'none', silent: true,
      lineStyle: { width: 1, color: 'rgba(255,255,255,.14)', type: 'dashed' }, tooltip: { show: false },
    }]),
  }, { notMerge: true });
  zoomCtl(S.charts.macro, '#btnMacroReset');
  const r = cx.regime || {};
  $('#macroRegime').textContent = r.score === null || r.score === undefined ? '数据不足' : `${r.score.toFixed(0)} · ${r.label}`;
  $('#macroRegime').style.color = !r.score ? MUTED : r.score >= 62 ? UP : r.score >= 45 ? GOLD : r.score >= 34 ? '#e8a33d' : DOWN;
  const ages = (cx.items || []).map(i => i.age).filter(a => a !== null);
  const maxAge = ages.length ? Math.max(...ages) : 0;
  const stale = (cx.items || []).filter(i => i.age > 2).map(i => i.short).slice(0, 4);
  $('#macroStale').innerHTML = maxAge > 2
    ? `跨资产数据滞后 ${maxAge} 天${stale.length ? '（' + stale.join('/') + '）' : ''}`
    : `跨资产已同步至 ${(cx.items[0] || {}).date || '—'}`;
}

/* ---------------- 市场宽度 / TRIN（中间列） ---------------- */
/* 宽度图右轴自适应：按当前可见区间的 3%–97% 分位定范围。
   TRIN 在成交量极小的交易日会算出 0.001 / 387 这类失真值，直接取 min/max 会把正常区间压成一条线。 */
function fitBreadthAxis(ch) {
  const b = S.breadth;
  if (!b || !b.dates) return;
  const dz = ((ch.getOption() || {}).dataZoom || [])[0] || { start: 0, end: 100 };
  const n = b.dates.length;
  const i0 = Math.max(0, Math.floor(n * (dz.start ?? 0) / 100));
  const i1 = Math.min(n, Math.ceil(n * (dz.end ?? 100) / 100));
  // 全区间：固定 0.2–6.0（历史极值都在这个带内，避免个别失真读数把轴拉爆）；
  // 放大后：只按可见片段的分位缩放，细节才看得清
  if ((dz.start ?? 0) <= 0.5 && (dz.end ?? 100) >= 99.5) {
    ch.setOption({ yAxis: [{}, { min: 0.2, max: 6 }] });
    return;
  }
  const seg = [];
  for (let i = i0; i < i1; i++) {
    const a = b.trin[i], c = b.trin10[i];
    if (a != null && isFinite(a)) seg.push(+a);
    if (c != null && isFinite(c)) seg.push(+c);
  }
  if (seg.length < 8) return;
  seg.sort((x, y) => x - y);
  const q = p => seg[Math.min(seg.length - 1, Math.max(0, Math.floor(p * (seg.length - 1))))];
  let lo = Math.max(0.15, q(0.02));
  let hi = Math.min(6, Math.max(q(0.92), 1.35));
  const pad = Math.max(0.06, (hi - lo) * 0.08);
  ch.setOption({ yAxis: [{}, { min: +Math.max(0.05, lo - pad).toFixed(2), max: +Math.min(6.6, hi + pad).toFixed(2) }] });
}

function renderBreadth() {
  const b = S.breadth;
  if (!b || !b.dates || !b.dates.length) {
    $('#brHint').textContent = '宽度数据加载中…';
    $('#brTrin').textContent = '—';
    $('#brSnap').textContent = '—';
    return;
  }
  if (!S.charts.breadth) S.charts.breadth = echarts.init($('#brChart'), null, { renderer: 'canvas' });
  // 右轴随可见区间自适应（缩放只看某一段时，TRIN 的波动不会被全区间极值压平）
  const dates = b.dates;
  const trin = b.trin, trin10 = b.trin10, net = b.net || b.above.map(() => 0);

  S.charts.breadth.setOption({
    backgroundColor: 'transparent', animation: false,
    grid: { left: 38, right: 52, top: 16, bottom: 26 },
    xAxis: { type: 'category', data: dates, boundaryGap: true, axisLine: axisCommon.axisLine, axisTick: { show: false },
      axisLabel: { color: '#717d90', fontSize: 10, hideOverlap: true, showMinLabel: false, formatter: v => v.slice(2) } },
    dataZoom: [
      { type: 'inside', xAxisIndex: 0, start: 0, end: 100, zoomOnMouseWheel: 'ctrl', moveOnMouseWheel: false },
      { ...ZOOM_SLIDER, left: 38, right: 52, start: 0, end: 100 },
    ],
    yAxis: [
      { min: -100, max: 100, position: 'left', ...axisCommon, splitNumber: 4,
        axisLabel: { color: 'rgba(18,185,129,.6)', fontSize: 9.5, margin: 6 } },
      { scale: true, position: 'right', ...axisCommon,
        splitNumber: 4, minInterval: 0.01,
        axisLabel: { color: '#717d90', fontSize: 10, formatter: v => Number(v).toFixed(2) } },
    ],
    tooltip: { trigger: 'axis', confine: true, ...tooltipBox(), axisPointer: { type: 'line', lineStyle: { color: 'rgba(217,179,107,.35)' } },
      formatter: p => {
        const i = (Array.isArray(p) ? p[0] : p).dataIndex;
        const tv = trin[i], t10 = trin10[i], nv = net[i];
        return `<div style="color:#d9b36b;margin-bottom:5px">${dates[i]}</div>` +
          `<div style="display:flex;justify-content:space-between;gap:18px"><span style="color:#e6c07c">TRIN（Arms）</span><span>${tv === null ? '—' : Number(tv).toFixed(2)}</span></div>` +
          `<div style="display:flex;justify-content:space-between;gap:18px"><span style="color:#7ea7ff">TRIN 10 日均</span><span>${t10 === null ? '—' : Number(t10).toFixed(2)}</span></div>` +
          `<div style="display:flex;justify-content:space-between;gap:18px"><span style="color:#12b981">净广度 20 日均</span><span>${nv === null ? '—' : Number(nv).toFixed(0)}</span></div>` +
          `<div style="margin-top:5px;color:#7b8798;font-size:10px">TRIN =（涨家数/跌家数）÷（涨量/跌量），1.00 为均衡</div>`;
      } },
    series: [
      { name: '净广度', type: 'line', yAxisIndex: 0, data: net, symbol: 'none', smooth: true, silent: true,
        lineStyle: { width: 1.1, color: 'rgba(18,185,129,.55)' },
        areaStyle: { color: 'rgba(18,185,129,.12)', origin: 'center' } },
      { name: 'TRIN', type: 'line', yAxisIndex: 1, data: trin, symbol: 'none', smooth: true,
        lineStyle: { width: 0.9, color: 'rgba(230,192,124,.42)' }, emphasis: { disabled: true } },
      { name: 'TRIN10', type: 'line', yAxisIndex: 1, data: trin10, symbol: 'none', smooth: true,
        lineStyle: { width: 1.9, color: '#7ea7ff' },
        markLine: { silent: true, symbol: 'none', label: { fontSize: 9, color: '#8b97a9', position: 'insideStartTop' },
          data: [
            { yAxis: 1.0, name: '均衡 1.00', lineStyle: { color: 'rgba(255,255,255,.16)', type: 'dashed', width: 1 } },
            { yAxis: 1.3, name: '恐慌抛压 1.30', lineStyle: { color: 'rgba(240,84,90,.45)', type: 'dashed', width: 1 } },
            { yAxis: 0.72, name: '量能过热 0.72', lineStyle: { color: 'rgba(18,185,129,.42)', type: 'dashed', width: 1 } },
          ] },
      },
    ],
  }, { notMerge: true });
  zoomCtl(S.charts.breadth, '#btnBrReset');
  if (!S.charts.breadth.__fitBound) {
    S.charts.breadth.__fitBound = true;
    let t = 0;
    S.charts.breadth.on('dataZoom', () => { clearTimeout(t); t = setTimeout(() => fitBreadthAxis(S.charts.breadth), 60); });
  }
  fitBreadthAxis(S.charts.breadth);

  const l = b.latest || {};
  const t = l.trin10 || l.trin;
  const col = t === null || t === undefined ? MUTED : t >= 1.15 ? DOWN : t <= 0.88 ? UP : GOLD;
  const tNow = l.trin === null || l.trin === undefined ? '—' : Number(l.trin).toFixed(2);
  $('#brTrin').textContent = `TRIN ${tNow} · 10 日 ${t === null || t === undefined ? '—' : Number(t).toFixed(2)} · ` +
    `${l.above === null || l.above === undefined ? '—' : Number(l.above).toFixed(0) + '% MA20↑'}`;
  $('#brTrin').style.color = col;

  const snap = b.snapshot;
  if (b.source === 'full' && l.adv !== undefined) {
    $('#brSnap').innerHTML = `全市场 ${l.samples} 只：涨 <b style="color:#f0545a">${l.adv}</b> / 跌 ` +
      `<b style="color:#12b981">${l.dec}</b> / 平 ${l.flat} · ADR ${l.adr === null || l.adr === undefined ? '—' : Number(l.adr).toFixed(2)}` +
      `${snap && snap.amt ? ` · 成交额 ${snap.amt} 亿` : ''}`;
  } else if (snap) {
    $('#brSnap').innerHTML = `全市场 ${snap.rows} 只：涨 <b style="color:#f0545a">${snap.adv}</b> / 跌 <b style="color:#12b981">${snap.dec}</b> · ADR ${snap.adr}`;
  } else {
    $('#brSnap').textContent = `样本 ${b.samples_now} 个核心指数 · 截至 ${l.date || '—'}`;
  }
}

/* ---------------- 右栏 ---------------- */
function renderVerdict() {
  const a = S.analysis, s = a.snapshot;
  const color = a.score >= 72 ? UP : a.score >= 58 ? '#e8a33d' : a.score >= 42 ? GOLD : a.score >= 28 ? '#7ea7ff' : DOWN;
  const ring = $('#scoreRing');
  ring.style.setProperty('--p', a.score);
  ring.style.setProperty('--c', color);
  $('#scoreNum').textContent = a.score.toFixed(0);
  $('#verdictLabel').textContent = a.verdict;
  $('#verdictLabel').style.color = color;
  $('#verdictNote').textContent = a.verdict_note;
  $('#verdictUpdated').textContent = `${s.date} 收盘`;
  $('#verdictReasons').innerHTML = a.reasons.map(r => `<li>${r}</li>`).join('');
  $('#verdictRisk').innerHTML = `<b>风险提示</b><br>${a.risks.slice(0, 2).join('；')}`;
}

const METRIC_TIPS = { ma: 'ind_ma', macd: 'ind_macd', rsi: 'ind_rsi', kdj: 'ind_kdj', boll: 'ind_boll', atr: 'ind_atr', vol: 'ind_vol', bias: 'ind_bias', dd: 'ind_dd', pos: 'ind_pos', volratio: 'ind_volratio', mom: 'ind_mom', cross: 'ind_cross', trin: 'ind_trin', breadth: 'ind_breadth' };

function renderMetrics() {
  const sig = S.analysis.signals;
  const STATE_NOTE = {
    bull: '读数落在支持上行的区间', bear: '读数落在支持下行的区间',
    warn: '读数进入需要警惕的区间', neutral: '多空信号都不明显',
  };
  sig.forEach(x => {
    const base = TIPS[METRIC_TIPS[x.key]];
    DYN_TIPS['mx_' + x.key] =
      (base ? `<h4>${base.t}</h4><div>${base.b}</div>` : `<h4>${x.name}</h4><div></div>`) +
      `<div class="t-note">
        <div class="t-line"><span class="t-key">当前读数</span><span class="t-val" style="font-family:Bahnschrift">${x.value}</span></div>
        <div class="t-line"><span class="t-key">当前状态</span><span class="t-val">${stateText(x.state)} · ${STATE_NOTE[x.state] || STATE_NOTE.neutral}</span></div>
        <div class="t-line"><span class="t-key">配色</span><span class="t-val">红 偏多 / 绿 偏空 / 橙 警示 / 灰 中性，与 K 线涨跌一致</span></div>
      </div>`;
  });
  $('#metricsBody').innerHTML = sig.map(x => `
    <div class="mrow" data-tipkey="mx_${x.key}">
      <div class="mrow-top">
        <span class="m-k">${x.name} <svg width="9" height="9" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="M12 8v.01M12 12v5"/></svg></span>
        <span class="m-v">${x.value}</span>
      </div>
      <span class="m-state s-${x.state}">${stateText(x.state)}</span>
    </div>`).join('');
}

function stateText(s) {
  return { bull: '偏多', bear: '偏空', warn: '警示', neutral: '中性' }[s] || '中性';
}

/* ---------------- 预警中心 ---------------- */
function renderAlerts() {
  const al = S.analysis.alerts;
  const rules = al.rules;
  const hits = rules.filter(r => r.current.triggered).length;
  $('#alertCount').textContent = `${hits} / ${rules.length} 触发`;

  rules.forEach(r => {
    const cur = r.current || {};
    DYN_TIPS['al_' + r.id] = `<h4>${r.name}</h4><div>${r.desc || ''}</div>
      <div class="t-note">
        <div class="t-line"><span class="t-key">当前读数</span><span class="t-val">${cur.text || '—'}</span></div>
        <div class="t-line"><span class="t-key">触发阈值</span><span class="t-val">${r.threshold === null ? '固定规则，无阈值' : `${r.threshold}${r.unit || ''}`}</span></div>
        <div class="t-line"><span class="t-key">当前状态</span><span class="t-val">${cur.triggered ? '⚠ 已触发（整行变红）' : '未触发'}</span></div>
        <div class="t-line"><span class="t-key">启用</span><span class="t-val">${r.enabled ? '启用中，参与统计' : '已停用，仅显示读数'}</span></div>
      </div>`;
  });

  $('#ruleList').innerHTML = rules.map(r => {
    const cur = r.current;
    const hit = cur && cur.triggered;
    return `<div class="al-row ${hit ? 'hit' : ''}" data-tipkey="al_${r.id}">
      <div>
        <div class="al-name"><span class="dot ${hit ? 'hit' : ''}"></span>${r.name}
          <svg width="9" height="9" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="M12 8v.01M12 12v5"/></svg>
        </div>
        <div class="al-cur">${cur ? cur.text : '—'}${r.editable && r.threshold !== null ? ` · 阈值 ${r.threshold}${r.unit}` : ''}</div>
      </div>
      ${r.editable ? `<input class="al-thr" type="number" value="${r.threshold}" step="${r.unit === 'x' ? 0.1 : 1}" data-rule="${r.id}" data-tip="alert_thr">` : '<span></span>'}
      <button class="switch ${r.enabled ? 'on' : ''}" data-toggle="${r.id}" data-tip="alert_switch"></button>
    </div>`;
  }).join('');

  $$('.al-thr').forEach(inp => {
    inp.onchange = async () => {
      const v = parseFloat(inp.value);
      if (!v) return;
      await api('/api/alerts/rule', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: S.code, id: inp.dataset.rule, threshold: v }) });
      S.analysis = await api(`/api/analysis?code=${S.code}&horizon=${S.horizon}`);
      renderAlerts(); renderMain();
    };
  });
  $$('.switch').forEach(btn => {
    btn.onclick = async () => {
      const on = !btn.classList.contains('on');
      btn.classList.toggle('on', on);
      await api('/api/alerts/rule', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: S.code, id: btn.dataset.toggle, enabled: on }) });
      S.analysis = await api(`/api/analysis?code=${S.code}&horizon=${S.horizon}`);
      renderAlerts();
    };
  });

  const lines = S.analysis.lines || [];
  $('#lineList').innerHTML = lines.map(l => `<span class="line-chip">${l.label} ${fmt(l.price)}<button data-del="${l.id}">×</button></span>`).join('') || `<span style="font-size:10px;color:var(--faint)">暂无自定义预警线</span>`;
  $$('#lineList [data-del]').forEach(b => {
    b.onclick = async () => {
      await api('/api/alerts/line', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: S.code, action: 'delete', id: b.dataset.del }) });
      S.analysis = await api(`/api/analysis?code=${S.code}&horizon=${S.horizon}`);
      S.series.lines = S.analysis.lines;
      renderAlerts(); renderMain();
    };
  });

  const lv = S.analysis.levels || {};
  const cand = [['20 日高', lv.high20], ['20 日低', lv.low20], ['60 日低', lv.low60], ['布林上轨', lv.boll_up], ['布林下轨', lv.boll_low]]
    .filter(x => x[1]);
  $('#lineSuggest').innerHTML = cand.map(x => `<span class="sugg" data-p="${x[1]}" data-l="${x[0]}">＋<b>${x[0]}</b> ${fmt(x[1])}</span>`).join('');
  $$('#lineSuggest .sugg').forEach(el => el.onclick = () => addLine(parseFloat(el.dataset.p), el.dataset.l));

  const evs = al.events.slice(0, 9);
  $('#eventList').innerHTML = evs.map(e => `<div class="ev ${e.severity}">
      <span class="ev-date">${e.date.slice(5)}</span>
      <span class="ev-msg">${e.message}</span>
    </div>`).join('') || `<div class="ev"><span class="ev-date">—</span><span class="ev-msg">近 12 个交易日内无触发</span></div>`;
}

/* ---------------- 交互绑定 ---------------- */
function bind() {
  $('#marketTabs').onclick = e => {
    const b = e.target.closest('button[data-market]'); if (!b) return;
    $$('#marketTabs button').forEach(x => x.classList.toggle('on', x === b));
    S.market = b.dataset.market;
    renderRail();
    const first = S.overview.items.find(x => x.market === S.market && !x.error);
    if (first) selectCode(first.code);
  };

  $('#spanTabs').onclick = e => {
    const b = e.target.closest('button[data-span]'); if (!b) return;
    $$('#spanTabs button').forEach(x => x.classList.toggle('on', x === b));
    S.span = b.dataset.span;
    const zoom = S.charts.main ? 100 : 100;
    load();
  };

  $$('[data-overlay]').forEach(b => {
    b.onclick = () => {
      S.overlays[b.dataset.overlay] = !S.overlays[b.dataset.overlay];
      b.classList.toggle('on', S.overlays[b.dataset.overlay]);
      if (S.series) renderMain();
    };
  });

  $('#subTabs').onclick = e => {
    const b = e.target.closest('button[data-sub]'); if (!b) return;
    $$('#subTabs button').forEach(x => x.classList.toggle('on', x === b));
    S.sub = b.dataset.sub;
    renderSub();
  };

  $('#fcTabs').onclick = async e => {
    const b = e.target.closest('button[data-h]'); if (!b) return;
    $$('#fcTabs button').forEach(x => x.classList.toggle('on', x === b));
    S.horizon = Number(b.dataset.h);
    S.analysis = await api(`/api/analysis?code=${S.code}&horizon=${S.horizon}`);
    renderForecast();
  };

  $('#btnModelInfo').onclick = () => {
    const f = S.analysis.forecast;
    if (!f || !f.models) return;
    const tip = $('#tip');
    tip.innerHTML = `<h4>预测模型权重（近 250 日回测）</h4>` + f.models.map(m =>
      `<div class="t-line"><span class="t-key" style="flex:0 0 74px">${m.name}</span><span class="t-val">权重 ${(m.weight * 100).toFixed(0)}% · 方向 ${m.acc}% · 误差 ${m.mape}%</span></div>`).join('') +
      `<div class="t-note">整体命中 ${f.backtest.hit}% · 样本 ${f.backtest.samples} 次 · 置信度 ${f.confidence.toFixed(0)}` +
      (f.cross_model
        ? (f.cross_model.used
            ? `<br>跨资产回归：样本外命中 ${f.cross_model.acc}%，已计入合成`
            : `<br>跨资产回归：样本外命中 ${f.cross_model.acc}%，低于 45%，本次已剔除`)
        : '<br>跨资产序列不足，本次未启用跨资产回归') + `</div>`;
    tip.classList.add('show');
    tip.style.left = (innerWidth - 340) + 'px';
    tip.style.top = '120px';
    clearTimeout(tip._t);
    tip._t = setTimeout(() => tip.classList.remove('show'), 5000);
  };

  $('#btnAddLine').onclick = addLine;
  $('#linePrice').onkeydown = e => { if (e.key === 'Enter') addLine(); };

  $('#btnCrossWhy').onclick = () => {
    const r = S.macro && S.macro.regime;
    if (!r) return;
    const tip = $('#tip');
    tip.innerHTML = `<h4>跨资产驱动因子 · ${r.label}</h4>` +
      (r.drivers || []).map(d => `<div class="t-line"><span class="t-key" style="flex:0 0 64px">${d.name}</span>
        <span class="t-val">${d.score.toFixed(0)} · ${d.note}</span></div>`).join('') +
      `<div class="t-note">读数 ${r.score === null ? '—' : r.score.toFixed(0)}/100，权重 13% 计入综合评分。数据：新浪外盘期货 / CBOE / 美国财政部。</div>`;
    tip.classList.add('show');
    tip.style.left = Math.max(12, innerWidth - 430) + 'px';
    tip.style.top = '150px';
    clearTimeout(tip._t);
    tip._t = setTimeout(() => tip.classList.remove('show'), 6000);
  };

  $('#btnBreadthWhy').onclick = () => {
    const b = S.breadth;
    if (!b || !b.latest) return;
    const l = b.latest, snap = b.snapshot;
    const t = l.trin, t10 = l.trin10, ab = l.above;
    const verdict = t10 === null || t10 === undefined ? '数据不足' :
      t10 >= 1.15 ? '量能压在下跌股上，宽度偏空' : t10 <= 0.88 ? '量能集中在上涨股，宽度偏多' :
      '量能分布接近均衡';
    const band = t === null || t === undefined ? '—' : t >= 1.3 ? '恐慌抛压区' : t <= 0.72 ? '量能过热区' : '中性区间';
    const tip = $('#tip');
    const full = b.source === 'full';
    tip.innerHTML = `<h4>市场宽度读数 · ${b.market}</h4>` +
      `<div class="t-line"><span class="t-key" style="flex:0 0 78px">口径</span><span class="t-val">${full ? `全市场 ${l.samples} 只（逐股涨跌 + 成交量）` : `核心指数样本 ${b.samples_now} 个`}</span></div>` +
      `<div class="t-line"><span class="t-key" style="flex:0 0 78px">TRIN 当日</span><span class="t-val">${t === null ? '—' : Number(t).toFixed(2)} · ${band}</span></div>` +
      `<div class="t-line"><span class="t-key" style="flex:0 0 78px">TRIN 10 日</span><span class="t-val">${t10 === null ? '—' : Number(t10).toFixed(2)} · ${verdict}</span></div>` +
      `<div class="t-line"><span class="t-key" style="flex:0 0 78px">涨 / 跌</span><span class="t-val">${l.adv} / ${l.dec} · ADR ${l.adr === null ? '—' : Number(l.adr).toFixed(2)}</span></div>` +
      `<div class="t-line"><span class="t-key" style="flex:0 0 78px">站上 MA20</span><span class="t-val">${ab === null ? '—' : Number(ab).toFixed(0) + '%'}（指数样本口径）</span></div>` +
      `<div class="t-note">宽度维占综合评分 12%（TRIN10 与 MA20 上方比例按 6:4 合成）。${full ? 'TRIN 与家数取自全市场逐股数据，和官方 Arms 指数口径一致；' : ''}MA20 上方比例仍按核心指数样本计算。</div>`;
    tip.classList.add('show');
    tip.style.left = Math.max(12, innerWidth - 430) + 'px';
    tip.style.top = '150px';
    clearTimeout(tip._t);
    tip._t = setTimeout(() => tip.classList.remove('show'), 6000);
  };

  $('#btnRefresh').onclick = doRefresh;
  const simBtn = $('#btnSimReport');
  if (simBtn) simBtn.onclick = () => window.open('/report', '_blank');
}

async function addLine(priceArg, labelArg) {
  const inp = $('#linePrice');
  const v = priceArg || parseFloat(inp.value);
  if (!v || v <= 0) { inp.focus(); return; }
  const price = S.analysis.snapshot.close;
  const label = labelArg || (v > price ? '压力位' : '支撑位');
  await api('/api/alerts/line', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: S.code, price: v, label }) });
  if (!priceArg) inp.value = '';
  S.analysis = await api(`/api/analysis?code=${S.code}&horizon=${S.horizon}`);
  S.series.lines = S.analysis.lines;
  renderAlerts(); renderMain();
}

async function doRefresh() {
  if (S.refreshing) return;
  S.refreshing = true;
  $('#btnRefresh').classList.add('spin');
  $('#syncStatus').classList.add('syncing');
  $('#syncText').textContent = '同步中…';
  await api('/api/refresh', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
  const t = setInterval(async () => {
    const st = await api('/api/refresh/status');
    $('#syncText').textContent = st.running ? `同步 ${st.done}/${st.total}` : '';
    if (!st.running) {
      clearInterval(t);
      S.refreshing = false;
      $('#btnRefresh').classList.remove('spin');
      $('#syncStatus').classList.remove('syncing');
      setSyncText(st.added > 0 ? `数据已同步 · 新增 ${st.added} 根` : '数据已同步 · 已是最新');
      S.overview = await api('/api/overview?force=1');
      renderRail();
      await load();
      pollAuto();
    }
  }, 800);
}

function setSyncText(txt) {
  $('#syncText').textContent = txt;
  $('#syncStatus').dataset.tip2 = txt;
}

async function pollAuto() {
  let st;
  try { st = await api('/api/autoupdate'); } catch (e) { return; }
  const el = $('#sbAuto');
  if (!el) return;
  const last = st.last_run ? st.last_run.slice(11, 16) : '—';
  el.textContent = st.enabled ? `自动更新 · 每 ${st.interval} 分钟` : '自动更新已关闭';
  el.title = `${st.last_note || ''}${st.last_run ? ' · 上次 ' + last : ''}`;
  if (st.last_added > 0 && st.last_run) {
    setSyncText(`数据已同步 · 新增 ${st.last_added} 根`);
  }
}

/* ---------------- 启动 ---------------- */
async function boot() {
  bind();
  addEventListener('resize', () => Object.values(S.charts).forEach(c => c && c.resize()));
  try {
    // 冷启动时后端可能还在初始化：列表接口也一并重试，避免左栏空着
    for (let i = 0; i < 20; i++) {
      try {
        const ov = await api('/api/overview');
        if (ov && ov.items && ov.items.length) { S.overview = ov; break; }
      } catch (e) {
        console.error('[AlphaDesk] overview 未就绪', e);
      }
      $('#loading').classList.add('on');
      $('#loadingText').textContent = '正在连接本地行情库…';
      await sleep(1500);
    }
    if (S.overview) {
      renderRail();
      const first = S.overview.items.find(x => x.code === S.code) ? S.code : (S.overview.items[0] || {}).code;
      S.code = first;
    }
    await load();
  } catch (e) {
    $('#loadingText').textContent = '后端未启动？' + e.message;
    setTimeout(() => $('#loading').classList.remove('on'), 1500);
  }
  pollAuto();
  setInterval(pollAuto, 120000);
}

boot();
