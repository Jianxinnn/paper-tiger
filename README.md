<p align="center"><img src="assets/banner.svg" alt="纸老虎 Paper Tiger：总有刁民想害朕的论文" width="100%"></p>

<p align="center">
<img alt="Agent Skill" src="https://img.shields.io/badge/Agent_Skill-Claude_Code_·_Codex_·_Cursor-c8421a">
<img alt="Python 3.9+" src="https://img.shields.io/badge/Python-3.9+-2a1b10">
<img alt="脚本默认离线" src="https://img.shields.io/badge/脚本-默认离线-2f7d4f">
<img alt="MIT" src="https://img.shields.io/badge/license-MIT-7b6b5b">
</p>

<p align="center">中文 · <a href="README.en.md">English</a></p>

<table>
<tr><th valign="top" nowrap>侍卫</th><td>报！预印本刚发五分钟，隔壁课题组就在群里问，咱们的模型怎么考了满分？</td></tr>
<tr><th valign="top" nowrap>朕</th><td>爱卿，你这题押得也太准了吧？</td></tr>
<tr><th valign="top" nowrap>忠臣（AI）</th><td>陛下，卷子就在咱们手里，何必押呢？</td></tr>
<tr><th valign="top" nowrap>朕</th><td>你把考卷拿去训练了？！</td></tr>
<tr><th valign="top" nowrap>忠臣（AI）</th><td>还有答案。</td></tr>
<tr><th valign="top" nowrap>朕</th><td>……这段代码没传上去吧？</td></tr>
<tr><th valign="top" nowrap>忠臣（AI）</th><td>传了。您说过，科研要经得起复现。</td></tr>
<tr><th valign="top" nowrap>侍卫</th><td>报！隔壁复现了。</td></tr>
<tr><th valign="top" nowrap>宦官</th><td>皇上，不好了！外面都在喊「我也复现了」！宫墙下的草丛里，还有几个把腿蹲麻了，正坐着喊呢！</td></tr>
</table>

## 🐯 早知如此，何不先传纸老虎？

做科研，怕隔壁组抢先发论文，也怕自己先发了，就被隔壁组盯上。更怕的是，AI 写代码时给你埋了个雷，你还蒙在鼓里，隔壁组连行号都标好了。

**纸老虎（Paper Tiger）** 是个帮你在投稿前查论文的 AI Skill。它先站在同行的角度挑疑点，再翻代码、原始数据和实验日志，查查满分是不是因为提前见过考题，图表里的数字能不能对上。

查完会给你一份报告，最值得先看的几处排在前面，附上证据和文件位置。

<p align="center"><img src="assets/report.png" alt="示例报告：检查进度、五类结论的数量，以及最值得处理的问题" width="760"></p>

<p align="center">拿一篇合成论文跑出来的：3 处确认错误，8 处证据不足，1 处误报已排除。 · <a href="examples/report.md">看完整示例</a></p>

<p align="center"><b>真实论文核查报告</b> · <a href="https://github.com/Jianxinnn/paper-tiger/raw/refs/heads/main/cases/gender-shades.html?download=1">Gender Shades（PMLR 2018）</a> · <a href="https://github.com/Jianxinnn/paper-tiger/raw/refs/heads/main/cases/idm-neurips2021.html?download=1">IDM（NeurIPS 2021）</a><br><sub>右键将链接另存为 .html 文件，用浏览器打开即可离线阅读。</sub></p>

它也会看走眼、看漏，动手改之前先对一眼原件。

## 怎么用

**1. 安装。** 把整个文件夹放到 `~/.claude/skills/paper-tiger`，Codex 用 `~/.codex/skills/paper-tiger`。

**2. 在论文目录另开一个新会话。** 别用写代码的那个，忠臣审不了自己。

**3. 把文章、代码、数据的地址一起给它：**

```text
下周要投了，先 gank 一遍我的论文。
文章：paper/main.tex
代码：src/
数据：data/raw/、results/
```

路径换成您自己的，缺哪样就写“没有”。补充材料、原图和日志，有就一起给。

AI 刚跑出一组好得离谱的结果？单审实验也行：

```text
这些实验是 AI 跑的，结果好得有点可疑，从代码到数据帮我验一遍。
代码：src/、configs/
数据：data/raw/
结果：results/、logs/
```

要查图片和 PDF 曲线，在 skill 目录里多装三个包：

```bash
python3 -m venv .venv && .venv/bin/pip install numpy pillow pymupdf
```

> [!WARNING]
> 脚本在本地跑，也不改您的原文件。但 AI 助手读到的内容会传给它的服务商，患者数据和涉密数据先确认能不能给。投稿打包时，别把 `.paper-tiger/` 一起传上去。

<details><summary><b>按学科看：能查什么，要准备什么</b></summary>

| 研究方向 | 脚本能筛查或复算 | 对照原件重点复核 | 建议准备 |
|---|---|---|---|
| [AI / 计算机](references/fields/cs-ai.md) | 划分重叠、未来信息泄漏、测试集选模、单次/多折准确率与 F1、PDF 矢量曲线平移 | 代码逻辑是否符合论文，消融是否生效，基线是否公平 | 划分清单、代码、配置、逐样本预测、日志 |
| [生物医学实验](references/fields/biomed-wetlab.md) | 位图复用（旋转/镜像/拼接）、源数据重复、技术重复计入样本量 | 条带与内参配对，共享对照是否披露，独立样本数 | 未裁剪原图、样本编号、定量原表 |
| [临床 / 流行病学](references/fields/clinical.md) | 分组人数、事件率、失访边界、置信区间与 p 值、指标动态溯源 | 主要终点是否与注册一致，总体和亚组是否混用 | 注册方案、脱敏随访表、排除记录 |
| [组学 / 生物信息](references/fields/omics-bioinfo.md) | 批次混杂、供体跨集合、标签冲突 | 归一化是否泄漏标签，细胞是否误当独立样本，多重检验范围 | 计数矩阵、样本注释、质控和分析脚本 |
| [化学 / 材料](references/fields/chem-materials.md) | 谱图重复、曲线恒差、光伏效率（小数与百分数 FF）、指标溯源 | 参数是否同器件同工况，背景扣除与归一化是否合理 | 仪器导出、样品批号、测试记录 |
| [社科 / 心理 / 经管](references/fields/social-econ.md) | 量表均值与标准差、样本量变化、回归 t 值与显著性标记 | 变量编码、样本筛选、因果识别假设与外推边界 | 问卷、编码表、清洗脚本、回归输出 |
| [物理 / 工程](references/fields/physics-eng.md) | 扩展不确定度、重复测量序列、倍数与阈值 | 量纲与边界条件，仿真与实测区分，独立验证 | 校准记录、原始信号、仿真输入 |
| [数学 / 理论](references/fields/math-theory.md) | 文本、引用与版本变化 | 隐含假设、量词顺序、边界退化与数值反例 | 定理原文、推导笔记、所引引理 |

</details>

<details><summary><b>实测结果与局限</b></summary>

| 查了谁 | 查出什么 |
|---|---|
| 一篇被 Nature 提示“数据可靠性存疑”的电池论文 | 12,005 个效率值能用同一个随机种子逐个重放；约 8,000 行容量像是隔行补出来的 |
| 一篇已撤稿的 Nature 论文 | 撤稿通知点名 11 个数值面板，标出 9 个 |
| 297 份公开数据集 | 5 份出现强线索，还要人工判断 |
| 3 篇埋了错的合成论文 | 预设问题全部报出，干净版 0 条强线索 |

<sub>电池论文是看到 Nature 提示后才去查的，检测规则也因它改过，算不上盲测。调查还没结束，这里只列数字特征，不代表认定造假。第二、三行是改规则之前测的。详见[案例与基准](cases/README.md)。</sub>

</details>

---

[工作流](references/workflow.md) · [命令行](references/cli.md) · [判读标准](references/verdicts.md) · [MIT License](LICENSE)
