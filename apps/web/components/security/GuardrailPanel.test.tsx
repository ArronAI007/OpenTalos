// @vitest-environment jsdom

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import { GuardrailPanel } from "./GuardrailPanel";
import { getPrincipal, type BillingPrincipal } from "@/lib/billing-api";
import {
  createPolicy,
  createRule,
  getGuardrailConfig,
  getProvider,
  getTemplate,
  listGuardrailEvents,
  saveProvider,
  testGuardrail,
  type GuardrailPolicy,
} from "@/lib/guardrails-api";

vi.mock("@/lib/billing-api", () => ({
  getPrincipal: vi.fn(),
}));

const policy: GuardrailPolicy = {
  id: "p1", name: "HateGuard", description: "", enabled: true, priority: 100,
  stage: "both", scope_models: [], allowlist: [], stream_buffer_chars: 512,
  fail_mode: "fail_closed", use_external_provider: true,
  rules: [{
    id: "r1", policy_id: "p1", name: "Hate", category: "hate", match_type: "builtin",
    action: "block", stage: "both", patterns: [], threshold: null, priority: 100, enabled: true,
  }],
};

vi.mock("@/lib/guardrails-api", () => ({
  applyTemplate: vi.fn(),
  createPolicy: vi.fn(async () => policy),
  createRule: vi.fn(async () => policy.rules[0]),
  deletePolicy: vi.fn(async () => ({ ok: true })),
  deleteRule: vi.fn(async () => ({ ok: true })),
  getGuardrailConfig: vi.fn(async () => ({
    external_provider_allowed: true, max_policies_per_tenant: 20, max_rules_per_policy: 100,
    max_scan_chars: 200000, stream_buffer_default_chars: 512, stream_buffer_max_chars: 4096,
    external_timeout_max_seconds: 10, external_response_max_bytes: 65536,
    event_retention_days: 90, auto_apply_platform_template: false,
  })),
  getProvider: vi.fn(async () => ({
    tenant_id: "t1", enabled: true, provider_name: "Mock Mod", provider_type: "http",
    endpoint: "https://mod.example.test/x", plugin_id: null, credential_set: true,
    timeout_seconds: 5, confidence_threshold: 0.5, send_raw_content: false,
    outbound_ack: true, health_status: "ok", last_error: null, last_checked_at: null,
  })),
  getTemplate: vi.fn(async () => null),
  guardrailEventsExportUrl: (format: string) => `http://localhost:8400/api/guardrails/events/export?format=${format}`,
  listGuardrailEvents: vi.fn(async () => ({
    tenant_id: "t1", total: 1,
    events: [{
      id: "e1", request_id: "req-1", tenant_id: "t1", key_id: null, model: "m",
      policy_id: "p1", rule_id: "r1", category: "hate", action: "block",
      stage: "request", source: "local", result: "matched", provider_name: null,
      provider_latency_ms: null, match_count: 1, error_code: null, http_status: 451,
      created_at: "2026-12-22T00:00:00+00:00",
    }],
    summary: { by_category: { hate: 1 }, by_action: { block: 1 }, by_stage: { request: 1 }, by_result: { matched: 1 } },
  })),
  listPolicies: vi.fn(async () => [policy]),
  saveGuardrailConfig: vi.fn(async (input: unknown) => input),
  saveProvider: vi.fn(async () => ({})),
  saveTemplate: vi.fn(async () => ({ id: "tpl" })),
  testGuardrail: vi.fn(async () => ({
    decision: "block", provider_used: false, provider_error: null,
    hits: [{ policy_id: "p1", rule_id: "r1", category: "hate", action: "block" }],
    warnings: [], redacted_preview: "[REDACTED:hate]",
  })),
}));

const viewer: BillingPrincipal = {
  member: { id: "m1", username: "v", display_name: "V", role: "viewer", status: "active" },
  tenant: { id: "t1", name: "Tenant", currency: "USD", status: "active" },
  role: "viewer", permissions: ["billing.read"], local: false, platform_admin: false,
};
const admin: BillingPrincipal = {
  ...viewer,
  member: { ...viewer.member, role: "owner", username: "o" },
  role: "owner", permissions: ["billing.read", "billing.manage", "platform.manage"],
  local: true, platform_admin: true,
};

beforeEach(() => {
  vi.clearAllMocks();
});

test("viewer sees policies, provider status and events but no management controls", async () => {
  vi.mocked(getPrincipal).mockResolvedValue(viewer);
  render(<GuardrailPanel />);
  expect(await screen.findByText(/HateGuard/)).toBeTruthy();
  expect(screen.getByText(/状态：已启用/)).toBeTruthy();
  expect(screen.getByText(/hate=1/)).toBeTruthy();
  expect(screen.queryByText("创建策略")).toBeNull();
  expect(screen.queryByText("保存提供方")).toBeNull();
  expect(screen.queryByText("平台默认策略模板")).toBeNull();
  expect(getProvider).toHaveBeenCalled();
  expect(listGuardrailEvents).toHaveBeenCalled();
});

test("platform admin creates policy/rule, provider, test preview and platform config", async () => {
  vi.mocked(getPrincipal).mockResolvedValue(admin);
  render(<GuardrailPanel />);
  expect(await screen.findByText("创建策略")).toBeTruthy();
  await userEvent.type(screen.getByLabelText("策略名称"), "NewPolicy");
  await userEvent.type(screen.getByLabelText("作用模型"), "openai/*");
  await userEvent.click(screen.getByText("创建策略"));
  await waitFor(() => expect(createPolicy).toHaveBeenCalledWith(expect.objectContaining({
    name: "NewPolicy", stage: "both", fail_mode: "fail_closed", scope_models: ["openai/*"],
  })));
  await userEvent.selectOptions(screen.getByLabelText("选择策略"), "p1");
  await userEvent.type(screen.getByLabelText("规则名称"), "NewRule");
  await userEvent.type(screen.getByLabelText("规则模式"), "badterm");
  await userEvent.click(screen.getByText("创建规则"));
  await waitFor(() => expect(createRule).toHaveBeenCalledWith("p1", expect.objectContaining({
    name: "NewRule", category: "prompt_injection", match_type: "builtin",
    action: "block", patterns: ["badterm"],
  })));
  await userEvent.click(screen.getByText("保存提供方"));
  await waitFor(() => expect(saveProvider).toHaveBeenCalledWith(expect.objectContaining({
    provider_name: "Mock Mod", provider_type: "http", endpoint: "https://mod.example.test/x",
    enabled: true, outbound_ack: true, send_raw_content: false,
  })));
  await userEvent.type(screen.getByLabelText("测试文本"), "hate speech");
  await userEvent.click(screen.getByText("运行测试"));
  expect(await screen.findByText(/决策：block/)).toBeTruthy();
  expect(screen.getByText(/预览：\[REDACTED:hate\]/)).toBeTruthy();
  expect(testGuardrail).toHaveBeenCalledWith({ text: "hate speech", stage: "request", model: null, use_provider: false });
  expect(screen.getByText("平台默认策略模板")).toBeTruthy();
  expect(getGuardrailConfig).toHaveBeenCalled();
  expect(getTemplate).toHaveBeenCalled();
});
