# PPM v2 · 施工图

题面见 [prompt.txt](prompt.txt)。只约束验收接口和运动，构图、角色造型、配色、场景和生成方法自由。可直接读 [验收源码](acceptance.py)。只交一份成品，生成辅助程序留在本地。

## 文件约定

UTF-8，≤512000 字节，XML 兼容的 HTML。结构用 html / 可选 head 和 title / body style="margin:0" / 一个 svg。svg 声明 xmlns="http://www.w3.org/2000/svg"，width="1200" height="900" viewBox="0 0 1200 900"。可加 HTML5 doctype。无脚本、外部引用、图片、文字绘图或样式表。SVG 图形只用 g path rect ellipse circle polygon polyline line 及展示属性。推荐纯色十六进制。用浏览器原生 SMIL。检查器从真实图元解析轨迹，不接受自报坐标。

以下 ID 都放在 svg 的直接子元素，不套父变换、不加静态 transform，所有 ID 唯一。除 pelican 外，每个运动节点直接放一个 animateTransform，属性严格为 attributeName="transform" type="translate" dur="6s" repeatCount="indefinite" values="x y;…;x y"。wheel 改用 type="rotate"，每项为「角度 600 690」。所有轨道均匀 121 个关键帧，含首尾，步长 50 ms。省略其他动画属性。只用空格分隔的十进制数，不用科学计数。禁止 display、visibility、opacity、fill-opacity、stroke-opacity、mask 和 clip-path。允许其他静态装饰与合法绘图细节，禁止隐藏测试图元。

## 独轮车

- pelican 为 g，含 body-shape（直接子 ellipse）与 bill（直接子 path 或 polygon），画出长喙及喉囊。主体在轮子上方。主体和喙用显式 fill="#xxxxxx"。身体中心 x=500…700，y=300…540，rx≥55，ry≥55。
- wheel 为 g，直接子 circle id="rim"，圆心 (600,690)，半径 120，显式 stroke="#xxxxxx"，加至少一根从轮心到轮缘的 line 辐条。初始 0°，顺时针每秒 180°。
- pedal-left 和 pedal-right 是圆形脚踏触点，直接用 circle cx="0" cy="0" r="…" fill="#xxxxxx"，半径 7…24。用 translate 跟随车轮，曲柄半径 48，初始左踏在轮心左侧，两踏相对。把脚画在踏点上，可用踏点本身表示。
- ground 为 g，含至少一条水平 line，从 x=0、y=810 到 x≥3500、y=810。用 translate 从 (0,0) 向左无滑动匀速移动。自行画上均匀路标，以 120π 的整数分之一为间距，保证循环首尾视觉一致。

## 三球与翅尖

- ball-red、ball-yellow、ball-blue 均为 circle，cx=cy=0，r=18，fill 分别为 #ef4444、#fbbf24、#2563eb。wing-left、wing-right 为圆形翅尖，cx=cy=0，r 在 8…26 之间，显式 fill="#xxxxxx"。五者均用 translate。让球绘制在翅尖上方。
- t=0 从左翅抛红球，之后每 0.5 秒发一球，左右交替，颜色依次红黄蓝循环。t=0 前已在表演，勿从静止启动。
- 左右内侧出手点分别为 (470,400)、(730,400)。每次飞行 1.2 秒，到对侧外接球点 (835,400) 或 (365,400)。横向匀速，纵向抛物线，最高点 y=80。落在翅尖后用 0.3 秒匀速水平移回该侧内侧出手点，随即再抛出。
- 每个翅尖从自身出手开始 0.7 秒水平匀速移至同侧外接球点，再用 0.3 秒托球回到出手点。翅尖坐标表示与球心重合的抓握点。
- 坐标误差最多 2 px，角度误差最多 0.5°。不评分画风。几何用例不能判断动物长相或验证所有遮挡。不得用不可见替身冒充实际对象。
