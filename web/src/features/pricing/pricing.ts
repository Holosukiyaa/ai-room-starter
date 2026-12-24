/** 金额或折扣不合法。message 可以直接展示给用户。 */
export class PricingError extends Error {
  override name = "PricingError";
}

/** 汇总金额并打折，结果保留两位小数。rate 取值 (0, 1]，1 表示不打折。 */
export function total(amounts: readonly number[], rate = 1): number {
  if (!(rate > 0 && rate <= 1)) {
    throw new PricingError(`折扣率必须在 (0, 1] 内，收到 ${rate}`);
  }
  let sum = 0;
  for (const amount of amounts) {
    if (!Number.isFinite(amount) || amount < 0) {
      throw new PricingError(`金额必须是非负数，收到 ${amount}`);
    }
    sum += amount;
  }
  return Math.round(sum * rate * 100) / 100;
}
