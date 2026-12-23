import type { ModelConfigInput } from "../../backend/models.ts";
import type { ModelConfig } from "../../backend/rules.ts";
import type { MessageKey } from "../../i18n/types.ts";
import { PROVIDER_PRESETS } from "./providerPresets.ts";

export type ConnectionType = ModelConfigInput["connectionType"];

export const CONNECTION_TYPE_OPTIONS: readonly {
  value: ConnectionType;
  labelKey: MessageKey;
}[] = [
  { value: "api", labelKey: "models.service.providerApi" },
  { value: "self_hosted", labelKey: "models.service.selfHosted" },
];

export function presetConnectionType(presetId: string | undefined): ConnectionType {
  return PROVIDER_PRESETS.find((preset) => preset.id === presetId)?.connectionType ?? "api";
}

export interface ConnectionChoice {
  connectionType?: string | null;
  selfHostedOptIn?: boolean | null;
}

export function initialConnectionType(
  existing: Pick<ModelConfig, "connectionType"> | undefined,
  presetId: string,
): ConnectionType {
  return existing ? savedConnectionType(existing) : presetConnectionType(presetId);
}

export function savedConnectionType(value: ConnectionChoice): ConnectionType {
  return value.connectionType === "self_hosted" ? "self_hosted" : "api";
}

export function presetSelfHostedOptIn(presetId: string | undefined): boolean {
  return presetConnectionType(presetId) === "self_hosted";
}

export function savedSelfHostedOptIn(value: ConnectionChoice | undefined): boolean {
  return value?.selfHostedOptIn === true;
}

export function initialSelfHostedOptIn(
  existing: Pick<ModelConfig, "selfHostedOptIn"> | undefined,
  presetId: string,
): boolean {
  return existing ? savedSelfHostedOptIn(existing) : presetSelfHostedOptIn(presetId);
}

export function displayedConnectionType(value: ConnectionChoice): ConnectionType {
  return savedConnectionType(value) === "self_hosted" && savedSelfHostedOptIn(value)
    ? "self_hosted"
    : "api";
}

export function unchosenSelfHostedConnection(value: ConnectionChoice): boolean {
  return savedConnectionType(value) === "self_hosted" && !savedSelfHostedOptIn(value);
}
