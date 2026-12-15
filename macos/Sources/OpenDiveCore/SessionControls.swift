public enum SessionMenuAction: Sendable {
    case start, cancelPreparation, stop, reopen
}

public extension Phase {
    func menuAction(hasRunner: Bool) -> SessionMenuAction? {
        switch self {
        case .window: hasRunner ? .cancelPreparation : .start
        case .toBar, .bar: .stop
        case .toWindow: nil
        case .hidden: .reopen
        }
    }

    func shouldYieldAfterSettings(isActive: Bool, hasKeyWindow: Bool) -> Bool {
        self == .bar && isActive && !hasKeyWindow
    }
}
