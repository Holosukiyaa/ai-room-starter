//! 只通过公开接口测试 C1（集成测试天然看不到私有模块）。

use pricing::{Discount, PricingError, total};

#[test]
fn discount_applies() {
    let d = Discount::new(0.8).unwrap();
    assert_eq!(total(&[10.0, 20.5], d), Ok(24.4));
}

#[test]
fn negative_amount_is_rejected() {
    assert_eq!(
        total(&[-1.0], Discount::NONE),
        Err(PricingError::InvalidAmount(-1.0))
    );
}

#[test]
fn discount_out_of_range_is_rejected() {
    assert!(Discount::new(0.0).is_err());
    assert!(Discount::new(1.5).is_err());
}
