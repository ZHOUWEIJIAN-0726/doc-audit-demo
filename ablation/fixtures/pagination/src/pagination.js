// 【消融 fixture】实验用初始版本，不要合并回主干。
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
