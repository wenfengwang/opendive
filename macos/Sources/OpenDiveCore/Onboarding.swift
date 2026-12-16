import Foundation

public enum OnboardingStep: String, CaseIterable, Sendable {
    case welcome, account, permissions, tryIt, done

    private var index: Int { Self.allCases.firstIndex(of: self)! }

    public var next: OnboardingStep? {
        index + 1 < Self.allCases.count ? Self.allCases[index + 1] : nil
    }

    public var previous: OnboardingStep? {
        index > 0 ? Self.allCases[index - 1] : nil
    }

    public var isSkippable: Bool { self == .tryIt }

    public func canContinue(_ checks: OnboardingChecks) -> Bool {
        switch self {
        case .account: checks.signedIn
        case .permissions: checks.screenRecording && checks.accessibility
        case .welcome, .tryIt, .done: true
        }
    }
}

public struct OnboardingChecks: Equatable, Sendable {
    public var signedIn: Bool
    public var screenRecording: Bool
    public var accessibility: Bool
    public var microphone: Bool

    public init(signedIn: Bool, screenRecording: Bool, accessibility: Bool, microphone: Bool) {
        self.signedIn = signedIn
        self.screenRecording = screenRecording
        self.accessibility = accessibility
        self.microphone = microphone
    }
}

public enum OnboardingPermission: String, CaseIterable, Sendable {
    case screenRecording, accessibility, microphone
}

/// macOS shows a permission prompt only the first time an app asks; after that the user must
/// change it in System Settings.
public enum OnboardingPermissionAction: Equatable, Sendable {
    case none, request, openSettings

    public init(granted: Bool, asked: Bool) {
        if granted { self = .none } else { self = asked ? .openSettings : .request }
    }
}

public struct OnboardingProgress: Equatable, Sendable {
    public static let stepKey = "onboarding.step"
    public static let completedKey = "onboarding.completed"
    public static let askedKey = "onboarding.askedPermissions"

    public var step: OnboardingStep = .welcome
    public private(set) var completed = false
    public var asked: Set<OnboardingPermission> = []

    public init() {}

    public var showsAtLaunch: Bool { !completed }

    public mutating func advance() {
        guard let next = step.next else { return }
        step = next
        if step == .done { completed = true }
    }

    public mutating func goBack() {
        if let previous = step.previous { step = previous }
    }

    public mutating func complete() {
        completed = true
    }

    public mutating func reopen() {
        step = .welcome
    }

    public static func load(from defaults: UserDefaults = .standard) -> OnboardingProgress {
        var progress = OnboardingProgress()
        progress.step = defaults.string(forKey: stepKey).flatMap(OnboardingStep.init(rawValue:)) ?? .welcome
        progress.completed = defaults.bool(forKey: completedKey)
        progress.asked = Set((defaults.stringArray(forKey: askedKey) ?? []).compactMap(OnboardingPermission.init(rawValue:)))
        return progress
    }

    public func save(to defaults: UserDefaults = .standard) {
        defaults.set(step.rawValue, forKey: Self.stepKey)
        defaults.set(completed, forKey: Self.completedKey)
        defaults.set(asked.map(\.rawValue).sorted(), forKey: Self.askedKey)
    }
}
