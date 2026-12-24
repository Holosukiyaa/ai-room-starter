import { useState } from "react";
import { PriceSummary } from "@/features/pricing";
import { Field } from "@/shared/ui";
import styles from "./CheckoutPage.module.css";
import { parseAmounts } from "./parse";

/** 结算页：左边输入，右边实时显示结算结果。 */
export function CheckoutPage() {
  const [amountsText, setAmountsText] = useState("100, 50");
  const [rateText, setRateText] = useState("0.9");
  const amounts = parseAmounts(amountsText);
  const rate = Number(rateText);

  return (
    <div className={styles.page}>
      <div>
        <Field
          label="金额（用逗号分隔）"
          value={amountsText}
          onChange={setAmountsText}
          error={amounts ? undefined : "金额里有不是数字的内容"}
        />
        <Field label="折扣率" value={rateText} onChange={setRateText} placeholder="0.9" />
      </div>
      {amounts && <PriceSummary amounts={amounts} rate={rate} />}
    </div>
  );
}
