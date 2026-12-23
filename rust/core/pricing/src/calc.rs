use crate::error::PricingError;

/// 折扣率，取值 (0, 1]，1.0 表示不打折。
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Discount(f64);

impl Discount {
    /// 不打折。
    pub const NONE: Discount = Discount(1.0);

    /// 创建折扣率；超出 (0, 1] 或不是数字时返回错误。
    pub fn new(rate: f64) -> Result<Self, PricingError> {
        if rate > 0.0 && rate <= 1.0 {
            Ok(Self(rate))
        } else {
            Err(PricingError::InvalidDiscount(rate))
        }
    }

    /// 折扣率数值。
    pub fn rate(self) -> f64 {
        self.0
    }
}

/// 汇总金额并打折，结果保留两位小数。
pub fn total(amounts: &[f64], discount: Discount) -> Result<f64, PricingError> {
    let mut sum = 0.0;
    for &amount in amounts {
        if !amount.is_finite() || amount < 0.0 {
            return Err(PricingError::InvalidAmount(amount));
        }
        sum += amount;
    }
    Ok((sum * discount.0 * 100.0).round() / 100.0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_nan_discount() {
        assert!(Discount::new(f64::NAN).is_err());
    }

    #[test]
    fn empty_list_is_zero() {
        assert_eq!(total(&[], Discount::NONE), Ok(0.0));
    }
}
