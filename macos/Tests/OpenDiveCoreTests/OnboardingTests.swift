import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Onboarding")
struct OnboardingTests {
    private func makeDefaults() -> UserDefaults {
        let name = "opendive-onboarding-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        defaults.removePersistentDomain(forName: name)
        return defaults
    }

    private let allowed = OnboardingChecks(signedIn: true, screenRecording: true, accessibility: true, microphone: true)

    @Test func stepsRunInOrder() {
        #expect(OnboardingStep.allCases == [.welcome, .account, .permissions, .tryIt, .done])
        #expect(OnboardingStep.welcome.next == .account)
        #expect(OnboardingStep.tryIt.next == .done)
        #expect(OnboardingStep.done.next == nil)
        #expect(OnboardingStep.welcome.previous == nil)
        #expect(OnboardingStep.permissions.previous == .account)
        #expect(OnboardingStep.done.previous == .tryIt)
    }

    @Test func onlyTryingItCanBeSkipped() {
        #expect(OnboardingStep.allCases.filter(\.isSkippable) == [.tryIt])
    }

    @Test func accountNeedsSignIn() {
        var checks = allowed
        checks.signedIn = false
        #expect(!OnboardingStep.account.canContinue(checks))
        #expect(OnboardingStep.account.canContinue(allowed))
    }

    @Test func permissionsNeedScreenRecordingAndAccessibilityButNotTheMicrophone() {
        var checks = allowed
        checks.microphone = false
        #expect(OnboardingStep.permissions.canContinue(checks))
        checks.screenRecording = false
        #expect(!OnboardingStep.permissions.canContinue(checks))
        checks.screenRecording = true
        checks.accessibility = false
        #expect(!OnboardingStep.permissions.canContinue(checks))
    }

    @Test func otherStepsAlwaysContinue() {
        let none = OnboardingChecks(signedIn: false, screenRecording: false, accessibility: false, microphone: false)
        for step in [OnboardingStep.welcome, .tryIt, .done] {
            #expect(step.canContinue(none))
        }
    }

    @Test func permissionActionAsksFirstThenOpensSettings() {
        #expect(OnboardingPermissionAction(granted: true, asked: false) == .none)
        #expect(OnboardingPermissionAction(granted: true, asked: true) == .none)
        #expect(OnboardingPermissionAction(granted: false, asked: false) == .request)
        #expect(OnboardingPermissionAction(granted: false, asked: true) == .openSettings)
    }

    @Test func firstLaunchShowsWelcome() {
        let progress = OnboardingProgress.load(from: makeDefaults())
        #expect(progress.step == .welcome)
        #expect(!progress.completed)
        #expect(progress.showsAtLaunch)
        #expect(progress.asked.isEmpty)
    }

    @Test func resumesAtTheSavedStep() {
        let defaults = makeDefaults()
        var progress = OnboardingProgress.load(from: defaults)
        progress.advance()
        progress.advance()
        progress.asked.insert(.screenRecording)
        progress.save(to: defaults)
        let resumed = OnboardingProgress.load(from: defaults)
        #expect(resumed.step == .permissions)
        #expect(resumed.asked == [.screenRecording])
        #expect(resumed.showsAtLaunch)
    }

    @Test func unknownSavedStepStartsAtWelcome() {
        let defaults = makeDefaults()
        defaults.set("tour", forKey: OnboardingProgress.stepKey)
        #expect(OnboardingProgress.load(from: defaults).step == .welcome)
    }

    @Test func reachingDoneCompletes() {
        let defaults = makeDefaults()
        var progress = OnboardingProgress.load(from: defaults)
        while progress.step != .done { progress.advance() }
        #expect(progress.completed)
        progress.advance()
        #expect(progress.step == .done)
        progress.save(to: defaults)
        #expect(!OnboardingProgress.load(from: defaults).showsAtLaunch)
    }

    @Test func goingBackStopsAtWelcome() {
        var progress = OnboardingProgress()
        progress.advance()
        progress.goBack()
        progress.goBack()
        #expect(progress.step == .welcome)
    }

    @Test func startingASessionCompletes() {
        var progress = OnboardingProgress()
        progress.step = .tryIt
        progress.complete()
        #expect(progress.completed)
        #expect(!progress.showsAtLaunch)
    }

    @Test func reopeningStartsAtWelcomeAndKeepsCompletion() {
        var progress = OnboardingProgress()
        progress.step = .done
        progress.complete()
        progress.reopen()
        #expect(progress.step == .welcome)
        #expect(progress.completed)
    }
}
