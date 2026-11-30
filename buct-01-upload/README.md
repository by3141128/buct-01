# 玻尔 AI 产品周赛 · 北化分站赛（第一期）作品集

本仓库收录北京化工大学分站赛（AI 文献阅读与学术写作）的参赛 Skill，共 10 道正赛题与 1 道论文转学术 PPT 题。每个目录是一个可独立安装、复用的 Skill。

## 目录

| 目录 | 赛题 | 类型 |
|---|---|---|
| [reading01-pdf-parsing](reading01-pdf-parsing/) | 文献文档解析 | 阅读 |
| [reading03-translation](reading03-translation/) | 文献翻译 | 阅读 |
| [reading10-notes](reading10-notes/) | 文献总结与结构化笔记 | 阅读 |
| [reading14-nanopub](reading14-nanopub/) | Nanopublication | 阅读 |
| [reading15-knowledge-graph](reading15-knowledge-graph/) | 文献知识图谱构建 | 阅读 |
| [writing02-polish](writing02-polish/) | 学术语言润色 | 写作 |
| [writing04-references](writing04-references/) | 参考文献与引用管理 | 写作 |
| [writing08-intro](writing08-intro/) | 引言与相关工作写作 | 写作 |
| [writing09-methods](writing09-methods/) | 方法与实验章节写作 | 写作 |
| [writing13-latex](writing13-latex/) | LaTeX 写作与编译 | 写作 |
| [ppt](ppt/) | 论文转学术 PPT | 附加题 |

## 通用约定

- 每个 Skill 以 `SKILL.md` 为入口，包含 YAML frontmatter（`name`、`description`）、触发条件、输入输出、调用流程与异常处理。
- 脚本均为纯 Python 3 标准库实现，离线可运行，无第三方依赖。
- `scripts/` 为处理脚本，`examples/` 为最小调用示例（示例内容均已标注，非正式案例结果）。
- 平台运行时 Skill 安装于 `/skills/weekly-skill`，输入为 `/input/case.json` 与 `task.md`，最终结果写入 `/app/output/result.json`（保留原始 `output_contract` 与 `case_id`，并如实记录 `status/sources/uncertainty/change_records`）。

## 使用方式

1. 进入对应目录阅读 `SKILL.md`。
2. 将目录内容安装为 Skill（平台安装路径 `/skills/weekly-skill`）。
3. 按 `SKILL.md` 中的命令运行脚本，从 `/input` 读取案例，产物写入 `/app/output`。
