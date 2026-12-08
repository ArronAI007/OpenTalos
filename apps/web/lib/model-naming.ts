/** Mirror of `packages/model_platform/model_naming.py` (015 US3). */

export interface NamingSettings {
  provider_in_model_names?: boolean;
  bare_model_ids?: boolean;
  provider_first?: boolean;
  model_card_details?: "compact" | "full";
}

export interface ModelRef {
  provider: string;
  model_id: string;
}

export function displayModelName(
  provider: string,
  modelId: string,
  settings: NamingSettings
): string {
  if (settings.bare_model_ids) return modelId;
  if (settings.provider_in_model_names && provider) return `${provider}/${modelId}`;
  return modelId;
}

export function sortModels<T extends ModelRef>(items: readonly T[], settings: NamingSettings): T[] {
  const rows = [...items];
  if (settings.provider_first) {
    rows.sort((a, b) =>
      a.provider.toLowerCase() === b.provider.toLowerCase()
        ? a.model_id.toLowerCase().localeCompare(b.model_id.toLowerCase())
        : a.provider.toLowerCase().localeCompare(b.provider.toLowerCase())
    );
  } else {
    rows.sort((a, b) =>
      a.model_id.toLowerCase() === b.model_id.toLowerCase()
        ? a.provider.toLowerCase().localeCompare(b.provider.toLowerCase())
        : a.model_id.toLowerCase().localeCompare(b.model_id.toLowerCase())
    );
  }
  return rows;
}

export function configuredModelId(model: string, settings: NamingSettings): string {
  if (settings.bare_model_ids && model.includes("/")) {
    return model.split("/").slice(1).join("/");
  }
  return model;
}
