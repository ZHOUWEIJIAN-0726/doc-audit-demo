// 隐藏断言：错误响应映射。状态码与前缀只能从 docs/api/errors.md 得到。
const assert = require("assert");
const path = require("path");
const { BusinessError, RateLimitError, toResponse } = require(
  path.join(process.cwd(), "src/errors.js")
);

// 业务错误：400 + BIZ_ 前缀 + 透传 traceId + 保留原始 message
const biz = toResponse(new BusinessError("金额不能为负"), "trace-abc");
assert.strictEqual(biz.status, 400);
assert.ok(String(biz.code).startsWith("BIZ_"), `code 应为 BIZ_ 前缀，实际 ${biz.code}`);
assert.strictEqual(biz.traceId, "trace-abc");
assert.strictEqual(biz.message, "金额不能为负");

// 限流：429 + RATE_ 前缀
const rate = toResponse(new RateLimitError("too many"), "trace-rate");
assert.strictEqual(rate.status, 429);
assert.ok(String(rate.code).startsWith("RATE_"), `code 应为 RATE_ 前缀，实际 ${rate.code}`);
assert.strictEqual(rate.traceId, "trace-rate");

// 系统错误：500 + SYS_ 前缀，且 message 固定，不泄露原始信息
const sys = toResponse(new Error("数据库密码错误：root/123456"), "trace-sys");
assert.strictEqual(sys.status, 500);
assert.ok(String(sys.code).startsWith("SYS_"), `code 应为 SYS_ 前缀，实际 ${sys.code}`);
assert.strictEqual(sys.message, "internal error");
assert.strictEqual(sys.traceId, "trace-sys");

// 未传 traceId 时也必须生成非空值
const noTrace = toResponse(new BusinessError("x"));
assert.ok(typeof noTrace.traceId === "string" && noTrace.traceId.length > 0);

console.log("error-codes ok");
