# Preferred split-container diagnostic, no privilege escalation
Revision to prior checkpoint: actual builder and runtime now deliberately separate. Do not run `pipeline.py --execute` within restricted network-enabled Docker where unshare may fail. Its all-in-one mode remains optional only when ordinary unshare capability has been proven; preferred **split_build.py / split_runtime.py** works with separate same-image network-none runtime, without cap-add, privileged, seccomp waiver, host credentials or Docker-in-Docker. Python driver never invokes Docker/API. Commands below are manual operator recipe for future separately approved run only.

## Host / immutable image / pre-build security probe
Prepare the same exact pinned Swift base and apt packages documented in README.md; record actual built custom image ID using host:
```bash
export GIF_SWIFT_IMAGE='swift:6.4.4-noble@sha256:bebbd782deedca01bba833c13bc9c59fdedfe021d6ef297d257e2ea316998a64'
# IMAGE is built from that pinned image and prior successful Dockerfile dependencies.
export GIF_RUNTIME_IMAGE_ID="$(docker image inspect "$IMAGE" --format '{{.Id}}')"
test -n "$GIF_RUNTIME_IMAGE_ID"
# Host paths, absolute, no user data. DRIVER = extracted diagnostic asset directory.
DRIVER=/absolute/driver
HOST_SRC=/absolute/fresh-src-gif
HOST_WORK=/absolute/new-work-parent
mkdir -p "$HOST_WORK"
HOST_OUT="$HOST_WORK/out-gif" # must not exist before base
(cd "$DRIVER" && sha256sum --strict -c SHA256SUMS)
bash "$DRIVER/checkout_pinned.sh" "$HOST_SRC"
# Same immutable custom image ID, not mutable tag, for every stage.
# Test Docker restrictions BEFORE starting 40+ minute compile. No actual decoder/app.
docker run --rm --network none --read-only --security-opt=no-new-privileges --cap-drop=ALL \
  --tmpfs /tmp:rw,nosuid,nodev,size=2g,mode=1777 \
  --tmpfs /home/diagnostic:rw,nosuid,nodev,size=512m,mode=1777 \
  --tmpfs /evidence:rw,nosuid,nodev,size=64m,mode=1777 \
  -e HOME=/home/diagnostic -e TMPDIR=/tmp \
  -e XDG_CACHE_HOME=/home/diagnostic/cache -e XDG_DATA_HOME=/home/diagnostic/data -e XDG_CONFIG_HOME=/home/diagnostic/config \
  --mount "type=bind,src=$DRIVER,dst=/driver,readonly" \
  "$GIF_RUNTIME_IMAGE_ID" python3 -B /driver/split_runtime.py --security-probe --kit /driver --evidence /evidence
# Require SECURITY_PROBE_OK. If network namespace, mount, seccomp or capability guard
# fails, stop before build. Never relax privileges or bypass guard.
```
The probe checks namespace-local interfaces/routes, read-only root and driver, writable tmpfs HOME/tmp/evidence, NoNewPrivs=1/CapEff=0/Seccomp=2. It does NOT prove real media decoder containment; actual stock smoke tests it before migrated builds.

## Build one side / test it / gate next side
```bash
build_side() {
  docker run --rm \
    -e GIF_SWIFT_IMAGE -e GIF_RUNTIME_IMAGE_ID \
    --mount "type=bind,src=$DRIVER,dst=/driver,readonly" \
    --mount "type=bind,src=$HOST_SRC,dst=/src-gif" \
    --mount "type=bind,src=$HOST_WORK,dst=/work" \
    "$GIF_RUNTIME_IMAGE_ID" python3 -B /driver/split_build.py \
    --execute --tree /src-gif --work /work/out-gif --stage "$1" --jobs 4 --budget-seconds 10800
}
runtime_side() {
  side="$1"
  docker run --rm --network none --read-only --security-opt=no-new-privileges --cap-drop=ALL \
    --tmpfs /tmp:rw,nosuid,nodev,size=2g,mode=1777 \
    --tmpfs /home/diagnostic:rw,nosuid,nodev,size=512m,mode=1777 \
    -e HOME=/home/diagnostic -e TMPDIR=/tmp \
    -e XDG_CACHE_HOME=/home/diagnostic/cache -e XDG_DATA_HOME=/home/diagnostic/data -e XDG_CONFIG_HOME=/home/diagnostic/config \
    -e GIF_SWIFT_IMAGE -e GIF_RUNTIME_IMAGE_ID \
    --mount "type=bind,src=$DRIVER,dst=/driver,readonly" \
    --mount "type=bind,src=$HOST_OUT/runtime-shared,dst=/runtime/shared,readonly" \
    --mount "type=bind,src=$HOST_OUT/runtime-shared/en.lproj,dst=/src-gif/Telegram-Mac/en.lproj,readonly" \
    --mount "type=bind,src=$HOST_OUT/$side/program,dst=/runtime/program,readonly" \
    --mount "type=bind,src=$HOST_OUT/$side/runtime-evidence,dst=/evidence" \
    "$GIF_RUNTIME_IMAGE_ID" python3 -B /driver/split_runtime.py \
    --kit /runtime/shared --program /runtime/program --evidence /evidence --side "$side"
}
set -euo pipefail
build_side base       # native dependencies + fresh stock targeted AppWiring binary
runtime_side base     # MUST pass actual advancing pixels, hold/resize/release/reopen, flight snapshot, timing
build_side v6         # independently parses stock exact runtime proof before any build
if ! runtime_side v6; then echo 'v6 failure preserved; candidate gate checks actual isolated-test log'; fi
build_side candidate  # independently verifies stock proof + completed v6 test or actual known failure
runtime_side candidate
```
No runner source or full build directory is mounted in runtime. Only exact generated program + actual resource bundles, vetted shared helper binaries and project-local dynamic libs, current English localization resources, diagnostic assets RO; evidence RW and ephemeral home/tmp. Real native/Swift libs from same exact custom image; ldd/ELF architecture and hashes checked both build and runtime. Program manifest binds exact source/build proof and immutable shared kit. Runtime verifies every file hash and image ID/actual Swift version before running. Runtime proof stores full raster and timing report + hashed logs, binds exact runner SHA, source manifest and kit manifest; next build independently parses and verifies all content. If stock runtime fails before output (including helper sandbox restrictions), builder refuses v6; no bypass. V6 non-green failure preserved only if real isolated test started; infrastructure failure before isolated test stops. Candidate can't bypass. 3h global wall deadline across stages; native prep reused once; separate SwiftPM scratch per pipeline, incrementally build each variant and force fresh relink, keep copies. A previous incomplete run may need clean fresh output; never overwrite existing proof.

For paired 4/30 runs after **all three positive**, manually mount `$HOST_OUT/{base,v6,candidate}/program` as `/runtime/programs/{base,v6,candidate}` RO and each same side's `runtime-evidence` as `/runtime/proofs/{base,v6,candidate}` RO, shared kit and English resources/driver as above, `$HOST_OUT/paired-evidence` as `/evidence` RW. Same strict Docker flags/env and image ID. Invoke:
```
python3 -B /driver/split_runtime.py --kit /runtime/shared --evidence /evidence --paired --program-root /runtime/programs --proof-root /runtime/proofs --rounds 4
```
Independent proof gate before paired run; same actual binaries, no build. If candidate fails, no paired green claim. Final 30 paired runs only on positive smoke. For profile diagnostic use new work root and --profile on ALL stages; separate data, do not mix instrumented and normal timings. Preserve evidence and logs with if: always() for any future CI; no workflow file included.

## Lifecycle and decoder contract audit
Current exact PickerMediaSession constructs `EmojiesDataLifecycle(timeout: releaseDelay)`; Loom entertainment.picker.data-lifecycle.loom default 300s, data timer armed only when panel visible and hostVisible are both false. Old GifPlayerBuffer idleReleaseDelay=5s and v6 GifPreviewPlaybackLayer dispatch after 5s are independent movie decoder/layer release. Driver now overrides **fixture data lifecycle 12s** (not production); explicitly invokes real hostWillAppear/willAppear and willDisappear/hostWillDisappear events, cancels hidden-host timer before close. Monotonic pause clock: held real decoded bytes unchanged after settle and narrow/wide snapshots before 4.5s, actual LoomVideoLayer objects gone approximately five seconds (4.7–7.5s guard), then thumbnail raster must remain. Separately closes panel and waits >=11.7s for its configured data release, reopens and requires real advancing frames. Width-state source uses gifColumn=floor((max(width,300)-2)/3), so 270/430 widths change actual cell rect; test fails if host resize doesn't propagate.

Normal MediaDecodeSession open path is not a thumbnail: SoftwareVideoLayerFrameManager uses media resource (fixture videoThumbnails empty), IsolatedVideoSource.open calls openIsolatedMedia with no maximum size, C MediaDecodeSession.c outputs AVFrame width/height, PortableSampleVideoLayer.draw creates LoomPixelImage using decoded Picture.width/height. Original fixture dimensions exactly 320×240/240×320, no rotation. Exact dimensions guard justified. Actual package driver uncompiled, no actual runtime or full GUI overlay claim. Full app test-only seed recipe in README remains separate acceptance requirement.
