import AppWiring
import FeatureNavigation
import GroupCallScreenUI
import InputTextView
import LoomUI
import PollResultsUI
import XCTest

final class PageWiringTests: XCTestCase {
    func testPollsGroupCallsAndFeaturesAreConnectedForEveryApp() {
        AppHooks.install { nil }
        XCTAssertNotNil(PollResultsHooks.shared.pollComposer)
        XCTAssertNil(PollResultsHooks.shared.agentRewrite)
        XCTAssertNotNil(GroupCallScreenUIHooks.shared.callRoom)
        XCTAssertNotNil(GroupCallScreenUIHooks.shared.settingsSession)
        XCTAssertNil(LoomRichInputControl.find(in: LoomHostView(frame: .zero), id: "message-input"))
        XCTAssertFalse(FeatureNavigationHooks.shared.hasFeatureModal(.previewSender, nil))
    }
}
