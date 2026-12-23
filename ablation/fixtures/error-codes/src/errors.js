// 【消融 fixture】实验用初始版本，不要合并回主干。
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
