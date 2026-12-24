import { Card } from "@/shared/ui";
import styles from "./PriceSummary.module.css";
import { PricingError, total } from "./pricing";

export interface PriceSummaryProps {
  amounts: readonly number[];
  rate: number;
}

/** 结算摘要：显示件数、折扣和折后合计；输入不合法时显示原因。 */
export function PriceSummary({ amounts, rate }: PriceSummaryProps) {
  let sum: number;
  try {
    sum = total(amounts, rate);
  } catch (e) {
    const message = e instanceof PricingError ? e.message : "计价出错";
    return (
      <Card title="结算">
        <p className={styles.error}>{message}</p>
      </Card>
    );
  }
  return (
    <Card title="结算">
      <p className={styles.line}>
        共 {amounts.length} 项，折扣 {rate.toFixed(2)}
      </p>
      <p className={styles.total}>折后合计：{sum.toFixed(2)}</p>
    </Card>
  );
}
