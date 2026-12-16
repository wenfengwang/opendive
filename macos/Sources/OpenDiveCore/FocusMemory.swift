/// Remembers the app the user was in before OpenDive took focus, so a session can hand focus back.
public struct FocusMemory: Sendable {
    private let ownProcess: Int32
    public private(set) var appToRestore: Int32?

    public init(ownProcess: Int32) {
        self.ownProcess = ownProcess
    }

    public mutating func activated(_ process: Int32) {
        guard process != ownProcess else { return }
        appToRestore = process
    }

    public mutating func terminated(_ process: Int32) {
        if appToRestore == process { appToRestore = nil }
    }
}
