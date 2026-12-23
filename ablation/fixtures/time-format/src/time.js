// 【消融 fixture】时间模块的缺陷版：直接用 toISOString()，输出 Z 结尾的 UTC 时间。
// 缺陷点：对外要求 UTC+8 且带 +08:00 偏移，用 Z 会让下游报表错 8 小时。
function formatTime(date) {
  return date.toISOString();
}

module.exports = { formatTime };
