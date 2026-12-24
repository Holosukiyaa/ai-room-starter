/** 把「100, 50」这样的文本解析成数字数组；有非数字内容时返回 null。 */
export function parseAmounts(text: string): number[] | null {
  const parts = text
    .split(/[,，\s]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  const numbers = parts.map(Number);
  return numbers.every(Number.isFinite) ? numbers : null;
}
