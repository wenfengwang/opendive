import Foundation

/// Which of OpenDive's own windows the captured video includes. OpenDive is otherwise kept out of
/// the picture; the session bar and the overlay are shown so the model sees what the user sees.
public struct LiveCaptureWindowPlan: Equatable, Sendable {
    public let included: Set<UInt32>
    /// Wanted windows the window list does not know yet, usually because they are new.
    public let missing: Set<UInt32>

    public init(wanted windowNumbers: [Int], available: Set<UInt32>) {
        let wanted = Set(windowNumbers.filter { $0 > 0 && $0 <= Int(UInt32.max) }.map { UInt32($0) })
        included = wanted.intersection(available)
        missing = wanted.subtracting(available)
    }
}
