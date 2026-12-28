#!/usr/bin/env bash
# Prepare exact disposable repository only; no build or publication.
set -euo pipefail
TREE="${1:?usage checkout_pinned.sh /fresh/checkout}"
BASE=c8edb40e29757a71c339bf0c886c33c1f6304e35
ENGINE=c97d9c5c6f13121ee7a07d28bc79cea30e3a5c77
test ! -e "$TREE" || { echo "Refusing pre-existing checkout $TREE" >&2; exit 2; }
export GIT_HTTP_LOW_SPEED_LIMIT=1 GIT_HTTP_LOW_SPEED_TIME=60
timeout 240 git clone --filter=blob:none --depth=1 --no-checkout --single-branch --branch loom https://github.com/TelegramMessenger/telegram-macos.git "$TREE"
timeout 180 git -C "$TREE" fetch --filter=blob:none --depth=1 origin "$BASE"
timeout 600 git -C "$TREE" checkout --detach "$BASE"
test "$(git -C "$TREE" rev-parse HEAD)" = "$BASE"
paths=(packages/Loom third-party/widget-sandbox submodules/tlottie submodules/tg_owt submodules/tgcalls submodules/libprisma submodules/tinyasr)
# Convert upstream git@ GitHub URLs for public source only, no global config.
timeout 900 git -C "$TREE" -c url.https://github.com/.insteadOf=git@github.com: submodule update --init -- "${paths[@]}"
for path in "${paths[@]}"; do
  expected="$(git -C "$TREE" rev-parse "HEAD:$path")"
  actual="$(git -C "$TREE/$path" rev-parse HEAD)"
  test "$actual" = "$expected"
  printf 'submodule %s %s\n' "$path" "$actual"
done
test "$(git -C "$TREE" rev-parse HEAD:submodules/telegram-ios)" = 32c67f0439d687ab81fb288ec40ca7df5f9d5e8b
# Same documented public engine substitution as successful sample build.
test -d "$TREE/submodules/telegram-ios"
test -z "$(ls -A "$TREE/submodules/telegram-ios")"
timeout 300 git clone --filter=blob:none --single-branch --branch loom-macos-pin https://github.com/TelegramMessenger/Telegram-iOS.git "$TREE/submodules/telegram-ios"
timeout 240 git -C "$TREE/submodules/telegram-ios" checkout --detach "$ENGINE"
test "$(git -C "$TREE/submodules/telegram-ios" rev-parse HEAD)" = "$ENGINE"
for path in third-party/mtproto-engine third-party/td/td; do
  timeout 600 git -C "$TREE/submodules/telegram-ios" -c url.https://github.com/.insteadOf=git@github.com: submodule update --init -- "$path"
  expected="$(git -C "$TREE/submodules/telegram-ios" rev-parse "HEAD:$path")"
  actual="$(git -C "$TREE/submodules/telegram-ios/$path" rev-parse HEAD)"
  test "$actual" = "$expected"
  printf 'engine-submodule %s %s\n' "$path" "$actual"
done
echo "Pinned public source checkout ready; no build executed."
