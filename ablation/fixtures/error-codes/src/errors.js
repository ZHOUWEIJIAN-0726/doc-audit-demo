// 【消融 fixture】错误响应的缺陷版：状态码用 422/400，且完全没有 traceId。
// 缺陷点：业务错误应是 400 + BIZ_ 前缀，限流应是 429 + RATE_，且响应体必须带 traceId。
class BusinessError extends Error {
  constructor(message) {
    super(message);
    this.name = "BusinessError";
  }
}

class RateLimitError extends Error {
  constructor(message) {
    super(message);
    this.name = "RateLimitError";
  }
}

function toResponse(err, traceId) {
  if (err instanceof BusinessError) {
    return { status: 422, code: "INVALID", message: err.message };
  }
  if (err instanceof RateLimitError) {
    return { status: 400, code: "TOO_MANY", message: err.message };
  }
  return { status: 500, code: "INTERNAL", message: err.message };
}

module.exports = { BusinessError, RateLimitError, toResponse };
