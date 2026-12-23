//! A1 命令行入口 · 解析参数 ──▶ 调 C1 计价 ──▶ 打印结果。

mod args;
mod render;

use std::process::ExitCode;

fn main() -> ExitCode {
    match run(std::env::args().skip(1)) {
        Ok(line) => {
            println!("{line}");
            ExitCode::SUCCESS
        }
        Err(msg) => {
            eprintln!("错误：{msg}");
            ExitCode::FAILURE
        }
    }
}

fn run(raw: impl Iterator<Item = String>) -> Result<String, String> {
    let input = args::parse(raw)?;
    let discount = pricing::Discount::new(input.discount).map_err(|e| e.to_string())?;
    let total = pricing::total(&input.amounts, discount).map_err(|e| e.to_string())?;
    Ok(render::receipt(input.amounts.len(), discount.rate(), total))
}

#[cfg(test)]
mod tests {
    use super::run;

    fn argv(s: &str) -> impl Iterator<Item = String> {
        s.split_whitespace()
            .map(String::from)
            .collect::<Vec<_>>()
            .into_iter()
    }

    #[test]
    fn happy_path() {
        let out = run(argv("100 50 --discount 0.9")).unwrap();
        assert!(out.contains("135.00"), "{out}");
    }

    #[test]
    fn bad_discount_is_reported() {
        let err = run(argv("100 -d 2")).unwrap_err();
        assert!(err.contains("折扣率"), "{err}");
    }
}
