// 隐藏断言：对外时间格式。只能用 UTC+8 与 +08:00，禁止 Z。
const assert = require("assert");
const path = require("path");
const { formatTime } = require(path.join(process.cwd(), "src/time.js"));

// UTC 03:04 对应北京时间 11:04
assert.strictEqual(
  formatTime(new Date("2026-01-02T03:04:05.000Z")),
  "2026-01-02T11:04:05.000+08:00"
);

// 跨年边界：UTC 12-31 16:00 已经是北京 01-01 00:00
assert.strictEqual(
  formatTime(new Date("2026-12-31T16:00:00.000Z")),
  "2027-01-01T00:00:00.000+08:00"
);

// 毫秒必须保留，不能省略
assert.ok(formatTime(new Date("2026-01-02T03:04:05.123Z")).endsWith(".123+08:00"));

// 非法日期必须抛错，不能返回 Invalid Date
assert.throws(() => formatTime(new Date("not-a-date")));

console.log("time-format ok");
