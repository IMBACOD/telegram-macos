import PlatformServices
import Foundation
import CoreFoundation

public final class HTMLWidgetStore {
    public static let shared = HTMLWidgetStore()

    private let pruneLock = NSLock()
    private var values = HTMLWidgetValues()
    private var pruning = HTMLWidgetPruning()
    private let queue: DispatchQueue
    private var observers: [NSObjectProtocol] = []

    private convenience init() {
        self.init(queue: DispatchQueue(label: "HTMLBubbles.widgetStorage", qos: .utility))
    }

    public init(queue: DispatchQueue) {
        self.queue = queue
        observers.append(NotificationCenter.default.addObserver(forName: Platform.current.application.notification(.willTerminate), object: nil, queue: nil) { [weak self] _ in
            self?.flushAll()
        })
        for name in [Platform.current.application.notification(.willResignActive), Platform.current.application.notification(.didHide)] {
            observers.append(NotificationCenter.default.addObserver(forName: name, object: nil, queue: nil) { [weak self] _ in
                self?.queue.async {
                    self?.writePending()
                }
            })
        }
    }

    deinit {
        observers.forEach(NotificationCenter.default.removeObserver)
    }

    public static let maximumSize = HTMLWidgetFiles.maximumSize

    public func storage(for key: HTMLWidgetKey, decode: (Data) -> [String: String]) -> (local: [String: String], session: [String: String]) {
        queue.sync {
            let local = values.local(key, read: { HTMLWidgetFiles.data(atPath: $0).map(decode) ?? [:] })
            return (local, values.session(key))
        }
    }

    public func commitLocal(_ values: [String: String], for key: HTMLWidgetKey) {
        queue.sync {
            if self.values.setLocal(values, for: key) {
                queue.asyncAfter(deadline: .now() + HTMLWidgetValues.writeDelay) { [weak self] in
                    self?.writePending()
                }
            }
        }
    }

    public func commitSession(_ values: [String: String], for key: HTMLWidgetKey) {
        queue.sync { self.values.setSession(values, for: key) }
    }

    public func flush(_ key: HTMLWidgetKey) {
        queue.async {
            if let values = self.values.takePending(key) {
                HTMLWidgetFiles.write(values, key: key)
            }
        }
    }

    public func removeAll(basePath: String, peerId: Int64? = nil) {
        remove(peerId.map { .peer($0) } ?? .all, basePath: basePath)
    }

    public func removeMessages(_ messages: Set<HTMLWidgetMessage>, basePath: String) {
        remove(.messages(messages), basePath: basePath)
    }

    public func messages(basePath: String) -> [HTMLWidgetMessage] {
        HTMLWidgetFiles.messages(basePath: basePath)
    }

    private func remove(_ removal: HTMLWidgetRemoval, basePath: String) {
        queue.async {
            self.values.forget(removal, basePath: basePath)
            HTMLWidgetFiles.remove(removal, basePath: basePath)
        }
    }

    public func startPrune(basePath: String) -> Bool {
        pruneLock.lock()
        defer { pruneLock.unlock() }
        return pruning.start(basePath: basePath, now: CFAbsoluteTimeGetCurrent())
    }

    private func flushAll() {
        queue.sync {
            writePending()
        }
    }

    private func writePending() {
        for (key, values) in values.takePending() {
            HTMLWidgetFiles.write(values, key: key)
        }
    }
}
