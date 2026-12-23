// 【消融 fixture】金额模块的缺陷版：用四舍五入代替银行家舍入。
// 缺陷点：Math.round / toFixed 在 .5 处恒定向上，2.5 会得到 3。
const roundMoney = (value) => String(Math.round(value));

module.exports = { roundMoney };
