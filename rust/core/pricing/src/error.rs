use std::fmt;

/// 计价失败的原因。
#[derive(Debug, Clone, PartialEq)]
pub enum PricingError {
    /// 金额是负数，或者不是有限数。
    InvalidAmount(f64),
    /// 折扣率不在 (0, 1] 范围内。
    InvalidDiscount(f64),
}

impl fmt::Display for PricingError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidAmount(v) => write!(f, "金额必须是非负数，收到 {v}"),
            Self::InvalidDiscount(v) => write!(f, "折扣率必须在 (0, 1] 内，收到 {v}"),
        }
    }
}

impl std::error::Error for PricingError {}
