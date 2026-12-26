# PPM v1 · 题面与验收细则

题面见 [prompt.txt](prompt.txt)。只约束验收接口和运动，构图、角色造型、配色、场景和生成方法自由。可直接读 [验收源码](acceptance.py)。只交一份成品，生成辅助程序留在本地。

## 文件约定

UTF-8，≤512000 字节，元素总数 ≤3000、嵌套深度 ≤40，XML 兼容的 HTML（如使用 `<meta>` 等空标签须自闭合，例如 `<meta charset="utf-8"/>`）。结构用 `html` / 可选 `head`（内可含 `meta`、`title`）/ `body` / 唯一直接子元素 `svg`。`svg` 声明 `xmlns="http://www.w3.org/2000/svg"`，`width="1200" height="900" viewBox="0 0 1200 900"`，且 `svg` 根元素不可附加 `transform`。可加 HTML5 doctype。

**HTML / SVG 白名单与常见踩坑**：
- 无脚本、外部引用、图片、文字绘图、样式表或 `<animate>`。
- `body` 仅允许 `style="margin:0"`（可带 `px` 或尾分号，**不可添加 `background`、`display` 等其他样式**，其他标签均禁用 `style`）。
- HTML 标签（`html`/`head`/`meta`/`title`/`body`）仅允许 `lang`、`charset`、`style` 属性，因此 `<meta>` **仅允许 `charset` 属性，不要加 `name="viewport"` 等属性**。
- **禁止**使用 `display`、`visibility`、`opacity`、`fill-opacity`、`stroke-opacity`、`stop-opacity`、`mask` 和 `clip-path` 属性。
- 装饰图形允许基础矢量图元（`g`、`path`、`rect`、`ellipse`、`circle`、`polygon`、`polyline`、`line`、`desc`）与纯色渐变（`<defs>`、`<linearGradient>`、`<radialGradient>`、`<stop>`，不可含 `stop-opacity`，渐变引用仅限 `url(#id)`），但**全部验收节点必须使用显式 6 位纯色 `#xxxxxx`**。

## 节点层级与 9 条动画轨道

所有 ID 全图唯一。检查器从真实图元解析轨迹，不接受自报坐标。须严格区分以下两类层级，且**以下全部 13 个验收节点均不得附加静态 `transform`（包括嵌套的 `body-shape`、`bill` 和 `rim`）**，也不得额外套带变换的父容器：
- **`svg` 直接子元素（10 个）**：`pelican`（`<g>`）、`wheel`（`<g>`）、`pedal-left`（`<circle>`）、`pedal-right`（`<circle>`）、`ground`（`<g>`）、`wing-left`（`<circle>`）、`wing-right`（`<circle>`）、`ball-red`（`<circle>`）、`ball-yellow`（`<circle>`）、`ball-blue`（`<circle>`）。
- **嵌套直接子元素（3 个）**：`pelican` 下的直接子元素 `body-shape`（`<ellipse>`）和 `bill`（`<path>` 或 `<polygon>`）；`wheel` 下的直接子元素 `rim`（`<circle>`）。

**全图恰好 9 条 `animateTransform`**，不允许第 10 条动画或 `<animate>`，其余装饰须保持静态。除 `pelican` 外，上述其余 9 个 `svg` 直接子运动节点下各直接放一条 `animateTransform`：
- 属性严格为 `attributeName="transform" type="translate" dur="6s" repeatCount="indefinite" values="x y;…;x y"`；`wheel` 改用 `type="rotate"`，每项为「`角度 600 690`」。
- 所有轨道均为均匀 121 个关键帧，含首尾，步长 50 ms。省略其他动画属性。只用空格分隔的十进制数，不用科学计数。
- `pedal-left`/`pedal-right` 与 `wing-left`/`wing-right` 均为 `<circle>`，因此踏点与翅尖直接用圆点本身表示；曲柄可画在 `wheel` 内随轮旋转，但鹈鹕躯干、腿、上臂及所有其他装饰须保持静态。允许静态装饰与合法绘图细节，禁止隐藏测试图元。

## 独轮车

- `pelican` 为 `svg` 直接子 `<g>`，含直接子元素 `body-shape`（`<ellipse>`）与 `bill`（`<path>` 或 `<polygon>`，带 `d` 或 `points`，不得附加 `transform`），画出长喙及喉囊。主体在轮子上方。主体和喙均用显式 `fill="#xxxxxx"`。身体中心 `x=500…700`，`y=300…540`，`rx≥55`，`ry≥55`。
- `wheel` 为 `svg` 直接子 `<g>`，含直接子元素 `<circle id="rim">`，圆心 `(600,690)`，半径 `120`，显式 `stroke="#xxxxxx"`；加至少一根直接子 `<line>` 辐条，支持轮心 `(600,690)` ↔ 轮缘（半径 120±2 px）任意方向，或过轮心的整条直径（两端均在轮缘上）。初始 0°，顺时针每秒 180°。
- `pedal-left` 和 `pedal-right` 是 `svg` 直接子圆形脚踏触点，直接用 `<circle cx="0" cy="0" r="…" fill="#xxxxxx">`，半径 `7…24`，用圆点本身表示踏点。用 `translate` 跟随车轮，曲柄半径 `48`，初始左踏在轮心左侧 `(552,690)`，两踏相对。
- `ground` 为 `svg` 直接子 `<g>`，含至少一条直接子水平 `<line>`，要求 `x1≤0`、`x2≥3500` 且 `y1=y2=810`。用 `translate` 从 `(0,0)` 向左无滑动匀速移动（每秒向左 `120π` px）。自行画上均匀路标，以 `120π` 的整数分之一为间距，保证循环首尾视觉一致。

## 三球与翅尖

- `ball-red`、`ball-yellow`、`ball-blue` 均为 `svg` 直接子 `<circle>`，`cx=cy=0`，`r=18`，`fill` 分别为 `#ef4444`、`#fbbf24`、`#2563eb`。`wing-left`、`wing-right` 为 `svg` 直接子圆形翅尖（`<circle>`），`cx=cy=0`，`r` 在 `8…26` 之间，显式 `fill="#xxxxxx"`。五者均用 `translate`。**三球在 DOM 中必须绘制在 `wing-left` 与 `wing-right` 之后**（使球位于双翅尖上方，已纳入验收）。
- `t=0` 从左翅抛红球，之后每 0.5 秒发一球，左右交替，颜色依次红黄蓝循环。`t=0` 前已在表演，勿从静止启动。
- 左右内侧出手点分别为 `(470,400)`、`(730,400)`。每次飞行 1.2 秒，到对侧外接球点 `(835,400)` 或 `(365,400)`。横向匀速，纵向抛物线，最高点 `y=80`。落在翅尖后用 0.3 秒匀速水平移回该侧内侧出手点，随即再抛出。
- 每个翅尖从自身出手开始 0.7 秒水平匀速移至同侧外接球点，再用 0.3 秒托球回到出手点。翅尖坐标表示与球心重合的抓握点。
- 坐标误差最多 `2 px`，角度误差最多 `0.5°`。不评分画风。几何用例不能判断动物长相或验证所有遮挡。不得用不可见替身冒充实际对象。
