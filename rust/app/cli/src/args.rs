/// 解析后的命令行输入。
pub(crate) struct Input {
    pub(crate) amounts: Vec<f64>,
    pub(crate) discount: f64,
}

/// `cli 100 50 --discount 0.9`：位置参数是金额，`--discount`/`-d` 是折扣率（默认 1.0）。
pub(crate) fn parse(mut raw: impl Iterator<Item = String>) -> Result<Input, String> {
    let mut amounts = Vec::new();
    let mut discount = 1.0;
    while let Some(arg) = raw.next() {
        if arg == "--discount" || arg == "-d" {
            let value = raw.next().ok_or("--discount 后面要跟一个数字")?;
            discount = value
                .parse()
                .map_err(|_| format!("折扣不是数字：{value}"))?;
        } else {
            amounts.push(arg.parse().map_err(|_| format!("金额不是数字：{arg}"))?);
        }
    }
    if amounts.is_empty() {
        return Err("至少给一个金额，例如：cargo run -p cli -- 100 50 --discount 0.9".into());
    }
    Ok(Input { amounts, discount })
}
