#!/usr/bin/env python3
"""Stage optional *test-only* sample GIF seeding in disposable full Debug app checkout.
Do not submit this offline account patch in production PR. No build/file writes unless --apply.
"""
import argparse,hashlib,pathlib,re,subprocess
APP='c8edb40e29757a71c339bf0c886c33c1f6304e35'
PATH='packages/TelegramHelpers/Sources/TelegramHelpers/OfflineAccountSeed.swift'
BLOB='e1897d8c604a57ac84c74e4b1a738034a87b1e87'
def stage(source):
    def edit(old,new):
        nonlocal source
        if source.count(old)!=1: raise RuntimeError('seed anchor not unique')
        source=source.replace(old,new,1)
    old='    static func resource(_ item: Item) -> LocalFileMediaResource { LocalFileMediaResource(fileId: item.id) }'
    edit(old,'''    // Diagnostic-only local clips, only when offline sample specifically opts in.
    private static let diagnosticGifs = (0 ..< 9).map { Item(id: Int64(9_601 + $0), fixture: $0 % 2 == 0 ? "landscape.mp4" : "portrait.mp4") }
    private static var wantsDiagnosticGifs: Bool { ProcessInfo.processInfo.environment["TG_OFFLINE_SEED_GIFS"] == "1" }

'''+old)
    edit('        for item in items {\n            if let data = FileManager.default.contents(atPath: fixtures + "/" + item.fixture) {','        for item in items + (wantsDiagnosticGifs ? diagnosticGifs : []) {\n            if let data = FileManager.default.contents(atPath: fixtures + "/" + item.fixture) {')
    old='        add("Here is everything from the trip", media: [], tags: [], incoming: true)'
    edit(old,'''        if wantsDiagnosticGifs {
            let recent = diagnosticGifs.compactMap { item -> OrderedItemListEntry? in
                let length = size(item.fixture)
                guard length > 1_000 else { return nil }
                let landscape = item.fixture == "landscape.mp4"
                let clip = file(item, mimeType: "video/mp4", size: length, attributes: [.Animated, .ImageSize(size: PixelDimensions(width: landscape ? 320 : 240, height: landscape ? 240 : 320))])
                guard let entry = CodableEntry(RecentMediaItem(clip)) else { return nil }
                return OrderedItemListEntry(id: RecentMediaItemId(clip.fileId).rawValue, contents: entry)
            }
            if recent.count == diagnosticGifs.count {
                transaction.replaceOrderedItemListItems(collectionId: Namespaces.OrderedItemList.CloudRecentGifs, items: recent)
                NSLog("OfflineGIFSeed: nine local clips inserted")
            } else {
                NSLog("OfflineGIFSeed: fixtures missing or invalid; no partial seed")
            }
        }
'''+old)
    return source
def main():
    p=argparse.ArgumentParser();p.add_argument('tree',type=pathlib.Path);p.add_argument('--apply',action='store_true');a=p.parse_args()
    if subprocess.check_output(['git','-C',str(a.tree),'rev-parse','HEAD'],text=True).strip()!=APP: raise RuntimeError('wrong app pin')
    source=a.tree/PATH
    if subprocess.check_output(['git','hash-object',str(source)],text=True).strip()!=BLOB: raise RuntimeError('wrong source blob; refuse to modify')
    edited=stage(source.read_text())
    if a.apply: source.write_text(edited)
    print('OFFLINE_SEED_ANCHORS_OK'+(' APPLIED DIAGNOSTIC ONLY' if a.apply else ' dry run'))
if __name__=='__main__':main()
