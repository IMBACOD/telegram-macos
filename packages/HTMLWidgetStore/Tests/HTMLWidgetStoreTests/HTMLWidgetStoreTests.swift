import Foundation
import HTMLWidgetStore
import XCTest

final class HTMLWidgetStoreTests: XCTestCase {
    private func key(_ base: String, peer: Int64, profile: Bool = false) -> HTMLWidgetKey {
        HTMLWidgetKey(basePath: base, accountPeerId: 100, message: HTMLWidgetMessage(peerId: peer, namespace: 0, id: 1), isProfile: profile)
    }

    private func decode(_ data: Data) -> [String: String] {
        (try? JSONSerialization.jsonObject(with: data)) as? [String: String] ?? [:]
    }

    func testPeerAndAccountClearForgetPendingAndSessionValues() throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let first = folder.appendingPathComponent("first")
        let second = folder.appendingPathComponent("second")
        for directory in [first, second] {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        }
        defer { try? FileManager.default.removeItem(at: folder) }

        let queue = DispatchQueue(label: "HTMLWidgetStoreTests.scope")
        let store = HTMLWidgetStore(queue: queue)
        let message = key(first.path, peer: 1)
        let profile = key(first.path, peer: 1, profile: true)
        let otherPeer = key(first.path, peer: 2)
        let otherAccount = key(second.path, peer: 1)
        for key in [message, profile, otherPeer, otherAccount] {
            store.commitLocal(["value": "persisted"], for: key)
            store.flush(key)
            store.commitSession(["value": "session"], for: key)
            store.commitLocal(["value": "pending"], for: key)
        }

        store.removeAll(basePath: first.path, peerId: 1)
        for key in [message, profile] {
            XCTAssertEqual(store.storage(for: key, decode: decode).local, [:])
            XCTAssertEqual(store.storage(for: key, decode: decode).session, [:])
            store.flush(key)
        }
        for key in [otherPeer, otherAccount] {
            XCTAssertEqual(store.storage(for: key, decode: decode).local, ["value": "pending"])
            XCTAssertEqual(store.storage(for: key, decode: decode).session, ["value": "session"])
            store.flush(key)
        }
        queue.sync {}
        XCTAssertFalse(FileManager.default.fileExists(atPath: first.appendingPathComponent("widget-storage/1_0_1.json").path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: first.appendingPathComponent("widget-storage/1_profile.json").path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: first.appendingPathComponent("widget-storage/2_0_1.json").path))

        store.removeAll(basePath: first.path)
        XCTAssertEqual(store.storage(for: otherPeer, decode: decode).local, [:])
        XCTAssertEqual(store.storage(for: otherPeer, decode: decode).session, [:])
        XCTAssertFalse(FileManager.default.fileExists(atPath: first.appendingPathComponent("widget-storage").path))
        XCTAssertEqual(store.storage(for: otherAccount, decode: decode).local, ["value": "pending"])
        XCTAssertTrue(FileManager.default.fileExists(atPath: second.appendingPathComponent("widget-storage/1_0_1.json").path))

        store.commitLocal(["value": "new"], for: message)
        store.flush(message)
        queue.sync {}
        let reloaded = HTMLWidgetStore(queue: DispatchQueue(label: "HTMLWidgetStoreTests.reload"))
        XCTAssertEqual(reloaded.storage(for: message, decode: decode).local, ["value": "new"])
        XCTAssertEqual(reloaded.storage(for: profile, decode: decode).local, [:])
    }
}
