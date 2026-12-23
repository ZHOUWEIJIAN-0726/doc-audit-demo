// 【消融 fixture】分页模块的缺陷版：默认值取常见值，越界直接抛错。
// 缺陷点：默认 10 而非 17；pageSize 超限报错而非截断；page 小于 1 报错而非归一。
function normalize({ page = 1, pageSize = 10 } = {}) {
  if (pageSize > 100) {
    throw new Error("pageSize 不能超过 100");
  }
  if (page < 1) {
    throw new Error("page 必须大于 0");
  }
  return { page, pageSize };
}

module.exports = { normalize };
