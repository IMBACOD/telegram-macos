// Temporary offline integration driver for actual Telegram GIF picker. Not a PR file.
// Fixture and new test code by IMBACOD follow-up; original AppWiring benchmark pattern by gistrec.
#if os(Linux)
import AppWiring
import ChatCore
import ChatModeTypes
import ChatUI
import EntertainmentUI
import Foundation
import FoundationUtils
@testable import InputDataUI
import IsolatedProcess
import LoomCore
import LoomNavigation
@_spi(LoomDesktop) import LoomUI
import LoomSignalBridge
import MediaDecodeXPC
import PlatformServices
import Postbox
import SwiftSignalKit
import TelegramContext
import TelegramCore
import TelegramMedia
import TelegramUtils
import XCTest

final class GifDecodedPickerDriverTests: WiringTestCase {
    private struct Failure: Error, CustomStringConvertible {
        let description: String
        init(_ text: String) { description = text }
    }

    private struct Fixture {
        let shape: String
        let width: Int
        let height: Int
        let bytes: Data
    }

    private final class FlightSpy: ChatSendFlight {
        var requests: [(MediaId, ChatMediaSendFlightSource?)] = []
        func launch(from view: LoomPlatformView, _ layer: LoomHostLayer?, mediaId: MediaId) {
            requests.append((mediaId, ChatMediaSendFlightSource(view: view, rect: view.bounds, sourceLayer: layer, capture: nil)))
        }
        func launch(from view: LoomPlatformView, _ rect: CGRect, _ layer: LoomHostLayer?, picture: LoomPixelImage?, mediaId: MediaId) {
            #if GIF_MIGRATED_DRIVER
            requests.append((mediaId, ChatMediaSendFlightSource(view: view, rect: rect, sourceLayer: layer, picture: picture, capture: nil)))
            #else
            XCTFail("stock build called migrated signature")
            #endif
        }
        func launch(from view: LoomView, rect: CGRect) {
            XCTFail("GIF should use media-ID flight")
        }
    }

    private struct Rig {
        let page: LoomScreenController
        let view: LoomView
        let chat: ChatInteraction
        let interactions: EntertainmentInteractions
        let flight: FlightSpy
        let gifs: [(Fixture, TelegramMediaFile)]
        let sent: Sent
    }
    private final class Sent { var requests: [(MediaId, Bool, Bool)] = [] }

    private func directory(_ key: String) throws -> URL {
        let value = try XCTUnwrap(ProcessInfo.processInfo.environment[key], "Missing " + key)
        return URL(fileURLWithPath: value, isDirectory: true)
    }
    private func fixture(_ shape: String, _ width: Int, _ height: Int) throws -> Fixture {
        let bytes = try Data(contentsOf: directory("GIF_FIXTURE_DIR").appendingPathComponent(shape + ".mp4"))
        guard bytes.count > 1_000 else { throw Failure("Not an MP4 fixture") }
        return Fixture(shape: shape, width: width, height: height, bytes: bytes)
    }
    private func until(_ name: String, seconds: TimeInterval = 12, _ test: () -> Bool) throws {
        let limit = Date(timeIntervalSinceNow: seconds)
        while Date() < limit {
            if test() { return }
            RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.01))
        }
        guard test() else { throw Failure(name) }
    }
    private func turn(_ seconds: TimeInterval) {
        let limit = Date(timeIntervalSinceNow: seconds)
        repeat { RunLoop.main.run(until: limit) } while Date() < limit
    }
    private func open(count: Int) throws -> Rig {
        let helpers = ProcessIsolatedBackend(directory: try directory("GIF_TEST_HELPER_DIR"))
        guard helpers.has(.mediaDecode), helpers.has(.mediaDecodeStandby) else { throw Failure("Real decoder helper executables absent") }
        // WiringTestCase's default HeadlessIsolatedHelpers has no decoder service.
        Platform.install(Platform.headless(isolatedHelpers: helpers, pasteboard: pasteboard, filePanels: panels))
        let context = try account(), chat = ChatInteraction(chatLocation: .peer(context.peerId), context: context)
        let picker = StickersPanelChat(), interactions = EntertainmentInteractions(.gifs, peerId: context.peerId)
        let flight = FlightSpy(), sent = Sent()
        chat.sendFlight = flight
        interactions.sendGIF = { file, silent, schedule in sent.requests.append((file.fileId, silent, schedule)) }
        let fixtures = [try fixture("landscape", 320, 240), try fixture("portrait", 240, 320)]
        let box = context.account.postbox.mediaBox
        let gifs: [(Fixture, TelegramMediaFile)] = try (0 ..< count).map { index in
            let f = fixtures[index % 2], id = Int64(7 + index), resource = LocalFileMediaResource(fileId: id)
            box.storeResourceData(resource.id, data: f.bytes, synchronous: true)
            let path = try XCTUnwrap(box.completedResourcePath(resource), "MediaBox didn't store complete resource")
            XCTAssertEqual(try Data(contentsOf: URL(fileURLWithPath: path)), f.bytes, "fixture bytes changed")
            return (f, TelegramMediaFile(fileId: MediaId(namespace: 1, id: id), partialReference: nil, resource: resource, previewRepresentations: [], videoThumbnails: [], immediateThumbnailData: nil, mimeType: "video/mp4", size: Int64(f.bytes.count), attributes: [.Animated, .ImageSize(size: PixelDimensions(width: Int32(f.width), height: Int32(f.height)))], alternativeRepresentations: []))
        }
        let entries = try gifs.map { _, file in OrderedItemListEntry(id: RecentMediaItemId(file.fileId).rawValue, contents: try XCTUnwrap(CodableEntry(RecentMediaItem(file)))) }
        _ = context.account.postbox.transaction { $0.replaceOrderedItemListItems(collectionId: Namespaces.OrderedItemList.CloudRecentGifs, items: entries) }.start()
        picker.update(interactions: interactions, chatInteraction: chat)
        AppData.install(libraries, backend: AppData.backend { nil })
        let page = try XCTUnwrap(LoomScreens.controller("entertainment.gifs", context: context, native: ["chat": picker, "releaseDelay": 12.0]) as? LoomScreenController)
        page.libraries = page.libraries.map(libraries.merged) ?? libraries
        page.loadViewIfNeeded(CGRect(x: 0, y: 0, width: 350, height: 350))
        window.makeKeyAndOrderFront(nil)
        window.root.addSubview(page.view)
        page.handle("hostWillAppear")
        page.handle("willAppear")
        try until("No recent GIFs") { ![Value.null, ["items": []]].contains(page.slotValue("saved") ?? .null) }
        page.handle("appear")
        let view = try XCTUnwrap(page.loomView)
        return Rig(page: page, view: view, chat: chat, interactions: interactions, flight: flight, gifs: gifs, sent: sent)
    }
    // Same view/layer traversal used in gistrec's actual AppWiring driver, but require actual pixels.
    private func videoLayers(_ root: LoomHostView) -> [ObjectIdentifier: SimpleLayer] {
        var shown: [ObjectIdentifier: SimpleLayer] = [:]
        func visit(_ layer: SimpleLayer) {
            if layer is LoomVideoLayer { shown[ObjectIdentifier(layer)] = layer }
            layer.sublayers?.forEach(visit)
        }
        func walk(_ view: LoomHostView) {
            for child in view.subviews {
                if let host = child as? LoomLayerView { visit(host.hosted) }
                else if let layer = child.layer { visit(layer) }
                walk(child)
            }
        }
        walk(root)
        return shown
    }
    private func decoded(_ root: LoomHostView) -> [ObjectIdentifier: LoomPixelImage] {
        var shown: [ObjectIdentifier: LoomPixelImage] = [:]
        for (key, layer) in videoLayers(root) {
            // Normal (not thumbnail) decoder returns AVFrame width/height. Clips have no rotation.
            if let image = layer.contents as? LoomPixelImage,
               (image.width == 320 && image.height == 240) || (image.width == 240 && image.height == 320),
               !image.pixels.isEmpty {
                let pixels = image.pixels
                if pixels.count >= image.width * image.height * 4 && Set(stride(from: 0, to: pixels.count, by: 97).map { pixels[$0] }).count > 12 {
                    shown[key] = image
                }
            }
        }
        return shown
    }
    private func requireDecoded(_ rig: Rig, count: Int) throws {
        try until("Expected \(count) real video pictures, not mounted empty layers", seconds: 20) { self.decoded(rig.view).count >= count }
        let before = decoded(rig.view).mapValues { Data($0.pixels) }
        try until("Decoded video never advanced", seconds: 5) {
            let after = self.decoded(rig.view)
            return before.contains { key, bytes in after[key].map { Data($0.pixels) != bytes } ?? false }
        }
    }
    private func id(_ file: TelegramMediaFile) -> String { "\(file.fileId.namespace)_\(file.fileId.id)" }
    private func rect(_ rig: Rig, _ file: TelegramMediaFile) throws -> CGRect {
        let element = try XCTUnwrap(rig.view.element(id: id(file)), "Missing GIF element")
        let rect = rig.view.rect(of: element)
        guard rect.width > 0, rect.height > 0 else { throw Failure("Empty GIF rect") }
        return rect
    }
    private func dump(_ rig: Rig, stage: String, to folder: URL, records: inout [[String: Any]]) throws {
        for (f,file) in rig.gifs {
            let area = try rect(rig,file)
            let image = try XCTUnwrap(rig.view.snapshotPicture(in: area), "No actual cell raster")
            guard image.width >= 5, image.height >= 5, image.bytesPerRow >= image.width * 4,
                  image.pixels.count == image.bytesPerRow * image.height else { throw Failure("Malformed snapshot bytes") }
            let name = f.shape + "-" + stage + ".bgra"
            try Data(image.pixels).write(to: folder.appendingPathComponent(name))
            records.append(["shape": f.shape, "stage": stage, "raw": name, "width": image.width, "height": image.height,
                            "bytesPerRow": image.bytesPerRow, "cellWidth": Double(area.width), "cellHeight": Double(area.height), "sourceSize": [f.width, f.height]])
        }
    }
    private func resize(_ rig: Rig, width: CGFloat) throws {
        let file = rig.gifs[0].1, previous = try rect(rig,file)
        rig.page.view.frame = CGRect(x: 0, y: 0, width: width, height: 350)
        try until("GIF width did not change after real host resize", seconds: 3) {
            guard let changed = try? self.rect(rig,file) else { return false }
            return abs(changed.width - previous.width) > 1
        }
        turn(0.15)
    }
    func testDecodedResizeReopenAndFlightSource() throws {
        let folder = try directory("GIF_CAPTURE_DIR")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let rig = try open(count: 2)
        defer { rig.page.view.removeFromSuperview(); window.isMiniaturized = false }
        try requireDecoded(rig,count:2)
        var records: [[String: Any]] = []
        try dump(rig,stage:"playing",to:folder,records:&records)
        let pauseStart = DispatchTime.now().uptimeNanoseconds
        window.isMiniaturized = true
        // Allow already queued ticks to settle, then require a held frame.
        turn(0.30)
        let held = decoded(rig.view).mapValues { Data($0.pixels) }
        guard held.count >= 2 else { throw Failure("Pause lost the decoded frames immediately") }
        turn(0.16)
        XCTAssertEqual(held, decoded(rig.view).mapValues { Data($0.pixels) }, "Paused video still advances")
        func requireHold(_ stage: String) throws {
            let elapsed = Double(DispatchTime.now().uptimeNanoseconds - pauseStart) / 1e9
            guard elapsed < 4.5 else { throw Failure("Host was too slow to inspect held frame before five-second decoder release: " + stage) }
            guard decoded(rig.view).mapValues({ Data($0.pixels) }) == held else { throw Failure("Held frame changed or disappeared during paused resize: " + stage) }
        }
        try requireHold("paused")
        try dump(rig,stage:"paused",to:folder,records:&records)
        try resize(rig,width:270)
        try requireHold("narrow")
        try dump(rig,stage:"narrow",to:folder,records:&records)
        try resize(rig,width:430)
        try requireHold("wide")
        try dump(rig,stage:"wide",to:folder,records:&records)
        try until("Paused decoder/layer not released",seconds:7) { self.videoLayers(rig.view).isEmpty }
        let releasedAfter = Double(DispatchTime.now().uptimeNanoseconds - pauseStart) / 1e9
        guard releasedAfter >= 4.7 && releasedAfter <= 7.5 else { throw Failure("Decoder idle-release interval was not approximately five seconds: \(releasedAfter)") }
        print("GIF_DECODER_IDLE_RELEASE_SECONDS \(releasedAfter)")
        // Let thumbnail request for new width settle. Actual raster still must contain marker.
        turn(0.25)
        try dump(rig,stage:"released",to:folder,records:&records)
        window.isMiniaturized = false
        rig.page.handle("hostWillAppear") // cancel any hidden-host data timer before the separate close test
        let closeStart = DispatchTime.now().uptimeNanoseconds
        rig.page.handle("willDisappear")
        rig.page.handle("hostWillDisappear")
        rig.page.view.removeFromSuperview()
        try until("Panel didn't release its media after close",seconds:15) { rig.page.slotValue("live") == false }
        let dataReleasedAfter = Double(DispatchTime.now().uptimeNanoseconds - closeStart) / 1e9
        guard dataReleasedAfter >= 11.7 else { throw Failure("Fixture data lifecycle released before configured twelve seconds") }
        print("GIF_PANEL_DATA_RELEASE_SECONDS \(dataReleasedAfter)")
        window.root.addSubview(rig.page.view)
        rig.page.handle("hostWillAppear")
        rig.page.handle("willAppear")
        rig.page.handle("appear")
        try requireDecoded(rig,count:2)
        try dump(rig,stage:"reopened",to:folder,records:&records)
        let file = rig.gifs[0].1, mediaID = file.fileId
        rig.page.handle("send", [.string(id(file)), true, true])
        XCTAssertEqual(rig.sent.requests.last?.0,mediaID)
        XCTAssertEqual(rig.sent.requests.last?.1,true)
        XCTAssertEqual(rig.sent.requests.last?.2,true)
        XCTAssertTrue(rig.flight.requests.isEmpty,"Scheduled GIF launched animation")
        // A send may hide the page; reconnect the same screen before ordinary send if needed.
        if rig.page.view.superview == nil { window.root.addSubview(rig.page.view); rig.page.handle("hostWillAppear"); rig.page.handle("willAppear"); rig.page.handle("appear") }
        try requireDecoded(rig,count:2)
        rig.page.handle("send", [.string(id(file)), false, false])
        XCTAssertEqual(rig.sent.requests.count,2)
        XCTAssertEqual(rig.sent.requests.last?.0,mediaID)
        XCTAssertEqual(rig.sent.requests.last?.2,false)
        XCTAssertEqual(rig.flight.requests.count,1)
        XCTAssertEqual(rig.flight.requests.first?.0,mediaID)
        let source = try XCTUnwrap(rig.flight.requests.first?.1,"Flight source not constructed")
        XCTAssertGreaterThan(source.rect.width,0)
        XCTAssertGreaterThan(source.rect.height,0)
        XCTAssertNotNil(source.sourceLayer)
        let picture = try XCTUnwrap(source.snapshot,"Actual flight snapshot absent")
        XCTAssertGreaterThan(picture.width,0)
        XCTAssertGreaterThan(picture.height,0)
        try Data(picture.pixels).write(to: folder.appendingPathComponent("flight.bgra"))
        let flight: [String: Any] = ["mediaID":id(file),"width":picture.width,"height":picture.height,"bytesPerRow":picture.bytesPerRow,
                                    "rect":[Double(source.rect.minX),Double(source.rect.minY),Double(source.rect.width),Double(source.rect.height)]]
        try JSONSerialization.data(withJSONObject: flight,options:[.prettyPrinted,.sortedKeys]).write(to:folder.appendingPathComponent("flight.json"))
        try JSONSerialization.data(withJSONObject: records,options:[.prettyPrinted,.sortedKeys]).write(to:folder.appendingPathComponent("manifest.json"))
        print("GIF_ACTUAL_PIXELS_AND_FLIGHT_SOURCE_DONE")
    }

    private func cpu(_ clock: clockid_t) -> UInt64 {
        var t = timespec()
        clock_gettime(clock,&t)
        return UInt64(t.tv_sec)*1_000_000_000+UInt64(t.tv_nsec)
    }
    func testRealDecodedPauseTimings() throws {
        let rig = try open(count:9)
        defer { rig.page.view.removeFromSuperview(); window.isMiniaturized = false }
        try requireDecoded(rig,count:9)
        func measure(_ step: String,_ round:Int,_ wait:Double,_ act:()->Void) {
            let t0=DispatchTime.now().uptimeNanoseconds, c0=cpu(CLOCK_THREAD_CPUTIME_ID), p0=cpu(CLOCK_PROCESS_CPUTIME_ID)
            #if GIF_PROFILE_DRIVER
            GIFPauseProbe.phase=step+".call"; GIFClockProbe.phase=step+".call"
            #endif
            act()
            #if GIF_PROFILE_DRIVER
            GIFPauseProbe.phase=step+".drain"; GIFClockProbe.phase=step+".drain"
            #endif
            let t1=DispatchTime.now().uptimeNanoseconds,c1=cpu(CLOCK_THREAD_CPUTIME_ID)
            turn(wait)
            let t2=DispatchTime.now().uptimeNanoseconds,c2=cpu(CLOCK_THREAD_CPUTIME_ID),p2=cpu(CLOCK_PROCESS_CPUTIME_ID)
            #if GIF_PROFILE_DRIVER
            GIFPauseProbe.phase=nil; GIFClockProbe.phase=nil
            #endif
            print("REAL_GIF_STEP \(step) round=\(round) wallCallNs=\(t1-t0) mainCallNs=\(c1-c0) wallDrainNs=\(t2-t0) mainDrainNs=\(c2-c0) processDrainNs=\(p2-p0)")
        }
        #if GIF_PROFILE_DRIVER
        GIFPauseProbe.reset()
        GIFClockProbe.reset()
        #endif
        // No picture reads, assertions or output raster extraction inside measured interval.
        for round in 0..<12 {
            guard decoded(rig.view).count >= 9 else { throw Failure("Not nine real decoded GIFs before pause") }
            measure("pause",round,0.02) { window.isMiniaturized=true }
            measure("resume",round,0.07) { window.isMiniaturized=false }
            try requireDecoded(rig,count:9)
        }
        #if GIF_PROFILE_DRIVER
        GIFPauseProbe.report()
        GIFClockProbe.report()
        #endif
        print("GIF_REAL_PAUSE_DONE")
    }
}
#endif
