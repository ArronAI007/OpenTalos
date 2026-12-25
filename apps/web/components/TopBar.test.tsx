// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";

import { fetchConfig } from "@/lib/api";
import { TopBar } from "./TopBar";

vi.mock("@/lib/api", () => ({
  fetchConfig: vi.fn(),
}));

const mockedFetchConfig = vi.mocked(fetchConfig);

beforeEach(() => {
  mockedFetchConfig.mockReset();
});

test("retries the model status after the local API becomes available", async () => {
  mockedFetchConfig
    .mockRejectedValueOnce(new Error("API is starting"))
    .mockResolvedValue({
      model_name: "deepseek-flash",
      agent_types: ["react"],
      skills_reachable: true,
    });

  render(<TopBar />);

  expect(await screen.findByText("模型状态不可用")).toBeInTheDocument();
  expect(await screen.findByText("deepseek-flash", {}, { timeout: 2000 })).toBeInTheDocument();
  expect(screen.getByText("自动模式")).toBeInTheDocument();
  expect(mockedFetchConfig).toHaveBeenCalledTimes(2);
});
