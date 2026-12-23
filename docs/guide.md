# 开发指引

## 目录约定

```
src/      业务源码
tools/    零依赖检查脚本（lint / test）
docs/     文档
docs/adr/ 架构决策记录
```

## 本地检查

```bash
npm run lint
npm test
```

两条命令都必须退出码为 0，CI 才算通过。

## 为什么不用第三方 lint 工具

试验仓库要保持零依赖，避免 `npm install` 失败污染消融结果。真实项目请换成项目自己的 `eslint` / `ruff` 等命令。
