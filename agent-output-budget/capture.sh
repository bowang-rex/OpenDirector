#!/usr/bin/env bash
# Capture the assistant's reply to a reasoning-only model answer, before and
# after the output-budget change, with the real page, API, OpenCode program and
# loopback gateway of one checkout and a local model double.
#
#   ./capture.sh --checkout /path/to/OpenDirector --out /path/to/evidence \
#       [--label NAME] [--mode MODE]... [--locale zh-CN|en-US]... [--video]
#       [--stop-after MS] [--reasoning-seconds N]
#       [--python python3] [--playwright-module PATH] [--chromium-path PATH]
#       Environment: API_CPU=N starts the API on CPU N alone (see the README on
#       the catalog command).
#
# Each combination of mode and locale runs against a freshly started API and
# model double, so the request log of one run holds that run alone. The label
# defaults to the checkout's HEAD commit. Results go to <out>/<label>/<mode>/.
#
# The checkout needs its npm dependencies (Vite) and the OpenCode version that
# package.json pins; a missing opencode-ai package is installed into the work
# directory and linked into the checkout's node_modules.
set -euo pipefail

usage() { sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'; }
here="$(cd "$(dirname "$0")" && pwd)"
checkout="" out="" label="" python=python3 playwright_module="${PLAYWRIGHT_MODULE:-}" chromium_path="${CHROMIUM_PATH:-}"
api_port=8049 web_port=5279 mock_port=12345
modes=() locales=() video=0 stop_after="" reasoning_seconds=25 api_cpu="${API_CPU:-}"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --checkout) checkout="$2"; shift 2 ;;
    --out) out="$2"; shift 2 ;;
    --label) label="$2"; shift 2 ;;
    --mode) modes+=("$2"); shift 2 ;;
    --locale) locales+=("$2"); shift 2 ;;
    --video) video=1; shift ;;
    --stop-after) stop_after="$2"; shift 2 ;;
    --reasoning-seconds) reasoning_seconds="$2"; shift 2 ;;
    --python) python="$2"; shift 2 ;;
    --playwright-module) playwright_module="$2"; shift 2 ;;
    --chromium-path) chromium_path="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done
[ -n "$checkout" ] && [ -n "$out" ] || { usage >&2; exit 2; }
[ "${#modes[@]}" -gt 0 ] || modes=(budget-sensitive always-exhausts refuses-larger-budget)
[ "${#locales[@]}" -gt 0 ] || locales=(zh-CN en-US)
[ -n "$label" ] || label="$(git -C "$checkout" rev-parse --short=8 HEAD)"
checkout="$(cd "$checkout" && pwd)"
out="$(mkdir -p "$out" && cd "$out" && pwd)"
work="$(mktemp -d "${TMPDIR:-/tmp}/opendirector-budget-evidence.XXXXXX")"
mkdir -p "$work/tmp" "$work/home" "$work/xdg"
children=()
stop() {
  for pid in "${children[@]:-}"; do [ -n "$pid" ] && kill "$pid" 2>/dev/null || true; done
  for pid in "${children[@]:-}"; do [ -n "$pid" ] && wait "$pid" 2>/dev/null || true; done
}
trap stop EXIT

# The API process gets its own HOME; keep the interpreter's installed packages visible.
pythonpath="$(PYTHONPATH= "$python" -c 'import sys; print(":".join(sys.path[1:]))')"

wait_for() { # url, name
  for _ in $(seq 1 120); do curl -fsS -o /dev/null -H "X-OpenDirector-Request: 1" "$1" 2>/dev/null && return 0; sleep 0.5; done
  echo "$2 did not answer at $1" >&2; exit 1
}

pinned="$(cd "$checkout" && node -p "require('./package.json').dependencies['opencode-ai']")"
if [ ! -e "$checkout/node_modules/opencode-ai/bin/opencode.exe" ] && [ ! -e "$checkout/node_modules/opencode-ai/bin/opencode" ]; then
  echo "installing opencode-ai@$pinned into $work"
  npm install --prefix "$work/opencode-cli" --no-audit --no-fund "opencode-ai@$pinned" >"$work/opencode-install.log" 2>&1
  mkdir -p "$checkout/node_modules"
  ln -s "$work/opencode-cli/node_modules/opencode-ai" "$checkout/node_modules/opencode-ai"
fi
opencode_bin="$checkout/node_modules/opencode-ai/bin/opencode.exe"
[ -x "$opencode_bin" ] || opencode_bin="$checkout/node_modules/opencode-ai/bin/opencode"
echo "OpenCode $("$opencode_bin" --version) from node_modules/opencode-ai (pinned $pinned)"
# What the captures ran on. No path, host name or user name is recorded.
mkdir -p "$out/$label"
node - "$checkout" "$label" "$("$opencode_bin" --version)" "$pinned" >"$out/$label/environment.json" <<'EOF'
const [checkout, label, version, pinned] = process.argv.slice(2);
const { execSync } = require("node:child_process");
const git = (args) => execSync(`git ${args}`, { cwd: checkout, encoding: "utf8" }).trim();
process.stdout.write(
  JSON.stringify(
    {
      label,
      commit: git("rev-parse HEAD"),
      treeClean: git("status --porcelain") === "",
      opencode: { version, pinned },
      node: process.version,
      platform: `${process.platform}/${process.arch}`,
    },
    null,
    2,
  ) + "\n",
);
EOF

[ -n "$playwright_module" ] || playwright_module="$(cd "$checkout" && node -p "require.resolve('playwright-core')" 2>/dev/null || true)"
[ -n "$playwright_module" ] || { echo "playwright-core is not installed in the checkout; pass --playwright-module" >&2; exit 2; }

log="$work/vite.log"
(cd "$checkout" && OPENDIRECTOR_API_URL="http://127.0.0.1:$api_port" node_modules/.bin/vite --host 127.0.0.1 --port "$web_port" --strictPort) >"$log" 2>&1 &
children+=("$!")
wait_for "http://127.0.0.1:$web_port/" "Vite"

for mode in "${modes[@]}"; do
  for locale in "${locales[@]}"; do
    run="$out/$label/$mode"
    mkdir -p "$run"
    log="$work/mock-$mode-$locale.log"
    "$python" "$here/mock_model_server.py" --port "$mock_port" --mode "$mode" --reasoning-seconds "$reasoning_seconds" \
      --log "$run/requests-$locale.jsonl" >"$log" 2>&1 &
    children+=("$!")
    sleep 0.5
    kill -0 "${children[-1]}" 2>/dev/null || { cat "$log" >&2; echo "the model double did not start; port $mock_port in use?" >&2; exit 1; }
    log="$work/api-$mode-$locale.log"
    (
      cd "$checkout"
      export HOME="$work/home" TMPDIR="$work/tmp" XDG_CONFIG_HOME="$work/xdg/config" XDG_DATA_HOME="$work/xdg/data" \
        XDG_CACHE_HOME="$work/xdg/cache" XDG_STATE_HOME="$work/xdg/state" \
        PYTHONPATH="$checkout/packages/core/src:$checkout/apps/api/src:$pythonpath"
      ${api_cpu:+taskset -c "$api_cpu"} "$python" tests/browser/creation_server.py --port "$api_port" --empty-models \
        --root "$work/tmp/opendirector-creation-$mode-$locale"
    ) >"$log" 2>&1 &
    children+=("$!")
    wait_for "http://127.0.0.1:$api_port/api/creation-test-health" "the creation API"
    if [ "$locale" = zh-CN ]; then prompt="为一个产品视频规划分镜"; else prompt="Plan a short product video"; fi
    log="$work/capture-$mode-$locale.log"
    echo "capturing $label / $mode / $locale"
    CREATION_WEB_URL="http://127.0.0.1:$web_port" CREATION_API_URL="http://127.0.0.1:$api_port" OUT_DIR="$run" LOCALE="$locale" \
      MOCK_MODEL_URL="http://127.0.0.1:$mock_port/v1" MODEL_ID="output-budget-fixture" PROMPT="$prompt" VIDEO="$video" \
      PLAYWRIGHT_MODULE="$playwright_module" CHROMIUM_PATH="$chromium_path" LAUNCH_MODULE="$checkout/tests/browser/engine.mjs" \
      STOP_AFTER_MS="$stop_after" \
      DEBUG_DIR="${DEBUG_DIR:-}" \
      node "$here/capture.mjs" >"$log" 2>&1 || { cat "$log" >&2; echo "capture failed; logs in $work" >&2; exit 1; }
    cat "$log"
    kill "${children[-2]}" "${children[-1]}" 2>/dev/null || true
    wait "${children[-2]}" "${children[-1]}" 2>/dev/null || true
    unset 'children[-1]' 'children[-1]'
  done
done
echo "captured in $out/$label"
