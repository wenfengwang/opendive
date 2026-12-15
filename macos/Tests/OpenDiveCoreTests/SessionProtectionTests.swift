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

    @Test func compoundDestructiveLabelsRequireACountdown() {
        for name in ["Move to Trash", "Empty Trash…", " EMPTY TRASH... ", "Move to Bin", "Empty Bin",
                     "永久删除", "永久删除…", "确认删除", "确认删除？", "Delete Permanently"] {
            #expect(SessionProtection.requiresCountdown(name), "\(name)")
        }
    }

    @Test func unrelatedTrashAndDeleteLabelsAreNotDestructiveCommands() {
        for name in ["Move to Trashcan", "Empty Trash Settings", "Show Empty Trash", "Empty Binder",
                     "永久删除设置", "确认删除前提醒", "未确认删除", "取消永久删除"] {
            #expect(!SessionProtection.requiresCountdown(name), "\(name)")
        }
    }

    @Test func meterBlendsSpeechAndPlaybackWithFiniteOutput() {
        #expect(SessionProtection.meter(input: -80, playback: nil) == 0)
        #expect(SessionProtection.meter(input: -100, playback: -6) == 1)
        #expect(SessionProtection.meter(input: -28, playback: -90) > 0.4)
        #expect(SessionProtection.meter(input: .nan, playback: nil) == 0)
    }

}
