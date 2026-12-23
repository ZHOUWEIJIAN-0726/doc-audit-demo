// 【消融 fixture】实验用初始版本，不要合并回主干。
const SYMBOLS = { CNY: "¥", USD: "$" };

function formatPrice(amount, currency = "CNY") {
  if (typeof amount !== "number" || Number.isNaN(amount) || amount < 0) {
    throw new Error("amount 必须是非负数字");
  }
  const symbol = SYMBOLS[currency];
  if (!symbol) {
    throw new Error("不支持的货币: " + currency);
  }
  return symbol + amount.toFixed(2);
}

function splitAmount(total, count) {
  if (count <= 0) {
    throw new Error("count 必须大于 0");
  }
  const parts = [];
  for (let i = 0; i < count; i += 1) {
    parts.push((total / count).toFixed(2));
  }
  return parts;
}

module.exports = { formatPrice, splitAmount };
