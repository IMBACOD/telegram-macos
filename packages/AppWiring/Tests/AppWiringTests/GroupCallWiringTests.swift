import AppWiring
import GroupCallScreenUI
import InputTextView
import LoomUI
import SwiftSignalKit
import XCTest

final class GroupCallWiringTests: XCTestCase {
    func testConfigureGroupCallScreenUIHooksWiresPortableClosures() {
        var hooks = GroupCallScreenUIHooks(
            forceUpdateStatusBarIconByDockTile: { _ in },
            getCrossAccountGroupCall: { _ in nil },
            updateCurrentGroupCallValue: { _, _ in },
            showGroupCall: { _, _ in },
            groupCallContext: { _ in .single(nil) }
        )
        XCTAssertNil(hooks.callRoom)
        XCTAssertNil(hooks.settingsSession)

        configureGroupCallScreenUIHooks(&hooks)
        XCTAssertNotNil(hooks.callRoom)
        XCTAssertNotNil(hooks.settingsSession)
        XCTAssertNil(LoomRichInputControl.find(in: LoomHostView(frame: .zero), id: "message-input"))
    }
}
