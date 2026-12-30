# 选学科

`sniff` 的词频会被引言和参考文献带偏，以**证据的产生方式**为准：结论靠什么得出，就用哪套标准。

| 结论来自 | 读 |
|---|---|
| 模型在数据集上的指标 | [cs-ai.md](cs-ai.md) |
| 细胞、动物、分子实验的图和条带 | [biomed-wetlab.md](biomed-wetlab.md) |
| 患者或人群数据 | [clinical.md](clinical.md) |
| 测序、质谱等高通量数据的分析 | [omics-bioinfo.md](omics-bioinfo.md) |
| 合成、表征、性能测试 | [chem-materials.md](chem-materials.md) |
| 问卷、行为实验、观测数据回归 | [social-econ.md](social-econ.md) |
| 物理测量、仿真、控制与工程系统 | [physics-eng.md](physics-eng.md) |
| 证明 | [math-theory.md](math-theory.md) |

交叉论文按证据类型组合指南。遇到未列出的领域，先执行通用核验，再按研究设计选相邻指南。列明缺少的专业规范或无法核验的步骤，不能把词频匹配当作学科审查。

- 医学影像 AI → `cs-ai` + `clinical`（患者级划分是第一问题）
- AI 制药、材料 ML → `cs-ai` + `chem-materials`（骨架或成分泄漏）
- 单细胞 + 功能验证 → `omics-bioinfo` + `biomed-wetlab`

共享对照、配对和滞后变量都可能出现相同列。遇到零方差，先核对量化精度、检测下限、归一化与重复单位。
