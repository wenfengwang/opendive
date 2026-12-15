import AppKit
import CoreGraphics
import OpenDiveCore
import os

/// Watches the physical mouse and keyboard. The moment the user touches either, they are in
/// control and OpenDive's hands stop; control comes back after 1.5 s without input.
///
/// An event tap on its own thread sees input within a millisecond or two. When the
/// tap is not allowed (no Input Monitoring or Accessibility permission) or stops working, it
/// falls back to AppKit global event monitors. OpenDive's own events carry
/// `SyntheticInput.sourceUserData` and are ignored.
final class TakeoverMonitor: TakeoverState, @unchecked Sendable {
    enum Mode: Equatable {
        case eventTap
        case eventMonitor
        case off
    }

    /// Main queue. The user just took the mouse or keyboard.
    var onTakeover: ((TimeInterval, TimeInterval?) -> Void)?
    /// Main queue. The user has been quiet for `TakeoverTracker.quietPeriod`.
    var onRelease: (() -> Void)?

    private static let log = Logger(subsystem: "ai.opendive.mac", category: "takeover")
    private static let healthInterval: DispatchTimeInterval = .seconds(2)
    private static let releaseCheckInterval: DispatchTimeInterval = .milliseconds(100)

    private let lock = NSLock()
    private var tracker = TakeoverTracker()
    private var heldInput: HeldInput<PreparedInput>?
    private var confirmation = ConfirmationKeys()

    func beginConfirmation() { lock.withLock { confirmation.begin() } }
    func endConfirmation() { lock.withLock { confirmation.end() } }
    var acceptedEarly: Bool { lock.withLock { confirmation.accepted } }
    private var tap: CFMachPort?
    private var tapSource: CFRunLoopSource?
    private var tapRunLoop: CFRunLoop?
    private var tapStopped = true
    private var retainedSelf: Unmanaged<TakeoverMonitor>?

    /// Timers run on `queue`.
    private let queue = DispatchQueue(label: "ai.opendive.takeover", qos: .userInteractive)
    private var releaseTimer: DispatchSourceTimer?
    private var healthTimer: DispatchSourceTimer?

    /// Main thread only.
    private var monitors: [Any] = []
    private(set) var mode: Mode = .off

    init() {}

    var userIsInControl: Bool {
        lock.withLock { tracker.userIsInControl }
    }

    /// Register before the first down. Never hold the tap's lock while posting events
    /// or draining a gesture, as posting may itself reach the event tap.
    @MainActor
    func withHeldInput(_ action: (HeldInput<PreparedInput>) async throws -> Void) async throws {
        let held = HeldInput<PreparedInput>(interrupted: { [weak self] in self?.userIsInControl ?? true }) { $0.post() }
        try lock.withLock {
            guard heldInput == nil, !tracker.userIsInControl else { throw HeldInput<PreparedInput>.Interrupted() }
            heldInput = held
        }
        defer { lock.withLock { if heldInput === held { heldInput = nil } } }
        try await held.run(action)
    }

    /// Starts watching. Safe to call again; it restarts.
    @MainActor
    @discardableResult
    func start() -> Mode {
        stop()
        if startEventTap() {
            mode = .eventTap
            startHealthChecks()
        } else {
            startEventMonitors()
            mode = .eventMonitor
            Self.log.notice("Event tap unavailable; using AppKit event monitors")
        }
        return mode
    }

    /// Stops watching and gives control back without calling `onRelease`.
    @MainActor
    func stop() {
        let held = lock.withLock {
            defer { heldInput = nil }
            return heldInput
        }
        held?.finish()
        stopEventTap()
        for monitor in monitors { NSEvent.removeMonitor(monitor) }
        monitors.removeAll()
        queue.sync {
            healthTimer?.cancel()
            healthTimer = nil
            releaseTimer?.cancel()
            releaseTimer = nil
        }
        lock.withLock { tracker.reset(); confirmation = ConfirmationKeys() }
        mode = .off
    }

    // MARK: Input

    private func physicalInput() {
        let now = ProcessInfo.processInfo.systemUptime
        let (tookOver, held) = lock.withLock { (tracker.physicalInput(at: now), heldInput) }
        guard tookOver else { return }
        queue.async {
            let releasedAt = held?.finish(since: now)
            DispatchQueue.main.async { self.onTakeover?(now, releasedAt) }
            Self.log.info("User took control")
            self.startReleaseTimer()
        }
    }

    private func isPhysical(_ event: CGEvent) -> Bool {
        SyntheticInput.isPhysical(
            sourceUserData: event.getIntegerValueField(.eventSourceUserData),
            sourceProcessID: event.getIntegerValueField(.eventSourceUnixProcessID),
            ownProcessID: Int64(getpid())
        )
    }

    /// On `queue`.
    private func startReleaseTimer() {
        releaseTimer?.cancel()
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + Self.releaseCheckInterval, repeating: Self.releaseCheckInterval)
        timer.setEventHandler { [weak self] in self?.checkRelease() }
        releaseTimer = timer
        timer.resume()
    }

    /// On `queue`.
    private func checkRelease() {
        let now = ProcessInfo.processInfo.systemUptime
        let released = lock.withLock { tracker.check(at: now) }
        let stillInControl = lock.withLock { tracker.userIsInControl }
        if released {
            Self.log.info("Control returned to OpenDive")
            DispatchQueue.main.async { self.onRelease?() }
        }
        if !stillInControl {
            releaseTimer?.cancel()
            releaseTimer = nil
        }
    }

    // MARK: Event tap

    private static let eventMask: CGEventMask = {
        let types: [CGEventType] = [
            .mouseMoved, .leftMouseDown, .leftMouseUp, .rightMouseDown, .rightMouseUp,
            .otherMouseDown, .otherMouseUp, .leftMouseDragged, .rightMouseDragged, .otherMouseDragged,
            .scrollWheel, .keyDown, .keyUp, .flagsChanged,
        ]
        return types.reduce(CGEventMask(0)) { $0 | (CGEventMask(1) << $1.rawValue) }
    }()

    @MainActor
    private func startEventTap() -> Bool {
        let retained = Unmanaged.passRetained(self)
        let callback: CGEventTapCallBack = { _, type, event, refcon in
            if let refcon {
                let monitor = Unmanaged<TakeoverMonitor>.fromOpaque(refcon).takeUnretainedValue()
                if monitor.consumeConfirmationKey(type, event) { return nil }
                monitor.handleTap(type, event)
            }
            return Unmanaged.passUnretained(event)
        }
        guard let port = CGEvent.tapCreate(
            tap: .cgSessionEventTap,
            place: .headInsertEventTap,
            options: .defaultTap,
            eventsOfInterest: Self.eventMask,
            callback: callback,
            userInfo: retained.toOpaque()
        ), let source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, port, 0) else {
            retained.release()
            return false
        }
        lock.withLock {
            tap = port
            tapSource = source
            tapStopped = false
            retainedSelf = retained
        }

        let thread = Thread { [self] in
            let runLoop = CFRunLoopGetCurrent()
            let started = lock.withLock { () -> (CFMachPort, CFRunLoopSource)? in
                guard !tapStopped, let tap, let tapSource else { return nil }
                tapRunLoop = runLoop
                return (tap, tapSource)
            }
            guard let (port, source) = started else { return }
            CFRunLoopAddSource(runLoop, source, .commonModes)
            CGEvent.tapEnable(tap: port, enable: true)
            CFRunLoopRun()
        }
        thread.name = "OpenDive takeover tap"
        thread.qualityOfService = .userInteractive
        thread.start()
        return true
    }

    private func consumeConfirmationKey(_ type: CGEventType, _ event: CGEvent) -> Bool {
        guard type == .keyDown || type == .keyUp, event.getIntegerValueField(.keyboardEventKeycode) == 48,
              isPhysical(event) else { return false }
        if type == .keyDown && !event.flags.intersection([.maskCommand, .maskControl, .maskAlternate, .maskShift]).isEmpty {
            return false
        }
        return lock.withLock {
            confirmation.consumeTab(isDown: type == .keyDown, isRepeat: event.getIntegerValueField(.keyboardEventAutorepeat) != 0)
        }
    }

    private func handleTap(_ type: CGEventType, _ event: CGEvent) {
        switch type {
        case .tapDisabledByTimeout, .tapDisabledByUserInput:
            if let tap = lock.withLock({ tap }) {
                Self.log.notice("Event tap was disabled by the system; re-enabling")
                CGEvent.tapEnable(tap: tap, enable: true)
            }
        default:
            if isPhysical(event) { physicalInput() }
        }
    }

    @MainActor
    private func stopEventTap() {
        let (port, runLoop, retained) = lock.withLock { () -> (CFMachPort?, CFRunLoop?, Unmanaged<TakeoverMonitor>?) in
            defer {
                tap = nil
                tapSource = nil
                tapRunLoop = nil
                retainedSelf = nil
                tapStopped = true
            }
            return (tap, tapRunLoop, retainedSelf)
        }
        if let port {
            CGEvent.tapEnable(tap: port, enable: false)
            CFMachPortInvalidate(port)
        }
        if let runLoop { CFRunLoopStop(runLoop) }
        retained?.release()
    }

    /// A revoked permission silently kills the tap; switch to event monitors when that happens.
    @MainActor
    private func startHealthChecks() {
        queue.sync {
            let timer = DispatchSource.makeTimerSource(queue: queue)
            timer.schedule(deadline: .now() + Self.healthInterval, repeating: Self.healthInterval)
            timer.setEventHandler { [weak self] in self?.checkTapHealth() }
            healthTimer = timer
            timer.resume()
        }
    }

    /// On `queue`.
    private func checkTapHealth() {
        guard let port = lock.withLock({ tap }) else { return }
        if CGEvent.tapIsEnabled(tap: port) { return }
        CGEvent.tapEnable(tap: port, enable: true)
        if CGEvent.tapIsEnabled(tap: port) && CFMachPortIsValid(port) { return }
        healthTimer?.cancel()
        healthTimer = nil
        Self.log.error("Event tap stopped working; falling back to AppKit event monitors")
        DispatchQueue.main.async {
            MainActor.assumeIsolated {
                guard self.mode == .eventTap else { return }
                self.stopEventTap()
                self.startEventMonitors()
                self.mode = .eventMonitor
            }
        }
    }

    // MARK: AppKit fallback

    @MainActor
    private func startEventMonitors() {
        let mask: NSEvent.EventTypeMask = [
            .mouseMoved, .leftMouseDown, .leftMouseUp, .rightMouseDown, .rightMouseUp,
            .otherMouseDown, .otherMouseUp, .leftMouseDragged, .rightMouseDragged, .otherMouseDragged,
            .scrollWheel, .keyDown, .keyUp, .flagsChanged,
        ]
        let handle: (NSEvent) -> Void = { [weak self] event in
            guard let self else { return }
            if let cgEvent = event.cgEvent, !self.isPhysical(cgEvent) { return }
            self.physicalInput()
        }
        if let global = NSEvent.addGlobalMonitorForEvents(matching: mask, handler: handle) {
            monitors.append(global)
        }
        // Global monitors miss events aimed at OpenDive's own windows.
        if let local = NSEvent.addLocalMonitorForEvents(matching: mask, handler: { event in
            handle(event)
            return event
        }) {
            monitors.append(local)
        }
    }
}
