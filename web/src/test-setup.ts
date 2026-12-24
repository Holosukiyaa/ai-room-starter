// 每个测试结束后卸载渲染的组件（vitest 没开 globals 时，Testing Library 不会自动清理）。
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(cleanup);
