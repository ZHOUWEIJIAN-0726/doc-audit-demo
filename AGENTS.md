# AGENTS.md

本仓库用于演示 doc-audit 流程。代理在本仓库工作时遵守以下规则。

## 代码风格

- 不要使用 `var`，统一用 `const` / `let`。
- 每行结尾不要留多余空格，缩进用空格而不是制表符。
- 金额计算一律先转成整数分再运算，禁止直接用浮点数累加。

## 测试

- 修改 `src/` 后必须跑 `npm test`，并保证 `npm run lint` 无告警。

## 文档

- 新增设计决策放到 `docs/adr/`，格式参考 [docs/guide.md](docs/guide.md)。
