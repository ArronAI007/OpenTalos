// @vitest-environment jsdom

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { Composer } from "./Composer";

describe("Composer attachments", () => {
  it("adds a text file via the file picker, shows a chip, and removes it", async () => {
    const onSend = vi.fn();
    render(<Composer onSend={onSend} disabled={false} />);
    const file = new File(["# 笔记"], "notes.md", { type: "text/markdown" });

    await userEvent.upload(screen.getByLabelText("选择附件"), file);
    expect(await screen.findByText("notes.md")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "移除附件 notes.md" }));
    expect(screen.queryByText("notes.md")).toBeNull();
  });

  it("submits text with attachments and passes the parsed file content", async () => {
    const onSend = vi.fn();
    render(<Composer onSend={onSend} disabled={false} />);
    const file = new File(["a,b\n1,2"], "data.csv", { type: "text/csv" });

    await userEvent.upload(screen.getByLabelText("选择附件"), file);
    await screen.findByText("data.csv");
    await userEvent.type(screen.getByLabelText("输入消息"), "帮我分析");
    await userEvent.click(screen.getByRole("button", { name: "发送" }));

    expect(onSend).toHaveBeenCalledWith("帮我分析", [
      expect.objectContaining({ name: "data.csv", content: "a,b\n1,2" }),
    ]);
  });

  it("allows sending only an attachment with a default instruction", async () => {
    const onSend = vi.fn();
    render(<Composer onSend={onSend} disabled={false} />);
    await userEvent.upload(
      screen.getByLabelText("选择附件"),
      new File(["hello"], "a.txt", { type: "text/plain" }),
    );
    await screen.findByText("a.txt");
    await userEvent.click(screen.getByRole("button", { name: "发送" }));
    expect(onSend).toHaveBeenCalledWith("请阅读并处理附件。", [
      expect.objectContaining({ name: "a.txt" }),
    ]);
  });

  it("handles drag-and-drop uploads", async () => {
    const onSend = vi.fn();
    const { container } = render(<Composer onSend={onSend} disabled={false} />);
    const form = container.querySelector("form") as HTMLFormElement;
    const file = new File(["key,value"], "table.csv", { type: "text/csv" });

    fireEvent.dragOver(form);
    fireEvent.drop(form, { dataTransfer: { files: [file] } });
    expect(await screen.findByText("table.csv")).toBeInTheDocument();
  });

  it("shows a readable error for unsupported binary files", async () => {
    const { container } = render(<Composer onSend={() => {}} disabled={false} />);
    const form = container.querySelector("form") as HTMLFormElement;
    fireEvent.drop(form, {
      dataTransfer: { files: [new File(["x"], "photo.png", { type: "image/png" })] },
    });
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("暂不支持该文件类型"),
    );
    expect(screen.queryByText("photo.png")).toBeNull();
  });
});
