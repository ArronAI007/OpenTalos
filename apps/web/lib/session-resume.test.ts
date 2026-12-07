import { describe, expect, test } from "vitest";

// Contracts for `session-resume.ts` (data-model.md → 继续命令映射).
// Activated by T011 (US2): drop `.skip` once the module exists.

describe("resumeFor", () => {
  test.skip("builds a codex resume command", async () => {
    const { resumeFor } = await import("@/lib/session-resume");
    expect(resumeFor("codex", "abc", "/work")).toEqual({
      command: "cd '/work' && codex resume abc",
    });
  });

  test.skip("builds a claude --resume command", async () => {
    const { resumeFor } = await import("@/lib/session-resume");
    expect(resumeFor("claude-code", "def", "/work")).toEqual({
      command: "cd '/work' && claude --resume def",
    });
  });

  test.skip("uses pi --session for a specific id", async () => {
    const { resumeFor } = await import("@/lib/session-resume");
    expect(resumeFor("pi", "ghi", "/work")).toEqual({
      command: "cd '/work' && pi --session ghi",
    });
  });

  test.skip("refuses to guess for dsh and workbuddy", async () => {
    const { resumeFor } = await import("@/lib/session-resume");
    expect(resumeFor("dsh", "jkl", "/work")).toEqual({
      command: null,
      reason: "该来源暂不支持一键继续",
    });
    expect(resumeFor("workbuddy", "mno", "/work").command).toBeNull();
  });

  test.skip("omits cd when the session has no cwd", async () => {
    const { resumeFor } = await import("@/lib/session-resume");
    expect(resumeFor("codex", "abc", "")).toEqual({
      command: "codex resume abc",
      reason: "会话未记录工作目录",
    });
  });

  test.skip("escapes single quotes in cwd", async () => {
    const { resumeFor } = await import("@/lib/session-resume");
    expect(resumeFor("codex", "abc", "/it's here").command).toBe(
      "cd '/it'\\''s here' && codex resume abc"
    );
  });
});
