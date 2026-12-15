import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Session controls")
struct SessionProtectionTests {
    @Test func tabOnlyAcceptsOneVisibleConfirmation() {
        var keys = ConfirmationKeys()
        #expect(keys.consumeTab(isDown: true, isRepeat: false) == false)
        keys.begin()
        #expect(keys.consumeTab(isDown: true, isRepeat: true) == false)
        #expect(keys.consumeTab(isDown: true, isRepeat: false) == true)
        #expect(keys.accepted)
        keys.end()
        #expect(keys.consumeTab(isDown: false, isRepeat: false) == true)
        #expect(keys.consumeTab(isDown: true, isRepeat: false) == false)
        keys.begin()
        #expect(!keys.accepted)
    }

    @Test func cancelledConfirmationsCannotLaterAccept() {
        var keys = ConfirmationKeys()
        keys.begin()
        keys.end()
        #expect(keys.consumeTab(isDown: true, isRepeat: false) == false)
        #expect(!keys.accepted)
    }

    @Test func recognisesSensitiveButtonLabelsWithoutMatchingOrdinaryNavigation() {
        for name in ["Send", "Send message", "Delete permanently", "BUY NOW", "Pay $50", "发送邮件", "确认付款", "发布"] {
            #expect(SessionProtection.requiresCountdown(name), "\(name)")
        }
        for name in ["Senders", "Save as draft", "Next", "Search", "", "Open Settings", "Postcode"] {
            #expect(!SessionProtection.requiresCountdown(name), "\(name)")
        }
    }

    @Test func rejectsCommandShortcutsAndEmbeddedReturns() {
        #expect(SessionProtection.isRestricted(.pressKeys(["cmd", "return"])))
        #expect(SessionProtection.isRestricted(.pressKeys(["cmd", "delete"])))
        #expect(SessionProtection.isRestricted(.pressKeys(["ctrl", "return"])))
        #expect(SessionProtection.isRestricted(.drag(fromX: 1, fromY: 2, toX: 1, toY: 2)))
        #expect(SessionProtection.isRestricted(.typeText("hello\nnext")))
        #expect(!SessionProtection.isRestricted(.typeText("OpenDive")))
        #expect(!SessionProtection.isRestricted(.pressKeys(["cmd", "l"])))
    }

    @Test func compoundDestructiveLabelsRequirePhysicalConfirmation() {
        for name in ["Move to Trash", "Empty Trash…", " EMPTY TRASH... ", "Move to Bin", "Empty Bin",
                     "永久删除", "永久删除…", "确认删除", "确认删除？"] {
            #expect(SessionProtection.requiresCountdown(name), "\(name)")
            let target = ApprovalTarget(x: 100, y: 90, label: name)
            for question in ["Trash it now?", "Delete this file?", "现在删除吗？", "移到废纸篓吗？"] {
                #expect(!target.matches(question), "\(name)")
            }
        }
        #expect(SessionProtection.requiresCountdown("Delete Permanently"))
        #expect(ApprovalTarget(x: 100, y: 90, label: "Delete Permanently").matches("Delete this file?"))
    }

    @Test func unrelatedTrashAndDeleteLabelsAreNotDestructiveCommands() {
        for name in ["Move to Trashcan", "Empty Trash Settings", "Show Empty Trash", "Empty Binder",
                     "永久删除设置", "确认删除前提醒", "未确认删除", "取消永久删除"] {
            #expect(!SessionProtection.requiresCountdown(name), "\(name)")
        }
    }

    @Test func restrictsShortcutsToNavigationAndEditing() {
        for keys in [["cmd", "shift", "d"], ["cmd", "d"], ["ctrl", "s"], ["option", "s"], ["f12"], ["cmd", "v"]] {
            #expect(SessionProtection.isRestricted(.pressKeys(keys)))
        }
        for keys in [["cmd", "f"], ["cmd", "l"], ["shift", "tab"], ["down"], ["escape"]] {
            #expect(!SessionProtection.isRestricted(.pressKeys(keys)))
        }
        for keys in [["delete"], ["forward_delete"], ["space"], ["x"]] {
            #expect(SessionProtection.requiresEditableFocus(.pressKeys(keys)))
        }
        #expect(SessionProtection.requiresEditableFocus(.typeText("abc")))
        #expect(!SessionProtection.requiresEditableFocus(.pressKeys(["cmd", "f"])))
    }

    @Test func approvalAppliesOnlyToTheButtonNamedAndPointedAt() {
        let button = ApprovalTarget(x: 100, y: 90, label: "Send message")
        #expect(button.matches("Send it to Anna now?"))
        #expect(button.matches("确认发送吗？"))
        #expect(!button.matches("Delete this file?"))
        #expect(!button.matches("Send or delete this?"))
        #expect(!button.matches("Do you want me to not send this?"))
        #expect(!button.matches("Send it now."))
        #expect(button != ApprovalTarget(x: 100, y: 91, label: "Send message"))
        #expect(button != ApprovalTarget(x: 100, y: 90, label: "Send to Bob"))
        #expect(!ApprovalTarget(x: 100, y: 90, label: "").matches("Send it now?"))
    }

    @Test func spokenApprovalIsSingleUseAndRequiresAPriorQuestion() {
        var authorization = SpokenApproval()
        #expect(authorization.answer("Yes", at: 1) == false)
        authorization.asked("Send it to Anna now?", at: 2)
        #expect(authorization.answer("Yes!", at: 4) == true)
        #expect(authorization.answer("yes", at: 5) == false)
        authorization.asked("Send it to Anna now?", at: 10)
        #expect(authorization.answer("yes, but wait", at: 11) == false)
        authorization.asked("确认发送吗？", at: 15)
        #expect(authorization.answer("可以。", at: 17) == true)
        authorization.asked("Are you there?", at: 18)
        #expect(authorization.answer("yes", at: 19) == false)
        authorization.asked("Delete this file?", at: 20)
        #expect(authorization.answer("yes", at: 85) == false)
        authorization.asked("Delete this file?", at: 90)
        #expect(authorization.answer("yes?", at: 92) == false)
    }

    @Test func meterBlendsSpeechAndPlaybackWithFiniteOutput() {
        #expect(SessionProtection.meter(input: -80, playback: nil) == 0)
        #expect(SessionProtection.meter(input: -100, playback: -6) == 1)
        #expect(SessionProtection.meter(input: -28, playback: -90) > 0.4)
        #expect(SessionProtection.meter(input: .nan, playback: nil) == 0)
    }

    @Test func timingLogContainsOnlyRelativeTimesAndEventNames() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: dir) }
        let log = try TimingLog(directory: dir, start: 100)
        log.record(.speechStarted, at: 100.5)
        log.record(.speechEnded, at: 102)
        log.record(.requestSent, at: 102.3)
        log.record(.firstText, at: 102.5)
        log.record(.playbackStarted, at: 103.125)
        log.record(.action, at: 103.5, action: .typeText("never save this"))
        log.record(.speechStarted, at: 104)
        log.finish(at: 106)
        log.record(.firstText, at: 107)
        let files = try FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil)
        #expect(files.count == 1)
        let url = try #require(files.first)
        let content = try String(contentsOf: url, encoding: .utf8)
        #expect(!content.contains("never save this"))
        let rows = try content.split(separator: "\n").map { try #require(JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any]) }
        #expect(rows.count == 8)
        #expect(rows[4]["ms"] as? Int == 3125)
        #expect(rows[4]["turn"] as? Int == 1)
        #expect(rows[5]["action"] as? String == "type")
        #expect(rows[6]["turn"] as? Int == 2)
        #expect(rows.last?["event"] as? String == "stopped")
        let permissions = try FileManager.default.attributesOfItem(atPath: url.path)[.posixPermissions] as? Int
        #expect(permissions == 0o600)
    }
}
