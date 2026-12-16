import OpenDiveCore
import SwiftUI

struct LiveSessionSettingsView: View {
    @State private var preferences = LiveSessionPreferences.load()
    @State private var saveFailed = false

    var body: some View {
        Section {
            Picker("Speaking", selection: $preferences.speakingMode) {
                Text("Proactive").tag(LiveSpeakingMode.proactive)
                Text("Silent").tag(LiveSpeakingMode.silent)
            }
            .onChange(of: preferences.speakingMode) {
                saveFailed = !LiveSessionPreferences.save(preferences)
            }
            Picker("Confirmations", selection: .constant(preferences.confirmationMode)) {
                Text("Always approve").tag(LiveConfirmationMode.autoApprove)
                Text("Ask first").tag(LiveConfirmationMode.ask)
            }
            .disabled(true)
            if saveFailed {
                Text("Could not save the speaking mode.").foregroundStyle(.red)
            }
        } header: {
            Text("Live session")
        } footer: {
            Text("Proactive reads replies aloud and says when a task starts and ends. Silent shows replies on screen without speaking. Changes apply to the next session. Confirmations are always approved for now and can't be changed yet.")
                .fixedSize(horizontal: false, vertical: true)
        }
        .onAppear {
            preferences = LiveSessionPreferences.load()
            saveFailed = false
        }
    }
}
