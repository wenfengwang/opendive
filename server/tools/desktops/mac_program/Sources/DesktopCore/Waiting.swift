import Foundation

/// Monotonic seconds. ScreenCaptureKit counts the times of its pictures in the same way.
public func now() -> Double {
    #if canImport(Darwin)
    return Double(clock_gettime_nsec_np(CLOCK_UPTIME_RAW)) / 1e9
    #else
    var time = timespec()
    clock_gettime(CLOCK_MONOTONIC, &time)
    return Double(time.tv_sec) + Double(time.tv_nsec) / 1e9
    #endif
}

final class Flag: @unchecked Sendable {
    private let condition = NSCondition()
    private var raised = false

    var isSet: Bool {
        condition.withLock { raised }
    }

    func set() {
        condition.withLock {
            raised = true
            condition.broadcast()
        }
    }

    /// Whether it was set before the time was over.
    func wait(_ seconds: Double) -> Bool {
        let end = Date(timeIntervalSinceNow: seconds)
        return condition.withLock {
            while !raised, condition.wait(until: end) {}
            return raised
        }
    }
}

final class Queue<Element>: @unchecked Sendable {
    private let condition = NSCondition()
    private var waiting: [Element] = []

    func put(_ element: Element) {
        condition.withLock {
            waiting.append(element)
            condition.signal()
        }
    }

    func take() -> Element {
        condition.withLock {
            while waiting.isEmpty { condition.wait() }
            return waiting.removeFirst()
        }
    }
}

func inBackground(_ work: @escaping @Sendable () -> Void) {
    let thread = Thread(block: work)
    thread.qualityOfService = .userInteractive
    thread.start()
}
