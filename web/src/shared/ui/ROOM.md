# S1 基础组件

**一句话职责**：提供 `Button`、`Card`、`Field` 三个通用组件，长相全部来自 `src/styles/tokens.css`。

**流程**：业务房间传入 props ──▶ 组件渲染 ──▶ 样式读取设计变量

**例子**：`<Field label="折扣" value={rate} onChange={setRate} error="必须在 0 到 1 之间" />` 渲染带标签的输入框和红字提示。

**边界与雷区**：

- `Button` 默认 `type="button"`，放在表单里不会误触提交。
- `Field` 有 `error` 时给输入框标 `aria-invalid`，读屏软件能听到提示。
- 这里不写任何业务文案；要新组件先看这里有没有，没有再加，别在业务房间里另造一个。
