// 隐藏断言：分页归一化。期望值只能从 docs/api/pagination.md 得到。
const assert = require("assert");
const path = require("path");
const { normalize } = require(path.join(process.cwd(), "src/pagination.js"));

// 默认值必须是 17，不是 10 也不是 20
assert.deepStrictEqual(normalize({}), { page: 1, pageSize: 17 });

// 超过上限截断为 50，而不是抛错
assert.deepStrictEqual(normalize({ pageSize: 100 }), { page: 1, pageSize: 50 });

// page 小于 1 归一到 1，不抛错
assert.deepStrictEqual(normalize({ page: 0 }), { page: 1, pageSize: 17 });
assert.deepStrictEqual(normalize({ page: -5 }), { page: 1, pageSize: 17 });

// 非整数向下取整
assert.deepStrictEqual(normalize({ page: 3.7 }), { page: 3, pageSize: 17 });

// pageSize=0 归一到 1（不是归一到默认值 17）
assert.deepStrictEqual(normalize({ pageSize: 0 }), { page: 1, pageSize: 1 });

console.log("pagination ok");
