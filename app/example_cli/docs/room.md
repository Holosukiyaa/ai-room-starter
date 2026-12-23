# 示例命令行入口（A1）

应用侧薄入口：在 `ports/entry.py` 中引入 `C1` 的 `calc_total` 并以函数参数形式注入 `code/impl.py`，输出结算摘要。

- `code/impl.py` 不直接导入 `core.*`，单测可直接传入 mock 计算函数。
- 未来切换计价策略时只需在 `ports/entry.py` 替换装配点。
