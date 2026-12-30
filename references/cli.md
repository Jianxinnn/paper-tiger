# 命令行示例

下文直接调用 `python3 scripts/tiger.py`。要检查图片和 PDF 曲线，换成 `sh scripts/tiger`，它会自动使用 `.venv`。

## 本地演示

在本项目根目录运行以下命令。示例在临时目录中创建一篇合成短文和一张结果表，检查两处准确率是否一致。

```bash
demo=$(mktemp -d)
mkdir "$demo/results"
printf 'Our model achieved 88.6%% accuracy.\n' > "$demo/paper.md"
printf 'model,accuracy\nours,0.868\n' > "$demo/results/scores.csv"
python3 scripts/tiger.py --out "$demo/audit" poke "$demo" --stage public --paper "$demo/paper.md" --field cs-ai
python3 scripts/tiger.py --out "$demo/audit" poke "$demo" --stage internal --evidence "$demo/results" --field cs-ai
python3 scripts/tiger.py --out "$demo/audit" roar
python3 scripts/tiger.py --out "$demo/audit" verify
```

判读时可用 `--figure 路径::说明`（或 JSON 中的 `"figures"` 字段）附加核验附图（支持 `svg/png/jpg/webp`，自动记入台账哈希），与 `images` 通道自动生成的矢量曲线核对图和红框位图缩略图一起内联嵌入单文件 `report.html`。真实项目有修订稿再做 `--stage recheck`。直接 `poke 目录` 会混合扫描，不适合作为外部初查。支持 PDF、Word、LaTeX、Markdown、xlsx、csv、Notebook 和日志。PDF 中的表格须另行转录核实。

## 输入示例

自动核对依赖明确输入。以下是可识别表头示例，原件无需改名。自定义表头、跨文件调用、动态配置和不明确的统计口径由 AI 另查。

| 目的 | 适用数据举例 |
|---|---|
| 数据泄漏 | `patient_id, sample_id, split, fold`，或同目录的 train.csv、test.csv。按数据集、版本和折等现有列区分。时间列支持 ISO 格式及 `YYYY/MM/DD [HH:MM[:SS]]` |
| 评测分母 | `sample_id, split, y_true, y_pred` 的无权重单标签预测（支持含 `fold`/`seed`/`run` 的多折或多种子表，自动按组求均值）。单一测试清单和预测表可核对 ID 集合；带权或预测缺失另核 |
| 重复与混杂 | `condition, biological_id, technical_id, reported_n` 或 `condition, batch`。先核实分配单位与独立重复，再判断影响 |
| 统计和物理量 | `estimate, std_error, t_stat` 默认检验零值。光伏用 `Voc_V, Jsc_mA_cm2, FF`（比例）或 `FF_pct`（百分数）` , Pin_mW_cm2, PCE_pct`。扩展不确定度用 `combined_standard_uncertainty, coverage_factor, expanded_uncertainty` |
| 数字动态溯源 | 除内置常用指标外，自动从项目数据表列头和 JSON 键提取学科指标名与分组名（如 `arm`/`group`/`condition`/`device`、`HbA1c`、`IC50`、`BLEU` 等），按口径对照文稿 |
| 论文与代码 | Python 和 Notebook 中的显式常量、简单 JSON/YAML/TOML 配置。比对学习率、批大小、轮数、交叉验证折数及 Python 的 F1 平均方式；出现多值时列出各自定位供核对。对 R 等语言仅作有限的文本筛查 |

## 同口径复算

在 `python3 scripts/tiger.py` 后接下列命令，原始量来自同一评估条件。

| 命令 | 用途 |
|---|---|
| `calc rates 6 12 4 7 10 0` | 每组按事件数、总人数、缺失人数输入，列条件率、缺失上下界和顺序能否反转。只给一组也可 |
| `calc ratio 2 20 1 25` / `calc gap 2 20 1 25` | (2/20)/(1/25) 为 2.5 倍，差 6 个百分点 |
| `calc rounded 2.5 0.8 3` | 根据两项显示精度检查比值是否可能跨过 3，保留尾零。此处不能仅凭显示值断定超过 3 |
| `calc rounded 0.050 0.05` | 检查单个显示值的舍入范围是否覆盖阈值，区间不代表抽样不确定性 |

表格列 `n_events,n_total,n_missing,reported_pct` 可自动核对单次事件的已观测及两种极端情景。最后一列可省略。PDF 仅尝试反推具备相邻总数、缺失列和末列百分数的规整文本表。输入有歧义时请查原表。回查格式见[判读标准](verdicts.md)。旧式混合扫描保留原接口，不自动要求双向回查。
