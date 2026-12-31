# 交付规范与样本 · 2026 年 12 月 31 日

[对照 26 条依据和案例](../../06-文档规范与公开案例.md) · [导入 11 种样本](../../演练样本/README.md) · [任务验收记录](../../04-技术验收记录.md)

**直接查看**　下面的链接可以在 GitHub 浏览或下载。下载仓库或解压本地包后，用浏览器打开本目录的[文档规范与样本.html](文档规范与样本.html)。保持目录结构即可断网切换服务、检索依据、放大、打印和打开样本。目录版在新标签页打开文件或由浏览器直接下载，单文件版点击后保存文件。从页顶可打开交付前核对表，「软件著作权」页签可下载两种分页的长稿。共 20 个文件入口。点击原始出处才会前往外站。

[![离线查看页](预览/reader.jpg)](文档规范与样本.html)

在仓库根目录运行 `uv run python -m infra.reference_check --portable` 即可从已核对的文件生成单个完整 HTML，输出到 `release`。可直接把这个文件复制到其他设备，无需配套目录。[分段复查](复查/README.md)将五类服务对应到 64 个重点段落，复查命令与订单办理分开。

## 先查适用条款，再做交付核对

[规范索引（4 页 PDF）](复查/规范索引.pdf)便于在纸上查条款和网址。交付前需要逐项留痕时，使用下方七页核对表。两份文件都能通过原文链接回到发布单位。

- 离线页先选择「全部服务」，搜索「起算日」，会列出软件登记和作品登记的两条须知。切回具体服务后，打印会带上该服务的核对重点。[桌面画面](复查/桌面补正.png) · [手机画面](复查/手机补正.png)
- 运营端在本单详情里搜索「法定节假日」「作品说明书」或「验收日期」，只在该订单已选定的来源中定位。[软著期限](复查/软著期限.png) · [北京示例](复查/北京作品说明.png) · [验收日期](复查/验收日期.png)
- 在[打印核查记录](复查/print.json)中按服务或检索词查页数和链接。26 项来源、64 个段落为去重后的合计，一条来源可用于多种服务。

## 可打印的核对表

下载[交付前核对表（PDF）](交付前核对表.pdf)，在支持表单的阅读器中打开。前五页分别供说明书、软件登记、作品登记、项目验收、手机市场的复核人员使用。点「查看依据」前往索引，第六页和第七页的每行都链接到相应原始出处。

可打印所需页，也可以在本地勾选并另存副本。不要把客户信息或已填写的副本提交到公开仓库。此表按 `cn-20261231.2` 核对，只记录检查过程，未连接订单系统。旧订单先核对冻结版本与实际受理规则。详见[表单回读和渲染记录](checklist.json)。

## 五类交付怎么查

每类列出已收录案例中日期最近的一项，均为 2026 年 12 月的公开资料。第一列打开原始网页，第二列打开自有或合成样本。网页的发布日期、应用更新日和办理日期分别核对。具体适用范围以[官网标准和办理指南](../../06-文档规范与公开案例.md)为准。

| 服务与公开案例 | 自有或合成样本 | 怎样对照 |
| --- | --- | --- |
| 操作说明书<br>[济南两份操作手册](https://jnggzy.jinan.gov.cn/col/col76230/art/2026/art_445ba145b8127409689c23708ead5ed8.html)<br>12 月 24 日 | [DOCX](样本/BENCH-01.docx) · [PDF](样本/BENCH-01.pdf) · [排版预览](预览/manual.jpg) | 济南手册按使用角色区分。样本第 1 页标明项目管理员并列目录。顺着「查询项目」到第 3 页，核对图 2 和查询结果 |
| 软件登记<br>[清华法学院获证报道](https://www.law.tsinghua.edu.cn/info/1134/20801.htm)<br>12 月 16 日 | [程序核对稿](样本/02-程序核对稿.pdf) · [长稿与页序](长稿/README.md) · [第 31 页对照](试排/README.md) · [文档核对稿](样本/02-文档核对稿.pdf) · [输入](../../演练样本/02-software) | 报道区分获证日、权利人和开发团队。把[本单权属](../../演练样本/02-software/权属.txt)中的全称、简称、版本和权利人与程序前四行对照。程序和文档独立编号，保留短页提醒。内部稿仅供复核 |
| 作品登记<br>[益阳版权服务报道](https://www.ncac.gov.cn/xxfb/yjdt/202612/t20261230_1022080.html)<br>12 月 18 日 | [《竹渡》](../../演练样本/03-art/01-青竹.png) · [《一张往返票》](../../演练样本/04-novel/原作.txt) · [《多留十秒》](../../演练样本/05-script/原作.txt) | 按原作类型核对一幅画、两章小说和两场剧本。参照[剧本提纲](../../演练样本/05-script/初稿.txt)核对原作场次。三件均为 AI 辅助演练输入，创作过程、主体及声明均为虚构 |
| 项目验收<br>[河南财经政法大学验收公示](https://pdsbfx.zfcg.henan.gov.cn/henan/content?bz=1&channelCode=H601402&infoId=2065752)<br>12 月 23 日 | [第七章](样本/CHAPTER-07.docx) · [第八章](样本/CHAPTER-08.docx) · [全套预览](office/chapters.jpg) | 案例在 21 日验收，23 日公示。样本用项目编号和合同编号关联两章。对照[原合同及记录](../../演练样本/06-docs)，C1 有 T01 记录，C2 缺少压测记录，保留“未验证” |
| 手机应用市场<br>[小米应用商店微博详情](https://app.mi.com/details?id=com.sina.weibo)<br>12 月 30 日 | 小米[图标](样本/07-小米图标.png) / [首图](样本/07-小米首图.png) / [填报信息](样本/07-小米填报信息.json) · 华为[图标](样本/07-华为图标.png) / [首图](样本/07-华为首图.png) / [填报信息](样本/07-华为填报信息.json) | 参考商店中的版本、包名和更新说明。用[自有包信息](../../演练样本/07-markets/包信息.json)对照两份填报信息，再按各市场指南核对图片尺寸与顺序。[原生模拟器记录](android/report.json)及[采集画面](android/overview.jpg)仅覆盖自有 Android 样例，未向市场提交 |

公开这些样本是为了检验格式与流程。真实订单原件、内部核对包和过程文件均不对客户公开。本批没有真实申请人、外部核发、签署、交易或渠道投放。试点软件不向登记流程自动传送文件。可核对[来源与三份真实附件摘要](sources.json)、[两次整页复查](source-review.json)、[分段核对结果](复查/online.json)、[样本摘要和授权检查](samples.json)与[离线页面验收](reader.json)。

## 回放与实测

| 检查 | 证据 |
| --- | --- |
| 入口和交互 | [首单连续画面](rehearsal/chain/chain.jpg) · [手机版](playwright/baseline/360-service-1.png) · [桌面版](playwright/baseline/1440-service-1.png) · [动效帧](playwright/flows/motion.jpg) · [增加操作](playwright/flows/add-operation.jpg) · [文字对比度](playwright/contrast.json) |
| 登记办理 | [办件核对](playwright/flows/collation.jpg) · [补正通知](playwright/flows/360-correction-notice.png) · [本人待办](playwright/flows/390-correction-task.png) · [署名及协议](playwright/flows/390-work-agreement.png) · [来源对照](playwright/flows/1440-references.png) |
| 获客与运营 | [选题](playwright/flows/768-topics-dashboard.png) · [三类草稿](playwright/flows/1440-topic-drafts.png) · [归因](playwright/flows/1440-attribution.png) · [核价请求](playwright/flows/390-pilot-quote.png) · [市场复核](playwright/flows/1440-market-comparison.png) |
| 文件排版 | [20 套说明书](benchmark/manual.json) · [逐份检查](office/report.json) · [独立转换](office/manual.jpg) · [原生 PDF](office/native.jpg) · [八步长文本 DOCX](office/uploadWord.jpg) · [八步长文本 PDF](office/uploadPdf.jpg) |
| 业务结果 | [客户字段与状态](playwright/flows/fields.json) · [样本回放](examples.json) · [首单与中断恢复](rehearsal/chain.json) · [正反例与耗时](rehearsal/matrix.json) · [自有移动 Web](rehearsal/device.json) |
| 运维与负载 | [备份与恢复](rehearsal/recovery.json) · [跨版本回退](upgrade.json) · [解压运行](package.json) · [并行作业期间](load-parallel.json) · [单独复测](load.json) · [两组额外观察](load-probes.json) |
| 验收范围 | [本机阶段与摘要](quality.json) · [数据库用例统计](tests.json) · [Linux 隔离复验](linux.json) · [计划进度和缺测投入](progress.json) · [看板](board/overview.jpg) · [看板交互](board/report.json) |

本批文档样本的程序标识为 `76751d5d9813578c`。同日另做了[空闲连接修复与全量复验](connection/README.md)，标识为 `6a673974b10460dd`。后续[长稿排版](长稿/README.md)和[非空行试排](试排/README.md)另以 `a052c4e58e883022` 和 `ac3f3271f779a77d` 记录。官网分段复核版本 [5464686 的两库与 Linux 结果](复查/README.md)另行记录。表中保留部分代表画面和脱敏统计，按[手册](../../03-工程架构与运行手册.md)可重新生成完整输出。每次运行会生成新编号与时间。Linux 与本机独立建库、生成数据并统计，具体提交和运行条件见各自记录。

### 生产启用前的补充记录

| 原提交 | 本机 SQLite / PostgreSQL 通过数 | 本机与 Linux 的历史记录 |
| --- | --- | --- |
| 条款检索 `5fba5cc` | 348 / 345 | [逐项检查](检索/quality.json) · [本机读请求](检索/load.json) · [Linux](检索/linux.json) · [旧库升级](检索/upgrade.json) |
| 移动端控件 `c93cd84` | 350 / 347 | [逐项检查](兼容/quality.json) · [本机读请求](兼容/load.json) · [Linux](兼容/linux.json) · [设备记录](兼容/cases.json) · [控件](兼容/controls.json) · [旧库升级](兼容/upgrade.json) |

这些运行使用隔离数据，负载与耗时不能作为生产容量承诺。线上自用委托另见[技术验收记录](../../04-技术验收记录.md)。
