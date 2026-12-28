#!/usr/bin/env python3
"""Stage diagnostic-only offline XCTest + optional CPU/wall instrumentation.
Run on separate source trees; never submit staged changes. No build is performed."""
import argparse,pathlib,re,shutil
HERE=pathlib.Path(__file__).parent
def edit(path,old,new):
    s=path.read_text()
    if s.count(old)!=1: raise RuntimeError(f'anchor not unique: {path}: {old[:80]}')
    path.write_text(s.replace(old,new,1))
def probe(name):
    return r'''
// Temporary profile only; collect inclusive wall and thread CPU times by explicit phase.
public enum NAME {
    fileprivate struct Stamp { let wall: UInt64; let cpu: UInt64; let phase: String }
    private struct Stat { var calls = 0; var wall: UInt64 = 0; var cpu: UInt64 = 0; var identities = Set<ObjectIdentifier>() }
    public static var phase: String?
    private static var data: [String: Stat] = [:]
    private static func cpu() -> UInt64 { var t = timespec(); clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t); return UInt64(t.tv_sec)*1_000_000_000+UInt64(t.tv_nsec) }
    fileprivate static func begin() -> Stamp? {
        guard let phase else { return nil }
        return Stamp(wall: DispatchTime.now().uptimeNanoseconds, cpu: cpu(), phase: phase)
    }
    fileprivate static func end(_ event: String, _ stamp: Stamp?, _ identity: AnyObject? = nil) {
        guard let stamp else { return }
        let c = cpu() - stamp.cpu, w = DispatchTime.now().uptimeNanoseconds - stamp.wall
        let key = stamp.phase + "." + event
        var item = data[key] ?? Stat()
        item.calls += 1; item.cpu += c; item.wall += w
        if let identity { item.identities.insert(ObjectIdentifier(identity)) }
        data[key] = item
    }
    public static func reset() { data.removeAll(); phase = nil }
    public static func report() {
        phase = nil
        for key in data.keys.sorted() { if let item = data[key] {
            print("NAME \(key) calls=\(item.calls) wallNs=\(item.wall) cpuNs=\(item.cpu) distinctLinks=\(item.identities.count)")
        } }
    }
}
'''.replace("NAME",name)
def specialize_driver(text,kind,profile):
    p=re.compile(r'(?m)^([ \t]*)#if GIF_MIGRATED_DRIVER\n([\s\S]*?)^\1#else\n([\s\S]*?)^\1#endif\n')
    text,n=p.subn(lambda m:m[2] if kind!='base' else m[3],text)
    if n!=1: raise RuntimeError('migrated driver anchor not unique')
    p=re.compile(r'(?m)^([ \t]*)#if GIF_PROFILE_DRIVER\n([\s\S]*?)^\1#endif\n')
    text,n=p.subn(lambda m:m[2] if profile else '',text)
    if n!=5: raise RuntimeError(f'expected 5 profile anchors; found {n}')
    if 'GIF_MIGRATED_DRIVER' in text or 'GIF_PROFILE_DRIVER' in text: raise RuntimeError('specialization incomplete')
    return text

def install(root,kind,profile,minimal=False,specialize=False):
    package=root/'packages/AppWiring/Package.swift'
    old='[.package(name: "LoomAppKit", path: "../LoomAppKit"),'
    new='[.package(name: "PlatformIsolation", path: "../PlatformIsolation"), .package(name: "MediaDecodeXPC", path: "../MediaDecodeXPC"), .package(name: "LoomAppKit", path: "../LoomAppKit"),'
    edit(package,old,new)
    old='"AppWiring", .product(name: "AccountTestSupport", package: "TelegramContext"),'
    new='"AppWiring", .product(name: "IsolatedProcess", package: "PlatformIsolation"), .product(name: "MediaDecodeXPC", package: "MediaDecodeXPC"), .product(name: "AccountTestSupport", package: "TelegramContext"),'
    edit(package,old,new)
    if minimal:
        old='] + testDependencies),'
        new='] + testDependencies, sources: ["WiringHosts.swift", "GifDecodedPickerDriverTests.swift"]),'
        edit(package,old,new)
    driver=(HERE/'GifDecodedPickerDriverTests.swift').read_text()
    if specialize: driver=specialize_driver(driver,kind,profile)
    (root/'packages/AppWiring/Tests/AppWiringTests/GifDecodedPickerDriverTests.swift').write_text(driver)
    if not profile: return
    gif=root/'packages/TelegramMedia/Sources/GIFContainer'
    control=gif/('GIFContainerView.swift' if kind=='base' else 'GifPreviewPlaybackLayer.swift')
    playback=gif/'GifPreviewPlaybackLayer.swift'
    playback.write_text(playback.read_text()+'\n'+probe('GIFPauseProbe').replace('fileprivate ', ''))
    old='    public func setPlayable(_ playable: Bool) {\n'+('' if kind=='base' else '        isPlayable = playable\n')
    edit(control,old,old+'        let profile = GIFPauseProbe.begin()\n        defer { GIFPauseProbe.end(playable ? "resume.outer" : "pause.outer", profile, self) }\n')
    if kind=='base':
        buffer=gif/'GifPlayerBufferView.swift'
        old='                    if let displayLink = self.displayLink {\n'
        edit(buffer,old,'                    let clockProfile = GIFPauseProbe.begin()\n'+old)
        old='                    self.scheduleIdleRelease()\n'
        edit(buffer,old,'                    GIFPauseProbe.end("pause.clock", clockProfile, self)\n                    let releaseProfile = GIFPauseProbe.begin()\n'+old+'                    GIFPauseProbe.end("pause.release", releaseProfile, self)\n')
    else:
        old='            start?.cancel(); start = nil; clock?.invalidate(); clock = nil\n            playbackClock.pause()\n'
        edit(control,old,'            let clockProfile = GIFPauseProbe.begin()\n'+old+'            GIFPauseProbe.end("pause.clock", clockProfile, self)\n            let releaseProfile = GIFPauseProbe.begin()\n            defer { GIFPauseProbe.end("pause.release", releaseProfile, self) }\n')
    frames=root/'packages/Loom/Sources/LoomUI/Portable/ScreenFrames.swift'
    if frames.read_bytes()!=(HERE/'ScreenFrames.upstream.swift').read_bytes(): raise RuntimeError('Pinned Loom clock source changed; re-audit exact anchors')
    frames.write_text(frames.read_text()+'\n'+probe('GIFClockProbe'))
    old='            guard isPaused != oldValue else { return }\n'
    edit(frames,old,old+'            let profile = GIFClockProbe.begin()\n            defer { GIFClockProbe.end("link.pauseFlag", profile, self) }\n')
    old='        guard isValid else { return }\n'
    edit(frames,old,old+'        let profile = GIFClockProbe.begin()\n        defer { GIFClockProbe.end("link.invalidate", profile, self) }\n')
    old='        let link = LoomFrameLink(frames: self, maxFps: maxFps, paused: paused, tick: tick)\n'
    edit(frames,old,'        let profile = GIFClockProbe.begin()\n'+old+'        defer { GIFClockProbe.end("link.create", profile, link) }\n')
    for sig,name in [('    func refresh() {\n','refresh'),('    func deliver(now time: Double, period: Double) {\n','deliver')]:
        edit(frames,sig,sig+'        let profile = GIFClockProbe.begin()\n        defer { GIFClockProbe.end("'+name+'", profile) }\n')
    for fn in ('begin','commit'):
        old=f'        if batched {{ LoomLayerTransaction.{fn}() }}\n'
        edit(frames,old,f'        if batched {{\n            let profile = GIFClockProbe.begin()\n            LoomLayerTransaction.{fn}()\n            GIFClockProbe.end("layerTransaction.{fn}", profile)\n        }}\n')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('tree',type=pathlib.Path);p.add_argument('kind',choices=['base','v6','candidate']);p.add_argument('--profile',action='store_true');p.add_argument('--minimal',action='store_true');p.add_argument('--specialize',action='store_true');a=p.parse_args()
    install(a.tree,a.kind,a.profile,a.minimal,a.specialize)
    print("Staged diagnostic tree",a.tree,"kind",a.kind,"profile",a.profile)
