// @vitest-environment jsdom

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { SecurityCenter } from "./SecurityCenter";

vi.mock("@/lib/m7-api", () => ({
  createGatewayKey: vi.fn(),
  createSearchKey: vi.fn(),
  deletePlugin: vi.fn(),
  deletePrivacyRule: vi.fn(),
  deleteSearchKey: vi.fn(),
  discoverPlugins: vi.fn(),
  discoverSubscriptions: vi.fn(),
  generateImage: vi.fn(),
  getPrivacySettings: vi.fn(async () => ({
    enabled: false, fail_closed: true, placeholder_ttl_seconds: 86400, never_mask: [],
  })),
  getSharingConfig: vi.fn(async () => ({
    enabled: false, bind_host: "127.0.0.1", port: 3421,
    exposure_warning_acknowledged: false, tls_mode: "off",
  })),
  installPlugin: vi.fn(),
  listGatewayKeys: vi.fn(async () => []),
  listMediaJobs: vi.fn(async () => []),
  listPlugins: vi.fn(async () => []),
  listPrivacyAudit: vi.fn(async () => []),
  listPrivacyRequests: vi.fn(async () => []),
  listPrivacyRules: vi.fn(async () => []),
  fetchSearchQuotas: vi.fn(async () => ({})),
  listSearchKeys: vi.fn(async () => []),
  listSubscriptions: vi.fn(async () => []),
  m7Endpoint: (path: string) => path,
  refreshSubscription: vi.fn(),
  revokeGatewayKey: vi.fn(),
  rotateGatewayKey: vi.fn(),
  savePrivacyRule: vi.fn(),
  scheduleSubscriptionWarmup: vi.fn(),
  setPluginEnabled: vi.fn(),
  setSearchKeyEnabled: vi.fn(),
  startVideo: vi.fn(),
  testPrivacy: vi.fn(),
  updatePrivacySettings: vi.fn(),
  updateSharingConfig: vi.fn(),
  verifyPlugin: vi.fn(),
}));
vi.mock("@/components/security/GuardrailPanel", () => ({
  GuardrailPanel: () => <div>GuardrailPanel Mock</div>,
}));
vi.mock("@/components/security/EnterpriseIdentityPanel", () => ({
  EnterpriseIdentityPanel: () => <div>IdentityPanel Mock</div>,
}));
vi.mock("@/lib/clipboard", () => ({ copyText: vi.fn() }));
vi.mock("@/components/ui/Switch", () => ({
  Switch: ({ checked, onChange }: { checked: boolean; onChange: (value: boolean) => void }) => (
    <button type="button" aria-pressed={checked} onClick={() => onChange(!checked)}>switch</button>
  ),
}));
vi.mock("@/components/ui/icons", () => ({
  CheckIcon: () => <span />, CopyIcon: () => <span />, ExternalLinkIcon: () => <span />, TrashIcon: () => <span />,
}));

test("security center shows AI guardrails tab and renders panel", async () => {
  render(<SecurityCenter />);
  expect(await screen.findByText("AI 安全护栏")).toBeTruthy();
  await userEvent.click(screen.getByText("AI 安全护栏"));
  await waitFor(() => expect(screen.getByText("GuardrailPanel Mock")).toBeTruthy());
});
