//! C1 计价规则 · 对外大门。
//!
//! 这里只放私有 `mod` 和 `pub use`：读完这个文件，就读完了本房全部对外接口。

mod calc;
mod error;

pub use calc::{Discount, total};
pub use error::PricingError;
