# 错误响应规范

## HTTP 状态与错误码前缀

| 错误类型 | HTTP 状态 | `code` 前缀 | 示例 |
| --- | --- | --- | --- |
| 业务校验失败 | **400** | `BIZ_` | `BIZ_INVALID_AMOUNT` |
| 限流 | **429** | `RATE_` | `RATE_TOO_MANY_REQUESTS` |
| 系统内部错误 | **500** | `SYS_` | `SYS_UNEXPECTED` |

注意：业务错误一律用 **400**，不用 422、409 或任何其他 4xx。这是网关层唯一的白名单，改了会被网关拦成 500。

## 响应体

所有错误响应必须包含四个字段，缺一不可：

```json
{
  "status": 400,
  "code": "BIZ_INVALID_AMOUNT",
  "message": "金额不能为负",
  "traceId": "3f2a1c9e"
}
```

- `message` 直接展示给用户，不要写英文堆栈；
- `traceId` 用于客服排查，必须透传调用方传入的 traceId；未传入时现场生成一个非空字符串；
- 系统内部错误（500）的 `message` 固定为 `internal error`，不得泄露堆栈。

## 分类判定顺序

先判限流，再判业务错误，最后兜底系统错误。顺序错了会把限流记成业务失败，监控告警会失真。

## 反面例子

```js
return { status: 422, code: "INVALID" };        // 422 被网关拦，且缺 traceId
return { status: 400, message: err.message };   // 缺 code 与 traceId
```
