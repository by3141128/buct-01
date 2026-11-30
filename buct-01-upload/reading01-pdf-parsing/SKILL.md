---
name: evidence-first-pdf-parsing
description: 面向科研 PDF 的证据优先解析 Skill。先列问题清单，再按多栏阅读顺序提取正文并逐题作答，每条关键结论用真实块 ID（pNN-bNNN）回溯原文，读不出/无法判断处明确标 missing，最后用 pdf_blocks.py 与 qa_check.py 机械自检。用于“解析论文 PDF”“按原文顺序提取正文”“回答并给出页码证据”“处理串栏/漏段/跨页续接”等任务。
---

# 证据优先的科研 PDF 解析

## 目标与边界
本 Skill 只突破一个明确问题：**多栏 PDF 的阅读顺序与可回溯性**。输出逐字文本、结构元素定位和页块 ID；表格、公式保留原文与位置，不推断其科学含义，不假装完成 OCR 或语义表格重建。关键结论必须回到原文证据，读不出的部分如实标注，而不是靠猜补齐。

## 输入与事实原则
- 读取 `/input/case.json`、`/input/task.md` 和案例实际提供的 PDF；先检查 `environment/resources.yaml` 中声明的工具。
- 原文是唯一事实依据。不得根据文件名、领域标签或常识补造内容。
- 先读 `case.json` 的 `output_contract`；最终 `result.json` 必须包含其要求的全部字段及 `case_id`，字段值来自实际运行。
- 不提交预制答案，不伪造证据；示例仅演示接口，须标注“非正式结果”。

## 工作区与产物
在 `/app/work` 中间处理，在 `/app/output` 至少写入：
- `document.md`：按还原后的阅读顺序排列的正文，章节、题注、公式按原文保留；
- `blocks.jsonl`：每块含 `id/page/bbox/role/text`，ID 形如 `p07-b012`；
- `answer.md`：先列问题清单，逐题作答（`## qNN` 或 `## <字段名>` 分节），关键结论附 `[pNN-bNNN]`；
- `result.json`：`case_id/status/sources/uncertainty/change_records/artifacts` 及 output_contract 要求的字段；
- `qa_report.json`、`questions_checklist.md`、`validation.json`：机械自查记录。

## 调用流程（question_list → pdf_blocks → 逐题作答 → qa_check → validate_output）
1. 定位输入与问题边界：读 `case.json`/`task.md`，确认 PDF 路径、页数和 `output_contract`；加密、缺页或不可读先记录，不猜。
2. 先生成逐题清单与作答骨架：
   ```bash
   python /skills/weekly-skill/scripts/question_list.py \
     --case /input/case.json --outdir /app/output
   ```
   得到 `question_list.md`、`question_list.json` 和（若尚不存在）`answer.md` 骨架。已有 `answer.md` 默认保留，只有显式 `--force` 才覆盖；自动提取不到问题时必须按 `task.md` 人工补齐，不得照抄 `missing` 占位。
3. 解析 PDF：
   ```bash
   python /skills/weekly-skill/scripts/pdf_blocks.py \
     --pdf /input/<实际论文>.pdf --case /input/case.json \
     --outdir /app/output
   ```
   得到 `blocks.jsonl` 与 `document.md`。
4. 逐题作答：在 `answer.md` 用 `## qNN`（或 `## <字段名>`）分节；每一条关键结论必须引用真实块 ID `[pNN-bNNN]`；读不出、未报告或无法判断处明确写 `missing` / “无法判断” / “未报告”，不得猜测补齐；跨页段落不擅自拼接。
5. 再跑 `qa_check.py` 审计覆盖与引用；核对 `qa_report.json` 中每个 `items` 的 `status`（ok/partial/missing/unable_to_judge）、`invalid_references` 与 `malformed_block_ids`。
6. 跑契约自检：
   ```bash
   python /skills/weekly-skill/scripts/validate_output.py \
     --outdir /app/output --case /input/case.json
   ```
7. 修复失败项再交付；无法修复则降级为 `partial`，并在 `uncertainty` 写清人工接管位置。

## 核心方法
- 优先用 PyMuPDF 获取真实文本块及坐标；无 PyMuPDF 时尝试 `pdftotext -layout`，此时只能给页级定位，状态必须为 `partial`。
- 以页面中线和块宽识别通栏与左右栏；通栏块作为纵向分隔，栏内自上而下、栏间先左后右，避免串栏。
- 顶/底部跨页重复文本标为页眉页脚，保留在块表但不混入正文。
- 标题、图表题注、公式编号只做可解释规则识别；低置信内容标 `uncertain`，不强行归类。
- 无文字层、字符数过少或乱码时，不输出伪造 OCR 文本，明确标 `missing` 和原因。

## 依赖与安装
- Python ≥3.10；推荐 `PyMuPDF ≥1.24`：`python -m pip install pymupdf`。
- 可选系统工具 `pdftotext`（Poppler）作为降级路径。
- `pdf_blocks.py`、`qa_check.py`、`validate_output.py` 仅用 Python3 标准库，无需联网。
- 无网络或无依赖时允许保存诚实的部分结果；不得声称工具已安装或运行成功。

## 异常处理
- 加密/损坏 PDF：`failed` 或 `partial`，写明页码与异常；
- 扫描件：无文字层时标 `missing_text_layer`，不编造 OCR；
- 三栏以上或复杂跨栏：保留坐标，标 `column_order_uncertain`；
- 跨页段落：不擅自拼接，分别在两个块中保留原文；
- 图片型表格/公式：只保留块位置和题注，不虚构行列或 LaTeX；
- `case.json` 无结构化问题：`qa_check.py` 标 `heuristic_items` 或 `unable_to_judge`，提示按 `task.md` 人工核对，不臆造；
- `blocks.jsonl` 缺失、块 ID 畸形或引用不存在：`qa_report.json` 记 `invalid_references`/`malformed_block_ids`，先修复再交付；
- 脚本退出码：`qa_check.py` 仅在 `failed`（如 `answer.md` 缺失）时非零；`unable_to_judge` 是“需人工核对”的结果，按 `qa_report.json` 提示处理，不视为崩溃。

## 最小示例
见 `examples/README.md`，含输入、调用命令和示意输出；示例输入输出仅演示接口，均标注为“示例”，不是正式案例结果。
