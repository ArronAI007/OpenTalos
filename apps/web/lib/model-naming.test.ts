import { describe, expect, test } from "vitest";

import cases from "../../../tests/fixtures/model_naming_cases.json";
import { configuredModelId, displayModelName, sortModels } from "@/lib/model-naming";

describe("model naming parity", () => {
  test.each(cases.cases)("display $provider/$model_id", (item) => {
    expect(displayModelName(item.provider, item.model_id, item)).toBe(item.expected);
  });

  test.each(cases.sort_cases)("sort with provider_first=$provider_first", (item) => {
    expect(sortModels(item.items, item).map((entry) => `${entry.provider}/${entry.model_id}`)).toEqual(
      item.expected
    );
  });

  test("configured id follows bare_model_ids", () => {
    expect(configuredModelId("openai/gpt-4o", { bare_model_ids: true })).toBe("gpt-4o");
    expect(configuredModelId("openai/gpt-4o", { bare_model_ids: false })).toBe("openai/gpt-4o");
  });
});
