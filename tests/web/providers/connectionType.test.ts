import assert from "node:assert/strict";
import test from "node:test";
import {
  CONNECTION_TYPE_OPTIONS,
  displayedConnectionType,
  initialConnectionType,
  initialSelfHostedOptIn,
  presetConnectionType,
  presetSelfHostedOptIn,
  savedConnectionType,
  savedSelfHostedOptIn,
  unchosenSelfHostedConnection,
} from "../../../apps/web/src/features/providers/connectionType.ts";
import {
  PROVIDER_PRESETS,
  providerOptions,
} from "../../../apps/web/src/features/providers/providerPresets.ts";
import { translate } from "../../../apps/web/src/i18n/messages.ts";

test("a new connection starts with the connection type of the chosen preset", () => {
  assert.equal(presetConnectionType("custom"), "api");
  assert.equal(presetConnectionType("minimax-agent"), "api");
  assert.equal(presetConnectionType("vllm-omni-video"), "self_hosted");
  for (const preset of PROVIDER_PRESETS)
    assert.equal(presetConnectionType(preset.id), preset.connectionType);
  assert.equal(presetConnectionType("no-such-preset"), "api");
  assert.equal(presetConnectionType(undefined), "api");
  for (const option of providerOptions("agent"))
    assert.equal(presetConnectionType(option.id), "api");
});

test("a draft opens on the stored connection type of a saved connection", () => {
  assert.equal(initialConnectionType({ connectionType: "self_hosted" }, "custom"), "self_hosted");
  assert.equal(initialConnectionType({ connectionType: "api" }, "vllm-omni-video"), "api");
  assert.equal(initialConnectionType(undefined, "custom"), "api");
  assert.equal(initialConnectionType(undefined, "vllm-omni-video"), "self_hosted");
});

test("saving writes the connection type the user selected", () => {
  assert.equal(savedConnectionType({ connectionType: "self_hosted" }), "self_hosted");
  assert.equal(savedConnectionType({ connectionType: "api" }), "api");
  assert.equal(savedConnectionType({ connectionType: "" }), "api");
  assert.equal(savedConnectionType({}), "api");
});

test("both connection types and their note are offered in each display language", () => {
  assert.deepEqual(CONNECTION_TYPE_OPTIONS.map((option) => option.value), ["api", "self_hosted"]);
  const labels = new Map(CONNECTION_TYPE_OPTIONS.map((option) => [option.value, option.labelKey]));
  assert.equal(labels.get("api"), "models.service.providerApi");
  assert.equal(labels.get("self_hosted"), "models.service.selfHosted");
  for (const locale of ["zh-CN", "en-US"] as const) {
    const title = translate(locale, "models.service.connectionType");
    const provider = translate(locale, "models.service.providerApi");
    const selfHosted = translate(locale, "models.service.selfHosted");
    const note = translate(locale, "models.service.connectionTypeNote");
    const unchosen = translate(locale, "models.service.connectionTypeUnchosen");
    for (const label of [title, provider, selfHosted, note, unchosen])
      assert.ok(label && !label.startsWith("models.service."), `${locale}: ${label}`);
    assert.notEqual(provider, selfHosted);
    assert.notEqual(note, unchosen);
    assert.match(selfHosted, locale === "zh-CN" ? /自部署/ : /Self-hosted/);
    assert.match(provider, locale === "zh-CN" ? /服务商/ : /Provider API/);
    assert.match(note, locale === "zh-CN" ? /已知的托管服务商地址/ : /known hosted provider address/);
    assert.match(note, locale === "zh-CN" ? /选择「自部署服务」并保存/ : /select Self-hosted here and save/);
    assert.match(unchosen, locale === "zh-CN" ? /标准输出预算/ : /standard output budget/);
    assert.match(unchosen, locale === "zh-CN" ? /选择「自部署服务（vLLM \/ vLLM-Omni）」并保存/ : /Select Self-hosted \(vLLM \/ vLLM-Omni\) and save/);
  }
});

test("the larger output budget is only requested for a connection that saved the choice", () => {
  const legacy = { connectionType: "self_hosted" as const };
  const chosen = { connectionType: "self_hosted" as const, selfHostedOptIn: true };
  const hosted = { connectionType: "api" as const };
  const stale = { connectionType: "api" as const, selfHostedOptIn: true };

  assert.equal(savedSelfHostedOptIn(legacy), false);
  assert.equal(savedSelfHostedOptIn({ selfHostedOptIn: false }), false);
  assert.equal(savedSelfHostedOptIn({ selfHostedOptIn: "true" as unknown as boolean }), false);
  assert.equal(savedSelfHostedOptIn(undefined), false);
  assert.equal(savedSelfHostedOptIn(chosen), true);

  assert.equal(displayedConnectionType(legacy), "api");
  assert.equal(displayedConnectionType(hosted), "api");
  assert.equal(displayedConnectionType(stale), "api");
  assert.equal(displayedConnectionType(chosen), "self_hosted");

  assert.equal(unchosenSelfHostedConnection(legacy), true);
  assert.equal(unchosenSelfHostedConnection(chosen), false);
  assert.equal(unchosenSelfHostedConnection(hosted), false);
  assert.equal(unchosenSelfHostedConnection(stale), false);
  assert.equal(unchosenSelfHostedConnection({}), false);
});

test("a draft opens on the saved choice of an existing connection and the preset choice of a new one", () => {
  assert.equal(presetSelfHostedOptIn("vllm-omni-video"), true);
  assert.equal(presetSelfHostedOptIn("custom"), false);
  assert.equal(presetSelfHostedOptIn("no-such-preset"), false);
  assert.equal(presetSelfHostedOptIn(undefined), false);
  for (const preset of PROVIDER_PRESETS)
    assert.equal(presetSelfHostedOptIn(preset.id), preset.connectionType === "self_hosted");

  assert.equal(initialSelfHostedOptIn({ selfHostedOptIn: true }, "custom"), true);
  assert.equal(initialSelfHostedOptIn({}, "vllm-omni-video"), false);
  assert.equal(initialSelfHostedOptIn(undefined, "vllm-omni-video"), true);
  assert.equal(initialSelfHostedOptIn(undefined, "custom"), false);
});
