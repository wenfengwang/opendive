import ScreenCaptureKit
import Vision
import Testing
@testable import OpenDiveContext

@MainActor
private final class FakeWindow: WindowSource {
    var chooseCount = 0
    var stopCount = 0
    var notify: (@MainActor @Sendable (WindowEvent) -> Void)?

    func choose(_ notify: @escaping @MainActor @Sendable (WindowEvent) -> Void) {
        chooseCount += 1
        self.notify = notify
    }

    // Deliberately preserve the callback to simulate late OCR and picker events.
    func stop() { stopCount += 1 }
}

@Suite(.timeLimit(.minutes(1)))
@MainActor
struct WindowContextTests {
    @Test func noCaptureUntilChosenAndNoTextBeforeSelection() throws {
        let source = FakeWindow()
        let context = WindowContext(makeSource: { source })
        #expect(!context.isActive)
        #expect(context.phase == .idle)
        #expect(source.chooseCount == 0)
        context.choose()
        context.choose()
        #expect(source.chooseCount == 1)
        #expect(context.isActive)
        #expect(context.phase == .choosing)
        let send = try #require(source.notify)
        send(.text("too early"))
        #expect(context.text.isEmpty)
        send(.selected)
        #expect(context.phase == .observing)
        send(.text("Title\nOpen Skydive\n打开窗口"))
        #expect(context.matchingLines("skY") == ["Open Skydive"])
        #expect(context.matchingLines("窗口") == ["打开窗口"])
        send(.text("New frame"))
        #expect(context.matchingLines("") == ["New frame"])
        send(.text(""))
        #expect(context.text.isEmpty)
    }

    @Test func cancelAndStopInvalidatePendingSelectionAndLateText() throws {
        let source = FakeWindow()
        let context = WindowContext(makeSource: { source })
        context.choose()
        let old = try #require(source.notify)
        old(.cancelled)
        #expect(context.phase == .idle)
        context.choose()
        old(.selected)
        old(.text("stale"))
        #expect(context.phase == .choosing)
        #expect(context.text.isEmpty)
        let current = try #require(source.notify)
        current(.selected)
        current(.text("temporary"))
        context.stop()
        context.stop()
        current(.text("late"))
        #expect(source.stopCount == 2)
        #expect(context.phase == .idle)
        #expect(context.text.isEmpty)
        #expect(!context.isActive)
    }

    @Test func reselectionAndUnexpectedScopeChangesInvalidateEarlierFrames() throws {
        let source = FakeWindow()
        let context = WindowContext(makeSource: { source })
        context.choose()
        let old = try #require(source.notify)
        old(.selected)
        old(.text("one"))
        context.choose()
        #expect(context.text.isEmpty)
        let current = try #require(source.notify)
        current(.selected)
        current(.text("two"))
        old(.text("obsolete"))
        old(.failed)
        #expect(context.text == "two")
        current(.selected)
        #expect(!context.isActive)
        #expect(context.text.isEmpty)
        #expect(source.stopCount == 2)
    }

    @Test func revokedOrClosedWindowsClearTextAndRejectLateUpdates() throws {
        for event: WindowEvent in [.cancelled, .failed] {
            let source = FakeWindow()
            let context = WindowContext(makeSource: { source })
            context.choose()
            let send = try #require(source.notify)
            send(.selected)
            send(.text("test"))
            send(event)
            send(.text("late"))
            #expect(!context.isActive)
            #expect(context.text.isEmpty)
            #expect(source.stopCount == 1)
            if case .failed = event {
                #expect(context.phase != .idle)
            }
        }
    }

    @Test func teardownClosesOneActiveSource() {
        let source = FakeWindow()
        var context: WindowContext? = WindowContext(makeSource: { source })
        context?.choose()
        context = nil
        #expect(source.stopCount == 1)
    }

    @Test func scopeAllowsOneWindowOnly() {
        let options = WindowReader.pickerOptions()
        #expect(options.allowedPickerModes == [.singleWindow])
        #expect(!options.allowsChangingSelectedContent)
        #expect(WindowReader.accepts(style: .window, count: 1))
        #expect(!WindowReader.accepts(style: .window, count: 2))
        #expect(!WindowReader.accepts(style: .window, count: 0))
        #expect(!WindowReader.accepts(style: .display, count: 1))
        #expect(!WindowReader.accepts(style: .application, count: 1))
    }

    @Test func aBusyReaderKeepsOnlyTheNewestPendingFrame() async throws {
        let output = WindowFrames(inactive: {})
        for width in 1...5 {
            let surface = try #require(CGContext(
                data: nil, width: width, height: 1, bitsPerComponent: 8, bytesPerRow: 0,
                space: CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
            ))
            let image = try #require(surface.makeImage())
            output.frames.continuation.yield(image)
        }
        output.frames.continuation.finish()
        var widths: [Int] = []
        for await image in output.frames.stream { widths.append(image.width) }
        #expect(widths == [5])
    }

    @Test func recognitionUsesBilingualAccurateText() throws {
        let request = try WindowFrames.recognitionRequest()
        #expect(request.recognitionLanguages == ["zh-Hans", "en-US"])
        #expect(request.recognitionLevel == .accurate)
    }
}
