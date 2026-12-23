/// 排版一行结算摘要。
pub(crate) fn receipt(count: usize, rate: f64, total: f64) -> String {
    format!("共 {count} 项，折扣 {rate:.2}，折后合计：{total:.2}")
}
